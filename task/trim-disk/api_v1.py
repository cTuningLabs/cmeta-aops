"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

trim-disk: the disks are told which blocks of their file systems are free (TRIM, "discard").

Deleting a file only marks its blocks as free; the disk does not know, and keeps the data. After a trim an SSD can
erase them (it writes faster and lives longer), a virtual disk gives the space back to its host, and the deleted data
is gone from the disk for good. Most systems do it by themselves once a week; this task says so, and does it now.

Linux:   fstrim (tool/fstrim), through sudo; what a disk can do is read from lsblk, without root.
Windows: defrag.exe <drive> /L ("retrim"), as an administrator (Windows asks: UAC).
macOS:   the system trims an Apple SSD by itself and has no command for it: the task says so and changes nothing.

    cx task run trim-disk                     # the report
    cx task run trim-disk run                 # trim every file system that takes it
    cx task run trim-disk run --volume=/      # this one alone (Windows: --volume=D:)
"""

import ctypes
import json
import os
import re
import subprocess
import sys

from task_c36be4b9314a45e0.api.ctask import InitCTask

# lsblk names a swap area in the place of a mount point
NOT_A_FOLDER = ('', '[SWAP]')

# What PowerShell prints for the report: the lettered volumes, and the switch and the schedule of Windows itself
WINDOWS_LOOK = (
    "$v = @(Get-Volume | Where-Object { $_.DriveLetter -and $_.FileSystem -and $_.DriveType -eq 'Fixed' } | ForEach-Object { "
    "$m = ''; try { $m = [string](Get-Partition -DriveLetter $_.DriveLetter -ErrorAction Stop | Get-Disk | Get-PhysicalDisk).MediaType } catch {}; "
    "@{ volume = [string]$_.DriveLetter + ':'; fstype = [string]$_.FileSystem; media = $m } }); "
    "$t = ''; try { $t = [string](Get-ScheduledTask -TaskName ScheduledDefrag -ErrorAction Stop).State } catch {}; "
    "$off = ''; try { $off = [string](Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\FileSystem' -ErrorAction Stop).DisableDeleteNotification } catch {}; "
    "ConvertTo-Json -Compress -Depth 4 @{ volumes = $v; schedule = $t; off = $off }"
)


##############################################################################################################
# Text of the programs into facts: pure functions, tested offline

def read_lsblk(text):
    """The mounted file systems of `lsblk -J -b -o NAME,FSTYPE,MOUNTPOINT,DISC-MAX,RO`: a list of {volume, fstype, trim}.
    trim: the disk takes discards (DISC-MAX is not 0) and the device is not read-only. The numbers are text in the JSON
    of an older lsblk, and so is the yes/no of RO."""
    found, seen = [], set()

    def walk(devices):
        for d in devices or []:
            where = d.get('mountpoint') or ''
            if where not in NOT_A_FOLDER and where not in seen:
                seen.add(where)
                read_only = str(d.get('ro')).lower() in ('1', 'true')
                found.append({'volume': where, 'fstype': d.get('fstype') or '', 'trim': number(d.get('disc-max')) > 0 and not read_only})
            walk(d.get('children'))

    try:
        walk(json.loads(text).get('blockdevices'))
    except (ValueError, AttributeError):
        return None
    return sorted(found, key = lambda x: x['volume'])


def number(value):
    m = re.match(r'\s*(\d+)', str(value if value is not None else ''))
    return int(m.group(1)) if m else 0


def read_fstrim(text):
    """The bytes of `fstrim -v`: "/: 241.9 GiB (259721052160 bytes) trimmed"; None when the line is not there."""
    m = re.search(r'\((\d+) bytes\)', text)
    return int(m.group(1)) if m else None


def read_windows(text):
    """The answer of WINDOWS_LOOK: (volumes, what Windows does by itself), None when it is no such answer. A disk of
    Windows says no more than its kind: a hard disk (HDD) takes no trim, any other is asked by the trim itself."""
    try:
        d = json.loads(text[text.index('{'):])
    except ValueError:
        return None
    rows = d.get('volumes') or []
    rows = rows if isinstance(rows, list) else [rows]
    volumes = [{'volume': r['volume'], 'fstype': r.get('fstype') or '', 'trim': (r.get('media') or '').upper() != 'HDD'} for r in rows]
    automatic = {'by': 'the scheduled task ScheduledDefrag', 'on': (d.get('schedule') or '').lower() in ('ready', 'running'),
                 'trim_switched_off': str(d.get('off') or '0') != '0'}
    return sorted(volumes, key = lambda x: x['volume']), automatic


def same_volume(a, b, windows):
    """Do two words name one volume? "d", "D:" and "D:\\" do on Windows; a mount point elsewhere, its last "/" or not."""
    if windows:
        return a.strip().rstrip('\\/:').upper() == b.strip().rstrip('\\/:').upper()
    return (a.rstrip('/') or '/') == (b.rstrip('/') or '/')


def size(n):
    """1000-based, as disks are sold: 259721052160 -> "259.7 GB"."""
    for unit, one in (('TB', 1e12), ('GB', 1e9), ('MB', 1e6)):
        if n >= one:
            return '%.1f %s' % (n / one, unit)
    return '%d bytes' % n


class CTask(InitCTask):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def run(self,
            ctx: dict,                  # cMeta context
            action: str = 'status',     # status (a report, nothing changed) or run (trim now)
            volume: str = '',           # run: this file system alone (/, /home; Windows: D:) - else every one that takes a trim
    ):
        """
        The free blocks of the disks given back to the disks (TRIM): a report, or the trim itself.

        Returns:
            dict: A cMeta dictionary with the following keys:
                - **return** (int): 0 if success, >0 if error.
                - **error** (str): Error message if `return > 0`.
                - **system** (str): linux, windows or darwin.
                - **volumes** (list): the file systems: {volume, fstype, trim}; trim: whether its disk takes one.
                - **automatic** (dict): what the system does by itself: {by, on, last}.
                - **trimmed** (list): action run: {volume, bytes}; bytes is None where the system does not say it.
        """
        self.con = ctx['control'].get('con', False)
        self.quiet = ctx['control'].get('quiet', False)

        action = str(action or 'status').lower()
        if action not in ('status', 'run'):
            return self.cm.error(f'unknown action "{action}": use status or run')

        system = 'windows' if os.name == 'nt' else 'darwin' if sys.platform == 'darwin' else 'linux'
        r = {'windows': self._look_windows, 'darwin': self._look_macos, 'linux': self._look_linux}[system]()
        if r['return'] > 0:
            return r
        volumes, automatic = r['volumes'], r['automatic']
        result = {'return': 0, 'system': system, 'volumes': volumes, 'automatic': automatic, 'trimmed': []}

        # A volume that was named is there and takes a trim, or the call fails
        chosen = [v for v in volumes if v['trim']]
        if volume:
            named = [v for v in volumes if same_volume(v['volume'], str(volume), system == 'windows')]
            if not named:
                return self.cm.error('no file system "%s" here: %s' % (volume, ', '.join(v['volume'] for v in volumes) or 'none was found'))
            if not named[0]['trim']:
                return self.cm.error('the disk of %s takes no trim' % named[0]['volume'])
            chosen = named

        if action == 'status':
            self._report(volumes, automatic)
            return result

        if system == 'darwin':
            self._say('cMeta info: macOS trims its disks by itself and has no command for it: nothing to do')
            return result
        if not chosen:
            self._say('cMeta info: no file system here whose disk takes a trim (a container, a hard disk?): nothing to do')
            return result

        r = (self._trim_windows if system == 'windows' else self._trim_linux)(ctx, chosen)
        if r['return'] > 0:
            return r
        result['trimmed'] = r['trimmed']
        return result

    ############################################################
    def _say(self, text):
        if self.con:
            print(text)

    def _run(self, words, timeout = None, ask = False):
        """(exit code, output) of a command; its input is closed, unless a person may be asked (ask)."""
        try:
            p = subprocess.run(words, stdin = None if ask else subprocess.DEVNULL, stdout = subprocess.PIPE,
                               stderr = None if ask else subprocess.STDOUT, timeout = timeout)
        except subprocess.TimeoutExpired:
            return 124, 'no answer after %d s' % timeout
        except OSError as e:
            return 127, str(e)
        return p.returncode, p.stdout.decode('utf-8', 'replace')

    def _report(self, volumes, automatic):
        self._say('')
        for v in volumes:
            self._say('  %-24s %-10s %s' % (v['volume'], v['fstype'], 'takes a trim' if v['trim'] else 'no trim'))
        if not volumes:
            self._say('  no file system with a disk of its own here')
        self._say('')

        last = (', last time ' + automatic['last']) if automatic.get('last') else ''
        self._say('  by itself: %s: %s%s' % (automatic['by'], 'on' if automatic['on'] else 'not on', last))
        if automatic.get('trim_switched_off'):
            self._say('  cMeta warning: trim is switched off in Windows (fsutil behavior query DisableDeleteNotify)')

    ############################################################
    # Linux

    def _look_linux(self):
        code, out = self._run(['lsblk', '-J', '-b', '-o', 'NAME,FSTYPE,MOUNTPOINT,DISC-MAX,RO'], timeout = 30)
        volumes = read_lsblk(out) if code == 0 else None
        if volumes is None:
            return self.cm.error('lsblk (util-linux 2.27 or newer) did not list the disks: %s' % out.strip()[-200:])

        automatic = {'by': 'systemd, fstrim.timer', 'on': self._run(['systemctl', 'is-active', 'fstrim.timer'], timeout = 30)[0] == 0}
        code, out = self._run(['systemctl', 'show', 'fstrim.timer', '-p', 'LastTriggerUSec', '--value'], timeout = 30)
        if code == 0 and out.strip() not in ('', 'n/a', '0'):
            automatic['last'] = out.strip()
        return {'return': 0, 'volumes': volumes, 'automatic': automatic}

    def _trim_linux(self, ctx, volumes):
        fstrim = ctx['tasks']['global']['fstrim']['path']
        root = hasattr(os, 'geteuid') and os.geteuid() == 0
        ask = not root and not self.quiet and sys.stdin is not None and sys.stdin.isatty()
        before = [] if root else ['sudo'] if ask else ['sudo', '-n']

        done = []
        for v in volumes:
            words = before + [fstrim, '-v', v['volume']]
            code, out = self._run(words, ask = ask)
            if code != 0:
                return self.cm.error('%s: %s (exit %d). As root: %s' % (v['volume'], out.strip()[-300:] or 'not trimmed', code, ' '.join(words)))
            done.append({'volume': v['volume'], 'bytes': read_fstrim(out)})
            self._say('cMeta info: %s  %s of free blocks given back to the disk' % (v['volume'], size(done[-1]['bytes'] or 0)))
        return {'return': 0, 'trimmed': done}

    ############################################################
    # Windows

    def _look_windows(self):
        code, out = self._run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', WINDOWS_LOOK], timeout = 120)
        found = read_windows(out) if code == 0 else None
        if found is None:
            return self.cm.error('PowerShell did not list the volumes: %s' % out.strip()[-300:])
        return {'return': 0, 'volumes': found[0], 'automatic': found[1]}

    def _trim_windows(self, ctx, volumes):
        admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
        if not admin and self.quiet:
            return self.cm.error('the trim needs an administrator, and a quiet run (-q) asks nobody. In a terminal of an administrator: '
                                 'defrag.exe %s /L' % ' '.join(v['volume'] for v in volumes))
        if not admin:
            self._say('cMeta info: Windows asks for an administrator now')

        done = []
        for v in volumes:
            words = ['defrag.exe', v['volume'], '/L']
            if not admin:
                words = ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
                         "try { $p = Start-Process defrag.exe -ArgumentList '%s','/L' -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ErrorAction Stop; "
                         "exit $p.ExitCode } catch { Write-Output $_.Exception.Message; exit 1223 }" % v['volume']]
            code, out = self._run(words)
            if code != 0:
                return self.cm.error('%s: not trimmed, defrag.exe %s /L ended with %d %s' % (v['volume'], v['volume'], code, out.strip()[-300:]))
            done.append({'volume': v['volume'], 'bytes': None})
            self._say('cMeta info: %s  the free blocks given back to the disk' % v['volume'])
        return {'return': 0, 'trimmed': done}

    ############################################################
    # macOS

    def _look_macos(self):
        code, out = self._run(['diskutil', 'info', '/'], timeout = 60)
        solid = re.search(r'Solid State:\s+(\w+)', out) if code == 0 else None
        kind = re.search(r'File System Personality:\s+(.+)', out) if code == 0 else None
        volumes = [{'volume': '/', 'fstype': kind.group(1).strip() if kind else '', 'trim': bool(solid and solid.group(1).lower() == 'yes')}]
        return {'return': 0, 'volumes': volumes, 'automatic': {'by': 'macOS itself', 'on': volumes[0]['trim']}}
