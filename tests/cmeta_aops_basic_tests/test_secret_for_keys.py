"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

A token kept sealed FOR keys (cx secret store <alias> --for=<key> --for+=<key>), in a sandbox home with a throwaway
vault and throwaway keys (never a real secret):

- store --for keeps the value in files/token.fpk, sealed by the engine for the keys named, and NO plain file; the
  keys are kept in _desc.yaml (token.for, as alias,UID) and a renewed value (--force) is sealed for them again;
- a plain token of before is taken in by --for without --force and removed only after the sealed file was written
  and proven to open with this machine's own key; when that proof fails nothing changed;
- keys that do not open here without a passphrase: said, with what was and was not proven; a person at a terminal
  is asked the passphrase the engine's own way, a run without a terminal is refused and its command never starts;
- every reader goes through the one function that opens the sealed form: run, call, check (never a file whose
  mode is wrong), show and ls say "sealed for N key(s)";
- --for alone is the default key of this machine (the key to lock for, else who I am); --plain is the way back;
- an engine that does not open such a value in its own process is refused in so many words, for --for and for
  reading, and what a file sealed for keys says of itself is still read.

Most tests need an engine with "cx protection open" (cMeta after 0.48.1) and a libsodium: skipped without them.
"""

import hashlib
import importlib.util
import json
import os
import pathlib
import stat
import struct
import sys

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SECRET = 'secret,9d63451ea1f14010'
KEYS = 'protection.key,26da69567c10456c'
PROTECTION = 'protection,f879b85c86694178'
MAGIC = b'CMLOCK1\n'

VALUE, RENEWED = 'a made-up value of a test 3f9c-77aa', 'a made-up value after its renewal 51d0'
PLAIN_VALUE = 'plain-value-for-a-test-of-keys'
PHRASE = 'a made-up phrase for ana'
CLEAN = ('CMETA_HOME', 'CMETA_HOME2', 'VIRTUAL_ENV', 'CONDA_PREFIX', 'CMETA_PROTECTION_KEY', 'CMETA_PROTECTION_IDENTITY',
         'CMETA_PROTECTION_PASSPHRASE', 'CMETA_PROTECT_PROVIDER')


def _module():
    spec = importlib.util.spec_from_file_location('secret_api_v1_for_keys_under_test', REPO_ROOT / 'category' / 'secret' / 'api' / 'v1.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


v1 = _module()


class _TTY:
    """A stdin that says a person is there (the prompts themselves are answered by the test)."""

    def isatty(self):
        return True

    def readline(self):
        return '\n'


def answers(monkeypatch, *typed):
    """A person at a terminal who types these answers, one per prompt; returns the prompts seen."""
    seen = []
    queue = list(typed)

    def fake(prompt='', *args, **kwargs):
        seen.append(prompt)
        assert queue, f'one prompt too many: {prompt}'
        return queue.pop(0)

    monkeypatch.setattr(sys, 'stdin', _TTY())
    monkeypatch.setattr('getpass.getpass', fake)
    monkeypatch.setattr('cmeta.utils.sys.read_hidden', fake, raising=False)
    return seen


def secret(c, command, arg1='mailbox', **params):
    params.update({'category': SECRET, 'command': command, 'arg1': arg1})
    params.setdefault('con', False)
    return c.access(params)


def env_hash_cmd(name):
    """A command that prints the SHA-256 of a variable of its environment (never the value)."""
    return [sys.executable, '-c', f'import hashlib,os; print("hash", hashlib.sha256(os.environ.get("{name}", "").encode()).hexdigest())']


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def ran(c, tmp_path, alias='mailbox', **params):
    """cx secret run of a command that prints the hash of the value it was given: (the answer, the hash or '')."""
    log = tmp_path / f'run-{len(list(tmp_path.glob("run-*")))}.log'
    r = secret(c, 'run', alias, env={'T': '{secret}'}, cmd=env_hash_cmd('T'), log=str(log), **params)
    text = log.read_text(encoding='utf-8') if log.exists() else ''
    return r, (text.split('hash ', 1)[1].split()[0] if 'hash ' in text else '')


def readers_of(path):
    """The keys a file sealed for keys names: [alias,UID]."""
    blob = pathlib.Path(path).read_bytes()
    assert blob[:8] == MAGIC, blob[:8]
    n = struct.unpack('>I', blob[8:12])[0]
    return [h['key'] for h in json.loads(blob[12:12 + n].decode('utf-8'))['holders']]


def nowhere(value, folder):
    """No file under the folder holds the value in clear."""
    for path in pathlib.Path(folder).rglob('*'):
        if path.is_file():
            assert value.encode('utf-8') not in path.read_bytes(), path


def opens_here(c):
    """Whether this engine opens a file sealed for keys in its own process (cx protection open)."""
    r = c.access({'category': PROTECTION, 'command': 'open', 'con': False})
    return r.get('return') == 1 and 'which file' in str(r.get('error'))


@pytest.fixture()
def cm(tmp_path, monkeypatch):
    """(the engine, the vault): a home of its own, a vault with a secret without a value (mailbox) and one with a
    plain token (plain-token). c.keys says whether the keys below were made (a libsodium is there): this
    machine's own key (no passphrase), Ana's (a passphrase; who I am is NOT said) and the team's key she holds."""
    from cmeta import CMeta

    for var in CLEAN:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv('CMETA_HOME', str(tmp_path / 'home'))

    vault = tmp_path / 'vault'
    for alias, uid in (('mailbox', 'c7b2c3d4e5f60718'), ('plain-token', 'd7b2c3d4e5f60718')):
        (vault / 'secret' / alias).mkdir(parents=True)
        (vault / 'secret' / alias / '_cmeta.yaml').write_text(f'artifact: {alias},{uid}\ncategory: {SECRET}\n')
    (vault / '_cmr.yaml').write_text('artifact: test-vault,e7b2c3d4e5f6071a\ncategory: repo,f4f792ab40c7498f\nsecrets: true\n')
    (vault / 'secret' / 'plain-token' / '_desc.yaml').write_text('kind: token\nservice: example\ntoken:\n  file: files/token\n')
    (vault / 'secret' / 'plain-token' / 'files').mkdir()
    (vault / 'secret' / 'plain-token' / 'files' / 'token').write_text(PLAIN_VALUE + '\n')

    c = CMeta(home=str(tmp_path / 'home'))
    for repo in (REPO_ROOT, vault):
        r = c.access({'category': 'repo', 'command': 'plug', 'arg1': str(repo), 'con': False})
        assert r['return'] == 0, r

    phrase = tmp_path / 'ana.phrase'
    phrase.write_text(PHRASE + '\n', encoding='utf-8')
    c.keys = c.access({'category': PROTECTION, 'command': 'check', 'con': False}).get('return') == 0
    if c.keys:
        for words in ({'command': 'person', 'arg1': 'vm1-key', 'who': 'a made-up machine', 'no_passphrase': True},
                      {'command': 'person', 'arg1': 'ana-key', 'who': 'Ana (made up)', 'passphrase_file': str(phrase)},
                      {'command': 'team', 'arg1': 'site-admins', 'holders': ['ana-key'], 'team': 'made-up administrators'}):
            r = c.access(dict(words, category=KEYS, con=False))
            assert r['return'] == 0, r
        c.names = {k['name'].rsplit(',', 1)[0]: k['name'] for k in c.access({'category': KEYS, 'command': 'status', 'con': False})['keys']}
    monkeypatch.setenv('CMETA_TEST_FOR_KEYS_VALUE', VALUE)
    monkeypatch.setenv('CMETA_TEST_FOR_KEYS_RENEWED', RENEWED)
    return c, vault


