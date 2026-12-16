# Reusable synchronization definitions

`sync` artifacts describe **what** to synchronize. Host artifacts describe
**how to connect**. `task::sync` resolves both and runs rclone through the existing
`setup` and `cmd` tasks. The default mode is bidirectional synchronization.

```text
cxt sync                              # list definitions; transfers nothing
cxt sync my-pair --plan                # endpoints, selection, policies; no connection
cxt sync my-pair --dry-run             # rclone preview, without changing either tree
cxt sync my-pair --initialize          # first run only; refuses an existing success
cxt sync my-pair --require-initialized # regular bisync; refuses missing success state
cxt sync my-pair                       # preview, then Proceed (Y/n)?
cxt sync my-pair -q                    # run without preview/questions
cxt sync my-pair --live                # show file operations while syncing
cxt sync my-pair --live -q             # live output without preview/questions
cxt sync my-pair --progress -q         # one line every 10 s: files and bytes moved, %, speed, time left
cxt sync my-pair --transfers=16 -q     # 16 files at once in this run (many small files; 4 by default)
cx sync run my-pair                    # same task through the category
cxt sync --names,=first,second,first -q # ordered sequence; repeats are intentional
cxt sync --names,=first,second --passes=2 -q
```

The task runs on an **orchestrator** that can access both endpoints. This prototype
supports local/local and local/SSH in either direction. It stops on the first
failure or declined confirmation. No argument lists definitions; it never means
“run everything”. `--names` accepts a list, so UID-qualified references can be
passed from a YAML pipeline or the Python API without splitting their commas.

An individual definition can include an ordered `also` list of other sync
artifacts, allowing one named command to synchronize several independent pairs:

```yaml
also:
  - my-orchestrator-repo,0123456789abcdef
  - my-private-runtime-repo,fedcba9876543210
```

The definition's own pair runs first, followed by its linked definitions and
their links. Each pair keeps its own endpoints, filters, backups and result
baseline. `--plan` shows the complete sequence. All definitions are resolved
before transfers; missing references, invalid lists and cycles fail beforehand.
UID-qualified links survive a definition rename. Repeated references preserve
their order, as with `--names`. CLI options apply to every pair in the sequence.
Initialize a newly added mirror pair separately with `--initialize` before using
an established chain with `--require-initialized`. Adding links alone does not
change the original pair's endpoint/filter identity or reset its baseline.
Definitions without `also` keep their existing behavior.

## Definition

Create a category artifact, then write `_desc.yaml` beside its `_cmeta.yaml`:

```text
cx sync add my-repo:my-pair --yaml
```

```yaml
authors: Your name
description: Workstation project repositories and the server copy.

mode: bisync
source:
  host: local
  path: /home/me/project/CMETA

destination:
  host: host::my-server,0123456789abcdef
  path: ~/CMETA-PROJECT

repos: [local, my-project-repo]

exclude_categories: [cache, tmp]

exclude:
  - /local/_cmr.*
  - /local/config/default/**
  - '**/.git/**'
  - '**/.venv/**'
  - '**/__pycache__/**'

resync_mode: newer
max_delete: 50
transfers: 4
# bwlimit: 10M
```

* `host: local` means the machine running the command, not a fleet artifact named
  local. A different value resolves a registered host. The fleet plugin must expose
  `cx host sync_endpoint <host>` (a read-only SSH transport resolver). Its existing
  address, port, key artifact and SSH options are reused. Local/local sync needs no
  fleet plugin. No SSH credentials belong in a public sync definition.
* Exactly one of `path` or `cref` identifies each endpoint. A local endpoint may use
  `cref: project::my-project,0123456789abcdef/CMETA`. Subpaths cannot contain `..`
  or escape through symlinks. Local paths expand environment variables and `~`.
* On an SSH endpoint, `~/directory` means a directory under the SSH login home.
  Absolute POSIX paths also work. Remote artifact references and shell variables
  are not resolved by this prototype.
