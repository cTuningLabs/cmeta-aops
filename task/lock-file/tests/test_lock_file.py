"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Tests of the task lock-file (its module src/cmeta_lock_file.py), with the real engine: a cMeta home made for the
tests, persons' keys with passphrases, a team's key, files and folders locked and unlocked. Who opens what, what
is refused, what is left behind when something fails. Made-up names and throwaway keys only; the home in use is
never read or written.

    python -m pytest test_lock_file.py -q -p no:cacheprovider --basetemp=<a folder outside the repositories>

Needs cMeta 0.46 or newer with libsodium (cmeta[secure]); else the tests are skipped.
"""

import base64
import hashlib
import importlib.util
import json
import os
import pathlib
import struct
import subprocess
import sys

import pytest

try:
    from cmeta import CMeta
except ImportError:
    pytest.skip('cMeta is not importable here', allow_module_level = True)

TASK = pathlib.Path(__file__).resolve().parents[1]
CLEAN = ('CMETA_HOME', 'CMETA_HOME2', 'VIRTUAL_ENV', 'CONDA_PREFIX', 'CMETA_DEBUG', 'CMETA_VERBOSE', 'CMETA_PROTECTION_KEY',
         'CMETA_PROTECTION_IDENTITY', 'CMETA_PROTECTION_PASSPHRASE', 'CMETA_PROTECT_PROVIDER', 'CMETA_AI_RUN', 'CMETA_GENERATOR',
         'CMETA_INTERNAL_REPO_PATH', 'CMETA_RUN_AI_MARKER')
PHRASES = {'ana-key': 'a made-up phrase for ana', 'ben-key': 'another made-up phrase for ben', 'cora-key': 'a third made-up phrase'}
TEXT = b'THE BACKUP: a made-up file\n' + bytes(range(256)) * 40


def load():
    spec = importlib.util.spec_from_file_location('cmeta_lock_file_under_test', TASK / 'src' / 'cmeta_lock_file.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


L = load()


class Home:
    def __init__(self, path):
        self.path = str(path)
        self.files = os.path.join(self.path, 'files')
        os.makedirs(self.files)
        self.env = {k: v for k, v in os.environ.items() if k not in CLEAN}
        self.env['CMETA_HOME'] = self.path
        os.environ['CMETA_HOME'] = self.path
        self.cm = CMeta(home = self.path)
        self.n = 0

    def cx(self, *words):
        r = subprocess.run([sys.executable, '-m', 'cmeta'] + list(words), stdin = subprocess.DEVNULL, stdout = subprocess.PIPE,
                           stderr = subprocess.STDOUT, env = self.env, timeout = 600)
        return r.returncode, r.stdout.decode('utf-8', 'replace')

    def phrase(self, key, text = None):
        p = os.path.join(self.files, key + ('.wrong' if text else '') + '.phrase')
        with open(p, 'w', encoding = 'utf-8', newline = '\n') as f:
            f.write((text or PHRASES[key]) + '\n')
        return p

    def file(self, content = TEXT, name = None):
        self.n += 1
        folder = os.path.join(self.files, 'case-%d' % self.n)
        os.makedirs(folder)
        p = os.path.join(folder, name or 'backup.tar.zst')
        with open(p, 'wb') as f:
            f.write(content)
        return p


@pytest.fixture(scope = 'module')
def home(tmp_path_factory):
    before = {k: os.environ.get(k) for k in CLEAN}
    for k in CLEAN:
        os.environ.pop(k, None)
    h = Home(tmp_path_factory.mktemp('lock'))

    code, out = h.cx('protection', 'check')
    if code != 0:
        pytest.skip('no libsodium on this Python: ' + out[-300:])

    for words in (['person', 'ana-key', '--who=Ana (made up)', '--passphrase_file=' + h.phrase('ana-key'), '--default'],
                  ['person', 'ben-key', '--who=Ben (made up)', '--passphrase_file=' + h.phrase('ben-key')],
                  ['person', 'cora-key', '--who=Cora (made up)', '--passphrase_file=' + h.phrase('cora-key')],
                  ['team', 'example-team-key', '--holders+=ana-key', '--holders+=ben-key', '--team=An example team',
                   '--out=' + os.path.join(h.files, 'team.vault')]):
        code, out = h.cx('protection.key', *words)
        assert code == 0, out

    # a person whose key is on another machine: only the public half is known here
    P, sodium = L.Engine(h.cm).sealing()
    h.away_public, h.away_private = sodium.box_pair()
    code, out = h.cx('protection.key', 'person', 'away-key', '--who=A person on another machine', '--public=' + base64.b64encode(h.away_public).decode())
    assert code == 0, out
    h.P, h.sodium = P, sodium

    yield h

    for k, v in before.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def description(path):
    with open(path, 'rb') as f:
        return L.read_description(f)


def unlock(h, path, who, **more):
    return L.unlock(h.cm, path, identity = who, passphrase_file = h.phrase(who), **more)


############################################################ a file

def test_a_file_locked_for_a_person_opens_for_them(home):
    plain = home.file()
    r = L.lock(home.cm, plain, 'ana-key')

    locked = plain + '.locked'
    assert r['locked'] == locked and os.path.isfile(locked) and not os.path.exists(plain), 'the plain file goes once the locked one is read back'
    assert r['plain_removed'] is True and r['holders'] == [k for k in r['holders'] if k.startswith('ana-key,')] and len(r['holders']) == 1
    assert r['sha256'] == hashlib.sha256(TEXT).hexdigest() and r['content'] == {'name': 'backup.tar.zst', 'kind': 'file', 'bytes': len(TEXT)}

    raw = open(locked, 'rb').read()
    assert raw.startswith(b'CMLOCK1\n') and b'THE BACKUP' not in raw and bytes(range(64)) not in raw
    d, start = description(locked)
    assert raw[start:start + 4] == b'PF2\0', 'the content is in the form of cx protection'
    assert d['for']['kind'] == 'person' and d['for']['key'].startswith('ana-key,') and d['not_sealed_for'] == []
    assert PHRASES['ana-key'].encode() not in raw

    s = L.describe(home.cm, locked)
    assert s['content']['bytes'] == len(TEXT) and len(s['opens_here_with']) == 1 and s['i_am'].startswith('ana-key,')

    out = unlock(home, locked, 'ana-key')
    assert out['unlocked'] == plain and open(plain, 'rb').read() == TEXT and out['bytes'] == len(TEXT)
    assert os.path.isfile(locked), 'the locked file stays'

    # who I am on this machine opens it without being named
    os.remove(plain)
    out = L.unlock(home.cm, locked, passphrase_file = home.phrase('ana-key'))
    assert out['with'].startswith('ana-key,') and open(plain, 'rb').read() == TEXT


def test_locked_for_a_team_every_holder_opens_it_and_nobody_else(home):
    plain = home.file()
    r = L.lock(home.cm, plain, 'example-team-key')
    locked = r['locked']
    assert sorted(k.split(',')[0] for k in r['holders']) == ['ana-key', 'ben-key'] and r['for']['team'] == 'An example team'

    for who in ('ana-key', 'ben-key'):
        made = os.path.join(os.path.dirname(locked), 'opened-by-' + who)
        out = unlock(home, locked, who, to = made)
        assert open(made, 'rb').read() == TEXT and out['with'].startswith(who + ',')

    with pytest.raises(L.Failed) as e:
        unlock(home, locked, 'cora-key', to = os.path.join(os.path.dirname(locked), 'never'))
    assert 'not locked for cora-key' in str(e.value) and 'ana-key' in str(e.value)
    assert not os.path.exists(os.path.join(os.path.dirname(locked), 'never'))


def test_nothing_is_needed_to_lock_for_a_key_of_another_machine(home):
    plain = home.file()
    r = L.lock(home.cm, plain, 'away-key')
    d, _ = description(r['locked'])

    # the machine that locked it cannot open it again ...
    s = L.describe(home.cm, r['locked'])
    assert s['opens_here_with'] == []
    with pytest.raises(L.Failed) as e:
        L.unlock(home.cm, r['locked'], identity = 'away-key', passphrase_file = home.phrase('ana-key'))
    assert 'does not open here' in str(e.value) and not os.path.exists(plain)

    # ... and the private half, where it is, gets the file's key out of the description
    key = home.sodium.box_open(base64.b64decode(d['holders'][0]['box']), home.away_public, home.away_private).decode()
    assert home.P.fingerprint(key) == d['key_fingerprint']
    with open(r['locked'], 'rb') as f:
        _, start = L.read_description(f)
        f.seek(start)
        assert home.P.unseal(f.read(), key) == TEXT


def test_a_holder_whose_public_half_is_not_here(home):
    code, out = home.cx('protection.key', 'team', 'far-team-key', '--holders+=ana-key', '--holders+=cora-key', '--team=A team with a member far away',
                        '--out=' + os.path.join(home.files, 'far.vault'))
    assert code == 0, out
    code, out = home.cx('protection.key', 'rm', 'cora-key', '--force')
    assert code == 0, out

    plain = home.file()
    r = L.lock(home.cm, plain, 'far-team-key')
    assert [k.split(',')[0] for k in r['holders']] == ['ana-key'] and [k.split(',')[0] for k in r['not_sealed_for']] == ['cora-key']
    assert L.describe(home.cm, r['locked'])['not_sealed_for'] == r['not_sealed_for']
    assert unlock(home, r['locked'], 'ana-key')['bytes'] == len(TEXT)

    # a team nobody of which is known here: said as it is (lock then refuses: nobody could open the file)
    key, there, missing = L.holders_of([{'name': 'lonely-team,0123456789abcdef', 'kind': 'team',
                                         'holders': [{'key': 'gone-key,fedcba9876543210'}]}], 'lonely-team')
    assert key['kind'] == 'team' and there == [] and missing == ['gone-key,fedcba9876543210']
    plain = home.file()
    with pytest.raises(L.Failed) as e:
        L.lock(home.cm, plain, 'no-such-key')
    assert 'no key "no-such-key"' in str(e.value) and os.path.isfile(plain), 'a failed lock leaves the plain file'


############################################################ what is refused, and what a failure leaves

def test_a_wrong_passphrase_a_changed_file_and_a_file_that_is_no_lock(home):
    plain = home.file()
    locked = L.lock(home.cm, plain, 'ana-key')['locked']
    folder = os.path.dirname(locked)

    with pytest.raises(L.Failed) as e:
        L.unlock(home.cm, locked, identity = 'ana-key', passphrase_file = home.phrase('ana-key', 'not the passphrase'))
    assert 'does not open here' in str(e.value)
    assert sorted(os.listdir(folder)) == ['backup.tar.zst.locked'], 'nothing is left by a refused unlock'

    raw = bytearray(open(locked, 'rb').read())
    _, start = description(locked)
    for at, said in ((len(raw) - 5, 'not unlocked'), (start + 60, 'not unlocked')):
        changed = bytearray(raw)
        changed[at] ^= 1
        bad = os.path.join(folder, 'changed.locked')
        open(bad, 'wb').write(changed)
        with pytest.raises(L.Failed) as e:
            unlock(home, bad, 'ana-key', to = os.path.join(folder, 'out'))
        assert said in str(e.value) and not os.path.exists(os.path.join(folder, 'out'))
        assert not [n for n in os.listdir(folder) if '.tmp-' in n]

    cut = os.path.join(folder, 'cut.locked')
    open(cut, 'wb').write(raw[:len(raw) // 2])
    with pytest.raises(L.Failed):
        unlock(home, cut, 'ana-key', to = os.path.join(folder, 'out'))

    # a holder's box changed: the key of the file does not come out
    d, start = description(locked)
    box = bytearray(base64.b64decode(d['holders'][0]['box']))
    box[10] ^= 1
    d['holders'][0]['box'] = base64.b64encode(bytes(box)).decode()
    head = json.dumps(d).encode('utf-8')
    forged = os.path.join(folder, 'forged.locked')
    open(forged, 'wb').write(b'CMLOCK1\n' + struct.pack('>I', len(head)) + head + bytes(raw[start:]))
    with pytest.raises(L.Failed) as e:
        unlock(home, forged, 'ana-key', to = os.path.join(folder, 'out'))
    assert 'does not open this file' in str(e.value)

    for content in (b'', b'just a text file\n', b'CMLOCK1\n' + struct.pack('>I', 5) + b'{"a":'):
        other = os.path.join(folder, 'other.locked')
        open(other, 'wb').write(content)
        with pytest.raises(L.Failed):
            L.describe(home.cm, other)


def test_outputs_that_are_there_and_keep(home):
    plain = home.file()
    r = L.lock(home.cm, plain, 'ana-key', keep = True)
    assert r['plain_removed'] is False and os.path.isfile(plain) and os.path.isfile(r['locked'])

    with pytest.raises(L.Failed) as e:
        L.lock(home.cm, plain, 'ana-key', keep = True)
    assert 'is there already' in str(e.value)
    again = L.lock(home.cm, plain, 'ben-key', keep = True, overwrite = True)
    assert [k.split(',')[0] for k in again['holders']] == ['ben-key']

    with pytest.raises(L.Failed) as e:
        unlock(home, r['locked'], 'ben-key')
    assert 'is there already' in str(e.value) and open(plain, 'rb').read() == TEXT
    open(plain, 'wb').write(b'something else')
    assert unlock(home, r['locked'], 'ben-key', overwrite = True)['bytes'] == len(TEXT) and open(plain, 'rb').read() == TEXT

    with pytest.raises(L.Failed) as e:
        L.lock(home.cm, r['locked'], 'ana-key')
    assert 'locked already' in str(e.value)


@pytest.mark.parametrize('size', [0, 1, 262143, 262144, 262145, 3 * 262144 + 7])
def test_any_size_comes_back_whole(home, size):
    content = os.urandom(size)
    plain = home.file(content, 'data.bin')
    locked = L.lock(home.cm, plain, 'ana-key')['locked']
    assert description(locked)[0]['content']['bytes'] == size
    assert unlock(home, locked, 'ana-key')['bytes'] == size and open(plain, 'rb').read() == content


############################################################ a folder

def tree(root):
    out = {}
    for folder, dirs, files in os.walk(root):
        rel = os.path.relpath(folder, root).replace(os.sep, '/')
        out[rel + '/'] = None
        for name in files:
            with open(os.path.join(folder, name), 'rb') as f:
                out[(rel + '/' + name).lstrip('./') if rel != '.' else name] = hashlib.sha256(f.read()).hexdigest()
    return out


def test_a_folder_is_locked_as_one_file_and_comes_back(home):
    home.n += 1
    base = os.path.join(home.files, 'case-%d' % home.n)
    folder = os.path.join(base, '20261203-1500')
    os.makedirs(os.path.join(folder, 'home', 'CMETA', 'state', 'data'))
    os.makedirs(os.path.join(folder, 'home', 'empty'))
    for rel, content in (('backup.yaml', b'host: an-example-host\n'), ('home/.profile', b'# nothing\n'),
                         ('home/CMETA/state/data/a key.bin', os.urandom(5000)), ('home/CMETA/state/data/été.txt', 'été\n'.encode('utf-8'))):
        with open(os.path.join(folder, *rel.split('/')), 'wb') as f:
            f.write(content)
    before = tree(folder)

    r = L.lock(home.cm, folder, 'example-team-key')
    assert r['locked'] == folder + '.tar.locked' and r['content']['kind'] == 'folder' and r['content']['name'] == '20261203-1500.tar'
    assert not os.path.exists(folder) and os.listdir(base) == ['20261203-1500.tar.locked'], 'the folder goes, and no tar is left beside'
    assert b'an-example-host' not in open(r['locked'], 'rb').read()

    out = unlock(home, r['locked'], 'ben-key')
    assert out['unlocked'] == folder and out['kind'] == 'folder' and tree(folder) == before
    assert sorted(os.listdir(base)) == ['20261203-1500', '20261203-1500.tar.locked']

    with pytest.raises(L.Failed) as e:
        unlock(home, r['locked'], 'ben-key')
    assert 'is there already' in str(e.value) and tree(folder) == before


def test_a_folder_with_a_link_is_not_locked(home):
    home.n += 1
    folder = os.path.join(home.files, 'case-%d' % home.n, 'with-a-link')
    os.makedirs(folder)
    open(os.path.join(folder, 'a.txt'), 'wb').write(b'a\n')
    try:
        os.symlink(os.path.join(folder, 'a.txt'), os.path.join(folder, 'the-link'))
    except (OSError, NotImplementedError):
        pytest.skip('this machine does not let the test make a link')
    with pytest.raises(L.Failed) as e:
        L.lock(home.cm, folder, 'ana-key')
    assert 'neither a file nor a folder' in str(e.value)
    assert os.path.isdir(folder) and os.listdir(os.path.dirname(folder)) == ['with-a-link'], 'nothing is made and nothing is removed'


############################################################ streams: sealed as they come, opened as they are read

PIECE = 262144                       # the size of a sealed piece: the edges around it are where a stream can go wrong


def body(n):
    """n bytes that differ along their length (a piece put in another place would show)."""
    one = hashlib.sha256(b'%d' % n).digest()
    return (one * (n // 32 + 1))[:n]


def dribble(data, sizes = (1, 7, 4096, 100000, 3)):
    """read(n) of a pipe: it gives what has come, often less than it was asked for."""
    left, i = [data], [0]

    def read(n):
        step = min(n, sizes[i[0] % len(sizes)])
        i[0] += 1
        piece, left[0] = left[0][:step], left[0][step:]
        return piece
    return read


def locked_stream(home, data, key = 'example-team-key', how = 'seal'):
    """A stream locked into a file as a backup's is: (the path, the Locked object with its key still in memory)."""
    home.n += 1
    path = os.path.join(home.files, 'stream-%d.tar.zst.locked' % home.n)
    locked = L.Locked(home.cm, key)
    locked.begin({'name': 'a-host-20261203-1500.tar.zst', 'kind': 'file'})
    with open(path, 'wb') as f:
        if how == 'seal':
            total = locked.seal(dribble(data), f.write)
        else:
            w = locked.writer(f.write)
            for i in range(0, len(data), 70001):
                assert w.write(data[i:i + 70001]) == len(data[i:i + 70001])
            total = w.close()
    assert total == len(data)
    return path, locked


