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
    # each holder, and the team itself when its public half is here (cMeta 0.48: K1)
    itself = ['example-team-key'] if hasattr(home.P, 'team_pair') else []
    assert sorted(h['key'].split(',')[0] for h in d['holders']) == sorted(['ana-key', 'ben-key'] + itself)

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


############################################################ how far a long step is (2026-12-11)

class Clock:
    """A clock that moves by `step` seconds each time it is read."""
    def __init__(self, step):
        self.t, self.step = 1000.0, step

    def __call__(self):
        self.t += self.step
        return self.t


class Console:
    """What a console is shown: the text written, as a list."""
    def __init__(self):
        self.parts = []

    def write(self, text):
        self.parts.append(text)

    def flush(self):
        pass

    def text(self):
        return ''.join(self.parts)


def test_progress_says_nothing_for_three_seconds_then_a_bar_with_eta():
    said, out = [], Console()
    p = L.Progress('unlocking', 1000 * 1000, said.append, bar = True, now = Clock(0.5), out = out)
    p.add(100 * 1000)                                    # 0.5 s after the start: nothing yet
    assert out.parts == [] and said == []
    for _ in range(9):
        p.add(100 * 1000)
    p.end()
    shown = out.text()
    assert shown.startswith('\runlocking [') and shown.endswith('\n') and said == []
    last = shown.rstrip('\n').split('\r')[-1]
    assert '100%' in last and '1.0 MB of 1.0 MB' in last and 'ETA 0s' in last and '#' * L.Progress.WIDTH in last
    assert any('ETA' in part and '%' in part for part in shown.split('\r')[1:-1])


def test_progress_in_a_log_is_a_line_every_ten_seconds_and_without_a_total_the_bytes():
    said, out = [], Console()
    p = L.Progress('sealing', 0, said.append, bar = False, now = Clock(1.0), out = out)
    for _ in range(25):
        p.add(1000 * 1000)
    p.end()
    assert out.parts == [] and len(said) == 2                    # at 10 and 20 s, never before 3 s
    assert all(s.startswith('sealing ') and 'MB/s' in s and '%' not in s for s in said)


def test_progress_of_a_short_step_says_nothing(home):
    said, out = [], Console()
    p = L.Progress('unlocking', 10, said.append, bar = True, now = Clock(0.01), out = out)
    p.add(10)
    p.end()
    assert out.parts == [] and said == []


def test_unlock_of_a_stream_shows_how_far_it_is(home):
    """A file locked as a stream does not know the size of its content (every archive of cx host archive): the
    unlock measures what it reads of the locked file, and its bar ends at 100%."""
    data = body(3 * PIECE + 12345)
    path, locked = locked_stream(home, data)
    locked.forget()
    out, said = Console(), []

    real = sys.stdout
    sys.stdout = out
    try:
        r = unlock(home, path, 'ben-key', to = path + '.bar', say = said.append, bar = True, now = Clock(1.0))
    finally:
        sys.stdout = real
    assert open(path + '.bar', 'rb').read() == data and r['bytes'] == len(data)
    shown = out.text()
    assert shown.count('\n') == 1, 'one file, one line: its bar, then its last word in the same place'
    parts = shown.rstrip('\n').split('\r')[1:]
    name = os.path.basename(path)
    bars = [x for x in parts if x.startswith('unlocking "%s" [' % name)]
    assert bars and all('ETA' in x for x in bars) and any('100%' in x for x in bars)
    assert parts[-1].startswith('unlocked "%s": %s (' % (name, path + '.bar'))


def test_the_steps_of_one_file_share_one_line():
    """Locking, then reading back: one line, its label naming the file, ended by the file's last word (2026-12-12,
    the owner: "1 file - 1 line with progress bar")."""
    said, out = [], Console()
    p = L.Progress('locking "a.zst"', 1000 * 1000, said.append, bar = True, now = Clock(0.5), out = out)
    for _ in range(10):
        p.add(100 * 1000)
    p.phase('reading back "a.zst.locked"', 1000 * 1000)
    for _ in range(10):
        p.add(100 * 1000)
    p.end('locked "a.zst": somewhere (1.0 MB, in 10s)')
    p.end()                                              # a second end (the finally of a lock) changes nothing
    shown = out.text()
    assert shown.count('\n') == 1 and shown.endswith('\n') and said == []
    assert '\rlocking "a.zst" [' in shown and '\rreading back "a.zst.locked" [' in shown
    assert shown.rstrip('\n').split('\r')[-1].rstrip() == 'locked "a.zst": somewhere (1.0 MB, in 10s)'


def test_the_last_word_of_a_short_file_is_its_one_line():
    said, out = [], Console()
    p = L.Progress('unlocking "b.locked"', 10, said.append, bar = True, now = Clock(0.01), out = out)
    p.add(10)
    p.end('unlocked "b.locked": here')
    assert out.text() == '\runlocked "b.locked": here\n' and said == []

    said, out = [], Console()
    p = L.Progress('unlocking "b.locked"', 10, said.append, bar = False, now = Clock(0.01), out = out)
    p.add(10)
    p.end('unlocked "b.locked": here')
    assert out.parts == [] and said == ['unlocked "b.locked": here'], 'in a log: the last word by say'


def plug_tasks(h):
    """This repository plugged into the home of the tests (once), so that cx finds lock-file and unlock-file."""
    if not getattr(h, 'tasks_plugged', False):
        code, out = h.cx('repo', 'plug', str(TASK.parents[1]))
        assert code == 0, out[-600:]
        h.tasks_plugged = True


def test_the_short_way_unlock_file(home):
    """cxt unlock-file <file> is lock-file <file> --action=unlock (the task unlock-file beside this one): with the
    repository plugged into the home of the tests, a file locked for ben opens through it, and a missing file is said."""
    plug_tasks(home)
    path = home.file(b'opened the short way\n' * 1000)
    code, out = home.cx('task', 'run', 'lock-file', path, '--key=ben-key', '-q')
    assert code == 0, out[-600:]
    code, out = home.cx('task', 'run', 'unlock-file', path + '.locked', '--identity=ben-key',
                        '--passphrase_file=' + home.phrase('ben-key'), '--to=' + path + '.short', '-q')
    assert code == 0, out[-600:]
    assert open(path + '.short', 'rb').read() == b'opened the short way\n' * 1000 and os.path.isfile(path + '.locked')
    code, out = home.cx('task', 'run', 'unlock-file', '-q')
    assert code != 0 and 'which file?' in out


