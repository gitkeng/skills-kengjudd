"""Minimal read-only Windows registry hive (regf) reader.

Library module: imported, never run. Standard library only. The hive file is
opened with open(path, 'rb'); nothing is written.

What it does: validates the base block (signature, XOR checksum), reports the
primary and secondary sequence numbers, finds a key by path, enumerates
subkeys and values, decodes REG_SZ / REG_EXPAND_SZ / REG_MULTI_SZ / REG_DWORD /
REG_QWORD, and gives a key's last-written time.

What it does not do: transaction logs (.LOG1/.LOG2) are NOT replayed. When the
two sequence numbers differ the hive was not cleanly flushed and the newest
changes may exist only in the logs; `Hive.header['sequences_match']` says so
and callers must repeat it in their output. Deleted cells are not recovered.
"""
from __future__ import annotations

import io
import struct
import time
from typing import Iterator, List, Optional

REG_NONE, REG_SZ, REG_EXPAND_SZ, REG_BINARY, REG_DWORD, REG_DWORD_BE = 0, 1, 2, 3, 4, 5
REG_LINK, REG_MULTI_SZ, REG_QWORD = 6, 7, 11
TYPE_NAMES = {
    0: "REG_NONE", 1: "REG_SZ", 2: "REG_EXPAND_SZ", 3: "REG_BINARY", 4: "REG_DWORD",
    5: "REG_DWORD_BIG_ENDIAN", 6: "REG_LINK", 7: "REG_MULTI_SZ", 8: "REG_RESOURCE_LIST",
    9: "REG_FULL_RESOURCE_DESCRIPTOR", 10: "REG_RESOURCE_REQUIREMENTS_LIST", 11: "REG_QWORD",
}
DECODABLE = (REG_SZ, REG_EXPAND_SZ, REG_MULTI_SZ, REG_DWORD, REG_QWORD)

_BASE = 4096                     # size of the base block; cell offsets are relative to its end
_MAX_CELL = 64 << 20
_MAX_LIST = 1 << 20              # sanity bound on subkey / value counts
_MAX_VALUE = 64 << 20
_BIG_SEGMENT = 16344
_EPOCH_DIFF = 11644473600


class RegfError(Exception):
    """Not a hive, or a structure that cannot be followed."""


def filetime_iso(ft: int) -> str:
    """FILETIME -> 'YYYY-MM-DDTHH:MM:SS[.fffffff]Z' ('' when zero or out of range)."""
    if ft <= 0 or ft >= 0x7FFFFFFFFFFFFFFF:
        return ""
    secs = ft // 10000000 - _EPOCH_DIFF
    if secs < -_EPOCH_DIFF or secs > 253402300799:
        return ""
    try:
        text = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(secs))
    except (OverflowError, OSError, ValueError):
        return ""
    frac = ft % 10000000
    return text + ("." + ("%07d" % frac).rstrip("0") if frac else "") + "Z"


def header_checksum(block: bytes) -> int:
    """XOR of the first 127 little-endian dwords, with the two reserved results remapped."""
    x = 0
    for (v,) in struct.iter_unpack("<I", block[:508]):
        x ^= v
    if x == 0xFFFFFFFF:
        return 0xFFFFFFFE
    if x == 0:
        return 1
    return x


def parse_header(block: bytes) -> dict:
    """Fields of the 4096-byte base block. Never raises on content; see `signature_ok`."""
    h = {"signature_ok": len(block) >= 512 and block[:4] == b"regf", "checksum_ok": False,
         "sequences_match": False, "primary_sequence": None, "secondary_sequence": None,
         "last_written": "", "major": None, "minor": None, "root_offset": None,
         "hbins_size": None, "file_name": "", "checksum_stored": None, "checksum_computed": None}
    if not h["signature_ok"]:
        return h
    seq1, seq2, ft, major, minor, _typ, _fmt, root, size = struct.unpack_from("<IIQIIIIII", block, 4)
    stored = struct.unpack_from("<I", block, 508)[0]
    calc = header_checksum(block)
    h.update({
        "primary_sequence": seq1, "secondary_sequence": seq2, "sequences_match": seq1 == seq2,
        "last_written": filetime_iso(ft), "major": major, "minor": minor, "root_offset": root,
        "hbins_size": size, "checksum_stored": stored, "checksum_computed": calc,
        "checksum_ok": stored == calc,
        "file_name": block[48:112].decode("utf-16-le", "replace").split("\0", 1)[0],
    })
    return h


