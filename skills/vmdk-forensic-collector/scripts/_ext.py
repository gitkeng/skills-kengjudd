"""Read-only ext2 / ext3 / ext4 reader over a Volume-like object.

Library module: imported, never run. Standard library only.

The only thing assumed about the volume is ``volume.size`` and
``volume.read(offset, length, strict=True) -> bytes``. Nothing is ever written, and the
journal is never replayed: the filesystem is read exactly as it lies on disk. When
``info['needs_recovery']`` is true the newest metadata may exist only in the journal, so
listings can be slightly stale; that is reported, not repaired.

Two rules shape the listing code:

* Metadata that cannot be read (inode table, bitmap, directory block) never stops a listing.
  The gap is recorded in ``ExtFS.problems`` and the walk continues. A listing made while
  ``problems`` is non-empty is incomplete and must be reported as such.
* Content reads (``Stream.read``) never hide a gap: an unreadable range raises whatever the
  volume raised, unless the caller sets ``stream.strict = False``.

Deleted directory entries are recovered from directory slack. Such an entry holds a name and an
inode NUMBER, nothing more. The inode may since have been given to another file, so the entry
carries ``inode_reused`` / ``path_ok`` and a ``reuse:<reason>`` flag (see ``ExtFS.walk``). The
inode fields of an entry whose ``path_ok`` is false describe whatever owns the inode now, not the
deleted name.

Times are UTC ``YYYY-MM-DDTHH:MM:SSZ`` strings ('' when not set). Raw values are available as
``<field>_sec`` and, on large inodes, ``<field>_nsec`` (None when the inode does not store it).

Not handled (see also ``info['notes']``): checksum verification, journal replay or parsing,
extended attributes other than inline data, encrypted names/content (flagged, returned raw),
e2compr compression (flagged), recursion into deleted directories.
"""
from __future__ import annotations

import datetime
import struct
from bisect import bisect_right
from collections import OrderedDict
from typing import Iterator, Optional

__all__ = ["ExtFS", "ExtError", "Inode", "Entry", "Stream"]

S_IFMT, S_IFSOCK, S_IFLNK, S_IFREG, S_IFBLK, S_IFDIR, S_IFCHR, S_IFIFO = (
    0xF000, 0xC000, 0xA000, 0x8000, 0x6000, 0x4000, 0x2000, 0x1000)

# inode flags (i_flags)
FL_COMPR, FL_IMMUTABLE, FL_APPEND = 0x4, 0x10, 0x20
FL_ENCRYPT, FL_INDEX, FL_HUGE_FILE, FL_EXTENTS = 0x800, 0x1000, 0x40000, 0x80000
FL_VERITY, FL_EA_INODE, FL_INLINE_DATA = 0x100000, 0x200000, 0x10000000

COMPAT = {0x1: "dir_prealloc", 0x2: "imagic_inodes", 0x4: "has_journal", 0x8: "ext_attr",
          0x10: "resize_inode", 0x20: "dir_index", 0x200: "sparse_super2", 0x400: "fast_commit",
          0x800: "stable_inodes", 0x1000: "orphan_file"}
INCOMPAT = {0x1: "compression", 0x2: "filetype", 0x4: "needs_recovery", 0x8: "journal_dev",
            0x10: "meta_bg", 0x40: "extents", 0x80: "64bit", 0x100: "mmp", 0x200: "flex_bg",
            0x400: "ea_inode", 0x1000: "dirdata", 0x2000: "csum_seed", 0x4000: "largedir",
            0x8000: "inline_data", 0x10000: "encrypt", 0x20000: "casefold"}
RO_COMPAT = {0x1: "sparse_super", 0x2: "large_file", 0x4: "btree_dir", 0x8: "huge_file",
             0x10: "gdt_csum", 0x20: "dir_nlink", 0x40: "extra_isize", 0x80: "has_snapshot",
             0x100: "quota", 0x200: "bigalloc", 0x400: "metadata_csum", 0x800: "replica",
             0x1000: "readonly", 0x2000: "project", 0x4000: "shared_blocks", 0x8000: "verity",
             0x10000: "orphan_present"}
# features that make an image "ext4" rather than ext3 (same rule of thumb as blkid)
_EXT4_INCOMPAT = 0x40 | 0x80 | 0x100 | 0x200 | 0x400 | 0x1000 | 0x2000 | 0x4000 | 0x8000 | 0x10000 | 0x20000
_EXT4_RO_COMPAT = 0x8 | 0x10 | 0x20 | 0x40 | 0x100 | 0x200 | 0x400 | 0x2000 | 0x8000

_BASE = struct.Struct("<HHIiiiIHHII")   # mode uid size atime ctime mtime dtime gid links blocks flags
_MID = struct.Struct("<III")            # generation, file_acl_lo, size_high (at 100)
_OSD2 = struct.Struct("<HHHH")          # blocks_hi, file_acl_hi, uid_hi, gid_hi (at 116)
_DIRENT = struct.Struct("<IHBB")
_U32 = struct.Struct("<I")
_I32 = struct.Struct("<i")
_ZERO_INODE = bytes(1024)
_ZERO_BASE = bytes(128)
_EPOCH = datetime.datetime(1970, 1, 1)
_FT_BY_MODE = {S_IFREG: 1, S_IFDIR: 2, S_IFCHR: 3, S_IFBLK: 4, S_IFIFO: 5, S_IFSOCK: 6, S_IFLNK: 7}
_TYPE_BY_FT = {1: "file", 2: "dir", 7: "link"}
_OTHER_FLAG = {S_IFCHR: "chardev", S_IFBLK: "blockdev", S_IFIFO: "fifo", S_IFSOCK: "socket"}
ORPHAN_DIR = "/<orphan>"


class ExtError(Exception):
    """The on-disk structure cannot be interpreted (corrupt, truncated or unsupported)."""