@pytest.mark.parametrize('n', [0, 1, PIECE - 1, PIECE, PIECE + 1, 2 * PIECE, 3 * PIECE + 12345])
@pytest.mark.parametrize('how', ['seal', 'writer'])
def test_a_stream_is_sealed_as_it_comes_and_reads_back(home, n, how):
    data = body(n)
    path, locked = locked_stream(home, data, how = how)
    raw = open(path, 'rb').read()
    d, start = description(path)
    assert raw.startswith(b'CMLOCK1\n') and raw[start:start + 4] == b'PF2\0' and (n < 64 or data[:64] not in raw)
    assert d['content'] == {'name': 'a-host-20261203-1500.tar.zst', 'kind': 'file'}, 'a stream does not know its size before its end'
    assert sorted(h['key'].split(',')[0] for h in d['holders']) == ['ana-key', 'ben-key']

    # read back with the key of this one file still in memory - no passphrase: both ways
    got = []
    with open(path, 'rb') as f:
        assert locked.read_back(f, got.append) == n and b''.join(got) == data
    with open(path, 'rb') as f:
        r = locked.reader(f)
        parts = []
        while True:
            piece = r.read(100003)
            if not piece:
                break
            parts.append(piece)
        r.close()
    assert b''.join(parts) == data

    # the same bytes as the plain way makes them: the task's own unlock opens a stream's file
    locked.forget()
    with pytest.raises(L.Failed):
        locked.read_back(open(path, 'rb'), got.append)
    out = unlock(home, path, 'ben-key', to = path + '.opened')
    assert open(path + '.opened', 'rb').read() == data and out['bytes'] == n
    assert L.describe(home.cm, path)['content'].get('bytes') is None


