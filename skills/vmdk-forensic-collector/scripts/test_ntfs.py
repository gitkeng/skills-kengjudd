"""Tests for _ntfs.py. Run: python3 -I -B test_ntfs.py

Everything is built in memory by the small NTFS writer below; nothing is written to disk.
"""
from __future__ import annotations

import calendar
import os
import random
import struct
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import _ntfs  # noqa: E402
from _ntfs import NTFS, NTFSError, decode_runs, filetime_to_iso, lznt1_decompress  # noqa: E402

SECTOR = 512
CL = 4096
RS = 1024
TOTAL_CLUSTERS = 1024
MFT_RUNS = [(4, 8), (40, 8)]            # $MFT in two fragments: records 0..31 and 32..63
MIRR_LCN = 2


def ft(y, mo, d, h=0, mi=0, s=0):
    return (calendar.timegm((y, mo, d, h, mi, s)) + 11644473600) * 10000000


T_CR = ft(2020, 1, 2, 3, 4, 5)
T_M = ft(2021, 2, 3, 4, 5, 6)
T_C = ft(2022, 3, 4, 5, 6, 7)
T_A = ft(2023, 4, 5, 6, 7, 8)
T_FN = ft(2019, 9, 9, 9, 9, 9)


# ------------------------------------------------------------------ LZNT1 writer (test only)

def lznt1_compress_chunk(data):
    """Greedy LZNT1 for one chunk of at most 4096 bytes -> chunk bytes including the header."""
    assert 0 < len(data) <= 4096
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        flag_pos = len(out)
        out.append(0)
        flags = 0
        for bit in range(8):
            if i >= n:
                break
            best_len = 0
            best_dist = 0
            if i > 0 and i + 3 <= n:
                offset_bits = max(4, (i - 1).bit_length())
                max_dist = 1 << offset_bits
                max_len = (1 << (16 - offset_bits)) + 2
                cand = data.rfind(data[i:i + 3], max(0, i - max_dist), i + 2)
                if cand >= 0:
                    length = 3
                    while length < max_len and i + length < n and data[cand + length] == data[i + length]:
                        length += 1
                    best_len, best_dist = length, i - cand
            if best_len >= 3:
                offset_bits = max(4, (i - 1).bit_length())
                token = ((best_dist - 1) << (16 - offset_bits)) | (best_len - 3)
                out += struct.pack("<H", token)
                flags |= 1 << bit
                i += best_len
            else:
                out.append(data[i])
                i += 1
        out[flag_pos] = flags
    if len(out) >= n:
        return struct.pack("<H", 0x3000 | (n - 1)) + data
    return struct.pack("<H", 0xB000 | (len(out) - 1)) + bytes(out)


def lznt1_compress(data):
    return b"".join(lznt1_compress_chunk(data[i:i + 4096]) for i in range(0, len(data), 4096))


# ------------------------------------------------------------------ NTFS writer (test only)

def encode_runs(runs):
    """[(lcn or None, count)] -> data-run bytes with a terminator."""
    out = bytearray()
    prev = 0

    def le(value, signed):
        size = 1
        while True:
            try:
                return value.to_bytes(size, "little", signed=signed)
            except OverflowError:
                size += 1

    for lcn, count in runs:
        cb = le(count, False)
        if lcn is None:
            out += bytes([len(cb)]) + cb
        else:
            ob = le(lcn - prev, True)
            prev = lcn
            out += bytes([(len(ob) << 4) | len(cb)]) + cb + ob
    out.append(0)
    return bytes(out)


def pad8(b):
    return b + bytes(-len(b) % 8)


def resident(atype, value, name="", flags=0):
    nm = name.encode("utf-16-le")
    name_off = 0x18
    val_off = name_off + len(pad8(nm))
    body = struct.pack("<IIBBHHHIHBB", atype, 0, 0, len(name), name_off, flags, 0, len(value), val_off, 0, 0)
    body += pad8(nm) + pad8(value)
    return body[:4] + struct.pack("<I", len(body)) + body[8:]


def nonresident(atype, runs, real, name="", flags=0, init=None, start_vcn=0, alloc=None, csize=None, cu_shift=0):
    nm = name.encode("utf-16-le")
    clusters = sum(c for _l, c in runs)
    if alloc is None:
        alloc = clusters * CL
    if init is None:
        init = real
    head_len = 0x48 if csize is not None else 0x40
    run_off = head_len + len(pad8(nm))
    body = struct.pack("<IIBBHHHQQHHIQQQ", atype, 0, 1, len(name), head_len, flags, 0, start_vcn,
                       start_vcn + clusters - 1, run_off, cu_shift, 0, alloc, real, init)
    if csize is not None:
        body += struct.pack("<Q", csize)
    body += pad8(nm) + pad8(encode_runs(runs))
    return body[:4] + struct.pack("<I", len(body)) + body[8:]


def si(file_attrs=0x20, frac=0):
    return resident(0x10, struct.pack("<QQQQIIII", T_CR, T_M + frac, T_C, T_A, file_attrs, 0, 0, 0))


def fn_value(parent, parent_seq, name, namespace=1, flags=0):
    ref = parent | (parent_seq << 48)
    return struct.pack("<QQQQQQQIIBB", ref, T_FN, T_FN + 10000000, T_FN + 20000000, T_FN + 30000000,
                       0, 0, flags, 0, len(name), namespace) + name.encode("utf-16-le")


def fname(parent, parent_seq, name, namespace=1):
    return resident(0x30, fn_value(parent, parent_seq, name, namespace))


def fixups(buf, usa_off, usn=b"\x07\x00"):
    sectors = len(buf) // SECTOR
    buf[usa_off:usa_off + 2] = usn
    for i in range(1, sectors + 1):
        end = i * SECTOR
        buf[usa_off + 2 * i:usa_off + 2 * i + 2] = buf[end - 2:end]
        buf[end - 2:end] = usn