@pytest.fixture()
def sealing(cm):
    """The same, on an engine that seals a value for keys and opens it again: else skipped."""
    c, vault = cm
    if not c.keys:
        pytest.skip('no libsodium on this Python, or a cMeta without the category protection')
    if not opens_here(c):
        pytest.skip('this cMeta has no "cx protection open" (cMeta after 0.48.1)')
    return c, vault


def store(c, alias='mailbox', keys=('vm1-key', 'site-admins'), value='CMETA_TEST_FOR_KEYS_VALUE', **params):
    words = dict(params)
    if keys is not None:
        words['for'] = list(keys)
    if value:
        words['value_env'] = value
    return secret(c, 'store', alias, **words)


############################################################ what a file sealed for keys says of itself
def test_the_keys_a_sealed_file_names_are_read_without_any_key():
    def blob(d, cut=0):
        raw = json.dumps(d).encode('utf-8')
        return (MAGIC + struct.pack('>I', len(raw)) + raw + b'the sealed content')[:len(MAGIC) + 4 + len(raw) - cut if cut else None]

    d = {'format': 1, 'holders': [{'key': 'vm1-key,0123456789abcdef', 'kind': 'person', 'box': 'x'},
                                  {'key': 'site-admins,fedcba9876543210', 'kind': 'team', 'box': 'y'},
                                  {'key': 'as-lock-file-writes-it,00112233445566ff', 'box': 'z'}]}
    assert v1.for_keys_readers(blob(d)) == [('vm1-key,0123456789abcdef', 'person'), ('site-admins,fedcba9876543210', 'team'),
                                            ('as-lock-file-writes-it,00112233445566ff', 'person')]
    for not_one in (b'', b'a plain value\n', MAGIC, MAGIC + b'\0\0', blob(d, cut=3), blob({'format': 1}), blob({'holders': []}),
                    blob({'holders': [{'kind': 'person'}]}), blob([1, 2]), MAGIC + struct.pack('>I', 5) + b'{not}'):
        assert v1.for_keys_readers(not_one) is None, not_one
    assert v1._uid_of('vm1-key,0123456789ABCDEF') == '0123456789abcdef' and v1._uid_of('a,name,with,commas') == ''


