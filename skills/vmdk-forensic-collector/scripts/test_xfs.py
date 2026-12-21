"""Tests for _xfs.py. Run: python3 -I -B test_xfs.py

The images were made by a real Linux kernel and mkfs.xfs 6.8 (testdata/make_xfs_fixtures.sh,
in Docker) and packed by testdata/pack_xfs_fixture.py. The expected values come from that
kernel's view of the mounted filesystem (stat, sha256sum, readlink) and from xfs_logprint and
xfs_info, never from the reader under test:

* xfs-v5     mkfs 6.8 defaults: v5, bigtime, nrext64, rmapbt, sparse inodes
* xfs-rocky8 RHEL/Rocky 8 style: v5 without bigtime / nrext64 / rmapbt, 8 KiB directory blocks
* xfs-v4     version 4 (no CRC), 256-byte inodes
* xfs-dirty  shut down without unmount: the log is not clean
"""
from __future__ import annotations

import hashlib
import json
import lzma
import os
import re
import struct
import sys
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

import _xfs  # noqa: E402
from _xfs import XfsFS, XfsError  # noqa: E402

DATA = os.path.join(HERE, "testdata")
FULL = ("xfs-v5", "xfs-rocky8", "xfs-v4")


class Vol:
    """Sparse in-memory volume loaded from a fixture. ``bad`` holds (start, end) byte ranges
    that raise on a strict read, like an unreadable stretch of a disk."""

    _cache = {}

    def __init__(self, name):
        if name not in Vol._cache:
            with lzma.open(os.path.join(DATA, name + ".fixture.xz")) as z:
                head = json.loads(z.readline())
                bs = head["block"]
                blocks = {}
                for _ in range(head["count"]):
                    r = z.read(8 + bs)
                    blocks[struct.unpack(">Q", r[:8])[0]] = r[8:]
            Vol._cache[name] = (head, blocks)
        self.head, self.blocks = Vol._cache[name]
        self.blocks = dict(self.blocks)
        self.size, self.bs = self.head["size"], self.head["block"]
        self.bad = []

    def read(self, offset, length, strict=True):
        end = min(self.size, offset + length)
        if strict and any(a < end and offset < b for a, b in self.bad):
            raise OSError("unreadable range at %d" % offset)
        out = bytearray()
        while offset < end:
            k, o = divmod(offset, self.bs)
            m = min(self.bs - o, end - offset)
            out += self.blocks.get(k, bytes(self.bs))[o:o + m]
            offset += m
        return bytes(out)

    def poke(self, offset, data):
        for i, byte in enumerate(data):
            k, o = divmod(offset + i, self.bs)
            b = bytearray(self.blocks.get(k, bytes(self.bs)))
            b[o] = byte
            self.blocks[k] = bytes(b)

    def truth(self) -> dict:
        out = {}
        for line in self.head["truth"].splitlines():
            p, ino, mode, size, nl, uid, gid, mt, h, t = line.split("\t")
            out[p or "/"] = {"ino": int(ino), "mode": int(mode, 16), "size": int(size), "links": int(nl),
                             "uid": int(uid), "gid": int(gid), "mtime": int(mt), "sha256": h, "target": t}
        return out

    def logprint(self) -> tuple:
        m = re.search(r"log tail: (\d+) head: (\d+) state: <(\w+)>", self.head["logprint"])
        return int(m.group(1)), int(m.group(2)), m.group(3).lower()


def sha(fs, ino):
    h = hashlib.sha256()
    for c in fs.open(ino).iter_chunks():
        h.update(c)
    return h.hexdigest()


def by_path(fs):
    live, deleted, orphans = {}, [], []
    for e in fs.walk():
        if e.dirent_deleted:
            deleted.append(e)
        elif e.path.startswith(_xfs.ORPHAN_DIR + "/"):
            orphans.append(e)
        else:
            live[e.path] = e
    return live, deleted, orphans


