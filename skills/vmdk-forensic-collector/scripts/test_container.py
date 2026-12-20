"""Unit tests for _common, _vmdk and _volumes.

Builds small synthetic images in a temp directory; writes nothing anywhere
else. Run:  python3 -I <skill-root>/scripts/test_container.py
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import hashlib
import shutil
import struct
import tempfile
import unittest
import zlib

import _common
import _vmdk
import _volumes
from _vmdk import UnreadableRange, open_disk, find_disk_files

SECTOR = 512
GRAIN = 16                       # sectors (8 KiB) - small so that test images stay small
GB = GRAIN * SECTOR
GTES = 512
COV = GTES * GB                  # bytes covered by one grain table (4 MiB)
HDR = struct.Struct("<4sIIQQQQIQQQB4sH")


# --------------------------------------------------------------------------- builders

def pattern(nbytes: int, seed: str, holes=()) -> bytes:
    """Deterministic content, one distinct block per grain; `holes` = grain
    indexes left as zeros."""
    out = bytearray()
    for g in range(-(-nbytes // GB)):
        if g in holes:
            out += bytes(GB)
        else:
            out += hashlib.sha256(("%s:%d" % (seed, g)).encode()).digest() * (GB // 32)
    return bytes(out[:nbytes])


def descriptor(create_type: str, extents: list, cid: str = "11111111", parent_cid: str = "ffffffff",
               parent: str = "") -> str:
    lines = ["# Disk DescriptorFile", "version=1", "CID=%s" % cid, "parentCID=%s" % parent_cid,
             'createType="%s"' % create_type]
    if parent:
        lines.append('parentFileNameHint="%s"' % parent)
    lines += ["", "# Extent description"] + extents + ["", "# The Disk Data Base", "#DDB", "",
                                                      'ddb.adapterType = "lsilogic"', ""]
    return "\n".join(lines)


def _sector_pad(b: bytes, sectors: int = 0) -> bytes:
    n = sectors * SECTOR if sectors else -(-len(b) // SECTOR) * SECTOR
    return b + bytes(n - len(b))


def build_sparse(data: bytes, desc: str = "", allocate=None, order=None):
    """Hosted sparse extent (uncompressed, with redundant grain directory).

    allocate: set of grain indexes to store (default: every non-zero grain).
    order: physical order of the stored grains (default: ascending).
    Returns (file bytes, layout dict).
    """
    cap = len(data) // SECTOR
    n_grains = -(-len(data) // GB)
    n_gt = -(-n_grains // GTES)
    gt_sec = GTES * 4 // SECTOR
    gd_sec = -(-n_gt * 4 // SECTOR)
    d_off, d_size = (1, 20) if desc else (0, 0)
    rgd = 1 + d_size
    rgt0 = rgd + gd_sec
    gd = rgt0 + n_gt * gt_sec
    gt0 = gd + gd_sec
    overhead = -(-(gt0 + n_gt * gt_sec) // GRAIN) * GRAIN
    if allocate is None:
        allocate = {g for g in range(n_grains) if data[g * GB:(g + 1) * GB].strip(b"\0")}
    order = list(order) if order is not None else sorted(allocate)
    entries = [0] * (n_gt * GTES)
    body = bytearray()
    for k, g in enumerate(order):
        entries[g] = overhead + k * GRAIN
        body += _sector_pad(data[g * GB:(g + 1) * GB], GRAIN)
    header = HDR.pack(b"KDMV", 1, 3, cap, GRAIN, d_off, d_size, GTES, rgd, gd, overhead, 0, b"\n \r\n", 0)
    gts = struct.pack("<%dI" % len(entries), *entries)
    out = bytearray(_sector_pad(header, 1))
    if desc:
        out += _sector_pad(desc.encode(), d_size)
    out += _sector_pad(struct.pack("<%dI" % n_gt, *[rgt0 + i * gt_sec for i in range(n_gt)]), gd_sec)
    out += gts
    out += _sector_pad(struct.pack("<%dI" % n_gt, *[gt0 + i * gt_sec for i in range(n_gt)]), gd_sec)
    out += gts
    out += bytes(overhead * SECTOR - len(out))
    out += body
    lay = {"rgd": rgd, "rgt0": rgt0, "gd": gd, "gt0": gt0, "overhead": overhead, "n_gt": n_gt,
           "gt_sec": gt_sec, "gd_sec": gd_sec, "entries": entries}
    return bytes(out), lay


def build_stream(data: bytes, desc: str, raw_deflate: bool = False):
    """streamOptimized file: compressed grains with markers, grain tables
    after their grains, grain directory + footer + end-of-stream at the end.
    Returns (file bytes, offset where the first grain-table marker starts)."""
    cap = len(data) // SECTOR
    n_grains = -(-len(data) // GB)
    n_gt = -(-n_grains // GTES)
    overhead = GRAIN * 2
    flags = 0x30001

    def header(gd):
        return _sector_pad(HDR.pack(b"KDMV", 3, flags, cap, GRAIN, 1, 20, GTES, 0, gd, overhead, 0,
                                    b"\n \r\n", 1), 1)

    def marker(nsec, typ):
        return _sector_pad(struct.pack("<QII", nsec, 0, typ), 1)

    out = bytearray(header(_vmdk.GD_AT_END))
    out += _sector_pad(desc.encode(), 20)
    out += bytes(overhead * SECTOR - len(out))
    gd = [0] * n_gt
    first_gt_marker = None
    for t in range(n_gt):
        ent = [0] * GTES
        for k in range(GTES):
            g = t * GTES + k
            chunk = data[g * GB:(g + 1) * GB]
            if g >= n_grains or not chunk.strip(b"\0"):
                continue
            if raw_deflate:
                co = zlib.compressobj(6, zlib.DEFLATED, -15)
                comp = co.compress(chunk) + co.flush()
            else:
                comp = zlib.compress(chunk)
            ent[k] = len(out) // SECTOR
            out += _sector_pad(struct.pack("<QI", g * GRAIN, len(comp)) + comp)
        if any(ent):
            if first_gt_marker is None:
                first_gt_marker = len(out)
            out += marker(GTES * 4 // SECTOR, 1)
            gd[t] = len(out) // SECTOR
            out += struct.pack("<%dI" % GTES, *ent)
    out += marker(-(-n_gt * 4 // SECTOR), 2)
    gd_sector = len(out) // SECTOR
    out += _sector_pad(struct.pack("<%dI" % n_gt, *gd))
    out += marker(1, 3)
    out += header(gd_sector)
    out += bytes(SECTOR)                                   # end-of-stream marker
    return bytes(out), first_gt_marker


def write(path: str, data) -> str:
    with open(path, "wb") as f:
        f.write(data.encode() if isinstance(data, str) else data)
    return path


def patch(path: str, offset: int, data: bytes) -> None:
    with open(path, "r+b") as f:
        f.seek(offset)
        f.write(data)


def flat_disk(d: str, name: str, data: bytes) -> str:
    """monolithicFlat disk (descriptor + raw extent) holding `data`."""
    write(os.path.join(d, name + "-flat.vmdk"), data)
    return write(os.path.join(d, name + ".vmdk"),
                 descriptor("monolithicFlat", ['RW %d FLAT "%s-flat.vmdk" 0' % (len(data) // SECTOR, name)]))


def read_all(disk, step: int = 100000) -> bytes:
    out = bytearray()
    pos = 0
    while pos < disk.size:
        out += disk.read(pos, step)
        pos += step
    return bytes(out)


class TempCase(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="vmdkfc-test-")
        self._open = []

    def tearDown(self):
        for x in self._open:
            x.close()
        shutil.rmtree(self.d, ignore_errors=True)

    def p(self, name: str) -> str:
        return os.path.join(self.d, name)

    def open(self, path: str):
        disk = open_disk(path)
        self._open.append(disk)
        return disk

    def mono(self, name: str, data: bytes, **kw):
        desc = descriptor("monolithicSparse", ['RW %d SPARSE "%s"' % (len(data) // SECTOR, name)],
                          cid=kw.pop("cid", "11111111"), parent_cid=kw.pop("parent_cid", "ffffffff"),
                          parent=kw.pop("parent", ""))
        blob, lay = build_sparse(data, desc, **kw)
        return write(self.p(name), blob), lay


# --------------------------------------------------------------------------- _common

class TestCommon(TempCase):
    def test_tsv_roundtrip(self):
        rows = [["a\tb", "line1\nline2", "back\\slash", None, True, 7], ["", "x", "\\t", "", False, 0]]
        path = self.p("t.tsv")
        _common.write_tsv(path, ["c1", "c2", "c3", "c4", "c5", "c6"], rows)
        with open(path, encoding="utf-8") as f:
            raw = f.read().split("\n")
        self.assertEqual(len(raw), 4)                      # header + 2 rows + trailing newline
        self.assertEqual(raw[1].count("\t"), 5)
        back = list(_common.read_tsv(path))
        self.assertEqual(back[0]["c1"], "a\tb")
        self.assertEqual(back[0]["c2"], "line1\nline2")
        self.assertEqual(back[0]["c3"], "back\\slash")
        self.assertEqual((back[0]["c4"], back[0]["c5"], back[0]["c6"]), ("", "1", "7"))
        self.assertEqual(back[1]["c3"], "\\t")
        with _common.TsvWriter(path, ["c1", "c2", "c3", "c4", "c5", "c6"], append=True) as w:
            w.write({"c1": "z"})
        self.assertEqual(len(list(_common.read_tsv(path))), 3)

    def test_tsv_comments(self):
        write(self.p("a.tsv"), "# case: insensitive\nrow\tpattern\nW-1\t/Windows/*\n")
        comments = []
        rows = list(_common.read_tsv(self.p("a.tsv"), comments))
        self.assertEqual(rows, [{"row": "W-1", "pattern": "/Windows/*"}])
        self.assertTrue(_common.case_insensitive_declared(comments))
        self.assertFalse(_common.case_insensitive_declared(["# something else"]))

    def test_json_sha_time(self):
        path = self.p("sub/x.json")
        _common.write_json_atomic(path, {"b": 1, "a": [1, 2]})
        self.assertEqual(_common.read_json(path), {"a": [1, 2], "b": 1})
        self.assertEqual(os.listdir(self.p("sub")), ["x.json"])
        self.assertIsNone(_common.read_json(self.p("nope.json")))
        data = os.urandom(3 * 1024 * 1024 + 17)
        write(self.p("blob"), data)
        self.assertEqual(_common.sha256_file(self.p("blob"), chunk=65536), hashlib.sha256(data).hexdigest())
        self.assertEqual(_common.utc_iso(0), "1970-01-01T00:00:00Z")
        self.assertEqual(_common.utc_iso(1796447520), "2026-12-05T05:12:00Z")
        self.assertEqual(_common.utc_iso(None), "")
        self.assertEqual(_common.utc_iso(-86400), "1969-12-31T00:00:00Z")
        self.assertEqual(_common.parse_utc("2026-12-05T05:12:00Z"), 1796447520)
        self.assertEqual(_common.filetime_iso(116444736000000000), "1970-01-01T00:00:00Z")
        self.assertEqual(_common.filetime_iso(0), "")

    def test_glob(self):
        m = _common.glob_match
        self.assertTrue(m("/var/log/*.log", "/var/log/a.log"))
        self.assertFalse(m("/var/log/*.log", "/var/log/sub/a.log"))
        self.assertTrue(m("/var/log/**", "/var/log/sub/deep/a.log"))
        self.assertFalse(m("/var/log/**", "/var/logs"))
        self.assertTrue(m("/home/**/.ssh/authorized_keys", "/home/u/.ssh/authorized_keys"))
        self.assertTrue(m("/home/**/.ssh/authorized_keys", "/home/a/b/.ssh/authorized_keys"))
        self.assertTrue(m("/a/**/b", "/a/b"))
        self.assertTrue(m("**/*.evtx", "/Windows/System32/winevt/Logs/Security.evtx"))
        self.assertTrue(m("/etc/{passwd,shadow}{,-}", "/etc/shadow-"))
        self.assertTrue(m("/etc/{passwd,shadow}{,-}", "/etc/passwd"))
        self.assertFalse(m("/etc/{passwd,shadow}", "/etc/group"))
        self.assertTrue(m("/{root,home/*}/.*_history", "/home/bob/.bash_history"))
        self.assertTrue(m("/var/log/wtmp?", "/var/log/wtmp1"))
        self.assertFalse(m("/var/log/wtmp?", "/var/log/wtmp"))
        self.assertFalse(m("/a/?", "/a//"))
        self.assertTrue(m("/Windows/System32/config/SAM", "/WINDOWS/system32/Config/sam", True))
        self.assertFalse(m("/Windows/System32/config/SAM", "/WINDOWS/system32/Config/sam"))
        self.assertTrue(m("/a/file(1).[x]+$", "/a/file(1).[x]+$"))
        self.assertTrue(m("/Users/*/NTUSER.DAT:*", "/Users/x/NTUSER.DAT:stream"))
        self.assertFalse(m("/a/*.log", "/a/x.log.1"))
        gs = _common.GlobSet([("R1", "/a/*"), ("R2", "/a/**"), ("R3", "/b/*")])
        self.assertEqual(gs.match("/a/x"), ["R1", "R2"])
        self.assertEqual(gs.match("/a/x/y"), ["R2"])
        self.assertEqual(_common.glob_literal_prefix("/var/log/*.log"), "/var/log/")
        with self.assertRaises(ValueError):
            _common.compile_glob("/a/{b,c")

    def test_dest_paths(self):
        enc = _common.encode_component
        self.assertEqual(enc("a:b%c"), "a%3Ab%25c")
        self.assertEqual(enc("x\x00y\x1f"), "x%00y%1F")
        self.assertEqual(enc("name."), "name%2E")
        self.assertEqual(enc("name "), "name%20")
        self.assertEqual(enc(".."), ".%2E")
        self.assertEqual(enc("."), "%2E")
        self.assertEqual(enc("$UsnJrnl"), "$UsnJrnl")
        self.assertLessEqual(len(enc("x" * 400).encode()), 240)
        self.assertNotEqual(enc("x" * 400), enc("x" * 399 + "y"))
        dm = _common.DestMapper()
        self.assertEqual(dm.dest("/etc/Passwd", 10), "etc/Passwd")
        self.assertEqual(dm.dest("/etc/passwd", 11), "etc/passwd~11")
        self.assertEqual(dm.dest("/etc/passwd", 11), "etc/passwd~11")      # same source again: stable
        self.assertEqual(dm.dest("/ETC/hosts", 12), "etc/hosts")           # directory spelling merged
        self.assertEqual(dm.dest("/etc/passwd/x", 13), "etc/passwd~dir/x") # dir collides with a file
        self.assertEqual(dm.dest("/a/../../b", 14), "a/.%2E/.%2E/b")
        self.assertEqual(dm.dest("/Windows/x:ads", 15), "Windows/x%3Aads")
        root = self.p("ev")
        os.makedirs(root)
        self.assertTrue(_common.safe_join(root, "a/.%2E/b").startswith(os.path.abspath(root) + os.sep))
        with self.assertRaises(ValueError):
            _common.safe_join(root, "../outside")
        self.assertEqual(_common.volume_dirname("lvm:vg/lv"), "lvm%3Avg%2Flv")
        self.assertEqual(_common.dest_mode("restricted"), 0o600)
        self.assertEqual(_common.dest_mode("files") & 0o111, 0)

    def test_progress(self):
        ev = self.p("ev")
        os.makedirs(ev)
        self.assertFalse(_common.stage_done(ev, "probe"))
        _common.stage_start(ev, "probe")
        self.assertEqual(_common.stage_status(ev, "probe"), "running")
        write(os.path.join(ev, "out.json"), "{}")
        _common.stage_finish(ev, "probe", "done", ["out.json"], "ok")
        self.assertTrue(_common.stage_done(ev, "probe"))
        os.unlink(os.path.join(ev, "out.json"))
        self.assertFalse(_common.stage_done(ev, "probe"))             # artifact gone -> redo
        p = _common.load_progress(ev)
        self.assertEqual(set(p["stages"]["probe"]), {"status", "started", "finished", "artifacts", "note"})
        self.assertEqual(p["schema_version"], _common.SCHEMA_VERSION)


# --------------------------------------------------------------------------- _vmdk: formats

class TestFormats(TempCase):
    SIZE = 10 * 1024 * 1024 + 3 * GB                 # 3 grain tables, last one partly used

    def data(self, seed="base", holes=None):
        n = -(-self.SIZE // GB)
        holes = set(range(40, 700)) | {0, 5, n - 1} if holes is None else holes
        return pattern(self.SIZE, seed, holes)

    def check_reads(self, disk, data):
        self.assertEqual(disk.size, len(data))
        self.assertEqual(read_all(disk), data)
        for off, ln in ((0, 1), (GB - 1, 2), (GB * 39 + 7, GB * 3), (len(data) - 5, 100), (12345, 70000),
                        (COV - 3, 9), (len(data), 10)):
            self.assertEqual(disk.read(off, ln), data[off:off + ln], (off, ln))
        integ = disk.integrity()
        self.assertTrue(integ["complete"], integ["problems"])
        self.assertEqual(integ["unreadable_ranges"], [])
        self.assertEqual(integ["missing_files"], [])
        self.assertTrue(integ["file_sizes_ok"])

    def test_monolithic_sparse(self):
        data = self.data()
        path, lay = self.mono("m.vmdk", data)
        disk = self.open(path)
        self.assertEqual(disk.info["create_type"], "monolithicSparse")
        self.assertFalse(disk.info["stream_optimized"])
        self.assertEqual(disk.info["extents"][0]["sectors"], len(data) // SECTOR)
        self.check_reads(disk, data)
        integ = disk.integrity()
        self.assertEqual(integ["grain_tables_total"], 3)
        self.assertEqual(integ["grain_tables_missing"], 0)
        self.assertFalse(integ["used_redundant_gd"])
        alloc = sum(1 for g in range(-(-len(data) // GB)) if data[g * GB:(g + 1) * GB].strip(b"\0"))
        ranges = list(disk.allocated_ranges())
        self.assertEqual(integ["allocated_bytes"], sum(e - s for s, e in ranges))
        self.assertEqual(sum(-(-(e - s) // GB) for s, e in ranges), alloc)
        self.assertFalse(disk.is_allocated(0))
        self.assertTrue(disk.is_allocated(GB))
        self.assertFalse(disk.is_allocated(GB * 100))
        self.assertEqual(find_disk_files(path), [os.path.abspath(path)])

    def test_monolithic_sparse_shuffled_grains(self):
        data = self.data()
        n = -(-len(data) // GB)
        alloc = [g for g in range(n) if data[g * GB:(g + 1) * GB].strip(b"\0")]
        order = alloc[::-1]
        path, _lay = self.mono("m.vmdk", data, order=order)
        self.check_reads(self.open(path), data)

    def test_renamed_monolithic_file(self):
        data = self.data()
        path, _lay = self.mono("m.vmdk", data)
        os.rename(path, self.p("renamed.vmdk"))
        self.check_reads(self.open(self.p("renamed.vmdk")), data)

    def split_sparse(self, data, per):
        lines, paths = [], []
        for i in range(0, len(data), per):
            name = "s-s%03d.vmdk" % (i // per + 1)
            blob, _lay = build_sparse(data[i:i + per])
            paths.append(write(self.p(name), blob))
            lines.append('RW %d SPARSE "%s"' % (len(data[i:i + per]) // SECTOR, name))
        return write(self.p("s.vmdk"), descriptor("twoGbMaxExtentSparse", lines)), paths

    def test_two_gb_sparse(self):
        data = self.data()
        path, parts = self.split_sparse(data, 3 * 1024 * 1024)
        disk = self.open(path)
        self.assertEqual(len(disk.info["extents"]), 4)
        self.check_reads(disk, data)
        self.assertEqual(find_disk_files(path), [os.path.abspath(path)] + [os.path.abspath(x) for x in parts])
        with self.assertRaises(ValueError):
            open_disk(parts[0])                                  # an extent is not a disk

    def test_monolithic_flat(self):
        data = self.data()
        path = flat_disk(self.d, "f", data)
        disk = self.open(path)
        self.assertEqual(disk.info["extents"][0]["type"], "FLAT")
        self.check_reads(disk, data)
        self.assertEqual(disk.integrity()["allocated_bytes"], len(data))
        self.assertEqual(len(find_disk_files(path)), 2)

    def test_two_gb_flat_and_vmfs(self):
        data = self.data()
        per = 4 * 1024 * 1024
        lines = []
        for i in range(0, len(data), per):
            name = "t-f%03d.vmdk" % (i // per + 1)
            write(self.p(name), data[i:i + per])
            lines.append('RW %d FLAT "%s" 0' % (len(data[i:i + per]) // SECTOR, name))
        self.check_reads(self.open(write(self.p("t.vmdk"), descriptor("twoGbMaxExtentFlat", lines))), data)
        write(self.p("v-flat.vmdk"), data)
        self.check_reads(self.open(write(self.p("v.vmdk"), descriptor(
            "vmfs", ['RW %d VMFS "v-flat.vmdk"' % (len(data) // SECTOR)]))), data)

    def test_flat_with_offset_and_zero_extent(self):
        data = self.data()
        write(self.p("o.bin"), b"\xee" * 4096 + data)
        desc = descriptor("custom", ['RW %d FLAT "o.bin" 8' % (len(data) // SECTOR), "RW 64 ZERO"])
        disk = self.open(write(self.p("o.vmdk"), desc))
        self.assertEqual(read_all(disk), data + bytes(64 * SECTOR))
        self.assertTrue(disk.integrity()["complete"])

    def test_stream_optimized(self):
        data = self.data()
        for raw in (False, True):
            name = "so%d.vmdk" % raw
            desc = descriptor("streamOptimized", ['RDONLY %d SPARSE "%s"' % (len(data) // SECTOR, name)])
            blob, _m = build_stream(data, desc, raw_deflate=raw)
            self.assertLess(len(blob), len(data))
            disk = self.open(write(self.p(name), blob))
            self.assertEqual(disk.info["create_type"], "streamOptimized")
            self.assertTrue(disk.info["stream_optimized"])
            self.check_reads(disk, data)
            self.assertFalse(disk.is_allocated(0))
            self.assertTrue(disk.is_allocated(GB * 3 + 5))

    def test_snapshot_chain(self):
        base = self.data("base")
        n = -(-len(base) // GB)
        d1 = pattern(len(base), "delta1")
        d2 = pattern(len(base), "delta2")
        set1 = {0, 3, 4, 41, 600, 1000, n - 1}
        set2 = {4, 5, 42, 1000, 1200}
        expect = bytearray(base)
        for g in set1:
            expect[g * GB:(g + 1) * GB] = d1[g * GB:(g + 1) * GB]
        for g in set2:
            expect[g * GB:(g + 1) * GB] = d2[g * GB:(g + 1) * GB]
        expect = bytes(expect[:len(base)])
        self.mono("base.vmdk", base, cid="aaaaaaaa")
        self.mono("snap1.vmdk", d1, cid="bbbbbbbb", parent_cid="aaaaaaaa", parent="base.vmdk", allocate=set1)
        top, _lay = self.mono("snap2.vmdk", d2, cid="cccccccc", parent_cid="bbbbbbbb",
                              parent="snap1.vmdk", allocate=set2)
        disk = self.open(top)
        self.assertEqual(disk.info["parent_cid"], "bbbbbbbb")
        self.assertEqual(disk.info["parent_hint"], "snap1.vmdk")
        self.assertEqual([os.path.basename(x) for x in disk.info["chain"]],
                         ["snap2.vmdk", "snap1.vmdk", "base.vmdk"])
        self.check_reads(disk, expect)
        self.assertEqual([os.path.basename(x) for x in find_disk_files(top)],
                         ["snap2.vmdk", "snap1.vmdk", "base.vmdk"])
        self.assertTrue(disk.is_allocated(0))                      # from snap1
        self.assertTrue(disk.is_allocated(5 * GB))                 # from snap2 (hole in base)
        self.assertFalse(disk.is_allocated(100 * GB))
        # the base alone is an older state, and reads differently
        self.assertNotEqual(read_all(self.open(self.p("base.vmdk"))), expect)

    def test_snapshot_on_flat_base_and_foreign_hint(self):
        base = self.data("flatbase")
        flat_disk(self.d, "fb", base)
        d1 = pattern(len(base), "d")
        top, _lay = self.mono("snap.vmdk", d1, cid="bbbbbbbb", parent_cid="11111111",
                              parent="C:\\\\vms\\\\old\\\\fb.vmdk", allocate={1, 2})
        expect = base[:GB] + d1[GB:3 * GB] + base[3 * GB:]
        self.check_reads(self.open(top), expect)

    def test_unsupported_types(self):
        for ct, ext in (("vmfsSparse", 'RW 2048 VMFSSPARSE "x-delta.vmdk"'),
                        ("seSparse", 'RW 2048 SESPARSE "x-sesparse.vmdk"'),
                        ("fullDevice", 'RW 2048 FLAT "/dev/sda" 0'),
                        ("vmfsRawDeviceMap", 'RW 2048 VMFSRDM "x-rdm.vmdk"'),
                        ("custom", 'RW 2048 VMFSSPARSE "x-delta.vmdk"')):
            path = write(self.p("u.vmdk"), descriptor(ct, [ext]))
            with self.assertRaises(ValueError) as cm:
                open_disk(path)
            self.assertTrue("not supported" in str(cm.exception), str(cm.exception))
        with self.assertRaises(ValueError):
            open_disk(write(self.p("cowd.vmdk"), b"COWD" + bytes(4096)))
        with self.assertRaises(ValueError):
            open_disk(write(self.p("se.vmdk"), struct.pack("<Q", 0xCAFEBABE) + bytes(4096)))
        with self.assertRaises(ValueError):
            open_disk(write(self.p("junk.vmdk"), b"hello world\n" * 20))
        with self.assertRaises(ValueError):
            open_disk(write(self.p("raw.vmdk"), bytes(5 * 1024 * 1024)))
        enc = descriptor("monolithicFlat", ['RW 2048 FLAT "e-flat.vmdk" 0']) + 'encryption.keySafe = "vmware:key"\n'
        with self.assertRaises(ValueError) as cm:
            open_disk(write(self.p("e.vmdk"), enc))
        self.assertIn("encrypted", str(cm.exception))
        with self.assertRaises(FileNotFoundError):
            open_disk(self.p("absent.vmdk"))


# --------------------------------------------------------------------------- _vmdk: damage

class TestDamage(TempCase):
    SIZE = 12 * 1024 * 1024                          # exactly 3 grain tables

    def data(self):
        return pattern(self.SIZE, "dmg", {7, 8, 9, 520})

    def assert_bad(self, disk, offset, length=1):
        with self.assertRaises(UnreadableRange) as cm:
            disk.read(offset, length)
        x = cm.exception
        self.assertLess(x.start, x.end)
        self.assertTrue(x.start < offset + length and offset < x.end, (x.start, x.end, offset))
        self.assertTrue(x.reason)
        before = len(disk.bad_reads)
        z = disk.read(offset, length, strict=False)
        self.assertEqual(len(z), min(length, disk.size - offset))
        self.assertTrue(disk.bad_reads and len(disk.bad_reads) >= min(before, 1))
        return x

    def assert_incomplete(self, disk):
        integ = disk.integrity()
        self.assertFalse(integ["complete"])
        self.assertTrue(integ["problems"])
        return integ

    def test_truncated_sparse(self):
        data = self.data()
        path, lay = self.mono("m.vmdk", data)
        size = os.path.getsize(path)
        cut = lay["overhead"] * SECTOR + 1000 * GB + 100          # inside the 1001st stored grain
        with open(path, "r+b") as f:
            f.truncate(cut)
        self.assertLess(cut, size)
        disk = self.open(path)
        integ = self.assert_incomplete(disk)
        self.assertFalse(integ["file_sizes_ok"])
        self.assertTrue(integ["unreadable_ranges"])
        first_bad = integ["unreadable_ranges"][0][0]
        self.assertEqual(integ["unreadable_ranges"][-1][1], disk.size)
        self.assertEqual(disk.read(0, first_bad), data[:first_bad])     # intact part is exact
        self.assert_bad(disk, first_bad, 10)
        self.assert_bad(disk, disk.size - 1, 1)
        self.assert_bad(disk, first_bad - 10, 50)
        z = disk.read(first_bad - 10, 50, strict=False)
        self.assertEqual(z, data[first_bad - 10:first_bad] + bytes(40))
        self.assertIn([first_bad, first_bad + 40], [[s, min(e, first_bad + 40)] for s, e in disk.bad_reads])
        self.assertEqual(sum(e - s for s, e in integ["unreadable_ranges"]), integ["unreadable_bytes"])

    def test_truncated_inside_metadata(self):
        data = self.data()
        path, lay = self.mono("m.vmdk", data)
        with open(path, "r+b") as f:
            f.truncate(lay["gd"] * SECTOR + 4)                    # primary directory and tables gone
        disk = self.open(path)
        integ = self.assert_incomplete(disk)
        self.assertFalse(integ["file_sizes_ok"])
        # the redundant directory and tables survive: they say which grains
        # held data (all now beyond the end of the file) and which were holes
        self.assertTrue(integ["used_redundant_gd"])
        holes = [[7 * GB, 10 * GB], [520 * GB, 521 * GB]]
        self.assertEqual(integ["unreadable_ranges"], _vmdk._subtract([[0, disk.size]], holes))
        self.assertEqual(integ["allocated_bytes"], 0)
        self.assert_bad(disk, 0, 512)
        self.assert_bad(disk, disk.size - 1, 1)
        self.assertEqual(disk.read(7 * GB, 3 * GB), bytes(3 * GB))
        disk.close()
        with open(path, "r+b") as f:
            f.truncate(lay["rgd"] * SECTOR + 4)                   # redundant copy gone as well
        disk = self.open(path)
        integ = self.assert_incomplete(disk)
        self.assertEqual(integ["unreadable_ranges"], [[0, disk.size]])
        self.assertEqual(integ["grain_tables_missing"], 3)
        self.assert_bad(disk, 7 * GB, 512)

    def test_grain_table_entry_past_eof(self):
        data = self.data()
        path, lay = self.mono("m.vmdk", data)
        g = 300
        for base in (lay["gt0"], lay["rgt0"]):
            patch(path, base * SECTOR + g * 4, struct.pack("<I", 0x7FFFFF00))
        disk = self.open(path)
        integ = self.assert_incomplete(disk)
        self.assertEqual(integ["unreadable_ranges"], [[g * GB, (g + 1) * GB]])
        self.assertFalse(integ["file_sizes_ok"])
        self.assert_bad(disk, g * GB + 5, 10)
        self.assertEqual(disk.read(0, g * GB), data[:g * GB])
        self.assertEqual(disk.read((g + 1) * GB, 10 ** 9), data[(g + 1) * GB:])

    def test_grain_table_pointer_past_eof(self):
        """One grain table location is out of bounds in both directories."""
        data = self.data()
        path, lay = self.mono("m.vmdk", data)
        for base in (lay["gd"], lay["rgd"]):
            patch(path, base * SECTOR + 4, struct.pack("<I", 0x7FFFFF00))     # table 1
        disk = self.open(path)
        integ = self.assert_incomplete(disk)
        self.assertEqual(integ["grain_tables_missing"], 1)
        self.assertEqual(integ["unreadable_ranges"], [[COV, 2 * COV]])
        self.assert_bad(disk, COV + 100)
        self.assertEqual(disk.read(0, COV), data[:COV])
        self.assertEqual(disk.read(2 * COV, COV), data[2 * COV:])

    def test_zeroed_primary_directory_uses_redundant(self):
        data = self.data()
        path, lay = self.mono("m.vmdk", data)
        patch(path, lay["gd"] * SECTOR, bytes(lay["gd_sec"] * SECTOR))
        disk = self.open(path)
        self.assertEqual(read_all(disk), data)
        integ = disk.integrity()
        self.assertTrue(integ["used_redundant_gd"])
        self.assertTrue(integ["complete"], integ["problems"])
        self.assertTrue(any("redundant" in w for w in integ["warnings"]))
        self.assertEqual(integ["grain_tables_missing"], 0)

    def test_one_primary_table_zeroed_uses_redundant(self):
        data = self.data()
        path, lay = self.mono("m.vmdk", data)
        patch(path, (lay["gt0"] + lay["gt_sec"]) * SECTOR, bytes(lay["gt_sec"] * SECTOR))
        disk = self.open(path)
        self.assertEqual(read_all(disk), data)
        integ = disk.integrity()
        self.assertTrue(integ["used_redundant_gd"])
        self.assertTrue(integ["complete"], integ["problems"])

    def test_both_directories_zeroed(self):
        data = self.data()
        path, lay = self.mono("m.vmdk", data)
        for base in (lay["gd"], lay["rgd"]):
            patch(path, base * SECTOR, bytes(lay["gd_sec"] * SECTOR))
        disk = self.open(path)
        integ = self.assert_incomplete(disk)
        self.assertEqual(integ["grain_tables_missing"], 3)
        self.assertEqual(integ["unreadable_ranges"], [[0, disk.size]])
        self.assert_bad(disk, 4096, 100)

    def test_conflicting_grain_tables(self):
        data = self.data()
        path, lay = self.mono("m.vmdk", data)
        patch(path, lay["rgt0"] * SECTOR + 11 * 4, struct.pack("<I", lay["entries"][12]))
        disk = self.open(path)
        integ = self.assert_incomplete(disk)
        self.assertEqual(integ["unreadable_ranges"], [[11 * GB, 12 * GB]])
        self.assert_bad(disk, 11 * GB)

    def test_lost_trailing_grain_tables(self):
        """Grain data is in the file but the last grain tables are empty in
        both copies (interrupted export): must not read as zeros."""
        data = self.data()
        path, lay = self.mono("m.vmdk", data)
        for base in (lay["gt0"], lay["rgt0"]):
            patch(path, (base + lay["gt_sec"]) * SECTOR, bytes(2 * lay["gt_sec"] * SECTOR))
        disk = self.open(path)
        integ = self.assert_incomplete(disk)
        self.assertEqual(integ["grain_tables_total"], 3)
        self.assertEqual(integ["grain_tables_missing"], 2)
        self.assertEqual(integ["orphan_grains"], 2 * GTES - 1)        # grain 520 is a real hole
        self.assertEqual(integ["unreadable_ranges"], [[COV, 3 * COV]])
        self.assertTrue(integ["file_sizes_ok"])
        self.assert_bad(disk, COV, 1)
        self.assert_bad(disk, 3 * COV - 1, 1)
        self.assert_bad(disk, COV - 100, 200)
        self.assertEqual(disk.read(0, COV), data[:COV])
        self.assertEqual(disk.read(7 * GB, 3 * GB), bytes(3 * GB))     # genuine hole before the damage

    def test_lost_tables_in_middle_non_sequential(self):
        data = self.data()
        n = -(-len(data) // GB)
        alloc = [g for g in range(n) if data[g * GB:(g + 1) * GB].strip(b"\0")]
        path, lay = self.mono("m.vmdk", data, order=alloc[::-1])
        for base in (lay["gt0"], lay["rgt0"]):
            patch(path, (base + lay["gt_sec"]) * SECTOR, bytes(lay["gt_sec"] * SECTOR))
        disk = self.open(path)
        integ = self.assert_incomplete(disk)
        self.assertEqual(integ["grain_tables_missing"], 1)
        self.assertEqual(integ["unreadable_ranges"], [[COV, 2 * COV]])
        self.assert_bad(disk, COV + 5)
        self.assertEqual(disk.read(2 * COV, COV), data[2 * COV:])

    def test_missing_extent_file(self):
        data = self.data()
        per = 4 * 1024 * 1024
        lines = []
        for i in range(0, len(data), per):
            name = "s-s%03d.vmdk" % (i // per + 1)
            write(self.p(name), build_sparse(data[i:i + per])[0])
            lines.append('RW %d SPARSE "%s"' % (per // SECTOR, name))
        path = write(self.p("s.vmdk"), descriptor("twoGbMaxExtentSparse", lines))
        os.unlink(self.p("s-s002.vmdk"))
        disk = self.open(path)                                       # opening does not raise
        integ = self.assert_incomplete(disk)
        self.assertEqual(integ["missing_files"], [os.path.abspath(self.p("s-s002.vmdk"))])
        self.assertEqual(integ["unreadable_ranges"], [[per, 2 * per]])
        self.assertFalse(disk.info["extents"][1]["exists"])
        self.assertIn(os.path.abspath(self.p("s-s002.vmdk")), find_disk_files(path))
        self.assert_bad(disk, per + 1, 10)
        self.assert_bad(disk, per - 1, 2)
        self.assertEqual(disk.read(0, per), data[:per])
        self.assertEqual(disk.read(2 * per, per), data[2 * per:])

    def test_missing_flat_extent_and_truncated_flat(self):
        data = self.data()
        path = flat_disk(self.d, "f", data)
        with open(self.p("f-flat.vmdk"), "r+b") as f:
            f.truncate(len(data) - 5000)
        disk = self.open(path)
        integ = self.assert_incomplete(disk)
        self.assertFalse(integ["file_sizes_ok"])
        self.assertEqual(integ["unreadable_ranges"], [[len(data) - 5000, len(data)]])
        self.assert_bad(disk, len(data) - 1)
        self.assertEqual(disk.read(0, len(data) - 5000), data[:-5000])
        disk.close()
        os.unlink(self.p("f-flat.vmdk"))
        disk = self.open(path)
        integ = self.assert_incomplete(disk)
        self.assertEqual(len(integ["missing_files"]), 1)
        self.assertEqual(integ["unreadable_ranges"], [[0, len(data)]])
        self.assert_bad(disk, 0, 512)

    def test_missing_parent(self):
        base = self.data()
        d1 = pattern(len(base), "delta")
        self.mono("base.vmdk", base, cid="aaaaaaaa")
        top, _lay = self.mono("snap.vmdk", d1, cid="bbbbbbbb", parent_cid="aaaaaaaa", parent="base.vmdk",
                              allocate={2, 3, 600})
        os.unlink(self.p("base.vmdk"))
        disk = self.open(top)
        integ = self.assert_incomplete(disk)
        self.assertEqual(integ["missing_files"], [os.path.abspath(self.p("base.vmdk"))])
        self.assertEqual(integ["unreadable_ranges"],
                         [[0, 2 * GB], [4 * GB, 600 * GB], [601 * GB, len(base)]])
        self.assertEqual(disk.read(2 * GB, 2 * GB), d1[2 * GB:4 * GB])      # stored in the snapshot
        self.assert_bad(disk, 0, 512)
        self.assert_bad(disk, 3 * GB, 2 * GB)
        self.assertIn(os.path.abspath(self.p("base.vmdk")), find_disk_files(top))

    def test_parent_cid_mismatch(self):
        base = self.data()
        self.mono("base.vmdk", base, cid="aaaaaaaa")
        top, _lay = self.mono("snap.vmdk", pattern(len(base), "d"), cid="bbbbbbbb", parent_cid="deadbeef",
                              parent="base.vmdk", allocate={1})
        integ = self.assert_incomplete(self.open(top))
        self.assertTrue(any("CID" in p for p in integ["problems"]))

    def test_damaged_parent_shows_through(self):
        base = self.data()
        bpath, lay = self.mono("base.vmdk", base, cid="aaaaaaaa")
        for b in (lay["gt0"], lay["rgt0"]):
            patch(bpath, b * SECTOR + 50 * 4, struct.pack("<I", 0x7FFFFF00))
            patch(bpath, b * SECTOR + 51 * 4, struct.pack("<I", 0x7FFFFF00))
        d1 = pattern(len(base), "d")
        top, _lay = self.mono("snap.vmdk", d1, cid="bbbbbbbb", parent_cid="aaaaaaaa", parent="base.vmdk",
                              allocate={51})
        disk = self.open(top)
        integ = self.assert_incomplete(disk)
        self.assertEqual(integ["unreadable_ranges"], [[50 * GB, 51 * GB]])   # 51 is covered by the snapshot
        self.assertEqual(disk.read(51 * GB, GB), d1[51 * GB:52 * GB])
        self.assert_bad(disk, 50 * GB)

    def test_stream_truncated(self):
        data = self.data()
        desc = descriptor("streamOptimized", ['RDONLY %d SPARSE "so.vmdk"' % (len(data) // SECTOR)])
        blob, first_gt = build_stream(data, desc)
        path = write(self.p("so.vmdk"), blob[:len(blob) - 3 * SECTOR - 100])   # footer lost
        disk = self.open(path)
        integ = self.assert_incomplete(disk)
        self.assertFalse(integ["file_sizes_ok"])
        self.assertTrue(any("footer" in p for p in integ["problems"]))
        # every grain was received; nothing can be proven about the end of the disk only if grains are missing
        self.assertEqual(integ["unreadable_ranges"], [])
        self.assertEqual(read_all(disk), data)
        disk.close()
        # cut in the middle of the grain stream: later data was never received
        cut = first_gt // 2
        path = write(self.p("so2.vmdk"), blob[:cut])
        disk = self.open(path)
        integ = self.assert_incomplete(disk)
        self.assertEqual(len(integ["unreadable_ranges"]), 1)
        start, end = integ["unreadable_ranges"][0]
        self.assertEqual(end, disk.size)
        self.assertTrue(0 < start < COV)
        self.assertEqual(start % GB, 0)
        self.assertEqual(disk.read(0, start), data[:start])
        self.assert_bad(disk, start, 10)
        self.assert_bad(disk, disk.size - 1, 1)

    def test_stream_corrupt_grain(self):
        data = self.data()
        desc = descriptor("streamOptimized", ['RDONLY %d SPARSE "so.vmdk"' % (len(data) // SECTOR)])
        blob, _first = build_stream(data, desc)
        path = write(self.p("so.vmdk"), blob)
        disk = self.open(path)
        sector = disk.layers[0].extents[0]
        sector.load()
        pos = sector.gte[3] * SECTOR
        disk.close()
        patch(path, pos + 12, b"\xff" * 64)                           # break the compressed data of grain 3
        disk = self.open(path)
        self.assert_bad(disk, 3 * GB + 1, 5)
        self.assertEqual(disk.read(0, 3 * GB), data[:3 * GB])
        self.assertEqual(disk.read(4 * GB, GB), data[4 * GB:5 * GB])

    def test_bad_sparse_header(self):
        data = self.data()
        per = 4 * 1024 * 1024
        lines = []
        for i in range(0, len(data), per):
            name = "s-s%03d.vmdk" % (i // per + 1)
            write(self.p(name), build_sparse(data[i:i + per])[0])
            lines.append('RW %d SPARSE "%s"' % (per // SECTOR, name))
        path = write(self.p("s.vmdk"), descriptor("twoGbMaxExtentSparse", lines))
        patch(self.p("s-s003.vmdk"), 0, bytes(SECTOR))                # header wiped
        disk = self.open(path)
        integ = self.assert_incomplete(disk)
        self.assertEqual(integ["unreadable_ranges"], [[2 * per, 3 * per]])
        self.assert_bad(disk, 2 * per + 9)
        # text-mode transfer damage is reported
        patch(self.p("s-s001.vmdk"), 73, b"\n \n\n")
        d2 = self.open(path)
        self.assertTrue(any("newline" in p for p in d2.integrity()["problems"]))


# --------------------------------------------------------------------------- _volumes

def mbr_entry(typ: int, start: int, count: int, boot: bool = False) -> bytes:
    return struct.pack("<B3sB3sII", 0x80 if boot else 0, b"\xfe\xff\xff", typ, b"\xfe\xff\xff", start, count)


def mbr_sector(entries: list) -> bytes:
    b = bytearray(SECTOR)
    for i, e in enumerate(entries):
        b[446 + i * 16:462 + i * 16] = e
    b[510:512] = b"\x55\xaa"
    return bytes(b)


def put(img: bytearray, offset: int, data: bytes) -> None:
    img[offset:offset + len(data)] = data


def sig_ext(img: bytearray, off: int, kind: str = "ext4") -> None:
    sb = bytearray(1024)
    sb[56:58] = b"\x53\xef"
    compat = 0x4 if kind in ("ext3", "ext4") else 0
    incompat = 0x2 | (0x40 if kind == "ext4" else 0)
    sb[92:104] = struct.pack("<III", compat, incompat, 0x1)
    sb[104:120] = bytes(range(16))
    put(img, off + 1024, bytes(sb))


def sig_ntfs(img: bytearray, off: int) -> None:
    put(img, off, b"\xeb\x52\x90NTFS    ")
    put(img, off + 510, b"\x55\xaa")


def sig_xfs(img, off):
    put(img, off, b"XFSB" + struct.pack(">I", 4096))


def sig_btrfs(img, off):
    put(img, off + 0x10040, b"_BHRfS_M")


def sig_luks(img, off, ver=2):
    put(img, off, b"LUKS\xba\xbe" + struct.pack(">H", ver))


def sig_bitlocker(img, off):
    put(img, off, b"\xeb\x58\x90-FVE-FS-")
    put(img, off + 510, b"\x55\xaa")


def sig_swap(img, off, page=4096):
    put(img, off + page - 10, b"SWAPSPACE2")


def sig_fat(img, off):
    b = bytearray(SECTOR)
    b[0:3] = b"\xeb\x3c\x90"
    b[3:11] = b"MSDOS5.0"
    b[11:13] = struct.pack("<H", 512)
    b[13] = 4
    b[16] = 2
    b[54:62] = b"FAT16   "
    b[510:512] = b"\x55\xaa"
    put(img, off, bytes(b))


def guid_bytes(text: str) -> bytes:
    h = text.replace("-", "")
    return struct.pack("<IHH", int(h[0:8], 16), int(h[8:12], 16), int(h[12:16], 16)) + bytes.fromhex(h[16:])


def build_gpt(img: bytearray, parts: list) -> None:
    """parts: [(type_guid, start_lba, sectors, name)]. Writes protective MBR,
    primary header + entries, backup entries + header."""
    total = len(img) // SECTOR
    ents = bytearray(128 * 128)
    for i, (tg, start, count, name) in enumerate(parts):
        e = guid_bytes(tg) + bytes([i + 1]) * 16 + struct.pack("<QQQ", start, start + count - 1, 0) + \
            name.encode("utf-16-le")
        ents[i * 128:i * 128 + len(e)] = e
    ecrc = zlib.crc32(bytes(ents)) & 0xFFFFFFFF

    def hdr(my, alt, elba):
        h = bytearray(92)
        h[0:8] = b"EFI PART"
        h[8:12] = struct.pack("<I", 0x10000)
        h[12:16] = struct.pack("<I", 92)
        h[24:56] = struct.pack("<QQQQ", my, alt, 34, total - 34)
        h[56:72] = bytes(range(16, 32))
        h[72:92] = struct.pack("<QIII", elba, 128, 128, ecrc)
        h[16:20] = struct.pack("<I", zlib.crc32(bytes(h)) & 0xFFFFFFFF)
        return bytes(h)

    put(img, 0, mbr_sector([mbr_entry(0xEE, 1, min(total - 1, 0xFFFFFFFF))]))
    put(img, SECTOR, hdr(1, total - 1, 2))
    put(img, 2 * SECTOR, bytes(ents))
    put(img, (total - 33) * SECTOR, bytes(ents))
    put(img, (total - 1) * SECTOR, hdr(total - 1, 1, total - 33))


LINUX_FS = "0fc63daf-8483-4772-8e79-3d69d8477de4"
MS_DATA = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"
LINUX_SWAP = "0657fd6d-a4ab-43c4-84e5-0933c84b4f4f"
LINUX_LVM = "e6d6d379-f507-44c2-a23c-238f2a3df928"

PV_A = "AAAAAAaaaaAAAAaaaaAAAAaaaaAAAAAA"
PV_B = "BBBBBBbbbbBBBBbbbbBBBBbbbbBBBBBB"
ES = 128                                          # LVM extent size in sectors (64 KiB)
PE_START = 2048                                   # sectors


def dash(u: str) -> str:
    return "-".join((u[0:6], u[6:10], u[10:14], u[14:18], u[18:22], u[22:26], u[26:32]))


def lvm_text(seqno: int, pe_a: int, pe_b: int, extra_lv: str = "") -> str:
    return """vgdata {
id = "VGVGVG-vgvg-VGVG-vgvg-VGVG-vgvg-VGVGVG"
seqno = %d
format = "lvm2"			# informational
status = ["RESIZEABLE", "READ", "WRITE"]
flags = []
extent_size = %d
max_lv = 0
max_pv = 0
metadata_copies = 0

physical_volumes {

pv0 {
id = "%s"
device = "/dev/sdb1"	# Hint only

status = ["ALLOCATABLE"]
flags = []
dev_size = 100000
pe_start = %d
pe_count = %d
}

pv1 {
id = "%s"
device = "/dev/sdc"

status = ["ALLOCATABLE"]
pe_start = %d
pe_count = %d
}
}

logical_volumes {

lvhome {
id = "LVLVLV-home-LVLV-lvlv-LVLV-lvlv-LVLVLV"
status = ["READ", "WRITE", "VISIBLE"]
flags = []
segment_count = 2

segment1 {
start_extent = 0
extent_count = 16	# 1024 Kilobytes

type = "striped"
stripe_count = 1	# linear

stripes = [
"pv1", 4
]
}
segment2 {
start_extent = 16
extent_count = 8

type = "striped"
stripe_count = 1

stripes = [
"pv0", 0
]
}
}

lvsmall {
id = "LVLVLV-smal-LVLV-lvlv-LVLV-lvlv-LVLVLV"
status = ["READ", "WRITE", "VISIBLE"]
segment_count = 1

segment1 {
start_extent = 0
extent_count = 4
type = "striped"
stripe_count = 1
stripes = ["pv0", 10]
}
}
%s
}
}
# Generated by LVM2
contents = "Text Format Volume Group"
version = 1
description = ""
creation_host = "host"
creation_time = 1700000000
""" % (seqno, ES, dash(PV_A), PE_START, pe_a, dash(PV_B), PE_START, pe_b, extra_lv)


def put_pv(img: bytearray, off: int, uuid: str, size: int, text: str, wrap: bool = False) -> None:
    """LVM2 label in sector 1, metadata area at 4096, text metadata inside."""
    mda_off, mda_size = 4096, PE_START * SECTOR - 4096
    lab = bytearray(SECTOR)
    lab[0:8] = b"LABELONE"
    lab[8:16] = struct.pack("<Q", 1)
    lab[20:24] = struct.pack("<I", 32)
    lab[24:32] = b"LVM2 001"
    pvh = uuid.encode() + struct.pack("<Q", size) + struct.pack("<QQ", PE_START * SECTOR, 0) + bytes(16) + \
        struct.pack("<QQ", mda_off, mda_size) + bytes(16)
    lab[32:32 + len(pvh)] = pvh
    put(img, off + SECTOR, bytes(lab))
    raw = text.encode() + b"\0"
    ro = mda_size - 300 if wrap else SECTOR
    mh = bytearray(SECTOR)
    mh[4:20] = b" LVM2 x[5A%r0N*>"
    mh[20:24] = struct.pack("<I", 1)
    mh[24:40] = struct.pack("<QQ", mda_off, mda_size)
    mh[40:64] = struct.pack("<QQII", ro, len(raw), 0, 0)
    put(img, off + mda_off, bytes(mh))
    if wrap:
        put(img, off + mda_off + ro, raw[:300])
        put(img, off + mda_off + SECTOR, raw[300:])
    else:
        put(img, off + mda_off + ro, raw)


class TestVolumes(TempCase):
    def disk(self, name: str, img: bytes):
        return self.open(flat_disk(self.d, name, bytes(img)))

    def by_id(self, vols):
        return {v.id: v for v in vols}

    def test_mbr_with_extended(self):
        size = 12 * 1024 * 1024
        img = bytearray(pattern(size, "mbr"))
        put(img, 0, mbr_sector([mbr_entry(0x83, 64, 2048, True), mbr_entry(0x05, 4096, 8192),
                                mbr_entry(0x8E, 16384, 2048), mbr_entry(0, 0, 0)]))
        put(img, 4096 * SECTOR, mbr_sector([mbr_entry(0x07, 64, 1024), mbr_entry(0x05, 2048, 2048)]))
        put(img, 6144 * SECTOR, mbr_sector([mbr_entry(0x82, 64, 1024), mbr_entry(0x05, 4096, 2048)]))
        put(img, 8192 * SECTOR, mbr_sector([mbr_entry(0x83, 64, 512)]))
        for off in (64, 4160, 6208, 8256, 16384):
            put(img, off * SECTOR, bytes(0x11000))
        sig_ext(img, 64 * SECTOR, "ext4")
        sig_ntfs(img, 4160 * SECTOR)
        sig_swap(img, 6208 * SECTOR)
        sig_ext(img, 8256 * SECTOR, "ext3")
        img = bytes(img)
        vols = _volumes.scan([self.disk("m", img)])
        v = self.by_id(vols)
        self.assertEqual([x.id for x in vols if x.kind != "gap"], ["d1p1", "d1p5", "d1p6", "d1p7", "d1p3"])
        self.assertEqual((v["d1p1"].fstype, v["d1p1"].supported, v["d1p1"].size), ("ext4", True, 2048 * SECTOR))
        self.assertEqual((v["d1p5"].fstype, v["d1p5"].supported), ("ntfs", True))
        self.assertEqual((v["d1p6"].fstype, v["d1p6"].supported), ("swap", False))
        self.assertEqual((v["d1p7"].fstype, v["d1p7"].supported), ("ext3", True))
        self.assertEqual(v["d1p3"].fstype, "unknown")
        self.assertEqual(v["d1p1"].meta["type"], "0x83")
        self.assertTrue(v["d1p1"].meta["bootable"])
        self.assertTrue(v["d1p5"].meta["logical"])
        self.assertEqual(v["d1p5"].backing, [{"disk_index": 1, "disk_path": vols[0].backing[0]["disk_path"],
                                              "offset": 4160 * SECTOR, "length": 1024 * SECTOR}])
        self.assertEqual(v["d1p5"].read(0, 10 ** 9), img[4160 * SECTOR:5184 * SECTOR])
        self.assertEqual(v["d1p7"].read(100, 5000), img[8256 * SECTOR + 100:8256 * SECTOR + 5100])
        self.assertEqual(v["d1p3"].read(v["d1p3"].size - 10, 100), img[18432 * SECTOR - 10:18432 * SECTOR])
        gaps = [x for x in vols if x.kind == "gap"]
        self.assertEqual(gaps[0].id, "d1gap0")
        self.assertEqual((gaps[0].backing[0]["offset"], gaps[0].size), (0, 64 * SECTOR))
        self.assertEqual(gaps[-1].backing[0]["offset"] + gaps[-1].size, size)
        self.assertEqual(gaps[-1].read(0, 4096), img[18432 * SECTOR:18432 * SECTOR + 4096])
        covered = sorted((x.backing[0]["offset"], x.backing[0]["offset"] + x.size) for x in vols)
        self.assertEqual(covered[0][0], 0)
        for a, b in zip(covered, covered[1:]):
            self.assertEqual(a[1], b[0])                          # volumes + gaps tile the disk
        self.assertEqual(covered[-1][1], size)
        self.assertEqual(len({x.id for x in vols}), len(vols))
        self.assertEqual(set(v["d1p1"].to_dict()), {"id", "kind", "fstype", "size", "supported", "notes",
                                                    "backing", "meta"})

    def gpt_image(self):
        size = 16 * 1024 * 1024
        img = bytearray(size)
        mib = 2048
        parts = [(LINUX_FS, 1 * mib, mib, "xfs"), (LINUX_FS, 2 * mib, mib, "btrfs"),
                 (LINUX_FS, 3 * mib, mib, "luks"), (MS_DATA, 4 * mib, mib, "bitlocker"),
                 (LINUX_SWAP, 5 * mib, mib, "swap"), (MS_DATA, 6 * mib, mib, "ntfs"),
                 (LINUX_FS, 7 * mib, mib, "ext2"), (MS_DATA, 8 * mib, mib, "fat"),
                 (LINUX_FS, 9 * mib, mib, "empty")]
        build_gpt(img, parts)
        m = 1024 * 1024
        sig_xfs(img, 1 * m)
        sig_btrfs(img, 2 * m)
        sig_luks(img, 3 * m)
        sig_bitlocker(img, 4 * m)
        sig_swap(img, 5 * m)
        sig_ntfs(img, 6 * m)
        sig_ext(img, 7 * m, "ext2")
        sig_fat(img, 8 * m)
        return img

    EXPECT = [("d1p1", "xfs"), ("d1p2", "btrfs"), ("d1p3", "luks"), ("d1p4", "bitlocker"), ("d1p5", "swap"),
              ("d1p6", "ntfs"), ("d1p7", "ext2"), ("d1p8", "fat"), ("d1p9", "unknown")]

    def test_gpt_and_signatures(self):
        img = self.gpt_image()
        vols = _volumes.scan([self.disk("g", img)])
        parts = [x for x in vols if x.kind == "partition"]
        self.assertEqual([(x.id, x.fstype) for x in parts], self.EXPECT)
        for x in parts:
            self.assertEqual(x.supported, x.fstype in ("ntfs", "ext2"), x.id)
            self.assertEqual(x.size, 1024 * 1024)
            self.assertTrue(x.meta["gpt_verified"])
            self.assertFalse(x.meta["gpt_backup_used"])
            if x.fstype in ("xfs", "btrfs", "luks", "bitlocker", "fat"):
                self.assertTrue(x.notes, x.id)                    # says why it is not readable
        self.assertEqual(parts[0].meta["type_guid"], LINUX_FS)
        self.assertEqual(parts[0].meta["name"], "xfs")
        self.assertEqual(parts[4].meta["type_name"], "Linux swap")
        gaps = [x for x in vols if x.kind == "gap"]
        self.assertEqual([g.id for g in gaps], ["d1gap0", "d1gap1"])
        self.assertEqual(gaps[1].backing[0]["offset"], 10 * 1024 * 1024)

    def test_gpt_corrupt_primary_header(self):
        img = self.gpt_image()
        img[SECTOR + 40] ^= 0xFF                                   # primary header no longer matches its CRC
        vols = _volumes.scan([self.disk("g", img)])
        parts = [x for x in vols if x.kind == "partition"]
        self.assertEqual([(x.id, x.fstype) for x in parts], self.EXPECT)
        self.assertTrue(all(x.meta["gpt_backup_used"] and x.meta["gpt_verified"] for x in parts))
        self.assertTrue(any("backup GPT" in n for x in vols for n in x.notes))
        # primary wiped entirely (header and entries) -> still the backup
        img = self.gpt_image()
        put(img, SECTOR, bytes(33 * SECTOR))
        vols = _volumes.scan([self.disk("g2", img)])
        self.assertEqual([(x.id, x.fstype) for x in vols if x.kind == "partition"], self.EXPECT)
        # both copies fail their CRC -> used, but flagged unverified
        img = self.gpt_image()
        img[SECTOR + 40] ^= 0xFF
        img[len(img) - SECTOR + 40] ^= 0xFF
        vols = _volumes.scan([self.disk("g3", img)])
        parts = [x for x in vols if x.kind == "partition"]
        self.assertEqual(len(parts), 9)
        self.assertFalse(any(x.meta["gpt_verified"] for x in parts))
        self.assertTrue(any("UNVERIFIED" in n for x in vols for n in x.notes))

    def test_whole_disk_filesystems(self):
        for name, fn, fs, sup in (("n", sig_ntfs, "ntfs", True), ("e", sig_ext, "ext4", True),
                                  ("x", sig_xfs, "xfs", False), ("l", sig_luks, "luks", False),
                                  ("b", sig_bitlocker, "bitlocker", False), ("s", sig_swap, "swap", False),
                                  ("t", sig_btrfs, "btrfs", False)):
            img = bytearray(2 * 1024 * 1024)
            fn(img, 0)
            vols = _volumes.scan([self.disk(name, img)])
            self.assertEqual([(v.id, v.kind, v.fstype, v.supported) for v in vols], [("d1", "whole-disk", fs, sup)])
        vols = _volumes.scan([self.disk("z", bytearray(2 * 1024 * 1024))])
        self.assertEqual([(v.id, v.kind, v.fstype, v.supported) for v in vols], [("d1", "whole-disk", "unknown", False)])
        self.assertTrue(vols[0].notes)

    def test_filesystem_without_table_entry(self):
        size = 8 * 1024 * 1024
        img = bytearray(size)
        put(img, 0, mbr_sector([]))                                # boot sector, empty partition table
        m = 1024 * 1024
        sig_ntfs(img, m)
        put(img, m + 11, struct.pack("<H", 512))
        put(img, m + 0x28, struct.pack("<Q", 4 * 2048 - 1))        # NTFS total sectors
        img = bytes(img)
        vols = _volumes.scan([self.disk("lost", img)])
        self.assertEqual([(v.id, v.kind, v.fstype, v.supported) for v in vols],
                         [("d1", "whole-disk", "unknown", False), ("d1lost0", "partition", "ntfs", True),
                          ("d1gap0", "gap", "unknown", False), ("d1gap1", "gap", "unknown", False)])
        # the found filesystem and the gaps around it cover every byte of the disk
        self.assertEqual([(v.backing[0]["offset"], v.size) for v in vols[1:]], [(m, 4 * m), (0, m), (5 * m, 3 * m)])
        self.assertEqual(vols[2].read(0, 512), img[:512])
        self.assertTrue(any("d1lost0" in n for n in vols[0].notes))
        self.assertEqual((vols[1].backing[0]["offset"], vols[1].size), (m, 4 * m))
        self.assertTrue(vols[1].meta["recovered"])
        self.assertEqual(vols[1].read(0, 4096), img[m:m + 4096])

    def test_detect_fs_direct(self):
        def mk(fn, *a):
            img = bytearray(0x11000)
            fn(img, 0, *a)
            return _volumes.detect_fs(bytes(img))[0]
        self.assertEqual(mk(sig_ext, "ext2"), "ext2")
        self.assertEqual(mk(sig_ext, "ext3"), "ext3")
        self.assertEqual(mk(sig_ext, "ext4"), "ext4")
        self.assertEqual(mk(sig_swap, 65536), "swap")
        self.assertEqual(mk(sig_luks, 1), "luks")
        self.assertEqual(_volumes.detect_fs(bytes(0x11000))[0], "unknown")
        self.assertEqual(_volumes.detect_fs(b"")[0], "unknown")
        img = bytearray(0x11000)
        put(img, 0, b"HM\x01\x00")
        fs, notes, _m = _volumes.detect_fs(bytes(img))
        self.assertEqual(fs, "unknown")
        self.assertTrue(any("LVM1" in n for n in notes))

    def lvm_disks(self, seq_a=7, seq_b=7, extra_lv="", wrap=False):
        # disk A: MBR, partition 1 (type 8e) is pv0. disk B: whole-disk pv1.
        size_a = 4 * 1024 * 1024
        a = bytearray(pattern(size_a, "pvA"))
        put(a, 0, mbr_sector([mbr_entry(0x8E, 2048, size_a // SECTOR - 2048)]))
        part_off = 2048 * SECTOR
        put(a, part_off, bytes(PE_START * SECTOR))
        put_pv(a, part_off, PV_A, size_a - part_off, lvm_text(seq_a, 16, 28, extra_lv), wrap)
        size_b = 3 * 1024 * 1024
        b = bytearray(pattern(size_b, "pvB"))
        put(b, 0, bytes(PE_START * SECTOR))
        put_pv(b, 0, PV_B, size_b, lvm_text(seq_b, 16, 28, extra_lv))
        eb = ES * SECTOR
        b_data = PE_START * SECTOR
        sig_ext(b, b_data + 4 * eb, "ext3")                         # start of lvhome
        a_data = part_off + PE_START * SECTOR
        put(a, a_data + 10 * eb, bytes(8192))
        sig_xfs(a, a_data + 10 * eb)                                # start of lvsmall
        a, b = bytes(a), bytes(b)
        home = b[b_data + 4 * eb:b_data + 20 * eb] + a[a_data:a_data + 8 * eb]
        small = a[a_data + 10 * eb:a_data + 14 * eb]
        return a, b, home, small

    def test_lvm_linear_across_two_pvs_reversed_order(self):
        a, b, home, small = self.lvm_disks(wrap=True)
        da, db = self.disk("a", a), self.disk("b", b)
        vols = _volumes.scan([db, da])                              # pv1 first, pv0 second
        v = self.by_id(vols)
        self.assertEqual((v["d1"].kind, v["d1"].fstype), ("lvm-pv", "lvm2-pv"))
        self.assertEqual((v["d2p1"].kind, v["d2p1"].fstype), ("lvm-pv", "lvm2-pv"))
        self.assertEqual(v["d1"].meta["pv_uuid"], dash(PV_B))
        self.assertEqual(v["d2p1"].meta["pv_uuid"], dash(PV_A))
        self.assertEqual(v["d2p1"].meta["vg_seqno"], 7)
        self.assertEqual(v["d2p1"].meta["vg_name"], "vgdata")
        lv = v["lvm:vgdata/lvhome"]
        self.assertEqual((lv.kind, lv.fstype, lv.supported, lv.size), ("lvm-lv", "ext3", True, len(home)))
        self.assertEqual([(x["disk_index"], x["length"]) for x in lv.backing],
                         [(1, 16 * ES * SECTOR), (2, 8 * ES * SECTOR)])
        self.assertEqual(lv.backing[0]["offset"], PE_START * SECTOR + 4 * ES * SECTOR)
        self.assertEqual(lv.backing[1]["offset"], 2048 * SECTOR + PE_START * SECTOR)
        self.assertEqual(lv.backing[0]["disk_path"], db.path)
        self.assertEqual(lv.read(0, 10 ** 9), home)
        edge = 16 * ES * SECTOR
        self.assertEqual(lv.read(edge - 777, 5000), home[edge - 777:edge + 4223])   # crosses the PV boundary
        self.assertEqual(lv.meta["vg_seqno"], 7)
        self.assertEqual(lv.meta["segments"][0]["pv_uuid"], dash(PV_B))
        sm = v["lvm:vgdata/lvsmall"]
        self.assertEqual((sm.fstype, sm.supported), ("xfs", False))
        self.assertEqual(sm.read(0, 10 ** 9), small)
        # same result whatever the order of the disks
        vols2 = self.by_id(_volumes.scan([da, db]))
        self.assertEqual(vols2["lvm:vgdata/lvhome"].read(0, 10 ** 9), home)
        self.assertEqual([x["disk_index"] for x in vols2["lvm:vgdata/lvhome"].backing], [2, 1])

    def test_lvm_missing_pv(self):
        a, _b, home, small = self.lvm_disks()
        vols = _volumes.scan([self.disk("a", a)])                   # pv1 not given
        v = self.by_id(vols)
        lv = v["lvm:vgdata/lvhome"]
        self.assertFalse(lv.supported)
        self.assertTrue(any(dash(PV_B) in n for n in lv.notes), lv.notes)
        self.assertEqual(lv.size, len(home))
        self.assertEqual(lv.backing[0]["disk_index"], None)
        self.assertEqual(lv.backing[0]["missing_pv"], dash(PV_B))
        self.assertEqual(lv.meta["unreadable_bytes"], 16 * ES * SECTOR)
        with self.assertRaises(UnreadableRange) as cm:
            lv.read(0, 4096)
        self.assertEqual((cm.exception.start, cm.exception.end), (0, 4096))
        edge = 16 * ES * SECTOR
        with self.assertRaises(UnreadableRange):
            lv.read(edge - 1, 2)
        self.assertEqual(lv.read(edge, 10 ** 9), home[edge:])       # the part on the present PV
        z = lv.read(edge - 100, 200, strict=False)
        self.assertEqual(z, bytes(100) + home[edge:edge + 100])
        self.assertEqual(lv.bad_reads, [[edge - 100, edge]])
        sm = v["lvm:vgdata/lvsmall"]                                # fully mappable LV is still emitted
        self.assertEqual(sm.read(0, 10 ** 9), small)
        self.assertEqual(sm.fstype, "xfs")
        self.assertTrue(any("does not use them" in n for n in sm.notes))

    def test_lvm_seqno_mismatch_and_unsupported_segments(self):
        extra = """
