"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

cmeta_tests.py - the test place of a machine, kept the same way on every machine, with or without cMeta (2026-12-12).

    <place>/<YYYYMMDD>/<HHMM>.<name>/                    one test, build, benchmark or experiment, with its files
    <place>/<YYYYMMDD>/<HHMM>.<name>/cmeta-test.json     what it is: why, for what (the project, the work item, the AI
                                                         conversation), on which machine, how it went (validated,
                                                         went wrong), whether it is kept, where it was recorded
    <place>/README.md                                    what the place is (written once)
    <place>/cmeta-tests-pruned.jsonl                     a line for each entry the retention removed: what it was and
                                                         how it went - the history stays when the files go
    <place>/cmeta-tests-usage.json                       the place's size when it was last measured
    <place>/cmeta-tests-converted.jsonl                  a line for each folder of before that "convert" moved: where
                                                         it was, where it is (a note that names the old path is
                                                         answered by "where <old name>")

The retention: an entry goes when it is older than keep_days (90), and, the oldest first, while the place holds more
than max_drive_percent (30) of its drive. Never an entry marked keep, of today or of yesterday, or one that is running
and younger than keep_days. A folder of another shape, and an entry without cmeta-test.json, is listed and never
removed. Nothing is removed without a "yes": the plan is shown first.

