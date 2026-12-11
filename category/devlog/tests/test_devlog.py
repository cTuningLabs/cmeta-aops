"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Tests of the category devlog: an entry made for a commit and for a pull request, the short message git gets and
where its lines come from, reading entries, and the commits of a real clone held against the log (check, bind).

They run a real engine in a cMeta home made for them, with a copy of this category in it, a throwaway repository
with a real git history and a throwaway remote. The home in use is never read or written; git reads no setting of
the machine (no signing, no identity of the person who runs the tests). Made-up names only.

    python -m pytest test_devlog.py -q -p no:cacheprovider --basetemp=<a folder outside the repositories>
"""

import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

CATEGORY_DIR = pathlib.Path(__file__).resolve().parents[1]
CLEAN = ('CMETA_HOME', 'CMETA_HOME2', 'VIRTUAL_ENV', 'CONDA_PREFIX', 'CMETA_DEBUG', 'CMETA_VERBOSE', 'CMETA_AI_RUN', 'CMETA_GENERATOR',
         'CMETA_INTERNAL_REPO_PATH', 'CMETA_RUN_AI_MARKER')

LOG = 'github-example@project'
PROJECT = 'example-project'
WHEN = '2026-12-03T11:30:00+01:00'
TEXT = 'Why the change was made.\n\n- the first point\n- the second point, with a longer explanation\n'


@pytest.fixture(scope = 'module')
def module():
    spec = importlib.util.spec_from_file_location('devlog_under_test', CATEGORY_DIR / 'api' / 'v1.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Home:
    """A cMeta home of its own: this category, a repository with a git history, a log that follows it."""

    def __init__(self, path):
        self.root = str(path)
        self.path = os.path.join(self.root, 'home')
        self.work = os.path.join(self.root, 'work')
        os.makedirs(self.path)
        os.makedirs(self.work)
        empty = os.path.join(self.work, 'gitconfig')
        open(empty, 'w').close()
        self.env = {k: v for k, v in os.environ.items() if k not in CLEAN and not k.startswith('GIT_')}
        self.env.update(CMETA_HOME = self.path, GIT_CONFIG_GLOBAL = empty, GIT_CONFIG_NOSYSTEM = '1', GIT_TERMINAL_PROMPT = '0',
                        GIT_AUTHOR_NAME = 'A Person', GIT_AUTHOR_EMAIL = 'a.person@example.test',
                        GIT_COMMITTER_NAME = 'A Person', GIT_COMMITTER_EMAIL = 'a.person@example.test')
        self.n = 0

    def run(self, *words):
        """A command of the engine: (exit code, what it printed, what it said went wrong)."""
        r = subprocess.run([sys.executable, '-m', 'cmeta'] + list(words), stdin = subprocess.DEVNULL, stdout = subprocess.PIPE,
                           stderr = subprocess.PIPE, env = self.env, timeout = 600)
        return r.returncode, r.stdout.decode('utf-8', 'replace').replace('\r\n', '\n'), r.stderr.decode('utf-8', 'replace')

    def call(self, *words):
        """A command of the engine and its answer as the engine returns it: (exit code, the dictionary)."""
        self.n += 1
        answer = os.path.join(self.work, 'answer-%d.json' % self.n)
        code, out, err = self.run(*(list(words) + ['--json_file=' + answer]))
        with open(answer, encoding = 'utf-8') as f:
            return code, json.load(f)

    def path_of(self, category, name):
        code, r = self.call(category, 'find', name)
        assert code == 0 and len(r['artifacts']) == 1, r
        return r['artifacts'][0]['path'], r['artifacts'][0]['cmeta_ref_parts']['artifact_uid']

    def git(self, *words, cwd = None):
        r = subprocess.run(['git'] + list(words), cwd = cwd or self.clone, stdin = subprocess.DEVNULL, stdout = subprocess.PIPE,
                           stderr = subprocess.STDOUT, env = self.env, timeout = 120)
        return r.returncode, r.stdout.decode('utf-8', 'replace')

    def head(self):
        return self.git('rev-parse', 'HEAD')[1].strip()

    def text_file(self, text = TEXT, name = 'notes.md'):
        p = os.path.join(self.work, name)
        with open(p, 'w', encoding = 'utf-8', newline = '\n') as f:
            f.write(text)
        return p

    def change(self, line):
        with open(os.path.join(self.clone, 'notes.txt'), 'a', encoding = 'utf-8', newline = '\n') as f:
            f.write(line + '\n')
        assert self.git('add', '-A')[0] == 0

    def commit_with(self, message_file, *more):
        code, out = self.git('commit', '-q', '-s', '-F', message_file, *more)
        assert code == 0, out
        return self.head()

    def entry(self, title, when = WHEN, kind = 'commit', log = LOG, *more):
        """An entry made; its answer (the message is in a file of its own)."""
        self.n += 1
        out = os.path.join(self.work, 'message-%d.txt' % self.n)
        code, r = self.call('devlog', kind, log, '--title=' + title, '--text_file=' + self.text_file(), '--when=' + when, '--out=' + out, *more)
        assert code == 0, r
        return r


@pytest.fixture(scope = 'module')
def home(tmp_path_factory):
    if not shutil.which('git'):
        pytest.skip('no git on this machine')
    h = Home(tmp_path_factory.mktemp('devlog'))

    # the home is made by its first command; this category goes into its own repository, with its own UID
    code, out, err = h.run('repo', 'find', 'local')
    assert code == 0, err
    local, _ = h.path_of('repo', 'local')
    shutil.copytree(CATEGORY_DIR, os.path.join(local, 'category', 'devlog'), ignore = shutil.ignore_patterns('tests', '__pycache__'))
    code, out, err = h.run('category', 'index', 'local:devlog')
    assert code == 0, out + err

    # the repository the log follows: a cMeta repository with a git history and a remote it is pushed to
    code, out, err = h.run('repo', 'create', PROJECT)
    assert code == 0, out + err
    h.clone, h.project_uid = h.path_of('repo', PROJECT)
    remote = os.path.join(h.root, 'remote.git')
    assert h.git('init', '-q', '--bare', remote, cwd = h.root)[0] == 0
    assert h.git('init', '-q', '-b', 'main')[0] == 0
    h.change('the first line')
    code, out = h.git('commit', '-q', '-m', 'the first commit')
    assert code == 0, out
    h.git('remote', 'add', 'origin', remote)
    code, out = h.git('push', '-q', '-u', 'origin', 'main')
    assert code == 0, out

    # the log
    code, out, err = h.run('devlog', 'add', 'local:' + LOG, '--yaml')
    assert code == 0, out + err
    h.log, h.log_uid = h.path_of('devlog', LOG)
    with open(os.path.join(h.log, '_desc.yaml'), 'w', encoding = 'utf-8', newline = '\n') as f:
        f.write('follows:\n  repository: %s,%s\n' % (PROJECT, h.project_uid))
    return h


def files_of(folder):
    return sorted(os.listdir(folder))


def read(path):
    with open(path, encoding = 'utf-8') as f:
        return f.read()


############################################################ the plain functions

def test_a_template_is_filled_and_empty_lines_are_left_out(module):
    names = ('title', 'reference', 'address', 'author', 'made_with')
    form = '{title}\n\n{reference}\n{address}\n{author}\n{made_with}\n'
    values = {'title': 'a change', 'reference': 'REF', 'address': '', 'author': 'Author: A Person', 'made_with': ''}
    assert module.fill(form, values, names) == 'a change\n\nREF\nAuthor: A Person\n'
    assert module.fill(form, dict(values, address = 'https://example.test/x', made_with = 'made with a tool'), names) == \
        'a change\n\nREF\nhttps://example.test/x\nAuthor: A Person\nmade with a tool\n'

    # a line of plain words stays; several empty lines become one; the end is one line end
    assert module.fill('{title}\n\n\n\nplain words\n\n\n', values, names) == 'a change\n\nplain words\n'
    # a line stays while one of its names has a value
    assert module.fill('{address}{author}', values, names) == 'Author: A Person\n'
    # the braces of a cMeta reference in a form are no name
    assert module.fill('{{{note::x}}} {title}', values, names) == '{{{note::x}}} a change\n'

    with pytest.raises(ValueError) as e:
        module.fill('{title}\n{autor}\n', values, names)
    assert '{autor}' in str(e.value) and '{author}' in str(e.value)


def test_a_reference_is_written_and_found_again(module):
    entry = '20261203T113000+0100.0123456789abcdef'
    for alias in ('github-example@project', 'a log, with a comma', 'log.with.dots'):
        ref = module.reference_of(alias, 'fedcba9876543210', entry)
        assert ref == '{{{devlog::%s,fedcba9876543210}}}/2026/%s/text.md' % (alias, entry)
        found = module.find_reference('a change\n\n' + ref + '\nmore\n')
        assert found == {'log': alias, 'log_uid': 'fedcba9876543210', 'year': '2026', 'entry': entry, 'entry_uid': '0123456789abcdef'}
    assert module.find_reference('no reference here {{{note::x,0123456789abcdef}}}/a') is None
    assert module.find_reference('') is None and module.find_reference(None) is None


def test_how_a_message_stands_against_its_entry(module):
    stored = 'a change\n\nREF\nmade with a tool\n'
    signed = 'a change\n\nREF\nmade with a tool\n\nSigned-off-by: A Person <a.person@example.test>\n'
    assert module.state_of(signed, stored) == ('ok', '')
    assert module.state_of(stored, stored) == ('ok', '')
    assert module.state_of(signed.replace('\n', '\r\n'), stored)[0] == 'ok'
    assert module.state_of(signed.replace('REF\n', 'REF\nand a line somebody added\n'), stored)[0] == 'changed'
    assert module.state_of(signed + 'Co-authored-by: A Tool <tool@example.test>\n', stored)[0] == 'changed'
    assert module.state_of(signed, '')[0] == 'no entry'
    assert module.state_of('one line\n\nSigned-off-by: A Person <a.person@example.test>\n', None) == ('plain', '')
    assert module.state_of("Merge branch 'dev'\n", None)[0] == 'plain'
    assert module.state_of('a title\n\nand a body that explains the change at length\n', None)[0] == 'long'


def test_times(module):
    when = module.read_time('2026-12-03T11:30:00+01:00')
    assert module.stamp_of(when) == '20261203T113000+0100'
    assert module.stamp_of(module.read_time('2026-07-01T09:05:07-07:00')) == '20260701T090507-0700'
    assert module.read_time('2026-12-03T11:30:00') is None, 'a time without its offset names no moment'
    assert module.read_time('yesterday') is None


############################################################ an entry and its message

def test_an_entry_for_a_commit(home):
    out = os.path.join(home.work, 'first-message.txt')
    code, r = home.call('devlog', 'commit', LOG, '--title=host: a server names its certificate', '--text_file=' + home.text_file(),
                        '--when=' + WHEN, '--out=' + out, '--harness=Example Harness', '--model=Model 1')
    assert code == 0, r

    name = r['entry']
    assert re.match(r'^20261203T113000\+0100\.[0-9a-f]{16}$', name) and r['entry_uid'] == name.split('.')[1]
    assert r['reference'] == '{{{devlog::%s,%s}}}/2026/%s/text.md' % (LOG, home.log_uid, name)
    folder = os.path.join(home.log, '2026', name)
    assert os.path.samefile(r['path'], folder) and files_of(folder) == ['_event.yaml', '_run.yaml', 'message.txt', 'text.md']

    # the long text is kept as it was given; the message is what the built-in form gives: no author line and no
    # address until they are set
    assert read(os.path.join(folder, 'text.md')) == TEXT
    message = ('host: a server names its certificate\n\n' + r['reference'] + '\n'
               'Orchestrated by cMeta cxai and generated by Example Harness Model 1\n')
    assert r['message'] == message and read(out) == message and read(os.path.join(folder, 'message.txt')) == message

    code, shown = home.call('devlog', 'show', r['reference'])
    assert code == 0 and shown['text'] == TEXT and shown['entry'] == name
    assert shown['event'] == {'kind': 'commit', 'title': 'host: a server names its certificate', 'event': WHEN, 'created': WHEN,
                              'harness': 'Example Harness'}
    assert shown['run'] == {'harness': 'Example Harness', 'model': 'Model 1'}
    code, by_uid = home.call('devlog', 'show', r['entry_uid'])
    assert code == 0 and by_uid['reference'] == r['reference']


def test_without_a_file_the_message_is_all_that_is_printed(home):
    code, out, err = home.run('devlog', 'commit', LOG, '--title=one more change', '--text=the text, given as a word', '--when=' + WHEN)
    assert code == 0, err
    lines = out.split('\n')
    assert lines[0] == 'one more change' and lines[1] == '' and lines[2].startswith('{{{devlog::%s,%s}}}/2026/' % (LOG, home.log_uid))
    assert out.endswith('/text.md\n') and len(lines) == 4, 'no harness was named: no "generated by" line, and nothing else'
    code, shown = home.call('devlog', 'show', lines[2])
    assert code == 0 and shown['text'] == 'the text, given as a word\n' and 'harness' not in shown['event'] and shown['run'] == {}
    assert '_run.yaml' not in files_of(shown['path']), 'no fact of a run was given: no file for them'


def test_the_log_is_found_by_the_repository_it_follows(home):
    r = home.entry('found by the name of the repository', log = PROJECT)
    assert r['log'] == '%s,%s' % (LOG, home.log_uid)
    r = home.entry('found by the repository with its UID', log = '%s,%s' % (PROJECT, home.project_uid))
    assert r['log'] == '%s,%s' % (LOG, home.log_uid)
    r = home.entry('found by the log with its UID', log = '%s,%s' % (LOG, home.log_uid))
    assert r['log'] == '%s,%s' % (LOG, home.log_uid)


def test_what_is_refused(home):
    notes = home.text_file()
    before = files_of(os.path.join(home.log, '2026'))

    def refused(*words):
        code, r = home.call('devlog', 'commit', *words)
        assert code != 0 and r['return'] > 0, r
        return r['error']

    assert 'which log' in refused('--title=x', '--text=y')
    assert 'no log "no-such-log"' in refused('no-such-log', '--title=x', '--text=y')
    assert '--title' in refused(LOG, '--text=y')
    assert 'characters at most' in refused(LOG, '--title=' + 'x' * 121, '--text=y')
    assert 'what is the text' in refused(LOG, '--title=x')
    assert 'given once' in refused(LOG, '--title=x', '--text=y', '--text_file=' + notes)
    assert 'cannot be read' in refused(LOG, '--title=x', '--text_file=' + os.path.join(home.work, 'no-such-file.md'))
    assert 'with its offset' in refused(LOG, '--title=x', '--text=y', '--when=2026-12-03T11:30:00')

    # a file that is there is not written over, and no entry is left behind for a message nobody got
    there = os.path.join(home.work, 'there.txt')
    with open(there, 'w', encoding = 'utf-8') as f:
        f.write('kept\n')
    assert 'is there already' in refused(LOG, '--title=x', '--text=y', '--out=' + there)
    assert read(there) == 'kept\n'
    assert files_of(os.path.join(home.log, '2026')) == before, 'nothing was added by a refused command'

    code, r = home.call('devlog', 'commit', LOG, '--title=x', '--text=y', '--when=' + WHEN, '--out=' + there, '--force')
    assert code == 0 and read(there) == r['message']

    code, r = home.call('devlog', 'show', '0000000000000000')
    assert code == 16 and 'no entry with the UID' in r['error']
    code, r = home.call('devlog', 'show', 'not a reference')
    assert code != 0 and 'neither a reference' in r['error']


def test_the_facts_of_the_run_go_into_the_entry_and_never_into_git(home):
    out = os.path.join(home.work, 'run-facts-message.txt')
    env = dict(home.env, CMETA_GENERATOR = json.dumps({'method': 'agent', 'agent': 'Example Harness 9.8.7', 'cmeta_task': 'run-ai',
                                                      'ai_run': {'project': 'p', 'conversation': 'c', 'run': 'r'}}))
    kept, home.env = home.env, env
    try:
        code, r = home.call('devlog', 'commit', LOG, '--title=with the facts of its run', '--text=y', '--when=' + WHEN, '--out=' + out,
                            '--harness=Example Harness', '--harness_version=9.8.7', '--model=Model 1', '--effort=the highest')
    finally:
        home.env = kept
    assert code == 0, r

    code, shown = home.call('devlog', 'show', r['entry_uid'])
    assert shown['run'] == {'harness': 'Example Harness', 'harness_version': '9.8.7', 'model': 'Model 1', 'effort': 'the highest',
                            'session': {'method': 'agent', 'agent': 'Example Harness 9.8.7', 'cmeta_task': 'run-ai',
                                        'ai_run': {'project': 'p', 'conversation': 'c', 'run': 'r'}}}
    assert shown['event'].get('harness') == 'Example Harness' and 'effort' not in shown['event'] and 'model' not in shown['event']

    # what git gets says the harness (and, with the built-in form, its model): never the version, the effort or the run
    for word in ('9.8.7', 'the highest', 'run-ai', 'conversation'):
        assert word not in r['message'] and word not in read(out)
    code, out_text, err = home.run('devlog', 'show', r['entry_uid'])
    assert 'made with: Example Harness 9.8.7 Model 1 (effort: the highest)' in out_text


############################################################ the form of the message is a setting

def test_the_lines_of_a_message_come_from_settings(home):
    # the machine's settings: the config artifact devlog
    code, out, err = home.run('config', 'set', 'devlog', '--meta.message.author=Author and architect: A Person (https://example.test/a-person)',
                              '--meta.message.address=https://example.test/log?q={reference_quoted}')
    assert code == 0, out + err

    r = home.entry('with the settings of the machine', '2026-12-03T12:00:00+01:00', 'commit', LOG, '--harness=Example Harness', '--model=Model 1')
    quoted = r['reference'].replace('{', '%7B').replace('}', '%7D').replace(':', '%3A').replace(',', '%2C').replace('/', '%2F').replace('@', '%40').replace('+', '%2B')
    assert r['address'] == 'https://example.test/log?q=' + quoted
    assert r['message'] == ('with the settings of the machine\n\n' + r['reference'] + '\n' + r['address'] + '\n'
                            'Author and architect: A Person (https://example.test/a-person)\n'
                            'Orchestrated by cMeta cxai and generated by Example Harness Model 1\n')

    # a log's own block wins over the machine's, key by key
    desc = os.path.join(home.log, '_desc.yaml')
    kept = read(desc)
    try:
        with open(desc, 'a', encoding = 'utf-8', newline = '\n') as f:
            f.write('message:\n'
                    '  author: "Written by: Another Person"\n'
                    '  made_with: "Made with {harness}"\n'
                    '  commit: "{title}\\n\\n{author}\\n{reference}\\n{made_with}\\n"\n')
        r = home.entry('with the settings of the log', '2026-12-03T12:01:00+01:00', 'commit', LOG, '--harness=Example Harness', '--model=Model 1')
        assert r['message'] == 'with the settings of the log\n\nWritten by: Another Person\n' + r['reference'] + '\nMade with Example Harness\n'

        # a form that names what it may not, and one that would lead nowhere
        for form, said in (('{title}\\n{reference}\\n{autor}\\n', '{autor}'), ('{title}\\n{author}\\n', 'leaves out {reference}')):
            with open(desc, 'w', encoding = 'utf-8', newline = '\n') as f:
                f.write(kept + 'message:\n  commit: "%s"\n' % form)
            code, bad = home.call('devlog', 'commit', LOG, '--title=x', '--text=y')
            assert code != 0 and said in bad['error'], bad
    finally:
        with open(desc, 'w', encoding = 'utf-8', newline = '\n') as f:
            f.write(kept)
        code, out, err = home.run('config', 'unset', 'devlog', '--meta.message.author', '--meta.message.address')
        assert code == 0, out + err


def test_an_entry_for_a_pull_request(home):
    desc = os.path.join(home.log, '_desc.yaml')
    kept = read(desc)
    try:
        with open(desc, 'a', encoding = 'utf-8', newline = '\n') as f:
            f.write('message:\n  harnesses:\n    Example Harness: "[Example Harness](https://example.test/harness)"\n')
        r = home.entry('20261203 - the host check', '2026-12-03T13:00:00+01:00', 'pr', LOG, '--harness=Example Harness', '--model=Model 1')
    finally:
        with open(desc, 'w', encoding = 'utf-8', newline = '\n') as f:
            f.write(kept)

    # the title of a pull request is its own field: the short description is the reference and the lines after it,
    # and it does not name the model
    assert r['title'] == '20261203 - the host check'
    assert r['message'] == r['reference'] + '\nOrchestrated with cMeta cxai, written with [Example Harness](https://example.test/harness)\n'

    code, shown = home.call('devlog', 'show', r['entry_uid'])
    assert shown['event']['kind'] == 'pr' and 'model' not in shown['event'] and shown['run']['model'] == 'Model 1'

    # its number, once the pull request is there
    code, b = home.call('devlog', 'bind', LOG, '--entry=' + r['entry_uid'], '--pr=107', '--url=https://example.test/pull/107')
    assert code == 0 and b['bound'] == [{'entry': r['entry'], 'pr': 107}]
    code, shown = home.call('devlog', 'show', r['entry_uid'])
    assert shown['event']['pr'] == 107 and shown['event']['pr_url'] == 'https://example.test/pull/107'
    code, b = home.call('devlog', 'bind', LOG, '--entry=' + r['entry_uid'], '--pr=108')
    assert code != 0 and 'already' in b['error']
    code, b = home.call('devlog', 'bind', LOG, '--entry=' + r['entry_uid'], '--pr=108', '--again')
    assert code == 0
    code, b = home.call('devlog', 'bind', LOG, '--pr=108')
    assert code != 0 and 'with both' in b['error']


############################################################ reading

def test_the_entries_the_newest_first_and_by_words(home):
    a = home.entry('the oldest of three, about apples', '2026-11-01T10:00:00+01:00')
    b = home.entry('the middle one, about pears', '2026-11-02T10:00:00+09:00')      # 01:00 UTC of that day
    c = home.entry('the newest, about apples and pears', '2026-11-02T03:00:00+01:00')   # 02:00 UTC: after b

    code, r = home.call('devlog', 'entries', LOG, '--last=0')
    assert code == 0 and r['total'] == len(r['entries'])
    order = [e['entry_uid'] for e in r['entries'] if e['entry_uid'] in (a['entry_uid'], b['entry_uid'], c['entry_uid'])]
    assert order == [c['entry_uid'], b['entry_uid'], a['entry_uid']], 'by the moment, not by the letters of the name'

    code, r = home.call('devlog', 'entries', LOG, '--words=apples pears')
    assert [e['entry_uid'] for e in r['entries']] == [c['entry_uid']]
    code, r = home.call('devlog', 'entries', LOG, '--words=APPLES', '--last=0')
    assert set(e['entry_uid'] for e in r['entries']) == {a['entry_uid'], c['entry_uid']}
    code, r = home.call('devlog', 'entries', LOG, '--words=explanation', '--last=1')
    assert len(r['entries']) == 1 and r['total'] > 1, 'the text of an entry is read too, and --last cuts the list'
    code, r = home.call('devlog', 'entries', LOG, '--kind=pr', '--last=0')
    assert r['entries'] and all(e['kind'] == 'pr' for e in r['entries'])
    code, r = home.call('devlog', 'entries', '--last=0')
    assert code == 0 and r['total'] >= 3, 'without a log: every log here'


############################################################ the commits of a clone against the log

def test_check_and_bind_with_a_real_git_history(home):
    base = home.head()
    span = '--commits=%s..HEAD' % base

    # a commit made with the message of an entry
    first = home.entry('notes: a second line', '2026-12-03T14:00:00+01:00', 'commit', LOG, '--harness=Example Harness')
    home.change('the second line')
    sha_ok = home.commit_with(first['out'])
    assert 'Signed-off-by: A Person <a.person@example.test>' in home.git('log', '-1', '--format=%B')[1]

    code, r = home.call('devlog', 'check', LOG)
    assert code == 0 and [(c['state'], c['hash']) for c in r['commits']] == [('ok', sha_ok)] and r['unbound'] == 1, r

    # ... a one-line commit, a commit with a body and no entry, one whose message was added to, one that names an
    # entry that is not there
    home.change('the third line')
    code, out = home.git('commit', '-q', '-m', 'notes: a third line')
    sha_plain = home.head()
    home.change('the fourth line')
    code, out = home.git('commit', '-q', '-m', 'notes: a fourth line', '-m', 'A long explanation that belongs in the log.')
    sha_long = home.head()
    second = home.entry('notes: a fifth line', '2026-12-03T14:05:00+01:00')
    edited = os.path.join(home.work, 'edited.txt')
    with open(edited, 'w', encoding = 'utf-8', newline = '\n') as f:
        f.write(second['message'] + '\nA paragraph somebody added by hand.\n')
    home.change('the fifth line')
    sha_changed = home.commit_with(edited)
    missing = os.path.join(home.work, 'missing.txt')
    with open(missing, 'w', encoding = 'utf-8', newline = '\n') as f:
        f.write('notes: a sixth line\n\n{{{devlog::%s,%s}}}/2026/20261203T140600+0100.0000000000000000/text.md\n' % (LOG, home.log_uid))
    home.change('the sixth line')
    sha_missing = home.commit_with(missing)

    code, r = home.call('devlog', 'check', LOG, span)
    assert code == 1 and '3 of 5 commit(s) not in the short form' in r['error']
    assert [(c['state'], c['hash']) for c in r['commits']] == [('ok', sha_ok), ('plain', sha_plain), ('long', sha_long),
                                                              ('changed', sha_changed), ('no entry', sha_missing)]
    code, out, err = home.run('devlog', 'check', LOG, span)
    assert code == 1 and out.split('\n')[0].startswith('ok        ' + sha_ok[:10]) and 'not in the short form' in err

    # nothing was written by a check; bind writes the hash of the commit that an entry gave, and of that one alone
    code, shown = home.call('devlog', 'show', first['entry_uid'])
    assert 'commit' not in shown['event']
    code, b = home.call('devlog', 'bind', LOG, span)
    assert code == 0 and b['bound'] == [{'entry': first['entry'], 'commit': sha_ok}], b
    assert b['skipped'] == [sha_long, sha_changed, sha_missing] and b['kept'] == []
    code, shown = home.call('devlog', 'show', first['entry_uid'])
    event = shown['event']
    assert event['commit'] == sha_ok and event['parents'] == [base] and event['branch'] == 'main'
    assert event['stat'].startswith('1 file changed, 1 insertion')
    assert event['created'] == '2026-12-03T14:00:00+01:00' and event['event'] != event['created'], 'the time is the commit\'s now'
    code, shown = home.call('devlog', 'show', second['entry_uid'])
    assert 'commit' not in shown['event']

    # a second time: nothing to do
    code, b = home.call('devlog', 'bind', LOG, span)
    assert code == 0 and b['bound'] == [] and b['kept'] == []
    code, r = home.call('devlog', 'check', LOG, span)
    assert r['unbound'] == 0


def test_an_amended_commit_keeps_its_entry_until_told(home):
    base = home.head()
    span = '--commits=%s..HEAD' % base
    r = home.entry('notes: one more line', '2026-12-03T15:00:00+01:00')
    home.change('one more line')
    old = home.commit_with(r['out'])
    assert home.call('devlog', 'bind', LOG, span)[1]['bound'] == [{'entry': r['entry'], 'commit': old}]

    home.change('and a word added before the push')
    code, out = home.git('commit', '-q', '--amend', '--no-edit')
    assert code == 0, out
    new = home.head()
    assert new != old

    code, b = home.call('devlog', 'bind', LOG, span)
    assert code == 0 and b['bound'] == [] and b['kept'] == [new]
    assert home.call('devlog', 'show', r['entry_uid'])[1]['event']['commit'] == old
    code, b = home.call('devlog', 'bind', LOG, span, '--again')
    assert b['bound'] == [{'entry': r['entry'], 'commit': new}]
    assert home.call('devlog', 'show', r['entry_uid'])[1]['event']['commit'] == new


def test_the_commits_not_yet_pushed_are_the_ones_looked_at(home):
    code, out = home.git('push', '-q', 'origin', 'main')
    assert code == 0, out
    code, r = home.call('devlog', 'check', LOG)
    assert code == 0 and r['commits'] == [], 'everything is pushed: nothing to look at'

    r = home.entry('notes: after the push', '2026-12-03T16:00:00+01:00')
    home.change('after the push')
    sha = home.commit_with(r['out'])
    code, checked = home.call('devlog', 'check', LOG)
    assert code == 0 and [(c['state'], c['hash']) for c in checked['commits']] == [('ok', sha)]

    # a branch that follows nothing: the command says what to give, it picks no range itself
    assert home.git('checkout', '-q', '-b', 'alone')[0] == 0
    try:
        code, r = home.call('devlog', 'check', LOG)
        assert code != 0 and '--commits' in r['error']
        code, r = home.call('devlog', 'check', LOG, '--commits=no-such-branch..HEAD')
        assert code != 0 and 'git does not know' in r['error']
    finally:
        assert home.git('checkout', '-q', 'main')[0] == 0


def test_a_log_that_follows_nothing_and_two_logs_for_one_repository(home):
    code, out, err = home.run('devlog', 'add', 'local:a-log-that-follows-nothing', '--yaml')
    assert code == 0, out + err
    code, r = home.call('devlog', 'check', 'a-log-that-follows-nothing')
    assert code != 0 and 'does not say which repository it follows' in r['error']
    # an entry needs no clone: it is made all the same
    code, r = home.call('devlog', 'commit', 'a-log-that-follows-nothing', '--title=x', '--text=y', '--when=' + WHEN)
    assert code == 0

    code, out, err = home.run('devlog', 'add', 'local:a-second-log-of-the-project', '--yaml')
    assert code == 0, out + err
    second, _ = home.path_of('devlog', 'a-second-log-of-the-project')
    with open(os.path.join(second, '_desc.yaml'), 'w', encoding = 'utf-8', newline = '\n') as f:
        f.write('follows:\n  repository: %s,%s\n' % (PROJECT, home.project_uid))
    try:
        code, r = home.call('devlog', 'commit', PROJECT, '--title=x', '--text=y')
        assert code != 0 and 'names 2 logs' in r['error'], 'nothing is chosen between two'
        code, r = home.call('devlog', 'commit', LOG, '--title=x', '--text=y', '--when=' + WHEN)
        assert code == 0, 'by its own name a log is one'
    finally:
        os.remove(os.path.join(second, '_desc.yaml'))
