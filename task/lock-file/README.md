# lock-file

A file or a folder **locked for the holders of a key**, and unlocked again. Made for backups first: an archive on a
drive, or a backup folder that travels with a sync, is read by nobody but the persons it was locked for.

```
cx task run lock-file --action=keys                      the keys something can be locked for on this machine
cx task run lock-file <file or folder> --key=<key>       lock it: <name>.locked beside it (a folder: <name>.tar.locked)
cx task run lock-file <name>.locked                      what it holds, for whom, whether a key here opens it
cx task run lock-file <name>.locked --action=unlock      unlock it with my own key (its passphrase is asked, hidden)
```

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
- `--key=<a team's key>`: every holder of the team's key opens it, each with their own key. The team's key itself
  is not opened and not used: it only says who the holders are. A holder whose public half is not on this machine
  is named in the answer and cannot open the file.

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