def test_a_passphrase_typed_at_the_console_gets_three_tries_and_repeat_says_how_many(home, monkeypatch):
    """cMeta 0.48.1 (2026-12-15): a passphrase typed at the console that does not open the key is asked again,
    three times in all by default; --repeat says how many. The console is a stand-in. Skipped with an older engine."""
    typed, prompts = [], []

    def read(prompt = '', **more):
        prompts.append(prompt)
        if not typed:
            raise EOFError('nothing more was typed')
        return typed.pop(0)

    monkeypatch.setattr(home.cm.utils.sys, 'console_input', lambda: True)
    monkeypatch.setattr(home.cm.utils.sys, 'read_hidden', read)
    path = home.file(b'tries\n' * 100)
    locked = L.lock(home.cm, path, 'ana-key')['locked']

    typed[:] = ['a wrong made-up phrase', PHRASES['ana-key']]
    try:
        L.unlock(home.cm, locked, identity = 'ana-key', to = path + '.1', ask = True)
    except L.Failed as e:
        if len(prompts) == 1 and 'tries' not in str(e):
            pytest.skip('an engine that asks a passphrase once (before cMeta 0.48.1)')
        raise
    assert len(prompts) == 2 and open(path + '.1', 'rb').read() == b'tries\n' * 100

    prompts.clear()
    typed[:] = ['a wrong made-up phrase', PHRASES['ana-key']]
    with pytest.raises(L.Failed) as e:
        L.unlock(home.cm, locked, identity = 'ana-key', to = path + '.2', ask = True, repeat = 1)
    assert len(prompts) == 1 and not os.path.exists(path + '.2') and 'does not open' in str(e.value)

    prompts.clear()
    typed[:] = ['wrong'] * 4 + [PHRASES['ana-key']]
    made = L.unlock_many(home.cm, [locked], identity = 'ana-key', overwrite = True, ask = True, repeat = '5')
    assert len(prompts) == 5 and made['with'].startswith('ana-key')


############################################################ several files (2026-12-12)

def test_several_files_by_a_wildcard_locked_then_unlocked_by_their_names(home):
    """cxt lock-file <folder>/*.part.zst: every match locked, each one line with its name, the plain ones removed, a
    file the pattern does not match untouched. Then the names one after the other - what a shell of Linux or macOS
    hands on for *.locked - unlocked through unlock-file with one passphrase."""
    plug_tasks(home)
    texts = {'a.part.zst': b'one\n' * 1000, 'b.part.zst': b'two\n' * 2000, 'c.part.zst': b'three\n' * 3000}
    folder = os.path.dirname(home.file(texts['a.part.zst'], 'a.part.zst'))
    for n, t in texts.items():
        with open(os.path.join(folder, n), 'wb') as f:
            f.write(t)
    with open(os.path.join(folder, 'other.txt'), 'wb') as f:
        f.write(b'not matched')

    code, out = home.cx('task', 'run', 'lock-file', os.path.join(folder, '*.part.zst'), '--key=ben-key', '-q')
    assert code == 0, out[-800:]
    for n in texts:
        assert os.path.isfile(os.path.join(folder, n + '.locked')) and not os.path.exists(os.path.join(folder, n))
        assert ('locked "%s": %s' % (n, os.path.join(folder, n + '.locked'))) in out
    assert '3 plain ones are removed' in out and open(os.path.join(folder, 'other.txt'), 'rb').read() == b'not matched'

    # the same pattern again: the locked ones are left out, and nothing else matches
    code, out = home.cx('task', 'run', 'lock-file', os.path.join(folder, '*.part.zst*'), '--key=ben-key', '-q')
    assert code != 0 and 'matches no file that is not locked already' in out
    code, out = home.cx('task', 'run', 'lock-file', os.path.join(folder, '*.nothing'), '--key=ben-key', '-q')
    assert code != 0 and 'nothing matches' in out

    names = [os.path.join(folder, n + '.locked') for n in sorted(texts)]
    code, out = home.cx('task', 'run', 'unlock-file', *names, '--identity=ben-key', '--passphrase_file=' + home.phrase('ben-key'), '-q')
    assert code == 0, out[-800:]
    for n, t in texts.items():
        assert open(os.path.join(folder, n), 'rb').read() == t and ('unlocked "%s.locked": ' % n) in out
        assert os.path.isfile(os.path.join(folder, n + '.locked')), 'the locked files stay'

    # several names that are locked files and others, with no action: what to do is asked for
    code, out = home.cx('task', 'run', 'lock-file', names[0], os.path.join(folder, 'other.txt'), '-q')
    assert code != 0 and 'say what to do' in out


def test_unlock_many_checks_every_file_first_and_opens_the_key_once(home):
    a = L.lock(home.cm, home.file(b'A' * 5000, 'x.bin'), 'ben-key')['locked']
    b = L.lock(home.cm, home.file(b'B' * 5000, 'x.bin'), 'ben-key')['locked']
    c = L.lock(home.cm, home.file(b'C' * 5000, 'y.bin'), 'ana-key')['locked']
    plain = lambda p: p[:-len(L.EXTENSION)]

    calls, real = [], L.Engine.private_half

    def counted(self, *args, **kwargs):
        calls.append(1)
        return real(self, *args, **kwargs)

    L.Engine.private_half = counted
    try:
        # one of them is not locked for ben: refused before any passphrase is asked, nothing written
        with pytest.raises(L.Failed) as e:
            L.unlock_many(home.cm, [a, b, c], identity = 'ben-key', passphrase_file = home.phrase('ben-key'))
        assert 'no passphrase was asked' in str(e.value) and 'y.bin.locked' in str(e.value) and calls == []
        assert not os.path.exists(plain(a)) and not os.path.exists(plain(b))

        r = L.unlock_many(home.cm, [a, b], identity = 'ben-key', passphrase_file = home.phrase('ben-key'))
        assert len(calls) == 1, 'one passphrase for all of them'
        assert r['failed'] == [] and [x['unlocked'] for x in r['unlocked']] == [plain(a), plain(b)] and r['with'].startswith('ben-key,')
        assert open(plain(a), 'rb').read() == b'A' * 5000 and open(plain(b), 'rb').read() == b'B' * 5000

        # their outputs are there now: refused, before anything is asked, unless --overwrite
        with pytest.raises(L.Failed) as e:
            L.unlock_many(home.cm, [a, b], identity = 'ben-key', passphrase_file = home.phrase('ben-key'))
        assert 'is there already' in str(e.value) and len(calls) == 1
        r = L.unlock_many(home.cm, [a, b], identity = 'ben-key', passphrase_file = home.phrase('ben-key'), overwrite = True)
        assert len(calls) == 2 and len(r['unlocked']) == 2
    finally:
        L.Engine.private_half = real