* After a run that changed a cMeta home's repositories, the sync reindexes them on
  that side. On a host it takes the home's own `.venv/bin/cx`, else the machine's
  `cx`. A home served by a Python of its own elsewhere (a site's home with its
  Python beside it) names it: `cx: ~/SITE-venv/bin/cx` in the endpoint (since
  2026-12-11). Then that cx alone reindexes the home - an index written by another
  engine names that engine's internal categories, and a site that runs only its own
  engine's code refuses them. A named cx that is not there is a warning of the run.
* With `repos`, endpoint paths denote **CMETA homes**, and the transfer roots are
  their `repos/` directories. Use directory names in a list or `repos: '*'` for all
  repositories. Home-level indexes and `repos.json` are not transferred.
  The plan prints the full selected paths, e.g. `/home/me/project/CMETA/repos/local`.
* Without `repos`, paths are ordinary directories. Optional `dirs: [src, docs]`
  selects relative subdirectories. Omit `dirs` to select the whole tree. Do not
  combine `dirs` and `repos`.
* `exclude` contains rclone filter patterns relative to the transfer roots.
  A leading `/` anchors a pattern; exclusions precede the selected repositories
  or directories. Directories need `/**`. Keep the same selection across runs.
* `exclude_categories: [log]` omits the `log` category directory in every selected
  repository, on both endpoints. It requires `repos` and takes literal directory
  names, including names with dots; it does not resolve aliases/UIDs. It also works
  with `repos: '*'`. It only matches categories immediately inside each repository,
  so an artifact's nested `doc/example/log/` directory remains included.
  Omit it or use `[]` to add no category exclusions. For just one repository, use
  `exclude: ['/local/log/**']`; for part of a category, use a pattern such as
  `/local/config/default/**` instead.
* Endpoint selections must not overlap. A nested CMETA home is supported when
  the selected directories are disjoint, e.g. only the parent home's `local`
  repository and a project home beneath its unselected `my-repo` repository.

The task always excludes its reserved `sync--*` state directories and
`.cmeta-sync*` locks/backups. Other exclusions are explicit in the definition;
there is no hidden rule to omit user/config records. Defaults live in the task's
own `_desc.yaml`.

### A pair that carries people's data: `sensitivity:`

A pair may say what it carries in cMeta's own labels (since 2026-12-11):
`sensitivity: public | general | confidential | highly-confidential | personal`.
Another word is refused. Up to `general`, the label is only shown by `--plan`.
Above it, the pair is **sensitive** - a copy of what a site keeps for its people
(their records, their entries) to a machine where a person works with it - and
five rules hold:

1. Before every run, a dry run too, the sync says on its output what the pair
   carries, from where to where, and that it goes one way.
2. At a console it asks `run it now? [y/N]`, No by default. A quiet run (`-q`),
   or one with nobody at the console, is refused unless the command says
   `--sensitive`; a page asks its own question first, then says it.
3. It never runs in another pair's `also:` chain: it is run by its own name.
4. It goes one way: `mode: copy` or `mirror`. A two-way pair is refused - nothing
   is ever written back to its source.
5. Its destination is never inside a cMeta repository, which would carry the data
   on (its own sync, a push): not `repos:`, not a repository of this home or a
   folder inside one, and no folder above a local destination holds a
   `_cmr.yaml`. On a host, the destination is not inside that host's
   repositories folder (as `cx host sync_endpoint` gives it).

```yaml
description: The site's state, one way to this machine, for a replica with the real people.
sensitivity: personal
mode: mirror
reindex: false
source:
  host: host::my-server,0123456789abcdef
  path: ~/SITE/home/repos/my-site-state
destination:
  path: D:/Virtual/my-site/from-production/my-site-state
```

```text
cxt sync my-site-state-to-here            # said, then asked
cxt sync my-site-state-to-here --plan     # what it is, nothing asked or copied
cxt sync my-site-state-to-here -q --sensitive
```

Excluded files already present on either endpoint are left in place, including
in mirror mode; they are not copied, updated or deleted. To exclude `log` later,
edit `exclude_categories` in each affected definition. If a bisync baseline already
exists, review `--plan`, then run `--resync --dry-run` and `--resync` to establish
the new selection. Adding or removing exclusions never silently resets a baseline.

## Modes and first run