############################################################ sealed, and no plain file
def test_store_for_keys_keeps_no_plain_file(sealing, capsys):
    c, vault = sealing
    folder = vault / 'secret' / 'mailbox'

    r = store(c, con=True)
    out = capsys.readouterr().out
    assert r['return'] == 0, r
    assert r['sealed_for'] == [c.names['vm1-key'], c.names['site-admins']] and r['proven'] is True and r['opens_with'] == c.names['vm1-key']
    assert 'value' not in r and r['password_protected'] is False and VALUE not in repr(r) and VALUE not in out
    assert 'is kept sealed for 2 key(s) in files/token.fpk' in out and 'proven - the sealed file opens on this machine by itself' in out

    # one file, sealed: no plain one, no temporary one, and the value in clear nowhere in the vault
    assert sorted(p.name for p in (folder / 'files').iterdir()) == ['token.fpk']
    assert (folder / 'files' / 'token.fpk').read_bytes().startswith(MAGIC)
    assert readers_of(folder / 'files' / 'token.fpk') == [c.names['vm1-key'], c.names['site-admins']]
    nowhere(VALUE, vault)

    desc = yaml.safe_load((folder / '_desc.yaml').read_text(encoding='utf-8'))
    assert desc['kind'] == 'token' and desc['token']['file'] == 'files/token.fpk' and 'password_protected' not in desc
    assert desc['token']['for'] == [c.names['vm1-key'], c.names['site-admins']] and desc['token']['stored']


def test_every_reader_opens_the_sealed_value(sealing, tmp_path, capsys):
    c, vault = sealing
    assert store(c)['return'] == 0
    sealed = vault / 'secret' / 'mailbox' / 'files' / 'token.fpk'

    # run: the command gets the value, without a terminal and with -q too (nothing is asked)
    for words in ({}, {'quiet': True}):
        r, got = ran(c, tmp_path, **words)
        assert r['return'] == 0 and got == sha(VALUE), r

    # call: a function of the same process
    seen = []
    r = secret(c, 'call', func=lambda value: seen.append(value) or {'return': 0, 'length': len(value)})
    assert r == {'return': 0, 'length': len(VALUE)} and seen == [VALUE]

    # check: sealed, for how many keys, that it opens here - and never a file whose mode is wrong, whoever reads it
    if os.name != 'nt':
        os.chmod(sealed, 0o644)
    for words in ({}, {'fix': True}):
        r = secret(c, 'check', con=True, **words)
        row = [x for x in r['rows'] if x[1] == 'token file'][0]
        assert row[2] == 'ok' and 'sealed for 2 key(s): %s; %s' % (c.names['vm1-key'], c.names['site-admins']) in row[3], row
        assert 'opens here by itself with %s (%d characters)' % (c.names['vm1-key'], len(VALUE)) in row[3], row
        assert 'mode' not in row[3] and 'readable' not in row[3] and 'tightened' not in row[3], row
    if os.name != 'nt':
        assert stat.S_IMODE(os.stat(sealed).st_mode) == 0o644              # --fix left it alone: nothing to tighten

    # show and ls say it is sealed, and for how many keys
    r = secret(c, 'show', con=True)
    assert r['secrets'][0]['sealed_for'] == [c.names['vm1-key'], c.names['site-admins']]
    r = secret(c, 'list', arg1=None, con=True)
    assert [s.get('sealed_for') for s in r['secrets']] == [[c.names['vm1-key'], c.names['site-admins']], None]
    out = capsys.readouterr().out
    assert 'sealed           for 2 key(s): ' in out and '(sealed for 2 key(s))' in out and VALUE not in out
    assert sum('(sealed for' in line for line in out.splitlines()) == 1    # the plain token's line is the one of before