The conversion (2026-12-12, the owner: "convert all existing cmeta-tests on all machines into this format"): a folder
of another shape becomes an entry - <YYYYMMDD>-<topic> goes to <YYYYMMDD>/<HHMM>.<topic> (the time of the folder's
making, 0000 when it was made on another day), a folder without a date to the day and time it was made - and gets a
record with the status "converted"; an entry without a record gets one. Never a folder or file changed today or
yesterday (a session may be using it), a file, or a link: those are listed and left. A move is a rename within the
place: the folder whole, or not at all. `--recent` (2026-12-12, the owner: "why not to do it sooner so that it's
done?") takes the folders changed today or yesterday too - said by who knows that no session works in them.

The task test-session (cMeta) uses this file; it needs nothing but Python 3.8 or newer, so that a machine without
cMeta keeps its place the same way:

    python cmeta_tests.py --place=~/cmeta-tests new <name> [--why="..."]   prints the new entry's folder
    python cmeta_tests.py --place=... finish <YYYYMMDD/HHMM.name> [--status=passed|failed|partial|abandoned]
                                     [--validated="..."] [--went_wrong="..."]   (each may be given several times)
    python cmeta_tests.py --place=... list
    python cmeta_tests.py --place=... prune [--days=90] [--percent=30] [--dry_run] [--yes]
    python cmeta_tests.py --place=... convert [--dry_run] [--yes] [--recent]
    python cmeta_tests.py --place=... where <an old name or path>     where a converted folder is now
"""

import argparse
import datetime
import json
import os
import platform
import re
import shutil
import stat
import sys
import urllib.parse

DESCRIPTOR = 'cmeta-test.json'
FORMAT = 'cmeta-test/1'
README = 'README.md'
LEDGER = 'cmeta-tests-pruned.jsonl'
USAGE = 'cmeta-tests-usage.json'
CONVERTED = 'cmeta-tests-converted.jsonl'
OWN_FILES = (README, LEDGER, USAGE, CONVERTED)
KEEP_DAYS = 90
MAX_DRIVE_PERCENT = 30
STATUSES = ('running', 'passed', 'failed', 'partial', 'abandoned')
RUN_ENV = 'CMETA_AI_RUN'            # what run-ai gives every harness: project=<cRef>;conversation=<id>;run=<stamp>;...

DAY = re.compile(r'\d{8}')
ENTRY = re.compile(r'\d{4}\.[\w.-]+')
NAMED_DAY = re.compile(r'(\d{8})[-_.](.+)')        # a folder of before: <YYYYMMDD>-<topic>
GB = 10**9

README_TEXT = """# The test place of this machine

Every test, build, benchmark or experiment of this machine has a folder of its own here, the same on every machine:

    <YYYYMMDD>/<HHMM>.<name>/                  its files
    <YYYYMMDD>/<HHMM>.<name>/cmeta-test.json   what it is: why, for what (the project, the work item, the AI
                                               conversation), the machine, how it went, whether it is kept

With cMeta:    cxt test-session --start --type=<name> --why="..."      (prints the folder)
               cxt test-session --finish --id=<YYYYMMDD/HHMM.name> --status=passed --validated+="..."
               cxt test-session --prune                                  (lists what would go, then asks)
Without cMeta: python cmeta_tests.py --place=<this folder> new|finish|list|prune ...
               (the file is in the task test-session of cmeta-aops: task/test-session/src/cmeta_tests.py)

What is kept: an entry goes after %(days)d days, and the oldest first while this place holds more than %(percent)d%% of
its drive - never one marked keep, one of today or yesterday, or one that runs; folders of another shape and entries
without cmeta-test.json are listed, never removed. cmeta-tests-pruned.jsonl keeps a line for each entry that went.
A result to keep for good goes to a repository: cxt test-session --finish --id=... --record=<repository>.
Folders of before are made entries by "cxt test-session --convert" (cmeta_tests.py convert); cmeta-tests-converted.jsonl
says where each went ("cxt test-session --was=<old name>").
"""


def now():
    return datetime.datetime.now().astimezone()


def tag_of(text):
    """A name as a short key: lowercase letters, digits, '.', '_' and '-'."""
    return re.sub(r'[^a-z0-9._-]+', '-', str(text or '').lower()).strip('-.')


def path_of(place, entry_id):
    day, _, name = str(entry_id).partition('/')
    return os.path.join(place, day, name)


def time_of(entry_id):
    """The time an entry was made, from its id (<YYYYMMDD>/<HHMM>.<name>), in this machine's zone; None if it is not one."""
    m = re.fullmatch(r'(\d{8})/(\d{4})\.[\w.-]+', str(entry_id))
    if not m:
        return None
    try:
        return datetime.datetime.strptime(m.group(1) + m.group(2), '%Y%m%d%H%M').astimezone()
    except ValueError:
        return None


def long_path(path):
    """A Windows path with the extended-length prefix (paths over 260 characters are listed and removed through it)."""
    p = os.path.abspath(path)
    if os.name != 'nt' or p.startswith('\\\\?\\'):
        return p
    return '\\\\?\\UNC\\' + p[2:] if p.startswith('\\\\') else '\\\\?\\' + p


def size_of(path):
    """The bytes of a file or of a folder with all it holds."""
    if os.path.isfile(path):
        try:
            return os.path.getsize(path)
        except OSError:
            return 0
    total = 0
    for root, _, files in os.walk(long_path(path)):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def gb(n):
    return '%.1f GB' % (n / GB) if n >= GB else '%.1f MB' % (n / 10**6) if n >= 10**6 else '%d kB' % round(n / 1000)


def run_of(text = None):
    """The AI run an entry is made in, from CMETA_AI_RUN (run-ai): {'project': <cRef>, 'conversation': <id>, 'run':
    <stamp>, ...}; {} outside run-ai."""
    text = os.environ.get(RUN_ENV, '') if text is None else text
    out = {}
    for part in str(text or '').split(';'):
        key, sep, val = part.partition('=')
        if sep and key.strip():
            out[key.strip()] = urllib.parse.unquote(val)
    return out


def host_of():
    return {'name': platform.node(), 'os': platform.system(), 'release': platform.release(),
            'arch': platform.machine(), 'cpus': os.cpu_count(), 'python': platform.python_version()}


############################################################
def read(folder):
    """The record of an entry (cmeta-test.json), or None."""
    try:
        with open(os.path.join(folder, DESCRIPTOR), encoding = 'utf-8') as f:
            rec = json.load(f)
        return rec if isinstance(rec, dict) else None
    except (OSError, ValueError):
        return None


def write(folder, rec):
    """The record of an entry, written whole or not at all."""
    path = os.path.join(folder, DESCRIPTOR)
    new = path + '.new'
    with open(new, 'w', encoding = 'utf-8') as f:
        json.dump(rec, f, indent = 2, ensure_ascii = False)
    os.replace(new, path)


def ensure_readme(place, keep_days = KEEP_DAYS, percent = MAX_DRIVE_PERCENT):
    """README.md of the place, written once (an existing one is never changed)."""
    path = os.path.join(place, README)
    if not os.path.exists(path):
        with open(path, 'w', encoding = 'utf-8') as f:
            f.write(README_TEXT % {'days': keep_days, 'percent': percent})


def new_entry(place, name, t = None, taken = None):
    """A new entry: its id <YYYYMMDD>/<HHMM>.<name> (-2, -3 ... when the minute has one of that name already; `taken`:
    a function that says an id is used elsewhere too) and its folder, made here."""
    t = t or now()
    stem = t.strftime('%Y%m%d/%H%M') + '.' + (tag_of(name) or 'test')
    entry_id, n = stem, 2
    while True:
        folder = path_of(place, entry_id)
        if not os.path.exists(folder) and not (taken and taken(entry_id)):
            try:
                os.makedirs(folder)
                return entry_id, folder
            except FileExistsError:
                pass                                    # made by another process meanwhile: the next name
        entry_id = '%s-%d' % (stem, n)
        n += 1


def new_record(entry_id, name, place, why = '', title = '', t = None):
    """The record of a new entry: what a machine without cMeta knows."""
    t = t or now()
    rec = {'format': FORMAT, 'id': entry_id, 'type': tag_of(name) or 'test', 'title': title or '', 'why': why or '',
           'status': 'running', 'started': t.isoformat(timespec = 'seconds'), 'place': place, 'host': host_of(),
           'for': {}, 'validated': [], 'went_wrong': [], 'keep': False}
    run = run_of()
    if run:
        rec['for']['ai_run'] = run
    return rec


def listed(value):
    """--validated / --went_wrong: one text, or several (a list, or the CLI's += words)."""
    if value in (None, '', True, False):
        return []
    return [str(v) for v in value] if isinstance(value, (list, tuple)) else [str(value)]


def kept(rec, today):
    """Whether a record says keep: true (for good), "for good", or a date (YYYY-MM-DD) that has not passed."""
    k = (rec or {}).get('keep')
    if k is True or str(k).strip().lower() in ('for good', 'true', 'yes'):
        return True
    try:
        return datetime.date.fromisoformat(str(k)[:10]) >= today
    except ValueError:
        return False


############################################################
def scan(place):
    """The entries of the place ([{'id', 'path', 'record'}] - record None without cmeta-test.json) and what else is
    there ([{'name', 'path'}]: folders and files of another shape)."""
    entries, others = [], []
    if not os.path.isdir(place):
        return entries, others
    for top in sorted(os.listdir(place)):
        p = os.path.join(place, top)
        if top in OWN_FILES:
            continue
        if not (DAY.fullmatch(top) and os.path.isdir(p)):
            others.append({'name': top, 'path': p})
            continue
        for name in sorted(os.listdir(p)):
            q = os.path.join(p, name)
            if ENTRY.fullmatch(name) and os.path.isdir(q):
                entries.append({'id': top + '/' + name, 'path': q, 'record': read(q)})
            else:
                others.append({'name': top + '/' + name, 'path': q})
    return entries, others


def plan(place, keep_days = KEEP_DAYS, percent = MAX_DRIVE_PERCENT, t = None):
    """What the retention would remove and why, what stays and why, and the sizes: {'remove': [...], 'keep': [...],
    'others': [...], 'total', 'after', 'limit', 'drive'} (bytes; each item with 'bytes' and 'why')."""
    t = t or now()
    today = t.date()
    entries, others = scan(place)
    for e in entries:
        e['bytes'] = size_of(e['path'])
    for e in others:
        e['bytes'] = size_of(e['path'])
        e['why'] = 'another shape: listed, never removed'
    drive = shutil.disk_usage(place).total
    limit = int(drive * float(percent) / 100)
    total = sum(e['bytes'] for e in entries + others)

    remove, keep, candidates = [], [], []
    for e in entries:
        rec, when = e['record'], time_of(e['id'])
        age = (t - when).total_seconds() / 86400 if when else 0
        if rec is None:
            e['why'] = 'no %s: never removed' % DESCRIPTOR
            keep.append(e)
        elif kept(rec, today):
            e['why'] = 'marked keep' + ('' if rec.get('keep') is True else ' (%s)' % rec.get('keep'))
            keep.append(e)
        elif when and (today - when.date()).days <= 1:
            e['why'] = 'of today or yesterday'
            keep.append(e)
        elif age > keep_days:
            e['why'] = 'older than %s days' % keep_days + (' (never finished)' if rec.get('status') == 'running' else '')
            remove.append(e)
        elif rec.get('status') == 'running':
            e['why'] = 'running'
            keep.append(e)
        else:
            candidates.append(e)

    after = total - sum(e['bytes'] for e in remove)
    for e in sorted(candidates, key = lambda x: x['id']):          # the ids sort by time: the oldest first
        if after > limit:
            e['why'] = 'the place holds more than %s%% of its drive' % percent
            remove.append(e)
            after -= e['bytes']
        else:
            e['why'] = 'within the limits'
            keep.append(e)
    return {'place': place, 'keep_days': keep_days, 'percent': percent, 'drive': drive, 'limit': limit,
            'total': total, 'after': after, 'remove': remove, 'keep': keep, 'others': others,
            'measured': t.isoformat(timespec = 'seconds')}


def save_usage(place, p):
    """What a plan measured, for a quick look at the next start (cmeta-tests-usage.json)."""
    usage = {k: p[k] for k in ('measured', 'total', 'limit', 'drive', 'keep_days', 'percent')}
    path = os.path.join(place, USAGE)
    with open(path + '.new', 'w', encoding = 'utf-8') as f:
        json.dump(usage, f, indent = 2)
    os.replace(path + '.new', path)


def usage_said(place, keep_days = KEEP_DAYS, t = None):
    """One line for the start of a new entry when the place needs a look (older entries, or too large when last
    measured), else ''. Reads folder names and the last measurement only: quick."""
    t = t or now()
    old = 0
    for top in (os.listdir(place) if os.path.isdir(place) else []):
        try:
            day = datetime.datetime.strptime(top, '%Y%m%d').date() if DAY.fullmatch(top) else None
        except ValueError:
            day = None
        if day and (t.date() - day).days > keep_days and os.path.isdir(os.path.join(place, top)):
            old += len(os.listdir(os.path.join(place, top)))
    said = []
    if old:
        said.append('%d entr%s older than %s days' % (old, 'y is' if old == 1 else 'ies are', keep_days))
    try:
        with open(os.path.join(place, USAGE), encoding = 'utf-8') as f:
            u = json.load(f)
        if u.get('total', 0) > u.get('limit', 0) > 0:
            said.append('the place held %s on %s, more than its limit of %s' % (gb(u['total']), str(u.get('measured'))[:10], gb(u['limit'])))
    except (OSError, ValueError, AttributeError):
        pass
    return '; '.join(said)


def remove_tree(path):
    """A folder with all it holds, read-only entries too (a git clone's objects); True when it is gone."""
    def again(func, p, exc_info):
        try:
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD | (stat.S_IEXEC if os.path.isdir(p) else 0))
            parent = os.path.dirname(p)
            os.chmod(parent, os.stat(parent).st_mode | stat.S_IWRITE | stat.S_IEXEC)
            func(p)
        except OSError:
            pass
    shutil.rmtree(long_path(path), onerror = again)
    return not os.path.exists(path)


