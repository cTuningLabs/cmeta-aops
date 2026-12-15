"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Sync pairs of mode git carry the tags of the branch (2026-12-15): a version with a name is a tag, and a site's git door
serves the tags of its clone. The tags that point into the carried branch's history travel with it, annotated and
lightweight (tags: no in the pair: none); the plan and the dry run name them; a new tag alone is a run; a tag the far
side has at another commit is refused and never moved (--force moves it and keeps the old one there under a ref); a
tag deleted here stays there. Offline, as test_sync_mode_git.py: the far side is a folder here, and the script a host
runs for the far side is run by a POSIX shell here.
"""

import shutil
import uuid
from pathlib import Path

import pytest

from test_sync_mode_git import (clone_here, commit, file_pair, git, last_result, needs_sh, pair,  # noqa: F401
                                plain_git, run, run_far, sh_path)

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='git is not on the PATH')


def tag(repo, name, at='HEAD', message=None):
    """A lightweight tag, or an annotated one (message) -> the object the tag names."""
    git(repo, 'tag', *(['-a', '-m', message] if message else []), name, at)
    return git(repo, 'rev-parse', 'refs/tags/' + name)


def tags_of(repo):
    """{name: the object the tag names} of a clone."""
    out = git(repo, 'for-each-ref', '--format=%(refname:strip=2) %(objectname)', 'refs/tags')
    return dict(line.split() for line in out.splitlines())


def released(tmp_path):
    """A clone with three commits on main: v0.1.0 (annotated) at the first, v0.1.1 (lightweight) at the second, and a
    tag of a commit that only another branch holds."""
    src = clone_here(tmp_path / 'src')
    first, second = git(src, 'rev-parse', 'HEAD~1'), git(src, 'rev-parse', 'HEAD')
    tag(src, 'v0.1.0', first, 'the first release')
    tag(src, 'v0.1.1', second)
    git(src, 'checkout', '-q', '-b', 'side', first)
    commit(src, 'side.md', 's\n')
    tag(src, 'side-only')
    git(src, 'checkout', '-q', 'main')
    commit(src, 'docs/b.md', 'b\n')
    return src


def test_plan_names_the_tags_and_says_what_happens_to_them(cm, tmp_path, capsys):
    src = released(tmp_path)
    name = pair(cm, src, tmp_path / 'far')
    r = run(cm, name, plan=True, con=True)
    assert r['return'] == 0, r
    p = r['plans'][0]
    assert p['tags'] is True and p['git']['tags'] == ['v0.1.0', 'v0.1.1'] and p['git']['tags_new'] == ['v0.1.0', 'v0.1.1']
    out = capsys.readouterr().out
    assert '3 commits, 3 files, 2 tags (v0.1.0, v0.1.1)' in out
    assert "tags: the ones that point into the branch's history travel too (2 here)" in out
    assert 'refused, never moved' in out and 'a tag deleted here is NOT deleted there' in out
    assert 'side-only' not in out and not (tmp_path / 'far').exists()

    r = run(cm, pair(cm, src, tmp_path / 'far2', tags=False), plan=True, con=True)
    assert r['return'] == 0 and r['plans'][0]['tags'] is False and r['plans'][0]['git']['tags'] is None
    out = capsys.readouterr().out
    assert 'tags: NOT carried (tags: no in the pair)' in out and 'v0.1.0' not in out


def test_the_word_tags_is_yes_or_no_and_of_mode_git_alone(cm, tmp_path):
    src = clone_here(tmp_path / 'src')
    r = run(cm, pair(cm, src, tmp_path / 'far', tags='some'), plan=True)
    assert r['return'] != 0 and 'yes (the default) or no' in r['error'], r
    r = run(cm, file_pair(cm, tmp_path / 'a', tmp_path / 'b', tags=False), plan=True)
    assert r['return'] != 0 and 'tags is a word of mode git' in r['error'], r


def test_a_new_clone_gets_the_tags_of_the_branch_annotated_and_lightweight(cm, tmp_path):
    src = released(tmp_path)
    far = tmp_path / 'far'
    r = run(cm, pair(cm, src, far))
    assert r['return'] == 0, r
    res = r['results'][0]
    assert res['summary']['action'] == 'create' and res['summary']['tags'] == ['v0.1.0', 'v0.1.1']
    assert '3 commits, 3 files, 2 tags (v0.1.0, v0.1.1) carried' in res['verdict']['text']
    here = tags_of(src)
    assert tags_of(far) == {n: here[n] for n in ('v0.1.0', 'v0.1.1')}         # never the tag of the other branch
    assert git(far, 'cat-file', '-t', 'v0.1.0') == 'tag' and git(far, 'cat-file', '-t', 'v0.1.1') == 'commit'
    assert 'the first release' in git(far, 'cat-file', '-p', 'v0.1.0')
    assert git(far, 'describe', '--tags') == 'v0.1.1-1-g' + git(far, 'rev-parse', '--short', 'HEAD')
    # nothing of the run is left there: no bundle, no name of the run
    assert not list((far / '.git').glob('cmeta-sync-*.bundle')) and git(far, 'for-each-ref', 'refs/cmeta-sync') == ''


def test_a_new_tag_alone_is_a_run(cm, tmp_path, capsys):
    src = released(tmp_path)
    far = tmp_path / 'far'
    name = pair(cm, src, far)
    assert run(cm, name)['return'] == 0
    head = git(src, 'rev-parse', 'HEAD')

    # a lightweight tag at the head: no commit, no object - a run all the same
    tag(src, 'v0.2.0')
    p = run(cm, name, plan=True)['plans'][0]
    assert p['git']['commits'] == 0 and p['git']['tags_new'] == ['v0.2.0']
    capsys.readouterr()
    r = run(cm, name, dry_run=True, con=True)
    assert r['return'] == 0 and r['results'][0]['summary']['tags'] == ['v0.2.0'], r
    assert 'the far clone is at %s (main): 0 commits, 1 tag (v0.2.0) would travel' % head[:10] in capsys.readouterr().out
    assert 'v0.2.0' not in tags_of(far)
    r = run(cm, name)
    assert r['return'] == 0, r
    res = r['results'][0]
    assert res['summary'] == dict(res['summary'], action='same', commits=0, files=0, tags=['v0.2.0'], tags_moved=[])
    assert '0 commits, 1 tag (v0.2.0) carried' in res['verdict']['text'] and 'reindexed' not in res
    assert tags_of(far)['v0.2.0'] == head and git(far, 'rev-parse', 'HEAD') == head
    assert 'no bundle' in Path(res['log']).read_text(encoding='utf-8')

    # an annotated tag of an older commit: its tag object travels, alone
    old = git(src, 'rev-parse', 'HEAD~1')
    obj = tag(src, 'v0.1.2', old, 'a release named later')
    r = run(cm, name)
    assert r['return'] == 0 and r['results'][0]['summary']['tags'] == ['v0.1.2'], r
    assert tags_of(far)['v0.1.2'] == obj and git(far, 'rev-parse', 'v0.1.2^{commit}') == old
    assert 'bundle: cmeta-sync-' in Path(r['results'][0]['log']).read_text(encoding='utf-8')
    assert git(far, 'for-each-ref', 'refs/cmeta-sync') == '' and git(far, 'status', '--porcelain') == ''

    r = run(cm, name)
    assert r['return'] == 0 and 'nothing to carry' in r['results'][0]['verdict']['text']
    _, state = last_result(cm, name)
    assert state['tags'] == {n: o for n, o in tags_of(src).items() if n != 'side-only'} == tags_of(far)
    assert run(cm, name, plan=True)['plans'][0]['git']['tags_new'] == []


def test_new_commits_travel_with_their_tag(cm, tmp_path, capsys):
    src = released(tmp_path)
    far = tmp_path / 'far'
    name = pair(cm, src, far)
    assert run(cm, name)['return'] == 0
    old = git(src, 'rev-parse', 'HEAD')
    new = commit(src, 'docs/c.md', 'c\n')
    obj = tag(src, 'v0.2.0', message='the second release')
    capsys.readouterr()
    r = run(cm, name, dry_run=True, con=True)
    assert r['return'] == 0, r
    assert '%s..%s (main): 1 commit, 1 file, 1 tag (v0.2.0) would travel' % (old[:10], new[:10]) in capsys.readouterr().out
    r = run(cm, name)
    assert r['return'] == 0 and r['results'][0]['summary']['action'] == 'ff', r
    assert git(far, 'rev-parse', 'HEAD') == new and tags_of(far)['v0.2.0'] == obj
    assert git(far, 'describe', '--tags') == 'v0.2.0'


def test_a_tag_that_is_at_another_commit_there_is_refused_and_never_moved(cm, tmp_path):
    src = released(tmp_path)
    far = tmp_path / 'far'
    name = pair(cm, src, far)
    assert run(cm, name)['return'] == 0
    was, head_was = tags_of(far)['v0.1.1'], git(far, 'rev-parse', 'HEAD')
    # the release is named again here, at a new commit
    new = commit(src, 'docs/c.md', 'c\n')
    git(src, 'tag', '-f', 'v0.1.1', new)

    for dry in (True, False):
        r = run(cm, name, dry_run=dry)
        assert r['return'] != 0, r
        assert 'the tag v0.1.1 is at %s there and at %s here' % (was[:10], new[:10]) in r['error']
        assert 'never moved silently' in r['error'] and 'git tag -f v0.1.1 ' + was[:10] in r['error']
        assert '--force' in r['error'] and 'refs/cmeta-sync/tags-before-<run id>/v0.1.1' in r['error']
    # nothing changed there: not the tag, and not the branch either
    assert tags_of(far)['v0.1.1'] == was and git(far, 'rev-parse', 'HEAD') == head_was
    result, _ = last_result(cm, name)
    assert result['status'] == 'failed' and result['verdict']['word'] == 'FAILED'

    r = run(cm, name, force=True)
    assert r['return'] == 0, r
    res = r['results'][0]
    assert tags_of(far)['v0.1.1'] == new and git(far, 'rev-parse', 'HEAD') == new
    assert res['summary']['tags_moved'] == ['v0.1.1'] and len(res['summary']['kept_tags']) == 1
    kept = res['summary']['kept_tags'][0]
    assert kept.startswith('refs/cmeta-sync/tags-before-') and kept.endswith('/v0.1.1')
    assert git(far, 'rev-parse', kept) == was and kept in res['verdict']['text']
    # the branch only went forward: no far head was kept
    assert res['summary']['kept'] == '' and res['summary']['action'] == 'ff'

    r = run(cm, name)
    assert r['return'] == 0 and 'nothing to carry' in r['results'][0]['verdict']['text']


def test_a_forced_run_keeps_the_far_head_and_the_far_tag_side_by_side(cm, tmp_path):
    """git cannot keep a ref and names under it: the far head (refs/cmeta-sync/before-<run id>) and a moved tag
    (refs/cmeta-sync/tags-before-<run id>/<tag>) of one forced run are both kept."""
    src = released(tmp_path)
    far = tmp_path / 'far'
    name = pair(cm, src, far)
    assert run(cm, name)['return'] == 0
    theirs = commit(far, 'there.md', 'made there\n')
    was = tags_of(far)['v0.1.1']
    new = commit(src, 'docs/c.md', 'c\n')
    git(src, 'tag', '-f', 'v0.1.1', new)
    r = run(cm, name)
    assert r['return'] != 0 and 'diverged' in r['error']
    r = run(cm, name, force=True)
    assert r['return'] == 0, r
    s = r['results'][0]['summary']
    assert s['kept'].startswith('refs/cmeta-sync/before-') and git(far, 'rev-parse', s['kept']) == theirs
    assert git(far, 'rev-parse', s['kept_tags'][0]) == was and tags_of(far)['v0.1.1'] == new
    assert git(far, 'rev-parse', 'HEAD') == new


def test_a_lightweight_tag_named_again_as_an_annotated_one_is_another_tag(cm, tmp_path):
    src = released(tmp_path)
    far = tmp_path / 'far'
    name = pair(cm, src, far)
    assert run(cm, name)['return'] == 0
    was = tags_of(far)['v0.1.1']
    git(src, 'tag', '-f', '-a', '-m', 'now with words', 'v0.1.1', was)
    r = run(cm, name)
    assert r['return'] != 0 and 'another tag object there than here, of the same commit ' + was[:10] in r['error'], r
    assert tags_of(far)['v0.1.1'] == was
    assert run(cm, name, force=True)['return'] == 0
    assert git(far, 'cat-file', '-t', 'v0.1.1') == 'tag' and git(far, 'rev-parse', 'v0.1.1^{commit}') == was


def test_a_tag_deleted_here_stays_there_and_a_tag_made_there_is_left(cm, tmp_path):
    src = released(tmp_path)
    far = tmp_path / 'far'
    name = pair(cm, src, far)
    assert run(cm, name)['return'] == 0
    git(src, 'tag', '-d', 'v0.1.0')
    tag(far, 'made-there')
    commit(src, 'docs/c.md', 'c\n')
    r = run(cm, name)
    assert r['return'] == 0 and r['results'][0]['summary']['tags'] == [], r
    assert sorted(tags_of(far)) == ['made-there', 'v0.1.0', 'v0.1.1']


def test_a_pair_that_says_tags_no_carries_none(cm, tmp_path):
    src = released(tmp_path)
    far = tmp_path / 'far'
    name = pair(cm, src, far, tags=False)
    r = run(cm, name)
    assert r['return'] == 0 and r['results'][0]['summary']['tags'] == [], r
    assert tags_of(far) == {} and 'tag' not in r['results'][0]['verdict']['text']
    # a far tag at another commit is not looked at either
    tag(far, 'v0.1.1', 'HEAD~2')
    commit(src, 'docs/c.md', 'c\n')
    assert run(cm, name)['return'] == 0
    _, state = last_result(cm, name)
    assert state['tags'] is None


def test_a_tag_of_a_name_a_shell_could_read_stays_here_and_is_said(cm, tmp_path):
    src = clone_here(tmp_path / 'src')
    tag(src, 'v1')
    tag(src, 'odd=name')
    far = tmp_path / 'far'
    r = run(cm, pair(cm, src, far))
    assert r['return'] == 0, r
    assert sorted(tags_of(far)) == ['v1']
    assert '1 tag NOT carried' in r['results'][0]['verdict']['text'] and 'odd=name' in r['results'][0]['verdict']['text']


def test_the_advice_sets_an_annotated_tag_back_to_the_tag_object_the_far_side_has(cm, tmp_path):
    """git tag -f <tag> <commit> would make a lightweight tag, which is another object than the annotated one there:
    the refusal names the far tag's own object, and following it ends the refusal."""
    src = released(tmp_path)
    far = tmp_path / 'far'
    name = pair(cm, src, far)
    assert run(cm, name)['return'] == 0
    was = tags_of(far)['v0.1.0']
    assert git(far, 'cat-file', '-t', was) == 'tag'
    git(src, 'tag', '-f', '-a', '-m', 'named again', 'v0.1.0', 'HEAD')
    r = run(cm, name)
    assert r['return'] != 0 and 'set this one back to what it is there (git tag -f v0.1.0 %s)' % was[:10] in r['error'], r
    git(src, 'tag', '-f', 'v0.1.0', was[:10])
    r = run(cm, name)
    assert r['return'] == 0 and tags_of(far)['v0.1.0'] == was == tags_of(src)['v0.1.0'], r


