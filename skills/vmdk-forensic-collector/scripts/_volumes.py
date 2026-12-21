"""Partitions and volume managers on top of the disk container layer.

Library module: imported, never run. Standard library only. Reads only.

scan(disks) returns every volume found on the given disks: MBR partitions
(including logical partitions inside an extended partition), GPT partitions
(backup header used when the primary is bad), whole disks that carry a
filesystem with no table, gaps (unpartitioned ranges, for raw collection),
LVM2 physical volumes and the logical volumes built from them. A disk with
no usable table is also probed for a filesystem at the usual first-partition
offsets (ids "d1lost0", ...), so a deleted table entry does not hide a volume.

Only NTFS, ext2/3/4 and XFS (version 4 and 5) are marked supported. Everything else is detected and
explained in `notes`, never guessed at.
"""
from __future__ import annotations

import bisect
import re
import struct
import zlib
from typing import Optional

from _vmdk import UnreadableRange

SECTOR = 512
SUPPORTED_FS = ("ntfs", "ext2", "ext3", "ext4", "xfs")
_EXTENDED = (0x05, 0x0F, 0x85)
_MBR_TYPES = {
    0x01: "FAT12", 0x04: "FAT16", 0x06: "FAT16", 0x07: "NTFS/exFAT", 0x0B: "FAT32", 0x0C: "FAT32 LBA",
    0x0E: "FAT16 LBA", 0x27: "Windows recovery", 0x42: "Windows dynamic disk (LDM)", 0x82: "Linux swap",
    0x83: "Linux", 0x8E: "Linux LVM", 0xA5: "FreeBSD", 0xEE: "GPT protective", 0xEF: "EFI system",
    0xFB: "VMFS", 0xFD: "Linux RAID",
}
_GPT_TYPES = {
    "c12a7328-f81f-11d2-ba4b-00a0c93ec93b": "EFI system",
    "21686148-6449-6e6f-744e-656564454649": "BIOS boot",
    "e3c9e316-0b5c-4db8-817d-f92df00215ae": "Microsoft reserved",
    "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7": "Microsoft basic data",
    "de94bba4-06d1-4d40-a16a-bfd50179d6ac": "Windows recovery",
    "5808c8aa-7e8f-42e0-85d2-e1e90434cfb3": "Windows dynamic disk (LDM) metadata",
    "af9b60a0-1431-4f62-bc68-3311714a69ad": "Windows dynamic disk (LDM) data",
    "0fc63daf-8483-4772-8e79-3d69d8477de4": "Linux filesystem",
    "0657fd6d-a4ab-43c4-84e5-0933c84b4f4f": "Linux swap",
    "e6d6d379-f507-44c2-a23c-238f2a3df928": "Linux LVM",
    "a19d880f-05fc-4d3b-a006-743f0f84911e": "Linux RAID",
    "aa31e02a-400f-11db-9590-000c2911d1b8": "VMware VMFS",
}
_LVM_MDA_MAGIC = b" LVM2 x[5A%r0N*>"