def test_lock_many_checks_every_name_first(home):
    first = home.file(b'first', 'z.bin')
    there = home.file(b'second', 'same.bin')
    with open(there + L.EXTENSION, 'wb') as f:
        f.write(b'an output that is there')
    with pytest.raises(L.Failed) as e:
        L.lock_many(home.cm, [first, there], 'ana-key')
    assert 'is there already' in str(e.value) and 'nothing was locked' in str(e.value)
    assert os.path.isfile(first) and not os.path.exists(first + L.EXTENSION), 'refused before the first one'
    assert open(there + L.EXTENSION, 'rb').read() == b'an output that is there'

    # a folder q and a file q.tar would both be locked into q.tar.locked
    base = os.path.dirname(home.file(b'a tar', 'q.tar'))
    os.makedirs(os.path.join(base, 'q'))
    with open(os.path.join(base, 'q', 'in.txt'), 'wb') as f:
        f.write(b'in')
    with pytest.raises(L.Failed) as e:
        L.lock_many(home.cm, [os.path.join(base, 'q.tar'), os.path.join(base, 'q')], 'ana-key')
    assert 'two of them would be locked into' in str(e.value)
    assert os.path.isfile(os.path.join(base, 'q.tar')) and os.path.isdir(os.path.join(base, 'q'))

    r = L.lock_many(home.cm, [first, os.path.join(base, 'q')], 'ana-key')
    assert r['failed'] == [] and len(r['locked']) == 2 and r['holders'][0].startswith('ana-key,')
    assert os.path.isfile(first + L.EXTENSION) and os.path.isfile(os.path.join(base, 'q.tar.locked'))


############################################################ the keys and the default key (2026-12-12)

PURE = ('_alias', '_names', '_default_row', '_key_text', 'keys_listing', 'key_choices', 'choice_lines', 'pick_key')


def pure():
    """The functions of api_v1.py that need nothing but their arguments (that file needs the task category to be
    imported whole): the lines of cxt list-keys and the choice of --key alone, with no cMeta home."""
    import ast
    tree = ast.parse((TASK / 'api_v1.py').read_text(encoding = 'utf-8'))
    fn = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in PURE]
    assert sorted(n.name for n in fn) == sorted(PURE)
    space = {}
    exec(compile(ast.Module(body = fn, type_ignores = []), str(TASK / 'api_v1.py'), 'exec'), space)
    return space


def listing():
    return pure()['keys_listing']


KEYS = [{'name': 'ana-key,1111111111111111', 'kind': 'person', 'who': 'Ana', 'opens_for': ['ana-key,1111111111111111'], 'private_here': True},
        {'name': 'away-key,2222222222222222', 'kind': 'person', 'who': '', 'opens_for': ['away-key,2222222222222222'], 'private_here': False},
        {'name': 'a-team-key,3333333333333333', 'kind': 'team', 'who': 'A team', 'not_here': ['gone-key,4444444444444444'],
         'opens_for': ['ana-key,1111111111111111', 'away-key,2222222222222222']}]


def test_the_listing_says_the_default_key_then_one_line_per_key():
    lines = listing()(KEYS, 'ana-key,1111111111111111', 'the key protection_identity of the default config')
    assert lines[0].startswith('Protection keys registered in cMeta') and not any('cMeta info' in x for x in lines)
    assert lines[2] == 'Default key: ana-key,1111111111111111'
    assert 'said by the key protection_identity of the default config' in lines[3] and 'no --key' in lines[4]
    assert 'All keys (3):' in lines
    rows = [x for x in lines if x.startswith('* ')]
    assert rows == ['* ana-key,1111111111111111 : person "Ana" (private half here: it unlocks on this machine)  <- the default key',
                    '* away-key,2222222222222222 : person (public half only: a file can be locked for it here, and unlocked where its private half is)',
                    '* a-team-key,3333333333333333 : team "A team" (a file locked for it opens for: ana-key, away-key; '
                    'NOT for (their public half is not on this machine): gone-key,4444444444444444)']

    # the default key named by its alias, or by its UID, is found the same way
    for me in ('ana-key', '1111111111111111'):
        lines = listing()(KEYS, me, 'the variable CMETA_PROTECTION_IDENTITY')
        assert lines[2] == 'Default key: ana-key,1111111111111111' and lines[[x.startswith('* ana') for x in lines].index(True)].endswith('<- the default key')


def test_the_listing_says_how_to_define_a_default_key_and_what_is_wrong_with_one():
    lines = listing()(KEYS, '', '')
    assert lines[2] == 'Default key: not defined on this machine'
    assert '    cx protection.key identity ana-key,1111111111111111' in lines, 'the one key that unlocks here is named'
    assert '  (the same as: cx config set default --meta.protection_identity=<person key>)' in lines
    assert not any('<- the default key' in x for x in lines)

    two = KEYS + [{'name': 'ben-key,5555555555555555', 'kind': 'person', 'who': 'Ben', 'opens_for': ['ben-key,5555555555555555'], 'private_here': True}]
    assert '    cx protection.key identity <person key>' in listing()(two, '', '')

    assert any('NOT a key of this machine' in x for x in listing()(KEYS, 'nobody-key', 'cMeta'))
    assert any('private half is NOT here' in x for x in listing()(KEYS, 'away-key', 'cMeta'))
    assert any('NOT a person' in x for x in listing()(KEYS, 'a-team-key', 'cMeta'))

    lines = listing()([], '', '')
    assert lines[-1].startswith('No key on this machine: cx protection.key person') and '    cx protection.key identity <person key>' in lines


