"""Tests for _ext.py. Run: python3 -I -B test_ext.py

The images are built in memory by a small writer in this file (no mkfs, no files on disk):
image A is ext3-style (1 KiB blocks, 128-byte inodes, indirect block maps, needs_recovery),
image B is ext4-style (4 KiB blocks, 256-byte inodes, extents, 64-bit descriptors, flex_bg
layout, uninitialised groups, inline data, htree). The writer shares no code with the reader.
"""
from __future__ import annotations

import datetime
import hashlib
import os
import struct
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import _ext  # noqa: E402
from _ext import ExtFS, ExtError  # noqa: E402

T = 1600000000                      # arbitrary base time
REG, DIR, LNK, CHR = 0x8000, 0x4000, 0xA000, 0x2000
FT = {REG: 1, DIR: 2, CHR: 3, LNK: 7}
BREAK = "break"


def iso(sec):
    return (datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")


def pat(n, seed):
    """n bytes of content that is different in every block."""
    out, i = [], 0
    while len(out) * 32 < n:
        out.append(hashlib.sha256(b"%d:%d" % (seed, i)).digest())
        i += 1
    return b"".join(out)[:n]


class Vol:
    """Sparse in-memory volume. Only .size and .read() are the interface under test."""
    CH = 1024

    def __init__(self, size):
        self.size, self.ch, self.bad = size, {}, set()

    def put(self, off, data):
        assert off % self.CH == 0
        data = data + bytes(-len(data) % self.CH)
        for i in range(0, len(data), self.CH):
            self.ch[(off + i) // self.CH] = bytes(data[i:i + self.CH])

    def read(self, offset, length, strict=True):
        end = min(self.size, offset + length)
        if end <= offset:
            return b""
        first, out = offset // self.CH, []
        for c in range(first, (end - 1) // self.CH + 1):
            if c in self.bad:
                if strict:
                    raise IOError("unreadable range at chunk %d" % c)
                out.append(bytes(self.CH))
            else:
                out.append(self.ch.get(c, bytes(self.CH)))
        s = offset - first * self.CH
        return b"".join(out)[s:s + end - offset]


class Mk:
    """Minimal ext image writer."""

    def __init__(self, bs, isize, groups, bpg, ipg, ext4, vol_size=None):
        self.bs, self.isize, self.groups, self.bpg, self.ipg, self.ext4 = bs, isize, groups, bpg, ipg, ext4
        self.fdb = 1 if bs == 1024 else 0
        self.total = self.fdb + groups * bpg
        self.vol = Vol(vol_size or self.total * bs)
        self.itb = -(-ipg * isize // bs)
        self.gd, self.reserved = [], set()
        nxt = self.fdb + 2
        for g in range(groups):
            if ext4:                                    # flex_bg style: all metadata packed in group 0
                bb, ib, it = nxt, nxt + 1, nxt + 2
                nxt += 2 + self.itb
            else:
                start = self.fdb + g * bpg + (2 if g == 0 else 0)
                bb, ib, it = start, start + 1, start + 2
            self.gd.append({"bb": bb, "ib": ib, "it": it, "flags": 0, "unused": 0})
            self.reserved.update(range(bb, it + self.itb))
        self.next = max(self.reserved) + 1 if ext4 else self.gd[0]["it"] + self.itb
        self.inodes, self.dirs, self.rawdirs = {}, {}, {}
        self.next_ino = [11] + [g * ipg + 1 for g in range(1, groups)]
        self.in_use = set(range(1, 11))
        self.sb = {"compat": 0, "incompat": 0x2, "ro": 0x1, "state": 1, "journal_inum": 0, "last_orphan": 0}
        self.mkinode(2, DIR | 0o755, links=2)
        self.dirs[2] = [[b".", 2, 2, "live"], [b"..", 2, 2, "live"]]

    # -- allocation
    def alloc(self, n=1):
        while any((self.next + i) in self.reserved for i in range(n)):
            self.next += 1
        b = self.next
        self.next += n
        assert self.next <= self.total, "image full"
        return b

    def gap(self, n=1):
        self.next += n

    def put(self, blk, data):
        self.vol.put(blk * self.bs, data + bytes(-len(data) % self.bs))

    # -- inodes
    def mkinode(self, ino, mode, **kw):
        d = {"mode": mode, "uid": 0, "gid": 0, "size": 0, "atime": T, "ctime": T, "mtime": T, "dtime": 0,
             "links": 1, "blocks": 0, "flags": 0x80000 if self.ext4 and mode & 0xF000 in (REG, DIR) else 0,
             "iblock": bytes(60), "acl": 0, "crtime": T, "x": (0, 0, 0, 0), "xattr": b""}
        if d["flags"]:
            d["iblock"] = struct.pack("<HHHHI", 0xF30A, 0, 4, 0, 0) + bytes(48)
        d.update(kw)
        self.inodes[ino] = d
        self.in_use.add(ino)
        return ino

    def new_inode(self, mode, group=0, **kw):
        ino = self.next_ino[group]
        self.next_ino[group] += 1
        return self.mkinode(ino, mode, **kw)

    def free(self, ino, dtime):
        """Free an inode the way the kernel leaves it: mode kept, size and block map cleared."""
        d = self.inodes[ino]
        self.in_use.discard(ino)
        d.update(dtime=dtime, links=0, size=0, blocks=0, ctime=dtime, mtime=dtime)
        d["iblock"] = (struct.pack("<HHHHI", 0xF30A, 0, 4, 0, 0) + bytes(48)) if d["flags"] & 0x80000 else bytes(60)

    # -- data
    def data(self, ino, pieces, size, fragment=False, index=False, leaf_cap=4, unwritten=(), at=None):
        """pieces: [(lblk, bytes)]; unwritten: [(lblk, nblocks)]; at: force first physical block."""
        bs, runs = self.bs, []
        for lblk, payload in pieces:
            nb = -(-len(payload) // bs)
            p = at if at is not None else self.alloc(nb)
            self.put(p, payload)
            runs.append((lblk, nb, p, False))
            if fragment:
                self.gap(1)
        for lblk, nb in unwritten:
            p = self.alloc(nb)
            self.put(p, b"\xEE" * (nb * bs))             # stale bytes that must NOT be returned
            runs.append((lblk, nb, p, True))
        runs.sort()
        d = self.inodes[ino]
        meta = self._extent_map(d, runs, index, leaf_cap) if d["flags"] & 0x80000 else self._indirect_map(d, runs)
        d["size"] = size
        d["blocks"] = (sum(r[1] for r in runs) + meta) * (bs // 512)

    def _extent_map(self, d, runs, index, leaf_cap):
        def ent(r):
            return struct.pack("<IHHI", r[0], r[1] + (32768 if r[3] else 0), r[2] >> 32, r[2] & 0xFFFFFFFF)
        if not index:
            assert len(runs) <= 4
            d["iblock"] = (struct.pack("<HHHHI", 0xF30A, len(runs), 4, 0, 0)
                           + b"".join(ent(r) for r in runs)).ljust(60, b"\0")
            return 0
        leaves = [runs[i:i + leaf_cap] for i in range(0, len(runs), leaf_cap)]
        assert len(leaves) <= 4
        idx = b""
        for leaf in leaves:
            blk = self.alloc()
            self.put(blk, struct.pack("<HHHHI", 0xF30A, len(leaf), (self.bs - 12) // 12, 0, 0)
                     + b"".join(ent(r) for r in leaf))
            idx += struct.pack("<IIHH", leaf[0][0], blk & 0xFFFFFFFF, blk >> 32, 0)
        d["iblock"] = (struct.pack("<HHHHI", 0xF30A, len(leaves), 4, 1, 0) + idx).ljust(60, b"\0")
        return len(leaves)

    def _indirect_map(self, d, runs):
        per = self.bs // 4
        m = {}
        for l, n, p, _u in runs:
            for i in range(n):
                m[l + i] = p + i
        meta = [0]

        def build(level, base):
            width = per ** level
            if not any(base <= k < base + width for k in m):
                return 0
            ents = [m.get(base + j, 0) if level == 1 else build(level - 1, base + j * per ** (level - 1))
                    for j in range(per)]
            blk = self.alloc()
            self.put(blk, struct.pack("<%dI" % per, *ents))
            meta[0] += 1
            return blk

        ptr = [m.get(i, 0) for i in range(12)]
        ptr += [build(1, 12), build(2, 12 + per), build(3, 12 + per + per * per)]
        d["iblock"] = struct.pack("<15I", *ptr)
        return meta[0]

    # -- names
    def link(self, dino, name, ino, ft=None, state="live"):
        if ft is None:
            ft = FT[self.inodes[ino]["mode"] & 0xF000]
        self.dirs[dino].append([name, ino, ft, state])

    def unlink(self, dino, name):
        for e in self.dirs[dino]:
            if e != BREAK and e[0] == name and e[3] == "live":
                e[3] = "deleted"
                return
        raise KeyError(name)

    def mkdir(self, parent, name, group=0, **kw):
        ino = self.new_inode(DIR | 0o755, group, links=2, **kw)
        self.dirs[ino] = [[b".", ino, 2, "live"], [b"..", parent, 2, "live"]]
        self.link(parent, name, ino)
        self.inodes[parent]["links"] += 1
        return ino

    def file(self, parent, name, content=b"", group=0, **kw):
        ino = self.new_inode(REG | 0o644, group, **kw)
        if content:
            self.data(ino, [(0, content)], len(content))
        if parent:
            self.link(parent, name, ino)
        return ino

    def symlink(self, parent, name, target):
        ino = self.new_inode(LNK | 0o777, flags=0)
        d = self.inodes[ino]
        if len(target) < 60:
            d["iblock"], d["size"] = target.ljust(60, b"\0"), len(target)
        else:
            if self.ext4:
                d["flags"] = 0x80000
            self.data(ino, [(0, target)], len(target))
        self.link(parent, name, ino)
        return ino

    def dir_blocks(self, ents):
        """Lay entries out as the kernel does; a deleted entry is absorbed by the record before
        it (its bytes stay in the slack), or gets inode 0 when it is the first of its block."""
        bs, blocks, cur, pos = self.bs, [], [], 0

        def close():
            nonlocal cur, pos
            if cur:
                cur[-1][1] = bs - cur[-1][0]
                blocks.append(cur)
            cur, pos = [], 0

        for e in ents:
            if e == BREAK:
                close()
                continue
            need = (8 + len(e[0]) + 3) & ~3
            if pos + need > bs:
                close()
            cur.append([pos, need, e])
            pos += need
        close()
        out = []
        for blk in blocks:
            b = bytearray(bs)
            last_live = None
            for pos, rl, (name, ino, ft, state) in blk:
                struct.pack_into("<IHBB", b, pos, ino, rl, len(name), ft)
                b[pos + 8:pos + 8 + len(name)] = name
                if state == "deleted":
                    if last_live is None:
                        struct.pack_into("<I", b, pos, 0)
                        last_live = pos
                    else:
                        cur_rl = struct.unpack_from("<H", b, last_live + 4)[0]
                        struct.pack_into("<H", b, last_live + 4, cur_rl + rl)
                else:
                    last_live = pos
            out.append(bytes(b))
        return out

    # -- write out
    def _pack_inode(self, d):
        b = bytearray(self.isize)
        struct.pack_into("<HHIiiiIHHII", b, 0, d["mode"], d["uid"] & 0xFFFF, d["size"] & 0xFFFFFFFF, d["atime"],
                         d["ctime"], d["mtime"], d["dtime"], d["gid"] & 0xFFFF, d["links"],
                         d["blocks"] & 0xFFFFFFFF, d["flags"])
        b[40:100] = d["iblock"]
        struct.pack_into("<III", b, 100, 0, d["acl"], d["size"] >> 32)
        struct.pack_into("<HHHH", b, 116, d["blocks"] >> 32, 0, d["uid"] >> 16, d["gid"] >> 16)
        if self.isize > 128:
            cx, mx, ax, crx = d["x"]
            struct.pack_into("<HHIIIiI", b, 128, 32, 0, cx, mx, ax, d["crtime"], crx)
            b[160:160 + len(d["xattr"])] = d["xattr"]
        return bytes(b)

    def finish(self):
        bs = self.bs
        for ino, ents in self.dirs.items():
            blocks = self.rawdirs.get(ino) or self.dir_blocks(ents)
            if blocks != "inline":
                self.data(ino, [(i, b) for i, b in enumerate(blocks)], len(blocks) * bs, fragment=len(blocks) > 2)
        for g in range(self.groups):
            gd = self.gd[g]
            if gd["flags"] & 1:                              # INODE_UNINIT: leave garbage where the table would be
                self.put(gd["it"], b"\xAA" * (self.itb * bs))
                self.put(gd["ib"], b"\xAA" * bs)
                continue
            tbl, bm = bytearray(b"\xAA" * (self.ipg * self.isize)), bytearray(bs)
            for idx in range(self.ipg - gd["unused"]):
                ino = g * self.ipg + idx + 1
                d = self.inodes.get(ino)
                tbl[idx * self.isize:(idx + 1) * self.isize] = self._pack_inode(d) if d else bytes(self.isize)
                if ino in self.in_use:
                    bm[idx >> 3] |= 1 << (idx & 7)
            self.put(gd["it"], bytes(tbl))
            self.put(gd["ib"], bytes(bm))
            self.put(gd["bb"], b"\xFF" * bs)
        ds = 64 if self.ext4 else 32
        gdt = bytearray(bs)
        for g, gd in enumerate(self.gd):
            o = g * ds
            struct.pack_into("<III", gdt, o, gd["bb"] & 0xFFFFFFFF, gd["ib"] & 0xFFFFFFFF, gd["it"] & 0xFFFFFFFF)
            free = self.ipg - sum(1 for i in self.in_use if (i - 1) // self.ipg == g)
            struct.pack_into("<H", gdt, o + 14, free)
            struct.pack_into("<H", gdt, o + 18, gd["flags"])
            struct.pack_into("<H", gdt, o + 28, gd["unused"] & 0xFFFF)
            if ds == 64:
                struct.pack_into("<III", gdt, o + 32, gd["bb"] >> 32, gd["ib"] >> 32, gd["it"] >> 32)
                struct.pack_into("<H", gdt, o + 50, gd["unused"] >> 16)
        self.put(self.fdb + 1, bytes(gdt))
        s, sb = self.sb, bytearray(1024)
        icount = self.groups * self.ipg
        struct.pack_into("<IIIIIIIIIIIIIHHHHHHIIIIHH", sb, 0, icount, self.total & 0xFFFFFFFF, 0,
                         self.total - self.next, icount - len(self.in_use), self.fdb,
                         {1024: 0, 4096: 2}[bs], 0, self.bpg, self.bpg, self.ipg, T + 7000, T + 8000,
                         9, 20, 0xEF53, s["state"], 1, 0, T + 100, 0, 0, 1, 0, 0)
        struct.pack_into("<IHH", sb, 84, 11, self.isize, 0)
        struct.pack_into("<III", sb, 92, s["compat"], s["incompat"], s["ro"])
        sb[104:120] = bytes(range(0x10, 0x20))
        sb[120:128] = b"testvol\0"
        sb[136:142] = b"/mnt/t"
        struct.pack_into("<III", sb, 224, s["journal_inum"], 0, s["last_orphan"])
        struct.pack_into("<H", sb, 254, ds if self.ext4 else 0)
        struct.pack_into("<I", sb, 264, T - 9000)
        struct.pack_into("<I", sb, 336, self.total >> 32)
        if bs == 1024:
            self.vol.put(1024, bytes(sb))
        else:
            self.vol.put(0, bytes(1024) + bytes(sb) + bytes(bs - 2048))
        return self.vol


def jbd_block(bs):
    return struct.pack(">III", 0xC03B3998, 4, 0).ljust(bs, b"\0")


def build_a():
    """ext3-style image. Returns (volume, facts)."""
    m = Mk(1024, 128, groups=2, bpg=4096, ipg=128, ext4=False)
    m.sb.update(compat=0x4 | 0x20, incompat=0x2 | 0x4, ro=0x1 | 0x2, journal_inum=8)
    f, bs, per = {}, 1024, 256
    m.mkinode(8, REG | 0o600)
    m.data(8, [(0, jbd_block(bs) + bytes(7 * bs))], 8 * bs)
    d1 = m.mkdir(2, b"dir1", mtime=T + 900)
    d2 = m.mkdir(d1, b"dir2")
    f["deep"] = (m.file(d2, b"deep.txt", b"deep content\n"), b"deep content\n")
    f["small"] = (m.file(2, b"small.txt", pat(3000, 1), uid=501, gid=20, mtime=T + 11, atime=T + 12, ctime=T + 13),
                  pat(3000, 1))
    big = pat((12 + per + 40) * bs - 100, 2)
    f["big"] = (m.file(2, b"big.bin", big), big)
    # sparse: data at blocks 0, 20-21 and 300 (double indirect), everything else holes
    sp = m.new_inode(REG | 0o644)
    size = 300 * bs + 500
    exp = bytearray(size)
    pieces = [(0, pat(bs, 3)), (20, pat(2 * bs, 4)), (300, pat(500, 5))]
    for lb, p in pieces:
        exp[lb * bs:lb * bs + len(p)] = p
    m.data(sp, pieces, size, fragment=True)
    m.link(2, b"sparse.bin", sp)
    f["sparse"] = (sp, bytes(exp))
    # one block behind the triple-indirect pointer
    tr = m.new_inode(REG | 0o644)
    tlb = 12 + per + per * per + 3
    m.data(tr, [(tlb, pat(700, 6))], tlb * bs + 700)
    m.link(2, b"triple.bin", tr)
    f["triple"] = (tr, tlb * bs, pat(700, 6))
    f["fast"] = m.symlink(2, b"fast", b"dir1/dir2/deep.txt")
    f["slow_target"] = b"dir1/" + b"a" * 150
    f["slow"] = m.symlink(2, b"slow", f["slow_target"])
    f["dev"] = m.new_inode(CHR | 0o600, iblock=struct.pack("<I", 0x0501).ljust(60, b"\0"))
    m.link(2, b"dev0", f["dev"])
    f["g1"] = (m.file(2, b"g1.txt", b"in group one\n", group=1), b"in group one\n")
    # deleted file: entry left in slack, inode freed
    f["gone"] = m.file(d1, b"gone.txt", pat(2000, 7))
    m.unlink(d1, b"gone.txt")
    m.free(f["gone"], T + 500)
    # deleted entry whose inode now belongs to another file
    other = m.mkdir(2, b"other")
    f["occupant"] = (m.file(other, b"occupant.txt", b"the present owner\n", mtime=T + 5000, ctime=T + 5000),
                     b"the present owner\n")
    m.link(d1, b"victim.txt", f["occupant"][0], ft=1, state="deleted")
    # deleted entry in a directory that last changed BEFORE the inode was freed
    m.link(other, b"late.txt", f["gone"], ft=1, state="deleted")
    # stale slack copy of an entry that is still live
    f["keep"] = m.file(d1, b"keep.txt", b"k")
    m.link(d1, b"keep.txt", f["keep"], state="deleted")
    # multi-block directory of hard links, deletions in the middle, and a deleted first-in-block entry
    many = m.mkdir(2, b"many", mtime=T + 900)
    f["hl"] = m.file(0, b"", b"hard linked\n", links=40)
    f["many_live"], f["many_del"] = [], []
    for i in range(42):
        name = b"file-%02d-%s" % (i, b"n" * 40)
        if i in (5, 20):
            m.link(many, name, f["hl"], state="deleted")
            f["many_del"].append("/many/" + name.decode())
        else:
            m.link(many, name, f["hl"])
            f["many_live"].append("/many/" + name.decode())
    m.dirs[many].append(BREAK)
    m.link(many, b"firstgone.txt", f["gone"], ft=1, state="deleted")
    m.link(many, b"afterfirst.txt", f["gone"], ft=1, state="deleted")
    f["tail"] = m.file(many, b"tail.txt", b"t")
    # orphans: in use, no name. o1 sits on the orphan list (dtime field = next orphan number)
    f["o2"] = m.file(0, b"", b"orphan two\n", links=0)
    f["o1"] = m.file(0, b"", b"orphan one\n", links=0, dtime=f["o2"])
    m.sb["last_orphan"] = f["o1"]
    # freed long ago, no entry anywhere
    f["old"] = m.file(0, b"", b"x")
    m.free(f["old"], T + 50)
    f["dirs"] = {"dir1": d1, "dir2": d2, "other": other, "many": many}
    f["used"] = len(m.in_use)
    return m.finish(), f


HI_TABLE = (1 << 32) + 7            # inode table of group 1: needs bg_inode_table_hi
HI_DATA = (1 << 33) + 5             # extent start: needs ee_start_hi


def build_b():
    """ext4-style image. Returns (volume, facts)."""
    m = Mk(4096, 256, groups=3, bpg=2048, ipg=128, ext4=True, vol_size=1 << 46)
    m.sb.update(compat=0x4 | 0x8 | 0x20, incompat=0x2 | 0x40 | 0x80 | 0x200 | 0x8000,
                ro=0x1 | 0x2 | 0x8 | 0x10 | 0x20 | 0x40, journal_inum=8)
    m.gd[1].update(it=HI_TABLE, unused=128 - 8)
    m.gd[2].update(flags=0x1 | 0x2)
    f, bs = {}, 4096
    m.mkinode(8, REG | 0o600)
    m.data(8, [(0, jbd_block(bs) + bytes(3 * bs))], 4 * bs)
    a = m.mkdir(2, b"a")
    b = m.mkdir(a, b"b")
    c = m.mkdir(b, b"c")
    f["leaf"] = (m.file(c, b"leaf.txt", b"leaf\n"), b"leaf\n")
    # two extents in the inode
    s2 = m.new_inode(REG | 0o644)
    p = pat(3 * bs + 10, 11)
    m.data(s2, [(0, p[:2 * bs]), (2, p[2 * bs:])], len(p), fragment=True)
    m.link(2, b"two.bin", s2)
    f["two"] = (s2, p)
    # ten extents behind an index node with two leaves, hole at blocks 5-6
    ix = m.new_inode(REG | 0o644)
    size = 12 * bs - 123
    exp, pieces = bytearray(size), []
    for lb in (0, 1, 2, 3, 4, 7, 8, 9, 10, 11):
        blk = pat(bs, 100 + lb)
        pieces.append((lb, blk))
        exp[lb * bs:(lb + 1) * bs] = blk
    del exp[size:]
    m.data(ix, pieces, size, fragment=True, index=True, leaf_cap=6)
    m.link(2, b"indexed.bin", ix)
    f["indexed"] = (ix, bytes(exp))
    # unwritten extent in the middle: stale bytes on disk must read as zeros
    uw = m.new_inode(REG | 0o644)
    m.data(uw, [(0, pat(bs, 12)), (3, pat(bs, 13))], 4 * bs, unwritten=[(1, 2)])
    m.link(2, b"unwritten.bin", uw)
    f["unwritten"] = (uw, pat(bs, 12) + bytes(2 * bs) + pat(bs, 13))
    # inode in group 1 (table above 2^32 blocks) with data above 2^32 blocks
    hi = m.new_inode(REG | 0o644, group=1)
    m.data(hi, [(0, pat(bs + 77, 14))], bs + 77, at=HI_DATA)
    m.link(2, b"hi.bin", hi)
    f["hi"] = (hi, pat(bs + 77, 14))
    # larger than 4 GiB, data only in the last block
    hg = m.new_inode(REG | 0o644)
    hlb = (5 << 30) // bs
    m.data(hg, [(hlb, pat(10, 15))], (5 << 30) + 10)
    m.link(2, b"huge.bin", hg)
    f["huge"] = (hg, 5 << 30, pat(10, 15))
    # large-inode fields
    f["stamp"] = m.file(2, b"stamp.txt", b"s", uid=70000, gid=65537, mtime=T + 1, atime=1000, ctime=T + 2,
                        crtime=T - 1000, x=(7 << 2, 123456789 << 2, (999 << 2) | 1, 5 << 2))
    f["fast"] = m.symlink(2, b"fastlink", b"a/b")
    f["slow_target"] = b"a/b/c/" + b"z" * 100
    f["slow"] = m.symlink(2, b"slowlink", f["slow_target"])
    f["immutable"] = m.file(2, b"immutable.txt", b"i", flags=0x80000 | 0x10)
    # inline data: 20 bytes in i_block; 90 bytes = i_block + in-inode system.data
    xhdr = struct.pack("<I", 0xEA020000)

    def xattr(value):
        ent = struct.pack("<BBHIII", 4, 7, 32, 0, len(value), 0) + b"data"      # value 32 bytes after first entry
        return xhdr + ent + bytes(4) + bytes(32 - 24) + value
    f["inl_small"] = (m.new_inode(REG | 0o644, flags=0x10000000, size=20, iblock=pat(20, 16).ljust(60, b"\0"),
                                  xattr=xattr(b"")), pat(20, 16))
    m.link(2, b"inline_small.txt", f["inl_small"][0])
    big = pat(90, 17)
    f["inl_big"] = (m.new_inode(REG | 0o644, flags=0x10000000, size=90, iblock=big[:60], xattr=xattr(big[60:])), big)
    m.link(2, b"inline_big.txt", f["inl_big"][0])
    # inline directory: parent inode + entries inside i_block
    ind = m.new_inode(DIR | 0o755, flags=0x10000000, links=2, size=60)
    m.inodes[ind]["iblock"] = (struct.pack("<I", 2) + struct.pack("<IHBB", f["leaf"][0], 56, 5, 1) + b"x.txt").ljust(60, b"\0")
    m.link(2, b"inlinedir", ind)
    m.inodes[2]["links"] += 1
    m.dirs[ind] = []
    m.rawdirs[ind] = "inline"
    # htree directory: index root block + two leaf blocks
    ht = m.new_inode(DIR | 0o755, flags=0x80000 | 0x1000, links=2)
    m.link(2, b"htree", ht)
    m.inodes[2]["links"] += 1
    root = bytearray(bs)
    struct.pack_into("<IHBB", root, 0, ht, 12, 1, 2)
    root[8:9] = b"."
    struct.pack_into("<IHBB", root, 12, 2, bs - 12, 2, 2)
    root[20:22] = b".."
    struct.pack_into("<IBBBB", root, 24, 0, 1, 8, 0, 0)
    # index entries: (block 1), (hash 12 -> block 2), and a third whose bytes would pass for a
    # deleted entry named "evil" if the index area were scanned as slack
    struct.pack_into("<HHIIIII", root, 32, (bs - 32) // 8, 3, 1, 12, 2, 12, 0x01040010)
    root[56:60] = b"evil"
    l1 = m.dir_blocks([[b"h1.txt", f["leaf"][0], 1, "live"], [b"h2.txt", f["leaf"][0], 1, "live"]])
    l2 = m.dir_blocks([[b"h3.txt", f["leaf"][0], 1, "live"], [b"hgone.txt", f["leaf"][0] + 100, 1, "deleted"]])
    m.dirs[ht] = []
    m.rawdirs[ht] = [bytes(root)] + l1 + l2
    m.inodes[f["leaf"][0]]["links"] += 4
    f["hgone"] = f["leaf"][0] + 100
    # deleted entries with every kind of evidence
    dl = m.mkdir(2, b"del", mtime=T + 100)
    f["plain"] = m.file(dl, b"plain-gone.txt", b"p", crtime=T + 10)
    m.unlink(dl, b"plain-gone.txt")
    m.free(f["plain"], T + 100)
    f["newer"] = m.file(2, b"newer.txt", b"n", crtime=T + 5000, mtime=T + 5000, ctime=T + 5000)
    m.link(dl, b"crtime-victim.txt", f["newer"], ft=1, state="deleted")
    nowdir = m.mkdir(2, b"nowdir", crtime=T + 10)
    m.link(dl, b"type-victim.txt", nowdir, ft=1, state="deleted")
    f["renamed"] = m.file(2, b"renamed-new.txt", b"r", crtime=T + 10)
    m.link(dl, b"renamed-old.txt", f["renamed"], ft=1, state="deleted")
    moved = m.mkdir(2, b"moved")
    olddir = m.mkdir(moved, b"olddir", crtime=T + 10)
    m.link(dl, b"olddir", olddir, ft=2, state="deleted")
    f["ghost"] = m.file(0, b"", b"g", crtime=T + 6000)
    m.free(f["ghost"], T + 7000)
    m.link(dl, b"ghost.txt", f["ghost"], ft=1, state="deleted")
    f["orphan"] = (m.file(0, b"", b"ext4 orphan\n", links=0), b"ext4 orphan\n")
    f["dirs"] = {"a": a, "b": b, "c": c, "del": dl, "nowdir": nowdir, "moved": moved, "olddir": olddir,
                 "htree": ht, "inlinedir": ind}
    f["used"] = len(m.in_use)
    return m.finish(), f


def read_all(fs, ino):
    s = fs.open(ino)
    whole = s.read(0, s.size)
    chunks = b"".join(s.iter_chunks(1000))
    assert whole == chunks, "read() and iter_chunks() disagree for inode %d" % ino
    return whole


class Base:
    build = None

    @classmethod
    def setUpClass(cls):
        cls.vol, cls.f = cls.build()
        cls.fs = ExtFS(cls.vol)
        cls.entries = list(cls.fs.walk())
        cls.by = {}
        for e in cls.entries:
            cls.by.setdefault(e.path, []).append(e)
        cls.problems_after_walk = list(cls.fs.problems)

    def one(self, path):
        self.assertIn(path, self.by)
        self.assertEqual(len(self.by[path]), 1, path)
        return self.by[path][0]

    def test_no_problems_on_clean_image(self):
        self.assertEqual(self.problems_after_walk, [])

    def test_every_time_is_iso_z_or_empty(self):
        for e in self.entries:
            for k in ("atime", "mtime", "ctime", "crtime", "dtime"):
                v = getattr(e, k)
                self.assertRegex(v, r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)?$")

    def test_inode_counts_agree(self):
        self.assertEqual(self.fs.in_use_count(), self.f["used"])
        self.assertEqual(self.fs.info["used_inodes"], self.f["used"])
        self.assertEqual(self.fs.info["used_inodes_gd"], self.f["used"])
        self.assertEqual(sum(1 for i in self.fs.iter_inodes() if i.in_use), self.f["used"])


class TestExt3(Base, unittest.TestCase):
    build = staticmethod(build_a)

    def test_info(self):
        i = self.fs.info
        self.assertEqual(i["fstype"], "ext3")
        self.assertEqual(i["block_size"], 1024)
        self.assertEqual(i["inodes_count"], 256)
        self.assertEqual(i["free_inodes"], 256 - self.f["used"])
        self.assertIs(i["needs_recovery"], True)
        self.assertEqual(i["state"], "clean")
        self.assertEqual(i["features"]["compat"], ["has_journal", "dir_index"])
        self.assertEqual(i["features"]["incompat"], ["filetype", "needs_recovery"])
        self.assertEqual(i["features"]["ro_compat"], ["sparse_super", "large_file"])
        self.assertEqual(i["mtime"], iso(T + 7000))
        self.assertEqual(i["wtime"], iso(T + 8000))
        self.assertEqual(i["mkfs_time"], iso(T - 9000))
        self.assertEqual(i["volume_name"], "testvol")
        self.assertEqual(i["last_mounted"], "/mnt/t")
        self.assertEqual(i["uuid"], "10111213-1415-1617-1819-1a1b1c1d1e1f")
        self.assertEqual(i["last_orphan"], self.f["o1"])
        self.assertTrue(any("needs_recovery" in n for n in i["notes"]))

    def test_journal_inode(self):
        self.assertEqual(self.fs.journal_inode(), 8)
        s = self.fs.open(8)
        self.assertEqual(s.size, 8 * 1024)
        self.assertEqual(s.read(0, 4), b"\xC0\x3B\x39\x98")
        e = self.one("/<orphan>/8")
        self.assertIn("reserved", e.flags)

    def test_live_tree(self):
        live = sorted(e.path for e in self.entries if not e.dirent_deleted and not e.path.startswith("/<orphan>/"))
        want = sorted(["/", "/dir1", "/dir1/dir2", "/dir1/dir2/deep.txt", "/small.txt", "/big.bin", "/sparse.bin",
                       "/triple.bin", "/fast", "/slow", "/dev0", "/g1.txt", "/other", "/other/occupant.txt",
                       "/dir1/keep.txt", "/many", "/many/tail.txt"] + self.f["many_live"])
        self.assertEqual(live, want)

    def test_listing_fields(self):
        e = self.one("/small.txt")
        self.assertEqual((e.inode, e.type, e.in_use, e.dirent_deleted, e.inode_reused, e.path_ok),
                         (self.f["small"][0], "file", True, False, False, True))
        self.assertEqual((e.mode, e.uid, e.gid, e.size, e.links), (REG | 0o644, 501, 20, 3000, 1))
        self.assertEqual((e.mtime, e.atime, e.ctime, e.crtime, e.dtime),
                         (iso(T + 11), iso(T + 12), iso(T + 13), "", ""))
        self.assertIsNone(e.mtime_nsec)
        self.assertEqual(e.alloc_size, 3 * 1024)
        self.assertEqual(e.parent, 2)
        self.assertEqual(e.name, b"small.txt")
        d = self.one("/dir1/dir2")
        self.assertEqual((d.type, d.inode, d.parent, d.links), ("dir", self.f["dirs"]["dir2"], self.f["dirs"]["dir1"], 2))
        self.assertEqual(self.one("/dir1").links, 3)
        self.assertEqual(set(e.as_dict()) >= {"inode", "path", "dirent_deleted", "inode_reused", "in_use", "type",
                                               "mode", "uid", "gid", "size", "links", "atime", "mtime", "ctime",
                                               "crtime", "dtime", "flags"}, True)

    def test_direct_single_double_indirect(self):
        for key in ("deep", "small", "big", "g1"):
            ino, want = self.f[key]
            self.assertEqual(read_all(self.fs, ino), want, key)
        s = self.fs.open(self.f["big"][0])
        self.assertEqual(s.size, (12 + 256 + 40) * 1024 - 100)
        self.assertNotIn("sparse", s.flags)
        self.assertEqual(s.runs()[0][0], 0)
        self.assertEqual(sum(n for _o, n in s.runs()), s.size)
        want = self.f["big"][1]
        for off, n in ((0, 1), (12 * 1024 - 3, 9), (268 * 1024 - 5, 2000), (s.size - 7, 100), (s.size, 5)):
            self.assertEqual(s.read(off, n), want[off:off + n])
        self.assertEqual(self.one("/g1.txt").inode, 129)       # first inode of group 1

    def test_sparse(self):
        ino, want = self.f["sparse"]
        self.assertEqual(read_all(self.fs, ino), want)
        s = self.fs.open(ino)
        self.assertIn("sparse", s.flags)
        self.assertEqual(s.runs(), [(0, 1024), (20 * 1024, 2048), (300 * 1024, 500)])
        self.assertEqual(s.allocated, self.one("/sparse.bin").alloc_size)
        self.assertIn("sparse", self.one("/sparse.bin").flags)
        self.assertNotIn("sparse", self.one("/big.bin").flags)

    def test_triple_indirect(self):
        ino, off, tail = self.f["triple"]
        s = self.fs.open(ino)
        self.assertEqual(s.size, off + 700)
        self.assertEqual(s.runs(), [(off, 700)])
        self.assertEqual(s.read(off, 5000), tail)
        self.assertEqual(s.read(off - 10, 20), bytes(10) + tail[:10])
        self.assertEqual(s.read(0, 4096), bytes(4096))

    def test_symlinks(self):
        e = self.one("/fast")
        self.assertEqual((e.type, e.target, e.size), ("link", "dir1/dir2/deep.txt", 18))
        self.assertEqual(self.fs.open(e.inode).read(0, 100), b"dir1/dir2/deep.txt")
        self.assertIn("inline", self.fs.open(e.inode).flags)
        e = self.one("/slow")
        self.assertEqual(e.target, self.f["slow_target"].decode())
        self.assertEqual(read_all(self.fs, e.inode), self.f["slow_target"])
        self.assertNotIn("inline", self.fs.open(e.inode).flags)

    def test_device_node_is_not_mapped(self):
        e = self.one("/dev0")
        self.assertEqual(e.type, "other")
        self.assertIn("chardev", e.flags)
        s = self.fs.open(e.inode)
        self.assertEqual((s.size, s.read(0, 10), s.runs()), (0, b"", []))

    def test_deleted_file(self):
        e = self.one("/dir1/gone.txt")
        self.assertEqual((e.inode, e.dirent_deleted, e.in_use, e.inode_reused, e.path_ok),
                         (self.f["gone"], True, False, False, True))
        self.assertEqual((e.type, e.dtime, e.links, e.size), ("file", iso(T + 500), 0, 0))
        self.assertEqual([x for x in e.flags if x.startswith("reuse:")], [])

    def test_deleted_entry_with_reused_inode(self):
        e = self.one("/dir1/victim.txt")
        self.assertEqual(e.inode, self.f["occupant"][0])
        self.assertEqual((e.dirent_deleted, e.in_use, e.inode_reused, e.path_ok), (True, True, True, False))
        self.assertIn("reuse:in-use-elsewhere", e.flags)
        o = self.one("/other/occupant.txt")
        self.assertEqual((o.inode, o.dirent_deleted, o.inode_reused), (e.inode, False, False))

    def test_deleted_entry_with_inode_freed_later_than_directory_changed(self):
        e = self.one("/other/late.txt")
        self.assertEqual((e.inode, e.dirent_deleted, e.in_use, e.inode_reused, e.path_ok),
                         (self.f["gone"], True, False, True, False))
        self.assertEqual([x for x in e.flags if x.startswith("reuse:")], ["reuse:dtime"])

    def test_stale_copy_of_live_entry(self):
        es = self.by["/dir1/keep.txt"]
        self.assertEqual(sorted(e.dirent_deleted for e in es), [False, True])
        d = [e for e in es if e.dirent_deleted][0]
        self.assertIn("dup_of_live", d.flags)
        self.assertIs(d.inode_reused, False)

    def test_multi_block_directory(self):
        self.assertGreater(self.one("/many").size, 2 * 1024)
        for p in self.f["many_live"]:
            e = self.one(p)
            self.assertEqual((e.inode, e.links, e.dirent_deleted), (self.f["hl"], 40, False))
        for p in self.f["many_del"]:
            e = self.one(p)
            self.assertEqual((e.inode, e.dirent_deleted, e.inode_reused), (self.f["hl"], True, True))
        self.assertEqual(self.one("/many/tail.txt").inode, self.f["tail"])

    def test_deleted_first_entry_of_block(self):
        e = self.one("/many/firstgone.txt")
        self.assertEqual((e.inode, e.dirent_deleted, e.in_use, e.type), (0, True, False, "file"))
        self.assertIn("inode_zeroed", e.flags)
        self.assertEqual((e.mtime, e.size), ("", 0))
        e = self.one("/many/afterfirst.txt")
        self.assertEqual((e.inode, e.dirent_deleted, e.inode_reused), (self.f["gone"], True, False))

    def test_deleted_count(self):
        dele = sorted(e.path for e in self.entries if e.dirent_deleted)
        self.assertEqual(dele, sorted(["/dir1/gone.txt", "/dir1/victim.txt", "/dir1/keep.txt", "/other/late.txt",
                                       "/many/firstgone.txt", "/many/afterfirst.txt"] + self.f["many_del"]))

    def test_orphans(self):
        o1, o2 = self.one("/<orphan>/%d" % self.f["o1"]), self.one("/<orphan>/%d" % self.f["o2"])
        for e in (o1, o2):
            self.assertEqual((e.in_use, e.dirent_deleted, e.links, e.type), (True, False, 0, "file"))
            self.assertIn("no_dirent", e.flags)
            self.assertNotIn("reserved", e.flags)
        self.assertIn("orphan_list", o1.flags)
        self.assertEqual(o1.dtime, "")                      # the field held an inode number, not a time
        self.assertEqual(o1.orphan_link, self.f["o2"])
        self.assertNotIn("orphan_list", o2.flags)
        self.assertEqual(read_all(self.fs, self.f["o1"]), b"orphan one\n")
        old = self.one("/<orphan>/%d" % self.f["old"])
        self.assertEqual((old.in_use, old.dtime), (False, iso(T + 50)))
        orph = [e for e in self.entries if e.path.startswith("/<orphan>/")]
        self.assertEqual(sorted(e.inode for e in orph), sorted([8, self.f["o1"], self.f["o2"], self.f["old"]]))
        self.assertEqual([e.path for e in ExtFS(self.vol).walk(orphans=False) if e.path.startswith("/<orphan>")], [])

    def test_iter_inodes(self):
        inodes = {i.ino: i for i in self.fs.iter_inodes()}
        self.assertEqual(list(inodes), sorted(inodes))
        g = inodes[self.f["gone"]]
        self.assertEqual((g.in_use, g.dtime, g.type), (False, iso(T + 500), "file"))
        self.assertTrue(inodes[self.f["small"][0]].in_use)
        self.assertNotIn(200, inodes)                       # never used
        self.assertEqual(sum(1 for _ in self.fs.iter_inodes(include_unused=True)), 256)

    def test_unreadable_metadata_is_recorded_and_content_read_raises(self):
        fs = ExtFS(self.vol)
        # physical block of /dir1's only directory block and of a data block of /small.txt
        dblk = struct.unpack_from("<I", fs.inode(self.f["dirs"]["dir1"]).iblock)[0]
        fblk = struct.unpack_from("<I", fs.inode(self.f["small"][0]).iblock, 4)[0]
        self.vol.bad = {dblk, fblk}
        try:
            fs = ExtFS(self.vol)
            paths = {e.path for e in fs.walk()}
            self.assertIn("/small.txt", paths)
            self.assertIn("/dir1", paths)
            self.assertNotIn("/dir1/dir2", paths)
            self.assertEqual([p["kind"] for p in fs.problems], ["dir-block"])
            self.assertEqual((fs.problems[0]["offset"], fs.problems[0]["length"]), (dblk * 1024, 1024))
            # the unreachable subtree is still listed, as inodes without a name
            self.assertIn("/<orphan>/%d" % self.f["deep"][0], paths)
            s = fs.open(self.f["small"][0])
            self.assertEqual(s.read(0, 1024), self.f["small"][1][:1024])
            with self.assertRaises(IOError):
                s.read(0, 3000)
            s.strict = False
            self.assertEqual(s.read(0, 3000), self.f["small"][1][:1024] + bytes(1024) + self.f["small"][1][2048:])
        finally:
            self.vol.bad = set()

    def test_unreadable_inode_table(self):
        fs = ExtFS(self.vol)
        tbl = fs._git[0]                                    # table block holding inodes 1-8
        self.vol.bad = {tbl}
        try:
            fs = ExtFS(self.vol)
            self.assertFalse(fs.inode(2).readable)
            entries = list(fs.walk())
            self.assertEqual(entries[0].path, "/")
            self.assertIn("inode_unreadable", entries[0].flags)
            self.assertTrue(any(p["kind"] == "inode-table" for p in fs.problems))
            with self.assertRaises(ExtError):
                fs.open(2)
            # inodes outside the bad chunk are still listed
            self.assertTrue(fs.inode(self.f["g1"][0]).readable)
        finally:
            self.vol.bad = set()


class TestExt4(Base, unittest.TestCase):
    build = staticmethod(build_b)

    def test_info(self):
        i = self.fs.info
        self.assertEqual(i["fstype"], "ext4")
        self.assertEqual((i["block_size"], i["inode_size"], i["desc_size"]), (4096, 256, 64))
        self.assertIs(i["needs_recovery"], False)
        self.assertEqual(i["features"]["incompat"], ["filetype", "extents", "64bit", "flex_bg", "inline_data"])
        self.assertIn("gdt_csum", i["features"]["ro_compat"])
        self.assertEqual(self.fs.journal_inode(), 8)
        self.assertEqual(self.fs.open(8).read(0, 4), b"\xC0\x3B\x39\x98")

    def test_no_journal(self):
        fs = ExtFS(self.vol)
        fs.info["features"]["compat"].remove("has_journal")
        self.assertIsNone(fs.journal_inode())

    def test_live_tree(self):
        live = sorted(e.path for e in self.entries if not e.dirent_deleted and not e.path.startswith("/<orphan>/"))
        want = sorted(["/", "/a", "/a/b", "/a/b/c", "/a/b/c/leaf.txt", "/two.bin", "/indexed.bin", "/unwritten.bin",
                       "/hi.bin", "/huge.bin", "/stamp.txt", "/fastlink", "/slowlink", "/immutable.txt",
                       "/inline_small.txt", "/inline_big.txt", "/inlinedir", "/inlinedir/x.txt", "/htree",
                       "/htree/h1.txt", "/htree/h2.txt", "/htree/h3.txt", "/del", "/newer.txt", "/nowdir",
                       "/renamed-new.txt", "/moved", "/moved/olddir"])
        self.assertEqual(live, want)

    def test_extents_in_inode(self):
        ino, want = self.f["two"]
        self.assertEqual(read_all(self.fs, ino), want)
        s = self.fs.open(ino)
        self.assertEqual(s.flags, {"extents"})
        self.assertEqual(len(s._map), 2)
        self.assertEqual(s.runs(), [(0, len(want))])
        self.assertEqual(read_all(self.fs, self.f["leaf"][0]), b"leaf\n")

    def test_extent_index_node_and_hole(self):
        ino, want = self.f["indexed"]
        self.assertEqual(struct.unpack_from("<HHHH", self.fs.inode(ino).iblock), (0xF30A, 2, 4, 1))   # depth 1, 2 leaves
        s = self.fs.open(ino)
        self.assertEqual(len(s._map), 10)
        self.assertEqual(read_all(self.fs, ino), want)
        self.assertEqual(s.size, 12 * 4096 - 123)
        self.assertIn("sparse", s.flags)
        self.assertEqual(s.runs(), [(0, 5 * 4096), (7 * 4096, 5 * 4096 - 123)])
        for off, n in ((4 * 4096 - 9, 4096 * 3 + 30), (5 * 4096, 8192), (s.size - 1, 10)):
            self.assertEqual(s.read(off, n), want[off:off + n])

    def test_unwritten_extent_reads_as_zeros(self):
        ino, want = self.f["unwritten"]
        self.assertEqual(read_all(self.fs, ino), want)
        s = self.fs.open(ino)
        self.assertIn("unwritten", s.flags)
        self.assertEqual(s.runs(), [(0, 4096), (3 * 4096, 4096)])

    def test_block_numbers_above_32_bits(self):
        ino, want = self.f["hi"]
        self.assertEqual(ino, 129)
        self.assertEqual(self.fs._git[1], HI_TABLE)
        self.assertEqual(self.fs.open(ino)._map, [(0, 2, HI_DATA, False)])
        self.assertEqual(read_all(self.fs, ino), want)

    def test_file_larger_than_4g(self):
        ino, off, tail = self.f["huge"]
        e = self.one("/huge.bin")
        self.assertEqual(e.size, (5 << 30) + 10)
        self.assertIn("sparse", e.flags)
        s = self.fs.open(ino)
        self.assertEqual(s.runs(), [(off, 10)])
        self.assertEqual(s.read(off - 6, 100), bytes(6) + tail)
        self.assertEqual(s.read(1 << 32, 64), bytes(64))

    def test_large_inode_fields(self):
        e = self.one("/stamp.txt")
        self.assertEqual((e.uid, e.gid), (70000, 65537))
        self.assertEqual((e.mtime, e.mtime_nsec), (iso(T + 1), 123456789))
        self.assertEqual((e.ctime, e.ctime_nsec), (iso(T + 2), 7))
        self.assertEqual((e.crtime, e.crtime_nsec), (iso(T - 1000), 5))
        self.assertEqual((e.atime, e.atime_nsec), (iso(1000 + (1 << 32)), 999))     # epoch bits: after 2038
        self.assertTrue(e.atime.startswith("2106-"))
        self.assertIn("immutable", self.one("/immutable.txt").flags)
        self.assertIn("extents", self.one("/immutable.txt").flags)

    def test_symlinks(self):
        e = self.one("/fastlink")
        self.assertEqual((e.type, e.target), ("link", "a/b"))
        e = self.one("/slowlink")
        self.assertEqual(e.target, self.f["slow_target"].decode())
        self.assertIn("extents", self.fs.open(e.inode).flags)

    def test_inline_data(self):
        for key, path in (("inl_small", "/inline_small.txt"), ("inl_big", "/inline_big.txt")):
            ino, want = self.f[key]
            e = self.one(path)
            self.assertIn("inline_data", e.flags)
            self.assertEqual(e.size, len(want))
            self.assertEqual(read_all(self.fs, ino), want)
            self.assertEqual(self.fs.open(ino).flags, {"inline"})
        e = self.one("/inlinedir/x.txt")
        self.assertEqual((e.inode, e.parent), (self.f["leaf"][0], self.f["dirs"]["inlinedir"]))

    def test_htree_directory_read_as_linear(self):
        self.assertIn("htree", self.one("/htree").flags)
        got = sorted((e.path, e.dirent_deleted) for e in self.entries if e.path.startswith("/htree/"))
        self.assertEqual(got, [("/htree/h1.txt", False), ("/htree/h2.txt", False), ("/htree/h3.txt", False),
                               ("/htree/hgone.txt", True)])
        self.assertEqual(self.one("/htree/hgone.txt").inode, self.f["hgone"])
        self.assertEqual(self.one("/a/b/c/leaf.txt").links, 5)

    def test_deleted_entry_evidence(self):
        def reasons(path):
            e = self.one("/del/" + path)
            self.assertTrue(e.dirent_deleted)
            return e, sorted(x for x in e.flags if x.startswith("reuse:"))
        e, r = reasons("plain-gone.txt")
        self.assertEqual((e.inode, e.in_use, e.inode_reused, e.path_ok, r), (self.f["plain"], False, False, True, []))
        self.assertEqual((e.dtime, e.crtime), (iso(T + 100), iso(T + 10)))
        e, r = reasons("crtime-victim.txt")
        self.assertEqual((e.inode, e.in_use, e.inode_reused, e.path_ok, r), (self.f["newer"], True, True, False, ["reuse:crtime"]))
        e, r = reasons("type-victim.txt")
        self.assertEqual((e.in_use, e.inode_reused, r, e.type), (True, True, ["reuse:type"], "dir"))
        e, r = reasons("renamed-old.txt")
        self.assertEqual((e.inode, e.inode_reused, e.path_ok, r), (self.f["renamed"], True, False, ["reuse:in-use-elsewhere"]))
        e, r = reasons("olddir")
        self.assertEqual((e.inode, e.inode_reused, r), (self.f["dirs"]["olddir"], True, ["reuse:parent"]))
        e, r = reasons("ghost.txt")                 # freed again, but born after the entry was removed
        self.assertEqual((e.in_use, e.inode_reused, e.path_ok, r), (False, True, False, ["reuse:crtime", "reuse:dtime"]))

    def test_orphan(self):
        ino, want = self.f["orphan"]
        e = self.one("/<orphan>/%d" % ino)
        self.assertEqual((e.in_use, e.links), (True, 0))
        self.assertEqual(read_all(self.fs, ino), want)

    def test_uninitialised_groups_are_not_parsed(self):
        inos = [i.ino for i in self.fs.iter_inodes()]
        self.assertEqual([n for n in inos if n > 128], [129])      # group 1: 8 slots valid; group 2: INODE_UNINIT
        self.assertFalse(any(i.mode == 0xAAAA for i in self.fs.iter_inodes(include_unused=True)))
        # asked for every slot, uninitialised ones come back empty, never as the stale bytes on disk
        every = list(self.fs.iter_inodes(include_unused=True))
        self.assertEqual(len(every), 3 * 128)
        self.assertTrue(all(i.empty and not i.in_use for i in every if i.ino > 136))
        self.assertFalse(self.fs.inode(300).in_use)
        self.assertEqual(self.fs.inode(300).mode, 0)


class TestRejects(unittest.TestCase):
    def test_not_ext(self):
        with self.assertRaises(ValueError):
            ExtFS(Vol(1 << 20))

    def test_volume_is_only_read_strictly(self):
        calls = []

        class Spy(Vol):
            def read(self, offset, length, strict=True):
                calls.append(strict)
                return Vol.read(self, offset, length, strict)
        vol, f = build_a()
        spy = Spy(vol.size)
        spy.ch = vol.ch
        fs = ExtFS(spy)
        list(fs.walk())
        read_all(fs, f["big"][0])
        self.assertTrue(calls and all(calls))
        self.assertEqual([n for n in dir(_ext.ExtFS) if "write" in n.lower()], [])


if __name__ == "__main__":
    unittest.main()