class Fixtures(unittest.TestCase):
    """Every fixture against the kernel's own view of it."""

    def test_walk_matches_kernel(self):
        for name in FULL:
            with self.subTest(name):
                v = Vol(name)
                fs = XfsFS(v)
                truth = v.truth()
                live, _d, _o = by_path(fs)
                self.assertEqual(sorted(live), sorted(truth))
                for p, t in truth.items():
                    e = live[p]
                    self.assertEqual((e.inode, e.mode, e.links, e.uid, e.gid, e.mtime_sec),
                                     (t["ino"], t["mode"], t["links"], t["uid"], t["gid"], t["mtime"]), p)
                    self.assertTrue(e.in_use, p)
                    self.assertTrue(e.path_ok, p)
                    if e.type != "dir":
                        self.assertEqual(e.size, t["size"], p)
                    if t["target"]:
                        self.assertEqual(e.target, t["target"], p)
                        self.assertEqual(e.type, "link")
                    if t["sha256"]:
                        self.assertEqual(sha(fs, e.inode), t["sha256"], p)
                self.assertEqual(fs.problems, [])

    def test_counts_agree(self):
        for name in FULL:
            with self.subTest(name):
                fs = XfsFS(Vol(name))
                self.assertEqual(fs.in_use_count(), fs.info["used_inodes"])
                used = sum(1 for i in fs.iter_inodes() if i.in_use)
                self.assertEqual(used, fs.info["used_inodes"])

    def test_info_matches_xfs_info(self):
        for name in FULL:
            with self.subTest(name):
                v = Vol(name)
                fs = XfsFS(v)
                xi = v.head["xfs_info"]
                self.assertEqual(fs.info["fstype"], "xfs")
                self.assertEqual(fs.info["version"], 4 if "crc=0" in xi else 5)
                self.assertEqual(fs.info["inode_size"], int(re.search(r"isize=(\d+)", xi).group(1)))
                self.assertEqual(fs.info["ag_count"], int(re.search(r"agcount=(\d+)", xi).group(1)))
                self.assertEqual(fs.info["blocks_count"], int(re.search(r"blocks=(\d+), imaxpct", xi).group(1)))
                self.assertEqual(fs.info["dir_block_size"],
                                 int(re.search(r"naming\s+=version 2\s+bsize=(\d+)", xi).group(1)))
                self.assertEqual(fs.info["volume_name"], name[:12])
                self.assertEqual("bigtime" in fs.info["features"]["incompat"], "bigtime=1" in xi)
                self.assertEqual("nrext64" in fs.info["features"]["incompat"], "nrext64=1" in xi)

    def test_log_state_matches_xfs_logprint(self):
        for name in FULL + ("xfs-dirty",):
            with self.subTest(name):
                v = Vol(name)
                fs = XfsFS(v)
                _tail, head, state = v.logprint()
                lg = fs.info["log"]
                self.assertEqual(lg["state"], state)
                self.assertEqual(lg["head_block"], head)
                self.assertEqual(fs.info["needs_recovery"], state == "dirty")
                self.assertIsNone(fs.journal_inode())
                off, ln = fs.log_range()
                self.assertEqual(ln, fs.info["log_blocks"] * fs.block_size)
                self.assertEqual(off, fs.fsb_offset(fs.info["log_start_block"]))

    def test_dirty_log_is_reported(self):
        fs = XfsFS(Vol("xfs-dirty"))
        self.assertEqual(fs.info["log"]["state"], "dirty")
        self.assertTrue(any("log not clean" in n for n in fs.info["notes"]))
        self.assertEqual((fs.info["log"]["record_tail_block"], fs.info["log"]["head_block"]), (2, 9))


