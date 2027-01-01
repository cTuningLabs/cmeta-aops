# lock-file

A file or a folder **locked for the holders of a key**, and unlocked again. Made for backups first: an archive on a
drive, or a backup folder that travels with a sync, is read by nobody but the persons it was locked for.

```
cx task run lock-file --action=keys                      the keys something can be locked for on this machine
cxt list-keys                                            the same, the short way (the task list-keys, 2026-12-12)
cx task run lock-file <file or folder> --key=<key>       lock it: <name>.locked beside it (a folder: <name>.tar.locked)
cx task run lock-file <file or folder>                   lock it for the default key: the key to lock for, else who I am
cx task run lock-file <file or folder> --key             choose the key at the console: 0) the default key, then the others
cx task run lock-file <name>.locked                      what it holds, for whom, whether a key here opens it
cx task run lock-file <name>.locked --action=unlock      unlock it with my own key (its passphrase is asked, hidden)
cx task run lock-file <name>.locked --action=check       whether it opens with my own key: opened in memory, read to its
                                                         end, written nowhere - nothing of what it holds is shown
cxt unlock-file <name>.locked                            the same, the short way (the task unlock-file, 2026-12-11)
cxt lock-file D:\backups\*.tar.zst --key=<key>           several files: a wildcard, or the names one after the other
cxt unlock-file D:\backups\*.locked                      several locked files, ONE passphrase for all of them
cxt unlock-file <name>.locked --repeat=5                 a passphrase mistyped is asked again: 5 times in all (3 without it)
```

A passphrase typed at the console that does not open the key is asked again - three times in all, or as many as
`--repeat` says (cMeta 0.48.1 or newer asks again; an older one asks once and refuses `--repeat`). One from
`--passphrase_file` or `--passphrase_env` is tried once.

`cxt lock-file ...` is the same as `cx task run lock-file ...`. What the task says is its own answer, in plain lines
- no `cMeta info:` in front (2026-12-12); a warning begins with `WARNING:`.

**The default key** (2026-12-12) is who I am on this machine: a person's key whose private half is here. An unlock
opens with it, and a lock with no `--key` is for it - such a file always opens here - unless the machine says a
default key to lock for (below), which may be a team's key. A lock for the default key says so first:

```
WARNING: the key my-laptop-key,0123456789abcdef is used by default (who I am on this machine, said by the key protection_identity of the default config): --key=<key> locks for another one, --key alone lists the keys to choose from
```

**The default key to lock for** (2026-12-14, a cMeta newer than 0.48.0) is a key a lock with no `--key` is for,
apart from who I am: a person's key, or a team's key - a key held by two people, such as one's own and a recovery
key, so that a backup locked with no `--key` opens for either. It is the key `protection_lock_for` of the default
config, which `cx protection.key lock_for <key>` writes as `alias,UID`; `cx protection.key lock_for` shows it and
`cx protection.key lock_for --unset` removes it. `cx protection encode <file>` with no key named seals for it too.
The order of a lock with no `--key`: `--identity=<person key>` on the command, else the key to lock for, else who I
am on this machine (below). Who I am still opens files; the key to lock for only says whom a new lock is for:

```
WARNING: the key my-team-key,2123456789abcdef is used by default (the key to lock for on this machine, said by the key protection_lock_for of the default config): --key=<key> locks for another one, --key alone lists the keys to choose from
```

- **A team's key** with its public half here is locked for its holders and for the team itself, as `--key=<team>`
  does; a team of before, without its public half, for its holders.
- **It is found by its UID.** A key renamed since (`cx protection.key rename`) is still the key to lock for, under
  its name of today; another key that took its old alias is not.
- **Never another key instead.** A key to lock for that is not one key of this machine (removed, or named by hand)
  refuses a lock with no `--key`, says so, and locks nothing - a lock is not made for who I am in its place.
- The answer of a lock with no `--key` names the key it took and what said it: `default_key`, `default_key_from`.

**`--key` alone** offers the keys a file can be locked for, at the console: `0)` the default key when there is one
(the default key to lock for, when one is said), then the others sorted by name, each as `cxt list-keys` says it; Enter takes 0, else a number or a key's name. Without
a console (a script, `-q`) it is refused and the choices are printed.