lvstripe {
id = "LVLVLV-strp-LVLV-lvlv-LVLV-lvlv-LVLVLV"
status = ["READ", "WRITE", "VISIBLE"]
segment_count = 1
segment1 {
start_extent = 0
extent_count = 4
type = "striped"
stripe_count = 2
stripe_size = 128
stripes = ["pv0", 20, "pv1", 20]
}
}
lvthin {
id = "LVLVLV-thin-LVLV-lvlv-LVLV-lvlv-LVLVLV"
status = ["READ", "WRITE", "VISIBLE"]
segment_count = 1
segment1 {
start_extent = 0
extent_count = 4
type = "thin"
thin_pool = "pool0"
transaction_id = 3
device_id = 1
}
}
"""
        a, b, home, _small = self.lvm_disks(seq_a=9, seq_b=7, extra_lv=extra)
        v = self.by_id(_volumes.scan([self.disk("a", a), self.disk("b", b)]))
        self.assertEqual(v["d1p1"].meta["vg_seqno"], 9)
        self.assertEqual(v["d2"].meta["vg_seqno"], 7)
        lv = v["lvm:vgdata/lvhome"]
        self.assertEqual(lv.meta["vg_seqno"], 9)
        self.assertTrue(any("sequence numbers differ" in n for n in lv.notes))
        self.assertEqual(lv.read(0, 10 ** 9), home)
        for name, word in (("lvstripe", "striped x2"), ("lvthin", "thin")):
            x = v["lvm:vgdata/" + name]
            self.assertFalse(x.supported)
            self.assertTrue(any(word in n for n in x.notes), x.notes)
            with self.assertRaises(UnreadableRange):
                x.read(0, 512)

    def test_duplicate_pv(self):
        a, b, home, _small = self.lvm_disks()
        vols = _volumes.scan([self.disk("a", a), self.disk("b", b), self.disk("b2", b)])
        v = self.by_id(vols)
        self.assertTrue(any("duplicate" in n for n in v["d3"].notes))
        self.assertTrue(any("duplicate" in n for n in v["d2"].notes))
        self.assertEqual(v["lvm:vgdata/lvhome"].read(0, 10 ** 9), home)
        self.assertEqual(len([x for x in vols if x.kind == "lvm-lv"]), 2)

    def test_volume_on_damaged_disk(self):
        size = 12 * 1024 * 1024
        img = bytearray(pattern(size, "dd"))
        put(img, 0, mbr_sector([mbr_entry(0x83, 2048, 8192), mbr_entry(0x07, 10240, 14336)]))
        put(img, 2048 * SECTOR, bytes(0x11000))
        put(img, 10240 * SECTOR, bytes(0x11000))
        sig_ext(img, 2048 * SECTOR)
        sig_ntfs(img, 10240 * SECTOR)
        img = bytes(img)
        desc = descriptor("monolithicSparse", ['RW %d SPARSE "d.vmdk"' % (size // SECTOR)])
        blob, lay = build_sparse(img, desc)
        path = write(self.p("d.vmdk"), blob)
        for base in (lay["gt0"], lay["rgt0"]):
            patch(path, (base + 2 * lay["gt_sec"]) * SECTOR, bytes(lay["gt_sec"] * SECTOR))   # last table lost
        disk = self.open(path)
        self.assertFalse(disk.integrity()["complete"])
        v = self.by_id(_volumes.scan([disk]))
        self.assertNotIn("unreadable_bytes", v["d1p1"].meta)
        self.assertEqual(v["d1p1"].read(0, 10 ** 9), img[2048 * SECTOR:10240 * SECTOR])
        p2 = v["d1p2"]
        self.assertEqual(p2.fstype, "ntfs")
        self.assertEqual(p2.meta["unreadable_bytes"], size - 2 * COV)
        self.assertTrue(any("cannot be read" in n for n in p2.notes))
        lost = 2 * COV - 10240 * SECTOR                             # volume offset where the damage starts
        self.assertEqual(p2.read(0, lost), img[10240 * SECTOR:2 * COV])
        with self.assertRaises(UnreadableRange) as cm:
            p2.read(lost - 10, 100)
        self.assertEqual(cm.exception.start, lost)
        self.assertEqual(p2.read(lost - 10, 100, strict=False), img[2 * COV - 10:2 * COV] + bytes(90))
        self.assertEqual(p2.bad_reads, [[lost, lost + 90]])

    def test_partition_beyond_disk(self):
        size = 2 * 1024 * 1024
        img = bytearray(size)
        put(img, 0, mbr_sector([mbr_entry(0x83, 64, 100000), mbr_entry(0x83, 200000, 1000)]))
        v = self.by_id(_volumes.scan([self.disk("p", img)]))
        self.assertEqual(v["d1p1"].size, size - 64 * SECTOR)
        self.assertTrue(any("cut short" in n for n in v["d1p1"].notes))
        self.assertTrue(any("beyond the end" in n for n in v["d1p2"].notes))
        with self.assertRaises(UnreadableRange):
            v["d1p2"].read(0, 512)


class TestNoSideEffects(unittest.TestCase):
    def test_nothing_written_next_to_scripts(self):
        here = os.path.dirname(os.path.realpath(__file__))
        self.assertFalse(os.path.exists(os.path.join(here, "__pycache__")), "bytecode cache was written")
        self.assertTrue(sys.dont_write_bytecode)


if __name__ == "__main__":
    unittest.main(verbosity=1)
