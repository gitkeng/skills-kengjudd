"""Read-only XFS reader over a Volume-like object (v4 and v5 / CRC filesystems).

Library module: imported, never run. Standard library only. On-disk layout follows the Linux
kernel headers fs/xfs/libxfs/xfs_format.h, xfs_da_format.h and xfs_log_format.h.

The only thing assumed about the volume is ``volume.size`` and
``volume.read(offset, length, strict=True) -> bytes``. Nothing is ever written and the log is
never replayed: the filesystem is read exactly as it lies on disk. ``info['log']`` says whether
the internal log ends with an unmount record (``clean``); when it does not (``dirty``), the
newest metadata may exist only in the log and listings can be stale. That is reported
(``info['needs_recovery']``), not repaired.

The interface matches ``_ext.ExtFS`` where the two filesystems agree (``info``, ``problems``,
``inode()``, ``open()``, ``readlink()``, ``walk()``, ``iter_inodes()``, ``in_use_count()``), with
the same two rules:

* Metadata that cannot be read (AGI, inode B+tree block, inode chunk, directory block) never
  stops a listing. The gap is recorded in ``XfsFS.problems`` and the walk continues.
* Content reads (``Stream.read``) never hide a gap: an unreadable range raises whatever the
  volume raised, unless the caller sets ``stream.strict = False``.

Inode numbers are sparse 64-bit values (AG number, block, slot), so callers must not size
arrays by inode number. In-use status comes from the inode B+tree of each allocation group.

Deleted directory entries are recovered from free space inside directory data blocks: XFS
overwrites only the first four bytes of a removed entry (its inode number's high half), so the
name and the low 32 bits of the inode number usually survive, and the entry's own offset tag
confirms it. Such entries carry ``inode_reused`` / ``path_ok`` like the ext reader. Short-form
(in-inode) directories are compacted on removal, so nothing survives there.

Times are UTC ``YYYY-MM-DDTHH:MM:SSZ`` strings ('' when not set); raw values are ``<field>_sec``
and ``<field>_nsec``. ``crtime`` exists only on v5 (version 3 inodes). XFS has no deletion time.

Not handled (see also ``info['notes']``): checksum verification, log replay or parsing beyond the
clean/dirty check, the realtime device (realtime files raise on read), external logs, extended
attribute content, the metadata directory tree of the metadir feature, recursion into deleted
directories.
"""
from __future__ import annotations

import datetime
import struct
from bisect import bisect_right
from collections import OrderedDict
from typing import Iterator, Optional

__all__ = ["XfsFS", "XfsError", "Inode", "Entry", "Stream"]

S_IFMT, S_IFSOCK, S_IFLNK, S_IFREG, S_IFBLK, S_IFDIR, S_IFCHR, S_IFIFO = (
    0xF000, 0xC000, 0xA000, 0x8000, 0x6000, 0x4000, 0x2000, 0x1000)

SB_MAGIC, AGI_MAGIC = b"XFSB", b"XAGI"
IBT_MAGICS = (b"IABT", b"IAB3")
BMAP_MAGICS = (b"BMAP", b"BMA3")
DIR_BLOCK_MAGICS = (b"XD2B", b"XDB3")
DIR_DATA_MAGICS = (b"XD2D", b"XDD3")
SYMLINK_MAGIC = b"XSLM"
LOG_MAGIC = 0xFEEDBABE
XLOG_UNMOUNT_TRANS = 0x20
NULLAGINO = 0xFFFFFFFF

FMT_DEV, FMT_LOCAL, FMT_EXTENTS, FMT_BTREE = 0, 1, 2, 3

# di_flags / di_flags2
DIFLAG_REALTIME, DIFLAG_PREALLOC, DIFLAG_IMMUTABLE, DIFLAG_APPEND = 0x1, 0x2, 0x8, 0x10
DIFLAG2_REFLINK, DIFLAG2_BIGTIME, DIFLAG2_NREXT64, DIFLAG2_METADATA = 0x2, 0x8, 0x10, 0x20

VERSION_BITS = {0x10: "attr", 0x20: "nlink", 0x40: "quota", 0x80: "align", 0x100: "dalign",
                0x200: "shared", 0x400: "logv2", 0x800: "sector", 0x1000: "extflg", 0x2000: "dirv2",
                0x4000: "borg", 0x8000: "morebits"}
FEATURES2 = {0x2: "lazysbcount", 0x8: "attr2", 0x10: "parent", 0x80: "projid32bit", 0x100: "crc",
             0x200: "ftype"}
RO_COMPAT = {0x1: "finobt", 0x2: "rmapbt", 0x4: "reflink", 0x8: "inobtcount"}
INCOMPAT = {0x1: "ftype", 0x2: "sparse_inodes", 0x4: "meta_uuid", 0x8: "bigtime", 0x10: "needsrepair",
            0x20: "nrext64", 0x40: "exchrange", 0x80: "parent", 0x100: "metadir", 0x200: "zoned",
            0x400: "zone_gaps"}
LOG_INCOMPAT = {0x1: "log_xattrs"}

_EPOCH = datetime.datetime(1970, 1, 1)
_BIGTIME_OFFSET = 1 << 31                 # bigtime epoch is 1901-12-13T20:45:52Z
_FT_BY_MODE = {S_IFREG: 1, S_IFDIR: 2, S_IFCHR: 3, S_IFBLK: 4, S_IFIFO: 5, S_IFSOCK: 6, S_IFLNK: 7}
_TYPE_BY_FT = {1: "file", 2: "dir", 7: "link"}
_OTHER_FLAG = {S_IFCHR: "chardev", S_IFBLK: "blockdev", S_IFIFO: "fifo", S_IFSOCK: "socket"}
ORPHAN_DIR = "/<orphan>"
DIR2_LEAF_OFFSET = 1 << 35                 # byte offset of the leaf space in a directory (32 GiB)
_BE16, _BE32, _BE64 = struct.Struct(">H"), struct.Struct(">I"), struct.Struct(">Q")


class XfsError(Exception):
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
    return b.decode("utf-8", "backslashreplace")


