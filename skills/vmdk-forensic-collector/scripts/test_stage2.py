"""Tests for extract.py and sweep.py.

Builds one small synthetic disk (MBR: NTFS, ext4 "/", ext2 "/var", swap, gaps) and a damaged
ext disk in a temp directory, writes case.json / volumes.json / listings the way the stage-1
scripts do, and runs the two scripts end to end. Nothing is written anywhere else.
Run:  python3 -I -B <skill-root>/scripts/test_stage2.py
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import contextlib
import gzip
import hashlib
import io
import shutil
import stat
import struct
import subprocess
import tempfile
import unittest

import _common
import _ext
import _layout
import _ntfs
import _vmdk
import _volumes
import extract
import sweep
import test_container as tc
import test_ext
import test_ntfs

SCRIPTS = os.path.dirname(os.path.realpath(__file__))
SECTOR = 512
MIB = 1 << 20
CL = test_ntfs.CL
RS = test_ntfs.RS
T = test_ext.T                                  # 2020-09-13T12:26:40Z
T_IN = T + 2 * 86400                            # inside the incident window used by the tests
WINDOW = (_common.utc_iso(T + 86400), _common.utc_iso(T + 3 * 86400))
FT_IN = (T_IN + 11644473600) * 10000000 + 1234567
FT_OLD = test_ntfs.T_CR
VSS_NAME = "{11111111-2222-3333-4444-555555555555}{3808876b-c176-4e48-b7ae-04046e6cc752}"
ALLOC_END = 640                                 # NTFS clusters below this are marked in use in $Bitmap
FREE_A, FREE_B = 900, 950                       # free clusters that hold planted text
HASH_HEX = hashlib.sha256(b"dropper").hexdigest()

TMP = None
DISK = None
BAD = None
IMG = None
NT = None
ROOT_F = None
VAR_F = None
BAD_F = None
LISTS = None
_counter = [0]


# --------------------------------------------------------------------------- images

def si_at(mtime: int, attrs: int = 0x20) -> bytes:
    return test_ntfs.resident(0x10, struct.pack("<QQQQIIII", FT_OLD, mtime, FT_OLD, FT_OLD, attrs, 0, 0, 0))


class NtImage(test_ntfs.Image):
    """The NTFS test volume plus a snapshot store, files inside the incident window, $Bitmap
    and planted text for the sweep."""

    def _build(self):
        t = test_ntfs
        super()._build()
        R = self.records
        R[46] = t.record(46, 1, 3, [t.si(6), t.fname(5, 5, "System Volume Information")])
        self.expect["vss"] = self.noise(CL + 77)
        R[47] = t.record(47, 1, 1, [t.si(6), t.fname(46, 1, VSS_NAME),
                                    t.nonresident(0x80, [(self.alloc(self.expect["vss"]), 2)], CL + 77)])
        self.expect["recent"] = b"changed during the incident\n"
        R[48] = t.record(48, 1, 1, [si_at(FT_IN), t.fname(17, 1, "recent.txt"), t.resident(0x80, self.expect["recent"])])
        self.expect["bigrecent"] = self.noise(3 * CL)
        R[49] = t.record(49, 1, 1, [si_at(FT_IN), t.fname(17, 1, "bigrecent.bin"),
                                    t.nonresident(0x80, [(self.alloc(self.expect["bigrecent"]), 3)], 3 * CL)])
        note = (b"\x01" * 1000 + b"connect EVILHOST-ALPHA now" + b"\x02" * 500 +
                "BadActor.Example".encode("utf-16-le") + b"\x03" * 300 + HASH_HEX.upper().encode() + b"\x04" * 100)
        self.expect["note"] = note
        R[50] = t.record(50, 1, 1, [t.si(), t.fname(17, 1, "note.bin"),
                                    t.nonresident(0x80, [(self.alloc(note), 1)], len(note))])
        # review round 1 fixtures: a file deleted inside the window, a junction, a file with a big named stream
        self.expect["delwin"] = b"deleted during the incident\n"
        R[52] = t.record(52, 2, 0, [si_at(FT_IN), t.fname(17, 1, "delwin.tmp"), t.resident(0x80, self.expect["delwin"])])
        sub = "\\??\\C:\\docs".encode("utf-16-le")
        junction = struct.pack("<IHHHHHH", 0xA0000003, 8 + len(sub) + 2, 0, 0, len(sub), len(sub) + 2, 0) + sub + b"\0\0"
        R[53] = t.record(53, 1, 3, [t.si(0x410), t.fname(5, 5, "Linked"), t.resident(0xC0, junction)])
        sub = "\\??\\E:\\elsewhere".encode("utf-16-le")
        junction = struct.pack("<IHHHHHH", 0xA0000003, 8 + len(sub) + 2, 0, 0, len(sub), len(sub) + 2, 0) + sub + b"\0\0"
        R[54] = t.record(54, 1, 3, [t.si(0x410), t.fname(5, 5, "Away"), t.resident(0xC0, junction)])
        self.expect["adsbig"] = self.noise(CL)
        R[55] = t.record(55, 1, 1, [t.si(), t.fname(5, 5, "withstreams.txt"), t.resident(0x80, b"main body"),
                                    t.resident(0x80, b"[ZoneTransfer]\r\nZoneId=3\r\n", name="Zone.Identifier"),
                                    t.nonresident(0x80, [(self.alloc(self.expect["adsbig"]), 1)], 2 * MIB, name="huge",
                                                  init=CL)])
        # a hive-like file with transaction logs beside it (names differ in case), and one without
        R[56] = t.record(56, 1, 1, [t.si(), t.fname(5, 5, "hive.dat"), t.resident(0x80, b"hive body")])
        R[57] = t.record(57, 1, 1, [t.si(), t.fname(5, 5, "HIVE.DAT.LOG1"), t.resident(0x80, b"log one")])
        R[58] = t.record(58, 1, 1, [t.si(), t.fname(5, 5, "hive.dat.log2"), t.resident(0x80, b"log two")])
        R[59] = t.record(59, 1, 1, [t.si(), t.fname(5, 5, "other.dat.LOG1"), t.resident(0x80, b"not wanted")])
        assert self.next_lcn < ALLOC_END, self.next_lcn
        bitmap = bytearray(t.TOTAL_CLUSTERS // 8)
        for c in range(ALLOC_END):
            bitmap[c >> 3] |= 1 << (c & 7)
        R[6] = t.record(6, 6, 1, [t.si(6), t.fname(5, 5, "$Bitmap", 3), t.resident(0x80, bytes(bitmap))])
        for off, text in ((FREE_A * CL + 100, b"callback to 10.66.77.88:443 then ZZ-UNALLOC-MARK was written"),
                          (FREE_B * CL + 7, b"x110.66.77.88y and 10.66.77.889")):
            self.buf[off:off + len(text)] = text
        # $MFT again, now with the new records
        self.in_use = sorted(n for n, r in R.items() if n and r[:4] == b"FILE" and r[0x16] & 1) + [0]
        bits = bytearray(8)
        for n in self.in_use:
            bits[n // 8] |= 1 << (n % 8)
        mft_size = sum(c for _l, c in t.MFT_RUNS) * CL
        R[0] = t.record(0, 1, 1, [t.si(6), t.fname(5, 5, "$MFT", 3), t.nonresident(0x80, t.MFT_RUNS, mft_size),
                                  t.resident(0xB0, bytes(bits))])
        mft = bytearray(mft_size)
        for n, r in R.items():
            mft[n * RS:(n + 1) * RS] = r
        pos = 0
        for lcn, count in t.MFT_RUNS:
            self.buf[lcn * CL:(lcn + count) * CL] = mft[pos:pos + count * CL]
            pos += count * CL
        self.buf[t.MIRR_LCN * CL:t.MIRR_LCN * CL + 4 * RS] = mft[:4 * RS]


def build_root():
    """ext4-style volume mounted at /."""
    m = test_ext.Mk(4096, 256, groups=1, bpg=2048, ipg=128, ext4=True)
    m.sb.update(compat=0x4 | 0x8 | 0x20, incompat=0x2 | 0x40 | 0x80 | 0x200,
                ro=0x1 | 0x2 | 0x8 | 0x10 | 0x20 | 0x40, journal_inum=8)
    f, bs, pat = {}, 4096, test_ext.pat
    m.mkinode(8, test_ext.REG | 0o600)
    f["journal"] = test_ext.jbd_block(bs) + bytes(3 * bs)
    m.data(8, [(0, f["journal"])], 4 * bs)
    etc = m.mkdir(2, b"etc")
    f["passwd"] = (m.file(etc, b"passwd", b"root:x:0:0:root:/root:/bin/sh\nsvc-backup:x:1001:1001::/home/b:/bin/sh\n"),
                   b"root:x:0:0:root:/root:/bin/sh\nsvc-backup:x:1001:1001::/home/b:/bin/sh\n")
    f["shadow"] = (m.file(etc, b"shadow", b"root:$6$salt$hash:19000::::::\n"), b"root:$6$salt$hash:19000::::::\n")
    f["tz"] = (m.symlink(etc, b"localtime", b"/usr/share/zoneinfo/Asia/Bangkok"), b"/usr/share/zoneinfo/Asia/Bangkok")
    usr = m.mkdir(2, b"usr")
    ubin = m.mkdir(usr, b"bin")
    f["tool"] = (m.file(ubin, b"tool", pat(5000, 21)), pat(5000, 21))
    data = m.mkdir(2, b"data")
    sp = m.new_inode(test_ext.REG | 0o644)
    a, b = pat(bs, 31), pat(bs + 100, 32)
    m.data(sp, [(0, a), (8, b)], 9 * bs + 100)
    m.link(data, b"sparse.bin", sp)
    f["sparse"] = (sp, a + bytes(7 * bs) + b)
    f["Report"] = (m.file(data, b"Report.txt", b"upper\n"), b"upper\n")
    f["report"] = (m.file(data, b"report.txt", b"lower\n"), b"lower\n")
    f["hl"] = (m.file(data, b"hl-a", b"hard linked\n", links=2), b"hard linked\n")
    m.link(data, b"hl-b", f["hl"][0])
    f["recent"] = (m.file(data, b"recent.log", b"written in the window\n", mtime=T_IN), b"written in the window\n")
    gone = m.file(data, b"gone.txt", pat(2000, 7))
    m.unlink(data, b"gone.txt")
    m.free(gone, T + 500)
    f["gone"] = gone
    m.link(data, b"victim.txt", f["passwd"][0], ft=1, state="deleted")
    f["big"] = (m.file(data, b"big.bin", pat(40000, 40)), pat(40000, 40))
    log = b"".join(b"line %05d of the application log\n" % i for i in range(400))
    f["applog"] = (m.file(data, b"app.log", log), log)
    drop = pat(3000, 41) + b"run \\opt\\Evil\\run.sh " + HASH_HEX.encode()
    f["dropper"] = (m.file(data, b"dropper.bin", drop), drop)
    # review round 1 fixtures: directory symlinks and a file deleted inside the window
    m.symlink(2, b"applogs", b"/data")                  # same volume
    m.symlink(2, b"weblogs", b"/var/log")               # another volume
    m.symlink(2, b"gone-mount", b"/nfs/share")          # nowhere in the image
    tmpw = m.mkdir(2, b"tmpw", mtime=T_IN + 100)        # directory last changed after the deletion
    delwin = m.file(tmpw, b"delwin.tmp", pat(1500, 9), mtime=T_IN)
    m.unlink(tmpw, b"delwin.tmp")
    m.free(delwin, T_IN + 60)
    f["delwin"] = delwin
    return m.finish(), f


def build_var():
    """ext2-style volume mounted at /var."""
    m = test_ext.Mk(1024, 128, groups=1, bpg=2048, ipg=64, ext4=False)
    f = {}
    log = m.mkdir(2, b"log")
    f["messages"] = (m.file(log, b"messages", b"kernel: VARLOG-NEEDLE seen\n" * 3), b"kernel: VARLOG-NEEDLE seen\n" * 3)
    f["secure"] = (m.file(log, b"secure", b"sshd: accepted\n"), b"sshd: accepted\n")
    return m.finish(), f


def build_bad():
    """ext2-style volume on a whole disk; its last file loses its tail when the container is cut."""
    m = test_ext.Mk(1024, 128, groups=1, bpg=2048, ipg=64, ext4=False)
    f = {}
    f["a"] = (m.file(2, b"a.txt", b"intact file\n" * 50), b"intact file\n" * 50)
    f["z"] = (m.file(2, b"z.bin", test_ext.pat(64 * 1024, 77)), test_ext.pat(64 * 1024, 77))
    return m.finish(), f


def vol_bytes(vol) -> bytes:
    data = vol.read(0, vol.size)
    return data + bytes(-len(data) % SECTOR)


def setUpModule():
    global TMP, DISK, BAD, IMG, NT, ROOT_F, VAR_F, BAD_F, LISTS
    TMP = os.path.realpath(tempfile.mkdtemp(prefix="vmdkfc-stage2-"))
    os.mkdir(os.path.join(TMP, "img"))
    os.mkdir(os.path.join(TMP, "bad"))
    LISTS = os.path.join(TMP, "lists")
    os.mkdir(LISTS)
    NT = NtImage()
    rootvol, ROOT_F = build_root()
    varvol, VAR_F = build_var()
    parts = [(0x07, bytes(NT.buf)), (0x83, vol_bytes(rootvol)), (0x83, vol_bytes(varvol))]
    swap = bytearray(MIB)
    tc.sig_swap(swap, 0)
    token = b"page holding SWAPTOKEN-123 ..."
    swap[8192:8192 + len(token)] = token
    parts.append((0x82, bytes(swap)))
    img = bytearray(MIB)
    entries = []
    for typ, data in parts:
        entries.append(tc.mbr_entry(typ, len(img) // SECTOR, len(data) // SECTOR))
        img += data
    tail = bytearray(MIB)
    tail[70000:70011] = b"GAPDATA-XYZ"
    img += tail
    img[0:SECTOR] = tc.mbr_sector(entries)
    IMG = bytes(img)
    assert len(IMG) == 2 * MIB + sum(len(d) for _t, d in parts), len(IMG)
    assert len(NT.buf) == test_ntfs.TOTAL_CLUSTERS * CL
    DISK = tc.flat_disk(os.path.join(TMP, "img"), "disk", IMG)
    # damaged disk: sparse container cut so that its last stored grains are gone
    badvol, BAD_F = build_bad()
    data = vol_bytes(badvol)
    data += bytes(-len(data) % tc.GB)
    desc = tc.descriptor("monolithicSparse", ['RW %d SPARSE "bad.vmdk"' % (len(data) // SECTOR)])
    blob, lay = tc.build_sparse(data, desc)
    BAD = {"path": os.path.join(TMP, "bad", "bad.vmdk"), "blob": blob,
           "cut": len(blob) - 4 * tc.GB, "data": data}
    assert BAD["cut"] > lay["overhead"] * SECTOR
    tc.write(BAD["path"], blob)
    real = _layout.artifact_list

    def artifact_list(name: str) -> str:
        p = os.path.join(LISTS, name + ".tsv")
        return p if os.path.isfile(p) else real(name)
    _layout.artifact_list = artifact_list
    _layout._real_artifact_list = real
    write_list("t-win", True, WIN_ROWS)
    write_list("t-lin", False, LIN_ROWS)


def tearDownModule():
    _layout.artifact_list = _layout._real_artifact_list
    shutil.rmtree(TMP, ignore_errors=True)


# --------------------------------------------------------------------------- evidence set

def write_list(name: str, ci: bool, rows: list) -> None:
    with open(os.path.join(LISTS, name + ".tsv"), "w", encoding="utf-8") as f:
        if ci:
            f.write("# case: insensitive\n")
        f.write("\t".join(_layout.ARTIFACT_COLUMNS) + "\n")
        for row, prio, pattern, kind, secret, handling, max_size in rows:
            f.write("\t".join([row, prio, _common.tsv_escape(pattern), kind, "test", "q", "", secret, handling,
                               str(max_size), "TEST"]) + "\n")


WIN_ROWS = [
    ("TW-COMP", "P0", "/DOCS/COMP.BIN", "file", "no", "normal", ""),
    ("TW-SPARSE", "P0", "/docs/sparse.bin", "file", "no", "sparse", ""),
    ("TW-TWO-A", "P1", "/docs/sub/*.bin", "file", "no", "normal", ""),
    ("TW-TWO-B", "P0", "/docs/sub/tworuns.bin", "file", "yes", "tail:1000", ""),
    ("TW-GZ", "P0", "/attrlist.bin", "file", "no", "gzip", ""),
    ("TW-LINK", "P0", "/docs/link2.bin", "file", "no", "normal", ""),
    ("TW-Q", "P0", "/resident.txt", "file", "quarantine", "normal", ""),
    ("TW-EFS", "P0", "/efs.bin", "file", "no", "normal", ""),
    ("TW-WOF", "P0", "/wof.exe", "file", "no", "normal", ""),
    ("TW-VDL", "P0", "/vdl.bin", "file", "no", "normal", ""),
    ("TW-ADS", "P0", "/ads.txt:Zone.Identifier", "stream", "no", "normal", ""),
    ("TW-ADSB", "P1", "/ads.txt:big", "stream", "yes", "normal", ""),
    ("TW-DEL", "P0", "/docs/{gone.txt,delext.bin}", "file", "no", "normal", ""),
    ("TW-LOST", "P0", "/**/{lost.txt,lostdata.bin}", "file", "no", "normal", ""),
    ("TW-MFT", "P0", "mft", "raw", "no", "gzip", ""),
    ("TW-LOG", "P0", "logfile", "raw", "no", "normal", ""),
    ("TW-USN", "P0", "usnjrnl", "raw", "no", "sparse", ""),
    ("TW-BOOT", "P0", "boot", "raw", "no", "normal", ""),
    ("TW-VSS", "P0", "vss-store", "raw", "yes", "normal", ""),
    ("TW-GAP", "P1", "gap", "raw", "no", "sparse,gzip", 1 << 30),
    ("TW-HASH", "P0", "/docs/*.bin", "hash", "no", "normal", ""),
    ("TW-MAX", "P1", "/docs/note.bin", "file", "no", "normal", 100),
    ("TW-NONE", "P0", "/nothing/here.txt", "file", "no", "normal", ""),
    ("TW-P2", "P2", "/other.txt", "file", "no", "normal", ""),
]

LIN_ROWS = [
    ("TL-PW", "P0", "/etc/passwd", "file", "no", "normal", ""),
    ("TL-SH", "P0", "/etc/shadow", "file", "yes", "normal", ""),
    ("TL-TZ", "P0", "/etc/localtime", "file", "no", "normal", ""),
    ("TL-LOG", "P0", "/var/log/*", "file", "no", "normal", ""),
    ("TL-SP", "P0", "/data/sparse.bin", "file", "no", "sparse", ""),
    ("TL-APP", "P1", "/data/app.log", "file", "no", "gzip", ""),
    ("TL-CASE", "P0", "/data/{Report,report}.txt", "file", "no", "normal", ""),
    ("TL-HL", "P0", "/data/hl-b", "file", "no", "normal", ""),
    ("TL-BIG", "P1", "/data/big.bin", "file", "no", "normal", ""),
    ("TL-DROP", "P0", "/data/dropper.bin", "file", "quarantine", "normal", ""),
    ("TL-DEL", "P0", "/data/{gone,victim}.txt", "file", "no", "normal", ""),
    ("TL-JNL", "P0", "ext-journal", "raw", "no", "gzip", ""),
    ("TL-SWAP", "P1", "swap-volume", "raw", "yes", "gzip", 1 << 34),
    ("TL-HASH", "P0", "/usr/bin/**", "hash", "no", "normal", ""),
    ("TL-UP", "P0", "/ETC/PASSWD", "file", "no", "normal", ""),
]


def ext_time(sec, nsec) -> str:
    if not sec:
        return ""
    text = _common.utc_iso(sec)
    if text and nsec:
        frac = ("%09d" % nsec).rstrip("0")
        if frac:
            return text[:-1] + "." + frac + "Z"
    return text


def listing_rows(vol) -> list:
    """Listing rows for one volume as the contract (§2.1) describes them."""
    out = []
    vid = vol.id
    if vol.fstype == "ntfs":
        for e in _ntfs.NTFS(vol).iter_entries():
            ext = "extension" in e.flags
            out.append((vid, e.record, e.seq, "live" if e.in_use else "deleted",
                        "other" if ext else ("dir" if e.is_dir else "file"), e.path, 1 if e.path_ok else 0,
                        e.size, e.alloc_size, "", "", "", e.si_mtime, e.si_atime, e.si_ctime, e.si_crtime,
                        e.fn_mtime, e.fn_atime, e.fn_ctime, e.fn_crtime, "", "|".join(e.streams), ",".join(e.flags),
                        "|".join(e.other_paths)))
        return out
    for e in _ext.ExtFS(vol).walk():
        live = e.in_use and not e.dirent_deleted
        flags = list(e.flags)
        if e.inode_reused:
            flags.append("inode_reused")
        if live and e.links > 1 and e.type != "dir":
            flags.append("hardlinks")
        out.append((vid, e.inode, "", "live" if live else "deleted", e.type, e.path, 1 if e.path_ok else 0,
                    e.size, e.alloc_size, "%o" % e.mode if e.mode else "", e.uid, e.gid,
                    ext_time(e.mtime_sec, e.mtime_nsec), ext_time(e.atime_sec, e.atime_nsec),
                    ext_time(e.ctime_sec, e.ctime_nsec), ext_time(e.crtime_sec, e.crtime_nsec),
                    "", "", "", "", ext_time(e.dtime_sec, None), "", ",".join(flags), ""))
    return out


def make_evidence(disk_path: str, mounts=None, window=WINDOW, budget: int = 0) -> str:
    """case.json, volumes.json and listings for one disk, the way intake/probe/listing leave them."""
    _counter[0] += 1
    ev = os.path.join(TMP, "ev-%d" % _counter[0])
    os.makedirs(os.path.join(ev, "00_image"))
    os.makedirs(os.path.join(ev, "01_listing"))
    disk = _vmdk.open_disk(disk_path)
    try:
        vols = _volumes.scan([disk])
        case = {"schema_version": 1, "created": _common.now_utc(),
                "machine": {"name": "testbox", "ips": [], "roles": [], "os": "", "hostname": "", "timezone": ""},
                "provenance": "synthetic", "disks": [disk_path],
                "image_files": [{"path": p, "role": "descriptor", "disk_index": 1} for p in _vmdk.find_disk_files(disk_path)],
                "incident_window": {"start": window[0], "end": window[1], "note": ""} if window else {},
                "budget_bytes": budget, "decision": "extract-delete",
                "mounts": {"d1p2": "/", "d1p3": "/var"} if mounts is None else mounts}
        _common.write_json_atomic(_layout.case_json(ev), case)
        _common.write_json_atomic(_layout.volumes_json(ev), {
            "schema_version": 1, "volumes": [dict(v.to_dict(), fs_info={}, as_of="") for v in vols]})
        for v in vols:
            if v.supported:
                _common.write_tsv(_layout.listing_tsv(ev, v.id), _layout.LISTING_COLUMNS, listing_rows(v))
    finally:
        disk.close()
    return ev


def run(mod, *argv):
    """Call a script's main(); -> (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = mod.main([str(a) for a in argv])
        except SystemExit as x:
            code = x.code if isinstance(x.code, int) else (0 if x.code is None else 2)
    return code, out.getvalue(), err.getvalue()