def record(recno, seq, flags, attrs, base=(0, 0), links=1):
    body = bytearray()
    for idx, a in enumerate(attrs):
        body += a[:14] + struct.pack("<H", idx) + a[16:]
    body += struct.pack("<II", 0xFFFFFFFF, 0)
    used = 0x38 + len(body)
    assert used <= RS, "record %d too big (%d)" % (recno, used)
    rec = bytearray(RS)
    struct.pack_into("<4sHHQHHHHIIQHHI", rec, 0, b"FILE", 0x30, 3, 0, seq, links, 0x38, flags, used, RS,
                     base[0] | (base[1] << 48), len(attrs), 0, recno)
    rec[0x38:0x38 + len(body)] = body
    fixups(rec, 0x30)
    return rec


def list_entry(atype, name, start_vcn, recno, seq, attr_id=0):
    nm = name.encode("utf-16-le")
    body = struct.pack("<IHBBQQH", atype, 0, len(name), 0x1A, start_vcn, recno | (seq << 48), attr_id) + nm
    body = pad8(body)
    return body[:4] + struct.pack("<H", len(body)) + body[6:]


def index_entries(children):
    """children: [(record, seq, fn_value)] -> index entries with the end marker."""
    out = b""
    for recno, seq, key in children:
        entry = struct.pack("<QHHHH", recno | (seq << 48), 0, len(key), 0, 0) + key
        entry = pad8(entry)
        out += entry[:8] + struct.pack("<H", len(entry)) + entry[10:]
    return out + struct.pack("<QHHHH", 0, 16, 0, 2, 0)


def index_root(children):
    ents = index_entries(children)
    value = struct.pack("<IIIB3x", 0x30, 1, CL, 1) + struct.pack("<IIII", 16, 16 + len(ents), 16 + len(ents), 0) + ents
    return resident(0x90, value, name="$I30")