def test_one_passphrase_opens_every_part_of_a_chain(home):
    """A restore: the person's key is opened once, then each part is opened in turn - streamed, nothing written."""
    parts = [locked_stream(home, body(n))[0] for n in (PIECE + 5, 10, 2 * PIECE)]
    asked = []

    opener = L.Opener(home.cm, 'ana-key')
    for p in parts:
        with open(p, 'rb') as f:
            opener.holds(L.read_description(f)[0])           # before anything is asked

    real = opener.engine.private_half
    opener.engine.private_half = lambda *a, **k: (asked.append(1), real(*a, **k))[1]
    opener.open(passphrase_file = home.phrase('ana-key'))
    for p, n in zip(parts, (PIECE + 5, 10, 2 * PIECE)):
        got = []
        with open(p, 'rb') as f:
            d, total = opener.stream(f, got.append)
        assert total == n and b''.join(got) == body(n) and d['content']['name'] == 'a-host-20261203-1500.tar.zst'
        with open(p, 'rb') as f:
            d, r = opener.reader(f)
            assert r.read() == body(n)
            r.close()
    assert asked == [1], 'the passphrase was asked once for the whole chain'

    # the fingerprint of a file's key is worked out from the key, never read from the file: a description that
    # was changed to say another one does not change it
    d, _ = description(parts[0])
    true_print = opener.fingerprint(d)
    assert true_print == d['key_fingerprint'] and opener.fingerprint(dict(d, key_fingerprint = 'said-by-someone-else')) == true_print
    assert opener.fingerprint(description(parts[1])[0]) != true_print, 'every file has a key of its own'

    opener.forget()
    with pytest.raises(L.Failed) as e:
        opener.stream(open(parts[0], 'rb'), lambda piece: None)
    assert 'was not opened' in str(e.value)

    # a person the chain is not locked for is told before any passphrase is asked; a wrong passphrase opens nothing
    other = L.Opener(home.cm, 'away-key')
    with pytest.raises(L.Failed) as e:
        other.holds(description(parts[0])[0])
    assert 'not locked for away-key' in str(e.value)
    with pytest.raises(L.Failed) as e:
        L.Opener(home.cm, 'nobody-key')
    assert 'is not one person\'s key on this machine' in str(e.value)
    ben = L.Opener(home.cm, 'ben-key')
    with pytest.raises(L.Failed):
        ben.open(passphrase_file = home.phrase('ben-key', 'not the phrase of ben'))