def test_a_far_branch_set_back_since_the_last_run_is_said_before_it_is_moved_forward_again(cm, tmp_path, capsys):
    src = released(tmp_path)
    far = tmp_path / 'far'
    name = pair(cm, src, far)
    assert run(cm, name)['return'] == 0
    head = git(src, 'rev-parse', 'HEAD')
    back = git(far, 'rev-parse', 'HEAD~1')
    git(far, 'reset', '-q', '--hard', back)                        # a rollback by hand, there
    capsys.readouterr()
    r = run(cm, name, dry_run=True, con=True)
    assert r['return'] == 0, r
    out = capsys.readouterr().out
    assert 'the far branch main was set back there since the last run of this pair (that run left it at %s, it is at %s now)' \
        % (head[:10], back[:10]) in out
    assert 'moves it FORWARD again' in out and 'git revert' in out and git(far, 'rev-parse', 'HEAD') == back
    r = run(cm, name)
    assert r['return'] == 0 and 'was set back there since the last run' in r['results'][0]['verdict']['text'], r
    assert git(far, 'rev-parse', 'HEAD') == head
    # an ordinary fast-forward says nothing of it
    commit(src, 'docs/c.md', 'c\n')
    r = run(cm, name)
    assert r['return'] == 0 and 'set back' not in r['results'][0]['verdict']['text']