def rows(path: str) -> list:
    return list(_common.read_tsv(path)) if os.path.isfile(path) else []


def tree(root: str) -> dict:
    """relative path -> (size, mtime_ns) of every file below root."""
    out = {}
    for d, _dirs, files in os.walk(root):
        for name in files:
            p = os.path.join(d, name)
            st = os.lstat(p)
            out[os.path.relpath(p, root)] = (st.st_size, st.st_mtime_ns)
    return out


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Base(unittest.TestCase):
    maxDiff = None

    def manifest(self, ev: str) -> list:
        return rows(_layout.manifest(ev))

    def one(self, ev: str, vol: str, src: str, stream: str = "") -> dict:
        hit = [r for r in self.manifest(ev) if r["volume"] == vol and r["src_path"] == src and r["stream"] == stream]
        self.assertEqual(len(hit), 1, "%s %s %s: %d manifest rows" % (vol, src, stream, len(hit)))
        return hit[0]

    def content(self, ev: str, row: dict) -> bytes:
        with open(os.path.join(ev, row["dest"]), "rb") as f:
            data = f.read()
        self.assertEqual(len(data), int(row["bytes_written"]), row["dest"])
        self.assertEqual(sha(data), row["sha256"], row["dest"])
        return data

    def issue(self, path: str, vol: str, src: str, stream: str = "") -> dict:
        hit = [r for r in rows(path) if r["volume"] == vol and r["src_path"] == src and r["stream"] == stream]
        self.assertEqual(len(hit), 1, "%s: %s %s %s: %d rows" % (os.path.basename(path), vol, src, stream, len(hit)))
        return hit[0]

    def no_issue(self, path: str, vol: str, src: str) -> None:
        self.assertEqual([r for r in rows(path) if r["volume"] == vol and r["src_path"] == src], [])

    def mode(self, ev: str, rel: str) -> int:
        return stat.S_IMODE(os.lstat(os.path.join(ev, rel)).st_mode)


# --------------------------------------------------------------------------- extract: one full run