def test_a_renewed_value_is_sealed_for_the_same_keys(sealing, tmp_path):
    c, vault = sealing
    assert store(c)['return'] == 0
    sealed = vault / 'secret' / 'mailbox' / 'files' / 'token.fpk'

    r = store(c, keys=None, value='CMETA_TEST_FOR_KEYS_RENEWED')          # a new value needs --force, as before
    assert r['return'] > 0 and 'a value is kept already' in r['error'] and '--force' in r['error']
    assert ran(c, tmp_path)[1] == sha(VALUE)

    # the keys are not named again: they are the ones of _desc.yaml, found by their UIDs
    r = store(c, keys=None, value='CMETA_TEST_FOR_KEYS_RENEWED', force=True)
    assert r['return'] == 0 and r['sealed_for'] == [c.names['vm1-key'], c.names['site-admins']] and r['proven'] is True, r
    assert readers_of(sealed) == [c.names['vm1-key'], c.names['site-admins']] and ran(c, tmp_path)[1] == sha(RENEWED)
    assert sorted(p.name for p in sealed.parent.iterdir()) == ['token.fpk']
    nowhere(RENEWED, vault)

    # a key renamed since is the same key: the next renewal finds it and writes the name of today
    assert c.access({'category': KEYS, 'command': 'move', 'arg1': 'vm1-key', 'arg2': 'laptop-key', 'con': False})['return'] == 0
    r = store(c, keys=None, force=True)
    assert r['return'] == 0 and r['sealed_for'][0].startswith('laptop-key,') and r['opens_with'].startswith('laptop-key,'), r
    assert r['sealed_for'][0].rsplit(',', 1)[1] == c.names['vm1-key'].rsplit(',', 1)[1]
    desc = yaml.safe_load((vault / 'secret' / 'mailbox' / '_desc.yaml').read_text(encoding='utf-8'))
    assert desc['token']['for'] == r['sealed_for'] and ran(c, tmp_path)[1] == sha(VALUE)

    # other keys are named with --for; --force with a generated value keeps them too
    r = store(c, keys=('laptop-key',), value='', generate=True, force=True)
    assert r['return'] == 0 and r['generated'] is True and len(r['sealed_for']) == 1 and 'value' not in r, r
    assert len(readers_of(sealed)) == 1


############################################################ a plain token of before
def test_a_plain_token_of_before_is_taken_in(sealing, tmp_path, capsys):
    c, vault = sealing
    folder = vault / 'secret' / 'plain-token'
    assert ran(c, tmp_path, 'plain-token')[1] == sha(PLAIN_VALUE)

    # no --force, no value given, no terminal: the value that is kept is the one that is sealed
    r = store(c, 'plain-token', value='', con=True)
    out = capsys.readouterr().out
    assert r['return'] == 0 and r['taken_in'] is True and r['removed'] == ['files/token'] and r['proven'] is True, r
    assert sorted(p.name for p in (folder / 'files').iterdir()) == ['token.fpk'] and PLAIN_VALUE not in out
    assert 'is taken in as it is' in out and 'files/token of before removed: no plain file of the value is kept' in out
    nowhere(PLAIN_VALUE, vault)
    assert ran(c, tmp_path, 'plain-token')[1] == sha(PLAIN_VALUE)

    desc = yaml.safe_load((folder / '_desc.yaml').read_text(encoding='utf-8'))
    assert desc['service'] == 'example' and desc['token']['file'] == 'files/token.fpk' and len(desc['token']['for']) == 2

    # one more key for a value that is sealed already: the same value again, nothing asked
    r = store(c, 'plain-token', keys=('vm1-key', 'site-admins', 'ana-key'), value='')
    assert r['return'] == 0 and r['taken_in'] is True and len(readers_of(folder / 'files' / 'token.fpk')) == 3, r
    assert ran(c, tmp_path, 'plain-token')[1] == sha(PLAIN_VALUE)