def test_a_far_clone_parked_at_a_release_is_not_moved_forced_or_not(cm, tmp_path):
    src = released(tmp_path)
    far = tmp_path / 'far'
    name = pair(cm, src, far)
    assert run(cm, name)['return'] == 0
    git(far, 'checkout', '-q', 'v0.1.1')                           # the far side held at a release by hand
    parked = git(far, 'rev-parse', 'HEAD')
    commit(src, 'docs/c.md', 'c\n')
    for force in (False, True):
        r = run(cm, name, force=force)
        assert r['return'] != 0 and 'has a detached HEAD checked out, not main' in r['error'], r
        assert 'parked at a commit there' in r['error'] and 'git checkout main' in r['error']
        assert 'branch: a detached HEAD' not in r['error']
    assert git(far, 'rev-parse', 'HEAD') == parked
    git(far, 'checkout', '-q', 'main')
    assert run(cm, name)['return'] == 0 and git(far, 'rev-parse', 'HEAD') == git(src, 'rev-parse', 'HEAD')


A, B, C, T1, T2 = 'a' * 40, 'b' * 40, 'c' * 40, 'd' * 40, 'e' * 40


def light(commit_id):
    return {'object': commit_id, 'commit': commit_id, 'annotated': False}


def annotated(obj, commit_id):
    return {'object': obj, 'commit': commit_id, 'annotated': True}