class Volume:
    """A readable byte range: partition, whole disk, gap, LVM PV or LVM LV."""

    def __init__(self, vid: str, kind: str, size: int):
        self.id = vid
        self.kind = kind
        self.fstype = "unknown"
        self.size = size
        self.supported = False
        self.notes = []
        self.backing = []          # [{disk_index, disk_path, offset, length}] in volume order
        self.meta = {}
        self.bad_reads = []        # [[start, end], ...] zero-filled by non-strict reads
        self._map = []             # (vol_start, length, disk-or-None, disk_offset, reason)
        self._starts = []

    def _add(self, disk, disk_index, disk_offset: int, length: int, reason: str = "",
             extra: Optional[dict] = None) -> None:
        if length <= 0:
            return
        start = self._map[-1][0] + self._map[-1][1] if self._map else 0
        self._map.append((start, length, disk, disk_offset, reason))
        self._starts.append(start)
        b = {"disk_index": disk_index if disk is not None else None,
             "disk_path": disk.path if disk is not None else "",
             "offset": disk_offset if disk is not None else None, "length": length}
        if extra:
            b.update(extra)
        self.backing.append(b)

    def read(self, offset: int, length: int, strict: bool = True) -> bytes:
        """Exact length (short only at the end of the volume). Unreadable parts
        raise UnreadableRange when strict (offsets are volume offsets), else
        are zero-filled and recorded in self.bad_reads."""
        if offset < 0 or length < 0:
            raise ValueError("negative offset or length")
        end = min(offset + length, self.size)
        if offset >= end:
            return b""
        out = []
        i = max(0, bisect.bisect_right(self._starts, offset) - 1)
        pos = offset
        while pos < end:
            if i >= len(self._map):
                self._bad(pos, end, "range is not mapped to any disk", strict)
                out.append(bytes(end - pos))
                break
            vs, ln, disk, doff, reason = self._map[i]
            n = min(end, vs + ln) - pos
            if disk is None:
                self._bad(pos, pos + n, reason or "range is not mapped to any disk", strict)
                out.append(bytes(n))
            else:
                out.append(self._read_disk(disk, doff + pos - vs, n, vs - doff, strict))
            pos += n
            i += 1
        return b"".join(out)

    def _read_disk(self, disk, doff: int, n: int, shift: int, strict: bool) -> bytes:
        """Read n bytes at disk offset doff; `shift` turns disk offsets into
        volume offsets. Unreadable parts: raise (strict) or zero-fill."""
        out = []
        cur, end = doff, doff + n
        while cur < end:
            try:
                data = disk.read(cur, end - cur)
            except UnreadableRange as x:
                s, e = max(cur, x.start), min(end, x.end)
                if strict or e <= s:
                    raise UnreadableRange(s + shift, max(e, s) + shift, x.reason)
                if s > cur:
                    out.append(disk.read(cur, s - cur))
                out.append(bytes(e - s))
                self._bad(s + shift, e + shift, x.reason, False)
                cur = e
                continue
            if len(data) != end - cur:
                self._bad(cur + len(data) + shift, end + shift, "backing disk is shorter than the volume", strict)
                data += bytes(end - cur - len(data))
            out.append(data)
            break
        return b"".join(out)

    def _bad(self, s: int, e: int, reason: str, strict: bool) -> None:
        if strict:
            raise UnreadableRange(s, e, "%s: %s" % (self.id, reason))
        if self.bad_reads and self.bad_reads[-1][1] == s:
            self.bad_reads[-1][1] = e
        else:
            self.bad_reads.append([s, e])

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "fstype": self.fstype, "size": self.size,
                "supported": self.supported, "notes": list(self.notes), "backing": list(self.backing),
                "meta": dict(self.meta)}

    def __repr__(self) -> str:
        return "<Volume %s %s %s %d>" % (self.id, self.kind, self.fstype, self.size)


# --------------------------------------------------------------------------- filesystem signatures

def _guid(b: bytes) -> str:
    a, b2, c = struct.unpack("<IHH", b[:8])
    return "%08x-%04x-%04x-%s-%s" % (a, b2, c, b[8:10].hex(), b[10:16].hex())


def _uuid_be(b: bytes) -> str:
    h = b.hex()
    return "-".join((h[0:8], h[8:12], h[12:16], h[16:20], h[20:32]))