def test_the_plain_file_stays_when_the_sealed_one_is_not_proven(sealing, tmp_path):
    """One of the keys is this machine's own, and the sealed file does not open with it: nothing changed."""
    c, vault = sealing
    folder = vault / 'secret' / 'plain-token'
    before = (folder / '_desc.yaml').read_text(encoding='utf-8')
    key = c.access({'category': KEYS, 'command': 'status', 'arg1': 'vm1-key', 'con': False})['keys'][0]

    # the private half of the machine's key is not the other half of its public one any more
    half = pathlib.Path(key['path']) / 'private.open'
    kept = half.read_bytes()
    half.write_text('AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=\n')
    r = store(c, 'plain-token', value='')
    assert r['return'] > 0 and 'does not open again on this machine' in r['error'] and 'nothing was written' in r['error'], r
    assert c.names['vm1-key'] + ' is its own key' in r['error'] and PLAIN_VALUE not in r['error']
    assert sorted(p.name for p in (folder / 'files').iterdir()) == ['token']
    assert (folder / 'files' / 'token').read_text() == PLAIN_VALUE + '\n' and (folder / '_desc.yaml').read_text(encoding='utf-8') == before
    assert ran(c, tmp_path, 'plain-token')[1] == sha(PLAIN_VALUE)

    half.write_bytes(kept)
    assert store(c, 'plain-token', value='')['return'] == 0 and not (folder / 'files' / 'token').exists()


############################################################ keys that open with a passphrase only
def test_keys_that_do_not_open_here_without_a_passphrase(sealing, tmp_path, monkeypatch, capsys):
    c, vault = sealing
    r = store(c, keys=('ana-key', 'site-admins'), con=True)
    out = capsys.readouterr().out
    assert r['return'] == 0 and r['proven'] is False and r['opens_with'] is None, r
    assert 'none of these keys opens on this machine without a passphrase' in out and 'NOT proven: that it opens' in out
    assert 'Proven: it is whole and names these keys' in out and '"cx secret check mailbox --unlock"' in out
    assert sorted(p.name for p in (vault / 'secret' / 'mailbox' / 'files').iterdir()) == ['token.fpk']

    # without a terminal: refused with the keys, and the command never starts - also with a passphrase in the environment
    monkeypatch.setenv('CMETA_PROTECTION_PASSPHRASE', PHRASE)
    monkeypatch.setenv('CMETA_PROTECTION_IDENTITY', 'ana-key')
    for words in ({}, {'quiet': True}):
        r, got = ran(c, tmp_path, **words)
        assert r['return'] > 0 and got == '' and r.get('no_key_here') is True, r
        assert 'no key of this machine opens this file by itself' in r['error'] and c.names['ana-key'] in r['error'], r
        assert 'A person at a terminal' in r['error'] and PHRASE not in r['error'] and VALUE not in r['error']
    row = [x for x in secret(c, 'check')['rows'] if x[1] == 'token file'][0]
    assert row[2] == 'ok' and 'no key of this machine opens it by itself (--unlock opens it' in row[3], row
    row = [x for x in secret(c, 'check', unlock=True)['rows'] if x[1] == 'token file'][0]
    assert row[2] == 'ok' and '--unlock needs a person at a terminal' in row[3], row
    monkeypatch.delenv('CMETA_PROTECTION_PASSPHRASE')

    # a person at a terminal: the engine asks the passphrase of who I am, its own way
    seen = answers(monkeypatch, PHRASE)
    r, got = ran(c, tmp_path)
    assert r['return'] == 0 and got == sha(VALUE) and len(seen) == 1 and 'Passphrase of ana-key,' in seen[0], (r, seen)
    assert 'it is opened for who you are on this machine' in capsys.readouterr().out

    seen = answers(monkeypatch, PHRASE)
    row = [x for x in secret(c, 'check', unlock=True)['rows'] if x[1] == 'token file'][0]
    assert row[2] == 'ok' and 'opens here with %s (%d characters)' % (c.names['ana-key'], len(VALUE)) in row[3], row

    # a passphrase that does not open it (asked three times by the engine): said, and the command never starts
    seen = answers(monkeypatch, 'not the phrase', 'nor this one', 'nor that')
    r, got = ran(c, tmp_path)
    assert r['return'] > 0 and got == '' and 'does not open' in r['error'] and VALUE not in r['error'], r
    seen = answers(monkeypatch, 'not the phrase', 'nor this one', 'nor that')
    row = [x for x in secret(c, 'check', unlock=True)['rows'] if x[1] == 'token file'][0]
    assert row[2] == 'NOT OPEN' and 'does not open' in row[3], row