def check_header(path: str) -> dict:
    """Base-block check of a hive file without walking it (for structure verification)."""
    with open(path, "rb") as f:
        return parse_header(f.read(_BASE))


class Value(object):
    """One value of a key. `raw()` reads the data; `decoded()` returns str / int / list of str
    for the decodable types and None for every other type (callers print the length only)."""

    def __init__(self, hive: "Hive", offset: int):
        c = hive._cell(offset)
        if c[:2] != b"vk" or len(c) < 20:
            raise RegfError("value cell at 0x%x has no vk signature" % offset)
        nlen, dsize, doff, vtype, flags = struct.unpack_from("<HIIIH", c, 2)
        raw = c[20:20 + nlen]
        self.name = raw.decode("latin-1") if flags & 1 else raw.decode("utf-16-le", "replace")
        self.type = vtype
        self.type_name = TYPE_NAMES.get(vtype, "REG_TYPE_%d" % vtype)
        self.inline = bool(dsize & 0x80000000)
        self.size = dsize & 0x7FFFFFFF
        self._doff = doff
        self._hive = hive

    def raw(self) -> bytes:
        n = self.size
        if n > _MAX_VALUE:
            raise RegfError("value %r: implausible data size %d" % (self.name, n))
        if self.inline:
            return struct.pack("<I", self._doff)[:min(n, 4)]
        if n == 0:
            return b""
        h = self._hive
        c = h._cell(self._doff)
        if n > _BIG_SEGMENT and c[:2] == b"db" and h.header["minor"] is not None and h.header["minor"] >= 4:
            count, lst = struct.unpack_from("<HI", c, 2)
            offs = h._cell(lst)
            out = []
            left = n
            for i in range(count):
                if left <= 0 or 4 * i + 4 > len(offs):
                    break
                seg = h._cell(struct.unpack_from("<I", offs, 4 * i)[0])[:min(left, _BIG_SEGMENT)]
                out.append(seg)
                left -= len(seg)
            data = b"".join(out)
        else:
            data = c[:n]
        if len(data) < n:
            raise RegfError("value %r: data is shorter than its declared size" % self.name)
        return data

    def decoded(self):
        t = self.type
        if t not in DECODABLE:
            return None
        d = self.raw()
        if t == REG_DWORD:
            return struct.unpack("<I", d[:4])[0] if len(d) >= 4 else None
        if t == REG_QWORD:
            return struct.unpack("<Q", d[:8])[0] if len(d) >= 8 else None
        text = d[:len(d) & ~1].decode("utf-16-le", "replace")
        if t == REG_MULTI_SZ:
            parts = text.split("\0")
            while parts and parts[-1] == "":
                parts.pop()
            return parts
        return text.split("\0", 1)[0]