class TestFullRun(Base):
    """One run with both lists and the window rule; every test looks at its result."""

    @classmethod
    def setUpClass(cls):
        cls.ev = make_evidence(DISK)
        cls.before = tree(cls.ev)
        cls.plan = run(extract, "plan", "--evidence", cls.ev, "--lists", "t-win", "t-lin", "--window",
                       "--window-max-size", 5000)
        cls.after_plan = tree(cls.ev)
        cls.run1 = run(extract, "run", "--evidence", cls.ev, "--lists", "t-win", "t-lin", "--window",
                       "--window-max-size", 5000)

    # -- plan
    def test_plan_writes_only_its_reports(self):
        code, out, _err = self.plan
        self.assertEqual(code, 0, self.plan)
        new = set(self.after_plan) - set(self.before)
        self.assertEqual(new, {"02_extract/window-over-cap.tsv", "02_extract/unapplied-lists.json"})
        self.assertEqual(self.before, {k: v for k, v in self.after_plan.items() if k not in new})
        self.assertIn("nothing is extracted", out)
        for word in ("t-win", "t-lin", "(window)", "priority P0", "priority P1", "class restricted",
                     "class quarantine", "class raw", "class files"):
            self.assertIn(word, out)
        self.assertRegex(out, r"absent\s+TW-NONE")
        self.assertRegex(out, r"absent\s+TL-UP")          # a case-sensitive list does not match /ETC/PASSWD
        self.assertNotRegex(out, r"absent\s+TW-COMP")
        self.assertNotIn("no mount point", out)

    def test_plan_warns_about_missing_mount(self):
        ev = make_evidence(DISK, mounts={"d1p2": "/"})
        code, out, _err = run(extract, "plan", "--evidence", ev, "--lists", "t-lin")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"warning: volume d1p3 .*no mount point")
        self.assertNotRegex(out, r"warning: volume d1p2")
        self.assertRegex(out, r"absent\s+TL-LOG")          # /var/log/* cannot match without the prefix

    # -- run result
    def test_exit_code_reports_failures(self):
        code, out, err = self.run1
        self.assertEqual(code, 1, self.run1)                # the EFS file is a failure
        self.assertIn("FAILED.tsv", err)
        self.assertIn("extracted", out)

    def test_no_file_content_printed(self):
        text = self.run1[1] + self.run1[2] + self.plan[1] + self.plan[2]
        for secret in ("svc-backup", "$6$salt", "resident file content", "EVILHOST"):
            self.assertNotIn(secret, text)

    def test_case_insensitive_and_compressed(self):
        r = self.one(self.ev, "d1p1", "/docs/comp.bin")
        self.assertEqual(self.content(self.ev, r), NT.expect["comp"])
        self.assertIn("compressed:lznt1", r["note"].split(";"))
        self.assertEqual(r["row"].split(",")[0], "TW-COMP")
        self.assertEqual((r["size_listing"], r["bytes_written"]), (str(len(NT.expect["comp"])),) * 2)
        self.assertEqual(r["dest"], "02_extract/files/d1p1/docs/comp.bin")
        self.assertEqual(r["state"], "live")
        self.assertEqual(r["class"], "files")

    def test_sparse_ntfs(self):
        r = self.one(self.ev, "d1p1", "/docs/sparse.bin")
        self.assertEqual(self.content(self.ev, r), NT.expect["sparse"])
        self.assertIn("sparse:holes-preserved", r["note"].split(";"))

    def test_sparse_ext(self):
        r = self.one(self.ev, "d1p2", "/data/sparse.bin")
        self.assertEqual(self.content(self.ev, r), ROOT_F["sparse"][1])
        self.assertIn("sparse:holes-preserved", r["note"].split(";"))
        self.assertEqual(r["id"], str(ROOT_F["sparse"][0]))

    def test_overlap_precedence_tail_and_restricted(self):
        r = self.one(self.ev, "d1p1", "/docs/sub/tworuns.bin")
        self.assertEqual(r["row"], "TW-TWO-B,TW-TWO-A")
        self.assertEqual((r["priority"], r["class"]), ("P0", "restricted"))
        self.assertEqual(self.content(self.ev, r), NT.expect["tworuns"][-1000:])
        self.assertEqual(r["note"], "tail:1000")
        self.assertEqual(r["bytes_written"], "1000")
        self.assertEqual(r["size_listing"], str(len(NT.expect["tworuns"])))
        self.assertTrue(r["dest"].startswith("02_extract/restricted/d1p1/"))
        self.assertTrue(r["mtime"].endswith(".1234567Z"), r["mtime"])

    def test_gzip(self):
        r = self.one(self.ev, "d1p1", "/attrlist.bin")
        self.assertTrue(r["dest"].endswith("/attrlist.bin.gz"))
        want = NT.expect["attrlist"]
        self.assertEqual(gzip.decompress(self.content(self.ev, r)), want)
        self.assertEqual(r["note"], "gzip:%s:%d" % (sha(want), len(want)))
        r = self.one(self.ev, "d1p2", "/data/app.log")
        self.assertEqual(gzip.decompress(self.content(self.ev, r)), ROOT_F["applog"][1])
        self.assertEqual(r["priority"], "P1")

    def test_hard_link_matched_by_other_name(self):
        r = self.one(self.ev, "d1p1", "/docs/link2.bin")
        self.assertEqual(r["id"], "26")
        self.assertEqual(self.content(self.ev, r), NT.expect["attrlist2"])
        self.assertEqual(r["dest"], "02_extract/files/d1p1/docs/link2.bin")
        r = self.one(self.ev, "d1p2", "/data/hl-b")
        self.assertEqual(self.content(self.ev, r), ROOT_F["hl"][1])

    def test_quarantine(self):
        r = self.one(self.ev, "d1p1", "/resident.txt")
        self.assertEqual(r["class"], "quarantine")
        self.assertEqual(r["dest"], "02_extract/quarantine/d1p1/resident.txt.quarantine")
        self.assertEqual(self.content(self.ev, r), NT.expect["resident"])
        r2 = self.one(self.ev, "d1p2", "/data/dropper.bin")
        self.assertEqual(r2["dest"], "02_extract/quarantine/d1p2/data/dropper.bin.quarantine")
        for rel in (r["dest"], r2["dest"]):
            self.assertEqual(self.mode(self.ev, rel), 0o600)
        self.assertEqual(self.mode(self.ev, "02_extract/quarantine"), 0o700)
        self.assertEqual(self.mode(self.ev, "02_extract/quarantine/d1p2/data"), 0o700)

    def test_modes(self):
        for r in self.manifest(self.ev):
            m = self.mode(self.ev, r["dest"])
            self.assertEqual(m & 0o111, 0, r["dest"])
            self.assertEqual(m, 0o600, r["dest"])
        self.assertEqual(self.mode(self.ev, "02_extract/restricted"), 0o700)
        self.assertEqual(self.mode(self.ev, "02_extract/restricted/d1p2/etc"), 0o700)
        self.assertEqual(self.mode(self.ev, "02_extract/files"), 0o700)
        r = self.one(self.ev, "d1p2", "/etc/shadow")
        self.assertEqual((r["class"], r["dest"]), ("restricted", "02_extract/restricted/d1p2/etc/shadow"))
        self.assertEqual(self.content(self.ev, r), ROOT_F["shadow"][1])

    def test_efs_saved_raw_and_failed(self):
        r = self.one(self.ev, "d1p1", "/efs.bin")
        self.assertEqual(self.content(self.ev, r), NT.expect["efs"])
        self.assertIn("raw-encrypted", r["note"].split(";"))
        f = self.issue(_layout.failed(self.ev), "d1p1", "/efs.bin")
        self.assertEqual((f["reason"], f["state"], f["priority"]), ("efs-encrypted", "live", "P0"))

    def test_wof_saves_the_compressed_stream(self):
        r = self.one(self.ev, "d1p1", "/wof.exe")
        self.assertEqual(self.content(self.ev, r), NT.expect["wofdata"])
        self.assertTrue(r["note"].startswith("wof:WofCompressedData-stream-saved:logical-size=5000"), r["note"])
        self.assertEqual(r["size_listing"], r["bytes_written"])
        self.no_issue(_layout.failed(self.ev), "d1p1", "/wof.exe")

    def test_initialized_size(self):
        r = self.one(self.ev, "d1p1", "/vdl.bin")
        self.assertEqual(self.content(self.ev, r), NT.expect["vdl"])
        self.assertIn("initialized:%d" % (CL + 100), r["note"].split(";"))

    def test_named_streams(self):
        r = self.one(self.ev, "d1p1", "/ads.txt", "Zone.Identifier")
        self.assertEqual(self.content(self.ev, r), NT.expect["ads_zone"])
        self.assertEqual(r["dest"], "02_extract/files/d1p1/ads.txt%3AZone.Identifier")
        r = self.one(self.ev, "d1p1", "/ads.txt", "big")
        self.assertEqual(self.content(self.ev, r), NT.expect["ads_big"])
        self.assertEqual((r["class"], r["priority"], r["size_listing"]), ("restricted", "P1", str(len(NT.expect["ads_big"]))))

    def test_raw_mft_logfile_usnjrnl(self):
        r = self.one(self.ev, "d1p1", "/$MFT")
        self.assertEqual((r["class"], r["dest"], r["id"]), ("raw", "02_extract/raw/d1p1/$MFT.gz", "0"))
        mft = gzip.decompress(self.content(self.ev, r))
        self.assertEqual(len(mft), 16 * CL)
        self.assertEqual(mft[:4], b"FILE")
        r = self.one(self.ev, "d1p1", "/$LogFile")
        self.assertEqual(r["dest"], "02_extract/raw/d1p1/$LogFile")
        self.assertEqual(self.content(self.ev, r)[:4], b"RSTR")
        r = self.one(self.ev, "d1p1", "/$Extend/$UsnJrnl", "$J")
        self.assertEqual(r["dest"], "02_extract/raw/d1p1/$UsnJrnl_$J")
        self.assertEqual(self.content(self.ev, r), NT.expect["usn_j"])
        notes = r["note"].split(";")
        self.assertIn("sparse:holes-preserved", notes)
        self.assertIn("runs-sidecar", notes)
        side = rows(os.path.join(self.ev, r["dest"] + ".runs.tsv"))
        self.assertEqual([(x["offset"], x["length"]) for x in side], [(str(4 * CL), str(CL))])

    def test_raw_boot(self):
        r = self.one(self.ev, "d1", "<raw:disk-first-1MiB>")
        self.assertEqual(self.content(self.ev, r), IMG[:MIB])
        self.assertEqual((r["class"], r["size_listing"], r["id"]), ("raw", "", ""))
        r = self.one(self.ev, "d1p1", "<raw:boot-region>")
        self.assertEqual(self.content(self.ev, r), bytes(NT.buf[:65536]))
        self.assertEqual(r["row"], "TW-BOOT")
        r = self.one(self.ev, "d1p4", "<raw:boot-region>")
        self.assertEqual(len(self.content(self.ev, r)), MIB)        # no readable filesystem: 1 MiB of headers

    def test_raw_ext_journal(self):
        r = self.one(self.ev, "d1p2", "/<orphan>/8")
        self.assertEqual((r["class"], r["dest"], r["row"]), ("raw", "02_extract/raw/d1p2/journal.gz", "TL-JNL"))
        self.assertEqual(gzip.decompress(self.content(self.ev, r)), ROOT_F["journal"])

    def test_raw_swap_volume(self):
        r = self.one(self.ev, "d1p4", "<raw:swap-volume>")
        self.assertEqual((r["class"], r["dest"], r["priority"]), ("restricted", "02_extract/raw/d1p4/swap.bin.gz", "P1"))
        self.assertEqual(self.mode(self.ev, r["dest"]), 0o600)
        off = MIB + len(NT.buf) + 8 * MIB + 2049 * 1024
        self.assertEqual(gzip.decompress(self.content(self.ev, r)), IMG[off:off + MIB])

    def test_raw_gaps(self):
        r = self.one(self.ev, "d1gap0", "<raw:gap>")
        self.assertEqual(gzip.decompress(self.content(self.ev, r)), IMG[:65536])
        side = rows(os.path.join(self.ev, r["dest"] + ".runs.tsv"))
        self.assertEqual([(x["offset"], x["length"], x["file_offset"]) for x in side], [("0", "65536", "0")])
        self.assertIn("gap:nonzero-content-only:1-ranges:65536-of-%d-bytes" % MIB, r["note"].split(";"))
        r = self.one(self.ev, "d1gap1", "<raw:gap>")
        data = gzip.decompress(self.content(self.ev, r))
        self.assertEqual(len(data), 65536)
        self.assertEqual(data[70000 - 65536:70011 - 65536], b"GAPDATA-XYZ")
        self.assertEqual(rows(os.path.join(self.ev, r["dest"] + ".runs.tsv"))[0]["offset"], "65536")

    def test_vss_store(self):
        r = self.one(self.ev, "d1p1", "/System Volume Information/" + VSS_NAME)
        self.assertEqual(self.content(self.ev, r), NT.expect["vss"])
        self.assertEqual((r["class"], r["row"]), ("restricted", "TW-VSS"))
        self.assertIn(extract.VSS_NOTE, r["note"].split(";"))

    def test_hash_rows(self):
        got = {(r["volume"], r["path"]): r for r in rows(_layout.hash_only(self.ev))}
        r = got[("d1p2", "/usr/bin/tool")]
        self.assertEqual((r["sha256"], r["size"], r["row"]), (sha(ROOT_F["tool"][1]), "5000", "TL-HASH"))
        self.assertEqual(got[("d1p1", "/docs/note.bin")]["sha256"], sha(NT.expect["note"]))
        self.assertNotIn(("d1p1", "/docs/comp.bin"), got)           # a file row matched too: copied, not hash-only
        self.assertEqual([r for r in self.manifest(self.ev) if r["src_path"] == "/usr/bin/tool"], [])
        self.assertFalse(os.path.exists(os.path.join(self.ev, "02_extract/files/d1p2/usr")))
        self.assertIn("TW-HASH", self.one(self.ev, "d1p1", "/docs/comp.bin")["row"].split(","))

    def test_max_size_goes_to_skipped(self):
        s = self.issue(_layout.skipped(self.ev), "d1p1", "/docs/note.bin")
        self.assertEqual((s["reason"], s["row"].split(",")[0]), ("over-max-size:100", "TW-MAX"))
        self.assertEqual([r for r in self.manifest(self.ev) if r["src_path"] == "/docs/note.bin"], [])

    def test_p2_not_requested(self):
        s = self.issue(_layout.skipped(self.ev), "d1p1", "/other.txt")
        self.assertEqual(s["reason"], "priority-not-requested:P2")

    def test_mount_prefix_on_non_root_volume(self):
        r = self.one(self.ev, "d1p3", "/log/messages")
        self.assertEqual((r["mount"], r["row"]), ("/var", "TL-LOG"))
        self.assertEqual(self.content(self.ev, r), VAR_F["messages"][1])
        self.assertEqual(r["dest"], "02_extract/files/d1p3/log/messages")
        self.one(self.ev, "d1p3", "/log/secure")
        self.assertEqual(self.one(self.ev, "d1p2", "/etc/passwd")["mount"], "/")

    def test_symlink(self):
        r = self.one(self.ev, "d1p2", "/etc/localtime")
        self.assertEqual(self.content(self.ev, r), ROOT_F["tz"][1])
        self.assertIn("symlink-target", r["note"].split(";"))

    def test_case_collision_on_destination(self):
        a = self.one(self.ev, "d1p2", "/data/Report.txt")
        b = self.one(self.ev, "d1p2", "/data/report.txt")
        self.assertNotEqual(a["dest"].lower(), b["dest"].lower())
        self.assertEqual(a["dest"], "02_extract/files/d1p2/data/Report.txt")
        self.assertEqual(b["dest"], "02_extract/files/d1p2/data/report.txt~%d" % ROOT_F["report"][0])
        self.assertEqual(self.content(self.ev, a), b"upper\n")
        self.assertEqual(self.content(self.ev, b), b"lower\n")

    def test_deleted_recovered(self):
        r = self.one(self.ev, "d1p1", "/docs/gone.txt")
        self.assertEqual(r["state"], "deleted")
        self.assertEqual(self.content(self.ev, r), NT.expect["gone"])
        self.assertTrue(any(n.startswith("deleted:") for n in r["note"].split(";")))
        self.assertEqual(r["dest"], "02_extract/files/d1p1/docs/gone.txt.deleted-29")
        r = self.one(self.ev, "d1p1", "/docs/delext.bin")
        self.assertEqual(self.content(self.ev, r), NT.expect["delext"])
        self.assertIn("deleted:clusters-may-have-been-reused", r["note"].split(";"))
        for src in ("/docs/gone.txt", "/docs/delext.bin"):
            self.no_issue(_layout.deleted(self.ev), "d1p1", src)
            self.no_issue(_layout.failed(self.ev), "d1p1", src)

    def test_deleted_not_recoverable(self):
        d = [r for r in rows(_layout.deleted(self.ev)) if r["src_path"].endswith("/lost.txt")]
        self.assertEqual(len(d), 1)
        self.assertEqual((d[0]["state"], d[0]["reason"]), ("deleted", "not-attempted:path-or-inode-not-trustworthy"))
        d = self.issue(_layout.deleted(self.ev), "d1p1", "/lostdata.bin")
        self.assertEqual(d["reason"], "not-attempted:no-data-left(size-0)")
        d = self.issue(_layout.deleted(self.ev), "d1p2", "/data/gone.txt")
        self.assertTrue(d["reason"].startswith("not-attempted:"), d["reason"])
        d = self.issue(_layout.deleted(self.ev), "d1p2", "/data/victim.txt")
        self.assertEqual(d["reason"], "not-attempted:path-or-inode-not-trustworthy")
        for r in rows(_layout.failed(self.ev)):
            self.assertEqual(r["state"], "live", r)             # FAILED holds live entries only
        self.assertEqual([r for r in self.manifest(self.ev) if r["src_path"].endswith("lost.txt")], [])

    def test_window_rule(self):
        r = self.one(self.ev, "d1p1", "/docs/recent.txt")
        self.assertEqual((r["row"], r["priority"]), ("window", "P1"))
        self.assertEqual(self.content(self.ev, r), NT.expect["recent"])
        r = self.one(self.ev, "d1p2", "/data/recent.log")
        self.assertEqual(r["row"], "window")
        self.assertEqual(self.content(self.ev, r), ROOT_F["recent"][1])
        # nothing else was taken because of the window: every other row names an artifact row first
        self.assertEqual(sorted(x["src_path"] for x in self.manifest(self.ev) if x["row"].split(",")[0] == "window"),
                         ["/data/recent.log", "/docs/delwin.tmp", "/docs/recent.txt"])

    def test_window_rule_covers_deleted_entries(self):
        # NTFS: the record still holds the data, so it is read back, marked unverified, and listed in DELETED.tsv too
        r = self.one(self.ev, "d1p1", "/docs/delwin.tmp")
        self.assertEqual((r["state"], r["row"], r["priority"]), ("deleted", "window", "P1"))
        self.assertEqual(self.content(self.ev, r), NT.expect["delwin"])
        self.assertIn("recovered-deleted:unverified", r["note"].split(";"))
        d = self.issue(_layout.deleted(self.ev), "d1p1", "/docs/delwin.tmp")
        self.assertEqual(d["reason"], "window:recovered:unverified:see-MANIFEST")
        # ext: the freed inode has no block map left; the entry is still listed with the reason
        d = self.issue(_layout.deleted(self.ev), "d1p2", "/tmpw/delwin.tmp")
        self.assertTrue(d["reason"].startswith("window:"), d["reason"])
        self.assertEqual(d["row"], "window")
        self.assertEqual([x for x in self.manifest(self.ev) if x["src_path"] == "/tmpw/delwin.tmp"], [])
        self.assertIn("deleted entries fall in the window", self.run1[1])
        self.assertIn("deleted entries fall in the window", self.plan[1])
        # a deleted entry whose inode now belongs to another file is not a window entry
        self.assertEqual([x for x in rows(_layout.deleted(self.ev))
                          if x["src_path"] == "/data/victim.txt" and x["reason"].startswith("window:")], [])

    def test_window_over_cap_is_hashed_and_skipped(self):
        s = self.issue(_layout.skipped(self.ev), "d1p1", "/docs/bigrecent.bin")
        self.assertEqual(s["reason"], "window-over-cap")
        self.assertEqual(s["row"], "window,TW-HASH")
        h = [r for r in rows(_layout.hash_only(self.ev)) if r["path"] == "/docs/bigrecent.bin"]
        self.assertEqual([(r["sha256"], r["size"]) for r in h], [(sha(NT.expect["bigrecent"]), str(3 * CL))])
        self.assertEqual([r for r in self.manifest(self.ev) if r["src_path"] == "/docs/bigrecent.bin"], [])

    def test_lists_are_consistent(self):
        m = self.manifest(self.ev)
        keys = [extract.manifest_key(r) for r in m]
        self.assertEqual(len(keys), len(set(keys)))
        for r in m:
            full = os.path.join(self.ev, r["dest"])
            self.assertEqual(os.path.getsize(full), int(r["bytes_written"]), r["dest"])
            self.assertEqual(_common.sha256_file(full), r["sha256"], r["dest"])
            if r["size_listing"] not in ("", r["bytes_written"]):
                self.assertTrue(any(n.startswith(("gzip:", "tail:")) for n in r["note"].split(";")), r)
        self.assertEqual(_common.tsv_header(_layout.manifest(self.ev)), _layout.MANIFEST_COLUMNS)
        for p in (_layout.failed(self.ev), _layout.deleted(self.ev), _layout.skipped(self.ev)):
            self.assertEqual(_common.tsv_header(p), _layout.ISSUE_COLUMNS)
            for r in rows(p):
                self.assertTrue(r["reason"], r)
        self.assertEqual(_common.tsv_header(_layout.hash_only(self.ev)), _layout.HASH_ONLY_COLUMNS)
        self.assertEqual([p for p in tree(self.ev) if "/.part-" in "/" + p], [])
        st = _common.load_progress(self.ev)["stages"]["extract"]
        self.assertEqual(st["status"], "done")
        self.assertIn("MANIFEST.tsv", st["artifacts"])

    def test_rerun_rewrites_nothing(self):
        ev = make_evidence(DISK)
        args = ("run", "--evidence", ev, "--lists", "t-win", "t-lin", "--window", "--window-max-size", 5000)
        self.assertEqual(run(extract, *args)[0], 1)
        first = tree(os.path.join(ev, "02_extract"))
        lists = {p: rows(p) for p in (_layout.manifest(ev), _layout.failed(ev), _layout.deleted(ev),
                                      _layout.skipped(ev), _layout.hash_only(ev))}
        code, out, _err = run(extract, *args)
        self.assertEqual(code, 0)                               # nothing new failed
        self.assertIn("extracted 0 ", out)
        second = tree(os.path.join(ev, "02_extract"))
        for name in ("hash-only.tsv", "window-over-cap.tsv", "unapplied-lists.json"):   # rewritten by every run
            first.pop(name)
            second.pop(name)
        self.assertEqual(first, second)                         # same files, same mtimes: nothing rewritten
        for p, old in lists.items():
            self.assertEqual(rows(p), old, p)                   # merged lists: no duplicates, EFS failure kept