def test_a_value_sealed_for_other_keys_is_taken_in_with_a_passphrase(sealing, tmp_path, monkeypatch):
    """A machine set up again with a new key of its own: the value, sealed for people's keys alone, is sealed for
    the machine's key too by a person at a terminal, with their passphrase - no new value is asked."""
    c, vault = sealing
    sealed = vault / 'secret' / 'mailbox' / 'files' / 'token.fpk'
    assert store(c, keys=('ana-key', 'site-admins'))['return'] == 0
    monkeypatch.setenv('CMETA_PROTECTION_IDENTITY', 'ana-key')
    before = sealed.read_bytes()

    # without a terminal the value that is kept is not opened: nothing changed
    r = store(c, value='')
    assert r['return'] > 0 and 'was to be taken in, and it was not opened' in r['error'] and 'nothing was written' in r['error'], r
    assert sealed.read_bytes() == before and readers_of(sealed) == [c.names['ana-key'], c.names['site-admins']]

    seen = answers(monkeypatch, PHRASE)
    r = store(c, value='')
    assert r['return'] == 0 and r['taken_in'] is True and r['proven'] is True and r['opens_with'] == c.names['vm1-key'], r
    assert len(seen) == 1 and 'Passphrase of ana-key,' in seen[0] and readers_of(sealed) == [c.names['vm1-key'], c.names['site-admins']]
    r, got = ran(c, tmp_path)                                                # by itself from now on: nothing more is asked
    assert r['return'] == 0 and got == sha(VALUE) and len(seen) == 1


############################################################ --for alone, --plain, add
def test_for_alone_is_the_default_key_of_this_machine(sealing, capsys):
    c, vault = sealing
    sealed = vault / 'secret' / 'mailbox' / 'files' / 'token.fpk'

    r = store(c, keys=[])                                                    # --for with no key named, and nothing says a default
    assert r['return'] > 0 and 'none is said' in r['error'] and 'nothing was written' in r['error'], r
    assert not sealed.exists()

    # who I am on this machine
    assert c.access({'category': KEYS, 'command': 'identity', 'arg1': 'vm1-key', 'con': False})['return'] == 0
    r = secret(c, 'store', value_env='CMETA_TEST_FOR_KEYS_VALUE', con=True, **{'for': True})
    out = capsys.readouterr().out
    assert r['return'] == 0 and r['sealed_for'] == [c.names['vm1-key']] and r['proven'] is True, r
    assert 'cMeta warning: the key %s is used by default (who I am on this machine, said by ' % c.names['vm1-key'] in out, out

    # the key to lock for comes before who I am, as "cx protection encode" and the task lock-file take it
    assert c.access({'category': KEYS, 'command': 'lock_for', 'arg1': 'site-admins', 'con': False})['return'] == 0
    r = secret(c, 'store', value_env='CMETA_TEST_FOR_KEYS_VALUE', force=True, con=True, **{'for': ''})
    out = capsys.readouterr().out
    assert r['return'] == 0 and r['sealed_for'] == [c.names['site-admins']] and r['proven'] is False, r
    assert 'is used by default (the key to lock for on this machine, said by ' in out, out
    assert readers_of(sealed) == [c.names['site-admins']]


def test_plain_is_the_way_back(sealing, tmp_path):
    c, vault = sealing
    folder = vault / 'secret' / 'mailbox'
    assert store(c)['return'] == 0

    r = store(c, keys=None, value='', plain=True)                           # the value that is kept, plain again: nothing asked
    assert r['return'] == 0 and r['taken_in'] is True and r['removed'] == ['files/token.fpk'] and 'sealed_for' not in r, r
    assert sorted(p.name for p in (folder / 'files').iterdir()) == ['token']
    assert (folder / 'files' / 'token').read_text() == VALUE + '\n'
    if os.name != 'nt':
        assert stat.S_IMODE(os.stat(folder / 'files' / 'token').st_mode) == 0o600
    desc = yaml.safe_load((folder / '_desc.yaml').read_text(encoding='utf-8'))
    assert desc['token']['file'] == 'files/token' and 'for' not in desc['token']
    assert ran(c, tmp_path)[1] == sha(VALUE)

    # and a renewed value of it is a plain one: the keys are forgotten
    r = store(c, keys=None, value='CMETA_TEST_FOR_KEYS_RENEWED', force=True)
    assert r['return'] == 0 and 'sealed_for' not in r and (folder / 'files' / 'token').read_text() == RENEWED + '\n'