Bisync can remove included empty directories on both endpoints after a successful
run. Enable it in the sync definition with `remove_empty_dirs: true`, or override
it for a run with `--remove-empty-dirs` (`--remove-empty-dirs=no` disables it).
The compatible default is false. Transfer roots, excluded directories, nonempty
directories and files are preserved. It also removes empty ancestor directories
left by deleted artifacts; categories with metadata are nonempty and remain.
Dry runs only preview the removals. This uses rclone bisync's existing
`--remove-empty-dirs` behavior and does not change the file selection or require
a resync of an established baseline. It is a bisync option, not a copy/mirror one.

| Mode | Behavior |
|---|---|
| `bisync` (default) | Changes and deletions propagate both ways relative to the last successful baseline. |
| `copy` or `oneway` | Source → destination; extra destination files remain. |
| `mirror` | Source → destination; selected destination files absent from source are deleted. |
| `git` | A git clone here → a clone there: the commits of a branch with their history, never files ([below](#mode-git-a-clones-history)). |

On its first real invocation, bisync creates a missing **destination** and runs
`--resync`. A missing source is an error. During initialization, the union of both
trees is kept; when the same filename differs, `resync_mode` chooses the winner:
`newer` (default), `older`, `path1` (source), `path2` (destination), `larger`, or
`smaller`. Overwritten versions are backed up. `--resync-mode=path1` overrides the
definition's initial policy. On later runs this parameter does not trigger a
resync by itself.

For a source-authoritative first copy, a bisync definition may instead specify:

```yaml
initial_mode: mirror
initial_max_delete: 100
```

Run it with `--initialize`. Before its first successful baseline, this mirrors the selected source tree to
the destination, including replacing files even with identical size/timestamps.
Overwritten and destination-only files go to the destination backup tree; excluded
files stay untouched. It then initializes bisync with source preference and records
success only after both steps complete. The preview shows the initial mirror.
Repeating `--initialize` after success is refused. For daily runs, use
`--require-initialized`: even if the entire result disappears, it stops before
transferring data. A plain invocation of a mirror-initialized definition also
refuses to initialize silently when state is missing.
`initial_max_delete` is a destination-only file count limit (default 100), separate
from the later bisync percentage. An interrupted initialization requires explicit
review/retry with `--initialize --resync`; the initial mirror may have partially completed.

After the first success, ordinary runs bisync automatically. Even an explicit
later `--resync` merges to rebuild the baseline rather than repeating the initial
mirror. Keep writers quiet during initialization: the copy and baseline are
sequential operations, not an atomic snapshot. Omitting `initial_mode` preserves
the original `merge` behavior described above.

Normal bisync conflicts preserve both versions with rclone's numbered conflict
names. This is a file sync, not a merge of JSON records or Git branches. Inspect
conflict files before using them as application data. Quiet mode skips questions,
but retains conflicts, backups and rclone's deletion/error checks.

A conflict is a file changed on both sides since the last run, to different bytes.
The newer copy keeps the name on both sides and the other is kept beside it as
`<file>.conflict1` (since 2026-11-17: rclone's `--conflict-resolve newer`), so a page
served from that file goes on working. Only when both copies carry the same time is
there no newer one: bisync then keeps them as `<file>.conflict1` (the source's) and
`<file>.conflict2` (the destination's) and the name itself is gone on both sides -
what every conflict did before. rclone still reports "Bisync successful"; this task does not: each
run ends with its verdict in large letters - `STATUS: SUCCESS` or `STATUS: CONFLICTS`
with the files moved, deleted (put aside in the backups) and, for conflicts, the file
names, the two sides and what to do - kept in `last-result.json` (`summary`,
`verdict`). A run with conflicts returns 1 and stops a sequence (`--names`, a chain)
there, so the copies are not carried to the next pair. `--dry-run` says
`WOULD CONFLICTS` with the names before anything is done. To resolve: look at the copy
that kept the name (the verdict says whose it is) - right: delete its `.conflict1` on one
side; wrong: copy the `.conflict1` over the name there and delete it. With the name gone:
on one side copy the right version back under its name and delete both conflict copies
there. Then run the sync again (it carries the name across and puts the other side's
copies aside).

After a run that changed something, the cMeta repositories it changed are reindexed on
each side that can have changed (both for bisync, the destination otherwise), so each
home knows the artifacts that arrived and forgets the deleted ones: a side that is a
home's `repos` folder (`repos:`) by the listed repositories the run touched, a side that
is one repository of a home (`<home>/repos/<repo>`, a home has its `repos.json`) by that
repository; on a host through `cx host run`, with the home's own `.venv` cx when it has
one. The reindex is incremental; a failure is a warning and the sync stays successful.
`reindex: false` in a definition turns it off.

Overwritten/deleted data is retained on the **same endpoint filesystem**, in the result artifact
`sync-backup--<alias>--<sync-UID>` of that side's `local` repository (an artifact the index knows: `cx result ls`),
one folder per run:

```text
<repos>/local/result/sync-backup--<alias>--<sync-UID>/<run-id>/
```

On the remote side `<repos>` is the repositories folder of the host's cMeta home as the host category knows it (the
host's declared `sync: repos_path`, else the home its last probe reported, else `~/CMETA/repos`), whatever folder the
definition syncs - a web root included. rclone moves the replaced files there, so the synced folder and the host's
cMeta home must be on one filesystem.

The local artifact is made at the first run; the remote one gets its `_cmeta` once a run has put files there, and
the remote index knows it after its next reindex (`cx host sync`'s after step, or `cx repo reindex local` there).
Before 2026-10-25 the folder was `.cmeta-sync-backups/<sync-UID>/<run-id>/` beside the transfer root; such folders
stay where they are.

**Folders a run leaves behind** (since 2026-11-12). rclone never touches what the filters leave out, and removes a
folder only once it is empty: a folder deleted on one side stayed on the other when it still held files the
definition excludes (SQLite side files, a lock, `__pycache__/` ...). After every bisync run that is not a first one,
the folders it emptied of every file it carries (from rclone's listings, before and after) are looked at on each side
by the host category (`cx host sync_leftovers`, the step of `cx host sync`): one still there with nothing but files
the `-` filters leave out goes, whole, into that run's folder above - beside what the run deleted from it; on the
remote side the host's own Python does it. A folder whose files changed in the last 10 minutes waits for the next run
(the list beside the listings, `<pair>.leftovers.json`); one holding a file the selection carries elsewhere or a cMeta
artifact (the pair's own state and backups) stays. The run's verdict names the folders moved.

Backups have no automatic expiry in this prototype. Monitor their space usage.
`max_delete` is a percentage for bisync (default 50) and a file count for mirror
(default 100). Empty or unexpectedly missing established roots fail rather than
being recreated. Rclone's other integrity checks stay enabled.

`--plan` works before a destination exists. `--dry-run` is an actual rclone preview;
for bisync, both roots must already exist. The ordinary first invocation prepares
the destination before previewing and asking, so declining can leave empty
directories but copies no files. Subsequent runs use the baseline automatically.

## Mode git: a clone's history

A file sync never carries a `.git`: under a two-way file sync a repository breaks
while the sync says it succeeded, and a one-way copy leaves files without history.
A repository is exchanged by git or under a file sync, never both. When the far
side needs the history too - a site whose git door serves a repository that has no
git remote and lives on one machine only - a pair of `mode: git` (since 2026-12-15)
carries it by git's own exchange:

```yaml
description: The project repository, with its history, to the site's home.
mode: git
source:
  path: /home/me/repos/my-repository        # a git clone here (its top folder)
destination:
  host: host::my-server,0123456789abcdef
  path: ~/SITE/home/repos/my-repository     # the clone there, made when missing
  cx: ~/SITE/venv/bin/cx                    # optional: the home's own cx, for the reindex
# branch: main                              # optional: default, the source's current branch at each run
# tags: no                                  # optional: the tags of the branch are NOT carried (default: they are)
```

```text
cxt sync my-repository-to-site --plan      # the branch, the source's head, the range since the last run; no connection
cxt sync my-repository-to-site --dry-run   # reads the far clone: "<old>..<new> (main): 3 commits, 7 files, 1 tag (v1.4.0) would travel"
cxt sync my-repository-to-site -q          # carries them: SUCCESS or FAILED, with what to do
cxt sync my-repository-to-site -q --force  # takes over other commits or uncommitted changes there (kept there)
```

A run brings the far clone to the **committed** state of the branch: uncommitted
changes of the source are not carried (the plan and the verdict say how many there
are). It reads the source's branch here and the far folder there, then:

* **a missing or empty folder**: a new clone (`git init`, the branch, its whole history);
* **a clone of this history at an older commit of the branch**, with nothing
  uncommitted: a fast-forward of the commits it lacks;
* **the same commit**: nothing to carry.

Anything else is refused before a change, with what to do:

| The far side | Without `--force` | With `--force` |
|---|---|---|
| uncommitted changes (`git status` there) | refused | put in a stash there (`git stash list`), then the branch is set |
| commits the source lacks (ahead or diverged) | refused: bring them here first, merge, run again | the far head kept as `refs/cmeta-sync/before-<run id>`, then the branch is set |
| a folder of files without a clone (what a file sync left) | refused: move it aside | made a clone in place; its files that differ from the commit go to a stash, the others stay |
| one of the tags at another commit, or as another tag object | refused: the tag is never moved silently | moved; its old one kept as `refs/cmeta-sync/tags-before-<run id>/<tag>` |
| another branch checked out | refused: check out the branch there, or name it in the pair | refused |
| a commit or a tag checked out by hand (a detached HEAD: a release held back there) | refused: no run moves a parked clone - check out the branch there when the sync shall bring it up again | refused |
| another history (no first commit in common) | refused: another repository | refused |
| a bare repository, a file | refused | refused |

`--force` never loses what the far side had: a stash, a ref, both named in the
verdict. A run reads the far head again right before it changes anything: a far side
that moved since it was read stops the run.

**A far branch that was set back is moved forward again.** The far side is brought to
the source's head: when somebody set the far branch back since the last run (`git reset`
there, a restored copy), the next run fast-forwards it again - the dry run and the
verdict say so (`the far branch main was set back there since the last run of this pair
...`). To take commits back, revert them here (`git revert`) and run: history only
goes forward. To hold the far clone at a release for a while, check the release out
there (`git checkout <tag>`): a run then stops with what to do until its branch is
checked out again.

**Tags travel with the branch** (since 2026-12-15; `tags: no` in the pair: none). A
version with a name is a tag (`git tag v1.4.0`), and a site's git door serves the tags
of its clone: a release named here must reach the far side to be taken there by its
name. A run carries the tags that point **into the history of the carried branch** -
lightweight and annotated, at the head or at an older commit; a tag of a commit that
only another branch holds stays here.

* **A tag the far side lacks** is made there. A run with nothing but a new tag is a
  run: `the far clone is at <commit> (main): 0 commits, 1 tag (v1.4.0) carried`.
* **A tag the far side has at the same object** is left.
* **A tag the far side has at another commit** (or as another tag object of the same
  commit: a lightweight tag made again as an annotated one) is refused before any
  change - the commits of that run do not travel either - with what to do: who took
  that version would get another one under the same name. Give what changed a new name
  (`git tag v1.4.1`) and set the old one back (`git tag -f v1.4.0 <what it is there>`),
  or remove the far tag when it is the wrong one, and run again. `--force` moves it and
  keeps the old one there as `refs/cmeta-sync/tags-before-<run id>/<tag>`.
* **A tag deleted here is NOT deleted there**, and a tag made there is left as it is:
  no run removes a tag. To take a release's name back, delete its tag here and in the
  far clone (`git tag -d <tag>` in both): deleted there alone, the next run brings it
  back.
* `--plan` says how many tags the branch's history has and which are new since the
  last run; `--dry-run` reads the far side and names the tags that would travel.
* A tag is carried when its name is letters, digits and `. _ / + @ -` (`v1.4.0`,
  `release/2026-12`, `pkg@1.2+b3`); a tag of another name stays here, and the plan and
  the verdict say so.

**How it travels.** Here: `git bundle create` of the branch without the commits the
far clone has. The bundle goes where the file modes put their files - on a host, by
rclone over the host's own ssh (`cx host sync_endpoint`: its address, key, jump
host); here, by its path - into the far clone's `.git/`. Then, through `cx host run`
(the host's login shell): `git fetch` from the bundle, a check that it brings the
head that was read, and `git merge --ff-only` (or what `--force` says); the bundle is
removed whatever happens. The tags: an annotated tag's object is in the bundle (a
lightweight tag is only a name for a commit, and a run of lightweight tags alone sends
no bundle); the far side then sets all the tags of the run in one `git update-ref
--stdin` - all or none, each from the object that was read, so a tag that came or
changed there in between stops them. The host needs git and a POSIX shell (`bash -l`);
nothing is
pushed, the far clone's config is not changed and it needs no remote. The source must
be on this machine (`host: local`); the destination is a folder on a host or here.

After a run that changed files, a far clone that is a repository of a cMeta home
(`<home>/repos/<repository>`) is reindexed there, as the file modes do - with the cx
the endpoint names (`cx:`), else the home's `.venv` cx, else the machine's;
`reindex: false` turns it off. The pair keeps its record in its result artifact as
the file modes do: `state.json` (with the far head of the last success),
`last-result.json` (the verdict, the range, the tags, what `--force` kept) and
`runs/<run-id>.log` (what each side was asked and answered).

**Never with a file pair on the same folder.** A pair of mode git and a file pair
(bisync, copy, mirror) never work on one folder, nor one inside the other: running
either is refused, naming both. The git pair's source may be inside a file pair that
leaves `.git` out (`exclude: ['.git/**', '**/.git/**']`); its destination - the clone
it keeps - never. To move a repository from a file pair to a git pair: take its folder
out of the file pair (or retire that pair), then run the git pair once with `--force`
over the folder of files the file pair left there.

The words of the file modes (`repos`, `dirs`, `exclude`, `exclude_categories`,
`transfers`, `bwlimit`, `max_delete`, `resync_mode`, `initial_mode`,
`initial_max_delete`, `remove_empty_dirs`) are refused in a pair of mode git, `branch`
and `tags` in a file pair; `--resync` is for the file modes (a git pair keeps no baseline: it
reads the far side at every run). `also:`, `sensitivity:`, `--initialize`,
`--require-initialized` and `--names` work as for the other modes.

## State, recovery and concurrency

Each definition owns a persistent **result** artifact in the orchestrator's current home:

```text
result::local:sync--<alias>--<UID>/
  _cmeta.json            # permanent, tagged sync-state
  state.json            # endpoint/filter identity and initialization status
  bisync/               # rclone listings, recovery listings and lock
  runs/<run-id>.log      # actions and rclone statistics
  last-result.json      # last real transfer outcome and duration
```

The UID avoids collisions between definitions with the same alias in different
repositories. State is found by UID, so a renamed definition keeps its original
result and baseline (the result alias retains the original friendly name).
The task itself has `cache: false`; state storage never suppresses the next sync.
State is outside the cache category, so `cx cache rm -f` cannot select it.
`permanent: true` also blocks ordinary deletion through `cx result rm` until the
owner deliberately removes that protection. Back up the result directory: a manual
filesystem deletion or disk failure still loses the baseline.

Earlier versions stored `cache::sync--...`. On first use, the task copies any such
state and listings unchanged into result under the old sync lock. The legacy cache
is retained as an archive with `migrated-to-result.json`; future runs only update
result. A missing migrated result never silently falls back to that stale archive.
An interrupted migration leaves `migration-pending.json` and stops for inspection.
You can migrate/prepare state without connecting to either endpoint:

```text
cxt sync my-pair --migrate-state
```

This does not migrate older `cx host sync` workdirs, which remain separate.

By default the terminal shows the last 60 log lines after each stage and the full
log's path. Add `--live` to show rclone's INFO output as it arrives: copied files,
deletions/backups, conflicts/errors and transfer statistics every 10 seconds
while work is in progress. File completion messages appear after each copy;
this is not a percentage display for each individual file. Previews are marked
separately, and the complete log is still saved in `runs/<run-id>.log`.
`--live` works with `--dry-run`, `--initialize`, `--require-initialized`, and `-q`;
quiet mode skips questions, not the requested live output. Omitting `--live`
retains the shorter end-of-stage display. Programmatic `con=False` suppresses
the task's terminal log display even when `live=True`.

`--progress` shows only the statistics, one line every 10 seconds (the files and
bytes moved of those to move, the percentage, the speed and the time left, or,
while the sides are still listed, how far the listing is) and the errors; the
end of the log follows each stage as without it. `--live` wins over it.
`--transfers=N` copies N files at once in this run (a definition's `transfers`,
4 by default): 8 or 16 help with many small files.

Deep paths can exceed rclone's combined baseline-filename component limit;
use shorter endpoint paths if rclone reports that filename error. Changing an
established path requires reviewing/reinitializing the baseline.

Dry runs copy listings to scratch directories inside that result entry, leaving
the real baseline unchanged. `--require-initialized` protects against complete
state loss; existing baselines and changed definitions have additional guards.
Rclone uses `--resilient --recover` for
recoverable interruptions. If recovery fails, inspect the run log and backups,
then explicitly review and rebuild:

```text
cxt sync my-pair --resync --dry-run
cxt sync my-pair --resync                 # preview and confirmation
```

Resync is a merge, so it can restore a file deleted on one side. Never put
`--resync` into an everyday launcher. Stale rclone locks are not automatically
removed: first confirm no prior process is running, then follow the exact lock
path in rclone's diagnostic. An orchestrator-wide cMeta lock serializes these sync
tasks; rclone also locks individual pairs. Use **one orchestrator/state owner per
pair**, and do not run the old fleet sync and a new artifact on overlapping data
concurrently. Do not distribute this result to another machine as active state.

If all state is lost, preserve both data trees and inspect them before recovery.
Do not use `--initialize` to recover an established pair: that explicitly permits
the first source mirror again. Restore a consistent state backup, or rebuild via
a reviewed `--resync` merge without `--initialize` (same-name conflicts still need
a winner and backups). The old default merge behavior remains available for
definitions that omit `initial_mode`, for backward compatibility.

## Multiple locations and running servers

For A ↔ B ↔ C, an ordered `first,second,first` run propagates C's changes to A in
one batch, assuming no concurrent edits. It is not continuous replication or a
distributed transaction. Conflicting concurrent writes can need manual resolution
and another run. Run scheduled invocations on the designated orchestrator when
ready; the task does not install a scheduler.

File transfer does not install Python, activate a virtual environment, restart
servers, register new repositories or rebuild their indexes. Existing repository
registrations remain valid. After adding repositories, run `cx repo plug <path>`
in the **receiving runtime's CMETA home**, then `cx repo reindex <repo>` for changed
artifact metadata. A restart may be needed for a running server's in-memory state.
Do not copy home-level indexes or absolute-path registration files between hosts.

For cMeta applications, select persistent user data and shared application config;
keep machine-specific paths/URLs in separately prepared config. Quiesce writers
when taking a consistent multi-file user/account snapshot. `.env` files and other
secrets are transferred if they are in the selected tree and not excluded.

## Tests and existing syncs

The repository's CLI/metadata tests cover the wrapper and definition validation.
Real rclone integration checks run inside a cMeta test session:

```text
cxt test-session --start --type=sync-artifacts --title=Sync-checks -q
python task/sync/tests/check_sync.py <printed-sandbox-path>
```

`tests/cmeta_aops_basic_tests/test_sync_mode_git.py` checks mode git offline: the far
side a folder here, and the script a host runs for it by a POSIX shell here;
`test_sync_mode_git_tags.py` beside it, the tags of the branch.

The script uses its own CMETA home and disposable files. It checks initialization,
backups, edits/deletes/conflicts, ordered chains, copy/mirror, selection, preview
isolation and baseline guards. It expects rclone discoverable by `tool::rclone`.

Existing `rclone-to-ssh` and fleet `host sync` behavior is unchanged. Their rclone
workdirs remain where their existing definitions put them (often rclone's cache).
This prototype does not import fleet/host baselines: when migrating an established pair,
retire the old invocation, review both trees, and explicitly initialize this new
owner. See [rclone's bisync manual](https://rclone.org/bisync/) for its conflict,
resync, filtering and recovery semantics.