def indx_block(children):
    ents = index_entries(children)
    blk = bytearray(CL)
    struct.pack_into("<4sHHQQIIII", blk, 0, b"INDX", 0x28, CL // SECTOR + 1, 0, 0, 40, 40 + len(ents), CL - 24, 0)
    blk[64:64 + len(ents)] = ents
    fixups(blk, 0x28)
    return bytes(blk)


class Vol(object):
    def __init__(self, data):
        self.data = data
        self.size = len(data)
        self.bad = []           # (start, end) ranges that raise

    def read(self, offset, length, strict=True):
        for a, b in self.bad:
            if offset < b and offset + length > a:
                raise IOError("unreadable")
        return bytes(self.data[offset:offset + length])


class Image(object):
    """Hand-built volume. self.expect maps a name to the exact bytes a stream must return."""

    def __init__(self):
        self.buf = bytearray(TOTAL_CLUSTERS * CL)
        self.next_lcn = 64
        self.records = {}
        self.expect = {}
        self.rng = random.Random(1234)
        self._build()

    def alloc(self, data, clusters=None):
        need = clusters if clusters is not None else -(-len(data) // CL)
        lcn = self.next_lcn
        self.next_lcn += need + 1          # leave a gap so files are never adjacent
        self.buf[lcn * CL:lcn * CL + len(data)] = data
        return lcn

    def noise(self, n):
        return bytes(self.rng.getrandbits(8) for _ in range(n))

    def _build(self):
        R = self.records
        # --- system records
        R[1] = record(1, 1, 1, [si(6), fname(5, 5, "$MFTMirr", 3),
                                nonresident(0x80, [(MIRR_LCN, 1)], CL)])
        rstr = bytearray(2 * CL)
        for page, (lsn, flags) in enumerate([(1000, 0), (2000, 2)]):
            p = bytearray(CL)
            struct.pack_into("<4sHHQIIHhh", p, 0, b"RSTR", 0x1E, 9, 0, CL, CL, 0x30, 1, 1)
            struct.pack_into("<QHHHH", p, 0x30, lsn, 1, 0xFFFF, 0, flags)
            fixups(p, 0x1E)
            rstr[page * CL:(page + 1) * CL] = p
        R[2] = record(2, 2, 1, [si(6), fname(5, 5, "$LogFile", 3),
                                nonresident(0x80, [(self.alloc(bytes(rstr)), 2)], 2 * CL)])
        R[3] = record(3, 3, 1, [si(6), fname(5, 5, "$Volume", 3),
                                resident(0x70, struct.pack("<QBBH", 0, 3, 1, 0x0001))])
        usn_fn = fn_value(11, 11, "$UsnJrnl", 3)
        R[11] = record(11, 11, 3, [si(6), fname(5, 5, "$Extend", 3), index_root([(40, 1, usn_fn)])])
        # --- plain files and directories
        self.expect["resident"] = b"resident file content\n"
        R[16] = record(16, 1, 1, [si(), fname(5, 5, "resident.txt"), resident(0x80, self.expect["resident"])])
        sub_fn = fn_value(17, 1, "sub")
        indx_lcn = self.alloc(indx_block([(18, 1, sub_fn)]))
        R[17] = record(17, 1, 3, [si(), fname(5, 5, "docs"), index_root([]),
                                  nonresident(0xA0, [(indx_lcn, 1)], CL, name="$I30")])
        R[18] = record(18, 1, 3, [si(), fname(17, 1, "sub"), fname(17, 1, "SUB~1", 2)], links=2)
        # two runs, the second lower on disk than the first (negative delta)
        data = self.noise(5 * CL - 321)
        low = self.alloc(data[3 * CL:], 2)
        high = self.alloc(data[:3 * CL], 3)
        self.expect["tworuns"] = data
        R[19] = record(19, 1, 1, [si(frac=1234567), fname(18, 1, "tworuns.bin"),
                                  nonresident(0x80, [(high, 3), (low, 2)], len(data))])
        # sparse: data(2) hole(5) data(1)
        a, b = self.noise(2 * CL), self.noise(CL - 100)
        self.expect["sparse"] = a + bytes(5 * CL) + b
        R[20] = record(20, 1, 1, [si(0x220), fname(17, 1, "sparse.bin"),
                                  nonresident(0x80, [(self.alloc(a), 2), (None, 5), (self.alloc(b, 1), 1)],
                                              len(self.expect["sparse"]), flags=0x8000, alloc=8 * CL,
                                              csize=3 * CL, cu_shift=0)])
        # compressed: unit 0 compressed, unit 1 stored raw, unit 2 a hole, unit 3 a compressed tail
        text = b"".join(b"line %06d the quick brown fox jumps over the lazy dog\n" % i for i in range(1300))[:65536]
        assert len(text) == 65536
        raw_unit = self.noise(65536)
        tail = (b"tail-" * 5000)[:20000]
        self.expect["comp"] = text + raw_unit + bytes(65536) + tail
        runs = []
        on_disk = 0
        for unit in (text, raw_unit, None, tail):
            if unit is None:
                runs.append((None, 16))
                continue
            comp = lznt1_compress(unit)
            n = -(-len(comp) // CL)
            if n >= 16:
                runs.append((self.alloc(unit, 16), 16))
                on_disk += 16
            else:
                runs.append((self.alloc(comp, n), n))
                runs.append((None, 16 - n))
                on_disk += n
        self.comp_runs = runs
        R[21] = record(21, 1, 1, [si(0x820), fname(17, 1, "comp.bin"),
                                  nonresident(0x80, runs, len(self.expect["comp"]), flags=0x0001, alloc=64 * CL,
                                              csize=on_disk * CL, cu_shift=4)])
        # named streams
        self.expect["ads_main"] = b"main"
        self.expect["ads_zone"] = b"[ZoneTransfer]\r\nZoneId=3\r\n"
        self.expect["ads_big"] = self.noise(2 * CL + 17)
        R[22] = record(22, 1, 1, [si(), fname(5, 5, "ads.txt"), resident(0x80, self.expect["ads_main"]),
                                  resident(0x80, self.expect["ads_zone"], name="Zone.Identifier"),
                                  nonresident(0x80, [(self.alloc(self.expect["ads_big"]), 3)],
                                              len(self.expect["ads_big"]), name="big")])
        # attribute list (resident) with $DATA split over two extension records
        data = self.noise(6 * CL - 5)
        self.expect["attrlist"] = data
        l1, l2 = self.alloc(data[:3 * CL]), self.alloc(data[3 * CL:], 3)
        alist = (list_entry(0x10, "", 0, 23, 1) + list_entry(0x30, "", 0, 23, 1) +
                 list_entry(0x80, "", 0, 24, 1) + list_entry(0x80, "", 3, 25, 1))
        R[23] = record(23, 1, 1, [si(), resident(0x20, alist), fname(5, 5, "attrlist.bin")])
        R[24] = record(24, 1, 1, [nonresident(0x80, [(l1, 3)], len(data), alloc=6 * CL)], base=(23, 1))
        R[25] = record(25, 1, 1, [nonresident(0x80, [(l2, 3)], 0, start_vcn=3, alloc=0, init=0)], base=(23, 1))
        # attribute list stored non-resident; two hard links
        data = self.noise(CL + 9)
        self.expect["attrlist2"] = data
        alist = (list_entry(0x10, "", 0, 26, 1) + list_entry(0x30, "", 0, 26, 1) + list_entry(0x30, "", 0, 26, 1) +
                 list_entry(0x80, "", 0, 27, 1))
        R[26] = record(26, 1, 1, [si(), nonresident(0x20, [(self.alloc(alist), 1)], len(alist)),
                                  fname(5, 5, "attrlist2.bin"), fname(17, 1, "link2.bin")], links=2)
        R[27] = record(27, 1, 1, [nonresident(0x80, [(self.alloc(data), 2)], len(data))], base=(26, 1))
        # initialized size smaller than the size: bytes on disk past it must not be returned
        on_disk_bytes = self.noise(3 * CL)
        self.expect["vdl"] = on_disk_bytes[:CL + 100] + bytes(3 * CL - 50 - (CL + 100))
        R[28] = record(28, 1, 1, [si(), fname(5, 5, "vdl.bin"),
                                  nonresident(0x80, [(self.alloc(on_disk_bytes), 3)], 3 * CL - 50, init=CL + 100)])
        # deleted file, parent intact
        self.expect["gone"] = b"deleted but still here"
        R[29] = record(29, 2, 0, [si(), fname(17, 1, "gone.txt"), resident(0x80, self.expect["gone"])])
        # record 30 used to be a directory (seq 4); it now holds a live file (seq 5)
        R[30] = record(30, 5, 1, [si(), fname(5, 5, "other.txt"), resident(0x80, b"x")])
        R[31] = record(31, 2, 0, [si(), fname(30, 4, "lost.txt"), resident(0x80, b"y")])
        # deleted directory (seq bumped on delete) and a deleted file inside it
        R[32] = record(32, 3, 2, [si(), fname(5, 5, "olddir")])
        R[33] = record(33, 2, 0, [si(), fname(32, 2, "inold.txt"), resident(0x80, b"z")])
        # EFS: returned as stored
        self.expect["efs"] = self.noise(CL + 3)
        R[34] = record(34, 1, 1, [si(0x4020), fname(5, 5, "efs.bin"),
                                  nonresident(0x80, [(self.alloc(self.expect["efs"]), 2)], CL + 3, flags=0x4000)])
        # WOF: unnamed stream is a hole, content sits in WofCompressedData
        self.expect["wofdata"] = self.noise(200)
        R[35] = record(35, 1, 1, [si(0x620), fname(5, 5, "wof.exe"),
                                  nonresident(0x80, [(None, 2)], 5000, flags=0x8000, alloc=2 * CL, csize=0),
                                  resident(0x80, self.expect["wofdata"], name="WofCompressedData"),
                                  resident(0xC0, struct.pack("<IHH", 0x80000017, 16, 0) + bytes(16))])
        # record 36 stays empty; record 37 is junk that is not a FILE record
        R[37] = bytearray(b"BAAD" + bytes(RS - 4))
        # $UsnJrnl in the second $MFT fragment: $J = hole(4 clusters) + one cluster with two USN v2 records
        page = bytearray(CL)
        pos = 0
        for i, stamp in enumerate((ft(2024, 5, 6, 7, 8, 9), ft(2024, 5, 6, 7, 8, 10))):
            name = ("f%d.txt" % i).encode("utf-16-le")
            length = (60 + len(name) + 7) // 8 * 8
            struct.pack_into("<IHHQQqQIIIIHH", page, pos, length, 2, 0, 16 | (1 << 48), 5 | (5 << 48),
                             4 * CL + pos, stamp, 0x100, 0, 0, 0x20, len(name), 60)
            page[pos + 60:pos + 60 + len(name)] = name
            pos += length
        self.usn_last = 4 * CL + pos - length
        self.expect["usn_j"] = bytes(4 * CL) + bytes(page)
        R[40] = record(40, 1, 1, [si(6), fname(11, 11, "$UsnJrnl", 3),
                                  resident(0x80, bytes(32), name="$Max"),
                                  nonresident(0x80, [(None, 4), (self.alloc(bytes(page)), 1)], 5 * CL, name="$J",
                                              flags=0x8000, alloc=5 * CL, csize=CL)])
        # torn record: second sector's check value does not match
        torn = record(41, 1, 1, [si(), fname(5, 5, "torn.txt"), resident(0x80, b"t")])
        torn[RS - 2:RS] = b"\xEE\xEE"
        R[41] = torn
        # deleted file with an attribute list whose extension record now belongs to another file
        alist = list_entry(0x10, "", 0, 42, 2) + list_entry(0x30, "", 0, 42, 2) + list_entry(0x80, "", 0, 43, 1)
        R[42] = record(42, 3, 0, [si(), resident(0x20, alist), fname(5, 5, "lostdata.bin")])
        R[43] = record(43, 2, 1, [si(), fname(5, 5, "newer.txt"), resident(0x80, b"n")])
        # deleted file with attribute list, extension intact (also deleted)
        data = self.noise(CL)
        self.expect["delext"] = data
        alist = list_entry(0x10, "", 0, 44, 1) + list_entry(0x30, "", 0, 44, 1) + list_entry(0x80, "", 0, 45, 1)
        R[44] = record(44, 2, 0, [si(), resident(0x20, alist), fname(17, 1, "delext.bin")])
        R[45] = record(45, 2, 0, [nonresident(0x80, [(self.alloc(data), 1)], CL)], base=(44, 1))
        # Data Deduplication: reparse tag 0x80000013, the unnamed stream is all holes (content is elsewhere)
        R[46] = record(46, 1, 1, [si(0x620), fname(5, 5, "dedup.log"),
                                  nonresident(0x80, [(None, 15)], 60000, flags=0x8000, alloc=15 * CL, csize=0),
                                  resident(0xC0, struct.pack("<IHH", 0x80000013, 16, 0) + bytes(16))])
        # compressed attribute, one unit: 5 raw clusters, the run list ends there (no sparse padding)
        rawtail = b"".join(b"26-12-01 03:04:%02d GET /index.html 200\n" % (i % 60) for i in range(600))[:5 * CL - 100]
        assert len(rawtail) == 5 * CL - 100
        self.expect["rawtail"] = rawtail
        R[47] = record(47, 1, 1, [si(0x820), fname(5, 5, "rawtail.log"),
                                  nonresident(0x80, [(self.alloc(rawtail, 5), 5)], len(rawtail), flags=0x0001,
                                              alloc=5 * CL, csize=5 * CL, cu_shift=4)])
        # compressed attribute, one unit: 1 cluster of LZNT1 for 5 clusters of data, run list ends (no padding)
        ctail = (b"abcdefgh" * 4096)[:5 * CL - 7]
        comp = lznt1_compress(ctail)
        assert len(comp) <= CL
        self.expect["ctail"] = ctail
        R[48] = record(48, 1, 1, [si(0x820), fname(5, 5, "ctail.log"),
                                  nonresident(0x80, [(self.alloc(comp, 1), 1)], len(ctail), flags=0x0001,
                                              alloc=CL, csize=CL, cu_shift=4)])
        # same shape, but the cluster is not LZNT1 (text): must raise, never return bytes
        R[49] = record(49, 1, 1, [si(0x820), fname(5, 5, "badtail.log"),
                                  nonresident(0x80, [(self.alloc(rawtail[:CL], 1), 1)], 5 * CL - 7, flags=0x0001,
                                              alloc=CL, csize=CL, cu_shift=4)])
        # padded unit whose LZNT1 chunks stop before the file data ends: must raise
        short = lznt1_compress(b"Z" * 4096)
        R[50] = record(50, 1, 1, [si(0x820), fname(5, 5, "shortunit.log"),
                                  nonresident(0x80, [(self.alloc(short, 1), 1), (None, 15)], 3 * CL, flags=0x0001,
                                              alloc=16 * CL, csize=CL, cu_shift=4)])
        # a cloud placeholder with part of its data present: still not the whole file
        R[51] = record(51, 1, 1, [si(0x620), fname(5, 5, "placeholder.docx"),
                                  nonresident(0x80, [(self.alloc(self.noise(CL)), 1), (None, 3)], 4 * CL, flags=0x8000,
                                              alloc=4 * CL, csize=CL),
                                  resident(0xC0, struct.pack("<IHH", 0x9000001A, 16, 0) + bytes(16))])
        # root and $MFT last (bitmap needs the final set of records)
        R[5] = record(5, 5, 3, [si(6), fname(5, 5, ".", 3),
                                index_root([(11, 11, fn_value(5, 5, "$Extend", 3)), (17, 1, fn_value(5, 5, "docs"))])])
        self.in_use = sorted(n for n, r in R.items() if r[:4] == b"FILE" and r[0x16] & 1) + [0]
        bitmap = bytearray(8)
        for n in self.in_use:
            bitmap[n // 8] |= 1 << (n % 8)
        mft_size = sum(c for _l, c in MFT_RUNS) * CL
        R[0] = record(0, 1, 1, [si(6), fname(5, 5, "$MFT", 3), nonresident(0x80, MFT_RUNS, mft_size),
                                resident(0xB0, bytes(bitmap))])
        # --- write the MFT, the mirror and the boot sector
        mft = bytearray(mft_size)
        for n, r in R.items():
            mft[n * RS:(n + 1) * RS] = r
        pos = 0
        for lcn, count in MFT_RUNS:
            self.buf[lcn * CL:(lcn + count) * CL] = mft[pos:pos + count * CL]
            pos += count * CL
        self.buf[MIRR_LCN * CL:MIRR_LCN * CL + 4 * RS] = mft[:4 * RS]
        boot = bytearray(SECTOR)
        boot[3:11] = b"NTFS    "
        struct.pack_into("<HB", boot, 0x0B, SECTOR, CL // SECTOR)
        struct.pack_into("<QQQ", boot, 0x28, TOTAL_CLUSTERS * (CL // SECTOR), MFT_RUNS[0][0], MIRR_LCN)
        boot[0x40] = 0xF6                   # 2**10 bytes per record
        boot[0x44] = 1                      # one cluster per index record
        struct.pack_into("<Q", boot, 0x48, 0x1122334455667788)
        boot[510:512] = b"\x55\xAA"
        self.boot = bytes(boot)
        self.buf[0:SECTOR] = boot
        assert self.next_lcn < TOTAL_CLUSTERS


IMG = Image()


def whole(stream):
    return b"".join(stream.iter_chunks(5000))


# ------------------------------------------------------------------ unit tests

class TestRuns(unittest.TestCase):
    def test_decode(self):
        self.assertEqual(decode_runs(bytes.fromhex("21 18 34 56 00")), [(0x5634, 0x18)])
        # second run goes backwards (negative delta), then a sparse run
        self.assertEqual(decode_runs(bytes.fromhex("31 20 00 00 10" "21 08 00 F0" "01 05" "00")),
                         [(0x100000, 0x20), (0x100000 - 0x1000, 8), (None, 5)])
        self.assertEqual(decode_runs(b"\x00\x21\x01\x01\x01"), [])

    def test_round_trip(self):
        runs = [(1000, 3), (10, 70000), (None, 16), (5000000000, 1), (4999999999, 2)]
        self.assertEqual(decode_runs(encode_runs(runs)), runs)

    def test_malformed(self):
        for bad in (b"\x21\x18\x34", b"\x29\x01", b"\x20\x01\x01", b"\x11\x00\x05", b"\x11\x01\x80"):
            with self.assertRaises(NTFSError):
                decode_runs(bad)


class TestLznt1(unittest.TestCase):
    def test_hand_encoded(self):
        # literals a b c, then one token: distance 3, length 9 -> (2 << 12) | 6
        blob = bytes.fromhex("05 B0" "08" "61 62 63" "06 20")
        self.assertEqual(lznt1_decompress(blob), b"abcabcabcabc")
        self.assertEqual(lznt1_decompress(blob, 16), b"abcabcabcabc\0\0\0\0")
        self.assertEqual(lznt1_decompress(blob, 5), b"abcab")

    def test_hand_encoded_split_changes_with_position(self):
        # 17 literals, then at position 17 the split is 5 offset bits / 11 length bits:
        # distance 17, length 4 -> (16 << 11) | 1 = 0x8001
        lit = bytes(range(65, 82))
        body = bytes([0x00]) + lit[:8] + bytes([0x00]) + lit[8:16] + bytes([0x02]) + lit[16:] + b"\x01\x80"
        blob = struct.pack("<H", 0xB000 | (len(body) - 1)) + body
        self.assertEqual(lznt1_decompress(blob), lit + lit[:4])

    def test_stored_chunk_and_terminator(self):
        raw = bytes(range(256)) * 16
        blob = struct.pack("<H", 0x3FFF) + raw + b"\0\0" + b"garbage after the end marker"
        self.assertEqual(lznt1_decompress(blob), raw)

    def test_short_chunk_followed_by_another_is_padded(self):
        blob = lznt1_compress_chunk(b"A" * 10) + lznt1_compress_chunk(b"B" * 20)
        self.assertEqual(lznt1_decompress(blob), b"A" * 10 + bytes(4086) + b"B" * 20)

    def test_round_trip(self):
        rng = random.Random(7)
        samples = [b"x", b"abc" * 3000, bytes(9000), IMG.expect["comp"][:70000],
                   bytes(rng.getrandbits(8) for _ in range(5000)),
                   bytes(rng.choice(b"ab") for _ in range(12000))]
        for s in samples:
            comp = lznt1_compress(s)
            self.assertEqual(lznt1_decompress(comp, len(s)), s)
        self.assertLess(len(lznt1_compress(b"abc" * 3000)), 400)     # the writer really compresses

    def test_malformed(self):
        with self.assertRaises(NTFSError):
            lznt1_decompress(bytes.fromhex("02 B0 01 00 00"))            # token at position 0
        with self.assertRaises(NTFSError):
            lznt1_decompress(bytes.fromhex("04 B0 02 61 05 20"))         # chunk longer than the buffer
        with self.assertRaises(NTFSError):
            lznt1_decompress(bytes.fromhex("03 B0 02 61 00 50"))         # distance 6 with 1 byte produced


class TestTime(unittest.TestCase):
    def test_filetime(self):
        self.assertEqual(filetime_to_iso(T_CR), "2020-01-02T03:04:05Z")
        self.assertEqual(filetime_to_iso(T_CR + 9999999), "2020-01-02T03:04:05.9999999Z")
        self.assertEqual(filetime_to_iso(T_CR + 1234500), "2020-01-02T03:04:05.12345Z")
        self.assertEqual(filetime_to_iso(T_CR + 1), "2020-01-02T03:04:05.0000001Z")
        self.assertEqual(filetime_to_iso(116444736000000000), "1970-01-01T00:00:00Z")
        self.assertEqual(filetime_to_iso(0), "")
        self.assertEqual(filetime_to_iso(0xFFFFFFFFFFFFFFFF), "")


class TestVolume(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fs = NTFS(Vol(IMG.buf))
        cls.entries = {e.record: e for e in cls.fs.iter_entries()}
        cls.stats = dict(cls.fs.stats)

    def test_info(self):
        i = self.fs.info
        self.assertEqual((i["cluster_size"], i["record_size"], i["mft_lcn"], i["total_clusters"]),
                         (CL, RS, 4, TOTAL_CLUSTERS))
        self.assertEqual(i["serial"], "1122334455667788")
        self.assertEqual(i["version"], "3.1")
        self.assertEqual(i["mft_runs"], 2)
        self.assertEqual(i["mft_records"], 64)

    def test_mft_reads_itself(self):
        s = self.fs.open(0)
        self.assertEqual(s.size, 16 * CL)
        self.assertEqual(s.read(0, RS)[:4], b"FILE")
        self.assertEqual(s.read(0, RS), bytes(IMG.buf[4 * CL:4 * CL + RS]))
        self.assertEqual(s.read(40 * RS, RS), bytes(IMG.buf[40 * CL + 8 * RS:40 * CL + 9 * RS]))   # second fragment

    def test_counts(self):
        st = self.stats
        self.assertEqual(st["records_total"], 64)
        self.assertEqual(st["file_records"], len(self.entries))
        self.assertEqual(st["bad_magic"], 1)
        self.assertEqual(st["empty_slots"], 64 - len(self.entries) - 1)
        self.assertEqual(st["bad_fixup"], 1)
        self.assertEqual(st["extension_records"], 4)
        self.assertEqual(st["attribute_lists"], 4)
        self.assertEqual(st["incomplete_attribute_lists"], 1)
        self.assertTrue(st["complete"])
        listed_in_use = sum(1 for e in self.entries.values() if e.in_use)
        self.assertEqual(listed_in_use, len(IMG.in_use))
        self.assertEqual(self.fs.in_use_count(), listed_in_use)
        self.assertEqual(st["deleted"], 7)
        self.assertNotIn(36, self.entries)
        self.assertNotIn(37, self.entries)

    def test_resident_file_fields(self):
        e = self.entries[16]
        self.assertEqual((e.record, e.seq, e.in_use, e.is_dir, e.path, e.path_ok, e.parent, e.parent_seq),
                         (16, 1, True, False, "/resident.txt", True, 5, 5))
        self.assertEqual((e.size, e.alloc_size), (22, 22))
        self.assertEqual((e.si_crtime, e.si_mtime, e.si_ctime, e.si_atime),
                         ("2020-01-02T03:04:05Z", "2021-02-03T04:05:06Z", "2022-03-04T05:06:07Z", "2023-04-05T06:07:08Z"))
        self.assertEqual((e.fn_crtime, e.fn_mtime, e.fn_ctime, e.fn_atime),
                         ("2019-09-09T09:09:09Z", "2019-09-09T09:09:10Z", "2019-09-09T09:09:11Z", "2019-09-09T09:09:12Z"))
        self.assertEqual((e.streams, e.flags, e.links, e.base), ([], [], 1, 0))
        s = self.fs.open(16)
        self.assertEqual((s.size, s.initialized, s.allocated, s.flags), (22, 22, 22, {"resident"}))
        self.assertEqual(s.runs(), [(0, 22)])
        self.assertEqual(whole(s), IMG.expect["resident"])
        self.assertEqual(s.read(9, 4), b"file")
        self.assertEqual(s.read(20, 100), b"t\n")
        self.assertEqual(s.read(22, 5), b"")

    def test_directory_tree(self):
        self.assertEqual(self.entries[5].path, "/")
        self.assertTrue(self.entries[5].is_dir)
        self.assertEqual((self.entries[17].path, self.entries[17].is_dir), ("/docs", True))
        e = self.entries[18]
        self.assertEqual((e.path, e.is_dir, e.size, e.links), ("/docs/sub", True, 0, 1))   # long name wins over SUB~1
        self.assertEqual(self.entries[19].path, "/docs/sub/tworuns.bin")
        self.assertEqual(self.entries[0].path, "/$MFT")
        self.assertEqual(self.entries[40].path, "/$Extend/$UsnJrnl")
        for n in (0, 5, 11, 16, 17, 18, 19, 40):
            self.assertTrue(self.entries[n].path_ok)

    def test_two_runs(self):
        e = self.entries[19]
        data = IMG.expect["tworuns"]
        self.assertEqual((e.size, e.alloc_size, e.flags), (len(data), 5 * CL, []))
        self.assertEqual((e.si_mtime, e.si_crtime), ("2021-02-03T04:05:06.1234567Z", "2020-01-02T03:04:05Z"))
        s = self.fs.open(19)
        self.assertEqual((s.size, s.initialized, s.allocated, s.flags), (len(data), len(data), 5 * CL, set()))
        self.assertEqual(s.runs(), [(0, len(data))])
        self.assertEqual(whole(s), data)
        self.assertEqual(s.read(3 * CL - 7, 20), data[3 * CL - 7:3 * CL + 13])      # across the run boundary
        self.assertEqual(s.read(len(data) - 3, 99), data[-3:])

    def test_sparse(self):
        e = self.entries[20]
        data = IMG.expect["sparse"]
        self.assertEqual((e.size, e.alloc_size, e.flags), (len(data), 3 * CL, ["sparse"]))
        s = self.fs.open(20)
        self.assertEqual((s.size, s.allocated, s.flags), (len(data), 3 * CL, {"sparse"}))
        self.assertEqual(s.runs(), [(0, 2 * CL), (7 * CL, CL - 100)])
        self.assertEqual(whole(s), data)
        self.assertEqual(s.read(2 * CL - 5, 5 * CL + 10), data[2 * CL - 5:7 * CL + 5])

    def test_compressed(self):
        e = self.entries[21]
        data = IMG.expect["comp"]
        self.assertEqual(e.size, len(data))
        self.assertEqual(e.flags, ["compressed"])
        self.assertLess(e.alloc_size, e.size)
        kinds = [(lcn is None, n) for lcn, n in IMG.comp_runs]
        self.assertEqual(kinds[2], (False, 16))            # unit 1 really is stored raw
        self.assertTrue(kinds[0][1] < 16 and kinds[1][0])  # unit 0 really is compressed
        s = self.fs.open(21)
        self.assertEqual((s.size, s.initialized, s.flags), (len(data), len(data), {"compressed"}))
        self.assertEqual(whole(s), data)
        self.assertEqual(len(s.read(0, 1 << 30)), len(data))
        for off, ln in ((0, 10), (65530, 12), (131070, 4), (196600, 20), (len(data) - 9, 50), (70000, 130000)):
            self.assertEqual(s.read(off, ln), data[off:off + ln])
        self.assertEqual(s.runs(), [(0, 2 * 65536), (3 * 65536, 20000)])

    def test_named_streams(self):
        e = self.entries[22]
        self.assertEqual(e.size, 4)
        self.assertEqual(e.streams, ["Zone.Identifier:%d" % len(IMG.expect["ads_zone"]),
                                     "big:%d" % len(IMG.expect["ads_big"])])
        self.assertEqual(whole(self.fs.open(22)), IMG.expect["ads_main"])
        self.assertEqual(whole(self.fs.open(22, "Zone.Identifier")), IMG.expect["ads_zone"])
        big = self.fs.open(22, "big")
        self.assertEqual((big.size, big.flags), (len(IMG.expect["ads_big"]), set()))
        self.assertEqual(whole(big), IMG.expect["ads_big"])
        with self.assertRaises(NTFSError):
            self.fs.open(22, "nosuch")
        with self.assertRaises(NTFSError):
            self.fs.open(17)                    # a directory has no unnamed $DATA

    def test_attribute_list(self):
        e = self.entries[23]
        data = IMG.expect["attrlist"]
        self.assertEqual((e.path, e.size, e.alloc_size), ("/attrlist.bin", len(data), 6 * CL))
        self.assertEqual(e.flags, ["attribute-list"])
        s = self.fs.open(23)
        self.assertEqual((s.size, s.flags), (len(data), set()))
        self.assertEqual(whole(s), data)
        self.assertEqual(s.read(3 * CL - 2, 4), data[3 * CL - 2:3 * CL + 2])    # across the two extension records
        for n in (24, 25):
            x = self.entries[n]
            self.assertEqual((x.base, x.flags, x.path, x.in_use), (23, ["extension"], "/<extension>/23/%d" % n, True))
            with self.assertRaises(NTFSError):
                self.fs.open(n)

    def test_attribute_list_nonresident_and_hardlinks(self):
        e = self.entries[26]
        data = IMG.expect["attrlist2"]
        self.assertEqual((e.path, e.size, e.links), ("/attrlist2.bin", len(data), 2))
        self.assertEqual(e.flags, ["attribute-list", "hardlinks"])
        self.assertEqual(e.other_paths, ["/docs/link2.bin"])
        self.assertEqual(self.entries[18].other_paths, [])       # a DOS name is not a hard link
        self.assertEqual(whole(self.fs.open(26)), data)

    def test_initialized_size(self):
        e = self.entries[28]
        self.assertEqual(e.size, 3 * CL - 50)
        s = self.fs.open(28)
        self.assertEqual((s.size, s.initialized, s.allocated), (3 * CL - 50, CL + 100, 3 * CL))
        got = whole(s)
        self.assertEqual(got, IMG.expect["vdl"])
        self.assertEqual(got[CL + 100:], bytes(len(got) - CL - 100))
        self.assertEqual(s.read(CL + 90, 20), IMG.expect["vdl"][CL + 90:CL + 100] + bytes(10))

    def test_deleted(self):
        e = self.entries[29]
        self.assertEqual((e.in_use, e.path, e.path_ok, e.seq, e.size), (False, "/docs/gone.txt", True, 2, 22))
        self.assertEqual(whole(self.fs.open(29)), IMG.expect["gone"])
        d = self.entries[32]
        self.assertEqual((d.in_use, d.is_dir, d.path, d.path_ok), (False, True, "/olddir", True))
        c = self.entries[33]
        self.assertEqual((c.in_use, c.path, c.path_ok), (False, "/olddir/inold.txt", True))

    def test_deleted_parent_reused(self):
        e = self.entries[31]
        self.assertFalse(e.in_use)
        self.assertFalse(e.path_ok)
        self.assertEqual(e.path, "/<orphan>/30/lost.txt")
        self.assertEqual((e.parent, e.parent_seq), (30, 4))
        self.assertNotIn("other.txt", e.path)
        self.assertEqual((self.entries[30].path, self.entries[30].path_ok), ("/other.txt", True))

    def test_deleted_with_attribute_list(self):
        e = self.entries[44]
        self.assertEqual((e.in_use, e.path, e.size, e.flags), (False, "/docs/delext.bin", CL, ["attribute-list"]))
        self.assertEqual(whole(self.fs.open(44)), IMG.expect["delext"])
        lost = self.entries[42]
        self.assertEqual((lost.in_use, lost.size), (False, 0))
        self.assertEqual(lost.flags, ["attribute-list", "incomplete"])
        with self.assertRaises(NTFSError):
            self.fs.open(42)                    # its extension record now belongs to a live file

    def test_efs(self):
        self.assertEqual(self.entries[34].flags, ["encrypted"])
        s = self.fs.open(34)
        self.assertEqual(s.flags, {"encrypted"})
        self.assertEqual(whole(s), IMG.expect["efs"])

    def test_wof(self):
        e = self.entries[35]
        self.assertEqual(e.flags, ["sparse", "reparse", "reparse:80000017", "wof"])
        self.assertEqual(e.reparse_tag, 0x80000017)
        self.assertEqual(e.streams, ["WofCompressedData:200"])
        s = self.fs.open(35)
        self.assertIn("wof", s.flags)
        self.assertEqual(s.runs(), [])
        self.assertEqual(whole(self.fs.open(35, "WofCompressedData")), IMG.expect["wofdata"])

    def test_reparse_content_elsewhere(self):
        for rec, tag in ((46, "80000013"), (51, "9000001a")):
            e = self.entries[rec]
            self.assertIn("reparse:" + tag, e.flags)
            self.assertNotIn("wof", e.flags)
            s = self.fs.open(rec)
            self.assertIn("content-elsewhere", s.flags)
            self.assertEqual(s.reparse_tag, int(tag, 16))
        self.assertNotIn("content-elsewhere", self.fs.open(35).flags)       # WOF keeps its own handling
        self.assertNotIn("content-elsewhere", self.fs.open(20).flags)       # a plain sparse file
        self.assertNotIn("content-elsewhere", self.fs.open(21).flags)       # a plain compressed file

    def test_compressed_tail_raw_unpadded(self):
        s = self.fs.open(47)
        self.assertEqual(whole(s), IMG.expect["rawtail"])
        self.assertIn("tail-unit-raw-unpadded", s.flags)

    def test_compressed_tail_lznt1_unpadded(self):
        s = self.fs.open(48)
        self.assertEqual(whole(s), IMG.expect["ctail"])
        self.assertNotIn("tail-unit-raw-unpadded", s.flags)

    def test_compressed_unit_not_interpretable_raises(self):
        for rec in (49, 50):
            with self.assertRaises(NTFSError):
                whole(self.fs.open(rec))

    def test_lznt1_signature_required(self):
        with self.assertRaises(NTFSError):
            lznt1_decompress(b"hello, this is plain text, not LZNT1" + bytes(4096))

    def test_torn_record(self):
        self.assertEqual(self.entries[41].flags[0], "bad-fixup")

    def test_raw_attr(self):
        bm = self.fs.raw_attr(0, 0xB0)
        self.assertEqual(bm.size, 8)
        self.assertEqual(bin(int.from_bytes(bm.read(0, 8), "little")).count("1"), len(IMG.in_use))
        idx = self.fs.raw_attr(17, 0xA0, "$I30")
        self.assertEqual(idx.read(0, 4), b"INDX")
        with self.assertRaises(NTFSError):
            self.fs.raw_attr(16, 0xB0)
        with self.assertRaises(NTFSError):
            self.fs.raw_attr(36, 0x80)
        with self.assertRaises(NTFSError):
            self.fs.raw_attr(9999, 0x80)

    def test_find(self):
        self.assertEqual(self.fs.find("/$Extend/$UsnJrnl"), 40)
        self.assertEqual(self.fs.find("/DOCS/Sub"), 18)         # case-insensitive, via an INDX block
        self.assertIsNone(self.fs.find("/resident.txt"))        # not in the root index of this image
        self.assertEqual(self.fs._dir_children(17), {"sub": 18})     # via an INDX block
        self.assertIsNone(self.fs.find("/$Extend/nosuch"))

    def test_usn_stream_and_volume_state(self):
        j = self.fs.open(40, "$J")
        self.assertEqual((j.size, j.allocated, j.flags), (5 * CL, CL, {"sparse"}))
        self.assertEqual(j.runs(), [(4 * CL, CL)])
        self.assertEqual(whole(j), IMG.expect["usn_j"])
        vs = self.fs.volume_state()
        self.assertEqual((vs["dirty"], vs["version"], vs["volume_flags"]), (True, "3.1", 1))
        self.assertEqual([(r["valid"], r["current_lsn"], r["clean"]) for r in vs["logfile_restart"]],
                         [(True, 1000, False), (True, 2000, True)])
        self.assertTrue(vs["logfile_clean"])
        self.assertEqual([r["client_in_use"] for r in vs["logfile_restart"]], [True, True])
        self.assertEqual(vs["usn"]["record"], 40)
        self.assertEqual(vs["usn"]["last_usn"], IMG.usn_last)
        self.assertEqual(vs["usn"]["last_usn_time"], "2024-05-06T07:08:10Z")
        self.assertEqual(vs["notes"], [])


class TestDamage(unittest.TestCase):
    def test_not_ntfs(self):
        with self.assertRaises(NTFSError):
            NTFS(Vol(bytearray(1 << 16)))

    def test_backup_boot_sector(self):
        buf = bytearray(IMG.buf) + bytearray(SECTOR)
        buf[0:SECTOR] = bytes(SECTOR)
        buf[-SECTOR:] = IMG.boot
        fs = NTFS(Vol(buf))
        self.assertEqual(fs.info["boot_sector"], "backup")
        self.assertEqual(fs.open(16).read(0, 8), b"resident")

    def test_mftmirr_fallback(self):
        buf = bytearray(IMG.buf)
        buf[4 * CL:4 * CL + 4] = b"XXXX"
        fs = NTFS(Vol(buf))
        self.assertEqual(fs.info["mft_record0"], "mftmirr")

    def test_unreadable_range_is_reported_not_hidden(self):
        vol = Vol(IMG.buf)
        fs = NTFS(vol)
        vol.bad = [(4 * CL + 20 * RS, 4 * CL + 22 * RS)]      # MFT records 20 and 21
        got = {e.record for e in fs.iter_entries()}
        self.assertEqual(fs.stats["unreadable_records"], 2)
        self.assertEqual(fs.stats["unreadable_first"], [20, 21])
        self.assertFalse(fs.stats["complete"])
        self.assertTrue({19, 22}.issubset(got))
        self.assertFalse({20, 21} & got)
        vol.bad = [(0, 0)]
        lcn = IMG.comp_runs[0][0]
        vol.bad = [(lcn * CL, lcn * CL + 1)]
        with self.assertRaises(IOError):
            fs.open(21).read(0, 10)                           # container errors pass through

    def test_corrupt_compressed_unit_raises(self):
        buf = bytearray(IMG.buf)
        lcn = IMG.comp_runs[0][0]
        buf[lcn * CL:lcn * CL + 2] = b"\xFF\xBF"              # chunk claims 4096 bytes of tokens
        buf[lcn * CL + 2:lcn * CL + 5] = b"\x01\xFF\xFF"      # back reference at chunk start
        fs = NTFS(Vol(buf))
        with self.assertRaises(NTFSError):
            fs.open(21).read(0, 10)

    def test_missing_run_raises(self):
        buf = bytearray(IMG.buf)
        # make extension record 25 (second half of attrlist.bin) look like a free slot
        off = 4 * CL + 25 * RS
        buf[off:off + RS] = bytes(RS)
        fs = NTFS(Vol(buf))
        s = fs.open(23)
        self.assertIn("incomplete", s.flags)
        self.assertEqual(s.read(0, 3 * CL), IMG.expect["attrlist"][:3 * CL])
        with self.assertRaises(NTFSError):
            s.read(3 * CL - 1, 2)
        e = [x for x in fs.iter_entries() if x.record == 23][0]
        self.assertIn("incomplete", e.flags)


if __name__ == "__main__":
    unittest.main()
