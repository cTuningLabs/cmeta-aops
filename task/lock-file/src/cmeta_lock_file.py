"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

cmeta_lock_file - a file or a folder locked for the holders of a key, and unlocked again (the task lock-file).

LOCK needs no passphrase: a key is made for this one file, the content is sealed with it as `cx protection` seals
a file, and that key is itself sealed once for the public half of each person who may open the file - the person
whose key is named, or every holder of the team's key that is named. Whoever copies the locked file reads nothing.

UNLOCK needs one of those persons' own key and its passphrase.

The locked file is ONE file, so that nothing has to travel beside it:

    8 bytes    CMLOCK1 and a line end
    4 bytes    the length of the description that follows (big-endian)
    N bytes    the description, JSON: what is inside, for whom it is locked, the file's key sealed once per holder
    the rest   the content, sealed in the form of cx protection (PF2) with the file's key

Everything of cMeta is asked through the engine object the caller hands over: the keys of the machine
(protection.key status), a person's private half (protection.key open, which asks the passphrase itself), the
sealing code (the category protection). Nothing here keeps a key or a passphrase.
"""

import base64
import datetime
import hashlib
import json
import os
import shutil
import struct
import sys
import tarfile
import threading
import time

KEYS = 'protection.key,26da69567c10456c'
PROTECTION = 'protection,f879b85c86694178'
CATEGORIES = 'category,dd9ea50e7f76467f'

MAGIC = b'CMLOCK1\n'
EXTENSION = '.locked'
LIMIT = 4 * 1000 * 1000                       # the largest description read: a header that asks for more is not ours
PIECE = 4 * 1024 * 1024


class Failed(Exception):
    """What a person can act on: said as it is, nothing was changed unless the text says so."""


############################################################################################################
# plain helpers

def size_text(n):
    """A size for people, 1000-based."""
    n = float(n)
    for unit in ('bytes', 'KB', 'MB', 'GB', 'TB'):
        if n < 1000 or unit == 'TB':
            return ('%d %s' % (n, unit)) if unit == 'bytes' else ('%.1f %s' % (n, unit))
        n /= 1000


def time_text(seconds):
    """An elapsed time as 2h34m20s."""
    s = int(max(0, seconds))
    h, m, s = s // 3600, (s % 3600) // 60, s % 60
    return ('%dh%02dm%02ds' % (h, m, s)) if h else (('%dm%02ds' % (m, s)) if m else '%ds' % s)


class Progress:
    """How far a long step is (2026-12-11, the owner: "if the time > 3 sec, start showing a nice progress bar and
    ETA"). Nothing for its first 3 seconds. Then, at a console (`bar`), one line redrawn in place twice a second: a
    bar, the share, the bytes, the speed and the time left; elsewhere (a log, a pipe, a page) a line by `say` every
    10 seconds. Without a total it says the bytes and the speed.

    One file is one line (2026-12-12, the owner): the label names the file ('unlocking "x.locked"'); phase() moves
    to the next step of the same file on the same line (packing, locking, reading back); end(final) puts the file's
    last word in place of the bar - written even when the steps were too short for a bar. end() without a final
    word closes the line it drew with its last state (a failure)."""

    DELAY, REDRAW, EVERY, WIDTH = 3.0, 0.5, 10.0, 24

    def __init__(self, label, total, say = None, bar = False, now = time.monotonic, out = None):
        self.label, self.total, self.say, self.now = label, int(total or 0), say or (lambda text: None), now
        self.out = out if out is not None else sys.stdout
        self.bar = bool(bar)
        self.first = self.started = self.last = now()
        self.done, self.drawn, self.width, self.closed = 0, False, 0, False

    def phase(self, label, total):
        """The next step of the same file, on the same line: its own share, speed and time left. The 3 seconds of
        silence count from the file's first step."""
        self.label, self.total, self.done = label, int(total or 0), 0
        self.started = self.now()

    def text(self, elapsed, bar = False):
        speed = self.done / max(elapsed, 0.001)
        if self.total:
            share = min(self.done / self.total, 1.0)
            left = (self.total - self.done) / speed if speed > 0 else 0
            shown = ('[%s%s] ' % ('#' * int(share * self.WIDTH), '-' * (self.WIDTH - int(share * self.WIDTH)))) if bar else ''
            return '%s %s%3d%%  %s of %s  %s/s  ETA %s' % (self.label, shown, int(100 * share), size_text(self.done),
                                                       size_text(self.total), size_text(speed), time_text(left))
        return '%s %s  %s/s  %s' % (self.label, size_text(self.done), size_text(speed), time_text(elapsed))

    def add(self, n):
        self.done += n
        t = self.now()
        elapsed = t - self.started
        if t - self.first < self.DELAY or self.closed:
            return
        if self.bar:
            if not self.drawn or t - self.last >= self.REDRAW:
                self.last = t
                self.draw(elapsed)
        elif t - self.last >= self.EVERY:
            self.last = t
            self.say(self.text(elapsed))

    def draw(self, elapsed, line = None):
        # plain, as the other lines of the task (2026-12-12, the owner: "cMeta info:" is not informative and distracts)
        line = self.text(elapsed, bar = True) if line is None else line
        try:
            self.out.write('\r' + line + ' ' * max(0, self.width - len(line)))
            self.out.flush()
        except (OSError, ValueError):
            self.bar = False
            return False
        self.width, self.drawn = len(line), True
        return True

    def end(self, final = None):
        """Closes the file's line, once. With `final`: that word in place of the bar at a console (also when no bar
        was drawn), else a line by `say`. Without: the last state of the bar it drew and a new line; nothing when it
        drew none."""
        if self.closed:
            return
        self.closed = True
        if final is None:
            if not self.drawn:
                return
            shown = self.draw(self.now() - self.started)
        elif self.bar:
            shown = self.draw(0, final)
            if not shown:
                self.say(final)
        else:
            self.say(final)
            return
        if shown:
            try:
                self.out.write('\n')
                self.out.flush()
            except (OSError, ValueError):
                pass
        self.drawn = False


def uid_of(name):
    """The UID of a key named alias,UID (or UID): what a holder is told by."""
    return str(name or '').rsplit(',', 1)[-1].strip().lower()


def keys_named(rows, name, kind = None):
    """The keys of this machine that `name` names: alias,UID, its alias or its UID.

    A key keeps its UID when it gets a new name (cx protection.key rename), and the engine finds it by that UID.
    A name written before the rename - "<alias of before>,<UID>" in a host's `protect:`, a script's --key, the
    --identity of a command, the identity or the key to lock for said by the default config - names the same key,
    found here by the UID it carries (2026-12-13). A name without a UID is never matched that way."""
    name = str(name or '').strip()
    rows = [k for k in rows if kind is None or k.get('kind') == kind]
    hits = [k for k in rows if name in (k['name'], k['name'].rsplit(',', 1)[0], uid_of(k['name']))]
    if not hits and ',' in name:
        uid = uid_of(name)
        if len(uid) == 16 and all(c in '0123456789abcdef' for c in uid):
            hits = [k for k in rows if uid_of(k['name']) == uid]
    return hits


def read_description(f):
    """The description of a locked file open at its start: (dictionary, the position where the content begins).
    Raises Failed when the file is not a locked file."""
    head = f.read(len(MAGIC) + 4)
    if len(head) < len(MAGIC) + 4 or head[:len(MAGIC)] != MAGIC:
        raise Failed('not a locked file (it does not start with CMLOCK1)')
    n = struct.unpack('>I', head[len(MAGIC):])[0]
    if not 2 <= n <= LIMIT:
        raise Failed('not a locked file this code reads (its description would be %d bytes)' % n)
    raw = f.read(n)
    try:
        d = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        d = None
    if len(raw) != n or not isinstance(d, dict) or d.get('format') != 1 or not isinstance(d.get('holders'), list):
        raise Failed('the description of the locked file cannot be read: the file is cut or changed')
    return d, len(MAGIC) + 4 + n


def safe_members(tar, into):
    """The members of a tar that may be written under `into`: plain files and folders with names that stay inside
    it. Anything else (a link, a device, a name that climbs out) stops the unlock: a backup of ours holds none."""
    root = os.path.realpath(into)
    for m in tar:
        target = os.path.realpath(os.path.join(root, m.name))
        if not (target == root or target.startswith(root + os.sep)):
            raise Failed('the folder inside holds a name that leaves it (%s): not unpacked' % m.name)
        if not (m.isfile() or m.isdir()):
            raise Failed('the folder inside holds something that is neither a file nor a folder (%s): not unpacked' % m.name)
        yield m


############################################################################################################
# what cMeta says

class Engine:
    """The questions asked of cMeta, through the engine object of the caller."""

    def __init__(self, cm):
        self.cm = cm
        self._module = None

    def status(self):
        """The answer of `cx protection.key status`: keys, identity (who I am here), identity_from (what says it)."""
        r = self.cm.access({'category': KEYS, 'command': 'status', 'con': False})
        if not isinstance(r, dict) or r.get('return', 1) > 0:
            raise Failed('the keys of this machine cannot be listed (%s): cMeta 0.46 or newer is needed'
                         % ((r or {}).get('error') if isinstance(r, dict) else 'no answer'))
        return r

    def keys(self):
        """(the keys of this machine as `cx protection.key status` lists them, who I am here - under the name the key
        has today when it was renamed since it was said: the engine's identity_now)."""
        r = self.status()
        return list(r.get('keys') or []), str(r.get('identity_now') or r.get('identity') or '')

    @staticmethod
    def lock_for(status):
        """(the default key to lock FOR, what says it) from an answer of status(): protection_lock_for of the default
        config, which `cx protection.key lock_for <key>` writes as alias,UID (2026-12-14) - under the name the
        key has today when it was renamed since (the engine's lock_for_now). ('', '') when none is said, or with an
        engine that does not know it: then a lock with no --key is for who I am, as before."""
        name = str(status.get('lock_for_now') or status.get('lock_for') or '').strip()
        return (name, str(status.get('lock_for_from') or 'the key protection_lock_for of the default config')) if name else ('', '')

    def sealing(self):
        """(the code of the category protection, its libsodium)."""
        if self._module is None:
            r = self.cm.access({'category': CATEGORIES, 'command': 'find', 'arg1': PROTECTION, 'con': False})
            found = (r.get('artifacts') or []) if r.get('return', 1) == 0 else []
            if len(found) != 1:
                raise Failed('the category protection is not in this cMeta (0.46 or newer is needed)')
            r = self.cm.utils.sys.load_module(os.path.join(found[0]['path'], 'api', 'v1.py'), self.cm.module_cache,
                                              init_class = 'Category', cmeta = self.cm, suffix = PROTECTION.split(',')[1],
                                              self_meta = found[0]['cmeta'])
            if r['return'] > 0:
                raise Failed(r.get('error') or 'the category protection cannot be loaded')
            self._module = r['cache']['python_module']
        try:
            return self._module, self._module.provider()
        except Exception as e:
            raise Failed('no libsodium for this Python (%s): cx protection check says what gives one' % e)

    def private_half(self, person, passphrase_file = None, passphrase_env = None, ask = False, repeat = None):
        """The private half of a person's key, opened by the engine (which asks the passphrase when it may; typed at the
        console, again when it does not open: `repeat` times in all, the engine's 3 without it - cMeta 0.48.1+)."""
        got = {}
        p = {'category': KEYS, 'command': 'open', 'arg1': person, 'into': got, 'ask': bool(ask), 'con': False}
        if passphrase_file:
            p['passphrase_file'] = passphrase_file
        if passphrase_env:
            p['passphrase_env'] = passphrase_env
        if repeat not in (None, ''):
            p['repeat'] = repeat                              # only when said: an engine before 0.48.1 has no such word
        # the passphrase asked at the console stands apart: an empty line before and after it (2026-12-12, the owner)
        asking = bool(ask) and not passphrase_file and not passphrase_env
        if asking:
            print('', flush = True)
        try:
            r = self.cm.access(p)
        finally:
            if asking:
                print('', flush = True)
        if not isinstance(r, dict) or r.get('return', 1) > 0 or not got.get('private'):
            raise Failed('the key %s does not open here: %s' % (person, (r or {}).get('error') or 'no private half came back'))
        return got['private']


def team_public_of(row):
    """The public half of a team's key as this machine knows it (32 bytes), or None: a key that is no team's, a team
    made before cMeta 0.48 (no public half yet) or a half that cannot be read. With it a file is sealed for the team
    itself (cx protection.key team <team> --public records it on a machine that holds nothing secret)."""
    if not isinstance(row, dict) or row.get('kind') != 'team' or not row.get('public'):
        return None
    try:
        half = base64.b64decode(str(row['public']).encode('ascii'), validate = True)
    except (ValueError, UnicodeEncodeError):
        return None
    return half if len(half) == 32 else None


def holders_of(rows, name):
    """Whom a file locked for the key `name` is sealed for: (the key's row, [person rows with a public half here],
    [holders whose public half is not on this machine]). Raises Failed for a name that is no key, or several."""
    name = str(name or '').strip()
    if not name:
        raise Failed('for which key? --key=<a person\'s or a team\'s key> (the action "keys" lists them)')
    hits = keys_named(rows, name)
    if not hits:
        raise Failed('no key "%s" on this machine (the action "keys" lists them)' % name)
    if len(hits) > 1:
        raise Failed('"%s" names %d keys here: say which by alias,UID' % (name, len(hits)))
    key = hits[0]
    persons = {uid_of(k['name']): k for k in rows if k.get('kind') == 'person'}
    if key.get('kind') == 'person':
        wanted = [key['name']]
    else:
        wanted = [str(h.get('key') or '') for h in key.get('holders') or []]
    there, missing = [], []
    for w in wanted:
        row = persons.get(uid_of(w))
        if row is not None and row.get('public'):
            there.append(row)
        else:
            missing.append(w)
    return key, there, missing


############################################################################################################
# streams: a thread seals or opens behind a caller that writes or reads

class Pipe:
    """Bytes handed from one thread to another, at most `limit` of them waiting: write() waits while it is full,
    read(n) waits until n bytes came or the writer closed (then what is left, at last nothing). Either side may end
    it with an error, which the other side then gets."""

    def __init__(self, limit = 8 * 1024 * 1024):
        self.limit, self.buffer, self.closed, self.error = limit, bytearray(), False, None
        self.changed = threading.Condition()

    def write(self, data):
        with self.changed:
            while len(self.buffer) >= self.limit and self.error is None and not self.closed:
                self.changed.wait()
            if self.error is not None:
                raise self.error
            if self.closed:
                raise Failed('written after its end')
            self.buffer += data
            self.changed.notify_all()
        return len(data)

    def read(self, n):
        with self.changed:
            while len(self.buffer) < n and self.error is None and not self.closed:
                self.changed.wait()
            if self.error is not None:
                raise self.error
            piece = bytes(self.buffer[:n])
            del self.buffer[:n]
            self.changed.notify_all()
        return piece

    def close(self):
        with self.changed:
            self.closed = True
            self.changed.notify_all()

    def fail(self, error):
        with self.changed:
            if self.error is None:
                self.error = error
            self.changed.notify_all()


def whole(read):
    """read(n) of a pipe may give less than n before its end; the sealing takes whole pieces. The same read, asked
    again until the piece is whole or the end came."""
    def exact(n):
        parts, left = [], n
        while left > 0:
            piece = read(left)
            if not piece:
                break
            parts.append(piece)
            left -= len(piece)
        return b''.join(parts)
    return exact


class _Writer:
    """What is written to it is sealed into `write` by a thread, as it comes. close() waits for the last piece
    and returns the plain bytes; an error of either side is raised on the other."""

    def __init__(self, P, sodium, key, head, write):
        self.pipe, self.error, self.total = Pipe(), None, None
        write(head)

        def work():
            try:
                self.total = P.seal_stream(self.pipe.read, write, key, None, sodium)
            except BaseException as e:                     # the writer's next write() tells it
                self.error = e
                self.pipe.fail(e)

        self.thread = threading.Thread(target = work, daemon = True)
        self.thread.start()

    def write(self, data):
        return self.pipe.write(data)

    def close(self):
        self.pipe.close()
        self.thread.join()
        if self.error is not None:
            raise Failed('not sealed: %s' % self.error)
        return self.total

    def abandon(self):
        """The writer gave up: the thread ends, nothing more is sealed."""
        self.pipe.fail(Failed('the writer gave up'))
        self.thread.join()


class _Reader:
    """A locked content read plain: read(n) gives what a thread opens behind it. Every piece is checked before it
    is handed on; a file that was cut or changed raises where it was."""

    def __init__(self, P, sodium, key, read):
        self.pipe, self.total = Pipe(), None

        def work():
            try:
                self.total = P.open_stream(read, self.pipe.write, key, None, sodium)
                self.pipe.close()
            except BaseException as e:
                self.pipe.fail(e if isinstance(e, Failed) else Failed('the locked content does not open: %s' % e))

        self.thread = threading.Thread(target = work, daemon = True)
        self.thread.start()

    def read(self, n = -1):
        if n is None or n < 0:
            parts = []
            while True:
                piece = self.pipe.read(1024 * 1024)
                if not piece:
                    return b''.join(parts)
                parts.append(piece)
        return self.pipe.read(n)

    def close(self):
        """The reader stops, at the end or before it: the thread ends."""
        self.pipe.fail(Failed('the reader stopped'))
        self.thread.join()


class Locked:
    """Something locked for the holders of a key, and read back while the key of that one file is still in memory.
    Nothing is asked: no passphrase is needed to lock.

        locked = Locked(cm, key)                 # who may open it: refused when nobody could
        locked.begin({'name': ..., 'kind': ...}) # the key of this one file; the bytes the locked file starts with
        locked.seal(read, write)                 # or: w = locked.writer(write); w.write(...); w.close()
        locked.read_back(f, write)               # or: r = locked.reader(f); r.read(n); r.close()
        locked.forget()
    """

    def __init__(self, cm, key):
        engine = Engine(cm)
        rows, _ = engine.keys()
        self.for_key, self.holders, self.missing = holders_of(rows, key)
        self.P, self.sodium = engine.sealing()
        # (2026-12-14) a team whose public half is here: the file is sealed for the team itself too - whoever holds
        # the team's key opens it, a holder given the key later too; an engine before 0.48 has no team's pair
        self.team_public = team_public_of(self.for_key) if hasattr(self.P, 'team_pair') else None
        if not self.holders and self.team_public is None:
            raise Failed('nobody could open it: the public half of %s is not on this machine' % ', '.join(self.missing))
        self._key, self.description, self.head = None, None, b''

    def begin(self, content):
        """The key of one file, sealed once for each holder, and the description that says so. `content`: what is
        inside ({'name', 'kind', 'bytes'}; a stream does not know its size before its end)."""
        self._key = self.P.new_key()
        self.description = {
            'format': 1,
            'content': dict(content),
            'locked': datetime.datetime.now().astimezone().replace(microsecond = 0).isoformat(),
            'for': {'key': self.for_key['name'], 'kind': self.for_key.get('kind'), 'team': self.for_key.get('team') or ''},
            'key_fingerprint': self.P.fingerprint(self._key),
            'holders': [{'key': h['name'], 'who': h.get('who') or '', 'public_fingerprint': h.get('public_fingerprint') or '',
                         'box': base64.b64encode(self.sodium.box_seal(self._key.encode(), base64.b64decode(h['public']))).decode()}
                        for h in self.holders],
            'not_sealed_for': list(self.missing),
        }
        if self.team_public is not None:
            # the team's own box, after the holders' (lock-file 0.89 opens the file with a holder's box; the engine's
            # decode tells the team's box by its kind)
            self.description['holders'].append({
                'key': self.for_key['name'], 'kind': 'team', 'who': self.for_key.get('team') or '',
                'public_fingerprint': self.for_key.get('public_fingerprint') or '',
                'box': base64.b64encode(self.sodium.box_seal(self._key.encode(), self.team_public)).decode()})
        raw = json.dumps(self.description, ensure_ascii = False, indent = 1).encode('utf-8')
        self.head = MAGIC + struct.pack('>I', len(raw)) + raw
        return self.head

    def _begun(self):
        if not self._key:
            raise Failed('nothing was begun (or it was forgotten already)')

    def seal(self, read, write):
        """What read(n) gives, until it gives nothing, sealed into write. Returns the plain bytes."""
        self._begun()
        write(self.head)
        return self.P.seal_stream(whole(read), write, self._key, None, self.sodium)

    def writer(self, write):
        """An object to write the content to: write(bytes) ... close() (the plain bytes); abandon() to give up."""
        self._begun()
        return _Writer(self.P, self.sodium, self._key, self.head, write)

    def _mine(self, f):
        d, start = read_description(f)
        if d.get('key_fingerprint') != self.description['key_fingerprint']:
            raise Failed('the locked file is not the one that was just written')
        return start

    def read_back(self, f, write):
        """The locked file `f`, open at its start, opened into write. Returns the plain bytes."""
        self._begun()
        self._mine(f)
        return self.P.open_stream(f.read, write, self._key, None, self.sodium)

    def reader(self, f):
        """The locked file `f`, open at its start, as an object with read(n) and close()."""
        self._begun()
        self._mine(f)
        return _Reader(self.P, self.sodium, self._key, f.read)

    def forget(self):
        self._key = None


class Opener:
    """A person's own key, for any number of locked files with ONE passphrase.

        opener = Opener(cm, identity)            # who: the person's key on this machine (default: who I am here)
        opener.holds(description)                # refused before anything is asked when the file is not theirs
        opener.open(passphrase_file, passphrase_env, ask)     # the engine asks the passphrase, once
        opener.stream(f, write)                  # or: d, r = opener.reader(f); r.read(n); r.close()
        opener.forget()
    """

    def __init__(self, cm, identity = None):
        self.engine = Engine(cm)
        rows, me = self.engine.keys()
        name = str(identity or me or '').strip()
        if not name:
            raise Failed('with whose key? --identity=<person key>, or say who you are on this machine: cx protection.key identity <person key>')
        hits = keys_named(rows, name, 'person')
        if len(hits) != 1:
            raise Failed('"%s" is not one person\'s key on this machine (%d found)' % (name, len(hits)))
        self.person = hits[0]
        self.rows = rows
        self.P = self.sodium = self._private = None
        self._teams = {}                                      # a team's pair of halves, opened once: by the team's UID

    def _box(self, description):
        return next((h for h in description['holders']
                     if (h.get('kind') or 'person') == 'person' and uid_of(h.get('key')) == uid_of(self.person['name'])), None)

    def _team_box(self, description):
        """(the team's key on this machine, its box in the file) for a file sealed for the team itself, when this
        person holds that team's key here; else None. The box is found by the team's UID, else by the fingerprint
        of its public half (the same team recorded on another machine under another UID)."""
        mine = uid_of(self.person['name'])
        for k in self.rows:
            if k.get('kind') != 'team' or not any(uid_of(x.get('key')) == mine for x in k.get('holders') or []):
                continue
            for h in description['holders']:
                if h.get('kind') != 'team':
                    continue
                if uid_of(h.get('key')) == uid_of(k['name']) or (k.get('public_fingerprint') and h.get('public_fingerprint') == k.get('public_fingerprint')):
                    return k, h
        return None

    def holds(self, description):
        """Refused when the file is not locked for this person, nor for a team's key this person holds here: said
        before any passphrase is asked."""
        if self._box(description) is None and self._team_box(description) is None:
            raise Failed('this file is not locked for %s, nor for a team\'s key that %s holds on this machine. It opens with: %s'
                         % (self.person['name'], self.person['name'], ', '.join(str(h.get('key')) for h in description['holders'])))

    def through(self, description):
        """The team's key through which this person opens the file, or '' when it is sealed for the person."""
        if self._box(description) is not None:
            return ''
        t = self._team_box(description)
        return t[0]['name'] if t else ''

    def open(self, passphrase_file = None, passphrase_env = None, ask = False, repeat = None):
        """The private half, opened by the engine (which asks the passphrase when it may) and kept until forget()."""
        self.P, self.sodium = self.engine.sealing()
        self._private = self.engine.private_half(self.person['name'], passphrase_file, passphrase_env, ask, repeat)

    def key_of(self, description):
        """The key of one locked file, from the box that was sealed for this person."""
        if self._private is None:
            raise Failed('the key of %s was not opened (or it was forgotten already)' % self.person['name'])
        self.holds(description)
        own = self._box(description)
        if own is not None:
            try:
                return self.sodium.box_open(base64.b64decode(own['box']), base64.b64decode(self.person['public']),
                                            self._private).decode()
            except Exception:
                raise Failed('the key of %s does not open this file: the file was locked for another key of that name, or it was changed'
                             % self.person['name'])

        team, box = self._team_box(description)
        if not hasattr(self.P, 'team_pair') or not hasattr(self.P, 'reader_key'):
            raise Failed('this file is sealed for the team %s itself: it opens with cMeta 0.48 or newer' % team['name'])
        pair = self._teams.get(uid_of(team['name']))
        if pair is None:
            # the team's key, opened by the person's private half opened before (no second passphrase); it stays in
            # this process only for the time of working out the team's pair
            got = {'private': self._private}
            try:
                r = self.engine.cm.access({'category': KEYS, 'command': 'open', 'arg1': team['name'], 'identity': self.person['name'],
                                           'into': got, 'con': False})
                if not isinstance(r, dict) or r.get('return', 1) > 0 or not got.get('key'):
                    raise Failed('the team\'s key %s does not open here with %s: %s'
                                 % (team['name'], self.person['name'], (r or {}).get('error') or 'no key came back'))
                pair = self.P.team_pair(self.sodium, got['key'])
            finally:
                got.clear()
            self._teams[uid_of(team['name'])] = pair
        try:
            return self.P.reader_key(description, box, pair[0], pair[1], self.sodium)
        except Exception as e:
            raise Failed('the team\'s key %s does not open this file: %s' % (team['name'], e))

    def fingerprint(self, description):
        """The fingerprint of the key of one locked file, worked out from the key itself (never read from the
        file): what tells a file that was made here from one that was put in its place. A locked file keeps its
        content secret; it does not say who made it - anybody who knows the holders' public halves can lock a file
        for them."""
        return self.P.fingerprint(self.key_of(description))

    def stream(self, f, write):
        """The locked file `f`, open at its start, opened into write. Returns (its description, the plain bytes)."""
        d, _ = read_description(f)
        return d, self.P.open_stream(f.read, write, self.key_of(d), None, self.sodium)

    def reader(self, f):
        """The locked file `f`, open at its start: (its description, an object with read(n) and close())."""
        d, _ = read_description(f)
        return d, _Reader(self.P, self.sodium, self.key_of(d), f.read)

    def forget(self):
        self._private = None
        self._teams = {}


############################################################################################################
# lock

def lock_target(source, to = None):
    """The locked file a lock of `source` makes: <name>.locked beside it (a folder: <name>.tar.locked), or `to`."""
    source = os.path.abspath(source)
    name = os.path.basename(source.rstrip('/\\')) + ('.tar' if os.path.isdir(source) else '')
    return os.path.abspath(to) if to else os.path.join(os.path.dirname(source.rstrip('/\\')), name + EXTENSION)


def lock(cm, source, key, to = None, keep = False, overwrite = False, say = None, now = time.monotonic, bar = False,
         locked = None):
    """Lock a file or a folder for the holders of a key. Returns what was made; raises Failed.

    The plain file (or folder) is removed only after the locked file was read back whole and found to hold the
    same bytes - unless `keep`. Nothing is asked: no passphrase is needed to lock. The file is one line: after 3 s
    a bar at a console (`bar`) or a line by `say` every 10 s, then its last word ('locked "x": ...'). `locked`: a
    Locked of the same key for many files (lock_many), its holders worked out once."""
    say = say or (lambda text: None)
    source = os.path.abspath(source)
    if not os.path.exists(source):
        raise Failed('no such file or folder: %s' % source)
    if source.lower().endswith(EXTENSION):
        raise Failed('%s is locked already' % source)

    locked = locked or Locked(cm, key)
    missing = locked.missing

    folder = os.path.isdir(source)
    shown = os.path.basename(source.rstrip('/\\'))
    name = shown + ('.tar' if folder else '')
    target = lock_target(source, to)
    if os.path.exists(target) and not overwrite:
        raise Failed('%s is there already (--overwrite replaces it)' % target)

    packed = None
    tmp = '%s.tmp-%s' % (target, os.urandom(4).hex())
    started = now()
    progress = Progress('locking "%s"' % shown, 0, say, bar, now)
    try:
        content = source
        if folder:
            # the folder as one tar beside the output, for the time of the sealing
            packed = '%s.tar-%s' % (target, os.urandom(4).hex())
            progress.phase('packing "%s"' % shown, 0)

            def plain(member):
                if not (member.isfile() or member.isdir()):
                    raise Failed('the folder holds something that is neither a file nor a folder (%s): not locked' % member.name)
                progress.add(member.size if member.isfile() else 0)
                return member

            with tarfile.open(packed, 'w') as tar:
                tar.add(source, arcname = os.path.basename(source.rstrip('/\\')), filter = plain)
            content = packed
        size = os.path.getsize(content)

        locked.begin({'name': name, 'kind': 'folder' if folder else 'file', 'bytes': size})
        description = locked.description

        digest = hashlib.sha256()
        progress.phase('locking "%s"' % shown, size)

        def read(n, f = None):
            piece = f.read(n)
            digest.update(piece)
            progress.add(len(piece))
            return piece

        with open(content, 'rb') as fin, open(tmp, 'xb') as fout:
            total = locked.seal(lambda n: read(n, fin), fout.write)
            fout.flush()
            os.fsync(fout.fileno())
        if total != size:
            raise Failed('the content changed while it was sealed (%d bytes read, %d expected): nothing was locked' % (total, size))

        # read back whole before anything plain goes: the same bytes must come out
        check = hashlib.sha256()
        progress.phase('reading back "%s"' % os.path.basename(target), size)

        def checked(piece):
            check.update(piece)
            progress.add(len(piece))

        with open(tmp, 'rb') as f:
            back = locked.read_back(f, checked)
        locked.forget()
        if back != size or check.digest() != digest.digest():
            raise Failed('the locked file did not read back as the content: nothing was locked, nothing was removed')

        os.replace(tmp, target)
        progress.end('locked "%s": %s (%s, in %s)' % (shown, target, size_text(os.path.getsize(target)), time_text(now() - started)))
    except Failed:
        raise
    except Exception as e:
        raise Failed('not locked: %s' % e)
    finally:
        progress.end()
        locked.forget()
        for leftover in (tmp, packed):
            if leftover and os.path.exists(leftover):
                os.remove(leftover)

    removed, not_removed = False, ''
    if not keep:
        try:
            if folder:
                shutil.rmtree(source)
            else:
                os.remove(source)
            removed = True
        except OSError as e:
            not_removed = str(e)

    return {'locked': target, 'content': description['content'], 'for': description['for'],
            'holders': [h['key'] for h in description['holders'] if h.get('kind') != 'team'], 'not_sealed_for': list(missing),
            'for_team_itself': next((h['key'] for h in description['holders'] if h.get('kind') == 'team'), ''),
            'locked_bytes': os.path.getsize(target), 'sha256': digest.hexdigest(), 'plain_removed': removed,
            'plain_not_removed': not_removed, 'seconds': now() - started}


############################################################################################################
# what a locked file says of itself

def describe(cm, path):
    """What a locked file says of itself, and whether a key of this machine opens it. No passphrase is asked."""
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise Failed('no such file: %s' % path)
    with open(path, 'rb') as f:
        d, start = read_description(f)
    rows, me = Engine(cm).keys()
    # the persons' keys whose private half is on this machine (as `status` words it)
    mine = {uid_of(k['name']): k for k in rows
            if k.get('kind') == 'person' and str(k.get('private')).startswith(('sealed by', 'a plain file'))}
    opens = [h['key'] for h in d['holders'] if (h.get('kind') or 'person') == 'person' and uid_of(h.get('key')) in mine]
    # (2026-12-14) a file sealed for a team itself opens with the key of a person of this machine who holds that team's key
    for k in rows:
        if k.get('kind') != 'team':
            continue
        held = [uid_of(x.get('key')) for x in k.get('holders') or [] if uid_of(x.get('key')) in mine]
        if held and any(h.get('kind') == 'team' and (uid_of(h.get('key')) == uid_of(k['name']) or
                        (k.get('public_fingerprint') and h.get('public_fingerprint') == k.get('public_fingerprint'))) for h in d['holders']):
            opens += ['%s (through %s)' % (mine[u]['name'], k['name']) for u in held if mine[u]['name'] not in opens]
    return {'file': path, 'bytes': os.path.getsize(path), 'content': d.get('content') or {}, 'locked': d.get('locked'),
            'for': d.get('for') or {}, 'holders': [{'key': h.get('key'), 'who': h.get('who'), 'public_fingerprint': h.get('public_fingerprint'),
                                                    'kind': h.get('kind') or 'person'} for h in d['holders']],
            'not_sealed_for': d.get('not_sealed_for') or [], 'opens_here_with': opens, 'i_am': me}


############################################################################################################
# unlock

def unlock_target(path, d, to = None):
    """What an unlock of the locked file `path` (its description `d`) makes: the name inside, beside it, or `to`."""
    content = d.get('content') or {}
    inside = os.path.basename(str(content.get('name') or 'content'))
    folder = content.get('kind') == 'folder'
    return os.path.abspath(to) if to else os.path.join(os.path.dirname(os.path.abspath(path)),
                                                       inside[:-4] if folder and inside.endswith('.tar') else inside)


def unlock(cm, path, identity = None, to = None, overwrite = False, passphrase_file = None, passphrase_env = None,
           ask = False, say = None, now = time.monotonic, bar = False, opener = None, repeat = None):
    """Unlock a locked file with a person's own key. Returns what was made; raises Failed. The locked file stays.
    The file is one line: after 3 s how far it is - by what is read of the locked file, so a file locked as a
    stream (the size of its content unknown) shows it too: a bar at a console (`bar`), else a line by `say` every
    10 s - then its last word ('unlocked "x.locked": ...'). `opener`: an Opener already open (unlock_many: one
    passphrase for many files); it is left open."""
    say = say or (lambda text: None)
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise Failed('no such file: %s' % path)
    with open(path, 'rb') as f:
        d, start = read_description(f)

    mine = opener is None
    opener = opener or Opener(cm, identity)
    person = opener.person
    opener.holds(d)
    through = opener.through(d)

    folder = (d.get('content') or {}).get('kind') == 'folder'
    made = unlock_target(path, d, to)
    if os.path.exists(made) and not overwrite:
        raise Failed('%s is there already (--overwrite replaces it)' % made)

    if mine:
        opener.open(passphrase_file, passphrase_env, ask, repeat)
    P, sodium = opener.P, opener.sodium
    try:
        file_key = opener.key_of(d)
    finally:
        if mine:
            opener.forget()

    shown = os.path.basename(path)
    started = now()
    progress = Progress('unlocking "%s"' % shown, os.path.getsize(path) - start, say, bar, now)

    def read(n, f = None):
        piece = f.read(n)
        progress.add(len(piece))
        return piece

    tmp = '%s.tmp-%s' % (made, os.urandom(4).hex())
    try:
        with open(path, 'rb') as fin, open(tmp, 'xb') as fout:
            fin.seek(start)
            total = P.open_stream(lambda n: read(n, fin), fout.write, file_key, None, sodium)
            fout.flush()
            os.fsync(fout.fileno())
        file_key = None

        if folder:
            # the tar is unpacked beside, then moved to its name: a failure leaves no half folder under that name
            progress.phase('unpacking "%s"' % os.path.basename(made), total)
            staging = '%s.dir-%s' % (made, os.urandom(4).hex())
            try:
                os.makedirs(staging)
                with tarfile.open(tmp, 'r') as tar:
                    careful = {'filter': 'data'} if hasattr(tarfile, 'data_filter') else {}
                    for m in safe_members(tar, staging):
                        tar.extract(m, staging, set_attrs = bool(careful), **careful)
                        progress.add(m.size if m.isfile() else 0)
                tops = os.listdir(staging)
                if len(tops) != 1:
                    raise Failed('the folder inside is not one folder (%d entries at its top): not unpacked' % len(tops))
                if os.path.exists(made):
                    shutil.rmtree(made) if os.path.isdir(made) else os.remove(made)
                os.replace(os.path.join(staging, tops[0]), made)
            finally:
                shutil.rmtree(staging, ignore_errors = True)
        else:
            os.replace(tmp, made)
        progress.end('unlocked "%s": %s (%s, in %s)' % (shown, made, size_text(total), time_text(now() - started)))
    except Failed:
        raise
    except Exception as e:
        raise Failed('not unlocked: %s' % e)
    finally:
        progress.end()
        if os.path.exists(tmp):
            os.remove(tmp)

    return {'unlocked': made, 'kind': 'folder' if folder else 'file', 'bytes': total, 'with': person['name'], 'through': through,
            'seconds': now() - started}


def check(cm, path, identity = None, passphrase_file = None, passphrase_env = None, ask = False, say = None,
          now = time.monotonic, bar = False, opener = None, repeat = None):
    """Whether a locked file opens with a person's own key - opened in memory and read to its end, written nowhere:
    nothing of its content is kept, shown or returned (a sealed secret - a disk's recovery key, a password - proven to
    open without being put in a file; 2027-01-01). Every piece is checked as unlock checks it, so a file cut or
    changed anywhere does not pass. Returns {'opens': True, 'bytes', 'kind', 'with', 'through', 'seconds'}; raises
    Failed when it does not open. `opener`: an Opener already open (several files, one passphrase); left open."""
    say = say or (lambda text: None)
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise Failed('no such file: %s' % path)
    with open(path, 'rb') as f:
        d, start = read_description(f)

    mine = opener is None
    opener = opener or Opener(cm, identity)
    person = opener.person
    opener.holds(d)
    through = opener.through(d)

    if mine:
        opener.open(passphrase_file, passphrase_env, ask, repeat)
    P, sodium = opener.P, opener.sodium
    try:
        file_key = opener.key_of(d)
    finally:
        if mine:
            opener.forget()

    shown = os.path.basename(path)
    started = now()
    progress = Progress('checking "%s"' % shown, os.path.getsize(path) - start, say, bar, now)
    counted = [0]

    def read(n, f = None):
        piece = f.read(n)
        progress.add(len(piece))
        return piece

    def nowhere(data):
        counted[0] += len(data)                          # the piece is dropped here: only its size is kept

    try:
        with open(path, 'rb') as fin:
            fin.seek(start)
            total = P.open_stream(lambda n: read(n, fin), nowhere, file_key, None, sodium)
        file_key = None
        progress.end('checked "%s": it opens with %s (%s inside, in %s; nothing written)'
                     % (shown, person['name'], size_text(total), time_text(now() - started)))
    except Failed:
        raise
    except Exception as e:
        raise Failed('does not open: %s' % e)
    finally:
        progress.end()

    kind = (d.get('content') or {}).get('kind') or 'file'
    return {'checked': path, 'opens': True, 'kind': kind, 'bytes': total, 'with': person['name'], 'through': through,
            'seconds': now() - started}


############################################################################################################
# many files: everything checked before the first one, one key (lock) or one passphrase (unlock) for all

def _same_place(paths):
    """The outputs that two inputs would both make (compared as this system compares names)."""
    seen, twice = {}, []
    for p in paths:
        k = os.path.normcase(os.path.abspath(p))
        if k in seen and p not in twice:
            twice.append(p)
        seen[k] = p
    return twice


def lock_many(cm, sources, key, keep = False, overwrite = False, say = None, now = time.monotonic, bar = False):
    """Lock several files or folders for the holders of one key, each into its own <name>.locked beside it.

    Checked before the first is locked: each is there and not locked already, no output is there (unless
    `overwrite`), no two make the same output. Then each is locked as lock() does - one line each - and a failure
    of one does not stop the others: they are listed at the end. Returns {'locked': [lock()'s answers], 'failed':
    [{'file', 'error'}], 'holders', 'not_sealed_for'}; raises Failed when the check refuses."""
    sources = [os.path.abspath(s) for s in sources]
    problems = []
    for s in sources:
        if not os.path.exists(s):
            problems.append('no such file or folder: %s' % s)
        elif s.lower().endswith(EXTENSION):
            problems.append('%s is locked already' % s)
        elif os.path.exists(lock_target(s)) and not overwrite:
            problems.append('%s is there already (--overwrite replaces it)' % lock_target(s))
    for t in _same_place([lock_target(s) for s in sources]):
        problems.append('two of them would be locked into %s' % t)
    if problems:
        raise Failed('nothing was locked: %s' % '; '.join(problems))

    locked = Locked(cm, key)
    done, failed = [], []
    for s in sources:
        try:
            done.append(lock(cm, s, key, keep = keep, overwrite = overwrite, say = say, now = now, bar = bar, locked = locked))
        except Failed as e:
            failed.append({'file': s, 'error': str(e).rstrip('. !')})
    return {'locked': done, 'failed': failed, 'holders': [h['name'] for h in locked.holders], 'not_sealed_for': list(locked.missing),
            'for_team_itself': locked.for_key['name'] if locked.team_public is not None else ''}


def unlock_many(cm, paths, identity = None, overwrite = False, passphrase_file = None, passphrase_env = None,
                ask = False, say = None, now = time.monotonic, bar = False, repeat = None):
    """Unlock several locked files with a person's own key and ONE passphrase, each beside itself.

    Checked before the passphrase is asked: each is a locked file, locked for this person, its output is not there
    (unless `overwrite`), no two make the same output. Then the key is opened once, each file is unlocked as
    unlock() does - one line each - and the key is forgotten. A failure of one does not stop the others: they are
    listed at the end. Returns {'unlocked': [unlock()'s answers], 'failed': [{'file', 'error'}], 'with'}; raises
    Failed when the check refuses."""
    paths = [os.path.abspath(p) for p in paths]
    opener = Opener(cm, identity)
    problems, made = [], []
    for p in paths:
        try:
            if not os.path.isfile(p):
                raise Failed('no such file: %s' % p)
            with open(p, 'rb') as f:
                d, _ = read_description(f)
            opener.holds(d)
            m = unlock_target(p, d)
            if os.path.exists(m) and not overwrite:
                raise Failed('%s is there already (--overwrite replaces it)' % m)
            made.append(m)
        except Failed as e:
            problems.append('%s: %s' % (os.path.basename(p), str(e).rstrip('. !')))
    for t in _same_place(made):
        problems.append('two of them would be unlocked into %s' % t)
    if problems:
        raise Failed('nothing was unlocked, no passphrase was asked: %s' % '; '.join(problems))

    opener.open(passphrase_file, passphrase_env, ask, repeat)
    done, failed = [], []
    try:
        for p in paths:
            try:
                done.append(unlock(cm, p, overwrite = overwrite, say = say, now = now, bar = bar, opener = opener))
            except Failed as e:
                failed.append({'file': p, 'error': str(e).rstrip('. !')})
    finally:
        opener.forget()
    return {'unlocked': done, 'failed': failed, 'with': opener.person['name']}


def check_many(cm, paths, identity = None, passphrase_file = None, passphrase_env = None, ask = False, say = None,
               now = time.monotonic, bar = False, repeat = None):
    """check() for several locked files with ONE passphrase: each is a locked file for this person before the
    passphrase is asked; a failure of one does not stop the others. Returns {'checked': [check()'s answers],
    'failed': [{'file', 'error'}], 'with'}; raises Failed when the check before refuses."""
    paths = [os.path.abspath(p) for p in paths]
    opener = Opener(cm, identity)
    problems = []
    for p in paths:
        try:
            if not os.path.isfile(p):
                raise Failed('no such file: %s' % p)
            with open(p, 'rb') as f:
                d, _ = read_description(f)
            opener.holds(d)
        except Failed as e:
            problems.append('%s: %s' % (os.path.basename(p), str(e).rstrip('. !')))
    if problems:
        raise Failed('nothing was checked, no passphrase was asked: %s' % '; '.join(problems))

    opener.open(passphrase_file, passphrase_env, ask, repeat)
    done, failed = [], []
    try:
        for p in paths:
            try:
                done.append(check(cm, p, say = say, now = now, bar = bar, opener = opener))
            except Failed as e:
                failed.append({'file': p, 'error': str(e).rstrip('. !')})
    finally:
        opener.forget()
    return {'checked': done, 'failed': failed, 'with': opener.person['name']}
