---
type: Playbook
title: Testing a filesystem reader against images a real kernel made — the XFS reader of vmdk-forensic-collector
description: >
  How the XFS reader added in vmdk-forensic-collector 1.1.0 was tested
  without a hand-written image builder: a privileged Docker container
  loop-mounts XFS images made by mkfs.xfs, fills them through ordinary system
  calls, and records the expected values from the kernel's own view (stat,
  sha256sum, readlink) and from xfsprogs (xfs_info, xfs_logprint). The images
  are packed to about 150 KB each so the tests run without Docker. Covers the
  feature variants that change the on-disk layout, the commands that did not
  work as expected, and what this kind of test still cannot show.
tags:
  - skill-authoring
  - testing
  - forensics
  - filesystems
  - vmdk-forensic-collector
sources:
  - resource: file:///Users/keng/Coding/gitkeng/skills-kengjudd/skills/vmdk-forensic-collector/scripts/testdata/make_xfs_fixtures.sh
    title: The fixture builder (Docker, alpine 3.20, xfsprogs 6.8)
  - resource: file:///Users/keng/Coding/gitkeng/skills-kengjudd/skills/vmdk-forensic-collector/scripts/test_xfs.py
    title: The tests that read the packed fixtures and compare with the kernel's values
  - resource: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/fs/xfs/libxfs
    title: Linux kernel XFS on-disk format headers (xfs_format.h, xfs_da_format.h, xfs_log_format.h), the layout the reader follows
  - resource: https://git.kernel.org/pub/scm/fs/xfs/xfsprogs-dev.git
    title: xfsprogs (mkfs.xfs, xfs_info, xfs_logprint), the tools that made the images and gave the expected log state
generated:
  by: claude-code/claude-opus-5-5
  at: "2026-12-21T01:52:27Z"
status: draft
---

# Testing a filesystem reader against images a real kernel made

## Why not a hand-written image builder

The ext and NTFS readers of `vmdk-forensic-collector` are tested on images built by a small
writer inside the test file. The writer and the reader share no code, but they share the
author's reading of the format: a misread offset is written and read the same wrong way and
the test passes. For XFS the expected values were taken from somewhere the reader's author
had no hand in instead:

- **The images**: `mkfs.xfs` 6.8 inside `alpine:3.20`, then `mount -o loop` in a
  `docker run --privileged` container (Docker Desktop's Linux kernel has XFS), filled with
  ordinary `printf`, `dd`, `ln`, `mknod`, `setfattr`, `xfs_io falloc`, `rm`, `touch -d`.
- **The expected values**: `stat -c '%i %f %s %h %u %g %Y'`, `sha256sum`, `readlink` on
  the mounted tree; `xfs_info` for geometry and features; `xfs_logprint -t` for the log's
  head, tail and `<CLEAN>`/`<DIRTY>` state.

Every one of the 1,768 paths of each of three variants matched on the first full run
(inode, mode, size, link count, mtime including a 1965 date, symlink targets, content
hashes of a 1,200-extent B+tree file, a sparse file and a preallocated file), and the log
head matched `xfs_logprint` on all four images.

## Variants that change the layout

One image per combination that moves bytes around, because each one is a different code
path in the reader:

| Image | Why |
|---|---|
| v5 with mkfs 6.8 defaults | `bigtime` (64-bit nanosecond timestamps from 1901), `nrext64` (extent counter moves to another field), `rmapbt` |
| RHEL/Rocky 8 style | `bigtime=0,rmapbt=0` and `-i nrext64=0`: what most production RHEL 8 roots have; 8 KiB directory blocks (`-n size=8192`) |
| v4 (`-m crc=0`) | 100-byte inode core, 16-byte btree headers, no CRC headers in directory and symlink blocks, no `crtime` |
| dirty log | `xfs_io -x -c "shutdown -f"` after `sync`, then unmount: the log does not end with an unmount record |

The content was chosen to reach every format: a short-form directory (in the inode), block,
leaf and node directories (40, 300 and 1,500 entries), a file with 1,200 extents separated by
holes (B+tree data fork), an unwritten preallocated range, a 255-byte name, a Thai name, an
in-inode and a remote symlink, a hard link, a device node, a FIFO, an attribute fork that
moves the data fork boundary, and 100 deletions in a leaf directory.

## Commands that did not do what was expected

- `-m inobtcnt=0` is rejected by mkfs 6.8 ("unknown option"); the option is `inobtcount`,
  and it cannot be turned off together with the other defaults here, so no image lacks it.
- `xfs_info /mnt/x` on Alpine failed with "Is a directory"; `xfs_info image.img` after
  unmounting works.
- v4 prints a deprecation warning but still formats and mounts on that kernel.
- mkfs refuses images under 300 MB. Content from `/dev/urandom` made each image
  ~900 KB after compression; compressible but distinct-per-block content (`seq`,
  `yes "frag block $i"`) brought it to ~150 KB. Only non-zero 4 KiB blocks are stored
  (`pack_xfs_fixture.py`, xz).

## What these tests cannot show

- Images come from one kernel and one xfsprogs. Layouts only older tools write (a v5
  filesystem from RHEL 7's mkfs, `inobtcount` off) are covered by the spec, not by a fixture.
- `xfs_logprint` was the only oracle for the log; a torn write at the head (power loss
  mid-write) is not reproduced and the reader reports it as `unknown`.
- Damage tests (unreadable ranges, bad magic) are made by editing the packed image, so they
  show that a gap is recorded and the walk goes on, not how a real disk fails.

## Related

- [Destructive-step gates](destructive-step-gates.md) — the skill this reader belongs to.
