"""Read-only NTFS reader over a Volume-like object (library module, imported, never run).

The volume only has to provide ``size`` and ``read(offset, length, strict=True) -> bytes``.
Nothing here writes anywhere. Times are UTC ISO 8601 with ``Z``; paths use ``/``.

Behaviour worth knowing before trusting a result:

* ``Stream.read`` returns zeros past the initialized size (valid data length) and in holes.
  On-disk bytes past the initialized size are never returned.
* A range that should hold data but has no run (extension record gone, run list damaged)
  raises ``NTFSError``; it is never silently zero-filled. Such streams carry the flag
  ``incomplete``.
* Deleted records are listed as found. Their clusters may have been reused since; this
  reader does not consult ``$Bitmap``. A deleted record whose parent chain cannot be
  verified by sequence number gets ``path_ok=False`` and a path under ``/<orphan>/``.
* A record with several hard links is listed once: ``path`` is the first non-DOS name in
  the record, the others are in ``Entry.other_paths``. Match patterns against all of them.
* EFS streams are returned as stored (ciphertext) and flagged ``encrypted``.
* WOF / CompactOS files are flagged ``wof``: their unnamed stream is a hole, the real
  (compressed) content is the ``WofCompressedData`` stream, which is not decompressed here.
"""
from __future__ import annotations

import bisect
import struct
import time
from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional, Tuple

AT_SI = 0x10
AT_LIST = 0x20
AT_FN = 0x30
AT_VOLINFO = 0x70
AT_DATA = 0x80
AT_INDEX_ROOT = 0x90
AT_INDEX_ALLOC = 0xA0
AT_BITMAP = 0xB0
AT_REPARSE = 0xC0

AF_COMPRESSED = 0x0001
AF_ENCRYPTED = 0x4000
AF_SPARSE = 0x8000

REPARSE_TAG_WOF = 0x80000017
ROOT = 5
_REF_MASK = 0xFFFFFFFFFFFF
_EPOCH_DIFF = 11644473600
_FIXUP_STRIDE = 512
_MISSING = -1


class NTFSError(Exception):
    """Structure that cannot be read as NTFS, or a stream range with no backing run."""


# ----------------------------------------------------------------------------- helpers

def filetime_to_iso(ft: int) -> str:
    """FILETIME (100 ns since 1601) -> 'YYYY-MM-DDTHH:MM:SS[.fffffff]Z'; '' when zero or out of range.

    The fraction keeps the full 100 ns precision with trailing zeros stripped; a whole
    second has no fraction at all (a zeroed fraction is a timestomping signal).
    """
    if ft <= 0 or ft >= 0x7FFFFFFFFFFFFFFF:
        return ""
    secs = ft // 10000000 - _EPOCH_DIFF
    if secs < -11644473600 or secs > 253402300799:
        return ""
    try:
        text = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(secs))
    except (OverflowError, OSError, ValueError):
        return ""
    frac = ft % 10000000
    if frac:
        return text + "." + ("%07d" % frac).rstrip("0") + "Z"
    return text + "Z"


def decode_runs(buf: bytes) -> List[Tuple[Optional[int], int]]:
    """Data-run list -> [(lcn or None for a sparse run, cluster count)]."""
    out: List[Tuple[Optional[int], int]] = []
    pos = 0
    lcn = 0
    n = len(buf)
    while pos < n:
        head = buf[pos]
        if head == 0:
            break
        len_size = head & 0x0F
        off_size = head >> 4
        if len_size == 0 or len_size > 8 or off_size > 8 or pos + 1 + len_size + off_size > n:
            raise NTFSError("bad data run header 0x%02x at byte %d" % (head, pos))
        count = int.from_bytes(buf[pos + 1:pos + 1 + len_size], "little")
        if count == 0:
            raise NTFSError("data run of zero clusters at byte %d" % pos)
        if off_size == 0:
            out.append((None, count))
        else:
            start = pos + 1 + len_size
            lcn += int.from_bytes(buf[start:start + off_size], "little", signed=True)
            if lcn < 0:
                raise NTFSError("data run with negative cluster number at byte %d" % pos)
            out.append((lcn, count))
        pos += 1 + len_size + off_size
    return out


