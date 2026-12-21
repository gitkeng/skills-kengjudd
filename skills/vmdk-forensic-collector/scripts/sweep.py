"""Sweep: search the image for known indicators; optionally carve hit windows.

  sweep.py run --evidence ROOT --indicators FILE [--volume ID ...] [--scope files|all]
               [--carve] [--carve-window 4096] [--carve-cap-mb 200]

Each volume is read once, linearly, in large blocks. Indicators are matched as ASCII/UTF-8
and as UTF-16LE. Output is 04_sweep/hits.tsv: indicator index, volume, where, id, path,
offset, count. Matched text is never written or printed; `sweep-summary.json` says what
was searched, what was skipped and what could not be read.

Exit codes: 0 done (also when nothing was found), 2 usage or I/O error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse
import array
import bisect
import re
import struct

import _common
import _layout
import _match
import _vmdk
import extract as X

BLOCK = 4 << 20
SMALLEST = 4096                 # a damaged range is narrowed down to this many bytes
MIB = 1 << 20
KINDS = ("ip", "name", "path", "account", "port", "hash", "string")
CASE_INSENSITIVE_KINDS = ("ip", "name", "path", "account", "string", "hash")
MIN_BYTES = 4                   # shorter values match everywhere and say nothing
FIND_ENGINE_MAX = 24            # up to this many byte patterns: bytes.find per pattern
MAX_OFFSETS = 1000000           # hit offsets kept per indicator and volume; beyond that only counted
MAX_RANGES_RECORDED = 1000
EXT_FS = X.EXT_FS

MAPPING_HELP = (
    "where = file: the hit lies in clusters/blocks owned by a live entry of the listing. Mapped on NTFS: "
    "non-resident $DATA streams (unnamed and named) and directory index blocks ($I30) of live records, and "
    "hits inside $MFT itself, which are attributed to the MFT record they fall in (file name or resident "
    "content of that record, live or deleted). Mapped on ext2/3/4: data blocks of live files, directories "
    "and symlinks (the journal appears as its inode). NOT mapped, reported as where = raw: NTFS attributes "
    "other than $DATA and $I30 that are stored outside the MFT (attribute lists, reparse data, extended "
    "attributes), ext inode tables, extent-tree and indirect blocks, xattr "
    "blocks, group metadata, and everything on a volume whose allocation map or listing cannot be read. "
    "where = unallocated: the filesystem's own bitmap ($Bitmap, ext block bitmaps) marks the cluster/block "
    "free (only searched with --scope all). Volumes without a readable filesystem (swap, gaps, unsupported "
    "or encrypted filesystems) are searched only with --scope all and always give where = raw. "
    "offset is a byte offset from the start of the volume, also for hits inside files; id is the MFT record "
    "or inode number. indicator_index is the 1-based data row of the indicators file. When one indicator "
    "contains another, an occurrence counts for both. Not searched at all: values shorter than %d bytes, "
    "kind `port`, compressed or encrypted content (NTFS-compressed files, gzip logs, EFS) and disk ranges "
    "the container cannot read; sweep-summary.json lists them." % MIN_BYTES)


# --------------------------------------------------------------------------- indicators

class Needle(object):
    __slots__ = ("ind", "cmp", "ci", "ip", "wide", "n")

    def __init__(self, ind: int, raw: bytes, ci: bool, ip: bool, wide: bool):
        self.ind, self.ci, self.ip, self.wide = ind, ci, ip, wide
        self.cmp = raw.lower() if ci else raw
        self.n = len(raw)


def load_indicators(path: str) -> tuple:
    """-> (rows as written to 04_sweep/indicators.tsv, needles, skipped [{index, kind, reason}])"""
    try:
        header = _common.tsv_header(path)
        rows = list(_common.read_tsv(path))
    except OSError as x:
        _layout.die("cannot read %s: %s" % (path, x))
    if "kind" not in header or "value" not in header:
        _layout.die("%s: expected a TSV with the columns %s" % (path, ", ".join(_layout.INDICATOR_COLUMNS)))
    needles, skipped, out = [], [], []
    for n, r in enumerate(rows, 1):
        kind, value = (r.get("kind") or "").strip().lower(), r.get("value") or ""
        out.append({"kind": kind, "value": value, "source": r.get("source") or ""})
        if kind not in KINDS:
            _layout.die("%s row %d: kind must be one of %s" % (path, n, ", ".join(KINDS)))
        if kind == "port":
            skipped.append({"index": n, "kind": kind, "reason": "a port number is not searchable as bytes"})
            continue
        variants = [value]
        if kind == "path":
            variants += [value.replace("/", "\\"), value.replace("\\", "/")]
        ci = kind in CASE_INSENSITIVE_KINDS
        seen = set()
        for v in variants:
            for wide in (False, True):
                try:
                    raw = v.encode("utf-16-le" if wide else "utf-8", "surrogatepass" if wide else "surrogateescape")
                except UnicodeError:
                    continue
                if len(v.encode("utf-8", "surrogateescape")) < MIN_BYTES or raw in seen:
                    continue
                seen.add(raw)
                needles.append(Needle(n, raw, ci, kind == "ip", wide))
        if not seen:
            skipped.append({"index": n, "kind": kind, "reason": "value shorter than %d bytes" % MIN_BYTES})
    return out, needles, skipped


def _ip_ok(buf, pos: int, nd: Needle) -> bool:
    """An address must not continue with a digit on either side."""
    step = 2 if nd.wide else 1

    def digit(b) -> bool:
        return len(b) == step and 48 <= b[0] <= 57 and (step == 1 or b[1] == 0)
    return not digit(buf[pos - step:pos] if pos >= step else b"") and not digit(buf[pos + nd.n:pos + nd.n + step])


class FindEngine(object):
    """bytes.find per pattern: exact, overlapping occurrences included."""
    name = "find"

    def __init__(self, needles: list):
        self.needles = needles
        self.any_ci = any(nd.ci for nd in needles)

    def scan(self, buf: bytes):
        low = buf.lower() if self.any_ci else buf
        for k, nd in enumerate(self.needles):
            hay = low if nd.ci else buf
            pos = hay.find(nd.cmp)
            while pos >= 0:
                if not nd.ip or _ip_ok(buf, pos, nd):
                    yield pos, k
                pos = hay.find(nd.cmp, pos + 1)


class RegexEngine(object):
    """One alternation over all patterns (longest first). A pattern contained in the matched
    one is credited as well; occurrences that only partly overlap an earlier match are not seen."""
    name = "regex"

    def __init__(self, needles: list):
        self.needles = needles
        order = sorted(range(len(needles)), key=lambda k: -needles[k].n)
        parts = []
        for k in order:
            nd = needles[k]
            body = re.escape(nd.cmp)
            parts.append(b"(?P<n%d>%s)" % (k, b"(?i:" + body + b")" if nd.ci else body))
        self.rx = re.compile(b"|".join(parts), re.S)
        lows = [nd.cmp.lower() for nd in needles]
        self.inside = {}
        for a in range(len(needles)):
            for b in range(len(needles)):
                if a == b or needles[b].n > needles[a].n:
                    continue
                pos = lows[a].find(lows[b])
                while pos >= 0:
                    self.inside.setdefault(a, []).append((b, pos))
                    pos = lows[a].find(lows[b], pos + 1)

    def scan(self, buf: bytes):
        needles = self.needles
        for m in self.rx.finditer(buf):
            k = int(m.lastgroup[1:])
            p = m.start()
            nd = needles[k]
            if not nd.ip or _ip_ok(buf, p, nd):
                yield p, k
            for k2, rel in self.inside.get(k, ()):
                n2 = needles[k2]
                piece = buf[p + rel:p + rel + n2.n]
                if (piece.lower() if n2.ci else piece) == n2.cmp and (not n2.ip or _ip_ok(buf, p + rel, n2)):
                    yield p + rel, k2


# --------------------------------------------------------------------------- ranges

def intersect(a: list, b: list) -> list:
    out = []
    i = j = 0
    while i < len(a) and j < len(b):
        s, e = max(a[i][0], b[j][0]), min(a[i][1], b[j][1])
        if s < e:
            out.append((s, e))
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return out


def subtract(a: list, b: list) -> list:
    out = []
    j = 0
    for s, e in a:
        cur = s
        while j < len(b) and b[j][1] <= cur:
            j += 1
        k = j
        while k < len(b) and b[k][0] < e:
            if b[k][0] > cur:
                out.append((cur, b[k][0]))
            cur = max(cur, b[k][1])
            k += 1
        if cur < e:
            out.append((cur, e))
    return out


def bitmap_ranges(bitmap: bytes, unit: int, base: int, limit: int) -> list:
    """Byte ranges the bitmap marks in use, coarsely: only free runs of at least 256 units
    (32 zero bytes of bitmap) are left out."""
    out = []
    pos = 0
    for m in re.finditer(rb"\x00{32,}", bitmap):
        if m.start() > pos:
            out.append((base + pos * 8 * unit, min(limit, base + m.start() * 8 * unit)))
        pos = m.end()
    if pos < len(bitmap):
        out.append((base + pos * 8 * unit, min(limit, base + len(bitmap) * 8 * unit)))
    return [(s, e) for s, e in out if s < e]


# --------------------------------------------------------------------------- filesystem maps

class FsMap(object):
    """Allocation bitmap of a filesystem and, on demand, the owner of given clusters/blocks."""
    unit = 1
    bitmap = None

    def allocated(self, unit_no: int):
        """True / False, or None when the bitmap does not say."""
        return None

    def scan_ranges(self, size: int):
        return None

    def owners(self, units: list) -> dict:
        return {}


class NtfsMap(FsMap):
    def __init__(self, vol, fs, listing: str):
        self.vol, self.fs, self.listing = vol, fs, listing
        self.unit = fs.cluster_size
        self.note = ""
        try:
            s = fs.open(6)
            self.bitmap = s.read(0, s.size)
        except Exception as x:
            self.bitmap = None
            self.note = "$Bitmap not readable (%s)" % type(x).__name__

    def allocated(self, unit_no: int):
        if self.bitmap is None or unit_no >> 3 >= len(self.bitmap):
            return None
        return bool(self.bitmap[unit_no >> 3] >> (unit_no & 7) & 1)

    def scan_ranges(self, size: int):
        if self.bitmap is None:
            return None
        return bitmap_ranges(self.bitmap, self.unit, 0, size)

    def owners(self, units: list) -> dict:
        """units: sorted cluster numbers with hits -> {cluster: (id, path)}"""
        fs = self.fs
        owners = {}

        def claim(lo, hi, ident):
            i = bisect.bisect_left(units, lo)
            while i < len(units) and units[i] < hi:
                owners.setdefault(units[i], ident)
                i += 1

        def runs_of(stream, ident):
            for start, end, lcn in zip(stream._starts, stream._ends, stream._lcns):
                if lcn is not None:
                    claim(lcn, lcn + end - start, ident)

        mft_runs = []
        try:
            mft = fs.open(0)
            mft_runs = [(lcn, end - start, start) for start, end, lcn in zip(mft._starts, mft._ends, mft._lcns)
                        if lcn is not None]
        except Exception:
            pass
        total = len(units)
        for row in _common.read_tsv(self.listing):
            if row.get("state") != "live" or "extension" in (row.get("flags") or ""):
                continue
            typ = row.get("type")
            if typ not in ("file", "dir"):
                continue
            try:
                rid = int(row["id"])
            except (KeyError, ValueError):
                continue
            path = row.get("path") or ""
            names = [n for n, _s in _match.parse_streams(row.get("streams") or "")]
            if typ == "file" and (row.get("size") or "0") != "0":
                names.insert(0, "")
            for name in names:
                try:
                    runs_of(fs.open(rid, name), (rid, path + (":" + name if name else "")))
                except AttributeError:
                    raise
                except Exception:
                    continue
            if typ == "dir":
                try:
                    runs_of(fs.raw_attr(rid, 0xA0, "$I30"), (rid, path))
                except AttributeError:
                    raise
                except Exception:
                    pass
            if len(owners) == total:
                break
        # hits inside $MFT: name the record they fall in
        want = {}
        cl, rs = fs.cluster_size, fs.record_size
        for u, ident in owners.items():
            if ident[0] == 0:
                for lcn, count, vcn in mft_runs:
                    if lcn <= u < lcn + count:
                        want[u] = (vcn + u - lcn) * cl
                        break
        self.mft_offsets = want             # cluster -> byte offset of that cluster inside $MFT
        self.record_size = rs
        return owners

    def record_paths(self, records: set) -> dict:
        out = {}
        if not records:
            return out
        for row in _common.read_tsv(self.listing):
            try:
                rid = int(row["id"])
            except (KeyError, ValueError):
                continue
            if rid in records and rid not in out:
                out[rid] = row.get("path") or ""
                if len(out) == len(records):
                    break
        return out


class ExtMap(FsMap):
    def __init__(self, vol, fs, listing: str):
        self.vol, self.fs, self.listing = vol, fs, listing
        self.unit = fs.block_size
        self.note = ""
        self.base = 0
        try:
            self.bitmap = self._load_bitmap()
        except Exception as x:
            self.bitmap = None
            self.note = "block bitmaps not readable (%s)" % type(x).__name__

    def _load_bitmap(self):
        """One bit per block from the first data block on; a group whose bitmap is not
        initialised or not readable is stored as all ones and remembered as unknown."""
        fs = self.fs
        bs, ds, bpg = fs.block_size, fs.desc_size, fs.blocks_per_group
        if fs._incompat & 0x10 or bpg % 8:
            self.note = "meta_bg layout: block bitmaps not read"
            return None
        per = bs // ds
        raw = self.vol.read((fs.first_data_block + 1) * bs, -(-fs.groups // per) * bs)
        wide = fs._is64 and ds >= 64
        out = bytearray()
        self.unknown = set()
        for g in range(fs.groups):
            o = g * ds
            bb = struct.unpack_from("<I", raw, o)[0]
            if wide:
                bb |= struct.unpack_from("<I", raw, o + 32)[0] << 32
            flags = struct.unpack_from("<H", raw, o + 18)[0] if fs._csum_gd else 0
            data = None
            if not flags & 0x2:
                try:
                    data = self.vol.read(bb * bs, bs)[:bpg // 8]
                except _vmdk.UnreadableRange:
                    data = None
            if data is None or len(data) != bpg // 8:
                self.unknown.add(g)
                data = b"\xff" * (bpg // 8)
            out += data
        self.base = fs.first_data_block
        self.bpg = bpg
        return bytes(out)

    def allocated(self, unit_no: int):
        if self.bitmap is None:
            return None
        n = unit_no - self.base
        if n < 0 or n >> 3 >= len(self.bitmap) or n // self.bpg in self.unknown:
            return None
        return bool(self.bitmap[n >> 3] >> (n & 7) & 1)

    def scan_ranges(self, size: int):
        if self.bitmap is None:
            return None
        out = bitmap_ranges(self.bitmap, self.unit, self.base * self.unit, size)
        if self.base and (not out or out[0][0] > 0):
            out.insert(0, (0, min(size, self.base * self.unit)))
        return out

    def owners(self, units: list) -> dict:
        fs = self.fs
        owners = {}
        seen = set()
        total = len(units)
        for row in _common.read_tsv(self.listing):
            if row.get("state") != "live" or row.get("type") not in ("file", "dir", "link"):
                continue
            try:
                ino = int(row["id"])
            except (KeyError, ValueError):
                continue
            if ino in seen:
                continue
            seen.add(ino)
            try:
                blocks = fs.open(ino)._map
            except AttributeError:
                raise
            except Exception:
                continue
            ident = (ino, row.get("path") or "")
            for _lb, n, pb, _unw in blocks:
                i = bisect.bisect_left(units, pb)
                while i < len(units) and units[i] < pb + n:
                    owners.setdefault(units[i], ident)
                    i += 1
            if len(owners) == total:
                break
        return owners


class XfsMap(ExtMap):
    """Allocation from the by-block free-space B+trees: every block is allocated except the
    free extents they list. Mapped file blocks are AG-relative; ``fs.linear_block`` turns them
    into volume block numbers."""

    def _load_bitmap(self):
        fs = self.fs
        total = min(fs.dblocks, fs.agcount * fs.agblocks)
        free, _per_ag = fs.free_extents()
        bm = bytearray(b"\xff" * -(-total // 8))
        for start, n in free:
            a, b = start, min(start + n, total)
            while a < b and a & 7:                          # leading bits
                bm[a >> 3] &= ~(1 << (a & 7)) & 0xFF
                a += 1
            whole = (b - a) >> 3
            if whole:
                bm[a >> 3:(a >> 3) + whole] = bytes(whole)
                a += whole << 3
            while a < b:                                    # trailing bits
                bm[a >> 3] &= ~(1 << (a & 7)) & 0xFF
                a += 1
        self.base = 0
        self.bpg = total or 1
        self.unknown = set()
        return bytes(bm)

    def owners(self, units: list) -> dict:
        fs = self.fs
        owners = {}
        seen = set()
        total = len(units)
        for row in _common.read_tsv(self.listing):
            if row.get("state") != "live" or row.get("type") not in ("file", "dir", "link"):
                continue
            try:
                ino = int(row["id"])
            except (KeyError, ValueError):
                continue
            if ino in seen:
                continue
            seen.add(ino)
            try:
                blocks = fs._block_map(fs.inode(ino))
            except Exception:
                continue
            ident = (ino, row.get("path") or "")
            for _lb, n, pb, _unw in blocks:
                lin = fs.linear_block(pb)
                i = bisect.bisect_left(units, lin)
                while i < len(units) and units[i] < lin + n:
                    owners.setdefault(units[i], ident)
                    i += 1
            if len(owners) == total:
                break
        return owners


# --------------------------------------------------------------------------- scanning

class VolumeScan(object):
    """Linear search of one volume over the given ranges."""

    def __init__(self, vol, engine, keep: int):
        self.vol, self.engine, self.keep = vol, engine, keep
        self.hits = {}                  # indicator index -> array of volume offsets
        self.lens = {}                  # indicator index -> longest pattern length seen at a hit
        self.overflow = {}
        self.scanned = 0
        self.unreadable = []

    def _try(self, pos: int, n: int):
        try:
            data = self.vol.read(pos, n)
        except _vmdk.UnreadableRange:
            return None
        return data if len(data) == n else None

    def _bad(self, s: int, e: int) -> None:
        if self.unreadable and self.unreadable[-1][1] == s:
            self.unreadable[-1][1] = e
        else:
            self.unreadable.append([s, e])

    def _salvage(self, pos: int, n: int):
        """Readable parts of a range whose read failed, down to SMALLEST bytes; the rest is
        recorded as unreadable. A range whose two ends both fail is given up as a whole."""
        if n <= SMALLEST:
            self._bad(pos, pos + n)
            return
        if self._try(pos, SMALLEST) is None and self._try(pos + n - SMALLEST, SMALLEST) is None:
            self._bad(pos, pos + n)
            return
        half = (n // 2 + SMALLEST - 1) // SMALLEST * SMALLEST
        for q, m in ((pos, half), (pos + half, n - half)):
            if m <= 0:
                continue
            data = self._try(q, m)
            if data is not None:
                yield q, data
            else:
                for item in self._salvage(q, m):
                    yield item

    def _blocks(self, s: int, e: int):
        pos = s
        while pos < e:
            n = min(BLOCK, e - pos)
            data = self._try(pos, n)
            if data is not None:
                yield pos, data
            else:
                for item in self._salvage(pos, n):
                    yield item
            pos += n

    def run(self, ranges: list, tick) -> None:
        needles, keep = self.engine.needles, self.keep
        for s, e in ranges:
            carry, expected = b"", None
            for off, data in self._blocks(s, e):
                self.scanned += len(data)
                tick(self.scanned)
                if data.count(0) == len(data):
                    carry, expected = b"", None
                    continue
                if off != expected:
                    carry = b""
                buf = carry + data if carry else data
                base = off - len(carry)
                skip = len(carry)
                for p, k in self.engine.scan(buf):
                    nd = needles[k]
                    if p + nd.n <= skip:
                        continue            # lies wholly in the part already searched
                    arr = self.hits.get(nd.ind)
                    if arr is None:
                        arr = self.hits[nd.ind] = array.array("Q")
                    if len(arr) >= MAX_OFFSETS:
                        self.overflow[nd.ind] = self.overflow.get(nd.ind, 0) + 1
                        continue
                    arr.append(base + p)
                    if nd.n > self.lens.get(nd.ind, 0):
                        self.lens[nd.ind] = nd.n
                carry = buf[-keep:] if keep else b""
                expected = off + len(data)


def lv_claims(vols: list) -> dict:
    """disk index -> sorted (start, end) disk ranges that belong to assembled LVM logical volumes."""
    out = {}
    for v in vols:
        if v.kind != "lvm-lv":
            continue
        for b in v.backing:
            if b.get("disk_index") is not None and b.get("offset") is not None:
                out.setdefault(b["disk_index"], []).append((b["offset"], b["offset"] + b["length"]))
    return {k: sorted(r) for k, r in out.items()}


def without_claims(vol, ranges: list, claims: dict) -> list:
    """Remove from an LVM PV the parts already searched as logical volumes."""
    pos = 0
    taken = []
    for b in vol.backing:
        di, off, ln = b.get("disk_index"), b.get("offset"), b["length"]
        if di is not None and off is not None:
            for s, e in claims.get(di, []):
                lo, hi = max(s, off), min(e, off + ln)
                if lo < hi:
                    taken.append((pos + lo - off, pos + hi - off))
        pos += ln
    return subtract(ranges, sorted(taken)) if taken else ranges


def sweep_volume(ev: str, vol, disks: list, cache: dict, engine, keep: int, scope: str, claims: dict) -> dict:
    """-> {rows: [...], outside: [(offset, length, indicator, where)], doc: {...}}"""
    ranges = X.volume_alloc_ranges(vol, disks, cache)
    doc = {"volume": vol.id, "kind": vol.kind, "fstype": vol.fstype, "size": vol.size,
           "allocation_map": "none", "file_map": "none", "notes": []}
    fmap = None
    listing = _layout.listing_tsv(ev, vol.id)
    if vol.supported:
        try:
            if vol.fstype == "ntfs":
                import _ntfs
                fmap = NtfsMap(vol, _ntfs.NTFS(vol), listing)
            elif vol.fstype == "xfs":
                import _xfs
                fmap = XfsMap(vol, _xfs.XfsFS(vol), listing)
            else:
                import _ext
                fmap = ExtMap(vol, _ext.ExtFS(vol), listing)
            if fmap.note:
                doc["notes"].append(fmap.note)
        except Exception as x:
            doc["notes"].append("filesystem could not be opened (%s: %s); searched as raw" % (type(x).__name__, X.one_line(x)))
        if fmap is not None and fmap.bitmap is not None:
            doc["allocation_map"] = "filesystem bitmap"
            if scope == "files":
                ranges = intersect(ranges, fmap.scan_ranges(vol.size))
        elif scope == "files":
            doc["notes"].append("no allocation map: the whole volume was searched and unmapped hits are reported as raw")
    elif vol.kind == "lvm-pv":
        ranges = without_claims(vol, ranges, claims)
    scan = VolumeScan(vol, engine, keep)
    ticker = _common.Ticker("sweep %s" % vol.id, sum(e - s for s, e in ranges))

    def tick(done: int) -> None:
        if ticker.tick(done, "bytes"):
            _common.stage_update(ev, "sweep", "%s: %d bytes searched" % (vol.id, done))

    scan.run(ranges, tick)
    doc.update({"bytes_searched": scan.scanned, "ranges_searched": len(ranges),
                "unreadable_ranges": scan.unreadable[:MAX_RANGES_RECORDED],
                "unreadable_bytes": sum(e - s for s, e in scan.unreadable)})
    rows, outside = [], []
    counts = {"file": 0, "unallocated": 0, "raw": 0}
    owners, mft_paths = {}, {}
    if scan.hits and fmap is not None:
        units = sorted(set(off // fmap.unit for arr in scan.hits.values() for off in arr))
        if os.path.isfile(listing):
            try:
                owners = fmap.owners(units)
                doc["file_map"] = "built from the listing"
                if isinstance(fmap, NtfsMap) and fmap.mft_offsets:
                    recs = set()
                    for arr in scan.hits.values():
                        for off in arr:
                            base = fmap.mft_offsets.get(off // fmap.unit)
                            if base is not None:
                                recs.add((base + off % fmap.unit) // fmap.record_size)
                    mft_paths = fmap.record_paths(recs)
            except Exception as x:
                owners = {}
                doc["file_map"] = "unavailable"
                doc["notes"].append("file map could not be built (%s); hits are reported as raw or unallocated"
                                    % type(x).__name__)
        else:
            doc["file_map"] = "unavailable"
            doc["notes"].append("no listing for this volume; hits are not attributed to files")
    dropped = 0
    for ind in sorted(scan.hits):
        groups = {}
        nlen = scan.lens.get(ind, 0)
        for off in scan.hits[ind]:
            where, rid, path = "raw", "", ""
            if fmap is not None:
                u = off // fmap.unit
                ident = owners.get(u)
                if ident is not None:
                    where, rid, path = "file", ident[0], ident[1]
                    if rid == 0 and mft_paths:
                        base = fmap.mft_offsets.get(u)
                        if base is not None:
                            rec = (base + off % fmap.unit) // fmap.record_size
                            if rec in mft_paths:
                                rid, path = rec, mft_paths[rec]
                elif fmap.allocated(u) is False:
                    where = "unallocated"
            if where == "unallocated" and scope == "files":
                dropped += 1
                continue
            counts[where] += 1
            key = (where, rid, path) if where == "file" else (where, off // MIB)
            g = groups.get(key)
            if g is None:
                groups[key] = [off, 1, where, rid, path]
            else:
                g[1] += 1
            if where != "file":
                outside.append((off, nlen, ind, where))
        for g in sorted(groups.values()):
            rows.append({"indicator_index": ind, "volume": vol.id, "where": g[2], "id": g[3], "path": g[4],
                         "offset": g[0], "count": g[1]})
        if scan.overflow.get(ind):
            rows.append({"indicator_index": ind, "volume": vol.id, "where": "raw", "id": "", "path": "",
                         "offset": "", "count": scan.overflow[ind]})
            doc["notes"].append("indicator %d: %d further hits were counted but not located (more than %d hits)"
                                % (ind, scan.overflow[ind], MAX_OFFSETS))
    if dropped:
        doc["notes"].append("%d hits in small free areas next to allocated data were left out (--scope files)" % dropped)
    doc["hits"] = counts
    return {"rows": rows, "outside": outside, "doc": doc}


# --------------------------------------------------------------------------- carving

def carve(ev: str, vols: dict, outside: dict, window: int, cap: int, scope: str, old_manifest: dict) -> tuple:
    """Save a window around every hit outside files. -> (manifest rows, summary dict)"""
    rows = []
    summary = {"scope": scope, "carve_window": window, "cap_bytes": cap, "bytes_saved": 0, "files_saved": 0,
               "cap_reached": False, "per_volume": []}
    left = cap
    for vid in sorted(outside):
        vol = vols[vid]
        wins = []
        for off, nlen, ind, where in sorted(outside[vid]):
            s, e = max(0, off - window), min(vol.size, off + nlen + window)
            if wins and s <= wins[-1][1]:
                wins[-1][1] = max(wins[-1][1], e)
                wins[-1][2].add(ind)
                wins[-1][3] += 1
                wins[-1][4].add(where)
            else:
                wins.append([s, e, {ind}, 1, {where}])
        doc = {"volume": vid, "hits_outside_files": len(outside[vid]), "windows": len(wins), "windows_saved": 0,
               "bytes_saved": 0, "windows_not_saved_cap": 0, "windows_unreadable": []}
        voldir = _common.volume_dirname(vid)
        rel_dir = "02_extract/raw/%s/carve" % voldir
        for s, e, inds, nhits, wheres in wins:
            n = e - s
            if n > left:
                doc["windows_not_saved_cap"] += 1
                summary["cap_reached"] = True
                continue
            rel = "%s/%s-off%012d-len%d.bin" % (rel_dir, voldir, s, n)
            src = "<carve:%d+%d>" % (s, n)
            key = (vid, "", "", src)
            dest = _common.safe_join(ev, rel)
            old = old_manifest.get(key)
            if old is not None and os.path.isfile(dest) and os.path.getsize(dest) == n:
                rows.append(old)
            else:
                try:
                    data = vol.read(s, n)
                    if len(data) != n:
                        raise _vmdk.UnreadableRange(s + len(data), e, "short read")
                except _vmdk.UnreadableRange as x:
                    doc["windows_unreadable"].append([s, e, X.one_line(x.reason, 120)])
                    continue
                X.make_dirs(ev, rel_dir, 3)
                out = X.write_dest(dest, 0o600, iter([data]))
                rows.append({"volume": vid, "mount": "", "id": "", "seq": "", "stream": "", "src_path": src,
                             "state": "unallocated" if wheres == {"unallocated"} else "raw",
                             "size_listing": "", "bytes_written": out["stored"], "sha256": out["sha256"],
                             "mtime": "", "row": ",".join("sweep:%d" % i for i in sorted(inds)), "priority": "",
                             "class": "restricted", "dest": rel,
                             "note": "carve:offset=%d:length=%d:window=%d:hits=%d" % (s, n, window, nhits)})
            left -= n
            doc["windows_saved"] += 1
            doc["bytes_saved"] += n
        summary["per_volume"].append(doc)
        summary["bytes_saved"] += doc["bytes_saved"]
        summary["files_saved"] += doc["windows_saved"]
    return rows, summary


# --------------------------------------------------------------------------- hits in files

def hit_files_not_collected(ev: str, hit_rows: list) -> list:
    """One row per file that holds an indicator and has no manifest row for its content
    (unnamed stream, not a tail-only copy). Paths only; never the matched text."""
    have = set()
    for r in X.Results.read(_layout.manifest(ev)):
        if r.get("id") and not r.get("stream") and "tail:" not in (r.get("note") or ""):
            have.add((r.get("volume"), str(r.get("id"))))
    files = {}
    for r in hit_rows:
        if r.get("where") != "file" or str(r.get("id")) in ("", "None"):
            continue
        key = (r.get("volume"), str(r.get("id")))
        if key in have:
            continue
        f = files.setdefault(key, {"volume": key[0], "id": key[1], "path": r.get("path") or "", "inds": set(), "hits": 0})
        f["inds"].add(int(r.get("indicator_index") or 0))
        f["hits"] += int(r.get("count") or 0)
    out = []
    for key in sorted(files, key=lambda k: (k[0], files[k]["path"])):
        f = files[key]
        out.append({"volume": f["volume"], "id": f["id"], "path": f["path"],
                    "indicators": ",".join(str(i) for i in sorted(f["inds"])), "hits": f["hits"]})
    return out


# --------------------------------------------------------------------------- command

def cmd_run(a) -> int:
    ev = _layout.check_evidence_root(a.evidence, allow_git=a.allow_git)
    case = _layout.load_case(ev)
    if a.carve_window < 0 or a.carve_cap_mb < 0:
        _layout.die("--carve-window and --carve-cap-mb must not be negative")
    ind_rows, needles, skipped = load_indicators(a.indicators)
    target = _layout.indicators_tsv(ev)
    os.makedirs(_layout.sweep_dir(ev), exist_ok=True)
    try:
        os.chmod(_layout.sweep_dir(ev), 0o700)
    except OSError:
        pass
    if os.path.realpath(a.indicators) != os.path.realpath(target):
        _common.write_tsv(target, _layout.INDICATOR_COLUMNS, ind_rows, mode=0o600)
    os.chmod(target, 0o600)
    ind_sha = _common.sha256_file(target)
    if not needles:
        _layout.die("%s holds no searchable indicator (%d rows, %d not searchable)" % (a.indicators, len(ind_rows), len(skipped)))
    engine = (FindEngine if (a.engine == "find" or (a.engine == "auto" and len(needles) <= FIND_ENGINE_MAX))
              else RegexEngine)(needles)
    keep = max(nd.n for nd in needles) + 1
    disks, vols = X.open_image(case)
    try:
        _layout.check_not_near_image(ev, _layout.image_files(case))
        by_id = {v.id: v for v in vols}
        for vid in a.volume:
            if vid not in by_id:
                _layout.die("no volume %r (known: %s)" % (vid, ", ".join(sorted(by_id))))
        todo, left_out = [], []
        vol_dicts = [v.to_dict() for v in vols]
        for v in vols:
            if a.volume and v.id not in a.volume:
                continue
            if not v.size:
                continue
            if not v.supported and _match.has_found_children(v.to_dict(), vol_dicts):
                # a disk without a partition table: the filesystems and gaps found on it are
                # volumes of their own and together cover it; searching it too would read twice
                left_out.append({"volume": v.id, "kind": v.kind, "fstype": v.fstype,
                                 "reason": "covered by the volumes found on this disk (%slost*, %sgap*): "
                                           "searched through them" % (v.id, v.id)})
                continue
            if v.supported or a.scope == "all":
                todo.append(v)
            else:
                left_out.append({"volume": v.id, "kind": v.kind, "fstype": v.fstype,
                                 "reason": "no readable filesystem: searched only with --scope all"})
        _common.stage_start(ev, "sweep", "%d volume(s), scope %s" % (len(todo), a.scope))
        claims = lv_claims(vols)
        cache = {}
        rows, outside, docs = [], {}, []
        for v in todo:
            res = sweep_volume(ev, v, disks, cache, engine, keep, a.scope, claims)
            rows.extend(res["rows"])
            docs.append(res["doc"])
            if res["outside"]:
                outside[v.id] = res["outside"]
        # hits.tsv: rows of volumes not searched in this run stay, unless the indicators changed
        prev = _common.read_json(_layout.sweep_summary_json(ev), None) or {}
        done = set(v.id for v in todo)
        old_rows = []
        if prev.get("indicators_sha256") == ind_sha and os.path.isfile(_layout.hits_tsv(ev)):
            old_rows = [r for r in _common.read_tsv(_layout.hits_tsv(ev)) if r.get("volume") not in done]
        _common.write_tsv(_layout.hits_tsv(ev), _layout.HIT_COLUMNS, old_rows + rows)
        totals = {"file": 0, "unallocated": 0, "raw": 0}
        for d in docs:
            for k in totals:
                totals[k] += d["hits"][k]
        summary = {
            "schema_version": _layout.SCHEMA_VERSION, "generated": _common.now_utc(), "scope": a.scope,
            "engine": engine.name, "indicators": len(ind_rows), "indicators_sha256": ind_sha,
            "indicators_searched": len(set(nd.ind for nd in needles)), "indicators_not_searched": skipped,
            "encodings": ["ascii/utf-8", "utf-16le"], "volumes": docs, "volumes_not_searched": left_out,
            "bytes_searched": sum(d["bytes_searched"] for d in docs),
            "unreadable_bytes": sum(d["unreadable_bytes"] for d in docs), "hits": totals,
            "not_searched": "compressed or encrypted content, values shorter than %d bytes, kind port, "
                            "unreadable ranges; with scope files also free space and volumes without a "
                            "readable filesystem" % MIN_BYTES}
        # files that hold an indicator and are not in the evidence set: the agent extracts them
        # next (extract.py run --paths-file, one line '<volume><TAB><path>' per row)
        todo_files = hit_files_not_collected(ev, old_rows + rows)
        _common.write_tsv(_layout.hit_files_tsv(ev), _layout.HIT_FILE_COLUMNS, todo_files)
        summary["hit_files"] = len(set((r["volume"], str(r["id"])) for r in old_rows + rows if r.get("where") == "file"))
        summary["hit_files_not_collected"] = len(todo_files)
        _common.write_json_atomic(_layout.sweep_summary_json(ev), summary)
        arts = [os.path.relpath(p, ev) for p in (_layout.hits_tsv(ev), _layout.sweep_summary_json(ev),
                                                 _layout.hit_files_tsv(ev))]
        if a.carve:
            old_manifest = {X.manifest_key(r): r for r in X.Results.read(_layout.manifest(ev))}
            try:
                crow, csum = carve(ev, by_id, outside, a.carve_window, a.carve_cap_mb * MIB, a.scope, old_manifest)
            except X.DestError as x:
                _common.stage_finish(ev, "sweep", "failed", note="carve stopped: %s" % X.one_line(x))
                _layout.die(str(x))
            if crow:
                res = X.Results(ev)
                for r in crow:
                    res.manifest[X.manifest_key(r)] = r
                res.write(manifest_only=True)
            csum.update({"schema_version": _layout.SCHEMA_VERSION, "generated": _common.now_utc(),
                         "bytes_searched": summary["bytes_searched"], "hits": totals,
                         "hits_outside_files": totals["unallocated"] + totals["raw"],
                         "volumes_searched": sorted(done),
                         "result": "saved" if csum["files_saved"] else "empty"})
            _common.write_json_atomic(_layout.carve_summary_json(ev), csum)
            arts.append(os.path.relpath(_layout.carve_summary_json(ev), ev))
            print("carve: %d window(s), %d bytes saved under 02_extract/raw/<volume>/carve/ (class restricted)%s" % (
                csum["files_saved"], csum["bytes_saved"], "; cap reached, some windows not saved" if csum["cap_reached"] else ""))
        note = "%d bytes searched on %d volume(s); hits: %d in files, %d unallocated, %d raw; %d bytes unreadable" % (
            summary["bytes_searched"], len(docs), totals["file"], totals["unallocated"], totals["raw"],
            summary["unreadable_bytes"])
        _common.stage_finish(ev, "sweep", "done", arts, note)
        print(note)
        per = {}
        for r in rows:
            per.setdefault(r["indicator_index"], {"file": 0, "unallocated": 0, "raw": 0})[r["where"]] += int(r["count"])
        for n in range(1, len(ind_rows) + 1):
            if n in per:
                print("indicator %d (%s): file %d, unallocated %d, raw %d" % (
                    n, ind_rows[n - 1]["kind"], per[n]["file"], per[n]["unallocated"], per[n]["raw"]))
        for sk in skipped:
            print("indicator %d (%s) not searched: %s" % (sk["index"], sk["kind"], sk["reason"]))
        none = [n for n in range(1, len(ind_rows) + 1) if n not in per and not any(s["index"] == n for s in skipped)]
        if none:
            print("no hit for indicator(s): %s (searched: %s)" % (", ".join(str(n) for n in none), summary["scope"]))
        for d in docs:
            if d["unreadable_bytes"]:
                print("volume %s: %d bytes could not be read and were not searched" % (d["volume"], d["unreadable_bytes"]))
        if todo_files:
            print("%d file(s) hold an indicator and are NOT in MANIFEST.tsv (first %d):" % (len(todo_files), min(20, len(todo_files))))
            for r in todo_files[:20]:
                print("  %s\t%s  (indicators %s, %s hits)" % (r["volume"], r["path"], r["indicators"], r["hits"]))
            print("extract them: put '<volume><TAB><path>' lines from 04_sweep/hit-files-not-collected.tsv into a "
                  "paths file and run extract.py run --paths-file FILE --reason \"sweep hits\" [--class quarantine]")
        else:
            print("every file that holds an indicator is in MANIFEST.tsv")
        print("wrote 04_sweep/hits.tsv, 04_sweep/hit-files-not-collected.tsv and 04_sweep/sweep-summary.json")
        return 0
    finally:
        for d in disks:
            d.close()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sweep.py",
                                description="Sweep stage. Reads the image; writes only inside the evidence root. "
                                            "Matched text is never printed or stored.")
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser(
        "run", help="search volumes for the indicators",
        description="Searches every readable volume linearly for the indicators (ASCII/UTF-8 and UTF-16LE; kinds "
                    "ip, name, path, account, string and hash without regard to letter case; an ip is not matched "
                    "inside a longer number). --scope files searches what the filesystem marks allocated; --scope "
                    "all also searches free space and volumes without a readable filesystem (swap, gaps, "
                    "unsupported filesystems). Writes ROOT/04_sweep/hits.tsv and sweep-summary.json; copies the "
                    "indicators to ROOT/04_sweep/indicators.tsv with mode 600. " + MAPPING_HELP)
    r.add_argument("--evidence", required=True, metavar="ROOT")
    r.add_argument("--indicators", required=True, metavar="FILE",
                   help="TSV with the columns kind, value, source (kind: %s)" % "|".join(KINDS))
    r.add_argument("--volume", action="append", default=[], metavar="ID", help="only this volume; repeatable")
    r.add_argument("--scope", choices=("files", "all"), default="files")
    r.add_argument("--carve", action="store_true",
                   help="save the bytes around every hit that is not inside a file (unallocated or raw) under "
                        "ROOT/02_extract/raw/<volume>/carve/ (class restricted, mode 600), overlapping windows "
                        "merged; writes 04_sweep/carve-summary.json also when nothing is saved")
    r.add_argument("--carve-window", type=int, default=4096, metavar="BYTES",
                   help="bytes kept before and after each hit (default 4096)")
    r.add_argument("--carve-cap-mb", type=int, default=200, metavar="MB", help="total size of carved data (default 200)")
    r.add_argument("--engine", choices=("auto", "find", "regex"), default="auto", help=argparse.SUPPRESS)
    r.add_argument("--allow-git", action="store_true")
    r.set_defaults(func=cmd_run)
    return p


def main(argv=None) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    if not getattr(a, "func", None):
        p.print_usage(sys.stderr)
        return 2
    return a.func(a)


if __name__ == "__main__":
    sys.exit(_common.logged_main("sweep.py", main))