def test_a_locked_stream_that_was_cut_or_changed_does_not_open(home):
    data = body(2 * PIECE + 100)
    path, locked = locked_stream(home, data)
    raw = open(path, 'rb').read()
    _, start = description(path)

    def opened(blob):
        p = path + '.tried'
        open(p, 'wb').write(blob)
        got = []
        with open(p, 'rb') as f:
            try:
                locked.read_back(f, got.append)
                return 'opened', b''.join(got)
            except Exception as e:
                return type(e).__name__, b''.join(got)

    assert opened(raw) == ('opened', data)
    for name, blob in (('cut in its last piece', raw[:-10]), ('cut at a piece\'s end', raw[:start + 100 + PIECE]),
                       ('one byte changed in the middle', raw[:start + PIECE] + bytes([raw[start + PIECE] ^ 1]) + raw[start + PIECE + 1:]),
                       ('one byte changed in its head', raw[:start + 10] + bytes([raw[start + 10] ^ 1]) + raw[start + 11:])):
        how, got = opened(blob)
        assert how != 'opened', name
        assert data.startswith(got), name + ': every piece handed on before the fault is a true piece of the content'

    # the reader says so too, where it is read
    open(path + '.cut', 'wb').write(raw[:-10])
    with open(path + '.cut', 'rb') as f:
        r = locked.reader(f)
        with pytest.raises(L.Failed):
            while r.read(65536):
                pass
        r.close()

    # a locked file that is another one (a part of another run) is not read back with this key
    other, _ = locked_stream(home, b'another part')
    with pytest.raises(L.Failed) as e:
        locked.read_back(open(other, 'rb'), lambda piece: None)
    assert 'not the one that was just written' in str(e.value)