# --------------------------------------------------------------------------- review round 1

R1_WIN = [
    ("TR-PH", "P0", "/placeholder.docx", "file", "no", "normal", ""),
    ("TR-PHH", "P0", "/placeholder.*", "hash", "no", "normal", ""),
    ("TR-JUNC", "P0", "/Linked/*.txt", "file", "no", "normal", ""),
    ("TR-AWAY", "P0", "/Away/logs/*.log", "file", "no", "normal", ""),
    ("TR-ADS", "P0", "/withstreams.txt", "file", "quarantine", "normal", ""),
    ("TR-HIVE", "P0", "/hive.dat", "file", "yes", "normal", ""),
]
R1_LIN = [
    ("TR-LNK", "P0", "/applogs/app.log", "file", "no", "normal", ""),
    ("TR-WEB", "P0", "/weblogs/secure", "file", "no", "normal", ""),
    ("TR-GONE", "P1", "/gone-mount/conf/*.conf", "file", "no", "normal", ""),
]


class TestRound1(Base):
    """Findings of review round 1: content-elsewhere files, named streams, directory links,
    companion files, modes, free space, the journal note."""

    @classmethod
    def setUpClass(cls):
        write_list("t-r1w", True, R1_WIN)
        write_list("t-r1l", False, R1_LIN)
        cls.ev = make_evidence(DISK)
        comp = os.path.join(TMP, "comp")
        os.makedirs(comp, exist_ok=True)
        cls.mem = b"guest memory " * 1000 + bytes(2 * MIB) + b"tail of memory"
        cls.files = {"disk.vmem": cls.mem, "disk.vmsn": b"snapshot state", "disk.nvram": b"nvram"}
        case = _common.read_json(_layout.case_json(cls.ev), None)
        hrows = []
        for name, data in cls.files.items():
            path = os.path.join(comp, name)
            with open(path, "wb") as f:
                f.write(data)
            case["image_files"].append({"path": path, "role": "companion", "disk_index": 1})
            digest = sha(data) if name != "disk.vmsn" else sha(b"something else")     # .vmsn changed since intake
            if name != "disk.nvram":                                                   # .nvram was never hashed
                hrows.append((path, len(data), 0, digest, _common.now_utc(), "intake"))
        _common.write_json_atomic(_layout.case_json(cls.ev), case)
        _common.write_tsv(_layout.image_hashes(cls.ev), _layout.IMAGE_HASH_COLUMNS, hrows)
        _common.write_json_atomic(_layout.listing_json(cls.ev, "d1p2"), {"volume": "d1p2", "needs_recovery": True})
        cls.comp = comp
        cls.plan = run(extract, "plan", "--evidence", cls.ev, "--lists", "t-r1w", "t-r1l")
        cls.run1 = run(extract, "run", "--evidence", cls.ev, "--lists", "t-r1w", "t-r1l")

    def test_content_elsewhere_fails_and_writes_nothing(self):
        self.assertEqual(self.run1[0], 1, self.run1)
        f = [r for r in rows(_layout.failed(self.ev)) if r["src_path"] == "/placeholder.docx"]
        self.assertEqual(len(f), 1, f)
        self.assertTrue(f[0]["reason"].startswith("reparse:9000001a:content-is-not-in-the-file"), f[0]["reason"])
        self.assertEqual(f[0]["row"].split(",")[0], "TR-PH")
        self.assertEqual([r for r in self.manifest(self.ev) if r["src_path"] == "/placeholder.docx"], [])
        self.assertEqual([r for r in rows(_layout.hash_only(self.ev)) if r["path"] == "/placeholder.docx"], [])
        self.assertFalse(os.path.exists(os.path.join(self.ev, "02_extract/files/d1p1/placeholder.docx")))

    def test_content_elsewhere_hash_row_fails_too(self):
        write_list("t-r1h", True, [R1_WIN[1]])
        ev = make_evidence(DISK)
        code, _out, _err = run(extract, "run", "--evidence", ev, "--lists", "t-r1h")
        self.assertEqual(code, 1)
        f = self.issue(_layout.failed(ev), "d1p1", "/placeholder.docx")
        self.assertTrue(f["reason"].startswith("reparse:9000001a:"), f["reason"])
        self.assertEqual(rows(_layout.hash_only(ev)), [])

    def test_named_streams_follow_the_collected_file(self):
        main = self.one(self.ev, "d1p1", "/withstreams.txt")
        self.assertEqual(self.content(self.ev, main), b"main body")
        z = self.one(self.ev, "d1p1", "/withstreams.txt", "Zone.Identifier")
        self.assertEqual(self.content(self.ev, z), b"[ZoneTransfer]\r\nZoneId=3\r\n")
        self.assertEqual((z["class"], z["row"], z["priority"]), (main["class"], main["row"], main["priority"]))
        self.assertIn("named-stream-of-collected-file", z["note"].split(";"))
        self.assertTrue(z["dest"].startswith("02_extract/quarantine/d1p1/"))
        k = self.issue(_layout.skipped(self.ev), "d1p1", "/withstreams.txt", "huge")
        self.assertEqual(k["reason"], "named-stream-over-%d-bytes" % MIB)
        self.assertEqual([r for r in self.manifest(self.ev) if r["stream"] == "huge"], [])

    def test_transaction_logs_follow_the_collected_file(self):
        main = self.one(self.ev, "d1p1", "/hive.dat")
        self.assertEqual(self.content(self.ev, main), b"hive body")
        for name, body in (("/HIVE.DAT.LOG1", b"log one"), ("/hive.dat.log2", b"log two")):
            r = self.one(self.ev, "d1p1", name)
            self.assertEqual(self.content(self.ev, r), body)
            self.assertEqual((r["class"], r["row"], r["priority"]), ("restricted", "TR-HIVE", "P0"))
            self.assertIn("hive-log-of:hive.dat", r["note"].split(";"))
        self.assertEqual([r for r in self.manifest(self.ev) if r["src_path"] == "/other.dat.LOG1"], [])

    def test_junction_inside_the_volume_is_followed(self):
        r = self.one(self.ev, "d1p1", "/docs/recent.txt")
        self.assertEqual(r["row"], "TR-JUNC")
        self.assertIn("via-link:/Linked", r["note"].split(";"))
        self.assertEqual(self.content(self.ev, r), NT.expect["recent"])
        self.assertRegex(self.run1[1], r"warning: link /Linked on volume d1p1 points to /docs")
        self.assertNotRegex(self.run1[1], r"absent\s+TR-JUNC")

    def test_junction_to_nowhere_is_skipped_not_absent(self):
        k = self.issue(_layout.skipped(self.ev), "d1p1", "/Away")
        self.assertTrue(k["reason"].startswith("pattern-through-link:/Away->/elsewhere:"), k["reason"])
        self.assertEqual((k["row"], k["priority"]), ("TR-AWAY", "P0"))
        self.assertIn("SKIPPED.tsv", self.plan[1] + self.run1[1])
        self.assertRegex(self.plan[1], r"warning: link /Away on volume d1p1 -> /elsewhere")

    def test_symlink_same_volume_and_other_volume(self):
        r = self.one(self.ev, "d1p2", "/data/app.log")
        self.assertEqual(r["row"], "TR-LNK")
        self.assertIn("via-link:/applogs", r["note"].split(";"))
        self.assertEqual(self.content(self.ev, r), ROOT_F["applog"][1])
        r = self.one(self.ev, "d1p3", "/log/secure")
        self.assertEqual(r["row"], "TR-WEB")
        self.assertIn("via-link:/weblogs", r["note"].split(";"))
        self.assertEqual(self.content(self.ev, r), VAR_F["secure"][1])

    def test_symlink_to_nowhere_is_skipped(self):
        k = self.issue(_layout.skipped(self.ev), "d1p2", "/gone-mount")
        self.assertTrue(k["reason"].startswith("pattern-through-link:/gone-mount->/nfs/share:"), k["reason"])
        self.assertEqual(k["row"], "TR-GONE")

    def test_companion_copied_and_checked(self):
        src = os.path.join(self.comp, "disk.vmem")
        r = [x for x in self.manifest(self.ev) if x["volume"] == "companion"]
        self.assertEqual([x["src_path"] for x in r], [src])
        r = r[0]
        self.assertEqual((r["row"], r["priority"], r["class"], r["dest"], r["id"]),
                         ("companion-file", "P0", "restricted", "02_extract/restricted/_companions/disk.vmem", ""))
        self.assertEqual(self.content(self.ev, r), self.mem)
        self.assertEqual(r["sha256"], sha(self.mem))
        self.assertIn("sha256-equals-intake", r["note"].split(";"))
        self.assertEqual(self.mode(self.ev, r["dest"]), 0o600)
        self.assertEqual(self.mode(self.ev, "02_extract/restricted/_companions"), 0o700)
        with open(src, "rb") as f:
            self.assertEqual(f.read(), self.mem)                # the source is only read

    def test_companion_changed_or_unhashed_fails(self):
        f = {r["src_path"]: r for r in rows(_layout.failed(self.ev)) if r["volume"] == "companion"}
        self.assertEqual(sorted(os.path.basename(p) for p in f), ["disk.nvram", "disk.vmsn"])
        self.assertEqual(f[os.path.join(self.comp, "disk.vmsn")]["reason"], "sha256-differs-from-intake:copy-removed")
        self.assertTrue(f[os.path.join(self.comp, "disk.nvram")]["reason"].startswith("no-intake-hash"))
        self.assertEqual(sorted(os.listdir(os.path.join(self.ev, "02_extract/restricted/_companions"))), ["disk.vmem"])
        for r in f.values():
            self.assertEqual((r["row"], r["priority"]), ("companion-file", "P0"))

    def test_companion_copied_by_a_paths_file_run_too(self):
        ev = make_evidence(DISK)
        case = _common.read_json(_layout.case_json(ev), None)
        src = os.path.join(self.comp, "disk.vmem")
        case["image_files"].append({"path": src, "role": "companion", "disk_index": 1})
        _common.write_json_atomic(_layout.case_json(ev), case)
        _common.write_tsv(_layout.image_hashes(ev), _layout.IMAGE_HASH_COLUMNS,
                          [(src, len(self.mem), 0, sha(self.mem), _common.now_utc(), "intake")])
        pf = os.path.join(TMP, "r1-paths.txt")
        with open(pf, "w") as f:
            f.write("d1p2\t/etc/passwd\n")
        self.assertEqual(run(extract, "run", "--evidence", ev, "--paths-file", pf, "--reason", "identity")[0], 0)
        self.assertEqual([r["dest"] for r in self.manifest(ev) if r["volume"] == "companion"],
                         ["02_extract/restricted/_companions/disk.vmem"])
        before = tree(os.path.join(ev, "02_extract"))
        self.assertEqual(run(extract, "run", "--evidence", ev, "--paths-file", pf, "--reason", "identity")[0], 0)
        after = tree(os.path.join(ev, "02_extract"))
        before.pop("hash-only.tsv", None)
        after.pop("hash-only.tsv", None)
        self.assertEqual(before, after)                         # not copied twice

    def test_everything_written_is_private(self):
        for d, dirs, files in os.walk(os.path.join(self.ev, "02_extract")):
            self.assertEqual(stat.S_IMODE(os.lstat(d).st_mode), 0o700, d)
            for name in files:
                self.assertEqual(stat.S_IMODE(os.lstat(os.path.join(d, name)).st_mode), 0o600, os.path.join(d, name))
        for path in (_layout.manifest(self.ev), _layout.failed(self.ev), _layout.skipped(self.ev), _layout.deleted(self.ev)):
            self.assertEqual(stat.S_IMODE(os.lstat(path).st_mode), 0o600, path)

    def test_journal_not_replayed_is_said(self):
        for text in (self.plan[1], self.run1[1]):
            self.assertRegex(text, r"warning: volume d1p2: .*journal was NOT replayed")
            self.assertNotRegex(text, r"warning: volume d1p3: .*journal")

    def test_plan_names_companions_and_space(self):
        self.assertRegex(self.plan[1], r"companion files .*: 3 recorded at intake")
        self.assertRegex(self.plan[1], r"space: this run adds about \d+ bytes")

    def test_run_stops_before_writing_when_space_is_short(self):
        ev = make_evidence(DISK)
        real = os.statvfs

        class Tiny(object):
            f_bavail, f_frsize = 10, 4096

        extract.os.statvfs = lambda path: Tiny()
        try:
            code, _out, err = run(extract, "run", "--evidence", ev, "--lists", "t-win", "t-lin")
            written = os.path.exists(_layout.extract_dir(ev))
            pcode, pout, _perr = run(extract, "plan", "--evidence", ev, "--lists", "t-win", "t-lin")
        finally:
            extract.os.statvfs = real
        self.assertEqual(code, 2)
        self.assertIn("are free on the evidence filesystem", err)
        self.assertIn("Nothing was written", err)
        self.assertFalse(os.path.exists(_layout.manifest(ev)))
        self.assertFalse(written)
        self.assertEqual(pcode, 0)
        self.assertIn("DOES NOT FIT", pout)

    def test_hole_probe_leaves_nothing_behind(self):
        ev = make_evidence(DISK)
        before = tree(ev)
        self.assertIn(extract.keeps_holes(ev), (True, False))
        self.assertEqual(tree(ev), before)

    def test_literal_dir(self):
        import _match
        self.assertEqual(_match.literal_dir("/var/log/**"), "/var/log")
        self.assertEqual(_match.literal_dir("/home/*/.ssh/authorized_keys"), "/home")
        self.assertEqual(_match.literal_dir("/etc/passwd"), "/etc")
        self.assertEqual(_match.literal_dir("/data/{a,b}.txt"), "/data")
        self.assertEqual(_match.literal_dir("*.log"), "")


# --------------------------------------------------------------------------- extract: single behaviours