def prune(p, remover = None, t = None):
    """Removes what a plan says, each entry with a line in cmeta-tests-pruned.jsonl (what it was, how it went, its
    size); an emptied day folder goes too. Returns [{'id', 'bytes', 'removed'}]."""
    t = t or now()
    done = []
    for e in p['remove']:
        gone = (remover or remove_tree)(e['path'])
        rec = e['record'] or {}
        line = {'id': e['id'], 'pruned': t.isoformat(timespec = 'seconds'), 'because': e['why'], 'bytes': e['bytes'],
                'removed': bool(gone)}
        line.update({k: rec[k] for k in ('type', 'title', 'why', 'status', 'started', 'finished', 'for', 'validated',
                                         'went_wrong', 'recorded_to', 'host') if rec.get(k) not in (None, '', [], {})})
        with open(os.path.join(p['place'], LEDGER), 'a', encoding = 'utf-8') as f:
            f.write(json.dumps(line, ensure_ascii = False) + '\n')
        day = os.path.dirname(e['path'])
        try:
            if gone and not os.listdir(day):
                os.rmdir(day)
        except OSError:
            pass
        done.append({'id': e['id'], 'bytes': e['bytes'], 'removed': bool(gone)})
    return done


def plan_lines(p):
    """The plan as lines for a person."""
    lines = ['The test place %s: %s in it (%s of other shapes); its limit %s (%s%% of the drive, %s); entries go after %s days'
             % (p['place'], gb(p['total']), gb(sum(e['bytes'] for e in p['others'])), gb(p['limit']), p['percent'],
                gb(p['drive']), p['keep_days'])]
    if p['remove']:
        lines.append('Would remove %d entr%s (%s), leaving %s:' % (len(p['remove']), 'y' if len(p['remove']) == 1 else 'ies',
                                                                    gb(sum(e['bytes'] for e in p['remove'])), gb(p['after'])))
        for e in p['remove']:
            rec = e['record'] or {}
            lines.append('  %-44s %10s  %-9s %s - %s' % (e['id'], gb(e['bytes']), rec.get('status', ''), e['why'],
                                                         rec.get('title') or rec.get('why') or ''))
    else:
        lines.append('Nothing to remove.')
    held = [e for e in p['keep'] if e['why'] != 'within the limits']
    if held:
        lines.append('Kept: %d entr%s - ' % (len(held), 'y' if len(held) == 1 else 'ies') +
                     ', '.join(sorted(set(e['why'] for e in held))))
    if p['others']:
        lines.append('Other shapes (never removed): %d, %s' % (len(p['others']), gb(sum(e['bytes'] for e in p['others']))))
    return lines


