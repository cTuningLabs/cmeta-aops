# trim-disk

Deleting a file only marks its blocks as free. The disk itself does not know it and keeps the data. A **trim** tells the
disk which blocks are free: an SSD erases them and writes faster, a virtual disk gives the space back to its host, and
the deleted data is really gone from the disk - a recovery tool finds nothing any more.

```bash
cx task run trim-disk                     # the file systems, whether their disks take a trim, what the system does by itself
cx task run trim-disk run                 # trim every file system that takes it, now
cx task run trim-disk run --volume=/      # this one alone (Windows: --volume=D:)
cx host run <host> "cx task run trim-disk run -q"     # another machine of the fleet
```

Without `run` nothing is changed. After a trim, files that were deleted before cannot be brought back.

| System | How it trims | By itself |
|---|---|---|
| Linux | `fstrim -v <mount point>` of util-linux (the tool `fstrim`), with sudo | `fstrim.timer` of systemd, once a week |
| Windows | `defrag.exe <drive> /L`, as an administrator (Windows asks; with `-q` the task says the command instead) | the scheduled task `ScheduledDefrag` |
| macOS | nothing to run: the task says so | always, for the disks of Apple |

- A quiet run (`-q`) asks nobody: without a passwordless sudo it stops and says the command.
- A volume that is named with `--volume` is trimmed, or the task fails and says why. Without a name, a machine that has
  no such disk (a container, a hard disk) is no failure: there is nothing to do.
- Linux says how many bytes were given back. Right after a trim a second one may say 0, or the whole free space again:
  it depends on the file system.
- Windows does not say which disks take a trim: the report shows a hard disk as "no trim" and the others as "takes a
  trim"; a disk that does not is an error of `defrag.exe`.

The tool alone: `cx tool setup fstrim`, `cx tool run fstrim -- --version`. Tests:
`tests/cmeta_aops_basic_tests/test_trim_disk.py`.
