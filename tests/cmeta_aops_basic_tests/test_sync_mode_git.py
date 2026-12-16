"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Sync pairs of mode git (2026-12-15): a pair carries the commits of a git clone here, with their history, to a clone on
the far side - made when missing, fast-forwarded, refused when the far side has uncommitted changes, other commits or
another history (--force takes over the first two and keeps them there: a stash, a ref), a dry run says the range. A
file pair and a git pair never work on one folder. Offline: the far side is a folder here; the script a host runs for
the far side is run by a POSIX shell here when there is one (Git for Windows' sh on Windows).
"""

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='git is not on the PATH')


@pytest.fixture(autouse=True)
def plain_git(tmp_path_factory, monkeypatch):
    """git without the person's own settings (a signing key, a default branch, hooks): an empty global config."""
    config = tmp_path_factory.mktemp('gitconfig') / 'config'
    config.write_text('')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(config))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')


def git(cwd, *args):
    p = subprocess.run(['git', '-C', str(cwd), '-c', 'user.name=Test', '-c', 'user.email=test@example.org',
                        '-c', 'commit.gpgsign=false', *args],
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def commit(repo, name, text):
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(text)
    git(repo, 'add', name)
    git(repo, 'commit', '-q', '-m', 'change ' + name)
    return git(repo, 'rev-parse', 'HEAD')


def clone_here(folder, first='one\n'):
    """A git clone with two commits on main."""
    folder.mkdir(parents=True)
    git(folder, 'init', '-q')
    git(folder, 'symbolic-ref', 'HEAD', 'refs/heads/main')
    commit(folder, 'README.md', first)
    commit(folder, 'docs/a.md', 'a\n')
    return folder


def pair(cm, src, far, **extra):
    name = 'test-git-sync-' + uuid.uuid4().hex[:8]
    r = cm.access({'category': 'sync', 'command': 'get', 'arg1': 'local:' + name})
    assert r['return'] == 0, r
    desc = {'mode': 'git', 'source': {'path': str(src)}, 'destination': {'path': str(far)}, **extra}
    r = cm.utils.files.safe_write_file(str(Path(r['artifact']['path']) / '_desc.yaml'), desc)
    assert r['return'] == 0
    return name


def file_pair(cm, a, b, **extra):
    return pair(cm, a, b, mode='bisync', **extra)


def run(cm, name, **extra):
    return cm.access({'category': 'task', 'command': 'run', 'arg1': 'sync', 'name': name, 'quiet': True, **extra})


def last_result(cm, name):
    r = run(cm, name, plan=True)
    found = cm.access({'category': 'result', 'command': 'find', 'arg1': 'local:sync--' + name + '--' + r['plans'][0]['uid']})
    root = Path(found['artifacts'][0]['path'])
    return (json.loads((root / 'last-result.json').read_text(encoding='utf-8')),
            json.loads((root / 'state.json').read_text(encoding='utf-8')) if (root / 'state.json').exists() else {})


def test_plan_says_the_branch_the_range_and_that_uncommitted_changes_stay(cm, tmp_path, capsys):
    src = clone_here(tmp_path / 'src')
    (src / 'README.md').write_text('changed here\n')
    name = pair(cm, src, tmp_path / 'far')
    r = run(cm, name, plan=True, con=True)
    assert r['return'] == 0, r
    p = r['plans'][0]
    assert p['mode'] == 'git' and p['branch'] == '' and p['git']['branch'] == 'main'
    assert p['git']['commits'] == 2 and p['git']['files'] == 2 and p['git']['dirty'] == 1
    out = capsys.readouterr().out
    assert "main (the source's current branch)" in out and 'NOT carried' in out and 'no run yet' in out
    assert not (tmp_path / 'far').exists()


@pytest.mark.parametrize('extra,message', [
    ({'repos': ['local']}, 'not files: repos is for the file modes'),
    ({'exclude': ['*.tmp'], 'transfers': 8}, 'exclude, transfers are for the file modes'),
    ({'branch': '-x'}, 'branch is the name'),
    ({'branch': 'a..b'}, 'branch is the name'),
    ({'branch': 'a b'}, 'branch is the name'),
    ({'source': {'host': 'some-host', 'path': '~/repo'}}, 'on this machine'),
    ({'reindex': 'yes'}, 'reindex must be'),
])
def test_bad_git_pairs_fail_before_anything(cm, tmp_path, extra, message):
    src = clone_here(tmp_path / 'src')
    r = run(cm, pair(cm, src, tmp_path / 'far', **extra), plan=True)
    assert r['return'] != 0 and message in r['error'], r
    assert not (tmp_path / 'far').exists()


def test_a_file_pair_has_no_branch_and_no_force(cm, tmp_path):
    name = file_pair(cm, tmp_path / 'a', tmp_path / 'b', branch='main')
    r = run(cm, name, plan=True)
    assert r['return'] != 0 and 'branch is a word of mode git' in r['error']
    name = file_pair(cm, tmp_path / 'a', tmp_path / 'b')
    r = run(cm, name, plan=True, force=True)
    assert r['return'] != 0 and '--force is a word of mode git' in r['error']


def test_the_destination_is_never_inside_the_source(cm, tmp_path):
    src = clone_here(tmp_path / 'src')
    r = run(cm, pair(cm, src, src / 'copy'), plan=True)
    assert r['return'] != 0 and 'two folders' in r['error']


def test_create_then_dry_run_range_then_fast_forward(cm, tmp_path, capsys):
    src = clone_here(tmp_path / 'src')
    far = tmp_path / 'far'
    first = git(src, 'rev-parse', 'HEAD')
    name = pair(cm, src, far)

    r = run(cm, name)
    assert r['return'] == 0, r
    res = r['results'][0]
    assert res['status'] == 'ok' and res['verdict']['word'] == 'SUCCESS'
    assert res['summary']['action'] == 'create' and res['summary']['commits'] == 2 and res['summary']['files'] == 2
    assert git(far, 'rev-parse', 'HEAD') == first and git(far, 'rev-list', '--count', 'HEAD') == '2'
    assert git(far, 'symbolic-ref', '--short', 'HEAD') == 'main' and git(far, 'status', '--porcelain') == ''
    assert (far / 'docs' / 'a.md').read_text() == 'a\n'
    assert not list((far / '.git').glob('cmeta-sync-*.bundle'))

    commit(src, 'docs/b.md', 'b\n')
    new = commit(src, 'README.md', 'two\n')
    capsys.readouterr()
    r = run(cm, name, dry_run=True, con=True)
    assert r['return'] == 0, r
    res = r['results'][0]
    assert res['preview'] and res['summary'] == dict(res['summary'], action='ff', old=first, new=new, commits=2, files=2)
    assert '%s..%s (main): 2 commits, 2 files would travel' % (first[:10], new[:10]) in capsys.readouterr().out
    assert git(far, 'rev-parse', 'HEAD') == first

    r = run(cm, name)
    assert r['return'] == 0, r
    assert r['results'][0]['summary']['action'] == 'ff'
    assert git(far, 'rev-parse', 'HEAD') == new and (far / 'docs' / 'b.md').read_text() == 'b\n'

    r = run(cm, name)
    assert r['return'] == 0 and r['results'][0]['summary'] == dict(r['results'][0]['summary'], action='same', commits=0)
    result, state = last_result(cm, name)
    assert result['verdict']['word'] == 'SUCCESS' and state['far_head'] == new and state['branch'] == 'main'

    # --plan reads no far side: the range since the far head the last run left
    newest = commit(src, 'docs/c.md', 'c\n')
    p = run(cm, name, plan=True)['plans'][0]
    assert p['git']['last_far_head'] == new and p['git']['head'] == newest and p['git']['commits'] == 1


def test_a_named_branch_and_a_far_clone_on_another_branch(cm, tmp_path):
    src = clone_here(tmp_path / 'src')
    git(src, 'checkout', '-q', '-b', 'site')
    site = commit(src, 'site.md', 's\n')
    git(src, 'checkout', '-q', 'main')
    far = tmp_path / 'far'
    name = pair(cm, src, far, branch='site')
    assert run(cm, name)['return'] == 0
    assert git(far, 'rev-parse', 'HEAD') == site and git(far, 'symbolic-ref', '--short', 'HEAD') == 'site'
    # the same far clone, carried by a pair of the source's current branch: refused, it has another one checked out
    r = run(cm, pair(cm, src, far))
    assert r['return'] != 0 and 'has site checked out, not main' in r['error']


def test_uncommitted_changes_of_the_source_stay_here(cm, tmp_path):
    src = clone_here(tmp_path / 'src')
    (src / 'README.md').write_text('not committed\n')
    far = tmp_path / 'far'
    r = run(cm, pair(cm, src, far))
    assert r['return'] == 0, r
    assert (far / 'README.md').read_text() == 'one\n'
    assert 'NOT carried' in r['results'][0]['verdict']['text']


def test_refuses_a_far_clone_with_uncommitted_changes_unless_forced(cm, tmp_path):
    src = clone_here(tmp_path / 'src')
    far = tmp_path / 'far'
    name = pair(cm, src, far)
    assert run(cm, name)['return'] == 0
    old = git(far, 'rev-parse', 'HEAD')
    (far / 'README.md').write_text('edited there\n')
    new = commit(src, 'docs/b.md', 'b\n')

    r = run(cm, name)
    assert r['return'] != 0 and '1 uncommitted change (git status there)' in r['error'] and '--force' in r['error']
    assert git(far, 'rev-parse', 'HEAD') == old and (far / 'README.md').read_text() == 'edited there\n'
    result, _ = last_result(cm, name)
    assert result['status'] == 'failed' and result['verdict']['word'] == 'FAILED'

    r = run(cm, name, force=True)
    assert r['return'] == 0, r
    assert git(far, 'rev-parse', 'HEAD') == new and git(far, 'status', '--porcelain') == ''
    assert (far / 'README.md').read_text() == 'one\n' and 'cmeta sync' in git(far, 'stash', 'list')
    assert r['results'][0]['summary']['stashed']


@pytest.mark.parametrize('src_moves', [True, False])
def test_refuses_a_far_branch_with_its_own_commits_unless_forced(cm, tmp_path, src_moves):
    src = clone_here(tmp_path / 'src')
    far = tmp_path / 'far'
    name = pair(cm, src, far)
    assert run(cm, name)['return'] == 0
    theirs = commit(far, 'there.md', 'made there\n')
    new = commit(src, 'docs/b.md', 'b\n') if src_moves else git(src, 'rev-parse', 'HEAD')

    r = run(cm, name, dry_run=True)
    assert r['return'] != 0 and ('diverged' if src_moves else '1 commit the source lacks') in r['error'], r
    r = run(cm, name)
    assert r['return'] != 0 and git(far, 'rev-parse', 'HEAD') == theirs

    r = run(cm, name, force=True)
    assert r['return'] == 0, r
    assert git(far, 'rev-parse', 'HEAD') == new and not (far / 'there.md').exists()
    kept = r['results'][0]['summary']['kept']
    assert kept.startswith('refs/cmeta-sync/before-') and git(far, 'rev-parse', kept) == theirs


def test_refuses_another_history_even_forced(cm, tmp_path):
    src = clone_here(tmp_path / 'src')
    far = clone_here(tmp_path / 'far', first='another repository\n')
    theirs = git(far, 'rev-parse', 'HEAD')
    name = pair(cm, src, far)
    for force in (False, True):
        r = run(cm, name, force=force)
        assert r['return'] != 0 and 'another history' in r['error'] and 'another repository' in r['error'], r
    assert git(far, 'rev-parse', 'HEAD') == theirs


def test_a_folder_of_files_becomes_a_clone_only_with_force(cm, tmp_path):
    """The folder a file sync filled, without history: taken over only with --force; its files that differ from the
    commit go to a stash, the others stay."""
    src = clone_here(tmp_path / 'src')
    far = tmp_path / 'far'
    far.mkdir()
    (far / 'README.md').write_text('an older copy\n')
    (far / 'local-only.txt').write_text('mine\n')
    name = pair(cm, src, far)
    r = run(cm, name)
    assert r['return'] != 0 and 'holds files (2 at its top) but no git clone' in r['error'] and '--force' in r['error']
    assert not (far / '.git').exists()

    r = run(cm, name, force=True)
    assert r['return'] == 0, r
    assert git(far, 'rev-parse', 'HEAD') == git(src, 'rev-parse', 'HEAD') and git(far, 'status', '--porcelain', '-uno') == ''
    assert (far / 'README.md').read_text() == 'one\n' and (far / 'docs' / 'a.md').read_text() == 'a\n'
    assert (far / 'local-only.txt').read_text() == 'mine\n' and 'cmeta sync' in git(far, 'stash', 'list')


def test_the_source_must_be_a_clone_on_a_branch(cm, tmp_path):
    plain = tmp_path / 'plain'
    plain.mkdir()
    r = run(cm, pair(cm, plain, tmp_path / 'far'))
    assert r['return'] != 0 and 'is not a git clone' in r['error']
    src = clone_here(tmp_path / 'src')
    git(src, 'checkout', '-q', '--detach')
    r = run(cm, pair(cm, src, tmp_path / 'far2'))
    assert r['return'] != 0 and 'detached HEAD' in r['error']
    r = run(cm, pair(cm, src, tmp_path / 'far3', branch='nothere'))
    assert r['return'] != 0 and 'no branch nothere' in r['error']
    assert not (tmp_path / 'far').exists() and not (tmp_path / 'far2').exists()


def test_a_git_pair_and_a_file_pair_never_share_a_folder(cm, tmp_path):
    src = clone_here(tmp_path / 'src')
    far = tmp_path / 'far'
    git_pair = pair(cm, src, far)
    files = file_pair(cm, tmp_path / 'elsewhere', tmp_path / 'far' / 'docs')
    for name in (git_pair, files):
        r = run(cm, name, plan=True)
        assert r['return'] != 0 and 'never both' in r['error'] and git_pair in r['error'] and files in r['error'], r
    cm.access({'category': 'sync', 'command': 'rm', 'arg1': files, 'force': True})

    # over the source: refused, unless the file pair leaves .git out
    files = file_pair(cm, src, tmp_path / 'copy')
    r = run(cm, git_pair, plan=True)
    assert r['return'] != 0 and 'never both' in r['error'] and "exclude: ['.git/**'" in r['error']
    cm.access({'category': 'sync', 'command': 'rm', 'arg1': files, 'force': True})
    file_pair(cm, src, tmp_path / 'copy', exclude=['.git/**', '**/.git/**'])
    assert run(cm, git_pair, plan=True)['return'] == 0


A, B, R = 'a' * 40, 'b' * 40, 'c' * 40
CLONE = {'kind': 'clone', 'entries': 2, 'dirty': 0, 'head_ref': 'refs/heads/main', 'branch_head': A, 'roots': [R]}


@pytest.mark.parametrize('far,rel,action,refused', [
    ({'kind': 'missing'}, {}, 'create', ''),
    ({'kind': 'empty'}, {}, 'create', ''),
    ({'kind': 'files', 'entries': 3}, {}, None, 'holds files (3 at its top)'),
    ({'kind': 'bare'}, {}, None, 'bare repository'),
    ({'kind': 'notdir'}, {}, None, 'is a file'),
    ({'nogit': True}, {}, None, 'install git there'),
    ({'kind': 'clone', 'error': 'fatal: detected dubious ownership in repository'}, {}, None, 'safe.directory'),
    (CLONE, {'how': 'behind', 'known': True}, 'ff', ''),
    (dict(CLONE, branch_head=B), {}, 'same', ''),
    (dict(CLONE, branch_head=B, dirty=2), {}, None, '2 uncommitted changes'),
    (CLONE, {'how': 'ahead', 'known': False, 'by': 3}, None, '3 commits the source lacks'),
    (CLONE, {'how': 'unknown', 'known': False}, None, "not in the source's history"),
    (CLONE, {'how': 'diverged', 'known': True}, None, 'diverged'),
    (dict(CLONE, roots=['d' * 40]), {}, None, 'another history'),
    (dict(CLONE, head_ref='refs/heads/other'), {}, None, 'has other checked out, not main'),
    (dict(CLONE, head_ref=''), {}, None, 'has a detached HEAD checked out'),
    ({'kind': 'clone', 'entries': 0, 'dirty': 0, 'head_ref': 'refs/heads/master', 'branch_head': '', 'roots': []}, {},
     'create', ''),
    ({'kind': 'clone', 'entries': 1, 'dirty': 0, 'head_ref': 'refs/heads/main', 'branch_head': '', 'roots': []}, {},
     None, 'a clone without commits'),
    # a branch head with no first commit read (a failed listing) is never taken for an empty clone
    (dict(CLONE, roots=[]), {}, None, "not in the source's history"),
])
def test_what_a_run_does_by_what_the_far_side_holds(task_namespace, far, rel, action, refused):
    git_move = task_namespace('sync')['git_move']
    src = {'branch': 'main', 'head': B, 'roots': [R], 'dirty': 0}
    out = git_move(src, far, rel, False)
    assert (out['action'] or None) == action and (refused in ' '.join(out['refused']) if refused else not out['refused']), out
    forced = git_move(src, far, rel, True)
    never = ('bare', 'is a file', 'install git', 'safe.directory', 'another history', 'checked out')
    if refused and not any(w in refused for w in never):
        assert not forced['refused'] and forced['action'] in ('adopt', 'force'), forced
    elif refused:
        assert forced['refused'], forced


def test_the_far_repository_is_reindexed_with_the_cx_the_pair_names(task_namespace):
    reindex_targets = task_namespace('sync')['reindex_targets']
    plan = {'mode': 'git', 'reindex': True, 'repos': None,
            'source': {'path': '/here/src', 'remote': False},
            'destination': {'path': ':sftp:SITE/home/repos/my-repo', 'remote': True, 'host': 'h', 'cx': '~/SITE/venv/bin/cx'}}
    assert reindex_targets(plan, {'docs'}) == [{'side': 'destination', 'remote': True, 'host': 'h', 'home': 'SITE/home',
                                               'repos': ['my-repo'], 'cx': '~/SITE/venv/bin/cx'}]
    assert reindex_targets(plan, set()) == [] and reindex_targets(dict(plan, reindex=False), {'docs'}) == []


# --- the far side's script, as a host runs it (here by a POSIX shell) -------------------------------------------------

def posix_shell():
    """A POSIX shell here: /bin/sh, or on Windows the sh of Git for Windows (beside git), else None."""
    if os.name != 'nt':
        return shutil.which('sh')
    p = subprocess.run(['git', '--exec-path'], stdout=subprocess.PIPE, text=True)
    root = Path(p.stdout.strip()).parents[2] if p.returncode == 0 else None
    for sh in ([root / 'usr' / 'bin' / 'sh.exe', root / 'bin' / 'sh.exe'] if root else []):
        if sh.is_file():
            return str(sh)
    return None


def sh_path(folder):
    """A folder as an absolute path of that shell (on Windows the drive as MSYS writes it: /x/...)."""
    p = Path(folder).as_posix()
    return '/' + p[0].lower() + p[2:] if os.name == 'nt' and p[1:2] == ':' else p


def run_far(script):
    """The script on the stdin of a shell, as the host category runs it (bash -l -s there)."""
    p = subprocess.run([posix_shell(), '-s'], input=script.encode('utf-8'), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    return p.returncode, p.stdout.decode('utf-8', 'replace'), p.stderr.decode('utf-8', 'replace')


needs_sh = pytest.mark.skipif(posix_shell() is None, reason='no POSIX shell here')


@needs_sh
def test_the_far_sides_script_answers_what_this_side_reads(task_namespace, tmp_path):
    ns = task_namespace('sync')
    src = clone_here(tmp_path / 'src')
    head = git(src, 'rev-parse', 'HEAD')
    far = tmp_path / 'far'
    where = ':sftp:' + sh_path(far)

    def probe(new=''):
        rc, out, err = run_far(ns['far_probe_script'](where, 'main', new))
        assert rc == 0, err
        fields = ns['parse_far'](out)
        here = ns['far_probe_here'](str(far), 'main', new)
        assert fields == here, (fields, here)
        return fields

    assert probe() == {'kind': 'missing'}
    far.mkdir()
    assert probe() == {'kind': 'empty'}
    (far / 'x.txt').write_text('x')
    assert probe() == {'kind': 'files', 'entries': 1}
    (far / 'x.txt').unlink()

    rc, out, err = run_far(ns['far_prepare_script'](where, 'main'))
    assert rc == 0 and ns['parse_far'](out) == {'ready': True}, err
    src_info = {'path': str(src), 'branch': 'main', 'head': head, 'roots': git(src, 'rev-list', '--max-parents=0', 'HEAD').split()}
    move = {'action': 'create', 'old': '', 'known': False}
    ns['git_bundle'](src_info, move, far / '.git' / 'cmeta-sync-run1.bundle')
    rc, out, err = run_far(ns['far_apply_script'](where, 'main', 'create', '', head, 'cmeta-sync-run1.bundle', 'run1', 'msg'))
    assert rc == 0, err
    assert ns['parse_far'](out) == {'head': head, 'dirty': 0} and not (far / '.git' / 'cmeta-sync-run1.bundle').exists()
    got = probe()
    assert got['kind'] == 'clone' and got['branch_head'] == head and got['head_ref'] == 'refs/heads/main'
    assert got['dirty'] == 0 and got['roots'] == src_info['roots']

    # a fast-forward; then a far side that changed under the run is refused by the script itself
    new = commit(src, 'docs/b.md', 'b\n')
    src_info['head'] = new
    move = {'action': 'ff', 'old': head, 'known': True}
    ns['git_bundle'](src_info, move, far / '.git' / 'cmeta-sync-run2.bundle')
    (far / 'README.md').write_text('edited there\n')
    rc, out, _ = run_far(ns['far_apply_script'](where, 'main', 'ff', head, new, 'cmeta-sync-run2.bundle', 'run2', 'msg'))
    assert rc == 3 and 'uncommitted changes' in ns['parse_far'](out)['error']
    assert git(far, 'rev-parse', 'HEAD') == head and not (far / '.git' / 'cmeta-sync-run2.bundle').exists()
    git(far, 'checkout', '--', 'README.md')
    ns['git_bundle'](src_info, move, far / '.git' / 'cmeta-sync-run3.bundle')
    rc, out, err = run_far(ns['far_apply_script'](where, 'main', 'ff', head, new, 'cmeta-sync-run3.bundle', 'run3', 'msg'))
    assert rc == 0 and ns['parse_far'](out)['head'] == new, (out, err)

    # forced over a commit made there: the old head kept, uncommitted changes stashed
    theirs = commit(far, 'there.md', 't\n')
    assert probe(new)['ahead_by'] == 1 and probe(head)['ahead_by'] == 2 and 'ahead_by' not in probe('0' * 40)
    (far / 'README.md').write_text('edited there\n')
    move = {'action': 'force', 'old': theirs, 'known': False}
    ns['git_bundle'](src_info, move, far / '.git' / 'cmeta-sync-run4.bundle')
    rc, out, err = run_far(ns['far_apply_script'](where, 'main', 'force', theirs, new, 'cmeta-sync-run4.bundle', 'run4',
                                                  'cmeta sync test'))
    fields = ns['parse_far'](out)
    assert rc == 0 and fields['head'] == new and fields['stashed'] and fields['kept'] == 'refs/cmeta-sync/before-run4', (out, err)
    assert git(far, 'rev-parse', 'refs/cmeta-sync/before-run4') == theirs and 'cmeta sync test' in git(far, 'stash', 'list')


@needs_sh
def test_a_run_to_a_host_goes_through_its_script_and_rclone(cm, tmp_path, task_namespace, monkeypatch):
    """The orchestration of a far side on a host, offline: the host's script run by a shell here, rclone's copy a
    copy here - create, then a fast-forward, the verdict and the record."""
    ns = task_namespace('sync')
    task = ns['CTask'].__new__(ns['CTask'])
    task.cm = cm
    task.cmeta = {'uses_categories': {'result': 'result,6567e4df4d04488a', 'cache': 'cache,1ebdcc1cc30c4022',
                                      'host': 'host,e4e49c251c814f6d', 'sync': 'sync,5232474161e24333'}}
    scripts = []

    def far_script(ctx, plan, script, log):
        scripts.append(script)
        rc, out, err = run_far(script)
        fields = ns['parse_far'](out)
        assert fields is not None, err
        return dict(fields, returncode=rc)

    sent = []

    def send_bundle(ctx, plan, bundle, log):
        sent.append(Path(bundle).name)
        shutil.copyfile(bundle, far / '.git' / Path(bundle).name)

    task.far_script, task.send_bundle = far_script, send_bundle
    src = clone_here(tmp_path / 'src')
    far = tmp_path / 'far'
    uid = uuid.uuid4().hex[:16]
    plan = dict(alias='test-git-remote', uid=uid, state_ref='local:sync--test-git-remote--' + uid, mode='git', branch='',
                source=dict(path=str(src), remote=False, host='local', identity='local', target=''),
                destination=dict(path=':sftp:' + sh_path(far), remote=True, host='h', identity='h-uid', target='u@h',
                                 ssh='ssh u@h'),
                filters=[], own_filters=[], reindex=True, repos=None)
    ctx = {'control': {'quiet': True}}

    r = task.execute_git(ctx, plan, False)
    assert r['status'] == 'ok' and r['summary']['action'] == 'create', r
    assert len(scripts) == 3 and 'git -C "$P" init -q' in scripts[1] and len(sent) == 1
    assert git(far, 'rev-parse', 'HEAD') == git(src, 'rev-parse', 'HEAD')

    new = commit(src, 'docs/b.md', 'b\n')
    r = task.execute_git(ctx, plan, True)
    assert r['preview'] and r['summary']['action'] == 'ff' and r['summary']['commits'] == 1 and len(sent) == 1
    r = task.execute_git(ctx, plan, False)
    assert r['status'] == 'ok' and r['summary']['action'] == 'ff' and git(far, 'rev-parse', 'HEAD') == new
    assert len(sent) == 2 and not list((far / '.git').glob('cmeta-sync-*.bundle'))
    assert 'carried' in r['verdict']['text'] and 'SUCCESS' in Path(r['log']).read_text(encoding='utf-8')