############################################################ the folders of before (2026-12-12)
def stamp(seconds):
    return datetime.datetime.fromtimestamp(seconds).astimezone()


def made_at(path):
    """When a folder was made: its creation time where the system keeps one (Windows, macOS), else the oldest change
    of the folder and of what is at its top."""
    st = os.stat(path)
    t = getattr(st, 'st_birthtime', None)
    if t is None and os.name == 'nt':
        t = st.st_ctime                                 # (the creation time on Windows before Python 3.12)
    if t is None:
        t = st.st_mtime
        for name in os.listdir(path):
            try:
                t = min(t, os.lstat(os.path.join(path, name)).st_mtime)
            except OSError:
                pass
    return stamp(t)


def last_change(path, depth = 3, most = 50000):
    """The newest change of a folder and of what it holds down to `depth` levels (a log written deeper by a run that
    still goes on is seen), at most `most` entries looked at; of a file: its own."""
    newest = os.lstat(path).st_mtime
    if not os.path.isdir(path) or os.path.islink(path):
        return stamp(newest)
    seen, level = 0, [path]
    for _ in range(depth):
        below = []
        for folder in level:
            try:
                names = os.listdir(long_path(folder))
            except OSError:
                continue
            for name in names:
                p = os.path.join(folder, name)
                try:
                    st = os.lstat(long_path(p))
                except OSError:
                    continue
                newest = max(newest, st.st_mtime)
                seen += 1
                if stat.S_ISDIR(st.st_mode):
                    below.append(p)
                if seen >= most:
                    return stamp(newest)
        level = below
    return stamp(newest)