def test_add_with_for_makes_the_artifact_and_its_sealed_value(sealing, tmp_path):
    c, vault = sealing
    r = c.access({'category': SECRET, 'command': 'create', 'arg1': 'test-vault:made-in-one-step', 'yaml': True, 'generate': True,
                  'for': ['vm1-key', 'site-admins'], 'con': False})
    assert r['return'] == 0 and r['sealed_for'] == [c.names['vm1-key'], c.names['site-admins']] and r['proven'] is True, r
    folder = vault / 'secret' / 'made-in-one-step'
    assert sorted(p.name for p in (folder / 'files').iterdir()) == ['token.fpk']
    r, got = ran(c, tmp_path, 'made-in-one-step')
    assert r['return'] == 0 and len(got) == 64

    # a key that is not here: nothing is made, the artifact neither
    r = c.access({'category': SECRET, 'command': 'create', 'arg1': 'test-vault:not-made', 'yaml': True, 'generate': True,
                  'for': ['nobody-key'], 'con': False})
    assert r['return'] > 0 and 'nobody-key' in r['error'] and not (vault / 'secret' / 'not-made').exists(), r


############################################################ refusals, a damaged file
def test_what_store_refuses_and_writes_nothing(sealing, monkeypatch):
    c, vault = sealing
    files = vault / 'secret' / 'mailbox' / 'files'

    for words, said in (({'password_protected': True}, 'give one of them'),
                        ({'plain': True}, 'neither --for nor --password_protected goes with it'),
                        ({'nonsense': 1}, 'takes no --nonsense'),
                        ({'generate': True}, 'two sources of the value'),
                        ({'print_key': True}, '--print_key shows a value that --generate makes')):
        r = store(c, **words)
        assert r['return'] > 0 and said in r['error'] and not files.exists(), (words, r)

    r = store(c, keys=('vm1-key', 'nobody-key'))
    assert r['return'] > 0 and 'no key "nobody-key" is here' in r['error'] and 'nothing was written' in r['error'] and not files.exists(), r
    monkeypatch.delenv('CMETA_TEST_FOR_KEYS_VALUE')
    r = store(c)
    assert r['return'] > 0 and 'is not set or empty' in r['error'] and not files.exists(), r
    r = store(c, value='')                                                   # a typed value needs a person at a terminal
    assert r['return'] > 0 and 'terminal' in r['error'] and not files.exists(), r

    # a value typed at the hidden prompt is sealed as any other
    monkeypatch.setenv('CMETA_TEST_FOR_KEYS_VALUE', VALUE)
    seen = answers(monkeypatch, '  ' + VALUE + ' ')
    r = store(c, value='')
    assert r['return'] == 0 and r['proven'] is True and len(seen) == 1 and sorted(p.name for p in files.iterdir()) == ['token.fpk'], r


def test_generate_leaves_a_token_sealed_for_keys_alone(sealing, tmp_path):
    c, vault = sealing
    assert store(c)['return'] == 0
    sealed = vault / 'secret' / 'mailbox' / 'files' / 'token.fpk'
    before = sealed.read_bytes()
    for words in ({}, {'force': True}):
        r = secret(c, 'generate', **words)
        assert r['return'] > 0 and 'sealed for keys' in r['error'] and 'cx secret store mailbox --generate --force' in r['error'], r
    assert sealed.read_bytes() == before and ran(c, tmp_path)[1] == sha(VALUE)


def test_a_damaged_sealed_token_is_said_and_never_used(sealing, tmp_path):
    c, vault = sealing
    assert store(c)['return'] == 0
    sealed = vault / 'secret' / 'mailbox' / 'files' / 'token.fpk'
    whole = sealed.read_bytes()

    changed = bytearray(whole)
    changed[-20] ^= 1
    sealed.write_bytes(bytes(changed))
    r, got = ran(c, tmp_path)
    assert r['return'] > 0 and got == '' and 'is sealed for keys and was not opened' in r['error'] and not r.get('no_key_here'), r
    row = [x for x in secret(c, 'check')['rows'] if x[1] == 'token file'][0]
    assert row[2] == 'BROKEN' and 'sealed for 2 key(s)' in row[3] and 'not opened: ' in row[3], row

    sealed.write_bytes(whole[:60])
    row = [x for x in secret(c, 'check')['rows'] if x[1] == 'token file'][0]
    assert row[2] == 'BROKEN' and 'its description cannot be read: the file is cut or changed' in row[3], row
    r, got = ran(c, tmp_path)
    assert r['return'] > 0 and got == ''

    # the description names keys and the file holds a plain value: not used, and said
    sealed.write_text(VALUE + '\n')
    r, got = ran(c, tmp_path)
    assert r['return'] > 0 and got == '' and 'is declared sealed for keys (token.for) but its value is kept in plain text' in r['error'], r
    row = [x for x in secret(c, 'check')['rows'] if x[1] == 'token file'][0]
    assert row[2] == 'PLAIN' and 'cx secret store mailbox --force seals it for them' in row[3], row

    sealed.write_bytes(whole)
    assert ran(c, tmp_path)[1] == sha(VALUE)