def test_cxt_list_keys_and_a_lock_with_no_key_is_for_the_default_key(home):
    """cxt list-keys (the task beside this one) lists the keys of the home of the tests under its default key (ana,
    made with --default); a lock with no --key is for that key, or for --identity when it is given."""
    plug_tasks(home)
    code, out = home.cx('task', 'run', 'list-keys')
    assert code == 0, out[-800:]
    assert 'Protection keys registered in cMeta' in out and 'Default key: ana-key,' in out and 'All keys (5):' in out
    assert 'TASK: lock-file' not in out, 'no second header: lock-file is asked quietly'
    listed = out[out.index('Protection keys registered'):]
    assert 'cMeta info' not in listed
    assert '"Ana (made up)" (private half here: it unlocks on this machine)  <- the default key' in listed
    assert 'team "An example team" (a file locked for it opens for: ana-key, ben-key' in listed
    code, out = home.cx('task', 'run', 'list-keys', 'a-file')
    assert code != 0 and 'takes no file' in out

    path = home.file(b'locked for the default key\n' * 100)
    code, out = home.cx('task', 'run', 'lock-file', path)
    assert code == 0, out[-800:]
    assert 'WARNING: the key ana-key,' in out and 'is used by default' in out and '--key alone lists the keys' in out
    assert 'cMeta info' not in out and 'cMeta warning' not in out
    assert description(path + '.locked')[0]['for']['key'].startswith('ana-key,')

    path = home.file(b'locked for the one named by --identity\n' * 100)
    code, out = home.cx('task', 'run', 'lock-file', path, '--identity=ben-key', '-q')
    assert code == 0, out[-800:]
    assert description(path + '.locked')[0]['for']['key'].startswith('ben-key')

    # a key that is named still wins
    path = home.file(b'locked for the team\n' * 100)
    code, out = home.cx('task', 'run', 'lock-file', path, '--key=example-team-key', '-q')
    assert code == 0, out[-800:]
    assert description(path + '.locked')[0]['for']['key'].startswith('example-team-key')


def test_key_alone_offers_the_default_key_as_0_then_the_others_sorted():
    """--key with no value: 0) the default key, when there is one, then the keys a file can be locked for, sorted by
    name, each as list-keys says it; a key nothing can be locked for is not offered."""
    f = pure()
    keys = KEYS + [{'name': 'Ben-key,5555555555555555', 'kind': 'person', 'who': 'Ben', 'opens_for': ['Ben-key,5555555555555555'], 'private_here': True},
                   {'name': 'no-public-key,6666666666666666', 'kind': 'person', 'who': '', 'opens_for': [], 'private_here': False}]
    choices = f['key_choices'](keys, 'away-key')
    assert [(n, k['name'].split(',')[0]) for n, k in choices] == [(0, 'away-key'), (1, 'a-team-key'), (2, 'ana-key'), (3, 'Ben-key')]
    lines = f['choice_lines'](keys, choices)
    assert lines[0] == 'Which key should it be locked for?'
    assert lines[2] == '  0) away-key,2222222222222222 : person (public half only: a file can be locked for it here, and unlocked where its private half is)  <- the default key'
    assert lines[3].startswith('  1) a-team-key,3333333333333333 : team "A team" (a file locked for it opens for: ana-key, away-key;')
    assert not any('no-public-key' in x for x in lines)

    # no default key: the list begins at 1
    assert [n for n, _ in f['key_choices'](keys, '')] == [1, 2, 3, 4]


def test_key_alone_takes_enter_a_number_or_a_name_and_asks_again_otherwise():
    f = pure()
    choices = f['key_choices'](KEYS, 'ana-key,1111111111111111')

    def run(*typed):
        said, prompts, it = [], [], iter(typed)

        def ask(prompt):
            prompts.append(prompt)
            try:
                return next(it)
            except StopIteration:
                raise EOFError
        return f['pick_key'](KEYS, choices, ask, said.append), said, prompts

    (name, error), said, prompts = run('')
    assert (name, error) == ('ana-key,1111111111111111', '') and prompts == ['Select a key [0]: '], 'Enter takes 0, the default key'
    assert said[0] == 'Which key should it be locked for?'
    assert run('2')[0] == ('away-key,2222222222222222', '')
    assert run('a-team-key')[0] == ('a-team-key,3333333333333333', ''), 'a key by its alias'
    (name, error), said, prompts = run('9', 'nobody', ' 1 ')
    assert name == 'a-team-key,3333333333333333' and len(prompts) == 3
    assert said[-2:] == ['  "9" is not one of them: a number from the list (Enter for 0), or a key\'s name',
                         '  "nobody" is not one of them: a number from the list (Enter for 0), or a key\'s name']
    (name, error), said, prompts = run('7')
    assert name == '' and 'the input ended' in error and 'nothing was locked' in error

    # no default key: Enter chooses nothing, the prompt says the numbers
    none = f['key_choices'](KEYS, '')
    said, typed = [], iter(['', '1'])
    assert f['pick_key'](KEYS, none, lambda p: (said.append(p), next(typed))[1], said.append) == ('a-team-key,3333333333333333', '')
    assert 'Select a key [1-3]: ' in said and any('"" is not one of them' in x for x in said)
    assert f['pick_key'](KEYS, [], lambda p: '', said.append)[1].startswith('no key on this machine')


def test_key_alone_without_a_console_is_refused_with_the_choices(home):
    plug_tasks(home)
    path = home.file(b'never locked: no key was chosen\n' * 100)
    code, out = home.cx('task', 'run', 'lock-file', path, '--key')
    assert code != 0 and '--key with no value asks at a console' in out, out[-800:]
    assert '  0) ana-key,' in out and '<- the default key' in out and '  1) away-key,' in out
    assert os.path.isfile(path) and not os.path.exists(path + '.locked')


############################################################ a key renamed since its name was written (2026-12-13)

def test_keys_named_finds_a_renamed_key_by_the_uid_its_old_name_carries():
    rows = [{'name': 'new-name,0123456789abcdef', 'kind': 'person'}, {'name': 'a-team,fedcba9876543210', 'kind': 'team'}]
    assert [k['name'] for k in L.keys_named(rows, 'new-name')] == ['new-name,0123456789abcdef']
    assert [k['name'] for k in L.keys_named(rows, 'old-name,0123456789abcdef')] == ['new-name,0123456789abcdef']
    assert [k['name'] for k in L.keys_named(rows, 'old-team,FEDCBA9876543210')] == ['a-team,fedcba9876543210']
    assert L.keys_named(rows, 'old-name') == [], 'a name without a UID is never matched by a UID'
    assert L.keys_named(rows, 'old-name,0123456789abcdee') == [], 'another UID is another key'
    assert L.keys_named(rows, 'old-name,not-a-uid') == []
    assert L.keys_named(rows, 'old-name,0123456789abcdef', 'team') == [], 'the kind asked for still counts'