def detect_fs(head: bytes) -> tuple:
    """Identify what starts a volume from its first bytes (up to ~68 KiB).

    Returns (fstype, notes, meta). Unknown content gives ("unknown", [], {}).
    """
    n = len(head)
    notes, meta = [], {}
    if n < SECTOR:
        return "unknown", notes, meta
    if head[:6] == b"LUKS\xba\xbe" or head[:6] == b"SKUL\xba\xbe":
        ver = struct.unpack(">H", head[6:8])[0]
        meta["luks_version"] = ver
        notes.append("LUKS%d encrypted volume: content cannot be read without the key" % ver)
        return "luks", notes, meta
    if head[3:11] == b"-FVE-FS-":
        notes.append("BitLocker encrypted volume: content cannot be read without the recovery key")
        return "bitlocker", notes, meta
    if head[3:11] == b"NTFS    ":
        return "ntfs", notes, meta
    if head[:4] == b"XFSB":
        if len(head) >= 48:
            meta["fs_uuid"] = _uuid_be(head[32:48])
        return "xfs", notes, meta
    for s in range(min(4, n // SECTOR)):
        lab = head[s * SECTOR:(s + 1) * SECTOR]
        if lab[:8] == b"LABELONE" and lab[24:32] == b"LVM2 001":
            return "lvm2-pv", notes, meta
    if n >= 1024 + 264 and head[1080:1082] == b"\x53\xef":
        sb = head[1024:1024 + 264]
        compat, incompat, ro = struct.unpack("<III", sb[92:104])
        if incompat & 0x2C0 or ro & 0x478:      # extents / 64bit / flex_bg; huge_file, gdt_csum, dir_nlink, extra_isize, metadata_csum
            fs = "ext4"
        elif compat & 0x4:
            fs = "ext3"
        else:
            fs = "ext2"
        meta["fs_uuid"] = _uuid_be(sb[104:120])
        meta["needs_recovery"] = bool(incompat & 0x4)
        if incompat & 0x8:
            notes.append("external ext journal device, not a filesystem")
            return "unknown", notes, meta
        return fs, notes, meta
    if n >= 0x10048 and head[0x10040:0x10048] == b"_BHRfS_M":
        notes.append("btrfs is detected but not readable by this skill; use a standard tool on the image")
        return "btrfs", notes, meta
    for page in (4096, 8192, 16384, 65536):
        if n >= page:
            sig = head[page - 10:page]
            if sig in (b"SWAPSPACE2", b"SWAP-SPACE"):
                meta["page_size"] = page
                return "swap", notes, meta
            if sig in (b"S1SUSPEND\0", b"S2SUSPEND\0", b"LINHIB0001", b"ULSUSPEND\0"):
                meta["page_size"] = page
                notes.append("swap volume holding a hibernation image")
                return "swap", notes, meta
    if head[3:11] == b"EXFAT   ":
        notes.append("exFAT is detected but not readable by this skill")
        return "unknown", notes, meta
    if head[510:512] == b"\x55\xaa" and head[0] in (0xEB, 0xE9):
        bps = struct.unpack("<H", head[11:13])[0]
        spc = head[13]
        if bps in (512, 1024, 2048, 4096) and spc and not spc & (spc - 1) and head[16] in (1, 2) and \
                (head[54:57] == b"FAT" or head[82:85] == b"FAT"):
            notes.append("FAT is detected but not readable by this skill")
            return "fat", notes, meta
    if n >= 4096 + 4 and (head[4096:4100] == b"\xfc\x4e\x2b\xa9" or head[:4] == b"\xfc\x4e\x2b\xa9"):
        notes.append("Linux MD RAID member: array assembly is not supported")
        return "unknown", notes, meta
    if head[:2] == b"HM" and struct.unpack("<H", head[2:4])[0] in (1, 2):
        notes.append("LVM1 physical volume: not supported")
        return "unknown", notes, meta
    return "unknown", notes, meta


def _probe(vol: Volume) -> bytes:
    """First bytes of a volume for signature checks; b'' when unreadable."""
    try:
        head = vol.read(0, 8192)
    except UnreadableRange as x:
        vol.notes.append("start of the volume is unreadable (%s); type not determined" % x.reason)
        return b""
    try:
        head += vol.read(8192, 0x11000 - 8192)
    except UnreadableRange:
        vol.notes.append("bytes 8192-69632 of the volume are unreadable; btrfs/swap signatures not checked")
    return head


def _classify(vol: Volume) -> bytes:
    head = _probe(vol)
    fs, notes, meta = detect_fs(head)
    vol.fstype = fs
    vol.notes.extend(notes)
    vol.meta.update(meta)
    vol.supported = fs in SUPPORTED_FS
    return head


# --------------------------------------------------------------------------- partition tables

def _mbr_entries(sec: bytes) -> Optional[list]:
    if len(sec) < 512 or sec[510:512] != b"\x55\xaa":
        return None
    out = []
    for i in range(4):
        e = sec[446 + i * 16:462 + i * 16]
        start, count = struct.unpack("<II", e[8:16])
        if e[0] not in (0x00, 0x80):
            return None
        if e[4] and not count:
            return None
        out.append((i + 1, e[4], start, count, e[0] == 0x80))
    return out if any(t for _n, t, _s, _c, _b in out) else None


def _walk_mbr(disk, entries: list, notes: list) -> list:
    """-> [(number, type, start_lba, sectors, bootable)] primaries then logicals."""
    parts = []
    for num, typ, start, count, boot in entries:
        if not typ:
            continue
        if typ in _EXTENDED:
            base = start
            ebr = start
            seen = set()
            lnum = 5
            while ebr and ebr not in seen and len(seen) < 1024:
                seen.add(ebr)
                try:
                    sec = disk.read(ebr * SECTOR, SECTOR)
                except UnreadableRange as x:
                    notes.append("extended partition chain is unreadable at sector %d (%s); logical "
                                 "partitions after it are not listed" % (ebr, x.reason))
                    break
                if len(sec) < 512 or sec[510:512] != b"\x55\xaa":
                    if ebr != base:
                        notes.append("extended partition chain is broken at sector %d" % ebr)
                    break
                e1, e2 = sec[446:462], sec[462:478]
                s1, c1 = struct.unpack("<II", e1[8:16])
                if e1[4] and c1:
                    parts.append((lnum, e1[4], ebr + s1, c1, e1[0] == 0x80))
                    lnum += 1
                s2, c2 = struct.unpack("<II", e2[8:16])
                ebr = base + s2 if e2[4] in _EXTENDED and c2 else 0
        else:
            parts.append((num, typ, start, count, boot))
    return parts


def _gpt_header(disk, lba: int, verify: bool = True) -> Optional[dict]:
    try:
        h = disk.read(lba * SECTOR, SECTOR)
    except UnreadableRange:
        return None
    if len(h) < 92 or h[:8] != b"EFI PART":
        return None
    hsize, hcrc = struct.unpack("<II", h[12:20])
    my, alt, first, last = struct.unpack("<QQQQ", h[24:56])
    elba, num, esize, ecrc = struct.unpack("<QIII", h[72:92])
    if not 92 <= hsize <= SECTOR or esize < 128 or esize > 4096 or num > 16384:
        return None
    try:
        ents = disk.read(elba * SECTOR, num * esize)
    except UnreadableRange:
        return None
    if len(ents) != num * esize:
        return None
    ok = zlib.crc32(h[:16] + bytes(4) + h[20:hsize]) & 0xFFFFFFFF == hcrc and \
        zlib.crc32(ents) & 0xFFFFFFFF == ecrc
    if verify and not ok:
        return None
    parts = []
    for i in range(num):
        e = ents[i * esize:(i + 1) * esize]
        if e[:16] == bytes(16):
            continue
        s, l, attrs = struct.unpack("<QQQ", e[32:56])
        if l < s:
            continue
        name = e[56:128].decode("utf-16-le", "replace").split("\0", 1)[0]
        parts.append({"number": i + 1, "type_guid": _guid(e[:16]), "part_guid": _guid(e[16:32]),
                      "start": s, "sectors": l - s + 1, "attrs": attrs, "name": name})
    return {"lba": lba, "alt": alt, "disk_guid": _guid(h[56:72]), "parts": parts, "verified": ok}


def _read_gpt(disk, notes: list) -> Optional[dict]:
    last = disk.size // SECTOR - 1
    g = _gpt_header(disk, 1)
    if g:
        return g
    g = _gpt_header(disk, last)
    if g:
        notes.append("primary GPT header or entry array is invalid; backup GPT at the end of the disk used")
        g["used_backup"] = True
        return g
    for lba in (1, last):
        g = _gpt_header(disk, lba, verify=False)
        if g:
            notes.append("GPT checksums are invalid in both the primary and the backup copy; partition "
                         "table at sector %d used UNVERIFIED" % lba)
            return g
    return None


def _overlap_note(vol: Volume, disks_bad: dict) -> None:
    """Record how much of a volume lies in unreadable ranges of its disks."""
    total = 0
    for _vs, ln, disk, doff, _r in vol._map:
        if disk is None:
            total += ln
            continue
        for s, e in disks_bad.get(id(disk), ()):
            lo, hi = max(s, doff), min(e, doff + ln)
            if lo < hi:
                total += hi - lo
    if total:
        vol.meta["unreadable_bytes"] = total
        vol.notes.append("%d of %d bytes of this volume cannot be read (incomplete image or missing "
                         "disk); reads of those ranges fail, files there are not recoverable" % (total, vol.size))


def _fs_length(fs: str, head: bytes) -> int:
    """Size a filesystem declares for itself (0 when not known)."""
    if fs == "ntfs" and len(head) >= 0x30:
        bps = struct.unpack("<H", head[11:13])[0]
        return (struct.unpack("<Q", head[0x28:0x30])[0] + 1) * bps
    if fs in ("ext2", "ext3", "ext4") and len(head) >= 1024 + 28:
        blocks, = struct.unpack("<I", head[1028:1032])
        log, = struct.unpack("<I", head[1048:1052])
        return blocks << (10 + log) if log < 22 else 0
    if fs == "xfs" and len(head) >= 16:
        bsize, = struct.unpack(">I", head[4:8])
        dblocks, = struct.unpack(">Q", head[8:16])
        return dblocks * bsize if 512 <= bsize <= 65536 else 0
    return 0


def _find_lost(disk, n: int, size: int) -> list:
    """Disk with no usable partition table: look for a filesystem at the
    offsets where a first partition normally starts."""
    out = []
    end_prev = 0
    for lba in (63, 2048, 32768, 264192):
        off = lba * SECTOR
        if off >= size or off < end_prev:
            continue
        v = Volume("d%dlost%d" % (n, len(out)), "partition", size - off)
        v._add(disk, n, off, size - off)
        head = _probe(v)
        fs, _notes, _meta = detect_fs(head)
        if fs == "unknown":
            continue
        length = _fs_length(fs, head)
        if not 0 < length <= size - off:
            length = size - off
        v = Volume(v.id, "partition", length)
        v._add(disk, n, off, length)
        v.meta.update({"scheme": "none", "recovered": True, "start_lba": lba, "sectors": length // SECTOR})
        v.notes.append("not listed in any partition table: found by its filesystem signature at sector %d; "
                       "size taken from the filesystem itself" % lba)
        _classify(v)
        out.append(v)
        end_prev = off + length
    return out


def _scan_disk(disk, n: int) -> list:
    vols = []
    dnotes = []
    size = disk.size
    whole = Volume("d%d" % n, "whole-disk", size)
    whole._add(disk, n, 0, size)
    try:
        sec0 = disk.read(0, SECTOR)
    except UnreadableRange as x:
        whole.notes.append("sector 0 is unreadable (%s): partition table not available" % x.reason)
        return [whole]
    head = _probe(whole)
    fs, fnotes, fmeta = detect_fs(head)
    parts = []                                    # (number, start_byte, length, meta)
    scheme = None
    # A filesystem whose signature sits in sector 0 owns the whole disk. For
    # signatures further in (ext, btrfs, swap, LVM label) a valid partition
    # table wins, because such bytes can belong to a partition's content.
    mbr = _mbr_entries(sec0)
    table_likely = mbr is not None or head[512:520] == b"EFI PART"
    if fs == "unknown" or (table_likely and fs not in ("ntfs", "fat", "xfs", "luks", "bitlocker")):
        if fs != "unknown":
            fs, fnotes, fmeta = "unknown", [], {}
        gpt = None
        if head[512:520] == b"EFI PART" or (mbr and any(t == 0xEE for _n, t, _s, _c, _b in mbr)):
            gpt = _read_gpt(disk, dnotes)
            if gpt is None:
                dnotes.append("GPT signature or protective MBR present but no usable GPT header found")
        if gpt is None and mbr is None and size >= 2 * SECTOR:
            gpt = _read_gpt(disk, [])
            if gpt is not None:
                dnotes.append("sector 0 holds no valid MBR; GPT found and used")
        if gpt is not None:
            scheme = "gpt"
            for p in gpt["parts"]:
                tname = _GPT_TYPES.get(p["type_guid"], "")
                parts.append((p["number"], p["start"] * SECTOR, p["sectors"] * SECTOR, {
                    "scheme": "gpt", "type_guid": p["type_guid"], "type_name": tname,
                    "part_guid": p["part_guid"], "name": p["name"], "attrs": "0x%x" % p["attrs"],
                    "start_lba": p["start"], "sectors": p["sectors"], "disk_guid": gpt["disk_guid"],
                    "gpt_verified": gpt["verified"], "gpt_backup_used": bool(gpt.get("used_backup"))}))
        elif mbr is not None and not any(t == 0xEE for _n, t, _s, _c, _b in mbr):
            scheme = "mbr"
            for num, typ, start, count, boot in _walk_mbr(disk, mbr, dnotes):
                parts.append((num, start * SECTOR, count * SECTOR, {
                    "scheme": "mbr", "type": "0x%02x" % typ, "type_name": _MBR_TYPES.get(typ, ""),
                    "bootable": boot, "start_lba": start, "sectors": count, "logical": num >= 5}))
    if scheme is None:
        whole.fstype = fs
        whole.notes.extend(fnotes + dnotes)
        whole.meta.update(fmeta)
        whole.supported = fs in SUPPORTED_FS
        if fs != "unknown":
            return [whole]
        if sec0[510:512] == b"\x55\xaa" and sec0[446:510] == bytes(64):
            whole.notes.append("MBR boot sector present but its partition table is empty")
        elif not dnotes:
            whole.notes.append("no partition table and no known filesystem signature")
        lost = _find_lost(disk, n, size)
        if lost:
            whole.notes.append("filesystem signature(s) found where partitions usually start (%s) although no "
                               "partition table entry points there: the entries may have been deleted" %
                               ", ".join(v.id for v in lost))
            # What lies outside the found filesystems becomes gap volumes, exactly as on a
            # partitioned disk, so that every byte of the disk belongs to a volume that some
            # row collects.
            gaps, pos = [], 0
            for v in lost:
                start = v.meta["start_lba"] * SECTOR
                if start > pos:
                    gaps.append((pos, start))
                pos = max(pos, start + v.size)
            if pos < size:
                gaps.append((pos, size))
            for i, (s, e) in enumerate(g for g in gaps if g[1] - g[0] >= SECTOR):
                g = Volume("d%dgap%d" % (n, i), "gap", e - s)
                g._add(disk, n, s, e - s)
                g.meta.update({"scheme": "none", "start_lba": s // SECTOR, "sectors": (e - s) // SECTOR})
                g.notes.append("start of disk up to the first filesystem found (boot code, emptied partition table)"
                               if s == 0 else ("space after the last filesystem found" if e == size else
                                               "range between the filesystems found"))
                lost.append(g)
        return [whole] + lost
    spans = []
    for num, start, length, meta in sorted(parts, key=lambda p: p[1]):
        v = Volume("d%dp%d" % (n, num), "partition", 0)
        v.meta.update(meta)
        if start >= size:
            v.size = length
            v._add(None, None, 0, length, "partition starts beyond the end of the disk")
            v.notes.append("partition starts beyond the end of the disk (disk is %d bytes): nothing readable" % size)
            vols.append(v)
            continue
        if start + length > size:
            v.notes.append("partition is declared %d bytes but the disk ends after %d: cut short" % (
                length, size - start))
            length = size - start
        v.size = length
        v._add(disk, n, start, length)
        if any(s < start + length and start < e for s, e in spans):
            v.notes.append("overlaps another partition")
        spans.append((start, start + length))
        tname = meta.get("type_name", "")
        if "LDM" in tname:
            v.notes.append("Windows dynamic disk (LDM): dynamic volumes are not assembled")
        _classify(v)
        vols.append(v)
    gaps = []
    pos = 0
    for s, e in sorted(spans):
        if s > pos:
            gaps.append((pos, s))
        pos = max(pos, e)
    if pos < size:
        gaps.append((pos, size))
    for i, (s, e) in enumerate(g for g in gaps if g[1] - g[0] >= SECTOR):
        v = Volume("d%dgap%d" % (n, i), "gap", e - s)
        v._add(disk, n, s, e - s)
        v.meta.update({"scheme": scheme, "start_lba": s // SECTOR, "sectors": (e - s) // SECTOR})
        if s == 0:
            v.notes.append("start of disk up to the first partition (boot code, partition table)")
        elif e == size:
            v.notes.append("space after the last partition")
        else:
            v.notes.append("unpartitioned range between partitions")
        if s == 0:
            v.notes.extend(dnotes)
        vols.append(v)
    if dnotes and not any(v.kind == "gap" and v.meta.get("start_lba") == 0 for v in vols) and vols:
        vols[0].notes.extend(dnotes)
    vols.sort(key=lambda v: (v._map[0][3] if v._map and v._map[0][2] is not None else size, v.id))
    return vols


# --------------------------------------------------------------------------- LVM2

_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|[\[\]{}=,]|#[^\n]*|[^\s\[\]{}=,"#]+')


def parse_lvm_text(text: str) -> dict:
    """LVM2 text metadata -> nested dicts / lists / ints / strings."""
    toks = [t for t in _TOKEN.findall(text) if not t.startswith("#")]
    pos = [0]

    def value():
        t = toks[pos[0]]
        pos[0] += 1
        if t == "[":
            arr = []
            while pos[0] < len(toks) and toks[pos[0]] != "]":
                if toks[pos[0]] == ",":
                    pos[0] += 1
                else:
                    arr.append(value())
            pos[0] += 1
            return arr
        if t.startswith('"'):
            return t[1:-1]
        try:
            return int(t)
        except ValueError:
            return t

    def block() -> dict:
        d = {}
        while pos[0] < len(toks) and toks[pos[0]] != "}":
            key = toks[pos[0]]
            pos[0] += 1
            if pos[0] >= len(toks):
                break
            if toks[pos[0]] == "{":
                pos[0] += 1
                d[key] = block()
                pos[0] += 1
            elif toks[pos[0]] == "=":
                pos[0] += 1
                if pos[0] < len(toks):
                    d[key] = value()
        return d

    return block()


def _lvm_uuid(raw: bytes) -> str:
    s = raw.decode("latin-1")
    return "-".join((s[0:6], s[6:10], s[10:14], s[14:18], s[18:22], s[22:26], s[26:32]))


def read_lvm_label(vol: Volume, head: bytes) -> Optional[dict]:
    """PV label + text metadata of an LVM2 physical volume.

    -> {pv_uuid, device_size, metadata: [parsed dict, ...]} or None.
    """
    for s in range(min(4, len(head) // SECTOR)):
        lab = head[s * SECTOR:(s + 1) * SECTOR]
        if lab[:8] != b"LABELONE" or lab[24:32] != b"LVM2 001":
            continue
        off = struct.unpack("<I", lab[20:24])[0]
        ph = head[s * SECTOR + off:s * SECTOR + off + 1024]
        if len(ph) < 40:
            return None
        out = {"pv_uuid": _lvm_uuid(ph[:32]), "device_size": struct.unpack("<Q", ph[32:40])[0],
               "metadata": []}
        p = 40
        while p + 16 <= len(ph) and ph[p:p + 16] != bytes(16):      # data areas
            p += 16
        p += 16
        areas = []
        while p + 16 <= len(ph) and ph[p:p + 16] != bytes(16):      # metadata areas
            areas.append(struct.unpack("<QQ", ph[p:p + 16]))
            p += 16
        for mo, ms in areas:
            try:
                mh = vol.read(mo, SECTOR)
                if len(mh) < 72 or mh[4:20] != _LVM_MDA_MAGIC:
                    continue
                ro, rs, _crc, flags = struct.unpack("<QQII", mh[40:64])
                if not rs or flags & 1 or ro >= ms or rs > ms:
                    continue
                if ro + rs <= ms:
                    raw = vol.read(mo + ro, rs)
                else:                                               # circular buffer wraps
                    raw = vol.read(mo + ro, ms - ro) + vol.read(mo + SECTOR, rs - (ms - ro))
            except UnreadableRange as x:
                vol.notes.append("LVM metadata area at byte %d is unreadable (%s)" % (mo, x.reason))
                continue
            try:
                out["metadata"].append(parse_lvm_text(raw.split(b"\0", 1)[0].decode("latin-1")))
            except (IndexError, ValueError):
                vol.notes.append("LVM metadata area at byte %d does not parse" % mo)
        return out
    return None


def _build_lvm(pv_vols: list, disk_index: dict) -> list:
    """pv_vols: [(Volume, label dict)]. -> LV volumes (and updates PV meta)."""
    pvs = {}
    vgs = {}                                      # vg uuid -> {name, per_pv: {pv_uuid: seqno}, best: (seqno, dict)}
    for vol, lab in pv_vols:
        uuid = lab["pv_uuid"]
        vol.meta["pv_uuid"] = uuid
        if uuid in pvs:
            vol.notes.append("duplicate LVM PV UUID %s (also on %s): this copy is NOT used; two exports of "
                             "the same disk were given together" % (uuid, pvs[uuid].id))
            pvs[uuid].notes.append("duplicate LVM PV UUID also found on %s; this copy is the one used" % vol.id)
            continue
        pvs[uuid] = vol
        if not lab["metadata"]:
            vol.notes.append("LVM PV carries no readable metadata area")
        for md in lab["metadata"]:
            for name, vg in md.items():
                if not isinstance(vg, dict) or "physical_volumes" not in vg:
                    continue
                vid = str(vg.get("id", name))
                seq = vg.get("seqno", 0) if isinstance(vg.get("seqno", 0), int) else 0
                ent = vgs.setdefault(vid, {"name": name, "per_pv": {}, "best": (-1, None)})
                ent["per_pv"][uuid] = max(seq, ent["per_pv"].get(uuid, -1))
                if seq > ent["best"][0]:
                    ent["best"] = (seq, vg)
                    ent["name"] = name
                vol.meta.update({"vg_name": name, "vg_uuid": vid, "vg_seqno": ent["per_pv"][uuid]})
    out = []
    names = {}
    for vid, ent in vgs.items():
        names.setdefault(ent["name"], []).append(vid)
    for vid, ent in sorted(vgs.items(), key=lambda kv: kv[1]["name"]):
        seq, vg = ent["best"]
        vgname = ent["name"]
        tag = vgname if len(names[vgname]) == 1 else "%s~%s" % (vgname, vid[:6])
        es = int(vg.get("extent_size", 0)) * SECTOR
        vg_notes = []
        if len(set(ent["per_pv"].values())) > 1:
            vg_notes.append("LVM metadata sequence numbers differ between PVs (%s): the disks were exported "
                            "at different times; metadata with seqno %d used" % (
                                ", ".join("%s=%d" % (u[:6], s) for u, s in sorted(ent["per_pv"].items())), seq))
        pvmap = {}
        for key, pv in (vg.get("physical_volumes") or {}).items():
            if isinstance(pv, dict):
                pvmap[key] = (str(pv.get("id", "")), int(pv.get("pe_start", 0)) * SECTOR)
        absent = sorted(u for u, _s in pvmap.values() if u not in pvs)
        for lvname, lv in sorted((vg.get("logical_volumes") or {}).items()):
            if not isinstance(lv, dict):
                continue
            segs = sorted((s for s in lv.values() if isinstance(s, dict) and "start_extent" in s),
                          key=lambda s: s["start_extent"])
            v = Volume("lvm:%s/%s" % (tag, lvname), "lvm-lv", 0)
            v.notes.extend(vg_notes)
            v.meta.update({"vg_name": vgname, "vg_uuid": vid, "vg_seqno": seq, "lv_uuid": str(lv.get("id", "")),
                           "status": lv.get("status", []), "extent_size": es, "segments": [],
                           "vg_seqno_per_pv": dict(ent["per_pv"])})
            missing = set()
            unsupported = set()
            nxt = 0
            for sg in segs:
                start, count = int(sg["start_extent"]), int(sg["extent_count"])
                typ = str(sg.get("type", "?"))
                if start > nxt:
                    v._add(None, None, 0, (start - nxt) * es, "no LVM segment covers this range")
                    unsupported.add("gap in segment list")
                nxt = start + count
                stripes = sg.get("stripes") or []
                linear = typ in ("striped", "linear") and int(sg.get("stripe_count", 1)) == 1 and \
                    len(stripes) >= 2 and isinstance(stripes[1], int)
                info = {"start_extent": start, "extent_count": count, "type": typ}
                if not linear:
                    what = typ if typ != "striped" else "striped x%s" % sg.get("stripe_count")
                    unsupported.add(what)
                    v._add(None, None, 0, count * es, "LVM segment type %s is not supported" % what)
                    v.meta["segments"].append(info)
                    continue
                pvkey, pe = str(stripes[0]), int(stripes[1])
                uuid, pe_start = pvmap.get(pvkey, ("", 0))
                info.update({"pv": pvkey, "pv_uuid": uuid, "pv_extent": pe})
                pv = pvs.get(uuid)
                length = count * es
                if pv is None:
                    missing.add(uuid or pvkey)
                    v._add(None, None, 0, length, "LVM PV %s is not among the given disks" % (uuid or pvkey),
                           {"missing_pv": uuid or pvkey})
                else:
                    info["pv_volume"] = pv.id
                    _vs, _ln, disk, doff, _r = pv._map[0]
                    off = pe_start + pe * es
                    have = max(0, min(length, pv.size - off))
                    if have:
                        v._add(disk, disk_index[id(disk)], doff + off, have, extra={"pv": pv.id})
                    if have < length:
                        v._add(None, None, 0, length - have, "LVM segment extends past the end of PV %s" % pv.id)
                        v.notes.append("a segment extends past the end of PV %s (PV smaller than the metadata "
                                       "says)" % pv.id)
                v.meta["segments"].append(info)
            v.size = sum(m[1] for m in v._map)
            if not segs:
                v.notes.append("logical volume has no segments in the metadata")
            if unsupported:
                v.notes.append("LVM layout not supported (%s): only linear segments can be read" %
                               ", ".join(sorted(unsupported)))
            if missing:
                v.notes.append("volume group is incomplete: PV(s) missing: %s. The logical volume cannot be "
                               "read in full; keep every disk of this volume group together" %
                               ", ".join(sorted(missing)))
            elif absent:
                v.notes.append("other PV(s) of this volume group are missing (%s) but this logical volume "
                               "does not use them" % ", ".join(absent))
            if v._map and v._map[0][2] is not None:
                _classify(v)
            if missing or unsupported or not segs:
                v.supported = False
            out.append(v)
    return out


# --------------------------------------------------------------------------- entry point

def scan(disks: list) -> list:
    """Every volume on the given disks (list of _vmdk.Disk), in disk order,
    LVM logical volumes last. Disk numbers are 1-based positions in `disks`."""
    vols = []
    disk_index = {}
    disks_bad = {}
    for n, disk in enumerate(disks, 1):
        disk_index[id(disk)] = n
        integ = getattr(disk, "integrity", None)
        if integ is not None:
            disks_bad[id(disk)] = integ()["unreadable_ranges"]
        vols.extend(_scan_disk(disk, n))
    pv_vols = []
    for v in vols:
        if v.fstype != "lvm2-pv":
            continue
        lab = None
        try:
            lab = read_lvm_label(v, v.read(0, 4096))
        except UnreadableRange as x:
            v.notes.append("LVM label is unreadable (%s)" % x.reason)
        if lab is None:
            continue
        v.meta["container"] = v.kind
        v.kind = "lvm-pv"
        pv_vols.append((v, lab))
    lvs = _build_lvm(pv_vols, disk_index)
    vols.extend(lvs)
    for v in vols:
        _overlap_note(v, disks_bad)
    return vols
