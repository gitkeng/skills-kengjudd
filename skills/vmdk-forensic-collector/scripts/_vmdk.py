"""Read-only VMDK container layer.

Library module: imported, never run. Standard library only.

Supported: monolithicSparse, twoGbMaxExtentSparse, monolithicFlat,
twoGbMaxExtentFlat, vmfs (flat extent), streamOptimized, and snapshot/delta
chains of those through parentFileNameHint.

Design rule: an unallocated grain reads as zeros because the format says so;
anything that cannot be read because the file set is damaged or incomplete
(missing extent, missing parent, truncated file, lost grain table, grains in
the file that no grain table references) is an *unreadable range*. A strict
read raises UnreadableRange for it; integrity() lists it. Zeros are never
returned silently for data that should exist.

Every file is opened with open(path, 'rb'). Nothing is written anywhere.
"""
from __future__ import annotations

import array
import bisect
import os
import re
import struct
import sys
import zlib
from typing import Iterator, Optional

SECTOR = 512
GD_AT_END = 0xFFFFFFFFFFFFFFFF
_HDR = struct.Struct("<4sIIQQQQIQQQB4sH")        # SparseExtentHeader, first 79 bytes
_NEWLINE_CHECK = b"\n \r\n"
_MAX_DESCRIPTOR = 4 << 20
_MAX_CHAIN = 64
_GRAIN_CACHE = 64                                # decompressed grains kept

_UNSUPPORTED_CREATE = {
    "vmfssparse": "vmfsSparse (ESX COWD redo log)",
    "sesparse": "seSparse",
    "fulldevice": "fullDevice (raw host device)",
    "partitioneddevice": "partitionedDevice (raw host device)",
    "vmfsraw": "vmfsRaw", "vmfsrdm": "vmfsRDM", "vmfsrdmp": "vmfsRDMP",
    "vmfsrawdevicemap": "vmfsRawDeviceMap",
    "vmfspassthroughrawdevicemap": "vmfsPassthroughRawDeviceMap",
}
_EXTENT_RE = re.compile(
    r'^(RW|RDONLY|NOACCESS)\s+(\d+)\s+([A-Za-z0-9]+)(?:\s+"((?:[^"\\]|\\.)*)")?(?:\s+(\d+))?\s*$',
    re.I)


class UnreadableRange(Exception):
    """A byte range of the virtual disk (or volume) that cannot be read."""

    def __init__(self, start: int, end: int, reason: str):
        Exception.__init__(self, "unreadable range [%d, %d): %s" % (start, end, reason))
        self.start = start
        self.end = end
        self.reason = reason


class _GrainError(Exception):
    pass


# --------------------------------------------------------------------------- range helpers

def _merge(ranges) -> list:
    out = []
    for s, e in sorted(ranges):
        if e <= s:
            continue
        if out and s <= out[-1][1]:
            if e > out[-1][1]:
                out[-1][1] = e
        else:
            out.append([s, e])
    return out


def _intersect(a: list, b: list) -> list:
    out = []
    i = j = 0
    while i < len(a) and j < len(b):
        s = max(a[i][0], b[j][0])
        e = min(a[i][1], b[j][1])
        if s < e:
            out.append([s, e])
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return out


def _subtract(a: list, b: list) -> list:
    out = []
    j = 0
    for s, e in a:
        while j < len(b) and b[j][1] <= s:
            j += 1
        k = j
        cur = s
        while k < len(b) and b[k][0] < e:
            if b[k][0] > cur:
                out.append([cur, b[k][0]])
            cur = max(cur, b[k][1])
            k += 1
        if cur < e:
            out.append([cur, e])
    return out


def _u32_array(data: bytes) -> array.array:
    a = array.array("I")
    if a.itemsize != 4:                           # pragma: no cover
        a = array.array("L")
    a.frombytes(data)
    if sys.byteorder != "little":                 # pragma: no cover
        a.byteswap()
    return a


# --------------------------------------------------------------------------- descriptor