@pytest.mark.parametrize('mine,theirs,force,names,moved,refused', [
    (None, {'v1': light(A)}, False, [], [], ''),                               # tags: no
    ({}, {'v1': light(A)}, False, [], [], ''),                                 # none here: the far one is left
    ({'v1': light(A)}, {}, False, ['v1'], [], ''),
    ({'v1': light(A), 'v2': annotated(T1, B)}, {'v1': light(A)}, False, ['v2'], [], ''),
    ({'v1': light(A)}, {'v1': light(A), 'other': light(C)}, False, [], [], ''),
    ({'v1': light(B)}, {'v1': light(A)}, False, [], [], 'the tag v1 is at aaaaaaaaaa there and at bbbbbbbbbb here'),
    ({'v1': light(B)}, {'v1': light(A)}, True, ['v1'], ['v1'], ''),
    ({'v1': annotated(T1, A)}, {'v1': light(A)}, False, [], [], 'another tag object there than here'),
    ({'v1': annotated(T2, A)}, {'v1': annotated(T1, A)}, True, ['v1'], ['v1'], ''),
    ({'v1': light(B), 'v2': light(B), 'v3': light(C)}, {'v1': light(A), 'v2': light(A)}, False, [], [],
     'the tag v1 is at aaaaaaaaaa there and at bbbbbbbbbb here; the tag v2 is at'),
    ({'v10': light(A), 'v9': light(A), 'v9.1': light(A)}, {}, False, ['v9', 'v9.1', 'v10'], [], ''),
])
def test_what_a_run_does_to_the_tags(task_namespace, mine, theirs, force, names, moved, refused):
    ns = task_namespace('sync')
    todo, said, notes, later = ns['git_tag_moves']({'tags': mine}, {'tags': theirs}, force)
    assert (refused in ' '.join(said)) if refused else not said, said
    if refused:
        assert 'never moved silently' in said[0] and '--force' in said[0]
    else:
        assert [t['name'] for t in todo] == names and [t['name'] for t in todo if t['old']] == moved and later == 0
        assert all(t['old'] == theirs[t['name']]['object'] for t in todo if t['old'])
        assert bool(moved) == any(n.startswith('forced:') for n in notes)
    # the branch's verdict stands above the tags': a run that is refused for its branch names no tag
    src = {'branch': 'main', 'head': B, 'roots': [C], 'dirty': 0, 'tags': mine}
    out = ns['git_move'](src, {'kind': 'bare', 'tags': theirs}, {}, force)
    assert out['refused'] and out['tags'] == []
    out = ns['git_move'](src, {'kind': 'missing'}, {}, force)
    assert out['action'] == 'create' and [t['name'] for t in out['tags']] == sorted(mine or {}, key=ns['by_version'])