```
Which key should it be locked for?

  0) my-laptop-key,0123456789abcdef : person "A. Person" (private half here: it unlocks on this machine)  <- the default key
  1) my-server-key,1123456789abcdef : person "A. Person" (public half only: a file can be locked for it here, and unlocked where its private half is)
  2) my-team-key,2123456789abcdef : team "My team" (a file locked for it opens for: my-laptop-key, my-server-key)

Select a key [0]:
```

**Where the default key comes from:** `--identity=<person key>` says it for one command, else the variable `CMETA_PROTECTION_IDENTITY`, else the key
`protection_identity` of the default config, which `cx protection.key identity <person key>` writes (the same as
`cx config set default --meta.protection_identity=<person key>`). `cxt list-keys` says it first, or how to define
it, then one line per key:

```
Protection keys registered in cMeta on this machine (category protection.key):

Default key: my-laptop-key,0123456789abcdef
  who I am here (said by the key protection_identity of the default config):
  cxt unlock-file opens with it, and cxt lock-file locks for it when no --key is given
  another one: cx protection.key identity <person key>

All keys (3):
* my-laptop-key,0123456789abcdef : person "A. Person" (private half here: it unlocks on this machine)  <- the default key
* my-server-key,1123456789abcdef : person "A. Person" (public half only: a file can be locked for it here, and unlocked where its private half is)
* my-team-key,2123456789abcdef : team "My team" (a file locked for it opens for: my-laptop-key, my-server-key)
```

With a default key to lock for, the first line under `Default key:` says `cxt unlock-file opens with it (a lock with
no --key is for the default key to lock for, below)`, and a block of its own follows it; that key's line ends with
`<- the default key to lock for`:

```
Default key to lock for: my-team-key,2123456789abcdef
  said by the key protection_lock_for of the default config:
  cxt lock-file and cx protection encode lock for it when no --key is given
  another one: cx protection.key lock_for <key>; none (lock for who I am): cx protection.key lock_for --unset
```

A key to lock for that is no key of this machine is said there (`NOT a key of this machine: a lock with no --key is
refused ...`), and so are a team without its public half here and a person whose private half is not here.

**Each file is one line** (2026-12-12): for its first 3 seconds nothing; then, at a console, a bar redrawn in place
that names the file - `unlocking "x.tar.zst.locked" [######------]  42%  4.2 GB of 9.9 GB  95.1 MB/s  ETA 1m00s`
(a lock goes through `packing "x"` for a folder, `locking "x"` and `reading back "x.locked"` on the same line) - and
at its end the file's last word in its place: `unlocked "x.tar.zst.locked": D:\backups\x.tar.zst (9.9 GB, in 1m40s)`.
A short file shows its last word only. In a log the bar is a line every 10 seconds. An unlock measures what it
reads of the locked file, so a file locked as a stream (the size of its content is not known: every archive of `cx
host archive`) shows it too.

**Several files** (2026-12-12): a name with `*`, `?` or `[` is a pattern when no file has that name. On Windows the
task expands it; a shell of Linux or macOS expands it before, and the names arrive one after the other - both work.
For a lock a pattern takes the files that are not locked already; for an unlock or a look, the locked ones; the
others are left out and counted. Everything is checked before the first file is touched: each is there, no output is
there (`--overwrite` replaces), no two would make the same output, and for an unlock each is locked for my key -
else nothing is done and **no passphrase is asked**. An unlock then asks the passphrase once for all of them. A
failure of one file does not stop the others; the answer lists those that failed and is an error. `--to` names one
file, so it is refused for several. Several names that are locked files and others, without `--action`, are refused
too: say what to do.

## Why it needs no passphrase to lock

The keys are cMeta's own (`cx protection.key status`): a person's key has a public half, which anybody may know,
and a private half, which a passphrase locks. Locking uses public halves only:

```
lock      a new key K is made for this one file                         (it exists in memory for the time of the lock)
          the content is sealed with K, as `cx protection` seals a file
          K is sealed once for the public half of each person who may open the file
unlock    my private half (my passphrase) opens my copy of K; K opens the content
```