def test_a_writer_that_cannot_write_tells_the_one_who_writes(home):
    """The disk is full, the drive was pulled: the thread that seals fails, and the next write of the content says
    so - nothing waits for ever."""
    locked = L.Locked(home.cm, 'ana-key')
    head = locked.begin({'name': 'x.tar.zst', 'kind': 'file'})
    wrote = []

    def full(piece):
        if len(wrote) >= 3:
            raise OSError(28, 'No space left on device')
        wrote.append(piece)

    w = locked.writer(full)
    assert wrote[0] == head
    with pytest.raises((OSError, L.Failed)):
        for _ in range(200):
            w.write(body(PIECE))
        w.close()
    w.abandon()
    assert not w.thread.is_alive()

    # a writer that is given up half way leaves no thread behind either
    w = locked.writer(lambda piece: None)
    w.write(b'half')
    w.abandon()
    assert not w.thread.is_alive()

    # nothing is sealed before a key was made for the file, or after it was forgotten
    fresh = L.Locked(home.cm, 'ana-key')
    with pytest.raises(L.Failed):
        fresh.seal(lambda n: b'', lambda piece: None)
    locked.forget()
    with pytest.raises(L.Failed):
        locked.writer(lambda piece: None)


def test_a_stream_for_a_key_nobody_here_can_use(home):
    """The same refusals as for a file: a key that is not here, a team none of whose holders is known here."""
    for name, said in (('no-such-key', 'no key "no-such-key"'), ('', 'for which key')):
        with pytest.raises(L.Failed) as e:
            L.Locked(home.cm, name)
        assert said in str(e.value)

    # a key of another machine: locked here with nothing asked, and not opened here
    path, locked = locked_stream(home, body(1000), key = 'away-key')
    d, _ = description(path)
    assert [h['key'].split(',')[0] for h in d['holders']] == ['away-key'] and L.describe(home.cm, path)['opens_here_with'] == []
    file_key = home.sodium.box_open(base64.b64decode(d['holders'][0]['box']), home.away_public, home.away_private).decode()
    got = []
    with open(path, 'rb') as f:
        L.read_description(f)
        assert home.P.open_stream(f.read, got.append, file_key, None, home.sodium) == 1000 and b''.join(got) == body(1000)