############################################################ an engine that does not open such a value
def test_an_older_engine_is_refused_in_so_many_words(cm, tmp_path, monkeypatch, capsys):
    """An engine without "cx protection open" (cMeta 0.48.1 and before): --for and the reading of a sealed value say
    so, nothing is written and no command starts; what the file says of itself is still read, and a plain token
    works as before. With a newer engine the command is taken away for this test."""
    c, vault = cm
    c.access({'category': PROTECTION, 'command': 'check', 'con': False})
    for cached in list(getattr(c, 'module_cache', {}).values()):
        module = cached.get('python_module') if isinstance(cached, dict) else None
        if hasattr(getattr(module, 'Category', None), 'open_') and hasattr(module, 'LOCK_MAGIC'):
            monkeypatch.delattr(module.Category, 'open_')
    assert not opens_here(c)
    told = 'does not open a value sealed for keys in its own process: a cMeta newer than 0.48.1 does (it has "cx protection open")'

    for words in ({'for': ['vm1-key'], 'value_env': 'CMETA_TEST_FOR_KEYS_VALUE'}, {'for': True, 'generate': True}):
        r = secret(c, 'store', **words)
        assert r['return'] > 0 and told in r['error'] and '--for keeps the value sealed for keys' in r['error'], r
        assert 'nothing was written' in r['error'] and not (vault / 'secret' / 'mailbox' / 'files').exists()

    # a token that another machine sealed for keys: its file starts as the engine's sealed files do
    folder = vault / 'secret' / 'mailbox'
    (folder / 'files').mkdir()
    raw = json.dumps({'format': 1, 'holders': [{'key': 'vm1-key,0123456789abcdef', 'kind': 'person', 'box': 'x'},
                                               {'key': 'site-admins,fedcba9876543210', 'kind': 'team', 'box': 'y'}]}).encode()
    (folder / 'files' / 'token.fpk').write_bytes(MAGIC + struct.pack('>I', len(raw)) + raw + os.urandom(120))
    (folder / '_desc.yaml').write_text('kind: token\ntoken:\n  file: files/token.fpk\n  for:\n    - vm1-key,0123456789abcdef\n'
                                       '    - site-admins,fedcba9876543210\n')

    r, got = ran(c, tmp_path)
    assert r['return'] > 0 and got == '' and told in r['error'] and 'its value is kept sealed for keys (files/token.fpk)' in r['error'], r
    r = secret(c, 'call', func=lambda value: {'return': 0})
    assert r['return'] > 0 and told in r['error']
    r = secret(c, 'store', value_env='CMETA_TEST_FOR_KEYS_RENEWED', force=True)       # a renewed value would be sealed again
    assert r['return'] > 0 and told in r['error'] and 'a renewed one is sealed for them again' in r['error'], r
    assert (folder / 'files' / 'token.fpk').read_bytes().startswith(MAGIC)

    row = [x for x in secret(c, 'check', con=True)['rows'] if x[1] == 'token file'][0]
    assert row[2] == 'ok' and 'sealed for 2 key(s): vm1-key,0123456789abcdef; site-admins,fedcba9876543210' in row[3], row
    assert 'not opened here: this cMeta' in row[3] and 'mode' not in row[3], row
    secret(c, 'show', con=True)
    secret(c, 'list', arg1=None, con=True)
    out = capsys.readouterr().out
    assert 'sealed           for 2 key(s): ' in out and '(sealed for 2 key(s))' in out

    # everything of before works as it did: a plain token, and its renewal by a generated value
    assert ran(c, tmp_path, 'plain-token')[1] == sha(PLAIN_VALUE)
    r = secret(c, 'store', 'plain-token', generate=True, force=True)
    assert r['return'] == 0 and 'sealed_for' not in r and (vault / 'secret' / 'plain-token' / 'files' / 'token').exists(), r
    r = secret(c, 'store', 'plain-token', plain=True)                        # the plain way needs no key and no newer engine
    assert r['return'] == 0 and r['taken_in'] is True, r