def entry_name(text):
    """A name of before as the name of an entry: letters, digits, '.', '_' and '-' (its case kept)."""
    return re.sub(r'[^\w.-]+', '-', str(text)).strip('-.') or 'test'


def day_of(text):
    try:
        datetime.datetime.strptime(text, '%Y%m%d')
        return text
    except ValueError:
        return None


def convert_plan(place, t = None, recent = False):
    """What a conversion would do: {'moves': [{'from', 'id', 'path', 'target', 'made'}], 'records': [{'id', 'path',
    'made'}] (entries that get a record), 'left': [{'name', 'why'}]}. Nothing changed today or yesterday is touched -
    unless `recent` says that those are taken too (no session works in them)."""
    t = t or now()
    today = t.date()
    moves, records, left, taken = [], [], [], set()
    entries, others = scan(place)
    for e in entries:
        if e['record'] is not None:
            continue
        if not recent and (today - last_change(e['path']).date()).days <= 1:
            left.append({'name': e['id'], 'why': 'changed today or yesterday: perhaps in use'})
        else:
            records.append({'id': e['id'], 'path': e['path'], 'made': time_of(e['id'])})
    for o in others:
        name, path = o['name'], o['path']
        if os.path.islink(path):
            left.append({'name': name, 'why': 'a link: left where it is'})
            continue
        if not os.path.isdir(path):
            left.append({'name': name, 'why': 'a file: left where it is'})
            continue
        if not recent and (today - last_change(path).date()).days <= 1:
            left.append({'name': name, 'why': 'changed today or yesterday: perhaps in use'})
            continue
        made = made_at(path)
        parent, _, base = name.rpartition('/')
        m = NAMED_DAY.fullmatch(base)
        if parent:                                      # inside a day folder already: <YYYYMMDD>/<topic>
            day, rest = parent, base
        elif m and day_of(m.group(1)):
            day, rest = m.group(1), m.group(2)
        else:
            day, rest = made.strftime('%Y%m%d'), base
        hhmm = made.strftime('%H%M') if made.strftime('%Y%m%d') == day else '0000'
        stem = '%s/%s.%s' % (day, hhmm, entry_name(rest))
        entry_id, n = stem, 2
        while os.path.exists(path_of(place, entry_id)) or entry_id in taken:
            entry_id = '%s-%d' % (stem, n)
            n += 1
        taken.add(entry_id)
        moves.append({'from': name, 'id': entry_id, 'path': path, 'target': path_of(place, entry_id), 'made': made})
    return {'place': place, 'moves': moves, 'records': records, 'left': left}


