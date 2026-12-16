"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""
import codecs
from contextlib import contextmanager, nullcontext
import hashlib
from collections import deque
import json
import os
from pathlib import Path
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from cmeta.utils.names import parse_cmeta_name

from task_c36be4b9314a45e0.api.ctask import InitCTask


def host_label(ref):
    """A host for a person: the alias of host::<alias>,<UID> (an alias may hold commas: only a UID after the last one
    is cut), else its UID."""
    text = str(ref).split('::')[-1]
    name = parse_cmeta_name(text).get('name') or {}
    return name.get('alias') or name.get('uid') or text.strip()


def duration_text(seconds):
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


def safe_relative(value):
    value = str(value).replace('\\', '/')
    if not value or any(p in ('', '.', '..') or ':' in p for p in value.split('/')):
        raise ValueError('expected a relative path without ..: ' + value)
    return value


def quote(value):
    value = str(value)
    if os.name != 'nt':
        return shlex.quote(value)
    # cmd.exe expands percent variables even inside quotes. These are command
    # arguments, not the filenames rclone discovers inside the selected trees.
    if any(c in value for c in ('"', '%', '\r', '\n')):
        raise ValueError('unsupported character in Windows command argument: ' + value)
    return '"' + value + '"'


def size_text(n):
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
    return _BINARY_RE.sub(lambda m: size_text(float(m.group(1)) * _BINARY[m.group(2)]), str(text or ''))


def stats_text(block):
    """One line from one of rclone's statistics blocks (the 10 s statistics of the run log): what has moved of what is
    to move, %, speed and time left - or, while the sides are still listed, how far the listing is (--progress,
    2026-11-11; the host category reads the same blocks for cx host sync --progress)."""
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
    parts = []
    m = re.match(r'(.+?) / (.+?), (\S+), (.+?), ETA (.+)$', got.get('bytes', ''))
    files = got.get('files', '')
    if m and files and not files.endswith('/ 0'):
        parts.append(f'{files} files, {m.group(1).strip()} of {m.group(2).strip()} ({m.group(3)}), {m.group(4)}, ETA {m.group(5)}')
    else:
        parts.append('comparing the two sides')
    listed = re.search(r'Listed (\d+)', got.get('Checks', ''))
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


STATS_START = re.compile(r'^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d (?:INFO|NOTICE)\s*:\s*$')

# bisync's lines for a file changed on both sides (rclone 1.66+, --conflict-resolve newer --conflict-loser num: the
# newer copy keeps the name and the other is renamed; with the same time on both sides there is no winner and BOTH are
# renamed, as with --conflict-resolve none, the rule of the runs before 2026-11-17):
#   - WARNING   New or changed in both paths   - <name>                  (every such file, real and dry runs)
#   <name>: The winner is: Path1                                          (a newer copy: it keeps the name)
#   <name>: Files are equal but will copy anyway ...  |  Files are equal! Skipping: <name>     (the same bytes: no conflict)
#   - Path1   Renaming Path1 copy   - <absolute name>.conflict1          (real runs)
#   <name>: Moved (server-side) to: <name>.conflict1                      (real runs)
#   - Path1   Queue copy to Path2   - <absolute name>.conflict1          (real and dry runs: the copy for the other side)
BOTH_CHANGED = re.compile(r'New or changed in both paths\s+- (.+?)\s*$')
FILES_EQUAL = (re.compile(r'^(.+?): Files are equal'), re.compile(r'Files are equal! Skipping: (.+?)\s*$'))
CONFLICT_RENAME = re.compile(r'(?:Renaming Path\d copy|Queue copy to Path\d)\s+- (.+?\.conflict\d+)\s*$')
CONFLICT_MOVE = re.compile(r'^(.+?): Moved \(server-side\) to: (.+?\.conflict\d+)\s*$')
CONFLICT_WINNER = re.compile(r'^(.+?): The winner is: Path([12])\s*$')
LOG_PREFIX = re.compile(r'^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d [A-Z]+\s*: ')


def _relative(name, roots):
    """A name rclone printed, relative to the side it is on (roots: the two sides' paths; a remote one as
    :sftp:<path>, printed by rclone as :sftp{<connection>}:<path>)."""
    n = name.replace('\\', '/')
    if n.startswith(':'):
        n = n.split(':', 2)[-1]
    for r in roots:
        r = r.replace('\\', '/')
        if r.startswith(':'):
            r = r.split(':', 2)[-1]
        r = r.rstrip('/')
        if r and n.startswith(r + '/'):
            return n[len(r) + 1:]
    return n


def run_summary(text, roots=()):
    """What a run did, read from its rclone log (2026-11-11, after a conflict reached a production site unnoticed):
    the last statistics block - files moved, bytes, deleted (put aside in the sync backups), errors - and the files
    changed on BOTH sides since the last run. The newer copy keeps the name and the other is kept beside it as
    <file>.conflict1 ('kept': source | destination); with the same time on both sides bisync has no winner and keeps
    them as <file>.conflict1 (Path1's) and <file>.conflict2 (Path2's) while the name itself disappears on both sides -
    a page served from such a file breaks. Either way a person must look, so a run with conflicts is reported as
    one. -> {files, bytes, deleted, errors, conflicts: [{file, copies, kept?}]}."""
    out = {'files': 0, 'bytes': '', 'deleted': 0, 'errors': 0, 'conflicts': []}
    block, seen, both, equal, winner = None, {}, [], set(), {}
    for line in text.splitlines():
        line = line.rstrip('\r')
        if STATS_START.match(line):
            block = {}
            continue
        if block is not None:
            key, _, value = line.partition(':')
            key, value = key.strip(), value.strip()
            if key == 'Transferred' and 'ETA' in value:
                block['bytes'] = value.split('/', 1)[0].strip()
            elif key == 'Transferred':
                block['files'] = value.split('/', 1)[0].strip()
            elif key in ('Deleted', 'Errors'):
                block[key] = value.split(' ', 1)[0]
            elif key == 'Elapsed time':
                # the last block of the log is the run's total
                out['files'] = int(block['files']) if block.get('files', '').isdigit() else 0
                out['bytes'] = _si(block.get('bytes', ''))
                out['deleted'] = int(block['Deleted']) if block.get('Deleted', '').isdigit() else 0
                out['errors'] = int(block['Errors']) if block.get('Errors', '').isdigit() else 0
                block = None
            elif not line.strip():
                block = None
            continue
        bare = LOG_PREFIX.sub('', line)
        m = BOTH_CHANGED.search(bare)
        if m:
            name = _relative(m.group(1), roots)
            if name not in both:
                both.append(name)
            continue
        m = FILES_EQUAL[0].search(bare) or FILES_EQUAL[1].search(bare)
        if m:
            equal.add(_relative(m.group(1), roots))
            continue
        m = CONFLICT_WINNER.search(bare)
        if m:
            winner[_relative(m.group(1), roots)] = 'source' if m.group(2) == '1' else 'destination'
            continue
        m = CONFLICT_MOVE.search(bare)
        if m:
            name, copy = _relative(m.group(1), roots), _relative(m.group(2), roots)
        else:
            m = CONFLICT_RENAME.search(bare)
            if not m:
                continue
            copy = _relative(m.group(1), roots)
            name = re.sub(r'\.conflict\d+$', '', copy)
        copies = seen.setdefault(name, [])
        if copy not in copies:
            copies.append(copy)
    # a conflict: changed on both sides and not to the same bytes (an older .conflict copy carried on is none)
    for n in both:
        if n in equal:
            continue
        default = [n + '.conflict1'] if n in winner else [n + '.conflict1', n + '.conflict2']
        conflict = {'file': n, 'copies': sorted(seen.get(n) or default)}
        if n in winner:
            conflict['kept'] = winner[n]
        out['conflicts'].append(conflict)
    return out


# the per-file lines of an rclone log, bisync and sync alike: what a run changed, by the name relative to its root
FILE_CHANGE = re.compile(r'^(.+?): (?:Copied|Deleted|Moved|Updated modification time|Removing directory)\b')


def changed_tops(text):
    """The first path components of what a run changed - copied, deleted, moved aside, renamed - read from its log
    (2026-11-11): for a sync of a home's repositories (repos:) the repositories it touched."""
    tops = set()
    for line in text.splitlines():
        m = FILE_CHANGE.match(LOG_PREFIX.sub('', line.rstrip('\r')))
        if not m or m.group(1).startswith('- '):
            continue
        name = m.group(1).replace('\\', '/').strip('/')
        if name and ':' not in name:
            tops.add(name.split('/', 1)[0])
    return tops


def reindex_targets(plan, tops):
    """Where a run that changed something must reindex (2026-11-11: artifacts arrive by sync, and a home whose index
    does not know them fails - "artifact already exists" - or shows what is gone): per side that can have changed
    (both for bisync, the destination otherwise) the cMeta home and its repositories. A side that is a home's repos
    folder (repos:) gives the listed repositories that changed; a side that is one repository of a home
    (<home>/repos/<repo>) gives that repository. A local home is known by its repos.json, a remote one is checked
    there. -> [{side, remote, host, home, repos}]"""
    if not tops or plan.get('reindex') is False:
        return []
    out = []
    for key in (('source', 'destination') if plan['mode'] == 'bisync' else ('destination',)):
        side = plan[key]
        path = str(side['path'])
        parts = [p for p in path.split(':', 2)[-1].split('/')] if side['remote'] else list(Path(path).parts)
        while parts and parts[-1] in ('', '.'):
            parts.pop()
        listed = plan.get('repos')
        if listed is not None:
            if not parts or parts[-1] != 'repos':
                continue
            repos = sorted(t for t in tops if listed == '*' or t in listed)
            home = parts[:-1]
        else:
            if len(parts) < 3 or parts[-2] != 'repos':
                continue
            repos, home = [parts[-1]], parts[:-2]
        if not repos or not home:
            continue
        if side['remote']:
            home = '/'.join(home) or '/'
        else:
            home = str(Path(*home))
            if not (Path(home) / 'repos.json').is_file():
                continue
        target = {'side': key, 'remote': side['remote'], 'host': side.get('host', 'local'), 'home': home, 'repos': repos}
        if side.get('cx'):
            target['cx'] = side['cx']          # (the cx the endpoint names for its home, 2026-12-11)
        out.append(target)
    return out


def banner(word, summary):
    """The verdict in large letters (as cx host sync prints it), the summary under it, a part per line."""
    font = {'S': (' ###', '#   ', ' ## ', '   #', '### '), 'U': ('#  #', '#  #', '#  #', '#  #', ' ## '),
            'C': (' ###', '#   ', '#   ', '#   ', ' ###'), 'E': ('####', '#   ', '### ', '#   ', '####'),
            'F': ('####', '#   ', '### ', '#   ', '#   '), 'A': (' ## ', '#  #', '####', '#  #', '#  #'),
            'I': ('###', ' # ', ' # ', ' # ', '###'), 'L': ('#   ', '#   ', '#   ', '#   ', '####'),
            'D': ('### ', '#  #', '#  #', '#  #', '### '), 'O': (' ## ', '#  #', '#  #', '#  #', ' ## '),
            'N': ('#  #', '## #', '# ##', '#  #', '#  #'), 'T': ('###', ' # ', ' # ', ' # ', ' # '),
            '!': ('#', '#', '#', ' ', '#')}
    rows = ['  '.join(font[c][i] for c in word if c in font) for i in range(5)]
    line = '=' * 100
    return '\n'.join([line] + rows + [''] + ['  ' + p for p in summary.split(' | ')] + [line])


def conflicts_text(summary, sides):
    """What the conflicts of a run are and what to do, a part per ' | ' (sides: the two sides' names)."""
    n = len(summary['conflicts'])
    kept = [c for c in summary['conflicts'] if c.get('kept')]            # a newer copy: it has the name on both sides
    lost = [c for c in summary['conflicts'] if not c.get('kept')]        # the same time on both sides: the name is gone
    head = f'CONFLICTS: {n} file{"s" if n > 1 else ""} changed on BOTH sides since the last run'
    gone = f'kept as .conflict1 ({sides[0]}) and .conflict2 ({sides[1]}); the name itself is gone on both sides until one is put back'
    if not lost:
        parts = [head + ' - the newer copy keeps the name on both sides, the other is kept beside it as <name>.conflict1']
    elif not kept:
        parts = [head + ' - ' + gone]
    else:
        parts = [head]
    who = {'source': sides[0], 'destination': sides[1]}
    if kept:
        if lost:
            parts.append(f'{len(kept)} with a newer copy - it keeps the name on both sides, the other is beside it as <name>.conflict1:')
        parts += [f'    {c["file"]}  (kept: the copy of {who[c["kept"]]})' for c in kept[:20]]
    if lost:
        if kept:
            parts.append(f'{len(lost)} with the same time on both sides, no newer copy - ' + gone + ':')
        parts += ['    ' + c['file'] for c in lost[:20]]
    if len(kept) > 20 or len(lost) > 20:
        parts.append(f'    ... and {max(len(kept) - 20, 0) + max(len(lost) - 20, 0)} more (the run log names them all)')
    if kept:
        parts.append('look at each kept copy: when it is the right one delete its .conflict1 on ONE side, when it is not copy '
                     'the .conflict1 over the name there and delete it - then run the sync again')
    if lost:
        parts.append('resolve: on ONE side copy the right version back under its name and delete the conflict copies, '
                     'then run the sync again (it carries the name to the other side and puts the copies aside)')
    return ' | '.join(parts)


def progress_lines(text, state):
    """Of newly appended log text, the lines --progress shows: each statistics block as one line (stats_text) and the
    errors; state carries a partial line and an open block between calls."""
    out = []
    *lines, state['pending'] = (state.get('pending', '') + text).split('\n')
    for line in lines:
        line = line.rstrip('\r')
        if STATS_START.match(line):
            state['block'] = []
        elif state.get('block') is not None:
            if line.startswith('Elapsed time:'):
                out.append('    ' + state['label'] + ' ' + stats_text(state['block'] + [line]))
                state['block'] = None
            elif line.strip():
                state['block'].append(line)
        elif ' ERROR : ' in line:
            out.append('    ' + line)
    return out


@contextmanager
def follow_log(path, label=None):
    """Relay newly appended rclone output, keeping the log as the source of truth; with a label (--progress) only
    the statistics, one line each, and the errors."""
    # Preview, initial mirror and baseline may append to the same run log.
    # Start at its current end so a later stage never replays earlier output.
    with path.open('ab'):
        pass
    with path.open('rb') as stream:
        stream.seek(0, os.SEEK_END)
        stopped = threading.Event()
        errors = []

        def relay():
            decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
            state = {'label': label}

            def show(text):
                if label is None:
                    print(text, end='', flush=True)
                else:
                    for line in progress_lines(text, state):
                        print(line, flush=True)

            try:
                while True:
                    data = stream.read(65536)
                    if data:
                        show(decoder.decode(data))
                    elif stopped.is_set():
                        # The command has ended: what it wrote last may have landed between the empty read above
                        # and the stop - read to the end once more, or its last line never reaches the screen
                        data = stream.read(65536)
                        while data:
                            show(decoder.decode(data))
                            data = stream.read(65536)
                        show(decoder.decode(b'', final=True))
                        break
                    else:
                        stopped.wait(0.1)
            except (OSError, UnicodeError) as exc:
                errors.append(str(exc))

        thread = threading.Thread(target=relay, name='cmeta-sync-log', daemon=True)
        thread.start()
        try:
            yield
        finally:
            stopped.set()
            thread.join()
            if errors:
                print('Live display stopped: ' + errors[0] + '; full log: ' + str(path))


# The task's built-in state filters as they were up to 0.55.0: a pair's state made then carries a digest of them with
# the definition's own filters. Such a digest is still accepted (and rewritten at the next success), so that a built-in
# filter added by a release never demands a --resync of every pair (0.55.0.1 added one and every named sync stopped).
LEGACY_STATE_FILTERS = ['- **/sync--*/**', '- **/.cmeta-sync*', '- **/.cmeta-sync-backups/**']