def iso(sec: int) -> str:
    if not sec:
        return ""
    try:
        d = _EPOCH + datetime.timedelta(seconds=sec)
    except (OverflowError, ValueError):
        return ""
    return "%04d-%02d-%02dT%02d:%02d:%02dZ" % (d.year, d.month, d.day, d.hour, d.minute, d.second)


def _text(b: bytes) -> str:
    """Names are bytes on disk. Invalid UTF-8 is shown as \\xNN so the text is always encodable."""
    return b.decode("utf-8", "backslashreplace")


def _names(bits: int, table: dict) -> list:
    out = []
    for i in range(32):
        m = 1 << i
        if bits & m:
            out.append(table.get(m, "unknown_0x%x" % m))
    return out


class Inode:
    """One inode slot. ``in_use`` comes from the inode bitmap, not from the inode itself."""

    __slots__ = ("ino", "in_use", "readable", "bitmap_ok", "mode", "uid", "gid", "size", "links",
                 "iflags", "iblock", "file_acl", "generation", "alloc_size", "orphan_link",
                 "atime_sec", "mtime_sec", "ctime_sec", "crtime_sec", "dtime_sec",
                 "atime_nsec", "mtime_nsec", "ctime_nsec", "crtime_nsec", "_xtra", "sparse_hint")

    def __init__(self, fs: "ExtFS", ino: int, buf, off: int, in_use, readable: bool = True,
                 bitmap_ok: bool = True):
        self.ino = ino
        self.in_use = bool(in_use)
        self.readable = readable
        self.bitmap_ok = bitmap_ok
        if buf is None:
            buf, off = _ZERO_INODE, 0
        (mode, uid, size, at, ct, mt, dt, gid, links, blocks, iflags) = _BASE.unpack_from(buf, off)
        self.iblock = bytes(buf[off + 40:off + 100])
        self.generation, acl_lo, size_hi = _MID.unpack_from(buf, off + 100)
        blocks_hi, acl_hi, uid_hi, gid_hi = _OSD2.unpack_from(buf, off + 116)
        fmt = mode & S_IFMT
        # i_size_high is i_dir_acl for directories on ext2/ext3
        if fmt == S_IFREG or (fmt == S_IFDIR and fs._largedir):
            size |= size_hi << 32
        if fs._huge:
            blocks |= blocks_hi << 32
        self.mode, self.size, self.links, self.iflags = mode, size, links, iflags
        self.uid = uid | (uid_hi << 16)
        self.gid = gid | (gid_hi << 16)
        self.file_acl = acl_lo | ((acl_hi << 32) if fs._is64 else 0)
        self.alloc_size = blocks * (fs.block_size if (iflags & FL_HUGE_FILE and fs._huge) else 512)
        # fewer blocks allocated than the size needs: holes (or data not yet flushed at power-off)
        self.sparse_hint = bool(fmt == S_IFREG and size and not iflags & FL_INLINE_DATA
                                and self.alloc_size < -(-size // fs.block_size) * fs.block_size)
        an = mn = cn = crn = None
        cr = 0
        isz = fs.inode_size
        self._xtra = None
        if isz > 128:
            ex = struct.unpack_from("<H", buf, off + 128)[0]
            if 4 <= ex and 128 + ex <= isz:
                if ex >= 8:
                    x = _U32.unpack_from(buf, off + 132)[0]
                    ct += (x & 3) << 32
                    cn = x >> 2
                if ex >= 12:
                    x = _U32.unpack_from(buf, off + 136)[0]
                    mt += (x & 3) << 32
                    mn = x >> 2
                if ex >= 16:
                    x = _U32.unpack_from(buf, off + 140)[0]
                    at += (x & 3) << 32
                    an = x >> 2
                if ex >= 20:
                    cr = _I32.unpack_from(buf, off + 144)[0]
                if ex >= 24:
                    x = _U32.unpack_from(buf, off + 148)[0]
                    cr += (x & 3) << 32
                    crn = x >> 2
            if iflags & FL_INLINE_DATA:
                self._xtra = bytes(buf[off + 128:off + isz])
        self.atime_sec, self.mtime_sec, self.ctime_sec, self.crtime_sec = at, mt, ct, cr
        self.atime_nsec, self.mtime_nsec, self.ctime_nsec, self.crtime_nsec = an, mn, cn, crn
        # While an inode is on the orphan list (unlinked but still open, or being truncated,
        # when the machine stopped) i_dtime holds the NEXT orphan inode number, not a time.
        self.orphan_link = 0
        if self.in_use and 0 < dt <= fs.inodes_count:
            self.orphan_link, dt = dt, 0
        self.dtime_sec = dt

    atime = property(lambda self: iso(self.atime_sec))
    mtime = property(lambda self: iso(self.mtime_sec))
    ctime = property(lambda self: iso(self.ctime_sec))
    crtime = property(lambda self: iso(self.crtime_sec))
    dtime = property(lambda self: iso(self.dtime_sec))

    @property
    def is_dir(self) -> bool:
        return self.mode & S_IFMT == S_IFDIR

    @property
    def is_reg(self) -> bool:
        return self.mode & S_IFMT == S_IFREG

    @property
    def is_link(self) -> bool:
        return self.mode & S_IFMT == S_IFLNK

    @property
    def type(self) -> str:
        """file | dir | link | other (the unified listing vocabulary)."""
        return _TYPE_BY_FT.get(_FT_BY_MODE.get(self.mode & S_IFMT, 0), "other")

    @property
    def empty(self) -> bool:
        """Slot holds no trace of ever having been used."""
        return not (self.mode or self.dtime_sec or self.ctime_sec or self.links or self.size)

    @property
    def flags(self) -> list:
        f = []
        fl = self.iflags
        fmt = self.mode & S_IFMT
        if fmt in _OTHER_FLAG:
            f.append(_OTHER_FLAG[fmt])
        elif self.mode and fmt not in _FT_BY_MODE:
            f.append("unknown_type")
        for bit, name in ((FL_EXTENTS, "extents"), (FL_INLINE_DATA, "inline_data"), (FL_INDEX, "htree"),
                          (FL_IMMUTABLE, "immutable"), (FL_APPEND, "append_only"),
                          (FL_ENCRYPT, "encrypted"), (FL_COMPR, "compressed"),
                          (FL_HUGE_FILE, "huge_file"), (FL_EA_INODE, "ea_inode"), (FL_VERITY, "verity")):
            if fl & bit:
                f.append(name)
        if self.sparse_hint:
            f.append("sparse")
        if self.file_acl:
            f.append("xattr_block")
        if self.orphan_link:
            f.append("orphan_list")
        if not self.readable:
            f.append("inode_unreadable")
        if not self.bitmap_ok:
            f.append("bitmap_unreadable")
        return f


class Entry:
    """One row of a listing: a directory entry (live or recovered from slack) or an inode that
    has no directory entry (path ``/<orphan>/<inode>``).

    Own fields: inode, path, name (raw bytes of the last component), parent (inode of the
    directory), dirent_deleted, inode_reused, path_ok, in_use, type, ftype (file type code stored
    in the directory entry, 0 = not stored), flags (list of str), target (symlink target of a
    live link). Inode fields (mode, uid, gid, size, alloc_size, links, atime, mtime, ctime,
    crtime, dtime, ``*_sec``, ``*_nsec``) are read through to the inode. ``mode`` is the full
    i_mode including the type bits.
    """

    __slots__ = ("inode", "path", "name", "parent", "dirent_deleted", "inode_reused", "path_ok",
                 "in_use", "type", "ftype", "flags", "target", "_i")
    FIELDS = ("inode", "path", "dirent_deleted", "inode_reused", "path_ok", "in_use", "type", "mode",
              "uid", "gid", "size", "alloc_size", "links", "atime", "mtime", "ctime", "crtime",
              "dtime", "flags", "target", "parent", "ftype")

    def __init__(self, i: Inode, path: str, name: bytes, parent: int, deleted: bool = False,
                 reused: bool = False, ftype: int = 0, extra: tuple = ()):
        self._i = i
        self.inode = i.ino
        self.path, self.name, self.parent = path, name, parent
        self.dirent_deleted, self.inode_reused = deleted, reused
        self.path_ok = not reused
        self.in_use = i.in_use
        self.ftype = ftype
        self.type = i.type if i.mode else _TYPE_BY_FT.get(ftype, "other")
        f = i.flags
        f.extend(extra)
        self.flags = f
        self.target = ""

    def __getattr__(self, key):
        if key == "_i":
            raise AttributeError(key)
        return getattr(self._i, key)

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.FIELDS}

    def __repr__(self) -> str:
        return "<Entry %d %r%s>" % (self.inode, self.path, " deleted" if self.dirent_deleted else "")


class Stream:
    """Content of one inode. Same interface as the NTFS stream: size, initialized, allocated,
    flags, runs(), read(), iter_chunks(). Holes and unwritten extents read as zeros."""

    def __init__(self, fs: "ExtFS", inode: Inode):
        self._fs = fs
        self.inode = inode
        self.strict = True
        self.size = inode.size
        self.initialized = inode.size
        self.allocated = inode.alloc_size
        self.flags = set()
        self._inline = None      # bytes for fast symlinks / inline data
        self._map = []           # (lblk, nblocks, pblk, unwritten) sorted by lblk
        fmt = inode.mode & S_IFMT
        fl = inode.iflags
        if fl & FL_ENCRYPT:
            self.flags.add("encrypted")
        if fl & FL_COMPR:
            self.flags.add("compressed")
        if fmt not in (S_IFREG, S_IFDIR, S_IFLNK):
            self.size = self.initialized = 0     # i_block of a device node is a device number
            self._inline = b""
        elif fl & FL_INLINE_DATA:
            self.flags.add("inline")
            self._inline = fs._inline_data(inode)
            if len(self._inline) < self.size:
                raise ExtError("inode %d: inline data incomplete (%d of %d bytes found)"
                               % (inode.ino, len(self._inline), self.size))
        elif fmt == S_IFLNK and fs._fast_symlink(inode):
            self.flags.add("inline")
            self._inline = inode.iblock[:inode.size]
        else:
            if fl & FL_EXTENTS:
                self.flags.add("extents")
            self._map = fs._block_map(inode)
            bs = fs.block_size
            need = -(-self.size // bs)
            have = 0
            for (lb, n, _pb, unw) in self._map:
                if lb >= need:
                    break
                if unw:
                    self.flags.add("unwritten")
                else:
                    have += min(n, need - lb)
            if have < need:
                self.flags.add("sparse")
        self._starts = [m[0] for m in self._map]

    def runs(self) -> list:
        """(file_offset, length) of ranges backed by written data, clipped to size, merged."""
        if self._inline is not None:
            return [(0, self.size)] if self.size else []
        bs = self._fs.block_size
        out = []
        for (lb, n, _pb, unw) in self._map:
            a, b = lb * bs, min((lb + n) * bs, self.size)
            if unw or a >= b:
                continue
            if out and out[-1][0] + out[-1][1] == a:
                out[-1] = (out[-1][0], out[-1][1] + b - a)
            else:
                out.append((a, b - a))
        return out

    def read(self, offset: int, length: int) -> bytes:
        if offset < 0 or length <= 0 or offset >= self.size:
            return b""
        end = min(self.size, offset + length)
        if self._inline is not None:
            return self._inline[offset:end]
        bs = self._fs.block_size
        out = bytearray(end - offset)
        i = max(0, bisect_right(self._starts, offset // bs) - 1)
        while i < len(self._map):
            lb, n, pb, unw = self._map[i]
            rs = lb * bs
            if rs >= end:
                break
            a, b = max(rs, offset), min(rs + n * bs, end)
            if a < b and not unw:
                data = self._fs.vol.read(pb * bs + (a - rs), b - a, strict=self.strict)
                if len(data) != b - a:
                    raise ExtError("inode %d: short read at volume offset %d (%d of %d bytes)"
                                   % (self.inode.ino, pb * bs + (a - rs), len(data), b - a))
                out[a - offset:b - offset] = data
            i += 1
        return bytes(out)

    def iter_chunks(self, chunk: int = 1 << 20) -> Iterator[bytes]:
        off = 0
        while off < self.size:
            d = self.read(off, chunk)
            yield d
            off += len(d)


class ExtFS:
    """ext2/ext3/ext4 filesystem on ``volume``. Raises ValueError when there is no usable ext
    superblock, ExtError when the group descriptors cannot be read."""

    MAX_PROBLEMS = 10000

    def __init__(self, volume, cache_bytes: int = 96 << 20):
        self.vol = volume
        self.problems = []        # [{kind, offset, length, detail}] metadata that could not be read/parsed
        self.problems_dropped = 0
        sb = volume.read(1024, 1024, strict=True)
        if len(sb) < 1024 or sb[56:58] != b"\x53\xef":
            raise ValueError("no ext2/ext3/ext4 superblock")
        u32 = lambda o: _U32.unpack_from(sb, o)[0]
        u16 = lambda o: struct.unpack_from("<H", sb, o)[0]
        compat, incompat, ro = u32(92), u32(96), u32(100)
        rev = u32(76)
        if rev == 0:
            compat = incompat = ro = 0
        log_bs = u32(24)
        if log_bs > 6:
            raise ValueError("ext superblock: implausible block size")
        if incompat & 0x8:
            raise ValueError("ext external journal device, not a filesystem")
        bs = self.block_size = 1024 << log_bs
        self._is64 = bool(incompat & 0x80)
        self._huge = bool(ro & 0x8)
        self._largedir = bool(incompat & 0x4000)
        self._filetype = bool(incompat & 0x2)
        self._csum_gd = bool(ro & (0x10 | 0x400))
        self.inodes_count = u32(0)
        self.blocks_count = u32(4) | ((u32(336) << 32) if self._is64 else 0)
        self.first_data_block = u32(20)
        self.blocks_per_group = u32(32)
        self.inodes_per_group = u32(40)
        self.inode_size = u16(88) if rev >= 1 else 128
        self.first_ino = u32(84) if rev >= 1 else 11
        self.desc_size = max(32, u16(254)) if self._is64 else 32
        if (not self.blocks_per_group or not self.inodes_per_group or self.inode_size < 128
                or self.inode_size > bs or self.inodes_per_group > 8 * bs or self.desc_size > bs
                or self.blocks_count <= self.first_data_block):
            raise ValueError("ext superblock: implausible geometry")
        self.groups = -(-(self.blocks_count - self.first_data_block) // self.blocks_per_group)
        if self.groups * self.inodes_per_group < self.inodes_count:
            raise ValueError("ext superblock: inode count does not fit the block groups")
        self._incompat, self._first_meta_bg, self._sparse_super = incompat, u32(260), bool(ro & 0x1)
        state = u16(58)
        free_blocks = u32(12) | ((u32(344) << 32) if self._is64 else 0)
        jinum = u32(224)
        notes = []
        if incompat & 0x4:
            notes.append("needs_recovery: journal not replayed; newest metadata may exist only in the journal")
        if incompat & 0x1:
            notes.append("compression feature: compressed files are returned as stored")
        if incompat & 0x10000:
            notes.append("encrypt feature: encrypted names and content are returned as stored")
        if ro & 0x200:
            notes.append("bigalloc: not tested")
        if self.blocks_count * bs > volume.size:
            notes.append("filesystem (%d bytes) is larger than the volume (%d bytes)"
                         % (self.blocks_count * bs, volume.size))
        u = sb[104:120].hex()
        is4 = bool(incompat & _EXT4_INCOMPAT or ro & _EXT4_RO_COMPAT)
        self.info = {
            "fstype": "ext4" if is4 else ("ext3" if compat & 0x4 else "ext2"),
            "block_size": bs, "blocks_count": self.blocks_count, "free_blocks": free_blocks,
            "inodes_count": self.inodes_count, "free_inodes": u32(16),
            "used_inodes": self.inodes_count - u32(16),
            "inode_size": self.inode_size, "inodes_per_group": self.inodes_per_group,
            "blocks_per_group": self.blocks_per_group, "groups": self.groups,
            "first_inode": self.first_ino, "desc_size": self.desc_size, "revision": rev,
            "features": {"compat": _names(compat, COMPAT), "incompat": _names(incompat, INCOMPAT),
                         "ro_compat": _names(ro, RO_COMPAT)},
            "state": "clean" if state & 1 else "not_clean",
            "state_flags": [n for b, n in ((1, "valid"), (2, "error"), (4, "orphan_recovery")) if state & b],
            "needs_recovery": bool(incompat & 0x4),
            "mtime": iso(u32(44)), "wtime": iso(u32(48)), "mkfs_time": iso(u32(264)),
            "lastcheck": iso(u32(64)), "mount_count": u16(52),
            "volume_name": _text(sb[120:136].split(b"\0")[0]),
            "last_mounted": _text(sb[136:200].split(b"\0")[0]),
            "uuid": "-".join((u[0:8], u[8:12], u[12:16], u[16:20], u[20:32])),
            "journal_inum": jinum, "journal_dev": u32(228), "last_orphan": u32(232),
            "notes": notes,
        }
        self._bcache = OrderedDict()
        self._gcache = OrderedDict()
        self._gcache_bytes = 0
        self._gcache_max = cache_bytes
        self._load_group_descriptors()

    # ------------------------------------------------------------------ low level
    def _problem(self, kind: str, offset: int, length: int, detail) -> None:
        if kind == "inode-table" and self.problems:      # one entry per contiguous unreadable stretch
            last = self.problems[-1]
            if last["kind"] == kind and last["offset"] + last["length"] == offset:
                last["length"] += length
                return
        if len(self.problems) >= self.MAX_PROBLEMS:
            self.problems_dropped += 1
            return
        self.problems.append({"kind": kind, "offset": offset, "length": length,
                              "detail": "%s: %s" % (type(detail).__name__, detail)
                              if isinstance(detail, BaseException) else str(detail)})

    def _vread(self, off: int, n: int) -> bytes:
        if off < 0 or off + n > self.vol.size:
            raise ExtError("range %d+%d is outside the volume" % (off, n))
        d = self.vol.read(off, n, strict=True)
        if len(d) != n:
            raise ExtError("short read at %d: %d of %d bytes" % (off, len(d), n))
        return d

    def _block(self, blk: int) -> bytes:
        """One metadata block, cached. Raises when it cannot be read."""
        c = self._bcache
        d = c.get(blk)
        if d is None:
            d = self._vread(blk * self.block_size, self.block_size)
            c[blk] = d
            if len(c) > 2048:
                c.popitem(last=False)
        else:
            c.move_to_end(blk)
        return d

    def _has_super(self, g: int) -> bool:
        if not self._sparse_super or g <= 1:
            return True
        for base in (3, 5, 7):
            x = g
            while x % base == 0:
                x //= base
            if x == 1:
                return True
        return False

    def _load_group_descriptors(self) -> None:
        bs, ds = self.block_size, self.desc_size
        per = bs // ds
        nblk = -(-self.groups // per)
        plain = nblk if not self._incompat & 0x10 else min(nblk, self._first_meta_bg)
        try:
            parts = [self._vread((self.first_data_block + 1) * bs, plain * bs)] if plain else []
            for nr in range(plain, nblk):           # meta_bg: descriptors live inside their own groups
                g = per * nr
                extra = 1 if self._has_super(g) else 0
                if bs == 1024 and nr == 0 and self.first_data_block == 0:
                    extra += 1
                parts.append(self._vread((self.first_data_block + g * self.blocks_per_group + extra) * bs, bs))
        except ExtError:
            raise
        except Exception as e:
            raise ExtError("group descriptors unreadable: %s: %s" % (type(e).__name__, e))
        raw = b"".join(parts)
        wide = self._is64 and ds >= 64
        self._gib, self._git, self._gflags, self._gunused = [], [], [], []
        free_gd = 0
        for g in range(self.groups):
            o = g * ds
            _bb, ib, it = struct.unpack_from("<III", raw, o)
            flags, unused = struct.unpack_from("<H", raw, o + 18)[0], struct.unpack_from("<H", raw, o + 28)[0]
            if wide:
                _bbh, ibh, ith = struct.unpack_from("<III", raw, o + 32)
                ib |= ibh << 32
                it |= ith << 32
                unused |= struct.unpack_from("<H", raw, o + 50)[0] << 16
            if not self._csum_gd:        # the flags and the unused count mean nothing without the feature
                flags = unused = 0
            fi = struct.unpack_from("<H", raw, o + 14)[0] | ((struct.unpack_from("<H", raw, o + 46)[0] << 16) if wide else 0)
            free_gd += fi
            self._gib.append(ib)
            self._git.append(it)
            self._gflags.append(flags)
            self._gunused.append(min(unused, self.inodes_per_group))
        # The superblock's free count is only refreshed at unmount; the per-group counts are the
        # ones the kernel keeps current, so they are the better match for the bitmaps.
        self.info["free_inodes_gd"] = free_gd
        self.info["used_inodes_gd"] = self.inodes_count - free_gd

    def _group(self, g: int):
        """(inode table bytes for the initialised slots, bitmap bytes or None, bad ranges or None)."""
        c = self._gcache
        e = c.get(g)
        if e is not None:
            c.move_to_end(g)
            return e
        bs, isz, ipg = self.block_size, self.inode_size, self.inodes_per_group
        tbl, bm, bad, bm_ok = b"", None, None, True
        if not self._gflags[g] & 0x1:       # INODE_UNINIT: bitmap and table were never written
            try:
                bm = self._vread(self._gib[g] * bs, bs)
            except Exception as ex:
                self._problem("inode-bitmap", self._gib[g] * bs, bs, ex)
                bm_ok = False
            want = (ipg - self._gunused[g]) * isz
            base = self._git[g] * bs
            try:
                tbl = self._vread(base, want)
            except Exception:
                parts, bad, step = [], [], 65536
                for o in range(0, want, step):
                    n = min(step, want - o)
                    try:
                        parts.append(self._vread(base + o, n))
                    except Exception as ex:
                        parts.append(bytes(n))
                        bad.append((o, o + n))
                        self._problem("inode-table", base + o, n, ex)
                tbl = b"".join(parts)
        e = (tbl, bm, bad, bm_ok)
        c[g] = e
        self._gcache_bytes += len(tbl)
        while self._gcache_bytes > self._gcache_max and len(c) > 1:
            _k, old = c.popitem(last=False)
            self._gcache_bytes -= len(old[0])
        return e

    def inode(self, ino: int) -> Inode:
        """The inode slot ``ino``. Out-of-range numbers and unreadable slots give an all-zero
        inode with ``readable`` False."""
        if ino < 1 or ino > self.inodes_count:
            return Inode(self, ino, None, 0, False, readable=False)
        g, idx = divmod(ino - 1, self.inodes_per_group)
        tbl, bm, bad, bm_ok = self._group(g)
        used = bm is not None and (bm[idx >> 3] >> (idx & 7)) & 1
        off = idx * self.inode_size
        if off + self.inode_size > len(tbl):
            return Inode(self, ino, None, 0, used, bitmap_ok=bm_ok)      # never-initialised slot
        if bad and any(s < off + self.inode_size and off < e for s, e in bad):
            return Inode(self, ino, None, 0, used, readable=False, bitmap_ok=bm_ok)
        return Inode(self, ino, tbl, off, used, bitmap_ok=bm_ok)

    # ------------------------------------------------------------------ block maps
    def _block_map(self, inode: Inode) -> list:
        """[(lblk, nblocks, pblk, unwritten)] sorted by lblk. Raises when a map block is
        unreadable or malformed."""
        if inode.iflags & FL_EXTENTS:
            out = []
            self._extents(inode.iblock, None, out, set(), inode.ino)
            out.sort()
            return out
        return self._indirect(inode)

    def _extents(self, node: bytes, want_depth, out: list, seen: set, ino: int) -> None:
        magic, entries, _mx, depth = struct.unpack_from("<HHHH", node, 0)
        if magic != 0xF30A:
            raise ExtError("inode %d: bad extent header magic 0x%04x" % (ino, magic))
        if depth > 5 or (want_depth is not None and depth != want_depth) or entries > (len(node) - 12) // 12:
            raise ExtError("inode %d: malformed extent node" % ino)
        for i in range(entries):
            o = 12 + i * 12
            if depth == 0:
                lblk, ln, hi, lo = struct.unpack_from("<IHHI", node, o)
                unw = ln > 32768
                if unw:
                    ln -= 32768
                if ln:
                    out.append((lblk, ln, (hi << 32) | lo, unw))
            else:
                _lblk, lo, hi, _ = struct.unpack_from("<IIHH", node, o)
                child = (hi << 32) | lo
                if child in seen:
                    raise ExtError("inode %d: extent tree loop" % ino)
                seen.add(child)
                self._extents(self._block(child), depth - 1, out, seen, ino)

    def _indirect(self, inode: Inode) -> list:
        bs = self.block_size
        per = bs // 4
        nblocks = -(-inode.size // bs)
        ptr = struct.unpack("<15I", inode.iblock)
        fmt = "<%dI" % per
        out = []

        def add(lb, pb):
            if out:
                l0, n0, p0, _u = out[-1]
                if l0 + n0 == lb and p0 + n0 == pb:
                    out[-1] = (l0, n0 + 1, p0, False)
                    return
            out.append((lb, 1, pb, False))

        def walk(blk, level, base):
            if not blk or base >= nblocks:
                return
            tbl = struct.unpack(fmt, self._block(blk))
            span = per ** (level - 1)
            for j, x in enumerate(tbl):
                lb = base + j * span
                if lb >= nblocks:
                    break
                if x:
                    if level == 1:
                        add(lb, x)
                    else:
                        walk(x, level - 1, lb)

        for i in range(min(12, nblocks)):
            if ptr[i]:
                add(i, ptr[i])
        walk(ptr[12], 1, 12)
        walk(ptr[13], 2, 12 + per)
        walk(ptr[14], 3, 12 + per + per * per)
        return out

    def _fast_symlink(self, inode: Inode) -> bool:
        if inode.iflags & FL_EXTENTS or inode.size >= 60:
            return False
        xattr = self.block_size if inode.file_acl else 0     # an xattr block is counted in i_blocks
        return inode.alloc_size - xattr <= 0

    def _inline_data(self, inode: Inode) -> bytes:
        """i_block (60 bytes) followed by the in-inode ``system.data`` attribute, if any."""
        data = inode.iblock[:min(inode.size, 60)] if not inode.is_dir else inode.iblock
        x = inode._xtra
        if not x or len(x) < 8:
            return data
        start = struct.unpack_from("<H", x, 0)[0]
        if start + 4 > len(x) or _U32.unpack_from(x, start)[0] != 0xEA020000:
            return data
        first = p = start + 4
        while p + 16 <= len(x) and x[p:p + 4] != b"\0\0\0\0":
            nlen, idx, voff, _inum, vsize = struct.unpack_from("<BBHII", x, p)
            if idx == 7 and x[p + 16:p + 16 + nlen] == b"data":
                if first + voff + vsize <= len(x):
                    return inode.iblock + x[first + voff:first + voff + vsize] if vsize else data
                break
            p += (16 + nlen + 3) & ~3
        return data

    # ------------------------------------------------------------------ public: content
    def open(self, ino: int) -> Stream:
        i = self.inode(ino)
        if not i.readable:
            raise ExtError("inode %d is out of range or unreadable" % ino)
        return Stream(self, i)

    def readlink(self, ino_or_inode) -> bytes:
        i = ino_or_inode if isinstance(ino_or_inode, Inode) else self.inode(ino_or_inode)
        s = Stream(self, i)
        return s.read(0, min(s.size, 65536))

    def journal_inode(self) -> Optional[int]:
        """Inode number of the internal journal, None when there is none (ext2, external journal)."""
        n = self.info["journal_inum"]
        return n if "has_journal" in self.info["features"]["compat"] and 0 < n <= self.inodes_count else None

    # ------------------------------------------------------------------ public: inodes
    def in_use_count(self) -> int:
        """Inodes marked in use in the inode bitmaps (compare with info['used_inodes'])."""
        ipg = self.inodes_per_group
        mask = (1 << ipg) - 1
        total = 0
        for g in range(self.groups):
            if self._gflags[g] & 0x1:
                continue
            e = self._gcache.get(g)
            try:
                bm = e[1] if e is not None else self._vread(self._gib[g] * self.block_size, self.block_size)
            except Exception as ex:
                self._problem("inode-bitmap", self._gib[g] * self.block_size, self.block_size, ex)
                continue
            if bm:
                total += bin(int.from_bytes(bm[:(ipg + 7) // 8], "little") & mask).count("1")
        return total

    def iter_inodes(self, include_unused: bool = False) -> Iterator[Inode]:
        """Every inode slot that is in use or shows a trace of past use, in inode order.
        ``include_unused=True`` also yields never-used (all-zero) slots, including those of
        uninitialised groups."""
        isz, ipg = self.inode_size, self.inodes_per_group
        for g in range(self.groups):
            tbl, bm, bad, bm_ok = self._group(g)
            base = g * ipg + 1
            last = min(ipg, self.inodes_count - g * ipg)
            have = len(tbl) // isz
            quiet = not bad and (not bm or not any(bm)) and tbl.count(0) == len(tbl)
            if quiet and not include_unused:
                continue
            for idx in range(last):
                used = bm is not None and (bm[idx >> 3] >> (idx & 7)) & 1
                off = idx * isz
                if idx >= have:
                    if used or include_unused:
                        yield Inode(self, base + idx, None, 0, used, bitmap_ok=bm_ok)
                    continue
                unreadable = bool(bad) and any(s < off + isz and off < e for s, e in bad)
                if unreadable:
                    yield Inode(self, base + idx, None, 0, used, readable=False, bitmap_ok=bm_ok)
                    continue
                if not used and not include_unused and tbl[off:off + 128] == _ZERO_BASE:
                    continue
                yield Inode(self, base + idx, tbl, off, used, bitmap_ok=bm_ok)

    # ------------------------------------------------------------------ directories
    def _dir_areas(self, inode: Inode) -> list:
        """[(lblk, bytes)] of the directory's blocks that could be read."""
        if inode.iflags & FL_INLINE_DATA:
            d = self._inline_data(inode)
            return [(-1, d[4:60])] + ([(-1, d[60:])] if len(d) > 60 else [])
        bs = self.block_size
        try:
            runs = self._block_map(inode)
        except Exception as ex:
            self._problem("dir-map", 0, 0, "inode %d: %s: %s" % (inode.ino, type(ex).__name__, ex))
            return []
        nblocks = -(-inode.size // bs)
        out = []
        for (lb, n, pb, unw) in runs:
            n = min(n, nblocks - lb)
            if unw or n <= 0:
                continue
            for i in range(0, n, 256):
                cnt = min(256, n - i)
                try:
                    data = self._vread((pb + i) * bs, cnt * bs)
                    out.extend((lb + i + j, data[j * bs:(j + 1) * bs]) for j in range(cnt))
                except Exception:
                    for j in range(cnt):
                        try:
                            out.append((lb + i + j, self._vread((pb + i + j) * bs, bs)))
                        except Exception as ex:
                            self._problem("dir-block", (pb + i + j) * bs, bs,
                                          "inode %d: %s: %s" % (inode.ino, type(ex).__name__, ex))
        return out

    @staticmethod
    def _name_ok(name: bytes) -> bool:
        if not name or name in (b".", b"..") or b"/" in name:
            return False
        return min(name) >= 0x20 and 0x7F not in name

    def _slack(self, b: bytes, q: int, end: int, res: list) -> None:
        """Former directory entries left in the unused tail of a record."""
        icount, ft_feature, n = self.inodes_count, self._filetype, len(b)
        while q + 8 <= end:
            ino, rl, nl, ft = _DIRENT.unpack_from(b, q)
            if not ft_feature:
                nl, ft = nl | (ft << 8), 0
            need = (8 + nl + 3) & ~3
            if (0 < ino <= icount and 0 < nl <= 255 and rl >= need and not rl & 3 and q + need <= end
                    and q + rl <= n and ft <= 7 and self._name_ok(b[q + 8:q + 8 + nl])):
                res.append((b[q + 8:q + 8 + nl], ino, ft, True))
                q += need
            else:
                q += 4

    def _parse_dir_area(self, b: bytes, lblk: int, indexed: bool, res: list, dino: int = 0) -> None:
        """Append (name, inode, ftype, deleted) for every live and slack entry of one block.
        htree directories are read as linear ones; the index blocks themselves are skipped."""
        n, p = len(b), 0
        icount, ft_feature = self.inodes_count, self._filetype
        while p + 8 <= n:
            ino, rl, nl, ft = _DIRENT.unpack_from(b, p)
            if not ft_feature:
                nl, ft = nl | (ft << 8), 0
            if rl == 0 and n == 65536:
                rl = 65536
            if rl < 8 or rl & 3 or p + rl > n:
                # Record chain broken. An all-zero block is an unused directory block; anything
                # else is damage: salvage what still looks like an entry (reported as deleted).
                if p or any(b):
                    self._problem("dir-corrupt", 0, 0, "inode %d: directory block %d: bad record at byte %d"
                                  % (dino, lblk, p))
                    self._slack(b, p, n, res)
                return
            end = p + rl
            need = (8 + nl + 3) & ~3
            if ino == 0:
                if nl == 0:
                    if indexed and rl == n:
                        return                                   # htree interior node
                    if not (ft == 0xDE and rl == 12):            # 0xDE = checksum tail
                        self._slack(b, p + 8, end, res)
                elif nl <= 255 and need <= rl and ft <= 7 and self._name_ok(b[p + 8:p + 8 + nl]):
                    # first record of a block whose entry was deleted: name survives, inode zeroed
                    res.append((b[p + 8:p + 8 + nl], 0, ft, True))
                    self._slack(b, p + need, end, res)
                else:
                    self._slack(b, p + 8, end, res)
            elif need > rl or ino > icount or nl == 0:
                self._slack(b, p + 8, end, res)
            else:
                name = b[p + 8:p + 8 + nl]
                res.append((name, ino, ft, False))
                if not (indexed and lblk == 0 and p == 12 and name == b".."):   # htree root lives here
                    self._slack(b, p + need, end, res)
            p = end

    def _dir_entries(self, inode: Inode) -> list:
        res = []
        indexed = bool(inode.iflags & FL_INDEX)
        for lblk, b in self._dir_areas(inode):
            self._parse_dir_area(b, lblk, indexed, res, inode.ino)
        return res

    def _dotdot(self, inode: Inode) -> Optional[int]:
        """Parent recorded inside a directory, None when it cannot be read."""
        try:
            if inode.iflags & FL_INLINE_DATA:
                return _U32.unpack_from(inode.iblock, 0)[0]
            m = self._block_map(inode)
            if not m or m[0][0] != 0 or m[0][3]:
                return None
            b = self._block(m[0][2])
            rl = struct.unpack_from("<H", b, 4)[0]
            if b[8:9] != b"." or rl < 12 or b[rl + 8:rl + 10] != b"..":
                return None
            return _U32.unpack_from(b, rl)[0]
        except Exception:
            return None

    def _judge_deleted(self, inode: Inode, ft: int, dino: int, dmtime: int, dup: bool) -> list:
        """Flags for a slack entry. Any ``reuse:*`` flag means the name must not be read as
        describing the inode's present metadata or content."""
        if dup:
            return ["dup_of_live"]       # stale copy of an entry that is still live in this directory
        if not inode.readable:
            return []
        out = []
        mft = _FT_BY_MODE.get(inode.mode & S_IFMT, 0)
        if ft and mft and ft != mft:
            out.append("reuse:type")
        # The entry was removed no later than the directory's last modification; an inode born
        # after that cannot be the file the entry named.
        if inode.crtime_sec and dmtime and inode.crtime_sec > dmtime:
            out.append("reuse:crtime")
        if inode.in_use:
            if ft == 2 and mft == 2:
                dd = self._dotdot(inode)
                if dd is not None and dd != dino:
                    out.append("reuse:parent")
            if not out:
                # Live under some other name: either the same file after a rename / removed hard
                # link, or a different file that was given the freed inode. Not distinguishable.
                out.append("reuse:in-use-elsewhere")
        else:
            if inode.empty:
                out.append("inode_empty")
            elif inode.dtime_sec and dmtime and inode.dtime_sec > dmtime:
                # Freed after this directory last changed, so not by the removal of this entry:
                # the inode has had a later owner. (Also seen when a file was unlinked while
                # still open, or when the directory's mtime was set back, e.g. by rsync -t.)
                out.append("reuse:dtime")
        return out

    def walk(self, orphans: bool = True) -> Iterator[Entry]:
        """Every directory entry reachable from the root, live and deleted, then (``orphans``)
        every inode that no directory entry accounts for, as ``/<orphan>/<inode>``.

        Deleted entries (``dirent_deleted``) come from directory slack:

        * ``inode_reused`` True, with a flag saying why: ``reuse:type`` (entry and inode disagree
          on the file type), ``reuse:crtime`` (inode created after the directory last changed),
          ``reuse:parent`` (a directory whose ``..`` points elsewhere), ``reuse:dtime`` (a free
          inode that was freed after the directory last changed; an unlink of a still-open file
          or a directory mtime set backwards looks like this too), or ``reuse:in-use-elsewhere``
          (the inode is in use under another name and nothing proves it is the same file; a
          rename looks like this too). ``path_ok`` is then False. The first three are
          contradictions; the last two are "cannot be trusted", not proof of reuse.
        * ``dup_of_live``: the same name and inode are also live in that directory (leftover of a
          block reorganisation); not a deletion.
        * inode 0 with flag ``inode_zeroed``: the name survived, the inode number did not.
        * otherwise the inode is free and nothing contradicts the entry. That is absence of
          contradiction, not proof.

        Orphans: in-use inodes without a live entry (flag ``no_dirent``; reserved inodes such as
        the journal also carry ``reserved``), and freed inodes that no entry, live or deleted,
        refers to (``in_use`` False, ``no_dirent``).
        """
        icount = self.inodes_count
        live = bytearray(icount + 1)       # live entries per inode, saturating at 255
        dele = bytearray(icount + 1)       # referenced by a deleted entry
        root = self.inode(2)
        live[2] = 1
        yield Entry(root, "/", b"", 2)
        visited = {2}
        stack = [(2, "")]
        while stack:
            dino, dpath = stack.pop()
            dinode = self.inode(dino)
            ents = self._dir_entries(dinode)
            live_here = {(nm, i) for (nm, i, _f, d) in ents if not d}
            seen_del = set()
            for (name, ino, ft, deleted) in ents:
                if not deleted:
                    if name == b"." or name == b"..":
                        continue
                    i = self.inode(ino)
                    extra = []
                    mft = _FT_BY_MODE.get(i.mode & S_IFMT, 0)
                    if ft and mft and ft != mft:
                        extra.append("ftype_mismatch")
                    if not i.in_use and i.bitmap_ok:
                        extra.append("inode_not_in_use")
                    path = dpath + "/" + _text(name)
                    if i.is_dir and i.readable:
                        if ino in visited:
                            extra.append("dir_loop")
                        else:
                            visited.add(ino)
                            stack.append((ino, path))
                    e = Entry(i, path, name, dino, ftype=ft, extra=tuple(extra))
                    if live[ino] < 255:
                        live[ino] += 1
                    if i.is_link and i.readable:
                        try:
                            e.target = _text(self.readlink(i))
                        except Exception as ex:
                            e.flags.append("target_unreadable")
                            self._problem("symlink", 0, 0, "inode %d: %s: %s" % (ino, type(ex).__name__, ex))
                    yield e
                else:
                    key = (name, ino)
                    if key in seen_del:
                        continue
                    seen_del.add(key)
                    path = dpath + "/" + _text(name)
                    if ino == 0:
                        yield Entry(Inode(self, 0, None, 0, False, readable=False), path, name, dino,
                                    deleted=True, ftype=ft, extra=("inode_zeroed",))
                        continue
                    i = self.inode(ino)
                    dele[ino] = 1
                    fl = self._judge_deleted(i, ft, dino, dinode.mtime_sec, key in live_here)
                    yield Entry(i, path, name, dino, deleted=True, ftype=ft, extra=tuple(fl),
                                reused=any(x.startswith("reuse:") for x in fl))
        if not orphans:
            return
        for i in self.iter_inodes():
            n = i.ino
            if live[n]:
                continue
            if i.in_use:
                extra = ["no_dirent"]
                if n < self.first_ino:
                    if not i.mode:
                        continue
                    extra.append("reserved")
                yield Entry(i, "%s/%d" % (ORPHAN_DIR, n), b"%d" % n, 0, extra=tuple(extra))
            elif not dele[n] and i.readable:
                yield Entry(i, "%s/%d" % (ORPHAN_DIR, n), b"%d" % n, 0, extra=("no_dirent",))