- `--key=<a person's key>`: that person opens it.
- no `--key`: the default key (who I am on this machine) opens it.
- `--key=<a team's key>`: every holder of the team's key opens it, each with their own key. A holder whose public
  half is not on this machine is named in the answer and cannot open the file through a box of its own.
  A team made by cMeta 0.48 or newer keeps its public half: the file is then sealed for the team itself too (one more
  box, `kind: team` in the description). A person given the team's key AFTER the lock opens it through the team's key
  that person holds on this machine (`cx protection.key open`, no second passphrase; `unlock` says `through`). A
  machine that holds only the team's public half (`cx protection.key team <team> --public=<half>`) locks for the
  team. A file sealed by the engine with `cx protection encode --for=<team>` opens here too. With a team of before,
  or an engine before 0.48, the team's key only says who the holders are, as before.

So a job that nobody watches can lock a backup, on a machine that could not open it again.

## What is done to the plain file

The locked file is written beside the plain one under a temporary name, **read back whole** and compared with what
was sealed, and only then given its name; only then is the plain file (or folder) removed. `--keep` leaves it. A
failure at any point leaves the plain one as it was and no half-made file. An output that is there is refused
unless `--overwrite`. Unlocking leaves the locked file where it is.

A folder is packed into one tar for the time of the lock (beside the output, removed after) and comes back as the
folder. A folder that holds a link or a device is not locked: such a lock could not be unlocked safely.

Removing a file is the system's ordinary removal, not a wipe: on a drive that is not encrypted, what was plain may
be recovered until the space is used again.

## The locked file

One file, so that nothing has to travel beside it:

```
8 bytes    CMLOCK1 and a line end
4 bytes    the length of the description (big-endian)
N bytes    the description, JSON: the name, kind and size of what is inside; when and for which key it was locked;
           the holders, each with the file's key sealed for them
the rest   the content in the form of cx protection (PF2: XChaCha20-Poly1305 in chunks of 262,144 bytes)
```

Whoever copies it learns the name and the size of what is inside, for whom it is locked and when - and nothing
else. A changed or cut file is refused when it is unlocked, and nothing is written then.

## For backups

```
cx host backup my-vm --to=D:\backups\my-vm
cx task run lock-file D:\backups\my-vm\20261203-1510 --key=my-admins-key
```

Between the two commands the backup lies plain on this machine. A program that makes a backup locks it as it
arrives instead, so that nothing plain is ever written: `cx host archive` does so with `protect: <key>` in a
host's `archive:` block, and `cx host restore --archive` opens such a chain with one passphrase. How a program
does it is the next section.

## For a program: a stream locked as it comes

`src/cmeta_lock_file.py` is one module without a dependency beyond cMeta. A program loads it and uses two
objects:

```python
locked = L.Locked(cm, 'my-admins-key')                # who may open it; refused when nobody could. Nothing is asked
locked.begin({'name': 'my-vm-20261203.tar.zst', 'kind': 'file'})     # the key of this one file
with open(path, 'wb') as f:
    w = locked.writer(f.write)                         # what is written to it is sealed into the file as it comes
    for piece in stream:                               # (or: locked.seal(read, f.write) for something that is read)
        w.write(piece)
    w.close()
with open(path, 'rb') as f:
    r = locked.reader(f)                               # read back plain, with the key still in memory: no passphrase
    ...                                                # (or: locked.read_back(f, write))
locked.forget()

opener = L.Opener(cm, 'my-own-key')                    # a restore: a person's own key
opener.holds(description)                              # refused BEFORE anything is asked when the file is not theirs
opener.open(ask = True)                                # the engine asks the passphrase - once
for part in chain:                                     # then any number of locked files
    with open(part, 'rb') as f:
        opener.stream(f, tar.stdin.write)              # each piece is checked before it is handed on
opener.forget()
```

A stream does not know its size before its end, so the description of such a file names what is inside without
its size. A file made this way is the same as one made by the task: `--action=unlock` opens it. One piece (256
KiB) and a short queue are in memory, whatever the size. A file that was cut or changed raises where the fault is;
every piece handed on before it is a true piece of the content.

## Speed and sizes

One piece (256 KiB) is in memory, whatever the size. Sizes are 64-bit numbers: a file larger than 4 GB locks
and unlocks as a small one does.

## Tests

`tests/test_lock_file.py`: the real engine in a cMeta home made for the tests, made-up keys with passphrases, a
team's key, a key of "another machine" (its public half only); streams of the sizes around a sealed piece, read
back both ways, a chain opened with one passphrase, files cut and changed, a writer whose disk is full. cMeta 0.46
or newer with libsodium.