class TestBehaviours(Base):
    def test_budget_cuts_p1_but_not_p0(self):
        ev = make_evidence(DISK, budget=30000)
        code, out, _err = run(extract, "run", "--evidence", ev, "--lists", "t-win", "t-lin", "--window")
        self.assertEqual(code, 1)
        self.assertIn("budget", out)
        m = self.manifest(ev)
        self.assertEqual([r for r in m if r["priority"] != "P0"], [])
        self.assertGreater(sum(int(r["bytes_written"]) for r in m), 30000)      # P0 is never cut
        for src in ("/docs/comp.bin", "/etc/passwd", "/$MFT", "/log/messages"):
            self.assertEqual(len([r for r in m if r["src_path"] == src]), 1, src)
        sk = {(r["volume"], r["src_path"], r["stream"]): r for r in rows(_layout.skipped(ev))}
        for key in (("d1p2", "/data/big.bin", ""), ("d1p2", "/data/app.log", ""), ("d1p1", "/ads.txt", "big"),
                    ("d1p4", "<raw:swap-volume>", ""), ("d1gap0", "<raw:gap>", ""), ("d1p1", "/docs/recent.txt", "")):
            self.assertEqual(sk[key]["reason"], "budget", key)
            self.assertEqual(sk[key]["priority"], "P1", key)
        # plan says the same without writing
        code, out, _err = run(extract, "plan", "--evidence", make_evidence(DISK, budget=30000),
                              "--lists", "t-win", "t-lin", "--window")
        self.assertRegex(out, r"budget: \d+ entries .* do not fit")

    def test_budget_large_enough_cuts_nothing(self):
        ev = make_evidence(DISK, budget=1 << 30)
        run(extract, "run", "--evidence", ev, "--lists", "t-lin")
        self.assertEqual([r for r in rows(_layout.skipped(ev)) if r["reason"] == "budget"], [])
        self.one(ev, "d1p2", "/data/big.bin")

    def test_priority_selection(self):
        ev = make_evidence(DISK)
        run(extract, "run", "--evidence", ev, "--lists", "t-win", "--priority", "P0,P1,P2")
        self.assertEqual(self.content(ev, self.one(ev, "d1p1", "/other.txt")), b"x")
        ev = make_evidence(DISK)
        run(extract, "run", "--evidence", ev, "--lists", "t-lin", "--priority", "P0")
        self.assertEqual(self.issue(_layout.skipped(ev), "d1p2", "/data/big.bin")["reason"], "priority-not-requested:P1")

    def test_entry_changed_since_listing(self):
        ev = make_evidence(DISK)
        for vid, path, col, value in (("d1p1", "/docs/comp.bin", "seq", "9"), ("d1p2", "/etc/passwd", "size", "5")):
            p = _layout.listing_tsv(ev, vid)
            data = rows(p)
            for r in data:
                if r["path"] == path:
                    r[col] = value
            _common.write_tsv(p, _layout.LISTING_COLUMNS, data)
        code, _out, _err = run(extract, "run", "--evidence", ev, "--lists", "t-win", "t-lin")
        self.assertEqual(code, 1)
        for vid, path in (("d1p1", "/docs/comp.bin"), ("d1p2", "/etc/passwd")):
            f = self.issue(_layout.failed(ev), vid, path)
            self.assertTrue(f["reason"].startswith("changed-since-listing:"), f["reason"])
            self.assertEqual([r for r in self.manifest(ev) if r["src_path"] == path], [])
        self.assertFalse(os.path.exists(os.path.join(ev, "02_extract/files/d1p1/docs/comp.bin")))
        # the listing is put right: the next run extracts the entries and drops their FAILED rows
        for v in ("d1p1", "d1p2"):
            disk = _vmdk.open_disk(DISK)
            try:
                vol = [x for x in _volumes.scan([disk]) if x.id == v][0]
                _common.write_tsv(_layout.listing_tsv(ev, v), _layout.LISTING_COLUMNS, listing_rows(vol))
            finally:
                disk.close()
        run(extract, "run", "--evidence", ev, "--lists", "t-win", "t-lin")
        for vid, path in (("d1p1", "/docs/comp.bin"), ("d1p2", "/etc/passwd")):
            self.one(ev, vid, path)
            self.no_issue(_layout.failed(ev), vid, path)
        self.issue(_layout.failed(ev), "d1p1", "/efs.bin")                  # still a failure, listed once

    def test_unreadable_range_fails_without_partial_file(self):
        tc.write(BAD["path"], BAD["blob"])
        ev = make_evidence(BAD["path"], mounts={"d1": "/"})
        with open(BAD["path"], "r+b") as f:
            f.truncate(BAD["cut"])
        try:
            write_list("t-bad", False, [("TB-ALL", "P0", "/*", "file", "no", "normal", ""),
                                        ("TB-HASH", "P0", "/z.*", "hash", "no", "normal", "")])
            code, _out, err = run(extract, "run", "--evidence", ev, "--lists", "t-bad")
            self.assertEqual(code, 1, err)
            r = self.one(ev, "d1", "/a.txt")
            self.assertEqual(self.content(ev, r), BAD_F["a"][1])
            f = self.issue(_layout.failed(ev), "d1", "/z.bin")
            self.assertRegex(f["reason"], r"^unreadable-range:\d+-\d+:")
            self.assertEqual([r for r in self.manifest(ev) if r["src_path"] == "/z.bin"], [])
            self.assertEqual(sorted(tree(os.path.join(ev, "02_extract"))), ["files/d1/a.txt", "hash-only.tsv", "unapplied-lists.json"])
            self.assertEqual(rows(_layout.hash_only(ev)), [])
            # sweep on the same damaged disk: the unreadable part is recorded, not fatal
            ind = os.path.join(ev, "ind.tsv")
            _common.write_tsv(ind, _layout.INDICATOR_COLUMNS, [("string", "intact file", "test")])
            code, out, err = run(sweep, "run", "--evidence", ev, "--indicators", ind, "--scope", "all")
            self.assertEqual(code, 0, err)
            doc = _common.read_json(_layout.sweep_summary_json(ev))
            self.assertGreater(doc["unreadable_bytes"], 0)
            self.assertTrue(doc["volumes"][0]["unreadable_ranges"])
            hits = rows(_layout.hits_tsv(ev))
            self.assertEqual([(h["where"], h["path"], h["count"]) for h in hits], [("file", "/a.txt", "50")])
            self.assertIn("could not be read", out)
        finally:
            tc.write(BAD["path"], BAD["blob"])

    def test_paths_file_with_class(self):
        ev = make_evidence(DISK)
        pf = os.path.join(ev, "paths.tsv")
        with open(pf, "w") as f:
            f.write("# application data\nd1p2\t/data/big.bin\nd1p2\t/usr/**\nd1p1\t/ADS.TXT:big\n"
                    "d1p1\t/docs/gone.txt\nd1p2\t/no/such/file\nd1p2\t/etc\n")
        code, out, err = run(extract, "run", "--evidence", ev, "--paths-file", pf, "--reason", "app data, config",
                             "--class", "restricted")
        self.assertEqual(code, 0, err)
        r = self.one(ev, "d1p2", "/data/big.bin")
        self.assertEqual((r["row"], r["class"], r["priority"]), ("manual:app data config", "restricted", "P0"))
        self.assertEqual(r["dest"], "02_extract/restricted/d1p2/data/big.bin")
        self.assertEqual(self.content(ev, r), ROOT_F["big"][1])
        self.assertEqual(self.mode(ev, r["dest"]), 0o600)
        self.assertEqual(self.mode(ev, "02_extract/restricted/d1p2/data"), 0o700)
        self.assertEqual(self.content(ev, self.one(ev, "d1p2", "/usr/bin/tool")), ROOT_F["tool"][1])
        self.assertEqual(self.content(ev, self.one(ev, "d1p1", "/ads.txt", "big")), NT.expect["ads_big"])
        self.assertEqual(self.one(ev, "d1p1", "/docs/gone.txt")["state"], "deleted")
        self.assertRegex(out, r"absent\s+d1p2\t/no/such/file")
        self.assertRegex(out, r"absent\s+d1p2\t/etc\s+\(matches only directories")
        self.assertEqual(len(self.manifest(ev)), 4)
        # quarantine class, added to the same set without touching the earlier rows
        with open(pf, "w") as f:
            f.write("d1p2\t/data/dropper.bin\n")
        code, _out, err = run(extract, "run", "--evidence", ev, "--paths-file", pf, "--reason", "payload",
                              "--class", "quarantine")
        self.assertEqual(code, 0, err)
        r = self.one(ev, "d1p2", "/data/dropper.bin")
        self.assertEqual((r["class"], r["dest"]), ("quarantine", "02_extract/quarantine/d1p2/data/dropper.bin.quarantine"))
        self.assertEqual(len(self.manifest(ev)), 5)

    def test_usage_errors(self):
        ev = make_evidence(DISK)
        self.assertEqual(run(extract, "run", "--evidence", ev)[0], 2)
        self.assertEqual(run(extract, "run", "--evidence", ev, "--lists", "no-such-list")[0], 2)
        self.assertEqual(run(extract, "run", "--evidence", ev, "--lists", "t-win", "--priority", "P9")[0], 2)
        pf = os.path.join(ev, "p.tsv")
        with open(pf, "w") as f:
            f.write("d9p9\t/x\n")
        self.assertEqual(run(extract, "run", "--evidence", ev, "--paths-file", pf, "--reason", "r")[0], 2)
        self.assertEqual(run(extract, "run", "--evidence", ev, "--paths-file", pf)[0], 2)
        self.assertEqual(run(extract, "plan", "--evidence", make_evidence(DISK, window=None), "--window")[0], 2)
        os.remove(_layout.listing_tsv(ev, "d1p1"))
        self.assertEqual(run(extract, "plan", "--evidence", ev, "--lists", "t-win")[0], 2)
        self.assertEqual(run(extract)[0], 2)
        self.assertFalse(os.path.exists(_layout.manifest(ev)))

    def test_shipped_lists_load(self):
        names = sorted(f[:-4] for f in os.listdir(os.path.dirname(_layout._real_artifact_list("x"))) if f.endswith(".tsv"))
        self.assertIn("windows", names)
        rules = extract.load_rules(names)
        self.assertGreater(len(rules), 100)
        self.assertEqual(len(set(r.row for r in rules)), len(rules))

    def test_cli_isolated_mode(self):
        ev = make_evidence(DISK)
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "extract.py"), "plan", "--evidence", ev,
                            "--lists", "windows", "linux", "--window"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("priority P0", p.stdout)
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "sweep.py"), "run", "--help"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("NOT mapped", p.stdout)
        # every entry script records its invocation in the evidence set's action log
        ind = os.path.join(TMP, "indicators-cli.tsv")
        _common.write_tsv(ind, _layout.INDICATOR_COLUMNS, INDICATORS[5:6])
        for script, args in (("sweep.py", ["run", "--evidence", ev, "--indicators", ind]),
                             ("peek.py", ["--help"]),
                             ("peek.py", ["no-such-command", "--evidence", ev]),
                             ("listing.py", ["run", "--evidence", ev])):
            p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, script)] + args,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            self.assertNotIn("Traceback", p.stderr, script)
        log = rows(_layout.actions_tsv(ev))
        self.assertEqual([(r[_common.ACTION_COLUMNS[1]], r[_common.ACTION_COLUMNS[2]]) for r in log],
                         [("extract.py", "plan"), ("sweep.py", "run"), ("peek.py", "no-such-command"),
                          ("listing.py", "run")])
        self.assertEqual(log[0][_common.ACTION_COLUMNS[4]], "0")
        self.assertNotEqual(log[3][_common.ACTION_COLUMNS[4]], "0")      # probe not done: refused, and logged
        self.assertEqual(stat.S_IMODE(os.lstat(_layout.actions_tsv(ev)).st_mode), 0o600)
        self.assertFalse(os.path.exists(os.path.join(SCRIPTS, "__pycache__")))

    def test_listing_format_matches_listing_py(self):
        try:
            import listing
        except Exception as x:                  # written by another stage; absent in a partial checkout
            self.skipTest("listing.py not importable: %s" % x)
        disk = _vmdk.open_disk(DISK)
        try:
            for vol in [v for v in _volumes.scan([disk]) if v.supported]:
                got = []
                (listing.list_ntfs if vol.fstype == "ntfs" else listing.list_ext)(
                    vol, got.append, listing.Days(), lambda n: None)
                self.assertEqual([tuple(r) for r in got], listing_rows(vol), vol.id)
        finally:
            disk.close()


# --------------------------------------------------------------------------- sweep

INDICATORS = [
    ("ip", "10.66.77.88", "ticket 1"),              # 1  unallocated (and not inside 110.66.77.88 / 10.66.77.889)
    ("name", "EvilHost-Alpha", "ticket 1"),         # 2  ASCII in a file, other letter case
    ("name", "badactor.example", "ticket 2"),       # 3  UTF-16LE in a file
    ("string", "resident file", "note"),            # 4  resident data, inside $MFT
    ("string", "ZZ-UNALLOC-MARK", "note"),          # 5  unallocated
    ("account", "svc-backup", "note"),              # 6  ext file
    ("string", "SWAPTOKEN-123", "note"),            # 7  swap
    ("string", "GAPDATA-XYZ", "note"),              # 8  gap after the last partition
    ("port", "4444", "note"),                       # 9  not searchable
    ("string", "ab", "note"),                       # 10 too short
    ("path", "/opt/Evil/run.sh", "note"),           # 11 stored with backslashes
    ("string", "VARLOG-NEEDLE", "note"),            # 12 second ext volume
    ("hash", HASH_HEX, "note"),                     # 13 upper case on NTFS, lower case on ext
    ("string", "never-present-anywhere", "note"),   # 14 no hit
    ("string", "Z-UNALLOC-M", "note"),              # 15 contained in indicator 5
]


def sweep_evidence(*extra, scope="all"):
    ev = make_evidence(DISK)
    ind = os.path.join(TMP, "indicators-%d.tsv" % _counter[0])
    _common.write_tsv(ind, _layout.INDICATOR_COLUMNS, INDICATORS)
    res = run(sweep, "run", "--evidence", ev, "--indicators", ind, "--scope", scope, *extra)
    return ev, res