# cMeta's sensitivity labels (the engine's repos.py), lowest first. A pair labelled above general carries what a site
# keeps for its people (2026-12-11): it is SENSITIVE - one way, never in another pair's also: chain, never into a cMeta
# repository, said before every run and asked at the console (a quiet run goes only with --sensitive).
SENSITIVITY_WORDS = ('public', 'general', 'confidential', 'highly-confidential', 'personal')


def sensitivity_of(value):
    """(the label, whether the pair is sensitive) of a definition's sensitivity: ('', False) without one. A word that
    is not one of cMeta's five labels is refused, never ranked by a guess."""
    if value is None:
        return '', False
    word = str(value).strip().lower()
    if word not in SENSITIVITY_WORDS:
        raise ValueError('sensitivity is one of ' + ', '.join(SENSITIVITY_WORDS) + " (cMeta's labels), not " + repr(value))
    return word, SENSITIVITY_WORDS.index(word) >= 2


def inside(path, folders):
    """The first of folders that holds path (or is it), compared as this system compares names; else ''."""
    p = os.path.normcase(os.path.realpath(str(path)))
    for f in folders:
        q = os.path.normcase(os.path.realpath(str(f)))
        if os.path.splitdrive(p)[0] == os.path.splitdrive(q)[0] and os.path.commonpath([p, q]) == q:
            return str(f)
    return ''


def identity_digests(plan):
    """
    What a pair is: its mode, the definition's own filters (not the task's built-in ones) and both endpoints.
    Returns (identity, its digest, the digest a state of 0.55.0 or before carries for the same pair).
    """
    identity = {'mode': plan['mode'], 'filters': list(plan.get('own_filters', plan['filters'])), 'format': 2}
    for key in ('source', 'destination'):
        identity[key] = {k: plan[key][k] for k in ('path', 'identity', 'target')}
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    legacy = dict(identity, filters=LEGACY_STATE_FILTERS + identity['filters'])
    legacy_digest = hashlib.sha256(json.dumps(legacy, sort_keys=True).encode()).hexdigest()
    return identity, digest, legacy_digest


# ---------------------------------------------------------------------------------------------------------------------
# mode git (2026-12-15): a pair that carries the commits of a git clone here, with their history, to a clone on the far
# side - a repository that has no git remote gets a real clone there (a site's git door serves only a real clone). A
# file sync never carries a .git (a .git under a two-way file sync breaks while the sync says it succeeded): git's own
# exchange does, by a bundle - made here, copied as the file modes copy (rclone over the host's ssh), fetched there and
# fast-forwarded. Never forced unless the run says --force; nothing is lost then (a stash, a ref).
# The tags that point into the branch's history travel with it (tags: no in the pair: none) - a version with a name
# is a tag, and a site's git door serves the tags of its clone. A new tag is made there; one that is there at another
# commit is refused and never moved (--force: moved, the old one kept there under a ref); none is ever deleted there.

# the words of the file modes: a pair of mode git has none of them
FILE_MODE_FIELDS = ('repos', 'dirs', 'exclude', 'exclude_categories', 'resync_mode', 'max_delete', 'initial_mode',
                    'initial_max_delete', 'transfers', 'bwlimit', 'remove_empty_dirs')

# the line after which the far side's script answers, a field a line (key=value): what a login shell prints before it
# is not read
GIT_MARK = '@@cmeta-sync-git'

GIT_SHA = re.compile(r'[0-9a-f]{40}(?:[0-9a-f]{24})?')

GIT_BRANCH = re.compile(r'[A-Za-z0-9_][A-Za-z0-9._/-]*')

GIT_TAG = re.compile(r'[A-Za-z0-9_][A-Za-z0-9._/+@-]*')

# the annotated tags of one run are named to git on a command line, which has an end (32,767 characters on Windows):
# what does not fit travels with the next run, and the run says so
GIT_TAGS_ROOM = 24000

# where the far side keeps a tag that --force moved (a folder of its own: git cannot keep refs/cmeta-sync/before-<run
# id>, the far head a forced run keeps, beside names under it)
GIT_TAGS_KEPT = 'refs/cmeta-sync/tags-before-%s/%s'

# what a run says when the far side did not take its tags (all or none)
TAGS_NOT_SET = ('the tags were not set there, none of them: one changed there since it was read, or the bundle did not '
                'bring it - run the sync again')


def git_branch_ok(name):
    """A branch name a pair may give (main, release/1.2): git's rules, kept simple - and nothing a shell would read."""
    return (isinstance(name, str) and bool(GIT_BRANCH.fullmatch(name)) and '..' not in name and '//' not in name
            and '/.' not in name and not name.endswith(('/', '.', '.lock')))


def git_tag_ok(name):
    """A tag name a pair carries (v1.4.0, release/2026-12, pkg@1.2+b3): git's rules, kept simple - and nothing a shell
    would read. A tag of another name stays here, and the run says so."""
    return (isinstance(name, str) and bool(GIT_TAG.fullmatch(name)) and '..' not in name and '//' not in name
            and '/.' not in name and not name.endswith(('/', '.', '.lock')))