def test_the_pipe_between_two_threads():
    import threading
    pipe = L.Pipe(limit = 1000)
    got = []
    reader = threading.Thread(target = lambda: [got.append(pipe.read(300)) for _ in range(40)], daemon = True)
    reader.start()
    for i in range(10):
        pipe.write(bytes([i]) * 1000)                       # waits while the pipe is full: never more than the limit kept
        assert len(pipe.buffer) <= 2000
    pipe.close()
    reader.join(20)
    assert not reader.is_alive() and b''.join(got) == b''.join(bytes([i]) * 1000 for i in range(10))
    assert pipe.read(10) == b'', 'after its end: nothing, at once'

    # an error of one side reaches the other, whichever waits
    pipe = L.Pipe(limit = 10)
    waiting = []
    t = threading.Thread(target = lambda: waiting.append(pytest.raises(L.Failed, pipe.read, 100)), daemon = True)
    t.start()
    pipe.fail(L.Failed('the other side failed'))
    t.join(20)
    assert not t.is_alive() and waiting
    with pytest.raises(L.Failed):
        pipe.write(b'x')

    assert L.whole(dribble(b'abcdefghij' * 1000))(7777) == (b'abcdefghij' * 1000)[:7777]
    assert L.whole(lambda n: b'')(10) == b''