class TestSweep(Base):
    @classmethod
    def setUpClass(cls):
        cls.ev, cls.res = sweep_evidence("--carve")
        cls.hits = rows(_layout.hits_tsv(cls.ev))

    def by(self, index: int) -> list:
        return [h for h in self.hits if h["indicator_index"] == str(index)]

    def test_exit_and_columns(self):
        self.assertEqual(self.res[0], 0, self.res)
        self.assertEqual(_common.tsv_header(_layout.hits_tsv(self.ev)), _layout.HIT_COLUMNS)
        st = _common.load_progress(self.ev)["stages"]["sweep"]
        self.assertEqual(st["status"], "done")

    def test_ascii_hit_in_file_ignores_case(self):
        h = self.by(2)
        self.assertEqual([(x["volume"], x["where"], x["id"], x["path"], x["count"]) for x in h],
                         [("d1p1", "file", "50", "/docs/note.bin", "1")])

    def test_utf16_hit_in_file(self):
        h = self.by(3)
        self.assertEqual([(x["volume"], x["where"], x["id"], x["path"], x["count"]) for x in h],
                         [("d1p1", "file", "50", "/docs/note.bin", "1")])

    def test_resident_data_is_attributed_to_its_record(self):
        h = self.by(4)
        self.assertEqual(sorted((x["where"], x["id"], x["path"]) for x in h),
                         [("file", "16", "/resident.txt")])

    def test_unallocated_hits(self):
        ip = self.by(1)
        self.assertEqual([(x["volume"], x["where"], x["id"], x["count"]) for x in ip], [("d1p1", "unallocated", "", "1")])
        self.assertEqual(int(ip[0]["offset"]), FREE_A * CL + 100 + len(b"callback to "))
        self.assertEqual([(x["where"], x["count"]) for x in self.by(5)], [("unallocated", "1")])
        self.assertEqual([(x["where"], x["count"]) for x in self.by(15)], [("unallocated", "1")])

    def test_ext_swap_gap_hits(self):
        self.assertEqual([(x["volume"], x["where"], x["id"], x["path"]) for x in self.by(6)],
                         [("d1p2", "file", str(ROOT_F["passwd"][0]), "/etc/passwd")])
        self.assertEqual([(x["volume"], x["where"], x["count"]) for x in self.by(7)], [("d1p4", "raw", "1")])
        self.assertEqual([(x["volume"], x["where"]) for x in self.by(8)], [("d1gap1", "raw")])
        self.assertEqual([(x["volume"], x["where"], x["path"], x["count"]) for x in self.by(12)],
                         [("d1p3", "file", "/log/messages", "3")])
        self.assertEqual([(x["volume"], x["where"], x["path"]) for x in self.by(11)],
                         [("d1p2", "file", "/data/dropper.bin")])
        self.assertEqual(sorted((x["volume"], x["where"], x["path"]) for x in self.by(13)),
                         [("d1p1", "file", "/docs/note.bin"), ("d1p2", "file", "/data/dropper.bin")])
        self.assertEqual(self.by(14), [])

    def test_unsearchable_indicators_are_recorded(self):
        doc = _common.read_json(_layout.sweep_summary_json(self.ev))
        self.assertEqual([(s["index"], s["kind"]) for s in doc["indicators_not_searched"]], [(9, "port"), (10, "string")])
        self.assertEqual(self.by(9) + self.by(10), [])
        self.assertEqual(doc["scope"], "all")
        self.assertEqual(doc["unreadable_bytes"], 0)
        self.assertEqual(sorted(v["volume"] for v in doc["volumes"]),
                         ["d1gap0", "d1gap1", "d1p1", "d1p2", "d1p3", "d1p4"])
        self.assertGreater(doc["bytes_searched"], 10 * MIB)
        self.assertIn("no hit for indicator(s): 14", self.res[1])

    def test_no_matched_text_in_outputs(self):
        texts = [self.res[1], self.res[2]]
        for name in os.listdir(_layout.sweep_dir(self.ev)):
            if name != "indicators.tsv":
                with open(os.path.join(_layout.sweep_dir(self.ev), name), "rb") as f:
                    texts.append(f.read().decode("utf-8", "replace"))
        with open(_layout.manifest(self.ev), "rb") as f:
            texts.append(f.read().decode())
        with open(_layout.progress_path(self.ev) if hasattr(_layout, "progress_path") else
                  _common.progress_path(self.ev), "rb") as f:
            texts.append(f.read().decode())
        blob = "\n".join(texts).lower()
        for kind, value, _src in INDICATORS:
            if kind != "port" and len(value) > 2:
                self.assertNotIn(value.lower(), blob, value)

    def test_indicators_copied_with_mode_600(self):
        p = _layout.indicators_tsv(self.ev)
        self.assertEqual(stat.S_IMODE(os.lstat(p).st_mode), 0o600)
        self.assertEqual([(r["kind"], r["value"]) for r in rows(p)], [(k, v) for k, v, _s in INDICATORS])

    def test_carve(self):
        doc = _common.read_json(_layout.carve_summary_json(self.ev))
        self.assertEqual(doc["result"], "saved")
        self.assertFalse(doc["cap_reached"])
        m = [r for r in self.manifest(self.ev) if r["row"].startswith("sweep:")]
        self.assertEqual(len(m), 3)                             # NTFS free space (merged), swap, gap
        self.assertEqual(doc["files_saved"], 3)
        self.assertEqual(doc["bytes_saved"], sum(int(r["bytes_written"]) for r in m))
        by_vol = {r["volume"]: r for r in m}
        nt = by_vol["d1p1"]
        self.assertEqual(nt["row"], "sweep:1,sweep:5,sweep:15")  # overlapping windows merged into one file
        self.assertEqual((nt["class"], nt["state"]), ("restricted", "unallocated"))
        data = self.content(self.ev, nt)
        self.assertIn(b"10.66.77.88:443 then ZZ-UNALLOC-MARK", data)
        start = FREE_A * CL + 100 + len(b"callback to ") - 4096
        self.assertEqual(nt["dest"], "02_extract/raw/d1p1/carve/d1p1-off%012d-len%d.bin" % (start, len(data)))
        self.assertEqual(data, bytes(NT.buf[start:start + len(data)]))
        self.assertEqual(self.mode(self.ev, nt["dest"]), 0o600)
        self.assertEqual(self.mode(self.ev, "02_extract/raw/d1p1/carve"), 0o700)
        self.assertIn(b"SWAPTOKEN-123", self.content(self.ev, by_vol["d1p4"]))
        self.assertEqual(by_vol["d1p4"]["state"], "raw")
        self.assertIn(b"GAPDATA-XYZ", self.content(self.ev, by_vol["d1gap1"]))
        # hits inside files are not carved
        self.assertFalse(os.path.exists(os.path.join(self.ev, "02_extract/raw/d1p2")))

    def test_carve_again_adds_nothing(self):
        ev, res = sweep_evidence("--carve")
        before = tree(os.path.join(ev, "02_extract"))
        m1 = self.manifest(ev)
        ind = _layout.indicators_tsv(ev)
        self.assertEqual(run(sweep, "run", "--evidence", ev, "--indicators", ind, "--scope", "all", "--carve")[0], 0)
        self.assertEqual(tree(os.path.join(ev, "02_extract")), before)
        self.assertEqual(self.manifest(ev), m1)
        self.assertEqual(stat.S_IMODE(os.lstat(ind).st_mode), 0o600)

    def test_carve_cap(self):
        ev, res = sweep_evidence("--carve", "--carve-cap-mb", 0)
        self.assertEqual(res[0], 0, res)
        doc = _common.read_json(_layout.carve_summary_json(ev))
        self.assertTrue(doc["cap_reached"])
        self.assertEqual((doc["result"], doc["bytes_saved"], doc["files_saved"]), ("empty", 0, 0))
        self.assertEqual(sum(v["windows_not_saved_cap"] for v in doc["per_volume"]), 3)
        self.assertFalse(os.path.exists(_layout.manifest(ev)))
        self.assertFalse(os.path.exists(_layout.extract_dir(ev)))
        self.assertGreater(doc["hits_outside_files"], 0)

    def test_scope_files_and_empty_carve_summary(self):
        ev, res = sweep_evidence("--carve", scope="files")
        self.assertEqual(res[0], 0, res)
        hits = rows(_layout.hits_tsv(ev))
        self.assertEqual(sorted(set(h["where"] for h in hits)), ["file"])
        self.assertEqual(sorted(set(h["volume"] for h in hits)), ["d1p1", "d1p2", "d1p3"])
        self.assertEqual([h for h in hits if h["indicator_index"] in ("1", "5", "7", "8")], [])
        doc = _common.read_json(_layout.carve_summary_json(ev))
        self.assertEqual((doc["result"], doc["scope"], doc["bytes_saved"], doc["hits_outside_files"]),
                         ("empty", "files", 0, 0))
        self.assertGreater(doc["bytes_searched"], 0)
        self.assertGreater(doc["hits"]["file"], 0)
        self.assertFalse(os.path.exists(_layout.manifest(ev)))
        summary = _common.read_json(_layout.sweep_summary_json(ev))
        self.assertEqual(sorted(v["volume"] for v in summary["volumes_not_searched"]), ["d1gap0", "d1gap1", "d1p4"])
        nt = [v for v in summary["volumes"] if v["volume"] == "d1p1"][0]
        self.assertLessEqual(nt["bytes_searched"], ALLOC_END * CL)     # free space was not read

    def test_both_engines_agree(self):
        a = rows(_layout.hits_tsv(sweep_evidence("--engine", "find")[0]))
        b = rows(_layout.hits_tsv(sweep_evidence("--engine", "regex")[0]))
        self.assertEqual(a, b)
        self.assertEqual(a, self.hits)
        self.assertIn(_common.read_json(_layout.sweep_summary_json(self.ev))["engine"], ("find", "regex"))

    def test_hit_across_block_boundary(self):
        needles = sweep.load_indicators(_layout.indicators_tsv(self.ev))[1]
        for engine in (sweep.FindEngine(needles), sweep.RegexEngine(needles)):
            class Vol(object):
                size = 3 * sweep.BLOCK
                data = bytearray(size)

                def read(self, off, n, strict=True):
                    return bytes(self.data[off:off + n])
            v = Vol()
            v.data[sweep.BLOCK - 5:sweep.BLOCK + 10] = b"ZZ-unalloc-MARK"
            v.data[2 * sweep.BLOCK - 3:2 * sweep.BLOCK + 19] = "10.66.77.88".encode("utf-16-le")
            v.data[100:104] = b"\x01\x02\x03\x04"
            scan = sweep.VolumeScan(v, engine, max(nd.n for nd in needles) + 1)
            scan.run([(0, v.size)], lambda n: None)
            self.assertEqual({k: list(a) for k, a in scan.hits.items()},
                             {5: [sweep.BLOCK - 5], 15: [sweep.BLOCK - 4], 1: [2 * sweep.BLOCK - 3]}, engine.name)

    def test_usage_errors(self):
        ev = make_evidence(DISK)
        bad = os.path.join(ev, "bad.tsv")
        _common.write_tsv(bad, _layout.INDICATOR_COLUMNS, [("colour", "blue", "x")])
        self.assertEqual(run(sweep, "run", "--evidence", ev, "--indicators", bad)[0], 2)
        _common.write_tsv(bad, _layout.INDICATOR_COLUMNS, [("port", "80", "x")])
        self.assertEqual(run(sweep, "run", "--evidence", ev, "--indicators", bad)[0], 2)
        self.assertEqual(run(sweep, "run", "--evidence", ev, "--indicators", os.path.join(ev, "none.tsv"))[0], 2)
        self.assertFalse(os.path.exists(_layout.hits_tsv(ev)))


class TestSweepRound1(Base):
    """Review round 1: a disk without a partition table is read once; files that hold an
    indicator and were not collected are listed; listing.py says when a journal was not replayed."""

    def test_table_less_disk_is_searched_once(self):
        img = bytearray(MIB) + bytes(NT.buf) + bytearray(MIB)
        img[0:SECTOR] = tc.mbr_sector([])                       # boot sector, empty partition table
        img[len(img) - MIB + 70000:len(img) - MIB + 70011] = b"GAPDATA-XYZ"
        d = os.path.join(TMP, "lost")
        os.mkdir(d)
        ev = make_evidence(tc.flat_disk(d, "lost", bytes(img)), mounts={})
        ind = os.path.join(TMP, "indicators-lost.tsv")
        _common.write_tsv(ind, _layout.INDICATOR_COLUMNS, INDICATORS)
        res = run(sweep, "run", "--evidence", ev, "--indicators", ind, "--scope", "all")
        self.assertEqual(res[0], 0, res)
        doc = _common.read_json(_layout.sweep_summary_json(ev))
        self.assertEqual(sorted(v["volume"] for v in doc["volumes"]), ["d1gap0", "d1gap1", "d1lost0"])
        self.assertEqual([(v["volume"], v["kind"]) for v in doc["volumes_not_searched"]], [("d1", "whole-disk")])
        self.assertIn("covered by the volumes found on this disk", doc["volumes_not_searched"][0]["reason"])
        self.assertEqual(doc["bytes_searched"], len(img))       # every byte once, not twice
        hits = rows(_layout.hits_tsv(ev))
        self.assertEqual([(h["volume"], h["where"], h["count"]) for h in hits if h["indicator_index"] == "8"],
                         [("d1gap1", "raw", "1")])
        self.assertEqual([(h["volume"], h["where"], h["count"]) for h in hits if h["indicator_index"] == "1"],
                         [("d1lost0", "unallocated", "1")])
        self.assertFalse([h for h in hits if h["volume"] == "d1"])

    def test_hit_files_not_collected(self):
        ev, res = sweep_evidence()
        self.assertEqual(res[0], 0, res)
        p = _layout.hit_files_tsv(ev)
        self.assertEqual(os.path.relpath(p, ev), "04_sweep/hit-files-not-collected.tsv")
        self.assertEqual(_common.tsv_header(p), ["volume", "id", "path", "indicators", "hits"])
        self.assertEqual(stat.S_IMODE(os.lstat(p).st_mode), 0o600)
        got = [(r["volume"], r["id"], r["path"], r["indicators"], r["hits"]) for r in rows(p)]
        self.assertEqual(got, [("d1p1", "50", "/docs/note.bin", "2,3,13", "3"),
                               ("d1p1", "16", "/resident.txt", "4", got[1][4]),
                               ("d1p2", str(ROOT_F["dropper"][0]) if "dropper" in ROOT_F else got[2][1],
                                "/data/dropper.bin", "11,13", "2"),
                               ("d1p2", str(ROOT_F["passwd"][0]), "/etc/passwd", "6", "1"),
                               ("d1p3", got[4][1], "/log/messages", "12", "3")])
        doc = _common.read_json(_layout.sweep_summary_json(ev))
        self.assertEqual((doc["hit_files"], doc["hit_files_not_collected"]), (5, 5))
        self.assertIn("/docs/note.bin", res[1])
        self.assertIn("04_sweep/hit-files-not-collected.tsv", res[1])
        # collect two of them, sweep again: only the other three are left
        pf = os.path.join(TMP, "hitfiles-paths.txt")
        with open(pf, "w") as f:
            f.write("d1p1\t/docs/note.bin\nd1p2\t/etc/passwd\n")
        self.assertEqual(run(extract, "run", "--evidence", ev, "--paths-file", pf, "--reason", "indicator hit")[0], 0)
        ind = _layout.indicators_tsv(ev)
        res = run(sweep, "run", "--evidence", ev, "--indicators", ind, "--scope", "all")
        self.assertEqual(res[0], 0, res)
        self.assertEqual([(r["volume"], r["path"]) for r in rows(p)],
                         [("d1p1", "/resident.txt"), ("d1p2", "/data/dropper.bin"), ("d1p3", "/log/messages")])
        doc = _common.read_json(_layout.sweep_summary_json(ev))
        self.assertEqual((doc["hit_files"], doc["hit_files_not_collected"]), (5, 3))
        for kind, value, _src in INDICATORS:                    # paths only, never the matched text
            if kind != "port" and len(value) > 2:
                with open(p, "rb") as f:
                    self.assertNotIn(value.lower().encode(), f.read().lower(), value)

    def test_listing_says_journal_not_replayed(self):
        import listing
        disk = _vmdk.open_disk(DISK)
        try:
            off = [v for v in _volumes.scan([disk]) if v.id == "d1p2"][0].backing[0]["offset"]
        finally:
            disk.close()
        img = bytearray(IMG)
        sb = off + 1024 + 0x60                                  # s_feature_incompat
        img[sb:sb + 4] = struct.pack("<I", struct.unpack_from("<I", img, sb)[0] | 0x4)   # needs_recovery
        d = os.path.join(TMP, "jnl")
        os.mkdir(d)
        ev = make_evidence(tc.flat_disk(d, "jnl", bytes(img)))
        _common.write_json_atomic(_layout.disks_json(ev), {"disks": []})
        _common.stage_finish(ev, "probe")
        res = run(listing, "run", "--evidence", ev, "--force")
        self.assertEqual(res[0], 0, res)
        doc = _common.read_json(_layout.listing_json(ev, "d1p2"))
        self.assertIs(doc["needs_recovery"], True)
        self.assertIs(doc["journal_replayed"], False)
        self.assertIn("before replay", doc["journal_note"])
        other = _common.read_json(_layout.listing_json(ev, "d1p3"))
        self.assertNotIn("journal_note", other)
        self.assertNotIn("journal_replayed", other)
        self.assertEqual(res[1].count("journal NOT replayed"), 1)
        self.assertEqual(stat.S_IMODE(os.lstat(_layout.listing_dir(ev)).st_mode), 0o700)


# --------------------------------------------------------------------------- review round 3

def class_files(ev: str) -> set:
    """Every file under the four class directories, without the runs sidecars."""
    out = set()
    for area in ("files", "restricted", "quarantine", "raw"):
        for rel in tree(os.path.join(ev, "02_extract", area)):
            if not rel.endswith(".runs.tsv"):
                out.add("02_extract/%s/%s" % (area, rel))
    return out


def brute(rules: list, is_ext: bool, prefix: str, names: list) -> set:
    """What VolumeMatcher.paths must return, computed the slow way: every rule against every name."""
    out = set()
    for r in rules:
        if r.kind not in ("file", "hash") or not (r.ci or is_ext):
            continue
        for n in names:
            if r.rx.match(prefix + n) is not None:
                out.add(r.order)
    return out


