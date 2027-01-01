"""
Licensed under the Apache License, Version 2.0.
Authors: Grigori Fursin. See LICENSE in the project root for details.

host - a login endpoint of a machine: an OS reachable over ssh (this machine included - a host whose
declared hostname is the local one runs its commands locally), a WSL distro, a container, a phone over
adb. One artifact per thing a command can be run on. It points at its machine artifact (the asset) and
may be reached `via` another host (a container on a remote machine).

Declared by hand in _desc.yaml; observed by `probe` in state.yaml (never edited by hand).
The layout of _desc.yaml and the commands are in ../README.md.

Every verb is built on four driver primitives - status, up/down, run, push/pull - so a new access type
is one more branch in _cmd_run/_status/_up/_down and all the verbs work on it at once.
"""

import fnmatch
import glob
import gzip
import hashlib
import io
import ipaddress
import os
import urllib.error
import urllib.parse
import urllib.request
import re
import sys
import shutil
import socket
import platform
import subprocess
import datetime
import time
import threading
import copy
import json
import shlex
import tarfile
import tempfile
import textwrap
import uuid

from cmeta.category import InitCategory
from cmeta.utils.names import parse_cmeta_name

DESC_FILE = '_desc.yaml'
STATE_FILE = 'state.yaml'

TYPES = ('ssh', 'wsl', 'docker', 'adb', 'ios', 'usb')

# An iOS device (type ios) is reached through a Mac (its "via": Xcode there) with devicectl: it runs no command of
# its own, so cx host run says so; status and probe ask the Mac's "xcrun devicectl list devices"; programs reach it
# through the ios-cpu / ios-gpu / ios-npu targets (task/target--ios-cpu).
DEVICECTL_LIST = 'xcrun devicectl list devices --timeout 10'
DEVICECTL_LIST_JSON = ('f=$(mktemp /tmp/cmeta-devicectl.XXXXXX); xcrun devicectl list devices --timeout 10 --json-output "$f" '
                       '>/dev/null 2>&1; cat "$f"; rm -f "$f"')


def devicectl_state_of(table, udid):
    """
    The State column of "xcrun devicectl list devices" for the device with the UDID ("connected", "connected (no
    DDI)", "available (paired)", "unavailable"), or None when it is not listed. The columns are separated by two
    spaces or more; an empty Hostname cell disappears, so the state is the cell after the identifier's.
    """
    udid = str(udid or '').strip().lower()
    if not udid:
        return None
    for line in str(table or '').splitlines():
        cells = [c.strip() for c in re.split(r'\s{2,}', line.strip()) if c.strip()]
        for i, cell in enumerate(cells):
            if cell.lower().startswith(udid):
                return cells[i + 1] if i + 1 < len(cells) else ''
    return None


def ios_state_of(devices, udid):
    """
    What state.yaml records of an iOS device from devicectl's JSON device list: its name, OS, model, CPU type,
    storage and developer mode, as the probe of a host writes them (hostname, os, arch, model, ...). None when
    the UDID is not listed.
    """
    udid = str(udid or '').strip().lower()
    for d in devices or []:
        hp = d.get('hardwareProperties') or {}
        if str(hp.get('udid') or '').lower() != udid:
            continue
        dp = d.get('deviceProperties') or {}
        cp = d.get('connectionProperties') or {}
        state = {'hostname': dp.get('name') or '',
                 'os': f"iOS {dp.get('osVersionNumber') or '?'} ({hp.get('marketingName') or '?'}, {hp.get('productType') or '?'})",
                 'arch': 'arm64',
                 'cpu': (hp.get('cpuType') or {}).get('name') or '',
                 'model': hp.get('productType') or '',
                 'marketing_name': hp.get('marketingName') or '',
                 'os_build': dp.get('osBuildUpdate') or '',
                 'developer_mode': dp.get('developerModeStatus') or '',
                 'pairing': cp.get('pairingState') or '',
                 'identifier': d.get('identifier') or ''}
        storage = hp.get('internalStorageCapacity')
        if isinstance(storage, (int, float)) and storage > 0:
            state['storage'] = f'{int(round(storage / 1e9))} GB'
        return {k: v for k, v in state.items() if v != ''}
    return None


# A USB device (type usb) - a development board, a debug probe, an accelerator stick - is reached through the machine
# it is plugged into (its "via": one parent, or a list of candidate parents for a device that moves between machines)
# and is known there by its USB vendor id and serial number (access: usb: vendor: '0483', serial: '...', product:
# optional). It runs no command of its own, so cx host run says so; status and probe list the USB devices present on
# the parent with the system's own command; programs reach it through their compute target.
USB_LIST = {
    # the device itself is USB\VID_xxxx&PID_yyyy\<serial>; the interfaces of a composite device (&MI_nn) and a device
    # without a serial number carry ids that Windows made up
    'windows': ("Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like 'USB\\VID_*' } | "
                "ForEach-Object { $_.InstanceId + '|' + $_.FriendlyName }"),

    # one line <device folder>/<file>:<value> per file; a device without a serial number has no file "serial"
    'linux': ('grep -sH . /sys/bus/usb/devices/*/idVendor /sys/bus/usb/devices/*/idProduct '
              '/sys/bus/usb/devices/*/serial /sys/bus/usb/devices/*/product || true'),

    # the IOUSB plane: one "+-o" line per device, its properties under it (the ids in decimal)
    'darwin': 'ioreg -p IOUSB -l -w 0',
}

# the declared OS of a parent that was never probed (no kernel recorded) and is neither Windows nor macOS
LINUX_OS_WORDS = ('linux', 'ubuntu', 'debian', 'fedora', 'centos', 'rhel', 'rocky', 'almalinux', 'opensuse', 'arch',
                  'raspbian')


def usb_devices_of(system, text):
    """
    The USB devices a parent lists (the output of USB_LIST[system]) as [{'vendor', 'product', 'serial', 'name'}]: the
    ids as 4 lower-case hex digits, the serial number as the device reports it ('' when it has none), the name the
    system shows ('' when none). Lines that are not a device (an interface, a hub's own entry without ids) are left out.
    """
    devices = []
    text = str(text or '')

    if system == 'windows':
        for line in text.splitlines():
            m = re.match(r'^USB\\VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})\\([^|\\]*)\|?(.*)$', line.strip())
            if not m:
                continue
            serial = m.group(3).strip()
            if '&' in serial:
                serial = ''                 # no serial number: the id is Windows' own (5&2a3b4c&0&1)
            devices.append({'vendor': m.group(1).lower(), 'product': m.group(2).lower(), 'serial': serial,
                            'name': m.group(4).strip()})

    elif system == 'linux':
        found = {}
        for line in text.splitlines():
            m = re.match(r'^(/[^:]*)/(idVendor|idProduct|serial|product):(.*)$', line.strip())
            if m:
                found.setdefault(m.group(1), {})[m.group(2)] = m.group(3).strip()
        for files in found.values():
            vendor = files.get('idVendor', '').lower()
            if not re.fullmatch(r'[0-9a-f]{4}', vendor):
                continue
            devices.append({'vendor': vendor, 'product': files.get('idProduct', '').lower(),
                            'serial': files.get('serial', ''), 'name': files.get('product', '')})

    elif system == 'darwin':
        def text_of(rec, *keys):
            for key in keys:
                value = rec.get(key)
                if value is not None:
                    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value
            return ''

        current = None
        records = []
        for line in text.splitlines():
            m = re.match(r'^[\s|]*\+-o (.+?)(?:@[0-9A-Fa-f]+)?\s+<class ', line)
            if m:
                current = {'object': m.group(1).strip()}
                records.append(current)
                continue
            m = re.match(r'^[\s|]*"(idVendor|idProduct|USB Serial Number|kUSBSerialNumberString|USB Product Name|'
                         r'kUSBProductString)" = (.+)$', line)
            if m and current is not None:
                current.setdefault(m.group(1), m.group(2).strip())
        for rec in records:
            ids = []
            for key in ('idVendor', 'idProduct'):
                value = rec.get(key, '')
                ids.append('%04x' % int(value) if value.isdigit() else '')
            if not ids[0]:
                continue
            devices.append({'vendor': ids[0], 'product': ids[1],
                            'serial': text_of(rec, 'USB Serial Number', 'kUSBSerialNumberString'),
                            'name': text_of(rec, 'USB Product Name', 'kUSBProductString') or rec['object']})

    return devices


def usb_access_of(desc):
    """
    The declared identity of a usb host - access: usb: {vendor, serial, product} of its _desc.yaml - as
    ({'vendor', 'product', 'serial'}, None) with the ids as 4 lower-case hex digits ('' = not declared), or
    (None, why) when it cannot be read as it is meant: an id must be written quoted ('0483'), since YAML reads a bare
    0x0483 or 1155 as a number and 0483 as text.
    """
    usb = ((desc or {}).get('access') or {}).get('usb')
    if not isinstance(usb, dict):
        return None, "no access: usb: declared (vendor: '<4 hex digits>', serial: '<its serial number>')"
    out = {}
    for key in ('vendor', 'product'):
        value = usb.get(key)
        if value is None or value == '':
            out[key] = ''
            continue
        s, why = usb_id_of(value)
        if s is None:
            return None, f'access: usb: {key}: {why}'
        out[key] = s
    if not out['vendor']:
        return None, "no USB vendor id declared (access: usb: vendor: '<4 hex digits>')"
    serial = usb.get('serial')
    if serial is not None and not isinstance(serial, str):
        return None, f"access: usb: serial: {serial} must be written quoted: a bare number loses its leading zeros"
    out['serial'] = str(serial or '').strip()

    # serial: none - the device reports no serial number (an accelerator stick): the device with its ids is it, so the
    # product id is needed too (a vendor makes many devices: Google's 18d1 is a phone as well)
    if out['serial'].lower() == 'none':
        if not out['product']:
            return None, ("access: usb: serial: none needs the product id too (product: '<4 hex digits>'): without a "
                          "serial number only the ids say which device it is")
        out['serial'] = ''
        out['no_serial'] = True

    # also: the other ids the same device shows in another state - a boot loader before its firmware is loaded
    also = usb.get('also')
    if also is not None:
        if not isinstance(also, list):
            return None, "access: usb: also: must be a list of {vendor: '<4 hex digits>', product: '<4 hex digits>'}"
        out['also'] = []
        for i, entry in enumerate(also, 1):
            if not isinstance(entry, dict):
                return None, f"access: usb: also: entry {i} must be {{vendor: '<4 hex digits>', product: '<4 hex digits>'}}"
            ids = {}
            for key in ('vendor', 'product'):
                s, why = usb_id_of(entry.get(key))
                if s is None:
                    return None, f'access: usb: also: entry {i}: {key}: {why}'
                ids[key] = s
            if entry.get('state'):
                ids['state'] = str(entry['state'])
            out['also'].append(ids)
    return out, None


def usb_id_of(value):
    """A declared USB id as 4 lower-case hex digits: (id, None), or (None, why) - an id must be written quoted."""
    if value is None or value == '':
        return None, "missing ('<4 hex digits>')"
    if not isinstance(value, str):
        return None, f"{value} must be written quoted ('0483'): a bare number is read as decimal"
    s = value.strip().lower()
    if s.startswith('0x'):
        s = s[2:]
    if not re.fullmatch(r'[0-9a-f]{1,4}', s):
        return None, f'"{value}" is not a USB id (4 hex digits)'
    return s.zfill(4), None


def usb_matches(devices, vendor, serial='', product=''):
    """The devices of a list that are the declared one: its vendor id, its product id when declared, its serial number
    when declared - ids and serial numbers compared without regard to case."""
    vendor = str(vendor or '').lower()
    product = str(product or '').lower()
    serial = str(serial or '').strip().lower()
    return [d for d in devices or []
            if d.get('vendor') == vendor and (not product or d.get('product') == product)
            and (not serial or str(d.get('serial') or '').strip().lower() == serial)]


def usb_found(devices, usb):
    """
    The listed devices that are the declared one (usb as usb_access_of gives it): its ids and its serial number - any
    serial when it has none (serial: none) - and the same for the other ids it shows in another state (also:). Each
    found device says by which ids it was found: 'state' is '' for the declared ids, else the state of the also: entry
    (its ids when it names no state).
    """
    serial = '' if usb.get('no_serial') else usb.get('serial', '')
    found = [dict(d, state='') for d in usb_matches(devices, usb['vendor'], serial, usb.get('product', ''))]
    for other in usb.get('also') or []:
        state = other.get('state') or f'{other["vendor"]}:{other["product"]}'
        found += [dict(d, state=state) for d in usb_matches(devices, other['vendor'], serial, other['product'])]
    return found


def usb_declared_text(usb):
    """The declared device in a few words: 0483:<serial>, 18d1:9302 (no serial), or 0483:? when no serial is declared."""
    if usb.get('no_serial'):
        return f'{usb["vendor"]}:{usb["product"]} (no serial)'
    return f'{usb["vendor"]}:{usb["serial"] or "?"}'


def usb_text(device):
    """A listed USB device in a few words: 0483:374b <serial>, or (no serial)."""
    return f'{device.get("vendor")}:{device.get("product")} ' + (device.get('serial') or '(no serial)')


DEFAULT_SSH_PORT = 22
DEFAULT_CONNECT_TIMEOUT = 15     # seconds, ssh -o ConnectTimeout
DEFAULT_STATUS_TIMEOUT = 3       # seconds, the TCP probe of "status"
DEFAULT_PUBLIC_TIMEOUT = 10      # seconds a public URL of a server may take to answer, checked from this machine
PUBLIC_SLOW_SECONDS = 3          # ... and an answer slower than this still "works", but is said slow
DEFAULT_STATUS_CMD_TIMEOUT = 20  # seconds, a "status" check that runs a command (adb devices, docker inspect, wsl -l)
DEFAULT_PROBE_TIMEOUT = 120      # seconds, the whole probe script
RESTART_DOWN_WAIT = 120          # seconds a restarted ssh host without a boot stamp may stay "up" before it counts as back
START_RETURN_TIMEOUT = 60        # seconds a project's "server: start" may take to return (it detaches: a launcher returns at once)

# A server whose project declares its command in the foreground ("server: run") is kept by the task start-after-restart
# under the project's name: that task starts it (without a window, or in one), stops it, and starts it after every
# restart of the host, before anyone logs in - no "server: start" or "server: stop" of its own is needed. The ssh
# server of a host is kept the same way when its "access" says "server: start-after-restart" (the portable server).
KEEPER = 'start-after-restart'
AUTOSTART_TIMEOUT = 180          # seconds a switch of the start after a restart may take (Windows may ask for an administrator)


def kept_server(name, server):
    """How the task start-after-restart keeps the server of a project that declares "server: run": its name there
    and the commands that start and stop it on the host. None for a server started another way (server: start)."""
    if not isinstance(server, dict) or not str(server.get('run') or '').strip():
        return None
    return {'what': str(name), 'start': f'cxt {KEEPER} start --what={name}', 'stop': f'cxt {KEEPER} stop --what={name}'}


def json_after_dashes(text):
    """The result a "cx ... -j" prints after its line of dashes, or None."""
    lines = str(text or '').splitlines()
    for i in range(len(lines) - 1, -1, -1):
        if re.fullmatch(r'-{20,}', lines[i].strip()):
            try:
                return json.loads('\n'.join(lines[i + 1:]))
            except ValueError:
                return None
    return None
DEFAULT_SHELL = 'bash -l'        # a login shell, so ~/.local/bin (cx, uv) and brew are on PATH

# What never leaves this machine when a repository is synced (the user's bisync scripts, 2026-10)
# The default blacklist of a sync: scratch, caches, git, and the live state of a SQLite database (the -wal / -shm /
# -journal files and a maintenance lock a running harness holds: unreadable while it runs, and transient - the
# .sqlite file itself travels; a Codex lock aborted a bisync on 2026-10-30)
DEFAULT_BLACKLIST = ['tmp*/', '__pycache__/', '.venv/', '.git/', '.claude/', '__symlinks/',
                     '*.sqlite-wal', '*.sqlite-shm', '*.sqlite-journal', '*.sqlite-maintenance.lock',
                     # the file index of /browse (cMeta 0.41+): a machine's own paths, rebuilt on each machine, never carried
                     'result/cserver-browse-files/']
DEFAULT_RCLONE_FLAGS = ['--transfers=4', '--checkers=4']

# Files copied at once by a sync (rclone --transfers, and as many checkers): 4 by default, the host's "sync: transfers"
# or --transfers=N for a run - 8 to 16 help with many small files, where each file costs round trips (2026-11-11)
DEFAULT_TRANSFERS = 4
MAX_TRANSFERS = 64

# --progress: rclone's statistics every 10 s, read from its log and shown as one line each (2026-11-11, the user: "is it
# possible to see the % of copying?")
PROGRESS_EVERY = '10s'
STATS_START = re.compile(r'^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d (?:INFO|NOTICE)\s*:\s*$')

# cx host archive (2026-11-11): a whole host as one dated tar.zst in <drive>/cmeta-backup/<host>/ - what it holds by
# default, the runs kept on this machine (the drives come and go), a progress line every 10 s; tar's checkpoint every
# 1000 records of 10 KiB tells how much it has read; the marker before the stream drops what a login script may print
ARCHIVE_DIR = 'cmeta-backup'
# the folder's name before 2026-12-11 (the owner: "cmeta-backup to be consistent"): a drive that has only it keeps it
ARCHIVE_DIR_BEFORE = 'cmeta_backup'
ARCHIVE_STATE = 'local:host-archives'
GATE_STATE = 'local:host-gate'     # the starts of the new connections through each jump host with a gate (files/gate.py)
GATE_MAX_WAIT = 300               # seconds a connection waits at most for its gate (access: gate: max_wait:)
CHAIN_STATE = 'local:host-jump-chains'   # the ssh config file of each chain of jump hosts (_chain_command)
MAX_JUMP_CHAIN = 8                # jump hosts at most in one chain
PUBLIC_ADDRESS_URL = 'https://api.ipify.org'   # answers with this machine's public address (access: relay: unless_from)
PUBLIC_ADDRESS_TIMEOUT = 8        # seconds
WAIT_EVERY = 30                   # cx host wait: seconds between two tries of the condition on the host
WAIT_TIMEOUT = 3600               # cx host wait: seconds at most
WAIT_RETRIES = 5                  # cx host wait: lost connections in a row before it gives up
ARCHIVE_DEFAULT_PATHS = ['~', '/etc', '/var/www', '/root', '/var/spool/cron']
ARCHIVE_DEFAULT_EXCLUDE = ['~/.cache']
ARCHIVE_PROGRESS_EVERY = 10
ARCHIVE_RECORD = 10240
ARCHIVE_MARK = b'CMETA-ARCHIVE-START\n'

# The archive's tools (2026-11-12, the user: "for tar, zip, rsync, etc in backups, syncs and any other cMeta automation,
# we should use cMeta tools that will automate installation and their use on any platform fully portably"): GNU tar
# and zstd set up by cMeta ("cx task run setup <tool>": found, else installed) on the machine that runs tar, their
# paths handed to the script
ARCHIVE_TOOLS = (('TAR', 'tool::gnu-tar'), ('ZSTD', 'tool::zstd'))

# A Windows machine archives itself with Python (2026-11-12): no GNU tar there - tarfile writes the archive, zstd
# compresses it (Python 3.14's own, else the zstd tool of cMeta). The names in the archive are the paths without the
# colon of their drive (C/Users/me/x), as GNU tar's are the paths without their first slash. An increment holds what
# changed since the part before - the chain's snapshot (<alias>-<chain>.snar: gzip JSON, every name with its size and
# time) says what was there - and lists what was removed since in .cmeta-archive/deleted.txt, its first member
ARCHIVE_META_DIR = '.cmeta-archive'
ARCHIVE_SNAPSHOT_FORMAT = 'cmeta-archive-snapshot 1'
# A protected archive (2026-12-03): "protect: <key>" in the block - the stream is sealed as it arrives for the
# holders of that key (a person's or a team's key of cx protection.key; the form of the task lock-file), so that
# nothing plain is written here: <name>.tar.zst.locked. A chain is of one kind, locked or plain. A chain's snapshot
# lists every name of the host: a locked chain's is kept in this machine's state, never on a drive
ARCHIVE_LOCKED = '.locked'
# Windows attributes of a file whose data is elsewhere (OneDrive's online-only files): reading it would download it
WIN_ONLINE_ONLY = 0x1000 | 0x40000 | 0x400000      # OFFLINE, RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS
WIN_REPARSE_POINT = 0x400
WIN_MOUNT_POINT = 0xA0000003                         # IO_REPARSE_TAG_MOUNT_POINT: a junction or a mounted volume


def _size_text(n):
    """Bytes for a person, 1000-based (2026-11-12, the user: "GB with 1000-based numbers everywhere to be consistent (Win, MacOS, Linux)"): 812 B, 3.4 GB, 7.3 TB."""
    n = float(n or 0)
    for unit in ('B', 'kB', 'MB', 'GB', 'TB'):
        if n < 1000 or unit == 'TB':
            return f'{n:.0f} {unit}' if unit in ('B', 'kB') else f'{n:.1f} {unit}'
        n /= 1000
    return f'{n:.1f} TB'


# rclone's sizes are 1024-based (1.721 MiB, 12.0 KiB/s): the same figures in the units of _size_text
_BINARY = {'B': 1, 'KiB': 1024, 'MiB': 1024 ** 2, 'GiB': 1024 ** 3, 'TiB': 1024 ** 4, 'PiB': 1024 ** 5}
_BINARY_RE = re.compile(r'(\d+(?:\.\d+)?)\s?(PiB|TiB|GiB|MiB|KiB|B)\b')


def _si(text):
    return _BINARY_RE.sub(lambda m: _size_text(float(m.group(1)) * _BINARY[m.group(2)]), str(text or ''))


def _dur_text(seconds):
    """Seconds for a person (2026-11-12, the user: "2h34m20s"): 7.4s, 45s, 10m32s, 2h34m20s."""
    x = max(float(seconds or 0), 0.0)
    if x < 10:
        return f'{x:.1f}s'
    s = int(round(x))
    if s < 60:
        return f'{s}s'
    if s < 3600:
        return f'{s // 60}m{s % 60:02d}s'
    return f'{s // 3600}h{(s % 3600) // 60:02d}m{s % 60:02d}s'


def _every_seconds(text):
    """'7d', '12h', '30m' -> seconds (7 days when unreadable)."""
    m = re.match(r'^\s*(\d+)\s*([dhm]?)\s*$', str(text or ''))
    if not m:
        return 7 * 86400
    return int(m.group(1)) * {'d': 86400, 'h': 3600, 'm': 60, '': 86400}[m.group(2)]


def _archive_dir(root):
    """The folder of the archives on a drive -> (folder, error): <root>/cmeta-backup, or <root>/cmeta_backup (the name
    before 2026-12-11) where only that one is there - the archives a drive holds stay listed, restored and added to.
    A drive with both is an error: which one holds what is never guessed."""
    new, old = os.path.join(root, ARCHIVE_DIR), os.path.join(root, ARCHIVE_DIR_BEFORE)
    if not os.path.isdir(old):
        return new, ''
    if os.path.isdir(new):
        return '', (f'{root} has both {ARCHIVE_DIR} and {ARCHIVE_DIR_BEFORE} - move what {ARCHIVE_DIR_BEFORE} holds into '
                    f'{ARCHIVE_DIR} and remove it (or rename it to {ARCHIVE_DIR} when {ARCHIVE_DIR} is empty)')
    return old, ''


# Incremental archives (2026-11-11), GNU tar's own: a CHAIN is a full archive <alias>-<chain>.tar.zst followed by its
# increments <alias>-<chain>+<when>.tar.zst (what changed since the archive before, deletions recorded), and the
# chain's snapshot file <alias>-<chain>.snar - tar's --listed-incremental state after its newest part, kept with the
# chain on the drive, sent to the host for the next increment and brought back updated
def _archive_name_parts(alias, name):
    """A file of a host's archives by its name -> (kind, chain, stamp): ('full', c, c), ('increment', c, when),
    ('snar', c, c); None for anything else (another host's, a .json, a .part)."""
    m = re.match(re.escape(alias) + r'-(\d{8}-\d{4})(?:\+(\d{8}-\d{4}))?\.(tar\.zst(?:\.locked)?|snar)$', name)
    if not m or (m.group(3) == 'snar' and m.group(2)):
        return None
    if m.group(3) == 'snar':
        return ('snar', m.group(1), m.group(1))
    return ('increment', m.group(1), m.group(2)) if m.group(2) else ('full', m.group(1), m.group(1))


def _archive_is_locked(name):
    """Whether an archive's name is a protected one's (<name>.tar.zst.locked)."""
    return str(name).endswith('.tar.zst' + ARCHIVE_LOCKED)


def _archive_chains(folder, alias):
    """The chains of a host in a folder, oldest first -> [{chain, full (name or '' when it is missing), increments
    (names, oldest first), snar (name or '')}]."""
    chains = {}
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    for name in names:
        parts = _archive_name_parts(alias, name)
        if not parts:
            continue
        kind, chain, stamp = parts
        c = chains.setdefault(chain, {'chain': chain, 'full': '', 'increments': [], 'snar': ''})
        if kind == 'full':
            # a part that is there twice, plain and locked (a lock that was not finished): the locked one is the part
            c['full'] = name if (_archive_is_locked(name) or not c['full']) else c['full']
        elif kind == 'snar':
            c['snar'] = name
        else:
            c['increments'].append((stamp, name))
    out = []
    for chain in sorted(chains):
        c = chains[chain]
        by_stamp = {}
        for stamp, n in sorted(c['increments']):
            if stamp not in by_stamp or _archive_is_locked(n):
                by_stamp[stamp] = n
        c['increments'] = [by_stamp[s] for s in sorted(by_stamp)]
        out.append(c)
    return out


def _archive_rel(p):
    """A path of the host as tar names it in an archive: relative to / (~: the user's home, "${HOME#/}" in bash)."""
    p = str(p).strip()
    if p == '~' or p.startswith('~/'):
        return '"${HOME#/}"' + shlex.quote(p[1:]) if len(p) > 1 else '"${HOME#/}"'
    return shlex.quote(p.lstrip('/'))


def _win_abs(p, home=None):
    """A path of an "archive:" block on Windows -> absolute (~: the user's profile; / and \\ alike)."""
    p = str(p).strip()
    if p == '~' or p[:2] in ('~/', '~\\'):
        p = (home or os.path.expanduser('~')) + p[1:]
    return os.path.normpath(os.path.abspath(p))


def _win_tar_name(path):
    """C:\\Users\\me\\x -> C/Users/me/x: the name of a Windows path in an archive."""
    drive, rest = os.path.splitdrive(path)
    return (drive.replace(':', '') + rest.replace('\\', '/')).strip('/')


def _win_long(path):
    """A path Windows opens whatever its length: \\\\?\\ before a long one."""
    if os.name == 'nt' and len(path) >= 240 and not path.startswith('\\\\'):
        return '\\\\?\\' + path
    return path


def _snapshot_read(path):
    """The snapshot of a chain made by the Python archiver -> {name: [size, mtime_ns] | 'd' | ['l', target]}; None
    when it is missing or not one of its own (GNU tar's)."""
    try:
        with gzip.open(path, 'rt', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError, EOFError):
        return None
    if not isinstance(data, dict) or data.get('format') != ARCHIVE_SNAPSHOT_FORMAT:
        return None
    return data.get('entries') or {}


def _snapshot_write(path, entries):
    with gzip.open(path + '.part', 'wt', encoding='utf-8') as f:
        json.dump({'format': ARCHIVE_SNAPSHOT_FORMAT, 'entries': entries}, f, separators=(',', ':'))
    os.replace(path + '.part', path)


def _archive_deleted(old, current):
    """The names of the snapshot before that are gone now, without those inside a folder that is gone itself (a
    restore removes the folder whole)."""
    gone = {n for n in old if n not in current}
    out = []
    for n in sorted(gone):
        parts = n.split('/')
        if not any('/'.join(parts[:i]) in gone for i in range(1, len(parts))):
            out.append(n)
    return out


class _HashWriter:
    """A file written through: its bytes counted and hashed (sha256) on the way."""

    def __init__(self, f):
        self.f, self.sha, self.n = f, hashlib.sha256(), 0

    def write(self, b):
        self.f.write(b)
        self.sha.update(b)
        self.n += len(b)
        return len(b)

    def flush(self):
        self.f.flush()


class _CountingReader:
    """A file read through: how far into it the reading has come (its position after each read), for the share of an
    archive that its check has read back. Only read() and close(): what tarfile's stream and the lock's reader use."""

    def __init__(self, f):
        self.f, self.pos = f, 0

    def read(self, n=-1):
        b = self.f.read(n)
        self.pos = self.f.tell()
        return b

    def close(self):
        self.f.close()


def _archive_check_line(label, seconds, entries, content, done, size, rate):
    """The progress line of an archive's check (every 10 s): its entries and content so far, and the share of the
    archive's file read back with the speed and the time left - the /backups page draws its bar from it."""
    pct = min(100 * done / size, 100) if size else 0
    eta = _dur_text(max(size - done, 0) / rate) if rate > 0 else '?'
    return (f'    check {label} {_dur_text(seconds)}: {entries:,} entries, {_size_text(content)} read back; '
            f'{_size_text(done)} of {_size_text(size)} of the archive ({pct:.0f}%), {_size_text(rate)}/s, ETA {eta}')


class _ExactReader:
    """A file read as exactly n bytes, the size tarfile wrote in its header: one that shrank while read (or a part
    that cannot be read) is made up with zeros - GNU tar does the same and warns - and what it grew by waits for the
    next archive. tick(n): the bytes read, for the progress line."""

    def __init__(self, f, n, tick):
        self.f, self.left, self.tick, self.short, self.error = f, n, tick, False, ''

    def read(self, size=-1):
        if self.left <= 0:
            return b''
        want = self.left if size is None or size < 0 else min(size, self.left)
        buf = b''
        while len(buf) < want and not self.short:
            try:
                b = self.f.read(want - len(buf))
            except OSError as e:
                self.error = str(e.strerror or e)
                b = b''
            if not b:
                self.short = True
                break
            buf += b
        if len(buf) < want:
            buf += bytes(want - len(buf))
        self.left -= len(buf)
        self.tick(len(buf))
        return buf


# The longest name a POSIX filesystem holds (ext4, APFS, btrfs: 255 bytes of UTF-8); NTFS counts 255 UTF-16 units. A
# file whose name is longer is refused by the host ("Bad message" through sftp) and never syncs there (2026-11-11: one
# Russian title of 319 bytes stopped a whole partial repository on a Linux host)
NAME_MAX = 255

SYNC_METHODS = ('bisync', 'copy', 'git', 'none')


def _stats_text(block):
    """One line from one of rclone's statistics blocks ("Transferred: 1.0 MiB / 8.5 MiB, 12%, 1.0 MiB/s, ETA 6s",
    "Checks: ...", "Transferred: 2 / 30, 7%", "Errors: ...", "Elapsed time: 0.9s"): what has moved of what is to move,
    the speed and the time left - or, while the two sides are still listed, how far the listing is."""
    got = {}
    for line in block:
        key, _, value = line.partition(':')
        key, value = key.strip(), value.strip()
        if key == 'Transferred' and 'ETA' in value:
            got['bytes'] = value
        elif key == 'Transferred':
            got['files'] = value.split(',')[0]
        elif key in ('Checks', 'Errors', 'Deleted', 'Elapsed time'):
            got[key] = value
    listed = re.search(r'Listed (\d+)', got.get('Checks', ''))
    parts = []
    m = re.match(r'(.+?) / (.+?), (\S+), (.+?), ETA (.+)$', got.get('bytes', ''))
    files = got.get('files', '')
    if m and files and not files.endswith('/ 0'):
        parts.append(f'{files} files, {m.group(1).strip()} of {m.group(2).strip()} ({m.group(3)}), {m.group(4)}, ETA {m.group(5)}')
    else:
        parts.append('comparing the two sides')
    if listed:
        parts.append(f'{int(listed.group(1)):,} listed')
    checks = re.match(r'(\d+) / (\d+)', got.get('Checks', ''))
    if checks and checks.group(2) != '0':
        parts.append(f'{int(checks.group(1)):,} of {int(checks.group(2)):,} compared')
    if got.get('Deleted'):
        parts.append(got['Deleted'].split(',')[0] + ' deleted')
    if got.get('Errors') and not got['Errors'].startswith('0'):
        parts.append('errors: ' + got['Errors'])
    return _si((got.get('Elapsed time') or '?') + ': ' + ' | '.join(parts))


class _FollowRclone:
    """While rclone writes its log (--log-file), a thread shows each statistics block as one line ("label 1m10s: ...")
    and the errors as they come; relay_all shows every other line too (a run whose output would go to the terminal
    anyway). The log stays the source of what happened: the caller reads it after the run."""

    def __init__(self, path, label, relay_all=False):
        self.path, self.label, self.relay_all = path, label, relay_all
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._relay, name='cmeta-sync-progress', daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stopped.set()
        self.thread.join(timeout=10)
        return False

    def _relay(self):
        pending, block = '', None
        try:
            with open(self.path, 'rb') as stream:
                while True:
                    data = stream.read(65536)
                    if not data:
                        if self.stopped.is_set():
                            break
                        self.stopped.wait(0.2)
                        continue
                    pending += data.decode('utf-8', errors='replace')
                    *lines, pending = pending.split('\n')
                    for line in lines:
                        line = line.rstrip('\r')
                        if STATS_START.match(line):
                            block = []
                        elif block is not None:
                            if line.startswith('Elapsed time:'):
                                block.append(line)
                                print(f'    {self.label} {_stats_text(block)}', flush=True)
                                block = None
                            elif line.strip():
                                block.append(line)
                        elif ' ERROR : ' in line or (self.relay_all and line.strip() and not line.startswith(' * ')
                                                     and not line.startswith('Transferring:')):
                            print('    ' + line, flush=True)
        except OSError:
            pass


# A folder deleted on one side of a two-way sync stayed on the other when it still held files the sync leaves out on
# purpose - its blacklist: SQLite side files, a lock, __pycache__/, .venv/ ... - which rclone neither lists nor deletes,
# and it removes a folder only once it is empty (2026-11-12: a work/2026 deleted on one machine stayed on the other,
# held by five SQLite side files of Codex). After a run, the folders it emptied of every file it carries are moved
# aside, with what they still hold, into the run's folder of the sync-backup artifact (_sync_leftovers); a folder with
# a file changed in the last LEFTOVERS_QUIET seconds is looked at again by the next run (kept beside the listings,
# LEFTOVERS_STATE). A folder that the blacklist's OWN lines (the host's, a named sync's - not the junk of
# DEFAULT_BLACKLIST) leave out WHOLE - whatever a file in it is called, at any depth - is an area that side keeps on
# purpose: it is never moved, nor the folder that holds it (2026-12-08: an organisation's folders, blacklisted for one
# host and removed there by hand, looked emptied to the next runs and were moved aside ON THE MACHINE THAT KEEPS THEM,
# into the sync-backup artifact).
LEFTOVERS_QUIET = 600


def _blacklist_areas(patterns):
    """The lines of a blacklist that leave out what a side keeps on purpose - its own lines - without the junk every sync
    leaves out (DEFAULT_BLACKLIST, written "x/" or "x/**"): what _sync_leftovers reads as 'areas'."""
    junk = set(DEFAULT_BLACKLIST)
    out = []
    for x in patterns or []:
        x = str(x).strip()
        if x and not x.startswith('#') and x not in junk and not (x.endswith('/**') and x[:-2] in junk):
            out.append(x)
    return out
LEFTOVERS_STATE = '.leftovers.json'
LEFTOVERS_MARK = 'CMETA-SYNC-LEFTOVERS '

# A name in rclone's bisync listings is quoted as Go quotes it (strconv.Quote): \" \\, and \u with four hex
# digits for a character it does not print - a no-break space in a folder's name
_GO_ESCAPE = re.compile(r'\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|[0-7]{3}|.)')
_GO_SIMPLE = {'a': '\a', 'b': '\b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t', 'v': '\v'}


def _go_unquote(text):
    """The inside of a Go-quoted name (a line of rclone's bisync listings) back to the name."""
    if '\\' not in text:
        return text

    def one(m):
        e = m.group(1)
        if len(e) > 1 and e[0] in 'xuU':
            return chr(int(e[1:], 16))
        if len(e) == 3:
            return chr(int(e, 8))
        return _GO_SIMPLE.get(e, e)

    return _GO_ESCAPE.sub(one, text)


def _sync_leftovers(p):
    """
    One side of a two-way sync after a run - this machine, or the host, whose Python runs this function's own source
    (so it imports what it needs and uses nothing else of this file). p: 'root' (the repository there), 'dirs' (the
    folders the run emptied of every file it carries, relative, "/"), 'patterns' (the sync's blacklist, rclone filter
    globs), 'ignore_case' (rclone's --ignore-case of a partial repository), 'quiet' (seconds), 'dest' (where such a
    folder goes there: the run's folder of the sync-backup artifact), 'dry' (only say).

    A folder still there that holds only files the blacklist leaves out goes whole under dest (one rename; to another
    drive a copy, then the folder removed) - into the same folder there, file by file, when the run's backup holds it
    already (what the run deleted from it); with no file at all it is removed. 'areas' (rclone globs, the blacklist's
    own lines - _blacklist_areas): a folder they leave out whole (any name in it, at any depth: "- area/**") is that
    side's own, kept on purpose, and so is a folder that holds one: 'kept' / 'left out' (2026-12-08; without 'areas',
    as before). It stays when it holds a file the
    blacklist does not leave out (outside a partial selection, or new since the run): 'kept' / 'carried'; when it holds
    a cMeta artifact or repository the sync leaves out (a named sync's own state and backups): 'kept' / 'artifact';
    when one of its files changed in the last 'quiet' seconds (a program may be at work there): 'kept' / 'recent' and
    'pending', for the next run; when it cannot be read whole or moved: 'kept' / 'error'.
    -> {'moved': [{'dir', 'files', 'bytes', 'sample', 'to'}], 'kept': [{'dir', 'why', 'file'}], 'pending': [...]}
    """
    import errno
    import os
    import re
    import shutil
    import time

    flags = re.IGNORECASE if p.get('ignore_case') else 0

    def glob_re(pattern):
        # rclone's filter glob (fs/filter/glob.go): a "/" in front anchors it at the root, else it matches whole path
        # elements at the end of a path; * is [^/]*, ** is .*, ? is [^/], [...] a class, {a,b} alternatives, \c a c
        anchored = pattern.startswith('/')
        s, i, out, braces = pattern[1:] if anchored else pattern, 0, [], False
        while i < len(s):
            c = s[i]
            if c == '\\' and i + 1 < len(s):
                out.append(re.escape(s[i + 1]))
                i += 2
                continue
            if c == '*':
                two = s[i:i + 2] == '**'
                out.append('.*' if two else '[^/]*')
                i += 2 if two else 1
                continue
            if c == '[':
                j = s.find(']', i + 1)
                if j < 0:
                    raise ValueError(pattern)
                body = s[i + 1:j]
                out.append('[' + ('^' + body[1:] if body.startswith('!') else body) + ']')
                i = j + 1
                continue
            if c == '?':
                out.append('[^/]')
            elif c == '{' and not braces:
                braces = True
                out.append('(?:')
            elif c == '}' and braces:
                braces = False
                out.append(')')
            elif c == ',' and braces:
                out.append('|')
            else:
                out.append(re.escape(c))
            i += 1
        return re.compile(('^' if anchored else '(?:^|/)') + ''.join(out) + '$', flags)

    def move(src, dst):
        # one rename; to another drive a copy, then the original removed (a folder whole, never half of it)
        try:
            os.rename(src, dst)
        except OSError as e:
            if e.errno != errno.EXDEV:
                raise
            if os.path.islink(src):
                os.symlink(os.readlink(src), dst)
                os.remove(src)
            elif os.path.isdir(src):
                shutil.copytree(src, dst, symlinks=True)
                shutil.rmtree(src)
            else:
                shutil.copy2(src, dst)
                os.remove(src)

    rules = []
    for x in p.get('patterns') or []:
        x = str(x).strip()
        if x and not x.startswith('#'):
            try:
                rules.append(glob_re(x + '**' if x.endswith('/') else x))
            except (ValueError, re.error):
                pass                        # a pattern not understood leaves nothing out: such a folder stays

    root = os.path.expanduser(str(p['root']))
    since = time.time()                     # the files' times are times of day: one after "since" is a recent change
    since -= float(p.get('quiet', 600))
    out = {'moved': [], 'kept': [], 'pending': []}
    done = []
    areas = []
    for x in p.get('areas') or []:
        x = str(x).strip()
        if x and not x.startswith('#'):
            try:
                areas.append(glob_re(x + '**' if x.endswith('/') else x))
            except (ValueError, re.error):
                pass
    probe = 'cmeta-sync-leftovers-probe'        # a name no line means: matched at two depths only where a whole folder is left out

    def left_out_whole(rel):
        # a file of any name in the folder, and in a folder in it, is left out by the blacklist's own lines: an area this
        # side keeps on purpose
        inside = rel + '/' + probe
        return bool(areas) and any(r.search(inside) for r in areas) and any(r.search(inside + '/' + probe) for r in areas)

    for d in sorted(set(p.get('dirs') or []), key=lambda x: (x.count('/'), x)):
        parts = [x for x in str(d).split('/') if x]
        if not parts or '..' in parts or any(d == x or d.startswith(x + '/') for x in done):
            continue
        full = os.path.join(root, *parts)
        if os.path.islink(full) or not os.path.isdir(full):
            continue
        # a folder the blacklist leaves out whole - a file of any name in it, and in a folder in it, is left out - is an
        # area this side keeps on purpose, never something a run left behind
        if left_out_whole('/'.join(parts)):
            out['kept'].append({'dir': d, 'why': 'left out', 'file': ''})
            done.append(d)
            continue
        files, size, carried, recent, unread = [], 0, None, None, []
        for base, subdirs, names in os.walk(full, onerror=unread.append):
            rel = os.path.relpath(base, root).replace(os.sep, '/')
            if base != full and left_out_whole(rel):
                # it holds an area the blacklist leaves out whole: moving the folder would move the area with it
                carried = ('left out', rel + '/')
                break
            for n in names + [x for x in subdirs if os.path.islink(os.path.join(base, x))]:
                path, name = os.path.join(base, n), rel + '/' + n
                try:
                    st = os.lstat(path)
                except OSError as e:
                    unread.append(e)
                    continue
                link = os.path.islink(path)         # a link is never carried, and holds nothing of its own
                if not link and not any(r.search(name) for r in rules):
                    carried = ('carried', name)
                    break
                if not link and n in ('_cmeta.yaml', '_cmeta.json', '_cmr.yaml', '_cmr.json'):
                    # an artifact or a repository the sync leaves out on purpose (a named sync's own state, its
                    # backups): this side's own, never a leftover
                    carried = ('artifact', name)
                    break
                files.append(name)
                size += 0 if link else st.st_size
                if st.st_mtime > since and not recent:
                    recent = name
            if carried:
                break
        if carried:                         # a folder inside it may still go (the artifact of a partial selection)
            out['kept'].append({'dir': d, 'why': carried[0], 'file': carried[1]})
            continue
        if unread or recent:                # it stays whole, the folders inside it with it
            out['kept'].append({'dir': d, 'why': 'error', 'file': str(unread[0])} if unread else
                               {'dir': d, 'why': 'recent', 'file': recent})
            if not unread:
                out['pending'].append(d)
            done.append(d)
            continue
        sample = []
        for f in files:
            b = f.rsplit('/', 1)[-1]
            if b not in sample:
                sample.append(b)
        item = {'dir': d, 'files': len(files), 'bytes': size, 'sample': sample[:3], 'to': ''}
        if not p.get('dry'):
            try:
                if not files:
                    shutil.rmtree(full)
                elif not p.get('dest'):
                    raise OSError('no folder to move it to')
                else:
                    to = os.path.join(os.path.expanduser(str(p['dest'])), *parts)
                    if os.path.isdir(to) and not os.path.islink(to):
                        # the run's backup holds this folder already (what the run deleted from it): the files left join
                        # it one by one, a name taken there with a suffix; then the folders, empty now, go
                        for base, subdirs, names in os.walk(full):
                            there = os.path.normpath(os.path.join(to, os.path.relpath(base, full)))
                            os.makedirs(there, exist_ok=True)
                            for n in names + [x for x in subdirs if os.path.islink(os.path.join(base, x))]:
                                target = os.path.join(there, n)
                                if os.path.lexists(target):
                                    target += '.' + time.strftime('%H%M%S')
                                move(os.path.join(base, n), target)
                        for base, subdirs, names in os.walk(full, topdown=False):
                            os.rmdir(base)          # a file come meanwhile stops it: the folder stays, said
                    else:
                        if os.path.lexists(to):
                            to += '.' + time.strftime('%H%M%S')
                        os.makedirs(os.path.dirname(to), exist_ok=True)
                        move(full, to)
                    item['to'] = to
            except OSError as e:
                out['kept'].append({'dir': d, 'why': 'error', 'file': str(e)})
                done.append(d)
                continue
        out['moved'].append(item)
        done.append(d)
    return out


# A two-way sync that asks before it harms (2026-11-17). rclone's bisync renamed both copies of a file changed on both
# sides while it worked through its list, and a run that aborted there (a file another process held) left four files
# without their names on both machines; the session that ran it saw only the last error. Since then:
#   - both sides are looked at BEFORE a run changes anything: the files both changed since the pair's last good run
#     and that differ now - the conflicts - are found from what changed lately (_sync_side "recent"), compared (its
#     "facts": a hash, the beginning of the longer copy, the text), and settled where nothing can be lost - one copy
#     is the beginning of the other or holds its every line, a memory index is merged; the others stop the run with a
#     suggestion per file (--resolve, or "sync_conflicts: newer" of the host config, decide them);
#   - the folders of the run-ai sessions that are open on either side are left out of the run, their markers kept;
#   - rclone itself is told that the newer copy keeps the name (task rclone-to-ssh), and what a failed run renamed
#     is put back, each side its own.
SIDE_MARK = 'CMETA-SYNC-SIDE '
SIDE_TEXT_LIMIT = 2 * 1024 * 1024       # a text up to this size is read, to compare two copies line by line
SESSION_MARKER = '.running'             # run-ai's marker of a live session: <artifact>/!AI/log/<stamp>.running
OWN_MARKER_ENV = 'CMETA_RUN_AI_MARKER'  # set by run-ai for the session it starts: its own marker, never left out
CONFLICTS_FILE = 'cmeta-conflicts-{}.json'   # beside the pair's listings: the conflicts that stopped its last run
CONFLICT_MODES = ('ask', 'ask-all', 'newer')
CONFLICT_CHOICES = ('here', 'host', 'both', 'later')
DIFF_LINES = 2000                       # of the differences of two copies (cx host conflicts --diff), at most
NEVER_CHANGED = 4102444800.0            # 2100-01-01: the time after which no file counts as changed (a pair without a base)
PARTIAL_FILE = r'\.[0-9a-f]{8}\.partial$'   # rclone's name of a file while it is transferred: <name>.<8 hex>.partial
CONFIG_ARTIFACT = 'host'                # config::host - sync_conflicts: ask (default) | ask-all | newer


def _sync_side(p):
    """
    One side of a two-way sync, looked at or changed before and after a run - this machine, or the host, whose Python
    runs this function's own source (so it imports what it needs and uses nothing else of this file). p['do']:

    'recent'  the files under 'root' that the sync carries ('rules': rclone's filter rules in their order, "+ x" or
              "- x", the first that matches a file decides; 'ignore_case') and that changed after 'since' (a time of
              day in seconds) -> 'files': {name: [size, time]}. With 'sessions': the sessions of run-ai that are open
              on this machine, from their markers in the repositories beside the root ('match': only the names a
              regular expression finds) -> 'sessions': [{'marker',
              'project', 'areas' (where it may write, as it says, else its own folder), 'under' (those of them under
              the root, relative), 'started', 'harness', 'pid'}]; 'own_marker': this command's own session, left out.
    'facts'   of the files 'names': size, time, the SHA-1 of the whole file and of its first 'head'[name] bytes when
              asked (is the other side's copy the beginning of this one?), its text when it is one of at most
              'text_limit' bytes -> 'facts': {name: {...} or {'error', 'missing': the file is not there}}. With
              'stat': size and time alone, nothing is read.
    'apply'   'steps' in their order: {'op': 'copy' | 'move', 'from', 'to'} or {'op': 'remove', 'from'} - a path
              relative to the root, or absolute (a backup folder); 'copy' keeps the file's time. After a failed run:
              'restore' ('from' a file's own conflict copy back 'to' its name; the copy removed where the name is
              there) and 'drop' ('from' a copy the other side gave, removed when the name 'to' is there); 'aside'
              ('from' a file 'to' a folder outside the repository, another disk allowed; nothing when it is gone)
              -> 'done': the steps, 'changed': those that changed something.
    -> a dict with what was asked, or {'error': ...}.
    """
    import glob
    import hashlib
    import json
    import os
    import re
    import shutil
    import socket
    import subprocess
    import sys
    import time

    root = os.path.expanduser(str(p['root']))
    flags = re.IGNORECASE if p.get('ignore_case') else 0

    def glob_re(pattern):
        # rclone's filter glob (fs/filter/glob.go), as in _sync_leftovers: a "/" in front anchors it at the root, else
        # it matches whole path elements at the end of a path; * is [^/]*, ** is .*, ? is [^/], [...] a class,
        # {a,b} alternatives, \c a c
        anchored = pattern.startswith('/')
        s, i, out, braces = pattern[1:] if anchored else pattern, 0, [], False
        while i < len(s):
            c = s[i]
            if c == '\\' and i + 1 < len(s):
                out.append(re.escape(s[i + 1]))
                i += 2
                continue
            if c == '*':
                two = s[i:i + 2] == '**'
                out.append('.*' if two else '[^/]*')
                i += 2 if two else 1
                continue
            if c == '[':
                j = s.find(']', i + 1)
                if j < 0:
                    raise ValueError(pattern)
                body = s[i + 1:j]
                out.append('[' + ('^' + body[1:] if body.startswith('!') else body) + ']')
                i = j + 1
                continue
            if c == '?':
                out.append('[^/]')
            elif c == '{' and not braces:
                braces = True
                out.append('(?:')
            elif c == '}' and braces:
                braces = False
                out.append(')')
            elif c == ',' and braces:
                out.append('|')
            else:
                out.append(re.escape(c))
            i += 1
        return re.compile(('^' if anchored else '(?:^|/)') + ''.join(out) + '$', flags)

    def inside(path):
        # a path of a step: relative to the root (no ".."), or absolute
        path = str(path)
        if os.path.isabs(os.path.expanduser(path)):
            return os.path.expanduser(path)
        parts = [x for x in path.replace('\\', '/').split('/') if x]
        if not parts or '..' in parts:
            raise ValueError('not a path inside the repository: ' + path)
        return os.path.join(root, *parts)

    def boot():
        # when this machine started (seconds since the epoch); 0 when the system does not say
        try:
            if sys.platform.startswith('linux'):
                with open('/proc/stat', encoding='ascii', errors='replace') as f:
                    for line in f:
                        if line.startswith('btime '):
                            return float(line.split()[1])
            elif os.name == 'nt':
                import ctypes
                ticks = ctypes.windll.kernel32.GetTickCount64
                ticks.restype = ctypes.c_ulonglong
                return time.time() - ticks() / 1000.0
            else:                                          # macOS: "{ sec = 1794470153, usec = 0 } ..."
                said = subprocess.run(['sysctl', '-n', 'kern.boottime'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      stdin=subprocess.DEVNULL, timeout=10).stdout.decode('ascii', 'replace')
                return float(said.split('sec =')[1].split(',')[0])
        except Exception:
            pass
        return 0.0

    def started_at(pid):
        # when a process of this machine started; None when the system does not say
        try:
            if sys.platform.startswith('linux'):
                with open('/proc/%d/stat' % pid, encoding='ascii', errors='replace') as f:
                    fields = f.read().rsplit(')', 1)[-1].split()
                up = boot()
                return up + int(fields[19]) / os.sysconf('SC_CLK_TCK') if up else None
            if os.name == 'nt':
                import ctypes
                from ctypes import wintypes
                k32 = ctypes.WinDLL('kernel32', use_last_error=True)
                handle = k32.OpenProcess(0x1000, 0, pid)
                if not handle:
                    return None
                try:
                    times = [wintypes.FILETIME() for _ in range(4)]
                    if not k32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
                        return None
                    return ((times[0].dwHighDateTime << 32) | times[0].dwLowDateTime) / 1e7 - 11644473600.0
                finally:
                    k32.CloseHandle(handle)
            said = subprocess.run(['ps', '-o', 'lstart=', '-p', str(pid)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  stdin=subprocess.DEVNULL, timeout=10,
                                  env=dict(os.environ, LC_ALL='C')).stdout.decode('ascii', 'replace').strip()
            if said:
                return time.mktime(time.strptime(said, '%a %b %d %H:%M:%S %Y'))
        except Exception:
            pass
        return None

    def alive(pid, written=None):
        # whether the process a marker names is alive on THIS machine (as run-ai asks it) and, with the time the
        # marker was written, still the one that wrote it: the marker is from after the machine's last start and the
        # process did not start after it. A number is given out again - soon on Windows, after a restart everywhere -
        # and a marker that outlived its process would keep a folder out of every sync (the rule of
        # recorded_process_alive in the task API)
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            return False
        if pid <= 0:
            return False
        if not running(pid):
            return False
        if written is None:
            return True
        up = boot()
        if up and written < up - 2:
            return False
        began = started_at(pid)
        return not (began is not None and began > written + 5)

    def running(pid):
        if os.name == 'nt':
            import ctypes
            k32 = ctypes.WinDLL('kernel32', use_last_error=True)
            handle = k32.OpenProcess(0x1000, 0, pid)
            if not handle:
                return ctypes.get_last_error() == 5
            try:
                code = ctypes.c_ulong()
                return bool(k32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
            finally:
                k32.CloseHandle(handle)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            return True
        return True

    do = p.get('do')
    try:
        if do == 'recent':
            rules, skip_dirs = [], []
            for rule in p.get('rules') or []:
                rule = str(rule)
                rules.append((rule[:1] == '+', glob_re(rule[2:])))
                # a folder name the sync leaves out wherever it is ("- tmp*/**"): such a folder is not walked
                m = re.match(r'^- ([^/]+)/\*\*$', rule)
                if m:
                    skip_dirs.append(glob_re(m.group(1)))

            def carried(name):
                for keep, rx in rules:
                    if rx.search(name):
                        return keep
                return True

            since = float(p.get('since') or 0)
            only = re.compile(str(p['match'])) if p.get('match') else None
            files, stack = {}, ['']
            while stack:
                rel = stack.pop()
                try:
                    entries = list(os.scandir(os.path.join(root, *rel.split('/')) if rel else root))
                except OSError:
                    continue
                for e in entries:
                    name = (rel + '/' if rel else '') + e.name
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if not any(rx.search(e.name) for rx in skip_dirs):
                                stack.append(name)
                            continue
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if st.st_mtime > since and carried(name) and (only is None or only.search(name)):
                        files[name] = [st.st_size, st.st_mtime]
            out = {'files': files}

            if p.get('sessions'):
                me = socket.gethostname().split('.')[0].lower()
                own = os.path.normcase(os.path.abspath(str(p.get('own_marker') or ''))) if p.get('own_marker') else ''
                here = os.path.normcase(os.path.realpath(root)).rstrip('/\\')
                top = os.path.dirname(os.path.abspath(root).rstrip('/\\'))
                found = []
                for marker in sorted(glob.glob(os.path.join(glob.escape(top), '*', '*', '*', '!AI', 'log', '*.running'))):
                    if own and os.path.normcase(os.path.abspath(marker)) == own:
                        continue
                    try:
                        with open(marker, encoding='utf-8') as f:
                            d = json.load(f)
                    except (OSError, ValueError):
                        continue
                    if not isinstance(d, dict) or str(d.get('host') or '').lower() != me or not alive(d.get('pid'), os.path.getmtime(marker)):
                        continue
                    project = os.path.dirname(os.path.dirname(os.path.dirname(marker)))
                    areas = [str(a) for a in (d.get('areas') or []) if a] or [project]
                    # those of them under the root, relative, written as they are on this side (the comparison alone
                    # ignores the case where the system does)
                    under = []
                    for a in areas:
                        full = os.path.realpath(os.path.expanduser(a)).rstrip('/\\')
                        low = os.path.normcase(full)
                        if low == here:
                            under.append('')
                        elif low.startswith(here + os.sep):
                            under.append(full[len(here) + 1:].replace(os.sep, '/'))
                    found.append({'marker': marker, 'project': project, 'areas': areas, 'under': under,
                                  'started': d.get('started'), 'harness': d.get('harness'), 'pid': d.get('pid')})
                out['sessions'] = found
            return out

        if do == 'facts':
            limit = int(p.get('text_limit') or 0)
            heads = p.get('head') or {}
            facts = {}
            for name in p.get('names') or []:
                try:
                    path = inside(name)
                    st = os.stat(path)
                    if p.get('stat'):
                        facts[name] = {'size': st.st_size, 'mtime': st.st_mtime}
                        continue
                    whole, head, n, done = hashlib.sha1(), None, int(heads.get(name) or 0), 0
                    with open(path, 'rb') as f:
                        while True:
                            chunk = f.read(1 << 20)
                            if not chunk:
                                break
                            if n and head is None and done + len(chunk) >= n:
                                first = whole.copy()
                                first.update(chunk[:n - done])
                                head = first.hexdigest()
                            whole.update(chunk)
                            done += len(chunk)
                    fact = {'size': done, 'mtime': st.st_mtime, 'sha1': whole.hexdigest()}
                    if n:
                        fact['head'] = head
                    if limit and done <= limit:
                        with open(path, 'rb') as f:
                            data = f.read()
                        if b'\x00' not in data:
                            try:
                                fact['text'] = data.decode('utf-8')
                            except UnicodeDecodeError:
                                pass
                    facts[name] = fact
                except (OSError, ValueError) as e:
                    facts[name] = {'error': str(e), 'missing': isinstance(e, FileNotFoundError)}
            return {'facts': facts}

        if do == 'apply':
            done = changed = 0
            for step in p.get('steps') or []:
                op, src = step.get('op'), inside(step['from'])
                if op == 'remove':
                    if os.path.lexists(src):
                        os.remove(src)
                        changed += 1
                elif op in ('copy', 'move'):
                    dst = inside(step['to'])
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    if op == 'copy':
                        shutil.copy2(src, dst)
                    else:
                        os.replace(src, dst)
                    changed += 1
                elif op == 'restore':
                    # a file's own copy back under its name; where the name is still there the copy was a copy: it goes
                    dst = inside(step['to'])
                    if os.path.lexists(src):
                        if os.path.lexists(dst):
                            os.remove(src)
                        else:
                            os.replace(src, dst)
                        changed += 1
                elif op == 'aside':
                    # out of the repository, into a folder that keeps it (another disk allowed)
                    if os.path.lexists(src):
                        dst = inside(step['to'])
                        os.makedirs(os.path.dirname(dst), exist_ok=True)
                        shutil.move(src, dst)
                        changed += 1
                elif op == 'drop':
                    # a copy the other side gave, when the name itself is there
                    if os.path.lexists(src) and os.path.lexists(inside(step['to'])):
                        os.remove(src)
                        changed += 1
                else:
                    raise ValueError('unknown step: ' + str(op))
                done += 1
            return {'done': done, 'changed': changed}
    except Exception as e:                  # the caller reads one line: what went wrong, and where
        return {'error': type(e).__name__ + ': ' + str(e)}
    return {'error': 'nothing asked: ' + str(do)}


# A partial repository (a sync entry with "artifacts:"): only the artifacts its cRef patterns select travel. The
# rclone rules they give are kept beside the bisync listings (a bisync whose rules changed needs --resync), and
# PARTIAL.md in the host's copy says what it holds.
PARTIAL_NOTE = 'PARTIAL.md'
GLOB_CHARS = re.compile(r'([\[\]{}\\])')        # escaped in a rule; * and ? are escaped too where a part is literal
UID_SUFFIX = re.compile(r'\s*,\s*[0-9a-fA-F]{16}\s*$')     # ",<UID>" ending a name (an alias may hold commas itself)

# A memory index has one line per memory, "- [Title](file.md) - hook": two sides that changed one index between two
# syncs are merged line by line per memory file, against the index both started from - a copy of each index kept
# after every good sync, beside the bisync listings (MEMORY_BASE)
INDEX_TARGET = re.compile(r'^\s*[-*]\s+\[[^\]]*\]\(([^)\s]+)\)')
MEMORY_BASE = 'memory-base'

# The verdict of a host's last sync, kept beside its bisync listings too: when it ran, SUCCESS or not, all its
# repositories or a part, and when the last full one succeeded - what a page reads to tell whether the host was synced
# after something happened there (the AI sessions page: a session started on it)
SYNC_RECORD = 'cmeta-sync.json'

# Columns of the fleet table (list); DOCKER and PODMAN = the client versions the probe saw ("-" = not
# installed, "(daemon down)" when the Docker client is there but no daemon answers, "(no access)" when the daemon's
# socket is there and the login may not use it)
LIST_COLUMNS = ['HOST', 'TYPE', 'MACHINE', 'STATUS', 'OS', 'SUDO', 'DOCKER', 'PODMAN', 'CMETA', 'AOPS', 'PYTHON', 'PROBED',
                'SYNCED']

# The cMeta AOPS repository (ctuninglabs@cmeta-aops), known by the UID in its _cmr.yaml "artifact:" -
# its folder name differs between hosts (cTuningLabs@cmeta-aops on the Mac); the name is the fallback
# for a state.yaml probed before the artifact id was recorded.
AOPS_REPO_UID = '3cb4ee4f444048f6'
AOPS_REPO_NAME = 'cmeta-aops'


def windows_here():
    """Whether this machine runs Windows: a command line then goes through cmd.exe to ssh.exe (its own quoting rules)."""
    return os.name == 'nt'


# GNU Screen as cMeta sets it up on a host (the newest copy found there; any version)
# X11 inside Screen: the display of the login that attaches, written for the windows (see _screen_command)
SCREEN_DISPLAY_HOOK = '[ -f ~/.cmeta-screen-display ] && . ~/.cmeta-screen-display'
SCREEN_DISPLAY_SAVE = 'if [ -n "$DISPLAY" ]; then printf "export DISPLAY=%q\\n" "$DISPLAY" > ~/.cmeta-screen-display; if [ -n "$XAUTHORITY" ]; then printf "export XAUTHORITY=%q\\n" "$XAUTHORITY" >> ~/.cmeta-screen-display; fi; fi; '
SCREEN_TOOL = 'cx tool run screen,05d0264fd24b40f6'

# The limit of a query to a session (-Q, -ls): Screen 5.0 answers -Q through the attached display and waits while that
# terminal is not read (a connection that died silently) - the query is stopped and nothing is listed
SCREEN_QUERY_TIMEOUT = '--timeout=10'

# One session of "screen -ls" (any version): "<pid>.<name>" then parenthesised fields - a start time (Screen 4.x of
# the distributions), the state (Attached, Detached, Multi, attached, Dead ???)
SCREEN_SESSION = re.compile(r'^\s*(\d+)\.(\S+)\s+(\(.*)$')


def parse_screens(text):
    """
    The sessions in the output of the screens script of "cx host screens": "@@ls" and Screen's own listing, then for
    each session "@@windows <pid>.<name>" and its window list (empty where -Q is missing: Screen before 4.2). No
    Screen on the host, no session, a login message: [].

    Returns:
        list: [{'id', 'name', 'pid', 'state', 'started', 'windows'}] in the listing's order.
    """
    sessions, current, section = [], None, None
    for line in text.splitlines():
        if line.startswith('@@ls'):
            section = 'ls'
            continue
        if line.startswith('@@windows '):
            key = line[len('@@windows '):].strip()
            current = next((s for s in sessions if s['id'] == key), None)
            section = 'windows'
            continue
        if section == 'ls':
            m = SCREEN_SESSION.match(line)
            if not m:
                continue
            fields = re.findall(r'\(([^()]*)\)', m.group(3))
            state = next((f for f in reversed(fields) if re.search(r'attached|detached|dead', f, re.I)), '')
            started = next((f for f in fields if f != state), '')
            sessions.append({'id': f'{m.group(1)}.{m.group(2)}', 'name': m.group(2), 'pid': int(m.group(1)),
                             'state': state.lower(), 'started': started, 'windows': ''})
        elif section == 'windows' and current is not None and line.strip():
            current['windows'] = (current['windows'] + '  ' + line.strip()).strip()
    return sessions


# The script "cx host screens" runs on a POSIX host: Screen's listing, then the windows of each session (-Q, where the
# Screen has it - an older one answers with its usage and exit 1, so nothing is kept); nothing is installed. A host
# without cMeta (a testbed's frontend, where only the system's Screen is - the sessions the AI sessions page starts
# there): that Screen, with the same 10 s limit where "timeout" is; neither: said, not "no screens" (2026-12-06: a
# session started on a testbed's frontend was listed as none - "cx: command not found" read as an empty listing)
SCREENS_SCRIPT = f'''if command -v cx > /dev/null 2>&1; then
    scr() {{ {SCREEN_TOOL} --con- --skip_install -q {SCREEN_QUERY_TIMEOUT} -- "$@"; }}
elif command -v screen > /dev/null 2>&1; then
    if command -v timeout > /dev/null 2>&1; then scr() {{ timeout 10 screen "$@"; }}; else scr() {{ screen "$@"; }}; fi
else
    echo "cMeta notice: neither cMeta nor GNU Screen on this host - no sessions can be listed!" >&2; exit 2
fi
out=$(scr -ls 2>&1)
printf '%s\\n' '@@ls' "$out"
for s in $(printf '%s\\n' "$out" | sed -n 's/^[[:space:]]*\\([0-9][0-9]*\\.[^[:space:]]*\\)[[:space:]].*/\\1/p'); do
    printf '@@windows %s\\n' "$s"
    if w=$(scr -S "$s" -Q windows 2>/dev/null); then printf '%s\\n' "$w"; fi
done
'''


def ssh_banner_status(addr, port, timeout):
    """
    up | down | refused | no banner | blocked here: the port accepts a connection AND the server sends its
    identification line ("SSH-2.0-..."), which an sshd sends first, at once. A port that accepts and then closes without
    it (a wedged sshd, OpenSSH 9.8+ refusing a penalised source) is "refused"; silence within the timeout is "no banner":
    neither can run a command, and "up" from the TCP accept alone misled (a VM, 2026-10-25: up in the table, every ssh
    reset). "blocked here": THIS machine refused the socket (WinError 10013 - a local firewall, or a VPN that lets only
    chosen programs out): it says nothing about the host.
    """
    try:
        with socket.create_connection((addr, port), timeout=timeout) as s:
            s.settimeout(timeout)
            try:
                data = s.recv(256)
            except socket.timeout:
                return 'no banner'
            except OSError:
                return 'refused'
            return 'up' if data.startswith(b'SSH-') else ('refused' if not data else 'no banner')
    except PermissionError:
        return 'blocked here'
    except OSError:
        return 'down'


def site_label(url):
    """
    The name of a public URL in the tables: its host and the folders before its file, so that the URLs of one site
    tell apart (the user, 2026-10-29) - https://example.org/wiki/index.php/Main_Page is example.org/wiki,
    https://example.org/cm/repo/ is example.org/cm/repo, https://example.org/healthz is example.org (a last part
    without "/" after it is a file or an endpoint, and so is any part with a dot).
    """
    u = urllib.parse.urlsplit(str(url))
    if not u.netloc:
        return str(url)
    folders = []
    parts = u.path.split('/')[1:]
    for i, part in enumerate(parts):
        if '.' in part or i == len(parts) - 1:
            break
        if part:
            folders.append(part)
    return '/'.join([u.netloc] + folders)


def clixml_text(text):
    """
    PowerShell's "#< CLIXML" blocks as plain text: started with -EncodedCommand (every command and script cx sends to
    a PowerShell host) and without a console, PowerShell writes its error, warning and progress records to stderr as
    serialized XML, unreadable in an error line (seen 2026-10-29). The text of each record stays, progress goes, any
    other text is kept as it is; no switch of powershell.exe turns this off.
    """
    if not text or '#< CLIXML' not in text:
        return text
    import html
    out = []
    for line in text.splitlines():
        if line.strip() == '#< CLIXML':
            continue
        if not line.startswith('<Objs '):
            out.append(line)
            continue
        records = ''
        for kind, body in re.findall(r'<S S="(\w+)">(.*?)</S>', line):
            body = re.sub(r'_x([0-9A-Fa-f]{4})_', lambda m: chr(int(m.group(1), 16)), html.unescape(body))
            records += ('WARNING: ' if kind.lower() == 'warning' else '') + body
        out += records.splitlines()
    return '\n'.join(out) + ('\n' if out else '')


def screens_script(quit=None):
    """The screens script, with the session `quit` (a validated screen name) ended before the listing: "@@quit <rc>"
    says whether Screen found it (0) - its shell and whatever ran in it end with it."""
    if not quit:
        return SCREENS_SCRIPT
    head, body = SCREENS_SCRIPT.split('\n', 1)
    return head + f'\nscr -S {shlex.quote(quit)} -X quit >/dev/null 2>&1; printf \'@@quit %s\\n\' "$?"\n' + body


def screen_name(value, default='cx-host'):
    """Bare and explicitly empty flags select the default; omission leaves the ordinary shell."""
    if value is None or value is False or str(value).strip().lower() in ('false', 'no', 'off', '0'):
        return ''
    name = default if value is True or str(value).strip().lower() in ('', 'true', 'yes', 'on', '1') else str(value).strip()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', name):
        raise ValueError('screen name must be 1-64 letters, digits, underscores or hyphens, starting with a letter or digit')
    return name


def account_name(value):
    """The account of --as=<account>: '' when the flag is not given; a name a POSIX system takes for a user, and
    nothing that a shell reads (it travels inside command lines)."""
    if value is None or value is False:
        return ''
    name = '' if value is True else str(value).strip()
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]{0,63}', name):
        raise ValueError('--as takes the name of an account of the host (letters, digits, "_", "." or "-", starting with a '
                         'letter or "_"): cx host ssh <host> --as=<account>')
    return name


# What a host runs to check the servers its projects declare (server: url): its ordinary Python, the standard
# library alone, every server at once. A redirect is not followed and no proxy is used. A server that answers
# over https with a certificate of its own names that certificate (server: ca: <file on the host>): the check
# then trusts that file, and nothing else, for that server. A file that cannot be read as a certificate is said
# ("ca file unreadable"), not passed over; for an http address the file is not read.
PROJECT_CHECK = '''import concurrent.futures, datetime, json, os, ssl, urllib.request, urllib.error
servers = json.loads(SERVERS)
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs): return None
def check(item):
    name, cfg = item
    url = cfg.get('url')
    result = {'url': url, 'checked_at': datetime.datetime.now(datetime.timezone.utc).isoformat()}
    if not url: return name, dict(result, status='not configured')
    handlers = [urllib.request.ProxyHandler({}), NoRedirect()]
    if cfg.get('ca') and str(url).lower().startswith('https:'):
        try: handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=os.path.expanduser(str(cfg['ca'])))))
        except (OSError, ssl.SSLError): return name, dict(result, status='ca file unreadable')
    opener = urllib.request.build_opener(*handlers)
    try:
        try:
            with opener.open(url, timeout=TIMEOUT) as response: status = response.status
        except urllib.error.HTTPError as error: status = error.code
        expected = cfg.get('expected_status')
        if isinstance(expected, int): expected = [expected]
        ok = status in expected if expected is not None else 200 <= status < 400
        result.update(status='up' if ok else 'unhealthy', http_status=status)
    except Exception as error:
        result.update(status='timeout' if isinstance(getattr(error, 'reason', error), TimeoutError) else 'down')
    return name, result
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
    print(json.dumps(dict(pool.map(check, servers.items()))))
'''


def project_check_code(servers, timeout):
    """The check of PROJECT_CHECK for these servers ({name: its server block}) with this time limit in seconds."""
    return PROJECT_CHECK.replace('SERVERS', repr(json.dumps(servers))).replace('TIMEOUT', repr(float(timeout)))


def declared_project_states(saved, desc):
    """The saved states of the projects the host still declares: a project taken out of _desc.yaml leaves
    state.yaml at the next probe of the host (before 2026-10-16 its last state stayed there for ever)."""
    declared = (desc or {}).get('projects') or {}
    return {name: st for name, st in ((saved or {}).get('projects') or {}).items() if name in declared}


def system_id_of(raw):
    """The hash recorded as system_id: the first 16 hex digits of sha256(the OS's own id, stripped, lowercase) -
    the same as probe.sh and probe.ps1 print; '' for no id. The raw id itself is never written anywhere."""
    raw = str(raw or '').strip().lower()
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16] if raw else ''


_LOCAL_SYSTEM_ID = None


def local_system_id():
    """
    The system_id of the OS this process runs on (cached): Linux /etc/machine-id (else /var/lib/dbus/machine-id),
    the macOS IOPlatformUUID, the Windows MachineGuid; '' when there is none (a container without a machine-id).
    It stays across reboots and renames of the machine - a hostname does not (a Mac: Mac, Alices-Mac,
    Mac-2, Mac.lan) - and it is one per OS installation (a WSL distro has its own).
    """
    global _LOCAL_SYSTEM_ID
    if _LOCAL_SYSTEM_ID is not None:
        return _LOCAL_SYSTEM_ID

    raw = ''
    try:
        if sys.platform == 'win32':
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Cryptography', 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
                raw = str(winreg.QueryValueEx(key, 'MachineGuid')[0])
        elif sys.platform == 'darwin':
            out = subprocess.run(['ioreg', '-rd1', '-c', 'IOPlatformExpertDevice'], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20).stdout
            m = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', out.decode('utf-8', errors='replace'))
            raw = m.group(1) if m else ''
        else:
            for p in ('/etc/machine-id', '/var/lib/dbus/machine-id'):
                if os.path.isfile(p):
                    with open(p, encoding='utf-8', errors='replace') as f:
                        raw = f.read().strip()
                    if raw:
                        break
    except Exception:
        raw = ''

    _LOCAL_SYSTEM_ID = system_id_of(raw)
    return _LOCAL_SYSTEM_ID


# The source of the functions a host's own Python runs, read once when this file is loaded: a sync that started
# with one version of this file never sends a host a later one (the file replaced by an upgrade while a run is under
# way - inspect reads a changed file again, and the lines of a function move).
_HOST_SOURCE = {}
try:
    import inspect as _inspect
    for _function in (_sync_leftovers, _sync_side):
        _HOST_SOURCE[_function.__name__] = _inspect.getsource(_function)
except (OSError, TypeError):
    pass


def _host_source(function):
    """The source of a function of this file for a host's Python: as it was when this file was loaded."""
    if function.__name__ not in _HOST_SOURCE:
        import inspect
        _HOST_SOURCE[function.__name__] = inspect.getsource(function)
    return _HOST_SOURCE[function.__name__]


# cMeta's tools of the container engines, and the programs they found here (a quoted path, or the name when none)
ENGINE_TOOLS = {'docker': 'docker,fd2bb541ed094b7a', 'podman': 'podman,aeb171c7e6574f88'}
ENGINE_EXE = {}

# A path inside a container that another machine carries rides in one command line that two shells read (this
# machine's, inside double quotes; the carrier's, inside single quotes): one of them would read these characters
CARRIED_PATH_REFUSED = '"\'^%$`\n\r'


class Category(InitCategory):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path=__file__, **kwargs)
        self._key_cache = {}
        self._host_cache = {}
        self._adb_batch = None        # {parent alias (None = here): (devices, reason)} while _status_all runs
        self._usb_batch = None        # the same for the USB listing of a parent (usb hosts)
        self._jump_memo = None        # the status of each jump host, asked once while _status_all runs
        self._gate_dir = None         # the folder of the state artifact of the gates (GATE_STATE), found once
        self._adb_locks = {}
        self._adb_lock = threading.Lock()

    ############################################################
    # Commands
    ############################################################

    ############################################################
    def list_(
        self,
        ctx,
        arg1=None,          # host alias, UID or wildcard (default: all)
        tags=None,          # only hosts with these tags (comma-separated, "-tag" excludes)
        machine=None,       # only the hosts of this machine (alias)
        type=None,          # only this type: ssh, wsl, docker, adb, ios, usb
        status=False,       # check liveness (a TCP probe per ssh host, wsl -l, docker inspect, adb devices, a USB listing)
        active=False,       # like --status, and keep only the hosts that are up (or here)
        details=False,      # with --status: what each parent of a moving device answered, under the row
        d=False,            # same as --details
        sort=None,          # accepted for compatibility with the base command
        skip_uids=False,    # accepted for compatibility with the base command
        project=None,      # one named project; omitted: global environment with project sub-rows
        made=False,         # only the instances cMeta made (get-host--docker: made_from in their _desc.yaml)
    ):
        """
        The fleet as a table: host, type, machine, (status), OS, sudo, the Docker and Podman clients
        ("-" = not installed, "(daemon down)" = a Docker client without a running daemon), the cMeta
        engine version, the cMeta AOPS version (the repository ctuninglabs@cmeta-aops; "none" when the
        host has no AOPS) and the date of the last probe.

            cx host ls
            cx host ls --tags=ubuntu
            cx host ls --machine=my-pc
            cx host ls --active                      # only what answers right now
            cx host ls --made --status               # the instances cMeta made (docker, podman), up or stopped

        OS, cMeta and AOPS come from state.yaml, written by "cx host probe" - "-" means never probed.
        """

        con = ctx['control'].get('con', False)

        r = self._select(ctx, arg1, tags, machine, type, project=project)
        if self.cm.catch_error(r): return r
        hosts = r['hosts']
        if made:
            hosts = [h for h in hosts if h['desc'].get('made_from')]

        want_status = status or active
        if want_status:
            public = threading.Thread(target=self._public_status_all, args=(hosts,), daemon=True)   # as in status
            public.start()
            self._status_all(ctx, hosts)
            self._project_status_all(ctx, hosts)
            public.join()
            if active:
                hosts = [h for h in hosts if h['status'] in ('up', 'here')]

        rows = []
        for h in hosts:
            rows.append(self._row(h, want_status))

        if con:
            show_status = want_status or any(self._retired(h) for h in hosts)
            cols = LIST_COLUMNS if show_status else [c for c in LIST_COLUMNS if c != 'STATUS']
            show = bool(details) or bool(d)
            self._print_table(cols, rows, details=self._status_details(hosts) if want_status and show else None,
                              projects=self._project_details(hosts, cols))
            if not hosts:
                print('no hosts' + (' match' if (arg1 or tags or machine or type or active) else ' yet - add one with "cx host add <repo>:<alias>" and write its _desc.yaml'))

        return {'return': 0, 'hosts': rows}

    ############################################################
    def status_(
        self,
        ctx,
        arg1=None,          # host alias, UID or wildcard (default: all)
        tags=None,          # only hosts with these tags
        machine=None,       # only the hosts of this machine
        type=None,          # only this type
        timeout=DEFAULT_STATUS_TIMEOUT,          # seconds per TCP probe (an ssh host)
        cmd_timeout=DEFAULT_STATUS_CMD_TIMEOUT,  # seconds per check that runs a command (adb devices, a USB listing, docker inspect, wsl -l), ssh included
        public_timeout=DEFAULT_PUBLIC_TIMEOUT,   # seconds a public URL of a server may take to answer from here (a busy site answers in seconds)
        details=False,      # add the time every check took, and what each parent of a moving device answered
        d=False,            # same as --details
        project=None,      # check only this project's server below each selected host
        made=False,         # only the instances cMeta made (get-host--docker: made_from in their _desc.yaml)
    ):
        """
        Is each host reachable right now? "here" = this machine, "up"/"down" for the rest,
        "missing" for a container or distro that does not exist (yet), "via X down" when the parent is off,
        "timeout" when a check did not answer within --cmd_timeout. A device that moves between machines
        is "up" with "via <parent>" in ADDRESS, or "down" when no parent sees it. One line per host;
        -d adds a TIME column and, under a moving device, what each parent answered and how long it took.
        The public URLs of a project's server are checked from this machine, at the same time as the hosts: each
        "works" or says why not ("timeout" when it did not answer within --public_timeout seconds), and one that
        took more than 3 seconds says so beside it ("slow: 4.2 s").

            cx host status
            cx host status lab-laptop-ubuntu
            cx host status -d                      # the time every check took, and what each parent of a moving device said
            cx host status --cmd_timeout=120       # a thorough check of hosts that are slow to answer
            cx host status --public_timeout=30     # wait longer for the public URLs of a site under load

        All hosts are checked at once, and so are the candidate parents of a moving device; the table
        appears when the slowest check answers or times out. A cold fleet (peers asleep, adb servers not
        started, caches cold) answers in tens of seconds the first time and in a few seconds after that.
        """

        con = ctx['control'].get('con', False)
        verbose = bool(details) or bool(d)       # not the global -v: CMETA_VERBOSE is set in the user's environment

        r = self._select(ctx, arg1, tags, machine, type, project=project)
        if self.cm.catch_error(r): return r
        hosts = r['hosts']
        if made:
            hosts = [h for h in hosts if h['desc'].get('made_from')]

        # the public URLs are checked from this machine and need nothing of the checks of the hosts: at the same time,
        # so their longer limit adds no time to the whole check
        public = threading.Thread(target=self._public_status_all, args=(hosts,), kwargs={'timeout': int(public_timeout)},
                                  daemon=True)
        public.start()
        self._status_all(ctx, hosts, timeout=int(timeout), cmd_timeout=int(cmd_timeout))
        self._project_status_all(ctx, hosts, timeout=int(timeout), cmd_timeout=int(cmd_timeout))
        public.join()

        # this machine's versions: a sync or an upgrade through cx host probes its host again afterwards, but none ever
        # runs on the machine that runs them - its saved probe went stale (the user, 2026-11-19: "only this laptop still
        # shows outdated cmeta and cmeta-aops"). Probed again here (locally, a few seconds) only when what is installed
        # differs from what it recorded.
        for h in hosts:
            if h.get('status') == 'here' and self._here_versions_changed(h):
                self._refresh_state(ctx, h, con)

        rows = [self._row(h, True) for h in hosts]
        if con:
            columns = ['HOST', 'TYPE', 'OS', 'STATUS', 'ADDRESS'] + (['TIME'] if verbose else [])
            table = []
            for h in hosts:
                line = [h['alias'], h['type'], self._os_short(h), h['status'], self._address_text(h)]
                if verbose:
                    line.append(f'{h.get("status_time", 0):.1f}s')
                table.append(line)
            details = self._status_details(hosts) if verbose else {}
            for h in hosts:
                if h.get('why'):
                    details.setdefault(h['alias'], []).append('why: ' + h['why'])
            self._print_table(columns, table, details=details or None, projects=self._project_details(hosts, columns))

        return {'return': 0, 'hosts': rows}

    ############################################################
    def probe_(
        self,
        ctx,
        arg1=None,          # host alias, UID or wildcard (default: all)
        tags=None,          # only hosts with these tags
        machine=None,       # only the hosts of this machine
        type=None,          # only this type
        timeout=DEFAULT_PROBE_TIMEOUT,    # seconds per host
        project=None,      # probe this environment; omitted: global and all declared projects
    ):
        """
        Ask every reachable host what it is (OS, kernel, GPU, Python, uv, cx, cMeta version and home,
        disk, every repository under <cMeta home>/repos with its git branch/commit and _cmr version)
        and write the answer to the host's state.yaml. Declared facts stay in _desc.yaml; state.yaml
        is observed only.

            cx host probe                    # the whole fleet, hosts that are down are skipped and reported
            cx host probe lab-mac-macos      # one host: being down is an error
        """

        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)

        r = self._select(ctx, arg1, tags, machine, type, project=project)
        if self.cm.catch_error(r): return r
        hosts = r['hosts']
        if not hosts:
            return self.cm.error(f'no host matches "{arg1}"' if arg1 else 'no hosts to probe')

        self._status_all(ctx, hosts)

        explicit = self._is_explicit(arg1, hosts)

        results = {}
        for h in hosts:
            alias = h['alias']
            if not self._usable(h):
                if explicit:
                    return self.cm.error(f'host "{alias}" is {h["status"]} - nothing to probe')
                results[alias] = {'skipped': h['status']}
                if con: print(f'{alias:32} skipped ({h["status"]})')
                continue

            t0 = time.monotonic()
            r = self._probe_one(ctx, h, int(timeout), verbose)
            if r['return'] > 0:
                if explicit: return r
                results[alias] = {'error': r['error']}
                if con: print(f'{alias:32} ERROR: {r["error"]}')
                continue

            st = r['state']
            if not project:
                for name, declared in (h['desc'].get('projects') or {}).items():
                    if not (declared or {}).get('venv'):
                        continue        # a server of the host's global environment: probed with the host above
                    pr = self._project_host(h, name)
                    if pr['return'] > 0: return pr
                    pr = self._probe_one(ctx, pr['host'], int(timeout), verbose)
                    if pr['return'] > 0: return pr
                st = self._read_yaml(os.path.join(h['path'], STATE_FILE))
                h['state'] = st
            results[alias] = st
            if con and h['type'] == 'usb':
                u = st.get('usb') or {}
                print(f'{alias:32} USB {usb_text(u)}  {u.get("name") or "-"}'
                      + (f'  via {st["probed_via"]}' if st.get('probed_via') else '') + f'  ({time.monotonic() - t0:.1f}s)')
            elif con:
                repos = st.get('repos', {})
                print(f'{alias:32} {st.get("os", "?"):28} cMeta {st.get("cmeta_version") or "-":9} '
                      f'aops {st.get("aops_version") or "-":8} python {st.get("cmeta_python") or "-":8} '
                      f'{len(repos)} repos  ({time.monotonic() - t0:.1f}s)')

        return {'return': 0, 'probed': results}

    ############################################################
    def connect_(self, ctx, arg1=None, endpoint=None, serial=None, pair: bool = False,
                 pairing_endpoint=None, keepalive: bool = False, period=10, duration=0,
                 timeout=15, instructions: bool = False, stop: bool = False, check: bool = False):
        """Connect an Android fleet host over Wi-Fi, optionally pair or keep reconnecting; or open the one shared
        connection of an ssh host whose record says "access: share" (a gateway that asks for an approval at every
        login).

        cx host connect <watch> --pair       # adb asks for the watch PIN in this terminal
        cx host connect <watch> --endpoint=IP:port
        cx host connect <watch> --keepalive  # foreground loop; stop with Ctrl+C
        cx host connect <ssh host>           # access: share - approve once, keep the window open
        cx host connect <ssh host> --check   # is it open?
        cx host connect <ssh host> --stop    # close it

        Runs on this host's declared local ADB controller. Pairing credentials stay with
        adb; observed device identity and connection endpoint live in the host state.
        """
        if not arg1: return self.cm.error('which Android host? cx host connect <host>')
        r = self._get_host(ctx, arg1)
        if self.cm.catch_error(r): return r
        h = r['host']
        if h['type'] == 'ssh' and self._shared(h):
            return self._share_connect(h, stop=stop, check=check, con=ctx['control'].get('con', True))
        if h['type'] != 'adb': return self.cm.error('connect supports adb hosts and ssh hosts with access: share')
        parents = h.get('via_list') or []
        if parents:
            local_parent = False
            for alias in parents:
                r = self._get_host(ctx, alias)
                if r.get('return') == 0 and self._here(r['host']):
                    local_parent = True
                    break
            if not local_parent:
                return self.cm.error('run connect on a declared ADB controller: ' + ', '.join(parents))
        # A shallow copy: the task run sets the top-level keys of the context it is given (its category among them),
        # and a later host lookup of the same call with the caller's context then searched the task category ('host
        # "<watch>" not found', 2026-11-02); the nested dicts stay shared, as the task framework expects
        r = self.cm.access({'category': self.cmeta['uses_categories']['task'], 'command': 'run',
                            'arg1': self.cmeta['uses_artifacts']['task::keep-adb-connection-alive'],
                            'ctx': dict(ctx), 'host': h['alias'] + ',' + h['uid'], 'ip': endpoint,
                            'serial': serial or '', 'once': not keepalive, 'pair': pair,
                            'pairing_endpoint': pairing_endpoint or '', 'period': period,
                            'duration': duration, 'timeout': timeout, 'instructions': instructions})
        self._host_cache.pop(h['alias'], None)
        return r

    ############################################################
    def run_(
        self,
        ctx,
        arg1=None,          # host alias (or the command, when --tags/--machine/--type/--all select the hosts)
        arg2=None,          # the command to run there (quote it)
        tags=None,          # run on every host with these tags
        machine=None,       # run on every host of this machine
        type=None,          # run on every host of this type
        all=False,          # run on every host
        script=None,        # a local script file sent to the host's shell on stdin instead of a command
        timeout=None,       # seconds
        capture=False,      # return the output instead of streaming it to the terminal
        raw=False,          # do not wrap the command in the host's shell (ssh/docker: as given)
        interactive=False,  # a terminal for the command (ssh -t / docker exec -it): it can ask questions; needs a terminal here
        project=None,      # named environment; omitted: the host's global environment
        unparsed=None,      # the command as the words after "--" (cx host run <host> -- <command>)
        screen=None,        # keep the command in GNU Screen; bare: cx-host, or --screen=<name>
        screen_title=None,  # title of a new screen window (task delegation supplies its project)
        **more,             # as: run it as another account of the host (--as=<account>); the login user becomes it
    ):
        """
        Run a command on a host (or on a selection of hosts), through its driver: locally when the host
        is this machine, else ssh / wsl.exe / docker exec / adb shell, wrapped in the host's login shell.

            cx host run lab-laptop-ubuntu "cx --version"
            cx host run lab-laptop-ubuntu -- ls -la /tmp        # the words after "--", cMeta parses none of them
            cx host run --tags=ubuntu "uname -a"
            cx host run lab-thinkpad-ubuntu --script=check.sh
            cx host run lab-thinkpad-ubuntu "cx task run test-python" --interactive   # a terminal there: the command can ask
            cx host run lab-server-ubuntu "id -un" --as=site-runner   # as another account there (the login user's sudo)

        --as=<account>: the command (or the --script) runs as another account of the host, from that account's home.
        An ssh host: the login user becomes it with sudo, as an administrator does by hand - without a terminal sudo
        asks nothing (sudo -n): where it would ask for a password the command fails and says so; with --interactive
        it may ask. A WSL distro and a container take the account themselves (wsl.exe --user, exec -u). Not with
        --screen, --project or --raw.

        The command is passed through the local shell, then ssh, then the remote shell: keep it simple,
        and put anything with quotes of its own in a script (--script). After "--" the words are joined
        with spaces; a word that holds a space gets double quotes (one word for bash and PowerShell alike).
        """

        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)

        try:
            screen = screen_name(screen)
        except ValueError as e:
            return self.cm.error(str(e))
        try:
            account = account_name(more.get('as'))
        except ValueError as e:
            return self.cm.error(str(e))
        if account and (screen or project or raw):
            return self.cm.error('--as is not taken together with --screen, --project or --raw')
        if screen:
            if capture or script or timeout or raw or bool(tags or machine or type or all):
                return self.cm.error('--screen needs one interactive host, without --capture, --script, --timeout or --raw')
            if not self._screen_terminal():
                return self.cm.error('--screen needs a terminal here; use --on_detach for an unattended task')
            interactive = True

        # The words after "--" are the command (not with a command given as an argument too)
        if unparsed:
            if arg2 is not None or (bool(tags or machine or type or all) and arg1 is not None):
                return self.cm.error('the command is given twice: as an argument and after "--" - keep one')

            words = [str(w) for w in unparsed]
            arg2 = ' '.join(f'"{w}"' if (any(c.isspace() for c in w) and '"' not in w) else w for w in words)

            if bool(tags or machine or type or all):
                arg1, arg2 = arg2, None

        selection = bool(tags or machine or type or all)
        if selection and arg2 is None:
            cmd, arg1 = arg1, None
        else:
            cmd = arg2

        if not cmd and not script:
            return self.cm.error('nothing to run: cx host run <host> "<command>" (or --script=<file>)')
        if not selection and not arg1:
            return self.cm.error('no host given: cx host run <host> "<command>", or select hosts with --tags/--machine/--type/--all')
        if interactive and (capture or script):
            return self.cm.error('--interactive gives the command a terminal: not with --capture or --script')

        r = self._select(ctx, arg1, tags, machine, type, project=project)
        if self.cm.catch_error(r): return r
        hosts = r['hosts']
        if not hosts:
            return self.cm.error(f'no host matches "{arg1}"' if arg1 else 'no hosts match the selection')

        stdin_file = None
        if script:
            if not os.path.isfile(script):
                return self.cm.error(f'script not found: {script}')
            stdin_file = os.path.abspath(script)

        outputs = {}
        failed = 0
        for h in hosts:
            host_cmd = cmd
            sudo_to = None
            if account:
                r = self._as_account(h, account, None if stdin_file else host_cmd, interactive=bool(interactive),
                                     script=bool(stdin_file))
                if self.cm.catch_error(r): return r
                h, sudo_to = r['host'], r['sudo_to']
                if not stdin_file:
                    host_cmd = r['cmd']
            if screen:
                r = self._screen_command(h, host_cmd, screen, screen_title, ctx['control'].get('quiet', False))
                if self.cm.catch_error(r): return r
                host_cmd = r['cmd']
            if stdin_file:
                r = self._cmd_stdin(ctx, h, stdin_file, account=sudo_to)
            else:
                r = self._cmd_run(ctx, h, host_cmd, raw=raw, interactive=bool(interactive))
            if self.cm.catch_error(r): return r

            if con and (len(hosts) > 1 or verbose):
                print('')
                print(f'=== {h["alias"]} ({self._address_text(h)})')

            rr = self._run_local(r['cmd'], capture=capture, timeout=timeout, con=con, verbose=verbose)
            outputs[h['alias']] = {'returncode': rr.get('returncode'), 'stdout': rr.get('stdout', ''),
                                   'stderr': rr.get('stderr', '')}
            if rr.get('returncode', 0) != 0:
                failed += 1
                if con:
                    print(f'{h["alias"]}: exit code {rr.get("returncode")}' +
                          (f' - {rr.get("stderr", "").strip()}' if capture and rr.get('stderr') else ''))

        if con and capture:
            for alias, o in outputs.items():
                if len(hosts) > 1:
                    print(f'=== {alias}')
                print(o['stdout'].rstrip())

        if failed and len(hosts) == 1:
            o = outputs[hosts[0]['alias']]
            return {'return': 1, 'error': f'command failed on {hosts[0]["alias"]} (exit code {o["returncode"]})',
                    'outputs': outputs}

        return {'return': 0, 'outputs': outputs, 'failed': failed}

    ############################################################
    def ssh_(
        self,
        ctx,
        arg1=None,          # host alias
        x11=False,          # ssh -Y: X11 forwarding (or "access: x11: true" in the host's _desc.yaml); on Windows DISPLAY=localhost:0.0 unless set
        forward=None,       # ssh -L: local ports to forward to the host, e.g. --forward=1455 or --forward=8080:80,5000
        dry_run=False,      # print the command instead of opening the shell
        screen=None,        # persistent GNU Screen shell: bare = cx-host, or --screen=<name>
        **more,             # as: a shell of another account of the host (--as=<account>); the login user becomes it
    ):
        """
        Open an interactive shell on a host: ssh, wsl.exe -d, docker exec -it, adb shell.

            cx host ssh lab-mac-macos                    (also: cx host shell / login)
            cx host ssh lab-thinkpad-ubuntu --x11       # a remote GUI program shows up here
            cx host ssh lab-thinkpad-ubuntu --forward=1455   # a login page the host serves on localhost:1455 opens in this browser
            cx host ssh lab-thinkpad-ubuntu --screen         # create/reconnect cx-host; SSH may disconnect
            cx host ssh lab-thinkpad-ubuntu --screen=work    # a separate shell; exit ends its last window
            cx host ssh lab-server-ubuntu --as=site-runner   # a login shell of ANOTHER account there

        --as=<account>: the shell of another account of the host - one that nobody signs in to from outside (it has
        no key and no password), as the account that runs a site. An ssh host: the host's login user becomes it with
        "sudo -iu <account>", as an administrator does by hand (sudo asks for a password here when the host wants
        one). A WSL distro and a container take the account themselves (wsl.exe --user, exec -u). Not with --screen.
        """

        con = ctx['control'].get('con', False)

        if not arg1:
            return self.cm.error('which host? cx host ssh <host>')

        try:
            account = account_name(more.get('as'))
        except ValueError as e:
            return self.cm.error(str(e))
        if more.get('unparsed'):
            return self.cm.error('cx host ssh takes no words after "--": cx host run <host> -- <command> runs a command')

        r = self._get_host(ctx, arg1)
        if self.cm.catch_error(r): return r
        h = r['host']

        try:
            screen = screen_name(screen)
        except ValueError as e:
            return self.cm.error(str(e))
        if account and screen:
            return self.cm.error('--as and --screen are not taken together: cx host ssh <host> --as=<account>')
        cmd = None
        if screen:
            if not dry_run and not self._screen_terminal():
                return self.cm.error('--screen needs a terminal here')
            r = self._screen_command(h, None, screen, quiet=ctx['control'].get('quiet', False), x11=bool(x11))
            if self.cm.catch_error(r): return r
            cmd = r['cmd']

        if account:
            r = self._as_account(h, account, None, interactive=True)
            if self.cm.catch_error(r): return r
            h, cmd = r['host'], r['cmd']

        if x11 and os.name == 'nt' and not os.environ.get('DISPLAY'):
            # the Windows OpenSSH client forwards X11 only with DISPLAY set: the X server of the laptop (VcXsrv, X410)
            os.environ['DISPLAY'] = 'localhost:0.0'
            if con:
                print('cMeta info: DISPLAY=localhost:0.0 for the X11 forwarding (an X server must run here)')
        r = self._cmd_run(ctx, h, cmd, interactive=True, x11=bool(x11), forwards=self._csv(forward))
        if self.cm.catch_error(r): return r

        if r.get('here') and not screen and not account:
            if con: print(f'{h["alias"]} is this machine - opening a local shell')
            cmd = 'cmd.exe' if os.name == 'nt' else os.environ.get('SHELL', '/bin/sh')
        else:
            cmd = r['cmd']

        if dry_run:
            if con: print(cmd)
            return {'return': 0, 'cmd': cmd, 'dry_run': True}

        if con and ctx['control'].get('verbose', False):
            print(f'RUN: {cmd}')

        rc = subprocess.call(cmd, shell=True)
        return {'return': 1 if screen and rc != 0 else 0, 'returncode': rc}

    @staticmethod
    def _screen_terminal():
        try:
            return sys.stdin.isatty() and sys.stdout.isatty()
        except (AttributeError, ValueError):
            return False

    ############################################################
    def key_(
        self,
        ctx,
        arg1=None,          # host alias, or a reference <category>::<artifact>/<file>
    ):
        """
        The ssh key cx uses to reach a host, as THIS machine finds it, and the public key beside it: the host's
        "access: key" - a reference <category>::<artifact>/<file> into a private repository, found through the
        artifact when it is here, else through the copy a secret holds (cx secret which), else ~/.ssh - or a path.
        A reference in place of the host is resolved the same way. Prints paths, never a key. It is what
        "cx task run run-openssh --host=<host>" allows: a machine serves the fleet with the key the fleet reaches it with.

            cx host key lab-laptop-ubuntu
            cx host key my.keys::ssh-x/2026/id_ed25519
        """

        con = ctx['control'].get('con', False)

        ref = str(arg1 or '').strip()
        if not ref:
            return self.cm.error('cx host key <host> | <category>::<artifact>/<file>')

        # The declared key of the host, or the reference as given
        if '::' in ref:
            key = ref
        else:
            r = self._select(ctx, ref)
            if self.cm.catch_error(r): return r
            hosts = r['hosts']
            if len(hosts) != 1:
                return self.cm.error(f'no host matches "{ref}"' if not hosts else f'"{ref}" matches {len(hosts)} hosts')
            key = (hosts[0]['desc'].get('access') or {}).get('key')
            if not key:
                return self.cm.error(f'host {hosts[0]["alias"]} declares no access.key (ssh uses its default keys for it)')

        r = self._key_path(key)
        if self.cm.catch_error(r): return r
        path = r['path']
        public = path if path.endswith('.pub') else (path + '.pub' if os.path.isfile(path + '.pub') else None)

        if con:
            print(f'key: {path}')
            print(f'public key: {public or "none beside it"}')
        return {'return': 0, 'ref': str(key), 'path': path, 'public': public}

    ############################################################
    def screens_(
        self,
        ctx,
        arg1=None,          # host alias (or a selection: --tags / --machine / --type)
        tags=None,          # a selection by tags
        machine=None,       # the hosts of a machine
        type=None,          # ssh | wsl | docker
        project=None,       # a named environment of the host (its cx)
        quit=None,          # end the session of this name there first (screen -S <name> -X quit: its shell and the run in it), then list
    ):
        """
        The GNU Screen sessions on a host - the persistent terminals of "cx host ssh --screen" and "--on_screen", and
        any other screen of the host's user: name, state, start time where Screen gives it, the titles of the windows
        (a run-ai terminal shows its project; Screen 4.2+ answers -Q, an older one lists none). Read only: nothing is
        changed or installed on the host - no Screen there means no sessions. With --quit=<name> the session of that
        name is ended first (what runs in it dies with its shell), then what is left is listed.

            cx host screens lab-thinkpad-ubuntu
            cx host screens --tags=ubuntu
            cx host screens lab-thinkpad-ubuntu --quit=ai1
        """

        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)

        if not (arg1 or tags or machine or type):
            return self.cm.error('which host? cx host screens <host> (or --tags/--machine/--type)')
        if quit is not None:
            try:
                quit = screen_name(quit, default='')
            except ValueError as e:
                return self.cm.error(str(e))
            if not quit:
                return self.cm.error('--quit=<name>: which screen session?')

        r = self._select(ctx, arg1, tags, machine, type, project)
        if self.cm.catch_error(r): return r
        hosts = r['hosts']
        if not hosts:
            return self.cm.error(f'no host matches "{arg1}"' if arg1 else 'no hosts match')

        import tempfile
        script = os.path.join(tempfile.gettempdir(), f'cmeta-host-screens-{os.getpid()}.sh')
        with open(script, 'w', encoding='utf-8', newline='\n') as f:
            f.write(screens_script(quit))

        screens, errors, ended = {}, {}, {}
        try:
            for h in hosts:
                shell = self._shell(h).strip()
                if h['type'] == 'adb' or shell in ('powershell', 'pwsh', 'cmd', 'none', 'raw') or (self._here(h) and os.name == 'nt'):
                    errors[h['alias']] = 'not a POSIX host: no GNU Screen there'
                    continue
                r = self._cmd_stdin(ctx, h, script)
                if r['return'] > 0:
                    errors[h['alias']] = r['error']
                    continue
                rr = self._run_local(r['cmd'], capture=True, timeout=180, con=False, verbose=verbose)
                if rr.get('returncode') not in (0, None) and '@@ls' not in (rr.get('stdout') or ''):
                    errors[h['alias']] = (rr.get('stderr') or rr.get('stdout') or '').strip()[-300:] or f'exit code {rr.get("returncode")}'
                    continue
                screens[h['alias']] = parse_screens(rr.get('stdout') or '')
                if quit:
                    m = re.search(r'^@@quit (\d+)', rr.get('stdout') or '', re.M)
                    ended[h['alias']] = bool(m) and m.group(1) == '0'
        finally:
            try:
                os.remove(script)
            except OSError:
                pass

        if con:
            many = len(hosts) > 1
            for h in hosts:
                alias = h['alias']
                if quit and alias in ended:
                    print(f'{alias}: screen "{quit}" ' + ('ended' if ended[alias] else 'not found (nothing ended)'))
                if alias in errors:
                    print(f'{alias}: {errors[alias]}')
                elif not screens.get(alias):
                    print(f'{alias}: no screens')
                else:
                    if many:
                        print(f'=== {alias}')
                    rows = [('SCREEN', 'PID', 'STATE', 'STARTED', 'WINDOWS')] + \
                           [(s['name'], str(s['pid']), s['state'] or '-', s['started'] or '-', s['windows'] or '-') for s in screens[alias]]
                    widths = [max(len(row[i]) for row in rows) for i in range(4)]
                    for row in rows:
                        print('  '.join(row[i].ljust(widths[i]) for i in range(4)) + '  ' + row[4])

        if errors and len(hosts) == 1:
            return self.cm.error(f'{hosts[0]["alias"]}: {errors[hosts[0]["alias"]]}')
        result = {'return': 0, 'screens': screens, 'errors': errors}
        if quit:
            result['ended'] = ended
        return result

    def _screen_command(self, h, cmd, name, title=None, quiet=False, x11=False):
        """Screen owns the shell/command; reconnecting resumes it without sending another command."""
        shell = self._shell(h).strip()
        if h['type'] == 'adb' or shell in ('powershell', 'pwsh', 'cmd', 'none', 'raw') or (self._here(h) and os.name == 'nt'):
            return self.cm.error('--screen needs a POSIX host with GNU Screen (Linux/macOS, WSL or a container)')

        shell_words = shlex.split(shell)
        if cmd is not None:
            shell_words += ['-c', cmd]
        title = title or ('shell' if cmd is None else cmd)
        # X11: a window's shell keeps the DISPLAY of the login that made it, so a later login with --x11 could not
        # open a window from inside (2026-10-26). The attach writes the login's DISPLAY to ~/.cmeta-screen-display and
        # a window made by cMeta sources it at every prompt; an older window takes it with ". ~/.cmeta-screen-display".
        shell_words = ['env', 'PROMPT_COMMAND=' + SCREEN_DISPLAY_HOOK] + shell_words
        args = ['-S', name, '-d', '-R', '-t', title] + shell_words
        # Show the actual existing title (including a run-ai project), then let Screen attach or create.
        # The new title/command are ignored by Screen when a session already exists.
        # Any Screen works: -Q (Screen 4.2+) only lists the windows first - an older Screen answers it with its usage
        # and exit 1, so nothing is listed, and -S/-d/-R/-t work the same (checked with 4.00.03, 4.08, 4.09, 5.0).
        # The query asks the Screen the session runs with (cMeta's choice, never installed for it): the first one on
        # the PATH can be another (a Mac: Apple's 4.00.03 in /usr/bin before Homebrew's). It has a time limit: Screen
        # 5.0 answers -Q through the attached display, so a session still attached to a terminal nobody reads (a
        # connection that died silently, a closed laptop) would keep it waiting - then nothing is listed
        query = (f'if cmeta_screen_windows=$({SCREEN_TOOL} --con- --skip_install -q {SCREEN_QUERY_TIMEOUT} -- -S {shlex.quote(name)} -Q windows 2>/dev/null); '
                 'then printf \'%s\\n\' "$cmeta_screen_windows"; fi')
        launch = f'{SCREEN_TOOL} --con-' + (' -q' if quiet else '') + ' -- ' + ' '.join(shlex.quote(w) for w in args)
        message = f'cMeta info: screen "{name}" on {h["alias"]}; existing windows (if any):'
        if x11:
            message += ' (X11: a window made before today takes this login\'s display with: . ~/.cmeta-screen-display)'
        return {'return': 0, 'cmd': f'printf \'%s\\n\' {shlex.quote(message)}; {query}; {SCREEN_DISPLAY_SAVE}exec {launch}'}

    ############################################################
    def wait_(
        self,
        ctx,
        arg1=None,          # host alias (one host)
        until=None,         # the condition, a POSIX shell command run there: true (exit 0) ends the wait
        every=WAIT_EVERY,   # seconds between two tries there
        timeout=WAIT_TIMEOUT,  # seconds at most
        dry_run=False,      # print the script that would run there, run nothing
    ):
        """
        Wait on a host until a condition holds there - in one login: a loop runs on the host and tries the condition
        every --every seconds, instead of a login from here for every try (a watcher that logged in every 2 minutes
        through a testbed's access machine made 20 logins for one wait, 2026-12-06). A lost connection is tried again
        (each try a new login), at most WAIT_RETRIES times in a row; the time limit counts from the start here.

            cx host wait my-node --until="! pgrep -f ubuntu-release-upgrader" --every=60 --timeout=3600
            cx host wait my-node --until="grep -q 'BUILD EXIT' /tmp/build.log"

        The condition's output is not shown; "cMeta info: not yet" every few minutes keeps the connection busy. Exit 0
        when it held, 1 when the time was over or the host could not be reached. A host whose shell is PowerShell or cmd
        is refused (its loop is not written yet).
        """
        con = ctx['control'].get('con', False)
        if not arg1:
            return self.cm.error('no host given: cx host wait <host> --until="<shell condition>"')
        if not until or not str(until).strip():
            return self.cm.error('no condition: --until="<a shell command that exits 0 when the wait is over>"')
        try:
            every = max(1, int(every))
            timeout = max(1, int(timeout))
        except (TypeError, ValueError):
            return self.cm.error(f'--every and --timeout are seconds, not {every!r} / {timeout!r}')

        r = self._select(ctx, arg1, None, None, None)
        if self.cm.catch_error(r): return r
        hosts = r['hosts']
        if len(hosts) != 1:
            return self.cm.error(f'cx host wait takes one host: "{arg1}" matches {len(hosts)}')
        h = hosts[0]
        if h['type'] not in ('ssh', 'wsl', 'docker'):
            return self.cm.error(f'{h["alias"]}: cx host wait runs a POSIX shell loop - not on a host of type {h["type"]}')
        if self._shell(h).strip() in ('powershell', 'pwsh', 'cmd'):
            return self.cm.error(f'{h["alias"]}: cx host wait runs a POSIX shell loop - its shell is {self._shell(h)}')

        start = time.monotonic()
        lost = 0
        while True:
            left = int(timeout - (time.monotonic() - start))
            if left <= 0:
                return {'return': 1, 'error': f'{h["alias"]}: the condition did not hold within {timeout} s', 'held': False}
            script = self._wait_script(str(until), every, left)
            if dry_run:
                print(script)
                return {'return': 0, 'dry_run': True, 'script': script}
            path = os.path.join(tempfile.gettempdir(), f'cmeta-host-wait-{os.getpid()}-{uuid.uuid4().hex[:8]}.sh')
            with open(path, 'w', encoding='utf-8', newline='\n') as f:
                f.write(script)
            try:
                r = self._cmd_stdin(ctx, h, path)
                if self.cm.catch_error(r): return r
                rr = self._run_local(r['cmd'], capture=not con, timeout=left + 120, con=con)
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass
            rc = rr.get('returncode')
            if rc == 0:
                seconds = int(time.monotonic() - start)
                if con:
                    print(f'cMeta info: {h["alias"]}: the condition holds (after {seconds} s)')
                return {'return': 0, 'held': True, 'seconds': seconds}
            if rc == 3:
                return {'return': 1, 'error': f'{h["alias"]}: the condition did not hold within {timeout} s', 'held': False}
            # anything else: the connection was lost (ssh 255) or the host's shell did not run the loop
            lost += 1
            said = [x.strip() for x in str(rr.get('stderr') or '').splitlines() if x.strip()]
            why = said[-1] if said else f'exit code {rc}'
            if lost >= WAIT_RETRIES:
                return {'return': 1, 'error': f'{h["alias"]}: the wait lost its connection {lost} times in a row - {why}',
                        'held': False}
            if con:
                print(f'cMeta warning: {h["alias"]}: the wait lost its connection ({why}) - again in {every} s')
            time.sleep(min(every, max(1, int(timeout - (time.monotonic() - start)))))

    @staticmethod
    def _wait_script(until, every, timeout):
        """The loop cx host wait runs on the host (POSIX sh): exit 0 when the condition held, 3 when the time was over;
        a line every few minutes so that the connection is never idle for long."""
        return '\n'.join([
            '# cx host wait: the condition, tried every %d s for at most %d s, in this one login' % (every, timeout),
            'C=%s' % shlex.quote(until),
            'T0=$(date +%s); LAST=$T0',
            'while :; do',
            '  if sh -c "$C" > /dev/null 2>&1; then exit 0; fi',
            '  NOW=$(date +%s)',
            '  [ $((NOW - T0)) -ge %d ] && { echo "cMeta notice: the condition did not hold within %d s!" >&2; exit 3; }' % (timeout, timeout),
            '  if [ $((NOW - LAST)) -ge 240 ]; then echo "cMeta info: not yet ($((NOW - T0)) s)"; LAST=$NOW; fi',
            '  sleep %d' % every,
            'done',
            ''])

    ############################################################
    def restart_(
        self,
        ctx,
        arg1=None,          # host alias (one host)
        yes=False,          # do not ask (also implied by -q)
        wait=True,          # wait until the host answers again (--no-wait: return at once)
        timeout=600,        # seconds to wait for it
        skip_after=False,   # do not run the host's "commands: after_restart"
        skip_check=False,   # do not wait for the host's declared projects afterwards
        check_timeout=300,  # seconds to wait for every project's server and public URLs to answer
        dry_run=False,      # print what would run, restart nothing
    ):
        """
        Reboot a host - after a y/N question unless --yes or -q - then wait until it is back and run its
        "commands: after_restart" (servers to bring up). ssh hosts: "sudo -n shutdown -r now" (Windows:
        "shutdown /r /t 5"); a WSL distro: wsl -t + start; a container: docker restart; adb: adb reboot;
        or the host's own "commands: restart". A host with "projects" is checked like "cx host status" does - each
        server on the host, its public URLs from here - just before the restart and after it, until everything
        that answered before answers again or --check_timeout; one that does not makes the restart fail, a project
        that did not answer before (a server started on demand only) is only reported (--skip_check: no check).

            cx host restart lab-laptop-ubuntu
            cx host restart my-azure-vm-ubuntu --yes      # then its web server comes up again
            cx host restart my-pc-wsl2 --dry_run
        """

        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        verbose = ctx['control'].get('verbose', False)

        if not arg1:
            return self.cm.error('which host? cx host restart <host>')

        r = self._get_host(ctx, arg1)
        if self.cm.catch_error(r): return r
        h = r['host']
        alias = h['alias']
        t = h['type']
        acc = h['desc'].get('access') or {}
        cmds = h['desc'].get('commands') or {}
        if not isinstance(cmds, dict):
            return self.cm.error(f'host "{alias}": "commands" must be a mapping with up / down / restart / after_restart '
                                 f'(a bare list means a key line is missing or commented out)')

        h['status'] = self._status(ctx, h)
        if not self._usable(h):
            return self.cm.error(f'host "{alias}" is {h["status"]} - nothing to restart')

        # What restarts it
        here = h['status'] == 'here'
        local_cmd = None          # run on this machine as it is
        host_cmd = None           # run on the host through its driver
        if cmds.get('restart'):
            local_cmd = str(cmds['restart'])
        elif t == 'ssh':
            shell = self._shell(h).strip()
            host_cmd = 'shutdown /r /t 5' if shell in ('powershell', 'pwsh', 'cmd') else 'sudo -n shutdown -r now'
        elif t == 'wsl':
            distro = str(acc.get('distro') or '')
            local_cmd = f'wsl.exe -t {distro} && wsl.exe -d {distro} -- true' if distro else 'wsl.exe --shutdown && wsl.exe -- true'
        elif t == 'docker':
            local_cmd = f'{self._engine_word(ctx, h)} restart {acc.get("container") or alias}'
            if h.get('via'):
                r = self._get_host(ctx, h['via'])
                if r['return'] > 0: return r
                if not self._here(r['host']):
                    r = self._cmd_run(ctx, r['host'], local_cmd)
                    if r['return'] > 0: return r
                    local_cmd = r['cmd']
        elif t == 'adb':
            parent = None
            if len(h.get('via_list') or []) > 1:
                self._resolve_via(ctx, h)
            if h.get('via'):
                r = self._get_host(ctx, h['via'])
                if r['return'] > 0: return r
                if not self._here(r['host']):
                    parent = r['host']
            local_cmd = self._adb_cmd(parent, (f'-s {acc["serial"]} ' if acc.get('serial') else '') + 'reboot')
            if parent is not None:
                r = self._cmd_run(ctx, parent, local_cmd)
                if r['return'] > 0: return r
                local_cmd = r['cmd']
        elif t == 'ios':
            return self.cm.error(f'host "{alias}" is an iOS device: restart it from its own screen')
        elif t == 'usb':
            return self.cm.error(f'host "{alias}" is a USB device: it has no restart of its own - unplug it and plug it '
                                 f'in again, or reset it through its compute target')
        else:
            return self.cm.error(f'unknown type "{t}"')

        if host_cmd is not None:
            r = self._cmd_run(ctx, h, host_cmd)
            if self.cm.catch_error(r): return r
            local_cmd = r['cmd']

        after = cmds.get('after_restart') or []
        if isinstance(after, str): after = [after]

        if dry_run:
            if con:
                print(f'{alias}: would run  {local_cmd}')
                for c in after:
                    print(f'{alias}: then on the host  {c}')
            return {'return': 0, 'cmd': local_cmd, 'after_restart': after, 'dry_run': True}

        if not yes and not quiet:
            what = 'THIS machine' if here else self._address_text(h)
            try:
                answer = input(f'Restart {alias} ({what})' + (f' and then run {len(after)} command(s)' if after else '') + '? [y/N] ')
            except EOFError:
                answer = ''
            if answer.strip().lower() not in ('y', 'yes'):
                if con: print('cancelled')
                return {'return': 0, 'result': 'cancelled'}

        # What answers NOW must answer after the restart: the projects' checks as "cx host status" makes them. A
        # project that does not answer before (a server started on demand only, or one already broken) is reported
        # afterwards, not required (2026-10-29: a host's on-demand cserver would have failed every restart)
        required = None
        if (h['desc'].get('projects') or {}) and not skip_check and not skip_after and not here:
            self._project_status_all(ctx, [h])
            self._public_status_all([h])
            required = {k for k, s in self._project_checks(h).items()
                        if self._check_answers(k, s) or s == 'check failed' or str(s).startswith('host ')}

        # The boot an ssh host runs NOW: "back" below means a new boot answers, not the old one still answering while
        # it shuts down (2026-10-13: a VM took more than 20 s to drop ssh, "back" came at the first poll, the
        # after_restart command started the servers on the old boot, and the reboot killed them seconds later)
        stamp_before = self._boot_stamp(ctx, h) if (t == 'ssh' and not here) else ''

        if con:
            print(f'{alias}: {local_cmd}')
        rr = self._run_local(local_cmd, capture=True, con=con, verbose=verbose, timeout=120)
        rc = rr.get('returncode', 0)
        # ssh reports 255 when the connection drops as the host goes down - that is the normal outcome
        if rc not in (0, 255) and t != 'ssh':
            return self.cm.error(f'restart command failed (exit code {rc}): {(rr.get("stderr") or "").strip()}')

        if here:
            return {'return': 0, 'result': 'restarting this machine'}

        result = {'return': 0, 'result': 'restart requested', 'after_restart': []}
        if not wait:
            return result

        if con: print(f'{alias}: waiting for it to come back (up to {timeout}s) ...')
        time.sleep(5 if t in ('wsl', 'docker') else 20)
        t_start = time.monotonic()
        t_end = t_start + int(timeout)
        back = False
        seen_down = False
        while time.monotonic() < t_end:
            if self._status(ctx, h) != 'up':
                seen_down = True
            elif t != 'ssh':
                back = True
                break
            elif stamp_before:
                # The same stamp is the old boot still answering; no stamp yet is a boot that cannot run a command yet
                if self._boot_stamp(ctx, h) not in ('', stamp_before):
                    back = True
                    break
            elif seen_down or time.monotonic() - t_start > RESTART_DOWN_WAIT:
                # No stamp to compare: it went away and came back, or never seemed to go away within the time a
                # shutdown can take (a host that rebooted faster than the polling)
                back = True
                break
            time.sleep(5 if t in ('wsl', 'docker') else 10)
        if not back:
            return {'return': 1, 'error': f'{alias} did not come back within {timeout}s', 'result': 'restart requested'}
        result['result'] = 'restarted and back'
        if con: print(f'{alias}: back')

        if after and not skip_after:
            for c in after:
                r = self._cmd_run(ctx, h, c)
                if self.cm.catch_error(r): return r
                if con:
                    print('')
                    print(f'AFTER RESTART ({alias}): {c}')
                rr = self._run_local(r['cmd'], capture=not verbose, con=con, verbose=verbose, timeout=600)
                rc = rr.get('returncode', 0)
                result['after_restart'].append({'cmd': c, 'returncode': rc})
                if con and rc != 0:
                    print(f'WARNING: "{c}" on {alias} returned {rc}: {(rr.get("stderr") or "").strip()[-300:]}')

        # The servers: a launcher that detaches returns 0 at once, so its exit code says nothing about them
        # (2026-10-28: a VM came back, its start script returned 0, and a site's backend failed at every start -
        # unseen for two days). Wait for what answered before the restart, as "cx host status" checks it.
        failed = []
        if required is not None:
            h['status'] = 'up'
            failed = self._wait_projects(ctx, h, con, int(check_timeout), required)
            result['projects'] = self._project_rows(h)

        self._refresh_state(ctx, h, con)            # the uptime, the versions: state.yaml says what is there now
        if failed:
            result.update({'return': 1, 'error': f'{alias} is back, but not every project that answered before the '
                                                 f'restart answers after {int(check_timeout)}s: ' + ', '.join(failed)})
        return result

    def _project_checks(self, h):
        """The checks of the host's declared projects as the last check left them: {('server', project): status,
        ('url', project, url): status}."""
        checks = {}
        for p in self._project_rows(h):
            checks[('server', p['alias'])] = p['status']
            for x in p['public']:
                checks[('url', p['alias'], x['url'])] = x.get('status', '')
        return checks

    @staticmethod
    def _check_answers(key, status):
        """A server answers when "up" (a project without a server URL, or a retired one, has nothing to answer);
        a public URL when it "works"."""
        return status in ('up', 'not configured', 'retired') if key[0] == 'server' else status == 'works'

    def _wait_projects(self, ctx, h, con, timeout, required=None):
        """After a restart: check the host's declared projects - each server on the host, its public URLs from
        here - until every check of `required` (all of them when None) answers or the time is up, then print them.
        Returns the projects with a required check that does not answer; the others are printed, not counted."""
        t_end = time.monotonic() + timeout
        while True:
            self._project_status_all(ctx, [h])
            self._public_status_all([h])
            now = self._project_checks(h)
            failing = [k for k, s in now.items() if not self._check_answers(k, s) and (required is None or k in required)]
            failed = list(dict.fromkeys(k[1] for k in failing))
            if not failed or time.monotonic() >= t_end:
                break
            if con:
                print(f'{h["alias"]}: waiting for {len(failed)} project(s): {", ".join(failed)}')
            time.sleep(15)

        if con:
            def note(key, status):
                return '' if self._check_answers(key, status) or required is None or key in required \
                    else '  (did not answer before the restart either: not required)'
            print('')
            print(f'PROJECTS ({h["alias"]}):')
            for p in self._project_rows(h):
                print(f'  {p["alias"]:36} {p["status"]:12} {(p["server"] or {}).get("url") or ""}'
                      + note(('server', p['alias']), p['status']))
                for x in p['public']:
                    print(f'      {x.get("status", ""):10} {x["url"]}' + (f'  (HTTP {x["http_status"]})' if x.get('http_status') else '')
                          + note(('url', p['alias'], x['url']), x.get('status', '')))
        return failed

    def _start_server(self, ctx, arg1, name, check_timeout, window=False):
        """cx host up <host> --project=<name>: run the project's "server: start" on the host unless its server
        already answers, then check its server URL every 5 s until it answers or check_timeout runs out. A start
        command must detach (setsid nohup ... &), as an after_restart command does, or ssh waits for the server.
        A project that declares "server: run" is started by the task start-after-restart there (window: in a
        console window of its own)."""
        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)

        if not arg1:
            return self.cm.error(f'which host? cx host up <host> --project={name}')
        r = self._get_host(ctx, arg1)
        if self.cm.catch_error(r): return r
        h = r['host']
        alias = h['alias']
        projects = h['desc'].get('projects') or {}
        project = projects.get(name)
        if not isinstance(project, dict):
            return self.cm.error(f'host "{alias}" has no project "{name}"' +
                                 (f' (its projects: {", ".join(projects)})' if projects else ''))
        server = project.get('server') or {}
        kept = kept_server(name, server)
        start = kept['start'] + (' --window' if window else '') if kept else server.get('start')
        if not server.get('url'):
            return self.cm.error(f'project "{name}" of host "{alias}" declares no server (server: url)')
        if not start:
            return self.cm.error(f'project "{name}" of host "{alias}" declares no "server: start" - the command '
                                 f'that starts its server on the host - and no "server: run", its command in the '
                                 f'foreground for the task {KEEPER} to keep')
        if window and not kept:
            return self.cm.error(f'--window is for a server the task {KEEPER} keeps: project "{name}" of host '
                                 f'"{alias}" declares "server: start", not "server: run"')
        if self._retired(h):
            return self.cm.error(f'host "{alias}" is retired')

        h['status'] = self._status(ctx, h)
        if not self._usable(h):
            return self.cm.error(f'host "{alias}" is {h["status"]} - start the host first (cx host up {alias})')

        # Checks of this one project only: a copy that selects it, so that the host itself stays global
        one = dict(h, project=name, host_desc=h['desc'])

        def check():
            self._project_status_all(ctx, [one])
            return dict((one.get('project_status') or {}).get(name) or {})

        url = server['url']
        now = check()
        if now.get('status') == 'up':
            if con: print(f'{alias}: {name} already answers at {url}')
            return {'return': 0, 'result': 'already up', 'server': now}

        r = self._cmd_run(ctx, h, str(start))
        if self.cm.catch_error(r): return r
        if con: print(f'{alias}: {start}')
        rr = self._run_local(r['cmd'], capture=True, con=False, verbose=verbose, timeout=START_RETURN_TIMEOUT)
        rc = rr.get('returncode', 0)
        if rr.get('timed_out'):
            # the server may well run: what held ssh is a start command that did not detach from it
            return self.cm.error(f'"{start}" on {alias} did not return within {START_RETURN_TIMEOUT} s: a start command must '
                                 f'detach - one "setsid nohup <command> > <log> 2>&1 < /dev/null &", not "a && b &" (the '
                                 f'whole list then waits in the background with the session\'s output)')
        if rc != 0:
            return self.cm.error(f'"{start}" on {alias} returned {rc}: {(rr.get("stderr") or rr.get("stdout") or "").strip()[-300:]}')

        result = {'return': 0, 'result': 'started', 'start': str(start), 'server': now}
        t_end = time.monotonic() + max(0, int(check_timeout))
        while time.monotonic() < t_end:
            time.sleep(5)
            now = check()
            if now.get('status') == 'up':
                result.update(result='started and up', server=now)
                break
            if con: print(f'{alias}: waiting for {url} ({now.get("status", "?")}) ...')
        else:
            if int(check_timeout) > 0:
                result.update(server=now, **{'return': 1, 'error': f'{name} on {alias} was started but does not answer '
                                             f'at {url} after {int(check_timeout)} s ({now.get("status", "?")}) - see its log on the host'})
        if con and result['return'] == 0:
            print(f'{alias}: {name} {result["result"]}' + (f' - {url} answers HTTP {now.get("http_status")}' if now.get('http_status') else ''))
        return result

    def _stop_server(self, ctx, arg1, name, check_timeout):
        """cx host down <host> --project=<name>: run the project's "server: stop" on the host unless nothing
        answers at its server URL already, then check that URL every 2 s until nothing answers or check_timeout
        runs out. The host itself is not touched."""
        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)

        if not arg1:
            return self.cm.error(f'which host? cx host down <host> --project={name}')
        r = self._get_host(ctx, arg1)
        if self.cm.catch_error(r): return r
        h = r['host']
        alias = h['alias']
        projects = h['desc'].get('projects') or {}
        project = projects.get(name)
        if not isinstance(project, dict):
            return self.cm.error(f'host "{alias}" has no project "{name}"' +
                                 (f' (its projects: {", ".join(projects)})' if projects else ''))
        server = project.get('server') or {}
        kept = kept_server(name, server)
        # a kept server is stopped by the task that keeps it; one that still answers then was started another way:
        # its own "server: stop", when it declares one, follows (not when it is that same command: an artifact that
        # also serves a cmeta-aops from before "server: run" spells it out)
        stops = list(dict.fromkeys(str(c).strip() for c in ((kept or {}).get('stop'), server.get('stop')) if c))
        if not server.get('url'):
            return self.cm.error(f'project "{name}" of host "{alias}" declares no server (server: url)')
        if not stops:
            return self.cm.error(f'project "{name}" of host "{alias}" declares no "server: stop" - the command '
                                 f'that stops its server on the host - and no "server: run" for the task {KEEPER}')
        if self._retired(h):
            return self.cm.error(f'host "{alias}" is retired')

        h['status'] = self._status(ctx, h)
        if not self._usable(h):
            return self.cm.error(f'host "{alias}" is {h["status"]} - its servers cannot be reached from here')

        # Checks of this one project only: a copy that selects it, so that the host itself stays global
        one = dict(h, project=name, host_desc=h['desc'])

        def check():
            self._project_status_all(ctx, [one])
            return dict((one.get('project_status') or {}).get(name) or {})

        url = server['url']
        now = check()
        if now.get('status') == 'down':
            if not kept:
                if con: print(f'{alias}: nothing answers at {url} - {name} is stopped already')
                return {'return': 0, 'result': 'already down', 'server': now}
            # a kept server that does not answer may still have its supervisor, starting it again and again (a server
            # that ends at once): the task that keeps it is told to stop all the same - its own stop alone
            stops = stops[:1]

        for i, stop in enumerate(stops):
            if i:
                time.sleep(2)
                now = check()
                if now.get('status') == 'down':
                    break
            r = self._cmd_run(ctx, h, stop)
            if self.cm.catch_error(r): return r
            if con: print(f'{alias}: {stop}')
            rr = self._run_local(r['cmd'], capture=True, con=False, verbose=verbose, timeout=START_RETURN_TIMEOUT)
            rc = rr.get('returncode', 0)
            if rr.get('timed_out'):
                return self.cm.error(f'"{stop}" on {alias} did not return within {START_RETURN_TIMEOUT} s')
            if rc != 0:
                return self.cm.error(f'"{stop}" on {alias} returned {rc}: {(rr.get("stderr") or rr.get("stdout") or "").strip()[-300:]}')

        result = {'return': 0, 'result': 'stopped', 'stop': stops[0], 'server': now}
        t_end = time.monotonic() + max(0, int(check_timeout))
        while time.monotonic() < t_end:
            time.sleep(2)
            now = check()
            if now.get('status') == 'down':
                result.update(result='stopped and down', server=now)
                break
            if con: print(f'{alias}: {url} still answers ({now.get("status", "?")}) ...')
        else:
            if int(check_timeout) > 0:
                result.update(server=now, **{'return': 1, 'error': f'{name} on {alias} was told to stop but {url} still answers '
                                             f'after {int(check_timeout)} s ({now.get("status", "?")})'})
        if con and result['return'] == 0:
            print(f'{alias}: {name} {result["result"]}')
        return result

    ############################################################
    def up_(
        self,
        ctx,
        arg1=None,          # host alias, UID or wildcard
        tags=None,          # or a selection
        machine=None,
        type=None,
        project=None,       # start the server of this project instead: its "server: start" on the host (one host)
        check_timeout=120,  # with --project: seconds to wait until the server answers (0: do not wait)
        window: bool = False,   # with --project, for a server that declares "server: run": in a console window of its own (a Windows host)
    ):
        """
        Start a host that can be started from here: a WSL distro, a container (created from its image on
        the first start), or anything with a declared "commands: up" (a cloud VM: az vm start ...).
        An ssh host without one is reported, not started.

        With --project, start the web server of one declared project on a running host: its "server: start"
        command runs there (unless the server already answers), then its server URL is checked until it answers
        or --check_timeout runs out. The host page of the cserver offers it as "Start". A project that declares
        "server: run" - its command in the foreground - needs no start command: the task start-after-restart
        starts it there, without a window, or with --window in a console window of its own (Windows).

            cx host up my-pc-wsl2       (also: cx host start)
            cx host up lab-laptop-ubuntu --project=cserver
            cx host up my-pc --project=my-server --window
        """

        if project:
            return self._start_server(ctx, arg1, str(project), check_timeout, window=bool(window))
        return self._up_down(ctx, 'up', arg1, tags, machine, type)

    ############################################################
    def down_(
        self,
        ctx,
        arg1=None,          # host alias, UID or wildcard
        tags=None,          # or a selection
        machine=None,
        type=None,
        force=False,        # stop a WSL distro even when a shell is open in it (the stop ends every process of the distro)
        project=None,       # stop the server of this project instead: its "server: stop" on the host (one host); the host stays up
        check_timeout=30,   # with --project: seconds to wait until nothing answers at its URL (0: do not wait)
    ):
        """
        Stop a host that can be stopped from here: a WSL distro (wsl -t), a container (docker stop), or
        anything with a declared "commands: down". A WSL distro with a shell open in it (a terminal of the
        user) is not stopped without --force: the stop would end that shell too.

        With --project, stop the web server of one declared project and leave the host as it is: its "server:
        stop" command runs there (unless nothing answers already), then its server URL is checked until nothing
        answers or --check_timeout runs out. The host page of the cserver offers it as "Stop".

            cx host down my-pc-wsl2     (also: cx host stop)
            cx host down lab-laptop-ubuntu --project=cserver
        """

        if project:
            return self._stop_server(ctx, arg1, str(project), check_timeout)
        return self._up_down(ctx, 'down', arg1, tags, machine, type, force=force)

    ############################################################
    def autostart_(
        self,
        ctx,
        arg1=None,          # the host
        arg2=None,          # on | login | off: switch how one server starts by itself (omitted: say what is switched on)
        project=None,       # the server of this project (one that declares "server: run")
        ssh: bool = False,  # the ssh server of the host (its access says "server: start-after-restart")
    ):
        """
        The start after a restart of a host's servers: those the task start-after-restart keeps there - a project
        that declares "server: run" (its command in the foreground), and the ssh server of a host whose "access"
        says "server: start-after-restart". Such a server starts after every restart of the host, before anyone
        logs in, when it is switched on - or, on a Windows host, when its user logs in, in a window of its own (what
        the server opens then shows on that desktop: Far from a page of a cserver).

            cx host autostart my-pc                              # each kept server: on, at login, off, not registered; running?
            cx host autostart my-pc on --project=my-server       # it starts after every restart
            cx host autostart my-pc login --project=my-server    # ... when the user logs in, in a window (Windows)
            cx host autostart my-pc off --project=my-server      # ... no longer; a server that runs keeps running
            cx host autostart my-pc on --ssh

        One or the other: "login" switches the start after a restart off, "on" removes the start at login. The first
        "on" of a server registers its start on the host: on Windows that needs an administrator there (Windows
        asks). After that, on and off need none, and "login" never does. The host page of the cserver offers them as
        buttons.
        """
        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)

        if not arg1:
            return self.cm.error('which host? cx host autostart <host> [on|login|off --project=<name> | --ssh]')
        r = self._get_host(ctx, arg1)
        if self.cm.catch_error(r): return r
        h = r['host']
        alias = h['alias']
        if self._retired(h):
            return self.cm.error(f'host "{alias}" is retired')

        projects = h['desc'].get('projects') or {}
        kept = [name for name, p in projects.items() if isinstance(p, dict) and kept_server(name, p.get('server'))]
        ssh_kept = h['type'] == 'ssh' and str((h['desc'].get('access') or {}).get('server') or '') == KEEPER
        whats = kept + (['ssh'] if ssh_kept and 'ssh' not in kept else [])

        switch = str(arg2 or '').strip().lower()
        what = ''
        if switch:
            if switch not in ('on', 'login', 'off'):
                return self.cm.error(f'cx host autostart {alias} on|login|off ... (got "{arg2}")')
            if switch == 'login' and str(h['desc'].get('os') or '').lower() != 'windows':
                return self.cm.error(f'a start at login, in a window, is for a Windows host; "{alias}" starts its servers '
                                     f'after a restart (cx host autostart {alias} on ...)')
            if bool(project) == bool(ssh):
                return self.cm.error(f'which server? cx host autostart {alias} {switch} --project=<name>, or --ssh')
            what = 'ssh' if ssh else str(project)
            if ssh and not ssh_kept:
                return self.cm.error(f'the ssh server of host "{alias}" is not kept by the task {KEEPER} (access: server: '
                                     f'{KEEPER} in its _desc.yaml says so for the portable server)')
            if project and what not in kept:
                return self.cm.error(f'project "{what}" of host "{alias}" declares no "server: run" - its command in the '
                                     f'foreground, which the task {KEEPER} keeps' if what in projects else
                                     f'host "{alias}" has no project "{what}"' +
                                     (f' (kept by the task: {", ".join(kept)})' if kept else ''))
        if not whats:
            if con: print(f'{alias}: no server here is kept by the task {KEEPER} (a project with "server: run")')
            return {'return': 0, 'host': alias, 'servers': {}}

        h['status'] = self._status(ctx, h)
        if not self._usable(h):
            return self.cm.error(f'host "{alias}" is {h["status"]} - its servers cannot be reached from here')

        if switch:
            cmd = f'cxt {KEEPER} on --what={what} --at=login' if switch == 'login' else f'cxt {KEEPER} {switch} --what={what}'
            r = self._cmd_run(ctx, h, cmd)
            if self.cm.catch_error(r): return r
            if con: print(f'{alias}: {cmd}')
            rr = self._run_local(r['cmd'], capture=True, con=False, verbose=verbose, timeout=AUTOSTART_TIMEOUT)
            if rr.get('timed_out'):
                return self.cm.error(f'"{cmd}" on {alias} did not return within {AUTOSTART_TIMEOUT} s (a question of '
                                     f'Windows for an administrator left unanswered there?)')
            if rr.get('returncode', 0) != 0:
                said = [l.strip() for l in ((rr.get('stdout') or '') + '\n' + (rr.get('stderr') or '')).splitlines() if l.strip()]
                return self.cm.error(f'"{cmd}" on {alias} returned {rr.get("returncode")}: ' + ' '.join(said[-3:])[-500:])

        # what is switched on there now: one command for all the kept servers of the host
        cmd = f'cx task run {KEEPER} status --what={",".join(whats)} --quick -j'
        r = self._cmd_run(ctx, h, cmd)
        if self.cm.catch_error(r): return r
        rr = self._run_local(r['cmd'], capture=True, con=False, verbose=verbose, timeout=START_RETURN_TIMEOUT)
        answer = json_after_dashes(rr.get('stdout')) if rr.get('returncode', 0) == 0 else None
        servers = (answer or {}).get('servers') if isinstance(answer, dict) else None
        if not isinstance(servers, dict):
            # an older cmeta-aops there knows neither the switch nor the quick status
            said = [l.strip() for l in ((rr.get('stdout') or '') + '\n' + (rr.get('stderr') or '')).splitlines() if l.strip()]
            why = (f'the task {KEEPER} on {alias} did not say (' + (said[-1][:200] if said else f'it returned {rr.get("returncode")}')
                   + ') - an older cmeta-aops there?')
            if switch:
                return self.cm.error(why)
            if con: print(f'{alias}: {why}')
            return {'return': 0, 'host': alias, 'servers': {}, 'unknown': why}

        out = {}
        for name in whats:
            st = servers.get(name) if isinstance(servers.get(name), dict) else {}
            out[name] = {'enabled': bool(st.get('enabled')), 'on': bool(st.get('on')), 'login': bool(st.get('login')),
                         'running': bool(st.get('running')), 'window': bool(st.get('window')), 'session': st.get('session')}
            if con:
                print(f'{alias}: {name:24} ' + ('at login' if out[name]['login'] else 'on' if out[name]['on'] else
                                               'off (registered)' if out[name]['enabled'] else 'not registered')
                      + ('; running' + (' in a window' if out[name]['window'] else '') if out[name]['running'] else ''))
        result = {'return': 0, 'host': alias, 'servers': out}
        if switch:
            result.update(switched=what, to=switch)
        return result

    ############################################################
    def sync_(
        self,
        ctx,
        arg1=None,          # host alias, UID or wildcard (default: every host that declares a sync)
        tags=None,          # or a selection
        machine=None,
        type=None,
        repos=None,         # only these repositories (comma-separated names from the host's sync list)
        resync=False,       # bisync: rebuild the baseline (first run of a pair, or after "Must run --resync")
        resync_mode='newer',  # with --resync, which copy wins where both sides have a file: newer | path1 (this machine) | path2 (the host) | older | larger | smaller
        unlock=False,       # bisync: drop a stale lock left by a cancelled run
        dry_run=False,      # show what would change, change nothing (rclone --dry-run; git fetch only)
        skip_after=False,   # do not run the host's "sync: after" commands (e.g. cx --reindex)
        backup=False,       # keep what this run overwrites or deletes: .cmeta-sync-backups/<repository>/<run id>/ beside the repos folder of each side
        project=None,      # named environment; omitted: the host's global environment
        skip_check=False,   # do not compare the two sides after the sync (the check is on by default: rclone check, name and size)
        retries=2,          # how many times a transient failure of a repository is tried again
        pause=True,         # on problems, wait for Enter at the end when a person is at the terminal (never with -q; --pause- turns it off)
        transfers=None,     # files copied at once: the host's "sync: transfers" or 4; 8-16 for many small files, 4 for big files or a slow link
        progress=False,     # a line every 10 s while a repository syncs: files and bytes moved of those to move, %, speed, time left
        conflicts=None,     # a file both sides changed: ask (the run stops before it changes anything; the ones that lose nothing are settled) | ask-all (those wait too) | newer (the newer copy keeps the name) - else sync_conflicts of config::host, else ask
        resolve=None,       # the conflicts a run stopped at, decided: suggested | newer | here | host | both | later (every one it showed, that way), or the JSON file the stopped run wrote with "choice" filled in
        include_sessions=False,  # also sync the folders of the run-ai sessions open on either side (left out by default: their files are being written)
    ):
        """
        Bring a host's repositories up to date, the way its _desc.yaml declares: "bisync" (two-way, rclone
        over ssh, the user's _8-bisync scripts), "copy" (one-way local -> host, never deletes), "git"
        (git pull --ff-only on the host's own clone), per repository or by the host's default.

            cx host sync                                  # every reachable host that declares a sync
            cx host sync my-azure-vm-ubuntu      # one host (being down is an error)
            cx host sync --tags=ubuntu --dry_run
            cx host sync lab-thinkpad-ubuntu --repos=ctuninglabs@cmeta-aops --resync --resync_mode=path1
            cx host sync lab-laptop-ubuntu --progress --transfers=16    # many small files: 16 at once, a line every 10 s

        A few directories only, one-way: "cx host push".

        A file whose name is longer than the host's filesystem holds (255 bytes of UTF-8 on Linux and macOS) is refused
        there and would stop the run every time: it is left out of that pair for good, and the verdict names it - renamed
        shorter, it syncs again.

        Each run that is not a dry run keeps the host's verdict beside its bisync listings (cmeta-sync.json: the last
        run - when, SUCCESS or not, all its repositories or a part - and the last full one that succeeded); a page reads
        it to tell whether the host was synced after something happened there.

        A two-way sync looks at both sides before it changes anything:

          - a file BOTH sides changed since the pair's last good run, and different now, is a conflict. One that
            loses nothing is settled and said: a copy that is the beginning of the other or holds its every line
            (the other is an earlier state), a memory index (merged memory by memory). Any other stops the run of
            that repository BEFORE anything is changed, each with a suggestion:

                cx host sync my-host --resolve=suggested           # every conflict as suggested
                cx host sync my-host --resolve=here | host | newer | both | later      # every one the stop showed
                cx host sync my-host --resolve=<the JSON file the stop named, "choice" filled in per file>

            "cx host conflicts" lists them again and shows what differs in one (--diff). here / host put that side's
            copy on both sides, both keeps the newer under the name and the other beside it, later leaves the file as
            it is on each side (the next sync asks again). A word decides the conflicts the stop showed; the ones that
            lose nothing are settled as before. What a choice replaces is kept first in the sync-backup artifact of
            that side.

            --conflicts=newer (or "cx config set host --meta.sync_conflicts=newer") never stops: the newer copy keeps
            the name and the other stays beside it as <name>.conflict1; --conflicts=ask-all asks about the safe ones
            too.
          - the folders of the run-ai sessions that are open on this machine or on the host (a session's own project,
            the !AI of the artifacts it may write) are left out and said - their files are being written; the next
            sync after a session has ended carries them. The session that runs the sync is never left out
            (--include_sessions: none is).
          - a run that fails leaves no name missing: what rclone had renamed goes back, a file another process holds
            is left out and synced next time, and the listings of the pair's last good run stay its base - a --resync
            (which brings back every file deleted on one side since) is asked for a new pair only.
        """

        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)

        r = self._select(ctx, arg1, tags, machine, type, project=project)
        if self.cm.catch_error(r): return r
        hosts = r['hosts']
        if not hosts:
            return self.cm.error(f'no host matches "{arg1}"' if arg1 else 'no hosts')

        explicit = self._is_explicit(arg1, hosts)

        only = self._csv(repos)

        if transfers in (None, '', True):
            transfers = None
        else:
            try:
                transfers = int(transfers)
            except (TypeError, ValueError):
                transfers = 0
            if not 1 <= transfers <= MAX_TRANSFERS:
                return self.cm.error(f'--transfers is how many files are copied at once: 1 to {MAX_TRANSFERS} (4 by default; 8-16 for many small files)')

        mode = self._sync_conflicts_mode(conflicts)
        if mode not in CONFLICT_MODES:
            return self.cm.error(f'--conflicts (or sync_conflicts of the host config) is one of {", ".join(CONFLICT_MODES)}: got "{mode}"')
        resolve_word, resolve_per, wrong = self._resolve_choices(resolve)
        if wrong:
            return self.cm.error(wrong)

        self._status_all(ctx, hosts)

        report = []
        problems = []            # what a person must look at: a failed repository, a check that found differences
        skipped_all = []         # the files another process held, left out of a run and synced next time (not a problem)
        long_all = []            # the files whose names a host cannot hold, left out of their pair for good (not a problem)
        waiting = []             # the conflicts that stopped a repository: [{'host', 'repository', 'file', 'conflicts'}]
        decided = []             # the files rclone met changed on both sides during a run that asks: the newer kept the name
        decided_in = set()       # ... and their repositories (one problem each)
        left_all = []            # the folders of open sessions left out of a run (not a problem)
        settled_all = []         # the conflicts settled before a run (not a problem)
        later_all = []           # the conflicts left for later, by a choice or because a decision could not be put (asked again)
        leftover_all = []        # what an interrupted run had left behind, put aside before a run (not a problem)
        for h in hosts:
            alias = h['alias']
            sync = h['desc'].get('sync') or {}
            entries = self._sync_entries(h)

            # files at once: --transfers, else the host's "sync: transfers", else 4
            n_transfers = transfers
            if n_transfers is None:
                try:
                    n_transfers = min(max(int(sync.get('transfers') or DEFAULT_TRANSFERS), 1), MAX_TRANSFERS)
                except (TypeError, ValueError):
                    n_transfers = DEFAULT_TRANSFERS

            if not entries:
                if explicit:
                    return self.cm.error(f'host "{alias}" declares no sync (no "sync: repos" in its _desc.yaml)')
                continue

            if not self._usable(h):
                if explicit:
                    return self.cm.error(f'host "{alias}" is {h["status"]} - cannot sync')
                report.append([alias, '*', '-', f'skipped ({h["status"]})', '-', ''])
                problems.append(f'{alias}: skipped ({h["status"]})')
                if con: print(f'{alias}: skipped ({h["status"]})')
                continue

            if h['status'] == 'here':
                if explicit:
                    return self.cm.error(f'host "{alias}" is this machine - nothing to sync to')
                continue

            if only:
                unknown = [x for x in only if x not in entries]
                if unknown:
                    return self.cm.error(f'{alias}: repositories not in its sync list: {", ".join(unknown)} '
                                         f'(declared: {", ".join(entries)})')
                selected = [(n, e) for n, e in entries.items() if n in only]
            else:
                selected = list(entries.items())

            if con:
                print('')
                print(f'=== {alias} ({self._address_text(h)}): {len(selected)} repositories, {n_transfers} files at a time'
                      + (', progress every 10 s' if progress else '') + (' - DRY RUN' if dry_run else ''))

                # A folder that the _desc.yaml does not name says where it comes from
                first = selected[0][1] if selected else {}
                if first.get('repos_path_from') not in (None, 'declared'):
                    why = {'probed': 'the cMeta home the last probe found there',
                           'declared home': 'the declared cmeta home (never probed)',
                           'default': 'the default: no repos_path declared, no cMeta home known - probe the host first'}
                    print(f'    into {first["repos_path"]} ({why.get(first["repos_path_from"], first["repos_path_from"])})')

            changed = False
            n_problems = len(problems)              # this host's own verdict: no problem added while it runs
            for name, entry in selected:
                t0 = time.monotonic()
                try:
                    retries_n = max(0, int(retries))
                except (TypeError, ValueError):
                    retries_n = 2

                # the look before a two-way run: the conflicts, the sessions that are open (see the help above)
                first, later, areas, settled, not_put = [], [], [], [], {}
                if entry['method'] == 'bisync' and not resync:
                    white = []
                    if entry.get('artifacts'):
                        rs = self._selection_rules(entry['local'], entry['artifacts'])
                        white = rs['rules'] if rs.get('return', 1) == 0 else []
                    pre = self._conflicts_before(ctx, h, name, entry, self._filter_list(white, entry['blacklist']), bool(white),
                                                 mode, resolve_word, resolve_per, dry_run, include_sessions, con, verbose)
                    if pre.get('note') and con:
                        print(f'    NOTE: {pre["note"]}')
                    for s in pre['sessions']:
                        text = (f'{alias} / {name}: {", ".join(u or "the whole repository" for u in s["under"])} - a session of '
                                f'{s.get("harness") or "run-ai"} is open {"here" if s["where"] == "here" else "on " + s["where"]}'
                                + (f' since {str(s["started"])[:16].replace("T", " ")}' if s.get('started') else ''))
                        left_all.append(text)
                        if con: print(f'    LEFT OUT: {text}')
                    first = pre['rules_first']
                    areas = sorted({u for s in pre['sessions'] for u in s['under']})
                    later = list(pre['later'])
                    if pre['conflicts']:
                        # nothing is changed: the run of this repository waits for a person
                        total = len(pre['conflicts'])
                        kept = '' if dry_run else self._remember_conflicts(h, name, entry, pre['conflicts'])
                        if con:
                            print('')
                            for i, c in enumerate(pre['conflicts'][:30]):
                                print('\n'.join(self._conflict_text(c, i + 1, total, f'{alias} / {name}')))
                            if total > 30:
                                print(f'... and {total - 30} more' + (f': {kept}' if kept else ''))
                            print('')
                            print(f'*** STOPPED before the run: {alias} / {name} - {total} file(s) changed on both sides wait for a '
                                  f'decision; NOTHING was changed there. Decide and run again:')
                            print(f'      cx host sync {alias} --repos={name} --resolve=suggested      (every one as suggested)')
                            print('      --resolve=here | host | newer | both | later                  (every one that way)')
                            if kept:
                                print(f'      --resolve="{kept}"   (per file: fill in "choice" there)')
                        waiting.append({'host': alias, 'repository': name, 'file': kept,
                                        'conflicts': [{k: v for k, v in c.items() if k != 'texts'} for c in pre['conflicts']]})
                        report.append([alias, name, entry['method'], f'CONFLICTS: {total} file(s) changed on both sides - nothing changed',
                                       '-', _dur_text(time.monotonic() - t0)])
                        problems.append(f'{alias} / {name}: {total} file(s) changed on both sides and different now - nothing was '
                                        f'changed; decide (--resolve) and run again: ' + ', '.join(c['path'] for c in pre['conflicts'][:3])
                                        + (' ...' if total > 3 else ''))
                        continue
                    if dry_run:
                        for c, choice in pre['plan']:
                            if con: print(f'    WOULD SETTLE: {c["path"]}: {choice} ({c["why"]})')
                        for s in pre['leftovers']:
                            if con: print(f'    WOULD PUT ASIDE: {s["path"]} ({s["why"]})')
                    else:
                        self._remember_conflicts(h, name, entry, [])
                        settled, not_put = self._settle_conflicts(ctx, h, name, entry, pre['plan'], con, verbose)
                        later += [f for f in not_put if f not in later]
                        settled_all += [f'{alias} / {name}: {s}' for s in settled]
                        # what an interrupted run left behind: put aside, or the run would carry it as new files
                        leftover_all += [f'{alias} / {name}: {s}'
                                         for s in self._drop_leftovers(ctx, h, name, entry, pre['leftovers'], con, verbose)]
                    if pre['to_rclone'] and con:
                        print(f'    {pre["to_rclone"]} file(s) changed on both sides: the newer copy keeps the name (sync_conflicts: newer)')

                r = self._sync_repo_robust(ctx, h, name, entry, resync=resync, resync_mode=resync_mode, unlock=unlock,
                                           dry_run=dry_run, con=con, verbose=verbose, backup=backup, retries=retries_n,
                                           transfers=n_transfers, progress=progress, rules_first=first, later=later, areas=areas)
                notes = r.get('notes') or []
                if settled:
                    notes.append(f'{len(settled)} conflict(s) settled before the run')
                if areas:
                    notes.append(f'{len(areas)} folder(s) of open sessions left out')
                if later:
                    notes.append(f'{len(later)} file(s) left for later')
                    later_all += [f'{alias} / {name}: {f}' + (f' - the decision could not be put: {not_put[f]}' if f in not_put else '')
                                  for f in later]
                if r['return'] > 0:
                    elapsed = _dur_text(time.monotonic() - t0)
                    report.append([alias, name, entry['method'], 'FAILED: ' + str(r['error'])[:300], '-', elapsed])
                    problems.append(f'{alias} / {name}: {str(r["error"])[:300]}')
                    if con: print(f'*** FAILED: {alias} / {name} - {r["error"]} (the other repositories go on)')
                    continue
                changed = True
                result = 'ok' if dry_run else 'ok: ' + self._moved_text(r.get('moved') or {})
                if notes: result += ' (' + '; '.join(notes) + ')'
                skipped = list(r.get('skipped') or [])
                if skipped:
                    skipped_all += [f'{alias} / {name}: {s}' for s in skipped]
                long_names = list(r.get('long_names') or [])
                if long_names:
                    long_all += [f'{alias} / {name}: {s}' for s in long_names]
                    if not any('left out for good' in n for n in notes):
                        result += f' ({len(long_names)} left out: the name is too long there)'
                skipped += long_names               # the check counts them as skipped, not as a difference
                skipped += [f for f in later if f not in skipped]

                # the check: both sides compared; a difference right after a good sync is a file that changed during
                # the run (the other side at work) - synced once more and compared again
                check = '-'
                both_sides = list(r.get('both_sides') or [])
                if not dry_run and not skip_check and entry['method'] != 'git':
                    c = self._check_repo(ctx, h, name, entry, con, verbose, ignore=skipped, rules_first=first)
                    once_more = ''
                    if c.get('conflicts'):
                        merged = self._settle_index_conflicts(ctx, h, name, entry, c['conflicts'], con, verbose)
                        if merged:
                            notes.append(f'{len(merged)} memory index(es) merged from conflict copies')
                            both_sides = [b for b in both_sides if b not in merged]
                            once_more = 'the merged index taken into the baseline'
                    if not c.get('ok') and c.get('errors', 0) >= 0:
                        once_more = f'the check found {self._check_text(c)}'
                    if once_more:
                        if con: print(f'    {once_more}: synced once more')
                        r2 = self._sync_repo_robust(ctx, h, name, entry, resync=False, resync_mode=resync_mode, unlock=unlock,
                                                    dry_run=False, con=con, verbose=verbose, backup=backup, retries=retries_n,
                                                    transfers=n_transfers, progress=progress, rules_first=first, later=later,
                                                    areas=areas)
                        if r2.get('return', 0) == 0:
                            again = self._moved_text(r2.get('moved') or {})
                            if again != 'nothing to move': result += f' + {again}'
                            if r2.get('leftovers'): result += ' (' + '; '.join(r2['leftovers']) + ')'
                            both_sides += [b for b in (r2.get('both_sides') or []) if b not in both_sides]
                            for s in r2.get('skipped') or []:
                                if s not in skipped:
                                    skipped.append(s)
                                    skipped_all.append(f'{alias} / {name}: {s}')
                        c = self._check_repo(ctx, h, name, entry, con, verbose, ignore=skipped, rules_first=first)
                    check = self._check_text(c) if c.get('errors', 0) >= 0 else 'not checked: ' + str(c.get('error', ''))[:120]
                    if not c.get('ok'):
                        problems.append(f'{alias} / {name}: the check: {check}' + (f' - the list: {c["file"]}' if c.get('file') else ''))
                    elif entry['method'] == 'bisync':
                        # both sides equal: the memory indexes as they are now, the base of the next merge of an index
                        self._remember_index_bases(h, name, entry)
                    if con: print(f'CHECK ({alias} / {name}): {check}')
                if both_sides:
                    # rclone itself met files both sides changed (they changed after the look, or sync_conflicts is
                    # newer): the newer copy keeps the name, the other is beside it as <name>.conflict<n> on both sides
                    text = (f'{alias} / {name}: {len(both_sides)} file(s) changed on both sides - the newer copy keeps the name, '
                            f'the other is beside it as <name>.conflict<n> on both sides: ' + ', '.join(both_sides[:3])
                            + (' ...' if len(both_sides) > 3 else ''))
                    if mode == 'newer':
                        same = r.get('equal_times') or []
                        settled_all += [f'{alias} / {name}: {f}: ' + (
                            "two copies with equal times - this machine's copy keeps the name, both are beside it as "
                            if f in same else 'the newer copy keeps the name, the other is beside it as ')
                            + f'{f.rsplit("/", 1)[-1]}.conflict<n> on both sides' for f in both_sides]
                    else:
                        problems.append(text + ' - look at them')
                        decided += [f'{alias} / {name}: {f}' for f in both_sides]
                        decided_in.add((alias, name))
                    result += f' ({len(both_sides)} changed on both sides: the newer keeps the name)'
                elif entry['method'] == 'git':
                    check = 'git: the pull is the check'
                elif skip_check and not dry_run:
                    check = 'skipped'
                if notes and 'merged' in notes[-1]: result += ' (' + notes[-1] + ')'
                elapsed = _dur_text(time.monotonic() - t0)
                report.append([alias, name, entry['method'], result, check, elapsed])

            after = sync.get('after') or []
            if isinstance(after, str): after = [after]
            if changed and after and not dry_run and not skip_after:
                for cmd in after:
                    r = self._cmd_run(ctx, h, cmd)
                    if self.cm.catch_error(r): return r
                    if con:
                        print('')
                        print(f'AFTER ({alias}): {cmd}')
                    rr = self._run_local(r['cmd'], capture=not verbose, con=con, verbose=verbose)
                    if rr.get('returncode', 0) != 0:
                        report.append([alias, '(after)', cmd, f'exit code {rr.get("returncode")}', '-', ''])
                        problems.append(f'{alias}: "{cmd}" returned {rr.get("returncode")}')
                        if con: print(f'WARNING: "{cmd}" on {alias} returned {rr.get("returncode")}')

            if changed and not dry_run:
                self._refresh_state(ctx, h, con)        # state.yaml says what is there now
            if not dry_run:
                self._remember_sync(h, selected, problems[n_problems:], not only)

        synced = [row for row in report if str(row[3]).startswith('ok')]
        ok = not problems
        n_waiting = sum(len(w['conflicts']) for w in waiting)
        n_repos = f'{len(synced)} repositor' + ('y' if len(synced) == 1 else 'ies')
        if dry_run:
            summary = f'DRY RUN: {n_repos} looked at, nothing changed' + (f'; {len(problems)} problem(s)' if problems else '')
        else:
            summary = (f'{n_repos} synced' + ('' if skip_check else ' and checked') if ok
                       else f'{len(problems)} problem(s) - {n_repos} ok: ' + ' | '.join(p[:300] for p in problems[:6]))
            if skipped_all:
                # not a failure: the rest of the pair is in step, these follow when their process lets go
                summary += f'; {len(skipped_all)} file(s) another process holds skipped, synced next time'
            if long_all:
                summary += f'; {len(long_all)} file(s) left out: the name is longer than the host holds'
            if left_all:
                summary += f'; {len(left_all)} open session(s): their folders left for the next sync'
            if settled_all:
                summary += f'; {len(settled_all)} conflict(s) settled'
            if later_all:
                summary += f'; {len(later_all)} file(s) left for later (asked again at the next sync)'
            if leftover_all:
                summary += f'; leftovers of an interrupted run put aside ({len(leftover_all)} line(s) below)'
        # only files both sides changed in the way: the word says so - they wait for a decision (the run of their
        # repository has not started), or rclone met them during a run and the newer copy kept the name
        asked = bool(problems) and len(problems) == len(waiting) + len(decided_in)
        if con:
            print('')
            self._print_table(['HOST', 'REPOSITORY', 'METHOD', 'RESULT', 'CHECK', 'TIME'], report)
            print('')
            if asked and waiting:
                print(self._banner(False, f'STATUS: CONFLICTS - {n_waiting} file(s) changed on both sides wait for a decision; nothing '
                                          f'was changed in their repositories (--resolve) | ' + summary, word='CONFLICTS!'))
            elif asked:
                print(self._banner(False, f'STATUS: CONFLICTS - {len(decided)} file(s) changed on both sides were met during the run: '
                                          f'both sides are in step, the copy that lost is beside each | ' + summary, word='CONFLICTS!'))
            else:
                print(self._banner(ok, 'STATUS: ' + ('SUCCESS - ' if ok else 'FAILED - ') + summary))
            for s in settled_all[:20]:
                print(f'SETTLED: {s}')
            for s in later_all[:20]:
                print(f'LATER (changed on both sides, left as it is on each; the next sync asks again): {s}')
            for s in leftover_all[:20]:
                print(f'LEFTOVER (of a run that did not end well; kept in the sync backup of its side): {s}')
            for s in left_all[:20]:
                print(f'LEFT OUT (a run-ai session is open there; the next sync after it has ended carries it): {s}')
            for s in skipped_all[:20]:
                print(f'SKIPPED (another process holds it, synced next time): {s}')
            for s in long_all[:20]:
                print(f'LEFT OUT (its name is longer than {NAME_MAX} bytes, more than the host holds - rename it shorter to sync it): {s}')
            # a person at a terminal reads the problems before the window closes; never in a quiet run
            if problems and pause and not ctx['control'].get('quiet', False) and not ctx['control'].get('pause_at_the_end', False):
                try:
                    if sys.stdin is not None and sys.stdin.isatty():
                        input('Press Enter to continue (the problems are listed above) ...')
                except (EOFError, OSError):
                    pass

        out = {'return': 0 if ok else 1, 'report': report, 'problems': problems, 'summary': summary,
               'conflicts': waiting, 'decided': decided, 'left_out': left_all, 'settled': settled_all, 'later': later_all,
               'leftovers': leftover_all,
               'status': 'ok' if ok else ('conflicts' if asked else 'failed')}
        if not ok:
            out['error'] = summary
        return out

    ############################################################
    def conflicts_(
        self,
        ctx,
        arg1=None,          # host alias, UID or wildcard (default: every host that declares a sync)
        tags=None,          # or a selection
        machine=None,
        type=None,
        repos=None,         # only these repositories (comma-separated names from the host's sync list)
        diff=None,          # the differences of one of the files: its path as the list shows it (connects to the host)
        project=None,      # named environment; omitted: the host's global environment
    ):
        """
        The files a two-way sync stopped at: changed on both sides since the pair's last good run and different now.
        "cx host sync" stops before it changes anything there and keeps them beside the pair's listings; this lists
        them again, each with its suggestion, without connecting to any host:

            cx host conflicts                               # of every host
            cx host conflicts my-host
            cx host conflicts my-host --repos=my-repo --diff=work/item/notes.md      # what differs in one of them

        Decide, and sync again:

            cx host sync my-host --repos=my-repo --resolve=suggested | here | host | newer | both | later
            cx host sync my-host --repos=my-repo --resolve=<the JSON file named here, "choice" filled in per file>

        --diff connects to the host, reads both copies (texts of at most 2 MB) and prints what differs: a line with
        "-" is the host's, a line with "+" this machine's.
        """

        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)

        r = self._select(ctx, arg1, tags, machine, type, project=project)
        if self.cm.catch_error(r): return r
        only = self._csv(repos)

        waiting, pairs = [], {}
        for h in r['hosts']:
            for name, entry in self._sync_entries(h).items():
                if (only and name not in only) or entry.get('method') != 'bisync':
                    continue
                path = self._conflicts_file(h, name, entry)
                try:
                    with open(path, encoding='utf-8') as f:
                        kept = json.load(f)
                except (OSError, ValueError):
                    continue
                rows = kept.get('conflicts') if isinstance(kept, dict) else None
                rows = [c for c in rows or [] if isinstance(c, dict) and c.get('path')]
                if rows:
                    waiting.append({'host': h['alias'], 'repository': name, 'file': path, 'time': str(kept.get('time') or ''),
                                    'conflicts': rows})
                    pairs[(h['alias'], name)] = (h, entry)

        if diff:
            path = str(diff).replace('\\', '/').strip('/')
            found = [w for w in waiting if any(c['path'] == path for c in w['conflicts'])]
            if len(found) != 1:
                return self.cm.error(f'--diff shows one file that waits for a decision: "{path}" is in {len(found)} of the lists '
                                     f'(name the host and --repos, and write the path as "cx host conflicts" shows it)')
            w = found[0]
            h, entry = pairs[(w['host'], w['repository'])]
            ask = {'do': 'facts', 'names': [path], 'text_limit': SIDE_TEXT_LIMIT}
            here = self._on_side(ctx, None, dict(ask, root=entry['local']), verbose)
            there = self._on_side(ctx, h, dict(ask, root=entry['remote']), verbose)
            for side, res in (('this machine', here), (h['alias'], there)):
                if res.get('error'):
                    return self.cm.error(f'{side} could not be read: {str(res["error"])[:200]}')
            a, b = (here.get('facts') or {}).get(path) or {}, (there.get('facts') or {}).get(path) or {}
            out = {'return': 0, 'host': h['alias'], 'repository': w['repository'], 'path': path, 'diff': [], 'note': '',
                   'here': {k: a.get(k) for k in ('size', 'mtime', 'error') if a.get(k) is not None},
                   'there': {k: b.get(k) for k in ('size', 'mtime', 'error') if b.get(k) is not None}}
            if a.get('error') or b.get('error'):
                out['note'] = 'a copy is gone or cannot be read: ' + str(a.get('error') or b.get('error'))[:160]
            elif a.get('text') is None or b.get('text') is None:
                out['note'] = 'not a text, or larger than 2 MB: the two copies cannot be shown line by line'
            else:
                import difflib
                lines = list(difflib.unified_diff(b['text'].splitlines(), a['text'].splitlines(), lineterm='', n=3,
                                                  fromfile=f'{h["alias"]} ({self._when(b.get("mtime"))})',
                                                  tofile=f'this machine ({self._when(a.get("mtime"))})'))
                out['diff'] = lines[:DIFF_LINES]
                if not lines:
                    out['note'] = 'the two copies hold the same text now'
                elif len(lines) > DIFF_LINES:
                    out['note'] = f'the first {DIFF_LINES} of {len(lines)} lines'
            if con:
                print(f'{h["alias"]} / {w["repository"]}: {path}')
                for l in out['diff']:
                    print(l)
                if out['note']:
                    print(f'NOTE: {out["note"]}')
            return out

        if con:
            if not waiting:
                print('No file waits for a decision.')
            for w in waiting:
                total = len(w['conflicts'])
                print('')
                for i, c in enumerate(w['conflicts']):
                    print('\n'.join(self._conflict_text(c, i + 1, total, f'{w["host"]} / {w["repository"]}')))
                print(f'    since {w["time"]}; decide and sync again:')
                print(f'      cx host sync {w["host"]} --repos={w["repository"]} --resolve=suggested      (every one as suggested)')
                print('      --resolve=here | host | newer | both | later                  (every one that way)')
                print(f'      --resolve="{w["file"]}"   (per file: fill in "choice" there)')
        return {'return': 0, 'waiting': waiting}

    ############################################################
    def push_(
        self,
        ctx,
        arg1=None,          # host alias
        arg2=None,          # a repository name from the host's sync list, a repository registered here (its alias), or a local path (then --to)
        dirs=None,          # only these directories/files of it (comma-separated, relative, "task/run-ai/")
        artifacts=None,     # only these artifacts: cRef patterns separated by ";" ("work::2026*;my.project::cMeta/!AI"); a partial repository's own by default
        to=None,            # remote path (required for a local path; default for a repository: its remote)
        dry_run=False,      # show what would be copied, copy nothing
        delete=False,       # rclone sync instead of copy: also delete remote files missing locally (within --dirs)
        index=True,         # after a repository push: "cx repo reindex <repository>" on the host (plugged there the first time), so a new artifact is found there (--index- skips it)
        secrets=False,      # a repository of secrets (secrets: true in its _cmr.yaml) goes only with this flag and --artifacts naming the secrets
        unparsed=None,      # everything after "--" goes to rclone
        project=None,      # named environment; omitted: the host's global environment
    ):
        """
        Copy a few directories of a repository (or any local path) to a host, one way, local -> host,
        without touching the bisync baseline - for a quick fix when a sync glitched, or when only one task
        changed. Never deletes unless --delete. After a repository push that repository is rescanned on the host
        ("cx repo reindex <repository>", plugged there when the host does not know it yet; the whole index with a
        cMeta older than 0.34.0), so an artifact new to the host is found by "cx <cat> find" at once; --index- skips
        that (a push of category code or files only).

            cx host push lab-thinkpad-ubuntu ctuninglabs@cmeta-aops --dirs=task/run-ai/,tool/agy/
            cx host push lab-laptop-ubuntu ctuninglabs@cmeta-aops --dirs=task/run-ai/ --dry_run
            cx host push lab-mac-macos D:\\tmp\\check.sh --to=/Users/user/cmeta-tests/check.sh
            cx host push lab-laptop-ubuntu my-repo --artifacts="work::2026*;my.project::x/!AI"
            cx host push lab-laptop-ubuntu my-secrets --artifacts="secret::git-work-without-pass" --secrets

        The repository's blacklist (tmp*/, __pycache__/, .venv/, .git/ ...) still applies. A partial repository
        (artifacts: in the host's sync entry) goes as its selection, never whole; --artifacts writes PARTIAL.md there.
        A repository of secrets goes only by name, with --secrets: into a folder only the host's user can read, then
        "cx secret check --fix" there makes every private key owner-only (the transfer does not keep the mode).
        """

        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)

        if not arg1 or not arg2:
            return self.cm.error('usage: cx host push <host> <repository | local path> [--dirs=a/,b/] [--to=<remote path>]')

        r = self._get_host(ctx, arg1, project=project)
        if self.cm.catch_error(r): return r
        h = r['host']

        if h['type'] in ('docker', 'wsl'):
            # an instance on this machine: a local file or folder goes inside (docker cp / cp through wsl.exe);
            # a container that another machine carries: the same, as one stream through that machine
            if not to:
                return self.cm.error('--to=<path inside> is required for an instance (a local file or folder goes to it)')
            local = os.path.abspath(arg2)
            if not os.path.exists(local):
                return self.cm.error(f'"{arg2}" is not a local path (an instance mounts its repositories: push a file or a folder)')
            return self._copy_instance(ctx, h, local, to, into=True, dry_run=dry_run, con=con)
        if h['type'] != 'ssh':
            return self.cm.error(f'push works on ssh hosts and on docker / wsl instances ({h["alias"]} is {h["type"]})')
        if self._here(h):
            return self.cm.error(f'{h["alias"]} is this machine - nothing to push to')

        entries = self._sync_entries(h)
        blacklist = list(DEFAULT_BLACKLIST)
        patterns = self._patterns(artifacts)
        repository = ''
        if arg2 in entries:
            entry = entries[arg2]
            local = entry['local']
            remote_path = to or entry['remote']
            blacklist = entry['blacklist']
            repository = arg2
            if not patterns and not dirs:
                patterns = entry.get('artifacts') or []         # a partial repository goes as declared, never whole
            # a repository the host bisyncs (2026-11-12): the pushed files are new on both sides for the next bisync -
            # equal there, so no conflict - as long as neither side changes them again before it; a file pushed and then
            # edited again here became .conflict1 / .conflict2 on both sides, its own name gone (category/host lost its
            # _cmeta.yaml so: the host category gone from both machines' indexes until it was put back)
            if entry.get('method') == 'bisync' and con and not dry_run:
                print(f'cMeta warning: {arg2} is bisynced with {h["alias"]} - sync it ("cx host sync {h["alias"]} '
                      f'--repos={arg2}") before these files change again on either side: a file pushed, then edited again, '
                      f'becomes a conflict at the next bisync (.conflict1/.conflict2, its name gone on both sides)', flush=True)
        elif os.path.exists(arg2):
            local = os.path.abspath(arg2)
            if not to:
                return self.cm.error('--to=<remote path> is required for a local path')
            remote_path = to
        else:
            # a repository registered here that the host does not sync (a repository of secrets): by its alias
            r = self.cm.access({'category': 'repo,f4f792ab40c7498f', 'command': 'find', 'arg1': arg2, 'con': False})
            arts = (r.get('artifacts') or []) if r.get('return', 1) == 0 else []
            if len(arts) != 1 or not os.path.isdir(arts[0]['path']):
                return self.cm.error(f'"{arg2}" is neither a repository of {h["alias"]} '
                                     f'({", ".join(entries) or "none declared"}), nor a repository registered here, nor a local path')
            local = arts[0]['path']
            repository = arg2
            remote_path = to or (self._sync_repos_path(h, h['desc'].get('sync') or {})[0].rstrip('/') + '/' + os.path.basename(local))

        r = self._posix_path_check(h, remote_path, '--to')
        if r['return'] > 0: return r

        # a repository of secrets: only by name, only on purpose
        holds_secrets = bool(repository) and bool(self._repo_desc(local).get('secrets'))
        if holds_secrets and not (secrets and patterns):
            return self.cm.error(f'{arg2} holds secrets (secrets: true in its _cmr.yaml): name the secrets {h["alias"]} needs and say so - '
                                 f'cx host push {h["alias"]} {arg2} --artifacts="secret::<alias>;..." --secrets')

        extra = list(self._csv(unparsed)) if isinstance(unparsed, str) else list(unparsed or [])
        if dry_run:
            extra.append('--dry-run')

        whitelist = []
        for d in self._csv(dirs):
            d = d.replace('\\', '/')
            if not d.startswith('/'):
                d = '/' + d          # anchored: "task/run-ai/" means the top-level one, not every match
            if not d.endswith('/') and not any(c in d for c in '*?[{') and os.path.isdir(local) and \
                    os.path.isdir(os.path.join(local, d.lstrip('/'))):
                # a folder named without its "/" is the folder with all it holds: as a rule of rclone it matched one
                # file of that name, and the push copied nothing and said nothing (2026-12-28)
                d += '/'
            whitelist.append(d)
        if patterns and not whitelist:
            r = self._selection_rules(local, patterns)
            if self.cm.catch_error(r): return r
            whitelist = r['rules']
            extra.append('--ignore-case')
            if con:
                print(f'PUSH ({h["alias"]}): {len(patterns)} artifact pattern(s) of {arg2} -> {len(whitelist)} rule(s)')

        if holds_secrets and not dry_run and self._shell(h).strip() not in ('powershell', 'pwsh', 'cmd'):
            # the folder first, readable by the host's user alone: the keys are never readable by others there, not even
            # for the moment between the copy (rclone's sftp does not keep a file's mode) and "cx secret check --fix"
            q = self._sh_path(remote_path)
            r = self._cmd_run(ctx, h, f'mkdir -p {q} && chmod 700 {q}')
            if self.cm.catch_error(r): return r
            rr = self._run_local(r['cmd'], capture=True, con=con, verbose=verbose, timeout=120)
            if rr.get('returncode', 1) != 0:
                return self.cm.error(f'the folder {remote_path} could not be made owner-only on {h["alias"]}: {rr.get("stderr", "")}'.strip())

        # a single file lands AT --to (rclone copyto); "copy" would make a folder of that name with the file
        # inside (seen 2026-10-07: --to=.../decode_test.py gave decode_test.py/decode_test.py)
        command = 'sync' if delete else ('copyto' if os.path.isfile(local) else 'copy')
        if command == 'copyto':
            whitelist, blacklist = [], []        # rclone: "can't limit to single files when using filters"
        r = self._rclone(ctx, h, command, local, remote_path,
                         whitelist=whitelist, blacklist=blacklist, extra=extra, con=con, verbose=verbose)
        if self.cm.catch_error(r): return r

        result = {'return': 0, 'host': h['alias'], 'local': local, 'remote': remote_path, 'dirs': whitelist}

        # A repository pushed in part (--dirs, --artifacts) carries its identity: its _cmr.yaml goes too when the host
        # has none (--ignore-existing: a host's own is never replaced). Without it the host took the folder for a new
        # repository with a UID of its own (2026-10-31: a repository pushed with --dirs to a Windows host)
        if repository and whitelist and command != 'copyto':
            cmr = next((os.path.join(local, n) for n in ('_cmr.yaml', '_cmr.json') if os.path.isfile(os.path.join(local, n))), '')
            if cmr:
                r = self._rclone(ctx, h, 'copyto', cmr, remote_path.rstrip('/') + '/' + os.path.basename(cmr),
                                 extra=['--ignore-existing'] + (['--dry-run'] if dry_run else []), con=con, verbose=verbose)
                if self.cm.catch_error(r): return r
                result['identity'] = os.path.basename(cmr)

        if patterns and not dry_run:
            r = self._write_partial_note(ctx, h, arg2, remote_path, patterns, whitelist, 'push', verbose)
            if r['return'] > 0 and con:
                print(f'WARNING: {PARTIAL_NOTE} was not written on {h["alias"]}: {r.get("error")}')

        # A pushed folder is on the host's disk but not in its index until the index is rebuilt (seen 2026-10-06
        # with new tools: invisible to "cx tool find" there): only the pushed repository is rescanned ("cx repo
        # reindex", cMeta 0.34.0+), plugged when the host does not know it yet; a cMeta too old for it gets the
        # whole index rebuilt as before
        if index and repository and not dry_run:
            r = self._index_on_host(ctx, h, arg2, remote_path, con, verbose)
            if self.cm.catch_error(r): return r
            result['index'] = {k: r[k] for k in ('cmd', 'returncode', 'seconds')}

        # the private keys made owner-only there, and what is there checked (the table shows the references, never a value)
        if holds_secrets and not dry_run:
            r = self._cmd_run(ctx, h, 'cx secret check --fix')
            if self.cm.catch_error(r): return r
            rr = self._run_local(r['cmd'], capture=False, con=con, verbose=verbose, timeout=300)
            result['secret_check'] = rr.get('returncode')
            if rr.get('returncode', 0) != 0 and con:
                print(f'WARNING: "cx secret check --fix" on {h["alias"]} returned {rr.get("returncode")}')

        return result

    ############################################################
    def pull_(
        self,
        ctx,
        arg1=None,          # host alias
        arg2=None,          # a file or folder on the host (relative to its login home, or absolute)
        to=None,            # the local folder it goes into (default: the current directory; made when missing)
        files=None,         # only these files of a folder (comma-separated patterns, "*.jsonl,steps.txt")
        dry_run=False,      # show what would be copied, copy nothing
        unparsed=None,      # everything after "--" goes to rclone
        project=None,       # named environment; omitted: the host's global environment
    ):
        """
        Copy a file or a folder of a host here, one way, host -> local: the other way of push, for the results
        of a run there (verdicts, logs, records). A folder's files go into --to with their sub-folders, a file
        goes into --to; nothing here is deleted. rclone is set up when missing (-q: without asking).

            cx host pull lab-laptop-ubuntu cmeta-tests/20261014-1407-versions/work --to=D:\\runs\\laptop -q
            cx host pull lab-mac-macos cmeta-tests/20261014-1407-versions/work --files=*.jsonl --to=D:\\runs\\mac
        """

        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)

        if not arg1 or not arg2:
            return self.cm.error('usage: cx host pull <host> <remote file or folder> [--to=<local folder>] [--files=*.jsonl]')

        r = self._get_host(ctx, arg1, project=project)
        if self.cm.catch_error(r): return r
        h = r['host']

        local = os.path.abspath(to or '.')
        if h['type'] in ('docker', 'wsl'):
            os.makedirs(local, exist_ok=True)
            return self._copy_instance(ctx, h, arg2, local, into=False, files=list(self._csv(files)), dry_run=dry_run, con=con)
        if h['type'] != 'ssh':
            return self.cm.error(f'pull works on ssh hosts and on docker / wsl instances ({h["alias"]} is {h["type"]})')
        if self._here(h):
            return self.cm.error(f'{h["alias"]} is this machine - nothing to pull from')

        os.makedirs(local, exist_ok=True)

        extra = list(self._csv(unparsed)) if isinstance(unparsed, str) else list(unparsed or [])
        if dry_run:
            extra.append('--dry-run')

        # "copy" of a remote file puts it into the local folder, of a remote folder its contents
        r = self._posix_path_check(h, arg2, 'the remote path')
        if r['return'] > 0: return r
        r = self._rclone(ctx, h, 'copy', local, arg2.replace('\\', '/'), whitelist=list(self._csv(files)),
                         extra=extra, con=con, verbose=verbose, from_remote=True)
        if self.cm.catch_error(r): return r

        return {'return': 0, 'host': h['alias'], 'remote': arg2, 'local': local}

    ############################################################
    def backup_(
        self,
        ctx,
        arg1=None,          # host alias
        to=None,            # the folder the dated backup goes into (default: the machine artifact's backup/<host>/)
        dry_run=False,      # list what would be copied, with sizes; copy nothing
        skip_commands=False,  # do not run the host's "backup: commands: before"
        unparsed=None,      # everything after "--" goes to rclone
        project=None,       # named environment; omitted: the host's global environment
    ):
        """
        Copy what only this host has - its configuration, state, secrets and scripts, as the "backup:" block of its
        _desc.yaml declares - into a dated folder of the machine artifact it belongs to:
        <machine>/backup/<host>/<YYYYMMDD-HHMM>/, with backup.yaml saying what came and from where. The machine
        artifact is the asset's record, so the files a rebuild needs sit next to it; "cx host restore" puts them
        back on this host or on its replacement. Root-only files ("sudo_paths") are read through sudo into a
        staging folder on the host first (passwordless sudo), then fetched and removed there.

            cx host backup my-azure-vm-ubuntu --dry_run      # the paths, their kind and size; nothing copied
            cx host backup my-azure-vm-ubuntu
            cx host backup my-azure-vm-ubuntu --to=D:\\backups\\vm
        """

        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)

        if not arg1:
            return self.cm.error('which host? cx host backup <host> [--to=<folder>] [--dry_run]')

        r = self._get_host(ctx, arg1, project=project)
        if self.cm.catch_error(r): return r
        h = r['host']
        if h['type'] != 'ssh':
            return self.cm.error(f'backup works on ssh hosts ({h["alias"]} is {h["type"]})')
        if self._here(h):
            return self.cm.error(f'{h["alias"]} is this machine - nothing to back up from')

        r = self._backup_entries(h)
        if self.cm.catch_error(r): return r
        entries, block = r['entries'], r['block']

        r = self._backup_root(ctx, h, to)
        if self.cm.catch_error(r): return r
        stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M')
        dest = os.path.join(r['root'], stamp)

        # the host says what each path is (a folder, a file, missing) and how big it is: one round trip
        r = self._backup_stat(ctx, h, entries, verbose)
        if self.cm.catch_error(r): return r
        stat = r['stat']

        if con:
            print(f'=== {h["alias"]} ({self._address_text(h)}) -> {dest}' + (' - DRY RUN' if dry_run else ''))
            for e in entries:
                st = stat.get(e['path']) or {}
                print(f'    {st.get("kind", "?"):>7}  {st.get("size", "?"):>9}  {e["path"]}' + (f'  (files: {", ".join(e["files"])})' if e['files'] else '')
                      + ('  [sudo]' if e['sudo'] else ''))
        missing = [e['path'] for e in entries if (stat.get(e['path']) or {}).get('kind') == 'missing'
                   or ((stat.get(e['path']) or {}).get('kind') == 'files' and not (stat.get(e['path']) or {}).get('items'))]
        if missing and con:
            print(f'    not on the host, skipped: {", ".join(missing)}')
        entries = [e for e in entries if e['path'] not in missing and (stat.get(e['path']) or {}).get('kind') in ('file', 'folder', 'files')]

        if dry_run:
            return {'return': 0, 'host': h['alias'], 'dest': dest, 'entries': entries, 'stat': stat, 'dry_run': True}

        before = (block.get('commands') or {}).get('before') or []
        if isinstance(before, str): before = [before]
        if before and not skip_commands:
            for cmd in before:
                r = self._cmd_run(ctx, h, cmd)
                if self.cm.catch_error(r): return r
                if con: print(f'BEFORE ({h["alias"]}): {cmd}')
                rr = self._run_local(r['cmd'], capture=not verbose, con=con, verbose=verbose, timeout=600)
                if rr.get('returncode', 0) != 0:
                    return self.cm.error(f'"{cmd}" on {h["alias"]} returned {rr.get("returncode")} - nothing backed up')

        extra = list(self._csv(unparsed)) if isinstance(unparsed, str) else list(unparsed or [])
        exclude = [str(x) for x in (block.get('exclude') or [])]
        os.makedirs(dest, exist_ok=True)

        # root-only files first: copied by sudo into a staging folder the host's user owns, fetched, removed there
        sudo_entries = [e for e in entries if e['sudo']]
        staging = f'.cmeta-backup-{stamp}'
        if sudo_entries:
            lines = ['set -e', f'rm -rf "$HOME"/{staging}', f'mkdir -p "$HOME"/{staging}']
            for e in sudo_entries:
                q = shlex.quote(e['path'].lstrip('/'))
                lines.append(f'sudo mkdir -p "$HOME"/{staging}/$(dirname {q}) && sudo cp -a {shlex.quote(e["path"])} "$HOME"/{staging}/{q}')
            lines.append(f'sudo chown -R "$(id -u):$(id -g)" "$HOME"/{staging} && chmod -R u+rX "$HOME"/{staging}')
            r = self._backup_script(ctx, h, '\n'.join(lines) + '\n', verbose)
            if self.cm.catch_error(r): return r
            r = self._rclone(ctx, h, 'copy', os.path.join(dest, 'root'), staging, blacklist=exclude, extra=extra,
                             con=con, verbose=verbose, from_remote=True)
            self._backup_script(ctx, h, f'rm -rf "$HOME"/{staging}\n', verbose)       # whatever happened, nothing stays
            if self.cm.catch_error(r): return r

        # then the host user's own paths, each into its place under <dest>/home/
        for e in entries:
            if e['sudo']:
                continue
            kind = stat[e['path']]['kind']
            if kind == 'files':
                # the matched files of the folder, one by one (rclone would walk the whole folder for an include rule)
                for item in stat[e['path']].get('items') or []:
                    local = os.path.join(dest, 'home', *item.split('/'))
                    os.makedirs(os.path.dirname(local), exist_ok=True)
                    r = self._rclone(ctx, h, 'copyto', local, item, extra=extra, con=con, verbose=verbose, from_remote=True)
                    if self.cm.catch_error(r): return r
                continue
            if kind == 'file':
                # rclone copy of a remote file puts it into the local folder: the file's own folder here
                local = os.path.join(dest, 'home', *e['path'].split('/')[:-1])
            else:
                local = os.path.join(dest, 'home', *e['path'].split('/'))
            r = self._rclone(ctx, h, 'copy', local, e['path'], blacklist=exclude if kind == 'folder' else [],
                             extra=extra, con=con, verbose=verbose, from_remote=True)
            if self.cm.catch_error(r): return r

        manifest = {
            'host': f'{h["alias"]},{h["uid"]}',
            'machine': h['desc'].get('machine'),
            'address': self._address_text(h),
            'backed_up': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
            'home': stat.get('_home', ''),
            'state': {k: (h.get('state') or {}).get(k) for k in ('os', 'cmeta_version', 'cmeta_home', 'aops_version', 'cmeta_python', 'probed') if (h.get('state') or {}).get(k)},
            # per entry: what it is, its size and mode, the matched files of a "files" entry, and the modes of what a
            # folder holds (the restore puts them back; the copy keeps none)
            'entries': [{k: v for k, v in {'path': e['path'], 'kind': stat[e['path']]['kind'], 'size': stat[e['path']].get('size'),
                                           'mode': stat[e['path']].get('mode'), 'sudo': e['sudo'], 'files': e['files'],
                                           'items': stat[e['path']].get('items') or [],
                                           'item_modes': stat[e['path']].get('item_modes') or {},
                                           'modes': stat[e['path']].get('modes') or {},
                                           'local': ('root/' if e['sudo'] else 'home/') + e['path'].strip('/')}.items()
                         if k not in ('item_modes', 'modes') or v} for e in entries],
            'exclude': exclude,
            'commands': block.get('commands') or {},
            'made_by': 'cx host backup',
        }
        self._write_yaml(os.path.join(dest, 'backup.yaml'), manifest)

        keep = block.get('keep')
        removed = []
        if isinstance(keep, int) and keep > 0:
            root = os.path.dirname(dest)
            older = sorted(d for d in os.listdir(root) if re.match(r'^\d{8}-\d{4}$', d) and os.path.isfile(os.path.join(root, d, 'backup.yaml')))
            for d in older[:-keep]:
                shutil.rmtree(os.path.join(root, d), ignore_errors=True)
                removed.append(d)

        if con:
            print('')
            print(f'backed up: {dest}' + (f'  (older backups removed: {", ".join(removed)})' if removed else ''))
        return {'return': 0, 'host': h['alias'], 'dest': dest, 'entries': manifest['entries'], 'removed': removed}

    ############################################################
    def restore_(
        self,
        ctx,
        arg1=None,          # host alias (or an instance cMeta made: back to a snapshot, see below)
        source=None,        # the backup folder (default: the newest backup of this host in its machine artifact)
        into=None,          # put everything under this folder on the host instead of its real place (a test, a look)
        paths=None,         # only these paths of the backup (comma-separated, as backup.yaml names them)
        dry_run=False,      # list what would go where; copy nothing
        yes=False,          # a production host (ai: production: true) restores only with --yes
        skip_commands=False,  # do not run the host's "backup: commands: after_restore"
        name=None,          # an instance's snapshot name (cx host restore <instance> --name=<snapshot>)
        force=False,        # an instance declared by hand (docker, wsl)
        project=None,       # named environment; omitted: the host's global environment
        archive=None,       # from the archives of "cx host archive": bare - the newest; =<part> - its chain up to that part
        until=None,         # with --archive: the parts made at or before this time (YYYYMMDD-HHMM, or a day YYYYMMDD)
        drive=None,         # with --archive: the drive to read from (its label; default: the first that has the archives)
        identity=None,      # with --archive, locked archives: the person's key that opens them (default: who I am on this machine)
        passphrase_file=None,   # ... a file whose first line is the passphrase of that key (a test, a script)
        passphrase_env=None,    # ... the environment variable that holds it
    ):
        """
        Put a backup back on a host: every path of "cx host backup" to where it came from, root-only ones through
        sudo, then the host's "backup: commands: after_restore" (e.g. cx --reindex). The newest backup of the host
        is taken from its machine artifact, --source names another (the backup of the host this one replaces). With
        --into=<folder> everything lands under that folder on the host - a look, or a test on a disposable host.

            cx host restore my-azure-vm-ubuntu --dry_run
            cx host restore new-vm-ubuntu --source=<machine>/backup/my-azure-vm-ubuntu/20261023-1130 --yes
            cx host restore lab-laptop-ubuntu --source=<that folder> --into=cmeta-tests/restore-test

        From the archives of "cx host archive" (--archive): the chain's parts in order - the full archive, then each
        increment, deletions applied - streamed from a drive here into the host's zstd | sudo tar (set up by cMeta
        there); a machine that archives itself restores from its own drives. In place only with --yes.

            cx host restore my-vm --archive --dry_run                         # what would go where
            cx host restore my-vm --archive --into=cmeta-tests/look           # under that folder of the host (a look)
            cx host restore my-vm --archive --paths=~/work,/etc/nginx --into=/tmp/r   # only these
            cx host restore my-vm --archive --until=20261115 --yes            # in place, as it was on that day

        Locked archives ("protect: <key>" in the archive block) are opened with a person's own key - one of the
        holders they were locked for - and its passphrase, asked once for the whole chain. Each part is opened here
        piece by piece and sent on: nothing plain is written on this machine. --identity names the key when it is
        not the one of who I am here (cx protection.key identity).

        An instance cMeta made (docker, wsl) goes back to a snapshot instead: cx host restore <instance> [--name=<snapshot>].
        """

        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)

        if not arg1:
            return self.cm.error('which host? cx host restore <host> [--source=<backup folder>] [--into=<folder>] [--dry_run]')

        r = self._archive_host(ctx, arg1, project=project) if archive not in (None, False, '') else \
            self._get_host(ctx, arg1, project=project)
        if self.cm.catch_error(r): return r
        h = r['host']
        if archive not in (None, False, ''):
            if h['type'] != 'ssh':
                return self.cm.error(f'--archive restores ssh hosts ({h["alias"]} is {h["type"]})')
            return self._restore_archive(ctx, h, archive, until, into, paths, drive, dry_run, yes, identity=identity,
                                         passphrase_file=passphrase_file, passphrase_env=passphrase_env)
        if h['type'] in ('docker', 'wsl'):
            return self._restore_instance(ctx, arg1, name, force)
        if h['type'] != 'ssh':
            return self.cm.error(f'restore works on ssh hosts and on instances cMeta made ({h["alias"]} is {h["type"]})')
        if self._here(h):
            return self.cm.error(f'{h["alias"]} is this machine - restore by hand here')

        if source:
            src = os.path.abspath(source)
        else:
            r = self._backup_root(ctx, h, None)
            if self.cm.catch_error(r): return r
            stamps = sorted(d for d in (os.listdir(r['root']) if os.path.isdir(r['root']) else [])
                            if re.match(r'^\d{8}-\d{4}$', d) and os.path.isfile(os.path.join(r['root'], d, 'backup.yaml')))
            if not stamps:
                return self.cm.error(f'no backup of {h["alias"]} under {r["root"]} - cx host backup {h["alias"]} first, or --source=<folder>')
            src = os.path.join(r['root'], stamps[-1])
        manifest_path = os.path.join(src, 'backup.yaml')
        if not os.path.isfile(manifest_path):
            return self.cm.error(f'{src} holds no backup.yaml (not a folder "cx host backup" made)')
        manifest = self._read_yaml(manifest_path)
        entries = manifest.get('entries') or []
        only = self._csv(paths)
        if only:
            unknown = [p for p in only if p not in [e['path'] for e in entries]]
            if unknown:
                return self.cm.error(f'not in this backup: {", ".join(unknown)} (it holds: {", ".join(e["path"] for e in entries)})')
            entries = [e for e in entries if e['path'] in only]

        production = bool((h['desc'].get('ai') or {}).get('production'))
        if production and not yes and not dry_run and not into:
            return self.cm.error(f'{h["alias"]} is a production host: cx host restore {h["alias"]} ... --yes (or --dry_run, or --into=<folder>)')

        into = str(into or '').replace('\\', '/').strip().rstrip('/')
        if con:
            print(f'=== {src} -> {h["alias"]} ({self._address_text(h)})' + (f' under {into}/' if into else '') + (' - DRY RUN' if dry_run else ''))
            for e in entries:
                target = (into + '/' + e['path'].strip('/')) if into else e['path']
                print(f'    {e.get("kind", "?"):>7}  {str(e.get("size") or ""):>9}  {e["local"]}  ->  {target}' + ('  [sudo]' if e.get('sudo') and not into else ''))
        if dry_run:
            return {'return': 0, 'host': h['alias'], 'source': src, 'entries': entries, 'dry_run': True}

        stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M')
        staging = f'.cmeta-restore-{stamp}'
        made = []
        for e in entries:
            local = os.path.join(src, *e['local'].split('/'))
            if not os.path.exists(local):
                if e.get('kind') in ('folder', 'files'):
                    # a folder that was empty on the host (or whose files were all excluded) has no copy in the
                    # backup: it is made again, empty, with its mode
                    made.append(e)
                    if con:
                        print(f'    {e["path"]}: nothing in the backup (the folder was empty, or all of it excluded) - made again, empty')
                    continue
                return self.cm.error(f'{local} is not in the backup')
            if e.get('kind') == 'files':
                # the folder's matched files, one by one, each at its own place
                for item in e.get('items') or []:
                    f_local = os.path.join(src, 'home', *item.split('/'))
                    f_remote = (into + '/' + item) if into else item
                    r = self._rclone(ctx, h, 'copyto', f_local, f_remote, extra=[], con=con, verbose=verbose)
                    if self.cm.catch_error(r): return r
                continue
            if e.get('sudo') and not into:
                remote = staging + '/' + e['path'].strip('/')
            else:
                remote = (into + '/' + e['path'].strip('/')) if into else e['path']
            command = 'copyto' if e.get('kind') == 'file' else 'copy'
            r = self._rclone(ctx, h, command, local, remote, extra=[], con=con, verbose=verbose)
            if self.cm.catch_error(r): return r

        # one script on the host: the root-only entries from the staging folder into their place, the folders that
        # were empty made again, then every recorded mode put back (the copy keeps none - a private key would land
        # readable by all); an entry restored through sudo keeps its chmod through sudo too
        sudo_entries = [e for e in entries if e.get('sudo')] if not into else []
        lines = ['set -e']
        for e in sudo_entries:
            q = shlex.quote(e['path'])
            lines.append(f'sudo mkdir -p $(dirname {q}) && sudo cp -a "$HOME"/{staging}/{shlex.quote(e["path"].strip("/"))} {q}')
        for e in made:
            s = 'sudo ' if (e.get('sudo') and not into) else ''
            lines.append(f'{s}mkdir -p {shlex.quote((into + "/" + e["path"].strip("/")) if into else e["path"])}')

        def mode_of(value):
            return str(value) if re.fullmatch(r'[0-7]{3,4}', str(value or '')) else ''
        for e in entries:
            s = 'sudo ' if (e.get('sudo') and not into) else ''
            target = (into + '/' + e['path'].strip('/')) if into else e['path']
            if e.get('kind') == 'files':
                for item, mode in (e.get('item_modes') or {}).items():
                    if mode_of(mode):
                        lines.append(f'{s}chmod {mode_of(mode)} {shlex.quote((into + "/" + item) if into else item)}')
                continue
            if mode_of(e.get('mode')):
                lines.append(f'{s}chmod {mode_of(e["mode"])} {shlex.quote(target)}')
            for rel, mode in (e.get('modes') or {}).items():
                if mode_of(mode) and rel:
                    lines.append(f'{s}chmod {mode_of(mode)} {shlex.quote(target + "/" + rel)} 2>/dev/null || true')
        if sudo_entries:
            lines.append(f'rm -rf "$HOME"/{staging}')
        if len(lines) > 1:
            r = self._backup_script(ctx, h, '\n'.join(lines) + '\n', verbose)
            if self.cm.catch_error(r): return r

        after = (manifest.get('commands') or {}).get('after_restore') or ((h['desc'].get('backup') or {}).get('commands') or {}).get('after_restore') or []
        if isinstance(after, str): after = [after]
        if after and not skip_commands and not into:
            for cmd in after:
                r = self._cmd_run(ctx, h, cmd)
                if self.cm.catch_error(r): return r
                if con: print(f'AFTER ({h["alias"]}): {cmd}')
                rr = self._run_local(r['cmd'], capture=not verbose, con=con, verbose=verbose, timeout=600)
                if rr.get('returncode', 0) != 0 and con:
                    print(f'WARNING: "{cmd}" on {h["alias"]} returned {rr.get("returncode")}')

        if con:
            print('')
            print(f'restored {len(entries)} path(s) of {src} on {h["alias"]}' + (f' under {into}/' if into else ''))
        return {'return': 0, 'host': h['alias'], 'source': src, 'entries': entries, 'into': into}

    def _backup_entries(self, h):
        """The host's "backup:" block as a list of {path, files, sudo}: paths relative to the login home or absolute;
        an item is a path, or {path: ..., files: [patterns]} for a few files of a folder; sudo_paths are root-only."""
        block = h['desc'].get('backup') or {}
        if not block or not (block.get('paths') or block.get('sudo_paths')):
            return self.cm.error(f'host "{h["alias"]}" declares no backup (no "backup: paths" in its _desc.yaml)')
        entries = []
        for sudo, key in ((False, 'paths'), (True, 'sudo_paths')):
            for item in block.get(key) or []:
                if isinstance(item, dict):
                    path, files = str(item.get('path') or ''), self._csv(item.get('files'))
                else:
                    path, files = str(item), []
                path = path.replace('\\', '/').strip()
                if path.startswith('~/'):
                    path = path[2:]
                path = path.rstrip('/') if path != '/' else path
                if not path:
                    continue
                entries.append({'path': path, 'files': files, 'sudo': sudo})
        return {'return': 0, 'entries': entries, 'block': block}

    def _backup_root(self, ctx, h, to):
        """Where the host's backups go: --to, else <the machine artifact's folder>/backup/<host alias>/."""
        if to:
            return {'return': 0, 'root': os.path.abspath(to)}
        ref = str(h['desc'].get('machine') or '')
        if not ref:
            return self.cm.error(f'host "{h["alias"]}" names no machine - say where with --to=<folder>')
        r = self.cm.access({'category': self.cmeta['uses_categories']['machine'], 'command': 'find',
                            'arg1': ref.split('::')[-1], 'con': False})
        arts = (r.get('artifacts') or []) if r.get('return', 1) == 0 else []
        if len(arts) != 1 or not os.path.isdir(arts[0]['path']):
            return self.cm.error(f'the machine {ref} of {h["alias"]} is not here ({len(arts)} found) - say where with --to=<folder>')
        return {'return': 0, 'root': os.path.join(arts[0]['path'], 'backup', h['alias'])}

    def _backup_script(self, ctx, h, script, verbose):
        """Run a few shell lines on the host (its login shell on stdin) and return their output."""
        r = self._temp_script(script)
        if r['return'] > 0: return r
        r = self._cmd_stdin(ctx, h, r['path'])
        if r['return'] > 0: return r
        rr = self._run_local(r['cmd'], capture=True, con=False, verbose=verbose, timeout=600)
        if rr.get('returncode', 1) != 0:
            return self.cm.error(f'on {h["alias"]}: {(rr.get("stderr") or rr.get("stdout") or "").strip()[-400:] or "exit " + str(rr.get("returncode"))}')
        return {'return': 0, 'stdout': rr.get('stdout', '') or ''}

    def _backup_stat(self, ctx, h, entries, verbose):
        """What each path is on the host - file | folder | files (a folder's matched files, listed) | missing - with its
        size in KB and its mode (one round trip; root-only paths are looked at through sudo)."""
        lines = ['echo "_home|$HOME"']
        for e in entries:
            q = shlex.quote(e['path'])
            s = 'sudo ' if e['sudo'] else ''
            if e['files']:
                # the matched files of the folder, each on its own line with its mode: copied one by one, never the whole folder
                globs = ' '.join(shlex.quote(e['path'] + '/' + p) for p in e['files'])
                lines.append(f'if [ -d {q} ]; then echo "{e["path"]}|files|$(du -ck $(ls -d {globs} 2>/dev/null) 2>/dev/null | tail -1 | cut -f1)|$(stat -c %a {q} 2>/dev/null)"; '
                             f'for f in $(ls -d {globs} 2>/dev/null); do echo "{e["path"]}|item|$f|$(stat -c %a "$f" 2>/dev/null)"; done; '
                             f'else echo "{e["path"]}|missing||"; fi')
            else:
                # a folder: its mode, then the mode of everything inside it (the copy keeps none of them; GNU find - a
                # host without -printf gives no modes and the restore applies none)
                lines.append(f'if {s}test -d {q}; then echo "{e["path"]}|folder|$({s}du -sk {q} 2>/dev/null | cut -f1)|$({s}stat -c %a {q} 2>/dev/null)"; '
                             f'{s}find {q} -mindepth 1 -printf "{e["path"]}|mode|%m|%P\\n" 2>/dev/null | head -5000; '
                             f'elif {s}test -e {q}; then echo "{e["path"]}|file|$({s}du -k {q} 2>/dev/null | cut -f1)|$({s}stat -c %a {q} 2>/dev/null)"; '
                             f'else echo "{e["path"]}|missing||"; fi')
        r = self._backup_script(ctx, h, '\n'.join(lines) + '\n', verbose)
        if self.cm.catch_error(r): return r
        stat = {}
        for line in r['stdout'].splitlines():
            parts = line.rstrip().split('|')
            if parts[0] == '_home' and len(parts) > 1:
                stat['_home'] = parts[1]
            elif len(parts) >= 3 and parts[1] == 'item':
                stat.setdefault(parts[0], {}).setdefault('items', []).append(parts[2].strip())
                if len(parts) >= 4 and parts[3].strip():
                    stat[parts[0]].setdefault('item_modes', {})[parts[2].strip()] = parts[3].strip()
            elif len(parts) >= 4 and parts[1] == 'mode':
                stat.setdefault(parts[0], {}).setdefault('modes', {})['|'.join(parts[3:]).strip()] = parts[2].strip()
            elif len(parts) >= 4:
                kb = parts[2].strip()
                stat.setdefault(parts[0], {}).update({'kind': parts[1], 'size': f'{int(kb)} KB' if kb.isdigit() else '', 'mode': parts[3].strip()})
        return {'return': 0, 'stat': stat}

    @staticmethod
    def _write_yaml(path, data):
        import yaml
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write('# Written by "cx host backup": what was copied from the host and where it belongs; "cx host restore" reads it.\n\n')
            f.write(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=120))

    @staticmethod
    def _engine_step(before, after, rc, version=None):
        """
        The summary of an engine upgrade and its exit code: a host that ends on another version than --version asked
        for failed - a declared "cmeta: upgrade" command does not get the version, and pip's cached view of PyPI kept
        a WSL distro on 0.38.1 while the round said "already 0.38.1" (2026-11-03). An unknown version is not judged.
        """
        want = str(version or '').strip().lstrip('vV')
        if rc != 0:
            return f'exit code {rc} (cMeta {after or "?"})', rc
        if want and after and after != want:
            return f'asked {want}, has {after}' + (' (unchanged)' if after == before else f' (was {before or "?"})'), 1
        if after and before and after == before:
            return f'already {after}', 0
        return f'{before or "?"} -> {after or "?"}', 0

    ############################################################
    # The whole host as one dated archive on this machine's backup drives (2026-11-11, the user: "archive everything
    # into dated backup zip and send it over ... it can be huge so maybe there is a way to zip on the fly while sending
    # to avoid sending tons of files ... when we receive it, if it's non incremental, we delete old archive and keep new
    # one"): tar run by sudo on the host - owners, modes and links kept, as a full restore needs - compressed by zstd
    # there and sent over ssh as one stream, written straight to <drive>/cmeta-backup/<host>/<host>-<stamp>.tar.zst on
    # the first drive of the host's "archive:" block, checked, copied to the next drives, and the older archives removed
    # once the new one is checked (keep: 1, incremental off). Progress every 10 s with the time left.
    def archive_(
        self,
        ctx,
        arg1=None,          # host alias
        to=None,            # the drives (labels, comma-separated) instead of the block's "to"
        paths=None,         # the paths (comma-separated; ~ is the host user's home) instead of the block's
        exclude=None,       # the paths left out (comma-separated) instead of the block's
        keep=None,          # archives kept per drive (1: the new one replaces the old one once checked)
        dry_run=False,      # the sizes and where it would go; nothing sent
        copy_only=False,    # no new archive: the newest one copied to the block's other drives that lack it
        project=None,       # named environment; omitted: the host's global environment
        incremental=None,   # yes / no: increments of a chain (GNU tar --listed-incremental) instead of the block's choice
        full=False,         # with incremental: a new full archive (a new chain) now
        protect=None,       # the key the archive is locked for (a key of cx protection.key) instead of the block's; no: not locked
        check=None,         # no: the new archive is not read back; it is recorded as not checked and the older archives stay
        verify=None,        # the same word as --check (what the /backups page calls it): --verify=no
    ):
        """
        Archive a host as one dated file on this machine's backup drives, the way the "archive:" block of its
        _desc.yaml declares it:

            archive:
              paths: [~, /etc, /var/www, /root, /var/spool/cron]   # ~ is the host user's home
              exclude: [~/.cache]
              to: [BACKUP1, BACKUP2]     # drive labels: the first gets the stream, the next ones a copy
              keep: 1                   # archives kept per drive (incremental off: the new one replaces the old one)
              every: 7d                 # how often it should run (the /backups page colours its age)
              incremental: false        # true: a full archive starts a chain, later runs add only what changed
              full_every: 30d           # incremental: a new full archive (a new chain) after this
              protect: my-admins-key    # locked for the holders of this key as it arrives (cx protection.key)

        On the host, sudo tar reads the paths (owners, modes, links kept) and zstd compresses them; the stream comes
        over ssh into <drive>\\cmeta-backup\\<host>\\<host>-<YYYYMMDD-HHMM>.tar.zst - no file is made on the host. The
        archive is checked (read through to its end, its entries counted), described in a .json beside it, copied to the
        next drives (checked by their sha256) and the older archives of the host are removed from each drive that holds
        the new one. A line every 10 s: what was read of the estimated size, the speed, the time left. Each step says
        its number first ("step 2 of 4: ..."), and the check and the copies have their own share done and time left.

        --check=no (or --verify=no, the same word): the new archive is not read back (the longest step after the stream on a slow drive). It is
        recorded as not checked, and the older archives of the host stay on every drive beside it - an archive
        nobody read back never replaces one that was. The copies to the next drives are still compared by sha256.

            cx host archive my-vm --dry_run          # the sizes, the drives found, where it goes; nothing sent
            cx host archive my-vm
            cx host archive my-vm --copy_only        # the newest archive to the drives that were not attached
            cx host archive my-vm --incremental=yes  # the next increment of the chain (or its full archive)
            cx host archive my-vm --incremental=yes --full   # a new chain now
            cx host archive my-vm --check=no         # not read back: recorded so, the older archives kept
            cx host archives                         # what is where (the drives here, every host's archives)

        With "protect: <key>" the stream is sealed as it arrives, for the person whose key is named or for every
        holder of the team's key that is named: <host>-<when>.tar.zst.locked. Nothing plain is written here and no
        passphrase is needed to make it - the public halves of the holders are enough - so a run nobody watches
        locks its archive. It is checked through the lock while its key is still in memory, copied and pruned as
        any archive, and restored by one of the holders with their own key (cx host restore). The snapshot of a
        locked chain, which lists every name of the host, stays in this machine's state, never on a drive: without
        it the next run makes a new full archive.

        Restore: zstd -dc <archive> | ssh <host> "sudo tar -xpf - --numeric-owner -C /"   (or into a folder: -C /tmp/restore);
        a chain: its full archive, then each increment in order, with --listed-incremental=/dev/null added.
        """
        con = ctx['control'].get('con', False)
        if not arg1:
            return self.cm.error('which host? cx host archive <host> [--dry_run] [--to=BACKUP1,BACKUP2] [--copy_only]')
        # --check=no (typed by the command line as False, or the word itself): the read-back of the new archive is left out.
        # --verify is the same word (2026-12-14: what the /backups page calls it, the common name in backup programs)
        def said_no(word):
            # -> True (no), False (yes or not said), None (neither)
            if word is None or word is True or str(word).strip().lower() in ('', 'yes', 'true', '1', 'on'):
                return False
            if word is False or str(word).strip().lower() in ('no', 'false', '0', 'off'):
                return True
            return None
        no_check, no_verify = said_no(check), said_no(verify)
        for word, said in ((check, no_check), (verify, no_verify)):
            if said is None:
                return self.cm.error(f'--check (--verify) is yes or no (not {word!r})')
        if check is not None and verify is not None and no_check != no_verify:
            return self.cm.error(f'--check and --verify are the same word: say one (not {check!r} and {verify!r})')
        no_check = no_check or no_verify
        r = self._archive_host(ctx, arg1, project=project)
        if self.cm.catch_error(r): return r
        h = r['host']
        if h['type'] != 'ssh':
            return self.cm.error(f'archive works on ssh hosts ({h["alias"]} is {h["type"]})')
        # the host that is this machine archives itself onto its own drives (2026-11-11: the fleet machines - the same
        # script by the local bash instead of ssh); Windows has no GNU tar: the Python archiver (2026-11-12)
        py = self._here(h) and os.name == 'nt'

        block = self._archive_block(h, to=to, paths=paths, exclude=exclude, keep=keep, incremental=incremental, protect=protect)
        # a machine that archives itself (on_host: true) and is not this one: the same command run there, its lines
        # streamed back (2026-11-11: the fleet's backups started from the Hub)
        if block['on_host'] and not self._here(h):
            # a list is one --<word>+=<item> per item, and every word is quoted for the host's shell (2026-12-31: a list
            # went as its Python form, "--exclude=['/proc', '/sys']", and its spaces made stray words there)
            words = [f'cx host archive {h["alias"]}']
            for k, v in (('to', to), ('paths', paths), ('exclude', exclude), ('keep', keep), ('incremental', incremental),
                         ('protect', protect)):
                if isinstance(v, (list, tuple)):
                    words += [shlex.quote(f'--{k}+={x}') for x in v]
                elif v not in (None, ''):
                    words.append(shlex.quote(f'--{k}={v}'))
            words += [w for w, on in (('--dry_run', dry_run), ('--copy_only', copy_only), ('--full', full), ('--check=no', no_check)) if on]
            if con:
                print(f'=== {h["alias"]} archives itself onto its own drives: {" ".join(words)}', flush=True)
            return self.run_(ctx, arg1=h.get('archive_of') or h['alias'], arg2=' '.join(words + ['-q']), timeout=None)
        if not block['to']:
            return self.cm.error(f'{h["alias"]}: no drive to write to - "archive: to: [<drive label>, ...]" in its _desc.yaml, or --to')
        drives = self._drive_roots()
        present = [d for d in block['to'] if d in drives]
        absent = [d for d in block['to'] if d not in drives]
        if not present:
            return self.cm.error(f'{h["alias"]}: none of its drives is attached here ({", ".join(block["to"])}) - '
                                 f'drives here: {", ".join(sorted(drives)) or "none with a label"}')
        alias = h['alias']
        folders = {}
        for d in present:
            top, err = _archive_dir(drives[d]['root'])
            if err:
                return self.cm.error(f'{alias}: drive {d}: {err}')
            folders[d] = os.path.join(top, alias)

        if con:
            print(f'=== {alias} ({self._address_text(h)}): {", ".join(block["paths"])}'
                  + (f'; without {", ".join(block["exclude"])}' if block['exclude'] else '') + (' - DRY RUN' if dry_run else ''))
            for i, d in enumerate(present):
                print(f'    {"the stream" if i == 0 else "a copy"} -> {d}: {folders[d]}  ({_size_text(drives[d]["free"])} free of '
                      f'{_size_text(drives[d]["size"])})')
            for d in absent:
                print(f'    {d}: not attached here - "cx host archive {alias} --copy_only" when it is')

        if copy_only:
            return self._archive_copy_only(h, block, present, folders, con)

        # a protected archive: who may open it is asked of cMeta's keys now, before anything is read. No passphrase is
        # needed to lock: the public halves of the holders are enough
        lock = None
        if block['protect']:
            L, e = self._lock_library()
            if e:
                return e
            try:
                lock = L.Locked(self.cm, block['protect'])
            except L.Failed as e:
                return self.cm.error(f'{alias}: protect: {e}')
            if con:
                print(f'    locked for {lock.for_key["name"]}: it opens for {", ".join(x["name"] for x in lock.holders)}'
                      + (f'\n    cMeta warning: NOT for {", ".join(lock.missing)} - their public half is not on this machine'
                         if lock.missing else ''), flush=True)

        # GNU tar and zstd where tar runs, set up by cMeta there (the Python archiver: zstd of Python or the zstd tool)
        tools = {}
        if not py:
            tools = self._archive_tools(h)
            if self.cm.catch_error(tools): return tools
            if con:
                print(f'    tools: {tools["text"]}' + (f'\n    cMeta warning: {tools["warning"]}' if tools['warning'] else ''),
                      flush=True)
        elif con:
            try:
                from compression import zstd as _z     # noqa: F401
                how = f'zstd of Python {platform.python_version()}'
            except ImportError:
                how = 'the zstd tool of cMeta'
            print(f"    tools: the Python archiver (Windows has no GNU tar) - Python's tarfile and {how}", flush=True)

        # what to read: measured on the host (du of every path - ten minutes on a big, slow disk, 2026-11-11), or for a
        # run the host's own measurement of the last 7 days with the same paths (a dry run's or a run's): the stream
        # starts at once, its share of the whole still close. The Python archiver walks the paths every time: the walk
        # is its list of what to read
        walk = None
        known = self._archive_estimates().get(alias) or {}
        fresh_known = (not dry_run and not py and known.get('bytes') and known.get('paths') == block['paths']
                       and known.get('exclude') == block['exclude'] and known.get('at'))
        try:
            age = (datetime.datetime.now().astimezone() - datetime.datetime.fromisoformat(known['at'])).total_seconds() if fresh_known else None
        except (ValueError, TypeError):
            age = None
        if py:
            walk = self._archive_walk_py(block, con, skip=[os.path.join(drives[d]['root'], n) for d in drives
                                                                  for n in (ARCHIVE_DIR, ARCHIVE_DIR_BEFORE)])
            est = {'return': 0, 'bytes': walk['bytes'], 'missing': walk['missing']}
            self._archive_record_estimate(alias, est, block, self._archive_expect(alias, est['bytes']))
        elif age is not None and 0 <= age <= 7 * 86400:
            est = {'return': 0, 'bytes': known['bytes'], 'missing': known.get('missing') or [], 'measured': known['at']}
        else:
            r = self._archive_estimate(h, block, con)
            if self.cm.catch_error(r): return r
            est = r
            # kept for the page (2026-11-11, the user: "record estimates of size ... before 1st copy so that I know
            # what to expect"): every measurement, a dry run's or a run's, in estimates.json of this machine's state
            self._archive_record_estimate(alias, est, block, self._archive_expect(alias, est['bytes']))
        expect = self._archive_expect(alias, est['bytes'])
        if con:
            print(f'    about {_size_text(est["bytes"])} to read' + (f' (missing on the host: {", ".join(est["missing"])})' if est['missing'] else '')
                  + (f' - as measured {est["measured"][:16].replace("T", " ")}; a dry run measures again' if est.get('measured') else ''))
            print(f'    expect: an archive of about {_size_text(expect["archive"])} ({expect["archive_how"]})'
                  + (f', about {_dur_text(expect["seconds"])} ({expect["seconds_how"]})' if expect.get('seconds') else ''))
        if len(est['missing']) >= len(block['paths']):
            return self.cm.error(f'{alias}: none of the paths exists on the host ({", ".join(block["paths"])}) - nothing sent')
        first = present[0]
        # what a stopped run left half written (an archive or a copy never finished: *.part) goes first
        if not dry_run:
            for d in present:
                for n in (os.listdir(folders[d]) if os.path.isdir(folders[d]) else []):
                    if n.startswith(alias + '-') and n.endswith('.part'):
                        try:
                            os.remove(os.path.join(folders[d], n))
                        except OSError:
                            pass
        # incremental: the newest chain completed on every attached drive first (a drive that was away gets the parts
        # it lacks), then the drive of the stream says what this run is - a full archive or the next increment
        if block['incremental'] and not dry_run:
            r = self._archive_chains_sync(alias, present, folders, con)
            if r['return'] > 0:
                return r
        plan = self._archive_chain_plan(folders[first], alias, block, full)
        # the Python archiver's increment needs the chain's snapshot in its own form (a chain of GNU tar's: a new one)
        old = {}
        if py and plan['level'] > 0:
            old = _snapshot_read(plan['snar'])
            if old is None:
                plan = {'level': 0, 'chain': '', 'snar': '', 'reason': 'a full archive: the snapshot of the chain is not '
                                                                      'one of the Python archiver - a new chain starts'}
                old = {}
        if con:
            print(f'    this run: {plan["reason"]}')
        # zstd -3 keeps text and code at a quarter to a half: half the estimate free is the floor; less than that refuses
        if plan['level'] == 0 and drives[first]['free'] and drives[first]['free'] < est['bytes'] * 0.5:
            return self.cm.error(f'{alias}: {first} has {_size_text(drives[first]["free"])} free, the archive may need up to '
                                 f'{_size_text(est["bytes"] * 0.5)} - nothing sent')
        if dry_run:
            return {'return': 0, 'host': alias, 'estimate': est['bytes'], 'paths': block['paths'], 'drives': present,
                    'absent': absent, 'folders': folders, 'dry_run': True, 'plan': plan['reason'], 'protect': block['protect'],
                    'tools': tools.get('text') or 'Python\'s tarfile and zstd'}

        stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M')
        chain = stamp if plan['level'] == 0 else plan['chain']
        name = (f'{alias}-{stamp}.tar.zst' if plan['level'] == 0 else f'{alias}-{chain}+{stamp}.tar.zst') + (ARCHIVE_LOCKED if lock else '')
        os.makedirs(folders[first], exist_ok=True)
        target = os.path.join(folders[first], name)
        if os.path.exists(target):
            return self.cm.error(f'{alias}: {name} exists already (an archive of this minute) - run it again in a minute')
        # the snapshot file of tar's --listed-incremental on the host for this run: a new one for a full archive of a
        # chain, the chain's own (sent from the drive) for an increment; brought back after the archive is checked
        # in a folder of the user's own (mode 700), not /tmp itself: Linux's protected_regular refuses even root an
        # open-with-create of another user's file in a sticky world-writable folder, and tar opens it so
        # (the Python archiver keeps its snapshot here, on the drive: nothing goes to a host)
        snar_dir = f'/tmp/cmeta-archive-{uuid.uuid4().hex[:12]}' if block['incremental'] and not py else ''
        snar = f'{snar_dir}/state.snar' if snar_dir else ''
        if snar and plan['level'] > 0:
            with open(plan['snar'], 'rb') as f:
                rc, _, err = self._ssh_io(h, f'umask 077; mkdir -p {snar_dir} && cat > {snar}', data=f.read())
            if rc != 0:
                return self.cm.error(f'{alias}: the snapshot file of the chain could not be sent to the host: {err.strip()[-200:]}')
        t0 = time.monotonic()
        started = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
        deleted = []
        if lock:
            lock.begin({'name': name[:-len(ARCHIVE_LOCKED)], 'kind': 'file'})        # the key of this one archive
        # the steps of this run, each named with its number when it starts (the /backups page starts its bar again at
        # each one): the stream, the check, then a copy and its read-back per further drive
        steps = 1 + (0 if no_check else 1) + 2 * (len(present) - 1)
        if con:
            print(f'    step 1 of {steps}: reading on the host and writing {name} on {first}', flush=True)
        if py:
            deleted = _archive_deleted(old, {e[0] for e in walk['entries']}) if plan['level'] > 0 else []
            r = self._archive_stream_py(walk, target + '.part', est['bytes'] if plan['level'] == 0 else 0, con, alias,
                                        plan['level'], old, deleted, block['level'], lock=lock, checking=not no_check)
        else:
            r = self._archive_stream(h, block, target + '.part', est['bytes'] if plan['level'] == 0 else 0, con, tools,
                                     snar=snar, fresh=plan['level'] == 0, lock=lock, checking=not no_check)
        chained = bool(snar) or (py and block['incremental'])
        run = {'host': alias, 'started': started, 'paths': block['paths'], 'exclude': block['exclude'], 'drives': present,
               'absent': absent, 'estimate': est['bytes'], 'level': plan['level'], 'chain': chain if chained else '',
               'locked': bool(lock)}
        if r['return'] > 0:
            if lock:
                lock.forget()
            try:
                os.remove(target + '.part')
            except OSError:
                pass
            if snar:
                self._ssh_io(h, f'sudo -n rm -rf {snar_dir}')
            run.update(ok=False, error=r['error'], seconds=round(time.monotonic() - t0))
            self._archive_record(run)
            if con:
                print(self._banner(False, f'STATUS: FAILED - {alias}: {r["error"]}'))
            return r
        stream = r
        if no_check:
            check = {'ok': True, 'entries': None, 'bytes': None, 'checked': False, 'error': '', 'skipped': True}
            if con:
                print(f'    not checked (--check=no): {name} is kept as it came; the older archives of {alias} stay beside it',
                      flush=True)
        else:
            if con:
                print(f'    step 2 of {steps}: checking {name} - read back to its end'
                      + (' through its lock' if lock else '') + ', its entries counted', flush=True)
            check = self._archive_check(target + '.part', con, alias, lock=lock)
        if lock:
            lock.forget()                # the key of this archive was in memory until here; its holders open it now
        # tar tells what it read every 10 MiB: a small archive ends before its first word - the check counted it
        if check.get('bytes') and stream['read'] < check['bytes']:
            stream['read'] = check['bytes']
        if con:
            print(f'    {alias}: {_size_text(stream["read"])} read in {_dur_text(stream["seconds"])}, archive {_size_text(stream["written"])}'
                  + (f' ({100 * stream["written"] / stream["read"]:.0f} %)' if stream['read'] else '')
                  + (f'; {stream["warnings"]} warnings of tar (files changed or unreadable while read)' if stream['warnings'] else ''))
        if not check['ok']:
            os.remove(target + '.part')
            if snar:
                self._ssh_io(h, f'sudo -n rm -rf {snar_dir}')
            run.update(ok=False, error='the archive did not read back: ' + check['error'], seconds=round(time.monotonic() - t0))
            self._archive_record(run)
            if con:
                print(self._banner(False, f'STATUS: FAILED - {alias}: {run["error"]}'))
            return self.cm.error(run['error'])
        os.replace(target + '.part', target)
        # the chain's snapshot file back from the host, updated by tar: the state the next increment starts from
        snar_name, snar_warning = '', ''
        if snar:
            rc, data, err = self._ssh_io(h, f'sudo -n cat {snar} && sudo -n rm -rf {snar_dir}')
            kept_snar = (self._archive_snapshot_path(alias, chain) if lock else os.path.join(folders[first], f'{alias}-{chain}.snar')) \
                if rc == 0 and data else ''
            if kept_snar:
                # a locked chain's snapshot stays on this machine; a plain chain's lies with the chain on the drive
                snar_name = f'{alias}-{chain}.snar'
                os.makedirs(os.path.dirname(kept_snar), exist_ok=True)
                with open(kept_snar + '.part', 'wb') as f:
                    f.write(data)
                os.replace(kept_snar + '.part', kept_snar)
            else:
                self._ssh_io(h, f'sudo -n rm -rf {snar_dir}')
                snar_warning = (('the snapshot file did not come back from the host' if not (rc == 0 and data) else
                                 'this machine has no state to keep the snapshot of a locked chain in')
                                + (f' ({err.strip()[-160:]})' if err.strip() else '')
                                + (' - the next run makes a new full archive' if plan['level'] == 0 else
                                   ' - the next increment repeats what this one holds (still correct)'))
                if con:
                    print(f'    cMeta warning: {snar_warning}', flush=True)
        # the Python archiver's snapshot: written here, beside the chain on the drive
        if py and block['incremental']:
            snar_name = f'{alias}-{chain}.snar'
            try:
                kept_snar = self._archive_snapshot_path(alias, chain) if lock else os.path.join(folders[first], snar_name)
                if not kept_snar:
                    raise OSError('this machine has no state to keep the snapshot of a locked chain in')
                os.makedirs(os.path.dirname(kept_snar), exist_ok=True)
                _snapshot_write(kept_snar, stream['snapshot'])
            except OSError as e:
                snar_name = ''
                snar_warning = (f'the snapshot of the chain could not be written ({e})'
                                + (' - the next run makes a new full archive' if plan['level'] == 0 else
                                   ' - the next increment repeats what this one holds (still correct)'))
                if con:
                    print(f'    cMeta warning: {snar_warning}', flush=True)
        if py:
            restore = ('cx host restore <host> --archive=' + name + ' (the chain in order, what each increment deleted '
                       'removed first); or any tar that reads zstd - Windows: tar -xf <part> -C <folder> - the names are '
                       'the paths without the colon of their drive (C/Users/...)')
        else:
            restore = (f'zstd -dc {name} | ssh <host> "sudo tar -xpf - --numeric-owner -C /"' if not snar else
                       f'the chain {chain} in order - its full archive, then each increment: zstd -dc <part> | ssh <host> '
                       f'"sudo tar -xpf - --listed-incremental=/dev/null --numeric-owner -C /" (deletions applied)')
        if lock:
            # the state keeps the snapshot of the newest locked chain only; nothing of it goes to a drive
            if snar_name:
                self._archive_snapshots_keep(alias, chain)
            snar_name = ''
            restore = (f'cx host restore <host> --archive={name} - a locked archive: one of its holders opens it with their own '
                       f'key and its passphrase (cx task run lock-file <the file> says who)')
        info = {'host': f'{alias},{h["uid"]}', 'machine': h['desc'].get('machine'), 'address': self._address_text(h),
                'started': started, 'finished': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
                'seconds': round(time.monotonic() - t0), 'paths': block['paths'], 'exclude': block['exclude'],
                'read': stream['read'], 'size': stream['written'], 'sha256': stream['sha256'], 'entries': check['entries'],
                'content': check['bytes'], 'checked': check['checked'], 'tar_exit': stream['tar_exit'],
                # the lines of tar name files of the host: not beside a locked archive
                'warnings': stream['warnings'], 'warning_lines': [] if lock else stream['warning_lines'][:20],
                'kind': 'increment' if plan['level'] > 0 else 'full', 'incremental': chained, 'chain': chain if chained else '',
                'level': plan['level'], 'snar': snar_name, 'restore': restore, 'made_by': 'cx host archive',
                'format': 'python-tar' if py else 'gnu-tar', 'tools': tools.get('text') or "Python's tarfile and zstd"}
        if py:
            info.update(deleted=len(deleted), names='the paths without the colon of their drive (C/Users/...)')
        if no_check:
            info['not_checked'] = 'cx host archive --check=no: not read back; the older archives were kept'
        if lock:
            d = lock.description
            info['locked'] = {'for': d['for'], 'holders': [{'key': x['key'], 'who': x['who']} for x in d['holders']],
                              'not_sealed_for': d['not_sealed_for'], 'key_fingerprint': d['key_fingerprint'], 'when': d['locked'],
                              'snapshot': 'in the state of the machine that made the archive' if chained else ''}
        with open(target + '.json', 'w', encoding='utf-8', newline='\n') as f:
            json.dump(info, f, indent=2)
        kept = {first: target}
        # an archive that was not read back never replaces one that was: the older ones stay
        removed = [] if no_check else self._archive_prune(folders[first], alias, block['keep'], keep_name=name)
        removed_on = {first: [os.path.basename(x) for x in removed]}

        # the copies: each to the next drive, checked by its sha256 before the older archives there go
        copies = []
        step = 2 if no_check else 3
        for d in present[1:]:
            r = self._archive_copy(target, folders[d], info['sha256'], con, label=f'copy to {d}', steps=(step, steps))
            step += 2
            if r['return'] > 0:
                copies.append({'drive': d, 'ok': False, 'error': r['error']})
                continue
            if snar_name:
                try:
                    shutil.copy2(os.path.join(folders[first], snar_name), os.path.join(folders[d], snar_name))
                except OSError as e:
                    copies.append({'drive': d, 'ok': False, 'error': f'the snapshot file of the chain: {e}'})
                    continue
            kept[d] = r['path']
            gone = [] if no_check else self._archive_prune(folders[d], alias, block['keep'], keep_name=name)
            removed += gone
            removed_on[d] = [os.path.basename(x) for x in gone]
            copies.append({'drive': d, 'ok': True})

        bad = [c for c in copies if not c['ok']]
        run.update(ok=not bad, archive=name, size=stream['written'], read=stream['read'], entries=check['entries'],
                   seconds=round(time.monotonic() - t0), copies=copies, removed=sorted({os.path.basename(x) for x in removed}),
                   removed_on={d: v for d, v in removed_on.items() if v}, checked=bool(check.get('checked')))
        if no_check:
            run['not_checked'] = '--check=no'
        if lock:
            # kept on this machine, not on a drive: what tells this archive from one put in its place (a restore checks it)
            run['key_fingerprint'] = lock.description['key_fingerprint']
        if snar_warning:
            run['warning'] = snar_warning
        if bad:
            run['error'] = '; '.join(f'{c["drive"]}: {c["error"]}' for c in bad)
        self._archive_record(run)
        if con:
            print('')
            for d, p in kept.items():
                print(f'    {d}: {p}')
            if removed:
                print('    older archives removed - ' + '; '.join(f'{d}: {", ".join(v)}' for d, v in removed_on.items() if v))
            summary = (f'{alias}: {name}' + (f' (increment {plan["level"]} of the chain of {chain})' if plan['level'] else
                                             (' (the full archive of a new chain)' if chained else '')) +
                       f' - {_size_text(stream["written"])}, '
                       + (f'{check["entries"]:,} entries' if check.get('entries') is not None else
                          ('NOT checked (--check=no), the older archives kept' if no_check else 'not checked (no zstd here)'))
                       + f', {_dur_text(run["seconds"])}; '
                       f'on {", ".join(kept)}' + (f'; locked for {lock.for_key["name"]}' if lock else '')
                       + (f'; not attached: {", ".join(absent)}' if absent else ''))
            print(self._banner(not bad, ('STATUS: SUCCESS - ' if not bad else 'STATUS: FAILED - ') + summary
                               + (' | ' + run['error'] if bad else '')))
        out = {'return': 0, 'host': alias, 'archive': name, 'drives': kept, 'size': stream['written'], 'read': stream['read'],
               'entries': check['entries'], 'checked': bool(check.get('checked')), 'removed': removed, 'absent': absent}
        if bad:
            out.update(self.cm.error(run['error']))
        return out

    ############################################################
    def archives_(
        self,
        ctx,
        arg1=None,          # host alias or wildcard (default: every host with an "archive:" block)
        fresh=False,        # ask the machines that archive themselves again (else their state as last seen, 10 min)
    ):
        """
        What "cx host archive" keeps: the drives attached here (label, where, size, free), and for every host with an
        "archive:" block its archives on each of them (date, size, entries, checked) and its last runs.

            cx host archives
            cx host archives my-vm*
        """
        con = ctx['control'].get('con', False)
        r = self._select(ctx, arg1 or '*', None, None, None)
        if self.cm.catch_error(r): return r
        # each host with the parts of its archive after it (<host>-<part>); a part named alone is that part
        selected = [x for h0 in r['hosts'] for x in [h0] + self._archive_parts(h0)]
        if arg1 and not r['hosts']:
            one = self._archive_host(ctx, arg1)
            selected = [one['host']] if one.get('return', 1) == 0 else []
        drives = self._drive_roots()
        runs = self._archive_runs()
        estimates = self._archive_estimates()
        fleet, fleet_changed = self._archive_fleet(), False
        hosts = []
        for h in selected:
            arch = h['desc'].get('archive')
            if not isinstance(arch, dict):
                continue
            block = self._archive_block(h)
            # a machine that archives itself and is not this one: its drives are there - its state asked from it when it
            # is named (cx host archives <it>), else only said
            if block['on_host'] and not self._here(h):
                entry = {'host': h['alias'], 'address': self._address_text(h), 'machine': h['desc'].get('machine'),
                         **self._archive_ids(h),
                         'paths': block['paths'], 'exclude': block['exclude'], 'to': block['to'], 'keep': block['keep'],
                         'every': block['every'], 'every_seconds': _every_seconds(block['every']), 'archives': {},
                         'incremental': block['incremental'], 'full_every': block['full_every'], 'on_host': True,
                         'protect': block['protect']}
                # its state as the machine reports it: asked when named, when --fresh, or when none is kept of the
                # last 10 minutes (fleet.json of this machine's state); else as last seen
                cached = fleet.get(h['alias']) or {}
                try:
                    age = time.time() - float(cached.get('checked_ts') or 0)
                except (TypeError, ValueError):
                    age = 1e9
                if fresh or (arg1 and arg1 == h['alias']) or age > 600:
                    cached = self._archive_remote_state(h)
                    cached.update(checked_ts=time.time(), checked_at=datetime.datetime.now().astimezone().isoformat(timespec='seconds'))
                    fleet[h['alias']] = cached
                    fleet_changed = True
                entry.update(cached)
                hosts.append(entry)
                continue
            found = {}
            for d, info in drives.items():
                # both names read (cmeta-backup, cmeta_backup before 2026-12-11): a listing decides nothing
                names = []
                for top in (ARCHIVE_DIR, ARCHIVE_DIR_BEFORE):
                    folder = os.path.join(info['root'], top, h['alias'])
                    names += [(folder, n) for n in (os.listdir(folder) if os.path.isdir(folder) else [])]
                items = []
                # newest first: by chain, then by when (an increment after its full archive)
                parts = sorted(((_archive_name_parts(h['alias'], n), folder, n) for folder, n in names),
                               key=lambda x: (x[0][1], x[0][2], x[0][0] == 'increment') if x[0] else ('', '', False), reverse=True)
                for kind_chain, folder, n in parts:
                    if not kind_chain or kind_chain[0] == 'snar':
                        continue
                    p = os.path.join(folder, n)
                    meta = {}
                    try:
                        with open(p + '.json', encoding='utf-8') as f:
                            meta = json.load(f)
                    except (OSError, ValueError):
                        pass
                    items.append({'name': n, 'path': p, 'size': os.path.getsize(p), 'locked': _archive_is_locked(n),
                                  'locked_for': ((meta.get('locked') or {}).get('for') or {}).get('key', ''),
                                  'finished': meta.get('finished') or '', 'entries': meta.get('entries'),
                                  'read': meta.get('read'), 'seconds': meta.get('seconds'), 'checked': meta.get('checked'),
                                  'sha256': meta.get('sha256', ''), 'kind': kind_chain[0], 'chain': kind_chain[1],
                                  'level': meta.get('level', 0 if kind_chain[0] == 'full' else None)})
                if items:
                    found[d] = items
            mine = [x for x in runs if x.get('host') == h['alias']]
            hosts.append({'host': h['alias'], 'address': self._address_text(h), 'machine': h['desc'].get('machine'),
                          **self._archive_ids(h),
                          'paths': block['paths'], 'exclude': block['exclude'], 'to': block['to'], 'keep': block['keep'],
                          'every': block['every'], 'every_seconds': _every_seconds(block['every']), 'archives': found,
                          'last_run': mine[-1] if mine else None,
                          'last_success': next((x for x in reversed(mine) if x.get('ok')), None),
                          'estimate': estimates.get(h['alias']), 'incremental': block['incremental'],
                          'full_every': block['full_every'], 'protect': block['protect']})
        if con:
            print('DRIVES HERE: ' + (', '.join(f'{d} ({v["root"]}, {_size_text(v["free"])} free of {_size_text(v["size"])})'
                                               for d, v in sorted(drives.items())) or 'none with a label'))
            for x in hosts:
                print('')
                print(f'{x["host"]}: {", ".join(x["paths"])} -> {", ".join(x["to"])} (every {x["every"]}, keep {x["keep"]}'
                      + (f', locked for {x["protect"]}' if x.get('protect') else '') + ')')
                own = x.get('on_host')
                if own:
                    print(f'    archives itself onto its own drives' + (f' (as seen {x["checked_at"][11:16]})' if x.get('checked_at') else '')
                          + ('' if x.get('reached', True) else f' - not reached: {x.get("error", "")[:120]}'))
                there = (x.get('drives') or {}) if own else drives
                for d in x['to']:
                    items = (x.get('archives') or {}).get(d) or []
                    state = (f'{items[0]["name"]}  {_size_text(items[0]["size"])}' + (f'  {items[0]["entries"]:,} entries' if items[0].get('entries') else '')
                             if items else (('not attached there' if own else 'not attached here') if d not in there else 'no archive yet'))
                    print(f'    {d}: {state}')
        if fleet_changed:
            self._archive_fleet(save=fleet)
        return {'return': 0, 'drives': drives, 'hosts': hosts, 'runs': runs[-50:]}

    def _archive_fleet(self, save=None):
        """The state of the machines that archive themselves, as last seen from here (fleet.json of the state artifact
        local:host-archives) - read, or written when save is given."""
        folder = self._archive_state_folder()
        path = os.path.join(folder, 'fleet.json') if folder else ''
        if save is not None:
            if path:
                try:
                    with open(path + '.part', 'w', encoding='utf-8', newline='\n') as f:
                        json.dump(save, f, indent=2)
                    os.replace(path + '.part', path)
                except OSError:
                    pass
            return save
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    # ------------------------------------------------------------ archive helpers
    ARCHIVE_PART_INHERITS = ('to', 'protect', 'keep', 'every', 'level', 'on_host')

    @staticmethod
    def _archive_ids(h):
        """What a page keeps of a row of cx host archives instead of its name (2026-12-14: a host renamed keeps its UID):
        the UID of the host artifact, and for a part of its archive the host's alias and the part's name."""
        return {'uid': str(h.get('uid') or ''), 'of': str(h.get('archive_of') or ''), 'part': str(h.get('archive_part') or '')}

    def _archive_parts(self, h):
        """The parts of a host's archive (2026-12-12, the owner: a site's state "along" the whole machine, each locked
        and in the favourites of /backups): "archive: parts: {<part>: {paths: [...], every: 1d, keep: 7}}". Each is a
        host of its own for the archives - <host>-<part>: its folder and files on the drives, its runs, its row - with
        the host's connection and, for what the part does not say, the host's block (to, protect, keep, every, level,
        on_host). A part without paths is no part (never the whole machine by a default)."""
        a = h['desc'].get('archive') if isinstance(h['desc'].get('archive'), dict) else {}
        parts = a.get('parts') if isinstance(a.get('parts'), dict) else {}
        out = []
        for name, p in parts.items():
            name = str(name or '').strip()
            if not name or not isinstance(p, dict) or not p.get('paths') or h.get('archive_part'):
                continue
            block = {k: v for k, v in a.items() if k in self.ARCHIVE_PART_INHERITS}
            block.update({k: v for k, v in p.items() if k != 'parts'})
            block.setdefault('exclude', [])
            out.append(dict(h, alias=f'{h["alias"]}-{name}', desc=dict(h['desc'], archive=block),
                            archive_of=h['alias'], archive_part=name))
        return out

    def _archive_host(self, ctx, name, project=None):
        """The host named, or the part of a host's archive named exactly <host>-<part> (never a guess: one host's
        name, else one part's)."""
        r = self._get_host(ctx, name, project=project)
        if r.get('return', 1) == 0 or not name or any(c in str(name) for c in '*?'):
            return r
        s = self._select(ctx, '*', None, None, None)
        found = [p for h in ((s.get('hosts') or []) if s.get('return', 1) == 0 else []) for p in self._archive_parts(h)
                 if p['alias'] == name]
        return {'return': 0, 'host': found[0]} if len(found) == 1 else r

    def _archive_block(self, h, to=None, paths=None, exclude=None, keep=None, incremental=None, protect=None):
        """The "archive:" block of a host with its defaults, and the command line's words over it."""
        a = h['desc'].get('archive') if isinstance(h['desc'].get('archive'), dict) else {}
        # the run's own choice (--incremental=yes|no, the page's switch) over the block's
        inc = a.get('incremental', False) if incremental in (None, '') else incremental
        if isinstance(inc, str):
            inc = inc.strip().lower() in ('1', 'yes', 'true', 'on')

        def words(v, dflt):
            if v in (None, '', True):
                v = dflt
            # a bare ~ in a YAML list is null: read as the home it was meant to be
            return [('~' if x is None else str(x).strip()) for x in (v.split(',') if isinstance(v, str) else v)
                    if x is None or str(x).strip()]

        # the key the archives are locked for (a person's or a team's key of cx protection.key): the run's own word
        # over the block's; "no" for a run that is not locked
        lock_for = a.get('protect') if protect in (None, '', True) else protect
        lock_for = '' if lock_for in (None, False) or str(lock_for).strip().lower() in ('', 'no', 'false', 'off', '0', 'none') \
            else str(lock_for).strip()

        try:
            k = int(keep if keep not in (None, '', True) else a.get('keep', 1))
        except (TypeError, ValueError):
            k = 1
        return {'paths': words(paths, a.get('paths') or ARCHIVE_DEFAULT_PATHS),
                'exclude': words(exclude, a.get('exclude') if a.get('exclude') is not None else ARCHIVE_DEFAULT_EXCLUDE),
                'to': words(to, a.get('to') or []), 'keep': max(k, 1),
                'incremental': bool(inc), 'full_every': str(a.get('full_every') or '30d'),
                'every': str(a.get('every') or '7d'), 'level': int(a.get('level', 3)), 'protect': lock_for,
                # the machine archives itself onto its own drives (a fleet machine with its drive attached)
                'on_host': bool(a.get('on_host', False))}

    @staticmethod
    def _drive_roots():
        """The labelled drives mounted on this machine -> {label: {root, size, free}} (Windows: the volumes with a letter;
        Linux: lsblk's labels and mount points; macOS: /Volumes)."""
        out = {}
        try:
            if os.name == 'nt':
                cmd = ('Get-Volume | Where-Object { $_.DriveLetter -and $_.FileSystemLabel } | '
                       'Select-Object DriveLetter,FileSystemLabel,Size,SizeRemaining | ConvertTo-Json -Compress')
                p = subprocess.run(['powershell', '-NoProfile', '-Command', cmd], capture_output=True, text=True,
                                   timeout=60, stdin=subprocess.DEVNULL)
                data = json.loads(p.stdout or '[]')
                for v in data if isinstance(data, list) else [data]:
                    out[str(v['FileSystemLabel'])] = {'root': f'{v["DriveLetter"]}:\\', 'size': int(v.get('Size') or 0),
                                                      'free': int(v.get('SizeRemaining') or 0)}
            elif sys.platform == 'darwin':
                for name in os.listdir('/Volumes'):
                    root = os.path.join('/Volumes', name)
                    if os.path.ismount(root):
                        u = shutil.disk_usage(root)
                        out[name] = {'root': root, 'size': u.total, 'free': u.free}
            else:
                p = subprocess.run(['lsblk', '-J', '-b', '-o', 'LABEL,MOUNTPOINT'], capture_output=True, text=True,
                                   timeout=60, stdin=subprocess.DEVNULL)

                def walk(devs):
                    for d in devs or []:
                        if d.get('label') and d.get('mountpoint'):
                            u = shutil.disk_usage(d['mountpoint'])
                            out[d['label']] = {'root': d['mountpoint'], 'size': u.total, 'free': u.free}
                        walk(d.get('children'))
                walk(json.loads(p.stdout or '{}').get('blockdevices'))
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            pass
        return out

    def _ssh_popen(self, h, script):
        """The host's bash reading a script from stdin, its stdout and stderr as pipes (the archive's stream); the host
        that is this machine (it archives itself onto its own drives, 2026-11-11): the local bash."""
        if self._here(h):
            cmd = ['bash', '-s']
        else:
            r = self._ssh_parts(h)
            if r['return'] > 0:
                return r
            cmd = r['cmd'] + ' "bash -s"' if os.name == 'nt' else shlex.split(r['cmd']) + ['bash -s']
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p.stdin.write(script.encode('utf-8'))
        p.stdin.close()
        return {'return': 0, 'process': p}

    # du in bytes on the host (macOS: du -sk, in KiB) - a part of the OS, as sudo is
    ARCHIVE_DU = ('DU() { sudo -n du -sb --apparent-size "$1" 2>/dev/null | cut -f1; }\n'
                  'if [ "$(uname -s)" = Darwin ]; then DU() { sudo -n du -sk "$1" 2>/dev/null | awk \'{print $1 * 1024}\'; }; fi\n')

    def _archive_tools(self, h):
        """GNU tar and zstd on the machine that runs tar, set up by cMeta there: "cx task run setup gnu-tar" and "zstd"
        (found, else installed; -q: without asking) -> {return, TAR, ZSTD, text, warning}. A host without cMeta, or
        whose cmeta-aops has no such tool yet: the tool from its PATH, with a warning; neither: an error."""
        alias = h.get('archive_of') or h['alias']        # a part of a host's archive runs on its host
        uses = self.cmeta.get('uses_artifacts') or {}
        got, why = {}, {}
        if self._here(h):
            for var, key in ARCHIVE_TOOLS:
                r = self.cm.access({'category': self.cmeta['uses_categories']['task'], 'command': 'run',
                                    'arg1': uses['task::setup'], 'name': uses[key], 'con': False, 'quiet': True})
                if r.get('return', 1) == 0 and r.get('path'):
                    got[var] = (r['path'], str(r.get('version') or ''))
                else:
                    why[var] = str(r.get('error') or 'no path')
        else:
            words = [f'cx task run setup {uses[key]} -q -j' for _, key in ARCHIVE_TOOLS]
            r = self.run_({'control': {'con': False, 'quiet': True}}, arg1=alias, arg2='; echo CMETA-TOOL-END; '.join(words),
                          capture=True, timeout=1800)
            outs = list((r.get('outputs') or {}).values())
            stdout = str(outs[0].get('stdout', '')) if outs else ''
            stderr = str(outs[0].get('stderr', '')) if outs else str(r.get('error', ''))
            for (var, key), part in zip(ARCHIVE_TOOLS, stdout.split('CMETA-TOOL-END') + ['', '']):
                i = part.rfind('\n{')
                try:
                    data = json.loads(part[i + 1:] if i >= 0 else part.strip() or 'null')
                except ValueError:
                    data = None
                if isinstance(data, dict) and data.get('return', 1) == 0 and data.get('path'):
                    got[var] = (data['path'], str(data.get('version') or ''))
                else:
                    why[var] = (str(data.get('error')) if isinstance(data, dict) and data.get('error') else
                                (stderr.strip().splitlines() or ['no cx there'])[-1][:200])
        # what cMeta could not set up: from the host's PATH (GNU tar only - gtar first, the name Homebrew gives it)
        warning = ''
        if why:
            probe = ('export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"\n'
                     'for t in gtar tar; do p=$(command -v $t 2>/dev/null) && "$p" --version 2>/dev/null | grep -q "GNU tar" '
                     '&& { echo "TAR $p"; break; }; done\np=$(command -v zstd 2>/dev/null) && echo "ZSTD $p"\n')
            rc, out, err = self._ssh_io(h, 'bash -s', data=probe.encode('utf-8'), timeout=120)
            found = dict(l.split(' ', 1) for l in out.decode('utf-8', 'replace').splitlines() if l[:4] in ('TAR ', 'ZSTD'))
            for var in list(why):
                if found.get(var):
                    got[var] = (found[var].strip(), '')
            missing = [v for v in why if v not in got]
            if missing:
                names = {'TAR': 'GNU tar (cx tool install gnu-tar)', 'ZSTD': 'zstd (cx tool install zstd)'}
                return self.cm.error(f'{alias}: ' + '; '.join(f'{names[v]} - cMeta could not set it up there ({why[v]}) '
                                                              f'and it is not on its PATH' for v in missing))
            warning = ('; '.join(f'{"GNU tar" if v == "TAR" else "zstd"} from the PATH ({why[v]})' for v in why) +
                       ' - cMeta sets it up there once the host has cMeta with the tools gnu-tar and zstd (cmeta-aops)')
        text = ', '.join(f'{"GNU tar" if v == "TAR" else "zstd"} {got[v][1] or ""} ({got[v][0]})'.replace('  ', ' ')
                         for v, _ in ARCHIVE_TOOLS)
        return {'return': 0, 'TAR': got['TAR'][0], 'ZSTD': got['ZSTD'][0], 'text': text, 'warning': warning}

    @staticmethod
    def _archive_tools_script(tools):
        """The script's TAR and ZSTD: the paths the tools were set up at."""
        return f'TAR={shlex.quote(tools["TAR"])}; ZSTD={shlex.quote(tools["ZSTD"])}\n'

    @staticmethod
    def _archive_paths_script(block):
        """The lines of bash that turn the block's paths and exclusions into arrays relative to / (~: $HOME), the paths
        that do not exist left out (MISSING).

        A path exists when tar will find it: tar reads through sudo (sudo -n "$TAR" in _archive_stream), so EXISTS asks
        sudo too - a path inside another account's home of mode 700 is not seen by the login user, and such a part was
        "none of the paths exists on the host" with nothing sent. The user's own test comes first (no sudo call for a
        path the user sees); where sudo -n does not answer (no sudo there, a password asked) it alone decides, as before.
        The estimate's test of an excluded path is EXISTS as well."""
        lines = ['EXISTS() { [ -e "$1" ] || sudo -n test -e "$1" 2>/dev/null; }',
                 'P=(' + ' '.join(_archive_rel(p) for p in block['paths']) + ')',
                 'X=(' + ' '.join(_archive_rel(p) for p in block['exclude']) + ')',
                 # "/" is its top folders (2026-12-31: as "" tar got an empty name and du measured /proc - 141.6 TB),
                 # less the excluded ones and the file systems without files of their own (proc, sysfs, tmpfs ...)
                 'P2=(); for p in "${P[@]}"; do if [ -n "$p" ]; then P2+=("$p"); continue; fi; '
                 'for d in /* /.[!.]* /..?*; do { [ -e "$d" ] || [ -L "$d" ]; } || continue; d=${d#/}; s=; '
                 'for x in "${X[@]}"; do [ "$x" = "$d" ] && s=excluded; done; '
                 'case "$(stat -f -c %T "/$d" 2>/dev/null)" in proc|sysfs|tmpfs|devtmpfs|devpts|cgroup*|ramfs|securityfs|debugfs|tracefs|efivarfs|pstore|bpf|configfs|fusectl|mqueue|hugetlbfs|autofs) s=${s:-virtual};; esac; '
                 'if [ -n "$s" ]; then printf "ROOT-LEFT-OUT /%s %s\\n" "$d" "$s" >&2; else P2+=("$d"); fi; done; done; P=("${P2[@]}")',
                 'E=(); MISSING=(); for p in "${P[@]}"; do if EXISTS "/$p"; then E+=("$p"); else MISSING+=("/$p"); fi; done']
        return '\n'.join(lines) + '\n'

    def _archive_estimate(self, h, block, con=False):
        """The bytes tar will read on the host (du of the paths, less the excluded ones) - the base of the percentage.
        A line every 10 s while it measures (2026-11-11: ten silent minutes on a big VM): the paths done, the one now."""
        script = ('cd / || exit 9\n' + self.ARCHIVE_DU + self._archive_paths_script(block) +
                  'for p in "${E[@]}"; do printf "MEASURING /%s\\n" "$p"; printf "SIZE %s /%s\\n" "$(DU "/$p")" "$p"; done\n'
                  # an excluded path counts only inside an archived one (~/.cache is no part of /etc)
                  'for p in "${X[@]}"; do for e in "${E[@]}"; do if [[ "$p" == "$e"/* ]] && EXISTS "/$p"; then '
                  'printf "MEASURING /%s\\n" "$p"; printf "EXCL %s /%s\\n" "$(DU "/$p")" "$p"; fi; done; done\n'
                  'for p in "${MISSING[@]}"; do printf "MISSING %s\\n" "$p"; done\n'
                  'sudo -n true 2>/dev/null || echo NOSUDO\n')
        r = self._ssh_popen(h, script)
        if r['return'] > 0:
            return r
        p = r['process']
        lines, errs = [], []

        def read_lines():
            for raw in iter(p.stdout.readline, b''):         # to the end of the stream (an empty line is no end)
                lines.append(raw.decode('utf-8', 'replace').rstrip('\r\n'))
        reader = threading.Thread(target=read_lines, daemon=True)
        ereader = threading.Thread(target=lambda: errs.append(p.stderr.read()), daemon=True)
        reader.start()
        ereader.start()
        t0 = last = time.monotonic()
        while reader.is_alive():
            reader.join(timeout=1)
            now = time.monotonic()
            if now - t0 > 3600:
                p.kill()
                return self.cm.error(f'{h["alias"]}: measuring the sizes took longer than an hour')
            if con and now - last >= ARCHIVE_PROGRESS_EVERY:
                last = now
                done = [l.split(' ', 2) for l in list(lines) if l.startswith('SIZE ')]
                current = [l[len('MEASURING '):] for l in list(lines) if l.startswith('MEASURING ')]
                print(f'    measuring what to read on the host {_dur_text(now - t0)}: '
                      + (', '.join(f'{x[2] if len(x) > 2 else "?"} {_size_text(int(x[1])) if x[1:2] and x[1].isdigit() else "?"}' for x in done) or 'nothing yet')
                      + (f'; now {current[-1]}' if current and len(current) > len(done) else ''), flush=True)
        p.wait()
        ereader.join(timeout=5)
        out, err = '\n'.join(lines).encode('utf-8'), (errs[0] if errs else b'')
        text = out.decode('utf-8', 'replace')
        need = [l[len('CMETA-NEED '):] for l in text.splitlines() if l.startswith('CMETA-NEED ')]
        if need:
            return self.cm.error(f'{h["alias"]}: {need[0]}')
        if 'NOSUDO' in text:
            return self.cm.error(f'{h["alias"]}: sudo asks a password there - an archive of the whole host needs passwordless sudo')
        size = sum(int(l.split()[1]) for l in text.splitlines() if l.startswith('SIZE ') and l.split()[1:2] and l.split()[1].isdigit())
        size -= sum(int(l.split()[1]) for l in text.splitlines() if l.startswith('EXCL ') and l.split()[1:2] and l.split()[1].isdigit())
        missing = [l.split(' ', 1)[1] for l in text.splitlines() if l.startswith('MISSING ')]
        left = [l.split(' ', 1)[1] for l in err.decode('utf-8', 'replace').splitlines() if l.startswith('ROOT-LEFT-OUT ')]
        if con and left:
            print('    "/" is its top folders, without: ' + ', '.join(left), flush=True)
        if size <= 0 and not missing:
            return self.cm.error(f'{h["alias"]}: the sizes could not be read (ssh exit {r["process"].returncode}): '
                                 + ((err.decode('utf-8', 'replace').strip()[-300:] + ' ' + text.strip()[-300:]).strip() or 'no answer'))
        return {'return': 0, 'bytes': max(size, 0), 'missing': missing, 'root_left_out': left}

    def _archive_stream(self, h, block, part, estimate, con, tools, snar='', fresh=False, lock=None, checking=True):
        """sudo tar | zstd on the host, its stdout written to part: a line every 10 s (read of the estimate, the speed,
        the time left; an increment - estimate 0 - says what it has read so far). tools: the paths of GNU tar and zstd
        there (_archive_tools). snar: tar's snapshot file on the host (--listed-incremental), removed first when fresh
        (a full archive of a new chain). lock: a protected archive - what comes is sealed into part as it arrives
        (written and sha256 are then the locked file's). -> read, written, sha256, seconds, tar_exit, warnings."""
        inc = (f' --listed-incremental={shlex.quote(snar)} --no-check-device' if snar else '')
        script = ('set -o pipefail\ncd / || exit 9\n' + self._archive_tools_script(tools) + self._archive_paths_script(block) +
                  'XA=(); for x in "${X[@]}"; do XA+=("--exclude=$x"); done\n' +
                  (f'umask 077; mkdir -p {shlex.quote(os.path.dirname(snar))} || exit 9\n' if snar else '') +
                  (f'sudo -n rm -f {shlex.quote(snar)}\n' if snar and fresh else '') +
                  'printf "CMETA-ARCHIVE-START\\n"\n'
                  f'sudo -n "$TAR" --create --file=- --numeric-owner --anchored "${{XA[@]}}"{inc} --warning=no-file-changed '
                  f'--warning=no-file-removed --warning=no-file-shrank --ignore-failed-read --checkpoint=1000 '
                  f'--checkpoint-action=echo="CMETA-CHECKPOINT %u" -- "${{E[@]}}" < /dev/null | "$ZSTD" -T0 -{block["level"]} -q -c\n'
                  'echo "CMETA-TAR-EXIT ${PIPESTATUS[0]} ${PIPESTATUS[1]}" >&2\n')
        r = self._ssh_popen(h, script)
        if r['return'] > 0:
            return r
        p = r['process']
        st = {'read': 0, 'exit': None, 'warnings': 0, 'lines': []}

        def errors():
            for raw in iter(p.stderr.readline, b''):
                line = raw.decode('utf-8', 'replace').rstrip()
                m = re.search(r'CMETA-CHECKPOINT (\d+)', line)
                if m:
                    st['read'] = int(m.group(1)) * ARCHIVE_RECORD
                elif line.startswith('CMETA-TAR-EXIT'):
                    st['exit'] = [int(x) if x.isdigit() else -1 for x in line.split()[1:3]]
                elif line.strip():
                    st['warnings'] += 1
                    if len(st['lines']) < 200:
                        st['lines'].append(line)
                    if con and st['warnings'] <= 5:
                        print(f'    tar: {line[:180]}', flush=True)
        reader = threading.Thread(target=errors, daemon=True)
        reader.start()

        head, started = b'', False
        t0 = last = time.monotonic()
        window = [(t0, 0)]
        last_data = t0
        with open(part, 'wb') as f:
            # what comes is counted and hashed as it is written; a protected archive is sealed on the way (the lock
            # writes the file: a thread behind sink.write), so that nothing plain is ever written here
            out = _HashWriter(f)
            sink = None
            try:
                while True:
                    chunk = p.stdout.read1(1 << 20)          # what has come, so that the line every 10 s never waits for a full MiB
                    if not chunk:
                        break
                    last_data = time.monotonic()
                    if not started:
                        head += chunk
                        i = head.find(ARCHIVE_MARK)
                        if i < 0:
                            if len(head) > (1 << 20):
                                p.kill()
                                return self.cm.error(f'{h["alias"]}: the host sent something else than an archive: {head[:200]!r}')
                            continue
                        chunk, started = head[i + len(ARCHIVE_MARK):], True
                        sink = lock.writer(out.write) if lock else out
                    sink.write(chunk)
                    written = out.n
                    now = time.monotonic()
                    if con and now - last >= ARCHIVE_PROGRESS_EVERY:
                        last = now
                        window = [w for w in window if now - w[0] <= 30] + [(now, st['read'])]
                        rate = (window[-1][1] - window[0][1]) / max(window[-1][0] - window[0][0], 1e-6) if len(window) > 1 else 0
                        if rate <= 0:
                            rate = st['read'] / max(now - t0, 1e-6)
                        if estimate:
                            left = max(estimate - st['read'], 0)
                            eta = _dur_text(left / rate) if rate > 0 else '?'
                            print(f'    {h["alias"]} {_dur_text(now - t0)}: {_size_text(st["read"])} of ~{_size_text(estimate)} read '
                                  f'({min(100 * st["read"] / estimate, 100):.0f}%), {_size_text(rate)}/s, archive {_size_text(written)}, '
                                  f'ETA {eta}', flush=True)
                        else:
                            # an increment: only what changed is read - no share of the whole to tell
                            print(f'    {h["alias"]} {_dur_text(now - t0)}: {_size_text(st["read"])} read so far (only what changed), '
                                  f'{_size_text(rate)}/s, archive {_size_text(written)}', flush=True)
                if lock and sink is not None:
                    sink.close()                             # the last piece sealed and written
            except Exception as e:                           # the drive, or the lock
                p.kill()
                if lock and sink is not None:
                    sink.abandon()
                return self.cm.error(f'{h["alias"]}: the archive could not be written: {type(e).__name__}: {e}')
        written, sha = out.n, out.sha
        p.wait()
        reader.join(timeout=10)
        seconds = time.monotonic() - t0
        if not started:
            return self.cm.error(f'{h["alias"]}: no archive came (ssh exit {p.returncode}): ' + ' | '.join(st['lines'][-3:]))
        codes = list(st['exit'] or []) + [None, None]
        tar_rc, zstd_rc = codes[0], codes[1]
        # tar: 0 done, 1 some files changed or vanished while read (the archive is good), 2 a fatal error
        if tar_rc is None or tar_rc > 1 or zstd_rc not in (0, None):
            return self.cm.error(f'{h["alias"]}: tar ended with {tar_rc}, zstd with {zstd_rc}: ' + ' | '.join(st['lines'][-3:]))
        if con:
            print(f'    {h["alias"]} {_dur_text(seconds)}: ' + (f'{_size_text(st["read"])} read, ' if st['read'] else '')
                  + f'archive {_size_text(written)} - the stream ended' + ('; checking it' if checking else ''), flush=True)
        return {'return': 0, 'read': st['read'], 'written': written, 'sha256': sha.hexdigest(), 'seconds': round(seconds),
                'tar_exit': tar_rc, 'warnings': st['warnings'], 'warning_lines': st['lines']}

    def _archive_check(self, path, con, label, lock=None):
        """The archive read through to its end (the zstd frames and every tar header): its entries and content bytes.
        A line every 10 s from a thread of its own (one big file inside keeps the loop over the entries quiet for
        minutes): the entries so far, and the share of the archive's file read back with the speed and the time left.
        zstd: Python's own (3.14+), else the zstd tool of cMeta here; neither - size checks only (checked: false)."""
        proc = raw = plain = feeder = ticker = None
        feed_error = []
        done = threading.Event()
        st = {'n': 0, 'total': 0}
        try:
            t0 = time.monotonic()
            size = os.path.getsize(path)
            # what is read of the file is counted, for the share done (a locked archive: of the locked file itself)
            raw = _CountingReader(open(path, 'rb'))
            # a protected archive is read back through its lock, with the key of this one file still in memory:
            # every piece is checked before it is handed on, and the file is read to its very end
            plain = lock.reader(raw) if lock else raw

            def tick():
                window = [(t0, 0)]
                while not done.wait(ARCHIVE_PROGRESS_EVERY):
                    now, pos = time.monotonic(), raw.pos
                    window = [w for w in window if now - w[0] <= 30] + [(now, pos)]
                    rate = (window[-1][1] - window[0][1]) / max(window[-1][0] - window[0][0], 1e-6) if len(window) > 1 else 0
                    if rate <= 0:
                        rate = pos / max(now - t0, 1e-6)
                    print(_archive_check_line(label, now - t0, st['n'], st['total'], pos, size, rate), flush=True)
            if con:
                ticker = threading.Thread(target=tick, name='cmeta-archive-check', daemon=True)
                ticker.start()

            try:
                from compression import zstd as _z      # noqa: F401 - tarfile reads zstd through it
                tf = tarfile.open(fileobj=plain, mode='r|zst')
            except ImportError:
                r = self._local_tool('tool::zstd')
                if r['return'] > 0:
                    if lock:
                        while plain.read(1 << 20):          # no zstd here: the lock itself is read to its end
                            pass
                        return {'ok': True, 'entries': None, 'bytes': None, 'checked': False, 'error': ''}
                    return {'ok': size > 0, 'entries': None, 'bytes': None, 'checked': False, 'error': ''}
                # the zstd tool is fed by this process (not given the file's name), so that what it has read is counted
                proc = subprocess.Popen([r['path'], '-dc', '-q'], stdout=subprocess.PIPE, stdin=subprocess.PIPE)

                def feed():
                    try:
                        for piece in iter(lambda: plain.read(1 << 20), b''):
                            proc.stdin.write(piece)
                    except Exception as e:
                        feed_error.append(e)
                    finally:
                        try:
                            proc.stdin.close()
                        except OSError:
                            pass
                feeder = threading.Thread(target=feed, daemon=True)
                feeder.start()
                tf = tarfile.open(fileobj=proc.stdout, mode='r|')
            with tf:
                for m in tf:
                    st['n'] += 1
                    st['total'] += m.size if m.isfile() else 0
            n, total = st['n'], st['total']
            if lock and feeder is None:
                while plain.read(1 << 20):                  # past tar's end, to the lock's own end: a cut file shows here
                    pass
            if feeder:
                feeder.join()
                if feed_error:
                    return {'ok': False, 'entries': n, 'bytes': total, 'checked': True,
                            'error': f'the {"locked " if lock else ""}archive does not read: {feed_error[0]}'}
            if proc and proc.wait() != 0:
                return {'ok': False, 'entries': n, 'bytes': total, 'checked': True, 'error': f'zstd ended with {proc.returncode}'}
            done.set()
            if ticker:
                ticker.join(timeout=5)
            if con:
                print(f'    checked: {n:,} entries, {_size_text(total)} of content in {_size_text(size)} '
                      f'in {_dur_text(time.monotonic() - t0)}', flush=True)
            return {'ok': n > 0, 'entries': n, 'bytes': total, 'checked': True, 'error': '' if n else 'no entry'}
        except Exception as e:      # a truncated or damaged archive
            return {'ok': False, 'entries': 0, 'bytes': 0, 'checked': False, 'error': f'{type(e).__name__}: {e}'}
        finally:
            done.set()
            if ticker:
                ticker.join(timeout=5)
            if proc and proc.poll() is None:
                proc.kill()
            if plain is not None and plain is not raw:
                plain.close()
            if raw is not None:
                raw.close()

    @staticmethod
    def _archive_copy(src, folder, sha256, con, label='copy', steps=None):
        """The archive (and its .json) copied into folder, a line every 10 s, then read back: its sha256 must be the
        stream's. steps: (the number of the copy's step, the run's steps) - the copy and its read-back then say their
        step first ("step 3 of 4: ..."). -> path."""
        os.makedirs(folder, exist_ok=True)
        dst = os.path.join(folder, os.path.basename(src))
        size = os.path.getsize(src)
        t0 = last = time.monotonic()
        done = 0
        if con and steps:
            print(f'    step {steps[0]} of {steps[1]}: {label} - {_size_text(size)}', flush=True)
        try:
            with open(src, 'rb') as fi, open(dst + '.part', 'wb') as fo:
                while True:
                    chunk = fi.read(8 << 20)
                    if not chunk:
                        break
                    fo.write(chunk)
                    done += len(chunk)
                    now = time.monotonic()
                    if con and now - last >= ARCHIVE_PROGRESS_EVERY:
                        last = now
                        rate = done / max(now - t0, 1e-6)
                        print(f'    {label} {_dur_text(now - t0)}: {_size_text(done)} of {_size_text(size)} ({100 * done / max(size, 1):.0f}%), '
                              f'{_size_text(rate)}/s, ETA {_dur_text((size - done) / rate) if rate else "?"}', flush=True)
            # the copy read back to its end - as long as the copy itself on a slow drive: a line every 10 s too
            if con:
                print(f'    {label}: copied, reading it back to check it', flush=True)
                if steps:
                    print(f'    step {steps[0] + 1} of {steps[1]}: {label} read back to its end, its sha256 compared', flush=True)
            sha = hashlib.sha256()
            t1 = last = time.monotonic()
            got = 0
            with open(dst + '.part', 'rb') as f:
                for chunk in iter(lambda: f.read(8 << 20), b''):
                    sha.update(chunk)
                    got += len(chunk)
                    now = time.monotonic()
                    if con and now - last >= ARCHIVE_PROGRESS_EVERY:
                        last = now
                        rate = got / max(now - t1, 1e-6)
                        print(f'    {label} read back {_dur_text(now - t1)}: {_size_text(got)} of {_size_text(size)} '
                              f'({100 * got / max(size, 1):.0f}%), {_size_text(rate)}/s, '
                              f'ETA {_dur_text((size - got) / rate) if rate else "?"}', flush=True)
            if sha256 and sha.hexdigest() != sha256:
                os.remove(dst + '.part')
                return {'return': 1, 'error': 'the copy does not read back the same (sha256)'}
            os.replace(dst + '.part', dst)
            if os.path.isfile(src + '.json'):
                shutil.copy2(src + '.json', dst + '.json')
        except OSError as e:
            try:
                os.remove(dst + '.part')
            except OSError:
                pass
            return {'return': 1, 'error': str(e)}
        if con:
            print(f'    {label}: {_size_text(size)} in {_dur_text(time.monotonic() - t0)}, read back: the same', flush=True)
        return {'return': 0, 'path': dst}

    @staticmethod
    def _archive_prune(folder, alias, keep, keep_name=None):
        """The host's chains in folder beyond the newest keep removed - a chain whole: its full archive, its increments
        (each with its .json) and its snapshot file; never the chain of keep_name. Without increments a chain is one
        archive, so keep counts archives as it always did. -> the paths of the archives removed."""
        chains = _archive_chains(folder, alias)
        removed = []
        for c in chains[:-keep] if keep > 0 else []:
            parts = ([c['full']] if c['full'] else []) + c['increments']
            if keep_name and keep_name in parts:
                continue
            for n in parts:
                p = os.path.join(folder, n)
                for q in (p, p + '.json'):
                    try:
                        os.remove(q)
                    except OSError:
                        pass
                removed.append(p)
            if c['snar']:
                try:
                    os.remove(os.path.join(folder, c['snar']))
                except OSError:
                    pass
        return removed

    def _archive_copy_only(self, h, block, present, folders, con):
        """The newest chain of the host (a full archive and its increments) on any present drive, completed on the
        others: the parts each lacks, in order, and the chain's snapshot file; then their older chains removed."""
        alias = h['alias']
        r = self._archive_chains_sync(alias, present, folders, con)
        if r['return'] > 0:
            return r
        if not r['chain']:
            return self.cm.error(f'{alias}: no archive on {", ".join(present)} to copy')
        for d in r['copied']:
            self._archive_prune(folders[d], alias, block['keep'], keep_name=r['newest'])
        if con:
            print(f'    {r["newest"]}: ' + (f'copied to {", ".join(r["copied"])}' if r['copied'] else 'every attached drive has it'))
        return {'return': 0, 'host': alias, 'archive': r['newest'], 'copied': r['copied']}

    def _archive_remote_state(self, h):
        """What a machine that archives itself keeps, asked from it ("cx host archives <it> -j" there): its drives, its
        archives on them, its runs, its estimate -> the host entry's keys (+ drives, reached, error)."""
        r = self.run_({'control': {'con': False, 'quiet': True}}, arg1=h['alias'], arg2=f'cx host archives {h["alias"]} -j -q',
                      capture=True, timeout=90)
        out = ''.join(str(o.get('stdout', '')) for o in (r.get('outputs') or {}).values()) if not r.get('return') else ''
        i = out.find('\n{')
        try:
            data = json.loads(out[i + 1:] if i >= 0 else out)
        except ValueError:
            return {'reached': False, 'error': (r.get('error') or out.strip()[-300:] or 'no answer')}
        mine = next((x for x in data.get('hosts') or [] if x.get('host') == h['alias']), {})
        state = {k: mine.get(k) for k in ('archives', 'last_run', 'last_success', 'estimate', 'incremental', 'full_every')
                 if k in mine}
        state.update(reached=True, drives=data.get('drives') or {},
                     runs=[x for x in data.get('runs') or [] if x.get('host') == h['alias']][-20:])
        return state

    def _archive_walk_py(self, block, con, skip=()):
        """What the Python archiver reads on this machine (Windows): every folder, file and link under the block's paths,
        the excluded ones and skip (the archive's own folders) left out; links and junctions are not followed, online-only
        files (OneDrive) are left where they are -> {entries: [(name, path, kind 'd'|'f'|'l', size, mtime_ns, link)],
        bytes, files, missing, skipped, warnings}. A line every 10 s while it walks."""
        home = os.path.expanduser('~')
        roots = [_win_abs(p, home) for p in block['paths']]
        excl = {_win_abs(p, home).lower() for p in block['exclude']} | {os.path.normpath(s).lower() for s in skip if s}
        entries, missing, warnings = [], [], []
        total = files = 0
        skipped = {'junctions': 0, 'online-only files': 0}
        t0 = last = time.monotonic()
        seen = set()

        def add(path, st, is_link):
            nonlocal total, files
            name = _win_tar_name(path)
            if is_link:
                try:
                    entries.append((name, path, 'l', 0, 0, os.readlink(_win_long(path))))
                except OSError as e:
                    warnings.append(f'{path}: {e.strerror or e}')
                return False
            attrs = getattr(st, 'st_file_attributes', 0)
            if stat_isdir(st):
                # a junction or a mount point (the profile's "Application Data", "My Documents" ...): not followed; a
                # folder of a cloud provider is a reparse point too, of another kind - walked as any folder
                if attrs & WIN_REPARSE_POINT and getattr(st, 'st_reparse_tag', 0) == WIN_MOUNT_POINT:
                    skipped['junctions'] += 1
                    return False
                entries.append((name, path, 'd', 0, st.st_mtime_ns, ''))
                return True
            if attrs & WIN_ONLINE_ONLY:
                skipped['online-only files'] += 1
                return False
            entries.append((name, path, 'f', st.st_size, st.st_mtime_ns, ''))
            total += st.st_size
            files += 1
            return False

        def stat_isdir(st):
            return (st.st_mode & 0o170000) == 0o040000

        for root in roots:
            if root.lower() in seen or root.lower() in excl:
                continue
            seen.add(root.lower())
            try:
                st = os.stat(_win_long(root))
            except OSError:
                missing.append(root)
                continue
            stack = [root] if add(root, st, False) else []
            while stack:
                d = stack.pop()
                try:
                    with os.scandir(_win_long(d)) as it:
                        items = list(it)
                except OSError as e:
                    warnings.append(f'{d}: {e.strerror or e}')
                    continue
                for e in items:
                    path = os.path.join(d, e.name)
                    if path.lower() in excl:
                        continue
                    try:
                        link = e.is_symlink()
                        st = None if link else e.stat(follow_symlinks=False)
                    except OSError as x:
                        warnings.append(f'{path}: {x.strerror or x}')
                        continue
                    if add(path, st, link):
                        stack.append(path)
                now = time.monotonic()
                if con and now - last >= ARCHIVE_PROGRESS_EVERY:
                    last = now
                    print(f'    measuring what to read on this machine {_dur_text(now - t0)}: {files:,} files, '
                          f'{_size_text(total)} so far; now {d}', flush=True)
        if con:
            print(f'    measured in {_dur_text(time.monotonic() - t0)}: {files:,} files, '
                  f'{sum(1 for x in entries if x[2] == "d"):,} folders, {sum(1 for x in entries if x[2] == "l"):,} links, '
                  f'{_size_text(total)}' + ''.join(f'; {v:,} {k} left out' for k, v in skipped.items() if v)
                  + (f'; {len(warnings)} not readable' if warnings else ''), flush=True)
        return {'entries': entries, 'bytes': total, 'files': files, 'missing': missing, 'skipped': skipped,
                'warnings': warnings}

    def _archive_stream_py(self, walk, part, estimate, con, label, level, old, deleted, zlevel, lock=None, checking=True):
        """The walked entries as a tar.zst written to part - tarfile, then zstd (Python 3.14's own, else the zstd tool
        of cMeta): a full archive (level 0) every entry; an increment the files whose size or time differ from old (the
        snapshot of the part before), the new folders and links, and deleted (the names gone since) in
        .cmeta-archive/deleted.txt first. A line every 10 s -> {return, read, written, sha256, seconds, tar_exit,
        warnings, warning_lines, snapshot (the new one: what is in the chain once this part is), archived}."""
        try:
            from compression import zstd as pyzstd
        except ImportError:
            pyzstd = None
        st = {'read': 0, 'files': 0, 'last': time.monotonic(), 'warnings': 0, 'lines': []}
        t0 = st['last']
        window = [(t0, 0, 0)]
        raw = open(part, 'wb')
        hw = _HashWriter(raw)
        # a protected archive: what zstd gives is sealed into the file by the lock (a thread behind sealed.write)
        sealed = lock.writer(hw.write) if lock else None
        target = sealed if lock else hw
        proc = pump = None
        if pyzstd is not None:
            opts = {pyzstd.CompressionParameter.compression_level: zlevel}
            try:
                if pyzstd.CompressionParameter.nb_workers.bounds()[1] > 0:
                    opts[pyzstd.CompressionParameter.nb_workers] = min(os.cpu_count() or 1, 8)
            except (AttributeError, ValueError, pyzstd.ZstdError):
                pass
            zout = pyzstd.ZstdFile(target, 'wb', options=opts)
            how = 'zstd of Python'
        else:
            r = self._local_tool('tool::zstd')
            if r['return'] > 0:
                if sealed:
                    sealed.abandon()
                raw.close()
                return r
            proc = subprocess.Popen([r['path'], '-T0', f'-{zlevel}', '-q', '-c'], stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE)
            pump = threading.Thread(target=lambda: [target.write(c) for c in iter(lambda: proc.stdout.read(1 << 20), b'')],
                                    daemon=True)
            pump.start()
            zout = proc.stdin
            how = f'the zstd tool of cMeta ({r["path"]})'
        if con:
            print(f'    archiving with Python\'s tarfile and {how}', flush=True)

        def warn(text):
            st['warnings'] += 1
            if len(st['lines']) < 200:
                st['lines'].append(text)
            if con and st['warnings'] <= 5:
                print(f'    warning: {text[:180]}', flush=True)

        # the walk counted the files: their share tells the time left where small files go slowly (each opened file
        # is scanned - Windows Defender), the bytes' share where big ones do; the slower of the two
        files_total = walk.get('files') or 0

        def tick(n):
            st['read'] += n
            now = time.monotonic()
            if con and now - st['last'] >= ARCHIVE_PROGRESS_EVERY:
                st['last'] = now
                window[:] = [w for w in window if now - w[0] <= 30] + [(now, st['read'], st['files'])]
                span = max(window[-1][0] - window[0][0], 1e-6) if len(window) > 1 else 0
                rate = (window[-1][1] - window[0][1]) / span if span else 0
                frate = (window[-1][2] - window[0][2]) / span if span else 0
                if rate <= 0:
                    rate = st['read'] / max(now - t0, 1e-6)
                if frate <= 0:
                    frate = st['files'] / max(now - t0, 1e-6)
                files = f', {st["files"]:,} of {files_total:,} files' if files_total else ''
                if estimate:
                    left = [max(estimate - st['read'], 0) / rate if rate > 0 else None,
                            max(files_total - st['files'], 0) / frate if frate > 0 and files_total else None]
                    left = [x for x in left if x is not None]
                    print(f'    {label} {_dur_text(now - t0)}: {_size_text(st["read"])} of ~{_size_text(estimate)} read '
                          f'({min(100 * st["read"] / estimate, 100):.0f}%){files}, {_size_text(rate)}/s, archive {_size_text(hw.n)}, '
                          f'ETA {_dur_text(max(left)) if left else "?"}', flush=True)
                else:
                    print(f'    {label} {_dur_text(now - t0)}: {_size_text(st["read"])} read so far (only what changed){files} '
                          f'looked at, {_size_text(rate)}/s, archive {_size_text(hw.n)}', flush=True)

        snapshot, archived = {}, 0
        try:
            tf = tarfile.open(fileobj=zout, mode='w|', format=tarfile.PAX_FORMAT)
            if deleted:
                data = ('\n'.join(deleted) + '\n').encode('utf-8')
                ti = tarfile.TarInfo(ARCHIVE_META_DIR + '/deleted.txt')
                ti.size, ti.mtime, ti.mode = len(data), int(time.time()), 0o644
                tf.addfile(ti, io.BytesIO(data))
            for name, path, kind, size, mtime_ns, link in walk['entries']:
                prev = old.get(name) if level else None
                if kind == 'd':
                    snapshot[name] = 'd'
                    if prev == 'd':
                        continue
                    ti = tarfile.TarInfo(name)
                    ti.type, ti.mode, ti.mtime = tarfile.DIRTYPE, 0o755, mtime_ns // 1_000_000_000
                    tf.addfile(ti)
                elif kind == 'l':
                    snapshot[name] = ['l', link]
                    if prev == ['l', link]:
                        continue
                    ti = tarfile.TarInfo(name)
                    ti.type, ti.linkname, ti.mode = tarfile.SYMTYPE, link, 0o777
                    tf.addfile(ti)
                else:
                    st['files'] += 1
                    if prev == [size, mtime_ns]:
                        snapshot[name] = prev          # unchanged: in the chain already
                        tick(0)
                        continue
                    try:
                        f = open(_win_long(path), 'rb')
                    except OSError as e:
                        warn(f'{path}: {e.strerror or e}')      # in use, gone, denied: tried again by the next part
                        tick(0)
                        continue
                    with f:
                        try:
                            fs = os.fstat(f.fileno())
                            n, m = fs.st_size, fs.st_mtime_ns
                        except OSError:
                            n, m = size, mtime_ns
                        ti = tarfile.TarInfo(name)
                        ti.size, ti.mtime, ti.mode = n, m / 1e9, 0o644
                        reader = _ExactReader(f, n, tick)
                        tf.addfile(ti, reader)
                    if reader.short:
                        warn(f'{path}: ' + (reader.error or 'shrank while read') + ' - the rest is zeros; read again by the next part')
                    else:
                        snapshot[name] = [n, m]
                archived += 1
            tf.close()
            zout.close()
            if proc:
                proc.wait()
                pump.join()
                if proc.returncode != 0:
                    raise OSError(f'zstd ended with {proc.returncode}')
            if sealed:
                sealed.close()                               # the last piece sealed and written
        except Exception as e:
            try:
                if proc:
                    proc.kill()
            except OSError:
                pass
            if sealed:
                sealed.abandon()
            raw.close()
            return self.cm.error(f'{label}: the archive could not be written: {type(e).__name__}: {e}')
        raw.close()
        seconds = time.monotonic() - t0
        if con:
            print(f'    {label} {_dur_text(seconds)}: {_size_text(st["read"])} read, archive {_size_text(hw.n)} - written'
                  + ('; checking it' if checking else ''), flush=True)
        return {'return': 0, 'read': st['read'], 'written': hw.n, 'sha256': hw.sha.hexdigest(), 'seconds': round(seconds),
                'tar_exit': 1 if st['warnings'] else 0, 'warnings': st['warnings'], 'warning_lines': st['lines'],
                'snapshot': snapshot, 'archived': archived}

    def _local_tool(self, key):
        """A tool set up by cMeta on this machine (found, else installed; without asking) -> {return, path, version}."""
        uses = self.cmeta.get('uses_artifacts') or {}
        r = self.cm.access({'category': self.cmeta['uses_categories']['task'], 'command': 'run',
                            'arg1': uses['task::setup'], 'name': uses[key], 'con': False, 'quiet': True})
        if r.get('return', 1) > 0 or not r.get('path'):
            return self.cm.error(f'{key[6:]} could not be set up by cMeta here: {r.get("error", "no path")}')
        return {'return': 0, 'path': r['path'], 'version': str(r.get('version') or '')}

    def _archive_chains_sync(self, alias, present, folders, con):
        """The newest chain on the present drives - the newest full, with the most increments - made complete on every
        present drive: each part it lacks copied in order (read back by its sha256), the snapshot file copied over
        (it belongs to the newest part). -> {chain, newest (its newest part), copied (the drives that got a part)}."""
        best = None
        for d in present:
            for c in _archive_chains(folders[d], alias):
                if not c['full']:
                    continue
                key = (c['chain'], len(c['increments']))
                if best is None or key > best[0]:
                    best = (key, d, c)
        if best is None:
            return {'return': 0, 'chain': '', 'newest': '', 'copied': []}
        _, src, c = best
        parts = [c['full']] + c['increments']
        copied = []
        for d in present:
            if d == src:
                continue
            got = False
            for n in parts:
                if os.path.isfile(os.path.join(folders[d], n)):
                    continue
                sha = ''
                try:
                    with open(os.path.join(folders[src], n + '.json'), encoding='utf-8') as f:
                        sha = json.load(f).get('sha256', '')
                except (OSError, ValueError):
                    pass
                r = self._archive_copy(os.path.join(folders[src], n), folders[d], sha, con, label=f'copy to {d}')
                if r['return'] > 0:
                    return self.cm.error(f'{alias}: the copy of {n} to {d} failed: {r["error"]}')
                got = True
            if c['snar']:
                try:
                    os.makedirs(folders[d], exist_ok=True)
                    shutil.copy2(os.path.join(folders[src], c['snar']), os.path.join(folders[d], c['snar']))
                except OSError as e:
                    return self.cm.error(f'{alias}: the snapshot file of the chain could not be copied to {d}: {e}')
            if got:
                copied.append(d)
        return {'return': 0, 'chain': c['chain'], 'newest': parts[-1], 'copied': copied}

    def _archive_chain_plan(self, folder, alias, block, full=False):
        """What this run makes on the drive that gets the stream: a full archive (level 0: a new chain) or the next
        increment of its newest chain - only when incremental is on, that chain has its snapshot file and is younger
        than full_every. -> {level, chain, snar (its path, level > 0), reason}."""
        if not block['incremental']:
            return {'level': 0, 'chain': '', 'snar': '', 'reason': 'a full archive (incremental off)'}
        if full:
            return {'level': 0, 'chain': '', 'snar': '', 'reason': 'a full archive (asked for)'}
        chains = [c for c in _archive_chains(folder, alias) if c['full']]
        if not chains:
            return {'level': 0, 'chain': '', 'snar': '', 'reason': 'a full archive: the first of a new chain'}
        c = chains[-1]
        # a chain is of one kind: a locked part is never added to a plain chain, nor a plain one to a locked chain
        locked = bool(block.get('protect'))
        if any(_archive_is_locked(n) != locked for n in [c['full']] + c['increments']):
            return {'level': 0, 'chain': '', 'snar': '', 'reason': f'a full archive: the newest chain ({c["full"]}) is '
                    + ('not locked and this run is' if locked else 'locked and this run is not') + ' - a new chain starts'}
        # the snapshot of a locked chain is on this machine (it lists every name of the host), a plain chain's on the drive
        snar = self._archive_snapshot_path(alias, c['chain']) if locked else (os.path.join(folder, c['snar']) if c['snar'] else '')
        if not snar or not os.path.isfile(snar):
            return {'level': 0, 'chain': '', 'snar': '', 'reason': (
                f'a full archive: the snapshot of the chain of {c["chain"]} is not on this machine (a locked chain keeps it '
                f'here, never on a drive) - a new chain starts' if locked else
                f'a full archive: the newest one ({c["full"]}) was made without incremental - a new chain starts')}
        try:
            began = datetime.datetime.strptime(c['chain'], '%Y%m%d-%H%M')
        except ValueError:
            began = None
        if began and (datetime.datetime.now() - began).total_seconds() > _every_seconds(block['full_every']):
            return {'level': 0, 'chain': '', 'snar': '', 'reason': f'a full archive: the chain of {c["chain"]} is older '
                                                                  f'than full_every ({block["full_every"]})'}
        level = len(c['increments']) + 1
        return {'level': level, 'chain': c['chain'], 'snar': snar,
                'reason': f'increment {level} of the chain of {c["chain"]} (only what changed since its newest part)'}

    def _ssh_io(self, h, command, data=None, timeout=900):
        """One command on the host by ssh (this machine: its local bash), data on its stdin -> (exit code, stdout
        bytes, stderr text)."""
        if self._here(h):
            cmd = ['bash', '-c', command]
        else:
            r = self._ssh_parts(h)
            if r['return'] > 0:
                return 255, b'', r.get('error', '')
            cmd = r['cmd'] + ' "' + command + '"' if os.name == 'nt' else shlex.split(r['cmd']) + [command]
        try:
            p = subprocess.run(cmd, input=data if data is not None else b'', stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            return 255, b'', str(e)
        return p.returncode, p.stdout, p.stderr.decode('utf-8', 'replace')

    ############################################################
    # cx host restore <host> --archive (2026-11-12, the user: "restore ... untar learns .tar.zst, --chain, --until ...
    # a Restore button"): the parts of a chain, in order, from a drive here - each streamed into the host's zstd | sudo
    # tar (both set up by cMeta there; the increments with --listed-incremental=/dev/null, so their deletions apply).
    # A machine that archives itself restores from its own drives (the command run there); a Windows one through
    # "cx task run untar --chain" (its Python archiver's parts)
    def _restore_archive(self, ctx, h, archive, until, into, paths, drive, dry_run, yes, identity=None, passphrase_file=None,
                         passphrase_env=None):
        con = ctx['control'].get('con', False)
        alias = h['alias']
        block = self._archive_block(h)
        named = os.path.basename(str(archive).strip()) if isinstance(archive, str) and str(archive).strip().lower() not in ('', 'true', 'yes', '1') else ''
        if block['on_host'] and not self._here(h):
            def q(v):
                return f'"{v}"' if any(c.isspace() for c in str(v)) else str(v)
            words = [f'cx host restore {alias} --archive' + (f'={q(named)}' if named else '')]
            words += [f'--{k}={q(v)}' for k, v in (('until', until), ('into', into), ('paths', paths), ('drive', drive),
                                                   ('identity', identity), ('passphrase_file', passphrase_file),
                                                   ('passphrase_env', passphrase_env))
                      if v not in (None, '', True, False)]
            words += [w for w, on in (('--dry_run', dry_run), ('--yes', yes)) if on]
            if con:
                print(f'=== {alias} restores from its own drives: {" ".join(words)}', flush=True)
            return self.run_(ctx, arg1=alias, arg2=' '.join(words + ['-q']), timeout=None)

        py = self._here(h) and os.name == 'nt'
        drives = self._drive_roots()
        order = [drive] if drive else ([d for d in block['to'] if d in drives] + sorted(d for d in drives if d not in block['to']))
        found = None
        for d in order:
            if d not in drives:
                continue
            top, err = _archive_dir(drives[d]['root'])
            if err:
                return self.cm.error(f'{alias}: drive {d}: {err}')
            folder = os.path.join(top, alias)
            chains = [c for c in _archive_chains(folder, alias) if c['full']]
            if named:
                chains = [c for c in chains if named in [c['full']] + c['increments']]
            if chains:
                found = (d, folder, chains)
                break
        if not found:
            return self.cm.error(f'{alias}: ' + (f'{named} is on none of the drives attached here' if named else
                                                 'no archive of it on the drives attached here')
                                 + f' ({", ".join(order) or "no drive with a label"})')
        d, folder, chains = found

        # the parts: the chain of the part named (up to it), else the newest chain - cut at --until either way
        u = ''
        if until not in (None, '', True):
            digits = re.sub(r'\D', '', str(until))
            u = digits[:8] + ('-' + digits[8:12] if len(digits) > 8 else '')
            chains = [c for c in chains if c['chain'][:len(u)] <= u]
            if not chains:
                return self.cm.error(f'{alias}: no archive of it made at or before {until} on {d}')
        c = chains[-1] if not named else chains[0]
        parts = [c['full']] + c['increments']
        if named:
            parts = parts[:parts.index(named) + 1]
        if u:
            parts = [x for x in parts if (_archive_name_parts(alias, x) or ('', '', ''))[2][:len(u)] <= u]
        infos = []
        for x in parts:
            try:
                with open(os.path.join(folder, x + '.json'), encoding='utf-8') as f:
                    infos.append(json.load(f))
            except (OSError, ValueError):
                infos.append({})
        formats = {i.get('format') or 'gnu-tar' for i in infos}
        if 'python-tar' in formats and not py:
            return self.cm.error(f'{alias}: its archives were made by the Python archiver of a Windows machine - restore them '
                                 f'there (or into a folder: cx task run untar <part> --chain --directory=<folder>)')
        chained = len(parts) > 1 or any(i.get('incremental') for i in infos)
        # locked parts: who opens them is settled now, before anything is asked or sent - a person's own key on this
        # machine, for which every part was locked
        L = opener = None
        if any(_archive_is_locked(x) for x in parts):
            if not all(_archive_is_locked(x) for x in parts):
                return self.cm.error(f'{alias}: the chain of {c["chain"]} mixes locked and plain parts - nothing restored')
            L, e = self._lock_library()
            if e:
                return e
            try:
                opener = L.Opener(self.cm, identity or None)
                for x in parts:
                    with open(os.path.join(folder, x), 'rb') as f:
                        opener.holds(L.read_description(f)[0])
            except L.Failed as e:
                return self.cm.error(f'{alias}: {e}')
        only = self._csv(paths)
        into = str(into or '').strip()
        if into.replace('\\', '/').strip('/') == '':
            into = ''                       # --into=/ is in place: --yes, as any restore in place
        if not into and not yes and not dry_run:
            return self.cm.error(f'{alias}: a restore in place puts every file of the archive back where it was, over what is '
                                 f'there now' + (' - and deletes what the increments record as deleted' if chained else '')
                                 + ': --yes to do it, or --into=<folder> (a look), or --dry_run')

        if con:
            print(f'=== {alias}: restore from {d} ({folder})' + (' - DRY RUN' if dry_run else ''))
            for x, i in zip(parts, infos):
                print(f'    {x}  {_size_text(os.path.getsize(os.path.join(folder, x)))}'
                      + (f'  ({i.get("kind", "full")}, made {str(i.get("finished") or "")[:16].replace("T", " ")})' if i else ''))
            print('    into: ' + (f'{into} on the host' if into else 'the places the files come from (in place)')
                  + (f'; only {", ".join(only)}' if only else '')
                  + ('; the deletions of the increments applied' if chained else '')
                  + (f'\n    locked: opened with {opener.person["name"]} - its passphrase is asked once' if opener else ''), flush=True)
        if dry_run:
            return {'return': 0, 'host': alias, 'drive': d, 'folder': folder, 'parts': parts, 'into': into, 'dry_run': True,
                    'locked': bool(opener), 'opens_with': opener.person['name'] if opener else ''}

        t0 = time.monotonic()
        if py:
            # the Python archiver's chain, here: by the untar task (its deletions, the names back to their drives)
            home = os.path.expanduser('~')
            ii = {'category': self.cmeta['uses_categories']['task'], 'command': 'run',
                  'arg1': self.cmeta['uses_artifacts']['task::untar'], 'filename': os.path.join(folder, parts[-1]),
                  'chain': True, 'con': con, 'quiet': True}
            if into:
                ii['directory'] = into if os.path.isabs(into) else os.path.join(home, into)
            else:
                ii['in_place'] = True
            if only:
                ii['paths'] = ','.join(_win_tar_name(_win_abs(p, home)) for p in only)
            if opener:
                # the untar task opens the locked parts itself, with the same key (it asks the passphrase)
                ii['identity'] = opener.person['name']
                for k, v in (('passphrase_file', passphrase_file), ('passphrase_env', passphrase_env)):
                    if v:
                        ii[k] = v
            r = self.cm.access(ii)
            ok = r.get('return', 1) == 0
            summary = (f'{alias}: {len(parts)} part(s) of the chain of {c["chain"]} restored '
                       + (f'into {ii.get("directory")}' if into else 'in place') + f' in {_dur_text(time.monotonic() - t0)}'
                       + (f'; {r.get("entries", 0):,} entries, {r.get("deleted", 0):,} deleted' if ok else ''))
            if con:
                print(self._banner(ok, ('STATUS: SUCCESS - ' if ok else 'STATUS: FAILED - ') + (summary if ok else f'{alias}: {r.get("error")}')))
            return r if not ok else {'return': 0, 'host': alias, 'parts': parts, 'entries': r.get('entries'), 'deleted': r.get('deleted')}

        tools = self._archive_tools(h)
        if self.cm.catch_error(tools): return tools
        if con:
            print(f'    tools: {tools["text"]}' + (f'\n    cMeta warning: {tools["warning"]}' if tools['warning'] else ''), flush=True)
        if opener:
            # the person's key, opened once for the whole chain: the engine asks its passphrase when a person is there
            try:
                opener.open(passphrase_file or None, passphrase_env or None, ask=bool(con and not ctx['control'].get('quiet', False)))
                # A locked archive keeps its content secret; it does not say who made it (anybody who knows the holders'
                # public halves can lock a file for them). This machine's own record of the run does: the fingerprint
                # of the key of each archive it made. A part whose key is another one was put there - not restored
                made = {x.get('archive'): x.get('key_fingerprint') for x in self._archive_runs()
                        if x.get('host') == alias and x.get('key_fingerprint')}
                unknown = []
                for x in parts:
                    with open(os.path.join(folder, x), 'rb') as f:
                        print_of = opener.fingerprint(L.read_description(f)[0])
                    if x not in made:
                        unknown.append(x)
                    elif made[x] != print_of:
                        opener.forget()
                        return self.cm.error(f'{alias}: {x} is not the archive this machine made under that name (the key of the '
                                             f'file is another one): it was put in its place on {d} - nothing restored')
                if unknown and con:
                    print(f'    cMeta info: {len(unknown)} of {len(parts)} part(s) were not made by this machine (or long ago): it has '
                          f'no record to check where they come from', flush=True)
            except L.Failed as e:
                return self.cm.error(f'{alias}: {e}')
        # in place: tar through sudo - the owners and modes as they were; into a folder (a look, a file to get back):
        # tar as the host's user - the files become the user's (modes kept), the whole folder the user's to remove
        # (through sudo, the folders tar makes above the archived paths, and the folder itself, would be root's)
        if not into:
            target = '/'
        elif into == '~' or into.startswith('~/'):
            target = '"$HOME"' + ('/' + shlex.quote(into[2:]) if into[2:] else '')
        else:
            target = shlex.quote(into) if into.startswith('/') else '"$HOME"/' + shlex.quote(into)
        members = ' '.join(_archive_rel(p) for p in only)
        tar_cmd = ('sudo -n "$TAR" -xpf - --numeric-owner' if not into else '"$TAR" -xpf -')
        warnings = 0
        for i, x in enumerate(parts):
            label = f'part {i + 1}/{len(parts)} {x}'
            script = (self._archive_tools_script(tools) + f'M=({members})\nT={target}\n'
                      + ('sudo -n true 2>/dev/null || { echo "CMETA-NOSUDO" >&2; exit 9; }\n' if not into else
                         'mkdir -p "$T" || { echo "cannot make the folder $T (a folder of the user\'s: under the home)" >&2; exit 9; }\n')
                      + f'"$ZSTD" -dc -q | {tar_cmd}'
                      + (' --listed-incremental=/dev/null' if chained else '') + ' -C "$T" -- "${M[@]}"\n'
                      'echo "CMETA-RESTORE-EXIT ${PIPESTATUS[0]} ${PIPESTATUS[1]}" >&2\n')
            r = self._restore_feed(h, script, os.path.join(folder, x), label, con, opener=opener) if opener else \
                self._restore_feed(h, script, os.path.join(folder, x), label, con)
            if r['return'] > 0:
                if opener:
                    opener.forget()
                if con:
                    print(self._banner(False, f'STATUS: FAILED - {alias}: {r["error"]}'))
                return r
            warnings += r['warnings']
        if opener:
            opener.forget()
        summary = (f'{alias}: {len(parts)} part(s) of the chain of {c["chain"]} restored '
                   + (f'into {into}' if into else 'in place') + f' in {_dur_text(time.monotonic() - t0)}'
                   + (f'; {warnings} warnings of tar' if warnings else ''))
        if con:
            print(self._banner(True, 'STATUS: SUCCESS - ' + summary))
        return {'return': 0, 'host': alias, 'parts': parts, 'into': into, 'warnings': warnings}

    def _ssh_feed(self, h, script):
        """A script run on the host with this side's data on its stdin (an archive into tar): the script goes first as a
        file of its own in /tmp (mode 600; it removes itself as it starts) -> {return, process}."""
        name = f'/tmp/cmeta-restore-{uuid.uuid4().hex[:12]}.sh'
        rc, _, err = self._ssh_io(h, f'umask 077; cat > {name}', data=('rm -f -- "$0"\n' + script).encode('utf-8'))
        if rc != 0:
            return self.cm.error(f'{h["alias"]}: the restore script could not be sent there: {err.strip()[-200:]}')
        if self._here(h):
            cmd = ['bash', name]
        else:
            r = self._ssh_parts(h)
            if r['return'] > 0:
                return r
            cmd = r['cmd'] + f' "bash {name}"' if os.name == 'nt' else shlex.split(r['cmd']) + [f'bash {name}']
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return {'return': 0, 'process': p}

    def _restore_feed(self, h, script, path, label, con, opener=None):
        """One part of an archive sent into the restore script on the host: a line every 10 s (sent, the speed, the
        time left). opener: the part is a locked one - it is opened with that person's key as it is sent
        -> {return, warnings, lines}."""
        r = self._ssh_feed(h, script)
        if r['return'] > 0:
            return r
        p = r['process']
        st = {'exit': None, 'lines': [], 'nosudo': False}

        def errors():
            for raw in iter(p.stderr.readline, b''):
                line = raw.decode('utf-8', 'replace').rstrip()
                if line.startswith('CMETA-RESTORE-EXIT'):
                    st['exit'] = [int(x) if x.isdigit() else -1 for x in line.split()[1:3]]
                elif line.startswith('CMETA-NOSUDO'):
                    st['nosudo'] = True
                elif line.strip():
                    if len(st['lines']) < 200:
                        st['lines'].append(line)
                    if con and len(st['lines']) <= 5:
                        print(f'    tar: {line[:180]}', flush=True)
        threads = [threading.Thread(target=errors, daemon=True),
                   threading.Thread(target=lambda: p.stdout.read(), daemon=True)]
        for t in threads:
            t.start()
        size = os.path.getsize(path)
        t0 = last = time.monotonic()
        done = 0
        failed = ''

        def send(chunk):
            nonlocal done, last
            p.stdin.write(chunk)
            done += len(chunk)
            now = time.monotonic()
            if con and now - last >= ARCHIVE_PROGRESS_EVERY:
                last = now
                rate = done / max(now - t0, 1e-6)
                print(f'    {label}: {_size_text(done)} of {_size_text(size)} sent ({100 * done / max(size, 1):.0f}%), '
                      f'{_size_text(rate)}/s, ETA {_dur_text((size - done) / rate) if rate and size > done else "?"}', flush=True)

        try:
            with open(path, 'rb') as f:
                if opener:
                    # a locked part: opened here piece by piece, each piece checked, and sent on plain - nothing of it
                    # is written on this machine
                    opener.stream(f, send)
                else:
                    for chunk in iter(lambda: f.read(1 << 20), b''):
                        send(chunk)
            p.stdin.close()
        except OSError:
            pass                    # the host's side ended: its exit codes tell why
        except Exception as e:      # a locked part that does not open: cut, changed, locked for another key
            failed = f'{type(e).__name__}: {e}'
            try:
                p.stdin.close()
            except OSError:
                pass
        p.wait()
        for t in threads:
            t.join(timeout=10)
        if failed:
            return self.cm.error(f'{label}: the locked part does not open ({failed}) - what the host got of it is not whole')
        if st['nosudo']:
            return self.cm.error(f'{h["alias"]}: sudo asks a password there - a restore needs passwordless sudo')
        codes = list(st['exit'] or []) + [None, None]
        if codes[0] != 0 or codes[1] is None or codes[1] > 1:
            return self.cm.error(f'{label}: zstd ended with {codes[0]}, tar with {codes[1]} (ssh {p.returncode}): '
                                 + ' | '.join(st['lines'][-3:]))
        if con:
            print(f'    {label}: {_size_text(size)} in {_dur_text(time.monotonic() - t0)}', flush=True)
        return {'return': 0, 'warnings': len(st['lines']), 'lines': st['lines'][:20]}

    def _lock_library(self):
        """The module of the task lock-file (a file locked for the holders of a key, a stream locked as it comes):
        found as cMeta finds the task, loaded once -> (module, None) or (None, the error)."""
        if getattr(self, '_lock_module', None) is None:
            uses = self.cmeta.get('uses_artifacts') or {}
            if not uses.get('task::lock-file'):
                # the category's own record names the task; an index made before that line was added does not know it
                return None, self.cm.error('a protected archive needs the task lock-file, which this cMeta\'s index does not '
                                           'name yet - after an update of cmeta-aops: cx repo reindex <that repository>')
            r = self.cm.access({'category': self.cmeta['uses_categories']['task'], 'command': 'find',
                                'arg1': uses.get('task::lock-file'), 'con': False})
            found = (r.get('artifacts') or []) if r.get('return', 1) == 0 else []
            path = os.path.join(found[0]['path'], 'src', 'cmeta_lock_file.py') if len(found) == 1 else ''
            if not path or not os.path.isfile(path):
                return None, self.cm.error('a protected archive needs the task lock-file of cmeta-aops, which is not found here')
            import importlib.util
            spec = importlib.util.spec_from_file_location('cmeta_lock_file', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self._lock_module = module
        return self._lock_module, None

    def _archive_snapshot_path(self, alias, chain):
        """Where the snapshot of a locked chain is kept: in this machine's state, never on a drive (it lists every
        name of the host); '' when the machine has no state."""
        folder = self._archive_state_folder()
        return os.path.join(folder, 'snapshots', f'{alias}-{chain}.snar') if folder else ''

    def _archive_snapshots_keep(self, alias, chain):
        """The state keeps the snapshot of a host's newest locked chain only: an increment is added to no other."""
        folder = os.path.join(self._archive_state_folder() or '', 'snapshots')
        for n in (os.listdir(folder) if os.path.isdir(folder) else []):
            parts = _archive_name_parts(alias, n)
            if parts and parts[0] == 'snar' and parts[1] != chain:
                try:
                    os.remove(os.path.join(folder, n))
                except OSError:
                    pass

    def _archive_state_folder(self):
        r = self.cm.access({'category': 'state,a1ed1ed7ca7043b6', 'command': 'get', 'arg1': ARCHIVE_STATE, 'con': False,
                            'meta': {'desc': 'cx host archive: the runs of this machine (runs.json)',
                                     'generator': {'method': 'script', 'script': 'cx host archive'}}})
        return r['artifact']['path'] if r.get('return', 1) == 0 else ''

    def _archive_expect(self, alias, read):
        """What an archive of read bytes should give: its size (the host's own last ratio, else about half - zstd -3 on
        homes and sites) and its time (the host's own last read speed, else the last speed of any host, as a rough
        guide) -> {archive, archive_how, seconds, seconds_how}."""
        # full archives only: an increment reads what changed and scans the rest - its ratio and speed say nothing of
        # a full archive (2026-11-11: an increment of 2.9 MB in 15 s made a full one "expect 448 MiB, 41 min")
        good = [x for x in self._archive_runs() if x.get('ok') and x.get('read') and x.get('seconds') and x.get('size')
                and not x.get('level')]
        mine = [x for x in good if x.get('host') == alias]
        out = {'archive': int(read * 0.5), 'archive_how': 'about half of what is read, as zstd -3 usually gives'}
        if mine:
            x = mine[-1]
            out.update(archive=int(read * x['size'] / x['read']),
                       archive_how=f'{100 * x["size"] / x["read"]:.0f} % of what is read, as its last archive')
            out.update(seconds=int(read / (x['read'] / x['seconds'])),
                       seconds_how=f'at its last speed, {_size_text(x["read"] / x["seconds"])}/s read')
        elif good:
            x = good[-1]
            out.update(seconds=int(read / (x['read'] / x['seconds'])),
                       seconds_how=f'a rough guide: at the last speed of {x["host"]}, {_size_text(x["read"] / x["seconds"])}/s read')
        return out

    def _archive_estimates(self):
        folder = self._archive_state_folder()
        try:
            with open(os.path.join(folder, 'estimates.json'), encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _archive_record_estimate(self, alias, est, block, expect):
        """The last estimate of a host kept in estimates.json of the state artifact local:host-archives."""
        folder = self._archive_state_folder()
        if not folder:
            return
        data = self._archive_estimates()
        data[alias] = {'bytes': est['bytes'], 'missing': est['missing'], 'paths': block['paths'], 'exclude': block['exclude'],
                       'at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'), 'expect': expect}
        path = os.path.join(folder, 'estimates.json')
        try:
            with open(path + '.part', 'w', encoding='utf-8', newline='\n') as f:
                json.dump(data, f, indent=2)
            os.replace(path + '.part', path)
        except OSError:
            pass

    def _archive_runs(self):
        folder = self._archive_state_folder()
        try:
            with open(os.path.join(folder, 'runs.json'), encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _archive_record(self, run):
        """The run appended to runs.json of the state artifact local:host-archives (the last 300 kept)."""
        folder = self._archive_state_folder()
        if not folder:
            return
        path = os.path.join(folder, 'runs.json')
        run = dict(run, finished=datetime.datetime.now().astimezone().isoformat(timespec='seconds'))
        try:
            with self.cm.utils.files.PathLock(path + '.lock'):
                runs = self._archive_runs()
                runs = (runs + [run])[-300:]
                with open(path + '.part', 'w', encoding='utf-8', newline='\n') as f:
                    json.dump(runs, f, indent=1)
                os.replace(path + '.part', path)
        except (OSError, TimeoutError):
            pass

    ############################################################
    def upgrade_(
        self,
        ctx,
        arg1=None,          # host alias, UID or wildcard
        tags=None,          # or a selection
        machine=None,
        type=None,
        version=None,       # a cMeta version to install instead of the latest
        sync=False,         # first bring the host's repositories up to date (cx host sync <host>)
        restart=False,      # then reboot the host and run its "commands: after_restart" (cx host restart <host>)
        yes=False,          # do not ask before the restart (also implied by -q)
        timeout=600,        # seconds to wait for a restarted host
        dry_run=False,      # print the commands, run nothing
        engine=True,        # the cMeta engine (--engine- leaves it alone, e.g. with --system only)
        system=False,       # the OS packages too, with "cx task run upgrade-os" on the host (needs passwordless sudo there)
        firmware=False,     # the firmware too (upgrade-os --firmware: fwupd on Linux)
        check=False,        # with --system/--firmware: only list what would be upgraded (upgrade-os --check)
        full=False,         # with --system: apt's dist-upgrade (upgrade-os --full) - what a plain upgrade keeps back too
        project=None,      # named environment; omitted: the host's global environment
        release=None,       # with --system: the next release of the OS instead (upgrade-os --release[=lts|normal]; Ubuntu)
        old_kernels=False,  # with --system: upgrade-os --old_kernels (apt: the previous release's kernels purged first)
        remove_dkms=False,  # with --system: upgrade-os --remove_dkms (apt: the packages of DKMS modules removed first)
        complete=False,     # with --system: run upgrade-os again after each reboot it asks for, until it asks for none
        rounds=5,           # with --complete: at most this many runs of upgrade-os (a reboot between two)
    ):
        """
        Update the cMeta engine on a host, as its _desc.yaml declares under "cmeta:":
        install "uv-tool" -> uv tool upgrade cmeta (or uv tool install --force "cmeta==<version>");
        install "pip" -> pip install -U cmeta; install "editable" -> git pull in the source tree;
        or the literal "cmeta: upgrade" command. Then prints the new "cx --version". With --version, a host that
        ends on another version counts as failed ("asked X, has Y", not restarted); a literal command runs as
        written, so a warning says when it does not name that version.

        --system (and --firmware) also runs the task upgrade-os on the host: the OS packages with the OS's
        own commands (apt, dnf, zypper, pacman, apk, softwareupdate + brew, winget), the firmware with fwupd,
        and reports whether the OS asks for a reboot; --check only lists what would be upgraded. A plain apt upgrade
        keeps back what needs a new package (a new kernel): its line says so, and --full (dist-upgrade) installs it.

        The full update of a host that runs servers is sync, upgrade, restart - in that order, since the
        upgrade replaces the engine under the running servers and only the restart brings them up on the
        new one (through "commands: after_restart"): --sync and --restart do the three steps per host.

            cx host upgrade lab-laptop-ubuntu
            cx host upgrade --tags=ubuntu --version=0.33.0
            cx host upgrade my-azure-vm-ubuntu --sync --restart --yes
            cx host upgrade lab-laptop-ubuntu --system --firmware --check     # what the OS would upgrade
            cx host upgrade lab-laptop-ubuntu --engine- --system --restart --yes
            cx host upgrade lab-laptop-ubuntu --engine- --system --full --restart --yes   # a new kernel too
            cx host upgrade lab-node --engine- --system --release --remove_dkms --complete --yes   # the next LTS, to the end

        --complete (with --system, for automations; never by default): one run of upgrade-os often ends with "reboot
        first" or "a reboot is required" - a new kernel of this release before a release upgrade, the release itself
        after it. --complete reboots the host then (as cx host restart) and runs upgrade-os again, until a run asks for
        no reboot. It never loops: a failed run stops it (that run's own diagnosis says what to do; nothing is tried
        again), a reboot after which upgrade-os asks for the same reboot on the same kernel and release stops it (the
        reboot changed nothing), and --rounds (5) bounds the runs. Packages an upgrade keeps back are said, never a
        reason for another run. Each run says where it left the host in its last line ("upgrade-os state: {...}"),
        which an upgrade-os from before --complete does not print: then the host's cmeta-aops is updated first.
        """

        if project and (restart or system or firmware):
            return self.cm.error('--project cannot be combined with --restart, --system or --firmware: these affect the whole host')

        # the OS words go to upgrade-os on the host, and only with --system; asked without it they are refused, never dropped
        complete, old_kernels, remove_dkms = self._yes(complete), self._yes(old_kernels), self._yes(remove_dkms)
        release = None if release in (None, '', False) or str(release).strip().lower() in ('false', 'no', 'off', '0') else release
        asked = [w for w, v in (('--release', release), ('--old_kernels', old_kernels), ('--remove_dkms', remove_dkms),
                                ('--complete', complete)) if v]
        if asked and not system:
            return self.cm.error(', '.join(asked) + ': only with --system (they are words of upgrade-os on the host)')
        if complete and check:
            return self.cm.error('--complete: not with --check (it upgrades and reboots)')
        try:
            rounds = int(rounds)
        except (TypeError, ValueError):
            return self.cm.error(f'--rounds={rounds}: a number of runs (1 or more)')
        if rounds < 1:
            return self.cm.error(f'--rounds={rounds}: a number of runs (1 or more)')
        os_words = {'release': release, 'old_kernels': old_kernels, 'remove_dkms': remove_dkms}

        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        verbose = ctx['control'].get('verbose', False)

        r = self._select(ctx, arg1, tags, machine, type, project=project)
        if self.cm.catch_error(r): return r
        hosts = r['hosts']
        if not hosts:
            return self.cm.error(f'no host matches "{arg1}"' if arg1 else 'no hosts')

        explicit = self._is_explicit(arg1, hosts)
        self._status_all(ctx, hosts)

        results = {}
        upgraded_servers = {}     # host -> the servers it declares, still on the engine from before an upgrade
        for h in hosts:
            alias = h['alias']
            cm = h['desc'].get('cmeta') or {}
            install = str(cm.get('install') or '')
            steps = []          # what this host got: sync / upgrade / restart notes for the summary
            changed = False     # the engine of this host is another one now (its servers still run the one from before)

            cmd = cm.get('upgrade')
            # a declared command runs as written: --version reaches it only if it names that version
            pinned = not version or not cmd or str(version) in str(cmd)
            if not cmd:
                if install == 'uv-tool':
                    # "uv tool install ... --force", not "uv tool upgrade": a tool installed with an exact
                    # version pin (cmeta==0.32.5) is never upgraded by the latter - it only prints a hint.
                    # The extras of the existing install ([server] for a cserver host) must be repeated, or
                    # the reinstall silently drops them (seen 2026-10-06: cserver gone on a Linux laptop):
                    # declared as "cmeta: extras: [server]", else read from uv's receipt of the tool.
                    extras = cm.get('extras')
                    if extras:
                        spec_extras = '[' + ','.join(self._csv(extras)) + ']'
                        head = ''
                    else:
                        spec_extras = '${E:+[$E]}'
                        # [^]]* and not .*: the receipt line ends with "] }]" and a greedy match would take
                        # the last bracket and produce cmeta[server]}]
                        head = ('E=$(sed -n "s/.*extras = \\[\\([^]]*\\)\\].*/\\1/p" "$(uv tool dir 2>/dev/null || echo ~/.local/share/uv/tools)'
                                '/cmeta/uv-receipt.toml" 2>/dev/null | tr -d " \\"" | head -1); ')
                    spec = f'cmeta{spec_extras}=={version}' if version else f'cmeta{spec_extras}@latest'
                    # --refresh: uv's cached view of PyPI lags a fresh release by minutes (2026-10-07: "already
                    # 0.33.0" and "no version of cmeta==0.33.1" on a VM right after the upload)
                    # --with pip: pip in the tool environment, as the installers do since cMeta 0.37.7 (a page's or a
                    # task's packages install the usual way; a tool environment without it works through uv only)
                    cmd = f'{head}uv tool install --force --refresh --with pip "{spec}"'
                elif install == 'pip' and project:
                    venv = h['project_desc']['venv']
                    python = venv.rstrip('/\\') + ('/Scripts/python.exe' if self._shell(h).strip() in ('powershell', 'pwsh') else '/bin/python')
                    spec = 'cmeta' + ('[' + ','.join(self._csv(cm.get('extras'))) + ']' if cm.get('extras') else '')
                    spec += '==' + str(version) if version else ''
                    cmd = 'uv pip install --upgrade --python ' + shlex.quote(python) + ' ' + shlex.quote(spec)
                elif install == 'pip':
                    cmd = f'pip install -U "cmeta=={version}"' if version else 'pip install -U cmeta'
                elif install == 'editable':
                    src = cm.get('source')
                    if not src:
                        results[alias] = 'no cmeta.source for the editable install'
                        continue
                    cmd = f'git -C "{src}" pull --ff-only'
                else:
                    msg = f'no "cmeta: install" (uv-tool | pip | editable) or "cmeta: upgrade" declared'
                    if explicit: return self.cm.error(f'{alias}: {msg}')
                    results[alias] = msg
                    if con: print(f'{alias:32} skipped - {msg}')
                    continue

            if not self._usable(h):
                if explicit: return self.cm.error(f'host "{alias}" is {h["status"]}')
                results[alias] = f'skipped ({h["status"]})'
                if con: print(f'{alias:32} skipped ({h["status"]})')
                continue

            here = h['status'] == 'here'
            sync_entries = self._sync_entries(h) if sync else {}
            cmds = h['desc'].get('commands') or {}
            after_restart = cmds.get('after_restart') if isinstance(cmds, dict) else None
            after_restart = [after_restart] if isinstance(after_restart, str) else (after_restart or [])

            if dry_run:
                if sync:
                    if here:
                        steps.append('no sync (this machine)')
                    elif sync_entries:
                        steps.append('would sync ' + ', '.join(sync_entries))
                    else:
                        steps.append('no sync declared')
                if system or firmware:
                    steps.append('would run: ' + self._upgrade_os_cmd(system, firmware, check, full, **os_words) +
                                 (f' - again after each reboot it asks for, at most {rounds} runs' if complete else ''))
                if engine:
                    steps.append(f'would run: {cmd}' + ('' if pinned else f' (its own command: --version={version} does not reach it)'))
                if restart:
                    if here and not explicit:
                        steps.append('no restart (this machine, in a selection)')
                    else:
                        steps.append('would restart' + (f' + {len(after_restart)} after_restart command(s)' if after_restart else ''))
                results[alias] = '; '.join(steps)
                if con: print(f'{alias:32} {results[alias]}')
                continue

            # 1. sync - the host's declared repositories, as "cx host sync <host>"
            if sync:
                if here:
                    steps.append('no sync (this machine)')
                elif not sync_entries:
                    steps.append('no sync declared')
                else:
                    if con:
                        print('')
                        print(f'=== {alias}: sync ({len(sync_entries)} repositories)')
                    r = self.sync_(ctx, arg1=alias, project=project)
                    if r['return'] > 0:
                        results[alias] = f'sync failed - {r.get("error", "")}'
                        if explicit:
                            return {'return': 1, 'error': f'{alias}: {results[alias]}', 'results': results}
                        if con: print(f'{alias:32} {results[alias]} - not upgraded')
                        continue
                    steps.append(f'synced {len(sync_entries)}')

            # 1b. the OS packages and the firmware: task upgrade-os on the host, through its shell
            rc = 0
            if (system or firmware) and complete:
                # --complete: upgrade-os, a reboot when it asks for one, again - until it asks for none (_upgrade_os_complete)
                if here:
                    msg = '--complete reboots the host between runs: not this machine'
                    if explicit: return self.cm.error(f'{alias}: {msg}')
                    results[alias] = f'skipped - {msg}'
                    if con: print(f'{alias:32} {results[alias]}')
                    continue
                os_cmd = self._upgrade_os_cmd(system, firmware, check, full, **os_words)
                ok, note = self._upgrade_os_complete(ctx, h, os_cmd, rounds, yes or quiet, timeout, con, verbose)
                steps.append('OS: ' + note)
                if not ok:
                    results[alias] = '; '.join(steps)
                    if explicit:
                        return {'return': 1, 'error': f'{alias}: {results[alias]}', 'results': results}
                    if con: print(f'{alias:32} {results[alias]}')
                    continue
            elif system or firmware:
                os_cmd = self._upgrade_os_cmd(system, firmware, check, full, **os_words)
                sudo_state = str((h.get('state') or {}).get('sudo') or '')
                if sudo_state == 'password' and not here and not check:
                    steps.append('OS: skipped - sudo needs a password there (run "cx task run upgrade-os" in a terminal on it, or add a NOPASSWD rule)')
                else:
                    r = self._cmd_run(ctx, h, os_cmd)
                    if self.cm.catch_error(r): return r
                    if con:
                        print('')
                        print(f'=== {alias}: {os_cmd}')
                    rr = self._run_local(r['cmd'], capture=True, con=con, verbose=verbose, timeout=3600)
                    rc = rr.get('returncode', 0)
                    out = (rr.get('stdout') or '') + (rr.get('stderr') or '')
                    if con:
                        tail = [x for x in out.strip().splitlines() if x.strip()]
                        for line in tail[-12:]:
                            print('    ' + line)
                    verdict = next((x for x in reversed(out.strip().splitlines()) if x.startswith('upgrade-os:')), '')
                    if rc != 0:
                        steps.append('OS: FAILED - ' + (verdict or f'exit code {rc}'))
                        results[alias] = '; '.join(steps)
                        if explicit:
                            return {'return': 1, 'error': f'{alias}: {results[alias]}', 'results': results}
                        if con: print(f'{alias:32} {results[alias]}')
                        continue
                    steps.append('OS: ' + (verdict.replace('upgrade-os: ', '', 1) if verdict else 'done'))

            # 2. upgrade the engine
            if engine:
                if not pinned and con:
                    print(f'cMeta warning: {alias} declares its own "cmeta: upgrade" command - --version={version} does not reach it')
                before = self._cmeta_version_on(ctx, h)

                r = self._cmd_run(ctx, h, cmd)
                if self.cm.catch_error(r): return r
                if con:
                    print('')
                    print(f'=== {alias}: {cmd}   (cMeta {before or "?"} before)')
                rr = self._run_local(r['cmd'], capture=False, con=con, verbose=verbose)
                rc = rr.get('returncode', 0)

                after = self._cmeta_version_on(ctx, h)
                step, rc = self._engine_step(before, after, rc, version)
                steps.append(step)
                changed = bool(after) and after != before
            results[alias] = '; '.join(steps) or 'nothing asked'
            if con: print(f'{alias:32} {results[alias]}')
            if rc != 0:
                if explicit:
                    return {'return': 1, 'error': f'{alias}: upgrade {results[alias]}', 'results': results}
                continue        # a failed upgrade is not restarted
            if not restart and not check:
                self._refresh_state(ctx, h, con)        # (a restart probes the host itself afterwards)

                # The engine was replaced under the servers this host declares (2026-11-21): a running one stays on the
                # old engine, in a folder the upgrade may have deleted (a cserver then answered its pages with 500, and
                # what it starts begins in that deleted folder) - say which, and how to start them again on the new one
                servers = [name for name, p in (h['desc'].get('projects') or {}).items()
                           if isinstance(p, dict) and isinstance(p.get('server'), dict) and (p['server'].get('run') or p['server'].get('start')
                                                                                             or p['server'].get('url'))]
                if servers and changed:
                    upgraded_servers.setdefault(alias, servers)
                    if con:
                        print(f'cMeta info: {alias}: its servers still run the engine from before the upgrade: ' + ', '.join(servers))
                        print(f'            start them again on the new one - for each: cx host down {alias} --project=<name>, then cx host up '
                              f'{alias} --project=<name> (Restart on /host), or the whole host: --restart')

            # 3. restart - reboot and bring the servers up on the new engine, as "cx host restart <host>"
            if restart:
                if here and not explicit:
                    steps.append('not restarted (this machine, in a selection)')
                else:
                    if con:
                        print('')
                        print(f'=== {alias}: restart')
                    r = self.restart_(ctx, arg1=alias, yes=yes or quiet, timeout=timeout)
                    if r['return'] > 0:
                        steps.append('restart: ' + str(r.get('error') or r.get('result') or 'failed'))
                        results[alias] = '; '.join(steps)
                        if explicit:
                            return {'return': 1, 'error': f'{alias}: {results[alias]}', 'results': results}
                        if con: print(f'{alias:32} {results[alias]}')
                        continue
                    note = str(r.get('result') or 'restarted')
                    ran = r.get('after_restart') or []
                    failed = [x for x in ran if x.get('returncode', 0) != 0]
                    if ran:
                        note += f', {len(ran)} after_restart command(s)' + (f' ({len(failed)} FAILED)' if failed else '')
                    steps.append(note)
                results[alias] = '; '.join(steps)
                if con: print(f'{alias:32} {results[alias]}')

        out = {'return': 0, 'results': results}
        if upgraded_servers:
            out['restart_servers'] = upgraded_servers
        return out

    def destroy_(
        self,
        ctx,
        arg1=None,          # the instance (a docker or WSL host made by cx task run get-host--docker / get-host--wsl)
        image=False,        # also remove its image (left alone when another container uses it)
        keep_artifact=False,  # remove the container or distribution, keep the host artifact
        force=False,        # a docker or wsl host declared by hand: remove its container or distribution anyway
    ):
        """
        Destroy an instance cMeta made (cx task run get-host--docker / get-host--wsl): its container is stopped and
        removed through the engine of its parent (a WSL distribution unregistered, its disk with it), the host
        artifact deleted, and with --image its image removed. A docker or wsl host declared by hand needs --force;
        other types are refused. ("rm" and "remove" are the engine's names for "delete", which removes an artifact
        alone - hence "destroy" for the whole instance.)

            cx host destroy my-pc-docker-ubuntu-24.04 [--image]
            cx host destroy my-pc-wsl-ubuntu-26.04
        """
        con = ctx['control'].get('con', False)
        if not arg1:
            return self.cm.error('cx host destroy <instance> [--image] [--keep_artifact]')
        r = self._get_host(ctx, arg1)
        if r['return'] > 0: return r
        h = r['host']
        if h['type'] not in ('docker', 'wsl'):
            return self.cm.error(f'{h["alias"]} is a {h["type"]} host, not an instance: "cx host delete {h["alias"]}" removes an artifact alone')
        made = bool(h['desc'].get('made_from')) or 'made-by-cmeta' in (h['cmeta'].get('tags') or [])
        if not made and not force:
            return self.cm.error(f'{h["alias"]} was not made by cMeta (no made_from): --force removes its {"distribution" if h["type"] == "wsl" else "container"} anyway')

        acc = h['desc'].get('access') or {}
        if h['type'] == 'wsl':
            distro = str(acc.get('distro') or h['alias'])
            cmds = [(f'wsl.exe --terminate {distro}', 'stopped'), (f'wsl.exe --unregister {distro}', 'distribution')]
        else:
            name = acc.get('container') or h['alias']
            engine = self._engine(h)
            cmds = [(f'{engine} rm -f {name}', 'container')]
            if image and acc.get('image'):
                cmds.append((f'{engine} rmi {acc["image"]}', 'image'))

        parent = None
        if h.get('via'):
            rp = self._get_host(ctx, h['via'])
            if rp['return'] > 0: return rp
            if not self._here(rp['host']):
                parent = rp['host']

        done = []
        for cmd, what in cmds:
            run = cmd
            if parent is not None:
                rc = self._cmd_run(ctx, parent, cmd)
                if rc['return'] > 0: return rc
                run = rc['cmd']
            rr = self._run_local(run, capture=True, con=False)
            ok = rr.get('returncode', 1) == 0
            note = '' if ok else (rr.get('stderr', '') or '').strip().splitlines()[-1:] or ['failed']
            done.append(f'{what}: ' + ('removed' if ok else f'not removed ({note[0] if note else "failed"})'))

        if not keep_artifact:
            rd = self.cm.access({'category': 'host,' + self.cmeta['artifact'], 'command': 'delete', 'arg1': h['alias'], 'force': True, 'con': False})
            if rd['return'] > 0: return rd
            done.append('artifact: deleted')

        if con:
            print (f'cMeta info: {h["alias"]}: ' + '; '.join(done))
        return {'return': 0, 'alias': h['alias'], 'done': done}

    ############################################################
    def snapshot_(
        self,
        ctx,
        arg1=None,          # the instance (a docker, podman or WSL host cMeta made)
        name=None,          # the snapshot's name (default: the time, 20261015-2355)
        note=None,          # a word about it, kept in the record
        force=False,        # a docker or wsl host declared by hand
    ):
        """
        Keep the state of an instance: a docker or podman container is committed to an image
        (cmeta/snapshot:<instance>-<name>; the container keeps running), a WSL distribution exported to a tar
        next to its disk (<location>/snapshots/<name>.tar). The host artifact records it under "snapshots"
        (name, time, image or file, note); "cx host restore <instance> [--name=<snapshot>]" brings the instance
        back to it, "cx host show <instance>" lists them.

            cx host snapshot my-pc-docker-ubuntu-26.04
            cx host snapshot my-pc-docker-ubuntu-26.04 --name=before-torch --note="the clean toolchain"
        """
        con = ctx['control'].get('con', False)
        if not arg1:
            return self.cm.error('cx host snapshot <instance> [--name=<name>] [--note=<text>]')
        r = self._instance(ctx, arg1, force)
        if r['return'] > 0: return r
        h = r['host']
        acc = h['desc'].get('access') or {}

        snap = re.sub(r'[^A-Za-z0-9._-]+', '-', str(name or '')).strip('-.') or datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
        record = {'name': snap, 'time': datetime.datetime.now().astimezone().isoformat(timespec='seconds')}
        if note:
            record['note'] = str(note)

        if h['type'] == 'wsl':
            distro = str(acc.get('distro') or h['alias'])
            folder = os.path.join(self._wsl_location(h, distro), 'snapshots')
            try:
                os.makedirs(folder, exist_ok=True)
            except OSError as e:
                return self.cm.error(f'cannot make {folder}: {e}')
            record['file'] = os.path.join(folder, snap + '.tar')
            cmd = f'wsl.exe --export {distro} {self.cm.utils.files.quote_path(record["file"])}'
        else:
            record['image'] = f'cmeta/snapshot:{h["alias"]}-{snap}'
            cmd = f'{self._engine_word(ctx, h)} commit {acc.get("container") or h["alias"]} {record["image"]}'

        rr = self._engine_cmd(ctx, h, cmd, timeout=1800)
        if rr['return'] > 0: return rr
        if rr.get('returncode', 1) != 0:
            err = (rr.get('stderr') or '').strip()
            hint = ''
            if 'content digest' in err and 'not found' in err:
                # Docker Desktop's image store: the container's image was rebuilt under the same tag while it ran
                hint = ' - the instance\'s image was rebuilt under it: cx host destroy, then make it again before a snapshot'
            return self.cm.error(f'"{cmd}" failed: {err}{hint}')

        r = self._record_snapshot(h, record)
        if r['return'] > 0: return r
        if con:
            print (f'cMeta info: {h["alias"]}: snapshot {snap} kept as {record.get("image") or record.get("file")}; back to it with "cx host restore {h["alias"]} --name={snap}"')
        return {'return': 0, 'alias': h['alias'], 'snapshot': record}

    def _restore_instance(
        self,
        ctx,
        arg1=None,          # the instance
        name=None,          # the snapshot (default: the last one)
        force=False,        # a docker or wsl host declared by hand
    ):
        """
        "cx host restore <instance>": bring an instance back to a snapshot (the last one by default): a docker or podman container is removed
        and made again from the snapshot's image with the instance's run arguments (its entrypoint plugs the
        repositories and indexes again; what was set up inside after the snapshot is gone), a WSL distribution
        unregistered and imported again from the snapshot's tar.

            cx host restore my-pc-docker-ubuntu-26.04
            cx host restore my-pc-docker-ubuntu-26.04 --name=before-torch
        """
        con = ctx['control'].get('con', False)
        if not arg1:
            return self.cm.error('cx host restore <instance> [--name=<snapshot>]')
        r = self._instance(ctx, arg1, force)
        if r['return'] > 0: return r
        h = r['host']
        acc = h['desc'].get('access') or {}

        snapshots = [s for s in (h['desc'].get('snapshots') or []) if isinstance(s, dict)]
        if not snapshots:
            return self.cm.error(f'{h["alias"]} has no snapshot yet: cx host snapshot {h["alias"]}')
        if name:
            chosen = [s for s in snapshots if s.get('name') == str(name)]
            if not chosen:
                return self.cm.error(f'{h["alias"]} has no snapshot "{name}" (it has: {", ".join(str(s.get("name")) for s in snapshots)})')
            record = chosen[-1]
        else:
            record = snapshots[-1]

        if h['type'] == 'wsl':
            distro = str(acc.get('distro') or h['alias'])
            tar = str(record.get('file') or '')
            if not os.path.isfile(tar):
                return self.cm.error(f'the snapshot file {tar} is gone')
            location = self._wsl_location(h, distro)
            for cmd in (f'wsl.exe --terminate {distro}', f'wsl.exe --unregister {distro}',
                        f'wsl.exe --import {distro} {self.cm.utils.files.quote_path(location)} {self.cm.utils.files.quote_path(tar)} --version 2'):
                rr = self._engine_cmd(ctx, h, cmd, timeout=1800)
                if rr['return'] > 0: return rr
                if rr.get('returncode', 1) != 0 and not cmd.startswith('wsl.exe --terminate'):
                    return self.cm.error(f'"{cmd}" failed: {(rr.get("stderr") or rr.get("stdout") or "").strip()}')
        else:
            engine = self._engine(h)
            container = acc.get('container') or h['alias']
            image = str(record.get('image') or '')
            keep = acc.get('keepalive') or 'sleep infinity'
            run_args = acc.get('run_args') or ''
            net = str(acc.get('network') or '')
            if net and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', net):
                # the network it was made on, made again when it is gone ("already exists" otherwise: nothing to do)
                rr = self._engine_cmd(ctx, h, f'{engine} network create --label cmeta.network=1 {net}', timeout=120)
                if rr['return'] > 0: return rr
            for cmd in (f'{engine} rm -f {container}',
                        f'{engine} run -d --name {container} {run_args} {image} {keep}'.replace('  ', ' ')):
                rr = self._engine_cmd(ctx, h, cmd, timeout=600)
                if rr['return'] > 0: return rr
                if rr.get('returncode', 1) != 0:
                    return self.cm.error(f'"{cmd}" failed: {(rr.get("stderr") or "").strip()}')
            self._wait_ready(ctx, h)

        if con:
            print (f'cMeta info: {h["alias"]}: back to the snapshot {record.get("name")} of {record.get("time")}')
        return {'return': 0, 'alias': h['alias'], 'snapshot': record}

    def _instance_home(self, h, acc, ctx=None):
        """The home of the default user of a docker / podman container or a WSL distribution ('' when it does not
        answer): printenv needs no quoting, the same from cmd.exe and from a POSIX shell. Asked on this machine; with
        ctx, where the instance is - of a container that another machine carries, on that machine."""
        if h['type'] == 'docker':
            cmd = f'{self._engine_word(ctx, h)} exec {acc.get("container") or h["alias"]} printenv HOME'
        else:
            cmd = f'wsl.exe -d {acc.get("distro") or h["alias"]} -- printenv HOME'
        if ctx is None:
            rr = self._run_local(cmd, capture=True, con=False, timeout=60)
        else:
            rr = self._engine_cmd(ctx, h, cmd, timeout=60)
        lines = str(rr.get('stdout') or '').strip().splitlines()
        home = lines[-1].strip() if lines and rr.get('returncode') == 0 else ''
        return home.rstrip('/') if home.startswith('/') else ''

    def _copy_instance(self, ctx, h, src, dst, into, files=None, dry_run=False, con=False):
        """
        A file or folder between this machine and an instance on it: into the instance (push: a folder's contents
        land in --to, a file lands at --to) or out of it (pull: into the local folder). docker: "docker cp", the
        copied files given to the instance's user; wsl: cp through wsl.exe, this machine's drives seen as
        /mnt/<drive>. A container that another machine carries is reached through that machine (_copy_carried).
        """
        if h.get('via'):
            rp = self._get_host(ctx, h['via'])
            if rp['return'] > 0: return rp
            if not self._here(rp['host']):
                return self._copy_carried(ctx, h, rp['host'], src, dst, into, files=files, dry_run=dry_run, con=con)

        acc = h['desc'].get('access') or {}
        user = str(acc.get('user') or '')
        home = '/root' if user == 'root' else (f'/home/{user}' if user else '')
        if not home:
            # no user declared: the home of the instance's own user, as a relative path of an ssh host is under its
            # login's - a bare ubuntu image runs as root, and its files landed under / instead of /root, where a
            # test-on-hosts launcher did not find them (2026-10-30)
            home = self._instance_home(h, acc)

        def inside(path):
            return self._inside(home, path)

        q = shlex.quote
        patterns = [p for p in (files or []) if p] if not into else []
        landing = dst
        if into:
            remote = inside(dst)
            is_dir = os.path.isdir(src)
            make = remote if is_dir else remote.rsplit('/', 1)[0] or '/'
            if h['type'] == 'docker':
                engine = self._engine(h)
                container = acc.get('container') or h['alias']
                cmds = [f'{engine} exec {container} mkdir -p {q(make)}',
                        f'{engine} cp {self.cm.utils.files.quote_path(src + (os.sep + "." if is_dir else ""))} {container}:{remote}']
                if user:
                    cmds.append(f'{engine} exec -u root {container} chown -R {user}:{user} {q(remote)}')
            else:
                distro = str(acc.get('distro') or h['alias'])
                mnt = self._wsl_mnt(src) + ('/.' if is_dir else '')
                copy = f'mkdir -p {q(make)} && cp -r {q(mnt)} {q(remote)}'
                cmds = [f'wsl.exe -d {distro}' + (f' --user {user}' if user else '') + f' -- sh -c "{copy}"']
            what = {'host': h['alias'], 'local': src, 'remote': remote}
        else:
            remote = inside(src)
            if h['type'] == 'docker':
                engine = self._engine(h)
                container = acc.get('container') or h['alias']
                # docker cp cannot choose files: with --files the folder lands in a folder of its own inside the local
                # one, and only the matching files move on. Before 2026-10-17 it landed in the local folder itself
                # and every file there that did not match was deleted - also the files that were there before
                if patterns and not dry_run:
                    landing = tempfile.mkdtemp(prefix='.cmeta-pull-', dir=dst)
                # a folder's contents into the local folder ("/." as docker cp reads it), a file into it
                cmds = [f'{engine} cp {container}:{remote}/. {self.cm.utils.files.quote_path(landing)}',
                        f'{engine} cp {container}:{remote} {self.cm.utils.files.quote_path(landing)}']
            else:
                distro = str(acc.get('distro') or h['alias'])
                mnt = self._wsl_mnt(dst)
                if patterns:
                    # only the matching files, with their sub-folders: the rest is not wanted, and a whole folder can
                    # hold names a drive of this machine cannot take (two that differ by case only, on NTFS)
                    names = ' -o '.join(f'-name {q(p)}' for p in patterns)
                    folder = f'cd {q(remote)} && find . -type f \\( {names} \\) -exec cp --parents -t {q(mnt)} {{}} +'
                else:
                    folder = f'cp -r {q(remote + "/.")} {q(mnt)}'
                copy = f'if [ -d {q(remote)} ]; then {folder}; else cp {q(remote)} {q(mnt + "/")}; fi'
                cmds = [f'wsl.exe -d {distro}' + (f' --user {user}' if user else '') + f' -- sh -c "{copy}"']
            what = {'host': h['alias'], 'remote': remote, 'local': dst}

        if dry_run:
            if con:
                for cmd in cmds:
                    print (f'DRY RUN: {cmd}')
            return dict(what, **{'return': 0, 'dry_run': True, 'cmds': cmds})

        file_form = False
        try:
            for i, cmd in enumerate(cmds):
                rr = self._run_local(cmd, capture=True, con=False, timeout=1800)
                ok = rr.get('returncode', 1) == 0
                if not into and h['type'] == 'docker':
                    if ok:
                        file_form = i == 1
                        break                               # the folder form worked; the file form is the alternative
                    if i == 0:
                        continue
                if not ok:
                    return self.cm.error(f'"{cmd}" failed: {(rr.get("stderr") or rr.get("stdout") or "").strip()}')

            # pull --files from a container: the matching files of what came move into the local folder with their
            # sub-folders (a file named by itself comes whatever its name); nothing else there is touched
            if landing != dst:
                for folder, _, names in os.walk(landing):
                    rel = os.path.relpath(folder, landing)
                    for name in names:
                        if file_form or any(fnmatch.fnmatch(name, p) for p in patterns):
                            target = os.path.normpath(os.path.join(dst, rel))
                            os.makedirs(target, exist_ok=True)
                            os.replace(os.path.join(folder, name), os.path.join(target, name))
        finally:
            if landing != dst:
                shutil.rmtree(landing, ignore_errors=True)

        if con:
            print (f'{h["alias"]}: ' + (f'{src} -> {remote}' if into else f'{remote} -> {dst}'))
        return dict(what, **{'return': 0})

    @staticmethod
    def _inside(home, path):
        """A path inside an instance: "\\" read as "/", a leading "~/" dropped, a relative path under the home of the
        instance's user (under "/" when that home is not known)."""
        path = str(path).replace('\\', '/')
        if path.startswith('~/'):
            path = path[2:]
        if not path.startswith('/'):
            path = (home + '/' + path) if home else ('/' + path)
        return path

    def _copy_carried(self, ctx, h, carrier, src, dst, into, files=None, dry_run=False, con=False):
        """
        A file or folder between this machine and a container that ANOTHER machine carries, as one stream through
        that machine: the engine's own "cp -" there reads a tar archive from its input (a push) or writes one to
        its output (a pull), and the connection to that machine carries it. Nothing is written on the machine in
        between and nothing is needed there but the engine. The archive is a file of this machine's temporary
        folder for the time of the copy.

        The paths, the folder and the file forms, --files and the owner of what lands in the container are those of
        a container of this machine (_copy_instance). A push keeps a file's mode (from Windows, where a file has
        none, every entry may be run - as the engine's own client does there) and copies a link as a link; a pull
        brings plain files and folders, with their modes and times, and leaves the rest out (counted).

        For a container (docker, podman) on a machine with a POSIX login shell. Refused in plain words: a WSL
        instance of another machine, a carrier whose login shell is PowerShell or cmd, and a path inside that holds
        a character one of the two shells on the way would read.
        """
        acc = h['desc'].get('access') or {}
        via = carrier['alias']
        if h['type'] != 'docker':
            return self.cm.error(f'{h["alias"]} is a {h["type"]} instance that {via} carries: a copy through another machine '
                                 f'is for containers - push to {via}, then copy there (cx host run {via} ...)')
        shell = self._shell(carrier).strip()
        if shell in ('powershell', 'pwsh', 'cmd'):
            return self.cm.error(f'{h["alias"]} is carried by {via}, whose login shell is {shell}: a copy through another '
                                 f'machine needs a POSIX shell there - push to {via}, then copy there (cx host run {via} ...)')

        engine = self._engine_word(ctx, h)                  # the engine's name: the carrier's own shell finds it
        container = acc.get('container') or h['alias']
        user = str(acc.get('user') or '')
        home = '/root' if user == 'root' else (f'/home/{user}' if user else '')
        if not home:
            home = self._instance_home(h, acc, ctx)         # the home of the container's own user, asked there

        remote = self._inside(home, dst if into else src)
        refused = sorted(set(remote) & set(CARRIED_PATH_REFUSED))
        if refused:
            return self.cm.error(f'the path {remote} inside {h["alias"]} holds {" ".join(repr(c) for c in refused)}: it rides in one '
                                 f'command line that this machine\'s shell and the shell of {via} both read - copy under '
                                 f'another name, then rename there')

        q = shlex.quote
        patterns = [p for p in (files or []) if p] if not into else []
        marker = None
        if into:
            is_dir = os.path.isdir(src)
            make = remote if is_dir else remote.rsplit('/', 1)[0] or '/'
            # a folder's entries at the top of the archive land in the folder named; a file lands at --to
            cmds = [f'{engine} exec {container} mkdir -p {q(make)}', f'{engine} cp - {container}:{q(make)}']
            if user:
                cmds.append(f'{engine} exec -u root {container} chown -R {user}:{user} {q(remote)}')
            what = {'host': h['alias'], 'via': via, 'local': src, 'remote': remote}
        else:
            # a line of its own before the archive: a login shell there may say things first (a profile's echo)
            marker = 'cmeta-carry-' + uuid.uuid4().hex
            cmds = [f'echo {marker} && {engine} cp {container}:{q(remote)} -']
            what = {'host': h['alias'], 'via': via, 'remote': remote, 'local': dst}

        if dry_run:
            if con:
                for cmd in cmds:
                    print (f'DRY RUN (on {via}): {cmd}')
            return dict(what, **{'return': 0, 'dry_run': True, 'cmds': cmds})

        fd, archive = tempfile.mkstemp(prefix='cmeta-carry-', suffix='.tar')
        os.close(fd)
        try:
            if into:
                try:
                    self._carry_pack(src, archive, name=None if is_dir else remote.rsplit('/', 1)[-1])
                except (OSError, tarfile.TarError) as e:
                    return self.cm.error(f'{src} could not be packed: {e}')

            for i, cmd in enumerate(cmds):
                feed = into and i == 1
                if feed or not into:
                    # the archive is this command's input (a push) or its output (a pull), on the connection
                    rc = self._cmd_run(ctx, carrier, cmd, stdin=feed)
                    if rc['return'] > 0: return rc
                    line = rc['cmd'] + (' < ' if feed else ' > ') + self.cm.utils.files.quote_path(archive)
                    rr = self._run_local(line, capture=True, con=False, timeout=1800)
                else:
                    rr = self._engine_cmd(ctx, h, cmd, timeout=600)
                    if rr['return'] > 0: return rr
                if rr.get('returncode', 1) != 0:
                    return self.cm.error(f'"{cmd}" failed on {via}: {(rr.get("stderr") or rr.get("stdout") or "").strip()}')

            if not into:
                try:
                    written, left = self._carry_unpack(archive, dst, patterns, marker)
                except (OSError, ValueError, EOFError, tarfile.TarError) as e:
                    return self.cm.error(f'what {via} sent of {remote} could not be unpacked into {dst}: {e}')
                what.update({'files': written, 'left_out': left})
        finally:
            try:
                os.remove(archive)
            except OSError:
                pass

        if con:
            note = f' ({what["left_out"]} that are not plain files or folders left out)' if what.get('left_out') else ''
            print (f'{h["alias"]} (through {via}): ' + (f'{src} -> {remote}' if into else f'{remote} -> {dst}') + note)
        return dict(what, **{'return': 0})

    @staticmethod
    def _carry_pack(src, archive, name=None):
        """
        A file or a folder of this machine as a tar archive for an engine's "cp -": a folder's entries at the top of
        the archive (they land in the folder named as the destination), a file under `name` (its own name when none).
        The owner is nobody's in particular (0): the container's side decides. From Windows, where a file has no mode,
        every entry may be run and only its owner may write - what the engine's own client makes of a Windows file.
        """
        windows = os.name == 'nt'

        def entry(info):
            if windows:
                info.mode = (info.mode | 0o111) & 0o755
            info.uid = info.gid = 0
            info.uname = info.gname = ''
            return info

        with tarfile.open(archive, 'w') as tar:
            if os.path.isdir(src):
                for item in sorted(os.listdir(src)):
                    tar.add(os.path.join(src, item), arcname=item, filter=entry)
            else:
                tar.add(src, arcname=name or os.path.basename(src), filter=entry)

    @staticmethod
    def _carry_unpack(archive, dst, patterns=None, marker=None):
        """
        What an engine's "cp <container>:<path> -" wrote - a tar archive, after the line `marker` when one was asked
        for - into a folder of this machine. Of a folder the archive names the folder itself first: that name is
        dropped and its contents land in `dst` with their sub-folders; a file lands in `dst`. With patterns only the
        files whose names match come, with the folders they need (a file that was named by itself comes whatever its
        name). Plain files and folders only, with their modes (not on Windows) and times: a link or a device is left
        out and counted. A name that would leave `dst`, or that a Windows drive would take as something else (a ":"),
        stops the unpacking (ValueError). Returns (files written, entries left out).
        """
        written = left = 0
        with open(archive, 'rb') as f:
            if marker:
                head = f.read(1 << 20)
                at = head.find(marker.encode('ascii'))
                if at < 0:
                    raise ValueError('no archive came: ' + (head[:300].decode('utf-8', 'replace').strip() or 'nothing at all'))
                at += len(marker)
                at += 1 if head[at:at + 1] == b'\r' else 0
                at += 1 if head[at:at + 1] == b'\n' else 0
                f.seek(at)

            with tarfile.open(fileobj=f, mode='r:') as tar:
                strip = None
                for member in tar:
                    parts = [p for p in member.name.replace('\\', '/').split('/') if p not in ('', '.')]
                    if strip is None:
                        strip = member.isdir()              # a folder comes under its own name; a file by itself
                    if strip:
                        parts = parts[1:]
                    if not parts:
                        continue
                    if '..' in parts or (os.name == 'nt' and any(':' in p for p in parts)):
                        raise ValueError(f'a name this machine cannot take as it is: {member.name}')

                    target = os.path.join(dst, *parts)
                    if member.isdir():
                        if not patterns:
                            os.makedirs(target, exist_ok=True)
                    elif member.isfile():
                        if strip and patterns and not any(fnmatch.fnmatch(parts[-1], p) for p in patterns):
                            continue
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        with tar.extractfile(member) as data, open(target, 'wb') as out:
                            shutil.copyfileobj(data, out)
                        if os.name != 'nt':
                            os.chmod(target, member.mode & 0o777)
                        os.utime(target, (member.mtime, member.mtime))
                        written += 1
                    else:
                        left += 1

        return written, left

    @staticmethod
    def _wsl_mnt(path):
        """A path of this machine as WSL sees it: D:\\x\\y -> /mnt/d/x/y."""
        p = os.path.abspath(path).replace('\\', '/')
        if len(p) > 1 and p[1] == ':':
            return '/mnt/' + p[0].lower() + p[2:]
        return p

    def _instance(self, ctx, arg1, force):
        """An instance cMeta made (a docker or wsl host with made_from), or any docker/wsl host with --force."""
        r = self._get_host(ctx, arg1)
        if r['return'] > 0: return r
        h = r['host']
        if h['type'] not in ('docker', 'wsl'):
            return self.cm.error(f'{h["alias"]} is a {h["type"]} host, not an instance (docker, podman or WSL)')
        made = bool(h['desc'].get('made_from')) or 'made-by-cmeta' in (h['cmeta'].get('tags') or [])
        if not made and not force:
            return self.cm.error(f'{h["alias"]} was not made by cMeta (no made_from): --force takes it anyway')
        return {'return': 0, 'host': h}

    def _wsl_location(self, h, distro):
        """The folder of a WSL instance's disk: made_from.location, else the default of get-host--wsl."""
        return str((h['desc'].get('made_from') or {}).get('location') or
                   os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'cmeta', 'wsl', distro))

    def _engine_cmd(self, ctx, h, cmd, timeout=600):
        """An engine or wsl.exe command for an instance, run here or on the parent that carries it; captured."""
        parent = None
        if h.get('via'):
            rp = self._get_host(ctx, h['via'])
            if rp['return'] > 0: return rp
            if not self._here(rp['host']):
                parent = rp['host']
        if parent is not None:
            rc = self._cmd_run(ctx, parent, cmd)
            if rc['return'] > 0: return rc
            cmd = rc['cmd']
        rr = self._run_local(cmd, capture=True, con=False, timeout=timeout)
        rr['return'] = 0
        return rr

    def _record_snapshot(self, h, record):
        """The snapshot appended to the host artifact's _desc (yaml or json, whichever it has)."""
        for name in ('_desc.yaml', '_desc.json'):
            path = os.path.join(h['path'], name)
            if os.path.isfile(path):
                break
        else:
            return self.cm.error(f'{h["alias"]} has no _desc file to record the snapshot in')
        r = self.cm.utils.files.safe_read_yaml_or_json(path)
        if r['return'] > 0: return r
        desc = r.get('data') or {}
        desc.setdefault('snapshots', []).append(record)
        return self.cm.utils.files.safe_write_file(path, desc, atomic=True, sort_keys=False, logger=self.logger)

    def _wait_ready(self, ctx, h, timeout=600):
        """
        True once a container's entrypoint has plugged and indexed its repositories (the file ~/.cmeta-ready it
        writes at the end; an image without that file in its entrypoint counts as ready at once): after "cx host
        up" or a restore, so that the next command inside finds every artifact.
        """
        check = 'if grep -q cmeta-ready "$HOME/entrypoint.sh" 2>/dev/null; then test -f "$HOME/.cmeta-ready"; else true; fi'
        r = self._cmd_run(ctx, h, check)
        if r['return'] > 0:
            return False
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            rr = self._run_local(r['cmd'], capture=True, con=False, timeout=60)
            if rr.get('returncode', 1) == 0:
                return True
            time.sleep(2)
        return False

    def _cmeta_version_on(self, ctx, h):
        """The 'cMeta version X' a host reports, or None."""
        r = self._cmd_run(ctx, h, 'cx --version')
        if r['return'] > 0:
            return None
        rr = self._run_local(r['cmd'], capture=True, con=False, timeout=120)
        for line in (rr.get('stdout', '') or '').splitlines():
            if 'cmeta version' in line.lower():
                return line.split('version', 1)[-1].strip()
        return None

    ############################################################
    def sync_endpoint_(self, ctx, arg1=None):
        """Resolve a host's SSH transport for sync tasks, without connecting or changing the host."""
        if not arg1:
            return self.cm.error('name one SSH host')
        r = self._get_host(ctx, arg1)
        if self.cm.catch_error(r, fail16=True): return r
        h = r['host']
        if h['type'] != 'ssh' or h.get('via'):
            return self.cm.error('sync endpoints currently require a direct SSH host')
        r = self._ssh_parts(h)
        if self.cm.catch_error(r, fail16=True): return r
        # the host's repositories folder (declared sync.repos_path, else the probed home, else ~/CMETA/repos):
        # where a sync task keeps the host's side of its backups (<repos>/local/result/sync-backup--...)
        return dict(r, host_uid=h['uid'], host_alias=h['alias'],
                    repos=self._sync_repos_path(h, h['desc'].get('sync') or {})[0])

    def sync_leftovers_(self, ctx, workdir=None, sides=None, filters=None, deleted=None, partial=False, con=False,
                        verbose=False):
        """
        For the named syncs (task::sync), what cx host sync does after its two-way runs: the folders a run left behind -
        emptied of every file it carries, held on a side by files its filters leave out (SQLite side files, a lock ...)
        - moved aside on that side, whole; a folder whose files changed lately is looked at again by the next run.

        workdir: the folder of the pair's rclone listings; sides: [Path1's, Path2's], each {'where' (its name for a
        person), 'host' (a host alias, or none: this machine), 'root' (the synced folder there), 'dest' (where its
        folders go there)}; filters: the run's rclone rules - the "-" ones before any "+" are what it leaves out;
        deleted: whether the run deleted anything (rclone queued a delete); partial: a side holds more than the rules
        select. -> {'return': 0, 'notes': [...], 'moved': {'1': bool, '2': bool}}
        """
        found = self._bisync_listings(None, None, workdir=str(workdir)) if workdir else None
        if not found:
            return {'return': 0, 'notes': [], 'moved': {}}
        patterns = []
        for rule in filters or []:
            sign, _, pattern = str(rule).strip().partition(' ')
            if sign == '+':
                break
            if sign == '-' and pattern.strip() not in ('', '**'):
                patterns.append(pattern.strip())
        resolved = {}
        for i, side in enumerate(list(sides or [])[:2], 1):
            h = None
            if str(side.get('host') or 'local') != 'local':
                r = self._select(ctx, str(side['host']).split('::')[-1])
                if r.get('return', 0) > 0 or not r.get('hosts'):
                    return {'return': 0, 'notes': [f'the folders this run emptied were not looked at on {side.get("where")}: '
                                                   f'no host {side["host"]}'], 'moved': {}}
                h = r['hosts'][0]
            resolved[i] = dict(side, host=h)
        if len(resolved) != 2:
            return self.cm.error('sync_leftovers needs the two sides of the pair')
        notes, went = self._leftovers_both(ctx, found, resolved, patterns, False, deleted, bool(partial), con, verbose)
        return {'return': 0, 'notes': notes, 'moved': {str(k): v for k, v in went.items()}}

    def show_(
        self,
        ctx,
        arg1=None,          # host alias
        project=None,      # named environment; omitted: the host's global environment
    ):
        """
        Everything known about a host: the declared _desc.yaml, then the observed state.yaml.

            cx host show lab-laptop-ubuntu
        """

        con = ctx['control'].get('con', False)

        if not arg1:
            return self.cm.error('which host? cx host show <host>')

        r = self._get_host(ctx, arg1, project=project)
        if self.cm.catch_error(r): return r
        h = r['host']

        if con:
            import yaml
            print(f'# {h["alias"]}  ({h["path"]})')
            print('')
            print('# --- declared (_desc.yaml)')
            print(yaml.safe_dump(h['desc'], sort_keys=False, allow_unicode=True, width=120).rstrip())
            print('')
            print('# --- observed (state.yaml)')
            print(yaml.safe_dump(h['state'], sort_keys=False, allow_unicode=True, width=120).rstrip()
                  if h['state'] else '# never probed - run: cx host probe ' + h['alias'])

        return {'return': 0, 'host': {'alias': h['alias'], 'path': h['path'], 'desc': h['desc'], 'state': h['state']}}

    ############################################################
    # Selection and loading
    ############################################################

    def _project_host(self, h, name):
        """Select an environment without changing the cached host or inheriting its global sync."""
        desc = h.get('host_desc') or h['desc']
        project = (desc.get('projects') or {}).get(name)
        if not isinstance(project, dict):
            return self.cm.error(f'host "{h["alias"]}" has no project "{name}"')
        for key in ('path', 'venv'):
            if not project.get(key):
                return self.cm.error(f'project "{name}" needs {key}')
        if not (project.get('cmeta') or {}).get('home'):
            return self.cm.error(f'project "{name}" needs cmeta.home')
        if self._shell(h).strip() in ('cmd', 'none') or h['type'] == 'adb':
            return self.cm.error('project environments require a POSIX or PowerShell host shell')
        selected = copy.deepcopy(h)
        selected['host_desc'] = copy.deepcopy(desc)
        selected['project'] = name
        selected['project_desc'] = copy.deepcopy(project)
        for key in ('cmeta', 'sync', 'commands'):
            selected['desc'][key] = copy.deepcopy(project.get(key) or {})
        root_state = h.get('host_state') or h.get('state') or {}
        selected['host_state'] = copy.deepcopy(root_state)
        selected['state'] = copy.deepcopy((root_state.get('projects') or {}).get(name) or {})
        return {'return': 0, 'host': selected}

    def _project_command(self, h, cmd):
        """An explicit project always selects its venv and cMeta home, or fails before the command."""
        p = h['project_desc']
        venv, path, home = str(p['venv']), str(p['path']), str(p['cmeta']['home'])
        if self._shell(h).strip() in ('powershell', 'pwsh'):
            q = lambda value: "'" + value.replace("'", "''") + "'"
            return (f'if (!(Test-Path -LiteralPath {q(venv + "/Scripts/cx.exe")})) {{ throw "Project cx missing" }}; '
                    f'Set-Location -LiteralPath {q(path)} -ErrorAction Stop; '
                    f'$env:VIRTUAL_ENV={q(venv)}; $env:CMETA_HOME={q(home)}; '
                    f'$env:PATH={q(venv + "/Scripts;")}+$env:PATH; '
                    'Remove-Item Env:CMETA_INTERNAL_REPO_PATH -ErrorAction SilentlyContinue; ' + cmd)
        q = shlex.quote
        command_shell = q(shlex.split(self._shell(h))[0])
        return (f'test -x {q(venv + "/bin/cx")} && cd {q(path)} && '
                f'. {q(venv + "/bin/activate")} && export CMETA_HOME={q(home)} && '
                'unset CMETA_INTERNAL_REPO_PATH && ' + command_shell + ' -c ' + q(cmd))

    def _global_command_here(self, h, cmd):
        """On the host itself, don't let an activated project override its declared global cx."""
        home = (h['desc'].get('cmeta') or {}).get('home')
        cx = (h.get('state') or {}).get('cx')
        if not home or not cx or self._shell(h).strip() in ('powershell', 'pwsh', 'cmd', 'none'):
            return cmd
        active = os.environ.get('VIRTUAL_ENV')
        paths = os.environ.get('PATH', '').split(os.pathsep)
        if active:
            active_bin = os.path.normpath(os.path.join(active, 'bin'))
            paths = [p for p in paths if os.path.normpath(p) != active_bin]
        paths.insert(0, os.path.dirname(cx))
        q = shlex.quote
        return (f'test -x {q(cx)} && export CMETA_HOME={q(str(home))} && '
                f'export PATH={q(os.pathsep.join(paths))} && '
                'unset VIRTUAL_ENV CONDA_PREFIX CMETA_INTERNAL_REPO_PATH && '
                + q(shlex.split(self._shell(h))[0]) + ' -c ' + q(cmd))

    def _project_rows(self, h):
        desc = h.get('host_desc') or h['desc']
        names = [h['project']] if h.get('project') else list(desc.get('projects') or {})
        rows = []
        for name in names:
            p = desc['projects'][name]
            st = h['state'] if h.get('project') else ((h.get('state') or {}).get('projects') or {}).get(name, {})
            server = (h.get('project_status') or {}).get(name) or st.get('server') or {}
            if self._retired(h):
                server = {'status': 'retired', 'url': (p.get('server') or {}).get('url')}
            # a server the task start-after-restart keeps (server: run): its start and stop are that task's
            kept = kept_server(name, p.get('server'))
            rows.append({'alias': name, 'path': p.get('path'), 'cmeta': st.get('cmeta_version', '-'),
                         'aops': st.get('aops_version', '-'), 'python': st.get('cmeta_python') or '-', 'server': server,
                         'status': server.get('status', 'not checked'), 'probed': st.get('probed_at'),
                         # the command that starts the server on the host (cx host up <host> --project=<name>)
                         'start': kept['start'] if kept else str((p.get('server') or {}).get('start') or ''),
                         # ... and the one that stops it (cx host down <host> --project=<name>)
                         'stop': kept['stop'] if kept else str((p.get('server') or {}).get('stop') or ''),
                         # kept: it can start in a window and after every restart (cx host autostart)
                         'kept': bool(kept), 'run': str((p.get('server') or {}).get('run') or ''),
                         # the public URLs of the server checked from this machine (status: _public_status_all)
                         'public': list((h.get('public_status') or {}).get(name) or []),
                         # the address a browser opens for it (the links of the /host page)
                         'browse': self._browse_url(p.get('server') or {})})
        return rows

    @staticmethod
    def _browse_url(server):
        """The address a browser opens for a project's server: its "browse" when declared; else its "url" unless that
        is the machine itself (127.0.0.1, localhost: no other machine reaches it); else its first public URL, as the
        site's root (a health path is not a page); else ''."""
        url = str(server.get('browse') or '')
        if url:
            return url
        url = str(server.get('url') or '')
        host = urllib.parse.urlsplit(url).hostname or ''
        if url and host and host != 'localhost' and not host.startswith('127.') and host != '::1':
            return url
        public = server.get('public')
        public = [public] if isinstance(public, str) else list(public or [])
        if public:
            parts = urllib.parse.urlsplit(str(public[0]))
            return f'{parts.scheme}://{parts.netloc}/' if parts.scheme and parts.netloc else ''
        return ''

    @staticmethod
    def _public_urls(server):
        """The URLs of a project's server checked FROM HERE, not through the host: its "public" list (a string or a
        list), else its "url" when that is not a loopback, private or link-local address - a site behind a tunnel or
        a proxy is reachable from anywhere, and a host whose ssh is down can still serve it."""
        urls = server.get('public')
        if isinstance(urls, str):
            urls = [urls]
        if urls:
            return [str(u) for u in urls if u]
        url = str(server.get('url') or '')
        host = urllib.parse.urlsplit(url).hostname or ''
        if not url or not host:
            return []
        try:
            ip = ipaddress.ip_address(host)
            # 100.64.0.0/10 is the shared address space Tailscale uses: ipaddress does not call it private
            private = ip.is_loopback or ip.is_private or ip.is_link_local or ip in ipaddress.ip_network('100.64.0.0/10')
        except ValueError:
            private = host == 'localhost' or host.endswith(('.local', '.localhost', '.internal'))
        return [] if private else [url]

    def _public_status_all(self, hosts, timeout=DEFAULT_PUBLIC_TIMEOUT, slow=PUBLIC_SLOW_SECONDS):
        """The public URLs of every project's server checked from this machine, all at once: "works" (HTTP 2xx or
        3xx, a redirect not followed - a sign-in page answers 303), "http <code>", "timeout", "unreachable". Kept in
        h['public_status'] = {project: [{'url', 'status', 'http_status', 'checked_at', 'seconds'}]}: the seconds the
        check took; 'slow': True beside "works" when that was more than `slow` seconds (a site that answers, but
        late - a busy server, a front server waiting for a stuck backend); 'limit': the seconds waited, beside
        "timeout". The status words are those of before, for every reader of them.

        A server whose public address answers otherwise when all is well says so (server: public_expected_status,
        one status or a list, as expected_status is for the check on the host): a site behind a sign-in proxy
        answers 401 to a request that carries no sign-in. Those answers, and only those, are "works" then."""
        from concurrent.futures import ThreadPoolExecutor

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None

        opener = urllib.request.build_opener(NoRedirect())
        jobs = []
        for h in hosts:
            h['public_status'] = {}
            if self._retired(h):
                continue
            desc = h.get('host_desc') or h['desc']
            names = [h['project']] if h.get('project') else list(desc.get('projects') or {})
            for name in names:
                server = ((desc.get('projects') or {}).get(name) or {}).get('server') or {}
                expected = server.get('public_expected_status')
                if isinstance(expected, int):
                    expected = [expected]
                for url in self._public_urls(server):
                    jobs.append((h, name, url, expected))

        def check(job):
            h, name, url, expected = job
            result = {'url': url, 'checked_at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}
            started = time.monotonic()
            try:
                request = urllib.request.Request(url, headers={'User-Agent': 'cmeta-host-status'})
                try:
                    with opener.open(request, timeout=float(timeout)) as response:
                        status = response.status
                except urllib.error.HTTPError as error:
                    status = error.code
                ok = status in expected if expected is not None else 200 <= status < 400
                result.update(http_status=status, status='works' if ok else f'http {status}')
            except Exception as error:
                reason = getattr(error, 'reason', error)
                timed_out = isinstance(reason, (TimeoutError, socket.timeout)) or 'timed out' in str(error).lower()
                result['status'] = 'timeout' if timed_out else 'unreachable'
                if timed_out:
                    result['limit'] = timeout
            result['seconds'] = round(time.monotonic() - started, 1)
            if result['status'] == 'works' and result['seconds'] > slow:
                result['slow'] = True
            return job, result

        if jobs:
            with ThreadPoolExecutor(max_workers=min(16, len(jobs))) as pool:
                for (h, name, url, expected), result in pool.map(check, jobs):
                    h['public_status'].setdefault(name, []).append(result)

    def _project_details(self, hosts, columns):
        """{host alias: [project row]}: the cells of each project by table column, printed aligned under its
        host's row (a server row: its status, health URL and versions); the text left over follows the last column."""
        out = {}
        for h in hosts:
            declared = (h.get('host_desc') or h['desc']).get('projects') or {}
            rows = []
            for p in self._project_rows(h):
                # a host that is down or a failed check has no URL in its result: show the declared one
                url = (p['server'] or {}).get('url') or ((declared.get(p['alias']) or {}).get('server') or {}).get('url', '')
                probed = p['probed'] or ''
                row = {'alias': '  * ' + p['alias'], 'type': 'server' if url else 'project', 'status': p['status'],
                       'cmeta': p['cmeta'], 'aops': p['aops'], 'python': p['python'],
                       'probed': probed[:16].replace('T', ' ')}
                if 'ADDRESS' in columns:
                    row['address'] = url
                    row['extra'] = f'(cMeta: {p["cmeta"]}  AOPS: {p["aops"]}  Python: {p["python"]})'
                else:
                    # cx host ls: the versions have their own columns; without STATUS, the status saved by the last check
                    row['extra'] = url + ('' if 'STATUS' in columns or not p['server'] else f'  ({p["status"]} at the last check)')
                rows.append(row)
                # the public URLs of the server, checked from here: one line each under the project
                for pub in p.get('public') or []:
                    site = site_label(pub['url'])
                    prow = {'alias': '      ' + site, 'type': 'web', 'status': pub.get('status', ''), 'cmeta': '', 'aops': '',
                            'python': '', 'probed': ''}
                    if 'ADDRESS' in columns:
                        prow['address'] = pub['url']
                        said = [f'HTTP {pub["http_status"]}'] if pub.get('http_status') else []
                        if pub.get('slow'):
                            said.append(f'slow: {pub.get("seconds")} s')
                        if pub.get('limit'):
                            said.append(f'no answer within {pub["limit"]} s')
                        prow['extra'] = f'({", ".join(said)})' if said else ''
                    else:
                        prow['extra'] = pub['url']
                    rows.append(prow)
            out[h['alias']] = rows
        return out

    def _project_status_all(self, ctx, hosts, timeout=DEFAULT_STATUS_TIMEOUT, cmd_timeout=DEFAULT_STATUS_CMD_TIMEOUT):
        """One bounded remote HTTP check batch per reachable host; never start a project server."""
        from concurrent.futures import ThreadPoolExecutor

        def one(h):
            desc = h.get('host_desc') or h['desc']
            names = [h['project']] if h.get('project') else list(desc.get('projects') or {})
            if not names: return
            if self._retired(h):
                h['project_status'] = {name: {'status': 'retired'} for name in names}
                return
            if not self._usable(h):
                h['project_status'] = {name: {'status': 'host ' + str(h.get('status') or 'down')} for name in names}
                return
            servers = {}
            for name in names:
                server = desc['projects'][name].get('server') or {}
                servers[name] = server
            # Execute using the host's ordinary Python, so a missing project venv is not a false host outage.
            code = project_check_code(servers, timeout)
            base = copy.deepcopy(h)
            base['desc'] = copy.deepcopy(desc)
            base.pop('project', None)
            if self._shell(base).strip() in ('powershell', 'pwsh'):
                import base64
                encoded = base64.b64encode(code.encode()).decode()
                script = "python -c \"import base64;exec(base64.b64decode('" + encoded + "'))\"\n"
            else:
                script = "python3 - <<'CMETA_PROJECT_STATUS'\n" + code + 'CMETA_PROJECT_STATUS\n'
            r = self._temp_script(script, suffix='.ps1' if self._shell(base).strip() in ('powershell', 'pwsh') else '.sh')
            if r['return'] == 0:
                r = self._cmd_stdin(ctx, base, r['path'])
            try:
                if r['return'] > 0: raise ValueError(r.get('error'))
                rr = self._run_local(r['cmd'], capture=True, timeout=int(cmd_timeout), con=False)
                if rr.get('returncode', 1) != 0: raise ValueError('remote check failed')
                h['project_status'] = json.loads(rr.get('stdout', '').strip().splitlines()[-1])
            except (ValueError, IndexError):
                h['project_status'] = {name: {'status': 'check failed'} for name in names}

        with ThreadPoolExecutor(max_workers=min(16, len(hosts) or 1)) as pool:
            list(pool.map(one, hosts))

    def _select(self, ctx, arg1=None, tags=None, machine=None, type=None, project=None):
        """Find host artifacts (base find) and load their _desc.yaml and state.yaml."""

        if arg1 is not None and arg1 in self._host_cache and not (tags or machine or type or project):
            return {'return': 0, 'hosts': [self._host_cache[arg1]]}

        # Program contexts contain loaded API modules, which cannot be deep-copied.
        # Keep the context shared, as for other nested access() calls.
        p = self._prepare_input_from_ctx(ctx, base=True)
        p.update({'command': 'find', 'ctx': ctx, 'arg1': arg1, 'tags': tags, 'con': False})
        r = self.cm.access(p)
        if r['return'] > 0 and r['return'] != 16: return r

        # A host kept in an archive repository ("archive: true" in its _cmr.yaml - a machine given back or deleted,
        # moved there with "cx host move <host> <archive repo>:") is out of every fleet selection, listing and page;
        # named exactly, it is still found (2026-11-02, a deleted cloud VM in an archive repository)
        exact = arg1 is not None and not any(c in str(arg1) for c in '*?')

        hosts = []
        for a in r.get('artifacts', []):
            # Alias-only lookups follow redirects in base find; fleet selections skip the stubs.
            if (a.get('cmeta') or {}).get('migrated_to'):
                continue
            if not exact and self._in_archive_repo(a.get('path')):
                continue
            h = self._load_host(a)
            if machine and h['machine'] != machine: continue
            if type and h['type'] != type: continue
            hosts.append(h)

        hosts.sort(key=lambda x: x['alias'])
        if project:
            selected = []
            for h in hosts:
                r = self._project_host(h, project)
                if r['return'] > 0: return r
                selected.append(r['host'])
            hosts = selected
        return {'return': 0, 'hosts': hosts}

    def _in_archive_repo(self, path):
        """Whether the artifact at `path` lives in a repository whose _cmr.yaml says "archive: true" (read from the
        file, cached per repository: a flag added later is seen without a reindex)."""
        if not path:
            return False
        cache = self.__dict__.setdefault('_archive_repo_cache', {})
        d = os.path.dirname(os.path.abspath(path))
        for _ in range(8):
            if d in cache:
                return cache[d]
            f = os.path.join(d, '_cmr.yaml')
            if os.path.isfile(f):
                cache[d] = bool((self._read_yaml(f) or {}).get('archive'))
                return cache[d]
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
        return False

    def _get_host(self, ctx, alias, project=None):
        """Exactly one host."""
        r = self._select(ctx, alias, project=project)
        if r['return'] > 0: return r
        hosts = r['hosts']
        if len(hosts) == 0:
            return self.cm.error(f'host "{alias}" not found')
        if len(hosts) > 1:
            return self.cm.error(f'"{alias}" matches {len(hosts)} hosts: ' + ', '.join(h['alias'] for h in hosts))
        return {'return': 0, 'host': hosts[0]}

    def _load_host(self, a):
        path = a['path']
        parts = a.get('cmeta_ref_parts', {})
        alias = parts.get('artifact_alias') or parts.get('artifact_uid') or os.path.basename(path)
        desc = self._read_yaml(os.path.join(path, DESC_FILE))
        state = self._read_yaml(os.path.join(path, STATE_FILE))
        # Wireless ports/transport names can change; the observed endpoint is state, not configuration.
        if desc.get('type') == 'adb' and (desc.get('access') or {}).get('wireless'):
            observed = state.get('adb_connection') or {}
            if observed.get('serial'):
                desc.setdefault('access', {})['serial'] = observed['serial']
        # "via" is one parent, or a list of candidate parents for a device that moves between machines
        # (a phone or a tablet plugged into whichever machine is at hand): then the parent that saw it
        # last (state.yaml via_now) is the working guess until _resolve_via asks around
        via_raw = desc.get('via')
        if isinstance(via_raw, (list, tuple)):
            via_list = [self._ref_alias(v) for v in via_raw]
        else:
            via_list = [self._ref_alias(via_raw)]
        via_list = [v for v in via_list if v]
        via_now = state.get('via_now') if len(via_list) > 1 else None
        h = {
            'alias': alias,
            'uid': parts.get('artifact_uid'),
            'path': path,
            'cmeta': a.get('cmeta', {}),
            'desc': desc,
            'state': state,
            'type': str(desc.get('type') or 'ssh'),
            'machine': self._ref_alias(desc.get('machine')),
            'via': via_now if via_now in via_list else (via_list[0] if via_list else None),
            'via_list': via_list,
            'via_resolved': len(via_list) <= 1,
            'via_seen': None,
            'status': None,
        }
        self._host_cache[alias] = h
        return h

    def _read_yaml(self, path):
        if not os.path.isfile(path):
            return {}
        r = self.cm.utils.files.safe_read_file(path, logger=self.logger)
        if r['return'] > 0:
            return {}
        return r.get('data') or {}

    @staticmethod
    def _ref_alias(ref):
        """'machine,uid::my-pc,uid' or 'my-pc' -> 'my-pc'; a UID alone stays. An alias may hold commas: only a UID after
        the last one is cut."""
        if not ref:
            return None
        s = str(ref)
        if '::' in s:
            s = s.split('::')[-1]
        name = parse_cmeta_name(s).get('name') or {}
        return name.get('alias') or name.get('uid') or s.strip()

    @staticmethod
    def _csv(value):
        if not value:
            return []
        if isinstance(value, (list, tuple)):
            items = []
            for v in value:
                items += [x.strip() for x in str(v).split(',')]
        else:
            items = [x.strip() for x in str(value).split(',')]
        return [x for x in items if x]

    @staticmethod
    def _is_explicit(arg1, hosts):
        """One host named outright (no wildcard): then being down is an error, not a skip."""
        return bool(arg1) and '*' not in str(arg1) and '?' not in str(arg1) and len(hosts) == 1

    ############################################################
    # A device that moves between machines: via = [parent, parent, ...]
    ############################################################

    def _resolve_via(self, ctx, h, timeout=DEFAULT_STATUS_TIMEOUT, cmd_timeout=DEFAULT_STATUS_CMD_TIMEOUT):
        """
        For a host declared with several parents (via: [a, b, c] - a phone or a tablet plugged into
        whichever machine is at hand): the parent that reaches it now. Every candidate is asked at once
        (a parent that is up runs "adb devices", or lists its USB devices for a usb host; a cold fleet then
        costs the slowest parent, not the sum);
        among the parents that list the host's serial the one recorded in state.yaml (via_now) wins, then
        the declared order: h['via'] points at it and state.yaml remembers it (via_now, via_seen_at).
        Runs once per process; h['via_seen'] says whether any parent sees the device, h['via_tried'] what
        each parent answered and how long it took.
        """
        if h.get('via_resolved'):
            return h.get('via')
        h['via_resolved'] = True
        cands = list(h.get('via_list') or [])
        now = (h.get('state') or {}).get('via_now')
        if now in cands:
            cands.remove(now)
            cands.insert(0, now)
        serial = str((h['desc'].get('access') or {}).get('serial') or '')
        usb, usb_why = usb_access_of(h['desc']) if h['type'] == 'usb' else (None, None)

        # The parent artifacts first, one after the other (the index is not asked from several threads)
        parents = []
        for alias in cands:
            r = self._get_host(ctx, alias)
            parents.append((alias, r.get('host'), r.get('error')))

        def ask(item):
            alias, p, error = item
            t0 = time.monotonic()
            if p is None:
                return alias, None, f'{alias}: {error}', 0.0
            parent = None if self._here(p) else p
            if parent is not None:
                ps = self._status(ctx, parent, timeout, cmd_timeout)
                if ps != 'up':
                    return alias, None, f'{alias} {ps}', time.monotonic() - t0
            if h['type'] == 'usb':
                # the parent's USB listing: the declared device is plugged into it, or not (without a serial number
                # any device of the declared vendor and product counts, as any device does for adb)
                if usb is None:
                    return alias, None, f'{alias}: {usb_why}', time.monotonic() - t0
                devices, reason = self._usb_devices(ctx, parent, cmd_timeout)
                dt = time.monotonic() - t0
                if devices is None:
                    return alias, None, f'{alias}: {reason}', dt
                if usb_found(devices, usb):
                    return alias, devices, f'{alias}: connected', dt
                return alias, None, f'{alias}: not connected', dt
            if h['type'] != 'adb':
                return alias, {}, f'{alias}: up', time.monotonic() - t0        # another type with several parents: up is enough
            devices, reason = self._adb_devices(ctx, parent, cmd_timeout)
            dt = time.monotonic() - t0
            if devices is None:
                return alias, None, f'{alias}: {reason}', dt
            if (serial and serial in devices) or (not serial and devices):
                return alias, devices, f'{alias}: connected', dt
            return alias, None, f'{alias}: not connected', dt

        from concurrent.futures import ThreadPoolExecutor
        answers = []
        if parents:
            with ThreadPoolExecutor(max_workers=len(parents)) as ex:
                answers = list(ex.map(ask, parents))

        tried = []
        seen_on = None
        for alias, devices, line, dt in answers:            # in preference order: via_now first, then as declared
            tried.append(f'{line} ({dt:.1f}s)')
            if devices is not None and seen_on is None:
                seen_on = alias
                if devices:
                    h['usb_devices' if h['type'] == 'usb' else 'adb_devices'] = devices
        h['via_tried'] = tried
        h['via_seen'] = seen_on is not None
        if seen_on is not None:
            h['via'] = seen_on
            if seen_on != now:
                self._update_state(h, {'via_now': seen_on,
                                       'via_seen_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds')})
        return h['via'] if seen_on is not None else None

    def _update_state(self, h, updates):
        """Merge a few observed keys into the host's state.yaml (read-modify-write, atomic)."""
        path = os.path.join(h['path'], STATE_FILE)
        state = dict(self._read_yaml(path))
        state.update(updates)
        r = self.cm.utils.files.safe_write_file(path, state, atomic=True, sort_keys=False, logger=self.logger)
        if r['return'] == 0:
            h['state'] = state
        return r

    def _adb_cmd(self, parent, args):
        """
        adb with `args` on a parent host (None = this machine): the adb on PATH here, else the copy that
        cMeta set up as a tool - "cx tool run adb" detects it or installs the platform tools on first use,
        and --con- keeps cMeta's own console output out of adb's (the parent's login shell has cx on PATH).
        """
        if parent is None and shutil.which('adb'):
            return 'adb ' + args
        return 'cx tool run adb -q --con- -- ' + args

    def _adb_devices(self, ctx, parent, timeout=DEFAULT_STATUS_CMD_TIMEOUT):
        """
        ({serial: state} as "adb devices" reports them on a parent (None = here), reason): the dict is
        None when adb did not answer and the reason says why ("adb not available", "timeout: no answer
        in 20s on <parent>"). The command is killed at the timeout: a status never waits for a hung adb
        server or ssh. During a status of several hosts (_status_all) a parent is asked once: the moving
        devices ask the same parent at the same moment, the first asker runs the command and the others
        wait for its answer - one ssh login per parent, not one per device.
        """
        batch = self._adb_batch
        if batch is None:
            return self._adb_devices_now(ctx, parent, timeout)
        key = parent['alias'] if parent is not None else None
        with self._adb_lock:
            lock = self._adb_locks.setdefault(key, threading.Lock())
        with lock:
            if key not in batch:
                batch[key] = self._adb_devices_now(ctx, parent, timeout)
            return batch[key]

    def _adb_devices_now(self, ctx, parent, timeout=DEFAULT_STATUS_CMD_TIMEOUT):
        """One "adb devices" on the parent, now (see _adb_devices)."""
        where = f' on {parent["alias"]}' if parent is not None else ''
        cmd = self._adb_cmd(parent, 'devices')
        if parent is not None:
            r = self._cmd_run(ctx, parent, cmd)
            if r['return'] > 0:
                return None, f'adb not available{where}: {r["error"]}'
            cmd = r['cmd']
        rr = self._run_quick(cmd, timeout)
        if rr.get('timeout'):
            return None, f'timeout: no answer in {int(timeout)}s{where}'
        if rr.get('returncode', 1) != 0:
            return None, f'adb not available{where}'
        out = {}
        for line in (rr.get('stdout', '') or '').splitlines():
            line = line.strip()
            if not line or line.lower().startswith('list of') or line.startswith('*'):
                continue
            parts = line.split()
            if len(parts) >= 2:
                out[parts[0]] = parts[1]
        return out, 'ok'

    def _usb_system(self, parent):
        """
        Which listing of USB_LIST a parent (None = this machine) gives: this machine's own system; for another host
        its shell (PowerShell or cmd: Windows), then the kernel its last probe recorded (uname -s), then its declared
        os. None when none of these says it - nothing is listed on a guess.
        """
        if parent is None:
            return {'Windows': 'windows', 'Linux': 'linux', 'Darwin': 'darwin'}.get(platform.system())
        if self._shell(parent).strip() in ('powershell', 'pwsh', 'cmd'):
            return 'windows'
        kernel = str((parent.get('state') or {}).get('kernel') or '').split()
        if kernel and kernel[0].lower() in ('linux', 'darwin'):
            return kernel[0].lower()
        declared = str((parent.get('desc') or {}).get('os') or '').strip().lower()
        if declared == 'windows':
            return 'windows'
        if declared in ('macos', 'darwin'):
            return 'darwin'
        if declared in LINUX_OS_WORDS:
            return 'linux'
        return None

    def _usb_devices(self, ctx, parent, timeout=DEFAULT_STATUS_CMD_TIMEOUT):
        """
        ([{vendor, product, serial, name}] the USB devices present on a parent (None = this machine), reason): the
        list is None when the listing did not answer, and the reason says why. During a status of several hosts
        (_status_all) a parent is listed once, as _adb_devices does: the boards plugged into one machine share it.
        """
        batch = getattr(self, '_usb_batch', None)
        if batch is None:
            return self._usb_devices_now(ctx, parent, timeout)
        key = parent['alias'] if parent is not None else None
        with self._adb_lock:
            lock = self._adb_locks.setdefault(('usb', key), threading.Lock())
        with lock:
            if key not in batch:
                batch[key] = self._usb_devices_now(ctx, parent, timeout)
            return batch[key]

    def _usb_devices_now(self, ctx, parent, timeout=DEFAULT_STATUS_CMD_TIMEOUT):
        """One USB listing of the parent, now (see _usb_devices)."""
        where = f' on {parent["alias"]}' if parent is not None else ''
        system = self._usb_system(parent)
        if system is None:
            if parent is None:
                return None, f'no USB listing for this system ({platform.system()})'
            return None, (f'the system of {parent["alias"]} is not known - probe it (cx host probe {parent["alias"]}) '
                          f'or declare its os')
        code = USB_LIST[system]
        if parent is None:
            cmd = self._powershell_command('powershell', code) if system == 'windows' else code
        else:
            if system == 'windows' and self._shell(parent).strip() == 'cmd':
                code = self._powershell_command('powershell', code)
            r = self._cmd_run(ctx, parent, code)
            if r['return'] > 0:
                return None, f'USB listing not available{where}: {r["error"]}'
            cmd = r['cmd']
        rr = self._run_quick(cmd, timeout)
        if rr.get('timeout'):
            return None, f'timeout: no answer in {int(timeout)}s{where}'
        if rr.get('returncode', 1) != 0:
            err = [x.strip() for x in (rr.get('stderr', '') or '').splitlines() if x.strip()]
            return None, f'USB listing failed{where}' + (f': {err[-1][:200]}' if err else '')
        return usb_devices_of(system, rr.get('stdout', '')), 'ok'

    @staticmethod
    def _run_quick(cmd, timeout, decode=None, flags=0):
        """
        A status check: `cmd` through the local shell, output captured, the whole process tree killed at
        the timeout (the engine's run helper waits for a hung child; a shell's child, ssh.exe, would keep
        the pipes open after the shell alone is killed). {'returncode', 'stdout', 'stderr', 'timeout'}.
        No check reads stdin, so it is closed: Windows' ssh.exe on a console stdin (a cserver or a cx started in
        cmd.exe) waits for a key after the remote command ended - every check through ssh timed out (2026-10-29).
        What it is: two ssh.exe at once that read one console do not end when their remote commands have ended
        (reproduced 2026-12-06: a short command beside a longer one ran to its limit, and came back at once with
        its input closed) - a page that asks several hosts at once makes exactly that of its server's console.

        Every command whose output is captured runs this way too (_run_local): `timeout` None = no limit,
        `decode` the engine's own decoding of a command's output, `flags` the creation flags of a process
        without a console (Windows). The tree is ended as well when this call is interrupted (Ctrl+C).
        """
        posix = os.name != 'nt'
        limit = None if timeout is None else max(1, int(timeout))

        def end_tree():
            try:
                if posix:
                    import signal
                    os.killpg(os.getpgid(p.pid), signal.SIGKILL)
                else:
                    subprocess.run(['taskkill', '/T', '/F', '/PID', str(p.pid)], capture_output=True, stdin=subprocess.DEVNULL)
            except Exception:
                pass
            try:
                p.kill()
            except Exception:
                pass

        try:
            p = subprocess.Popen(cmd, shell=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 start_new_session=posix, creationflags=flags)
        except OSError as e:
            return {'returncode': 127, 'stdout': '', 'stderr': str(e), 'timeout': False}
        timed_out = False
        try:
            out, err = p.communicate(timeout=limit)
        except subprocess.TimeoutExpired:
            timed_out = True
            end_tree()
            try:
                out, err = p.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                out, err = b'', b''
        except BaseException:
            end_tree()
            raise
        if decode is None:
            decode = lambda b: (b or b'').decode('utf-8', errors='replace') if isinstance(b, bytes) else (b or '')
        return {'returncode': None if timed_out else p.returncode, 'stdout': decode(out), 'stderr': decode(err),
                'timeout': timed_out}

    @staticmethod
    def _tool_text(value):
        """A probed tool version for the table: '-' when absent; older probes stored the raw command output."""
        s = str(value or '').strip()
        if not s or s == '-':
            return '-'
        low = s.lower()
        if 'not found' in low or 'not recognized' in low or 'no such file' in low or 'cannot access' in low:
            return '-'
        if low.startswith('docker version '):
            s = s[len('docker version '):].split(',')[0].strip()
        elif low.startswith('podman version '):
            s = s[len('podman version '):].strip()
        return s if len(s) <= 22 else s[:21] + '~'

    ############################################################
    # Status
    ############################################################

    @staticmethod
    def _retired(h):
        """Retirement is declared, never inferred from a failed connection or an alias."""
        return (h.get('host_desc') or h.get('desc') or {}).get('retired') is True

    def _status_all(self, ctx, hosts, timeout=DEFAULT_STATUS_TIMEOUT, cmd_timeout=DEFAULT_STATUS_CMD_TIMEOUT):
        """Fill h['status'] (and h['status_time'], seconds) for every host, all checks at once."""
        from concurrent.futures import ThreadPoolExecutor

        def one(h):
            t0 = time.monotonic()
            try:
                h['status'] = self._status(ctx, h, timeout, cmd_timeout)
            except Exception as e:
                h['status'] = f'error: {e}'
            h['status_time'] = time.monotonic() - t0
            if h.get('type') == 'ssh':
                h['ssh'] = self._ssh_server_status(h, h['status'], timeout)

        if not hosts:
            return
        self._adb_batch = {}          # one "adb devices" per parent for this status, shared by the moving devices
        self._usb_batch = {}          # one USB listing per parent, shared by the boards plugged into it
        self._jump_memo = {'lock': threading.Lock(), 'slots': {}}
        try:
            with ThreadPoolExecutor(max_workers=min(16, len(hosts))) as ex:
                list(ex.map(one, hosts))
        finally:
            self._adb_batch = None
            self._usb_batch = None
            self._jump_memo = None

    @staticmethod
    def _ssh_server_status(h, status, timeout=DEFAULT_STATUS_TIMEOUT):
        """The ssh server of an ssh host as another machine of the fleet reaches it (the SSH column of the /host page):
        for another machine its own check (the banner); for this machine ("here": no ssh is needed to reach it, and
        its check said nothing about its ssh server) its declared address and port asked for their banner too -
        the server start-after-restart or run-openssh started there, or none."""
        if status != 'here':
            return status
        acc = h['desc'].get('access') or {}
        if not acc.get('address'):
            return 'not declared'
        return ssh_banner_status(acc['address'], int(acc.get('port') or DEFAULT_SSH_PORT), timeout)

    def _status(self, ctx, h, timeout=DEFAULT_STATUS_TIMEOUT, cmd_timeout=DEFAULT_STATUS_CMD_TIMEOUT):
        if self._retired(h):
            return 'retired'
        t = h['type']
        acc = h['desc'].get('access') or {}

        if t == 'ssh':
            if self._here(h):
                return 'here'
            rj = self._jump_of(h)
            if rj['return'] > 0:
                return f'error: {rj["error"]}'
            if rj['jump']:
                # reached through another host (access: jump, or a relay that applies here): its address means
                # something there only - the jump's own status first, then this host's own ssh command through it (a
                # login, as after "blocked here")
                r = self._get_host(ctx, self._ref_alias(rj['jump']) or str(rj['jump']))
                if r['return'] > 0:
                    return f'error: jump {rj["jump"]} - {r["error"]}'
                rjj = self._jump_of(r['host'])
                if rjj['return'] > 0:
                    return f'error: {rjj["error"]}'
                if rjj['jump']:
                    # a jump host with a jump of its own asks its own the same way (a chain): a loop would never
                    # end, so the chain is checked first
                    c = self._jump_chain(h)
                    if c['return'] > 0:
                        return f'error: {c["error"]}'
                js = self._jump_status(ctx, r['host'], timeout, cmd_timeout)
                if not acc.get('jump'):
                    # a relay forwards to this host's port, which a login need not open (a bastion that lets no
                    # shell in): its banner, read through the relay
                    if js != 'up':
                        return f'relay {r["host"]["alias"]} {js}'
                    return self._banner_through(r['host'], acc.get('address') or h['alias'],
                                                int(acc.get('port') or DEFAULT_SSH_PORT), max(timeout, cmd_timeout))
                if js != 'up':
                    return f'jump {r["host"]["alias"]} {js}'
                return self._status_through_ssh(ctx, h, cmd_timeout)
            addr = acc.get('address') or h['alias']
            port = int(acc.get('port') or DEFAULT_SSH_PORT)
            status = ssh_banner_status(addr, port, timeout)
            if status == 'blocked here':
                # This machine refused Python's own socket: a VPN with per-program split tunnelling may let ssh out
                # and not Python, and every host behind it looked "down" (2026-10-29). The host's own ssh command
                # answers instead.
                status = self._status_through_ssh(ctx, h, cmd_timeout)
            return status

        usb = None
        if t == 'usb':
            usb, why = usb_access_of(h['desc'])
            if usb is None:
                return 'error: ' + why

        parent = None
        if len(h.get('via_list') or []) > 1 and t in ('adb', 'usb'):
            # a device that moves: the parent that sees it now; what each parent answered is kept for
            # the result and for -v (h['parents']), the table says only up / down
            self._resolve_via(ctx, h, timeout, cmd_timeout)
            h['parents'] = list(h.get('via_tried') or ['no parent declared'])
            if not h.get('via_seen'):
                return 'down'
        if h.get('via'):
            r = self._get_host(ctx, h['via'])
            if r['return'] > 0:
                return f'error: via {h["via"]} - {r["error"]}'
            parent = r['host']
            if self._here(parent):
                parent = None
            else:
                ps = self._status(ctx, parent, timeout, cmd_timeout)
                if ps != 'up':
                    return f'via {h["via"]} {ps}'

        if t == 'wsl':
            if parent is not None:
                return 'unknown (wsl via a remote host)'
            distro = str(acc.get('distro') or '')
            states = self._wsl_states()
            st = states.get(distro.lower())
            if st is None:
                return 'missing'
            # WSL stops a distro a few seconds after its last command and starts it again for the next
            # one (wsl.exe -d): a stopped distro is reachable - "stopped", not "down" (which the commands
            # that need a host skip; a "down" distro would never be probed or upgraded, seen 2026-10-08)
            return 'up' if st == 'running' else 'stopped'

        if t == 'docker':
            name = acc.get('container') or h['alias']
            engine = self._engine(h)
            cmd = f'{engine} inspect -f "{{{{.State.Status}}}}" {name}'
            if parent is not None:
                r = self._cmd_run(ctx, parent, cmd)
                if r['return'] > 0: return 'error: ' + r['error']
                cmd = r['cmd']
            rr = self._run_quick(cmd, cmd_timeout)
            if rr.get('timeout'):
                return f'timeout ({int(cmd_timeout)}s, {engine} inspect' + (f' on {h["via"]}' if parent is not None else '') + ')'
            if rr.get('returncode', 1) != 0:
                # only the engine's own "no such container" is "missing" (cx host up then creates it); an engine that does
                # not answer (Docker Desktop off, the daemon down) says so in words that change between versions - "failed
                # to connect to the docker API at npipe:..." of a newer CLI read as "missing" (2026-11-03) - and any other
                # failure is an error with its first line, never "missing"
                err = (rr.get('stderr', '') or '').strip()
                low = err.lower()
                if any(x in low for x in ('no such container', 'no such object', 'no container with name or id')):
                    return 'missing'
                if any(x in low for x in ('error during connect', 'failed to connect to the docker api', 'cannot connect to the docker daemon',
                                          'daemon is running', 'cannot connect to podman', 'connection refused')):
                    return f'{engine} engine down' + (f' on {h["via"]}' if parent is not None else '')
                return 'error: ' + (err.splitlines() or [f'{engine} inspect exit code {rr.get("returncode")}'])[0][:160]
            st = rr.get('stdout', '').strip()
            # a container that exists and is not running is "stopped" (cx host up starts it), not "down": read as Docker
            # Desktop being off, it hid four stopped test containers from a fleet round (2026-11-02); the commands that
            # need a running host skip it all the same (only a stopped WSL distro counts as reachable)
            if st == 'running':
                return 'up'
            return 'stopped' if st in ('exited', 'created') else f'down ({st or "?"})'

        if t == 'adb':
            serial = str(acc.get('serial') or '')
            devices = h.pop('adb_devices', None)            # what _resolve_via already saw on the parent
            if devices is None:
                devices, reason = self._adb_devices(ctx, parent, cmd_timeout)
                if devices is None:
                    return reason if reason.startswith('timeout') else 'error: ' + reason
            if serial and serial in devices:
                return 'up' if devices[serial] == 'device' else f'down ({devices[serial]})'
            connected = list(devices.keys())
            if not serial:
                # Without a serial any connected device would do - say so instead of claiming "up"
                return f'no serial declared (connected: {", ".join(connected)})' if connected else 'down'
            return 'down'

        if t == 'ios':
            # the Mac that holds the device lists it: connected (USB, or a tunnel), else known but away
            udid = str(acc.get('udid') or '')
            if not udid:
                return 'no udid declared'
            cmd = DEVICECTL_LIST
            if parent is not None:
                r = self._cmd_run(ctx, parent, cmd)
                if r['return'] > 0: return 'error: ' + r['error']
                cmd = r['cmd']
            rr = self._run_quick(cmd, cmd_timeout)
            if rr.get('timeout'):
                return f'timeout ({int(cmd_timeout)}s, devicectl' + (f' on {h["via"]}' if parent is not None else '') + ')'
            if rr.get('returncode', 1) != 0:
                return 'error: devicectl not available' + (f' on {h["via"]}' if parent is not None else '') + ' (Xcode)'
            state = devicectl_state_of(rr.get('stdout', ''), udid)
            if state is None:
                return 'down (not paired with ' + (h['via'] if parent is not None else 'this Mac') + ')'
            return 'up' if state.startswith('connected') else f'down ({state})'

        if t == 'usb':
            # the machine it is plugged into lists its USB devices: the declared one is there, or not
            devices = h.pop('usb_devices', None)            # what _resolve_via already saw on the parent
            if devices is None:
                devices, reason = self._usb_devices(ctx, parent, cmd_timeout)
                if devices is None:
                    return reason if reason.startswith('timeout') else 'error: ' + reason
            if usb['serial']:
                return 'up' if usb_found(devices, usb) else 'down'
            if usb.get('no_serial'):
                # a device without a serial number is up when one device with its ids is plugged in; two cannot be
                # told apart, so neither is said up
                found = usb_found(devices, usb)
                if len(found) > 1:
                    return f'several connected, no serial tells them apart ({", ".join(usb_text(d) for d in found)})'
                return 'up' if found else 'down'
            # without a serial number any device of that vendor (and product) would do - say so instead of "up"
            connected = usb_matches(devices, usb['vendor'], '', usb['product'])
            return f'no serial declared (connected: {", ".join(usb_text(d) for d in connected)})' if connected else 'down'

        return f'unknown type "{t}"'

    def _jump_status(self, ctx, j, timeout, cmd_timeout):
        """
        The status of a jump host, asked once for a whole status (_status_all keeps it, the other threads wait for it):
        a dozen hosts behind one jump host made a dozen probes of it at once - connections that never log in, which a
        server such as a testbed's access machine may count against this machine's address (2026-12-06).
        """
        memo = getattr(self, '_jump_memo', None)
        if memo is None:
            return self._status(ctx, j, timeout, cmd_timeout)
        with memo['lock']:
            slot = memo['slots'].setdefault(j['alias'], {'lock': threading.Lock()})
        with slot['lock']:
            if 'status' not in slot:
                slot['status'] = self._status(ctx, j, timeout, cmd_timeout)
            return slot['status']

    def _banner_through(self, relay, addr, port, timeout):
        """
        ssh_banner_status of addr:port as the relay host sees it: the relay's own ssh forwards a connection to it (ssh
        -W), and the first line that comes back must be an ssh server's identification. up | down (through <relay>)
        | no banner (through <relay>) | timeout (...); "error: ..." when the relay's ssh cannot be built.
        """
        r = self._ssh_parts(relay, batch=True)
        if r['return'] > 0:
            return f'error: relay {relay["alias"]} - {r["error"]}'
        cmd = f'{self._ssh_exe()} {r["options"]} -W {addr}:{port} {r["target"]}'
        try:
            p = subprocess.Popen(cmd if os.name == 'nt' else shlex.split(cmd), stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as e:
            return f'error: relay {relay["alias"]} - {e}'
        got = []
        t = threading.Thread(target=lambda: got.append(p.stdout.read(4)), daemon=True)
        t.start()
        t.join(timeout)
        try:
            p.kill()
        except OSError:
            pass
        if t.is_alive():
            return f'timeout ({int(timeout)}s, through {relay["alias"]})'
        data = got[0] if got else b''
        if data.startswith(b'SSH-'):
            return 'up'
        return f'{"down" if not data else "no banner"} (through {relay["alias"]})'

    def _status_through_ssh(self, ctx, h, cmd_timeout):
        """
        The status of an ssh host whose port this machine's Python may not open (ssh_banner_status said "blocked
        here"): the host's own ssh command (its key, BatchMode) runs "exit" there. up | down (through ssh) |
        timeout (...); "blocked here" when no ssh command can be built. Costs a login, so only after a refusal.
        """
        r = self._cmd_run(ctx, h, 'exit', raw=True)
        if r.get('return', 1) > 0:
            return 'blocked here'
        rr = self._run_quick(r['cmd'], cmd_timeout)
        if rr.get('timeout'):
            return f'timeout ({int(cmd_timeout)}s, through ssh)'
        if rr.get('returncode') == 0:
            return 'up'
        # why: ssh's own last line ("Connection closed by <the jump host> port 22", "Permission denied (publickey)"),
        # kept beside the status - h['why'], the row's "why", a line under the table (2026-12-06)
        said = [x.strip() for x in str(rr.get('stderr') or '').splitlines() if x.strip()]
        if said:
            h['why'] = said[-1][:300]
        return 'down (through ssh)'

    def _usable(self, h):
        """
        A host a command can run on: up, this machine ("here"), or a WSL distro that is merely stopped
        (wsl.exe starts it for the next command). Everything else - down, missing, timeout, error - is skipped.
        """
        return h.get('status') in ('up', 'here') or (h.get('type') == 'wsl' and h.get('status') == 'stopped')

    def _here(self, h):
        """
        This host is the machine the command runs on: the system_id its last probe recorded is the local one;
        without one on either side (never probed, a container without a machine-id), its declared hostname is
        the local one. A recorded system_id that differs decides "not here" even when the hostnames are equal
        (two machines left with the same default hostname).
        """
        if h['type'] != 'ssh':
            return False
        recorded = str((h.get('state') or {}).get('system_id') or '').strip().lower()
        mine = local_system_id()
        if recorded and mine:
            return recorded == mine

        acc = h['desc'].get('access') or {}
        name = acc.get('hostname')
        if not name:
            return False
        me = platform.node().split('.')[0].lower()
        return str(name).split('.')[0].lower() == me

    ############################################################
    def whoami_(
        self,
        ctx,
    ):
        """
        The host artifact of the machine this command runs on: the ssh host whose probed system_id is the local
        one (an id that stays across reboots and renames), else the one whose declared hostname is the local one.
        Prints its alias; returns {'host': alias, 'uid', 'machine', 'by': 'system_id' | 'hostname'}, or
        {'host': ''} when none is (an instance names itself after the hostname then).

            cx host whoami
        """
        con = (ctx.get('control') or {}).get('con', False)
        mine = local_system_id()

        r = self._select(ctx)
        if r['return'] > 0: return r

        by_id = []
        by_name = []
        for h in r['hosts']:
            if h['type'] != 'ssh':
                continue
            recorded = str((h.get('state') or {}).get('system_id') or '').strip().lower()
            if mine and recorded == mine:
                by_id.append(h)
            elif self._here(h):
                by_name.append(h)

        found, by = (by_id, 'system_id') if by_id else (by_name, 'hostname')
        if not found:
            if con:
                print(f'no host artifact is this machine ({platform.node()}): declare one with access: hostname, '
                      f'then "cx host probe <alias>" records its system_id')
            return {'return': 0, 'host': '', 'system_id': mine}

        if len(found) > 1 and con:
            print(f'cMeta warning: {len(found)} hosts match this machine by {by}: '
                  f'{", ".join(x["alias"] for x in found)} - the first is taken')
        h = found[0]
        if con:
            print(h['alias'])
        return {'return': 0, 'host': h['alias'], 'uid': h.get('uid'), 'machine': h['desc'].get('machine'),
                'by': by, 'system_id': mine}

    def _wsl_states(self):
        """{distro lower: 'running' | 'stopped'} - wsl.exe prints UTF-16."""
        try:
            out = subprocess.run(['wsl.exe', '-l', '-v'], capture_output=True, timeout=20).stdout
        except Exception:
            return {}
        text = out.decode('utf-16-le', errors='ignore').replace('\x00', '')
        states = {}
        for line in text.splitlines():
            parts = line.replace('*', ' ').split()
            if len(parts) >= 2 and parts[0].upper() != 'NAME':
                states[parts[0].lower()] = parts[1].lower()
        return states

    ############################################################
    # Drivers: the local command line that reaches a host
    ############################################################

    def _ssh_exe(self):
        if os.name == 'nt':
            p = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'OpenSSH', 'ssh.exe')
            if os.path.isfile(p):
                return p
        return 'ssh'

    def _key_path(self, key):
        """
        The ssh key file: given as <category>::<artifact>/<file> (a cMeta reference, resolved on this
        machine) or as a path (absolute, ~ and environment variables expanded). A reference whose artifact
        is not on this machine - another orchestrator without that private repository - is the copy a secret
        artifact holds of that file ("cx secret which": its files.from and files.names name it); without one,
        as before 2026-10-22, a file of the same name in ~/.ssh, with a warning (names in ~/.ssh can collide).
        """
        if not key:
            return {'return': 0, 'path': None}
        key = str(key)
        if key in self._key_cache:
            return {'return': 0, 'path': self._key_cache[key]}
        if '::' in key:
            i = key.find('::')
            j = key.find('/', i)
            if j < 0:
                return self.cm.error(f'key "{key}" must be <category>::<artifact>/<file in the artifact>')
            cref, rel = key[:j], key[j + 1:]
            r = self.cm.access({'category': self.cmeta['uses_categories']['utils'], 'command': 'find_by_cid',
                                'arg1': cref, 'con': False})
            arts = r.get('artifacts', []) if r['return'] == 0 else []
            if len(arts) > 1:
                return self.cm.error(f'key artifact "{cref}" resolves to {len(arts)} artifacts')
            if len(arts) == 1:
                path = os.path.join(arts[0]['path'], *rel.split('/'))
            else:
                rs = self.cm.access({'category': self.cmeta['uses_categories'].get('secret', 'secret,9d63451ea1f14010'), 'command': 'which',
                                     'arg1': key, 'con': False})
                if rs.get('return', 1) == 0 and rs.get('path'):
                    path = rs['path']
                else:
                    path = os.path.join(os.path.expanduser('~'), '.ssh', os.path.basename(rel))
                    if not os.path.isfile(path):
                        return self.cm.error(f'key artifact "{cref}" is not on this machine, no secret holds a copy of the key '
                                             f'("cx secret which {key}") and ~/.ssh/{os.path.basename(rel)} does not exist either')
                    print(f'cMeta warning: the key "{key}" is taken from {path} (its artifact is not on this machine and no '
                          f'secret holds a copy: "cx secret which")')
        else:
            path = os.path.expanduser(os.path.expandvars(key))
        if not os.path.isfile(path):
            return self.cm.error(f'key file not found: {path} (from "{key}")')
        self._key_cache[key] = path
        return {'return': 0, 'path': path}

    def _ssh_parts(self, h, batch=True, tty=False, x11=False, forwards=None):
        """target 'user@address', the option string, and the full 'ssh <options> target' prefix."""
        acc = h['desc'].get('access') or {}
        if self._shared(h):
            # one approved connection for every command (access: share): never a login of its own
            return self._share_parts(h, batch=batch, tty=tty, x11=x11, forwards=forwards)
        addr = acc.get('address') or h['alias']
        user = acc.get('user')
        target = f'{user}@{addr}' if user else str(addr)

        q = self.cm.utils.files.quote_path
        opts = []
        r = self._key_path(acc.get('key'))
        if r['return'] > 0: return r
        if r['path']:
            opts += ['-i', q(r['path']), '-o', 'IdentitiesOnly=yes']
        if batch:
            opts += ['-o', 'BatchMode=yes']
        if tty:
            # a terminal forced for a command (cx host run --interactive): without the log level, ssh's own
            # "Connection to <host> closed." would end every such run (errors and key warnings still show)
            opts += ['-t', '-o', 'LogLevel=ERROR']
        if x11:
            # trusted forwarding: untrusted (-X) needs xauth on the client, which Windows OpenSSH has not ("xauth key
            # data not generated", the remote DISPLAY stays empty); -Y works with the X server on the laptop (2026-10-26)
            opts.append('-Y')
        for fw in forwards or []:
            # "1455" forwards localhost:1455 here to localhost:1455 there; "8080:80" maps the two ports
            fw = str(fw).strip()
            if not fw: continue
            local_port, _, remote_port = fw.partition(':')
            opts += ['-L', f'{local_port}:localhost:{remote_port or local_port}']
        connect = acc.get("connect_timeout", DEFAULT_CONNECT_TIMEOUT)
        opts += ['-o', f'ConnectTimeout={connect}']
        if acc.get('port'):
            opts += ['-p', str(acc['port'])]
        if acc.get('options'):
            opts.append(str(acc['options']).strip())

        # A host reached through another one ("access: jump: <host>" - a bastion that lets no shell in, such as the
        # access machine of Grid'5000, 2026-12-06): the jump host's own ssh command, made from its record (its key
        # resolved on this machine), is the ProxyCommand. ssh's -J would not do: -i reaches the destination alone.
        # A relay that applies here (access: relay) is such a jump host too
        r = self._jump_of(h)
        if r['return'] > 0: return r
        if r['jump']:
            r = self._jump_command(r['jump'], batch)
            if r['return'] > 0: return r
            opts += ['-o', r['option']]
            if r.get('wait'):
                # the jump's gate may hold the connection back for up to its max_wait before the jump's ssh starts, and
                # ssh counts that time in its timeout of the banner ("Connection timed out during banner exchange"
                # after a wait of 15 s, 2026-12-06): this ssh waits for the gate too
                i = opts.index(f'ConnectTimeout={connect}')
                opts[i] = f'ConnectTimeout={int(float(connect) + r["wait"])}'

        options = ' '.join(opts)
        return {'return': 0, 'target': target, 'options': options,
                'cmd': f'{q(self._ssh_exe())} {options} {q(target)}'.strip()}

    ############################################################
    # access: share - one approved connection for every command (2026-12-26). A gateway that asks for an approval at
    # every login (Warpgate: a link to open in a browser, then Enter) would ask for it at every command cMeta runs. The
    # person opens the connection once - "cx host connect <host>" in a window of its own, approved there - and every
    # ssh of cMeta to that host then goes through it; none logs in by itself (it fails at once while the connection
    # is not open). How the connection is shared, by one setting:
    #   ssh    the system's ssh (ControlMaster): Linux, macOS, this machine being a WSL distro
    #   wsl    Windows: the ssh of a WSL distro ("share: wsl:<distro>", else WSL's own default distro). Windows' own
    #          ssh cannot share a connection, and Git's opens one but cannot pass a command through it on Windows
    #          ("mux_client_request_session: read from master failed", 2026-12-26: no descriptor passing there)
    #   plink  Windows without WSL: PuTTY's plink -share (a named pipe of Windows)
    #   auto   (or yes) ssh on Linux / macOS; on Windows wsl when a distro is installed, else plink when it is found
    SHARE_WAYS = ('auto', 'ssh', 'wsl', 'plink')

    @staticmethod
    def _shared(h):
        """Whether a host's record asks for one shared connection (access: share, not no / false)."""
        s = (h.get('desc', {}).get('access') or {}).get('share')
        return s not in (None, False, '', 'no', 'false', 'none')

    def _wsl_distros(self):
        """The WSL distros of this machine (wsl.exe -l -q, its UTF-16 text), once a process; [] without WSL."""
        if getattr(self, '_wsl_distros_memo', None) is None:
            names = []
            exe = shutil.which('wsl.exe') if os.name == 'nt' else None
            if exe:
                try:
                    p = subprocess.run([exe, '-l', '-q'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                       stdin=subprocess.DEVNULL, timeout=30)
                    raw = p.stdout
                    text = raw.decode('utf-16-le', 'replace') if b'\x00' in raw else raw.decode('utf-8', 'replace')
                    names = [n.strip().strip('\x00') for n in text.splitlines() if n.strip().strip('\x00')] if p.returncode == 0 else []
                except (OSError, subprocess.TimeoutExpired):
                    names = []
            self._wsl_distros_memo = names
        return self._wsl_distros_memo

    @staticmethod
    def _plink_exe():
        """PuTTY's plink: on the PATH, else where PuTTY's own installer puts it; None when it is not here."""
        p = shutil.which('plink')
        if p:
            return p
        for root in (os.environ.get('ProgramFiles'), os.environ.get('ProgramFiles(x86)')):
            if root and os.path.isfile(os.path.join(root, 'PuTTY', 'plink.exe')):
                return os.path.join(root, 'PuTTY', 'plink.exe')
        return None

    def _share_way(self, h):
        """How a shared host's connection is shared on this machine -> {return, way, distro, exe (a list)}."""
        acc = h['desc'].get('access') or {}
        s = acc.get('share')
        s = 'auto' if s is True else str(s).strip()
        way, _, distro = s.partition(':')
        way = way.strip().lower()
        distro = distro.strip()
        if way in ('yes', 'true'):
            way = 'auto'
        if way not in self.SHARE_WAYS:
            return self.cm.error(f'host "{h["alias"]}": access: share: {s} - one of {", ".join(self.SHARE_WAYS)}, '
                                 f'wsl:<distro> or no')
        if acc.get('jump') or acc.get('relay'):
            return self.cm.error(f'host "{h["alias"]}": access: share and access: {"jump" if acc.get("jump") else "relay"} '
                                 f'together are not supported')
        if way == 'auto':
            if os.name != 'nt':
                way = 'ssh'
            elif self._wsl_distros():
                way = 'wsl'
            elif self._plink_exe():
                way = 'plink'
            else:
                return self.cm.error(f'host "{h["alias"]}": its connection is shared (access: share), and this Windows '
                                     f'machine has neither a WSL distro nor PuTTY\'s plink to share one with - Windows\' '
                                     f'own ssh cannot; install one of them (wsl --install, or PuTTY)')
        if way == 'ssh':
            if os.name == 'nt':
                return self.cm.error(f'host "{h["alias"]}": access: share: ssh - Windows\' own ssh cannot share a '
                                     f'connection; share: wsl (or wsl:<distro>) or plink, or auto')
            return {'return': 0, 'way': 'ssh', 'distro': '', 'exe': ['ssh']}
        if way == 'wsl':
            if os.name != 'nt':
                return self.cm.error(f'host "{h["alias"]}": access: share: wsl is for Windows; share: ssh or auto here')
            have = self._wsl_distros()
            if not have:
                return self.cm.error(f'host "{h["alias"]}": access: share: wsl, but this machine has no WSL distro')
            if distro and distro not in have:
                return self.cm.error(f'host "{h["alias"]}": access: share: wsl:{distro} - no such WSL distro here '
                                     f'({", ".join(have)})')
            exe = ['wsl.exe'] + (['-d', distro] if distro else []) + ['--exec', 'ssh']
            return {'return': 0, 'way': 'wsl', 'distro': distro, 'exe': exe}
        p = self._plink_exe()
        if not p:
            return self.cm.error(f'host "{h["alias"]}": access: share: plink, but PuTTY\'s plink is not found here '
                                 f'(neither on the PATH nor in PuTTY\'s own folder)')
        return {'return': 0, 'way': 'plink', 'distro': '', 'exe': [p]}

    @staticmethod
    def _share_control(h, way):
        """The control socket of a shared connection: in ~/.ssh (ssh), in the distro's /tmp (wsl) - named by the
        host's UID, so that a rename of its alias keeps it; plink finds its own by user, address and port."""
        name = 'cmeta-share-' + str(h.get('uid') or h['alias'])[:16]
        if way == 'ssh':
            return os.path.join(os.path.expanduser('~'), '.ssh', name)
        return '/tmp/' + name

    def _share_target(self, h, way):
        """The login of a shared host: [user@]address for ssh / wsl; for plink the address and its -l / -P words."""
        acc = h['desc'].get('access') or {}
        addr = str(acc.get('address') or h['alias'])
        user = acc.get('user')
        if way == 'plink':
            words = (['-P', str(acc['port'])] if acc.get('port') else []) + (['-l', str(user)] if user else [])
            return words, addr
        return (['-p', str(acc['port'])] if acc.get('port') else []), (f'{user}@{addr}' if user else addr)

    def _share_open(self, h, w):
        """Whether the shared connection of a host is open now (ssh -O check; plink -shareexists)."""
        words, target = self._share_target(h, w['way'])
        if w['way'] == 'plink':
            cmd = w['exe'] + ['-shareexists', '-ssh'] + words + [target]
        else:
            cmd = w['exe'] + ['-S', self._share_control(h, w['way']), '-O', 'check'] + words + [target]
        try:
            p = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return p.returncode == 0

    def _share_parts(self, h, batch=True, tty=False, x11=False, forwards=None):
        """The parts of _ssh_parts for a shared host: its ssh (or plink) through the shared connection, and an error
        at once when that connection is not open - checked once a process."""
        w = self._share_way(h)
        if w['return'] > 0: return w
        q = self.cm.utils.files.quote_path
        words, target = self._share_target(h, w['way'])
        opts = []
        if w['way'] == 'plink':
            opts += ['-share', '-ssh']
            if batch:
                opts.append('-batch')
            if tty:
                opts.append('-t')
            if x11:
                opts.append('-X')
        else:
            # ControlMaster=no: never become a master; ProxyCommand=false: without the master, no login is tried (the
            # gateway would ask for an approval nobody sees) - ssh ends at once instead
            opts += ['-S', self._share_control(h, w['way']), '-o', 'ControlMaster=no', '-o', 'ProxyCommand=false']
            if batch:
                opts += ['-o', 'BatchMode=yes']
            if tty:
                opts += ['-t', '-o', 'LogLevel=ERROR']
            if x11:
                opts.append('-Y')
        for fw in forwards or []:
            fw = str(fw).strip()
            if not fw: continue
            local_port, _, remote_port = fw.partition(':')
            opts += ['-L', f'{local_port}:localhost:{remote_port or local_port}']
        opts += words

        memo = getattr(self, '_share_memo', None)
        if memo is None:
            memo = self._share_memo = {}
        if not memo.get(h['alias']):
            if not self._share_open(h, w):
                how = f'"cx host connect {h["alias"]}"'
                return self.cm.error(f'host "{h["alias"]}": its shared connection is not open ({w["way"]}) - run {how} '
                                     f'in a window of its own, approve the login there and keep that window open')
            memo[h['alias']] = True

        exe = ' '.join(q(x) for x in w['exe'])
        options = ' '.join(q(x) if ' ' in x else x for x in opts)
        return {'return': 0, 'target': target, 'options': options, 'share': w['way'],
                'cmd': f'{exe} {options} {q(target)}'.strip()}

    def _share_connect(self, h, stop=False, check=False, con=True):
        """cx host connect <host> for a shared ssh host: open its connection here, in the foreground (the person
        approves the login in this window, which then holds the connection: closing it or Ctrl+C ends it for every
        command); --check: is it open; --stop: close it (ssh / wsl; plink's ends with its window)."""
        w = self._share_way(h)
        if w['return'] > 0: return w
        way, alias = w['way'], h['alias']
        is_open = self._share_open(h, w)
        if check:
            if con:
                print(f'{alias}: the shared connection ({way}) is ' + ('OPEN' if is_open else 'not open'))
            return {'return': 0, 'open': is_open, 'way': way}
        words, target = self._share_target(h, way)
        if stop:
            if not is_open:
                if con: print(f'{alias}: the shared connection ({way}) is not open')
                return {'return': 0, 'open': False, 'way': way}
            if way == 'plink':
                return self.cm.error(f'{alias}: plink\'s shared connection has no command to end it - close the window '
                                     f'of "cx host connect {alias}" (or press Ctrl+C there)')
            p = subprocess.run(w['exe'] + ['-S', self._share_control(h, way), '-O', 'exit'] + words + [target],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            if con: print(f'{alias}: the shared connection ({way}) is closed')
            return {'return': 0, 'open': False, 'way': way, 'exit': p.returncode}
        if is_open:
            if con: print(f'{alias}: the shared connection ({way}) is already open')
            return {'return': 0, 'open': True, 'way': way}

        acc = h['desc'].get('access') or {}
        if way == 'plink':
            # -N: no shell, the connection alone; plink keeps PuTTY's own record of host keys (it asks once)
            cmd = w['exe'] + ['-share', '-ssh', '-N'] + words + [target]
        else:
            ctl = self._share_control(h, way)
            cmd = w['exe'] + ['-M', '-S', ctl, '-N', '-o', 'ControlPersist=no', '-o', 'ServerAliveInterval=30',
                              '-o', 'ServerAliveCountMax=6']
            key = None
            if acc.get('key'):
                r = self._key_path(acc['key'])
                if r['return'] > 0: return r
                key = r['path']
            known = os.path.join(os.path.expanduser('~'), '.ssh', 'known_hosts')
            if way == 'wsl':
                # the distro's ssh reads this machine's files through its own paths (wslpath); the host keys this
                # machine already trusts are the ones it is held to
                def wsl_path(p):
                    r = subprocess.run(w['exe'][:-2] + ['--exec', 'wslpath', '-a', '-u', p], stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
                    return r.stdout.decode('utf-8', 'replace').strip() if r.returncode == 0 else ''
                if key:
                    key = wsl_path(key)
                    if not key:
                        return self.cm.error(f'{alias}: the key {acc["key"]} has no path inside WSL')
                if os.path.isfile(known):
                    kh = wsl_path(known)
                    if kh:
                        cmd += ['-o', f'UserKnownHostsFile={kh}']
            else:
                os.makedirs(os.path.dirname(ctl), mode=0o700, exist_ok=True)
            if key:
                cmd += ['-i', key, '-o', 'IdentitiesOnly=yes']
            if acc.get('options'):
                cmd += shlex.split(str(acc['options']))
            cmd += words + [target]
        if con:
            print(f'{alias}: opening ONE shared connection ({way}) for every command of cMeta to this host.')
            print('  Approve the login if the gateway asks (a link to open in your browser, then Enter here).')
            print('  Then nothing more appears: the connection is open. Keep this window open;')
            print('  closing it, or Ctrl+C here, ends it for every command.')
            print('')
        try:
            rc = subprocess.call(cmd)
        except KeyboardInterrupt:
            rc = 130
        if con:
            print(f'{alias}: the shared connection ({way}) has ended (exit {rc})')
        return {'return': 0, 'open': False, 'way': way, 'exit': rc}

    def _jump_host(self, jump):
        """The record of a jump host (access: jump: an alias or a cRef): found exactly once, of type ssh."""
        name = self._ref_alias(jump) or str(jump)
        r = self.cm.access({'category': 'host,' + self.cmeta['artifact'], 'command': 'find', 'arg1': name,
                            'base': True, 'con': False})
        arts = r.get('artifacts', []) if r['return'] == 0 else []
        if len(arts) != 1:
            return self.cm.error(f'jump host "{name}": ' + ('not found' if not arts else f'{len(arts)} hosts match'))
        j = self._host_cache.get(name) or self._load_host(arts[0])
        if j['type'] != 'ssh':
            return self.cm.error(f'jump host "{name}" is of type {j["type"]}, not ssh')
        return {'return': 0, 'host': j}

    def _jump_of(self, h):
        """
        The jump host through which host h is reached from this machine: its access: jump, else its relay when the
        relay applies here (_relay_jump), else None - {'return': 0, 'jump': <alias or cRef> | None}.
        """
        acc = h['desc'].get('access') or {}
        if acc.get('jump'):
            if acc.get('relay'):
                return self.cm.error(f'host "{h["alias"]}": access: jump and access: relay together - a relay goes on '
                                     f'the first host of a chain (the one this machine reaches by itself)')
            return {'return': 0, 'jump': acc['jump']}
        return self._relay_jump(h)

    def _relay_jump(self, h):
        """
        access: relay of host h (2026-12-28): another ssh host in front of it - a host whose owner lets connections in
        from some public addresses only (a bastion's allowlist), reached from elsewhere through a machine that has
        one of them. The relay only forwards (ssh -W): the keys stay on this machine. As a jump host that applies

          relay: <host>                       always
          relay: {host: <host>, unless_from: [<public address>, ...]}
                                              when this machine's public address is none of them (read once per
                                              process from address_url, by default PUBLIC_ADDRESS_URL; an address
                                              that cannot be read is an error, never a guess)
          relay: {host: <host>, use: yes|no}  always / never (whatever the address)
        """
        rel = (h['desc'].get('access') or {}).get('relay')
        if not rel:
            return {'return': 0, 'jump': None}
        if isinstance(rel, str):
            rel = {'host': rel}
        if not isinstance(rel, dict) or not rel.get('host'):
            return self.cm.error(f'host "{h["alias"]}": access: relay is a host, or {{host: <host>, unless_from: '
                                 f'[<address>, ...], use: auto|yes|no}}')
        use = str(rel.get('use', 'auto')).strip().lower()
        if use in ('no', 'false', 'off'):
            return {'return': 0, 'jump': None}
        unless = rel.get('unless_from') or []
        if isinstance(unless, str):
            unless = [unless]
        if use in ('yes', 'true', 'on') or not unless:
            return {'return': 0, 'jump': rel['host']}
        if use != 'auto':
            return self.cm.error(f'host "{h["alias"]}": access: relay: use: {use} - one of auto, yes, no')
        r = self._public_address(rel.get('address_url') or PUBLIC_ADDRESS_URL)
        if r['return'] > 0:
            return self.cm.error(f'host "{h["alias"]}": its relay applies unless this machine goes out from '
                                 f'{", ".join(map(str, unless))}, and {r["error"]} - say it in the record: access: '
                                 f'relay: use: yes (through {rel["host"]}) or use: no (directly)')
        return {'return': 0, 'jump': None if r['address'] in [str(a).strip() for a in unless] else rel['host']}

    _public_addresses = {}

    def _public_address(self, url):
        """This machine's public address as the service at url sees it (its whole answer is the address), once per
        process and url."""
        if url not in Category._public_addresses:
            try:
                with urllib.request.urlopen(url, timeout=PUBLIC_ADDRESS_TIMEOUT) as f:
                    text = f.read(100).decode('ascii', 'replace').strip()
            except Exception as e:
                return self.cm.error(f'this machine\'s public address could not be read from {url} ({e})')
            if not re.match(r'^[0-9A-Fa-f.:]+$', text):
                return self.cm.error(f'{url} did not answer with an address: {text[:40]!r}')
            Category._public_addresses[url] = text
        return {'return': 0, 'address': Category._public_addresses[url]}

    def _jump_chain(self, h):
        """
        The jump hosts between this machine and host h, the first one reached from here first: [j] for one jump host,
        [j1, j2, ...] when a jump host has a jump of its own (a chain, 2026-12-27: a bastion, then a machine of an
        office network behind it, then the host). A loop and more than MAX_JUMP_CHAIN jump hosts are refused. A jump
        host's relay (access: relay) counts as its jump when it applies.
        """
        hops, seen = [], [h['alias']]
        r = self._jump_of(h)
        if r['return'] > 0: return r
        jump = r['jump']
        while jump:
            r = self._jump_host(jump)
            if r['return'] > 0: return r
            j = r['host']
            if j['alias'] in seen:
                return self.cm.error(f'jump host "{j["alias"]}": a loop of jump hosts ({" -> ".join(seen + [j["alias"]])})')
            seen.append(j['alias'])
            hops.insert(0, j)
            if len(hops) > MAX_JUMP_CHAIN:
                return self.cm.error(f'host "{h["alias"]}": more than {MAX_JUMP_CHAIN} jump hosts in a chain '
                                     f'({" -> ".join(seen)})')
            r = self._jump_of(j)
            if r['return'] > 0: return r
            jump = r['jump']
        return {'return': 0, 'hops': hops}

    def _jump_command(self, jump, batch):
        """
        The option '"ProxyCommand=<the jump host's ssh> -W %h:%p <user@address>"' (after -o) for a host declared
        with "access: jump: <host>" - an alias or a cRef of a host of type ssh. A jump host with a jump of its own
        (a chain of them): _chain_command.
        """
        r = self._jump_host(jump)
        if r['return'] > 0: return r
        j = r['host']
        name = self._ref_alias(jump) or str(jump)
        r = self._jump_of(j)
        if r['return'] > 0: return r
        if r['jump']:
            # its ProxyCommand would have to be quoted inside this one, which cmd.exe cannot do: the hops go into an
            # ssh config file instead, each one opening the one before it from that file
            return self._chain_command(j, batch)
        r = self._ssh_parts(j, batch=batch)
        if r['return'] > 0: return r
        if '"' in r['cmd']:
            # the jump's own command must fit in one double-quoted value on every shell (cmd.exe has no other quote)
            return self.cm.error(f'jump host "{name}": its ssh command needs quotes (a path with spaces: the key or '
                                 f'ssh itself), which cannot be nested in ProxyCommand: {r["cmd"]}')
        inner = f'{self._ssh_exe()} {r["options"]} -W %h:%p {r["target"]}'
        gate = (j['desc'].get('access') or {}).get('gate')
        if gate:
            g = self._gate_prefix(j['alias'], gate)
            if g['return'] > 0: return g
            inner = f'{g["prefix"]} -- {inner}'
            return {'return': 0, 'option': f'"ProxyCommand={inner}"', 'wait': g['max_wait']}
        return {'return': 0, 'option': f'"ProxyCommand={inner}"', 'wait': 0}

    def _chain_command(self, last, batch):
        """
        The option '"ProxyCommand=..."' for a host whose jump host has a jump of its own (a chain, 2026-12-27: a
        bastion on the internet, then a machine of an office network behind it, then the host). One ProxyCommand
        inside another would need quotes inside quotes, which cmd.exe cannot nest, so the jump hosts go into an ssh
        config file of this machine (state artifact CHAIN_STATE, a file per last jump host and per kind of session),
        made again from their records at every use:

          Host cmeta-hop-<alias>   its address, user, port and key, BatchMode for a command, a ConnectTimeout that
                                   counts the gates before it, the -o options of its record (_hop_options); each
                                   one after the first: "ProxyCommand <ssh> -F <this file> -W %h:%p cmeta-hop-<the
                                   jump host before it>"

        and the host's own ssh opens the last one the same way. A jump host's gate (access: gate:) runs before the ssh
        that opens it, as for one jump host. The paths in it - ssh, the file, a gate's - take no quotes (no spaces).
        """
        r = self._jump_chain(last)
        if r['return'] > 0: return r
        hops = r['hops'] + [last]
        for j in hops:
            # every jump host of a chain is an ssh of its own from the file: none goes through a shared connection
            if self._shared(j):
                return self.cm.error(f'jump host "{j["alias"]}": access: share and access: jump together are not supported')
        if len(hops) > MAX_JUMP_CHAIN:
            return self.cm.error(f'jump host "{last["alias"]}": more than {MAX_JUMP_CHAIN} jump hosts in a chain')
        r = self._chain_dir()
        if r['return'] > 0: return r
        # forward slashes on Windows: ssh's own config reader and the programs it starts take them, and a line of the
        # file then holds no backslash to be read as an escape
        fwd = (lambda s: str(s).replace('\\', '/')) if os.name == 'nt' else str
        exe = fwd(self._ssh_exe())
        path = fwd(os.path.join(r['path'], f'{last["alias"]}.{"batch" if batch else "interactive"}.ssh_config'))
        for part in (exe, path):
            if any(c in part for c in ' "\''):
                return self.cm.error(f'jump host "{last["alias"]}": a chain of jump hosts needs paths without spaces '
                                     f'or quotes: {part}')

        lines = [f'# The chain of jump hosts {" -> ".join(h["alias"] for h in hops)}: written by cx host (category host',
                 '# of cmeta-aops) from their records at every use - change the records, not this file.']
        before, waits = None, 0.0
        for h in hops:
            alias = h['alias']
            if not re.match(r'^[A-Za-z0-9._-]+$', str(alias)):
                return self.cm.error(f'jump host "{alias}": a chain of jump hosts needs aliases of letters, digits, '
                                     f'".", "_" and "-"')
            acc = h['desc'].get('access') or {}
            name = 'cmeta-hop-' + alias
            block = [f'Host {name}']
            values = [('HostName', acc.get('address') or alias), ('User', acc.get('user')), ('Port', acc.get('port'))]
            r = self._key_path(acc.get('key'))
            if r['return'] > 0: return r
            if r['path']:
                values.append(('IdentityFile', fwd(r['path'])))
            r = self._hop_options(h)
            if r['return'] > 0: return r
            # an ssh config takes the first value of a keyword: cMeta's own (key, BatchMode, timeout) before the record's
            for key, value in values + [('IdentitiesOnly', 'yes' if any(k == 'IdentityFile' for k, _ in values) else None),
                                        ('BatchMode', 'yes' if batch else None),
                                        ('ConnectTimeout', int(float(acc.get('connect_timeout', DEFAULT_CONNECT_TIMEOUT)) + waits))] + r['lines']:
                if value in (None, ''):
                    continue
                v = self._config_value(fwd(value))
                if v is None:
                    return self.cm.error(f'jump host "{alias}": {key} {value!r} cannot be written into an ssh config '
                                         f'(a double quote or a line break)')
                block.append(f'  {key} {v}')
            if before:
                block.append(f'  ProxyCommand {before}')
            prefix = ''
            gate = acc.get('gate')
            if gate:
                g = self._gate_prefix(alias, gate)
                if g['return'] > 0: return g
                prefix = fwd(g['prefix']) + ' -- '
                waits += g['max_wait']
            before = f'{prefix}{exe} -F {path} -W %h:%p {name}'
            lines += [''] + block
        r = self._write_if_changed(path, '\n'.join(lines) + '\n')
        if r['return'] > 0: return r
        return {'return': 0, 'option': f'"ProxyCommand={before}"', 'wait': waits, 'chain_file': path}

    @staticmethod
    def _config_value(value):
        """A value for a line of an ssh config: as it is, in double quotes when it holds a space; None when it cannot be
        written (a double quote, a line break)."""
        s = str(value)
        if any(c in s for c in '"\r\n'):
            return None
        return f'"{s}"' if (' ' in s or '\t' in s) else s

    def _hop_options(self, j):
        """
        The options of a jump host's record (access: options) as (keyword, value) for its block in the ssh config of a
        chain: -o Key=Value (-oKey=Value, -o "Key Value"), -4, -6, -A, -C. Any other word is refused with what to
        write instead, and so is a ProxyCommand / ProxyJump of its own (the chain writes it) - never guessed.
        """
        alias = j['alias']
        text = str((j['desc'].get('access') or {}).get('options') or '')
        try:
            # not POSIX words: a Windows path keeps its backslashes; quotes around a word are taken off below
            words = shlex.split(text, posix=False)
        except ValueError as e:
            return self.cm.error(f'jump host "{alias}": its options cannot be read ({e}): {text}')
        words = [w[1:-1] if len(w) > 1 and w[0] == w[-1] and w[0] in '"\'' else w for w in words]
        flags = {'-4': ('AddressFamily', 'inet'), '-6': ('AddressFamily', 'inet6'), '-A': ('ForwardAgent', 'yes'),
                 '-C': ('Compression', 'yes')}
        lines, i = [], 0
        while i < len(words):
            w = words[i]
            if w in flags:
                lines.append(flags[w])
                i += 1
                continue
            if w == '-o' and i + 1 < len(words):
                opt, i = words[i + 1], i + 2
            elif w.startswith('-o') and len(w) > 2:
                opt, i = w[2:], i + 1
            else:
                return self.cm.error(f'jump host "{alias}": the option "{w}" of its access: options cannot be written '
                                     f'into the ssh config of a chain of jump hosts - write it as -o Key=Value')
            key, sep, value = opt.partition('=')
            if not sep:
                key, _, value = opt.strip().partition(' ')
            key, value = key.strip(), value.strip()
            if not re.match(r'^[A-Za-z]+$', key) or not value:
                return self.cm.error(f'jump host "{alias}": "-o {opt}" of its access: options is not Key=Value')
            if key.lower() in ('proxycommand', 'proxyjump'):
                return self.cm.error(f'jump host "{alias}": a {key} of its own in a chain of jump hosts - the chain '
                                     f'writes it from access: jump')
            lines.append((key, value))
        return {'return': 0, 'lines': lines}

    def _chain_dir(self):
        """The folder of the ssh config files of the chains of jump hosts: the state artifact CHAIN_STATE, made once."""
        if not getattr(self, '_chain_dir_path', None):
            r = self.cm.access({'category': 'state,a1ed1ed7ca7043b6', 'command': 'get', 'arg1': CHAIN_STATE, 'con': False,
                                'meta': {'desc': 'cx host: the ssh config file of each chain of jump hosts (<last jump '
                                                 'host>.<batch|interactive>.ssh_config), made again from the host records',
                                         'generator': {'method': 'script', 'script': 'cx host'}}})
            if r.get('return', 1) > 0:
                return self.cm.error(f'the state of the chains of jump hosts ({CHAIN_STATE}): {r.get("error")}')
            self._chain_dir_path = r['artifact']['path']
        return {'return': 0, 'path': self._chain_dir_path}

    def _write_if_changed(self, path, text):
        """
        Write a file only when its content changes, whole or not at all (<path>.<pid>.new, then os.replace): another
        cx process may read it at that moment. Readable by its owner only where the system has such modes. On
        Windows a file that another process holds open is tried again for a few seconds.
        """
        try:
            with open(path, encoding='utf-8', newline='') as f:
                if f.read() == text:
                    return {'return': 0}
        except OSError:
            pass
        tmp = f'{path}.{os.getpid()}.new'
        try:
            with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
                f.write(text)
            if os.name != 'nt':
                os.chmod(tmp, 0o600)
            for attempt in range(20):
                try:
                    os.replace(tmp, path)
                    return {'return': 0}
                except PermissionError:
                    if os.name != 'nt' or attempt == 19:
                        raise
                    time.sleep(0.25)
        except OSError as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return self.cm.error(f'cannot write {path}: {e}')
        return {'return': 0}

    def _gate_prefix(self, alias, gate):
        """
        What comes before the jump host's own ssh in the ProxyCommand when its record has "access: gate:" - gap: seconds
        at least between two new connections through it, per_minute: new connections in any 60 seconds at most,
        max_wait: seconds a connection waits for its turn at most (GATE_MAX_WAIT): files/gate.py run by this Python, the
        starts kept in the state artifact GATE_STATE, shared by every cx process of this machine (status, run, sync,
        an interactive ssh, rclone's sftp). The pace is the user's own setting for that jump host, never guessed.
        """
        if not isinstance(gate, dict):
            return self.cm.error(f'jump host "{alias}": access: gate: is a block (gap, per_minute, max_wait), not {gate!r}')
        try:
            gap = float(gate.get('gap') or 0)
            per_minute = int(gate.get('per_minute') or 0)
            max_wait = float(gate.get('max_wait') or GATE_MAX_WAIT)
        except (TypeError, ValueError):
            return self.cm.error(f'jump host "{alias}": access: gate: gap, per_minute and max_wait are numbers ({gate})')
        if gap < 0 or per_minute < 0 or max_wait <= 0 or (gap == 0 and per_minute == 0):
            return self.cm.error(f'jump host "{alias}": access: gate: needs gap > 0 or per_minute > 0, and max_wait > 0 ({gate})')
        if not re.match(r'^[A-Za-z0-9._-]+$', str(alias)):
            return self.cm.error(f'jump host "{alias}": a gate needs an alias of letters, digits, ".", "_" and "-"')
        if not getattr(self, '_gate_dir', None):
            r = self.cm.access({'category': 'state,a1ed1ed7ca7043b6', 'command': 'get', 'arg1': GATE_STATE, 'con': False,
                                'meta': {'desc': 'cx host: the new connections through each jump host with a gate '
                                                 '(<jump host>.json, files/gate.py of the host category)',
                                         'generator': {'method': 'script', 'script': 'cx host'}}})
            if r.get('return', 1) > 0:
                return self.cm.error(f'jump host "{alias}": the state of its gate ({GATE_STATE}): {r.get("error")}')
            self._gate_dir = r['artifact']['path']
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'files', 'gate.py')
        for part in (sys.executable, script, self._gate_dir):
            if any(c in str(part) for c in ' "\''):
                # one double-quoted ProxyCommand, as for the jump's own command: no quotes inside it
                return self.cm.error(f'jump host "{alias}": its gate needs a path without spaces or quotes: {part}')
        return {'return': 0, 'prefix': f'{sys.executable} {script} {self._gate_dir} {alias} {gap:g} {per_minute} {max_wait:g}',
                'max_wait': max_wait}

    def _shell(self, h):
        acc = h['desc'].get('access') or {}
        return str(acc.get('shell') or DEFAULT_SHELL)

    def _engine(self, h):
        """
        The container engine of a docker-type host: "access: engine: podman" (an instance made by get-host--docker
        --engine=podman), else the engine of made_from, else docker. The commands a host needs (exec, inspect, run,
        start, stop, restart, rm) are the same words for both engines.
        """
        acc = h['desc'].get('access') or {}
        return str(acc.get('engine') or (h['desc'].get('made_from') or {}).get('engine') or 'docker')

    def _engine_word(self, ctx, h):
        """
        The engine of a docker-type host as the first word of a command (2026-11-22: it was the engine's name
        everywhere): on this machine the program cMeta's tool of it finds (quoted; detected only, never installed
        from here), for a container another machine carries its name - that machine's own shell finds it. A tool that
        finds nothing leaves the name: the command then says the engine is not there, as before. Without ctx the
        command runs here.
        """
        engine = self._engine(h)
        # an engine of its own on the carrier (access: engine_host - colima's socket beside Docker Desktop on a Mac,
        # 2026-11-22): every command names it, "docker -H <socket>" / "podman --url <socket>"
        target = str(((h.get('desc') or {}).get('access') or {}).get('engine_host') or '')
        flag = (' --url ' if engine == 'podman' else ' -H ') + shlex.quote(target) if target else ''
        if ctx is not None and h.get('via'):
            r = self._get_host(ctx, h['via'])
            if r.get('return', 1) > 0 or not self._here(r['host']):
                return engine + flag
        if engine not in ENGINE_EXE:
            tool = ENGINE_TOOLS.get(engine)
            r = self.cm.access({'category': 'tool,c393ba5c6fa14f66', 'command': 'setup', 'arg1': tool, 'skip_install': True,
                                'con': False, 'quiet': True}) if tool else {}
            ENGINE_EXE[engine] = self.cm.q(r['path']) if r.get('return', 1) == 0 and r.get('path') else engine
        return ENGINE_EXE[engine] + flag

    def _boot_stamp(self, ctx, h):
        """
        A stamp of the boot an ssh host is running - Linux: the kernel's boot id; macOS: the boot time; a
        PowerShell login: the last boot time - so that a restart can tell a new boot from the old one still
        answering. '' when it cannot be read (the host is down, a cmd.exe login, no answer within 30 s).
        """
        shell = self._shell(h).strip()
        if shell in ('powershell', 'pwsh'):
            cmd = "(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToString('o')"
        elif shell == 'cmd':
            return ''
        else:
            cmd = 'cat /proc/sys/kernel/random/boot_id 2>/dev/null || sysctl -n kern.boottime 2>/dev/null'

        try:
            r = self._cmd_run(ctx, h, cmd)
            if r['return'] > 0:
                return ''
            rr = self._run_local(r['cmd'], capture=True, con=False, timeout=30)
            if rr.get('returncode', 1) != 0:
                return ''
            return (rr.get('stdout') or '').strip()
        except Exception:
            return ''

    @staticmethod
    def _powershell_command(shell, cmd):
        """Carry local PowerShell syntax through cmd.exe without exposing quotes or operators."""
        import base64

        # the exit code: the last program's, else 1 when the last command failed (as -Command "..." answered)
        payload = ("$ProgressPreference='SilentlyContinue'; " + cmd + '\n$cmetaOk = $?' +
                   '\nif ($null -ne $LASTEXITCODE) { exit $LASTEXITCODE }\nif (-not $cmetaOk) { exit 1 }')
        encoded = base64.b64encode(payload.encode('utf-16-le')).decode('ascii')
        return f'{shell.strip()} -NoProfile -ExecutionPolicy Bypass -EncodedCommand {encoded}'

    @staticmethod
    def _wrap(shell, cmd, double_quotes=False):
        """
        Run cmd in the host's shell: bash -l -c '...', powershell -NoProfile -Command "...", cmd /c ...

        double_quotes: the wrapped command is an argument of a LOCAL Windows process (wsl.exe, docker,
        adb), where cmd.exe only groups with double quotes - a single-quoted 'a b' arrives as two
        arguments, and an unquoted "|" is taken by cmd.exe itself. Through ssh the remote shell parses
        the command, so single quotes are right there.
        """
        s = shell.strip()
        if s in ('powershell', 'pwsh'):
            return f'{s} -NoProfile -Command "{cmd.replace(chr(34), chr(92) + chr(34))}"'
        if s == 'cmd':
            return f'cmd /c "{cmd}"'
        if s in ('none', 'raw'):
            return cmd
        if double_quotes:
            return f'{s} -c "' + cmd.replace('"', '\\"') + '"'
        return f"{s} -c '" + cmd.replace("'", "'\\''") + "'"

    @staticmethod
    def _accounts(h):
        """The names of the other accounts a host's record declares ("users:", a mapping by name), sorted; a key that
        is no account name is left out."""
        users = h['desc'].get('users')
        return sorted(n for n in (str(k) for k in users) if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]{0,63}', n)) \
            if isinstance(users, dict) else []

    def _as_account(self, h, account, cmd, interactive=False, script=False):
        """
        What --as=<account> means on host h: {'host': the host to use for this call, 'cmd': the command to hand on,
        'sudo_to': the account when the login user becomes it with sudo, else None}.

        An ssh host (and this machine, when it is a POSIX one): the login user becomes the account with sudo. cmd
        None is its login shell ("sudo -iu <account>", what an administrator types); a command runs in the host's
        shell as that account, from its home ("/" when it has none) - "sudo -n", which never asks, unless the
        command has a terminal. A script (script=True) is handed to _cmd_stdin with the account.
        A WSL distro and a container take an account themselves (wsl.exe --user, exec -u): the host's access.user is
        replaced for this call - in a copy, the record a longer process keeps stays as it was.
        """
        t = h['type']
        if t in ('wsl', 'docker'):
            h = dict(h, desc=dict(h['desc'], access=dict(h['desc'].get('access') or {}, user=account)))
            return {'return': 0, 'host': h, 'cmd': cmd, 'sudo_to': None}
        shell = self._shell(h)
        if t != 'ssh' or shell.strip() in ('powershell', 'pwsh', 'cmd', 'none', 'raw') or (self._here(h) and os.name == 'nt'):
            return self.cm.error(f'--as needs a POSIX host reached by ssh, a WSL distro or a container: "{h["alias"]}" is '
                                 f'{"this Windows machine" if t == "ssh" and self._here(h) else "a " + t + " host with the shell " + shell.strip()}')
        if script:
            if self._here(h):
                return self.cm.error('--as with --script is for another machine: here, run the script with sudo yourself')
            return {'return': 0, 'host': h, 'cmd': None, 'sudo_to': account}
        if cmd is None:
            return {'return': 0, 'host': h, 'cmd': f'sudo -iu {account}', 'sudo_to': account}
        inner = self._wrap(shell, 'cd 2>/dev/null || cd /; ' + cmd)
        return {'return': 0, 'host': h, 'cmd': f'sudo {"" if interactive else "-n "}-H -u {account} {inner}', 'sudo_to': account}

    def _cmd_run(self, ctx, h, cmd, interactive=False, raw=False, stdin=False, x11=False, forwards=None):
        """
        The local command line that runs `cmd` on host h (cmd None = an interactive shell).
        'here' is True when the host is this machine: the caller runs cmd as it is.
        """
        t = h['type']
        if t == 'usb':
            # refused before its parents are asked where it is: no answer of theirs would change it
            return self.cm.error(f'host "{h["alias"]}" is a USB device: it runs no command of its own - a program reaches '
                                 f'it through its compute target (cx program run <program> --compute=<target> '
                                 f'--use.target--<target>.device={h.get("machine") or "<its machine>"})')
        wireless = (h['desc'].get('access') or {}).get('wireless')
        if t == 'adb' and isinstance(wireless, dict) and wireless.get('auto_connect') and not h.get('_adb_connected'):
            r = self.connect_(ctx, h['alias'] + ',' + h['uid'])
            if self.cm.catch_error(r): return r
            h['desc'].setdefault('access', {})['serial'] = r['serial']
            h['_adb_connected'] = True          # once per run: the script route below comes back here
        acc = h['desc'].get('access') or {}
        shell = self._shell(h)
        if acc.get('x11'):
            x11 = True

        # A wsl/docker/adb host reached through a remote parent: the parent's shell parses the command
        parent = None
        if t != 'ssh' and len(h.get('via_list') or []) > 1:
            self._resolve_via(ctx, h)                       # a device that moves: the parent that sees it
        if t != 'ssh' and h.get('via'):
            r = self._get_host(ctx, h['via'])
            if r['return'] > 0: return r
            if not self._here(r['host']):
                parent = r['host']

        if cmd is not None and h.get('project') and not stdin:
            cmd = self._project_command(h, cmd)
        elif cmd is not None and not stdin and self._here(h):
            cmd = self._global_command_here(h, cmd)

        local_windows = os.name == 'nt' and parent is None and t != 'ssh'

        # A wsl or docker host of this Windows machine: the command is one argument of a local process
        # (wsl.exe, docker), and cmd.exe does not read the \" that _wrap writes inside it - it toggles its
        # quoting on every ", so a | or $( ) behind an inner quote is cut loose, and wsl.exe drops the $
        # variables on the way (seen 2026-10-08: "cx host upgrade" of the docker host failed on the uv
        # receipt command; 2026-10-11: X="two words"; echo "$X" printed nothing in WSL). As for ssh below,
        # such a command goes to the host's shell on stdin, from a temporary script.
        if (t in ('wsl', 'docker') and local_windows and cmd is not None and not raw and not interactive and not stdin
                and any(c in cmd for c in '"^%\n\r')):
            r = self._temp_script(cmd)
            if r['return'] > 0: return r
            return self._cmd_stdin(ctx, h, r['path'])

        # An adb host of this machine: the command rides inside "..." on adb's command line, which this machine's shell
        # reads first. A command holding a double quote closed that quoting and its && and | ran HERE (2026-11-02:
        # "... | grep -E 'level|AC powered'" for the watch ran this laptop's ac.bat, which opened Acrobat). Such a
        # command - on a POSIX machine also one with $, ` or \, which its shell expands inside double quotes - goes
        # to the device's sh on stdin, from a temporary script, as for wsl and docker above.
        if (t == 'adb' and parent is None and cmd is not None and not raw and not interactive and not stdin
                and any(c in cmd for c in ('"^%\n\r' if os.name == 'nt' else '"$`\\\n\r'))):
            r = self._temp_script(cmd)
            if r['return'] > 0: return r
            return self._cmd_stdin(ctx, h, r['path'])

        wrapped = None if cmd is None else (cmd if raw else self._wrap(shell, cmd, double_quotes=local_windows))

        if t == 'ssh':
            if self._here(h):
                if cmd is not None and not raw and not stdin and shell.strip() in ('powershell', 'pwsh'):
                    cmd = self._powershell_command(shell, cmd)
                return {'return': 0, 'cmd': cmd, 'here': True}
            # A PowerShell host: the command travels -EncodedCommand (base64 of its UTF-16 text), so no quote, |, &
            # or ; is left in the line for this machine's shell (cmd.exe toggles its quoting at every " - the quotes
            # of "powershell -Command \"...\"" inside the ssh argument's own let a | loose: 2026-10-31,
            # "Get-ChildItem ... | ForEach-Object ..." ran ForEach-Object in this machine's cmd.exe; a POSIX shell split
            # the same line at ; and ran the rest HERE, 2026-10-24) nor for the host's default shell. A command too
            # long for a command line once encoded goes the script way below.
            powershell_host = shell.strip() in ('powershell', 'pwsh')
            encoded = False
            if cmd is not None and not raw and not stdin and powershell_host:
                line = self._powershell_command(shell, cmd)
                if len(line) < 6000:
                    wrapped, encoded = line, True
            # A command with a double quote cannot ride inside the one argument cmd.exe hands to ssh.exe:
            # cmd.exe toggles its quoting on EVERY ", backslash or not, so a | or & behind the first inner
            # quote is run by cmd.exe itself (seen 2026-10-06: "'head' is not recognized"). Such a command
            # goes to the host's shell on stdin instead, from a temporary script - and so does a PowerShell
            # command too long to go encoded.
            # (not when the caller feeds the host's stdin itself: the script route needs stdin too)
            if cmd is not None and not interactive and not stdin and not encoded and (
                    (powershell_host and not raw) or (windows_here() and any(c in cmd for c in '"^%\n\r'))):
                r = self._temp_script(cmd)
                if r['return'] > 0: return r
                return self._cmd_stdin(ctx, h, r['path'])

            # The same command WITH a terminal: stdin is the user's keyboard, so it travels base64-encoded instead and
            # runs there from a temporary script (a POSIX host; seen 2026-10-22 with a quoted word of --on)
            if (cmd is not None and interactive and not stdin and not raw and windows_here() and any(c in cmd for c in '"^%\n\r')
                    and shell.strip() not in ('powershell', 'pwsh', 'cmd', 'none', 'raw')):
                wrapped = self._encoded_posix_command(shell, cmd)
            r = self._ssh_parts(h, batch=not interactive, tty=interactive and cmd is not None,
                                x11=x11 and interactive, forwards=forwards if interactive else None)
            if r['return'] > 0: return r
            local = r['cmd'] if cmd is None else f'{r["cmd"]} "{wrapped}"'

        elif t == 'wsl':
            base = 'wsl.exe'
            if acc.get('distro'): base += f' -d {acc["distro"]}'
            if acc.get('user'): base += f' --user {acc["user"]}'
            local = base if cmd is None else f'{base} -- {wrapped}'

        elif t == 'docker':
            name = acc.get('container') or h['alias']
            flags = ''
            if interactive or cmd is None: flags += '-it '
            elif stdin: flags += '-i '
            if acc.get('user'): flags += f'-u {acc["user"]} '
            local = f'{self._engine_word(ctx, h)} exec {flags}{name} ' + (shell if cmd is None else wrapped)

        elif t == 'adb':
            s = f'-s {acc["serial"]} ' if acc.get('serial') else ''
            if cmd is None:
                inner = f'{s}shell'
            elif raw and not any(c in cmd for c in '"\'|&;$<>()'):
                # a plain command ("sh -s" for a script on stdin) travels unquoted: through a remote parent on
                # Windows a double quote would send the whole line down the temporary-script route, whose own
                # stdin redirect would then displace the script meant for the device
                inner = f'{s}shell {cmd}'
            else:
                inner = f'{s}shell "{cmd}"'
            local = self._adb_cmd(parent, inner)

        elif t == 'ios':
            return self.cm.error(f'host "{h["alias"]}" is an iOS device: it runs no command of its own - a program reaches it '
                                 f'through the ios-cpu target on {h.get("via") or "its Mac"} '
                                 f'(cx program run <program> ios-cpu --use.target--ios-cpu.device={acc.get("udid") or "<UDID>"})')

        else:
            return self.cm.error(f'host "{h["alias"]}": unknown type "{t}" (one of {", ".join(TYPES)})')

        if parent is not None:
            r = self._cmd_run(ctx, parent, local, interactive=interactive or cmd is None, stdin=stdin)
            if r['return'] > 0: return r
            local = r['cmd']

        return {'return': 0, 'cmd': local, 'here': False}

    @staticmethod
    def _encoded_posix_command(shell, cmd):
        """
        A command for a POSIX host that keeps the terminal (ssh -t) yet holds no character cmd.exe could misread on
        its way to ssh.exe: the command base64-encoded, decoded there into a temporary script that the host's shell
        runs, then removed (base64 -d: GNU coreutils, macOS 13+).
        """
        import base64
        b64 = base64.b64encode(cmd.encode('utf-8')).decode('ascii')
        return f'f=$(mktemp) && echo {b64} | base64 -d > $f && {shell.strip()} $f; rc=$?; rm -f $f; exit $rc'

    def _temp_script(self, cmd, suffix='.sh'):
        """A command as a one-off script file (LF endings) in the temp dir, removed when the process exits."""
        import tempfile
        import atexit
        fd, path = tempfile.mkstemp(prefix='cmeta-host-', suffix=suffix)
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            f.write(cmd.rstrip('\n') + '\n')
        atexit.register(self._remove_temp_script, path)
        return {'return': 0, 'path': path}

    @staticmethod
    def _remove_temp_script(path, tries=12, pause=0.25, older_than=86400):
        """
        The removal of a one-off script at the process's exit. On Windows the ssh of a jump host - started by the
        ProxyCommand of the host's own ssh, which hands it its handles - may hold the script (that ssh's input) open a
        moment after the command ended: "[WinError 32] ... being used by another process" at every exit through a chain
        of jump hosts, the file left in the temp dir (2026-12-27; 271 such files had piled up there since November).
        The removal waits for it quietly, 3 s at most; scripts of this kind older than a day that an earlier process
        could not remove go with it (a script still in use cannot be removed on Windows, and on POSIX its reader keeps it).
        """
        for _ in range(tries):
            try:
                if os.path.isfile(path):
                    os.remove(path)
                break
            except PermissionError:
                time.sleep(pause)
            except OSError:
                break
        try:
            folder, limit = os.path.dirname(path), time.time() - older_than
            for name in os.listdir(folder):
                if name.startswith('cmeta-host-') and name.endswith(('.sh', '.ps1')):
                    p = os.path.join(folder, name)
                    try:
                        if os.path.getmtime(p) < limit:
                            os.remove(p)
                    except OSError:
                        pass
        except OSError:
            pass

    def _cmd_stdin(self, ctx, h, script, account=None):
        """Run a local script file on the host, through its shell's stdin ("bash -l -s < file"). account: the
        script's reader runs as that account of an ssh host, which the login user becomes with sudo (--as)."""
        shell = self._shell(h)
        if h['type'] == 'adb':
            # Android has no bash and no login shell: toybox sh reads the script from adb's stdin
            r = self._cmd_run(ctx, h, 'sh -s', raw=True, stdin=True)
            if r['return'] > 0: return r
            return {'return': 0, 'cmd': r['cmd'] + ' < ' + self.cm.utils.files.quote_path(script), 'here': False}
        stdin_file = script
        if shell.strip() in ('powershell', 'pwsh'):
            # Not "-Command -": over a Windows OpenSSH server it runs stdin line by line and dies at the
            # first multi-line block (seen 2026-10-07 on the Acer: the probe stopped at the docker check).
            # The script goes on stdin as base64 lines (plain ASCII, whatever the host's code page: the
            # host fills $input before any script could switch the input encoding, and an accented script
            # came back as CP850 mojibake) and a tiny encoded reader decodes it as UTF-8 and runs it as one
            # script, with its output in UTF-8; the remote command line then holds no character cmd.exe
            # (sshd's default shell) could misread. $input is the one stdin reader that took a 34 KB
            # script: a StreamReader on OpenStandardInput() and [Console]::In.ReadToEnd() both stalled
            # for ever beyond a few KB (the 4.9 KB probe hung until its timeout). No progress records: without a
            # console PowerShell sends them to stderr as a "#< CLIXML" blob ("Preparing modules for first use" of
            # Get-Volume, seen 2026-10-29), as _powershell_command already says for a command.
            import base64, hashlib, tempfile
            with open(script, 'rb') as f:
                b64 = base64.b64encode(f.read()).decode('ascii')
            stdin_file = os.path.join(tempfile.gettempdir(),
                                      'cmeta-host-script-' + hashlib.sha1(script.encode('utf-8')).hexdigest()[:12] + '.b64')
            with open(stdin_file, 'w') as f:
                f.write('\n'.join(b64[i:i + 76] for i in range(0, len(b64), 76)) + '\n')
            reader_ps = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; $ProgressPreference = 'SilentlyContinue'; "
                         "$s = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String((@($input) -join ''))); "
                         'Invoke-Expression $s')
            encoded = base64.b64encode(reader_ps.encode('utf-16-le')).decode('ascii')
            # -ExecutionPolicy Bypass as for a command (_powershell_command): under Windows' default policy an
            # Import-Module of a gallery module in a script waited without a word (2026-10-29)
            reader = f'{shell.strip()} -NoProfile -ExecutionPolicy Bypass -EncodedCommand {encoded}'
            here_cmd = f'{shell.strip()} -NoProfile -ExecutionPolicy Bypass -File {self.cm.utils.files.quote_path(script)}'
        elif shell.strip() == 'cmd':
            return self.cm.error('a script on stdin needs a bash or powershell shell on the host')
        else:
            reader = f'{shell} -s'
            here_cmd = f'{shell} {self.cm.utils.files.quote_path(script)}'

        if h.get('project'):
            if shell.strip() in ('powershell', 'pwsh'):
                reader = self._project_command(h, reader)
                here_cmd = self._project_command(h, here_cmd)
            else:
                # Read the login profile before selecting the project, then use a non-login
                # script reader so a second profile cannot put global cx back ahead of the venv.
                script_shell = shlex.quote(shlex.split(shell)[0])
                reader = self._wrap(shell, self._project_command(h, script_shell + ' -s'))
                here_cmd = self._wrap(shell, self._project_command(h, script_shell + ' ' + shlex.quote(script)))

        if h['type'] == 'ssh' and self._here(h):
            if h.get('project') and shell.strip() in ('powershell', 'pwsh'):
                here_cmd = self._powershell_command(shell, here_cmd)
            if not h.get('project') and shell.strip() not in ('powershell', 'pwsh'):
                script_shell = shlex.quote(shlex.split(shell)[0])
                here_cmd = self._global_command_here(h, script_shell + ' ' + shlex.quote(script))
            return {'return': 0, 'cmd': here_cmd, 'here': True}

        if account:
            # (--as: _as_account let only a POSIX ssh host that is not this machine come here) sudo hands the script
            # on its stdin to the reader, started from the account's home ("/" when it has none); it asks nothing
            reader = f"sudo -n -H -u {account} sh -c 'cd 2>/dev/null || cd /; exec {reader}'"

        r = self._cmd_run(ctx, h, reader, raw=True, stdin=True)
        if r['return'] > 0: return r
        return {'return': 0, 'cmd': r['cmd'] + ' < ' + self.cm.utils.files.quote_path(stdin_file), 'here': False}

    def _run_local(self, cmd, capture=False, timeout=None, con=True, verbose=False):
        if timeout is not None:
            timeout = int(timeout)
        # The child writes straight to the terminal: push out what was printed before it, or the
        # host header lands after the command output when stdout is a pipe
        sys.stdout.flush()
        if capture:
            # Nobody types into a command whose output is captured: it gets no input (the null device), unless its
            # own text names one ("... < file": a script for the host's shell, an archive). Left to inherit this
            # process's input, Windows' ssh.exe reads the console of a cserver or of a terminal, and two of them at
            # once on one console do not end when their remote commands have ended: each runs to its limit, so a
            # page that asks several hosts at once waits for all of them and a server's stop "did not return"
            # although it had stopped (2026-12-06). The same shape as the engine's helper returns: returncode -1
            # and timed_out for a command stopped at its limit.
            if con and verbose:
                print(f'RUN {cmd}')
            decode = getattr(self.cm.utils.sys, 'decode_output', None)
            no_window = getattr(self.cm.utils.sys, 'no_window_flags', None)
            q = self._run_quick(cmd, timeout, decode=decode, flags=no_window() if no_window else 0)
            rr = {'return': 0, 'returncode': -1 if q['timeout'] else q['returncode'], 'stdout': q['stdout'],
                  'stderr': q['stderr'], 'cmd': cmd}
            if timeout is not None:
                rr['timed_out'] = q['timeout']
        else:
            rr = self.cm.utils.sys.run(cmd, capture_output=capture, timeout=timeout, con=con, verbose=verbose,
                                       print_cmd=verbose, fail_on_error=False, logger=self.logger)
        if rr.get('stderr'):
            rr['stderr'] = clixml_text(rr['stderr'])
        return rr

    ############################################################
    # up / down
    ############################################################

    def _up_down(self, ctx, what, arg1, tags, machine, type, force=False):
        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)

        if not (arg1 or tags or machine or type):
            return self.cm.error(f'which host? cx host {what} <host> (or --tags/--machine/--type)')

        r = self._select(ctx, arg1, tags, machine, type)
        if self.cm.catch_error(r): return r
        hosts = r['hosts']
        if not hosts:
            return self.cm.error(f'no host matches "{arg1}"' if arg1 else 'no hosts match')

        explicit = self._is_explicit(arg1, hosts)
        self._status_all(ctx, hosts)

        results = {}
        for h in hosts:
            alias = h['alias']
            r = self._up_one(ctx, h, verbose) if what == 'up' else self._down_one(ctx, h, verbose, force)
            if r['return'] > 0:
                if explicit: return r
                results[alias] = 'error: ' + r['error']
            else:
                results[alias] = r['result']
            if con:
                print(f'{alias:32} {results[alias]}')

        return {'return': 0, 'results': results}

    def _declared_command(self, ctx, h, what, verbose):
        cmds = h['desc'].get('commands') or {}
        if not isinstance(cmds, dict):
            return self.cm.error(f'host "{h["alias"]}": "commands" must be a mapping with up / down / restart / after_restart')
        cmd = cmds.get(what)
        if not cmd:
            return None
        rr = self._run_local(cmd, capture=not verbose, con=True, verbose=verbose)
        rc = rr.get('returncode', 0)
        return {'return': 0, 'result': f'{what}: ran "{cmd}"' + ('' if rc == 0 else f' - exit code {rc}')}

    def _up_one(self, ctx, h, verbose):
        t = h['type']
        acc = h['desc'].get('access') or {}
        status = h.get('status') or self._status(ctx, h)

        if status in ('up', 'here'):
            return {'return': 0, 'result': f'already {status}'}

        r = self._declared_command(ctx, h, 'up', verbose)
        if r is not None:
            return r

        if t == 'wsl':
            if status == 'missing':
                return self.cm.error(f'WSL distro "{acc.get("distro")}" does not exist on this machine (wsl -l -v)')
            base = 'wsl.exe' + (f' -d {acc["distro"]}' if acc.get('distro') else '')
            rr = self._run_local(f'{base} -- true', capture=True, con=False)
            if rr.get('returncode', 1) != 0:
                return self.cm.error(f'wsl.exe could not start {acc.get("distro")}: {rr.get("stderr", "").strip()}')
            return {'return': 0, 'result': 'started'}

        if t == 'docker':
            name = acc.get('container') or h['alias']
            if status == 'missing':
                # Artifact-owned volumes must survive container recreation; never replace lost data silently.
                for volume in h['desc'].get('artifact_mounts') or []:
                    if volume.get('storage') != 'volume':
                        continue
                    volume_name = volume.get('volume') or ''
                    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', volume_name):
                        return self.cm.error('Invalid registered artifact volume name')
                    check = f'{self._engine_word(ctx, h)} volume inspect {volume_name}'
                    if h.get('via'):
                        parent = self._get_host(ctx, h['via'])
                        if parent['return'] > 0: return parent
                        if not self._here(parent['host']):
                            routed = self._cmd_run(ctx, parent['host'], check)
                            if routed['return'] > 0: return routed
                            check = routed['cmd']
                    observed = self._run_local(check, capture=True, con=False)
                    if observed.get('returncode', 1) != 0:
                        return self.cm.error(f'Registered state volume {volume_name} is missing; restore a backup before recreating this container')
                    try:
                        labels = json.loads(observed['stdout'])[0].get('Labels') or {}
                    except (KeyError, ValueError, IndexError, TypeError):
                        return self.cm.error('Cannot verify registered artifact volume: ' + volume_name)
                    if labels.get('cmeta.artifact') != volume.get('uid') or labels.get('cmeta.subpath') != volume.get('subpath'):
                        return self.cm.error('Registered volume belongs to another artifact: ' + volume_name)
                # the network the instance was made on (get-host--docker --network) is made again when it is gone
                # (an existing one answers "already exists": nothing to do)
                net = str(acc.get('network') or '')
                # "host" (the machine's own network) is not made: docker and podman have it
                if net and net != 'host' and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', net):
                    mk = f'{self._engine_word(ctx, h)} network create --label cmeta.network=1 {net}'
                    if h.get('via'):
                        parent = self._get_host(ctx, h['via'])
                        if parent['return'] > 0: return parent
                        if not self._here(parent['host']):
                            routed = self._cmd_run(ctx, parent['host'], mk)
                            if routed['return'] > 0: return routed
                            mk = routed['cmd']
                    self._run_local(mk, capture=True, con=False)
                image = acc.get('image')
                if not image:
                    return self.cm.error(f'container "{name}" does not exist and no "access: image" is declared to create it')
                keep = acc.get('keepalive') or 'sleep infinity'
                run_args = acc.get('run_args') or ''
                cmd = f'{self._engine_word(ctx, h)} run -d --name {name} {run_args} {image} {keep}'.replace('  ', ' ')
            else:
                cmd = f'{self._engine_word(ctx, h)} start {name}'
            if h.get('via'):
                r = self._get_host(ctx, h['via'])
                if r['return'] > 0: return r
                if not self._here(r['host']):
                    r = self._cmd_run(ctx, r['host'], cmd)
                    if r['return'] > 0: return r
                    cmd = r['cmd']
            rr = self._run_local(cmd, capture=True, con=False)
            if rr.get('returncode', 1) != 0:
                return self.cm.error(f'"{cmd}" failed: {rr.get("stderr", "").strip()}')
            ready = self._wait_ready(ctx, h)          # the entrypoint plugs and indexes the repositories again
            return {'return': 0, 'result': ('created and started' if status == 'missing' else 'started') + ('' if ready else ' (its entrypoint did not finish in time)')}

        if t == 'ssh':
            return {'return': 0, 'result': f'{status} - an ssh host is not started from here (declare "commands: up" for a VM)'}

        return {'return': 0, 'result': f'{status} - nothing to start for type {t}'}

    def _down_one(self, ctx, h, verbose, force=False):
        t = h['type']
        acc = h['desc'].get('access') or {}
        status = h.get('status') or self._status(ctx, h)

        if status == 'here':
            return {'return': 0, 'result': 'this machine - not stopping it'}
        if status not in ('up',):
            return {'return': 0, 'result': f'already {status}'}

        r = self._declared_command(ctx, h, 'down', verbose)
        if r is not None:
            return r

        if t == 'wsl':
            distro = str(acc.get('distro') or '')
            # A session someone has open in the distro (a terminal tab, another shell's cx host run) is not cut off
            # without --force: the stop ends every process of the distro, and Docker Desktop's integration starts
            # the distro again at once - what the user saw as WSL "failing" (2026-11-01)
            sessions = self._wsl_sessions(distro)
            if sessions and not force:
                names = ', '.join(f'{s["parent"] or "wsl.exe"} (pid {s["pid"]}: wsl.exe {s["cmd"]})'.rstrip() for s in sessions[:5])
                return self.cm.error(f'{h["alias"]}: a session is open in the WSL distro {distro} - {names}: close it, '
                                     f'or "cx host down {h["alias"]} --force" ends it with the distro')
            cmd = 'wsl.exe -t ' + distro
        elif t == 'docker':
            cmd = f'{self._engine_word(ctx, h)} stop ' + str(acc.get('container') or h['alias'])
            if h.get('via'):
                r = self._get_host(ctx, h['via'])
                if r['return'] > 0: return r
                if not self._here(r['host']):
                    r = self._cmd_run(ctx, r['host'], cmd)
                    if r['return'] > 0: return r
                    cmd = r['cmd']
        else:
            return {'return': 0, 'result': f'up - a {t} host is not stopped from here (declare "commands: down")'}

        rr = self._run_local(cmd, capture=True, con=False)
        if rr.get('returncode', 1) != 0:
            return self.cm.error(f'"{cmd}" failed: {rr.get("stderr", "").strip()}')
        return {'return': 0, 'result': 'stopped'}

    def _wsl_sessions(self, distro):
        """
        The sessions someone has open in a WSL distro of this machine: the wsl.exe processes that target it
        (a Windows Terminal tab, a cx host run of another shell ...) - seen from Windows, where the asking is
        reliable; inside the distro, Docker Desktop's integration (a `wsl.exe -d <distro> sh` keep-alive and its
        proxy, both from com.docker.backend.exe) and WSL's systemd session holders (login -> -bash per user)
        look like shells too (2026-11-01). [{pid, parent, cmd}]; [] when there are none or Windows cannot say.
        """
        if os.name != 'nt':
            return []
        rr = self._run_local('powershell -NoProfile -Command "Get-CimInstance Win32_Process | Select-Object ProcessId,'
                             'ParentProcessId,Name,CommandLine | ConvertTo-Json -Compress"', capture=True, con=False)
        if rr.get('returncode', 1) != 0:
            return []
        try:
            processes = json.loads(rr.get('stdout') or '[]')
        except ValueError:
            return []
        default = ''
        try:
            listing = subprocess.run(['wsl.exe', '-l', '-v'], capture_output=True, timeout=20).stdout
            for line in listing.decode('utf-16-le', errors='replace').replace('\x00', '').splitlines():
                if line.strip().startswith('*'):
                    default = line.strip().lstrip('*').split()[0]
        except (OSError, subprocess.SubprocessError, IndexError):
            pass
        return self.wsl_sessions_in(processes, distro, os.getpid(), distro.lower() == default.lower())

    # the wsl.exe words that manage distributions rather than run a session in one
    WSL_MANAGEMENT = ('-l', '--list', '-t', '--terminate', '--shutdown', '--status', '--version', '--update', '--export',
                      '--import', '--unregister', '--set-default', '--set-version', '--install', '--mount', '--unmount')
    WSL_INTEGRATION_PARENTS = ('com.docker.backend.exe', 'docker desktop.exe', 'podman.exe', 'wslservice.exe')

    @classmethod
    def wsl_sessions_in(cls, processes, distro, own_pid, is_default=False):
        """
        From a Windows process list ([{ProcessId, ParentProcessId, Name, CommandLine}]): the wsl.exe processes that run a
        session in the distro (`-d <distro>`, or no distro word when it is the default), minus Docker Desktop's /
        Podman's integration (an ancestor of theirs), the management commands (-l, -t, --shutdown ...), the wslhost
        relays, and our own process tree (own_pid). Each as {pid, parent: the first ancestor that is not wsl.exe, cmd}.
        """
        by_pid = {}
        for p in processes or []:
            try:
                by_pid[int(p.get('ProcessId'))] = (int(p.get('ParentProcessId') or 0), str(p.get('Name') or ''), str(p.get('CommandLine') or ''))
            except (TypeError, ValueError):
                continue

        def ancestors(pid):
            """The process and its parents, the first parent outside the list included (ours may be it)."""
            seen, out = set(), []
            while pid in by_pid and pid not in seen:
                seen.add(pid)
                out.append(pid)
                pid = by_pid[pid][0]
            if pid and pid not in seen:
                out.append(pid)
            return out

        want = distro.lower()
        out = []
        for pid, (ppid, name, cmd) in sorted(by_pid.items()):
            if name.lower() != 'wsl.exe':
                continue
            words = cmd.replace('"', '').split()
            if len(words) > 1 and words[1] in cls.WSL_MANAGEMENT:        # wsl.exe's own command comes first (-l -v, -t x, --shutdown)
                continue
            targets = [words[k + 1].lower() for k, w in enumerate(words[:-1]) if w in ('-d', '--distribution')]
            if targets:
                if want not in targets:
                    continue
            elif not is_default:
                continue
            chain = ancestors(pid)
            if own_pid in chain:
                continue
            names = [by_pid[a][1].lower() for a in chain if a in by_pid]
            if any(n in cls.WSL_INTEGRATION_PARENTS for n in names):
                continue
            if any(by_pid[a][1].lower() == 'wsl.exe' for a in chain[1:] if a in by_pid):
                continue                                    # the inner wsl.exe of a pair: its outer one is the session
            parent = next((by_pid[a][1] for a in chain[1:] if a in by_pid and by_pid[a][1].lower() != 'wsl.exe'), '')
            out.append({'pid': pid, 'parent': parent, 'cmd': ' '.join(words[1:])[:80]})
        return out

    ############################################################
    # probe
    ############################################################

    @staticmethod
    def _upgrade_os_cmd(system, firmware, check, full=False, release=None, old_kernels=False, remove_dkms=False):
        """The upgrade-os command for a host: quiet (sudo -n, no questions), the OS packages unless only the
        firmware was asked for, --check to list only, --full for apt's dist-upgrade; with the OS packages also
        --release (bare: the next LTS; or =lts / =normal), --old_kernels and --remove_dkms."""
        cmd = 'cx task run upgrade-os -q'
        if not system:
            cmd += ' --system- --apps-'
        if firmware:
            cmd += ' --firmware'
        if check:
            cmd += ' --check'
        if full and system:
            cmd += ' --full'
        if system and release:
            word = str(release).strip().lower()
            cmd += ' --release' if release is True or word in ('true', 'yes', 'on', '1') else ' --release=' + shlex.quote(word)
        if system and old_kernels:
            cmd += ' --old_kernels'
        if system and remove_dkms:
            cmd += ' --remove_dkms'
        return cmd

    @staticmethod
    def _yes(value):
        """A switch from the command line: --x (True), --x=yes / no, on / off, true / false, 1 / 0."""
        return value is True or str(value).strip().lower() in ('true', 'yes', 'on', '1')

    @staticmethod
    def _upgrade_os_state(out):
        """The last "upgrade-os state: {...}" line of a run's output, as a dictionary; None when there is none (an
        upgrade-os from before --complete, or a run cut short)."""
        import json
        for line in reversed((out or '').splitlines()):
            line = line.strip()
            if line.startswith('upgrade-os state: '):
                try:
                    state = json.loads(line[len('upgrade-os state: '):])
                except ValueError:
                    return None
                return state if isinstance(state, dict) else None
        return None

    @staticmethod
    def _upgrade_os_next(state, before):
        """
        What --complete does after a run of upgrade-os, from its state line: ('done', why), ('reboot', why) or
        ('stop', why). before: the state of the run before (None for the first) - a run that asks for the same reboot
        on the same kernel and release after a reboot made no progress. Kept-back packages never ask for another run.
        """
        if state is None:
            return 'stop', ('upgrade-os said no state - update cmeta-aops on the host first (its upgrade-os is from '
                            'before --complete), or read the run above')
        if state.get('return') or state.get('failed'):
            return 'stop', 'upgrade-os failed: ' + ', '.join(state.get('failed') or ['?']) + ' - its own lines above say why and what next'
        if not (state.get('reboot_first') or state.get('reboot_required')):
            release = state.get('release_after') or state.get('release_before')
            return 'done', ('no reboot asked' + (f' - {release}' if release else '') +
                            (f"; {state['kept_back']} package(s) kept back" if state.get('kept_back') else ''))
        if before is not None:
            same = all(state.get(k) == before.get(k) for k in ('kernel', 'reboot_first', 'reboot_required')) and \
                (state.get('release_after') or state.get('release_before')) == (before.get('release_after') or before.get('release_before'))
            if same:
                return 'stop', (f"no progress: after the reboot upgrade-os asks for the same reboot again (kernel "
                                f"{state.get('kernel') or '?'}, {state.get('release_after') or state.get('release_before') or 'the same release'})")
        why = 'a reboot first (before the release upgrade)' if state.get('reboot_first') else 'a reboot is required'
        return 'reboot', why

    def _upgrade_os_complete(self, ctx, h, os_cmd, rounds, yes, timeout, con, verbose):
        """
        --complete: upgrade-os on the host, then, while it asks for a reboot, the reboot (restart_) and the same command
        again - at most rounds runs; never again after a failed run or a reboot that changed nothing (_upgrade_os_next).
        -> (ok, note for the summary).
        """
        alias = h['alias']
        before, seen = None, []
        for n in range(1, rounds + 1):
            r = self._cmd_run(ctx, h, os_cmd)
            if r.get('return', 0) > 0:
                return False, f"run {n}: {r.get('error')}"
            if con:
                print('')
                print(f'=== {alias}: {os_cmd}   (run {n} of at most {rounds})')
            rr = self._run_local(r['cmd'], capture=True, con=con, verbose=verbose, timeout=3600 * 3)
            out = (rr.get('stdout') or '') + (rr.get('stderr') or '')
            if con:
                tail = [x for x in out.strip().splitlines() if x.strip()]
                for line in tail[-12:]:
                    print('    ' + line)
            state = self._upgrade_os_state(out)
            if state is not None and rr.get('returncode', 0) != 0 and not state.get('failed'):
                state = dict(state, failed=[f"exit code {rr.get('returncode')}"])
            what, why = self._upgrade_os_next(state if state is not None or rr.get('returncode', 0) == 0
                                              else {'failed': [f"exit code {rr.get('returncode')}"]}, before)
            seen.append(f'run {n}: {why}')
            if con:
                print(f'cMeta info: {alias}: upgrade-os run {n}: {what} - {why}')
            if what == 'done':
                return True, f"complete after {n} run(s): {why}"
            if what == 'stop':
                return False, f'stopped at run {n} of {rounds}: {why}'
            if n == rounds:
                return False, f'not complete after {rounds} run(s) - the last asked for {why} (--rounds={rounds + 1} for one more)'
            if con:
                print('')
                print(f'=== {alias}: restart ({why})')
            r = self.restart_(ctx, arg1=alias, yes=yes, timeout=timeout)
            if r['return'] > 0:
                return False, f"run {n}: the reboot failed - {r.get('error') or r.get('result') or 'no answer'}"
            before = state
        return False, 'not complete'

    def _installed_versions(self):
        """The cMeta engine and the cMeta AOPS repository installed on this machine, read from their files (the engine's
        version.py, this repository's _cmr.yaml) - not from this process, which may have started before an upgrade, and
        not from the package metadata, which an editable install keeps at the version it was installed with."""
        out = {}
        try:
            import cmeta
            with open(os.path.join(os.path.dirname(cmeta.__file__), 'version.py'), encoding='utf-8') as f:
                m = re.search(r'__version__\s*=\s*[\'"]([^\'"]+)[\'"]', f.read())
            if m:
                out['cmeta'] = m.group(1)
        except Exception:
            pass
        try:
            with open(os.path.join(os.path.dirname(os.path.dirname(self.path)), '_cmr.yaml'), encoding='utf-8') as f:
                m = re.search(r'(?m)^version:\s*[\'"]?([^\s\'"]+)', f.read())
            if m:
                out['aops'] = m.group(1)
        except Exception:
            pass
        return out

    def _here_versions_changed(self, h):
        """Whether this machine's engine or cmeta-aops is another version than its host's saved probe says; False when a
        version cannot be read (nothing is probed on a guess)."""
        st = h.get('state') or {}
        now = self._installed_versions()
        return any(now.get(k) and now[k] != str(st.get(key) or '') for k, key in (('cmeta', 'cmeta_version'), ('aops', 'aops_version')))

    def _refresh_state(self, ctx, h, con):
        """
        Probe the host again after a sync that changed something, an upgrade or a restart, so that its
        state.yaml - and "cx host ls" - say what is there now (the versions, the uptime); a probe that
        fails is reported, never fatal (2026-10-07: "cx host ls" showed a VM at 0.32.0 after its
        upgrade to 0.33.0, from the probe of the morning).
        """
        r = self._probe_one(ctx, h, DEFAULT_PROBE_TIMEOUT, False)
        if r['return'] > 0:
            if con:
                print(f'{h["alias"]}: the probe after the change failed - {r.get("error")} (run "cx host probe {h["alias"]}" later)')
            return
        st = r['state']
        if con:
            print(f'{h["alias"]}: probed - cMeta {st.get("cmeta_version") or "-"}, aops {st.get("aops_version") or "-"}, '
                  f'python {st.get("cmeta_python") or "-"}, {st.get("os", "?")}')

    def _probe_ios(self, ctx, h, timeout, verbose):
        """The probe of an iOS device: what devicectl on its Mac says of it (no script runs on the device)."""
        acc = h['desc'].get('access') or {}
        udid = str(acc.get('udid') or '')
        if not udid:
            return self.cm.error(f'host "{h["alias"]}": no udid declared (access: udid: <from xcrun devicectl list devices>)')
        parent = None
        if h.get('via'):
            r = self._get_host(ctx, h['via'])
            if r['return'] > 0: return r
            if not self._here(r['host']):
                parent = r['host']
        cmd = DEVICECTL_LIST_JSON
        if parent is not None:
            r = self._cmd_run(ctx, parent, cmd)
            if r['return'] > 0: return r
            cmd = r['cmd']
        rr = self._run_local(cmd, capture=True, timeout=timeout, con=verbose, verbose=verbose)
        try:
            devices = (json.loads(rr.get('stdout', '') or '{}').get('result') or {}).get('devices') or []
        except ValueError:
            devices = []
        if rr.get('returncode', 1) != 0 and not devices:
            err = (rr.get('stderr', '') or '').strip().splitlines()
            return self.cm.error(f'probe failed: devicectl answered nothing' + (f' on {h["via"]}' if parent is not None else '')
                                 + (f': {err[-1]}' if err else ''))
        found = ios_state_of(devices, udid)
        if found is None:
            return self.cm.error(f'device {udid} is not paired with ' + (h['via'] if parent is not None else 'this Mac')
                                 + ' (unlock it, connect it over USB, answer "Trust This Computer")')

        state = {'probed_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
                 'probed_from': platform.node(),
                 'probed_via': h.get('via') or ''}
        state.update(found)
        state['repos'] = {}
        r = self.cm.utils.files.safe_write_file(os.path.join(h['path'], STATE_FILE), state, atomic=True,
                                                sort_keys=False, logger=self.logger)
        if r['return'] > 0: return r
        h['state'] = state
        return {'return': 0, 'state': state}

    def _probe_usb(self, ctx, h, timeout):
        """
        The probe of a USB device: what the USB listing of the machine it is plugged into says of it - its ids, serial
        number and name - and where it was found (nothing runs on the device). A device that moves is looked for on
        every candidate parent at once, as a status does.
        """
        usb, why = usb_access_of(h['desc'])
        if usb is None:
            return self.cm.error(f'host "{h["alias"]}": {why}')
        if not usb['serial'] and not usb.get('no_serial'):
            return self.cm.error(f'host "{h["alias"]}": no serial declared (access: usb: serial: - the serial number its '
                                 f'parent lists, or none for a device that has none; "cx host status {h["alias"]}" shows '
                                 f'the connected ones)')
        if len(h.get('via_list') or []) > 1:
            self._resolve_via(ctx, h, cmd_timeout=timeout)
            if not h.get('via_seen'):
                return self.cm.error(f'USB device {usb_declared_text(usb)} is not connected to any of '
                                     f'{", ".join(h["via_list"])}')
        parent = None
        if h.get('via'):
            r = self._get_host(ctx, h['via'])
            if r['return'] > 0: return r
            if not self._here(r['host']):
                parent = r['host']
        devices = h.pop('usb_devices', None)
        if devices is None:
            devices, reason = self._usb_devices(ctx, parent, timeout)
            if devices is None:
                return self.cm.error(f'probe failed: {reason}')
        found = usb_found(devices, usb)
        if not found:
            return self.cm.error(f'USB device {usb_declared_text(usb)} is not connected to '
                                 + (h['via'] if h.get('via') else 'this machine'))
        if len(found) > 1 and usb.get('no_serial'):
            return self.cm.error(f'{len(found)} USB devices {usb_declared_text(usb)} are connected to '
                                 + (h['via'] if h.get('via') else 'this machine')
                                 + ': without a serial number the probe cannot tell which one this host is')

        d = found[0]
        state = {'probed_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
                 'probed_from': platform.node(),
                 'probed_via': h.get('via') or ''}
        for k in ('via_now', 'via_seen_at'):               # where a moving device was last seen survives a probe
            if (h.get('state') or {}).get(k):
                state[k] = h['state'][k]
        state['usb'] = {'vendor': d['vendor'], 'product': d['product'], 'serial': d['serial'], 'name': d['name']}
        if d.get('state'):
            state['usb']['state'] = d['state']          # found by the other ids of an also: entry
        state['repos'] = {}
        r = self.cm.utils.files.safe_write_file(os.path.join(h['path'], STATE_FILE), state, atomic=True,
                                                sort_keys=False, logger=self.logger)
        if r['return'] > 0: return r
        h['state'] = state
        return {'return': 0, 'state': state}

    def _probe_one(self, ctx, h, timeout, verbose):
        if h['type'] == 'ios':
            return self._probe_ios(ctx, h, timeout, verbose)
        if h['type'] == 'usb':
            return self._probe_usb(ctx, h, timeout)
        shell = self._shell(h).strip()
        if h['type'] == 'adb':
            name = 'probe-android.sh'
        elif shell in ('powershell', 'pwsh'):
            name = 'probe.ps1'
        else:
            name = 'probe.sh'
        script = os.path.join(self.path, 'files', name)
        if not os.path.isfile(script):
            return self.cm.error(f'probe script missing: {script}')

        r = self._cmd_stdin(ctx, h, script)
        if r['return'] > 0: return r

        rr = self._run_local(r['cmd'], capture=True, timeout=timeout, con=verbose, verbose=verbose)
        out = rr.get('stdout', '') or ''
        if rr.get('returncode', 1) != 0 and 'hostname=' not in out:
            err = (rr.get('stderr', '') or '').strip().splitlines()
            return self.cm.error(f'probe failed (exit code {rr.get("returncode")})' + (f': {err[-1]}' if err else ''))

        state = {'probed_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
                 'probed_from': platform.node()}
        for k in ('via_now', 'via_seen_at'):               # where a moving device was last seen survives a probe
            if (h.get('state') or {}).get(k):
                state[k] = h['state'][k]
        repos = {}
        for line in out.splitlines():
            line = line.strip()
            if line.startswith('repo|'):
                # repo|<folder>|git|<branch>|<commit>|<date>|<changed files>|<_cmr version>|<_cmr artifact>
                p = (line.split('|') + [''] * 9)[1:9]
                name = p[0]
                if not name: continue
                entry = {'kind': p[1] or 'copy'}
                if p[1] == 'git':
                    entry.update({'branch': p[2], 'commit': p[3], 'date': p[4]})
                    try: entry['changed_files'] = int(p[5])
                    except ValueError: pass
                if p[6]: entry['version'] = p[6]
                if p[7]: entry['artifact'] = p[7]
                repos[name] = entry
            elif '=' in line:
                k, _, v = line.partition('=')
                k = k.strip()
                v = v.strip()
                if k and v:
                    state[k] = v
        aops = self._aops_version(repos)
        if aops: state['aops_version'] = aops
        state['repos'] = repos

        if h.get('project'):
            self._project_status_all(ctx, [h])
            state['server'] = (h.get('project_status') or {}).get(h['project'], {})
        saved = self._read_yaml(os.path.join(h['path'], STATE_FILE))
        if h.get('project'):
            saved.setdefault('projects', {})[h['project']] = state
        else:
            projects = declared_project_states(saved, h.get('desc'))
            if projects: state['projects'] = projects
            if h['type'] == 'adb' and (h['desc'].get('access') or {}).get('wireless'):
                if saved.get('adb_connection'):
                    state['adb_connection'] = saved['adb_connection']
            saved = state
        r = self.cm.utils.files.safe_write_file(os.path.join(h['path'], STATE_FILE), saved, atomic=True,
                                                sort_keys=False, logger=self.logger)
        if r['return'] > 0: return r

        h['state'] = state
        return {'return': 0, 'state': state}

    ############################################################
    # sync / push
    ############################################################

    @staticmethod
    def _sync_repos_path(h, sync):
        """
        The folder of the host's repositories, and where it comes from:

        - 'declared': `sync: repos_path` of the host (or of the selected project);
        - 'probed': `<cmeta_home>/repos`, the home that cx reported there at the last probe (`cx --print-home`,
          or `cx --version` of an older cMeta; state.yaml) - whatever chose it on the host: CMETA_HOME, a virtual
          environment, a wrapper script;
        - 'declared home': `<cmeta: home>/repos` of the _desc.yaml, for a host that was never probed;
        - 'default': ~/CMETA/repos, when nothing is known (what every host got before 2026-10-12).

        Every host that synced repositories then declared its repos_path, so none of them changed.
        """
        declared = sync.get('repos_path')
        if declared:
            return str(declared), 'declared'

        for home, source in ((h.get('state') or {}).get('cmeta_home'), 'probed'), \
                            (((h.get('desc') or {}).get('cmeta') or {}).get('home'), 'declared home'):
            home = str(home or '').strip()
            if home:
                # A Windows home as rclone's sftp takes it (C:/Users/...), joined with "/" like a declared path
                return home.replace('\\', '/').rstrip('/') + '/repos', source

        return '~/CMETA/repos', 'default'

    def _local_repo_path(self, name):
        """This machine's folder of a repository a host syncs: where the repository of that alias is registered here
        (a home whose repositories are plugged from another drive - a dual-boot laptop's Linux plugs those of its Windows drive,
        2026-11-14), else <this machine's repos folder>/<name> as before."""
        r = self.cm.access({'category': 'repo,f4f792ab40c7498f', 'command': 'find', 'arg1': name, 'con': False})
        arts = (r.get('artifacts') or []) if r.get('return', 1) == 0 else []
        found = [a['path'] for a in arts if os.path.isdir(a.get('path') or '')
                 and (a.get('cmeta_ref_parts') or {}).get('artifact_alias', name) == name]
        return str(found[0]) if len(found) == 1 else str(self.cm.repos_path / name)

    def _sync_entries(self, h):
        """
        {name: {'method', 'local', 'remote', 'blacklist', 'workdir', 'artifacts'}} from the host's "sync:" block.
        An entry is a name, or {name: {method, local, remote, blacklist, workdir, artifacts}}. The local folder of a
        repository is its own `local`, else `<this machine's repos folder>/<name>` (a repository plugged from elsewhere
        names its folder); the remote folder is its own `remote`, else `<repos path>/<name>` (see _sync_repos_path).
        With `artifacts` (cRef patterns) only those artifacts travel: a partial repository (see _selection_rules).
        """
        sync = h['desc'].get('sync') or {}
        repos_path, source = self._sync_repos_path(h, sync)
        default = str(sync.get('default') or 'bisync')
        blacklist = sync.get('blacklist')
        if blacklist is None:
            blacklist = list(DEFAULT_BLACKLIST)
        workdir = sync.get('workdir')

        entries = {}
        for item in sync.get('repos') or []:
            if isinstance(item, dict):
                name, opts = next(iter(item.items()))
                opts = opts or {}
            else:
                name, opts = str(item), {}
            method = str(opts.get('method') or default)
            bl = list(blacklist) + self._csv(opts.get('blacklist'))
            entries[name] = {
                'method': method,
                'local': str(os.path.expanduser(os.path.expandvars(str(opts['local'])))) if opts.get('local') else self._local_repo_path(name),
                'remote': str(opts.get('remote') or (repos_path.rstrip('/') + '/' + name)),
                'blacklist': bl,
                'workdir': opts.get('workdir', workdir),
                'repos_path': repos_path,           # where the repositories of the host are, and why
                'repos_path_from': source,
                'artifacts': self._patterns(opts.get('artifacts')),
            }
        return entries

    @staticmethod
    def _patterns(value):
        """The artifacts of a partial repository: a list, or one string with ";" between the patterns (a cRef holds commas)."""
        if not value:
            return []
        items = value if isinstance(value, (list, tuple)) else str(value).split(';')
        return [str(x).strip().replace('\\', '/') for x in items if str(x).strip()]

    @staticmethod
    def _glob(text, wildcards=False):
        """A path part as part of an rclone rule: its glob characters escaped (with wildcards, * and ? stay wildcards)
        and a comma as "?" (rclone-to-ssh splits its whitelist at commas)."""
        out = GLOB_CHARS.sub(r'\\\1', str(text))
        out = re.sub(r'\*+', '*', out) if wildcards else out.replace('*', '\\*').replace('?', '\\?')
        return out.replace(',', '?')

    def _shard_globs(self, alias, slices):
        """The shard folders above an artifact pattern, as the engine names them (shard_name: the alias's first
        characters in lower case): literal where the pattern's literal start covers the slice, else that start and "*"."""
        if not slices:
            return []
        literal = re.match(r'[^*?]*', alias).group(0)
        r = self.cm.utils.files.shard_name(literal, slices)
        full = r.get('parts', [])[:-1] if r.get('return', 1) == 0 else []
        out, start = [], 0
        for i, length in enumerate(slices):
            end = start + int(length)
            if end <= len(literal) and i < len(full):
                out.append(self._glob(full[i]))
            else:
                part = literal[start:end].lower().replace(' ', '_') if start < len(literal) else ''
                out.append(self._glob(part) + '*')
            start = end
        return out

    def _repo_desc(self, local):
        """The _cmr.yaml of a local repository (an empty dict when unreadable)."""
        rd = self.cm.utils.files.safe_read_yaml_or_json(os.path.join(local, '_cmr'))
        data = rd.get('data') if rd.get('return', 1) == 0 else None
        return data if isinstance(data, dict) else {}

    def _selection_rules(self, local, patterns):
        """
        The anchored rclone whitelist of a partial repository from its artifact patterns,
        "<category>::<artifact>[/<path inside>]" - cRefs whose aliases compare without case, with * and ? as wildcards:

            my.project::cMeta/!AI       that artifact's !AI folder, and its _cmeta and _desc
            my.project::cmeta-aops      the whole artifact (it must exist here)
            work::2026*                 every artifact of the category whose alias starts with 2026 - a folder glob
                                        through the category's shard folders, so an artifact made later on either
                                        side is in it and the rules do not change between runs

        The repository's _cmr.yaml and the definitions of the categories it holds itself come along (the copy is a
        repository the host's cMeta can index). -> {'rules': [...]}
        """
        rules = ['/_cmr.yaml']
        desc = self._repo_desc(local)
        repo_slices = {str(k): v for k, v in (desc.get('sharding_slices') or {}).items()}
        repo_uid = str(desc.get('artifact') or '').split(',')[-1].strip()

        def ours(a):
            """An artifact of this repository, by its repository's UID: a repository nested in this folder (the engine's
            internal repository inside a source tree) is another repository."""
            uid = str((a.get('cmeta_ref_parts') or {}).get('repo_uid') or '')
            return uid == repo_uid if (uid and repo_uid) else self.cm.utils.files.is_path_within(local, a['path'])

        def add(rule):
            if rule not in rules:
                rules.append(rule)

        def found(category, name):
            r = self.cm.access({'category': category, 'command': 'find', 'arg1': name, 'con': False})
            return (r.get('artifacts') or []) if r.get('return', 1) == 0 else []

        for pattern in patterns:
            if '::' not in pattern:
                return self.cm.error(f'"{pattern}": an artifact pattern is <category>::<artifact>[/<path inside>]')
            cat_part, rest = pattern.split('::', 1)
            art_part, _, inside = rest.partition('/')
            cat_part, art_part, inside = UID_SUFFIX.sub('', cat_part.strip()), art_part.strip(), inside.strip('/')
            wild = any(c in art_part for c in '*?')

            # the category, or every category folder of the repository a wildcard matches
            if any(c in cat_part for c in '*?'):
                names = sorted(d for d in os.listdir(local) if os.path.isdir(os.path.join(local, d)) and d != 'category'
                               and not d.startswith(('.', '_')) and fnmatch.fnmatch(d.lower(), cat_part.lower()))
            else:
                names = [cat_part]
            cats = [a[0] for a in (found(self.cmeta['uses_categories'].get('category', 'category,dd9ea50e7f76467f'), n) for n in names) if len(a) == 1]
            if not cats:
                return self.cm.error(f'"{pattern}": no category "{cat_part}" (in {local})')

            for cat in cats:
                parts = cat['cmeta_ref_parts']
                cat_alias, cat_uid = parts['artifact_alias'], parts['artifact_uid']
                if ours(cat):
                    add('/' + os.path.relpath(cat['path'], local).replace(os.sep, '/') + '/')

                if wild:
                    slices = repo_slices.get(cat_uid) or (cat.get('cmeta') or {}).get('sharding_slices')
                    base = '/' + '/'.join([self._glob(cat_alias)] + self._shard_globs(UID_SUFFIX.sub('', art_part), slices) +
                                          [self._glob(UID_SUFFIX.sub('', art_part), wildcards=True)])
                else:
                    arts = [a for a in found(f'{cat_alias},{cat_uid}', art_part) if ours(a)]
                    if not arts:
                        if len(cats) == 1:
                            return self.cm.error(f'"{pattern}": no artifact "{art_part}" of {cat_alias} in {local}')
                        continue
                    base = '/' + '/'.join(self._glob(p) for p in os.path.relpath(arts[0]['path'], local).split(os.sep))

                if not inside:
                    add(base + '/')
                    continue
                add(base + '/_cmeta.*')
                add(base + '/_desc.*')
                inner = '/'.join(self._glob(p) for p in inside.split('/'))
                is_file = not wild and os.path.isfile(os.path.join(local, *base.strip('/').split('/'), *inside.split('/')))
                add(base + '/' + inner + ('' if is_file else '/'))

        return {'return': 0, 'rules': rules}

    def _selection_file(self, h, name, entry):
        """The rules of the last bisync of a partial repository, beside rclone's listings of that host."""
        return os.path.join(self._bisync_workdir(h, entry), f'cmeta-selection-{name}.txt')

    def _long_names_file(self, h, name, entry):
        """The files of a pair whose names the host cannot hold (one path per line), beside rclone's listings."""
        return os.path.join(self._bisync_workdir(h, entry), f'cmeta-long-names-{name}.txt')

    def _long_names(self, h, name, entry):
        """The remembered files of a pair whose names the host cannot hold - those still here and still too long (a
        file renamed shorter syncs again)."""
        try:
            with open(self._long_names_file(h, name, entry), encoding='utf-8') as f:
                lines = [l.rstrip('\r\n') for l in f if l.strip()]
        except OSError:
            return []
        windows = self._shell(h).strip() in ('powershell', 'pwsh')
        return [l for l in lines if self._name_too_long(l, windows)
                and os.path.exists(os.path.join(entry['local'], *l.split('/')))]

    def _remember_long_names(self, h, name, entry, names):
        path = self._long_names_file(h, name, entry)
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8', newline='\n') as f:
                f.write(''.join(n + '\n' for n in sorted(set(names))))
        except OSError:
            pass                                  # then found again by the next run

    @staticmethod
    def _name_too_long(rel, windows=False):
        """Whether a part of a path is longer than a filesystem holds: 255 bytes of UTF-8 (POSIX), 255 UTF-16 units
        (NTFS, windows)."""
        for part in str(rel).split('/'):
            size = len(part.encode('utf-16-le')) // 2 if windows else len(part.encode('utf-8'))
            if size > NAME_MAX:
                return True
        return False

    @staticmethod
    def _sftp_path(path):
        """A remote path as sftp takes it: a path without a leading / starts at the login's home there, and "~" is
        not expanded - "~/CMETA/repos" (the default of a host never probed) became a folder named "~" in the home
        (the first cloud VM, 2026-11-29). So ~/x is x, and ~ alone is the home itself."""
        path = str(path)
        if path == '~':
            return ''
        return path[2:].lstrip('/') if path.startswith('~/') else path

    @staticmethod
    def _sh_path(path):
        """A remote path for a POSIX shell: quoted, a leading ~/ kept as the home."""
        path = str(path)
        return '"$HOME"/' + shlex.quote(path[2:]) if path.startswith('~/') else shlex.quote(path)

    def _index_on_host(self, ctx, h, name, remote, con, verbose):
        """
        After files of a repository arrived on a host: that repository rescanned there ("cx repo reindex"), plugged
        when the host does not know it yet (a first push or sync), else the whole index rebuilt (a cMeta older than
        0.34.0). -> {'cmd', 'returncode', 'seconds'}
        """
        if self._shell(h).strip() in ('powershell', 'pwsh'):
            path = str(remote).replace("'", "''")
            cmd = (f"cx repo reindex {name} -q; if ($LASTEXITCODE -ne 0) {{ cx repo plug '{path}' -q }}; "
                   f"if ($LASTEXITCODE -ne 0) {{ cx --reindex }}")
        else:
            cmd = f'cx repo reindex {shlex.quote(name)} -q || cx repo plug {self._sh_path(remote)} -q || cx --reindex'
        r = self._cmd_run(ctx, h, cmd)
        if self.cm.catch_error(r): return r
        t0 = time.monotonic()
        rr = self._run_local(r['cmd'], capture=not verbose, con=con, verbose=verbose, timeout=300)
        out = {'return': 0, 'cmd': cmd, 'returncode': rr.get('returncode'), 'seconds': round(time.monotonic() - t0, 1)}
        if con:
            if rr.get('returncode', 0) == 0:
                print(f'INDEX ({h["alias"]}): {cmd} - ok ({out["seconds"]:.1f}s)')

                # what the host's own engine said of one UID in two folders (shown already in a verbose run)
                for line in str(rr.get('stdout') or '').splitlines():
                    if line.startswith('cMeta warning:') and ('in two folders' in line or 'left out of the index' in line):
                        print(f'  ({h["alias"]}) {line}')
            else:
                print(f'WARNING: "{cmd}" on {h["alias"]} returned {rr.get("returncode")} - run it there by hand')
        return out

    def _write_partial_note(self, ctx, h, name, remote, patterns, rules, how, verbose):
        """PARTIAL.md at the root of the host's copy of a partial repository: what it holds, from where, since when.
        Outside the rules, so a bisync never brings it back."""
        now = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
        lines = [f'# A partial copy of the repository {name}', '',
                 'This folder holds only the artifacts selected below. The rest of the repository stays on the machine it',
                 f'comes from, which writes this file at every "cx host {how}".', '',
                 '| | |', '|---|---|',
                 f'| from | {socket.gethostname()} (`cx host {how}`) |',
                 f'| written | {now} |', '',
                 '## The selection', '', '`artifacts:` of the sync entry of this host, or `--artifacts` of a push:', '']
        lines += [f'- `{p}`' for p in patterns]
        lines += ['', '## The rclone rules it gives', '', '```'] + rules + ['```', '',
                  'An artifact made here outside these rules does not travel back. A file of the selection changed on both',
                  'machines between two runs of a bisync comes back as two copies, `<name>.conflict1` and `<name>.conflict2`',
                  '(run-ai merges its own records and lists the others for the agent). This file is not synced.', '']
        folder = tempfile.mkdtemp(prefix='cmeta-partial-')
        try:
            path = os.path.join(folder, PARTIAL_NOTE)
            with open(path, 'w', encoding='utf-8', newline='\n') as f:
                f.write('\n'.join(lines))
            return self._rclone(ctx, h, 'copyto', path, str(remote).rstrip('/') + '/' + PARTIAL_NOTE, con=False, verbose=verbose)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _bisync_workdir(self, h, entry):
        """Where rclone keeps the bisync listings and lock of this host: declared, or bisync-<alias>."""
        wd = entry.get('workdir')
        if wd:
            return os.path.expandvars(os.path.expanduser(str(wd)))
        if os.name == 'nt' and os.environ.get('LOCALAPPDATA'):
            base = os.path.join(os.environ['LOCALAPPDATA'], 'rclone')
        else:
            base = os.path.join(os.environ.get('XDG_CACHE_HOME') or os.path.join(os.path.expanduser('~'), '.cache'), 'rclone')
        return os.path.join(base, 'bisync-' + h['alias'])

    def _sync_repo(self, ctx, h, name, entry, resync, resync_mode, unlock, dry_run, con, verbose, backup=False,
                   force=False, capture=False, exclude=None, transfers=None, progress=False, rules_first=None):
        """One run of the declared method; force: rclone's --force past its delete guard (bisync); capture: rclone's
        output kept in the result ('output') for the verdicts, with -v so that what moved can be counted; exclude:
        filter patterns of files left out of this bisync run (the files another process holds, _exclude_rule)."""
        method = entry['method']
        if method not in SYNC_METHODS:
            return self.cm.error(f'{name}: unknown sync method "{method}" (one of {", ".join(SYNC_METHODS)})')

        if method == 'none':
            if con: print(f'--- {name}: method none, skipped')
            return {'return': 0}

        if con:
            print('')
            print(f'--- {name}: {method}' + (' --resync' if resync and method == 'bisync' else ''))

        if method == 'git':
            remote = entry['remote']
            cmd = (f'git -C "{remote}" fetch --dry-run && git -C "{remote}" status -sb' if dry_run
                   else f'git -C "{remote}" pull --ff-only')
            r = self._cmd_run(ctx, h, cmd)
            if r['return'] > 0: return r
            rr = self._run_local(r['cmd'], capture=capture, con=con, verbose=verbose)
            text = (rr.get('stdout') or '') + (rr.get('stderr') or '') if capture else ''
            if rr.get('returncode', 1) != 0:
                tail = [l.strip() for l in text.splitlines() if l.strip()][-2:]
                rx = self.cm.error(f'git on {h["alias"]} returned {rr.get("returncode")}' + (': ' + ' | '.join(tail) if tail else ''))
                rx['output'] = text
                return rx
            if not dry_run:
                self._index_after_sync(ctx, h, name, entry, method, con, verbose)
            m = re.search(r'Updating ([0-9a-f]+)\.\.([0-9a-f]+)', text)
            what = f'pulled {m.group(1)}..{m.group(2)}' if m else ('already up to date' if 'Already up to date' in text else ('pulled' if capture else ''))
            return {'return': 0, 'output': text, 'git': what}

        local = entry['local']
        if not os.path.isdir(local):
            return self.cm.error(f'local repository not found: {local}')

        # a repository of secrets never travels with a sync: the secrets a host needs go there once, by name
        if self._repo_desc(local).get('secrets'):
            return self.cm.error(f'{name} holds secrets (secrets: true in its _cmr.yaml) and is never synced - push the ones '
                                 f'{h["alias"]} needs: cx host push {h["alias"]} {name} --artifacts="secret::<alias>;..." --secrets')

        n = int(transfers or DEFAULT_TRANSFERS)
        extra = [f'--transfers={n}', f'--checkers={max(n, DEFAULT_TRANSFERS)}']
        if dry_run: extra.append('--dry-run')
        if capture: extra.append('-v')                  # the per-file lines, counted after the run (never shown live)
        if force and method == 'bisync': extra.append('--force')

        # --backup: what this run overwrites or deletes is kept in the result artifact sync-backup--<repository> of each
        # side's local repository - an artifact the index knows ("cx result ls") - under <the other side>/<run id>/;
        # rclone makes the run folder only when a file goes there, and the host's copy of the artifact gets its
        # _cmeta after the run (_backup_mark_remote), so the host's index can know it too
        dirs = None
        if backup:
            r = self._backup_dirs(h, name, entry)
            if r['return'] > 0: return r
            dirs = r
            if method == 'copy':
                extra += ['--backup-dir', ':sftp:' + self._sftp_path(dirs['remote'])]
            else:
                extra += ['--backup-dir1', dirs['local'], '--backup-dir2', ':sftp:' + self._sftp_path(dirs['remote'])]
            if con:
                where = f'{dirs["here"]}/{dirs["run_id"]}/ of result::local:{dirs["artifact"]} on {h["alias"]}'
                if method != 'copy':
                    where = f'{h["alias"]}/{dirs["run_id"]}/ of result::local:{dirs["artifact"]} here, and ' + where
                print(f'    --backup: what this run overwrites or deletes goes to {where}')

        # a partial repository: only the artifacts its patterns select, the aliases compared without case as cMeta does
        rules = []
        if entry.get('artifacts'):
            r = self._selection_rules(local, entry['artifacts'])
            if r['return'] > 0: return r
            rules = r['rules']
            extra.append('--ignore-case')
            if con:
                print(f'    a partial repository: {len(entry["artifacts"])} artifact pattern(s) -> {len(rules)} rule(s); '
                      f'{PARTIAL_NOTE} there says which')

        if method == 'copy':
            r = self._rclone(ctx, h, 'copy', local, entry['remote'], whitelist=rules, blacklist=entry['blacklist'],
                             extra=extra, con=con, verbose=verbose, capture=capture, progress=progress, label=name)
            if r['return'] > 0: return r
            if dirs and not dry_run:
                self._backup_mark_remote(ctx, h, dirs, con, verbose)
            if dry_run: return r
            if not rules:
                self._index_after_sync(ctx, h, name, entry, method, con, verbose)
                return r
            return self._after_partial(ctx, h, name, entry, rules, 'sync', con, verbose)

        # bisync: rclone's listings hold only what the rules let through, so a run with other rules than the last one
        # would read the difference as deletions - it needs --resync
        selection = self._selection_file(h, name, entry) if rules else ''
        if rules and not resync:
            try:
                with open(selection, encoding='utf-8') as f:
                    last = f.read()
            except OSError:
                last = None
            if last != '\n'.join(rules) + '\n':
                return self.cm.error(f'{name}: the selection of artifacts ' + ('changed since the last sync' if last is not None else
                                     'has not been synced with these rules yet') + ' - run once with --resync (--resync_mode=path1: '
                                     'this machine wins where both sides have a file)')
        if resync:
            mode = str(resync_mode or 'newer')
            if mode not in ('newer', 'older', 'path1', 'path2', 'larger', 'smaller'):
                return self.cm.error(f'unknown --resync_mode "{mode}" (newer | older | path1 | path2 | larger | smaller)')
            extra += ['--resync-mode', mode]
        r = self._rclone(ctx, h, 'resync' if resync else 'bisync', local, entry['remote'], whitelist=rules,
                         blacklist=list(entry['blacklist']) + list(exclude or []), extra=extra, con=con, verbose=verbose,
                         workdir=self._bisync_workdir(h, entry), unlock=unlock, capture=capture, progress=progress,
                         label=name, rules_first=rules_first)
        if r['return'] > 0: return r
        if not dry_run and not resync:
            # the folders this run emptied that stay on a side with files the sync leaves out: moved aside there; a
            # captured run without rclone's "Queue delete" deleted nothing, so only the folders left last time are seen
            said = r.get('output') if capture else None
            try:
                r['leftovers'] = self._sync_leftovers_after(ctx, h, name, entry, rules, dirs,
                                                            None if said is None else 'Queue delete' in said, con, verbose)
            except Exception as e:              # a courtesy after a good run: never the sync's failure
                if con: print(f'    WARNING: the folders this run left behind were not looked at: {e}')
                r['leftovers'] = [f'the folders this run left behind were not looked at: {e}']
        if dirs and not dry_run:
            self._backup_mark_remote(ctx, h, dirs, con, verbose)
        if dry_run: return r
        if not rules:
            self._index_after_sync(ctx, h, name, entry, method, con, verbose)
            return r
        os.makedirs(os.path.dirname(selection), exist_ok=True)
        with open(selection, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(rules) + '\n')
        rr = self._after_partial(ctx, h, name, entry, rules, 'sync', con, verbose)
        if rr.get('return', 0) > 0: return rr
        self._index_after_sync(ctx, h, name, entry, method, con, verbose, on_host=False)
        return r

    @staticmethod
    def _backup_remote(name, entry, run_id):
        """The host's side of a run's backup: (this machine's name there, the artifact sync-backup--<repository> of the
        host's local repository, the run's folder in it - <this machine>/<run id>)."""
        here = re.sub(r'[^A-Za-z0-9_.-]', '-', socket.gethostname()).strip('-.') or 'orchestrator'
        artifact = '/'.join([entry['remote'].rstrip('/').rsplit('/', 1)[0], 'local', 'result', f'sync-backup--{name}'])
        return here, artifact, '/'.join([artifact, here, run_id])

    def _backup_dirs(self, h, name, entry, run_id=None):
        """
        Where a --backup run keeps what it overwrites or deletes: the result artifact sync-backup--<repository> of
        this machine's local repository (made now, under <host alias>/<run id>/) and the same artifact of the host's
        local repository (under <this machine>/<run id>/): {'artifact', 'run_id', 'here', 'local', 'remote',
        'remote_artifact', 'cmeta_file'}. run_id: of a run that put files there already (the folders it left behind).
        """
        alias = f'sync-backup--{name}'
        r = self.cm.access({'category': self.cmeta['uses_categories'].get('result', 'result,6567e4df4d04488a'), 'command': 'get',
                            'arg1': f'local:{alias}', 'meta': {'permanent': True, 'tags': ['sync-backup'], 'repository': name},
                            'con': False})
        if r['return'] > 0: return r
        path = r['artifact']['path']
        run_id = run_id or datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
        here, remote_artifact, remote_run = self._backup_remote(name, entry, run_id)
        cmeta_file = next((os.path.join(path, n) for n in ('_cmeta.yaml', '_cmeta.json') if os.path.isfile(os.path.join(path, n))), '')
        return {'return': 0, 'artifact': alias, 'run_id': run_id, 'here': here, 'local': os.path.join(path, h['alias'], run_id),
                'remote': remote_run, 'remote_artifact': remote_artifact, 'cmeta_file': cmeta_file}

    def _backup_mark_remote(self, ctx, h, dirs, con, verbose):
        """
        After a --backup run: when files went to the host's backup folder and the artifact there has no _cmeta yet,
        it gets the local one's copy and the host's local repository is reindexed, so "cx result ls" shows it there.
        Nothing to do when nothing was backed up. A host without a POSIX shell is left as it is.
        """
        if not dirs.get('cmeta_file'):
            return {'return': 0}
        mark = dirs['remote_artifact'] + '/' + os.path.basename(dirs['cmeta_file'])
        r = self._cmd_run(ctx, h, f'test -d {shlex.quote(dirs["remote"])} && test ! -e {shlex.quote(mark)}')
        if r['return'] > 0:
            return {'return': 0}
        rr = self._run_local(r['cmd'], capture=True, con=False, verbose=verbose)
        if rr.get('returncode') != 0:
            return {'return': 0}
        r = self._rclone(ctx, h, 'copyto', dirs['cmeta_file'], mark, con=con, verbose=verbose)
        if r['return'] > 0:
            if con:
                print(f'WARNING: the backup artifact of {h["alias"]} got no _cmeta: {r.get("error")}')
            return {'return': 0}
        return self._index_on_host(ctx, h, 'local', dirs['remote_artifact'].rsplit('/result/', 1)[0], con, verbose)

    def _sync_changed_meta(self, h, entry, side):
        """
        The meta files (an artifact's _cmeta.*, the repository's _cmr.*) that the two-way sync just run changed on
        one side (1 = this machine, 2 = the host), from rclone's listings of that side before and after the run
        (<workdir>/<pair>.path<side>.lst-old and .lst): a sync that moved no meta file needs no reindex on that
        side. -> a list of paths (relative to the repository, "/"), or None when the listings cannot be read (a
        first sync, a resync).
        """
        workdir = self._bisync_workdir(h, entry)
        prefix = self._bisync_pair_prefix(entry)
        suffix = f'.path{side}.lst'
        files = [f for f in os.listdir(workdir) if f.startswith(prefix) and f.endswith(suffix)] if os.path.isdir(workdir) else []
        if len(files) != 1 or not os.path.isfile(os.path.join(workdir, files[0] + '-old')):
            return None
        try:
            with open(os.path.join(workdir, files[0]), encoding='utf-8', errors='replace') as f:
                new = set(f.read().splitlines())
            with open(os.path.join(workdir, files[0] + '-old'), encoding='utf-8', errors='replace') as f:
                old = set(f.read().splitlines())
        except OSError:
            return None
        changed = []
        for line in sorted(new ^ old):
            m = re.search(r'"(.*)"$', line)
            if m and not line.startswith('#') and os.path.basename(m.group(1)).startswith(('_cmeta.', '_cmr.')):
                if m.group(1) not in changed: changed.append(m.group(1))
        return changed

    def _bisync_base(self, h, entry):
        """The listings of the pair's last good run - what both sides held then, the base of the next one:
        {1: <...path1.lst>, 2: <...path2.lst>}, or {} when one is missing (a new pair, or an abort renamed them to
        .lst-err: _listings_back puts those back)."""
        workdir, prefix = self._bisync_workdir(h, entry), self._bisync_pair_prefix(entry)
        try:
            names = os.listdir(workdir)
        except OSError:
            return {}
        out = {}
        for side in (1, 2):
            found = [f for f in names if f.startswith(prefix) and f.endswith(f'.path{side}.lst')]
            if len(found) != 1:
                return {}
            out[side] = os.path.join(workdir, found[0])
        return out

    @staticmethod
    def _bisync_pair_prefix(entry):
        """How rclone's names of a pair's files in its bisync workdir begin: this machine's path with its separators,
        colon, blanks, ? and * as "_", then ".." (the host's path follows)."""
        return re.sub(r'[\s\\/:?*]', '_', str(entry['local']).strip('\\/')) + '..'

    def _bisync_listings(self, h, entry, workdir=None):
        """The listings of a pair after a run: {1: (.path1.lst, .path1.lst-old), 2: (...), 'base': their path before
        ".path1.lst"} - this host's pair of the entry's repository (its names begin with this machine's path), or, with
        workdir, the one pair of that folder (a named sync's) - None when there is not exactly one such pair, or a
        listing is missing (a first sync)."""
        prefix = '' if workdir else self._bisync_pair_prefix(entry)
        workdir = workdir or self._bisync_workdir(h, entry)
        try:
            names = set(os.listdir(workdir))
        except OSError:
            return None
        out = {}
        for side in (1, 2):
            found = [f for f in names if f.startswith(prefix) and f.endswith(f'.path{side}.lst')]
            if len(found) != 1 or found[0] + '-old' not in names:
                return None
            out[side] = (os.path.join(workdir, found[0]), os.path.join(workdir, found[0] + '-old'))
        out['base'] = out[1][0][:-len('.path1.lst')]
        return out

    @staticmethod
    def _listing_names(path):
        """The names in one of rclone's bisync listings, relative to the root ("/")."""
        names = set()
        with open(path, encoding='utf-8', errors='replace') as f:
            for line in f:
                m = None if line.startswith('#') else re.search(r'"(.*)"\s*$', line)
                if m:
                    names.add(_go_unquote(m.group(1)))
        return names

    @staticmethod
    def _emptied_dirs(old, new):
        """The folders a run emptied, every level of them: a folder of a name the listings held before the run (old)
        and of none they hold after it (new). Never the root."""
        alive = set()
        for name in new:
            parts = name.split('/')
            for i in range(1, len(parts)):
                alive.add('/'.join(parts[:i]))
        out = set()
        for name in old - new:
            parts = name.split('/')
            for i in range(1, len(parts)):
                d = '/'.join(parts[:i])
                if d not in alive:
                    out.add(d)
        return out

    def _leftovers_both(self, ctx, found, sides, patterns, ignore_case, deleted, partial, con, verbose):
        """
        The step after a two-way run, for both kinds of sync (cx host sync; the named syncs of task::sync, through
        sync_leftovers): the folders the run emptied of every file it carries - from its listings before and after (found,
        _bisync_listings), unless it deleted nothing (deleted: False) - and those a recent change kept last time
        (LEFTOVERS_STATE beside the listings), looked at on each side by _sync_leftovers: here in this process, on a host
        by its Python. sides: {1: Path1's, 2: Path2's}, each {'where' (its name for a person), 'host' (None: this
        machine, else the host as _select gives it), 'root' (the folder there), 'dest' (where its folders go: a path, or
        a function giving it - called only when files are to go)}. partial: the root holds more than the sync selects.
        -> (the notes for the verdict, {side: True when files went to its dest})
        """
        state = found['base'] + LEFTOVERS_STATE
        try:
            with open(state, encoding='utf-8') as f:
                pending = json.load(f)
        except (OSError, ValueError):
            pending = {}
        emptied = set()
        if deleted is not False:
            try:
                emptied = self._emptied_dirs(self._listing_names(found[1][1]) | self._listing_names(found[2][1]),
                                             self._listing_names(found[1][0]) | self._listing_names(found[2][0]))
            except OSError:
                emptied = set()
        dirs = {s: sorted(emptied | set(pending.get(str(s)) or [])) for s in (1, 2)}
        common = {'patterns': list(patterns or []), 'areas': _blacklist_areas(patterns), 'ignore_case': bool(ignore_case),
                  'quiet': LEFTOVERS_QUIET}
        notes, went, left = [], {}, {}
        for s in (1, 2):
            if not dirs[s]:
                continue
            side = sides[s]
            p = dict(common, root=side['root'], dirs=dirs[s])
            if side.get('host') is None:
                # here: looked at first, and the folder for the files (the sync-backup artifact) made only when they go
                res = _sync_leftovers(dict(p, dry=True))
                if res['moved']:
                    dest = ''
                    if any(m['files'] for m in res['moved']):
                        dest = side['dest']() if callable(side['dest']) else side['dest']
                    res = _sync_leftovers(dict(p, dest=dest))
            else:
                dest = side['dest']() if callable(side['dest']) else side['dest']
                res = self._sync_leftovers_on_host(ctx, side['host'], dict(p, dest=dest), verbose)
            notes += self._leftovers_report(side['where'], res, partial, con)
            left[str(s)] = dirs[s] if res.get('error') else (res.get('pending') or [])
            went[s] = any(m.get('to') for m in res.get('moved') or [])
        left = {k: v for k, v in left.items() if v}
        try:
            if left:
                with open(state, 'w', encoding='utf-8', newline='\n') as f:
                    json.dump(left, f, indent=1)
            elif os.path.isfile(state):
                os.remove(state)
        except OSError:
            pass
        return notes, went

    def _sync_leftovers_after(self, ctx, h, name, entry, rules, backup_dirs, deleted, con, verbose):
        """
        After a two-way run of cx host sync: the folders it left behind (_leftovers_both) moved aside into the run's
        folder of the sync-backup artifact of each side - with --backup the folder of what the run deleted; the artifact
        here made only when files go to it, the one on the host given its _cmeta after files went there. -> the notes.
        """
        found = self._bisync_listings(h, entry)
        if not found:
            return []
        run_id = (backup_dirs or {}).get('run_id') or datetime.datetime.now().strftime('%Y%m%d-%H%M%S')

        def dest_here():
            bd = backup_dirs or self._backup_dirs(h, name, entry, run_id=run_id)
            return bd.get('local', '') if bd.get('return', 0) == 0 else ''

        sides = {1: {'where': 'this machine', 'host': None, 'root': entry['local'], 'dest': dest_here},
                 2: {'where': h['alias'], 'host': h, 'root': entry['remote'],
                     'dest': backup_dirs['remote'] if backup_dirs else self._backup_remote(name, entry, run_id)[2]}}
        notes, went = self._leftovers_both(ctx, found, sides, entry.get('blacklist'), bool(rules), deleted, bool(rules),
                                           con, verbose)
        if went.get(2) and not backup_dirs:         # (with --backup the caller marks it, after the run)
            bd = self._backup_dirs(h, name, entry, run_id=run_id)
            if bd.get('return', 0) == 0:
                self._backup_mark_remote(ctx, h, bd, con, verbose)
        return notes

    def _sync_leftovers_on_host(self, ctx, h, params, verbose):
        """_sync_leftovers run by the host's Python - its own source and the parameters sent in a script -> its result,
        or {'error': ...}."""
        code = (_host_source(_sync_leftovers) + '\n\nimport json\n'
                f'print({LEFTOVERS_MARK!r} + json.dumps(_sync_leftovers(json.loads({json.dumps(params)!r}))))\n')
        powershell = self._shell(h).strip() in ('powershell', 'pwsh')
        if powershell:
            # the Python cMeta runs on there ("cMeta python path" of cx --version, as the probe reads it: "python" can be
            # the Store's stub - a Windows host, 2026-11-12), else the py launcher; the code into a file there and run (a
            # "python -c" line of a sync that emptied many folders could pass Windows' 32 KB limit of a command line) -
            # the code is ASCII, no line of it starts with '@
            script = ("$py = ((& cx --version 2>$null) | Where-Object { $_ -match 'cMeta python path' } | "
                      "Select-Object -First 1) -replace '^[^:]*:\\s*', ''\n"
                      "$pa = @()\n"
                      "if (-not ($py -and (Test-Path -LiteralPath $py))) { if (Get-Command py -ErrorAction SilentlyContinue) "
                      "{ $py = 'py'; $pa = @('-3') } else { $py = 'python' } }\n"
                      "$f = [IO.Path]::Combine([IO.Path]::GetTempPath(), 'cmeta-sync-leftovers-' + [guid]::NewGuid() + '.py')\n"
                      "[IO.File]::WriteAllText($f, @'\n" + code + "'@)\n"
                      "& $py @pa $f; $rc = $LASTEXITCODE; Remove-Item -Force $f; exit $rc\n")
        else:
            # python3, else the Python cMeta runs on there
            script = ("P=$(command -v python3 2>/dev/null)\n"
                      "[ -n \"$P\" ] || P=$(cx --version 2>/dev/null | grep -m1 'cMeta python path' | sed 's/^[^:]*: *//')\n"
                      "\"${P:-python}\" - <<'CMETA_SYNC_LEFTOVERS'\n" + code + 'CMETA_SYNC_LEFTOVERS\n')
        r = self._temp_script(script, suffix='.ps1' if powershell else '.sh')
        if r['return'] == 0:
            r = self._cmd_stdin(ctx, h, r['path'])
        if r['return'] > 0:
            return {'error': str(r.get('error'))}
        rr = self._run_local(r['cmd'], capture=True, timeout=300, con=False, verbose=verbose)
        for line in (rr.get('stdout') or '').splitlines():
            if line.startswith(LEFTOVERS_MARK):
                try:
                    return json.loads(line[len(LEFTOVERS_MARK):])
                except ValueError:
                    break
        said = [l.strip() for l in ((rr.get('stdout') or '') + '\n' + (rr.get('stderr') or '')).splitlines() if l.strip()]
        return {'error': f'its Python returned {rr.get("returncode")}' + (': ' + said[-1][:200] if said else '')}

    @staticmethod
    def _leftovers_report(where, res, partial, con):
        """What _sync_leftovers did on one side, shown (con) -> the notes of the verdict. A folder kept because it holds a
        file the sync carries is shown only for a whole repository (a partial one holds the rest of it here)."""
        if res.get('error'):
            if con: print(f'    WARNING: the folders this run emptied were not looked at on {where}: {res["error"]}')
            return [f'the folders this run emptied were not looked at on {where}']
        notes, moved, recent, failed = [], [], [], []
        for m in res.get('moved') or []:
            moved.append(m['dir'])
            if con:
                if m['files']:
                    what = (f'{m["files"]} file(s) the sync leaves out ({", ".join(m["sample"])}'
                            + (', ...' if m['files'] > len(m['sample']) else '') + f'; {_size_text(m["bytes"])})')
                else:
                    what = 'empty folders only'
                print(f'    LEFTOVERS ({where}): {m["dir"]}/ - no file the sync carries is left in it, only {what}: '
                      + (f'moved to {m["to"]}' if m.get('to') else 'removed' if not m['files'] else 'to be moved aside'))
        for k in res.get('kept') or []:
            if k['why'] == 'recent':
                recent.append(k['dir'])
                if con: print(f'    LEFTOVERS ({where}): {k["dir"]}/ - no file the sync carries is left in it, but {k["file"]} '
                              f'changed in the last {LEFTOVERS_QUIET // 60} minutes (a program may be at work there): '
                              f'looked at again by the next sync')
            elif k['why'] == 'error':
                failed.append(k['dir'])
                if con: print(f'    WARNING: LEFTOVERS ({where}): {k["dir"]}/ was left as it is: {k["file"]}')
            elif k['why'] == 'artifact':
                if con: print(f'    LEFTOVERS ({where}): {k["dir"]}/ - no file the sync carries is left in it, but it holds '
                              f'{k["file"]}, a cMeta artifact the sync leaves out: left as it is')
            elif not partial and con:
                print(f'    LEFTOVERS ({where}): {k["dir"]}/ - emptied by this run, but it holds {k["file"]}, which this '
                      f'sync does not list: left as it is')
        if moved:
            notes.append(f'{len(moved)} folder(s) left behind with only files the sync leaves out, moved aside on {where}: '
                         + ', '.join(moved[:2]) + (' ...' if len(moved) > 2 else ''))
        if recent:
            notes.append(f'{len(recent)} folder(s) left behind on {where} changed lately: looked at again by the next sync')
        if failed:
            notes.append(f'{len(failed)} folder(s) left behind on {where} could not be moved aside: ' + ', '.join(failed[:2]))
        return notes

    def _index_here(self, h, name, entry, con):
        """
        After a two-way sync, the index of this machine brought up to date at the smallest cost: an artifact whose
        _cmeta.* is new or changed is reindexed by itself (cx <category> reindex <repository>:<alias>); a meta that
        is gone, a changed _cmr.*, an artifact the category does not resolve, or listings that cannot be read mean
        the whole repository (cx repo reindex: seconds, 50 s on a Windows for the largest); a sync that changed no
        meta file changes nothing. A failure is a warning: the files are there, the index is rebuilt by hand.
        """
        changed = self._sync_changed_meta(h, entry, 1)
        if changed == []:
            if con: print(f'INDEX (here): no meta file of {name} changed here - the index is current')
            return
        t0 = time.monotonic()
        whole, done = changed is None, []
        for path in (changed or []):
            parts = path.replace('\\', '/').strip('/').split('/')
            if len(parts) < 3 or parts[-1].startswith('_cmr.') or not os.path.isdir(os.path.join(entry['local'], *parts[:-1])):
                whole = True
                break
            r = self.cm.access({'category': parts[0], 'command': 'reindex', 'arg1': f'{name}:{parts[-2]}', 'con': False})
            if r.get('return', 0) > 0:
                whole = True
                break
            done.append(parts[-2])
        if whole:
            r = self.cm.access({'category': 'repo', 'command': 'reindex', 'arg1': name, 'con': False})
            what = f'cx repo reindex {name}'
        else:
            what = f'{len(done)} artifact(s) of {name} reindexed: ' + ', '.join(done[:5]) + (' ...' if len(done) > 5 else '')
        if con:
            if r.get('return', 0) == 0:
                print(f'INDEX (here): {what} - ok ({time.monotonic() - t0:.1f}s)')
                self._say_duplicates(r.get('duplicates'), name)
            else:
                print(f'WARNING: {name} was not reindexed here after the two-way sync: {r.get("error")} - run "cx repo reindex {name}"')

    @staticmethod
    def _say_duplicates(duplicates, name):
        """
        One artifact UID found in two folders by the reindex after a sync, as the engine lists it (`duplicates` of
        "cx repo reindex", cMeta after 0.45.6; an older engine lists none): said where the sync brought it in - a
        folder moved to another repository on one machine and brought back by the sync is the usual way. The engine
        keeps the copy of the repository that comes first and leaves the other out of the index.
        """
        for d in duplicates or []:
            print(f'cMeta warning: after this sync the {d.get("category")} artifact {d.get("uid")} is in two folders: '
                  f'"{d.get("kept")}" is in the index, "{d.get("left_out")}" is left out of it - remove one of the two '
                  f'(or give one a UID of its own), then "cx repo reindex {name}"')

    def _index_after_sync(self, ctx, h, name, entry, method, con, verbose, on_host=True):
        """
        After a sync that moved files: the repository rescanned on the host ("cx repo reindex" there, plugged the
        first time - after a two-way sync only when a meta file changed on that side) and, after a two-way sync,
        here too (what came back) - so a new artifact is found at once on both sides. Without it a synced work
        item stayed invisible until a reindex by hand (a Linux laptop, 2026-10-26).
        """
        if on_host:
            changed = self._sync_changed_meta(h, entry, 2) if method == 'bisync' else None
            if changed == []:
                if con: print(f'INDEX ({h["alias"]}): no meta file of {name} changed there - the index is current')
            else:
                r = self._index_on_host(ctx, h, name, entry['remote'], con, verbose)
                if r.get('return', 0) > 0 and con:
                    print(f'WARNING: {name} was not reindexed on {h["alias"]}: {r.get("error")}')
        if method == 'bisync':
            self._index_here(h, name, entry, con)


    ############################################################
    # The look before a two-way run: the conflicts found and settled or asked about, the open sessions left out
    ############################################################

    def _python_on_host(self, ctx, h, func, params, mark, verbose=False, timeout=600):
        """A function of this file run by the host's Python - its own source and the parameters sent in a script (as
        _sync_leftovers_on_host does) -> its result (the JSON after "mark" on a line of its own), or {'error': ...}."""
        code = (_host_source(func) + '\n\nimport json\n'
                f'print({mark!r} + json.dumps({func.__name__}(json.loads({json.dumps(params)!r}))))\n')
        powershell = self._shell(h).strip() in ('powershell', 'pwsh')
        tag = 'CMETA_' + re.sub(r'[^A-Z]', '_', mark.strip().upper())
        if powershell:
            # the Python cMeta runs on there, else the py launcher; the code into a file there and run (see
            # _sync_leftovers_on_host: a command line has a limit, "python" can be the Store's stub)
            script = ("$py = ((& cx --version 2>$null) | Where-Object { $_ -match 'cMeta python path' } | "
                      "Select-Object -First 1) -replace '^[^:]*:\\s*', ''\n"
                      "$pa = @()\n"
                      "if (-not ($py -and (Test-Path -LiteralPath $py))) { if (Get-Command py -ErrorAction SilentlyContinue) "
                      "{ $py = 'py'; $pa = @('-3') } else { $py = 'python' } }\n"
                      "$f = [IO.Path]::Combine([IO.Path]::GetTempPath(), 'cmeta-sync-side-' + [guid]::NewGuid() + '.py')\n"
                      "[IO.File]::WriteAllText($f, @'\n" + code + "'@)\n"
                      "& $py @pa $f; $rc = $LASTEXITCODE; Remove-Item -Force $f; exit $rc\n")
        else:
            script = ("P=$(command -v python3 2>/dev/null)\n"
                      "[ -n \"$P\" ] || P=$(cx --version 2>/dev/null | grep -m1 'cMeta python path' | sed 's/^[^:]*: *//')\n"
                      f"\"${{P:-python}}\" - <<'{tag}'\n" + code + f'{tag}\n')
        r = self._temp_script(script, suffix='.ps1' if powershell else '.sh')
        if r['return'] == 0:
            r = self._cmd_stdin(ctx, h, r['path'])
        if r['return'] > 0:
            return {'error': str(r.get('error'))}
        rr = self._run_local(r['cmd'], capture=True, timeout=timeout, con=False, verbose=verbose)
        for line in (rr.get('stdout') or '').splitlines():
            if line.startswith(mark):
                try:
                    return json.loads(line[len(mark):])
                except ValueError:
                    break
        said = [l.strip() for l in ((rr.get('stdout') or '') + '\n' + (rr.get('stderr') or '')).splitlines() if l.strip()]
        return {'error': f'its Python returned {rr.get("returncode")}' + (': ' + said[-1][:200] if said else '')}

    def _on_side(self, ctx, h, params, verbose=False, timeout=600):
        """_sync_side on one side: this machine (h: None), or the host by its own Python -> its result or {'error'}."""
        if h is None:
            return _sync_side(params)
        return self._python_on_host(ctx, h, _sync_side, params, SIDE_MARK, verbose, timeout)

    @staticmethod
    def _filter_list(whitelist, blacklist):
        """The rules a run gives rclone, in rclone's order, from the two lists as the task rclone-to-ssh reads them
        (a test compares the two): the blacklist first ("- x"), then the whitelist ("+ x") closed by "- **"; an entry
        that ends with "/" is that folder with all it holds."""
        def patterns(entries):
            out = []
            for e in entries or []:
                e = str(e).strip()
                if e and not e.startswith('#'):
                    out.append(e + '**' if e.endswith('/') else e)
            return out

        black, white = patterns(blacklist), patterns(whitelist)
        return ['- ' + x for x in black] + ['+ ' + x for x in white] + (['- **'] if white else [])

    @staticmethod
    def _listing_time(text):
        """A time of rclone's listings ("2026-11-17T13:17:28.597684600+0000") as seconds, or None."""
        m = re.match(r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:?\d\d)?$', str(text).strip())
        if not m:
            return None
        try:
            at = datetime.datetime.strptime(m.group(1), '%Y-%m-%dT%H:%M:%S').replace(tzinfo=datetime.timezone.utc).timestamp()
        except ValueError:
            return None
        zone = m.group(3) or 'Z'
        if zone != 'Z':
            digits = zone[1:].replace(':', '')
            at -= (1 if zone[0] == '+' else -1) * (int(digits[:2]) * 3600 + int(digits[2:]) * 60)
        return at + (float('0.' + m.group(2)) if m.group(2) else 0.0)

    @staticmethod
    def _base_entries(path, wanted):
        """Of a listing of the pair's last good run, the entries of the names asked for -> {name: (size, time)}."""
        out = {}
        if not wanted:
            return out
        with open(path, encoding='utf-8', errors='replace') as f:
            for line in f:
                if line.startswith('#'):
                    continue
                m = re.match(r'^\S+\s+(-?\d+)\s+\S+\s+\S+\s+(\S+)\s+"(.*)"\s*$', line)
                if not m:
                    continue
                name = _go_unquote(m.group(3))
                if name in wanted:
                    out[name] = (int(m.group(1)), Category._listing_time(m.group(2)))
        return out

    @staticmethod
    def _area_rules(areas, markers=True):
        """The rules that leave the folders of open sessions out of a run, their markers kept (a session elsewhere
        must still be seen): "+ /<area>/!AI/log/*.running" before "- /<area>/**". An area that is a whole repository
        ('') leaves everything out but the markers."""
        rules = []
        for a in areas:
            a = str(a).strip('/')
            head = ('/' + re.sub(r'([\\*?\[\]{}])', r'\\\1', a)) if a else ''
            if markers and not a.endswith('!AI'):
                rules.append('+ ' + head + ('/!AI/log/*' if a.count('/') >= 1 else '/**/!AI/log/*') + SESSION_MARKER)
            rules.append('- ' + head + '/**')
        return rules

    @staticmethod
    def _when(seconds):
        return time.strftime('%Y-%m-%d %H:%M', time.localtime(seconds)) if seconds else '?'

    @staticmethod
    def _compare_copies(name, here, host):
        """Two copies of a file both sides changed (their facts, _sync_side) -> what they are to each other, the copy
        suggested and why: {'kind', 'safe' (nothing of the other copy is lost), 'suggested', 'why'}. kind: 'equal'
        (the same bytes), 'index' (a memory index: merged by line), 'here-extends' / 'host-extends' (the other copy
        is the beginning of this one), 'here-holds' / 'host-holds' (every line of the other copy is in this one),
        'differ'."""
        if here.get('sha1') and here.get('sha1') == host.get('sha1'):
            return {'kind': 'equal', 'safe': True, 'suggested': '', 'why': 'the same bytes on both sides'}
        if os.path.basename(name) == 'MEMORY.md' and 'text' in here and 'text' in host:
            return {'kind': 'index', 'safe': True, 'suggested': 'merge',
                    'why': 'a memory index: its lines are merged, memory by memory'}
        if host.get('size', 0) < here.get('size', 0) and here.get('head') and here['head'] == host.get('sha1'):
            return {'kind': 'here-extends', 'safe': True, 'suggested': 'here',
                    'why': "the host's copy is the beginning of this machine's: an earlier state of the same file"}
        if here.get('size', 0) < host.get('size', 0) and host.get('head') and host['head'] == here.get('sha1'):
            return {'kind': 'host-extends', 'safe': True, 'suggested': 'host',
                    'why': "this machine's copy is the beginning of the host's: an earlier state of the same file"}
        newer = 'here' if (here.get('mtime') or 0) >= (host.get('mtime') or 0) else 'host'
        apart = _dur_text(abs((here.get('mtime') or 0) - (host.get('mtime') or 0)))
        who = {'here': "this machine's", 'host': "the host's"}
        if 'text' in here and 'text' in host:
            a = {l.rstrip() for l in here['text'].splitlines() if l.strip()}
            b = {l.rstrip() for l in host['text'].splitlines() if l.strip()}
            if b <= a:
                return {'kind': 'here-holds', 'safe': True, 'suggested': 'here',
                        'why': f"this machine's copy holds every line of the host's (and {len(a - b)} more)"}
            if a <= b:
                return {'kind': 'host-holds', 'safe': True, 'suggested': 'host',
                        'why': f"the host's copy holds every line of this machine's (and {len(b - a)} more)"}
            return {'kind': 'differ', 'safe': False, 'suggested': newer, 'only_here': len(a - b), 'only_host': len(b - a),
                    'why': f"{who[newer]} copy is newer by {apart}; {len(a - b)} line(s) only here, {len(b - a)} only on the host"}
        return {'kind': 'differ', 'safe': False, 'suggested': newer,
                'why': f"{who[newer]} copy is newer by {apart} (not a text, or too large to compare by line)"}

    def _sync_conflicts_mode(self, given=None):
        """How a conflict is met: --conflicts, else sync_conflicts of config::host, else ask."""
        mode = str(given or '').strip().lower()
        if not mode:
            try:
                r = self.cm.access({'category': 'config,cc6bfe174be847ed', 'command': 'read', 'arg1': CONFIG_ARTIFACT, 'con': False})
                cfg = r.get('config_cmeta', {}) if r.get('return', 1) == 0 else {}
                mode = str((cfg or {}).get('sync_conflicts') or '').strip().lower()
            except Exception:
                mode = ''
        return mode or 'ask'

    @staticmethod
    def _resolve_choices(resolve):
        """--resolve read: (a word for every conflict or '', {path: choice}) or an error text. A word: suggested, newer,
        here, host, both, later; a JSON file - the list a stopped run wrote, "choice" filled in, or {path: choice}; a
        dict."""
        words = ('suggested', 'newer') + CONFLICT_CHOICES
        if resolve in (None, '', False):
            return '', {}, ''
        if isinstance(resolve, dict):
            data = resolve
        elif str(resolve).strip().lower() in words:
            return str(resolve).strip().lower(), {}, ''
        elif os.path.isfile(str(resolve)):
            try:
                with open(str(resolve), encoding='utf-8-sig') as f:
                    data = json.load(f)
            except (OSError, ValueError) as e:
                return '', {}, f'--resolve: {resolve} cannot be read ({e})'
        else:
            return '', {}, (f'--resolve is {" | ".join(words)}, or a JSON file of choices (the list a stopped run wrote, '
                            f'with "choice" filled in): "{resolve}" is neither')
        if isinstance(data, dict) and isinstance(data.get('conflicts'), list):
            data = {c.get('path'): c.get('choice') for c in data['conflicts'] if isinstance(c, dict)}
        if not isinstance(data, dict):
            return '', {}, '--resolve: a JSON object {path: choice} or the list a stopped run wrote is expected'
        per = {}
        for path, choice in data.items():
            choice = str(choice or '').strip().lower()
            if not choice:
                continue
            if choice not in words + ('merge',):
                return '', {}, f'--resolve: "{choice}" for {path} is not one of {", ".join(words)}'
            per[str(path)] = choice
        return '', per, ''

    def _conflicts_before(self, ctx, h, name, entry, rules, ignore_case, mode, resolve_word, resolve_per, dry_run,
                          include_sessions, con, verbose):
        """
        Both sides of a pair looked at before a two-way run (see _sync_side). -> {'return': 0,
          'sessions': [{'where', 'project', 'under', 'started', 'harness'}]  the sessions open on a side, with their
                                        folders under this repository (left out of the run),
          'rules_first': [...]          the rules that leave them out,
          'conflicts': [...]            the files both sides changed that wait for a person (the run must not start),
          'plan': [(conflict, choice)]  the ones settled before the run: safe, or decided by --resolve,
          'later': [names]              left out of this run (--resolve ... later),
          'to_rclone': n                left to rclone's own rule (sync_conflicts: newer),
          'leftovers': [{'side', 'path', 'kind', 'why'}]  what an interrupted run left behind, to put aside before
                                        this one (see _interrupted_leftovers),
          'note': ''}                   why nothing was looked at (no listings of a last good run yet)
        Nothing is changed here: _settle_conflicts applies the plan when the run goes on.
        """
        out = {'return': 0, 'sessions': [], 'rules_first': [], 'conflicts': [], 'plan': [], 'later': [], 'to_rclone': 0,
               'note': '', 'leftovers': []}
        self._listings_back(self._bisync_workdir(h, entry), name)      # the base an aborted run renamed to .lst-err
        base = self._bisync_base(h, entry)
        since = None
        if len(base) == 2:
            since = min(os.path.getmtime(base[1]), os.path.getmtime(base[2])) - 3600
        else:
            out['note'] = 'no listings of a last good run of this pair: nothing to compare with'

        ask = {'do': 'recent', 'rules': rules, 'ignore_case': bool(ignore_case),
               # without a base only the sessions are asked for
               'since': since if since is not None else NEVER_CHANGED,
               'sessions': not include_sessions, 'own_marker': os.environ.get(OWN_MARKER_ENV, '')}
        here = self._on_side(ctx, None, dict(ask, root=entry['local']), verbose)
        there = self._on_side(ctx, h, dict(ask, root=entry['remote'], own_marker=''), verbose)
        for side, res in (('this machine', here), (h['alias'], there)):
            if res.get('error'):
                out['note'] = f'{side} could not be looked at before the run ({str(res["error"])[:160]})'
                return out

        # the folders of the sessions that are open, on either side
        areas = []
        for where, res in (('here', here), (h['alias'], there)):
            for s in res.get('sessions') or []:
                under = [u for u in s.get('under') or []]
                if not under:
                    continue
                out['sessions'].append({'where': where, 'project': s.get('project'), 'under': under,
                                        'started': s.get('started'), 'harness': s.get('harness')})
                areas += [u for u in under if u not in areas]
        out['rules_first'] = self._area_rules(areas)

        def left_out(path):
            return any(a == '' or path == a or path.startswith(a + '/') for a in areas)

        if since is None:
            return out

        # changed on both sides lately, and not the same size and time now
        a, b = here.get('files') or {}, there.get('files') or {}
        out['leftovers'] = self._interrupted_leftovers(ctx, h, entry, base, a, b, left_out, verbose)
        for step in out['leftovers']:
            (a if step['side'] == 1 else b).pop(step['path'], None)
        both = [n for n in a if n in b and not left_out(n) and not n.endswith(SESSION_MARKER)
                and not (a[n][0] == b[n][0] and abs(a[n][1] - b[n][1]) <= 2)]
        if not both:
            return out
        # each against its entry of the last good run: changed on this side too?
        wanted = set(both)
        was1, was2 = self._base_entries(base[1], wanted), self._base_entries(base[2], wanted)

        def changed(now, was):
            return was is None or was[0] != now[0] or was[1] is None or abs(was[1] - now[1]) > 2

        both = sorted(n for n in both if changed(a[n], was1.get(n)) and changed(b[n], was2.get(n)))
        if not both:
            return out

        f1 = self._on_side(ctx, None, {'do': 'facts', 'root': entry['local'], 'names': both, 'text_limit': SIDE_TEXT_LIMIT,
                                       'head': {n: b[n][0] for n in both if b[n][0] < a[n][0]}}, verbose)
        f2 = self._on_side(ctx, h, {'do': 'facts', 'root': entry['remote'], 'names': both, 'text_limit': SIDE_TEXT_LIMIT,
                                    'head': {n: a[n][0] for n in both if a[n][0] < b[n][0]}}, verbose)
        if f1.get('error') or f2.get('error'):
            out['note'] = f'the files both sides changed could not be compared ({str(f1.get("error") or f2.get("error"))[:160]})'
            return out

        for n in both:
            x, y = (f1.get('facts') or {}).get(n) or {}, (f2.get('facts') or {}).get(n) or {}
            if x.get('error') or y.get('error'):
                c = {'kind': 'differ', 'safe': False, 'suggested': 'later',
                     'why': 'one copy could not be read: ' + str(x.get('error') or y.get('error'))[:120]}
            else:
                c = self._compare_copies(n, x, y)
            if c['kind'] == 'equal':
                continue                            # rclone finds them equal too: no conflict
            c.update(path=n, here={'size': x.get('size'), 'mtime': x.get('mtime')},
                     host={'size': y.get('size'), 'mtime': y.get('mtime')})
            if c['kind'] == 'index':
                c['texts'] = (x.get('text'), y.get('text'))
            # a file's own choice first; a word for every conflict decides the ones that wait - one that loses nothing
            # is settled as it would be without the word (the word was given for the conflicts the stop showed)
            choice = resolve_per.get(n) or ''
            if not choice and resolve_word and (not c['safe'] or mode == 'ask-all'):
                choice = c['suggested'] if resolve_word == 'suggested' else resolve_word
            if choice == 'newer':
                choice = 'here' if (x.get('mtime') or 0) >= (y.get('mtime') or 0) else 'host'
            if choice == 'merge' and c['kind'] != 'index':
                choice = ''
            if not choice and c['safe'] and mode != 'ask-all':
                choice = c['suggested']
            if choice == 'later':
                out['later'].append(n)
            elif choice:
                out['plan'].append((c, choice))
            elif mode == 'newer':
                out['to_rclone'] += 1
            else:
                out['conflicts'].append(c)
        return out

    def _bisync_interrupted(self, h, entry):
        """The listings rclone made at the start of a run that did not end well (<pair>.path<n>.lst-new: they stay
        beside the base until a run that ends well replaces them) -> {1: path, 2: path}, or {} when there is none
        newer than the base."""
        base = self._bisync_base(h, entry)
        if len(base) != 2:
            return {}
        out = {}
        for side in (1, 2):
            new = base[side] + '-new'
            try:
                if os.path.getmtime(new) <= os.path.getmtime(base[side]):
                    return {}
            except OSError:
                return {}
            out[side] = new
        return out

    def _interrupted_leftovers(self, ctx, h, entry, base, here, there, left_out, verbose):
        """What a run that did not end well left behind, found among the files the two sides changed lately (here,
        there: {name: [size, time]}) - neither is in the pair's base, so the next run would take each for a new file
        and carry it to the other side (2026-11-17: four temporary files and a work item that had been moved away
        came back that way):

          'partial'  a temporary file of an interrupted transfer (rclone's <name>.<8 hex>.partial) that the last good
                     run did not know;
          'gone'     a file that was on the OTHER side when the interrupted run began (its listing of that side,
                     .lst-new), is gone from there now, and whose copy on this side is exactly what was there then
                     (size and time) while the last good run did not know it so: the run carried it across before
                     it stopped, and it was deleted on its own side since. Its copy follows it.

        -> [{'side': 1 (this machine) | 2 (the host), 'path', 'kind', 'why'}]; nothing is changed here
        (_drop_leftovers puts them aside, into the sync backup of their side)."""
        steps, files = [], {1: here, 2: there}
        partial = re.compile(PARTIAL_FILE)
        where = {1: 'this machine', 2: h['alias']}

        def as_then(entry_then, now):
            return entry_then[0] == now[0] and abs((entry_then[1] or 0) - now[1]) <= 2

        for side in (1, 2):
            names = [n for n in files[side] if partial.search(n) and not left_out(n)]
            known = self._base_entries(base[side], set(names)) if names else {}
            steps += [{'side': side, 'path': n, 'kind': 'partial',
                       'why': f'a temporary file an interrupted transfer left on {where[side]}'}
                      for n in sorted(names) if n not in known]

        new = self._bisync_interrupted(h, entry)
        for gone, kept in (((1, 2), (2, 1)) if new else ()):
            names = [n for n in files[kept] if n not in files[gone] and not left_out(n) and not partial.search(n)
                     and not n.endswith(SESSION_MARKER)]
            if not names:
                continue
            then = self._base_entries(new[gone], set(names))            # what the other side held when that run began
            names = [n for n in names if n in then and as_then(then[n], files[kept][n])]
            if not names:
                continue
            was = self._base_entries(base[kept], set(names))            # ... and the last good run did not know it so here
            names = [n for n in names if not (n in was and as_then(was[n], files[kept][n]))]
            if not names:
                continue
            res = self._on_side(ctx, None if gone == 1 else h, {'do': 'facts', 'stat': True, 'names': names,
                                                                 'root': entry['local'] if gone == 1 else entry['remote']}, verbose)
            facts = res.get('facts') or {}
            for n in sorted(names):
                if (facts.get(n) or {}).get('missing'):
                    steps.append({'side': kept, 'path': n, 'kind': 'gone',
                                  'why': f'deleted on {where[gone]} after an interrupted run had carried it to {where[kept]}'})
        return steps

    def _drop_leftovers(self, ctx, h, name, entry, steps, con, verbose):
        """The leftovers of an interrupted run put aside, each into the run's folder of the sync backup of its own
        side (nothing is deleted: a file can be taken back from there) -> the notes for the verdict."""
        notes = []
        if not steps:
            return notes
        dirs = self._backup_dirs(h, name, entry)
        if dirs.get('return', 0) > 0:
            return [f'what an interrupted run left behind could not be put aside ({dirs.get("error")}): it travels as new files']
        for side, root, target, where, on in ((1, entry['local'], dirs['local'], None, 'this machine'),
                                              (2, entry['remote'], dirs['remote'], h, h['alias'])):
            mine = [s for s in steps if s['side'] == side]
            if not mine:
                continue
            sep = os.sep if side == 1 else '/'
            moves = [{'op': 'aside', 'from': s['path'], 'to': target + sep + s['path'].replace('/', sep)} for s in mine]
            r = self._on_side(ctx, where, {'do': 'apply', 'root': root, 'steps': moves}, verbose)
            if r.get('error'):
                notes.append(f'what an interrupted run left on {on} could not be put aside ({str(r["error"])[:160]})')
                continue
            n = len([s for s in mine if s['kind'] == 'partial'])
            if n:
                notes.append(f'{n} temporary file(s) an interrupted transfer left on {on} put aside')
            notes += [f'{s["path"]}: {s["why"]} - its copy put aside too' for s in mine if s['kind'] == 'gone']
            if side == 2:
                self._backup_mark_remote(ctx, h, dirs, con, verbose)
        if con:
            for note in notes:
                print(f'    LEFTOVER: {note}')
        return notes

    def _sweep_partials(self, ctx, h, name, entry, since, con, verbose):
        """After an attempt that failed: the temporary files its own interrupted transfers left on either side
        (changed after `since`) put aside, so that the next attempt does not carry them as new files -> how many."""
        steps = []
        for side, root, where in ((1, entry['local'], None), (2, entry['remote'], h)):
            res = self._on_side(ctx, where, {'do': 'recent', 'root': root, 'since': since, 'match': PARTIAL_FILE,
                                             'rules': self._filter_list([], entry.get('blacklist') or [])}, verbose)
            steps += [{'side': side, 'path': n, 'kind': 'partial', 'why': 'a temporary file of the transfer that stopped'}
                      for n in sorted(res.get('files') or {})]
        self._drop_leftovers(ctx, h, name, entry, steps, False, verbose)
        return len(steps)

    def _settle_conflicts(self, ctx, h, name, entry, plan, con, verbose):
        """The plan of _conflicts_before applied before the run: the copy chosen is put on the other side with its
        time (so the run finds one equal file), what it replaces kept first in the run's folder of the sync-backup
        artifact of that side. choice: here | host (that side's copy), merge (a memory index, by line), both (the
        newer keeps the name, the other beside it as <name>.conflict<n> on both sides).
        -> (the notes of the ones settled, for the verdict; {name: why} of those whose decision could not be put - a
        file another process holds, say: left out of this run and asked again at the next one)"""
        notes, failed = [], {}
        if not plan:
            return notes, failed
        dirs = self._backup_dirs(h, name, entry)
        if dirs.get('return', 0) > 0:
            return notes, {c['path']: f'the copies to replace could not be kept ({dirs.get("error")})' for c, _ in plan}
        local, remote = entry['local'], entry['remote']
        marked = False

        def to_host(rel, target=None):
            return self._rclone(ctx, h, 'copyto', os.path.join(local, *rel.split('/')), remote + '/' + (target or rel),
                                con=False, verbose=verbose, capture=True)

        def to_here(rel, target=None):
            return self._rclone(ctx, h, 'copyto', os.path.join(local, *(target or rel).split('/')), remote + '/' + rel,
                                con=False, verbose=verbose, capture=True, from_remote=True)

        for c, choice in plan:
            rel = c['path']
            keep_here = {'do': 'apply', 'root': local, 'steps': [{'op': 'copy', 'from': rel, 'to': os.path.join(dirs['local'], *rel.split('/'))}]}
            keep_host = {'do': 'apply', 'root': remote, 'steps': [{'op': 'copy', 'from': rel, 'to': dirs['remote'] + '/' + rel}]}
            error = ''
            try:
                if choice == 'merge':
                    kept = self._index_base_file(h, entry, name, rel)
                    start = None
                    if os.path.isfile(kept):
                        with open(kept, encoding='utf-8', errors='replace') as f:
                            start = f.read()
                    text = self._merge_index_lines(c['texts'][0], c['texts'][1], base=start,
                                                   a_newer=(c['here']['mtime'] or 0) >= (c['host']['mtime'] or 0))
                    for side, ask in ((None, keep_here), (h, keep_host)):
                        r = self._on_side(ctx, side, ask, verbose)
                        error = error or r.get('error', '')
                    if not error:
                        with open(os.path.join(local, *rel.split('/')), 'w', encoding='utf-8', newline='\n') as f:
                            f.write(text)
                        r = to_host(rel)
                        error = r.get('error', '') if r.get('return', 0) > 0 else ''
                        marked = True
                    what = 'merged by line'
                elif choice in ('here', 'host'):
                    r = self._on_side(ctx, h if choice == 'here' else None, keep_host if choice == 'here' else keep_here, verbose)
                    error = r.get('error', '')
                    if not error:
                        r = to_host(rel) if choice == 'here' else to_here(rel)
                        error = r.get('error', '') if r.get('return', 0) > 0 else ''
                        marked = marked or choice == 'here'
                    what = "this machine's copy kept" if choice == 'here' else "the host's copy kept"
                elif choice == 'both':
                    newer_here = (c['here']['mtime'] or 0) >= (c['host']['mtime'] or 0)
                    copy = rel + '.conflict1'
                    if newer_here:
                        # the host's copy beside the name on both sides, this machine's under the name
                        r = self._on_side(ctx, h, {'do': 'apply', 'root': remote, 'steps': [{'op': 'move', 'from': rel, 'to': copy}]}, verbose)
                        error = r.get('error', '')
                        for step in ((lambda: to_host(rel)), (lambda: to_here(copy))):
                            if not error:
                                r = step()
                                error = r.get('error', '') if r.get('return', 0) > 0 else ''
                    else:
                        r = self._on_side(ctx, None, {'do': 'apply', 'root': local, 'steps': [{'op': 'move', 'from': rel, 'to': copy}]}, verbose)
                        error = r.get('error', '')
                        for step in ((lambda: to_here(rel)), (lambda: to_host(copy))):
                            if not error:
                                r = step()
                                error = r.get('error', '') if r.get('return', 0) > 0 else ''
                    what = f'both kept: the newer under the name, the other as {os.path.basename(copy)}'
                else:
                    error = f'unknown choice "{choice}"'
                    what = ''
            except OSError as e:
                error = str(e)
            if error:
                error = str(error)
                held = 'used by another process' in error or 'cannot access the file' in error
                failed[rel] = ('another process holds the file' if held else
                               ('... ' + error[-200:] if len(error) > 200 else error))
                if con: print(f'    NOT SETTLED: {rel}: {failed[rel]} - left out of this run, asked again at the next sync')
                continue
            notes.append(f'{rel}: {what} ({c["why"]})')
            if con: print(f'    SETTLED: {notes[-1]}')
        if marked:
            self._backup_mark_remote(ctx, h, dirs, con, verbose)
        return notes, failed

    @staticmethod
    def _conflict_text(c, n, total, where):
        """A conflict for a person: the two copies and the suggestion, a few lines."""
        def copy(d):
            return f'{d.get("size")} bytes, {Category._when(d.get("mtime"))}'
        words = {'here': "keep this machine's", 'host': "keep the host's", 'both': 'keep both', 'later': 'decide later',
                 'merge': 'merge them'}
        return [f'CONFLICT {n} of {total} ({where}): {c["path"]}',
                f'    this machine: {copy(c["here"])}',
                f'    the host:     {copy(c["host"])}',
                f'    suggested:    {words.get(c["suggested"], c["suggested"])} - {c["why"]}']

    def _conflicts_file(self, h, name, entry):
        return os.path.join(self._bisync_workdir(h, entry), CONFLICTS_FILE.format(re.sub(r'[^A-Za-z0-9_.@-]+', '_', name)))

    def _remember_conflicts(self, h, name, entry, conflicts):
        """The conflicts that stopped a run, kept beside the pair's listings for a page and for --resolve=<this file>
        ("choice" to fill in: here | host | both | later); removed when a run finds none."""
        path = self._conflicts_file(h, name, entry)
        try:
            if not conflicts:
                if os.path.isfile(path):
                    os.remove(path)
                return ''
            os.makedirs(os.path.dirname(path), exist_ok=True)
            rows = [{'path': c['path'], 'here': c['here'], 'host': c['host'], 'kind': c['kind'], 'suggested': c['suggested'],
                     'why': c['why'], 'choice': ''} for c in conflicts]
            with open(path + '.tmp', 'w', encoding='utf-8', newline='\n') as f:
                json.dump({'host': h['alias'], 'repository': name, 'time': time.strftime('%Y-%m-%d %H:%M:%S'),
                           'choices': list(CONFLICT_CHOICES), 'conflicts': rows}, f, indent=1)
            os.replace(path + '.tmp', path)
            return path
        except OSError:
            return ''

    @staticmethod
    def _renamed(entry, text):
        """What a run renamed while it worked through the files both sides changed, from rclone's own lines ("- Path1
        Renaming Path1 copy - <path>.conflict<n>": this machine's file became that copy; Path2: the host's)
        -> [(side, the copy, the name)], paths relative to the repository."""
        local = os.path.normcase(os.path.abspath(entry['local'])).replace('\\', '/').rstrip('/') + '/'
        remote = str(entry['remote']).rstrip('/') + '/'
        out = []
        for l in (text or '').splitlines():
            m = re.search(r'Renaming Path([12]) copy\s+- (.+?\.conflict\d+)\s*$', l)
            if not m:
                continue
            side, path = int(m.group(1)), m.group(2).strip()
            if side == 1:
                low = os.path.normcase(path).replace('\\', '/')
                if not low.startswith(local):
                    continue
                rel = path.replace('\\', '/')[len(local):]
            else:
                path = re.sub(r'^:sftp[^:]*:', '', path)
                if not path.startswith(remote):
                    continue
                rel = path[len(remote):]
            out.append((side, rel, re.sub(r'\.conflict\d+$', '', rel)))
        return out

    def _names_back(self, ctx, h, entry, text, con, verbose):
        """After a run that SUCCEEDED: a file both sides changed to different bytes at the same time has no newer copy
        - rclone renamed both and the name is gone on both sides. This machine's copy takes the name back, here and on
        the host with the same time (the two copies stay beside it). -> the names put back."""
        mine, sides = {}, {}
        for side, rel, name in self._renamed(entry, text):
            sides.setdefault(name, set()).add(side)
            if side == 1:
                mine[name] = rel
        back = []
        for name in sorted(n for n, s in sides.items() if s == {1, 2} and n in mine):
            r = self._on_side(ctx, None, {'do': 'apply', 'root': entry['local'],
                                          'steps': [{'op': 'copy', 'from': mine[name], 'to': name}]}, verbose)
            if not r.get('error'):
                r = self._rclone(ctx, h, 'copyto', os.path.join(entry['local'], *name.split('/')), entry['remote'] + '/' + name,
                                 con=False, verbose=verbose, capture=True)
            if r.get('error'):
                if con: print(f'    WARNING: {name} is without its name on both sides (two copies with equal times) and was not '
                              f'put back: {r["error"]}')
                continue
            back.append(name)
            if con: print(f'    {name}: two copies with equal times and different bytes - this machine\'s copy keeps the name, '
                          f'both stay beside it as .conflict<n>')
        return back

    def _undo_renames(self, ctx, h, entry, text, con, verbose):
        """After a run that FAILED: what rclone renamed while it worked through the files both sides changed is put
        back, each side its own copy - "Renaming Path1 copy - <path>.conflict<n>" is this machine's file, renamed (or,
        where a rename is a copy and a delete, copied: then the copy goes). The copies the run had already carried to
        the other side go too. -> how many names were put back or cleaned."""
        steps = {1: [], 2: []}
        for side, rel, name in self._renamed(entry, text):
            steps[side].append({'op': 'restore', 'from': rel, 'to': name})          # its own copy, back under its name
            steps[3 - side].append({'op': 'drop', 'from': rel, 'to': name})         # the copy it was given, when its name is there
        done = 0
        for side, root, where in ((1, entry['local'], None), (2, entry['remote'], h)):
            if not steps[side]:
                continue
            # the restores first: a name is back before the copy of it on the other side goes
            ordered = sorted(steps[side], key=lambda s: s['op'] != 'restore')
            r = self._on_side(ctx, where, {'do': 'apply', 'root': root, 'steps': ordered}, verbose)
            if r.get('error'):
                if con: print(f'    WARNING: what the failed run renamed on {"this machine" if where is None else h["alias"]} '
                              f'was not put back: {r["error"]}')
            else:
                done += int(r.get('changed') or 0)
        return done

    ############################################################
    # The sync that finishes and proves it: repairs, retries, the check of both sides, the verdict
    ############################################################

    @staticmethod
    def _bisync_failure(text):
        """What rclone's bisync said when it failed -> (kind, detail): 'lock' (a stale lock file), 'too-many-deletes'
        ((side, gone, total): its >50% delete guard), 'needs-resync' (no usable listings: a new pair, a side replaced),
        'transient' (worth another try), 'cut' (the run had begun and ended without rclone's own last word: its process
        was ended from outside, the machine slept, the link fell), 'other'."""
        s = text or ''
        if 'prior lock file found' in s:
            return 'lock', None
        m = re.search(r'too many deletes \(>\d+%, (\d+) of (\d+)\) on (Path[12])', s)
        if m:
            return 'too-many-deletes', (m.group(3), int(m.group(1)), int(m.group(2)))
        # a file rclone could not read (another process holds it - a SQLite lock, an open document): a critical
        # error that also says "Must run --resync", so it is read before that
        files = Category._unreadable_files(s)
        if files:
            return 'unreadable', files
        # a file another process holds so that rclone could not delete or rename it (Windows; 2026-11-17: a SQLite
        # database of a daemon, met while rclone renamed the two copies of a conflict) - critical too, with the same
        # "Must run --resync": the pair has not lost its base, the file is left out of the run instead
        files = Category._held_files(s)
        if files:
            return 'held', files
        if re.search(r'Must run --resync|all files were changed|cannot find prior Path1 or Path2 listings|listing.*not found', s):
            return 'needs-resync', None
        if re.search(r'retrying may help|Please try again|Error is retryable|connection reset|broken pipe|timed out|i/o timeout|EOF', s):
            return 'transient', None
        # the run had begun (rclone names its settings, then lists both sides) and nothing closes it
        if re.search(r'Bisyncing with Comparison Settings|Building Path1 and Path2 listings', s) and not re.search(
                r'Bisync successful|Bisync aborted|Bisync critical error|Failed to bisync', s):
            return 'cut', None
        return 'other', None

    @staticmethod
    def _unreadable_files(text):
        """The files a run could not read, from rclone's own lines ("ERROR : <path>: Failed to copy: read ...",
        "Failed to calculate src hash"), relative to their side's root, in order, once each."""
        out = []
        for l in (text or '').splitlines():
            m = re.search(r'ERROR : (.+?): Failed to (?:copy|calculate src hash|read|open|hash)\b', l)
            if m and not m.group(1).startswith('Local file system at') and m.group(1) not in out:
                out.append(m.group(1))
        return out

    @staticmethod
    def _held_files(text):
        """The files a run could not delete or rename because another process holds them, from rclone's own lines
        ("ERROR : <path>: Couldn't delete: remove ...: The process cannot access the file because it is being used by
        another process."), relative to their side's root, in order, once each."""
        out = []
        for l in (text or '').splitlines():
            m = re.search(r"ERROR : (.+?): Couldn't (?:delete|move|rename|remove)\b", l)
            if m and not m.group(1).startswith('Local file system at') and m.group(1) not in out:
                out.append(m.group(1))
        return out

    @staticmethod
    def _unreadable_here(text, local_root):
        """Of the files a run could not read, those on this machine's side: rclone's error names the absolute path it
        failed on ("read <path>: ..."), under local_root here, the host's own path there. A host-side file cannot be
        probed from here and counts as still held."""
        here = set()
        root = os.path.normcase(os.path.abspath(local_root)).replace('\\', '/').rstrip('/') + '/'
        for l in (text or '').splitlines():
            m = re.search(r'ERROR : (.+?): Failed to (?:copy|calculate src hash|read|open|hash)\b.*?(?:read|open) (.+?): ', l)
            if not m:
                continue
            path = os.path.normcase(m.group(2).strip()).replace('\\', '/')      # normcase first: on Windows it writes backslashes
            path = re.sub(r'^//\?/', '', path)
            if path.startswith(root):
                here.add(m.group(1))
        return here

    @staticmethod
    def _still_unreadable(root, files, tries=3, pause=5):
        """The files (relative to root) that still cannot be read after "tries" attempts "pause" seconds apart: a lock
        another process holds may be short. A file that is not here (the host's side) cannot be probed: unreadable."""
        left = list(files)
        for attempt in range(max(1, int(tries))):
            still = []
            for rel in left:
                try:
                    with open(os.path.join(root, *rel.split('/')), 'rb') as f:
                        f.read(1)
                except OSError:
                    still.append(rel)
            left = still
            if not left or attempt >= tries - 1:
                break
            time.sleep(pause)
        return left

    @staticmethod
    def _exclude_rule(rel):
        """An rclone filter pattern for one file, relative to the root: anchored, its glob characters escaped."""
        return '/' + re.sub(r'([\\*?\[\]{}])', r'\\\1', rel)

    @staticmethod
    def _listings_back(workdir, name=''):
        """A bisync that met a critical error renamed the pair's pre-run listings to .lst-err and left no .lst (hence
        "cannot find prior listings" next time); the rename keeps the listing's own time, so the time says nothing.
        The .lst-err files without a .lst beside them - of the pair whose listing names carry the repository's name
        when one is given (rclone writes the two paths into the name) - go back as .lst -> {path of the .lst: its
        bytes}; {} when there are none."""
        back = {}
        hint = re.sub(r'[^A-Za-z0-9!.-]', '_', str(name or ''))
        for err in glob.glob(os.path.join(workdir, '*.lst-err')):
            lst = err[:-len('-err')]
            if os.path.exists(lst) or (hint and hint not in os.path.basename(err)):
                continue
            try:
                with open(err, 'rb') as f:
                    data = f.read()
                os.replace(err, lst)
                back[lst] = data
            except OSError:
                continue
        return back

    @staticmethod
    def _listings_now(workdir):
        """The pair's listings as they are ({path of the .lst: its bytes}): a failure that left them in place (rclone
        in --resilient mode, a host-side file it could not open) keeps them as the pre-run baseline."""
        now = {}
        for lst in glob.glob(os.path.join(workdir, '*.lst')):
            try:
                with open(lst, 'rb') as f:
                    now[lst] = f.read()
            except OSError:
                continue
        return now

    @staticmethod
    def _entries_back(listings, files, prefixes=()):
        """After a run that left "files" out, their pre-run entries (the listings _listings_back saved) go back into
        the new .lst files: an excluded file is not listed, and would be new on both sides at the next run - a
        conflict with the name gone on both sides. prefixes: whole folders left out (the folders of open sessions) -
        every entry under one of them goes back, but the ones the new listing has (a session's marker travels).
        Binary: rclone's lines end in LF (a text-mode append on Windows writes CRLF and the name grows a CR).
        -> how many entries were put back."""
        n = 0
        names = [f'"{rel}"'.encode('utf-8') for rel in files]
        heads = [b' "' + ((str(a).strip('/') + '/').encode('utf-8') if str(a).strip('/') else b'') for a in prefixes]
        for lst, old in listings.items():
            try:
                with open(lst, 'rb') as f:
                    new = f.read()
            except OSError:
                continue
            missing = [nm for nm in names if nm not in new]
            add = [l.rstrip(b'\r') for l in old.split(b'\n') if any(l.rstrip(b'\r').endswith(nm) for nm in missing)]
            if heads:
                # the names the new listing holds already (the quoted name is the end of a line)
                listed = set()
                for l in new.split(b'\n'):
                    i = l.find(b' "')
                    if i >= 0 and not l.startswith(b'#'):
                        listed.add(l[i + 1:].rstrip(b'\r'))
                for l in old.split(b'\n'):
                    l = l.rstrip(b'\r')
                    i = l.find(b' "')
                    if i < 0 or l.startswith(b'#') or l in add:
                        continue
                    if any(l[i:].startswith(hd) for hd in heads) and l[i + 1:] not in listed:
                        add.append(l)
            if not add:
                continue
            with open(lst, 'ab') as f:
                if new and not new.endswith(b'\n'):
                    f.write(b'\n')
                f.write(b''.join(l + b'\n' for l in add))
            n += len(add)
        return n

    @staticmethod
    def _moved(text):
        """What a captured run moved, from rclone's own lines (-v): copies to the host and here, deletes on each side.
        A bisync queues each file with its direction; a resync copies in two phases, one per direction."""
        n = {'to_host': 0, 'to_here': 0, 'deleted_host': 0, 'deleted_here': 0}
        lines = (text or '').splitlines()
        if 'Resync is copying files to' in (text or ''):
            phase = None
            for l in lines:
                if 'Resync is copying files to' in l:
                    phase = 'to_here' if l.rstrip().endswith('Path1') else 'to_host'
                elif phase and re.search(r': Copied \((new|replaced existing)\)', l):
                    n[phase] += 1
            return n
        for l in lines:
            if 'Queue copy to' in l:
                n['to_host' if 'Path2' in l.split('Queue copy to', 1)[1][:12] else 'to_here'] += 1
            elif 'Queue delete' in l:
                n['deleted_here' if '- Path1' in l else 'deleted_host'] += 1
        if not any(n.values()):                       # a one-way copy: no queue lines, the per-file lines count
            n['to_host'] = sum(1 for l in lines if re.search(r': Copied \((new|replaced existing)\)', l))
            n['deleted_host'] = sum(1 for l in lines if re.search(r': Deleted$', l.rstrip()))
        return n

    @staticmethod
    def _moved_text(n):
        if n.get('git'):
            return n['git']
        parts = []
        if n.get('to_host'): parts.append(f'{n["to_host"]} to host')
        if n.get('to_here'): parts.append(f'{n["to_here"]} here')
        if n.get('deleted_host'): parts.append(f'{n["deleted_host"]} deleted there')
        if n.get('deleted_here'): parts.append(f'{n["deleted_here"]} deleted here')
        return ', '.join(parts) if parts else 'nothing to move'

    def _side_intact(self, ctx, h, entry, side):
        """Whether the side that lost more than half of its files is still a repository (its _cmr.* there and not
        empty): then the deletes are real and may be forced; a wiped or detached side is never followed."""
        if side == 'Path1':
            local = entry['local']
            if not any(os.path.isfile(os.path.join(local, f)) for f in ('_cmr.yaml', '_cmr.json')):
                return False
            for root, dirs, files in os.walk(local):
                if any(f not in ('_cmr.yaml', '_cmr.json') for f in files):
                    return True
            return False
        remote = entry['remote']
        if self._shell(h).strip() in ('powershell', 'pwsh'):
            path = str(remote).replace("'", "''")
            cmd = f"if ((Test-Path '{path}\\_cmr.yaml') -or (Test-Path '{path}\\_cmr.json')) {{ exit 0 }} else {{ exit 1 }}"
        else:
            q = self._sh_path(remote)
            cmd = f'test -f {q}/_cmr.yaml || test -f {q}/_cmr.json'
        r = self._cmd_run(ctx, h, cmd)
        if r.get('return', 0) > 0: return False
        rr = self._run_local(r['cmd'], capture=True, con=False, verbose=False, timeout=60)
        return rr.get('returncode', 1) == 0

    def _remote_empty(self, ctx, h, entry):
        """Whether the host's folder of the repository is missing or empty: a new pair, safe to seed from here."""
        remote = entry['remote']
        if self._shell(h).strip() in ('powershell', 'pwsh'):
            return False
        q = self._sh_path(remote)
        r = self._cmd_run(ctx, h, f'ls -A {q} 2>/dev/null | head -c 1')
        if r.get('return', 0) > 0: return False
        rr = self._run_local(r['cmd'], capture=True, con=False, verbose=False, timeout=60)
        return rr.get('returncode', 1) == 0 and not (rr.get('stdout') or '').strip()

    def _sync_repo_robust(self, ctx, h, name, entry, resync, resync_mode, unlock, dry_run, con, verbose, backup, retries,
                          transfers=None, progress=False, rules_first=None, later=None, areas=None):
        """The declared sync of one repository, run until it finishes or until nothing known cures it: a stale lock is
        dropped, rclone's delete guard is passed with --force when the side that lost the files is still a repository
        (the deleted files kept in the host's sync-backup artifact), a new pair is seeded from this machine, a transient
        error is tried again (retries), a file whose name the host cannot hold is left out for good. -> the result of the
        last run, with 'notes' (what was done), 'moved' and 'long_names' (the files left out for their names)."""
        notes, force, attempt = [], False, 0
        exclude, fix = [], None             # a run without the files another process holds, and their listing entries to put back
        # the files left out of this run on purpose - a conflict to decide later (later), the folders of the sessions
        # that are open (areas, left out by rules_first): their entries of the last good run go back into the new
        # listings after the run, so that each is one ordinary change at the next one (not new on both sides)
        later, areas = list(later or []), list(areas or [])
        kept = {}
        if (later or areas) and entry['method'] == 'bisync' and not dry_run and not resync:
            kept = self._listings_now(self._bisync_workdir(h, entry))
            exclude = [self._exclude_rule(f) for f in later]
        # the names the host cannot hold, found by an earlier run of this pair: left out from the start, named in the verdict
        long_names = self._long_names(h, name, entry) if entry['method'] == 'bisync' else []
        while True:
            attempt += 1
            began = time.time()                 # a time of day: the files an attempt leaves are newer than it
            r = self._sync_repo(ctx, h, name, entry, resync=resync, resync_mode=resync_mode, unlock=unlock, dry_run=dry_run,
                                con=con, verbose=verbose, backup=backup, force=force, capture=not dry_run,
                                exclude=[self._exclude_rule(f) for f in long_names] + list(exclude),
                                transfers=transfers, progress=progress, rules_first=rules_first)
            r['notes'] = notes
            r['long_names'] = list(long_names)
            if r.get('return', 0) == 0:
                notes += r.get('leftovers') or []           # the folders the run left behind, moved aside
                if not dry_run:
                    if fix:
                        listings, skipped = fix
                        self._entries_back(listings, skipped)
                        r['skipped'] = list(skipped)
                    if kept:
                        self._entries_back(kept, later, prefixes=areas)
                    r['moved'] = {'git': r['git']} if r.get('git') else self._moved(r.get('output', ''))
                    # a file changed on both sides since the last run: rclone keeps both copies as .conflict1/2 and
                    # the name itself is gone on both sides - the paths, for the verdict (from its renames: its warning
                    # "New or changed in both paths" also names files that are new on both sides and equal)
                    seen = []
                    for l in (r.get('output') or '').splitlines():
                        m = re.search(r': (.+?): Moved \(server-side\) to: (.+)\.conflict\d+$', l.rstrip())
                        if m and m.group(1) == m.group(2) and m.group(1) not in seen:
                            seen.append(m.group(1))
                    r['both_sides'] = seen
                    back = self._names_back(ctx, h, entry, r.get('output') or '', con, verbose) if seen else []
                    r['equal_times'] = back
                    if back:
                        notes.append(f'{len(back)} name(s) rclone took from both sides (equal times) put back')
                    if verbose and r.get('output'):
                        print(r['output'])
                return r
            if dry_run or entry['method'] != 'bisync' or attempt > retries + 3:
                return r
            said = (r.get('output') or '') + (r.get('error') or '')
            # the temporary files its interrupted transfers left go aside: the next attempt - or the next run - would
            # carry each to the other side as a new file (the two clocks may differ: two minutes of margin)
            margin = 120
            swept = self._sweep_partials(ctx, h, name, entry, began - margin, con, verbose)
            if swept:
                notes.append(f'{swept} temporary file(s) the stopped transfer left put aside')
                if con: print(f'    {notes[-1]}')
            # what the stopped run renamed while it worked through the files both sides changed goes back, each side
            # its own copy: no name stays missing because a run failed (2026-11-17)
            undone = self._undo_renames(ctx, h, entry, said, con, verbose)
            if undone:
                notes.append(f'{undone} name(s) the stopped run had renamed put back')
                if con: print(f'    {notes[-1]}')
            kind, detail = self._bisync_failure(said)
            if kind == 'held':
                # the run goes again without the file: its entries of the last good run stay, so it is one ordinary
                # change (or a conflict to decide) at the next run, when its process has let it go
                workdir = self._bisync_workdir(h, entry)
                listings = self._listings_back(workdir, name) or self._listings_now(workdir)
                new = [f for f in detail if self._exclude_rule(f) not in exclude]
                if listings and new:
                    exclude = list(exclude) + [self._exclude_rule(f) for f in new]
                    fix = (fix[0] if fix else listings, (list(fix[1]) if fix else []) + new)
                    notes.append(f'{len(new)} file(s) another process holds (it cannot be renamed or deleted) skipped this run, '
                                 f'synced next time: ' + ', '.join(new[:3]) + (' ...' if len(new) > 3 else ''))
                    if con: print(f'    {notes[-1]}')
                    continue
                kind = 'needs-resync'
            if kind == 'unreadable':
                # a file the host refused to make because its name is too long there reads as a failed copy too - no
                # process holds it, and no retry will ever cure it
                windows = self._shell(h).strip() in ('powershell', 'pwsh')
                too_long = [f for f in detail if self._name_too_long(f, windows) and f not in long_names]
                if too_long:
                    kind, detail = 'long-names', too_long
            if con:
                print(f'    attempt {attempt} failed ({kind}): {str(r.get("error", ""))[:200]}')
            if kind == 'long-names':
                # The name is remembered for this pair (beside its listings) and left out of every run from now on - the
                # verdict names it, and once renamed shorter it syncs again; the pre-run listings go back (a critical
                # error took them), so that the run goes on as it was (2026-11-11: a Russian title of 319 bytes stopped
                # a partial repository six times, each read as a file another process held)
                self._listings_back(self._bisync_workdir(h, entry), name)
                long_names += detail
                self._remember_long_names(h, name, entry, long_names)
                notes.append(f'{len(detail)} file(s) left out for good: the name is longer than {h["alias"]} allows '
                             f'({NAME_MAX} bytes) - ' + ', '.join(detail[:2]) + (' ...' if len(detail) > 2 else ''))
                if con: print(f'    {notes[-1]}')
                continue
            if kind == 'unreadable':
                # A file another process holds (a SQLite lock, an open document): rclone copied everything else, held
                # the deletions back and dropped the pair's listings - a dead pair until a resync, which would bring
                # deleted files back. Instead: the pre-run listings go back, the file is probed a few times (a short
                # lock), and when it stays unreadable the run goes again without it - the deletions and the rest
                # through - and its pre-run entries return to the listings, so that it is one ordinary change at the
                # next run (2026-11-01, proven on rclone 1.75).
                workdir = self._bisync_workdir(h, entry)
                listings = self._listings_back(workdir, name) or self._listings_now(workdir)
                if listings:
                    text = (r.get('output') or '') + (r.get('error') or '')
                    # what the stopped run had copied before it met the file (the run after it sees those files equal
                    # on both sides and counts them no more)
                    copied = len(re.findall(r': Copied \((?:new|replaced existing)\)', text))
                    if copied:
                        notes.append(f'{copied} file(s) copied before the run stopped')
                    here = self._unreadable_here(text, entry['local'])
                    on_host = [f for f in detail if f not in here]          # cannot be probed from here: still held
                    still = self._still_unreadable(entry['local'], [f for f in detail if f in here], tries=retries + 1)
                    still = [f for f in detail if f in still or f in on_host]
                    if not still:
                        notes.append(f'{len(detail)} file(s) another process held were readable again: tried again')
                        if con: print(f'    {notes[-1]}')
                        continue
                    exclude = [self._exclude_rule(f) for f in still]
                    fix = (listings, still)
                    notes.append(f'{len(still)} file(s) another process holds skipped this run, synced next time: '
                                 + ', '.join(still[:3]) + (' ...' if len(still) > 3 else ''))
                    if con: print(f'    {notes[-1]}')
                    continue
                kind = 'needs-resync'           # no listings to put back: the pair needs a person (below)
            if kind == 'lock' and not unlock:
                unlock = True
                notes.append('a stale lock dropped')
                continue
            if kind == 'too-many-deletes' and not force:
                side, gone, total = detail
                where = 'this machine' if side == 'Path1' else h['alias']
                if not self._side_intact(ctx, h, entry, side):
                    r['error'] = (f'{gone} of {total} files are gone from {where} and its folder is not a repository any more '
                                  f'(no _cmr.yaml, or empty): nothing forced - look at it before anything is deleted on the other side')
                    return r
                force, backup = True, True
                notes.append(f'{gone} of {total} files gone from {where}: the deletes forced (the host keeps its copies in its sync-backup artifact)')
                if con: print(f'    {notes[-1]}')
                continue
            if kind == 'needs-resync' and not resync:
                if self._remote_empty(ctx, h, entry):
                    resync, resync_mode = True, 'path1'
                    notes.append('a new pair: seeded from this machine (--resync --resync_mode=path1)')
                    if con: print(f'    {notes[-1]}')
                    continue
                # A run that rclone stopped renamed the pair's listings to .lst-err: they ARE the listings of its last
                # good run and go back - the pair has its base, and a resync is not what it needs (a resync brings
                # back every file deleted on one side since, and one side wins wherever the two differ)
                workdir = self._bisync_workdir(h, entry)
                if self._listings_back(workdir, name) or self._bisync_base(h, entry):
                    r['error'] = (f'{r.get("error", "")} - rclone stopped this run; the listings of the pair\'s last good run are '
                                  f'back in place and nothing needs a --resync: look at the cause above, then run the sync again')
                    return r
                r['error'] = (f'{r.get("error", "")} - the pair has no listings of a good run: read "cx host sync {h["alias"]} '
                              f'--repos={name} --resync --resync_mode=path1 --dry_run" (path1 = this machine wins, path2 = the '
                              f'host; a resync brings back the files deleted on one side) and run it')
                return r
            if kind in ('transient', 'cut') and attempt <= retries:
                notes.append('tried again' if kind == 'transient' else
                             'the run was cut before its end (rclone ended without a last word): tried again')
                time.sleep(5)
                continue
            return r

    @staticmethod
    def _check_summary(path, ignore=()):
        """rclone check --combined=<path> read: how many files are equal, missing on the host, missing here, different,
        in error; the conflict copies rclone's bisync left (<name>.conflict<n>) on either side. "ignore": the files the
        sync left out on purpose (another process holds them) - counted as skipped, not as a difference."""
        n = {'equal': 0, 'missing_host': 0, 'missing_here': 0, 'differ': 0, 'errors': 0, 'conflicts': [], 'skipped': 0}
        keys = {'=': 'equal', '-': 'missing_host', '+': 'missing_here', '*': 'differ', '!': 'errors'}
        ignored = set(ignore or ())
        try:
            with open(path, encoding='utf-8', errors='replace') as f:
                for line in f:
                    line = line.rstrip('\n')
                    if len(line) < 3 or line[1] != ' ' or line[0] not in keys:
                        continue
                    if line[2:] in ignored:
                        n['skipped'] += 1
                        continue
                    n[keys[line[0]]] += 1
                    if re.search(r'\.conflict\d+$', line[2:]):
                        n['conflicts'].append(line[2:])
        except OSError:
            n['errors'] = -1
        # conflict copies present on both sides are in step: noted, not a difference (a conflict made by this run is
        # judged by the run's own words - "New or changed in both paths" - in sync_)
        n['ok'] = n['errors'] == 0 and not (n['missing_host'] or n['missing_here'] or n['differ'])
        return n

    @staticmethod
    def _check_text(n):
        if n.get('errors', 0) < 0:
            return 'not read'
        note = f'; {len(n["conflicts"])} conflict copies to look at' if n.get('conflicts') else ''
        if n.get('ok'):
            return f'identical ({n["equal"]})' + note
        parts = []
        if n['missing_host']: parts.append(f'{n["missing_host"]} missing there')
        if n['missing_here']: parts.append(f'{n["missing_here"]} missing here')
        if n['differ']: parts.append(f'{n["differ"]} differ')
        if n['errors']: parts.append(f'{n["errors"]} unreadable')
        return 'DIFFERENCES: ' + ', '.join(parts) + note

    def _check_repo(self, ctx, h, name, entry, con, verbose, ignore=None, rules_first=None):
        """The two sides compared name by name and size by size (rclone check --size-only, the sync's own filters;
        one way for a copy): the proof that the repository is in step, independent of rclone's listings. -> the
        summary of _check_summary plus 'file' (the combined listing kept in the bisync workdir). "ignore": the files
        the sync skipped on purpose (another process holds them), not a difference."""
        method = entry['method']
        local = entry['local']
        rules = []
        if entry.get('artifacts'):
            r = self._selection_rules(local, entry['artifacts'])
            if r['return'] > 0:
                return {'ok': False, 'errors': -1, 'error': r['error']}
            rules = r['rules']
        workdir = self._bisync_workdir(h, entry)
        os.makedirs(workdir, exist_ok=True)
        combined = os.path.join(workdir, 'check-' + re.sub(r'[^A-Za-z0-9_.@-]', '_', name) + '.txt')
        extra = ['--size-only', '--combined', combined]
        if rules: extra.append('--ignore-case')
        if method == 'copy': extra.append('--one-way')
        for attempt in (1, 2):                      # a check that fails to run (a connection hiccup) is tried once more
            r = self._rclone(ctx, h, 'check', local, entry['remote'], whitelist=rules or None, blacklist=entry['blacklist'],
                             extra=extra, con=con, verbose=verbose, capture=True, accept=(0, 1), rules_first=rules_first)
            if r.get('return', 0) == 0:
                break
            time.sleep(3)
        if r.get('return', 0) > 0:
            return {'ok': False, 'errors': -1, 'error': r.get('error', 'rclone check failed'), 'file': combined}
        n = self._check_summary(combined, ignore or ())
        n['file'] = combined
        return n

    @staticmethod
    def _merge_index_lines(a, b, base=None, a_newer=True):
        """Two versions of a memory index merged. A line that names a memory file ("- [Title](file.md) - hook") is
        merged PER FILE (2026-11-09: a plain union kept both versions of a line two sides had changed - the new one
        and the old one - so an index could name one memory three times): the same line on both sides stays; with the
        index both sides started from (base), the side that changed a line wins over the side that did not, a line
        one side removed and the other did not change goes, a line one side changed wins over its removal; a line
        changed on both sides (or with no base) is taken from the newer copy (a_newer: the first). Several lines for
        one file in one version (left by an earlier union) count as its line that differs from the base, else its
        first. Every other line (a heading, a note) is kept as before: the lines of the first, then those of the
        second it does not have - nothing of either side is lost there. The order: the first's, then the second's
        new lines."""
        def parse(text):
            lines = text.rstrip('\n').split('\n') if text and text.strip() else []
            return [(l, (INDEX_TARGET.match(l).group(1) if INDEX_TARGET.match(l) else None)) for l in lines]

        def by_file(rows):
            d = {}
            for line, t in rows:
                if t is not None:
                    d.setdefault(t, []).append(line)
            return d

        def its(lines, was):
            if not lines:
                return None
            changed = [l for l in lines if l != was]
            return changed[0] if (changed and was is not None) else lines[0]

        ra, rb = parse(a), parse(b)
        da, db = by_file(ra), by_file(rb)
        do = by_file(parse(base)) if base is not None else None

        def choose(t):
            was = its(do.get(t, []), None) if do is not None else None
            la, lb = its(da.get(t, []), was), its(db.get(t, []), was)
            if la == lb:
                return la
            if la is None:
                return None if (was is not None and lb == was) else lb
            if lb is None:
                return None if (was is not None and la == was) else la
            if was is not None and la == was:
                return lb
            if was is not None and lb == was:
                return la
            return la if a_newer else lb

        def key(line, t):
            return ('file', t) if t is not None else ('line', line)

        out, done = [], set()                       # [(line, key)] in the first's order
        for line, t in ra:
            if t is None:
                out.append((line, key(line, t)))
            elif t not in done:
                done.add(t)
                pick = choose(t)
                if pick is not None:
                    out.append((pick, key(line, t)))

        # the second's lines the first has not: each after the line it follows there (and after the first's own new
        # lines at that place), so that a kept line stays where it was
        theirs = {key(line, t) for line, t in rb}
        pos = 0
        for line, t in rb:
            k = key(line, t)
            at = next((i for i, (_, kk) in enumerate(out) if kk == k), None)
            if at is not None:
                pos = at + 1
                continue
            if t is None and not line.strip():
                continue
            if t is not None:
                if t in done:
                    continue
                done.add(t)
                line = choose(t)
                if line is None:
                    continue
            while pos < len(out) and out[pos][1] not in theirs:
                pos += 1
            out.insert(pos, (line, k))
            pos += 1
        return '\n'.join(l for l, _ in out).rstrip('\n') + '\n'

    def _index_base_file(self, h, entry, name, rel):
        """Where the copy of a memory index after the last good sync is kept: beside the bisync listings of the host,
        <workdir>/memory-base/<repository>/<path in it>."""
        return os.path.join(self._bisync_workdir(h, entry), MEMORY_BASE, re.sub(r'[^A-Za-z0-9_.@-]+', '_', name), *rel.split('/'))

    def _remember_sync(self, h, selected, problems, full):
        """The verdict of a host's sync (2026-11-09), kept beside its bisync listings (SYNC_RECORD): the last run - when,
        SUCCESS or not, all the repositories of its sync block or a part (--repos) - and when the last full one
        succeeded. Nothing is written where that folder is not (no bisync of the host ever ran here)."""
        workdir = self._bisync_workdir(h, selected[0][1]) if selected else ''
        if not workdir or not os.path.isdir(workdir):
            return
        path = os.path.join(workdir, SYNC_RECORD)
        try:
            with open(path, encoding='utf-8') as f:
                rec = json.load(f)
        except (OSError, ValueError):
            rec = {}
        rec = rec if isinstance(rec, dict) else {}
        now = time.time()
        stamp = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now))
        rec['last'] = {'at': now, 'time': stamp, 'ok': not problems, 'all': bool(full), 'repos': [n for n, _ in selected],
                       'problems': [str(p)[:300] for p in problems[:6]]}
        if not problems and full:
            rec['last_ok'] = {'at': now, 'time': stamp}
        # each repository's own state (2026-11-17: one pair of a host had failed for four days while the runs of its
        # other repositories said SUCCESS): when it last ran, when it last ran well, what was in the way
        state = rec.get('repos') if isinstance(rec.get('repos'), dict) else {}
        for n, _ in selected:
            mine = [str(p) for p in problems if str(p).startswith(f'{h["alias"]} / {n}:')]
            was = state.get(n) if isinstance(state.get(n), dict) else {}
            state[n] = {'at': now, 'time': stamp, 'ok': not mine,
                        'ok_at': now if not mine else was.get('ok_at'), 'ok_time': stamp if not mine else was.get('ok_time'),
                        'problem': mine[0][len(h['alias']) + len(n) + 5:][:200] if mine else ''}
        rec['repos'] = state
        try:
            with open(path + '.tmp', 'w', encoding='utf-8') as f:
                json.dump(rec, f, indent=1)
            os.replace(path + '.tmp', path)
        except OSError:
            pass

    def _sync_state(self, h):
        """How a host's repositories were last synced with this machine, from the record a sync keeps beside the
        pair's listings (SYNC_RECORD) -> (a few words for the list, the facts for a page):
          '-'                                   nothing of it was synced from here (or it declares no sync);
          'ok 11-17 12:39'                      every repository went well at its last run - the time of the one synced
                                                longest ago;
          '! my-repo (ok 11-13 20:09)'              the last run of that repository failed or stopped at conflicts: the two
                                                sides are apart since the time in brackets ("never": no good run kept).
        The facts: {'ok': bool, 'failed': [{'repository', 'ok_time', 'problem'}], 'time': the time shown}."""
        try:
            entries = self._sync_entries(h)
        except Exception:
            entries = {}
        if not entries:
            return '-', {}
        try:
            with open(os.path.join(self._bisync_workdir(h, next(iter(entries.values()))), SYNC_RECORD), encoding='utf-8') as f:
                rec = json.load(f)
        except (OSError, ValueError):
            return '-', {}
        if not isinstance(rec, dict):
            return '-', {}

        def short(stamp):
            return str(stamp or '')[5:16] if stamp else 'never'

        repos = rec.get('repos') if isinstance(rec.get('repos'), dict) else {}
        known = {n: r for n, r in repos.items() if n in entries and isinstance(r, dict)}
        if known:
            failed = [{'repository': n, 'ok_time': r.get('ok_time') or '', 'problem': r.get('problem') or ''}
                      for n, r in sorted(known.items()) if not r.get('ok')]
            if failed:
                text = '! ' + ', '.join(f'{x["repository"]} (ok {short(x["ok_time"])})' for x in failed[:2])
                return text + (' ...' if len(failed) > 2 else ''), {'ok': False, 'failed': failed, 'time': failed[0]['ok_time']}
            oldest = min((r.get('ok_time') or r.get('time') or '' for r in known.values()), default='')
            return 'ok ' + short(oldest), {'ok': True, 'failed': [], 'time': oldest}
        # a record of before 2026-11-17: the host's last run as a whole
        last = rec.get('last') if isinstance(rec.get('last'), dict) else {}
        if not last:
            return '-', {}
        if last.get('ok'):
            return 'ok ' + short(last.get('time')), {'ok': True, 'failed': [], 'time': last.get('time') or ''}
        when = (rec.get('last_ok') or {}).get('time') if isinstance(rec.get('last_ok'), dict) else ''
        names = [n for n in (last.get('repos') or []) if n in entries] or list(last.get('repos') or [])
        failed = [{'repository': n, 'ok_time': when or '', 'problem': '; '.join(str(p) for p in (last.get('problems') or [])[:1])}
                  for n in names]
        return ('! ' + ', '.join(names[:2]) + (' ...' if len(names) > 2 else '') + f' (ok {short(when)})',
                {'ok': False, 'failed': failed, 'time': when or ''})

    def _remember_index_bases(self, h, name, entry):
        """After a good sync (both sides checked equal): a copy of every memory index of the repository, the base of
        the next merge (_merge_index_lines). The indexes are found in the bisync listing of this machine's side (no walk
        of the repository); a copy is written only when it changed -> how many were written."""
        workdir = self._bisync_workdir(h, entry)
        prefix = re.sub(r'[:\\/]', '_', os.path.normpath(entry['local'])) + '..'
        try:
            lists = [os.path.join(workdir, n) for n in os.listdir(workdir) if n.startswith(prefix) and n.endswith('.path1.lst')]
        except OSError:
            return 0
        if not lists:
            return 0
        written = 0
        with open(max(lists, key=os.path.getmtime), encoding='utf-8', errors='replace') as f:
            for line in f:
                m = re.search(r'"(.+)"\s*$', line)
                if not m or os.path.basename(m.group(1)) != 'MEMORY.md':
                    continue
                rel = m.group(1)
                src = os.path.join(entry['local'], *rel.split('/'))
                dst = self._index_base_file(h, entry, name, rel)
                try:
                    with open(src, 'rb') as s:
                        data = s.read()
                    if os.path.isfile(dst):
                        with open(dst, 'rb') as d:
                            if d.read() == data:
                                continue
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    with open(dst + '.tmp', 'wb') as d:
                        d.write(data)
                    os.replace(dst + '.tmp', dst)
                    written += 1
                except OSError:
                    continue
        return written

    def _settle_index_conflicts(self, ctx, h, name, entry, conflicts, con, verbose):
        """Conflict copies of a memory index (MEMORY.md.conflict1 / .conflict2: two sessions wrote one index between two
        syncs) merged into MEMORY.md - per memory file against the index both sides started from when its copy was kept
        (_remember_index_bases), else by line union for the lines and the newer copy for a line both changed -,
        written here and put on the host with the same time (so the next bisync sees one equal file), the copies removed
        on both sides. Other conflicts are left for a person. -> the list of indexes merged."""
        local, remote = entry['local'], entry['remote']
        merged = []
        by_base = {}
        for path in conflicts:
            m = re.match(r'^(.*?)\.conflict\d+$', path)
            if m and os.path.basename(m.group(1)) == 'MEMORY.md':
                by_base.setdefault(m.group(1), []).append(path)
        for base, copies in sorted(by_base.items()):
            versions = []                           # (text, time): conflict1 is this machine's, conflict2 the host's
            for c in sorted(copies):
                lp = os.path.join(local, *c.split('/'))
                if os.path.isfile(lp):
                    with open(lp, encoding='utf-8', errors='replace') as f:
                        versions.append((f.read(), os.path.getmtime(lp)))
            lp = os.path.join(local, *base.split('/'))
            if os.path.isfile(lp):
                with open(lp, encoding='utf-8', errors='replace') as f:
                    versions.insert(0, (f.read(), os.path.getmtime(lp)))
            if not versions:
                continue
            start = None
            kept = self._index_base_file(h, entry, name, base)
            if os.path.isfile(kept):
                with open(kept, encoding='utf-8', errors='replace') as f:
                    start = f.read()
            text, when = versions[0]
            for other, other_when in versions[1:]:
                text = self._merge_index_lines(text, other, base=start, a_newer=when >= other_when)
                when = max(when, other_when)
            os.makedirs(os.path.dirname(lp), exist_ok=True)
            with open(lp, 'w', encoding='utf-8', newline='\n') as f:
                f.write(text)
            r = self._rclone(ctx, h, 'copyto', lp, remote + '/' + base, con=False, verbose=verbose, capture=True)
            if r.get('return', 0) > 0:
                if con: print(f'WARNING: {base} merged here, not put on {h["alias"]}: {r.get("error")}')
                continue
            for c in copies:
                cp = os.path.join(local, *c.split('/'))
                if os.path.isfile(cp):
                    os.remove(cp)
                q = self._sh_path(remote + '/' + c) if self._shell(h).strip() not in ('powershell', 'pwsh') else None
                if q:
                    rr = self._cmd_run(ctx, h, f'rm -f {q}')
                    if rr.get('return', 0) == 0:
                        self._run_local(rr['cmd'], capture=True, con=False, verbose=False, timeout=60)
            merged.append(base)
            if con: print(f'    {base}: {len(copies)} conflict copies merged per memory file ' +
                          ('against the index of the last good sync' if start is not None else '(no index of a last good sync kept: '
                           'the newer copy for a line both changed)') + ', the same file on both sides')
        return merged

    @staticmethod
    def _banner(ok, summary, word=None):
        """STATUS: SUCCESS or STATUS: FAILED in large letters (or another word: CONFLICTS!), with the summary under it."""
        font = {'S': (' ###', '#   ', ' ## ', '   #', '### '), 'U': ('#  #', '#  #', '#  #', '#  #', ' ## '),
                'C': (' ###', '#   ', '#   ', '#   ', ' ###'), 'E': ('####', '#   ', '### ', '#   ', '####'),
                'F': ('####', '#   ', '### ', '#   ', '#   '), 'A': (' ## ', '#  #', '####', '#  #', '#  #'),
                'I': ('###', ' # ', ' # ', ' # ', '###'), 'L': ('#   ', '#   ', '#   ', '#   ', '####'),
                'D': ('### ', '#  #', '#  #', '#  #', '### '), '!': ('#', '#', '#', ' ', '#'),
                'O': (' ## ', '#  #', '#  #', '#  #', ' ## '), 'N': ('#  #', '## #', '# ##', '#  #', '#  #'),
                'T': ('###', ' # ', ' # ', ' # ', ' # ')}
        word = word or ('SUCCESS!' if ok else 'FAILED!')
        rows = ['  '.join(font[c][i] for c in word) for i in range(5)]
        line = '=' * 100
        # the summary wrapped at the line's width, a problem per line
        text = []
        for part in summary.split(' | '):
            text += textwrap.wrap(part, 100) or ['']
        return '\n'.join([line, 'STATUS:'] + rows + text + [line])

    def _after_partial(self, ctx, h, name, entry, rules, how, con, verbose):
        """After a partial repository reached a host: PARTIAL.md there, and the repository indexed (plugged the first time)."""
        r = self._write_partial_note(ctx, h, name, entry['remote'], entry['artifacts'], rules, how, verbose)
        if r['return'] > 0 and con:
            print(f'WARNING: {PARTIAL_NOTE} was not written on {h["alias"]}: {r.get("error")}')
        r = self._index_on_host(ctx, h, name, entry['remote'], con, verbose)
        if self.cm.catch_error(r): return r
        return {'return': 0}

    def _posix_path_check(self, h, path, what):
        """A path on a host that is not Windows never starts with a drive: such a path is a Windows one, most often
        made by Git Bash out of a path that started with "/" (MSYS turns /home/u/x into C:/Program Files/Git/home/u/x)
        - copied there it would land in a folder of that name under the login's home (2026-12-26, on a shared node)."""
        system = str(h['desc'].get('os') or '').lower()
        if system in ('', 'windows') or not re.match(r'^[A-Za-z]:[\\/]', str(path or '')):
            return {'return': 0}
        msys = ' - Git Bash turned a path that started with "/" into this one: MSYS_NO_PATHCONV=1 before the command keeps it' \
            if re.match(r'^[A-Za-z]:[\\/]Program Files[\\/]Git[\\/]', str(path)) else ''
        return self.cm.error(f'host "{h["alias"]}" is not a Windows host, and {what} is a Windows path: {path}{msys}')

    def _rclone_ssh(self, h):
        """The ssh rclone's sftp runs for a host (task rclone-to-ssh): target and options - and, for a host whose
        connection is shared (access: share), ssh_command: the ssh of that connection (wsl.exe ... ssh, or ssh) with
        its socket, the login given by -o User= and the target the address alone: a gateway's login names its
        target after a colon (user:target@gateway), which sftp and rclone's remote would take for a path. rclone
        puts "-s sftp" after the target, which OpenSSH takes and plink does not: a plink-shared connection carries
        commands only (2026-12-26)."""
        if not self._shared(h):
            return self._ssh_parts(h)
        w = self._share_way(h)
        if w['return'] > 0: return w
        if w['way'] == 'plink':
            return self.cm.error(f'host "{h["alias"]}": its connection is shared by plink, which carries commands but '
                                 f'not rclone\'s sftp - push, pull and sync need share: wsl (or ssh); "cx host run '
                                 f'{h["alias"]} --script" goes through plink')
        r = self._share_parts(h)
        if r['return'] > 0: return r
        acc = h['desc'].get('access') or {}
        q = self.cm.utils.files.quote_path
        user = acc.get('user')
        options = r['options'] + (' -o ' + q(f'User={user}') if user else '')
        return {'return': 0, 'target': str(acc.get('address') or h['alias']), 'options': options.strip(),
                'ssh_command': ' '.join(w['exe']), 'share': w['way']}

    def _rclone(self, ctx, h, command, local, remote_path, whitelist=None, blacklist=None, extra=None,
                con=True, verbose=False, workdir=None, unlock=False, from_remote=False, capture=False, accept=(0,),
                progress=False, label='', _log=None, rules_first=None):
        """rclone <command> local -> host (host -> local with from_remote), through the task rclone-to-ssh (which
        sets rclone up if needed). capture: rclone's output comes back in 'output' instead of the console; accept:
        the return codes that are not an error (rclone check answers 1 when the sides differ); progress: rclone logs
        into a file whose statistics (every 10 s) are shown as one line each while it runs (_FollowRclone) - with
        capture, the log is the output; without, every line of it is shown as it comes."""
        r = self._rclone_ssh(h)
        if r['return'] > 0: return r

        log = None
        if progress and con:
            fd, log = tempfile.mkstemp(prefix='cmeta-sync-', suffix='.log')
            os.close(fd)
            extra = list(extra or []) + ['--log-file', log, '--stats', PROGRESS_EVERY, '--stats-log-level', 'NOTICE']
            try:
                with _FollowRclone(log, label or command, relay_all=not capture):
                    return self._rclone(ctx, h, command, local, remote_path, whitelist=whitelist, blacklist=blacklist,
                                        extra=extra, con=con, verbose=verbose, workdir=workdir, unlock=unlock,
                                        from_remote=from_remote, capture=capture, accept=accept, progress=False,
                                        label=label, _log=log, rules_first=rules_first)
            finally:
                try:
                    os.remove(log)
                except OSError:
                    pass

        ii = {
            'category': self.cmeta['uses_categories']['task'],
            'command': 'run',
            'arg1': self.cmeta['uses_artifacts']['task::rclone-to-ssh'],
            **({'ssh_command': r['ssh_command']} if r.get('ssh_command') else {}),
            'rclone_command': command,
            'local_dir': local,
            'remote': f'{r["target"]}:{self._sftp_path(remote_path)}',
            'ssh_options': r['options'],
            'blacklist': list(blacklist or []),
            'whitelist': list(whitelist or []),
            'progress': False,
            'unparsed': list(extra or []),
            'con': con,
            'verbose': verbose,
            # -q of the host command reaches the task: rclone is set up without asking (the cache may have been cleaned)
            'quiet': bool(ctx['control'].get('quiet', False)),
        }
        if workdir: ii['workdir'] = workdir
        if unlock: ii['unlock'] = True
        if from_remote: ii['from_remote'] = True
        if rules_first: ii['rules_first'] = list(rules_first)   # before the two lists: the folders of open sessions
        if capture:
            ii['capture'] = True
            ii['unparsed'] = list(ii['unparsed']) + ['--color', 'never']      # the paths it names, read as they are

        # The lists go to rclone-to-ssh as files, one entry per line (its whitelist_from / blacklist_from): its inline
        # form splits every entry at its commas (for --blacklist=a,b,c on a command line), so a path with a comma
        # ("War with Nature, Russia, etc/...") became three filters - one of them "- Russia", which left out every
        # file and folder of that name (2026-11-11)
        lists = []
        try:
            for key in ('whitelist', 'blacklist'):
                if ii[key]:
                    fd, path = tempfile.mkstemp(prefix=f'cmeta-sync-{key}-', suffix='.txt')
                    lists.append(path)
                    with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
                        f.write(''.join(str(e) + '\n' for e in ii[key]))
                    ii[key + '_from'], ii[key] = path, []
            rr = self.cm.access(ii)
        finally:
            for path in lists:
                try:
                    os.remove(path)
                except OSError:
                    pass
        if self.cm.catch_error(rr): return rr
        logged = ''
        if _log:                                        # --progress: what rclone said went into its log file
            try:
                with open(_log, encoding='utf-8', errors='replace') as f:
                    logged = f.read()
            except OSError:
                pass
        output = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', logged + (rr.get('stdout') or '') + (rr.get('stderr') or ''))
        if rr.get('returncode', 0) not in accept:
            # the cause from rclone's own words, for the table and the verdict
            # (not the empty header line of a statistics block, logged at NOTICE with --progress)
            tail = [l.split(' : ', 1)[-1].strip() for l in output.splitlines()
                    if ('ERROR' in l or 'NOTICE' in l) and not STATS_START.match(l)]
            tail = [l for l in tail if l and 'Skipped' not in l][-2:]
            r = self.cm.error(f'rclone {command} returned {rr.get("returncode")}' + (': ' + ' | '.join(tail) if tail else ''))
            r['output'] = output
            r['returncode'] = rr.get('returncode')
            return r
        return {'return': 0, 'cmd': rr.get('cmd'), 'returncode': rr.get('returncode', 0), 'output': output}

    ############################################################
    # Output
    ############################################################

    def _address_text(self, h):
        t = h['type']
        acc = h['desc'].get('access') or {}
        if t == 'ssh':
            if self._here(h): return 'this machine'
            addr = acc.get('address') or h['alias']
            return f'{acc["user"]}@{addr}' if acc.get('user') else str(addr)
        if t == 'wsl':
            return f'wsl {acc.get("distro", "?")}' + (f' via {h["via"]}' if h.get('via') else '')
        if t == 'docker':
            return f'{self._engine(h)} {acc.get("container") or h["alias"]}' + (f' via {h["via"]}' if h.get('via') else '')
        if t in ('adb', 'usb'):
            via_list = h.get('via_list') or []
            if t == 'adb':
                text = f'adb {acc.get("serial", "?")}'
            else:
                usb, _ = usb_access_of(h['desc'])
                text = f'usb {usb_declared_text(usb)}' if usb else 'usb ?'
            if len(via_list) <= 1:
                return text + (f' via {h["via"]}' if h.get('via') else '')
            # a device that moves: where it is when a parent sees it; else only that it moves, and where it may be
            if h.get('via_seen'):
                return text + f' via {h["via"]} (moves)'
            return text + ' (moves: ' + ', '.join(via_list) + ')'
        if t == 'ios':
            return f'ios {acc.get("udid", "?")}' + (f' via {h["via"]}' if h.get('via') else '')
        return '?'

    @staticmethod
    def _os_short(h):
        """One word for the OS: the declared "os:" (ubuntu, windows, macos, android), else a guess from the probed one."""
        declared = str((h.get('desc') or {}).get('os') or '').strip()
        if declared:
            return declared.lower()
        probed = str((h.get('state') or {}).get('os') or '').lower()
        for word in ('ubuntu', 'debian', 'fedora', 'windows', 'android', 'macos'):
            if word in probed:
                return word
        if 'darwin' in probed or 'mac os' in probed:
            return 'macos'
        return probed.split()[0] if probed else '-'

    def _row(self, h, with_status):
        st = h['state'] or {}
        os_text = st.get('os', '-')
        probed = st.get('probed_at', '-')
        if probed != '-':
            probed = probed[:16].replace('T', ' ')
        # a device that moves between machines: its own machine, then where it is - "@ <parent>" when a
        # parent sees it now, "(moves)" when none does, "@ <parent>?" when not asked (last seen there)
        machine = h['machine'] or '-'
        if len(h.get('via_list') or []) > 1:
            if h.get('via_seen'):
                machine += ' @ ' + h['via']
            elif h.get('via_seen') is False:
                machine += ' (moves)'
            else:
                machine += ' @ ' + (h.get('via') or '?') + '?'
        row = {
            'alias': h['alias'],
            'type': h['type'],
            'machine': machine,
            'machine_ref': str(h['desc'].get('machine') or ''),    # the declared cRef: a page links the machine's record
            'os': os_text if len(os_text) <= 26 else os_text[:25] + '~',
            'os_short': self._os_short(h),
            'sudo': st.get('sudo', '-'),
            'docker': self._tool_text(st.get('docker')),
            'podman': self._tool_text(st.get('podman')),
            'cmeta': st.get('cmeta_version', '-'),
            'aops': st.get('aops_version') or self._aops_version(st.get('repos') or {}) or ('none' if probed != '-' else '-'),
            # the Python cx runs on there ("3.14.7", "3.15.2t" without the GIL), recorded by a probe since 2026-11-06
            'python': st.get('cmeta_python') or '-',
            'probed': probed,
        }
        # how its repositories were last synced with this machine: "ok <when>", or "! <repository> ..." for one whose
        # last run failed or stopped (the record of the sync, _remember_sync)
        row['synced'], row['sync'] = self._sync_state(h)
        row['projects'] = self._project_rows(h)
        # its ssh server is the portable one the task start-after-restart keeps (cx host autostart <host> on --ssh)
        row['ssh_kept'] = h['type'] == 'ssh' and str((h['desc'].get('access') or {}).get('server') or '') == KEEPER
        # the other accounts its record declares (users: <name>: ...), by name: what --as=<account> may be given, and
        # what a page offers beside the host's own login
        row['accounts'] = self._accounts(h)
        if h.get('project'): row['project'] = h['project']
        # for programs that show the fleet (a web page): what the console prints in ADDRESS, and the artifact itself
        row['address'] = self._address_text(h)
        row['uid'] = str((h.get('cmeta') or {}).get('artifact') or h.get('uid') or '').split(',')[-1]
        row['tags'] = list((h.get('cmeta') or {}).get('tags') or [])
        row['made'] = bool((h.get('desc') or {}).get('made_from'))
        # where it runs (2026-11-22): the host it is reached through - the machine of a container or a WSL instance,
        # the parent of a phone - a container's engine and the template an instance was made from; a page folds the
        # instances under their machine
        row['via'] = str(h.get('via') or '')
        if h['type'] == 'docker':
            row['engine'] = self._engine(h)
        if row['made']:
            row['template'] = str(((h.get('desc') or {}).get('made_from') or {}).get('template') or '')
        row['retired'] = self._retired(h)
        if with_status or row['retired']:
            row['status'] = 'retired' if row['retired'] else (h.get('status') or '-')
            if h.get('status_time') is not None:
                row['status_time'] = round(h['status_time'], 2)
            if h.get('ssh') is not None:
                row['ssh'] = 'retired' if row['retired'] else h['ssh']      # the ssh server (_ssh_server_status)
            if h.get('parents'):
                row['parents'] = list(h['parents'])
            if h.get('why'):
                row['why'] = h['why']                   # why a check failed, in the words of its program (ssh)
        return row

    @staticmethod
    def _status_details(hosts):
        """{alias: [lines]} - printed under a host's row with -v (a moving device: what each parent answered)."""
        return {h['alias']: list(h['parents']) for h in hosts if h.get('parents')}

    @staticmethod
    def _aops_version(repos):
        """The _cmr.yaml version of the cMeta AOPS repository among a host's probed repositories, or None:
        by the artifact UID when the probe recorded it, else by the folder name (<owner>@cmeta-aops)."""
        if not isinstance(repos, dict):
            return None
        by_name = None
        for name, entry in repos.items():
            if not isinstance(entry, dict):
                continue
            artifact = str(entry.get('artifact') or '')
            if artifact.split(',')[-1].strip() == AOPS_REPO_UID:
                return str(entry.get('version') or '?')
            n = str(name).lower()
            if n == AOPS_REPO_NAME or n.endswith('@' + AOPS_REPO_NAME):
                by_name = str(entry.get('version') or '?')
        return by_name

    def _print_table(self, columns, rows, details=None, projects=None):
        """The table; `projects` = {first cell (the host): [project rows]} aligned in the same columns under
        that row (their "extra" text after the last column); `details` = {host: [lines]} printed indented."""
        keys = {'HOST': 'alias', 'TYPE': 'type', 'MACHINE': 'machine', 'STATUS': 'status', 'OS': 'os',
                'SUDO': 'sudo', 'DOCKER': 'docker', 'PODMAN': 'podman', 'CMETA': 'cmeta', 'AOPS': 'aops',
                'PYTHON': 'python', 'PROBED': 'probed'}
        table = []
        for row in rows:
            if isinstance(row, dict):
                table.append([str(row.get(keys.get(c, c.lower()), '-')) for c in columns])
            else:
                table.append([str(x) for x in row])
        sub = {host: [([str(p.get(keys.get(c, c.lower()), '')) for c in columns], str(p.get('extra', '')))
                      for p in lines] for host, lines in (projects or {}).items()}
        widths = [len(c) for c in columns]
        for row in table + [cells for lines in sub.values() for cells, _ in lines]:
            for i, cell in enumerate(row):
                widths[i] = max(widths[i], len(cell))
        fmt = '  '.join('{:<' + str(w) + '}' for w in widths)
        print(fmt.format(*columns).rstrip())
        for row in table:
            print(fmt.format(*row).rstrip())
            for cells, extra in sub.get(row[0], []):
                line = fmt.format(*cells)
                print((line + '  ' + extra).rstrip() if extra else line.rstrip())
            for line in (details or {}).get(row[0], []) or []:
                print('    * ' + str(line))