def test_annotated_tags_beyond_a_command_line_wait_for_the_next_run(task_namespace):
    ns = task_namespace('sync')
    mine = {'v%d' % i: annotated('%040x' % i, A) for i in range(1, 7)}
    mine['light'] = light(A)
    room = ns['GIT_TAGS_ROOM']
    ns['GIT_TAGS_ROOM'] = 3 * (len('v1') + 12)
    try:
        todo, said, notes, later = ns['git_tag_moves']({'tags': mine}, {}, False)
    finally:
        ns['GIT_TAGS_ROOM'] = room
    assert not said and later == 3 and [t['name'] for t in todo] == ['light', 'v1', 'v2', 'v3']
    assert any('3 tags more travel with the next run' in n for n in notes)


def test_the_words_git_is_told_for_the_tags(task_namespace):
    ns = task_namespace('sync')
    lines = ns['tag_ref_lines']([dict(light(A), name='v1', old=''), dict(annotated(T1, B), name='v2', old=C)], 'run7')
    assert lines == ['create refs/tags/v1 ' + A,
                     'create refs/cmeta-sync/tags-before-run7/v2 ' + C,
                     'update refs/tags/v2 %s %s' % (T1, C)]
    assert ns['parse_tags']('%s refs/tags/v2\n%s refs/tags/v2^{}\n%s refs/tags/v1\nnot a line\n' % (T1, B, A)) == {
        'v2': {'object': T1, 'commit': B}, 'v1': {'object': A, 'commit': A}}
    for name, ok in (('v1.4.0', True), ('release/2026-12', True), ('pkg@1.2+b3', True), ('-x', False), ('a b', False),
                     ('a..b', False), ("it's", False), ('$(x)', False), ('v1.lock', False), ('a=b', False)):
        assert ns['git_tag_ok'](name) is ok, name