def test_a_renamed_key_still_locks_opens_and_says_who_i_am(home):
    """cx protection.key rename keeps a key's UID. A name written before - in --key or a host's protect:, in
    --identity, in the identity of the default config - still names that key, and files locked before still open."""
    phrase = os.path.join(home.files, 'dora-key.phrase')
    with open(phrase, 'w', encoding = 'utf-8', newline = '\n') as f:
        f.write('a made-up phrase for dora\n')
    code, out = home.cx('protection.key', 'person', 'dora-key', '--who=Dora (made up)', '--passphrase_file=' + phrase)
    assert code == 0, out
    old = [k['name'] for k in L.Engine(home.cm).keys()[0] if k['name'].startswith('dora-key,')][0]

    before = home.file(b'locked before the rename\n' * 100)
    L.lock(home.cm, before, old)

    code, out = home.cx('protection.key', 'rename', 'dora-key', 'dora-renamed')
    assert code == 0, out
    new = [k['name'] for k in L.Engine(home.cm).keys()[0] if k['name'].startswith('dora-renamed,')][0]
    assert L.uid_of(new) == L.uid_of(old) and new != old

    # the old name in --identity opens the file locked before, and in --key locks for the key of today
    r = L.unlock(home.cm, before + '.locked', identity = old, to = before + '.1', passphrase_file = phrase)
    assert open(before + '.1', 'rb').read() == b'locked before the rename\n' * 100
    after = home.file(b'locked after the rename, by the old name\n' * 100)
    L.lock(home.cm, after, old)
    assert description(after + '.locked')[0]['for']['key'] == new

    # the old alias alone names nothing
    with pytest.raises(L.Failed):
        L.lock(home.cm, home.file(b'never locked\n'), 'dora-key')

    # the identity said before the rename is the key of today, from the code and from the command line
    plug_tasks(home)
    code, out = home.cx('config', 'set', 'default', '--meta.protection_identity=' + old)
    assert code == 0, out[-600:]
    try:
        assert L.Engine(home.cm).keys()[1] == new
        L.unlock(home.cm, after + '.locked', to = after + '.1', passphrase_file = phrase)
        assert open(after + '.1', 'rb').read() == b'locked after the rename, by the old name\n' * 100
        code, out = home.cx('task', 'run', 'lock-file', before + '.locked', '--action=unlock', '--to=' + before + '.2',
                            '--passphrase_file=' + phrase, '-q')
        assert code == 0, out[-800:]
        assert open(before + '.2', 'rb').read() == b'locked before the rename\n' * 100
        code, out = home.cx('task', 'run', 'list-keys')
        assert code == 0 and ('Default key: ' + new) in out, out[-800:]
    finally:
        code, out = home.cx('protection.key', 'identity', 'ana-key')
        assert code == 0, out


############################################################ a team's own public half (cMeta 0.48: K1)

def needs_team_pair(home):
    if not hasattr(home.P, 'team_pair') or not hasattr(home.P, 'reader_key'):
        pytest.skip('this engine has no team\'s pair (cMeta 0.48 or newer)')


def person(home, name, phrase):
    p = os.path.join(home.files, name + '.phrase')
    with open(p, 'w', encoding = 'utf-8', newline = '\n') as f:
        f.write(phrase + '\n')
    code, out = home.cx('protection.key', 'person', name, '--who=%s (made up)' % name, '--passphrase_file=' + p)
    assert code == 0, out
    return p


def test_a_team_with_its_public_half_is_sealed_for_itself_too_and_a_holder_given_the_key_later_opens_it(home):
    """A team made by cMeta 0.48 keeps its public half: lock-file seals the file for the team itself, beside each
    holder. A person given the team's key AFTER the file was locked opens it (with the holders' boxes alone they
    could not); the holders still open it through their own boxes, as lock-file 0.89 does."""
    needs_team_pair(home)
    eli = person(home, 'eli-key', 'a made-up phrase for eli')
    code, out = home.cx('protection.key', 'team', 'later-team-key', '--holders+=ana-key', '--team=A team that grows',
                        '--out=' + os.path.join(home.files, 'later.vault'))
    assert code == 0, out

    plain = home.file()
    r = L.lock(home.cm, plain, 'later-team-key')
    d, _ = description(r['locked'])
    assert [h['key'].split(',')[0] for h in d['holders']] == ['ana-key', 'later-team-key'], d['holders']
    assert d['holders'][1]['kind'] == 'team' and d['holders'][1]['who'] == 'A team that grows' and 'kind' not in d['holders'][0]
    assert [k.split(',')[0] for k in r['holders']] == ['ana-key'] and r['for_team_itself'].startswith('later-team-key,')

    # eli is given the team's key only now, by ana
    code, out = home.cx('protection.key', 'give', 'later-team-key', 'eli-key', '--identity=ana-key', '--passphrase_file=' + home.phrase('ana-key'))
    assert code == 0, out
    s = L.describe(home.cm, r['locked'])
    assert any(x.startswith('eli-key,') and '(through later-team-key,' in x for x in s['opens_here_with']), s['opens_here_with']

    made = r['locked'] + '.eli'
    out = L.unlock(home.cm, r['locked'], identity = 'eli-key', to = made, passphrase_file = eli)
    assert open(made, 'rb').read() == TEXT and out['with'].startswith('eli-key,') and out['through'].startswith('later-team-key,')

    # ana opens it with her own box, as before (no team key opened)
    made = r['locked'] + '.ana'
    out = unlock(home, r['locked'], 'ana-key', to = made)
    assert open(made, 'rb').read() == TEXT and out['through'] == ''

    # a wrong passphrase of eli opens nothing, and leaves nothing
    with pytest.raises(L.Failed):
        L.unlock(home.cm, r['locked'], identity = 'eli-key', to = r['locked'] + '.never',
                 passphrase_file = home.phrase('eli-key', 'not the phrase of eli'))
    assert not os.path.exists(r['locked'] + '.never')

    # ben holds no copy of this team: refused before a passphrase is asked, by name
    with pytest.raises(L.Failed) as e:
        L.Opener(home.cm, 'ben-key').holds(d)
    assert 'not locked for ben-key' in str(e.value) and 'later-team-key' in str(e.value)