class Content(unittest.TestCase):
    def setUp(self):
        self.v = Vol("xfs-v5")
        self.fs = XfsFS(self.v)
        self.live, self.deleted, self.orphans = by_path(self.fs)

    def test_btree_data_fork(self):
        e = self.live["/var/log/frag.log"]
        self.assertIn("bmap_btree", e.flags)
        s = self.fs.open(e.inode)
        runs = s.runs()
        self.assertEqual(len(runs), 1200)
        self.assertEqual(runs[1], (2 * 4096, 4096))
        self.assertIn("sparse", s.flags)
        self.assertEqual(s.read(4096, 4096), bytes(4096))            # hole reads as zeros
        self.assertEqual(s.read(2 * 4096, 12), b"frag block 1")

    def test_unwritten_extent_reads_as_zeros(self):
        s = self.fs.open(self.live["/var/log/prealloc"].inode)
        self.assertIn("unwritten", s.flags)
        self.assertEqual(s.runs(), [(65536, 4096)])
        self.assertEqual(s.read(0, 16), bytes(16))
        self.assertEqual(s.read(65536, 4), b"AAAA")
        self.assertIn("prealloc", self.live["/var/log/prealloc"].flags)

    def test_sparse_file(self):
        e = self.live["/var/log/sparse"]
        s = self.fs.open(e.inode)
        self.assertEqual(s.size, 10485763)
        self.assertEqual(len(s.runs()), 2)
        self.assertEqual(s.read(0, 5), b"start")
        self.assertEqual(s.read(10485760, 10), b"end")
        self.assertIn("sparse", e.flags)

    def test_inline_and_remote_symlinks(self):
        short, long_ = self.live["/opt/app/short-link"], self.live["/opt/app/long-link"]
        self.assertIn("inline", short.flags)
        self.assertEqual(short.target, "../etc/passwd")
        self.assertIn("remote_symlink", self.fs.open(long_.inode).flags)
        self.assertGreater(len(long_.target), 1000)

    def test_names(self):
        self.assertIn("/opt/app/ไฟล์ทดสอบ.txt", self.live)
        self.assertIn("/opt/app/with space.txt", self.live)
        self.assertIn("/opt/app/" + "n" * 255, self.live)

    def test_special_files_and_xattr(self):
        self.assertIn("chardev", self.live["/opt/app/chardev"].flags)
        self.assertEqual(self.live["/opt/app/chardev"].type, "other")
        self.assertIn("fifo", self.live["/opt/app/fifo"].flags)
        self.assertEqual(self.fs.open(self.live["/opt/app/chardev"].inode).size, 0)
        self.assertIn("xattr", self.live["/etc/withattr"].flags)
        self.assertEqual(self.live["/opt/app/hardlink-to-passwd"].inode, self.live["/etc/passwd"].inode)

    def test_timestamps(self):
        self.assertEqual(self.live["/etc/motd"].mtime, "2001-02-03T04:05:06Z")
        self.assertEqual(self.live["/etc/passwd"].mtime, "1965-06-07T08:09:10Z")
        self.assertTrue(self.live["/etc/motd"].crtime)                 # v5 has a birth time
        self.assertEqual(self.live["/etc/motd"].dtime, "")
        fs4 = XfsFS(Vol("xfs-v4"))
        live4, _d, _o = by_path(fs4)
        self.assertEqual(live4["/etc/motd"].crtime, "")                # v4 inodes have none
        self.assertEqual(live4["/etc/passwd"].mtime, "1965-06-07T08:09:10Z")

    def test_deleted_entries_from_directory_free_space(self):
        names = sorted(e.path for e in self.deleted)
        want = sorted("/big/file-with-a-longer-name-%d" % (i * 3) for i in range(100))
        self.assertEqual(names, want)
        for e in self.deleted:
            self.assertIn("ino_low32", e.flags)
            self.assertIn("inode_empty", e.flags)
            self.assertFalse(e.in_use)
            self.assertTrue(e.path_ok)
        # the removed file of the short-form /etc survives only as a free inode with a trace
        free = [e for e in self.orphans if not e.in_use]
        self.assertEqual(len(free), 1)
        self.assertIn("no_dirent", free[0].flags)

    def test_reserved_inodes(self):
        special = {e.inode: e.flags for e in self.orphans if e.in_use}
        self.assertEqual(sorted(f[-1] for f in special.values()), ["special:rt-bitmap", "special:rt-summary"])
        for f in special.values():
            self.assertIn("reserved", f)

    def test_directory_formats_present(self):
        fmts = {p: self.fs.inode(self.live[p].inode).format for p in ("/etc", "/opt/app", "/big", "/huge")}
        self.assertEqual(fmts["/etc"], _xfs.FMT_LOCAL)
        self.assertEqual(fmts["/opt/app"], _xfs.FMT_EXTENTS)
        self.assertIn(fmts["/huge"], (_xfs.FMT_EXTENTS, _xfs.FMT_BTREE))
        self.assertEqual(sum(1 for p in self.live if p.startswith("/huge/")), 1500)