def _names(bits: int, table: dict) -> list:
    return [table.get(1 << i, "unknown_0x%x" % (1 << i)) for i in range(32) if bits & (1 << i)]


def _u16(b, o):
    return _BE16.unpack_from(b, o)[0]


def _u32(b, o):
    return _BE32.unpack_from(b, o)[0]


def _u64(b, o):
    return _BE64.unpack_from(b, o)[0]


def _extent(rec: bytes, o: int) -> tuple:
    """(startoff, blockcount, startblock, unwritten) of one packed bmbt record."""
    l0, l1 = _u64(rec, o), _u64(rec, o + 8)
    return ((l0 >> 9) & ((1 << 54) - 1), l1 & 0x1FFFFF, ((l0 & 0x1FF) << 43) | (l1 >> 21), bool(l0 >> 63))


class Inode:
    """One inode slot. ``in_use`` comes from the inode B+tree, not from the inode itself."""

    __slots__ = ("ino", "in_use", "readable", "bitmap_ok", "mode", "uid", "gid", "size", "links",
                 "version", "format", "aformat", "forkoff", "nextents", "anextents", "diflags",
                 "diflags2", "generation", "next_unlinked", "nblocks", "alloc_size", "magic_ok",
                 "atime_sec", "mtime_sec", "ctime_sec", "crtime_sec", "dtime_sec",
                 "atime_nsec", "mtime_nsec", "ctime_nsec", "crtime_nsec", "dfork", "on_unlinked",
                 "sparse_hint")

    def __init__(self, fs: "XfsFS", ino: int, buf, off: int, in_use, readable: bool = True,
                 bitmap_ok: bool = True):
        self.ino = ino
        self.in_use = bool(in_use)
        self.readable = readable
        self.bitmap_ok = bitmap_ok
        self.on_unlinked = False
        self.dtime_sec = 0
        self.mode = self.uid = self.gid = self.size = self.links = self.version = 0
        self.format = self.aformat = self.forkoff = self.nextents = self.anextents = 0
        self.diflags = self.diflags2 = self.generation = self.nblocks = self.alloc_size = 0
        self.next_unlinked = NULLAGINO
        self.atime_sec = self.mtime_sec = self.ctime_sec = self.crtime_sec = 0
        self.atime_nsec = self.mtime_nsec = self.ctime_nsec = self.crtime_nsec = None
        self.dfork = b""
        self.sparse_hint = False
        self.magic_ok = buf is not None and buf[off:off + 2] == b"IN"
        if not self.magic_ok:
            if buf is not None and any(buf[off:off + fs.inode_size]):
                self.readable = False         # something is there, but it is not an inode
            return
        b = buf
        self.mode = _u16(b, off + 2)
        v = self.version = b[off + 4]
        self.format = b[off + 5]
        self.uid, self.gid = _u32(b, off + 8), _u32(b, off + 12)
        self.links = _u32(b, off + 16) if v >= 2 else _u16(b, off + 6)
        self.size = _u64(b, off + 56)
        self.nblocks = _u64(b, off + 64)
        self.forkoff = b[off + 82]
        self.aformat = b[off + 83] if b[off + 83] < 128 else b[off + 83] - 256
        self.diflags = _u16(b, off + 90)
        self.generation = _u32(b, off + 92)
        self.next_unlinked = _u32(b, off + 96)
        if v >= 3:
            self.diflags2 = _u64(b, off + 120)
        if v >= 3 and self.diflags2 & DIFLAG2_NREXT64:
            self.nextents, self.anextents = _u64(b, off + 24), _u32(b, off + 76)
        else:
            self.nextents, self.anextents = _u32(b, off + 76), _u16(b, off + 80)
        big = bool(self.diflags2 & DIFLAG2_BIGTIME)
        self.atime_sec, self.atime_nsec = self._ts(b, off + 32, big)
        self.mtime_sec, self.mtime_nsec = self._ts(b, off + 40, big)
        self.ctime_sec, self.ctime_nsec = self._ts(b, off + 48, big)
        if v >= 3:
            self.crtime_sec, self.crtime_nsec = self._ts(b, off + 144, big)
        core = 176 if v >= 3 else 100
        lit = fs.inode_size - core
        dsize = self.forkoff * 8 if self.forkoff else lit
        if dsize > lit or core > fs.inode_size:
            self.readable = False
            return
        self.dfork = bytes(b[off + core:off + core + dsize])
        self.alloc_size = self.nblocks * fs.block_size
        fmt = self.mode & S_IFMT
        self.sparse_hint = bool(fmt == S_IFREG and self.size and self.format != FMT_LOCAL
                                and self.alloc_size < -(-self.size // fs.block_size) * fs.block_size)

    @staticmethod
    def _ts(b, o, big: bool) -> tuple:
        if big:
            v = _u64(b, o)
            return v // 1000000000 - _BIGTIME_OFFSET, v % 1000000000
        sec = struct.unpack_from(">i", b, o)[0]
        return sec, _u32(b, o + 4)

    atime = property(lambda self: iso(self.atime_sec))
    mtime = property(lambda self: iso(self.mtime_sec))
    ctime = property(lambda self: iso(self.ctime_sec))
    crtime = property(lambda self: iso(self.crtime_sec))
    dtime = property(lambda self: "")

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
        return not (self.mode or self.ctime_sec or self.links or self.size)

    @property
    def flags(self) -> list:
        f = []
        fmt = self.mode & S_IFMT
        if fmt in _OTHER_FLAG:
            f.append(_OTHER_FLAG[fmt])
        elif self.mode and fmt not in _FT_BY_MODE:
            f.append("unknown_type")
        if self.format == FMT_BTREE:
            f.append("bmap_btree")
        elif self.format == FMT_LOCAL and self.mode:
            f.append("inline")
        for bit, name in ((DIFLAG_REALTIME, "realtime"), (DIFLAG_PREALLOC, "prealloc"),
                          (DIFLAG_IMMUTABLE, "immutable"), (DIFLAG_APPEND, "append_only")):
            if self.diflags & bit:
                f.append(name)
        if self.diflags2 & DIFLAG2_REFLINK:
            f.append("reflink")
        if self.diflags2 & DIFLAG2_METADATA:
            f.append("metadata")
        if self.sparse_hint:
            f.append("sparse")
        if self.forkoff:
            f.append("xattr")
        if self.on_unlinked:
            f.append("unlinked_list")
        if not self.readable:
            f.append("inode_unreadable")
        if not self.bitmap_ok:
            f.append("bitmap_unreadable")
        return f


class Entry:
    """One row of a listing; same fields as ``_ext.Entry``. ``ftype`` is the file type code
    stored in the directory entry (0 when the filesystem does not store it)."""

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
    """Content of one inode. Same interface as the ext and NTFS streams: size, initialized,
    allocated, flags, runs(), read(), iter_chunks(). Holes and unwritten extents read as zeros."""

    def __init__(self, fs: "XfsFS", inode: Inode):
        self._fs = fs
        self.inode = inode
        self.strict = True
        self.size = inode.size
        self.initialized = inode.size
        self.allocated = inode.alloc_size
        self.flags = set()
        self._inline = None
        self._map = []           # (lblk, nblocks, fsblock, unwritten) sorted by lblk
        fmt = inode.mode & S_IFMT
        if inode.diflags & DIFLAG_REALTIME:
            raise XfsError("inode %d: data is on the realtime device, which this reader does not read"
                           % inode.ino)
        if fmt not in (S_IFREG, S_IFDIR, S_IFLNK) or inode.format == FMT_DEV:
            self.size = self.initialized = 0
            self._inline = b""
        elif inode.format == FMT_LOCAL:
            self.flags.add("inline")
            self._inline = inode.dfork[:self.size]
            if len(self._inline) < self.size:
                raise XfsError("inode %d: inline data incomplete (%d of %d bytes)"
                               % (inode.ino, len(self._inline), self.size))
        else:
            self._map = fs._block_map(inode)
            if fmt == S_IFLNK:
                self.flags.add("remote_symlink")
                self._inline = fs._remote_symlink(inode, self._map)
                self._map = []
            else:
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
                voff = self._fs.fsb_offset(pb) + (a - rs)
                data = self._fs.vol.read(voff, b - a, strict=self.strict)
                if len(data) != b - a:
                    raise XfsError("inode %d: short read at volume offset %d (%d of %d bytes)"
                                   % (self.inode.ino, voff, len(data), b - a))
                out[a - offset:b - offset] = data
            i += 1
        return bytes(out)

    def iter_chunks(self, chunk: int = 1 << 20) -> Iterator[bytes]:
        off = 0
        while off < self.size:
            d = self.read(off, chunk)
            yield d
            off += len(d)


class XfsFS:
    """XFS filesystem on ``volume``. Raises ValueError when there is no usable XFS superblock."""

    MAX_PROBLEMS = 10000

    def __init__(self, volume, cache_bytes: int = 96 << 20):
        self.vol = volume
        self.problems = []
        self.problems_dropped = 0
        sb = volume.read(0, 512, strict=True)
        if len(sb) < 512 or sb[:4] != SB_MAGIC:
            raise ValueError("no XFS superblock")
        ver = _u16(sb, 100)
        vnum = ver & 0xF
        if vnum not in (4, 5):
            raise ValueError("XFS superblock version %d is not supported (only 4 and 5)" % vnum)
        self.v5 = vnum == 5
        bs = self.block_size = _u32(sb, 4)
        self.sect_size = _u16(sb, 102)
        self.inode_size = _u16(sb, 104)
        self.blocklog, self.inopblog, self.agblklog = sb[120], sb[123], sb[124]
        self.agblocks, self.agcount = _u32(sb, 84), _u32(sb, 88)
        self.dblocks = _u64(sb, 8)
        if (bs < 512 or bs > 65536 or bs != 1 << self.blocklog or self.inode_size < 256
                or self.inode_size > 2048 or self.inode_size * (1 << self.inopblog) != bs
                or not self.agblocks or not self.agcount or self.agblocks > 1 << self.agblklog
                or self.sect_size < 512 or self.sect_size > bs):
            raise ValueError("XFS superblock: implausible geometry")
        self.agino_log = self.inopblog + self.agblklog
        self.features2 = _u32(sb, 200) if ver & 0x8000 else 0
        compat = ro = incompat = log_incompat = 0
        if self.v5:
            compat, ro, incompat, log_incompat = _u32(sb, 208), _u32(sb, 212), _u32(sb, 216), _u32(sb, 220)
        self.ftype = bool(incompat & 0x1) if self.v5 else bool(self.features2 & 0x200)
        self.sparse_inodes = bool(incompat & 0x2)
        self.dir_block_size = bs << sb[192]
        self.root_ino = _u64(sb, 56)
        self.rootino = self.root_ino
        self.logstart, self.logblocks = _u64(sb, 48), _u32(sb, 96)
        rblocks = _u64(sb, 16)
        icount, ifree = _u64(sb, 128), _u64(sb, 136)
        self.inodes_count = icount
        self.special = {}
        for o, what in ((64, "rt-bitmap"), (72, "rt-summary"), (160, "user-quota"), (168, "group-quota")):
            n = _u64(sb, o)
            if n and n != (1 << 64) - 1:
                self.special[n] = what
        if self.v5:
            n = _u64(sb, 232)
            if n and n != (1 << 64) - 1:
                self.special[n] = "project-quota"
        notes = []
        known_incompat = sum(INCOMPAT)
        if incompat & ~known_incompat:
            notes.append("unknown incompat features 0x%x: the reader may misread this filesystem"
                         % (incompat & ~known_incompat))
        if incompat & 0x10:
            notes.append("needsrepair: the filesystem was marked as needing xfs_repair")
        if incompat & 0x100:
            notes.append("metadir: the metadata directory tree is not listed")
        if rblocks:
            notes.append("realtime section present: files on the realtime device cannot be read")
        if not self.logstart:
            notes.append("external log device: the log is not on this volume and was not checked")
        if sb[126]:
            notes.append("sb_inprogress set: mkfs did not finish")
        if self.dblocks * bs > volume.size:
            notes.append("filesystem (%d bytes) is larger than the volume (%d bytes)" % (self.dblocks * bs, volume.size))
        u = sb[32:48].hex()
        self.info = {
            "fstype": "xfs", "version": vnum, "block_size": bs, "blocks_count": self.dblocks,
            "free_blocks": _u64(sb, 144), "inodes_count": icount, "free_inodes": ifree,
            "used_inodes": icount - ifree, "inode_size": self.inode_size, "sector_size": self.sect_size,
            "ag_count": self.agcount, "ag_blocks": self.agblocks, "dir_block_size": self.dir_block_size,
            "root_inode": self.root_ino, "realtime_blocks": rblocks,
            "features": {"version": _names(ver & 0xFFF0, VERSION_BITS),
                         "features2": _names(self.features2, FEATURES2),
                         "compat": _names(compat, {}), "ro_compat": _names(ro, RO_COMPAT),
                         "incompat": _names(incompat, INCOMPAT),
                         "log_incompat": _names(log_incompat, LOG_INCOMPAT)},
            "volume_name": _text(sb[108:120].split(b"\0")[0]),
            "uuid": "-".join((u[0:8], u[8:12], u[12:16], u[16:20], u[20:32])),
            "log_start_block": self.logstart, "log_blocks": self.logblocks,
            "special_inodes": {str(k): v for k, v in sorted(self.special.items())},
            "notes": notes,
        }
        self._bcache = OrderedDict()
        self._icache = OrderedDict()
        self._icache_bytes, self._icache_max = 0, cache_bytes
        self._inobt = None           # agno -> sorted [(startino, free_mask, hole_mask)]
        self._starts = {}
        self._unlinked = None
        lg = self.log_state()
        self.info["log"] = lg
        self.info["needs_recovery"] = lg.get("state") == "dirty"
        if lg.get("state") == "dirty":
            notes.append("log not clean: newest metadata may exist only in the log (not replayed)")
        elif lg.get("state") == "unknown" and self.logstart:
            notes.append("log state could not be determined: %s" % lg.get("detail", ""))

    # ------------------------------------------------------------------ low level
    def _problem(self, kind: str, offset: int, length: int, detail) -> None:
        if len(self.problems) >= self.MAX_PROBLEMS:
            self.problems_dropped += 1
            return
        self.problems.append({"kind": kind, "offset": offset, "length": length,
                              "detail": "%s: %s" % (type(detail).__name__, detail)
                              if isinstance(detail, BaseException) else str(detail)})

    def _vread(self, off: int, n: int) -> bytes:
        if off < 0 or off + n > self.vol.size:
            raise XfsError("range %d+%d is outside the volume" % (off, n))
        d = self.vol.read(off, n, strict=True)
        if len(d) != n:
            raise XfsError("short read at %d: %d of %d bytes" % (off, len(d), n))
        return d

    def agb_offset(self, agno: int, agbno: int) -> int:
        return (agno * self.agblocks + agbno) * self.block_size

    def fsb_offset(self, fsb: int) -> int:
        """Volume byte offset of filesystem block ``fsb`` (AG number in the high bits)."""
        agno, agbno = fsb >> self.agblklog, fsb & ((1 << self.agblklog) - 1)
        if agno >= self.agcount or agbno >= self.agblocks:
            raise XfsError("filesystem block 0x%x is outside the filesystem" % fsb)
        return self.agb_offset(agno, agbno)

    def _block(self, off: int) -> bytes:
        c = self._bcache
        d = c.get(off)
        if d is None:
            d = self._vread(off, self.block_size)
            c[off] = d
            if len(c) > 2048:
                c.popitem(last=False)
        else:
            c.move_to_end(off)
        return d

    def ino_split(self, ino: int) -> tuple:
        return ino >> self.agino_log, ino & ((1 << self.agino_log) - 1)

    # ------------------------------------------------------------------ inode B+tree
    def _load_inobt(self) -> None:
        if self._inobt is not None:
            return
        self._inobt = {}
        self._unlinked = set()
        for agno in range(self.agcount):
            recs = []
            agi_off = self.agb_offset(agno, 0) + 2 * self.sect_size
            try:
                agi = self._vread(agi_off, self.sect_size)
                if agi[:4] != AGI_MAGIC:
                    raise XfsError("bad AGI magic %r" % agi[:4])
                root, level = _u32(agi, 20), _u32(agi, 24)
                heads = [_u32(agi, 40 + 4 * i) for i in range(64)]
            except Exception as ex:
                self._problem("agi", agi_off, self.sect_size, "AG %d: %s: %s" % (agno, type(ex).__name__, ex))
                self._inobt[agno] = recs
                self._starts[agno] = []
                continue
            try:
                self._walk_inobt(agno, root, level, recs, set())
            except Exception as ex:
                self._problem("inobt", self.agb_offset(agno, root), self.block_size,
                              "AG %d: %s: %s" % (agno, type(ex).__name__, ex))
            recs.sort()
            self._inobt[agno] = recs
            self._starts[agno] = [r[0] for r in recs]
            for h in heads:
                seen = 0
                while h != NULLAGINO and seen < 100000:
                    ino = (agno << self.agino_log) | h
                    if ino in self._unlinked:
                        break
                    self._unlinked.add(ino)
                    i = self._read_inode(ino, True)
                    h = i.next_unlinked if i.magic_ok else NULLAGINO
                    seen += 1

    def _walk_inobt(self, agno: int, agbno: int, level: int, out: list, seen: set) -> None:
        if agbno in seen or agbno >= self.agblocks:
            raise XfsError("inode btree loop or bad pointer (block %d)" % agbno)
        seen.add(agbno)
        b = self._block(self.agb_offset(agno, agbno))
        if b[:4] not in IBT_MAGICS:
            raise XfsError("bad inode btree magic %r at AG block %d" % (b[:4], agbno))
        lvl, n = _u16(b, 4), _u16(b, 6)
        hdr = 56 if b[:4] == b"IAB3" else 16
        if lvl != level - 1:
            raise XfsError("inode btree level %d where %d was expected" % (lvl, level - 1))
        if lvl == 0:
            if hdr + n * 16 > len(b):
                raise XfsError("inode btree leaf overflows its block")
            for k in range(n):
                o = hdr + 16 * k
                start = _u32(b, o)
                if self.sparse_inodes:
                    hole = _u16(b, o + 4)
                else:
                    hole = 0
                out.append((start, _u64(b, o + 8), hole))
            return
        maxrecs = (self.block_size - hdr) // 8
        if n > maxrecs:
            raise XfsError("inode btree node overflows its block")
        for k in range(n):
            child = _u32(b, hdr + maxrecs * 4 + 4 * k)
            try:
                self._walk_inobt(agno, child, lvl, out, seen)
            except Exception as ex:
                self._problem("inobt", self.agb_offset(agno, child), self.block_size,
                              "AG %d: %s: %s" % (agno, type(ex).__name__, ex))

    def _status(self, ino: int) -> tuple:
        """(allocated chunk slot, in use, record known) for inode ``ino``."""
        self._load_inobt()
        agno, agino = self.ino_split(ino)
        recs = self._inobt.get(agno)
        if not recs:
            return False, False, False
        k = bisect_right(self._starts[agno], agino) - 1
        if k < 0:
            return False, False, True
        start, free, hole = recs[k]
        idx = agino - start
        if idx >= 64 or (hole >> (idx // 4)) & 1:
            return False, False, True
        return True, not (free >> idx) & 1, True

    # ------------------------------------------------------------------ inodes
    def _chunk(self, agno: int, agbno: int, n: int) -> bytes:
        key = (agno, agbno)
        c = self._icache
        d = c.get(key)
        if d is not None:
            c.move_to_end(key)
            return d
        d = self._vread(self.agb_offset(agno, agbno), n * self.block_size)
        c[key] = d
        self._icache_bytes += len(d)
        while self._icache_bytes > self._icache_max and len(c) > 1:
            _k, old = c.popitem(last=False)
            self._icache_bytes -= len(old)
        return d

    def _read_inode(self, ino: int, in_use: bool, bitmap_ok: bool = True) -> Inode:
        agno, agino = self.ino_split(ino)
        agbno, slot = agino >> self.inopblog, agino & ((1 << self.inopblog) - 1)
        if agno >= self.agcount or agbno >= self.agblocks:
            return Inode(self, ino, None, 0, False, readable=False, bitmap_ok=bitmap_ok)
        try:
            blk = self._chunk(agno, agbno, 1)
        except Exception as ex:
            self._problem("inode-chunk", self.agb_offset(agno, agbno), self.block_size, ex)
            return Inode(self, ino, None, 0, in_use, readable=False, bitmap_ok=bitmap_ok)
        i = Inode(self, ino, blk, slot * self.inode_size, in_use, bitmap_ok=bitmap_ok)
        if self._unlinked and ino in self._unlinked:
            i.on_unlinked = True
        return i

    def inode(self, ino: int) -> Inode:
        """The inode ``ino``. Numbers outside every allocated chunk, or unreadable slots, give an
        empty inode with ``readable`` False."""
        alloc, used, known = self._status(ino)
        if not alloc:
            return Inode(self, ino, None, 0, False, readable=False, bitmap_ok=known)
        return self._read_inode(ino, used, known)

    def iter_inodes(self, include_unused: bool = False) -> Iterator[Inode]:
        """Every allocated inode slot that is in use or shows a trace of past use, in inode order.
        ``include_unused=True`` also yields allocated slots that were never used."""
        self._load_inobt()
        per_blk = 1 << self.inopblog
        isz = self.inode_size
        for agno in range(self.agcount):
            for (start, free, hole) in self._inobt.get(agno, []):
                bad_blocks = set()
                for idx in range(64):
                    if (hole >> (idx // 4)) & 1:            # 16 holemask bits of 4 inodes each
                        continue
                    agino = start + idx
                    ino = (agno << self.agino_log) | agino
                    used = not (free >> idx) & 1
                    agbno = agino >> self.inopblog
                    blk = None
                    if agbno not in bad_blocks:
                        try:
                            blk = self._chunk(agno, agbno, 1)
                        except Exception as ex:
                            bad_blocks.add(agbno)
                            self._problem("inode-chunk", self.agb_offset(agno, agbno), self.block_size, ex)
                    if blk is None:
                        yield Inode(self, ino, None, 0, used, readable=False)
                        continue
                    i = Inode(self, ino, blk, (agino & (per_blk - 1)) * isz, used)
                    if self._unlinked and ino in self._unlinked:
                        i.on_unlinked = True
                    if used or include_unused or not i.empty:
                        yield i

    def in_use_count(self) -> int:
        """Inodes marked in use in the inode B+trees (compare with info['used_inodes'])."""
        self._load_inobt()
        total = 0
        for recs in self._inobt.values():
            for (_s, free, hole) in recs:
                holes = 0
                for part in range(16):
                    if (hole >> part) & 1:
                        holes |= 0xF << (part * 4)
                total += bin(~free & ~holes & ((1 << 64) - 1)).count("1")
        return total

    # ------------------------------------------------------------------ block maps
    def _block_map(self, inode: Inode) -> list:
        """[(lblk, nblocks, fsblock, unwritten)] sorted by lblk."""
        if inode.format == FMT_EXTENTS:
            n = inode.nextents
            if n * 16 > len(inode.dfork):
                raise XfsError("inode %d: %d extents do not fit the data fork" % (inode.ino, n))
            out = [_extent(inode.dfork, 16 * k) for k in range(n)]
        elif inode.format == FMT_BTREE:
            out = []
            f = inode.dfork
            level, n = _u16(f, 0), _u16(f, 2)
            maxrecs = (len(f) - 4) // 16
            if level == 0 or n > maxrecs:
                raise XfsError("inode %d: malformed bmap btree root" % inode.ino)
            seen = set()
            for k in range(n):
                self._bmbt(_u64(f, 4 + maxrecs * 8 + 8 * k), level - 1, out, seen, inode.ino)
        elif inode.format == FMT_LOCAL:
            return []
        else:
            raise XfsError("inode %d: data fork format %d is not a block map" % (inode.ino, inode.format))
        res = [(so, cnt, sb, unw) for (so, cnt, sb, unw) in out if cnt]
        res.sort()
        return res

    def _bmbt(self, fsb: int, level: int, out: list, seen: set, ino: int) -> None:
        if fsb in seen:
            raise XfsError("inode %d: bmap btree loop" % ino)
        seen.add(fsb)
        b = self._block(self.fsb_offset(fsb))
        if b[:4] not in BMAP_MAGICS:
            raise XfsError("inode %d: bad bmap btree magic %r" % (ino, b[:4]))
        lvl, n = _u16(b, 4), _u16(b, 6)
        hdr = 72 if b[:4] == b"BMA3" else 24
        if lvl != level:
            raise XfsError("inode %d: bmap btree level %d where %d was expected" % (ino, lvl, level))
        maxrecs = (self.block_size - hdr) // 16
        if n > maxrecs:
            raise XfsError("inode %d: bmap btree block overflows" % ino)
        if lvl == 0:
            for k in range(n):
                out.append(_extent(b, hdr + 16 * k))
            return
        for k in range(n):
            self._bmbt(_u64(b, hdr + maxrecs * 8 + 8 * k), lvl - 1, out, seen, ino)

    def _remote_symlink(self, inode: Inode, mp: list) -> bytes:
        bs = self.block_size
        parts = []
        for (lb, n, pb, unw) in mp:
            for j in range(n):
                blk = b"\0" * bs if unw else self._vread(self.fsb_offset(pb + j), bs)
                if self.v5:
                    if blk[:4] != SYMLINK_MAGIC:
                        raise XfsError("inode %d: bad remote symlink header" % inode.ino)
                    blk = blk[56:56 + _u32(blk, 8)]
                parts.append(blk)
        data = b"".join(parts)[:inode.size]
        if len(data) < inode.size:
            raise XfsError("inode %d: symlink target incomplete" % inode.ino)
        return data

    # ------------------------------------------------------------------ free space
    def linear_block(self, fsb: int) -> int:
        """Block number counted from the start of the volume for filesystem block ``fsb``."""
        return (fsb >> self.agblklog) * self.agblocks + (fsb & ((1 << self.agblklog) - 1))

    def free_extents(self) -> tuple:
        """([(linear_start, count)] free extents from every AG's by-block free-space B+tree,
        {agno: agf_freeblks}). Raises when an AGF or tree block cannot be read or parsed."""
        out, agf_free = [], {}
        for agno in range(self.agcount):
            off = self.agb_offset(agno, 0) + self.sect_size
            agf = self._vread(off, self.sect_size)
            if agf[:4] != b"XAGF":
                raise XfsError("AG %d: bad AGF magic %r" % (agno, agf[:4]))
            root, level = _u32(agf, 16), _u32(agf, 28)
            agf_free[agno] = _u32(agf, 52)
            recs = []
            self._walk_bnobt(agno, root, level, recs, set())
            base = agno * self.agblocks
            out.extend((base + s, n) for (s, n) in recs)
        out.sort()
        return out, agf_free

    def _walk_bnobt(self, agno: int, agbno: int, level: int, out: list, seen: set) -> None:
        if agbno in seen or agbno >= self.agblocks:
            raise XfsError("AG %d: free-space btree loop or bad pointer (block %d)" % (agno, agbno))
        seen.add(agbno)
        b = self._block(self.agb_offset(agno, agbno))
        if b[:4] not in (b"ABTB", b"AB3B"):
            raise XfsError("AG %d: bad free-space btree magic %r" % (agno, b[:4]))
        lvl, n = _u16(b, 4), _u16(b, 6)
        hdr = 56 if b[:4] == b"AB3B" else 16
        if lvl != level - 1:
            raise XfsError("AG %d: free-space btree level %d where %d was expected" % (agno, lvl, level - 1))
        if lvl == 0:
            if hdr + 8 * n > len(b):
                raise XfsError("AG %d: free-space btree leaf overflows" % agno)
            out.extend((_u32(b, hdr + 8 * k), _u32(b, hdr + 8 * k + 4)) for k in range(n))
            return
        maxrecs = (self.block_size - hdr) // 12
        if n > maxrecs:
            raise XfsError("AG %d: free-space btree node overflows" % agno)
        for k in range(n):
            self._walk_bnobt(agno, _u32(b, hdr + maxrecs * 8 + 4 * k), lvl, out, seen)

    # ------------------------------------------------------------------ public: content
    def open(self, ino: int) -> Stream:
        i = self.inode(ino)
        if not i.readable:
            raise XfsError("inode %d is out of range or unreadable" % ino)
        return Stream(self, i)

    def readlink(self, ino_or_inode) -> bytes:
        i = ino_or_inode if isinstance(ino_or_inode, Inode) else self.inode(ino_or_inode)
        s = Stream(self, i)
        return s.read(0, min(s.size, 65536))

    def journal_inode(self) -> Optional[int]:
        """XFS keeps its log outside any inode: always None. See ``log_range()``."""
        return None

    def log_range(self) -> Optional[tuple]:
        """(volume offset, length) of the internal log, None for an external log."""
        if not self.logstart or not self.logblocks:
            return None
        try:
            return self.fsb_offset(self.logstart), self.logblocks * self.block_size
        except XfsError:
            return None

    # ------------------------------------------------------------------ log state
    def log_state(self) -> dict:
        """Whether the internal log ends with an unmount record. Never raises.

        state: ``clean`` (last record before the head is an unmount record), ``dirty``
        (it is not: the filesystem was in use when the image was taken), ``empty`` (no record
        at all), ``unknown`` (no internal log, or the log could not be read). The head is found
        the way the kernel does for an intact log (the first 512-byte block whose cycle number
        differs from block 0's); torn writes at the head are not handled."""
        rng = self.log_range()
        if rng is None:
            return {"state": "unknown", "detail": "no internal log on this volume"}
        base, length = rng
        nbb = length // 512
        cache = {}

        def word(i):
            i %= nbb
            if i not in cache:
                cache[i] = self._vread(base + i * 512, 512)
            return cache[i]

        def cycle(i):
            b = word(i)
            w = _u32(b, 0)
            return _u32(b, 4) if w == LOG_MAGIC else w

        try:
            c0, clast = cycle(0), cycle(nbb - 1)
            if c0 == 0:
                return {"state": "empty", "detail": "log block 0 has cycle 0 (never written)"}
            if clast == c0:
                head = 0
            else:
                lo, hi = 0, nbb - 1               # cycle(lo) == c0, cycle(hi) != c0
                while hi - lo > 1:
                    mid = (lo + hi) // 2
                    if cycle(mid) == c0:
                        lo = mid
                    else:
                        hi = mid
                head = hi
            # last record header before the head (records are at most 256 KiB plus headers)
            rec = None
            for back in range(1, min(nbb, 2048) + 1):
                i = (head - back) % nbb
                b = word(i)
                if _u32(b, 0) == LOG_MAGIC:
                    rec = i
                    break
            if rec is None:
                return {"state": "unknown", "detail": "no log record header found before the head",
                        "head_block": head}
            h = word(rec)
            hcycle, hver, hlen = _u32(h, 4), _u32(h, 8), _u32(h, 12)
            lsn, tail_lsn, nops, hsize = _u64(h, 16), _u64(h, 24), _u32(h, 40), _u32(h, 320)
            hblks = -(-hsize // 32768) if (hver & 2) and hsize > 32768 else 1
            op = word(rec + hblks)
            flags = op[9]
            end = (rec + hblks + -(-hlen // 512)) % nbb
            res = {"head_block": head, "record_block": rec,
                   "record_cycle": hcycle, "record_ops": nops,
                   "record_tail_block": tail_lsn & 0xFFFFFFFF, "record_tail_cycle": tail_lsn >> 32,
                   "record_lsn_block": lsn & 0xFFFFFFFF}
            if end != head % nbb:
                res.update(state="unknown", detail="last record does not end at the head (torn write?)")
                return res
            if flags & XLOG_UNMOUNT_TRANS:
                res.update(state="clean", detail="last record is an unmount record")
            else:
                res.update(state="dirty", detail="last record is not an unmount record")
            return res
        except Exception as ex:
            return {"state": "unknown", "detail": "%s: %s" % (type(ex).__name__, ex)}

    # ------------------------------------------------------------------ directories
    def _dir_entries(self, inode: Inode) -> list:
        """[(name, inode, ftype, deleted)] of one directory, '.' and '..' left out."""
        if inode.format == FMT_LOCAL:
            return self._sf_entries(inode)
        res = []
        try:
            mp = self._block_map(inode)
        except Exception as ex:
            self._problem("dir-map", 0, 0, "inode %d: %s: %s" % (inode.ino, type(ex).__name__, ex))
            return res
        bs, dbs = self.block_size, self.dir_block_size
        per = dbs // bs
        leaf_lblk = DIR2_LEAF_OFFSET // bs
        blocks = {}                                    # logical block -> fs block
        for (lb, n, pb, unw) in mp:
            if unw:
                continue
            for j in range(n):
                if lb + j >= leaf_lblk:
                    break
                blocks[lb + j] = pb + j
        for db in sorted(set(lb - lb % per for lb in blocks)):
            parts = []
            try:
                for j in range(per):
                    pb = blocks.get(db + j)
                    if pb is None:
                        raise XfsError("directory block %d is not fully mapped" % db)
                    parts.append(self._vread(self.fsb_offset(pb), bs))
            except Exception as ex:
                self._problem("dir-block", 0, 0, "inode %d: %s: %s" % (inode.ino, type(ex).__name__, ex))
                continue
            self._parse_data_block(b"".join(parts), db, res, inode.ino)
        return res

    def _sf_entries(self, inode: Inode) -> list:
        f = inode.dfork[:inode.size]
        res = []
        if len(f) < 6:
            if inode.size:
                self._problem("dir-corrupt", 0, 0, "inode %d: short-form directory too short" % inode.ino)
            return res
        count, i8 = f[0], f[1]
        isz = 8 if i8 else 4
        p = 2 + isz
        for _ in range(count):
            if p + 3 > len(f):
                self._problem("dir-corrupt", 0, 0, "inode %d: short-form directory truncated" % inode.ino)
                break
            nl = f[p]
            name = f[p + 3:p + 3 + nl]
            q = p + 3 + nl
            ft = 0
            if self.ftype:
                ft = f[q] if q < len(f) else 0
                q += 1
            if q + isz > len(f) or not nl:
                self._problem("dir-corrupt", 0, 0, "inode %d: short-form entry overflows" % inode.ino)
                break
            ino = _u64(f, q) if isz == 8 else _u32(f, q)
            res.append((name, ino, ft, False))
            p = q + isz
        return res

    def sf_parent(self, inode: Inode) -> Optional[int]:
        f = inode.dfork
        if inode.format != FMT_LOCAL or len(f) < 6:
            return None
        return _u64(f, 2) if f[1] else _u32(f, 2)

    def _entry_size(self, nl: int) -> int:
        return (8 + 1 + nl + (1 if self.ftype else 0) + 2 + 7) & ~7

    @staticmethod
    def _name_ok(name: bytes) -> bool:
        if not name or name in (b".", b"..") or b"/" in name or b"\0" in name:
            return False
        return min(name) >= 0x20 and 0x7F not in name

    def _parse_data_block(self, b: bytes, db: int, res: list, dino: int) -> None:
        magic = b[:4]
        if magic in DIR_BLOCK_MAGICS:
            hdr = 64 if magic == b"XDB3" else 16
            cnt = _u32(b, len(b) - 8)
            end = len(b) - 8 - cnt * 8
            if end < hdr:
                self._problem("dir-corrupt", 0, 0, "inode %d: block directory tail is implausible" % dino)
                return
        elif magic in DIR_DATA_MAGICS:
            hdr = 64 if magic == b"XDD3" else 16
            end = len(b)
        else:
            if any(b):
                self._problem("dir-corrupt", 0, 0, "inode %d: directory block %d has magic %r" % (dino, db, magic))
            return
        p = hdr
        while p + 8 <= end:
            if _u16(b, p) == 0xFFFF:
                ln = _u16(b, p + 2)
                if ln < 8 or ln & 7 or p + ln > end:
                    self._problem("dir-corrupt", 0, 0, "inode %d: directory block %d: bad free space at byte %d"
                                  % (dino, db, p))
                    return
                self._slack(b, p, p + ln, res)
                p += ln
                continue
            ino = _u64(b, p)
            nl = b[p + 8]
            sz = self._entry_size(nl)
            if not nl or p + sz > end:
                self._problem("dir-corrupt", 0, 0, "inode %d: directory block %d: bad entry at byte %d"
                              % (dino, db, p))
                return
            name = b[p + 9:p + 9 + nl]
            ft = b[p + 9 + nl] if self.ftype else 0
            if name not in (b".", b".."):
                res.append((name, ino, ft, False))
            p += sz

    def _slack(self, b: bytes, start: int, end: int, res: list) -> None:
        """Former entries inside one free region. The first four bytes of a freed entry are
        overwritten by the free tag and length, so an entry at the region start keeps only the
        low 32 bits of its inode number. Every candidate must carry its own offset in its tag."""
        q = start
        while q + 16 <= end:
            nl = b[q + 8]
            sz = self._entry_size(nl)
            if nl and q + sz <= end and _u16(b, q + sz - 2) == q:
                name = b[q + 9:q + 9 + nl]
                ft = b[q + 9 + nl] if self.ftype else 0
                if self._name_ok(name) and ft <= 8:
                    if q == start:
                        res.append((name, _u32(b, q + 4), ft, 2))     # 2: low 32 bits only
                    else:
                        res.append((name, _u64(b, q), ft, 1))
                    q += sz
                    continue
            q += 8

    def _judge_deleted(self, inode: Inode, ft: int, dmtime: int, dup: bool, low32: bool) -> list:
        if dup:
            return ["dup_of_live"]
        out = ["ino_low32"] if low32 else []
        if not inode.readable:
            return out + ["inode_unreadable_or_unallocated"]
        mft = _FT_BY_MODE.get(inode.mode & S_IFMT, 0)
        if ft and mft and ft != mft:
            out.append("reuse:type")
        if inode.crtime_sec and dmtime and inode.crtime_sec > dmtime:
            out.append("reuse:crtime")
        if inode.in_use:
            if not any(x.startswith("reuse:") for x in out):
                out.append("reuse:in-use-elsewhere")
        elif inode.empty or not inode.mode:
            out.append("inode_empty")
        return out

    def walk(self, orphans: bool = True) -> Iterator[Entry]:
        """Every directory entry reachable from the root, live and deleted, then (``orphans``)
        every inode no directory entry accounts for, as ``/<orphan>/<inode>``.

        Deleted entries come from free space in directory data blocks; see the module notes.
        ``ino_low32`` marks an entry whose inode number kept only its low 32 bits (exact on
        filesystems whose inode numbers fit in 32 bits, the usual case below 1 TiB). Flags
        ``reuse:type``, ``reuse:crtime`` and ``reuse:in-use-elsewhere`` mean as for ext;
        ``inode_empty`` means the inode was freed and holds no trace of the file.

        Orphans: in-use inodes without a live entry (``no_dirent``; quota and realtime
        inodes also carry ``reserved``), and free inodes with a trace of use that no entry
        refers to (``in_use`` False, ``no_dirent``)."""
        self._load_inobt()
        live, dele = {}, set()
        root = self.inode(self.root_ino)
        live[self.root_ino] = 1
        yield Entry(root, "/", b"", self.root_ino)
        visited = {self.root_ino}
        stack = [(self.root_ino, "")]
        while stack:
            dino, dpath = stack.pop()
            dinode = self.inode(dino)
            if not dinode.readable:
                continue
            ents = self._dir_entries(dinode)
            live_pairs = {(nm, x) for (nm, x, _f, d) in ents if not d}
            seen_del = set()
            for (name, ino, ft, deleted) in ents:
                path = dpath + "/" + _text(name)
                if not deleted:
                    i = self.inode(ino)
                    extra = []
                    mft = _FT_BY_MODE.get(i.mode & S_IFMT, 0)
                    if ft and mft and ft != mft:
                        extra.append("ftype_mismatch")
                    if not i.in_use and i.bitmap_ok:
                        extra.append("inode_not_in_use")
                    if i.is_dir and i.readable:
                        if ino in visited:
                            extra.append("dir_loop")
                        else:
                            visited.add(ino)
                            stack.append((ino, path))
                    e = Entry(i, path, name, dino, ftype=ft, extra=tuple(extra))
                    live[ino] = live.get(ino, 0) + 1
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
                    low32 = deleted == 2
                    dup = key in live_pairs or (low32 and any(nm == name and x & 0xFFFFFFFF == ino
                                                              for (nm, x) in live_pairs))
                    i = self.inode(ino) if ino else Inode(self, 0, None, 0, False, readable=False)
                    dele.add(ino)
                    fl = self._judge_deleted(i, ft, dinode.mtime_sec, dup, low32)
                    yield Entry(i, path, name, dino, deleted=True, ftype=ft, extra=tuple(fl),
                                reused=any(x.startswith("reuse:") for x in fl))
        if not orphans:
            return
        for i in self.iter_inodes():
            n = i.ino
            if n in live:
                continue
            if i.in_use:
                extra = ["no_dirent"]
                if n in self.special:
                    extra += ["reserved", "special:" + self.special[n]]
                yield Entry(i, "%s/%d" % (ORPHAN_DIR, n), b"%d" % n, 0, extra=tuple(extra))
            elif n not in dele and i.readable and not i.empty:
                yield Entry(i, "%s/%d" % (ORPHAN_DIR, n), b"%d" % n, 0, extra=("no_dirent",))