def converted_record(entry_id, old, place, made, t):
    return {'format': FORMAT, 'id': entry_id, 'type': tag_of(entry_id.partition('.')[2]) or 'test', 'title': old,
            'why': '', 'status': 'converted', 'started': made.isoformat(timespec = 'seconds'), 'place': place,
            'host': host_of(), 'for': {}, 'validated': [], 'went_wrong': [], 'keep': False,
            'converted': {'from': old, 'on': t.isoformat(timespec = 'seconds'),
                          'note': 'a test folder of before: what it was is in its files and in the notes that name it'}}


def convert(cp, t = None):
    """Does what a conversion plan says: each folder moved whole (a rename within the place) or not at all, given its
    record (one it held already keeps what it says), a line each in cmeta-tests-converted.jsonl. Returns
    [{'from', 'id', 'moved', 'why'}]."""
    t = t or now()
    place, done = cp['place'], []

    def ledger(line):
        with open(os.path.join(place, CONVERTED), 'a', encoding = 'utf-8') as f:
            f.write(json.dumps(line, ensure_ascii = False) + '\n')

    for m in cp['moves']:
        day = os.path.dirname(m['target'])
        made_day = not os.path.isdir(day)
        try:
            os.makedirs(day, exist_ok = True)
            os.rename(m['path'], m['target'])
        except OSError as e:
            if made_day:
                try:
                    os.rmdir(day)
                except OSError:
                    pass
            done.append({'from': m['from'], 'id': m['id'], 'moved': False, 'why': str(e)})
            continue
        rec = read(m['target'])
        if rec is None:
            rec = converted_record(m['id'], m['from'], place, m['made'], t)
        else:
            rec.update({'id': m['id'], 'place': place})
            rec['converted'] = {'from': m['from'], 'on': t.isoformat(timespec = 'seconds')}
        write(m['target'], rec)
        ledger({'from': m['from'], 'to': m['id'], 'converted': t.isoformat(timespec = 'seconds')})
        done.append({'from': m['from'], 'id': m['id'], 'moved': True, 'why': ''})
    for r in cp['records']:
        made = r['made'] or made_at(r['path'])
        write(r['path'], converted_record(r['id'], r['id'], place, made, t))
        ledger({'from': r['id'], 'to': r['id'], 'record_added': True, 'converted': t.isoformat(timespec = 'seconds')})
        done.append({'from': r['id'], 'id': r['id'], 'moved': False, 'why': 'a record added'})
    return done