def test_a_machine_with_only_the_teams_public_half_locks_for_it(home, tmp_path):
    """A VM that holds nothing secret: only the public half of a team (cx protection.key team <team> --public=<half>),
    no holder's key. lock-file 0.89 refused there ("nobody could open it"); now the file is sealed for the team, and
    any holder opens it on the machine where the team's key is - found by the fingerprint of the half, since the
    VM recorded the team under another UID."""
    needs_team_pair(home)
    team = [k for k in L.Engine(home.cm).keys()[0] if k['name'].startswith('example-team-key,')][0]
    assert team.get('public'), 'a team made by cMeta 0.48 has its public half'

    first = os.environ.get('CMETA_HOME')
    vm = Home(tmp_path / 'vm')
    try:
        code, out = vm.cx('protection.key', 'team', 'backups-team', '--public=' + team['public'], '--team=The backups (only the half here)')
        assert code == 0, out
        rows = L.Engine(vm.cm).keys()[0]
        assert [k['kind'] for k in rows] == ['team'] and not rows[0].get('holders')
        plain = vm.file()
        r = L.lock(vm.cm, plain, 'backups-team')
        assert r['holders'] == [] and r['for_team_itself'].startswith('backups-team,') and not os.path.exists(plain)
        locked = r['locked']
    finally:
        os.environ['CMETA_HOME'] = first

    made = locked + '.ben'
    out = unlock(home, locked, 'ben-key', to = made)
    assert open(made, 'rb').read() == TEXT and out['through'].startswith('example-team-key,')

    # a person of this machine who holds no copy of that team is refused, by name, and nothing is made
    fay = person(home, 'fay-key', 'a made-up phrase for fay')
    with pytest.raises(L.Failed) as e:
        L.unlock(home.cm, locked, identity = 'fay-key', to = locked + '.never', passphrase_file = fay)
    assert 'not locked for fay-key' in str(e.value) and not os.path.exists(locked + '.never')


def test_a_file_sealed_by_the_engine_for_a_team_opens_with_lock_file(home):
    """`cx protection encode <file> --for=<team>` (cMeta 0.48) writes the form lock-file writes, sealed for the
    team's own public half: a holder opens it with lock-file (0.89 refused it by name)."""
    needs_team_pair(home)
    plain = home.file(b'sealed by the engine for a team\n' * 300, name = 'engine-note.txt')
    sealed = plain + '.fpk'
    code, out = home.cx('protection', 'encode', plain, sealed, '--for=example-team-key')
    assert code == 0, out
    d, _ = description(sealed)
    assert [h.get('kind') for h in d['holders']] == ['team'], d['holders']

    made = plain + '.back'
    out = unlock(home, sealed, 'ben-key', to = made)
    assert open(made, 'rb').read() == b'sealed by the engine for a team\n' * 300 and out['through'].startswith('example-team-key,')


def test_the_listing_says_a_team_sealed_for_itself():
    keys = [{'name': 'ana-key,1111111111111111', 'kind': 'person', 'who': 'Ana', 'opens_for': ['ana-key,1111111111111111'], 'private_here': True},
            {'name': 'crew-key,2222222222222222', 'kind': 'team', 'who': 'A crew', 'opens_for': ['ana-key,1111111111111111'],
             'not_here': [], 'itself': True}]
    rows = [x for x in listing()(keys, 'ana-key,1111111111111111', 'the default config') if x.startswith('* crew-key')]
    assert rows == ['* crew-key,2222222222222222 : team "A crew" (a file locked for it opens for: ana-key; and for the team itself '
                    '(its public half is here): a holder given its key later opens it too)'], rows


############################################################ the default key to lock for (2026-12-14)

LOCK_FOR = 'the key protection_lock_for of the default config'
IDENTITY = 'the key protection_identity of the default config'


def needs_lock_for(home):
    r = home.cm.access({'category': L.KEYS, 'command': 'lock_for', 'con': False})
    if not isinstance(r, dict) or r.get('return', 1) > 0:
        pytest.skip('this engine has no key to lock for (cx protection.key lock_for: a cMeta newer than 0.48.0)')


def key_name(home, alias):
    return [k['name'] for k in L.Engine(home.cm).keys()[0] if k['name'].startswith(alias + ',')][0]


def test_the_listing_says_the_default_key_to_lock_for():
    f = pure()
    keys = [{'name': 'ana-key,1111111111111111', 'kind': 'person', 'who': 'Ana', 'opens_for': ['ana-key,1111111111111111'], 'private_here': True},
            {'name': 'away-key,2222222222222222', 'kind': 'person', 'who': '', 'opens_for': ['away-key,2222222222222222'], 'private_here': False},
            {'name': 'crew-key,3333333333333333', 'kind': 'team', 'who': 'A crew', 'opens_for': ['ana-key,1111111111111111'],
             'not_here': [], 'itself': True},
            {'name': 'old-crew,5555555555555555', 'kind': 'team', 'who': 'Another crew', 'opens_for': ['ana-key,1111111111111111'],
             'not_here': [], 'itself': False}]
    me, crew = 'ana-key,1111111111111111', 'crew-key,3333333333333333'

    # none said: the lines of before
    assert f['keys_listing'](keys, me, IDENTITY) == f['keys_listing'](keys, me, IDENTITY, '', '')
    assert not any('to lock for' in x for x in f['keys_listing'](keys, me, IDENTITY))

    lines = f['keys_listing'](keys, me, IDENTITY, crew, LOCK_FOR)
    assert lines[2] == 'Default key: ' + me and lines[4] == '  cxt unlock-file opens with it (a lock with no --key is for the default key to lock for, below)'
    i = lines.index('Default key to lock for: ' + crew)
    assert lines[i + 1:i + 4] == ['  said by %s:' % LOCK_FOR, '  cxt lock-file and cx protection encode lock for it when no --key is given',
                                  '  another one: cx protection.key lock_for <key>; none (lock for who I am): cx protection.key lock_for --unset']
    rows = [x for x in lines if x.startswith('* ')]
    assert rows[0].endswith('  <- the default key') and rows[2].endswith('  <- the default key to lock for'), rows
    assert not rows[1].endswith('key') and not rows[3].endswith('for'), rows

    # a name said before a rename: found by the UID it carries; an alias alone that another key took is that other key
    lines = f['keys_listing'](keys, me, IDENTITY, 'old-crew,3333333333333333', LOCK_FOR)
    assert 'Default key to lock for: ' + crew in lines and [x for x in lines if x.startswith('* ')][2].endswith('<- the default key to lock for')
    assert f['_default_row'](keys, 'old-crew,3333333333333333')['name'] == crew
    assert f['_default_row'](keys, 'old-crew')['name'] == 'old-crew,5555555555555555'

    # gone: said, marked nowhere, nothing else taken in its place
    lines = f['keys_listing'](keys, me, IDENTITY, 'gone-key,4444444444444444', LOCK_FOR)
    assert 'Default key to lock for: gone-key,4444444444444444' in lines
    assert '  NOT a key of this machine: a lock with no --key is refused - nothing is locked for another key instead' in lines
    assert not any(x.endswith('<- the default key to lock for') for x in lines)

    # a team without its public half here, a person whose private half is elsewhere, the same key as who I am
    assert any(x.startswith('  no public half of this team is here: cxt lock-file locks for its holders') and 'old-crew,5555555555555555' in x
               for x in f['keys_listing'](keys, me, IDENTITY, 'old-crew,5555555555555555', LOCK_FOR))
    assert '  its private half is NOT here: a file locked for it does not unlock on this machine' in f['keys_listing'](keys, me, IDENTITY, 'away-key', LOCK_FOR)
    lines = f['keys_listing'](keys, me, IDENTITY, me, LOCK_FOR)
    assert [x for x in lines if x.startswith('* ')][0].endswith('  <- the default key, and the default key to lock for')

    # --key alone: 0 is what a lock with no --key takes - the key to lock for, also by a name of before
    for said in (crew, 'old-crew,3333333333333333'):
        assert f['key_choices'](keys, said)[0] == (0, keys[2])
    assert [n for n, _ in f['key_choices'](keys, 'gone-key,4444444444444444')] == [1, 2, 3, 4], 'a key that is gone is not replaced by another'