def git_here(args, cwd=None, check=True, timeout=3600, stdin_text=None):
    """git on this machine, in cwd (its -C): what it printed. A failure is a ValueError with git's own last word, or ''
    without check. It never asks (no terminal, no prompt) and names files as they are (core.quotepath off); stdin_text
    is what it reads on its stdin (update-ref --stdin), else nothing."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    for k in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY', 'GIT_CEILING_DIRECTORIES'):
        env.pop(k, None)
    argv = ['git'] + (['-C', str(cwd)] if cwd else []) + ['-c', 'core.quotepath=off'] + [str(a) for a in args]
    try:
        fed = {'stdin': subprocess.DEVNULL} if stdin_text is None else {'input': stdin_text.encode('utf-8')}
        p = subprocess.run(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, **fed)
    except FileNotFoundError:
        raise ValueError('git is not on the PATH of this machine: a pair of mode git needs it')
    except subprocess.TimeoutExpired:
        raise ValueError('git %s did not end in %d s (in %s)' % (args[0], timeout, cwd))
    if p.returncode:
        if not check:
            return ''
        said = [x for x in p.stderr.decode('utf-8', 'replace').strip().splitlines() if x.strip()]
        raise ValueError('git %s (in %s): %s' % (args[0], cwd, said[0] if said else 'exit %d' % p.returncode))
    return p.stdout.decode('utf-8', 'replace')


def git_ok(args, cwd):
    """Whether git says yes (exit 0): merge-base --is-ancestor and the like."""
    try:
        git_here(args, cwd)
        return True
    except ValueError:
        return False


def git_lines(text, sep='\n'):
    return [x for x in str(text or '').split(sep) if x.strip()]


def short(sha):
    return str(sha)[:10] if sha else 'none'


def counted(n, word):
    return '%d %s%s' % (n, word, '' if n == 1 else 's')


def by_version(name):
    """A key that sorts names with numbers as a person reads them: v0.9.0 before v0.10.0."""
    return [int(x) if i % 2 else x for i, x in enumerate(re.split(r'([0-9]+)', str(name)))]


def named(names, most=5):
    """Names for a line a person reads: the first ones, and how many more."""
    names = list(names)
    return ', '.join(names[:most]) + (' and %d more' % (len(names) - most) if len(names) > most else '')


def parse_tags(text):
    """What git show-ref --tags -d printed, as {name: {object, commit}}: the object a tag names (for an annotated tag
    its tag object) and the commit it leads to."""
    out = {}
    for line in git_lines(str(text or '').replace('\r', '')):
        sha, _, ref = line.strip().partition(' ')
        if not GIT_SHA.fullmatch(sha) or not ref.startswith('refs/tags/'):
            continue
        name = ref[len('refs/tags/'):]
        if name.endswith('^{}'):
            if name[:-3] in out:
                out[name[:-3]]['commit'] = sha
        else:
            out[name] = {'object': sha, 'commit': sha}
    return out


def git_tags(path, head):
    """The tags of the clone in path that point into the history of head - at one of its commits, a lightweight tag
    or an annotated one: {name: {object, commit, annotated}}. A tag of a commit that only another branch holds is
    not among them."""
    merged = {x.strip()[len('refs/tags/'):] for x in git_lines(git_here(
        ['for-each-ref', '--merged=' + head, '--format=%(refname)', 'refs/tags'], path))}
    every = parse_tags(git_here(['show-ref', '--tags', '-d'], path, check=False))
    return {n: dict(t, annotated=t['object'] != t['commit']) for n, t in every.items() if n in merged}


def tags_text(tags):
    """The tags of a run for a person: 1 tag (v0.2.0)."""
    return '%s (%s)' % (counted(len(tags), 'tag'), named(t['name'] for t in tags)) if tags else ''


def tag_ref_lines(tags, run_id):
    """What git update-ref --stdin is told there, all or nothing: a new tag is made (refused when one of that name
    came meanwhile), a moved one is set from the object that was read, its old one kept under GIT_TAGS_KEPT."""
    lines = []
    for t in tags:
        if t.get('old'):
            lines += ['create ' + GIT_TAGS_KEPT % (run_id, t['name']) + ' ' + t['old'],
                      'update refs/tags/%s %s %s' % (t['name'], t['object'], t['old'])]
        else:
            lines.append('create refs/tags/%s %s' % (t['name'], t['object']))
    return lines


def sh_folder(path):
    """A folder of the far side for its shell: a path the endpoint gives (':sftp:<path>', relative to the login's home
    as sftp takes it, or absolute) - "$HOME"/'<path>' or '<path>'."""
    path = str(path)
    if path.startswith(':sftp:'):
        path = path[len(':sftp:'):]
    return shlex.quote(path) if path.startswith('/') else '"$HOME"/' + shlex.quote(path)


def far_probe_script(path, branch, new='', tags=False):
    """The far side's answer to "what is in the destination?", as far_probe_here gives it here: kind (missing, notdir,
    empty, files, bare, clone), entries (besides .git), head_ref, branch_head, dirty (tracked files changed), roots (the
    first commits of every ref), ahead_by (the commits of the far branch after the source's head new, when the far side
    has it in its branch: the far side is ahead), tags (asked with tags: every tag there, as parse_tags reads it),
    error (git's first word when it refuses the clone, such as a dubious ownership), nogit. Read only."""
    return '\n'.join([
        'main() {',
        'P=' + sh_folder(path) + '; B=' + shlex.quote(branch) + '; NEW=' + shlex.quote(new),
        'echo ' + GIT_MARK,
        'command -v git >/dev/null 2>&1 || { echo nogit=1; return 0; }',
        'if [ ! -e "$P" ]; then echo kind=missing; return 0; fi',
        'if [ ! -d "$P" ]; then echo kind=notdir; return 0; fi',
        'n=$(ls -A "$P" | grep -v -x -F -c .git)',
        'if [ -e "$P/.git" ]; then',
        '  echo kind=clone; echo "entries=$n"',
        '  s=$(git -C "$P" status --porcelain --untracked-files=no 2>&1) || '
        '{ printf "error=%s\\n" "$(printf "%s\\n" "$s" | head -n 1)"; return 0; }',
        '  echo "dirty=$(printf "%s" "$s" | grep -c .)"',
        '  echo "head_ref=$(git -C "$P" symbolic-ref -q HEAD)"',
        '  h=$(git -C "$P" rev-parse -q --verify "refs/heads/$B^{commit}"); echo "branch_head=$h"',
        '  echo "roots=$(git -C "$P" rev-list --max-parents=0 --all | tr "\\n" " ")"',
        '  if [ -n "$NEW" ] && [ -n "$h" ] && [ "$h" != "$NEW" ] && git -C "$P" merge-base --is-ancestor "$NEW" "$h" '
        '2>/dev/null; then echo "ahead_by=$(git -C "$P" rev-list --count "$NEW..$h")"; fi',
    ] + (['  git -C "$P" show-ref --tags -d 2>/dev/null | sed "s/^/tag=/"'] if tags else []) + [
        'elif [ -f "$P/HEAD" ] && [ -d "$P/objects" ] && [ -d "$P/refs" ]; then echo kind=bare',
        'elif [ "$n" = 0 ]; then echo kind=empty',
        'else echo kind=files; echo "entries=$n"',
        'fi',
        '}',
        'main </dev/null', ''])


def far_prepare_script(path, branch):
    """The far side's new clone, before its bundle comes: the folder, git init, its HEAD on the branch."""
    return '\n'.join([
        'main() {',
        'P=' + sh_folder(path) + '; B=' + shlex.quote(branch),
        'echo ' + GIT_MARK,
        'mkdir -p "$P" && git -C "$P" init -q && git -C "$P" symbolic-ref HEAD "refs/heads/$B" && echo ready=1 '
        '|| echo "error=git init failed in $P"',
        '}',
        'main </dev/null', ''])


def far_apply_script(path, branch, action, old, new, bundle, run_id, message, tags=()):
    """The far side's step of a run, as far_apply_here does it here: the bundle (in the clone's .git) fetched, checked,
    and the branch brought to it - create (a new clone), adopt (a clone made in a folder of files, --force), ff (a
    fast-forward), force (the far head kept under refs/cmeta-sync/before-<run id>, its changes in a stash, then the
    source's head), same (the branch stays: tags alone). Then the tags of the run (git_tag_moves) are set, all or
    none: the annotated ones come with the bundle (bundle '': a run of lightweight tags alone has none). The bundle
    is removed whatever happens. Answers head, dirty, stashed, kept, tags_set, or error."""
    stash = ('git -c user.name=cmeta-sync -c user.email=cmeta-sync@localhost -c commit.gpgsign=false '
             'stash push -q -m "$MSG" || fail "git stash failed"; echo stashed=1')
    dirty = '[ -n "$(git status --porcelain --untracked-files=no)" ]'
    on_branch = ('[ "$(git symbolic-ref -q HEAD)" = "refs/heads/$B" ] || fail "the far clone has another branch checked '
                 'out than $B"')
    steps = {
        'create': ['git update-ref "refs/heads/$B" "$NEW" || fail "git update-ref failed"',
                   'git reset -q --hard || fail "git reset failed"'],
        'adopt': ['git update-ref "refs/heads/$B" "$NEW" || fail "git update-ref failed"',
                  'git reset -q >/dev/null; [ "$(git rev-parse HEAD)" = "$NEW" ] || fail "git reset failed"',
                  'if ' + dirty + '; then ' + stash + '; fi'],
        'ff': [on_branch,
               dirty + ' && fail "the far clone has uncommitted changes since it was read: run the sync again"',
               'git merge -q --ff-only "$NEW" || fail "git merge --ff-only failed (an untracked file in the way?)"'],
        'force': [on_branch,
                  'if [ -n "$OLD" ]; then git update-ref "refs/cmeta-sync/before-$RUN" "$OLD" || fail "git update-ref '
                  'failed"; echo "kept=refs/cmeta-sync/before-$RUN"; fi',
                  'if ' + dirty + '; then ' + stash + '; fi',
                  'git reset -q --hard "$NEW" || fail "git reset failed"'],
        'same': [],
    }[action]
    tags = list(tags)
    set_tags = []
    if any(t.get('annotated') for t in tags):
        # their tag objects come out of the bundle under names of the run, which are removed whatever happens
        set_tags.append('git fetch -q --no-tags "$F" "refs/tags/*:refs/cmeta-sync/incoming-$RUN/*" || fail "git fetch '
                        'of the tags from the bundle failed"')
    if tags:
        # a here-document that the shell does not read: the names go to git as they are
        set_tags += ["git update-ref --stdin <<'CMETA_SYNC_TAGS' || fail \"" + TAGS_NOT_SET + '"'] + \
            tag_ref_lines(tags, run_id) + ['CMETA_SYNC_TAGS', 'echo tags_set=%d' % len(tags)]
    return '\n'.join([
        'main() {',
        'P=' + sh_folder(path) + '; B=' + shlex.quote(branch) + '; NEW=' + shlex.quote(new) + '; OLD=' +
        shlex.quote(old or '') + '; RUN=' + shlex.quote(run_id) + '; F=' + shlex.quote('.git/' + bundle if bundle else '') +
        '; MSG=' + shlex.quote(message),
        'echo ' + GIT_MARK,
        'fail() { echo "error=$*"; exit 3; }',
        'cd "$P" || fail "no folder $P"',
        'clean() { [ -z "$F" ] || rm -f "$P/$F"; git for-each-ref --format="delete %(refname)" '
        '"refs/cmeta-sync/incoming-$RUN" 2>/dev/null | git update-ref --stdin 2>/dev/null; }',
        'trap clean EXIT',
        '[ -z "$F" ] || [ -f "$F" ] || fail "the bundle did not arrive: $P/$F"',
        'cur=$(git rev-parse -q --verify "refs/heads/$B^{commit}")',
        '[ "$cur" = "$OLD" ] || fail "the far branch $B moved since it was read (now ${cur:-none}): run the sync again"',
    ] + ([] if action == 'same' else [
        'git fetch -q --no-tags "$F" "refs/heads/$B" || fail "git fetch from the bundle failed"',
        '[ "$(git rev-parse FETCH_HEAD)" = "$NEW" ] || fail "the bundle does not bring $NEW"',
    ]) + steps + set_tags + [
        'echo "head=$(git rev-parse HEAD)"',
        'echo "dirty=$(git status --porcelain --untracked-files=no | grep -c .)"',
        '}',
        'main </dev/null', ''])


def parse_far(text):
    """The fields a far side's script printed after GIT_MARK (None without it: the script never ran)."""
    lines = str(text or '').replace('\r', '').split('\n')
    if GIT_MARK not in lines:
        return None
    out, tags = {}, []
    for line in lines[lines.index(GIT_MARK) + 1:]:
        key, sep, value = line.partition('=')
        if not sep or not re.fullmatch(r'[a-z_]+', key):
            continue
        value = value.strip()
        if key == 'tag':
            tags.append(value)
        elif key in ('dirty', 'entries', 'ahead_by', 'tags_set'):
            out[key] = int(value) if value.isdigit() else 0
        elif key == 'roots':
            out[key] = [x for x in value.split() if GIT_SHA.fullmatch(x)]
        elif key in ('branch_head', 'head'):
            out[key] = value if GIT_SHA.fullmatch(value) else ''
        elif key in ('nogit', 'ready', 'stashed'):
            out[key] = value == '1'
        else:
            out[key] = value
    found = parse_tags('\n'.join(tags))
    if found:
        out['tags'] = found
    return out


def far_probe_here(path, branch, new='', tags=False):
    """What a destination on this machine holds - the fields of far_probe_script."""
    p = Path(path)
    if not p.exists():
        return {'kind': 'missing'}
    if not p.is_dir():
        return {'kind': 'notdir'}
    entries = [n for n in os.listdir(p) if n != '.git']
    if (p / '.git').exists():
        try:
            dirty = len(git_lines(git_here(['status', '--porcelain', '--untracked-files=no'], p)))
        except ValueError as exc:
            return {'kind': 'clone', 'entries': len(entries), 'error': str(exc)}
        head = git_here(['rev-parse', '-q', '--verify', 'refs/heads/%s^{commit}' % branch], p, check=False).strip()
        out = {'kind': 'clone', 'entries': len(entries), 'dirty': dirty,
               'head_ref': git_here(['symbolic-ref', '-q', 'HEAD'], p, check=False).strip(), 'branch_head': head,
               'roots': git_here(['rev-list', '--max-parents=0', '--all'], p, check=False).split()}
        if new and head and head != new and git_ok(['merge-base', '--is-ancestor', new, head], p):
            out['ahead_by'] = int(git_here(['rev-list', '--count', new + '..' + head], p).strip())
        found = parse_tags(git_here(['show-ref', '--tags', '-d'], p, check=False)) if tags else {}
        if found:
            out['tags'] = found
        return out
    if (p / 'HEAD').is_file() and (p / 'objects').is_dir() and (p / 'refs').is_dir():
        return {'kind': 'bare'}
    return {'kind': 'files', 'entries': len(entries)} if entries else {'kind': 'empty'}


def far_apply_here(path, branch, action, old, new, bundle, run_id, message, tags=()):
    """The far side's step of a run for a destination on this machine - what far_apply_script does there (bundle: its
    file here, None when the run needs none)."""
    p = Path(path)
    if action in ('create', 'adopt'):
        p.mkdir(parents=True, exist_ok=True)
        git_here(['init', '-q'], p)
        git_here(['symbolic-ref', 'HEAD', 'refs/heads/' + branch], p)
    cur = git_here(['rev-parse', '-q', '--verify', 'refs/heads/%s^{commit}' % branch], p, check=False).strip()
    if cur != (old or ''):
        raise ValueError('the far branch %s moved since it was read (now %s): run the sync again' % (branch, short(cur)))
    if action != 'same':
        git_here(['fetch', '-q', '--no-tags', str(bundle), 'refs/heads/' + branch], p)
        if git_here(['rev-parse', 'FETCH_HEAD'], p).strip() != new:
            raise ValueError('the bundle does not bring ' + new)

    def dirty():
        return bool(git_lines(git_here(['status', '--porcelain', '--untracked-files=no'], p)))

    def stash():
        git_here(['-c', 'user.name=cmeta-sync', '-c', 'user.email=cmeta-sync@localhost', '-c', 'commit.gpgsign=false',
                  'stash', 'push', '-q', '-m', message], p)
        out['stashed'] = True

    out = {}
    if action not in ('create', 'adopt') and git_here(['symbolic-ref', '-q', 'HEAD'], p, check=False).strip() != \
            'refs/heads/' + branch:
        raise ValueError('the far clone has another branch checked out than ' + branch)
    if action == 'create':
        git_here(['update-ref', 'refs/heads/' + branch, new], p)
        git_here(['reset', '-q', '--hard'], p)
    elif action == 'adopt':
        git_here(['update-ref', 'refs/heads/' + branch, new], p)
        git_here(['reset', '-q'], p, check=False)          # the index is the commit; the folder's files stay as they are
        if dirty():
            stash()
    elif action == 'ff':
        if dirty():
            raise ValueError('the far clone has uncommitted changes since it was read: run the sync again')
        git_here(['merge', '-q', '--ff-only', new], p)
    elif action == 'force':
        if old:
            git_here(['update-ref', 'refs/cmeta-sync/before-' + run_id, old], p)
            out['kept'] = 'refs/cmeta-sync/before-' + run_id
        if dirty():
            stash()
        git_here(['reset', '-q', '--hard', new], p)
    tags = list(tags)
    if tags:
        incoming = 'refs/cmeta-sync/incoming-' + run_id
        try:
            if any(t.get('annotated') for t in tags):
                git_here(['fetch', '-q', '--no-tags', str(bundle), 'refs/tags/*:%s/*' % incoming], p)
            try:
                git_here(['update-ref', '--stdin'], p, stdin_text='\n'.join(tag_ref_lines(tags, run_id)) + '\n')
            except ValueError as exc:
                raise ValueError('%s (%s)' % (TAGS_NOT_SET, exc))
        finally:
            gone = git_lines(git_here(['for-each-ref', '--format=delete %(refname)', incoming], p, check=False))
            if gone:
                git_here(['update-ref', '--stdin'], p, check=False, stdin_text='\n'.join(gone) + '\n')
        out['tags_set'] = len(tags)
    out['head'] = git_here(['rev-parse', 'HEAD'], p).strip()
    out['dirty'] = len(git_lines(git_here(['status', '--porcelain', '--untracked-files=no'], p)))
    return out


def git_relation(src, far):
    """How the far branch's head stands to the source's, read in the source: {} (no far head, or the same), or
    how: behind (a fast-forward), ahead (by: the far commits the source lacks), diverged, unknown (a commit the
    source has never seen); known: the source has the far head."""
    old, new, p = far.get('branch_head') or '', src['head'], src['path']
    if far.get('kind') != 'clone' or not old or old == new:
        return {}
    if git_here(['cat-file', '-t', old], p, check=False).strip() != 'commit':
        # a commit made there: the far side says whether its branch only went on from the source's head
        return {'how': 'ahead', 'known': False, 'by': far['ahead_by']} if far.get('ahead_by') else {'how': 'unknown',
                                                                                                   'known': False}
    if git_ok(['merge-base', '--is-ancestor', old, new], p):
        return {'how': 'behind', 'known': True}
    if git_ok(['merge-base', '--is-ancestor', new, old], p):
        return {'how': 'ahead', 'known': True, 'by': int(git_here(['rev-list', '--count', new + '..' + old], p).strip())}
    return {'how': 'diverged', 'known': True}


def git_tag_moves(src, far, force):
    """What a run does to the far side's tags, from the source's tags that point into the branch's history (src['tags'];
    None: the pair carries none) and every tag the far side has: -> (the tags to set there, each {name, object, commit,
    annotated, old, old_commit} - old: the object the far tag names now, '' for a new one -, refused, notes, how many
    travel with a later run). A tag the far side has at the same object is left; one it has at another commit, or as
    another tag object, is never moved silently: refused, with what to do - --force moves it, and the far side keeps
    the old one under refs/cmeta-sync/tags-before-<run id>/. A far tag the source lacks (deleted here, or made there)
    stays as it is: no run deletes a tag."""
    mine, theirs = src.get('tags'), far.get('tags') or {}
    todo, refused, notes = [], [], []
    for name in sorted(mine or {}, key=by_version):
        t, there = mine[name], theirs.get(name)
        if there and there.get('object') == t['object']:
            continue
        todo.append(dict(t, name=name, old=(there or {}).get('object', ''), old_commit=(there or {}).get('commit', '')))
    skipped = sorted(src.get('tags_skipped') or [], key=by_version)
    if skipped:
        notes.append('%s NOT carried (a name with other characters than letters, digits and . _ / + @ -): %s'
                     % (counted(len(skipped), 'tag'), named(skipped)))
    moved = [t for t in todo if t['old']]
    if moved:
        def where(t):
            if t['old_commit'] == t['commit']:
                return ('the tag %s is another tag object there than here, of the same commit %s (tagged again?)'
                        % (t['name'], short(t['commit'])))
            return 'the tag %s is at %s there and at %s here' % (t['name'], short(t['old_commit']), short(t['commit']))
        what = '; '.join(where(t) for t in moved[:5]) + ('; and %d more' % (len(moved) - 5) if len(moved) > 5 else '')
        one, first = len(moved) == 1, moved[0]
        kept = '%s kept there as %s' % ('its old one is' if one else 'the old ones are',
                                        GIT_TAGS_KEPT % ('<run id>', first['name'] if one else '<tag>'))
        if force:
            notes.append('forced: %s - moved there, %s' % (what, kept))
        else:
            refused.append(
                '%s: a tag that is there is never moved silently - who took that version would get another one under '
                'the same name. Give what changed a new name here (git tag <new name>) and set this one back to what it '
                'is there (git tag -f %s %s), or remove the far tag when it is the wrong one (git tag -d %s in the far '
                'clone), and run again - or run with --force: %s moved there and %s'
                % (what, first['name'], short(first['old']), first['name'], 'it is' if one else 'they are', kept))
    # the annotated tags of a run are named to git: what does not fit on its command line waits for the next run
    now, later, room = [], 0, GIT_TAGS_ROOM
    for t in todo:
        if t['annotated']:
            room -= len(t['name']) + 12
            if room < 0:
                later += 1
                continue
        now.append(t)
    if later and not refused:
        notes.append('%s more travel with the next run (a run names so many annotated tags to git as fit on a command '
                     'line): run the sync again' % counted(later, 'tag'))
    return now, refused, notes, later


def git_move(src, far, rel, force):
    """What a run does to the far side: the branch (git_branch_move) and, when that is not refused, the tags
    (git_tag_moves) - {action, old, known, refused, notes, tags: [the tags to set there], tags_later}. A run whose
    branch is the same there still has work when a tag is new: action same with tags."""
    out = git_branch_move(src, far, rel, force)
    out.update(tags=[], tags_later=0)
    if out['refused'] or not out['action']:
        return out
    tags, refused, notes, later = git_tag_moves(src, far, force)
    out['notes'] += notes
    if refused:
        out['refused'] += refused
        out['action'] = ''
    else:
        out.update(tags=tags, tags_later=later)
    return out


def git_branch_move(src, far, rel, force):
    """What a run does to the far side, from the source, what the far side holds and how the two heads stand:
    {action: create | adopt | same | ff | force, old: the far head, known, refused: [what stops it and what to do],
    notes: [said with the verdict]}. A refusal is never forced, but --force takes over a folder of files, another head
    of the branch and uncommitted changes there - their state kept there (a stash, a ref); another history (a different
    first commit) is another repository and stays refused."""
    branch, new = src['branch'], src['head']
    out = {'action': '', 'old': far.get('branch_head') or '', 'known': bool(rel.get('known')), 'refused': [],
           'notes': []}
    refuse, note = out['refused'].append, out['notes'].append
    if src.get('dirty'):
        note('the source has %s: NOT carried - only commits travel' % counted(src['dirty'], 'uncommitted change'))
    kind = far.get('kind')
    files = ('the destination holds files (%d at its top) but no git clone (a copy a file sync made?): move it aside '
             'and run again - the clone is made in a missing or empty folder - or run with --force to make the clone in '
             'place (the files that differ from the commit go to a stash there: git stash list)' % (far.get('entries') or 0))
    if far.get('nogit'):
        refuse('git is not on the far side (its login shell finds none): install git there')
    elif far.get('error'):
        refuse('git refuses the far clone: %s' % far['error'] + (' (a folder of another user: git config --global --add '
                                                                 'safe.directory <folder> there)' if 'safe.directory' in
                                                                far['error'] or 'ownership' in far['error'] else ''))
    elif kind == 'notdir':
        refuse('the destination is a file, not a folder')
    elif kind == 'bare':
        refuse('the destination is a bare repository: a pair of mode git keeps a clone with its files there - name '
               'another folder')
    elif kind in ('missing', 'empty'):
        out['action'] = 'create'
    elif kind == 'files':
        out['action'] = 'adopt' if force else refuse(files) or ''
    elif kind != 'clone':
        refuse('the far side answered what this sync does not know (kind=%s)' % kind)
    if out['refused'] or kind != 'clone':
        return out
    roots = set(far.get('roots') or [])
    if roots and not roots & set(src['roots']):
        refuse('the far clone has another history (its first commit %s, here %s): it is another repository - move it '
               'aside or name another destination (--force does not change that)'
               % (', '.join(short(r) for r in sorted(roots)), ', '.join(short(r) for r in src['roots'])))
        return out
    old, head_ref = out['old'], far.get('head_ref') or ''
    if not old and (not roots or head_ref == 'refs/heads/' + branch):
        # a clone without a commit of the branch (git init, a first run cut short): made as a new one
        if far.get('entries'):
            out['action'] = 'adopt' if force else refuse(files.replace('but no git clone', 'and a clone without commits')) or ''
        else:
            out['action'] = 'create'
        return out
    if head_ref != 'refs/heads/' + branch:
        now = head_ref[len('refs/heads/'):] if head_ref.startswith('refs/heads/') else head_ref or 'a detached HEAD'
        if head_ref:
            refuse('the far clone has %s checked out, not %s: check out %s there (git checkout %s) - or name its branch '
                   'in the pair (branch: %s)' % (now, branch, branch, branch, now))
        else:
            # parked at a commit or a tag there (a release held back by hand): no run moves it, forced or not
            refuse('the far clone has a detached HEAD checked out, not %s: it is parked at a commit there (a release held '
                   'back by hand?) and no run moves it - check out %s there (git checkout %s) when this sync shall bring '
                   'it up again' % (branch, branch, branch))
        return out
    how = rel.get('how')
    if old == new:
        out['action'] = 'same'
    elif how == 'behind':
        out['action'] = 'ff'
    else:
        if how == 'ahead':
            text = ('the far branch %s has %s the source lacks (%s..%s): bring them here first (a bundle or git fetch '
                    'from there, then a merge) and run again' % (branch, counted(rel.get('by') or 0, 'commit'),
                                                              short(new), short(old)))
        else:
            text = ('the far branch %s and the source\'s have diverged (the far head %s is %s): bring the far commits '
                    'here, merge, and run again' % (branch, short(old), 'in the source\'s history but not under its '
                                                    'head' if how == 'diverged' else 'not in the source\'s history'))
        if force:
            out['action'] = 'force'
            note('forced: the far head %s is kept there under refs/cmeta-sync/before-<run id>' % short(old))
        else:
            refuse(text + ' - or run with --force: the far branch is set to the source\'s head and its own head is '
                          'kept there under refs/cmeta-sync/before-<run id>')
    dirty = far.get('dirty') or 0
    if dirty and not out['refused']:
        if force:
            out['action'] = 'force'
            note('forced: the far side\'s %s went to a stash there (git stash list)' % counted(dirty, 'uncommitted change'))
        else:
            refuse('the far clone has %s (git status there): commit them and bring them here, or put them aside (git '
                   'stash), and run again - or run with --force: they go to a stash there (git stash list)'
                   % counted(dirty, 'uncommitted change'))
    elif dirty:
        refuse('the far clone also has %s (git status there)' % counted(dirty, 'uncommitted change'))
    if out['refused']:
        out['action'] = ''
    return out


def git_set_back(src, move, last):
    """The words for a far branch that somebody set back since the last run of the pair (last: the far head that run
    left there; move: what this run does): '' unless this run fast-forwards a far head that is an older commit than
    the one the last run left. The run still goes: a branch set back there does not hold against the next run, and
    the dry run and the verdict say so."""
    old = move.get('old') or ''
    if move.get('action') != 'ff' or not last or not old or old == last or \
            not git_ok(['merge-base', '--is-ancestor', old, last], src['path']):
        return ''
    return ('the far branch %s was set back there since the last run of this pair (that run left it at %s, it is at %s '
            'now): this run moves it FORWARD again. To take commits back, revert them here (git revert) and run; to hold '
            'the far clone at a release, check the release out there (git checkout <tag>): a run then stops until its '
            'branch is checked out again' % (src['branch'], short(last), short(old)))


def git_counts(src, move):
    """What travels: (the commits the far side gets, the files that change there - names relative to the clone)."""
    p, new, old, action = src['path'], src['head'], move.get('old'), move['action']
    if action == 'same' or (action == 'force' and old == new):
        return 0, []
    if old and move.get('known'):
        base = git_here(['merge-base', old, new], p, check=False).strip()
        commits = int(git_here(['rev-list', '--count', new] + (['^' + base] if base else []), p).strip())
        return commits, git_lines(git_here(['diff', '--name-only', '-z', old, new], p), '\0')
    return (int(git_here(['rev-list', '--count', new], p).strip()),
            git_lines(git_here(['ls-tree', '-r', '--name-only', '-z', new], p), '\0'))


def git_bundle(src, move, bundle):
    """The bundle of the run: the branch, without the commits the far side has (none when it has no commit the source
    knows, or when the source's head is one of its commits), and the annotated tags of the run (their tag objects: a
    lightweight tag is a name for a commit the branch brings or the far side has, and needs none); checked to bring
    the head and the tags that were read. -> whether a bundle was made: a run of lightweight tags alone needs none."""
    p, new, old, branch = src['path'], src['head'], move.get('old'), src['branch']
    carried = move['action'] != 'same'
    tags = [t for t in move.get('tags') or [] if t.get('annotated')]
    if not carried and not tags:
        return False
    argv = ['bundle', 'create', str(bundle)] + (['refs/heads/' + branch] if carried else []) + \
        ['refs/tags/' + t['name'] for t in tags]
    if not carried:
        argv.append('^' + new)                         # the tag objects alone: their commits are there
    elif old and move.get('known'):
        base = git_here(['merge-base', old, new], p, check=False).strip()
        if base and base != new:
            argv.append('^' + base)
    git_here(argv, p)
    heads = [x.split() for x in git_lines(git_here(['bundle', 'list-heads', str(bundle)], p))]
    if carried and [new, 'refs/heads/' + branch] not in heads:
        raise ValueError('the source branch %s moved while the run read it: run the sync again' % branch)
    for t in tags:
        if [t['object'], 'refs/tags/' + t['name']] not in heads:
            raise ValueError('the source tag %s moved while the run read it: run the sync again' % t['name'])
    return True


def git_range_text(src, move):
    """The range a run carries, for a person: old..new (branch): N commits, M files, K tags (their names)."""
    branch, new, old = src['branch'], src['head'], move.get('old')
    tags = tags_text(move.get('tags') or [])
    what = counted(move.get('commits') or 0, 'commit') + ', ' + counted(len(move.get('names') or []), 'file') + \
        (', ' + tags if tags else '')
    return {'same': 'the far clone is at %s (%s): %s' % (short(new), branch, '0 commits, ' + tags if tags else
                                                         'nothing to carry'),
            'create': 'a new clone at %s (%s): %s' % (short(new), branch, what),
            'adopt': 'a clone made in the folder of files, at %s (%s): %s' % (short(new), branch, what),
            'ff': '%s..%s (%s): %s' % (short(old), short(new), branch, what),
            'force': '%s -> %s (%s), forced: %s' % (short(old), short(new), branch, what)}.get(move['action'], '')


def leaves_out_git(d):
    """Whether a file pair's own excludes name .git (.git/**, **/.git/**, /.git/**): it carries no clone's history."""
    return any(re.search(r'(?:^|/)\.git(?:/|$)', str(rule)) for rule in (d.get('exclude') or []))


def folders_overlap(a, b):
    """Whether two folders of pair_folders are one, or one holds the other, on the same machine."""
    if a['host'] != b['host']:
        return False
    if a['remote']:
        x, y = posixpath.normpath(a['path']), posixpath.normpath(b['path'])
        return x == y or x.startswith(y.rstrip('/') + '/') or y.startswith(x.rstrip('/') + '/')
    x, y = (os.path.normcase(os.path.realpath(f['path'])) for f in (a, b))
    return os.path.splitdrive(x)[0] == os.path.splitdrive(y)[0] and os.path.commonpath([x, y]) in (x, y)


class CTask(InitCTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path=__file__, **kwargs)

    def access(self, category, command, **params):
        r = self.cm.access(dict(category=self.cmeta['uses_categories'][category],
                                command=command, con=False, **params))
        if r['return']:
            raise ValueError(r.get('error', str(r['return'])))
        return r

    def read(self, path):
        r = self.cm.utils.files.safe_read_file(str(path))
        if r['return']:
            raise ValueError(r['error'])
        return r['data']

    def write(self, path, data):
        r = self.cm.utils.files.safe_write_file(str(path), data, atomic=True)
        if r['return']:
            raise ValueError(r['error'])

    def in_archive_repo(self, path):
        """Whether the sync at `path` is kept in an archive repository ("archive: true" in its _cmr.yaml: a
        retired sync, 2026-12-11) - left out of the list of syncs, still run by its exact name. Read from the file
        and kept per repository, so that a flag added later is seen without a reindex."""
        cache = self.__dict__.setdefault('_archive_repos', {})
        d = os.path.dirname(os.path.abspath(str(path or '')))
        for _ in range(8):
            if d in cache:
                return cache[d]
            if os.path.isfile(os.path.join(d, '_cmr.yaml')) or os.path.isfile(os.path.join(d, '_cmr.json')):
                loaded = self.cm.utils.files.safe_read_yaml_or_json(os.path.join(d, '_cmr'))
                cache[d] = bool(((loaded.get('data') or {}) if loaded.get('return', 1) == 0 else {}).get('archive'))
                return cache[d]
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
        return False

    def task(self, ctx, task_ref, **params):
        r = self.cm.access(dict(category=self.category_alias + ',' + self.category_uid,
                                command='run', arg1=task_ref, ctx=ctx, con=False,
                                quiet=ctx['control'].get('quiet', False), **params))
        if r['return']:
            raise ValueError(r.get('error', str(r['return'])))
        return r

    def endpoint(self, ctx, spec, repos):
        if not isinstance(spec, dict) or set(spec) - {'host', 'path', 'cref', 'cx'}:
            raise ValueError('endpoint must contain host and exactly one of path/cref (and, on a host, optionally cx)')
        host = spec.get('host', 'local')
        remote = host != 'local'
        # cx (2026-12-11): the cx that serves the cMeta home of a remote endpoint, for the reindex after a run - a home
        # whose Python is not its own .venv (a site's home with a Python beside it). Without it: the home's .venv/bin/cx,
        # else the machine's cx, as before
        cx = spec.get('cx')
        if cx is not None:
            cx = str(cx).replace('\\', '/')
            if host == 'local':
                raise ValueError('cx is for an endpoint on a host: here the sync reindexes with its own engine')
            if not (cx.startswith('~/') or cx.startswith('/')) or '..' in cx.split('/') or '$' in cx or ' ' in cx:
                raise ValueError('cx is a path on the host, ~/... or absolute, without .., variables or spaces')
        path, cref = spec.get('path'), spec.get('cref')
        if bool(path) == bool(cref):
            raise ValueError('endpoint needs exactly one of path/cref')
        transport = {}
        if remote:
            if cref:
                raise ValueError('remote endpoints use path; cref resolves on the orchestrator only')
            transport = self.access('host', 'sync_endpoint', arg1=str(host).split('::')[-1])
            path = str(path).replace('\\', '/')
            # SFTP interprets a relative path against the SSH login home.
            if path.startswith('~/'):
                path = path[2:]
            if not path or path == '/' or '..' in path.split('/') or '$' in path or '~' in path:
                raise ValueError('use an explicit remote directory or ~/directory, without .. or variables')
            if repos is not None:
                path = posixpath.join(path, 'repos')
            resolved = ':sftp:' + path
        else:
            if cref:
                reference, _, suffix = str(cref).replace('\\', '/').partition('/')
                category, sep, name = reference.partition('::')
                if not sep:
                    raise ValueError('cref must be category::artifact[/subpath]')
                r = self.cm.access(dict(category=category, command='find', arg1=name, con=False))
                if r['return'] or len(r.get('artifacts', [])) != 1:
                    raise ValueError('cref must resolve to exactly one artifact: ' + str(cref))
                base = Path(r['artifacts'][0]['path']).resolve()
                path = base / safe_relative(suffix) if suffix else base
                Path(path).resolve().relative_to(base)
            path = Path(os.path.expandvars(str(path))).expanduser().resolve()
            if repos is not None:
                path /= 'repos'
            if path == Path(path.anchor):
                raise ValueError('select a directory below the filesystem root')
            resolved = str(path)
        out = dict(path=resolved, remote=remote, host=host,
                   identity=transport.get('host_uid', 'local'),
                   target=transport.get('target', ''), ssh=transport.get('cmd', ''),
                   host_repos=transport.get('repos', ''))
        if cx:
            out['cx'] = cx
        return out

    def definition(self, ctx, ref):
        ref = str(ref).split('::')[-1]
        r = self.access('sync', 'find', arg1=ref)
        if len(r['artifacts']) != 1:
            raise ValueError('name exactly one sync artifact: ' + ref)
        a = r['artifacts'][0]
        d = self.read(Path(a['path']) / '_desc.yaml')
        allowed = {'authors', 'description', 'mode', 'source', 'destination', 'repos',
                   'dirs', 'exclude', 'exclude_categories', 'resync_mode', 'max_delete',
                   'initial_mode', 'initial_max_delete', 'transfers', 'bwlimit', 'also',
                   'remove_empty_dirs', 'reindex', 'sensitivity', 'branch', 'tags'}
        if not isinstance(d, dict):
            raise ValueError('a sync description must be a mapping of fields')
        # A block (a mapping) the sync does not know belongs to another tool that reads the same artifact - such as
        # replica: of a site's replica, which finds its syncs by a tag and that block (2026-12-14): it is left as it
        # is. A plain field the sync does not know is refused: most likely one of its own words, mistyped.
        unknown = {k for k in set(d) - allowed if not isinstance(d[k], dict)}
        if unknown:
            raise ValueError('unknown sync description fields: ' + str(unknown))
        also = d.get('also', [])
        if not isinstance(also, list) or not all(isinstance(ref, str) and ref.strip() for ref in also):
            raise ValueError('also must be a list of sync artifact references')
        defaults = self.cdesc['defaults']
        mode = d.get('mode', defaults['mode'])
        if mode not in ('bisync', 'copy', 'oneway', 'mirror', 'git'):
            raise ValueError('mode must be bisync, copy/oneway, mirror or git')
        if mode == 'git':
            return self.git_definition(ctx, d, a, also)
        for word in ('branch', 'tags'):
            if word in d:
                raise ValueError("%s is a word of mode git (a pair that carries a git clone's commits), not of mode %s"
                                 % (word, mode))
        mode = 'copy' if mode == 'oneway' else mode
        remove_empty_dirs = d.get('remove_empty_dirs', defaults.get('remove_empty_dirs', False))
        if not isinstance(remove_empty_dirs, bool):
            raise ValueError('remove_empty_dirs must be a boolean')
        if remove_empty_dirs and mode != 'bisync':
            raise ValueError('remove_empty_dirs is supported only for bisync')
        repos = d.get('repos')
        if repos is not None and repos != '*' and (not isinstance(repos, list) or not repos):
            raise ValueError('repos must be a nonempty list of directory names or "*"')
        if repos is not None and d.get('dirs'):
            raise ValueError('use repos or dirs, not both')
        includes = repos if isinstance(repos, list) else d.get('dirs', [])
        if not isinstance(includes, list):
            raise ValueError('dirs must be a list of relative directories')
        includes = [safe_relative(p) for p in includes]
        sides = [self.endpoint(ctx, d.get(k), repos) for k in ('source', 'destination')]
        if sum(s['remote'] for s in sides) > 1:
            raise ValueError('this prototype supports local/local or local/SSH; run it on one endpoint')
        if not any(s['remote'] for s in sides):
            selected = [[os.path.normcase(os.path.realpath(os.path.join(s['path'], p)))
                         for p in (includes or [''])] for s in sides]
            for p1 in selected[0]:
                for p2 in selected[1]:
                    if os.path.splitdrive(p1)[0] == os.path.splitdrive(p2)[0] and os.path.commonpath([p1, p2]) in (p1, p2):
                        raise ValueError('selected sync directories must not overlap')
        excludes = d.get('exclude', [])
        if not isinstance(excludes, list):
            raise ValueError('exclude must be a list of rclone patterns')
        categories = d.get('exclude_categories', [])
        if not isinstance(categories, list):
            raise ValueError('exclude_categories must be a list of category directory names')
        if categories and repos is None:
            raise ValueError('exclude_categories requires repos; use exclude for ordinary directories')
        for category in categories:
            if (not isinstance(category, str) or not category or category in ('.', '..') or
                    any(c in category for c in '/\\:*?[]{}\r\n')):
                raise ValueError('exclude_categories needs literal category directory names, without paths or globs')
        # Never distribute orchestrator state, logs or backup data, even when
        # someone opts into copying other cache contents.
        filters = list(defaults['state_filters'])
        filters += ['- ' + str(p) for p in excludes]
        for repo in (includes if isinstance(repos, list) else ['*']):
            filters += ['- /' + repo + '/' + category + '/**' for category in categories]
        if includes:
            for p in includes:
                p = safe_relative(p)
                if any(c in p for c in '*?[]{}'):
                    raise ValueError('repo/dir selections are literal names, not globs')
                filters.append('+ /' + p + '/**')
            filters.append('- **')
        for side in sides:
            join = posixpath.join if side['remote'] else os.path.join
            side['selected_paths'] = [join(side['path'], p) for p in includes] if includes else [side['path']]
        parts = a['cmeta_ref_parts']
        uid = parts['artifact_uid']
        alias = parts['artifact_alias']
        initial = d.get('resync_mode', defaults['resync_mode'])
        if initial not in ('newer', 'older', 'path1', 'path2', 'larger', 'smaller'):
            raise ValueError('invalid resync_mode')
        initial_mode = d.get('initial_mode', defaults['initial_mode'])
        if initial_mode not in ('merge', 'mirror') or (initial_mode == 'mirror' and mode != 'bisync'):
            raise ValueError('initial_mode must be merge or mirror; mirror initialization requires bisync')
        initial_max_delete = int(d.get('initial_max_delete', defaults['initial_max_delete']))
        if initial_max_delete < 0:
            raise ValueError('initial_max_delete must be a nonnegative file count')
        max_delete = int(d.get('max_delete', defaults['max_delete_bisync' if mode == 'bisync' else 'max_delete_mirror']))
        if max_delete < 0 or (mode == 'bisync' and max_delete > 100):
            raise ValueError('invalid max_delete (percentage for bisync, count for mirror)')
        transfers = int(d.get('transfers', defaults['transfers']))
        if transfers < 1:
            raise ValueError('transfers must be a positive integer')
        # after a run that changed something, the cMeta repositories it changed are reindexed on each side
        # (2026-11-11); reindex: false for a pair whose homes must not be touched
        reindex = d.get('reindex', True)
        if not isinstance(reindex, bool):
            raise ValueError('reindex must be true or false')
        sensitivity, sensitive = sensitivity_of(d.get('sensitivity'))
        if sensitive:
            self.sensitive_checks(mode, repos, sides[1], sensitivity)
        plan = dict(alias=alias, uid=uid, cache='local:sync--' + alias + '--' + uid,
                    sensitivity=sensitivity, sensitive=sensitive,
                    state_ref='local:sync--' + alias + '--' + uid,
                    source=sides[0], destination=sides[1], mode=mode, filters=filters,
                    # the definition's own filters, after the task's built-in state_filters: what the identity of a
                    # pair is made of (a built-in filter added by a release is not a change of the definition)
                    own_filters=filters[len(defaults['state_filters']):],
                    resync_mode=initial, max_delete=max_delete,
                    initial_mode=initial_mode, initial_max_delete=initial_max_delete,
                    transfers=transfers, bwlimit=str(d.get('bwlimit', '')), also=also,
                    remove_empty_dirs=remove_empty_dirs, reindex=reindex, repos=repos)
        self.git_pairs_apart(ctx, plan, d)
        return plan

    def git_definition(self, ctx, d, a, also):
        """The plan of a pair of mode git (2026-12-15): its source a git clone here, its destination a folder here or
        on a host; branch: the branch it carries (default: the source's current one at each run); tags: whether the
        tags that point into the branch's history travel with it (default yes)."""
        wrong = sorted(k for k in FILE_MODE_FIELDS if k in d)
        if wrong:
            raise ValueError("a pair of mode git carries a git clone's commits, not files: %s %s for the file modes"
                             % (', '.join(wrong), 'is' if len(wrong) == 1 else 'are'))
        branch = d.get('branch')
        if branch is not None and not git_branch_ok(branch):
            raise ValueError('branch is the name of a branch of the source (main, release/1.2): letters, digits and . _ / -, '
                             'without .., a leading - or a trailing / - not ' + repr(branch))
        tags = d.get('tags', True)
        if not isinstance(tags, bool):
            raise ValueError("tags says whether the tags that point into the branch's history travel with it: yes (the "
                             'default) or no - not ' + repr(tags))
        if isinstance(d.get('source'), dict) and d['source'].get('host', 'local') != 'local':
            raise ValueError('the source of a pair of mode git is a git clone on this machine (host: local); its '
                             'destination may be on a host')
        sides = [self.endpoint(ctx, d.get(k), None) for k in ('source', 'destination')]
        if not sides[1]['remote'] and folders_overlap(*({'host': 'local', 'path': s['path'], 'remote': False}
                                                         for s in sides)):
            raise ValueError('the source and the destination of a pair of mode git are two folders, one not inside the other')
        reindex = d.get('reindex', True)
        if not isinstance(reindex, bool):
            raise ValueError('reindex must be true or false')
        sensitivity, sensitive = sensitivity_of(d.get('sensitivity'))
        if sensitive:
            self.sensitive_checks('git', None, sides[1], sensitivity)
        for side in sides:
            side['selected_paths'] = [side['path']]
        parts = a['cmeta_ref_parts']
        uid, alias = parts['artifact_uid'], parts['artifact_alias']
        plan = dict(alias=alias, uid=uid, cache='local:sync--' + alias + '--' + uid,
                    sensitivity=sensitivity, sensitive=sensitive, state_ref='local:sync--' + alias + '--' + uid,
                    source=sides[0], destination=sides[1], mode='git', branch=branch or '', tags=tags, filters=[],
                    own_filters=[],
                    resync_mode='', max_delete=0, initial_mode='', initial_max_delete=0, transfers=1, bwlimit='',
                    also=also, remove_empty_dirs=False, reindex=reindex, repos=None)
        self.git_pairs_apart(ctx, plan, d)
        return plan

    def host_identity(self, ref):
        """A host of a definition as the UID of its artifact (a name or alias,UID resolved by find, kept per run), else
        its name: two definitions name one host in different words."""
        known = self.__dict__.setdefault('_host_identity', {})
        key = str(ref)
        if key not in known:
            r = self.cm.access({'category': self.cmeta['uses_categories']['host'], 'command': 'find',
                                'arg1': key.split('::')[-1], 'con': False})
            found = (r.get('artifacts') or []) if not r.get('return') else []
            known[key] = found[0]['cmeta_ref_parts']['artifact_uid'] if len(found) == 1 else host_label(ref)
        return known[key]

    def pair_folders(self, ctx, d):
        """The folders a sync description works on, read without connecting: [{host, path, remote, side}] - each
        selected folder of each side (repos:/dirs: as the plan selects them; a pair of mode git: its two folders)."""
        git = d.get('mode') == 'git'
        repos = None if git else d.get('repos')
        includes = [] if git else (repos if isinstance(repos, list) else (d.get('dirs') or []))
        out = []
        for key in ('source', 'destination'):
            spec = d.get(key) if isinstance(d.get(key), dict) else {}
            host = spec.get('host', 'local')
            if host == 'local':
                base, join, ident = self.endpoint(ctx, spec, repos)['path'], os.path.join, 'local'
            else:
                base = str(spec.get('path') or '').replace('\\', '/')
                base = base[2:] if base.startswith('~/') else base
                base = posixpath.join(base, 'repos') if repos is not None else base
                join, ident = posixpath.join, self.host_identity(host)
            for path in ([join(base, safe_relative(p)) for p in includes] if includes else [base]):
                out.append({'host': ident, 'path': path, 'remote': host != 'local', 'side': key})
        return out

    def git_pairs_apart(self, ctx, plan, d):
        """A pair of mode git and a file pair never work on one folder (2026-12-15): a .git under a file sync breaks
        while the sync says it succeeded, and the file pair's writes would leave the clone dirty. Refused both ways,
        whichever of the two runs: the git pair's destination (the clone it keeps) in a folder of a file pair, or its
        source unless that file pair leaves .git out. The other definitions are read, never run; one that cannot be
        read is left out (its own run says why); a pair in an archive repository too."""
        git = plan['mode'] == 'git'
        r = self.cm.access(dict(category=self.cmeta['uses_categories']['sync'], command='find', con=False))
        mine = None
        for a in r.get('artifacts') or [] if not r.get('return') else []:
            if a['cmeta_ref_parts']['artifact_uid'] == plan['uid'] or self.in_archive_repo(a.get('path')):
                continue
            f = Path(a['path']) / '_desc.yaml'
            try:
                # a file pair looks only at the pairs of mode git: most definitions are passed over unread
                if not git and not re.search(r'^\s*["\']?mode["\']?\s*:\s*["\']?git["\']?\s*,?\s*$',
                                             f.read_text(encoding='utf-8', errors='replace'), re.M):
                    continue
                other = self.read(f)
                if not isinstance(other, dict) or (other.get('mode') == 'git') == git:
                    continue
                theirs = self.pair_folders(ctx, other)
            except Exception:
                continue
            mine = mine if mine is not None else self.pair_folders(ctx, d)
            pair_git, pair_file, folders_git, folders_file, file_alias = (
                (plan['alias'], other, mine, theirs, a['cmeta_ref_parts']['artifact_alias']) if git else
                (a['cmeta_ref_parts']['artifact_alias'], d, theirs, mine, plan['alias']))
            for g in folders_git:
                if g['side'] == 'source' and leaves_out_git(pair_file):
                    continue
                for f2 in folders_file:
                    if folders_overlap(g, f2):
                        where = g['path'] + ('' if g['host'] == 'local' else ' on ' + host_label(g['host']))
                        raise ValueError(
                            'the sync %s (mode git) works on the git clone %s, which the file pair %s (mode %s) also '
                            'carries: a repository is exchanged by git or under a file sync, never both - take the '
                            'folder out of one of the two%s' % (pair_git, where, file_alias,
                                                                pair_file.get('mode', 'bisync'),
                                                                ' (or leave .git out of the file pair: exclude: '
                                                                "['.git/**', '**/.git/**'])" if g['side'] == 'source'
                                                                else ''))

    def sensitive_checks(self, mode, repos, destination, sensitivity):
        """What the definition of a sensitive pair must be (2026-12-11): one way, and a destination outside every cMeta
        repository - a repository travels on (a sync of its own, a push), and what it holds goes with it. A local
        destination: not a repository of this home nor inside one, and no folder above it is a repository (_cmr.yaml);
        a destination on a host: not inside that host's repositories folder."""
        said = 'a pair labelled "sensitivity: %s"' % sensitivity
        if mode == 'bisync':
            raise ValueError(said + ' goes one way (mode: copy or mirror): nothing is ever written back to its source')
        if repos is not None:
            raise ValueError(said + " never goes into a cMeta home's repositories (repos:): name a folder outside every repository")
        path = str(destination['path'])
        if destination['remote']:
            # both as sftp takes them: relative to the login's home (the endpoint has dropped its ~/ already)
            folder = str(destination.get('host_repos') or '').rstrip('/')
            folder = folder[2:] if folder.startswith('~/') else folder
            there = path.split(':', 2)[-1].rstrip('/')
            if folder and (there == folder or there.startswith(folder + '/')):
                raise ValueError(said + ' never goes into the repositories folder of %s (%s)' % (destination['host'], folder))
            return
        r = self.cm.access({'category': 'repo', 'command': 'list', 'con': False})
        if r.get('return'):
            raise ValueError("this home's repositories could not be listed to check the destination: " + str(r.get('error')))
        plugged = [a['path'] for a in r.get('artifacts') or [] if a.get('path')]
        plugged.append(str(Path(str(self.cm.home_path)) / 'repos'))
        holder = inside(path, plugged)
        if not holder:
            holder = next((str(p) for p in Path(path).parents if (p / '_cmr.yaml').is_file()), '')
        if holder:
            raise ValueError(said + ' never goes into a cMeta repository - it would travel on with it: the destination '
                             + path + ' is inside ' + holder)

    def sensitive_agreed(self, ctx, plan, dry_run, sensitive):
        """Before a sensitive pair runs (2026-12-11): what it carries, from where to where, one way - always said; then
        the person at the console is asked (No by default). A quiet run, or one with nobody at the console, is refused
        unless the command says --sensitive (a page asks its own question first, then says it). -> True to go on,
        False when the person said no; ValueError when nobody can be asked."""
        source, destination = plan['source'], plan['destination']
        def where(s):
            return (host_label(s['host']) + ':' + s['path'].split(':', 2)[-1]) if s['remote'] else s['path']
        text = ('the sync %s carries data labelled "sensitivity: %s" - %s, one way, from %s to %s'
                % (plan['alias'], plan['sensitivity'], 'a dry run (it lists what would move: the names of the files in '
                   'its log)' if dry_run else plan['mode'], where(source), where(destination)))
        if ctx['control'].get('con'):
            print('cMeta warning: ' + text, flush=True)
        if sensitive:
            return True
        ask = getattr(self.cm.utils.sys, 'console_input', None)
        person = ask() if ask else (sys.stdin is not None and sys.stdin.isatty())
        if ctx['control'].get('quiet', False) or not person:
            raise ValueError(text + ': a run without a person to ask goes only with --sensitive')
        try:
            answer = input('cMeta info: run it now? [y/N] ').strip().lower()
        except EOFError:
            answer = ''
        if answer in ('y', 'yes'):
            return True
        if ctx['control'].get('con'):
            print('cMeta info: %s not run' % plan['alias'], flush=True)
        return False

    def expanded_plans(self, ctx, refs, ancestors=()):
        # Resolve every linked definition before any transfer or state update.
        plans = []
        for ref in refs:
            plan = self.definition(ctx, ref)
            if plan['uid'] in ancestors:
                raise ValueError('cycle in linked sync definitions: ' + plan['alias'])
            if plan.get('sensitive') and ancestors:
                raise ValueError('the sync %s is labelled "sensitivity: %s" and never runs in another pair\'s also: chain - '
                                 'run it by its own name' % (plan['alias'], plan['sensitivity']))
            if len(ancestors) >= 32:
                raise ValueError('linked sync definitions exceed 32 levels')
            plans.append(plan)
            plans.extend(self.expanded_plans(ctx, plan['also'], ancestors + (plan['uid'],)))
        return plans

    def command(self, ctx, argv, env):
        return self.task(ctx, 'cmd,c9ba0a88df394d7f', cmd=' '.join(quote(x) for x in argv),
                         env=env, capture_output=False, fail_if_nonzero_return_code=False,
                         print_extra_line=False)

    def transfer(self, ctx, plan, workdir, log, initial, dry, run_id, overwrite_all=False, live=False):
        setup = self.task(ctx, 'setup,a2f9b61079ce4333', name='rclone,e8cb2f6227de4121')
        source, dest = plan['source'], plan['destination']
        remote = next((s for s in (source, dest) if s['remote']), None)
        env = {'RCLONE_SFTP_SSH': remote['ssh']} if remote else {}
        argv = [setup['path'], 'bisync' if plan['mode'] == 'bisync' else
                ('sync' if plan['mode'] == 'mirror' else 'copy'), source['path'], dest['path']]
        argv += ['--log-level', 'INFO', '--log-file', str(log), '--stats', '10s',
                 '--transfers', str(plan['transfers']), '--retries', '1']
        if remote:
            argv += ['--sftp-disable-hashcheck']
        if dry:
            argv += ['--dry-run']
        if overwrite_all:
            argv += ['--ignore-times']
        if plan['bwlimit']:
            argv += ['--bwlimit', plan['bwlimit']]
        for rule in plan['filters']:
            argv += ['--filter', rule]
        if plan['mode'] == 'bisync':
            argv += ['--workdir', str(workdir), '--max-delete', str(plan['max_delete']),
                     '--resilient', '--recover', '--conflict-resolve', 'newer', '--conflict-loser', 'num']
            if plan.get('remove_empty_dirs', False):
                argv += ['--remove-empty-dirs']
            if initial:
                argv += ['--resync', '--resync-mode', plan['resync_mode']]
        elif plan['mode'] == 'mirror':
            argv += ['--max-delete', str(plan['max_delete'])]
        # What a run overwrites or deletes: the result artifact sync-backup--<alias>--<uid> of each side's local
        # repository, under <run id>/ - an artifact the index knows (before 2026-10-25: .cmeta-sync-backups beside the
        # synced folder). The local artifact is made now; the remote one gets its _cmeta after the run (mark_backup).
        backup_alias = 'sync-backup--' + plan['state_ref'].split(':', 1)[1].split('--', 1)[1]
        # not "sync_uid": that key is how find_state finds the pair's state artifact, and a second entry with it stops
        # every run ("multiple result entries claim this sync UID")
        local_art = self.access('result', 'get', arg1='local:' + backup_alias,
                                meta={'permanent': True, 'tags': ['sync-backup'], 'backup_of': plan['uid']})['artifact']
        remote_art = None
        for num, side in enumerate((source, dest), 1):
            if plan['mode'] != 'bisync' and num == 1:
                continue
            path = side['path']
            if side['remote']:
                # the local repository of the host's cMeta home (its repositories folder, as the host category
                # knows it: the declared sync.repos_path, else the probed home), whatever folder is synced - the
                # parent of a web root belongs to root (2026-10-25). rclone MOVES the replaced files there, so the
                # synced folder and the host's cMeta home must be on one filesystem.
                base = side.get('host_repos') or '~/CMETA/repos'
                # SFTP interprets a relative path against the SSH login home
                remote_art = posixpath.join(base[2:] if base.startswith('~/') else base, 'local', 'result', backup_alias)
                backup = ':sftp:' + posixpath.join(remote_art, run_id)
            else:
                backup = str(Path(local_art['path']) / run_id)
            argv += ['--backup-dir' + (str(num) if plan['mode'] == 'bisync' else ''), backup]
        # live: every line of the log as it comes; 'progress' (--progress): only its statistics, one line every 10 s
        show_live = live and ctx['control'].get('con')
        if show_live:
            print(('Preview (no files changed)' if dry else 'Syncing files') +
                  (', ' + str(plan['transfers']) + ' files at a time' if live == 'progress' else '') +
                  '; live log: ' + str(log), flush=True)
        with follow_log(log, plan['alias'] if live == 'progress' else None) if show_live else nullcontext():
            r = self.command(ctx, argv, env)
        if log.exists() and ctx['control'].get('con'):
            # Rclone logs contain paths/actions, never file bodies.
            # A first server sync can list hundreds of thousands of log files.
            # Keep the terminal useful; the complete plan stays in the run log.
            if live is not True or not show_live:
                with log.open(encoding='utf-8', errors='replace') as stream:
                    tail = deque(stream, maxlen=60)
                print(''.join(tail))
            print('Full transfer log: ' + str(log))
        if r.get('returncode', 0):
            raise ValueError('rclone failed (exit ' + str(r['returncode']) + '). See ' + str(log))
        if remote_art and not dry:
            self.mark_backup(ctx, setup['path'], env, local_art, remote_art, run_id)
        # where this run's backups went on each side, for the folders it left behind (leftovers)
        return dict(local_art=local_art, remote_art=remote_art, rclone=setup['path'], env=env)

    def leftovers(self, ctx, plan, workdir, run_id, moved, text):
        """After a two-way run that was not a first one: the folders it left behind - emptied of every file it carries,
        held on a side by files its filters leave out (SQLite side files, a lock ...), which rclone neither lists nor
        deletes - moved aside, whole, into the run's folder of each side's sync-backup artifact, as cx host sync does
        (the host category's sync_leftovers; 2026-11-12: a deleted folder stayed on the other side). moved: where the run's
        backups went (transfer). A failure is a warning, never the sync's. -> the notes for the verdict."""
        # each side named as cx host sync names them: this machine, or the host (the source / the destination when
        # both are here)
        here_only = not plan['source']['remote'] and not plan['destination']['remote']
        sides = []
        for word, side in (('the source', plan['source']), ('the destination', plan['destination'])):
            if side['remote']:
                sides.append({'where': host_label(side.get('host')), 'host': side.get('host'),
                              'root': side['path'][len(':sftp:'):],
                              'dest': posixpath.join(moved['remote_art'], run_id) if moved.get('remote_art') else ''})
            else:
                sides.append({'where': f'this machine ({word})' if here_only else 'this machine', 'host': 'local',
                              'root': side['path'], 'dest': str(Path(moved['local_art']['path']) / run_id)})
        try:
            r = self.cm.access({'category': self.cmeta['uses_categories']['host'], 'command': 'sync_leftovers',
                                'workdir': str(workdir), 'sides': sides, 'filters': list(plan['filters']),
                                'deleted': 'Queue delete' in text,
                                'partial': any(str(f).startswith('+') for f in plan['filters']),
                                'con': bool(ctx['control'].get('con')), 'quiet': True})
        except Exception as exc:                # a courtesy after a good run: never the sync's failure
            r = {'return': 1, 'error': str(exc)}
        if r.get('return', 0):
            if ctx['control'].get('con'):
                print('cMeta warning: the folders this run left behind were not looked at: ' + str(r.get('error')), flush=True)
            return []
        remote = next((str(n) for n, s in enumerate((plan['source'], plan['destination']), 1) if s['remote']), None)
        if remote and (r.get('moved') or {}).get(remote) and moved.get('remote_art'):
            self.mark_backup(ctx, moved['rclone'], moved['env'], moved['local_art'], moved['remote_art'], run_id)
        return list(r.get('notes') or [])

    def mark_backup(self, ctx, rclone, env, local_art, remote_art, run_id):
        """The remote copy of the backup artifact gets the local one's _cmeta once its folder exists there (a run
        put files in it) and has none, so the host's index can know it after its next reindex; nothing otherwise. A
        courtesy after a transfer that succeeded: a failure is a warning, never an error of the sync."""
        def rc(argv):
            # the hash check of rclone's sftp backend runs a command through the external ssh and never returns (an
            # lsf hung a finished sync for ever, 2026-10-25): off, as in the transfer; and a limit, whatever happens
            r = self.task(ctx, 'cmd,c9ba0a88df394d7f', cmd=' '.join(quote(x) for x in argv + ['--sftp-disable-hashcheck']),
                          env=env, capture_output=True, fail_if_nonzero_return_code=False, print_extra_line=False,
                          timeout=120)
            return r.get('returncode', 1) or (1 if r.get('timed_out') else 0)
        try:
            if rc([rclone, 'lsd', ':sftp:' + remote_art]):
                return
            name = next((n for n in ('_cmeta.yaml', '_cmeta.json') if (Path(local_art['path']) / n).exists()), None)
            if not name or not rc([rclone, 'lsf', ':sftp:' + posixpath.join(remote_art, name)]):
                return
            if rc([rclone, 'copyto', str(Path(local_art['path']) / name), ':sftp:' + posixpath.join(remote_art, name)]):
                raise ValueError('rclone copyto failed')
        except Exception as exc:
            print('cMeta warning: the backup artifact on the host is not marked (' + str(exc) +
                  '); its files are there, the next run that adds to it marks it', flush=True)

    def find_state(self, category, uid):
        found = self.cm.access(dict(category=self.cmeta['uses_categories'][category],
                                    command='find', arg1='local:*',
                                    match={'sync_uid': uid}, con=False))
        if found['return'] not in (0, 16):
            raise ValueError(found.get('error', 'cannot find sync state'))
        artifacts = found.get('artifacts', [])
        if len(artifacts) > 1:
            raise ValueError('multiple ' + category + ' entries claim this sync UID; resolve duplicate state first')
        return artifacts[0] if artifacts else None

    def state_artifact(self, plan):
        # The UID owns the state. Renaming a definition must not look like a
        # brand new pair just because its friendly result alias changed.
        artifact = self.find_state('result', plan['uid'])
        legacy = None if artifact else self.find_state('cache', plan['uid'])
        oldroot = Path(legacy['path']) if legacy else None
        if oldroot and (oldroot / 'migrated-to-result.json').exists():
            raise ValueError('migrated result state is missing; restore it, do not reuse the stale cache archive')
        oldlock = str(oldroot.parent / '.cmeta-sync') if oldroot else None
        locked = self.cm.utils.files.lock_path(oldlock, timeout=1) if oldlock else None
        if locked and locked['return']:
            raise ValueError('legacy cache sync is running; migration must wait')
        try:
            if oldroot and list((oldroot / 'bisync').glob('*.lck')):
                raise ValueError('legacy bisync lock exists; inspect it before migrating state')
            artifact = artifact or self.access(
                'result', 'get', arg1=plan['state_ref'],
                meta={'permanent': True, 'tags': ['sync-state'], 'sync_uid': plan['uid']})['artifact']
            root = Path(artifact['path'])
            if artifact['cmeta'].get('sync_uid') != plan['uid']:
                raise ValueError('sync result belongs to another artifact')
            pending = root / 'migration-pending.json'
            if pending.exists():
                raise ValueError('state migration was interrupted; inspect the result and retained cache archive')
            if oldroot:
                self.write(pending, dict(source=str(oldroot)))
                for name in ('state.json', 'bisync', 'runs', 'last-result.json'):
                    source = oldroot / name
                    if source.is_dir():
                        shutil.copytree(source, root / name)
                    elif source.exists():
                        shutil.copy2(source, root / name)
                self.write(oldroot / 'migrated-to-result.json', dict(result=str(root), sync_uid=plan['uid']))
                pending.unlink()
            return artifact
        finally:
            if oldlock:
                self.cm.utils.files.unlock_path(oldlock, locked['file_lock'])

    def execute(self, ctx, plan, dry_run, resync, initialize=False, require_initialized=False,
                migrate_state=False, live=False):
        artifact = self.state_artifact(plan)
        root = Path(artifact['path'])
        if migrate_state:
            return dict(status='state-ready', state=str(root))
        # Serialize sync tasks in this orchestrator, including overlapping chains.
        # Rclone also locks each baseline. Other orchestrators must not own this pair.
        lockpath = str(root.parent / '.cmeta-sync')
        locked = self.cm.utils.files.lock_path(lockpath, timeout=1)
        if locked['return']:
            raise ValueError('another sync is running in this cMeta home')
        try:
            statefile = root / 'state.json'
            identity, digest, legacy_digest = identity_digests(plan)
            state = self.read(statefile) if statefile.exists() else {}
            if initialize and state.get('last_success'):
                raise ValueError('already initialized; use the regular bisync command instead of --initialize')
            if require_initialized and not state.get('last_success'):
                raise ValueError('successful bisync state is missing; restore it or explicitly initialize a new pair')
            if plan['mode'] == 'bisync' and plan['initial_mode'] == 'mirror' and not state.get('last_success'):
                if not initialize and (state or not resync):
                    raise ValueError('first source mirror requires --initialize; after lost state use reviewed merge recovery')
            if state and state.get('identity') not in (digest, legacy_digest) and not resync:
                raise ValueError('endpoints/filters changed; review --plan, then explicitly use --resync')
            if plan['mode'] == 'bisync' and state and state.get('status') == 'initializing' and not resync:
                raise ValueError('initialization was interrupted; inspect logs, then use --resync explicitly')
            workdir = root / 'bisync'
            if not state and workdir.exists() and any(workdir.iterdir()) and not resync:
                raise ValueError('state.json is missing but listings exist; inspect before explicit --resync')
            initial = not state or resync
            # A source-authoritative bootstrap happens only before the first
            # successful baseline. Explicit recovery later must never repeat it.
            bootstrap = (initial and plan['mode'] == 'bisync' and
                         plan['initial_mode'] == 'mirror' and initialize and not state.get('last_success'))
            preview_plan = dict(plan, mode='mirror', max_delete=plan['initial_max_delete']) if bootstrap else plan
            if not initial and plan['mode'] == 'bisync' and not workdir.exists():
                raise ValueError('bisync baseline missing; restore it or explicitly review --resync')
            root.joinpath('runs').mkdir(exist_ok=True)
            run_id = time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8]
            log = root / 'runs' / (run_id + '.log')
            print(plan['alias'] + ': ' + ('initialize' if initial else plan['mode']) +
                  '; state: ' + str(root)) if ctx['control'].get('con') else None
            # Only the initial real run creates a destination. Missing established
            # roots must fail, rather than look like an intentional mass deletion.
            if initial and not dry_run:
                source, dest = plan['source'], plan['destination']
                if not source['remote'] and not Path(source['path']).is_dir():
                    raise ValueError('source directory does not exist: ' + source['path'])
                if not dest['remote']:
                    Path(dest['path']).mkdir(parents=True, exist_ok=True)
                else:
                    setup = self.task(ctx, 'setup,a2f9b61079ce4333', name='rclone,e8cb2f6227de4121')
                    r = self.command(ctx, [setup['path'], 'mkdir', dest['path'], '--sftp-disable-hashcheck'],
                                     {'RCLONE_SFTP_SSH': dest['ssh']})
                    if r.get('returncode', 0):
                        raise ValueError('cannot prepare remote destination')
            if dry_run or not ctx['control'].get('quiet', False):
                # --dry-run writes scratch listings. Never let these overwrite
                # the only baseline of an established pair.
                with tempfile.TemporaryDirectory(prefix='preview-', dir=root) as temp:
                    preview = Path(temp) / 'bisync'
                    if workdir.exists():
                        shutil.copytree(workdir, preview)
                    self.transfer(ctx, preview_plan, preview, log, initial, True, run_id,
                                  overwrite_all=bootstrap, live=live)
                if dry_run:
                    # what the run would do, from the preview's log; a conflict is said now, before any real run
                    summary = run_summary(log.read_text(encoding='utf-8', errors='replace') if log.exists() else '',
                                          (plan['source']['path'], plan['destination']['path']))
                    if ctx['control'].get('con'):
                        print(f'DRY RUN {plan["alias"]}: {summary["files"]} files would move'
                              + (f' ({summary["bytes"]})' if summary['bytes'] else '')
                              + f', {summary["deleted"]} deleted (put aside in the sync backups)')
                        if summary['conflicts']:
                            print('WOULD ' + conflicts_text(summary, self._sides(plan)).replace(' | ', '\n'))
                    return dict(return_code=0, preview=True, state=str(root), log=str(log), summary=summary)
                try:
                    answer = input('Proceed with these copies/deletions (Y/n)? ').strip().lower()
                except EOFError:
                    raise ValueError('no interactive input; use -q to accept the displayed definition')
                if answer not in ('', 'y', 'yes'):
                    return dict(cancelled=True, state=str(root), log=str(log))
            self.write(statefile, dict(identity=digest, definition=identity,
                                       status='initializing' if initial else 'running',
                                       last_success=state.get('last_success')))
            started = time.monotonic()
            try:
                if bootstrap:
                    self.transfer(ctx, preview_plan, workdir, log, True, False, run_id,
                                  overwrite_all=True, live=live)
                baseline_plan = dict(plan, resync_mode='path1') if bootstrap else plan
                moved = self.transfer(ctx, baseline_plan, workdir, log, initial, False, run_id, live=live)
            except Exception as exc:
                self.write(root / 'last-result.json', dict(status='failed', error=str(exc), log=str(log)))
                raise
            self.write(statefile, dict(identity=digest, definition=identity, status='ok', last_success=run_id))
            # the verdict (2026-11-11): what moved, and the files both sides changed - a run with conflicts is no
            # success, however well rclone did: the names are gone on both sides until someone puts one back
            text = log.read_text(encoding='utf-8', errors='replace') if log.exists() else ''
            summary = run_summary(text, (plan['source']['path'], plan['destination']['path']))
            # the folders the run left behind on a side, held there by files the filters leave out: moved aside
            left = (self.leftovers(ctx, plan, workdir, run_id, moved, text)
                    if plan['mode'] == 'bisync' and not initial and moved else [])
            elapsed = round(time.monotonic() - started, 3)
            result = dict(status='conflicts' if summary['conflicts'] else 'ok', state=str(root), log=str(log),
                          initial=initial, elapsed=elapsed, summary=summary)
            if left:
                result['leftovers'] = left
            # the homes learn what came: the changed repositories reindexed on each side (a failure is a warning)
            targets = reindex_targets(plan, changed_tops(text))
            if targets:
                result['reindexed'] = self.reindex(ctx, targets)
            text = (f'{plan["alias"]}: {summary["files"]} files moved' + (f' ({summary["bytes"]})' if summary['bytes'] else '')
                    + f', {summary["deleted"]} deleted (put aside in the sync backups), {duration_text(elapsed)}')
            if summary['errors']:
                text += f' | errors: {summary["errors"]} - see the run log {log}'
            if left:
                text += ' | ' + '; '.join(left)
            if summary['conflicts']:
                result['error'] = conflicts_text(summary, self._sides(plan))
                text += ' | ' + result['error']
            result['verdict'] = {'word': 'CONFLICTS' if summary['conflicts'] else 'SUCCESS', 'text': text}
            self.write(root / 'last-result.json', result)
            if ctx['control'].get('con'):
                print(banner(result['verdict']['word'] + '!', 'STATUS: ' + result['verdict']['word'] + ' - ' + text), flush=True)
            return result
        finally:
            self.cm.utils.files.unlock_path(lockpath, locked['file_lock'])

    def reindex(self, ctx, targets):
        """The repositories of each target reindexed where they live: this home in this process, another home on this
        machine by the same engine (python -m cmeta with its CMETA_HOME), a home on a host through cx host run (the
        home's own .venv cx, else cx). A reindex is incremental - a second or two when little changed. A failure is a
        warning, never the sync's: the files are there, a later reindex finds them. -> [{side, home, host, ok, failed}]"""
        con = ctx['control'].get('con')
        here = os.path.normcase(os.path.realpath(str(self.cm.home_path)))
        done = []
        for t in targets:
            began = time.monotonic()
            ok, error, duplicates = [], '', []
            if t['remote']:
                home = t['home'] if t['home'].startswith('/') else '$HOME/' + shlex.quote(t['home'])
                if t.get('cx'):
                    # the cx the endpoint names (2026-12-11): that one, or nothing - never another engine for this home
                    named = t['cx'] if t['cx'].startswith('/') else '$HOME/' + shlex.quote(t['cx'][2:])
                    pick = 'CX=' + named + '; test -x $CX || { echo NOCX; exit 0; }; '
                else:
                    pick = 'CX=$H/.venv/bin/cx; test -x $CX || CX=cx; '
                script = ('H=' + home + '; test -f $H/repos.json || { echo NOHOME; exit 0; }; ' + pick +
                          'for r in ' + ' '.join(shlex.quote(r) for r in t['repos']) +
                          '; do if CMETA_HOME=$H $CX repo reindex $r -q </dev/null >/dev/null 2>&1; '
                          'then echo REINDEXED $r; else echo FAILED $r; fi; done')
                r = self.cm.access({'category': self.cmeta['uses_categories']['host'], 'command': 'run',
                                    'arg1': str(t['host']).split('::')[-1], 'arg2': script, 'capture': True,
                                    'timeout': 900, 'con': False, 'quiet': True})
                out = '' if r.get('return') else ''.join(str(o.get('stdout', '')) for o in (r.get('outputs') or {}).values())
                ok = [x.split(' ', 1)[1].strip() for x in out.splitlines() if x.startswith('REINDEXED ')]
                error = r.get('error', '') if r.get('return') else ('no cMeta home there' if 'NOHOME' in out else
                                                                    ('the cx this endpoint names is not there: %s' % t.get('cx')
                                                                     if 'NOCX' in out else ''))
            elif os.path.normcase(os.path.realpath(t['home'])) == here:
                for repo in t['repos']:
                    r = self.cm.access({'category': 'repo', 'command': 'reindex', 'arg1': repo, 'con': False, 'quiet': True})
                    if r.get('return'):
                        error = r.get('error', '')
                    else:
                        ok.append(repo)

                        # one UID in two folders, as an engine after 0.45.6 lists it
                        duplicates += r.get('duplicates') or []
            else:
                env = dict(os.environ, CMETA_HOME=t['home'])
                for k in ('CMETA_HOME2', 'CMETA_INTERNAL_REPO_PATH', 'CMETA_TOOL_EXTRA_PATHS'):
                    env.pop(k, None)
                for repo in t['repos']:
                    try:
                        p = subprocess.run([sys.executable, '-m', 'cmeta', 'repo', 'reindex', repo, '-q'], env=env,
                                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                           timeout=900)
                        if p.returncode == 0:
                            ok.append(repo)
                        else:
                            error = p.stderr.decode('utf-8', 'replace').strip()[-300:] or 'exit %d' % p.returncode
                    except (OSError, subprocess.TimeoutExpired) as exc:
                        error = str(exc)
            failed = [r for r in t['repos'] if r not in ok]
            where = (host_label(t['host']) + ':' if t['remote'] else '') + t['home']
            done.append({'side': t['side'], 'home': t['home'], 'host': t['host'], 'ok': ok, 'failed': failed,
                         'error': error, 'duplicates': duplicates, 'elapsed': round(time.monotonic() - began, 1)})
            if con:
                if ok:
                    print('reindexed ' + ', '.join(ok) + ' in ' + where + ' (%.1f s)' % (time.monotonic() - began), flush=True)
                for d in duplicates:
                    print('cMeta warning: after this sync the %s artifact %s is in two folders: "%s" is in the index, "%s" '
                          'is left out of it - remove one of the two (or give one a UID of its own), then reindex its '
                          'repository' % (d.get('category'), d.get('uid'), d.get('kept'), d.get('left_out')), flush=True)
                if failed or error:
                    print('cMeta warning: could not reindex ' + (', '.join(failed) or 'there') + ' in ' + where +
                          (' - ' + error if error else '') + ' - the files are there; reindex that home by hand', flush=True)
        return done

    # -----------------------------------------------------------------------------------------------------------------
    # mode git

    def git_source(self, plan):
        """The source clone as a run reads it: {path, branch, named, head, subject, dirty, roots, tags, tags_skipped} -
        a ValueError that says what to do when it is no clone, has no such branch or a detached HEAD. tags: the tags
        that point into the branch's history (git_tags), None for a pair that carries none (tags: no); tags_skipped:
        the ones whose name this sync does not carry."""
        path = plan['source']['path']
        if not Path(path).is_dir():
            raise ValueError('the source of a pair of mode git is a git clone here: no folder ' + path)
        top = git_here(['rev-parse', '--show-toplevel'], path, check=False).strip()
        if not top:
            raise ValueError('the source %s is not a git clone (git rev-parse finds none)' % path)
        if os.path.normcase(os.path.realpath(top)) != os.path.normcase(os.path.realpath(path)):
            raise ValueError('the source %s is a folder inside the git clone %s: name the clone itself' % (path, top))
        branch = plan.get('branch') or git_here(['symbolic-ref', '-q', '--short', 'HEAD'], path, check=False).strip()
        if not branch:
            raise ValueError('the source %s has no branch checked out (a detached HEAD): check one out, or name it in '
                             'the pair (branch: main)' % path)
        head = git_here(['rev-parse', '-q', '--verify', 'refs/heads/%s^{commit}' % branch], path, check=False).strip()
        if not head:
            raise ValueError('the source %s has no branch %s with a commit' % (path, branch))
        tags = git_tags(path, head) if plan.get('tags', True) else None
        return {'path': path, 'branch': branch, 'named': bool(plan.get('branch')), 'head': head,
                'subject': git_here(['log', '-1', '--format=%s', head], path).strip(),
                'dirty': len(git_lines(git_here(['status', '--porcelain', '--untracked-files=no'], path))),
                'roots': git_here(['rev-list', '--max-parents=0', head], path).split(),
                'tags': None if tags is None else {n: t for n, t in tags.items() if git_tag_ok(n)},
                'tags_skipped': [n for n in tags or {} if not git_tag_ok(n)]}

    def git_preview(self, plan):
        """What --plan says of a pair of mode git, without connecting: the source's branch and head, its uncommitted
        changes (not carried), and the range since the last run's far head (the far side itself is read by --dry-run);
        tags: the names of the tags in the branch's history (None: the pair carries none), tags_new: the ones the last
        run did not leave there as they are now.
        -> {branch, head, subject, dirty, last_far_head, commits, files, tags, tags_new, tags_skipped} or {error}."""
        try:
            src = self.git_source(plan)
        except ValueError as exc:
            return {'error': str(exc)}
        out = {k: src[k] for k in ('branch', 'named', 'head', 'subject', 'dirty')}
        try:
            found = self.find_state('result', plan['uid'])
            statefile = Path(found['path']) / 'state.json' if found else None
            state = self.read(statefile) if statefile and statefile.exists() else {}
        except ValueError:
            state = {}
        last = state.get('far_head') if state.get('branch') in (None, src['branch']) else ''
        out['last_far_head'] = last or ''
        there = (state.get('tags') or {}) if last else {}
        out['tags'] = None if src['tags'] is None else sorted(src['tags'], key=by_version)
        out['tags_new'] = [n for n in out['tags'] or [] if there.get(n) != src['tags'][n]['object']]
        out['tags_skipped'] = sorted(src['tags_skipped'], key=by_version)
        if last:
            known = git_here(['cat-file', '-t', last], src['path'], check=False).strip() == 'commit'
            move = {'action': 'same' if last == src['head'] else 'ff', 'old': last, 'known': known}
        else:
            move = {'action': 'create', 'old': '', 'known': False}
        try:
            out['commits'], names = git_counts(src, move)
            out['files'] = len(names)
        except ValueError as exc:
            out['error'] = str(exc)
        return out

    def git_plan_lines(self, p):
        """The lines --plan (and every run) prints of a pair of mode git."""
        g = p['git'] = p.get('git') or self.git_preview(p)
        lines = ['branch: ' + (p['branch'] or (g.get('branch', '?') + " (the source's current branch)")),
                 "carries the branch's commits with their history (a git bundle, fetched and fast-forwarded there); "
                 'uncommitted changes of the source are NOT carried']
        if g.get('head'):
            lines.append('the source is at %s %s' % (short(g['head']), g.get('subject', '')) +
                         ('; %s here: not carried' % counted(g['dirty'], 'uncommitted change') if g.get('dirty') else ''))
        new_tags = g.get('tags_new') or []
        tags = ', %s (%s)' % (counted(len(new_tags), 'tag'), named(new_tags)) if new_tags else ''
        if g.get('error'):
            lines.append('the source: ' + g['error'])
        elif g.get('last_far_head'):
            lines.append('since the last run: %s..%s: %s, %s%s (--dry-run reads the far side)'
                         % (short(g['last_far_head']), short(g['head']), counted(g.get('commits', 0), 'commit'),
                            counted(g.get('files', 0), 'file'), tags))
        else:
            lines.append('no run yet: the whole history, %s, %s%s (--dry-run reads the far side)'
                         % (counted(g.get('commits', 0), 'commit'), counted(g.get('files', 0), 'file'), tags))
        if p.get('tags', True) is False:
            lines.append('tags: NOT carried (tags: no in the pair)')
        elif not g.get('error'):
            lines.append("tags: the ones that point into the branch's history travel too (%s) - a new one is made there; "
                         'one that is there at another commit is refused, never moved (--force moves it and keeps the '
                         'old one there); a tag deleted here is NOT deleted there'
                         % ('%d here' % len(g.get('tags') or []) if g.get('tags') else 'none here yet'))
            if g.get('tags_skipped'):
                lines.append('%s NOT carried (a name with other characters than letters, digits and . _ / + @ -): %s'
                             % (counted(len(g['tags_skipped']), 'tag'), named(g['tags_skipped'])))
        lines.append('the far clone is made when missing; uncommitted changes, other commits or another history there '
                     'are refused (--force keeps them there and sets the branch, but another history stays refused)')
        return lines

    @staticmethod
    def git_log(log, *texts):
        """A run's record in its log (runs/<run id>.log): what was asked and answered, line by line."""
        with Path(log).open('a', encoding='utf-8') as f:
            for t in texts:
                if t:
                    f.write(time.strftime('%Y/%m/%d %H:%M:%S ') + str(t).rstrip() + '\n')

    def far_script(self, ctx, plan, script, log):
        """A script of the far side run there through the host category (cx host run --script: its login shell, the
        host's ssh) -> the fields it answered (parse_far) with its exit code."""
        host = str(plan['destination']['host']).split('::')[-1]
        fd, name = tempfile.mkstemp(prefix='cmeta-sync-git-', suffix='.sh')
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            f.write(script)
        try:
            r = self.cm.access({'category': self.cmeta['uses_categories']['host'], 'command': 'run', 'arg1': host,
                                'script': name, 'capture': True, 'timeout': 3600, 'con': False, 'quiet': True})
        finally:
            os.unlink(name)
        outs = list((r.get('outputs') or {}).values())
        if not outs:
            raise ValueError('the host %s was not reached: %s' % (host_label(host), r.get('error', '')))
        o = outs[0]
        self.git_log(log, 'on %s (exit %s):' % (host_label(host), o.get('returncode')), o.get('stdout'), o.get('stderr'))
        fields = parse_far(o.get('stdout'))
        if fields is None:
            raise ValueError('the host %s gave no answer (exit %s): %s' % (host_label(host), o.get('returncode'),
                                                                           (o.get('stderr') or '').strip()[-300:]))
        fields['returncode'] = o.get('returncode')
        return fields

    def send_bundle(self, ctx, plan, bundle, log):
        """The bundle into the far clone's .git, by rclone over the host's ssh - as the file modes copy."""
        dest = plan['destination']
        setup = self.task(ctx, 'setup,a2f9b61079ce4333', name='rclone,e8cb2f6227de4121')
        target = ':sftp:' + posixpath.join(dest['path'][len(':sftp:'):], '.git', Path(bundle).name)
        r = self.command(ctx, [setup['path'], 'copyto', str(bundle), target, '--sftp-disable-hashcheck', '--retries', '1',
                               '--log-level', 'INFO', '--log-file', str(log)], {'RCLONE_SFTP_SSH': dest['ssh']})
        if r.get('returncode', 0):
            raise ValueError('rclone could not copy the bundle to %s (exit %s): see %s' % (host_label(dest['host']),
                                                                                    r['returncode'], log))

    def git_carry(self, ctx, plan, src, move, root, run_id, log):
        """The bundle made, carried and applied there -> the far side's answer {head, dirty, stashed, kept}."""
        dest, branch = plan['destination'], src['branch']
        message = 'cmeta sync %s %s: the far side\'s own changes before the run' % (plan['alias'], run_id)
        tags = move.get('tags') or []
        with tempfile.TemporaryDirectory(prefix='git-', dir=str(root)) as temp:
            bundle = Path(temp) / ('cmeta-sync-' + run_id + '.bundle')
            made = git_bundle(src, move, bundle)
            self.git_log(log, 'bundle: %s (%s)' % (bundle.name, size_text(bundle.stat().st_size)) if made else
                         'no bundle: the far side has every object of the run (tags that only name its commits)')
            if not dest['remote']:
                out = far_apply_here(dest['path'], branch, move['action'], move['old'], src['head'],
                                     bundle if made else None, run_id, message, tags)
                self.git_log(log, 'here: ' + json.dumps(out))
                return out
            if move['action'] in ('create', 'adopt'):
                out = self.far_script(ctx, plan, far_prepare_script(dest['path'], branch), log)
                if not out.get('ready'):
                    raise ValueError('the far clone was not made: ' + (out.get('error') or 'exit %s' % out.get('returncode')))
            if made:
                self.send_bundle(ctx, plan, bundle, log)
            out = self.far_script(ctx, plan, far_apply_script(dest['path'], branch, move['action'], move['old'],
                                                              src['head'], bundle.name if made else '', run_id,
                                                              message, tags), log)
            if out.get('error') or out.get('returncode'):
                raise ValueError('on the far side: ' + (out.get('error') or 'exit %s' % out.get('returncode')))
            return out

    def git_failed(self, ctx, plan, root, log, error, dry_run, started):
        """A run of mode git that stops: FAILED in large letters with what to do (a dry run: WOULD FAIL), in the log
        and last-result.json -> the result (status failed)."""
        text = plan['alias'] + ': ' + error
        self.git_log(log, 'FAILED: ' + error)
        if dry_run:
            if ctx['control'].get('con'):
                print('DRY RUN %s: WOULD FAIL - %s' % (plan['alias'], error.replace(' | ', '\n  ')), flush=True)
            return dict(status='failed', preview=True, error=text, state=str(root), log=str(log))
        result = dict(status='failed', error=text, state=str(root), log=str(log),
                      elapsed=round(time.monotonic() - started, 3), verdict={'word': 'FAILED', 'text': text})
        self.write(root / 'last-result.json', result)
        if ctx['control'].get('con'):
            print(banner('FAILED!', 'STATUS: FAILED - ' + text), flush=True)
        return result

    def execute_git(self, ctx, plan, dry_run, force=False, initialize=False, require_initialized=False,
                    migrate_state=False):
        """A run of a pair of mode git: the source's branch read here, the far side read there, what would travel said
        (old far head..new head, commits, files and tags), refused with what to do when the far side is not a clone of
        this history at an older commit of the branch with nothing uncommitted, or has one of the tags at another
        commit (--force: see git_move), else the bundle made, carried, fetched and applied there; the changed
        repository reindexed there; SUCCESS or FAILED, kept in the pair's result (state.json with the far head and the
        tags it has of the source's, last-result.json, runs/<run id>.log)."""
        con = ctx['control'].get('con')
        artifact = self.state_artifact(plan)
        root = Path(artifact['path'])
        if migrate_state:
            return dict(status='state-ready', state=str(root))
        lockpath = str(root.parent / '.cmeta-sync')
        locked = self.cm.utils.files.lock_path(lockpath, timeout=1)
        if locked['return']:
            raise ValueError('another sync is running in this cMeta home')
        try:
            statefile = root / 'state.json'
            identity, digest, _ = identity_digests(plan)
            state = self.read(statefile) if statefile.exists() else {}
            if initialize and state.get('last_success'):
                raise ValueError('already initialized; run it without --initialize')
            if require_initialized and not state.get('last_success'):
                raise ValueError('no successful run of this pair is recorded; run it once without --require-initialized')
            root.joinpath('runs').mkdir(exist_ok=True)
            run_id = time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8]
            log = root / 'runs' / (run_id + '.log')
            started = time.monotonic()
            if con:
                print(plan['alias'] + ': git; state: ' + str(root), flush=True)
            try:
                src = self.git_source(plan)
                self.git_log(log, 'source %s: %s at %s (%s uncommitted, not carried); tags in its history: %s'
                             % (src['path'], src['branch'], src['head'], src['dirty'],
                                'not carried (tags: no)' if src['tags'] is None else len(src['tags'])))
                dest = plan['destination']
                with_tags = src['tags'] is not None
                far = (self.far_script(ctx, plan, far_probe_script(dest['path'], src['branch'], src['head'], with_tags),
                                       log)
                       if dest['remote'] else far_probe_here(dest['path'], src['branch'], src['head'], with_tags))
                self.git_log(log, 'far side %s: %s' % (dest['path'], json.dumps(dict(far, tags=len(far.get('tags') or {})),
                                                                            sort_keys=True)))
                move = git_move(src, far, git_relation(src, far), force)
                if not move['refused']:
                    move['commits'], move['names'] = git_counts(src, move)
                    back = git_set_back(src, move, state.get('far_head') if state.get('branch') == src['branch'] else '')
                    if back:
                        move['notes'].append(back)
            except ValueError as exc:
                return self.git_failed(ctx, plan, root, log, str(exc), dry_run, started)
            if move['refused']:
                return self.git_failed(ctx, plan, root, log, ' | '.join(move['refused'] + move['notes']), dry_run,
                                       started)
            what = git_range_text(src, move)
            # nothing to do: the branch is the same there and no tag is new (a new tag alone is a run)
            nothing = move['action'] == 'same' and not move['tags']
            self.git_log(log, ('would carry: ' if dry_run else 'carries: ') + what, *move['notes'])
            summary = {'branch': src['branch'], 'action': move['action'], 'old': move['old'], 'new': src['head'],
                       'commits': move['commits'], 'files': len(move['names']), 'source_uncommitted': src['dirty'],
                       'tags': [t['name'] for t in move['tags']],
                       'tags_moved': [t['name'] for t in move['tags'] if t['old']], 'tags_later': move['tags_later']}
            if dry_run:
                if con:
                    print('DRY RUN %s: %s%s' % (plan['alias'], what, '' if nothing else ' would travel'), flush=True)
                    for n in move['notes']:
                        print('  ' + n, flush=True)
                return dict(return_code=0, preview=True, state=str(root), log=str(log), summary=summary)
            if not ctx['control'].get('quiet', False) and not nothing:
                if con:
                    print('%s: %s' % (plan['alias'], what) + ''.join('\n  ' + n for n in move['notes']), flush=True)
                try:
                    answer = input('Proceed with this transfer of %s (Y/n)? '
                                   % ('tags' if move['action'] == 'same' else 'commits')).strip().lower()
                except EOFError:
                    raise ValueError('no interactive input; use -q to accept the displayed definition')
                if answer not in ('', 'y', 'yes'):
                    return dict(cancelled=True, state=str(root), log=str(log))
            self.write(statefile, dict(identity=digest, definition=identity, status='running',
                                       last_success=state.get('last_success'), far_head=state.get('far_head'),
                                       branch=state.get('branch'), tags=state.get('tags')))
            try:
                done = (self.git_carry(ctx, plan, src, move, root, run_id, log) if not nothing
                        else {'head': src['head'], 'dirty': 0})
                if done.get('head') != src['head']:
                    raise ValueError('the far clone ended at %s, not at %s' % (short(done.get('head')), short(src['head'])))
                if (done.get('tags_set') or 0) != len(move['tags']):
                    raise ValueError('the far side set %s, not %s' % (counted(done.get('tags_set') or 0, 'tag'),
                                                                     len(move['tags'])))
            except ValueError as exc:
                self.write(statefile, dict(identity=digest, definition=identity, status='failed',
                                           last_success=state.get('last_success'), far_head=state.get('far_head'),
                                           branch=state.get('branch'), tags=state.get('tags')))
                return self.git_failed(ctx, plan, root, log, str(exc), False, started)
            # the tags of the source that the far side has as they are here: the ones it had, and the ones of this run
            set_now = {t['name'] for t in move['tags']}
            far_tags = far.get('tags') or {}
            there = None if src['tags'] is None else {
                n: t['object'] for n, t in src['tags'].items()
                if n in set_now or (far_tags.get(n) or {}).get('object') == t['object']}
            self.write(statefile, dict(identity=digest, definition=identity, status='ok', last_success=run_id,
                                       far_head=src['head'], branch=src['branch'], tags=there))
            # what the far side kept of its own, as it says it (in place of what --force said it would do)
            notes = [n for n in move['notes'] if not n.startswith('forced:')]
            if done.get('stashed'):
                notes.append('forced: the far side\'s own changes are in a stash there (git stash list)')
            if done.get('kept'):
                notes.append('forced: the far head before the run is kept there as ' + done['kept'])
            kept_tags = [GIT_TAGS_KEPT % (run_id, t['name']) for t in move['tags'] if t['old']]
            if kept_tags:
                notes.append('forced: %s moved there; %s kept there as %s'
                             % (counted(len(kept_tags), 'tag'), 'its old one is' if len(kept_tags) == 1 else
                                'the old ones are', named(kept_tags, 3)))
            summary.update(stashed=bool(done.get('stashed')), kept=done.get('kept', ''), kept_tags=kept_tags)
            elapsed = round(time.monotonic() - started, 3)
            result = dict(status='ok', state=str(root), log=str(log), elapsed=elapsed, summary=summary)
            # the home there learns what came: the repository reindexed when the clone is one (a failure is a warning)
            targets = reindex_targets(plan, {n.split('/', 1)[0] for n in move['names']})
            if targets:
                result['reindexed'] = self.reindex(ctx, targets)
            text = '%s: %s%s, %s' % (plan['alias'], what, '' if nothing else ' carried', duration_text(elapsed))
            if notes:
                text += ' | ' + ' | '.join(notes)
            result['verdict'] = {'word': 'SUCCESS', 'text': text}
            self.write(root / 'last-result.json', result)
            self.git_log(log, 'SUCCESS: ' + text)
            if con:
                print(banner('SUCCESS!', 'STATUS: SUCCESS - ' + text), flush=True)
            return result
        finally:
            self.cm.utils.files.unlock_path(lockpath, locked['file_lock'])

    @staticmethod
    def _sides(plan):
        """The two sides of a plan as a person reads them: the source / the destination, and where it is - a remote
        side by its host, a local one by the end of its folder."""
        out = []
        for word, s in (('the source', plan['source']), ('the destination', plan['destination'])):
            if s.get('remote'):
                out.append(f'{word} on {s.get("host") or "the remote side"}')
            else:
                parts = [p for p in re.split(r'[\\/]', str(s.get('path') or '')) if p]
                out.append(f'{word} ...{"/".join(parts[-3:])}' if len(parts) > 3 else f'{word} {s.get("path")}')
        return tuple(out)

    def run(self, ctx: dict, name: str = None, names: list = None,
            plan: bool = False, dry_run: bool = False, resync: bool = False,
            resync_mode: str = None, passes: int = 1, initialize: bool = False,
            require_initialized: bool = False, migrate_state: bool = False, live: bool = False,
            remove_empty_dirs: bool = None, progress: bool = False, transfers: int = None,
            sensitive: bool = False, force: bool = False):
        """Run reusable sync artifacts; omit name to list them.

        cxt sync NAME [--plan | --dry-run] [-q]
        cxt sync --names,=FIRST,SECOND,FIRST [-q]
        Names are an ordered list (duplicates intentional); alias,UID refs work
        with --names as a JSON list. --passes repeats the sequence, default 1.
        A definition's also list runs linked syncs afterwards, each with its own state.
        --plan resolves definitions without connecting or writing sync state.
        --dry-run uses rclone with scratch listings; both bisync roots must exist.
        --initialize explicitly starts a new pair and refuses an existing success.
        --require-initialized refuses missing success state, including after deletion.
        initial_mode: mirror requires --initialize; default merge remains compatible.
        --migrate-state imports legacy cache state into result without transferring data.
        --resync is explicit recovery after reviewing changed filters or lost state.
        --live shows file operations and periodic statistics while rclone runs;
        the complete log is still saved. Works with -q and --dry-run.
        --remove-empty-dirs opts bisync into cleaning included empty directories
        on both sides; excluded directories and the transfer roots are preserved.
        The default remains unchanged unless enabled in a definition or on the CLI.
        --progress shows one line every 10 s while rclone runs (files and bytes
        moved of those to move, %, speed, time left) and the errors; --live wins.
        --transfers=N copies N files at once in this run (each definition's
        "transfers", 4 by default): 8-16 for many small files.
        A pair labelled sensitivity: confidential, highly-confidential or personal
        is said before it runs and asked at the console (No by default); a quiet
        run, or one without a person at the console, goes only with --sensitive.
        A pair of mode git carries a git clone's commits with their history to a
        clone there; --dry-run says the range (old..new, commits, files); --force
        takes over a far side with other commits or uncommitted changes (kept
        there: a ref, a stash). The tags of the branch's history travel too
        (tags: no in the pair: none): a new tag is made there, one that is there
        at another commit is refused (--force moves it, the old one kept there),
        none is deleted there.
        """
        try:
            if initialize and require_initialized:
                raise ValueError('choose --initialize or --require-initialized, not both')
            if migrate_state and (initialize or require_initialized or resync or dry_run):
                raise ValueError('--migrate-state cannot be combined with transfer/recovery options')
            refs = names if names is not None else ([name] if name else [])
            if isinstance(refs, str):
                refs = [refs]
            if not refs:
                r = self.cm.access(dict(category=self.cmeta['uses_categories']['sync'],
                                        command='find', con=False))
                if r['return'] not in (0, 16):
                    return r
                found = [a for a in r.get('artifacts', []) if not self.in_archive_repo(a.get('path'))]
                retired = len(r.get('artifacts', [])) - len(found)
                if ctx['control'].get('con'):
                    print('Available syncs:')
                    for a in found:
                        p = a['cmeta_ref_parts']
                        print('  ' + p['artifact_alias'] + ',' + p['artifact_uid'])
                    if retired:
                        print('(and %d retired in an archive repository - not listed, run by its exact name)' % retired)
                return {'return': 0, 'syncs': found, 'retired': retired}
            if not isinstance(refs, list) or not all(isinstance(n, str) for n in refs):
                raise ValueError('names must be a list of sync artifact references')
            if not 1 <= int(passes) <= 10:
                raise ValueError('passes must be between 1 and 10')
            plans = self.expanded_plans(ctx, refs)
            gits = [p for p in plans if p.get('mode') == 'git']
            if force and not gits:
                raise ValueError('--force is a word of mode git (a pair that carries a git clone\'s commits)')
            if resync and gits:
                raise ValueError('a pair of mode git keeps no baseline to rebuild (its far side is read at every run): '
                                 'run %s without --resync' % gits[0]['alias'])
            if transfers not in (None, '', True):
                try:
                    transfers = int(transfers)
                except (TypeError, ValueError):
                    transfers = 0
                if not 1 <= transfers <= 64:
                    raise ValueError('transfers is how many files are copied at once: 1 to 64 (4 by default; 8-16 for many small files)')
                for p in plans:
                    p['transfers'] = transfers
            if progress and not live:
                live = 'progress'           # the statistics only, one line every 10 s (--live shows every line)
            if remove_empty_dirs is not None:
                for p in plans:
                    p['remove_empty_dirs'] = bool(remove_empty_dirs)
                    if p['remove_empty_dirs'] and p['mode'] != 'bisync':
                        raise ValueError('remove_empty_dirs is supported only for bisync')
            if resync_mode:
                if resync_mode not in ('newer', 'older', 'path1', 'path2', 'larger', 'smaller'):
                    raise ValueError('invalid resync_mode')
                for p in plans:
                    p['resync_mode'] = resync_mode
            if ctx['control'].get('con'):
                for p in plans:
                    print(p['alias'] + ' [' + p['mode'] + ']')
                    for key in ('source', 'destination'):
                        print('  ' + key + ' (' + str(p[key]['host']) + '):')
                        for path in p[key]['selected_paths']:
                            print('    ' + path)
                    if p['mode'] == 'git':
                        for line in self.git_plan_lines(p):
                            print('  ' + line)
                    elif p['mode'] == 'bisync' and p['initial_mode'] == 'mirror':
                        print('  before first success: mirror source to destination, then establish bisync')
                        print('  destination-only/overwritten files backed up; initial delete limit: ' +
                              str(p['initial_max_delete']))
                    else:
                        print('  initial winner: ' + p['resync_mode'] + '; overwritten files backed up')
                    if p['mode'] != 'git':
                        print('  filters: ' + ', '.join(p['filters']))
                    if p.get('remove_empty_dirs'):
                        print('  remove included empty directories on both sides after successful bisync')
                    print('  state: result::' + p['state_ref'])
                    if p.get('sensitivity'):
                        print('  sensitivity: ' + p['sensitivity'] + ('; one way, said and asked before every run, never in '
                                                                    'a chain' if p['sensitive'] else ''))
            if plan:
                for p in gits:
                    p['git'] = p.get('git') or self.git_preview(p)
                return {'return': 0, 'plans': plans}
            for p in plans:
                if p.get('sensitive') and not self.sensitive_agreed(ctx, p, dry_run, sensitive):
                    return {'return': 0, 'cancelled': True, 'results': [], 'refused': p['alias']}
            results = []
            seen = set()
            for _ in range(int(passes)):
                for p in plans:
                    if p.get('mode') == 'git':
                        result = self.execute_git(ctx, p, dry_run, force, initialize and p['uid'] not in seen,
                                                  require_initialized, migrate_state)
                    else:
                        result = self.execute(ctx, p, dry_run, resync and p['uid'] not in seen,
                                              initialize and p['uid'] not in seen, require_initialized, migrate_state,
                                              live=live)
                    seen.add(p['uid'])
                    results.append(dict(name=p['alias'], **result))
                    if result.get('cancelled'):
                        return {'return': 0, 'cancelled': True, 'results': results}
                    # a conflict stops the sequence: the next syncs (a chain's step to a production site) would
                    # carry the renamed copies on and the missing name with them
                    if result.get('status') in ('conflicts', 'failed'):
                        return {'return': 1, 'error': result['error'], 'results': results}
            return {'return': 0, 'results': results}
        except (ValueError, OSError, TypeError, KeyError) as exc:
            return self.cm.error(str(exc))