def convert_lines(cp):
    """A conversion plan as lines for a person."""
    lines = ['The test place %s: %d folder%s of before to move, %d entr%s to get a record, %d left as they are'
             % (cp['place'], len(cp['moves']), '' if len(cp['moves']) == 1 else 's', len(cp['records']),
                'y' if len(cp['records']) == 1 else 'ies', len(cp['left']))]
    for m in cp['moves']:
        lines.append('  %-46s -> %s' % (m['from'], m['id']))
    for r in cp['records']:
        lines.append('  %-46s    + %s' % (r['id'], DESCRIPTOR))
    for why in sorted(set(x['why'] for x in cp['left'])):
        names = [x['name'] for x in cp['left'] if x['why'] == why]
        lines.append('Left (%s): %s' % (why, ', '.join(names)))
    return lines


def where_now(place, old):
    """Where a folder of before is now (by its old name, or a path that ends with it), from cmeta-tests-converted.jsonl;
    None when it was not converted."""
    old = str(old or '').replace('\\', '/').rstrip('/')
    found = None
    try:
        with open(os.path.join(place, CONVERTED), encoding = 'utf-8') as f:
            for text in f:
                try:
                    line = json.loads(text)
                except ValueError:
                    continue
                was = str(line.get('from', ''))
                if was and (old == was or old.endswith('/' + was)):
                    found = path_of(place, line['to'])
    except OSError:
        pass
    return found