class Key(object):
    def __init__(self, hive: "Hive", offset: int):
        c = hive._cell(offset)
        if c[:2] != b"nk" or len(c) < 76:
            raise RegfError("key cell at 0x%x has no nk signature" % offset)
        self._hive = hive
        self.offset = offset
        flags, ft = struct.unpack_from("<HQ", c, 2)
        (self.parent_offset, self.subkey_count, _vol, self._subkeys, _vlist,
         self.value_count, self._values) = struct.unpack_from("<IIIIIII", c, 16)
        nlen = struct.unpack_from("<H", c, 72)[0]
        raw = c[76:76 + nlen]
        self.name = raw.decode("latin-1") if flags & 0x20 else raw.decode("utf-16-le", "replace")
        self.last_written = filetime_iso(ft)
        self.flags = flags

    def _subkey_offsets(self, offset: int, depth: int = 0) -> Iterator[int]:
        if offset in (0, 0xFFFFFFFF) or depth > 8:
            return
        c = self._hive._cell(offset)
        sig = c[:2]
        count = struct.unpack_from("<H", c, 2)[0] if len(c) >= 4 else 0
        if sig in (b"lf", b"lh"):
            for i in range(min(count, (len(c) - 4) // 8)):
                yield struct.unpack_from("<I", c, 4 + 8 * i)[0]
        elif sig == b"li":
            for i in range(min(count, (len(c) - 4) // 4)):
                yield struct.unpack_from("<I", c, 4 + 4 * i)[0]
        elif sig == b"ri":
            for i in range(min(count, (len(c) - 4) // 4)):
                for o in self._subkey_offsets(struct.unpack_from("<I", c, 4 + 4 * i)[0], depth + 1):
                    yield o
        else:
            raise RegfError("subkey list at 0x%x has an unknown signature" % offset)

    def subkeys(self) -> Iterator["Key"]:
        if not self.subkey_count:
            return
        n = 0
        for off in self._subkey_offsets(self._subkeys):
            n += 1
            if n > _MAX_LIST:
                raise RegfError("subkey list of %r is implausibly long" % self.name)
            yield Key(self._hive, off)

    def subkey(self, name: str) -> Optional["Key"]:
        want = name.casefold()
        for k in self.subkeys():
            if k.name.casefold() == want:
                return k
        return None

    def values(self) -> List[Value]:
        n = self.value_count
        if not n or self._values in (0, 0xFFFFFFFF):
            return []
        if n > _MAX_LIST:
            raise RegfError("value list of %r is implausibly long" % self.name)
        lst = self._hive._cell(self._values)
        out = []
        for i in range(min(n, len(lst) // 4)):
            out.append(Value(self._hive, struct.unpack_from("<I", lst, 4 * i)[0]))
        return out

    def value(self, name: str) -> Optional[Value]:
        """Value by name, case-insensitive. '' or '(default)' is the unnamed value."""
        want = "" if name.casefold() == "(default)" else name.casefold()
        for v in self.values():
            if v.name.casefold() == want:
                return v
        return None


class Hive(object):
    """Open with a path or with the hive's bytes. Use as a context manager or call close()."""

    def __init__(self, source):
        if isinstance(source, (bytes, bytearray)):
            self._f = io.BytesIO(bytes(source))
            self.path = ""
        else:
            self._f = open(source, "rb")
            self.path = source
        try:
            self._f.seek(0, 2)
            self.file_size = self._f.tell()
            self._f.seek(0)
            self.header = parse_header(self._f.read(_BASE))
            if not self.header["signature_ok"]:
                raise RegfError("not a registry hive (no regf signature)")
        except BaseException:
            self._f.close()
            raise

    def close(self) -> None:
        self._f.close()

    def __enter__(self) -> "Hive":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _cell(self, offset: int) -> bytes:
        """Data of the cell at `offset` (relative to the end of the base block), without its size field."""
        pos = _BASE + offset
        if offset < 0 or offset == 0xFFFFFFFF or pos + 4 > self.file_size:
            raise RegfError("cell offset 0x%x is outside the hive" % offset)
        self._f.seek(pos)
        size = struct.unpack("<i", self._f.read(4))[0]
        n = abs(size) - 4
        if n < 0 or n > _MAX_CELL or pos + 4 + n > self.file_size:
            raise RegfError("cell at 0x%x has an implausible size" % offset)
        return self._f.read(n)

    def root(self) -> Key:
        return Key(self, self.header["root_offset"])

    def open_key(self, path: str) -> Optional[Key]:
        """Key by path below the root ('A\\B\\C' or 'A/B/C', case-insensitive). '' is the root.
        A leading component equal to the root key's own name is accepted and skipped."""
        key = self.root()
        parts = split_key_path(path)
        if parts and parts[0].casefold() == key.name.casefold() and key.subkey(parts[0]) is None:
            parts = parts[1:]
        for p in parts:
            key = key.subkey(p)
            if key is None:
                return None
        return key


def split_key_path(path: str) -> list:
    return [p for p in path.replace("/", "\\").split("\\") if p]