def lznt1_decompress(buf: bytes, out_len: Optional[int] = None, need: int = 0) -> bytes:
    """Decompress an LZNT1 buffer (a sequence of chunks, each standing for 4096 bytes).

    With ``out_len`` the result is exactly that long (zero-padded or cut). A chunk shorter
    than 4096 bytes that is followed by another chunk is zero-padded to 4096.
    Raises NTFSError on a malformed chunk; never guesses: every chunk header must carry the
    LZNT1 signature (bits 12-14 = 3), and with ``need`` the chunks must produce at least that
    many bytes (the part of the unit that holds file data), otherwise the buffer is not what
    it was taken for.
    """
    out = bytearray()
    pos = 0
    n = len(buf)
    while pos + 2 <= n and (out_len is None or len(out) < out_len):
        header = buf[pos] | (buf[pos + 1] << 8)
        if header == 0:
            break
        if (header >> 12) & 7 != 3:
            raise NTFSError("LZNT1 chunk header 0x%04X at byte %d has no LZNT1 signature" % (header, pos))
        pos += 2
        end = pos + (header & 0x0FFF) + 1
        if end > n:
            raise NTFSError("LZNT1 chunk runs past the end of the buffer")
        start = len(out)
        if not header & 0x8000:
            out += buf[pos:end]
        else:
            while pos < end:
                flags = buf[pos]
                pos += 1
                for bit in range(8):
                    if pos >= end:
                        break
                    if not (flags >> bit) & 1:
                        out.append(buf[pos])
                        pos += 1
                        continue
                    if pos + 2 > end:
                        raise NTFSError("LZNT1 token cut off at the end of a chunk")
                    token = buf[pos] | (buf[pos + 1] << 8)
                    pos += 2
                    done = len(out) - start
                    if done == 0:
                        raise NTFSError("LZNT1 back reference at the start of a chunk")
                    offset_bits = max(4, (done - 1).bit_length())
                    length_bits = 16 - offset_bits
                    dist = (token >> length_bits) + 1
                    length = (token & ((1 << length_bits) - 1)) + 3
                    if dist > done:
                        raise NTFSError("LZNT1 back reference before the start of a chunk")
                    src = len(out) - dist
                    if dist >= length:
                        out += out[src:src + length]
                    else:
                        pattern = bytes(out[src:])
                        out += (pattern * (length // dist + 1))[:length]
            if len(out) - start > 4096:
                raise NTFSError("LZNT1 chunk expands to more than 4096 bytes")
        pos = end
        produced = len(out) - start
        if produced < 4096 and pos + 2 <= n and (buf[pos] | buf[pos + 1]):
            out += bytes(4096 - produced)
    if len(out) < need:
        raise NTFSError("LZNT1 data ends after %d bytes, the unit holds %d bytes of file data" % (len(out), need))
    if out_len is not None:
        if len(out) < out_len:
            out += bytes(out_len - len(out))
        return bytes(out[:out_len])
    return bytes(out)


class _Attr(object):
    __slots__ = ("type", "name", "flags", "attr_id", "resident", "value", "start_vcn", "last_vcn",
                 "cu_shift", "alloc", "real", "init", "csize", "run_bytes", "record")

    def __init__(self) -> None:
        self.value = b""
        self.start_vcn = 0
        self.last_vcn = 0
        self.cu_shift = 0
        self.alloc = 0
        self.real = 0
        self.init = 0
        self.csize = -1
        self.run_bytes = b""


def _parse_attrs(rec: bytearray, recno: int) -> Tuple[List[_Attr], bool]:
    """Attributes of one fixed-up record -> (attrs, clean). clean=False when the walk hit a bad header."""
    out: List[_Attr] = []
    size = len(rec)
    pos = struct.unpack_from("<H", rec, 0x14)[0]
    used = struct.unpack_from("<I", rec, 0x18)[0]
    limit = min(size, used) if used >= 0x30 else size
    while pos + 8 <= limit:
        atype, length = struct.unpack_from("<II", rec, pos)
        if atype == 0xFFFFFFFF:
            return out, True
        if length < 0x18 or pos + length > size:
            return out, False
        a = _Attr()
        a.type = atype
        a.record = recno
        nonres = rec[pos + 8]
        name_len = rec[pos + 9]
        name_off, a.flags, a.attr_id = struct.unpack_from("<HHH", rec, pos + 10)
        if name_len:
            if name_off + 2 * name_len > length:
                return out, False
            a.name = bytes(rec[pos + name_off:pos + name_off + 2 * name_len]).decode("utf-16-le", "replace")
        else:
            a.name = ""
        if nonres == 0:
            a.resident = True
            vlen, voff = struct.unpack_from("<IH", rec, pos + 16)
            if voff + vlen > length:
                return out, False
            a.value = bytes(rec[pos + voff:pos + voff + vlen])
            a.real = a.init = a.alloc = vlen
        else:
            if length < 0x40:
                return out, False
            a.resident = False
            a.start_vcn, a.last_vcn, run_off, a.cu_shift = struct.unpack_from("<QQHH", rec, pos + 16)
            a.alloc, a.real, a.init = struct.unpack_from("<QQQ", rec, pos + 40)
            if run_off < 0x40 or run_off > length:
                return out, False
            header_end = min(run_off, name_off) if name_len else run_off
            if header_end >= 0x48 and a.flags & (AF_COMPRESSED | AF_SPARSE):
                a.csize = struct.unpack_from("<Q", rec, pos + 64)[0]
            a.run_bytes = bytes(rec[pos + run_off:pos + length])
        out.append(a)
        pos += length
    return out, False


def _best_name(attrs: List[_Attr]) -> Tuple[Optional[_Attr], int]:
    """-> ($FILE_NAME attribute to use (non-DOS preferred), number of non-DOS names)."""
    best = None
    links = 0
    for a in attrs:
        if a.type != AT_FN or not a.resident or len(a.value) < 66:
            continue
        namespace = a.value[65]
        if namespace != 2:
            links += 1
            if best is None or best.value[65] == 2:
                best = a
        elif best is None:
            best = a
    return best, links


def _fn_name(value: bytes) -> str:
    return value[66:66 + 2 * value[64]].decode("utf-16-le", "replace")


# ----------------------------------------------------------------------------- Entry

@dataclass
class Entry(object):
    record: int
    seq: int
    in_use: bool
    is_dir: bool
    path: str
    path_ok: bool
    parent: int
    size: int = 0
    alloc_size: int = 0
    si_crtime: str = ""
    si_mtime: str = ""
    si_ctime: str = ""       # MFT record changed
    si_atime: str = ""
    fn_crtime: str = ""
    fn_mtime: str = ""
    fn_ctime: str = ""
    fn_atime: str = ""
    streams: List[str] = field(default_factory=list)   # named $DATA streams as "name:size"
    flags: List[str] = field(default_factory=list)
    # additions to the contract fields
    parent_seq: int = 0
    base: int = 0            # base record number when this is an extension record, else 0
    links: int = 0           # number of non-DOS $FILE_NAME attributes
    reparse_tag: int = 0
    other_paths: List[str] = field(default_factory=list)   # further hard-link paths (path holds the first name)


# ----------------------------------------------------------------------------- Stream

class Stream(object):
    """One attribute's content (normally a $DATA stream)."""

    def __init__(self, fs: "NTFS", pieces: List[_Attr], incomplete: bool = False, label: str = "") -> None:
        self._fs = fs
        self._label = label
        head = pieces[0]
        self.flags = set()          # type: set
        self._data = None           # type: Optional[bytes]
        self._starts = []           # type: List[int]
        self._ends = []             # type: List[int]
        self._lcns = []             # type: List[Optional[int]]
        self._cu = 0
        self.reparse_tag = 0        # set by NTFS.open() for the unnamed stream
        self._unit_cache = (-1, b"")
        if head.resident:
            self._data = head.value
            self.size = self.initialized = self.allocated = len(head.value)
            self.flags.add("resident")
        else:
            self.size = head.real
            self.initialized = min(head.init, head.real)
            self.allocated = head.csize if head.csize >= 0 else head.alloc
            if head.flags & AF_COMPRESSED and head.cu_shift:
                self._cu = 1 << head.cu_shift
                self.flags.add("compressed")
            next_vcn = 0
            for p in pieces:
                if p.start_vcn != next_vcn:
                    incomplete = True
                    if p.start_vcn < next_vcn:
                        continue
                vcn = p.start_vcn
                for lcn, count in decode_runs(p.run_bytes):
                    self._starts.append(vcn)
                    self._ends.append(vcn + count)
                    self._lcns.append(lcn)
                    vcn += count
                next_vcn = vcn
            need = -(-self.initialized // fs.cluster_size)
            if next_vcn < need:
                incomplete = True
        if head.flags & AF_ENCRYPTED:
            self.flags.add("encrypted")
        if head.flags & AF_SPARSE:
            self.flags.add("sparse")
        if incomplete:
            self.flags.add("incomplete")

    # -- mapping
    def _find(self, vcn: int) -> Tuple[object, int]:
        """-> (lcn | None for a hole | _MISSING, clusters left in that run from vcn)."""
        i = bisect.bisect_right(self._starts, vcn) - 1
        if i >= 0 and vcn < self._ends[i]:
            lcn = self._lcns[i]
            return (None if lcn is None else lcn + (vcn - self._starts[i])), self._ends[i] - vcn
        j = i + 1
        gap = (self._starts[j] - vcn) if j < len(self._starts) else (1 << 62)
        return _MISSING, gap

    def runs(self) -> List[Tuple[int, int]]:
        """(file_offset, length) ranges that hold data, clipped to the logical size.

        For a compressed stream the ranges are whole compression units that have any
        cluster allocated. Everything outside the ranges reads as zeros.
        """
        if self._data is not None:
            return [(0, self.size)] if self.size else []
        cl = self._fs.cluster_size
        unit = (self._cu or 1) * cl
        out: List[Tuple[int, int]] = []
        for start, end, lcn in zip(self._starts, self._ends, self._lcns):
            if lcn is None:
                continue
            lo = (start * cl) // unit * unit
            hi = min(-(-(end * cl) // unit) * unit, self.size)
            if lo >= hi:
                continue
            if out and lo <= out[-1][0] + out[-1][1]:
                prev = out[-1]
                out[-1] = (prev[0], max(prev[1], hi - prev[0]))
            else:
                out.append((lo, hi - lo))
        return out

    # -- reading
    def read(self, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0:
            raise ValueError("negative offset or length")
        end = min(offset + length, self.size)
        if offset >= end:
            return b""
        if self._data is not None:
            return self._data[offset:end]
        valid_end = min(end, self.initialized)
        parts = []
        if offset < valid_end:
            if self._cu:
                parts.append(self._read_compressed(offset, valid_end))
            else:
                parts.append(self._read_plain(offset, valid_end))
        tail = end - max(offset, valid_end)
        if tail:
            parts.append(bytes(tail))
        return parts[0] if len(parts) == 1 else b"".join(parts)

    def _vread(self, lcn: int, skip: int, n: int) -> bytes:
        fs = self._fs
        data = fs.volume.read(lcn * fs.cluster_size + skip, n, fs.strict)
        if len(data) != n:
            raise NTFSError("%s: short read at volume offset %d (%d of %d bytes)"
                            % (self._label, lcn * fs.cluster_size + skip, len(data), n))
        return data

    def _read_plain(self, pos: int, end: int) -> bytes:
        cl = self._fs.cluster_size
        parts = []
        while pos < end:
            vcn = pos // cl
            lcn, left = self._find(vcn)
            if lcn is _MISSING:
                raise NTFSError("%s: no data run for file offset %d" % (self._label, pos))
            n = min(end - pos, (vcn + left) * cl - pos)
            if lcn is None:
                parts.append(bytes(n))
            else:
                parts.append(self._vread(lcn, pos - vcn * cl, n))    # type: ignore[arg-type]
            pos += n
        return parts[0] if len(parts) == 1 else b"".join(parts)

    def _unit(self, index: int) -> bytes:
        if self._unit_cache[0] == index:
            return self._unit_cache[1]
        cl = self._fs.cluster_size
        cu = self._cu
        first = index * cu
        extents = []            # contiguous allocated pieces (lcn, clusters)
        allocated = holes = missing = 0
        vcn = first
        while vcn < first + cu:
            lcn, left = self._find(vcn)
            n = min(left, first + cu - vcn)
            if lcn is _MISSING:
                missing += n
            elif missing:
                # runs resume after a gap in the run list: the mapping is not trustworthy
                raise NTFSError("%s: compression unit %d: the run list has a gap before VCN %d"
                                % (self._label, index, vcn))
            elif lcn is None:
                holes += n
            else:
                if holes:
                    # NTFS stores a unit as data clusters followed by sparse clusters, never the reverse
                    raise NTFSError("%s: compression unit %d: data clusters follow a sparse run inside the unit"
                                    % (self._label, index))
                extents.append((lcn, n))
                allocated += n
            vcn += n
        # bytes of this unit that hold file data, and the clusters they need when stored raw
        valid = max(0, min(self.initialized, self.size) - first * cl)
        valid = min(valid, cu * cl)
        need_clusters = -(-valid // cl)
        if allocated == 0:
            if missing and valid:
                raise NTFSError("%s: no data run for file offset %d" % (self._label, first * cl))
            data = bytes(cu * cl)
        else:
            raw = b"".join(self._vread(lcn, 0, n * cl) for lcn, n in extents)    # type: ignore[arg-type]
            if allocated == cu:
                data = raw                      # unit stored uncompressed
            elif holes == 0 and missing and allocated >= need_clusters:
                # The run list ends inside the unit with no sparse run after the data, and the
                # clusters present are enough to hold the data as it is: stored raw, unpadded.
                # (A compressed unit always has fewer clusters than its data needs.)
                data = raw + bytes((cu - allocated) * cl)
                self.flags.add("tail-unit-raw-unpadded")
            else:
                # data clusters followed by a sparse run (the normal compressed unit), or a run
                # list that ends early with fewer clusters than the data needs: LZNT1
                try:
                    data = lznt1_decompress(raw, cu * cl, valid)
                except NTFSError as exc:
                    raise NTFSError("%s: compression unit %d (%d data clusters, %d sparse, %d not in the run list): %s"
                                    % (self._label, index, allocated, holes, missing, exc))
        self._unit_cache = (index, data)
        return data

    def _read_compressed(self, pos: int, end: int) -> bytes:
        unit = self._cu * self._fs.cluster_size
        parts = []
        while pos < end:
            index = pos // unit
            within = pos - index * unit
            n = min(end - pos, unit - within)
            parts.append(self._unit(index)[within:within + n])
            pos += n
        return parts[0] if len(parts) == 1 else b"".join(parts)

    def iter_chunks(self, chunk: int = 1 << 20) -> Iterator[bytes]:
        pos = 0
        while pos < self.size:
            data = self.read(pos, chunk)
            if not data:
                raise NTFSError("%s: read returned nothing at offset %d" % (self._label, pos))
            yield data
            pos += len(data)


# ----------------------------------------------------------------------------- NTFS

class NTFS(object):
    def __init__(self, volume, strict: bool = True) -> None:
        self.volume = volume
        self.strict = strict
        self.info = {}              # type: Dict[str, object]
        self.stats = {}             # type: Dict[str, object]
        self._dir_cache = {}        # type: Dict[int, tuple]
        self._path_cache = {}       # type: Dict[int, Tuple[str, bool]]
        self._time_cache = (0, "")
        boot, source = self._read_boot()
        bps = struct.unpack_from("<H", boot, 0x0B)[0]
        spc = boot[0x0D]
        if spc > 0x80:
            spc = 1 << (256 - spc)
        self.sector_size = bps
        self.cluster_size = bps * spc
        total_sectors, mft_lcn, mirr_lcn = struct.unpack_from("<QQQ", boot, 0x28)
        self.record_size = self._size_field(boot[0x40])
        self._mft_lcn = mft_lcn
        self._mirr_lcn = mirr_lcn
        self.info.update({
            "cluster_size": self.cluster_size, "record_size": self.record_size, "mft_lcn": mft_lcn,
            "serial": "%016X" % struct.unpack_from("<Q", boot, 0x48)[0],
            "total_clusters": total_sectors // spc, "version": "",
            "sector_size": bps, "mftmirr_lcn": mirr_lcn, "index_record_size": self._size_field(boot[0x44]),
            "boot_sector": source, "notes": [],
        })
        self._mft = self._bootstrap_mft()
        self.records_total = self._mft.size // self.record_size
        self.info["mft_size"] = self._mft.size
        self.info["mft_records"] = self.records_total
        self.info["mft_runs"] = len(self._mft._starts)
        try:
            self.info["version"] = self._volume_information()[0]
        except Exception as exc:    # the volume record is optional for everything else
            self.info["notes"].append("$Volume not readable: %s" % type(exc).__name__)

    # -- boot / bootstrap
    @staticmethod
    def _boot_ok(b: bytes) -> bool:
        if len(b) < 512 or b[3:11] != b"NTFS    ":
            return False
        bps = struct.unpack_from("<H", b, 0x0B)[0]
        return bps in (512, 1024, 2048, 4096) and b[0x0D] != 0 and b[0x40] != 0

    def _read_boot(self) -> Tuple[bytes, str]:
        boot = self.volume.read(0, 512, self.strict)
        if self._boot_ok(boot):
            return boot, "primary"
        size = getattr(self.volume, "size", 0)
        if size >= 1024:
            backup = self.volume.read(size - 512, 512, self.strict)
            if self._boot_ok(backup):
                return backup, "backup"
        raise NTFSError("no NTFS boot sector at the start or end of the volume")

    def _size_field(self, raw: int) -> int:
        value = raw - 256 if raw > 127 else raw
        return value * self.cluster_size if value > 0 else 1 << (-value)

    def _fixup(self, rec: bytearray) -> bool:
        """Apply the update sequence array in place. False when a sector check value is wrong (torn record)."""
        usa_off, usa_count = struct.unpack_from("<HH", rec, 4)
        sectors = len(rec) // _FIXUP_STRIDE
        if usa_count != sectors + 1 or usa_off + 2 * usa_count > len(rec):
            return False
        check = rec[usa_off:usa_off + 2]
        ok = True
        for i in range(1, usa_count):
            end = i * _FIXUP_STRIDE
            if rec[end - 2:end] != check:
                ok = False
            else:
                rec[end - 2:end] = rec[usa_off + 2 * i:usa_off + 2 * i + 2]
        return ok

    def _bootstrap_mft(self) -> Stream:
        rs = self.record_size
        rec = None
        for which, lcn in (("mft", self._mft_lcn), ("mftmirr", self._mirr_lcn)):
            raw = bytearray(self.volume.read(lcn * self.cluster_size, rs, self.strict))
            if len(raw) == rs and raw[:4] == b"FILE" and self._fixup(raw):
                rec = raw
                self.info["mft_record0"] = which
                break
        if rec is None:
            raise NTFSError("record 0 ($MFT) is unreadable in both $MFT and $MFTMirr")
        attrs, _clean = _parse_attrs(rec, 0)
        pieces = [a for a in attrs if a.type == AT_DATA and a.name == "" and not a.resident]
        if not pieces or pieces[0].start_vcn != 0:
            raise NTFSError("$MFT has no unnamed $DATA starting at VCN 0")
        stream = Stream(self, pieces, label="$MFT")
        lists = [a for a in attrs if a.type == AT_LIST]
        if lists:
            raw_list = lists[0].value if lists[0].resident else Stream(self, [lists[0]], label="$MFT list").read(0, lists[0].real)
            pending = []
            for e in self._list_entries(raw_list):
                if e[0] == AT_DATA and e[1] == "" and e[3] != 0 and e[3] not in pending:
                    pending.append(e[3])
            progress = True
            while pending and progress:
                progress = False
                for ref in list(pending):
                    try:
                        raw = bytearray(stream.read(ref * rs, rs))
                    except NTFSError:
                        continue
                    pending.remove(ref)
                    progress = True
                    if len(raw) == rs and raw[:4] == b"FILE" and self._fixup(raw):
                        more, _c = _parse_attrs(raw, ref)
                        pieces += [a for a in more if a.type == AT_DATA and a.name == "" and not a.resident]
                        pieces.sort(key=lambda a: a.start_vcn)
                        stream = Stream(self, pieces, label="$MFT")
            if pending:
                self.info["notes"].append("$MFT extension records not reachable: %d" % len(pending))
        if "incomplete" in stream.flags:
            self.info["notes"].append("$MFT run list is incomplete")
        return stream

    # -- records and attributes
    @staticmethod
    def _list_entries(raw: bytes) -> List[tuple]:
        """$ATTRIBUTE_LIST -> [(type, name, start_vcn, record, seq, attr_id)]."""
        out = []
        pos = 0
        n = len(raw)
        while pos + 26 <= n:
            atype, length, name_len, name_off = struct.unpack_from("<IHBB", raw, pos)
            if length < 26 or pos + length > n:
                break
            start_vcn, ref, attr_id = struct.unpack_from("<QQH", raw, pos + 8)
            name = raw[pos + name_off:pos + name_off + 2 * name_len].decode("utf-16-le", "replace") if name_len else ""
            out.append((atype, name, start_vcn, ref & _REF_MASK, ref >> 48, attr_id))
            pos += length
        return out

    def _record(self, n: int) -> Tuple[Optional[bytearray], bool]:
        """-> (fixed-up record or None when it is not a FILE record, fixup_ok)."""
        if n < 0 or n >= self.records_total:
            return None, False
        rs = self.record_size
        raw = bytearray(self._mft.read(n * rs, rs))
        if len(raw) != rs or raw[:4] != b"FILE":
            return None, False
        return raw, self._fixup(raw)

    def _expand(self, n: int, rec: bytearray, attrs: List[_Attr]) -> Tuple[List[_Attr], bool]:
        """Add the attributes held in extension records. -> (all attrs, complete)."""
        lists = [a for a in attrs if a.type == AT_LIST]
        if not lists:
            return attrs, True
        complete = True
        try:
            if lists[0].resident:
                raw_list = lists[0].value
            else:
                raw_list = Stream(self, [lists[0]], label="record %d $ATTRIBUTE_LIST" % n).read(0, lists[0].real)
        except NTFSError:
            return attrs, False
        base_in_use = bool(struct.unpack_from("<H", rec, 0x16)[0] & 1)
        out = list(attrs)
        seen = {n}
        for _t, _name, _vcn, ref, ref_seq, _id in self._list_entries(raw_list):
            if ref in seen:
                continue
            seen.add(ref)
            ext, ok = self._record(ref)
            if ext is None:
                complete = False
                continue
            seq, _links, _aoff, flags = struct.unpack_from("<HHHH", ext, 0x10)
            base = struct.unpack_from("<Q", ext, 0x20)[0] & _REF_MASK
            in_use = bool(flags & 1)
            seq_ok = seq == ref_seq or (not in_use and seq == ((ref_seq + 1) & 0xFFFF))
            if base != n or not seq_ok or in_use != base_in_use:
                complete = False        # the extension record now belongs to something else
                continue
            more, clean = _parse_attrs(ext, ref)
            if not (ok and clean):
                complete = False
            out += more
        return out, complete

    def _collect(self, n: int) -> Tuple[bytearray, List[_Attr], bool]:
        rec, ok = self._record(n)
        if rec is None:
            raise NTFSError("record %d is not a FILE record" % n)
        base = struct.unpack_from("<Q", rec, 0x20)[0] & _REF_MASK
        if base:
            raise NTFSError("record %d is an extension record of record %d; open the base record" % (n, base))
        attrs, clean = _parse_attrs(rec, n)
        attrs, complete = self._expand(n, rec, attrs)
        return rec, attrs, ok and clean and complete

    def raw_attr(self, record: int, attr_type: int, name: str = "") -> Stream:
        """Content of one attribute (first instance with that type and name), any record state."""
        _rec, attrs, complete = self._collect(record)
        return self._stream(record, attrs, complete, attr_type, name)

    def _stream(self, record: int, attrs: List[_Attr], complete: bool, attr_type: int, name: str) -> Stream:
        pieces = [a for a in attrs if a.type == attr_type and a.name == name]
        label = "record %d attr 0x%X%s" % (record, attr_type, ":" + name if name else "")
        if not pieces:
            raise NTFSError("%s: no such attribute%s" % (label, "" if complete else " (record incomplete)"))
        if pieces[0].resident:
            return Stream(self, pieces[:1], label=label)
        pieces = sorted((p for p in pieces if not p.resident), key=lambda p: p.start_vcn)
        if pieces[0].start_vcn != 0:
            raise NTFSError("%s: the piece holding VCN 0 (and the sizes) is missing" % label)
        return Stream(self, pieces, incomplete=not complete, label=label)

    def open(self, record: int, stream: str = "") -> Stream:
        """$DATA stream of a record: '' = unnamed, otherwise the stream name (e.g. '$J')."""
        _rec, attrs, complete = self._collect(record)
        s = self._stream(record, attrs, complete, AT_DATA, stream)
        if stream == "":
            s.reparse_tag = self._reparse_tag(attrs)
            if self._is_wof(attrs):
                s.flags.add("wof")
            elif s.reparse_tag and self._content_elsewhere(s):
                s.flags.add("content-elsewhere")
        return s

    def _content_elsewhere(self, s: "Stream") -> bool:
        """True for a reparse-point file whose unnamed stream does not hold its content: the
        stream has a logical size but fewer allocated clusters than that size needs (Data
        Deduplication, cloud and HSM placeholders). Reading it gives zeros, not the file."""
        if s._data is not None or s.size <= 0:
            return False
        have = sum(e - b for b, e, lcn in zip(s._starts, s._ends, s._lcns) if lcn is not None) * self.cluster_size
        if s._cu:
            # A compressed stream legitimately has fewer clusters than its size, so the test is
            # per compression unit: a unit below the initialized size with no cluster at all is,
            # on a reparse-point file, content that lives elsewhere (a partly recalled
            # placeholder). A real run of zeros in such a file also lands here; that errs
            # towards FAILED, never towards zeros recorded as content.
            if have == 0:
                return True
            real = sorted((b, e) for b, e, lcn in zip(s._starts, s._ends, s._lcns) if lcn is not None)
            units = -(-min(s.initialized, s.size) // (s._cu * self.cluster_size))
            i = 0
            for u in range(units):
                lo, hi = u * s._cu, (u + 1) * s._cu
                while i < len(real) and real[i][1] <= lo:
                    i += 1
                if i >= len(real) or real[i][0] >= hi:
                    return True
            return False
        return have < s.size

    @staticmethod
    def _reparse_tag(attrs: List[_Attr]) -> int:
        for a in attrs:
            if a.type == AT_REPARSE:
                if a.resident and len(a.value) >= 4:
                    return struct.unpack_from("<I", a.value, 0)[0]
                return 0xFFFFFFFF       # present but tag not readable here
        return 0

    @classmethod
    def _is_wof(cls, attrs: List[_Attr]) -> bool:
        if cls._reparse_tag(attrs) == REPARSE_TAG_WOF:
            return True
        return any(a.type == AT_DATA and a.name == "WofCompressedData" for a in attrs)

    # -- bitmap
    def in_use_count(self) -> int:
        """Number of MFT records marked in use in $MFT:$BITMAP (extension records included)."""
        bitmap = self.raw_attr(0, AT_BITMAP)
        want_bits = self.records_total
        count = 0
        pos = 0
        while want_bits > 0 and pos < bitmap.size:
            data = bitmap.read(pos, 1 << 16)
            if not data:
                break
            pos += len(data)
            bits = len(data) * 8
            value = int.from_bytes(data, "little")
            if bits > want_bits:
                value &= (1 << want_bits) - 1
            count += bin(value).count("1")
            want_bits -= bits
        return count

    # -- paths
    def _dirinfo(self, n: int) -> tuple:
        """-> (present, seq, in_use, is_dir, parent, parent_seq, name) for a record used as a parent."""
        hit = self._dir_cache.get(n)
        if hit is not None:
            return hit
        info = (False, 0, False, False, 0, 0, None)
        try:
            rec, _ok = self._record(n)
        except NTFSError:
            rec = None
        if rec is not None:
            seq, _links, _aoff, flags = struct.unpack_from("<HHHH", rec, 0x10)
            base = struct.unpack_from("<Q", rec, 0x20)[0] & _REF_MASK
            if base == 0:
                attrs, _clean = _parse_attrs(rec, n)
                fn, _n = _best_name(attrs)
                if fn is None and any(a.type == AT_LIST for a in attrs):
                    fn, _n = _best_name(self._expand(n, rec, attrs)[0])
                if fn is not None:
                    ref = struct.unpack_from("<Q", fn.value, 0)[0]
                    info = (True, seq, bool(flags & 1), bool(flags & 2), ref & _REF_MASK, ref >> 48, _fn_name(fn.value))
                else:
                    info = (True, seq, bool(flags & 1), bool(flags & 2), 0, 0, None)
        self._dir_cache[n] = info
        return info

    @staticmethod
    def _link_ok(info: tuple, want_seq: int) -> bool:
        """Is the record described by info still the directory a child referenced with want_seq?"""
        present, seq, in_use, is_dir = info[0], info[1], info[2], info[3]
        if not present or not is_dir or info[6] is None:
            return False
        if in_use:
            return seq == want_seq
        return seq == want_seq or seq == ((want_seq + 1) & 0xFFFF) or (want_seq == 0xFFFF and seq == 1)

    def _dir_path(self, n: int) -> Tuple[str, bool]:
        """Path of directory record n ('' for the root) and whether every link up to the root verified."""
        chain = []
        seen = set()
        cur = n
        while True:
            hit = self._path_cache.get(cur)
            if hit is not None:
                base = hit
                break
            if cur == ROOT:
                base = ("", True)
                break
            info = self._dirinfo(cur)
            if cur in seen or len(chain) > 4096 or not info[0] or not info[3] or info[6] is None:
                base = ("/<orphan>/%d" % cur, False)
                break
            seen.add(cur)
            chain.append((cur, info[6]))
            parent, parent_seq = info[4], info[5]
            if not self._link_ok(self._dirinfo(parent), parent_seq):
                base = ("/<orphan>/%d" % parent, False)
                break
            cur = parent
        path, ok = base
        result = base
        for rec, name in reversed(chain):
            path = path + "/" + name
            self._path_cache[rec] = (path, ok)
            result = (path, ok)
        return result

    def _entry_path(self, record: int, parent: int, parent_seq: int, name: str) -> Tuple[str, bool]:
        if record == ROOT and parent == ROOT:
            return "/", True
        if not self._link_ok(self._dirinfo(parent), parent_seq):
            return "/<orphan>/%d/%s" % (parent, name), False
        dpath, ok = self._dir_path(parent)
        return dpath + "/" + name, ok

    def _iso(self, ft: int) -> str:
        cached = self._time_cache
        if cached[0] == ft:
            return cached[1]
        text = filetime_to_iso(ft)
        self._time_cache = (ft, text)
        return text

    # -- listing
    def iter_entries(self) -> Iterator[Entry]:
        """Every FILE record of the MFT, in use or not, extension records included.

        Extension records are yielded with the flag ``extension``, ``base`` set and the path
        ``/<extension>/<base>/<record>`` so the in-use total can be compared with
        ``in_use_count()``. Slots that hold no FILE record are counted in ``self.stats``.
        A record whose update-sequence check fails is yielded with the flag ``bad-fixup``.
        """
        rs = self.record_size
        per_chunk = max(1, (1 << 20) // rs)
        st = {"records_total": self.records_total, "file_records": 0, "empty_slots": 0, "bad_magic": 0,
              "bad_fixup": 0, "in_use": 0, "deleted": 0, "extension_records": 0, "attribute_lists": 0,
              "incomplete_attribute_lists": 0, "unreadable_records": 0, "unreadable_first": [], "complete": False}
        self.stats = st
        zero = bytes(rs)
        n = 0
        while n < self.records_total:
            count = min(per_chunk, self.records_total - n)
            try:
                chunk = self._mft.read(n * rs, count * rs)
            except Exception:           # unreadable range in the container: fall back to single records
                chunk = None
            for i in range(count):
                recno = n + i
                if chunk is not None:
                    raw = chunk[i * rs:(i + 1) * rs]
                else:
                    try:
                        raw = self._mft.read(recno * rs, rs)
                    except Exception:
                        st["unreadable_records"] += 1
                        if len(st["unreadable_first"]) < 100:
                            st["unreadable_first"].append(recno)
                        continue
                if raw[:4] != b"FILE":
                    if raw == zero:
                        st["empty_slots"] += 1
                    else:
                        st["bad_magic"] += 1
                    continue
                yield self._entry(recno, bytearray(raw), st)
            n += count
        st["complete"] = st["unreadable_records"] == 0

    def _entry(self, recno: int, rec: bytearray, st: dict) -> Entry:
        fix_ok = self._fixup(rec)
        seq, _links, _aoff, hflags = struct.unpack_from("<HHHH", rec, 0x10)
        in_use = bool(hflags & 1)
        is_dir = bool(hflags & 2)
        base = struct.unpack_from("<Q", rec, 0x20)[0] & _REF_MASK
        st["file_records"] += 1
        st["in_use" if in_use else "deleted"] += 1
        flags = []
        if not fix_ok:
            st["bad_fixup"] += 1
            flags.append("bad-fixup")
        if base:
            st["extension_records"] += 1
            flags.append("extension")
            return Entry(recno, seq, in_use, False, "/<extension>/%d/%d" % (base, recno), True, 0,
                         flags=flags, base=base)
        attrs, clean = _parse_attrs(rec, recno)
        if not clean:
            flags.append("bad-attributes")
        if any(a.type == AT_LIST for a in attrs):
            st["attribute_lists"] += 1
            flags.append("attribute-list")
            try:
                attrs, complete = self._expand(recno, rec, attrs)
            except Exception:
                complete = False
            if not complete:
                st["incomplete_attribute_lists"] += 1
                flags.append("incomplete")
        e = Entry(recno, seq, in_use, is_dir, "", True, 0, flags=flags)
        si_attrs = 0
        for a in attrs:
            if a.type == AT_SI and a.resident and len(a.value) >= 36:
                cr, mt, ct, at, si_attrs = struct.unpack_from("<QQQQI", a.value, 0)
                e.si_crtime, e.si_mtime, e.si_ctime, e.si_atime = self._iso(cr), self._iso(mt), self._iso(ct), self._iso(at)
                break
        fn, e.links = _best_name(attrs)
        if fn is not None:
            ref, cr, mt, ct, at = struct.unpack_from("<QQQQQ", fn.value, 0)
            e.parent, e.parent_seq = ref & _REF_MASK, ref >> 48
            e.fn_crtime, e.fn_mtime, e.fn_ctime, e.fn_atime = self._iso(cr), self._iso(mt), self._iso(ct), self._iso(at)
            try:
                e.path, e.path_ok = self._entry_path(recno, e.parent, e.parent_seq, _fn_name(fn.value))
            except Exception:
                e.path, e.path_ok = "/<orphan>/%d/%s" % (e.parent, _fn_name(fn.value)), False
            if e.links > 1:
                for a in attrs:
                    if a is fn or a.type != AT_FN or not a.resident or len(a.value) < 66 or a.value[65] == 2:
                        continue
                    ref = struct.unpack_from("<Q", a.value, 0)[0]
                    try:
                        other = self._entry_path(recno, ref & _REF_MASK, ref >> 48, _fn_name(a.value))[0]
                    except Exception:
                        continue
                    if other != e.path and other not in e.other_paths:
                        e.other_paths.append(other)
        else:
            e.path, e.path_ok = "/<noname>/%d" % recno, in_use
        data_flags = None
        for a in attrs:
            if a.type != AT_DATA:
                continue
            if not a.resident and a.start_vcn != 0:
                continue
            if a.name == "":
                if data_flags is None:
                    data_flags = a.flags
                    e.size = a.real
                    e.alloc_size = a.real if a.resident else (a.csize if a.csize >= 0 else a.alloc)
            else:
                e.streams.append("%s:%d" % (a.name, a.real))
        if data_flags is None:
            data_flags = 0
            if si_attrs & 0x0800:
                data_flags |= AF_COMPRESSED
            if si_attrs & 0x4000:
                data_flags |= AF_ENCRYPTED
            if si_attrs & 0x0200:
                data_flags |= AF_SPARSE
        if data_flags & AF_COMPRESSED:
            flags.append("compressed")
        if data_flags & AF_ENCRYPTED:
            flags.append("encrypted")
        if data_flags & AF_SPARSE:
            flags.append("sparse")
        e.reparse_tag = self._reparse_tag(attrs)
        if e.reparse_tag or si_attrs & 0x0400:
            flags.append("reparse")
            if e.reparse_tag:
                flags.append("reparse:%08x" % e.reparse_tag)
        if self._is_wof(attrs):
            flags.append("wof")
        if e.links > 1:
            flags.append("hardlinks")
        return e

    # -- directory lookup (used for the few metadata files that have no fixed record number)
    def _dir_children(self, dir_record: int) -> Dict[str, int]:
        """Lower-cased name -> record number, from $I30 of one directory (flat scan, no tree walk)."""
        _rec, attrs, complete = self._collect(dir_record)
        found = {}      # type: Dict[str, int]

        def entries(buf: bytes, pos: int, end: int) -> None:
            while pos + 16 <= end:
                ref, length, key_len, eflags = struct.unpack_from("<QHHH", buf, pos)
                if length < 16 or pos + length > end:
                    return
                if key_len >= 66 and pos + 16 + key_len <= end:
                    key = buf[pos + 16:pos + 16 + key_len]
                    found.setdefault(_fn_name(key).lower(), ref & _REF_MASK)
                if eflags & 2:
                    return
                pos += length

        for a in attrs:
            if a.type == AT_INDEX_ROOT and a.name == "$I30" and a.resident and len(a.value) >= 32:
                first, total = struct.unpack_from("<II", a.value, 16)
                entries(a.value, 16 + first, min(len(a.value), 16 + total))
        if any(a.type == AT_INDEX_ALLOC and a.name == "$I30" for a in attrs):
            block = int(self.info["index_record_size"])      # type: ignore[arg-type]
            alloc = self._stream(dir_record, attrs, complete, AT_INDEX_ALLOC, "$I30")
            pos = 0
            while pos + block <= alloc.size:
                raw = bytearray(alloc.read(pos, block))
                pos += block
                if raw[:4] != b"INDX" or not self._fixup(raw):
                    continue
                first, total = struct.unpack_from("<II", raw, 24)
                entries(bytes(raw), 24 + first, min(block, 24 + total))
        return found

    def find(self, path: str) -> Optional[int]:
        """Record number of a live path such as '/$Extend/$UsnJrnl' (case-insensitive), or None.

        The hit is confirmed against the target record's own name and parent.
        """
        cur = ROOT
        for part in [p for p in path.split("/") if p]:
            child = self._dir_children(cur).get(part.lower())
            if child is None:
                return None
            self._dir_cache.pop(child, None)
            info = self._dirinfo(child)
            if not info[0] or not info[2] or info[4] != cur:
                return None
            cur = child
        return cur

    # -- volume state
    def _volume_information(self) -> Tuple[str, int]:
        _rec, attrs, _c = self._collect(3)
        for a in attrs:
            if a.type == AT_VOLINFO and a.resident and len(a.value) >= 12:
                major, minor, vflags = struct.unpack_from("<BBH", a.value, 8)
                return "%d.%d" % (major, minor), vflags
        raise NTFSError("$Volume has no $VOLUME_INFORMATION")

    def volume_state(self) -> dict:
        """Dirty flag, $LogFile restart areas, and the newest $UsnJrnl record when it can be found."""
        out = {"dirty": None, "volume_flags": None, "version": self.info.get("version", ""),
               "logfile_restart": [], "logfile_clean": None, "usn": None, "notes": []}     # type: dict
        try:
            version, vflags = self._volume_information()
            out.update({"version": version, "volume_flags": vflags, "dirty": bool(vflags & 1)})
        except Exception as exc:
            out["notes"].append("$Volume: %s" % type(exc).__name__)
        try:
            log = self.open(2)
            page = 4096
            for index in range(2):
                raw = bytearray(log.read(index * page, 4096))
                item = {"offset": index * page, "valid": False}
                if len(raw) == 4096 and raw[:4] == b"RSTR":
                    fix_ok = self._fixup(raw)
                    sys_page, _log_page, ra_off, minor, major = struct.unpack_from("<IIHhh", raw, 16)
                    if index == 0 and sys_page in (512, 1024, 2048, 4096, 8192):
                        page = sys_page
                    if ra_off + 16 <= len(raw):
                        lsn, _clients, _free, used, rflags = struct.unpack_from("<QHHHH", raw, ra_off)
                        # clean = the clean bit is set, or no log client is marked in use
                        item.update({"valid": fix_ok, "current_lsn": lsn, "flags": rflags,
                                     "client_in_use": used != 0xFFFF,
                                     "clean": bool(rflags & 2) or used == 0xFFFF,
                                     "log_version": "%d.%d" % (major, minor)})
                out["logfile_restart"].append(item)
            valid = [r for r in out["logfile_restart"] if r["valid"]]
            if valid:
                out["logfile_clean"] = max(valid, key=lambda r: r["current_lsn"])["clean"]
        except Exception as exc:
            out["notes"].append("$LogFile: %s" % type(exc).__name__)
        try:
            rec = self.find("/$Extend/$UsnJrnl")
            if rec is None:
                out["notes"].append("no $UsnJrnl")
            else:
                out["usn"] = self._usn_tail(rec)
        except Exception as exc:
            out["notes"].append("$UsnJrnl: %s" % type(exc).__name__)
        return out

    def _usn_tail(self, record: int) -> dict:
        j = self.open(record, "$J")
        runs = j.runs()
        res = {"record": record, "size": j.size, "allocated": j.allocated,
               "first_data_offset": runs[0][0] if runs else None, "last_usn": None, "last_usn_time": ""}
        if not runs:
            return res
        end = min(runs[-1][0] + runs[-1][1], j.initialized)
        start = max(runs[-1][0], (end - (1 << 18)) // 4096 * 4096, 0)
        buf = j.read(start, end - start)
        best = (-1, 0)
        for page in range(0, len(buf), 4096):
            pos = page
            limit = min(page + 4096, len(buf))
            while pos + 60 <= limit:
                length, major = struct.unpack_from("<IH", buf, pos)
                if length < 60 or length & 7 or pos + length > limit:
                    break
                if major == 2:
                    usn, stamp = struct.unpack_from("<qQ", buf, pos + 24)
                elif major in (3, 4) and length >= 76:
                    usn, stamp = struct.unpack_from("<qQ", buf, pos + 40)
                    if major == 4:
                        stamp = 0
                else:
                    break
                if usn == start + pos and usn > best[0]:
                    best = (usn, stamp)
                pos += length
        if best[0] >= 0:
            res["last_usn"] = best[0]
            res["last_usn_time"] = filetime_to_iso(best[1])
        return res