def test_a_lock_with_no_key_is_for_the_key_to_lock_for(home):
    """cx protection.key lock_for <team>: a lock with no --key is for the team (its holders and the team itself), and
    the warning says it is the key to lock for; --identity, then --key on the command come first; list-keys and
    --key alone say it; removed, a lock is for who I am again."""
    needs_lock_for(home)
    needs_team_pair(home)
    plug_tasks(home)
    team, ana = key_name(home, 'example-team-key'), key_name(home, 'ana-key')
    code, out = home.cx('protection.key', 'lock_for', 'example-team-key')
    assert code == 0, out
    try:
        path = home.file(b'locked for the key to lock for\n' * 100)
        code, out = home.cx('task', 'run', 'lock-file', path)
        assert code == 0, out[-800:]
        assert ('WARNING: the key %s is used by default (the key to lock for on this machine, said by %s): --key=<key> locks for '
                'another one, --key alone lists the keys to choose from' % (team, LOCK_FOR)) in out, out[-800:]
        assert 'and for the team %s itself' % team in out
        d = description(path + '.locked')[0]
        assert d['for']['key'] == team and [h['key'].split(',')[0] for h in d['holders']] == ['ana-key', 'ben-key', 'example-team-key']
        made = path + '.ben'
        assert unlock(home, path + '.locked', 'ben-key', to = made)['with'].startswith('ben-key,') and open(made, 'rb').read() == b'locked for the key to lock for\n' * 100

        # the answer to code names the key taken and what said it
        r = CMeta(home = home.path).access({'category': 'task', 'command': 'run', 'arg1': 'lock-file', 'target': home.file(b'from code\n'),
                                            'con': False, 'quiet': True})
        assert r['return'] == 0 and r['default_key'] == team and r['default_key_from'] == LOCK_FOR and r['for']['key'] == team, r

        # --identity on the command comes first, and --key
        for words, whose in ((['--identity=ben-key'], 'ben-key'), (['--key=away-key'], 'away-key')):
            path = home.file(b'named on the command\n' * 100)
            code, out = home.cx('task', 'run', 'lock-file', path, *words, '-q')
            assert code == 0, out[-800:]
            assert description(path + '.locked')[0]['for']['key'].startswith(whose + ','), words

        code, out = home.cx('task', 'run', 'list-keys')
        assert code == 0 and 'Default key: ' + ana in out and 'Default key to lock for: ' + team in out, out[-1200:]
        assert '<- the default key to lock for' in out and 'cMeta info' not in out[out.index('Protection keys'):]

        path = home.file(b'never locked: no key was chosen\n' * 10)
        code, out = home.cx('task', 'run', 'lock-file', path, '--key')
        assert code != 0 and '  0) %s' % team in out and not os.path.exists(path + '.locked'), out[-800:]
    finally:
        code, out = home.cx('protection.key', 'lock_for', '--unset')
        assert code == 0, out

    # removed: who I am again, as before
    path = home.file(b'locked for who I am again\n' * 100)
    code, out = home.cx('task', 'run', 'lock-file', path)
    assert code == 0 and 'WARNING: the key %s is used by default (who I am on this machine, said by %s)' % (ana, IDENTITY) in out, out[-800:]
    assert description(path + '.locked')[0]['for']['key'] == ana
    code, out = home.cx('task', 'run', 'list-keys')
    assert code == 0 and 'Default key to lock for' not in out and '<- the default key to lock for' not in out, out[-800:]


def test_a_renamed_key_to_lock_for_still_locks_and_a_key_that_is_gone_locks_nothing(home):
    """Names change, UIDs stay: the key to lock for, renamed since, is found by its UID - not the key that took its
    old alias. Removed, a lock with no --key is refused and nothing is locked, for who I am neither."""
    needs_lock_for(home)
    plug_tasks(home)
    gil = person(home, 'gil-key', 'a made-up phrase for gil')
    code, out = home.cx('protection.key', 'lock_for', 'gil-key')
    assert code == 0, out
    old = key_name(home, 'gil-key')
    try:
        code, out = home.cx('protection.key', 'rename', 'gil-key', 'gil-renamed')
        assert code == 0, out
        new = key_name(home, 'gil-renamed')
        code, out = home.cx('protection.key', 'person', 'gil-key', '--who=Another gil (made up)', '--no_passphrase')
        assert code == 0, out
        assert key_name(home, 'gil-key') != old

        path = home.file(b'locked for the renamed key\n' * 100)
        code, out = home.cx('task', 'run', 'lock-file', path)
        assert code == 0 and 'WARNING: the key %s is used by default (the key to lock for' % new in out, out[-800:]
        assert description(path + '.locked')[0]['for']['key'] == new
        out = L.unlock(home.cm, path + '.locked', identity = 'gil-renamed', to = path + '.back', passphrase_file = gil)
        assert open(path + '.back', 'rb').read() == b'locked for the renamed key\n' * 100
        code, out = home.cx('task', 'run', 'list-keys')
        assert code == 0 and 'Default key to lock for: ' + new in out, out[-800:]

        # the key removed: refused by name, the plain file stays, nothing locked for anyone
        code, out = home.cx('protection.key', 'rm', 'gil-renamed', '--force')
        assert code == 0, out
        path = home.file(b'never locked: the key to lock for is gone\n' * 10)
        code, out = home.cx('task', 'run', 'lock-file', path)
        assert code != 0 and 'the default key to lock for, %s (said by %s), is not one key of this machine: nothing was locked' % (old, LOCK_FOR) in out, out[-800:]
        assert 'cx protection.key lock_for --unset' in out and 'WARNING' not in out and os.path.isfile(path) and not os.path.exists(path + '.locked')
        code, out = home.cx('task', 'run', 'list-keys')
        assert code == 0 and 'Default key to lock for: ' + old in out and 'NOT a key of this machine: a lock with no --key is refused' in out, out[-800:]
    finally:
        code, out = home.cx('protection.key', 'lock_for', '--unset')
        assert code == 0, out