KEY_PATHS = [
    # (list, path, row that must match)
    ("windows", "/Apps/Exchange/keys/partner-a/server.pem", "W-KEY-01"),
    ("windows", "/Users/op1/Desktop/cert/site.PFX", "W-KEY-01"),
    ("windows", "/Users/op1/Documents/keys/login.ppk", "W-KEY-01"),
    ("windows", "/Data/app/conf/truststore.jks", "W-KEY-01"),
    ("windows", "/Data/pgp/partner-a-secret.asc", "W-KEY-02"),
    ("windows", "/Users/op1/AppData/Roaming/gnupg/private-keys-v1.d/ABCDEF.key", "W-KEY-03"),
    ("windows", "/Data/pgp/home/secring.gpg", "W-KEY-04"),
    ("windows", "/Backup/keys/id_rsa", "W-KEY-05"),
    ("windows", "/Users/op1/Documents/vault.kdbx", "W-KEY-06"),
    ("windows", "/Data/pgp/passphrase.txt", "W-KEY-07"),
    ("windows", "/Data/app/db-password.properties", "W-KEY-08"),
    ("windows", "/Apps/appserver/domains/d1/config/admin-keyfile", "W-KEY-09"),
    ("windows", "/Users/op1/AppData/Roaming/MySQL/Workbench/connections.xml", "W-KEY-10"),
    ("windows", "/Tools/PortableBrowser/profile/logins.json", "W-KEY-11"),
    ("windows", "/Users/op1/Documents/NetSarang Computer/7/Xshell/Sessions/host-a.xsh", "W-KEY-12"),
    ("windows", "/Users/op1/Documents/MobaXterm.ini", "W-KEY-13"),
    ("windows", "/Users/op1/AppData/Roaming/MySQL/Workbench/sql_history/2026-01-01", "W-KEY-14"),
    ("windows", "/Users/op1/AppData/Roaming/Mozilla/Firefox/Profiles/ab12.default/key4.db", "W-WEB-06"),
    ("windows", "/Users/op1/AppData/Roaming/Mozilla/Firefox/Profiles/ab12.default/places.sqlite-wal", "W-WEB-06"),
    ("windows", "/Users/op1/AppData/Local/Google/Chrome/User Data/Default/Login Data", "W-WEB-04"),
    ("windows", "/Windows/ServiceProfiles/NetworkService/AppData/Local/Google/Chrome/User Data/Default/History", "W-WEB-04"),
    ("windows", "/Users/op1/AppData/Local/Microsoft/Edge/User Data/Default/Network/Cookies", "W-WEB-05"),
    ("windows", "/Users/op1/AppData/Local/Google/Chrome/User Data/Local State", "W-WEB-11"),
    ("windows", "/Users/op1/AppData/Local/BraveSoftware/Brave-Browser/User Data/Default/Login Data", "W-WEB-12"),
    ("windows", "/Windows/ServiceProfiles/LocalService/AppData/Roaming/Microsoft/Protect/S-1-5-19/key", "W-CRED-02"),
    ("windows", "/Windows/System32/config/systemprofile/AppData/Local/Microsoft/Credentials/ABCD", "W-CRED-03"),
    ("linux", "/home/app/gateway/keys/partner-a/key.pem", "L-KEY-01"),
    ("linux", "/opt/app/conf/server.keystore", "L-KEY-01"),
    ("linux", "/home/app/pgp/partner-a-private.asc", "L-KEY-02"),
    ("linux", "/home/app/.gnupg/secring.gpg", "L-KEY-03"),
    ("linux", "/srv/keys/gpghome/pubring.kbx", "L-KEY-04"),
    ("linux", "/root/backup/id_ed25519", "L-KEY-05"),
    ("linux", "/home/app/scripts/deploy_rsa", "L-KEY-06"),
    ("linux", "/home/app/pgp/passphrase", "L-KEY-07"),
    ("linux", "/home/app/conf/mail-password.conf", "L-KEY-08"),
    ("linux", "/home/app/.asadminpass", "L-KEY-09"),
    ("linux", "/opt/appserver/domains/d1/config/domain-passwords", "L-KEY-09"),
    ("linux", "/home/dev/.local/share/DBeaverData/workspace6/General/.dbeaver/data-sources.json", "L-KEY-10"),
    ("linux", "/home/dev/.pki/nssdb/key4.db", "L-KEY-11"),
    ("linux", "/home/dev/.config/remmina/remmina.pref", "L-KEY-12"),
    ("linux", "/home/dev/.mozilla/firefox/ab12.default/logins.json", "L-KEY-13"),
]
NOT_KEY_PATHS = [
    ("linux", "/srv/repo/.git/objects/pack/pack-1234.rev"),
    ("linux", "/usr/lib/gnupg/gpg-agent-helper.bin"),
    ("linux", "/etc/passwd"),
    ("linux", "/home/app/mailbox/partner-a/inbox/order-0001.gpg"),
    ("windows", "/Windows/System32/PasswordOnWakeSettingFlyout.exe"),
    ("windows", "/Program Files/App/keyboard.dll"),
]


class TestRound3Matcher(Base):
    def setUp(self):
        self.names = sorted(f[:-4] for f in os.listdir(os.path.dirname(_layout._real_artifact_list("x")))
                            if f.endswith(".tsv"))
        self.rules = extract.load_rules(self.names)

    def test_bucketed_matcher_equals_one_regex_per_rule(self):
        paths = [p for _l, p, _r in KEY_PATHS] + [p for _l, p in NOT_KEY_PATHS] + [
            "/", "/pagefile.sys", "/swapfile", "/Windows/System32/winevt/Logs/Security.evtx", "/WINDOWS/system32/config/SAM",
            "/Users/op1/NTUSER.DAT", "/users/OP1/ntuser.dat.LOG1", "/var/log/secure-20260101", "/var/log/audit/audit.log.1",
            "/etc/ssh/sshd_config", "/home/op1/.ssh/authorized_keys", "/root/.bash_history", "/opt/app/logs/app.log",
            "/Program Files (x86)/App/bin/tool.exe", "/Program Files/App/logs/x.log", "/ProgramData/App/LogFiles/x.txt",
            "/inetpub/logs/LogFiles/W3SVC1/u_ex260101.log", "/$Recycle.Bin/S-1-5-21-1/$R123.exe", "/bin/ls", "/lib64/libc.so.6",
            "/u01/app/oracle/diag/alert.log", "/tmp/.x/payload", "/dev/shm/a", "/boot/vmlinuz", "/srv/www/site/index.php",
            "/home/op1/.config/systemd/user/a.service", "/Users/op1/Downloads/a.zip", "/Windows/Temp/a.bat",
            "/Users/op1/AppData/Roaming/AnyDesk/ad.trace", "relative/name.pem", "/a,b/c.key", "/x/y/z/.gnupg/random_seed"]
        import _match
        # one path made from every alternative of every shipped pattern, in three spellings
        made = set()
        for r in self.rules:
            if r.kind in ("file", "hash"):
                for alt in _match.expand_braces(r.pattern):
                    p1 = alt.replace("**", "a/b").replace("*", "x").replace("?", "y")
                    made.update((p1, p1.upper(), p1.replace("/a/b/", "/"), p1 + ".bak", "/top" + p1))
        self.assertGreater(len(made), 1500)
        paths += sorted(made)
        paths += ["/Users/op1/Documents/site.\u212aEY", "/U\u017fers/op1/NTUSER.DAT", "/\u212a/x.pem", "/data/\u00e9t\u00e9.pem"]
        for is_ext, prefix in ((False, ""), (True, ""), (True, "/home/app"), (True, "/var")):
            vm = _match.VolumeMatcher(self.rules, is_ext, prefix)
            total = 0
            for path in paths:
                got = set(r.order for r, _i in vm.paths([prefix + path]))
                total += len(got)
                self.assertEqual(got, brute(self.rules, is_ext, prefix, [path]), (is_ext, prefix, path))
            self.assertGreater(total, 1500)
            # two names of one entry: every rule once, with the index of the name it matched
            hits = vm.paths([prefix + "/nothing/here", prefix + "/home/op1/.ssh/id_rsa"])
            self.assertTrue(hits or not is_ext)
            self.assertEqual(set(i for _r, i in hits) - {1}, set())
            self.assertEqual(len(hits), len(set(r.order for r, _i in hits)))

    def test_window_shortcut_never_changes_the_answer(self):
        import _match
        start, end = _match.parse_time(WINDOW[0]), _match.parse_time(WINDOW[1])
        values = ["", "garbage", "2020-13-45T00:00:00Z", "2020-09-15", "2020-09-15 10:00:00", "2020-09-15T10:00:00.1234567Z",
                  "2020-09-15T10:00Z", " 2020-09-15T10:00:00Z", "0999-01-01T00:00:00Z", "9999-12-31T23:59:59Z",
                  "1601-01-01T00:00:00Z", "2020-9-15T10:00:00Z"]
        for t in (start, end):
            for d in (-86401, -86400, -1, -0.5, 0, 0.5, 1, 86399, 86400, 86401):
                values.append(_common.utc_iso(int(t + d)))
                values.append(_common.utc_iso(int(t + d))[:-1] + ".5Z")
        for v in values:
            t = _match.parse_time(v)
            want = t is not None and start <= t <= end
            for col, idx in (("mtime", 0), ("fn_crtime", 0), ("atime", 1)):
                got = _match.times_in_window({col: v}, start, end)
                self.assertEqual(got[idx] == [col], want, v)
                self.assertEqual(got[1 - idx], [], v)
        self.assertTrue(any(_match.times_in_window({"mtime": v}, start, end)[0] for v in values))
        # a window the shortcut cannot describe is still answered by parsing
        self.assertEqual(_match.times_in_window({"mtime": "2020-09-15T10:00:00Z"}, -1e18, 1e18), (["mtime"], []))

    def test_first_components_and_basename_patterns(self):
        import _match
        fc, bp = _match.first_components, _match.basename_pattern
        self.assertEqual(fc("/var/log/**"), ["var"])
        self.assertEqual(fc("/{bin,sbin}/**"), ["bin", "sbin"])
        self.assertEqual(fc("/{Users/*,Windows/Temp}/x"), ["Users", "Windows"])
        for pat in ("/**/x", "/Program Files*/x", "/{a,b}c/x", "/{,x}/y", "/{swap,swap.*}", "/*/x", "/\\{a/x"):
            self.assertIsNone(fc(pat), pat)
        self.assertEqual(_match.expand_braces("x{a,b{c,d}}y{,z}"), ["xay", "xayz", "xbcy", "xbcyz", "xbdy", "xbdyz"])
        self.assertEqual(_match.expand_braces("/a/b"), ["/a/b"])
        self.assertRaises(ValueError, _match.expand_braces, "/a/{b,c")
        self.assertEqual(bp("/**/*.pem"), "/*.pem")
        self.assertEqual(bp("/**/{a,b}.key"), "/{a,b}.key")
        for pat in ("/**/.ssh/*", "/**/x/**", "/a/**/x", "/**/{.aws/credentials,.netrc}", "/**/", "/**/a\\*"):
            self.assertIsNone(bp(pat), pat)

    def test_key_material_rows(self):
        import _match
        by_list = {}
        for name in ("windows", "linux"):
            rs = [r for r in self.rules if r.list == name]
            by_list[name] = (rs, _match.VolumeMatcher(rs, True, ""))
        for name, path, want in KEY_PATHS:
            hits = [r for r, _i in by_list[name][1].paths([path])]
            self.assertIn(want, [r.row for r in hits], (path, [r.row for r in hits]))
            # whatever else matches, the entry lands in restricted/
            self.assertIn("yes", [r.secret for r in hits if r.kind != "hash"], path)
        for name, path in NOT_KEY_PATHS:
            hits = [r.row for r, _i in by_list[name][1].paths([path]) if "-KEY-" in r.row]
            self.assertEqual(hits, [], path)
        for rs, _vm in by_list.values():
            for r in rs:
                if "-KEY-" in r.row:
                    self.assertEqual((r.secret, r.kind), ("yes", "file"), r.row)
                    self.assertIn(r.priority, ("P0", "P1"), r.row)
                    # "this name anywhere" rows without a size limit are P0; P1 rows carry one
                    self.assertEqual(r.max_size is None, r.priority == "P0", r.row)
        web = dict((r.row, r) for r in by_list["windows"][0] if r.row.startswith("W-WEB-"))
        for rid in ("W-WEB-04", "W-WEB-05", "W-WEB-06", "W-WEB-11", "W-WEB-12"):
            self.assertEqual((web[rid].priority, web[rid].secret), ("P1", "yes"), rid)


R3_SECRET = [("T3-KEY", "P2", "/**/recent.*", "file", "yes", "normal", ""),
             ("T3-LOGS", "P2", "/**/*.log1", "file", "quarantine", "normal", "")]