############################################################
def main(argv = None):
    a = argparse.ArgumentParser(description = 'The test place of a machine (the same layout as cMeta\'s test-session).')
    a.add_argument('--place', default = os.path.join('~', 'cmeta-tests'))
    sub = a.add_subparsers(dest = 'action', required = True)
    n = sub.add_parser('new')
    n.add_argument('name')
    n.add_argument('--why', default = '')
    n.add_argument('--title', default = '')
    f = sub.add_parser('finish')
    f.add_argument('id')
    f.add_argument('--status', default = 'passed', choices = STATUSES[1:])
    f.add_argument('--validated', action = 'append', default = [])
    f.add_argument('--went_wrong', action = 'append', default = [])
    f.add_argument('--keep', default = None, help = 'yes (for good) or a date YYYY-MM-DD')
    sub.add_parser('list')
    pr = sub.add_parser('prune')
    pr.add_argument('--days', type = float, default = KEEP_DAYS)
    pr.add_argument('--percent', type = float, default = MAX_DRIVE_PERCENT)
    pr.add_argument('--dry_run', action = 'store_true')
    pr.add_argument('--yes', action = 'store_true')
    cv = sub.add_parser('convert')
    cv.add_argument('--dry_run', action = 'store_true')
    cv.add_argument('--yes', action = 'store_true')
    cv.add_argument('--recent', action = 'store_true', help = 'the folders changed today or yesterday too (none is in use)')
    w = sub.add_parser('where')
    w.add_argument('old')
    args = a.parse_args(argv)
    place = os.path.abspath(os.path.expanduser(args.place))

    if args.action == 'where':
        found = where_now(place, args.old)
        if not found:
            print('cmeta-tests: %s was not converted in %s' % (args.old, place), file = sys.stderr)
            return 1
        print(found)
        return 0

    if args.action == 'convert':
        if not os.path.isdir(place):
            print('cmeta-tests: no test place %s' % place)
            return 0
        cp = convert_plan(place, recent = args.recent)
        print('\n'.join(convert_lines(cp)))
        if args.dry_run or not (cp['moves'] or cp['records']):
            return 0
        if not args.yes:
            if not sys.stdin or not sys.stdin.isatty():
                print('cmeta-tests: nothing moved - asked without a terminal; --yes moves them', file = sys.stderr)
                return 1
            try:
                answer = input('Move them? [y/N] ')
            except EOFError:
                answer = ''
            if answer.strip().lower() not in ('y', 'yes'):
                print('Nothing moved.')
                return 0
        ensure_readme(place)
        done = convert(cp)
        bad = [d for d in done if not d['moved'] and d['why'] != 'a record added']
        for d in bad:
            print('cmeta-tests: %s was not moved (%s)' % (d['from'], d['why']), file = sys.stderr)
        print('Moved %d, records added %d, not moved %d; a line each in %s'
              % (sum(d['moved'] for d in done), sum(d['why'] == 'a record added' for d in done), len(bad),
                 os.path.join(place, CONVERTED)))
        return 1 if bad else 0

    if args.action == 'new':
        os.makedirs(place, exist_ok = True)
        ensure_readme(place)
        entry_id, folder = new_entry(place, args.name)
        write(folder, new_record(entry_id, args.name, place, args.why, args.title))
        print(folder)
        return 0

    if args.action == 'finish':
        folder = path_of(place, args.id)
        rec = read(folder)
        if rec is None:
            print('cmeta-tests: no entry %s with %s in %s' % (args.id, DESCRIPTOR, place), file = sys.stderr)
            return 1
        rec['status'] = args.status
        rec['finished'] = now().isoformat(timespec = 'seconds')
        rec['validated'] = list(rec.get('validated') or []) + args.validated
        rec['went_wrong'] = list(rec.get('went_wrong') or []) + args.went_wrong
        if args.keep:
            rec['keep'] = True if args.keep.lower() in ('yes', 'true', 'for good') else args.keep
        rec['bytes'] = size_of(folder)
        write(folder, rec)
        print('%s %s (%s)' % (args.id, args.status, gb(rec['bytes'])))
        return 0

    if args.action == 'list':
        entries, others = scan(place)
        for e in entries:
            rec = e['record'] or {}
            print('%-44s %-9s %s' % (e['id'], rec.get('status', '-'), rec.get('title') or rec.get('why') or ''))
        if others:
            print('(%d folders or files of another shape)' % len(others))
        return 0

    p = plan(place, args.days, args.percent)
    save_usage(place, p)
    print('\n'.join(plan_lines(p)))
    if args.dry_run or not p['remove']:
        return 0
    if not args.yes:
        if not sys.stdin or not sys.stdin.isatty():
            print('cmeta-tests: nothing removed - asked without a terminal; --yes removes them', file = sys.stderr)
            return 1
        try:
            answer = input('Remove them? [y/N] ')
        except EOFError:                                # an input that ended (the null device on Windows) is a no
            answer = ''
        if answer.strip().lower() not in ('y', 'yes'):
            print('Nothing removed.')
            return 0
    done = prune(p)
    print('Removed %d of %d (%s); a line each in %s' % (sum(d['removed'] for d in done), len(done),
                                                        gb(sum(d['bytes'] for d in done if d['removed'])), os.path.join(place, LEDGER)))
    return 0 if all(d['removed'] for d in done) else 1


if __name__ == '__main__':
    sys.exit(main())
