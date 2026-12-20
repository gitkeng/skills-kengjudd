"""Structural check of a Windows event log file (.evtx).

Library module: imported, never run. Standard library only. Read-only.

Checks the file header (signature, CRC32 of its first 120 bytes) and every
64 KiB chunk (signature, header CRC32 over bytes 0-119 and 128-511, CRC32 of
the event-record area; a chunk initialised but never written to, whose last
record number is 0xFFFFFFFFFFFFFFFF, passes with those two CRCs and no records),
counts records and reports the timestamps of the
first and the last record (by record number). Events are not rendered: no
event content is read beyond each record's fixed 24-byte header.

A log copied from a running machine normally has the `dirty` header flag and
may have a stale chunk count in the header; chunks are therefore taken from
the file size, not from the header.
"""
from __future__ import annotations

import struct
import zlib

from _regf import filetime_iso

HEADER_SIZE = 4096
CHUNK_SIZE = 65536
_MAX_BAD = 200


def _crc(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def check_chunk(buf: bytes) -> dict:
    """One chunk -> {state: ok|bad|empty, problems: [...], records, first: (id, time), last: (id, time)}."""
    out = {"state": "ok", "problems": [], "records": 0, "first": None, "last": None, "initialised_empty": False}
    if len(buf) < CHUNK_SIZE:
        out["state"] = "bad"
        out["problems"].append("truncated chunk (%d bytes)" % len(buf))
        if len(buf) < 512:
            return out
    if buf[:8] != b"ElfChnk\0":
        if not buf[:512].strip(b"\0"):
            out["state"] = "empty"
            return out
        out["state"] = "bad"
        out["problems"].append("no chunk signature")
        return out
    first_num, last_num, _fid, _lid, hsize, last_off, free_off, rec_crc = struct.unpack_from("<QQQQIIII", buf, 8)
    hdr_crc = struct.unpack_from("<I", buf, 124)[0]
    if _crc(buf[:120] + buf[128:512]) != hdr_crc:
        out["problems"].append("chunk header CRC mismatch")
    if not 512 <= free_off <= len(buf):
        out["problems"].append("free-space offset out of range")
        free_off = min(max(free_off, 512), len(buf))
    elif _crc(buf[512:free_off]) != rec_crc:
        out["problems"].append("event records CRC mismatch")
    pos = 512
    n = 0
    while pos + 24 <= free_off:
        magic, size, rid, ft = struct.unpack_from("<IIQQ", buf, pos)
        if magic != 0x00002A2A:
            if buf[pos:free_off].strip(b"\0"):
                out["problems"].append("record signature missing at chunk offset %d" % pos)
            break
        if size < 28 or pos + size > free_off:
            out["problems"].append("record at chunk offset %d has an implausible size" % pos)
            break
        item = (rid, filetime_iso(ft))
        if out["first"] is None or rid < out["first"][0]:
            out["first"] = item
        if out["last"] is None or rid > out["last"][0]:
            out["last"] = item
        n += 1
        pos += size
    out["records"] = n
    # An initialised chunk that never received an event: Windows writes the chunk header with the last
    # record number and both record identifiers set to 0xFFFFFFFFFFFFFFFF, last-record offset 0 and the
    # free-space offset at the end of the 512-byte header. The header CRC and the (empty) record-area CRC
    # are still checked above; only the record count is not compared, because -1 declares none.
    no_last = last_num == 0xFFFFFFFFFFFFFFFF
    if no_last and n == 0 and free_off == 512 and last_off == 0:
        out["initialised_empty"] = not out["problems"]
        declared = 0
    else:
        declared = last_num - first_num + 1 if (last_num >= first_num and not no_last) else 0
    if n != declared and not (n == 0 and declared == 1 and free_off == 512):
        out["problems"].append("header declares %d record(s), %d found" % (declared, n))
    if out["problems"]:
        out["state"] = "bad"
    return out


def check_file(path: str) -> dict:
    """Whole-file check. `ok` is True only when the header and every non-empty chunk pass."""
    res = {"path": path, "size": 0, "signature_ok": False, "header_crc_ok": False, "dirty": None,
           "full": None, "header_chunk_count": None, "next_record_id": None, "version": "",
           "chunks_total": 0, "chunks_ok": 0, "chunks_bad": 0, "chunks_empty": 0, "chunks_initialised_empty": 0,
           "bad_chunks": [],
           "records": 0, "first_record_id": None, "first_record_time": "", "last_record_id": None,
           "last_record_time": "", "problems": [], "ok": False}
    with open(path, "rb") as f:
        f.seek(0, 2)
        res["size"] = f.tell()
        f.seek(0)
        head = f.read(HEADER_SIZE)
        if len(head) < 128 or head[:8] != b"ElfFile\0":
            res["problems"].append("no evtx file signature")
            return res
        res["signature_ok"] = True
        _first, _last, next_id, _hsize, minor, major, _bsize, count = struct.unpack_from("<QQQIHHHH", head, 8)
        flags, crc = struct.unpack_from("<II", head, 120)
        res.update({"header_crc_ok": _crc(head[:120]) == crc, "dirty": bool(flags & 1), "full": bool(flags & 2),
                    "header_chunk_count": count, "next_record_id": next_id, "version": "%d.%d" % (major, minor)})
        if not res["header_crc_ok"]:
            res["problems"].append("file header CRC mismatch")
        if len(head) < HEADER_SIZE:
            res["problems"].append("file is shorter than its header block")
        first = last = None
        index = 0
        while True:
            buf = f.read(CHUNK_SIZE)
            if not buf:
                break
            c = check_chunk(buf)
            res["chunks_total"] += 1
            if len(buf) < CHUNK_SIZE:
                res["problems"].append("file ends inside chunk %d (%d of %d bytes)" % (index, len(buf), CHUNK_SIZE))
            if c["state"] == "empty":
                res["chunks_empty"] += 1
            elif c["state"] == "ok":
                res["chunks_ok"] += 1
                if c.get("initialised_empty"):
                    res["chunks_initialised_empty"] += 1
            else:
                res["chunks_bad"] += 1
                if len(res["bad_chunks"]) < _MAX_BAD:
                    res["bad_chunks"].append({"index": index, "offset": HEADER_SIZE + index * CHUNK_SIZE,
                                              "problems": c["problems"]})
            res["records"] += c["records"]
            if c["first"] is not None and (first is None or c["first"][0] < first[0]):
                first = c["first"]
            if c["last"] is not None and (last is None or c["last"][0] > last[0]):
                last = c["last"]
            index += 1
    if first is not None:
        res["first_record_id"], res["first_record_time"] = first
    if last is not None:
        res["last_record_id"], res["last_record_time"] = last
    if res["chunks_bad"]:
        res["problems"].append("%d chunk(s) failed their checks" % res["chunks_bad"])
    res["ok"] = res["signature_ok"] and res["header_crc_ok"] and not res["problems"]
    return res