class TestRound3(Base):
    def consistent(self, ev: str) -> None:
        """file on disk <=> manifest row."""
        dests = [r["dest"] for r in self.manifest(ev)]
        self.assertEqual(len(dests), len(set(dests)))
        self.assertEqual(class_files(ev), set(dests))

    # -- I-1: the class does not depend on what selected the file
    def test_window_file_matching_a_secret_row_is_restricted(self):
        write_list("t3-secret", True, R3_SECRET)
        ev = make_evidence(DISK)
        code, _out, err = run(extract, "run", "--evidence", ev, "--lists", "t3-secret", "--window")
        self.assertEqual(code, 0, err)
        for vol, src in (("d1p1", "/docs/recent.txt"), ("d1p2", "/data/recent.log")):
            r = self.one(ev, vol, src)
            # T3-KEY is P2 and was not requested: the window rule selected the file, the row set its class
            self.assertEqual((r["class"], r["row"], r["priority"]), ("restricted", "window,T3-KEY", "P1"), src)
            self.assertTrue(r["dest"].startswith("02_extract/restricted/"), r["dest"])
        self.consistent(ev)

    def test_secret_row_of_an_earlier_run_sets_the_class_of_later_runs(self):
        write_list("t3-secret", True, R3_SECRET)
        write_list("t3-hive", True, [("T3-HIVE", "P0", "/hive.dat", "file", "no", "normal", "")])
        ev = make_evidence(DISK)
        # run 1 applies the list with the secret rows; nothing of it is requested (P2)
        self.assertEqual(run(extract, "run", "--evidence", ev, "--lists", "t3-secret")[0], 0)
        self.assertEqual(self.manifest(ev), [])
        # run 2: only the window rule
        code, _out, err = run(extract, "run", "--evidence", ev, "--window")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.one(ev, "d1p1", "/docs/recent.txt")["class"], "restricted")
        self.assertEqual(self.one(ev, "d1p2", "/data/recent.log")["class"], "restricted")
        self.assertEqual(self.one(ev, "d1p1", "/docs/recent.txt")["row"], "window")
        # run 3: a paths file without --class, and one with --class files: the secret row still decides
        pf = os.path.join(ev, "paths.tsv")
        with open(pf, "w") as f:
            f.write("d1p1\t/docs/recent.txt\nd1p1\t/resident.txt\n")
        ev2 = make_evidence(DISK)
        self.assertEqual(run(extract, "run", "--evidence", ev2, "--lists", "t3-secret")[0], 0)
        for extra in ((), ("--class", "files")):
            code, _out, err = run(extract, "run", "--evidence", ev2, "--paths-file", pf, "--reason", "check",
                                  "--force", *extra)
            self.assertEqual(code, 0, err)
            self.assertEqual(self.one(ev2, "d1p1", "/docs/recent.txt")["class"], "restricted")
            self.assertEqual(self.one(ev2, "d1p1", "/resident.txt")["class"], "files")
            self.consistent(ev2)
        # run 4: a hive-log sibling whose own name matches a stricter row of an applied list
        code, _out, err = run(extract, "run", "--evidence", ev, "--lists", "t3-hive")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.one(ev, "d1p1", "/hive.dat")["class"], "files")
        log1 = self.one(ev, "d1p1", "/HIVE.DAT.LOG1")
        self.assertEqual((log1["class"], log1["row"]), ("quarantine", "T3-HIVE"))
        self.assertTrue(log1["dest"].endswith(".quarantine"))
        self.assertEqual(self.one(ev, "d1p1", "/hive.dat.log2")["class"], "files")
        self.consistent(ev)

    def test_rerun_moves_an_extracted_file_to_the_stricter_class(self):
        write_list("t3-grow", True, [("T3-A", "P0", "/docs/recent.txt", "file", "no", "normal", ""),
                                     ("T3-USN", "P0", "usnjrnl", "raw", "no", "sparse", "")])
        ev = make_evidence(DISK)
        args = ("run", "--evidence", ev, "--lists", "t3-grow", "--window")
        self.assertEqual(run(extract, *args)[0], 0)
        before = dict((r["src_path"], r) for r in self.manifest(ev))
        self.assertEqual(before["/docs/recent.txt"]["dest"], "02_extract/files/d1p1/docs/recent.txt")
        self.assertEqual(before["/data/recent.log"]["class"], "files")
        self.assertEqual(before["/$Extend/$UsnJrnl"]["class"], "raw")
        # the list gains secret rows (what a new release of the skill does)
        write_list("t3-grow", True, [("T3-A", "P0", "/docs/recent.txt", "file", "no", "normal", ""),
                                     ("T3-USN", "P0", "usnjrnl", "raw", "yes", "sparse", ""),
                                     ("T3-NEW", "P1", "/**/recent.*", "file", "yes", "normal", ""),
                                     ("T3-Q", "P1", "/**/delwin.tmp", "file", "quarantine", "normal", "")])
        code, out, err = run(extract, *args)
        self.assertEqual(code, 0, err)
        self.assertIn("extracted 0 ", out)
        self.assertIn("moved to a stricter class 4", out)
        after = dict((r["src_path"], r) for r in self.manifest(ev))
        for src, dest, cls in (("/docs/recent.txt", "02_extract/restricted/d1p1/docs/recent.txt", "restricted"),
                               ("/data/recent.log", "02_extract/restricted/d1p2/data/recent.log", "restricted"),
                               ("/docs/delwin.tmp", "02_extract/quarantine/d1p1/docs/delwin.tmp.deleted-52.quarantine",
                                "quarantine"),
                               ("/$Extend/$UsnJrnl", before["/$Extend/$UsnJrnl"]["dest"], "restricted")):
            r = after[src]
            self.assertEqual((r["dest"], r["class"]), (dest, cls))
            self.assertEqual((r["sha256"], r["bytes_written"]), (before[src]["sha256"], before[src]["bytes_written"]))
            self.assertIn("reclassified:%s-to-%s" % (before[src]["class"], cls), r["note"].split(";"))
            self.content(ev, r)
            self.assertEqual(self.mode(ev, r["dest"]), 0o600)
        self.assertEqual(after["/docs/recent.txt"]["row"], "T3-A,T3-NEW,window")
        self.assertTrue(os.path.isfile(os.path.join(ev, after["/$Extend/$UsnJrnl"]["dest"] + ".runs.tsv")))
        self.assertFalse(os.path.exists(os.path.join(ev, "02_extract/files/d1p1/docs/recent.txt")))
        self.assertEqual(len(after), len(before))
        self.consistent(ev)
        # a third run changes nothing, and a list that loses the secret rows does not move anything back
        self.assertNotIn("moved to a stricter class", run(extract, *args)[1])
        write_list("t3-grow", True, [("T3-A", "P0", "/docs/recent.txt", "file", "no", "normal", "")])
        self.assertNotIn("moved to a stricter class", run(extract, *args)[1])
        self.assertEqual(self.one(ev, "d1p1", "/docs/recent.txt")["class"], "restricted")
        self.assertEqual(run(extract, *(args + ("--force",)))[0], 0)
        self.assertEqual(self.one(ev, "d1p1", "/docs/recent.txt")["dest"], "02_extract/restricted/d1p1/docs/recent.txt")
        self.consistent(ev)

    # -- I-3: one record, several deleted names
    def two_names(self) -> str:
        ev = make_evidence(DISK)
        p = _layout.listing_tsv(ev, "d1p1")
        cols = _common.tsv_header(p)
        old = rows(p)
        twin = dict(next(r for r in old if r["path"] == "/docs/delwin.tmp"), path="/docs/delwin-second-name.tmp")
        _common.write_tsv(p, cols, [[r[c] for c in cols] for r in old + [twin]])
        return ev

    def test_deleted_record_with_two_names_is_read_back_once(self):
        ev = self.two_names()
        code, out, err = run(extract, "run", "--evidence", ev, "--window")
        self.assertEqual(code, 0, err)
        got = [r for r in self.manifest(ev) if r["id"] == "52"]
        self.assertEqual([(r["src_path"], r["dest"]) for r in got],
                         [("/docs/delwin.tmp", "02_extract/files/d1p1/docs/delwin.tmp.deleted-52")])
        self.assertEqual(self.issue(_layout.deleted(ev), "d1p1", "/docs/delwin.tmp")["reason"],
                         "window:recovered:unverified:see-MANIFEST")
        self.assertEqual(self.issue(_layout.deleted(ev), "d1p1", "/docs/delwin-second-name.tmp")["reason"],
                         "window:same-inode-as:/docs/delwin.tmp")
        self.consistent(ev)
        see = [r for r in rows(_layout.deleted(ev)) if r["reason"].endswith("see-MANIFEST")]
        self.assertEqual(len(see), len([r for r in self.manifest(ev) if r["state"] == "deleted"]))
        # a second run keeps it that way
        self.assertEqual(run(extract, "run", "--evidence", ev, "--window")[0], 0)
        self.consistent(ev)
        self.assertEqual(len([r for r in self.manifest(ev) if r["id"] == "52"]), 1)

    def test_copy_left_without_a_manifest_row_by_an_older_version_is_removed(self):
        ev = self.two_names()
        self.assertEqual(run(extract, "run", "--evidence", ev, "--window")[0], 0)
        # what the older version left: the manifest names the second name, the first copy is an orphan
        p = _layout.manifest(ev)
        cols = _common.tsv_header(p)
        old = rows(p)
        first = os.path.join(ev, "02_extract/files/d1p1/docs/delwin.tmp.deleted-52")
        second = os.path.join(ev, "02_extract/files/d1p1/docs/delwin-second-name.tmp.deleted-52")
        shutil.copyfile(first, second)
        for r in old:
            if r["id"] == "52":
                r["src_path"], r["dest"] = "/docs/delwin-second-name.tmp", os.path.relpath(second, ev)
        _common.write_tsv(p, cols, [[r[c] for c in cols] for r in old])
        self.assertNotEqual(class_files(ev), set(r["dest"] for r in self.manifest(ev)))
        code, out, err = run(extract, "run", "--evidence", ev, "--window")
        self.assertEqual(code, 0, err)
        self.assertIn("removed 1 copies without a manifest row", out)
        self.assertFalse(os.path.exists(first))
        self.assertEqual([r["src_path"] for r in self.manifest(ev) if r["id"] == "52"], ["/docs/delwin-second-name.tmp"])
        self.assertEqual(self.issue(_layout.deleted(ev), "d1p1", "/docs/delwin.tmp")["reason"],
                         "window:same-inode-as:/docs/delwin-second-name.tmp")
        self.consistent(ev)

    def test_failure_after_the_file_was_written_leaves_no_file(self):
        write_list("t3-usn", True, [("T3-USN", "P0", "usnjrnl", "raw", "no", "sparse", ""),
                                    ("T3-A", "P0", "/docs/recent.txt", "file", "no", "normal", "")])
        ev = make_evidence(DISK)
        real = _common.write_tsv

        def failing(path, *a, **kw):
            if path.endswith(".runs.tsv"):
                raise OSError(28, "No space left on device")
            return real(path, *a, **kw)

        extract._common.write_tsv = failing
        try:
            code, _out, _err = run(extract, "run", "--evidence", ev, "--lists", "t3-usn")
        finally:
            extract._common.write_tsv = real
        self.assertEqual(code, 1)
        self.assertEqual([r["src_path"] for r in self.manifest(ev)], ["/docs/recent.txt"])
        self.assertRegex(self.issue(_layout.failed(ev), "d1p1", "/$Extend/$UsnJrnl", "$J")["reason"], "^read-error:OSError")
        self.consistent(ev)
        self.assertEqual([n for n in tree(os.path.join(ev, "02_extract")) if ".part-" in n], [])
        # the next run completes it
        self.assertEqual(run(extract, "run", "--evidence", ev, "--lists", "t3-usn")[0], 0)
        self.assertEqual(len(self.manifest(ev)), 2)
        self.consistent(ev)

    # -- I-4: what the window rule only hashed
    def test_plan_lists_the_largest_window_files_over_the_cap(self):
        ev = make_evidence(DISK, budget=1 << 30)
        code, out, err = run(extract, "plan", "--evidence", ev, "--lists", "t-win", "t-lin", "--window",
                             "--window-max-size", 5000)
        self.assertEqual(code, 0, err)
        self.assertIn("incident window: 1 files are above --window-max-size 5000 and are hashed, not copied: "
                      "%d bytes in all" % (3 * CL), out)
        self.assertRegex(out, r"over-cap d1p1\s+%d\s+/docs/bigrecent\.bin" % (3 * CL))
        self.assertIn("add --window-max-size %d (adds %d bytes)" % (3 * CL, 3 * CL), out)
        self.assertRegex(out, r"budget_bytes %d: \d+ bytes unused after this run; all over-cap files fit" % (1 << 30))
        p = _layout.window_over_cap_tsv(ev)
        self.assertEqual(os.path.relpath(p, ev), "02_extract/window-over-cap.tsv")
        self.assertEqual(_common.tsv_header(p), ["volume", "id", "path", "size", "mtime", "row"])
        self.assertEqual([(r["volume"], r["id"], r["path"], r["size"], r["row"]) for r in rows(p)],
                         [("d1p1", "49", "/docs/bigrecent.bin", str(3 * CL), "window,TW-HASH")])
        self.assertEqual(self.mode(ev, "02_extract/window-over-cap.tsv"), 0o600)
        self.assertEqual(self.mode(ev, "02_extract"), 0o700)
        # with the suggested option nothing is over the cap, and the file is still written (empty)
        code, out, _err = run(extract, "run", "--evidence", ev, "--lists", "t-win", "t-lin", "--window",
                              "--window-max-size", 3 * CL)
        self.assertIn("incident window: no file is above --window-max-size %d" % (3 * CL), out)
        self.assertEqual(rows(p), [])
        self.assertTrue(os.path.isfile(p))
        self.assertEqual(self.content(ev, self.one(ev, "d1p1", "/docs/bigrecent.bin")), NT.expect["bigrecent"])
        # a set that has SHA256SUMS is not touched by a plan: the reports are printed only
        before = tree(os.path.join(ev, "02_extract"))
        with open(_layout.sums(ev), "w") as f:
            f.write("")
        code, out, _err = run(extract, "plan", "--evidence", ev, "--lists", "t-win", "--window", "--window-max-size", 5000)
        self.assertEqual(code, 0)
        self.assertIn("planning reports under 02_extract/ are printed here and not rewritten", out)
        self.assertRegex(out, r"over-cap d1p1\s+%d\s+/docs/bigrecent\.bin" % (3 * CL))
        self.assertEqual(tree(os.path.join(ev, "02_extract")), before)
        os.unlink(_layout.sums(ev))
        # without --window the report of the last window run stays
        os.unlink(p)
        self.assertEqual(run(extract, "plan", "--evidence", ev, "--lists", "t-win")[0], 0)
        self.assertFalse(os.path.exists(p))

    # -- I-7: role lists that were not applied
    def test_unapplied_role_lists_are_probed_and_never_select(self):
        import _match
        write_list("role-t3-app", False, [("T3R-A", "P0", "/data/*.log", "file", "yes", "normal", ""),
                                          ("T3R-B", "P0", "/data/app.log", "file", "no", "normal", ""),
                                          ("T3R-C", "P1", "/etc/*", "file", "no", "normal", ""),
                                          ("T3R-D", "P0", "/nothing/**", "file", "no", "normal", ""),
                                          ("T3R-E", "P0", "/docs/*.txt", "file", "no", "normal", "")])
        write_list("role-t3-win", True, [("T3W-A", "P0", "/DOCS/*.bin", "hash", "no", "normal", ""),
                                         ("T3W-B", "P0", "/etc/passwd", "file", "no", "normal", "")])
        real = _match.available_lists
        _match.available_lists = lambda: real() + ["role-t3-app", "role-t3-win"]
        try:
            ev = make_evidence(DISK)
            code, out, err = run(extract, "plan", "--evidence", ev, "--lists", "t-lin", "--window")
            self.assertEqual(code, 0, err)
            # two live files match /data/*.log (one of them also T3R-B): counted once per list
            self.assertIn("role list role-t3-app not applied: 2 live entries would match (e.g. /data/*.log)", out)
            win = len([r for r in rows(_layout.listing_tsv(ev, "d1p1"))
                       if r["state"] == "live" and r["type"] == "file" and "extension" not in r["flags"]
                       and any(n.lower().startswith("/docs/") and n.lower().endswith(".bin") and n.count("/") == 2
                               for n in _match.names_of(r))])
            self.assertGreater(win, 2)
            self.assertIn("role list role-t3-win not applied: %d live entries would match (e.g. /DOCS/*.bin)" % win, out)
            doc = _common.read_json(_layout.unapplied_lists_json(ev))
            self.assertEqual(doc["role-t3-app"], {"matches": 2, "rows": [
                {"row": "T3R-A", "pattern": "/data/*.log", "matches": 2},
                {"row": "T3R-B", "pattern": "/data/app.log", "matches": 1}]})
            # a Windows role list is counted on NTFS volumes only: /etc/passwd on the ext volume does not count
            self.assertEqual(doc["role-t3-win"], {"matches": win, "rows": [
                {"row": "T3W-A", "pattern": "/DOCS/*.bin", "matches": win}]})
            for name in real():
                if name.startswith("role-"):
                    self.assertEqual(doc[name], {"matches": 0, "rows": []}, name)
            self.assertEqual(sorted(doc), sorted([n for n in real() if n.startswith("role-")] + ["role-t3-app", "role-t3-win"]))
            self.assertNotIn("role list role-iis", out)
            self.assertNotIn("T3R-", "".join(l for l in out.splitlines() if l.startswith("absent")))
            # run: same report, and the probe rows select nothing and set no class
            code, out, err = run(extract, "run", "--evidence", ev, "--lists", "t-lin", "--window")
            self.assertEqual(code, 0, err)
            self.assertIn("role list role-t3-app not applied: 2 live entries would match", out)
            self.assertEqual([r for r in self.manifest(ev) if "T3R" in r["row"] or "T3W" in r["row"]], [])
            self.assertEqual(self.one(ev, "d1p2", "/data/recent.log")["class"], "files")
            self.assertEqual(self.one(ev, "d1p2", "/data/app.log")["row"], "TL-APP")
            self.assertEqual(_common.load_progress(ev)["stages"]["extract"]["artifacts"].count("list:role-t3-app"), 0)
            # once applied, the list is not reported any more
            code, out, err = run(extract, "run", "--evidence", ev, "--lists", "role-t3-app")
            self.assertEqual(code, 0, err)
            self.assertNotIn("role list role-t3-app", out)
            doc = _common.read_json(_layout.unapplied_lists_json(ev))
            self.assertNotIn("role-t3-app", doc)
            self.assertIn("role-t3-win", doc)
            self.assertEqual(self.one(ev, "d1p2", "/data/recent.log")["class"], "restricted")     # T3R-A is secret
            self.consistent(ev)
            # a paths-file run does not evaluate role lists and leaves the report alone
            before = tree(os.path.join(ev, "02_extract"))["unapplied-lists.json"]
            pf = os.path.join(ev, "paths.tsv")
            with open(pf, "w") as f:
                f.write("d1p2\t/etc/shadow\n")
            self.assertEqual(run(extract, "run", "--evidence", ev, "--paths-file", pf, "--reason", "x")[0], 0)
            self.assertEqual(tree(os.path.join(ev, "02_extract"))["unapplied-lists.json"], before)
        finally:
            _match.available_lists = real

    # -- sweep: the report of hit files exists whenever the sweep ran
    def test_sweep_writes_hit_files_report_when_it_is_empty(self):
        ev = make_evidence(DISK)
        ind = os.path.join(ev, "ind.tsv")
        _common.write_tsv(ind, _layout.INDICATOR_COLUMNS, [("string", "NO-SUCH-TEXT-ANYWHERE-ZZ9", "test")])
        self.assertFalse(os.path.exists(_layout.hit_files_tsv(ev)))
        code, _out, err = run(sweep, "run", "--evidence", ev, "--indicators", ind)
        self.assertEqual(code, 0, err)
        p = _layout.hit_files_tsv(ev)
        self.assertTrue(os.path.isfile(p))
        self.assertEqual(_common.tsv_header(p), _layout.HIT_FILE_COLUMNS)
        self.assertEqual(rows(p), [])
        self.assertEqual(_common.read_json(_layout.sweep_summary_json(ev))["hit_files_not_collected"], 0)


if __name__ == "__main__":
    unittest.main()