def _parse_descriptor(text: str) -> dict:
    d = {"extents": [], "keys": {}}
    for line in text.replace("\0", "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = _EXTENT_RE.match(line)
        if m:
            d["extents"].append({
                "access": m.group(1).upper(), "sectors": int(m.group(2)),
                "type": m.group(3).upper(), "file": m.group(4),
                "offset": int(m.group(5)) if m.group(5) else 0})
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            v = v.strip()
            if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
                v = v[1:-1]
            d["keys"][k.strip().lower()] = v
    return d


def _decode(b: bytes) -> str:
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("latin-1")


def _parse_header(h: bytes) -> Optional[dict]:
    if len(h) < _HDR.size or h[:4] != b"KDMV":
        return None
    (_m, ver, flags, cap, grain, doff, dsize, gtes, rgd, gd, overhead, unclean, nl, comp) = \
        _HDR.unpack_from(h)
    return {"version": ver, "flags": flags, "capacity": cap, "grain": grain,
            "desc_offset": doff, "desc_size": dsize, "gtes": gtes, "rgd": rgd, "gd": gd,
            "overhead": overhead, "unclean": unclean, "newline": nl, "compress": comp}


# --------------------------------------------------------------------------- extents

class _Extent:
    kind = "?"

    def __init__(self, path: Optional[str], start: int, sectors: int):
        self.path = path
        self.start = start                       # byte offset in the virtual disk
        self.length = sectors * SECTOR
        self.sectors = sectors
        self.exists = bool(path) and os.path.isfile(path)
        self.file_size = os.path.getsize(path) if self.exists else 0
        self.f = open(path, "rb") if self.exists else None
        self.problems = []                       # hard: make the disk incomplete
        self.warnings = []                       # soft: recorded, do not block
        self.bad = []                            # [start, end, reason], extent-relative, sorted
        self.size_ok = True
        self.gt_total = 0
        self.gt_missing = 0
        self.used_redundant = False
        self.orphan_grains = 0
        self._loaded = False

    def _name(self) -> str:
        return os.path.basename(self.path or "?")

    def load(self) -> None:
        if not self._loaded:
            self._loaded = True
            if not self.exists:
                self.bad = [[0, self.length, "extent file missing: %s" % self._name()]]
            else:
                self._load()
            self._bad_starts = [b[0] for b in self.bad]

    def _load(self) -> None:
        pass

    def _split(self, s: int, e: int):
        """Split [s, e) (extent-relative) into (start, end, reason-or-None)."""
        if not self.bad:
            yield s, e, None
            return
        i = max(0, bisect.bisect_right(self._bad_starts, s) - 1)
        cur = s
        while cur < e and i < len(self.bad):
            bs, be, why = self.bad[i]
            if be <= cur:
                i += 1
                continue
            if bs >= e:
                break
            if bs > cur:
                yield cur, bs, None
            yield max(cur, bs), min(e, be), why
            cur = min(e, be)
            i += 1
        if cur < e:
            yield cur, e, None

    def fill(self, buf: bytearray, base: int, s: int, e: int, bad: list) -> list:
        """Copy data for disk range [s, e) into buf (buf[0] is disk offset
        `base`). Returns the sub-ranges this extent does not hold (holes);
        appends (start, end, reason) to `bad` for unreadable parts."""
        self.load()
        holes = []
        for rs, re_, why in self._split(s - self.start, e - self.start):
            if why is not None:
                bad.append((rs + self.start, re_ + self.start, why))
            else:
                self._fill(buf, base - self.start, rs, re_, holes, bad)
        return holes

    def _fill(self, buf, bo, s, e, holes, bad) -> None:
        raise NotImplementedError

    def alloc(self) -> Iterator[tuple]:
        """Extent-relative (start, end) ranges that hold data."""
        yield 0, self.length

    def close(self) -> None:
        if self.f is not None:
            self.f.close()
            self.f = None


class _ZeroExtent(_Extent):
    kind = "ZERO"

    def __init__(self, start: int, sectors: int):
        _Extent.__init__(self, None, start, sectors)
        self.exists = True

    def _fill(self, buf, bo, s, e, holes, bad) -> None:
        pass


class _FlatExtent(_Extent):
    kind = "FLAT"

    def __init__(self, path: str, start: int, sectors: int, file_offset: int):
        _Extent.__init__(self, path, start, sectors)
        self.file_offset = file_offset * SECTOR

    def _load(self) -> None:
        have = self.file_size - self.file_offset
        if have < self.length:
            have = max(0, have)
            self.size_ok = False
            self.problems.append("%s: flat extent is %d bytes, descriptor needs %d (truncated)" % (
                self._name(), self.file_size, self.file_offset + self.length))
            self.bad = [[have, self.length, "flat extent truncated: %s" % self._name()]]
        elif have > self.length and self.file_offset == 0:
            self.warnings.append("%s: flat extent is %d bytes larger than the descriptor says" % (
                self._name(), have - self.length))

    def _fill(self, buf, bo, s, e, holes, bad) -> None:
        self.f.seek(self.file_offset + s)
        data = self.f.read(e - s)
        buf[s - bo:s - bo + len(data)] = data
        if len(data) != e - s:
            bad.append((self.start + s + len(data), self.start + e, "short read: %s" % self._name()))


class _SparseExtent(_Extent):
    """Hosted sparse extent (KDMV): plain or compressed / stream-optimized."""
    kind = "SPARSE"

    def __init__(self, path: str, start: int, sectors: int, header: Optional[dict] = None):
        _Extent.__init__(self, path, start, sectors)
        self.hdr = header
        if self.exists and header is None:
            self.f.seek(0)
            self.hdr = _parse_header(self.f.read(SECTOR))
        h = self.hdr or {}
        self.flags = h.get("flags", 0)
        self.compressed = bool(self.flags & 0x10000) or h.get("compress", 0) == 1
        self.markers = bool(self.flags & 0x20000)
        self.zero_gte = bool(self.flags & 0x4)
        self.grain = h.get("grain", 0)
        self.gb = self.grain * SECTOR
        self.gte = _u32_array(b"")
        self._cache = {}

    # ---- loading the grain map

    def _whole_bad(self, why: str) -> None:
        self.problems.append("%s: %s" % (self._name(), why))
        self.bad = [[0, self.length, "%s: %s" % (self._name(), why)]]

    def _load(self) -> None:
        h = self.hdr
        if h is None:
            self.size_ok = self.file_size >= SECTOR
            return self._whole_bad("no KDMV sparse header (file damaged or not a sparse extent)")
        g, gtes, cap = h["grain"], h["gtes"], h["capacity"]
        if g < 1 or g & (g - 1) or gtes < 1 or cap < 1:
            return self._whole_bad("sparse header has invalid geometry (grain %d, entries per table %d, "
                                   "capacity %d)" % (g, gtes, cap))
        if h["version"] not in (1, 2, 3):
            self.warnings.append("%s: unknown sparse header version %d" % (self._name(), h["version"]))
        if self.flags & 1 and h["newline"] != _NEWLINE_CHECK:
            self.problems.append("%s: newline-check bytes are altered (file went through a text-mode "
                                 "transfer; content cannot be trusted)" % self._name())
        if h["unclean"]:
            self.warnings.append("%s: uncleanShutdown flag is set (image taken from an open disk)" % self._name())
        if h["compress"] not in (0, 1):
            return self._whole_bad("unknown compression algorithm %d" % h["compress"])
        cap_bytes = cap * SECTOR
        if cap_bytes < self.length:
            self.problems.append("%s: header capacity (%d sectors) is smaller than the descriptor extent "
                                 "(%d sectors)" % (self._name(), cap, self.sectors))
            self.bad.append([cap_bytes, self.length, "%s: beyond the extent header capacity" % self._name()])
        elif cap_bytes > self.length:
            self.warnings.append("%s: header capacity (%d sectors) is larger than the descriptor extent "
                                 "(%d sectors)" % (self._name(), cap, self.sectors))
        if self.file_size < h["overhead"] * SECTOR:
            self.size_ok = False
            self.problems.append("%s: file is %d bytes, shorter than its own metadata area (%d bytes): "
                                 "truncated" % (self._name(), self.file_size, h["overhead"] * SECTOR))
        self.n_grains = -(-min(cap_bytes, self.length) // self.gb)
        self.n_gt = -(-cap // (g * gtes))
        self.gt_total = self.n_gt
        if self.compressed:
            self._load_stream()
        else:
            self._load_tables(h["gd"], h["rgd"] if self.flags & 2 else 0)
            self._check_plain()
        self.bad = [[s, e, w] for s, e, w in sorted(self.bad) if e > s]

    def _read_at(self, pos: int, n: int) -> Optional[bytes]:
        if pos < 0 or pos + n > self.file_size:
            return None
        self.f.seek(pos)
        b = self.f.read(n)
        return b if len(b) == n else None

    def _read_gd(self, sector: int) -> Optional[array.array]:
        if not sector or sector == GD_AT_END:
            return None
        b = self._read_at(sector * SECTOR, self.n_gt * 4)
        return _u32_array(b) if b is not None else None

    def _load_tables(self, gd_sec: int, rgd_sec: int, stream: bool = False) -> None:
        """Build self.gte (one u32 per grain) from the grain directory and
        tables, falling back to the redundant copies where the primary is
        absent, zero or out of file bounds."""
        gtes, cov = self.hdr["gtes"], self.hdr["gtes"] * self.gb
        gd = self._read_gd(gd_sec)
        rgd = self._read_gd(rgd_sec)
        name = self._name()
        if gd is None:
            if rgd is not None:
                self.used_redundant = True
                self.warnings.append("%s: primary grain directory is outside the file; redundant copy used" % name)
            else:
                self.size_ok = False
                self.gt_missing = self.n_gt
                return self._whole_bad("grain directory is outside the file (truncated)")
        tsize = gtes * 4
        blob = bytearray()
        zero_t = bytes(tsize)
        from_r = differ = ambiguous = took = 0
        missing = []
        for i in range(self.n_gt):
            p = self._read_at(gd[i] * SECTOR, tsize) if gd is not None and gd[i] else None
            r = self._read_at(rgd[i] * SECTOR, tsize) if rgd is not None and rgd[i] else None
            if p is None and r is None:
                if stream and gd is not None and gd[i] == 0:
                    blob += zero_t                # stream format omits empty tables
                else:
                    missing.append(i)
                    blob += zero_t
                continue
            if p is None:
                from_r += 1
                blob += r
            elif r is None or r == p:
                blob += p
            else:
                differ += 1
                pa, ra = _u32_array(p), _u32_array(r)
                for k in range(gtes):
                    if pa[k] != ra[k]:
                        if pa[k] == 0:
                            pa[k] = ra[k]
                            took += 1
                        elif ra[k] != 0:
                            ambiguous += 1
                            s = (i * gtes + k) * self.gb
                            self.bad.append([s, s + self.gb, "%s: primary and redundant grain tables "
                                             "point to different grains" % name])
                            pa[k] = 0
                if sys.byteorder != "little":     # pragma: no cover
                    pa.byteswap()
                blob += pa.tobytes()
        self.gte = _u32_array(bytes(blob))
        del self.gte[self.n_grains:]
        if from_r:
            self.used_redundant = True
            self.warnings.append("%s: %d grain table(s) read from the redundant copy (primary absent, zero "
                                 "or out of bounds)" % (name, from_r))
        if differ:
            self.used_redundant = self.used_redundant or took > 0
            self.warnings.append("%s: %d grain table(s) differ between primary and redundant copy; %d "
                                 "entr(ies) taken from the redundant copy" % (name, differ, took))
        if ambiguous:
            self.problems.append("%s: %d grain(s) are mapped differently by the primary and redundant grain "
                                 "tables" % (name, ambiguous))
        if missing:
            self.gt_missing += len(missing)
            self.problems.append("%s: %d of %d grain tables are absent or outside the file in both copies" % (
                name, len(missing), self.n_gt))
            for i in missing:
                self.bad.append([i * cov, min((i + 1) * cov, self.length),
                                 "%s: grain table %d missing" % (name, i)])

    def _mark_entries(self, pred, why: str) -> int:
        """Zero every grain-table entry for which pred(v) holds and record the
        grain as unreadable. Returns the count."""
        gte, gb, n = self.gte, self.gb, 0
        i, cnt = 0, len(gte)
        while i < cnt:
            if gte[i] and pred(gte[i]):
                j = i
                while j < cnt and gte[j] and pred(gte[j]):
                    gte[j] = 0
                    j += 1
                self.bad.append([i * gb, min(j * gb, self.length), why])
                n += j - i
                i = j
            else:
                i += 1
        return n

    def _check_plain(self) -> None:
        gte, g, name = self.gte, self.grain, self._name()
        if not len(gte):
            return
        fsec = self.file_size // SECTOR
        overhead = self.hdr["overhead"]
        zero_marks = gte.count(1) if self.zero_gte else 0
        if max(gte) + g > fsec:
            self.size_ok = False
            n = self._mark_entries(lambda v: v + g > fsec, "%s: grain lies beyond the end of the file "
                                   "(truncated)" % name)
            self.problems.append("%s: %d allocated grain(s) lie beyond the end of the file (file truncated "
                                 "at %d bytes)" % (name, n, self.file_size))
        allocated = len(gte) - gte.count(0) - zero_marks
        if fsec < overhead:
            return
        physical = (fsec - overhead) // g
        tail = (fsec - overhead) % g
        if tail or self.file_size % SECTOR:
            self.warnings.append("%s: file ends with a partial grain (%d bytes)" % (
                name, tail * SECTOR + self.file_size % SECTOR))
        orphans = physical - allocated
        if orphans <= 0:
            return
        if self.gt_missing:
            self.orphan_grains = orphans          # explained by the grain tables already reported missing
            return
        # Grains exist in the file that no grain table references: the grain
        # tables are incomplete (typical of an interrupted export). Decide
        # which unallocated ranges can no longer be trusted to be empty.
        self.orphan_grains = orphans
        lo = 2 if self.zero_gte else 1
        last = -1
        prev = 0
        monotonic = True
        for i, v in enumerate(gte):
            if v >= lo:
                if v < prev:
                    monotonic = False
                prev = v
                last = i
        top = (max(gte) + g) if last >= 0 else overhead
        at_tail = (fsec - top) // g == orphans
        gtes = self.hdr["gtes"]
        cov = gtes * self.gb
        if monotonic and at_tail:
            start = (last + 1) * self.gb
            first_gt = -(-(last + 1) // gtes)
            self.gt_missing += max(0, self.n_gt - first_gt)
            why = ("%s: %d grain(s) at the end of the file are not referenced by any grain table "
                   "(incomplete export)" % (name, orphans))
            if start < self.length:
                self.bad.append([start, self.length, why])
            self.problems.append("%s; virtual range from byte %d to the end of the extent (%d grain tables) "
                                 "cannot be read" % (why, start, max(0, self.n_gt - first_gt)))
            return
        empty = [t for t in range(self.n_gt) if not any(gte[t * gtes:(t + 1) * gtes])]
        self.gt_missing += len(empty)
        why = "%s: %d grain(s) in the file are not referenced by any grain table" % (name, orphans)
        for t in empty:
            self.bad.append([t * cov, min((t + 1) * cov, self.length), why])
        self.problems.append("%s; grain order is not sequential, so the %d empty grain table(s) are treated "
                             "as unreadable and other unallocated grains may also be affected" % (why, len(empty)))

    # ---- stream-optimized

    def _footer(self) -> Optional[dict]:
        b = self._read_at(self.file_size - 2 * SECTOR, 2 * SECTOR)
        if b is None:
            return None
        ft = _parse_header(b[:SECTOR])
        if ft is None or ft["gd"] in (0, GD_AT_END):
            return None
        if b[SECTOR:SECTOR + 16] != bytes(16):
            self.warnings.append("%s: no end-of-stream marker after the footer" % self._name())
        return ft

    def _load_stream(self) -> None:
        h, name = self.hdr, self._name()
        gd_sec = h["gd"]
        if gd_sec == GD_AT_END:
            ft = self._footer()
            if ft is None:
                self.size_ok = False
                return self._scan_markers()
            if (ft["capacity"], ft["grain"], ft["gtes"]) != (h["capacity"], h["grain"], h["gtes"]):
                self.problems.append("%s: footer geometry differs from the header" % name)
            gd_sec = ft["gd"]
        self._load_tables(gd_sec, 0, stream=True)
        gte = self.gte
        if not len(gte):
            return
        fsec = self.file_size // SECTOR
        if max(gte) >= fsec:
            self.size_ok = False
            n = self._mark_entries(lambda v: v >= fsec, "%s: grain lies beyond the end of the file" % name)
            self.problems.append("%s: %d grain(s) lie beyond the end of the file" % (name, n))
        top = max(gte)
        if top:
            b = self._read_at(top * SECTOR, 12)
            size = struct.unpack("<QI", b)[1] if b else 0
            if not b or not size or top * SECTOR + 12 + size > self.file_size:
                self.size_ok = False
                self.problems.append("%s: the last compressed grain is cut off" % name)
                self._mark_entries(lambda v: v == top, "%s: compressed grain is cut off" % name)

    def _scan_markers(self) -> None:
        """Footer absent (stream cut off): rebuild the grain map by walking the
        markers. Everything after the last complete grain is unreadable."""
        h, name, g = self.hdr, self._name(), self.grain
        self.problems.append("%s: stream-optimized footer is missing (file truncated at %d bytes); grain map "
                             "rebuilt by scanning markers" % (name, self.file_size))
        ent = _u32_array(bytes(4 * self.n_grains))
        pos = max(h["overhead"], 1) * SECTOR
        found = 0
        last_lba = -1
        monotonic = True
        cap = h["capacity"]
        while pos + SECTOR <= self.file_size:
            self.f.seek(pos)
            m = self.f.read(16)
            val, size, typ = struct.unpack("<QII", m)
            if size:
                end = pos + 12 + size
                if end > self.file_size or val % g or val >= cap:
                    break
                gi = val // g
                if gi < len(ent):
                    ent[gi] = pos // SECTOR
                found += 1
                if val < last_lba:
                    monotonic = False
                last_lba = max(last_lba, val)
                pos = -(-end // SECTOR) * SECTOR
            elif typ in (1, 2, 3) and 0 < val < (1 << 32):
                pos += (1 + val) * SECTOR
            else:
                break
        self.gte = ent
        self.gt_missing = self.n_gt
        why = "%s: stream cut off; data after the last complete grain was not received" % name
        if monotonic:
            start = (last_lba // g + 1) * self.gb if last_lba >= 0 else 0
            if start < self.length:
                self.bad.append([start, self.length, why])
            self.gt_missing = max(0, self.n_gt - -(-start // (h["gtes"] * self.gb)))
        else:
            i, n = 0, len(ent)
            while i < n:
                if ent[i]:
                    i += 1
                    continue
                j = i
                while j < n and not ent[j]:
                    j += 1
                self.bad.append([i * self.gb, min(j * self.gb, self.length), why])
                i = j
        self.warnings.append("%s: %d grain(s) recovered by marker scan" % (name, found))

    def _cgrain(self, gi: int, sector: int) -> bytes:
        data = self._cache.get(gi)
        if data is not None:
            return data
        pos = sector * SECTOR
        hd = self._read_at(pos, 12)
        if hd is None:
            raise _GrainError("%s: compressed grain header beyond end of file" % self._name())
        lba, size = struct.unpack("<QI", hd)
        if lba != gi * self.grain or not size:
            raise _GrainError("%s: grain marker does not match its grain table entry" % self._name())
        raw = self._read_at(pos + 12, size)
        if raw is None:
            raise _GrainError("%s: compressed grain is cut off" % self._name())
        try:
            data = zlib.decompress(raw)
        except zlib.error:
            try:
                data = zlib.decompressobj(-15).decompress(raw)
            except zlib.error:
                raise _GrainError("%s: compressed grain does not inflate (corrupt)" % self._name())
        want = min(self.gb, self.hdr["capacity"] * SECTOR - gi * self.gb)
        if len(data) < want:
            raise _GrainError("%s: compressed grain inflates to %d bytes, expected %d" % (
                self._name(), len(data), want))
        if len(self._cache) >= _GRAIN_CACHE:
            self._cache.pop(next(iter(self._cache)))
        self._cache[gi] = data
        return data

    # ---- reading

    def _fill(self, buf, bo, s, e, holes, bad) -> None:
        gb, g = self.gb, self.grain
        g0 = s // gb
        ent = self.gte[g0:(e - 1) // gb + 1]
        n = len(ent)
        zero_mark = 1 if self.zero_gte else -1
        f = self.f
        i = 0
        while i < n:
            v = ent[i]
            j = i + 1
            rs = max(s, (g0 + i) * gb)
            if v == 0 or v == zero_mark:
                while j < n and ent[j] == v:
                    j += 1
                if v == 0:
                    holes.append((rs + self.start, min(e, (g0 + j) * gb) + self.start))
            elif self.compressed:
                re_ = min(e, (g0 + j) * gb)
                try:
                    data = self._cgrain(g0 + i, v)
                except _GrainError as x:
                    bad.append((rs + self.start, re_ + self.start, str(x)))
                else:
                    off = rs - (g0 + i) * gb
                    buf[rs - bo:re_ - bo] = data[off:off + re_ - rs]
            else:
                while j < n and ent[j] == v + (j - i) * g:
                    j += 1
                re_ = min(e, (g0 + j) * gb)
                f.seek(v * SECTOR + rs - (g0 + i) * gb)
                data = f.read(re_ - rs)
                buf[rs - bo:rs - bo + len(data)] = data
                if len(data) != re_ - rs:
                    bad.append((rs + len(data) + self.start, re_ + self.start,
                                "short read: %s" % self._name()))
            i = j

    def alloc(self) -> Iterator[tuple]:
        self.load()
        gte, gb, n = self.gte, self.gb, len(self.gte)
        if not n:
            return
        if 0 not in gte:
            yield 0, min(n * gb, self.length)
            return
        i = 0
        while i < n:
            if gte[i]:
                j = i + 1
                while j < n and gte[j]:
                    j += 1
                yield i * gb, min(j * gb, self.length)
                i = j
            else:
                i += 1


# --------------------------------------------------------------------------- one link of a chain

class _Layer:
    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        self.dir = os.path.dirname(self.path)
        if not os.path.isfile(self.path):
            raise FileNotFoundError("no such image file: %s" % path)
        fsize = os.path.getsize(self.path)
        with open(self.path, "rb") as f:
            head = f.read(SECTOR)
            embedded = None
            hdr = None
            if head[:4] == b"KDMV":
                hdr = _parse_header(head)
                if hdr is None:
                    raise ValueError("%s: sparse header is cut off (file is %d bytes)" % (path, fsize))
                if not hdr["desc_offset"]:
                    raise ValueError("%s is one sparse extent of a split disk (no embedded descriptor); "
                                     "pass the .vmdk descriptor file instead" % path)
                f.seek(hdr["desc_offset"] * SECTOR)
                embedded = f.read(min(hdr["desc_size"] * SECTOR, _MAX_DESCRIPTOR))
            elif head[:4] == b"COWD":
                raise ValueError("%s: ESX COWD sparse extent (vmfsSparse) is not supported" % path)
            elif head[:8] == b"\xbe\xba\xfe\xca\x00\x00\x00\x00":
                raise ValueError("%s: seSparse extent is not supported" % path)
            elif fsize > _MAX_DESCRIPTOR:
                raise ValueError("%s is neither a VMDK descriptor nor a hosted sparse file (if it is a raw "
                                 "flat extent, pass its .vmdk descriptor)" % path)
            else:
                f.seek(0)
                embedded = None
                text = _decode(f.read(_MAX_DESCRIPTOR))
        if embedded is not None:
            text = _decode(embedded.split(b"\0", 1)[0])
        d = _parse_descriptor(text)
        keys = d["keys"]
        if "createtype" not in keys or not d["extents"]:
            raise ValueError("%s: no VMDK descriptor found (createType / extent lines missing)" % path)
        self.create_type = keys["createtype"]
        ct = self.create_type.lower()
        if ct in _UNSUPPORTED_CREATE:
            raise ValueError("%s: disk type %s is not supported" % (path, _UNSUPPORTED_CREATE[ct]))
        if any(k.startswith("encryption.") for k in keys) or "keysafe" in text.lower():
            raise ValueError("%s: encrypted VMDK (createType %s) is not supported" % (path, self.create_type))
        self.cid = keys.get("cid", "").lower()
        self.parent_cid = keys.get("parentcid", "ffffffff").lower()
        self.parent_hint = keys.get("parentfilenamehint", "")
        self.extents = []
        pos = 0
        single = embedded is not None and len(d["extents"]) == 1
        for x in d["extents"]:
            t = x["type"]
            p = None
            if x["file"] is not None:
                name = x["file"].replace("\\\\", "\\")
                p = self.path if single else self._resolve(name)
            if t == "ZERO":
                ext = _ZeroExtent(pos, x["sectors"])
            elif t in ("FLAT", "VMFS"):
                if p is None:
                    raise ValueError("%s: %s extent line has no file name" % (path, t))
                ext = _FlatExtent(p, pos, x["sectors"], x["offset"])
            elif t == "SPARSE":
                if p is None:
                    raise ValueError("%s: SPARSE extent line has no file name" % path)
                if os.path.isfile(p) and p != self.path:
                    with open(p, "rb") as ef:
                        magic = ef.read(4)
                    if magic == b"COWD":
                        raise ValueError("%s: ESX COWD sparse extent (vmfsSparse) is not supported" % p)
                ext = _SparseExtent(p, pos, x["sectors"], hdr if p == self.path else None)
            else:
                raise ValueError("%s: extent type %s (createType %s) is not supported" % (
                    path, t, self.create_type))
            self.extents.append(ext)
            pos += ext.length
        self.size = pos
        self._starts = [x.start for x in self.extents]

    def _resolve(self, name: str) -> str:
        """Path of an extent or parent named in the descriptor: relative to the
        descriptor's directory; a path from another machine that does not
        exist here is looked up by base name next to the descriptor."""
        foreign = bool(re.match(r"^[A-Za-z]:[\\/]|^\\\\", name))
        if foreign:
            name = name.replace("\\", "/")
        cand = name if os.path.isabs(name) else os.path.join(self.dir, name)
        if not os.path.isfile(cand):
            local = os.path.join(self.dir, os.path.basename(name))
            if foreign or os.path.isfile(local):
                return os.path.abspath(local)
        return os.path.abspath(cand)

    def parent_path(self) -> Optional[str]:
        if self.parent_hint:
            return self._resolve(self.parent_hint)
        if self.parent_cid not in ("ffffffff", ""):
            return os.path.join(self.dir, "(parent not named: parentFileNameHint absent)")
        return None

    def files(self) -> list:
        out = [self.path]
        for x in self.extents:
            if x.path and x.path not in out:
                out.append(x.path)
        return out

    def fill(self, buf: bytearray, base: int, s: int, e: int, bad: list) -> list:
        holes = []
        i = max(0, bisect.bisect_right(self._starts, s) - 1)
        while s < e and i < len(self.extents):
            x = self.extents[i]
            xe = x.start + x.length
            if s < xe:
                holes.extend(x.fill(buf, base, s, min(e, xe), bad))
                s = min(e, xe)
            i += 1
        return holes

    def alloc(self) -> Iterator[tuple]:
        for x in self.extents:
            for s, e in x.alloc():
                yield s + x.start, e + x.start

    def bad(self) -> list:
        out = []
        for x in self.extents:
            x.load()
            out.extend([s + x.start, e + x.start] for s, e, _w in x.bad)
        return _merge(out)

    def close(self) -> None:
        for x in self.extents:
            x.close()


# --------------------------------------------------------------------------- public API

class Disk:
    """One virtual disk: the given link plus all its parents."""

    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        self.layers = []
        self.missing_parent = None
        self.bad_reads = []                      # [[start, end], ...] zero-filled by non-strict reads
        self._integrity = None
        seen = set()
        p = self.path
        try:
            while p is not None:
                rp = os.path.realpath(p)
                if rp in seen or len(self.layers) >= _MAX_CHAIN:
                    raise ValueError("%s: parent chain loops or is longer than %d links" % (path, _MAX_CHAIN))
                seen.add(rp)
                layer = _Layer(p)
                self.layers.append(layer)
                p = layer.parent_path()
                if p is not None and not os.path.isfile(p):
                    self.missing_parent = p
                    p = None
        except BaseException:
            self.close()
            raise
        top = self.layers[0]
        self.size = top.size
        self.info = {
            "create_type": top.create_type,
            "cid": top.cid,
            "parent_cid": top.parent_cid,
            "parent_hint": top.parent_hint,
            "extents": [{"file": x.path or "", "type": x.kind, "sectors": x.sectors,
                         "exists": x.exists, "size": x.file_size} for x in top.extents],
            "chain": [l.path for l in self.layers] + ([self.missing_parent] if self.missing_parent else []),
            "stream_optimized": any(isinstance(x, _SparseExtent) and x.compressed
                                    for l in self.layers for x in l.extents),
        }

    # ---- reading

    def read(self, offset: int, length: int, strict: bool = True) -> bytes:
        if offset < 0 or length < 0:
            raise ValueError("negative offset or length")
        end = min(offset + length, self.size)
        if offset >= end:
            return b""
        buf = bytearray(end - offset)
        holes = [(offset, end)]
        bad = []
        for layer in self.layers:
            nxt = []
            for s, e in holes:
                if s < layer.size:
                    nxt.extend(layer.fill(buf, offset, s, min(e, layer.size), bad))
            holes = nxt
            if not holes:
                break
        if holes and self.missing_parent:
            why = "parent disk missing: %s" % os.path.basename(self.missing_parent)
            bad.extend((s, e, why) for s, e in holes)
        if bad:
            bad.sort()
            if strict:
                raise UnreadableRange(bad[0][0], bad[0][1], bad[0][2])
            self.bad_reads = _merge(self.bad_reads + [[s, e] for s, e, _w in bad])
        return bytes(buf)

    def is_allocated(self, offset: int) -> bool:
        if not 0 <= offset < self.size:
            return False
        for layer in self.layers:
            if offset >= layer.size:
                continue
            i = max(0, bisect.bisect_right(layer._starts, offset) - 1)
            x = layer.extents[i]
            x.load()
            if isinstance(x, _SparseExtent):
                gi = (offset - x.start) // x.gb if x.gb else 0
                if gi < len(x.gte) and x.gte[gi]:
                    return True
            else:
                return True
        return False

    def _alloc_list(self) -> list:
        acc = []
        for layer in self.layers:
            acc.extend([s, min(e, self.size)] for s, e in layer.alloc() if s < self.size)
        return _merge(acc)

    def allocated_ranges(self) -> Iterator[tuple]:
        """(start, end) byte ranges that hold data in any link of the chain."""
        for s, e in self._alloc_list():
            yield s, e

    # ---- integrity

    def integrity(self) -> dict:
        """Completeness of the file set. Reads metadata only (headers, grain
        directories and tables), never grain data."""
        if self._integrity is not None:
            return self._integrity
        problems, warnings, missing = [], [], []
        gt_total = gt_missing = orphans = 0
        sizes_ok = True
        used_r = False
        unread = []
        uncovered = [[0, self.size]]
        for n, layer in enumerate(self.layers):
            for x in layer.extents:
                x.load()
                if not x.exists:
                    missing.append(x.path)
                    problems.append("extent file missing: %s" % x.path)
                problems.extend(x.problems)
                warnings.extend(x.warnings)
                gt_total += x.gt_total
                gt_missing += x.gt_missing
                orphans += x.orphan_grains
                sizes_ok = sizes_ok and x.size_ok
                used_r = used_r or x.used_redundant
            if n + 1 < len(self.layers):
                par = self.layers[n + 1]
                if layer.parent_cid != par.cid:
                    problems.append("parent CID mismatch: %s expects parent CID %s but %s has CID %s (the "
                                    "parent changed after the snapshot was taken)" % (
                                        os.path.basename(layer.path), layer.parent_cid,
                                        os.path.basename(par.path), par.cid))
            lbad = layer.bad()
            lalloc = _merge([s, e] for s, e in layer.alloc())
            unread.extend(_intersect(uncovered, lbad))
            uncovered = _subtract(uncovered, _merge(lalloc + lbad))
            uncovered = _intersect(uncovered, [[0, layer.size]])
        if self.missing_parent:
            missing.append(self.missing_parent)
            problems.append("parent disk missing: %s (every range not stored in the snapshot itself is "
                            "unreadable)" % self.missing_parent)
            unread.extend(uncovered)
        unread = _merge(unread)
        if unread:
            total = sum(e - s for s, e in unread)
            problems.append("%d byte(s) of the virtual disk in %d range(s) cannot be read" % (total, len(unread)))
        self._integrity = {
            "complete": not (problems or unread or missing),
            "problems": problems,
            "warnings": warnings,
            "unreadable_ranges": unread,
            "unreadable_bytes": sum(e - s for s, e in unread),
            "grain_tables_total": gt_total,
            "grain_tables_missing": gt_missing,
            "orphan_grains": orphans,
            "allocated_bytes": sum(e - s for s, e in self._alloc_list()),
            "file_sizes_ok": sizes_ok,
            "used_redundant_gd": used_r,
            "missing_files": missing,
        }
        return self._integrity

    def close(self) -> None:
        for layer in self.layers:
            layer.close()

    def __enter__(self) -> "Disk":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def open_disk(path: str) -> Disk:
    """Open a .vmdk descriptor or a monolithic sparse / stream-optimized file.

    Raises ValueError (naming the type) for formats this module does not read
    and FileNotFoundError when `path` itself is absent. Missing extents or
    parents do not raise here: integrity() reports them and reads of the
    affected ranges raise UnreadableRange.
    """
    return Disk(path)


def find_disk_files(path: str) -> list:
    """Every file the disk needs (descriptor, extents, parents), present or not."""
    d = Disk(path)
    try:
        out = []
        for layer in d.layers:
            for p in layer.files():
                if p not in out:
                    out.append(p)
        if d.missing_parent and d.missing_parent not in out:
            out.append(d.missing_parent)
        return out
    finally:
        d.close()