class Pipeline(unittest.TestCase):
    """The pieces of the stages that are specific to XFS."""

    def listing_rows(self, name):
        import listing
        v = Vol(name)
        v.id = "d1p1"
        rows = []
        res = listing.list_xfs(v, rows.append, listing.Days(""), lambda n: None)
        return v, rows, res

    def test_listing_accounts_for_every_inode(self):
        for name in FULL:
            with self.subTest(name):
                _v, rows, res = self.listing_rows(name)
                self.assertEqual(res["accounted"], res["in_use_expected"])
                self.assertEqual(res["unreadable_count"], 0)
                self.assertEqual((res["extra"]["log_state"], res["extra"]["needs_recovery"]), ("clean", False))
                self.assertEqual(res["deleted"], 101)              # 100 names + 1 free inode with a trace
                paths = {r[5]: r for r in rows}
                self.assertEqual(paths["/etc/passwd"][3], "live")
                self.assertIn("hardlinks", paths["/etc/passwd"][22])
                self.assertEqual(paths["/etc/passwd"][12], "1965-06-07T08:09:10Z")

    def test_listing_of_a_dirty_log(self):
        _v, _rows, res = self.listing_rows("xfs-dirty")
        self.assertEqual((res["extra"]["log_state"], res["extra"]["needs_recovery"]), ("dirty", True))

    def test_sweep_allocation_map_and_owners(self):
        import sweep
        import tempfile
        import _common
        import _layout
        v, rows, _res = self.listing_rows("xfs-v5")
        fs = XfsFS(v)
        with tempfile.TemporaryDirectory() as d:
            tsv = os.path.join(d, "listing.tsv")
            w = _common.TsvWriter(tsv, _layout.LISTING_COLUMNS)
            for r in rows:
                w.write(r)
            w.close()
            m = sweep.XfsMap(v, fs, tsv)
            self.assertEqual(m.note, "")
            ino = [r for r in rows if r[5] == "/opt/app/onemeg"][0][1]
            _lb, _n, pb, _u = fs._block_map(fs.inode(int(ino)))[0]
            unit = fs.linear_block(pb)
            self.assertTrue(m.allocated(unit))
            free, _ = fs.free_extents()
            self.assertFalse(m.allocated(free[-1][0]))
            self.assertEqual(m.owners([unit]), {unit: (int(ino), "/opt/app/onemeg")})
            ranges = m.scan_ranges(v.size)
            self.assertLess(sum(b - a for a, b in ranges), v.size // 2)   # free space is left out

    def test_free_space_agrees_with_the_agf_and_the_files(self):
        for name in FULL:
            with self.subTest(name):
                fs = XfsFS(Vol(name))
                free, per_ag = fs.free_extents()
                self.assertEqual(sum(n for _s, n in free), sum(per_ag.values()))
                starts = [s for s, _n in free]
                from bisect import bisect_right
                for i in fs.iter_inodes():
                    if i.in_use and i.format in (_xfs.FMT_EXTENTS, _xfs.FMT_BTREE):
                        for _lb, n, pb, _u in fs._block_map(i):
                            lin = fs.linear_block(pb)
                            k = bisect_right(starts, lin + n - 1) - 1
                            self.assertFalse(k >= 0 and free[k][0] + free[k][1] > lin, (name, i.ino))

    def test_raw_log_expected_only_on_xfs_with_an_internal_log(self):
        import _match
        info = XfsFS(Vol("xfs-v5")).info
        self.assertTrue(_match.raw_expected("xfs-log", {"fstype": "xfs", "fs_info": info}, {}))
        self.assertFalse(_match.raw_expected("xfs-log", {"fstype": "ext4", "fs_info": {}}, {}))
        ext_log = dict(info, log_start_block=0)
        self.assertFalse(_match.raw_expected("xfs-log", {"fstype": "xfs", "fs_info": ext_log}, {}))
        self.assertFalse(_match.raw_expected("ext-journal", {"fstype": "xfs", "fs_info": info}, {}))


class Damage(unittest.TestCase):
    def test_not_xfs(self):
        class Z:
            size = 1 << 20

            def read(self, o, n, strict=True):
                return bytes(n)
        with self.assertRaises(ValueError):
            XfsFS(Z())

    def test_implausible_geometry(self):
        v = Vol("xfs-v5")
        v.poke(4, struct.pack(">I", 3000))                 # block size not a power of two
        with self.assertRaises(ValueError):
            XfsFS(v)

    def test_unsupported_version(self):
        v = Vol("xfs-v5")
        v.poke(100, struct.pack(">H", 0xB4A3))             # version 3
        with self.assertRaises(ValueError):
            XfsFS(v)

    def test_unreadable_inode_chunk_is_recorded_and_walk_continues(self):
        v = Vol("xfs-v5")
        fs0 = XfsFS(v)
        ino = by_path(fs0)[0]["/huge/entry-number-700"].inode
        agno, agino = fs0.ino_split(ino)
        off = fs0.agb_offset(agno, agino >> fs0.inopblog)
        v.bad.append((off, off + fs0.block_size))
        fs = XfsFS(v)
        live, _d, _o = by_path(fs)
        self.assertIn("/huge/entry-number-1", live)
        self.assertTrue(any(p["kind"] == "inode-chunk" for p in fs.problems))
        self.assertIn("inode_unreadable", live["/huge/entry-number-700"].flags)

    def test_unreadable_directory_block(self):
        v = Vol("xfs-v5")
        fs0 = XfsFS(v)
        d = fs0.inode(by_path(fs0)[0]["/big"].inode)
        lb, _n, pb, _u = fs0._block_map(d)[0]
        off = fs0.fsb_offset(pb)
        v.bad.append((off, off + fs0.block_size))
        fs = XfsFS(v)
        live, _d, _o = by_path(fs)
        self.assertTrue(any(p["kind"] == "dir-block" for p in fs.problems))
        self.assertIn("/huge/entry-number-1", live)

    def test_bad_inobt_magic(self):
        v = Vol("xfs-v5")
        fs0 = XfsFS(v)
        agi = fs0.agb_offset(1, 0) + 2 * fs0.sect_size
        root = struct.unpack(">I", v.read(agi + 20, 4))[0]
        v.poke(fs0.agb_offset(1, root), b"JUNK")
        fs = XfsFS(v)
        list(fs.walk())
        self.assertTrue(any(p["kind"] == "inobt" for p in fs.problems))

    def test_content_read_raises_on_bad_range_unless_not_strict(self):
        v = Vol("xfs-v5")
        fs = XfsFS(v)
        e = by_path(fs)[0]["/opt/app/onemeg"]
        s = fs.open(e.inode)
        _lb, _n, pb, _u = s._map[0]
        off = fs.fsb_offset(pb)
        v.bad.append((off, off + 10))
        with self.assertRaises(OSError):
            s.read(0, 100)
        s.strict = False
        self.assertEqual(len(s.read(0, 100)), 100)

    def test_realtime_file_refuses_to_read(self):
        fs = XfsFS(Vol("xfs-v5"))
        i = fs.inode(by_path(fs)[0]["/etc/motd"].inode)
        i.diflags |= _xfs.DIFLAG_REALTIME
        with self.assertRaises(XfsError):
            _xfs.Stream(fs, i)


if __name__ == "__main__":
    unittest.main(verbosity=1)