# --- the far side's script, as a host runs it (here by a POSIX shell) -------------------------------------------------

@needs_sh
def test_the_far_sides_script_reads_and_sets_the_tags(task_namespace, tmp_path):
    ns = task_namespace('sync')
    src = released(tmp_path)
    head = git(src, 'rev-parse', 'HEAD')
    far = tmp_path / 'far'
    where = ':sftp:' + sh_path(far)
    roots = git(src, 'rev-list', '--max-parents=0', 'HEAD').split()

    def source():
        return {'path': str(src), 'branch': 'main', 'head': git(src, 'rev-parse', 'HEAD'), 'roots': roots, 'dirty': 0,
                'tags': ns['git_tags'](str(src), git(src, 'rev-parse', 'HEAD'))}

    def probe():
        rc, out, err = run_far(ns['far_probe_script'](where, 'main', '', True))
        assert rc == 0, err
        fields = ns['parse_far'](out)
        assert fields == ns['far_probe_here'](str(far), 'main', '', True), fields
        return fields

    def apply(action, old, new, move, run_id):
        bundle = 'cmeta-sync-%s.bundle' % run_id
        made = ns['git_bundle'](source(), move, far / '.git' / bundle)
        rc, out, err = run_far(ns['far_apply_script'](where, 'main', action, old, new, bundle if made else '', run_id,
                                                      'msg', move['tags']))
        return rc, ns['parse_far'](out), made

    # a new clone with its two tags
    assert ns['parse_far'](run_far(ns['far_prepare_script'](where, 'main'))[1]) == {'ready': True}
    move = ns['git_move'](source(), {'kind': 'empty'}, {}, False)
    assert [t['name'] for t in move['tags']] == ['v0.1.0', 'v0.1.1']
    rc, fields, made = apply('create', '', head, move, 'run1')
    assert rc == 0 and made and fields == {'head': head, 'dirty': 0, 'tags_set': 2}, fields
    got = probe()
    assert {n: t['object'] for n, t in got['tags'].items()} == {n: tags_of(src)[n] for n in ('v0.1.0', 'v0.1.1')}
    assert got['tags']['v0.1.0']['commit'] == git(src, 'rev-parse', 'v0.1.0^{commit}') != got['tags']['v0.1.0']['object']
    assert git(far, 'for-each-ref', 'refs/cmeta-sync') == '' and not list((far / '.git').glob('*.bundle'))
    # without the word the far side's tags are not listed
    assert 'tags' not in ns['parse_far'](run_far(ns['far_probe_script'](where, 'main'))[1])

    # a lightweight tag alone: no bundle at all
    tag(src, 'v0.2.0')
    move = ns['git_move'](source(), probe(), {}, False)
    assert move['action'] == 'same' and [t['name'] for t in move['tags']] == ['v0.2.0']
    rc, fields, made = apply('same', head, head, move, 'run2')
    assert rc == 0 and not made and fields['tags_set'] == 1 and tags_of(far)['v0.2.0'] == head, fields

    # an annotated tag alone: the bundle brings its tag object; a tag that came there meanwhile stops all of them
    obj = tag(src, 'v0.2.1', message='annotated')
    tag(src, 'v0.2.2')
    move = ns['git_move'](source(), probe(), {}, False)
    assert [t['name'] for t in move['tags']] == ['v0.2.1', 'v0.2.2']
    tag(far, 'v0.2.2', 'HEAD~1')                                               # made there after the far side was read
    rc, fields, made = apply('same', head, head, move, 'run3')
    assert rc == 3 and made and 'the tags were not set there, none of them' in fields['error'], fields
    assert 'v0.2.1' not in tags_of(far) and tags_of(far)['v0.2.2'] != head
    assert git(far, 'for-each-ref', 'refs/cmeta-sync') == '' and not list((far / '.git').glob('*.bundle'))

    # read again: the tag is another there - refused; forced: moved, the old one kept
    seen = probe()
    assert ns['git_move'](source(), seen, {}, False)['refused']
    move = ns['git_move'](source(), seen, {}, True)
    was = tags_of(far)['v0.2.2']
    rc, fields, made = apply('same', head, head, move, 'run4')
    assert rc == 0 and fields['tags_set'] == 2, fields
    assert tags_of(far)['v0.2.1'] == obj and tags_of(far)['v0.2.2'] == head
    assert git(far, 'rev-parse', 'refs/cmeta-sync/tags-before-run4/v0.2.2') == was
    assert git(far, 'for-each-ref', '--format=%(refname)', 'refs/cmeta-sync') == 'refs/cmeta-sync/tags-before-run4/v0.2.2'
    assert git(far, 'fsck', '--no-progress') == '' and git(far, 'status', '--porcelain') == ''