def test_a_team_to_lock_for_without_its_public_half_is_locked_for_its_holders(home):
    """A team's key of before (no public half): lock-file locks for its holders, as with --key=<that team>."""
    needs_lock_for(home)
    plug_tasks(home)
    code, out = home.cx('protection.key', 'team', 'older-team-key', '--holders+=ana-key', '--holders+=ben-key', '--team=A team of before',
                        '--out=' + os.path.join(home.files, 'older.vault'))
    assert code == 0, out
    path = os.path.join([k['path'] for k in L.Engine(home.cm).keys()[0] if k['name'].startswith('older-team-key,')][0], '_desc.yaml')
    import yaml
    with open(path, encoding = 'utf-8') as f:
        d = yaml.safe_load(f)
    d.pop('public', None)
    d.pop('public_fingerprint', None)
    with open(path, 'w', encoding = 'utf-8', newline = '\n') as f:
        yaml.safe_dump(d, f, sort_keys = False)

    code, out = home.cx('protection.key', 'lock_for', 'older-team-key')
    assert code == 0 and 'the task lock-file locks for its holders' in out, out
    try:
        team = key_name(home, 'older-team-key')
        plain = home.file(b'locked for the holders of a team of before\n' * 100)
        code, out = home.cx('task', 'run', 'lock-file', plain)
        assert code == 0 and 'WARNING: the key %s is used by default (the key to lock for' % team in out, out[-800:]
        assert 'itself' not in out
        d = description(plain + '.locked')[0]
        assert d['for']['key'] == team and [h['key'].split(',')[0] for h in d['holders']] == ['ana-key', 'ben-key']
        assert not any(h.get('kind') == 'team' for h in d['holders'])
        code, out = home.cx('task', 'run', 'list-keys')
        assert code == 0 and 'no public half of this team is here: cxt lock-file locks for its holders' in out, out[-800:]
    finally:
        code, out = home.cx('protection.key', 'lock_for', '--unset')
        assert code == 0, out


############################################################ check: opens in memory, writes nothing (2027-01-01)

def test_a_check_opens_in_memory_and_writes_nothing(home):
    """--action=check: a sealed secret (a disk's recovery key) proven to open with one's own key without a plain copy -
    the content is read to its end and dropped; only whether it opens and its size come back."""
    secret = b'made-up-recovery-key-for-a-test\n' * 3
    plain = home.file(secret)
    locked = L.lock(home.cm, plain, 'ana-key')['locked']
    folder = os.path.dirname(locked)
    before = sorted(os.listdir(folder))

    r = L.check(home.cm, locked, identity = 'ana-key', passphrase_file = home.phrase('ana-key'))
    assert r['opens'] is True and r['bytes'] == len(secret) and r['with'].startswith('ana-key,') and r['kind'] == 'file'
    assert sorted(os.listdir(folder)) == before, 'nothing is written beside it'
    assert secret not in repr(r).encode() and b'made-up-recovery-key' not in repr(r).encode()

    with pytest.raises(L.Failed) as e:
        L.check(home.cm, locked, identity = 'ana-key', passphrase_file = home.phrase('ana-key', 'not the passphrase'))
    assert 'does not open here' in str(e.value)

    raw = bytearray(open(locked, 'rb').read())
    for at in (len(raw) - 5, description(locked)[1] + 60):
        changed = bytearray(raw)
        changed[at] ^= 1
        bad = os.path.join(folder, 'changed.locked')
        open(bad, 'wb').write(changed)
        with pytest.raises(L.Failed) as e:
            L.check(home.cm, bad, identity = 'ana-key', passphrase_file = home.phrase('ana-key'))
        assert 'does not open' in str(e.value)
    os.remove(os.path.join(folder, 'changed.locked'))
    assert sorted(os.listdir(folder)) == before


def test_a_check_of_a_stream_and_of_several_files_with_one_passphrase(home):
    data = body(2 * PIECE + 777)
    path, locked = locked_stream(home, data)
    locked.forget()
    said = []
    r = L.check(home.cm, path, identity = 'ben-key', passphrase_file = home.phrase('ben-key'), say = said.append)
    assert r['bytes'] == len(data) and r['opens'] and said[-1].startswith('checked "%s": it opens with ben-key,' % os.path.basename(path))

    other = L.lock(home.cm, home.file(b'another made-up secret\n'), 'ben-key')['locked']
    m = L.check_many(home.cm, [path, other], identity = 'ben-key', passphrase_file = home.phrase('ben-key'))
    assert [x['bytes'] for x in m['checked']] == [len(data), len(b'another made-up secret\n')] and m['failed'] == []

    with pytest.raises(L.Failed) as e:
        L.check_many(home.cm, [path, other + '.missing'], identity = 'ben-key', passphrase_file = home.phrase('ben-key'))
    assert 'no passphrase was asked' in str(e.value)


def test_the_task_checks_and_refuses_to(home):
    plug_tasks(home)
    path = home.file(b'checked the long way\n' * 100)
    code, out = home.cx('task', 'run', 'lock-file', path, '--key=ben-key', '-q')
    assert code == 0, out[-600:]
    folder = os.path.dirname(path)
    before = sorted(os.listdir(folder))
    code, out = home.cx('task', 'run', 'lock-file', path + '.locked', '--action=check', '--identity=ben-key',
                        '--passphrase_file=' + home.phrase('ben-key'))
    assert code == 0, out[-600:]
    assert 'it opens with ben-key,' in out and 'checked the long way' not in out and sorted(os.listdir(folder)) == before
    code, out = home.cx('task', 'run', 'lock-file', path + '.locked', '--action=check', '--to=' + path + '.x', '-q')
    assert code != 0 and 'writes nothing' in out and not os.path.exists(path + '.x')