@needs_sh
def test_a_run_to_a_host_carries_tags_and_sends_a_bundle_only_when_one_is_needed(cm, tmp_path, task_namespace):
    """The orchestration of a far side on a host, offline (the host's script run by a shell here, rclone's copy a
    copy here): the far side's tags are read by the probe, a lightweight tag alone goes without a bundle."""
    ns = task_namespace('sync')
    task = ns['CTask'].__new__(ns['CTask'])
    task.cm = cm
    task.cmeta = {'uses_categories': {'result': 'result,6567e4df4d04488a', 'cache': 'cache,1ebdcc1cc30c4022',
                                      'host': 'host,e4e49c251c814f6d', 'sync': 'sync,5232474161e24333'}}
    scripts, sent = [], []

    def far_script(ctx, plan, script, log):
        scripts.append(script)
        rc, out, err = run_far(script)
        fields = ns['parse_far'](out)
        assert fields is not None, err
        return dict(fields, returncode=rc)

    def send_bundle(ctx, plan, bundle, log):
        sent.append(Path(bundle).name)
        shutil.copyfile(bundle, far / '.git' / Path(bundle).name)

    task.far_script, task.send_bundle = far_script, send_bundle
    src = released(tmp_path)
    far = tmp_path / 'far'
    uid = uuid.uuid4().hex[:16]
    plan = dict(alias='test-git-remote-tags', uid=uid, state_ref='local:sync--test-git-remote-tags--' + uid, mode='git',
                branch='', tags=True,
                source=dict(path=str(src), remote=False, host='local', identity='local', target=''),
                destination=dict(path=':sftp:' + sh_path(far), remote=True, host='h', identity='h-uid', target='u@h',
                                 ssh='ssh u@h'),
                filters=[], own_filters=[], reindex=True, repos=None)
    ctx = {'control': {'quiet': True}}

    r = task.execute_git(ctx, plan, False)
    assert r['status'] == 'ok' and r['summary']['tags'] == ['v0.1.0', 'v0.1.1'] and len(sent) == 1, r
    assert 'show-ref --tags -d' in scripts[0] and "<<'CMETA_SYNC_TAGS'" in scripts[-1]
    assert sorted(tags_of(far)) == ['v0.1.0', 'v0.1.1']

    head = git(src, 'rev-parse', 'HEAD')
    tag(src, 'v0.2.0')
    r = task.execute_git(ctx, plan, True)
    assert r['preview'] and r['summary']['action'] == 'same' and r['summary']['tags'] == ['v0.2.0'] and len(sent) == 1
    r = task.execute_git(ctx, plan, False)
    assert r['status'] == 'ok' and tags_of(far)['v0.2.0'] == head and len(sent) == 1, r      # no bundle was sent
    assert '0 commits, 1 tag (v0.2.0) carried' in r['verdict']['text']

    obj = tag(src, 'v0.2.1', message='annotated')
    r = task.execute_git(ctx, plan, False)
    assert r['status'] == 'ok' and tags_of(far)['v0.2.1'] == obj and len(sent) == 2, r
    assert not list((far / '.git').glob('cmeta-sync-*.bundle')) and git(far, 'for-each-ref', 'refs/cmeta-sync') == ''

    # a far tag at another commit stops the run before anything is sent
    git(src, 'tag', '-f', 'v0.2.0', 'HEAD~1')
    commit(src, 'docs/c.md', 'c\n')
    r = task.execute_git(ctx, plan, False)
    assert r['status'] == 'failed' and 'the tag v0.2.0 is at' in r['error'] and len(sent) == 2, r
    assert git(far, 'rev-parse', 'HEAD') == head and tags_of(far)['v0.2.0'] == head

    # a pair without tags asks the far side for none
    scripts.clear()
    r = task.execute_git(ctx, dict(plan, tags=False), False)
    assert r['status'] == 'ok' and 'show-ref' not in scripts[0] and tags_of(far)['v0.2.0'] == head, r
