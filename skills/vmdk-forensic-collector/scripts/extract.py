"""Extract: copy evidence out of the image according to artifact lists, the
incident-window rule and explicit path lists.

  extract.py plan --evidence ROOT --lists NAME [NAME ...] [--priority P0,P1] [--window] [--window-max-size BYTES]
                  [--raw-volume ID ...]
  extract.py run  --evidence ROOT --lists NAME [NAME ...] [--priority P0,P1] [--window] [--window-max-size BYTES]
                  [--raw-volume ID ...] [--force]
  extract.py run  --evidence ROOT --paths-file FILE --reason TEXT [--class files|restricted|quarantine]

Selection works from the listings (01_listing/<vol>.listing.tsv). Every selected entry is
then opened by record / inode number and checked against its listing row before a byte is
read. A manifest row exists only for bytes that were read from the image and written to the
destination file; everything that matched and was not copied is in FAILED.tsv (live entries:
blocks deletion), DELETED.tsv (matches on deleted records) or SKIPPED.tsv (left out on
purpose), each with a reason. The image is only ever opened for reading.

A volume this skill cannot list (FAT / EFI system partition, exFAT, btrfs, unrecognised content,
an LVM layout it cannot map) is saved whole as 02_extract/raw/<volume>/volume.bin by the
built-in P0 rule `unsupported-volume`: automatically when the disk container holds at most
1 GiB (2**30 bytes) of data for it, otherwise only when it is named with --raw-volume. Parts
the container does not hold are zeros by the format and are stored as holes. Encrypted
volumes are never copied this way. Every run with --lists records the lists it applied in
progress.json (stage extract, artifacts "list:<name>"), which the gate needs.

A reparse-point file whose content is not in the file (Data Deduplication, cloud or HSM
placeholder) is never written out: it goes to FAILED.tsv with reason reparse:<tag>. Deleted
entries inside the incident window are all listed in DELETED.tsv (reason window:...) and read
back where the record still allows it. Named NTFS streams of every collected file are
collected up to 1 MiB each. Every run copies the companion files recorded at intake (.vmem,
.vmsn, ...) to 02_extract/restricted/_companions/. A pattern whose directory is a symbolic
link or junction is also matched under the link's target (note via-link:<link>). Before
writing, the free space of the evidence filesystem is checked against the plan.

Destination class (files / restricted / quarantine): the strictest class any file or stream
row asks for that matches the entry, over the lists of this run and the lists earlier runs
applied, whatever selected the entry (a row, --window, a hive log, a paths-file line; --class
can only raise it). A file already extracted whose class is now stricter is moved by the next
run and its manifest row rewritten (note reclassified:<old>-to-<new>); nothing ever moves to a
less restrictive class. One deleted record with several names is read back once; the other
names are in DELETED.tsv with reason same-inode-as:<name>. A destination file exists exactly
when a manifest row names it.

plan and run also write two planning reports, which are not evidence:
  02_extract/window-over-cap.tsv    with --window: every live window file above --window-max-size
                                    (hashed only), largest first; the 20 largest are printed with
                                    the option that would copy them
  02_extract/unapplied-lists.json   {role list: {"matches": N, "rows": [{row, pattern, matches}]}}
                                    for every shipped role list no run has applied: its P0 rows are
                                    matched in the same pass and never select anything

Exit codes: 0 done, 1 done but at least one live entry failed (read FAILED.tsv),
2 usage or I/O error (including: the plan does not fit the free space).
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse
import bisect
import gzip
import hashlib
import posixpath
import re
import struct
import time

import _common
import _layout
import _match
import _vmdk
import _volumes

CHUNK = 4 << 20
MIB = 1 << 20
ZEROS = bytes(MIB)
DEFAULT_WINDOW_MAX = 64 * MIB
DEFAULT_GAP_CAP = 1 << 30
DISK_BOOT_BYTES = MIB            # first 1 MiB of each disk
VOLUME_BOOT_BYTES = 64 << 10     # boot sector / superblock region of a readable filesystem
HEADER_BYTES = MIB               # start of a volume this skill cannot read (headers, labels)
GAP_PIECE = 64 << 10
CHECKPOINT_SECONDS = 60
# Filesystems read by a POSIX reader (_ext or _xfs, same interface): case-sensitive paths, a mount
# point, inode numbers as ids. The reader kind is "ext" for all of them.
EXT_FS = ("ext2", "ext3", "ext4", "xfs")
RANK = {"P0": 0, "P1": 1, "P2": 2}
RAW_NAMES = {"mft": "$MFT", "logfile": "$LogFile", "usnjrnl": "$UsnJrnl_$J", "ext-journal": "journal"}
RUNS_COLUMNS = _layout.RUNS_COLUMNS
VSS_NOTE = "vss-store:not-usable-without-the-volume"
ADS_MAX = MIB                    # named streams of a collected file are collected up to this size
ADS_SKIP = ("WofCompressedData",)
COMPANION_VOLUME = "companion"
COMPANION_ROW = "companion-file"
COMPANION_DIR = "02_extract/restricted/_companions"
SPACE_MARGIN = 64 * MIB
NTFS_DIR_LINK_TAGS = ("reparse:a0000003", "reparse:a000000c")
JOURNAL_NOTE = ("the filesystem was not cleanly unmounted (needs_recovery): the journal was NOT replayed, so the "
                "newest metadata and directory changes may exist only in the journal; the raw journal row matters")


class DestError(Exception):
    """The destination could not be written (disk full, permissions). Stops the run."""


class ReadFailure(Exception):
    """The reader returned less than it promised."""


class Changed(Exception):
    """The entry is no longer what the listing recorded."""


class NotRecoverable(Exception):
    """A deleted record whose data cannot be read back."""


class ContentElsewhere(Exception):
    """A reparse-point file whose content is not held by the file itself."""


def _reader_errors() -> tuple:
    errs = [ReadFailure, OSError, ValueError, struct.error, IndexError, KeyError, OverflowError, MemoryError]
    try:
        import _ntfs
        errs.append(_ntfs.NTFSError)
    except Exception:           # pragma: no cover
        pass
    try:
        import _ext
        errs.append(_ext.ExtError)
    except Exception:           # pragma: no cover
        pass
    try:
        import _xfs
        errs.append(_xfs.XfsError)
    except Exception:           # pragma: no cover
        pass
    return tuple(errs)


READ_ERRORS = _reader_errors()


def one_line(text, limit: int = 300) -> str:
    return re.sub(r"\s+", " ", str(text)).strip()[:limit]


# --------------------------------------------------------------------------- rules

Rule = _match.Rule


def load_rules(names: list, start: int = 0, seen=None) -> list:
    """Artifact rows of the named lists, in list order then row order. `start` is the order
    number of the first rule (orders are unique over everything one run matches with); `seen`
    collects row ids over several calls."""
    rules = []
    for name in names:
        if not _match.list_exists(name):
            have = sorted(f[:-4] for f in os.listdir(os.path.dirname(_layout.artifact_list("x"))) if f.endswith(".tsv"))
            _layout.die("no artifact list %r (available: %s)" % (name, ", ".join(have)))
    try:
        lists = _match.load_lists(names)
        seen = set() if seen is None else seen
        for al in lists:
            for r in al.rows:
                if r["row"] in seen:
                    raise ValueError("row id %s appears twice" % r["row"])
                seen.add(r["row"])
                secret = (r.get("secret") or "no").strip().lower()
                if secret not in ("yes", "no", "quarantine"):
                    raise ValueError("row %s: secret is %r" % (r["row"], r.get("secret")))
                ms = (r.get("max_size") or "").strip()
                if ms and not ms.isdigit():
                    raise ValueError("row %s: max_size is %r" % (r["row"], ms))
                rule = Rule(r["row"], r["priority"], r["kind"], r.get("pattern") or "", secret,
                            r.get("handling") or "normal", int(ms) if ms else None, al.name, start + len(rules),
                            al.case_insensitive, src=r)
                if rule.kind == "raw":
                    rule.raw = rule.pattern.strip()
                    if rule.raw not in _match.RAW_OBJECTS:
                        raise ValueError("row %s: unknown raw object %r" % (rule.row, rule.pattern))
                    if rule.raw == "vss-store":
                        rule.rx = _match._VSS_RE
                        rule.note = VSS_NOTE
                else:
                    rule.rx = _common.compile_glob(rule.pattern, rule.ci)
                rules.append(rule)
    except (ValueError, re.error, OSError) as x:
        _layout.die("artifact list problem: %s" % x)
    return rules


VolumeMatcher = _match.VolumeMatcher        # one implementation, shared with verify.py and gate.py
stricter = _match.stricter
ROLE_PREFIX = "role-"


def shadow_rules(applied: list, named: list, start: int, seen: set, probe: bool) -> tuple:
    """Rules that are matched in the selection pass and never select anything.
    -> (class rules, probe rules, lists probed, warnings)

    class rules: the secret / quarantine file and stream rows of every list an earlier run
                 applied to this evidence set and this run does not name. They keep the
                 destination class of an entry independent of which run selects it.
    probe rules: the P0 file and hash rows of every shipped role list that no run has applied
                 (only when `probe`). Their live matches are counted and reported."""
    warnings, cls, prb, probed = [], [], [], []
    todo = [(n, "class") for n in applied if n not in named]
    if probe:
        todo += [(n, "probe") for n in _match.available_lists()
                 if n.startswith(ROLE_PREFIX) and n not in applied and n not in named]
    for name, kind in todo:
        if not _match.list_exists(name):
            warnings.append("artifact list %r was applied by an earlier run and is not shipped any more: its "
                            "secret rows cannot be used to choose destination classes" % name)
            continue
        try:
            got = load_rules([name], start, seen)
        except SystemExit:
            raise
        start += len(got)
        if kind == "class":
            keep = [r for r in got if r.kind in ("file", "stream") and r.secret != "no"]
        else:
            keep = [r for r in got if r.kind in ("file", "hash") and r.priority == "P0"]
            probed.append(name)
        for r in keep:
            r.shadow = kind
        (cls if kind == "class" else prb).extend(keep)
    return cls, prb, probed, warnings


# --------------------------------------------------------------------------- candidates

class Cand(object):
    """One thing that matched: a listing entry and stream, or a raw object without a listing row."""
    __slots__ = ("vol", "id", "seq", "stream", "src", "state", "type", "size", "mtime", "flags", "path_ok",
                 "rules", "window", "obj", "n", "streams", "action", "winner", "rowtext", "priority",
                 "cls", "reason", "also_hash", "est", "via", "forced", "parent", "logof", "guard")

    def __init__(self, vol: str, rid: str, stream: str, src: str, n: int):
        self.vol, self.id, self.stream, self.src, self.n = vol, rid, stream, src, n
        self.seq = self.mtime = self.streams = ""
        self.state, self.type, self.size, self.flags, self.path_ok = "live", "file", 0, frozenset(), True
        self.rules = {}
        self.window = False
        self.obj = None
        self.action = self.rowtext = self.priority = self.reason = ""
        self.winner = self.also_hash = None
        self.cls = "files"
        self.est = None
        self.via = ""               # link path when the entry matched only through a directory link
        self.forced = ""            # preset SKIPPED reason (a link whose target was not found)
        self.parent = None          # the file a named stream was added for
        self.logof = ""             # name of the collected file this transaction log (.LOG/.LOG1/.LOG2) belongs to
        self.guard = "files"        # strictest class asked for by a class-only (shadow) rule that matches

    @property
    def key(self) -> tuple:
        return (self.vol, self.id, self.stream, self.src if self.id == "" else "")

    @property
    def live(self) -> bool:
        return self.state == "live"


def manifest_key(row: dict) -> tuple:
    rid = row.get("id") or ""
    return (row.get("volume") or "", rid, row.get("stream") or "", (row.get("src_path") or "") if rid == "" else "")


def to_int(text, default=0) -> int:
    try:
        return int(text)
    except (TypeError, ValueError):
        return default


# --------------------------------------------------------------------------- image helpers

def open_image(case: dict) -> tuple:
    """-> (disks, volumes). Read-only. Exits 2 when the image cannot be opened."""
    disks = []
    try:
        for p in _layout.disk_entry_points(case):
            disks.append(_vmdk.open_disk(p))
        if not disks:
            raise ValueError("case.json lists no disks")
        return disks, _volumes.scan(disks)
    except (OSError, ValueError) as x:
        for d in disks:
            d.close()
        _layout.die("cannot open the image: %s" % x)


def _disk_alloc(disk, cache: dict) -> tuple:
    hit = cache.get(id(disk))
    if hit is None:
        try:
            ranges = [[s, e] for s, e in disk.allocated_ranges()]
            # ranges the damaged file set has lost are not "allocated", but they are not zeros
            # either: keep them, so that reading them fails and gets recorded
            ranges += [[r[0], r[1]] for r in disk.integrity().get("unreadable_ranges", [])]
            ranges.sort()
            merged = []
            for s, e in ranges:
                if merged and merged[-1][1] >= s:
                    merged[-1][1] = max(merged[-1][1], e)
                else:
                    merged.append([s, e])
            ranges = [(s, e) for s, e in merged]
        except Exception:
            ranges = [(0, disk.size)]
        hit = cache[id(disk)] = (ranges, [r[0] for r in ranges])
    return hit


def volume_alloc_ranges(vol, disks: list, cache: dict) -> list:
    """(start, end) volume offsets backed by data in the disk container. Everything outside
    reads as zeros by the container format. Unmapped parts are kept so that reading them
    reports the problem."""
    out = []
    pos = 0

    def add(s, e):
        if out and out[-1][1] >= s:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))

    for b in vol.backing:
        ln, di, off = b["length"], b.get("disk_index"), b.get("offset")
        if di is None or off is None or not 1 <= di <= len(disks):
            add(pos, pos + ln)
        else:
            ranges, starts = _disk_alloc(disks[di - 1], cache)
            i = max(0, bisect.bisect_right(starts, off) - 1)
            while i < len(ranges) and ranges[i][0] < off + ln:
                s, e = max(ranges[i][0], off), min(ranges[i][1], off + ln)
                if s < e:
                    add(pos + s - off, pos + e - off)
                i += 1
        pos += ln
    return out


class RegionStream(object):
    """Stream-like view of a byte range of a volume or a disk (strict reads)."""

    def __init__(self, reader, start: int, size: int, runs=None):
        self._r, self._start, self.size = reader, start, size
        self.initialized = self.allocated = size
        self.flags = set()
        self._runs = runs

    def runs(self) -> list:
        if self._runs is None:
            return [(0, self.size)] if self.size else []
        out = []
        for s, e in self._runs:
            s, e = max(s - self._start, 0), min(e - self._start, self.size)
            if s < e:
                out.append((s, e - s))
        return out

    def read(self, offset: int, length: int) -> bytes:
        n = min(length, self.size - offset)
        if n <= 0:
            return b""
        data = self._r.read(self._start + offset, n)
        if len(data) != n:
            raise ReadFailure("short read at offset %d (%d of %d bytes)" % (self._start + offset, len(data), n))
        return data


class EmptyStream(object):
    size = initialized = allocated = 0
    flags = frozenset(("resident",))

    def runs(self) -> list:
        return []

    def read(self, offset: int, length: int) -> bytes:
        return b""


class GapSource(object):
    """Non-zero content of a volume that holds no filesystem, in 64 KiB pieces, up to a cap."""

    def __init__(self, vol, ranges: list, cap: int):
        self.vol, self.ranges, self.cap = vol, ranges, cap
        self.runs = []              # [volume offset, length, offset in the packed output]
        self.kept = self.scanned = 0
        self.capped = False

    def _pieces(self):
        for s, e in self.ranges:
            pos = s
            while pos < e:
                n = min(MIB, e - pos)
                data = self.vol.read(pos, n)
                if len(data) != n:
                    raise ReadFailure("short read at volume offset %d" % pos)
                self.scanned += n
                if data.count(0) != n:
                    for o in range(0, n, GAP_PIECE):
                        sub = data[o:o + GAP_PIECE]
                        if sub.count(0) == len(sub):
                            continue
                        if self.kept + len(sub) > self.cap:
                            self.capped = True
                            return
                        if self.runs and self.runs[-1][0] + self.runs[-1][1] == pos + o:
                            self.runs[-1][1] += len(sub)
                        else:
                            self.runs.append([pos + o, len(sub), self.kept])
                        self.kept += len(sub)
                        yield pos + o, sub
                pos += n

    def packed(self):
        for _off, data in self._pieces():
            yield data

    def sparse(self):
        pos = 0
        for off, data in self._pieces():
            if off > pos:
                yield off - pos
            yield data
            pos = off + len(data)
        if pos < self.vol.size:
            yield self.vol.size - pos


def stream_pieces(stream, start: int, end: int, use_runs: bool):
    """Content of stream[start:end] as bytes objects; an int stands for that many zero bytes
    (a hole the reader reports through runs())."""
    pos = start
    if use_runs:
        for off, ln in stream.runs():
            a, b = max(off, start), min(off + ln, end)
            if a >= b:
                continue
            if a < pos:
                raise ReadFailure("run list is not ascending at offset %d" % a)
            if a > pos:
                yield a - pos
                pos = a
            while pos < b:
                data = stream.read(pos, min(CHUNK, b - pos))
                if not data or len(data) > b - pos:
                    raise ReadFailure("reader returned %d bytes at offset %d" % (len(data), pos))
                yield data
                pos += len(data)
        if pos < end:
            yield end - pos
        return
    while pos < end:
        data = stream.read(pos, min(CHUNK, end - pos))
        if not data or len(data) > end - pos:
            raise ReadFailure("reader returned %d bytes at offset %d" % (len(data), pos))
        yield data
        pos += len(data)


def hash_pieces(pieces) -> tuple:
    h = hashlib.sha256()
    n = 0
    for p in pieces:
        if isinstance(p, int):
            left = p
            while left > 0:
                k = min(left, MIB)
                h.update(ZEROS[:k])
                left -= k
            n += p
        else:
            h.update(p)
            n += len(p)
    return h.hexdigest(), n


# --------------------------------------------------------------------------- destination files

class _HashingWriter(object):
    def __init__(self, f):
        self.f, self.h, self.n = f, hashlib.sha256(), 0

    def write(self, data) -> int:
        self.f.write(data)
        self.h.update(data)
        self.n += len(data)
        return len(data)

    def flush(self) -> None:
        self.f.flush()


def write_dest(dest: str, mode: int, pieces, gz: bool = False, preserve_holes: bool = False) -> dict:
    """Write `pieces` to a temporary name beside `dest`, then rename. Nothing is left behind
    when reading fails. Reader exceptions pass through unchanged; a destination problem raises
    DestError. -> {stored, sha256, logical, logical_sha256, holes}"""
    d, base = os.path.split(dest)
    tmp = os.path.join(d, ".part-%d-%s" % (os.getpid(), hashlib.sha1(os.fsencode(base)).hexdigest()[:16]))
    done = False
    try:
        try:
            f = os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb")
        except OSError as x:
            raise DestError("cannot create %s: %s" % (tmp, x))
        with f:
            lh = hashlib.sha256()
            logical = holes = 0
            sink = _HashingWriter(f) if gz else None
            out = gzip.GzipFile(filename="", mode="wb", fileobj=sink, compresslevel=6, mtime=0) if gz else f
            pending_hole = False
            it = iter(pieces)
            while True:
                try:
                    p = next(it)
                except StopIteration:
                    break
                try:
                    if isinstance(p, int):
                        holes += p
                        logical += p
                        if preserve_holes and not gz:
                            f.seek(p, 1)
                            pending_hole = True
                            left = p
                            while left > 0:
                                k = min(left, MIB)
                                lh.update(ZEROS[:k])
                                left -= k
                        else:
                            left = p
                            while left > 0:
                                k = min(left, MIB)
                                out.write(ZEROS[:k])
                                lh.update(ZEROS[:k])
                                left -= k
                    else:
                        out.write(p)
                        lh.update(p)
                        logical += len(p)
                        pending_hole = False
                except OSError as x:
                    raise DestError("cannot write %s: %s" % (tmp, x))
            try:
                if gz:
                    out.close()
                    stored, sha = sink.n, sink.h.hexdigest()
                else:
                    if pending_hole:
                        f.truncate(logical)
                    stored, sha = logical, lh.hexdigest()
                f.flush()
                os.fsync(f.fileno())
                os.fchmod(f.fileno(), mode)
            except OSError as x:
                raise DestError("cannot finish %s: %s" % (tmp, x))
        try:
            if os.path.getsize(tmp) != stored:
                raise DestError("%s is %d bytes on disk, %d were written" % (tmp, os.path.getsize(tmp), stored))
            os.replace(tmp, dest)
        except OSError as x:
            raise DestError("cannot place %s: %s" % (dest, x))
        done = True
        return {"stored": stored, "sha256": sha, "logical": logical, "logical_sha256": lh.hexdigest(), "holes": holes}
    finally:
        if not done:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def make_dirs(evidence: str, rel_dir: str, private_from: int = 0) -> None:
    """Create evidence/rel_dir. Every directory created is mode 700: an evidence set is not
    for other accounts on the host, whatever class the files in it have."""
    cur = evidence
    for i, part in enumerate(rel_dir.split("/")):
        cur = os.path.join(cur, part)
        if os.path.isdir(cur):
            continue
        mode = 0o700
        try:
            os.mkdir(cur, mode)
            os.chmod(cur, mode)
        except FileExistsError:
            pass
        except OSError as x:
            raise DestError("cannot create directory %s: %s" % (cur, x))


# --------------------------------------------------------------------------- result lists

class Results(object):
    """What one run adds. Merged into the files on disk by write(): rows of other entries stay,
    rows of entries handled in this run are replaced, a success removes the entry's earlier
    FAILED / SKIPPED rows."""

    LISTS = ("failed", "deleted", "skipped")

    def __init__(self, evidence: str):
        self.evidence = evidence
        self.manifest = {}                      # key -> row
        self.issues = {n: {} for n in self.LISTS}    # (key, src_path) -> row
        self.handled = set()                    # (key, src_path) decided in this run
        self.success = set()                    # keys newly written in this run
        self.hashes = {}                        # (volume, id) -> row
        self.dropped = set()                    # keys whose manifest row goes away (its file was removed)
        self.paths = {"failed": _layout.failed(evidence), "deleted": _layout.deleted(evidence),
                      "skipped": _layout.skipped(evidence)}

    @staticmethod
    def read(path: str) -> list:
        return list(_common.read_tsv(path)) if os.path.isfile(path) else []

    def write(self, manifest_only: bool = False) -> None:
        e = self.evidence
        rows = [r for r in self.read(_layout.manifest(e))
                if manifest_key(r) not in self.manifest and manifest_key(r) not in self.dropped]
        _common.write_tsv(_layout.manifest(e), _layout.MANIFEST_COLUMNS, rows + list(self.manifest.values()))
        if manifest_only:
            return
        for name in self.LISTS:
            keep = []
            for r in self.read(self.paths[name]):
                k = manifest_key(r)
                if (k, r.get("src_path") or "") in self.handled:
                    continue
                if name != "deleted" and k in self.success and (r.get("state") or "live") == "live" \
                        and (k, r.get("src_path") or "") not in self.issues[name]:
                    continue
                keep.append(r)
            _common.write_tsv(self.paths[name], _layout.ISSUE_COLUMNS, keep + list(self.issues[name].values()))
        if self.hashes or not os.path.isfile(_layout.hash_only(e)):
            make_dirs(e, "02_extract")
            old = [r for r in self.read(_layout.hash_only(e)) if (r.get("volume"), r.get("id")) not in self.hashes]
            _common.write_tsv(_layout.hash_only(e), _layout.HASH_ONLY_COLUMNS, old + list(self.hashes.values()))


def load_mappers(manifest_rows) -> dict:
    """DestMapper per (area, volume directory), seeded with every destination already used."""
    mappers = {}
    for r in manifest_rows:
        parts = (r.get("dest") or "").split("/")
        if len(parts) >= 4 and parts[0] == "02_extract":
            mappers.setdefault((parts[1], parts[2]), _common.DestMapper()).seed("/".join(parts[3:]), "\0" + r["dest"])
    return mappers


# --------------------------------------------------------------------------- selection

class Selection(object):
    """Reads the listings and decides, without touching file content, what happens to every match."""

    def __init__(self, evidence: str, case: dict, disks: list, vols: list, prios: set, wcap: int):
        self.evidence, self.case, self.disks, self.vols = evidence, case, disks, vols
        self.prios, self.wcap = prios, wcap
        self.raw_volumes = set()        # volume ids named with --raw-volume
        self.builtin = None             # the built-in unsupported-volume rule
        self.cands = {}
        self.counter = 0
        self.hits = {}                  # rule.order -> matches
        self.warnings = []
        self.alloc_cache = {}
        self.fs_cache = {}
        self.aliases = []               # _match.LinkAlias: directory links a pattern passes through
        self.window_deleted = 0         # deleted entries the window rule considered
        self.logrows = {}               # (volume, name[.lower() on NTFS]) -> (listing row, name): live *.LOG/.LOG1/.LOG2
        self.vol_ci = {}                # volume id -> names compare without case (NTFS)
        self.shadow = []                # class and probe rules (see shadow_rules); never select
        self.probed = []                # names of the role lists evaluated as probes
        self.probe_rows = {}            # rule.order -> live entries matching that probe row
        self.probe_lists = {}           # list name -> live entries matching any of its probe rows
        self.old_manifest = {manifest_key(r): r for r in Results.read(_layout.manifest(evidence))}
        self.old_hashes = {(r.get("volume"), r.get("id")): r for r in Results.read(_layout.hash_only(evidence))}

    # -- filesystem readers (shared with the extraction pass)
    def fs(self, vol):
        hit = self.fs_cache.get(vol.id)
        if hit is None:
            if vol.fstype == "ntfs":
                import _ntfs
                hit = ("ntfs", _ntfs.NTFS(vol))
            elif vol.fstype == "xfs":
                import _xfs
                hit = ("ext", _xfs.XfsFS(vol))
            else:
                import _ext
                hit = ("ext", _ext.ExtFS(vol))
            self.fs_cache[vol.id] = hit
        return hit

    def supported(self) -> list:
        out = []
        for v in self.vols:
            if not v.supported:
                continue
            if not os.path.isfile(_layout.listing_tsv(self.evidence, v.id)):
                _layout.die("no listing for volume %s (%s); run listing.py run first" % (v.id, v.fstype))
            out.append(v)
        return out

    def mount(self, vol) -> str:
        return _layout.mount_of(self.case, vol.id) if vol.fstype in EXT_FS else ""

    def _cand(self, row: dict, vid: str, stream: str, src: str, size) -> Cand:
        rid = row["id"]
        live = row["state"] == "live"
        key = (vid, rid, stream, "" if live else src)
        c = self.cands.get(key)
        if c is None:
            self.counter += 1
            c = Cand(vid, rid, stream, src, self.counter)
            c.seq, c.state, c.type, c.mtime = row.get("seq") or "", row["state"], row["type"], row.get("mtime") or ""
            c.size = to_int(row.get("size")) if size is None else size
            c.flags = frozenset(_match.flags_of(row))
            c.path_ok = (row.get("path_ok") or "1") != "0"
            c.streams = row.get("streams") or ""
            self.cands[key] = c
        return c

    def _note_log(self, vid: str, row: dict, name: str, ci: bool) -> None:
        """Remember a live file named *.LOG, *.LOG1 or *.LOG2: it may be the transaction log of a
        registry hive that gets collected (see _hive_logs)."""
        if row.get("state") != "live" or row.get("type") != "file":
            return
        tail = name[-5:]
        if ci:
            tail = tail.upper()
        if tail.endswith(".LOG") or tail in (".LOG1", ".LOG2"):
            self.vol_ci[vid] = ci
            self.logrows[(vid, name.lower() if ci else name)] = (row, name)

    def _hive_logs(self, c: Cand) -> None:
        """A collected live file takes its live siblings <name>.LOG, <name>.LOG1 and <name>.LOG2 with
        it, in the same class and priority: a registry hive copied from a running machine is only
        consistent together with its transaction logs. Compared without case on NTFS."""
        ci = self.vol_ci.get(c.vol)
        if ci is None:
            return
        for suf in (".LOG", ".LOG1", ".LOG2"):
            want = c.src + suf
            hit = self.logrows.get((c.vol, want.lower() if ci else want))
            if hit is None:
                continue
            row, name = hit
            lc = self._cand(row, c.vol, "", name, None)
            if lc is c or lc.action in ("extract", "recover") or lc.forced or lc.obj is not None:
                continue
            for r in c.rules.values():
                lc.rules.setdefault(r.order, r)
            # same class as the hive, or stricter when a secret row matches the log's own name
            lc.winner, lc.priority, lc.cls, lc.rowtext = c.winner, c.priority, stricter(c.cls, lc.cls), c.rowtext
            lc.action, lc.reason, lc.also_hash, lc.est = "extract", "", None, lc.size
            lc.logof = posixpath.basename(c.src)

    def _hit(self, c: Cand, rule: Rule) -> None:
        if rule.order not in c.rules:
            c.rules[rule.order] = rule
            self.hits[rule.order] = self.hits.get(rule.order, 0) + 1

    def scan_lists(self, rules: list, window) -> None:
        raw = {}
        for r in rules:
            if r.kind == "raw":
                raw.setdefault(r.raw, []).append(r)
        self._find_links(rules)
        for vol in self.supported():
            is_ext = vol.fstype in EXT_FS
            mount = self.mount(vol)
            if is_ext and not mount:
                self.warnings.append("volume %s (%s) has no mount point recorded; its paths are matched as if it "
                                     "were mounted at / (record it with intake.py set --mount %s=/path)"
                                     % (vol.id, vol.fstype, vol.id))
            if is_ext:
                self._journal_warning(vol)
            vm = VolumeMatcher(rules + self.shadow, is_ext, _match.volume_prefix(mount, not is_ext))
            vm.aliases = [al for al in self.aliases
                          if al.ntfs != is_ext and (not al.only_volume or al.only_volume == vol.id)]
            by_id = {}
            if is_ext:
                if raw.get("ext-journal"):
                    try:
                        ino = self.fs(vol)[1].journal_inode()
                    except Exception as x:
                        ino = None
                        self.warnings.append("volume %s: filesystem could not be opened (%s)" % (vol.id, one_line(x)))
                    if ino:
                        by_id[str(ino)] = raw["ext-journal"]
            else:
                if raw.get("mft"):
                    by_id["0"] = raw["mft"]
                if raw.get("logfile"):
                    by_id["2"] = by_id.get("2", []) + raw["logfile"]
            usn = [] if is_ext else raw.get("usnjrnl", [])
            self._scan_volume(vol.id, vm, by_id, usn, window, not is_ext)
        self._unresolved_links()
        self._raw_objects(raw)

    def _journal_warning(self, vol) -> None:
        doc = _common.read_json(_layout.listing_json(self.evidence, vol.id), None) or {}
        if doc.get("needs_recovery"):
            self.warnings.append("volume %s: %s" % (vol.id, JOURNAL_NOTE))

    # -- directory links (symbolic links, junctions) that a pattern passes through
    def _find_links(self, rules: list) -> None:
        """Fill self.aliases. Only links that are (an ancestor of) the wildcard-free directory
        of some file or hash row are read; one level, no chains."""
        exact, lower = {}, {}
        for r in rules:
            if r.kind not in ("file", "hash"):
                continue
            lit = _match.literal_dir(r.pattern)
            while lit and lit != "/":
                (lower if r.ci else exact).setdefault(lit.lower() if r.ci else lit, []).append(r)
                lit = lit.rsplit("/", 1)[0]
        if not exact and not lower:
            return
        for vol in self.supported():
            is_ext = vol.fstype in EXT_FS
            prefix = _match.volume_prefix(self.mount(vol), not is_ext)
            for row in _common.read_tsv(_layout.listing_tsv(self.evidence, vol.id)):
                if row.get("state") != "live":
                    continue
                if is_ext:
                    if row.get("type") != "link":
                        continue
                else:
                    f = row.get("flags") or ""
                    if row.get("type") != "dir" or "reparse:a00000" not in f or \
                            not any(t in f for t in NTFS_DIR_LINK_TAGS):
                        continue
                eff = prefix + (row.get("path") or "")
                through = list(lower.get(eff.lower(), []))
                if is_ext:
                    through += exact.get(eff, [])
                if not through:
                    continue
                al = _match.LinkAlias(eff, "", vol.id, row.get("id") or "", row.get("path") or "", not is_ext)
                al.rules, al.row = through, row
                try:
                    self._link_target(vol, al)
                except Exception as x:
                    al.detail = "target-unreadable:%s" % one_line(x, 120)
                self.aliases.append(al)

    def _link_target(self, vol, al) -> None:
        kind, fs = self.fs(vol)
        if kind == "ext":
            st = fs.open(int(al.id))
            text = st.read(0, min(st.size, 4096)).decode("utf-8", "surrogateescape")
            if not text:
                al.detail = "target-empty"
                return
            full = text if text.startswith("/") else posixpath.join(posixpath.dirname(al.link), text)
            al.target = posixpath.normpath(full)
            return
        data = fs.raw_attr(int(al.id), 0xC0)
        buf = data.read(0, min(data.size, 16384))
        tag = struct.unpack_from("<I", buf, 0)[0]
        base = 20 if tag == 0xA000000C else 16
        sub_off, sub_len = struct.unpack_from("<HH", buf, 8)
        relative = tag == 0xA000000C and bool(struct.unpack_from("<I", buf, 16)[0] & 1)
        name = buf[base + sub_off:base + sub_off + sub_len].decode("utf-16-le", "replace").replace("\\", "/")
        if relative:
            al.target = posixpath.normpath(posixpath.join(posixpath.dirname(al.link), name))
            al.only_volume = vol.id
            return
        if name.startswith("/??/"):
            name = name[4:]
        m = re.match(r"^([A-Za-z]):(/.*)?$", name)
        if m is None:
            al.detail = "target-is-not-a-drive-path:%s" % one_line(name, 120)
            return
        al.target = posixpath.normpath(m.group(2) or "/")
        al.detail = "drive-%s:not-tied-to-a-volume:matched-on-every-NTFS-volume" % m.group(1).upper()

    def _unresolved_links(self) -> None:
        """A link whose target was not found in any listed volume: one SKIPPED row instead of a
        silent 'absent' for the rows that pass through it."""
        for al in self.aliases:
            if al.target and al.seen:
                self.warnings.append("link %s on volume %s points to %s: rows %s were also matched under the target%s"
                                     % (al.link, al.volume, al.target, ",".join(sorted(set(r.row for r in al.rules))),
                                        (" (" + al.detail + ")") if al.detail else ""))
                continue
            row = al.row
            self.counter += 1
            c = Cand(al.volume, al.id, "", al.path, self.counter)
            c.seq, c.state, c.type = row.get("seq") or "", "live", row.get("type") or "link"
            c.size, c.mtime = to_int(row.get("size")), row.get("mtime") or ""
            c.forced = "pattern-through-link:%s->%s:%s" % (
                al.link, al.target or "?", al.detail or "nothing-found-under-the-target-in-any-listed-volume")
            for r in al.rules:
                c.rules.setdefault(r.order, r)
            self.cands[(al.volume, al.id, "", "<link>" + al.path)] = c
            self.warnings.append("link %s on volume %s -> %s: %s; rows %s cannot be followed (SKIPPED.tsv)"
                                 % (al.link, al.volume, al.target or "?", al.detail or "target not found in any listed volume",
                                    ",".join(sorted(set(r.row for r in al.rules)))))

    def _scan_volume(self, vid: str, vm: VolumeMatcher, by_id: dict, usn: list, window, ci: bool = False) -> None:
        tick = _common.Ticker("select %s" % vid)
        n = 0
        for row in _common.read_tsv(_layout.listing_tsv(self.evidence, vid)):
            n += 1
            if n % 20000 == 0:
                tick.tick(n, "listing rows")
            flags = row.get("flags") or ""
            if "extension" in flags and "extension" in _match.flags_of(row):
                continue
            typ = row.get("type")
            live = row.get("state") == "live"
            names, phits, shits = vm.entry(row)
            if live and typ == "file" and names:
                self._note_log(vid, row, names[0], ci)
            probed = None
            for r, i in phits:
                if r.shadow:
                    if r.shadow == "class":
                        c = self._cand(row, vid, "", names[i], None)
                        c.guard = stricter(c.guard, _match.SECRET_CLASS[r.secret])
                    elif live and typ == "file" and (ci or not r.ci):
                        # a probe row: counted, nothing else. Rows of a Windows role list are
                        # counted on NTFS volumes only.
                        self.probe_rows[r.order] = self.probe_rows.get(r.order, 0) + 1
                        if probed is None:
                            probed = {r.list}
                            self.probe_lists[r.list] = self.probe_lists.get(r.list, 0) + 1
                        elif r.list not in probed:
                            probed.add(r.list)
                            self.probe_lists[r.list] = self.probe_lists.get(r.list, 0) + 1
                    continue
                self._hit(self._cand(row, vid, "", names[i], None), r)
            for r, i, sname, ssize in shits:
                if r.shadow:
                    c = self._cand(row, vid, sname, names[i], ssize)
                    c.guard = stricter(c.guard, _match.SECRET_CLASS[r.secret])
                    continue
                self._hit(self._cand(row, vid, sname, names[i], ssize), r)
            if vm.aliases:
                for r, i, al in vm.entry_via_links(row):
                    if r.shadow:
                        if r.shadow == "class":
                            c = self._cand(row, vid, "", names[i], None)
                            c.guard = stricter(c.guard, _match.SECRET_CLASS[r.secret])
                        continue
                    c = self._cand(row, vid, "", names[i], None)
                    if r.order not in c.rules:
                        if not c.rules:
                            c.via = al.link
                        self._hit(c, r)
            if live and by_id and row.get("id") in by_id:
                c = self._cand(row, vid, "", names[0], None)
                for r in by_id[row["id"]]:
                    self._hit(c, r)
            if live and usn and row.get("streams") and _match._USN_RE.match(names[0]):
                for sname, ssize in _match.parse_streams(row["streams"]):
                    if sname == "$J":
                        c = self._cand(row, vid, "$J", names[0], ssize)
                        for r in usn:
                            self._hit(c, r)
            if window is not None and typ == "file":
                if live:
                    if _match.times_in_window(row, window[0], window[1])[0]:
                        self._cand(row, vid, "", names[0], None).window = True
                elif self._deleted_in_window(row, window):
                    self.window_deleted += 1
                    self._cand(row, vid, "", names[0], None).window = True

    @staticmethod
    def _deleted_in_window(row: dict, window) -> bool:
        """A deleted entry counts for the window rule when one of its own change, creation or
        deletion times is inside the window. An ext entry whose inode has been reused carries
        the times of the new owner, and a stale copy of a live entry is the live entry: neither
        counts."""
        f = row.get("flags") or ""
        if "inode_reused" in f or "dup_of_live" in f:
            return False
        if _match.times_in_window(row, window[0], window[1])[0]:
            return True
        d = row.get("dtime")
        if d:
            t = _match.parse_time(d)
            return t is not None and window[0] <= t <= window[1]
        return False

    def _object(self, vid: str, name: str, size: int, rules: list, obj: dict) -> None:
        self.counter += 1
        c = Cand(vid, "", "", "<raw:%s>" % name, self.counter)
        c.state, c.type, c.size, c.obj = "", "raw", size, obj
        self.cands[c.key] = c
        for r in rules:
            self._hit(c, r)

    def _whole_volumes(self) -> None:
        """Built-in rule: every volume this skill cannot list is saved whole."""
        dicts = [v.to_dict() for v in self.vols]
        by_id = {v.id: v for v in self.vols}
        for vid in sorted(self.raw_volumes):
            v = by_id.get(vid)
            if v is None:
                _layout.die("--raw-volume names volume %r; known volumes: %s" % (vid, ", ".join(sorted(by_id))))
            if v.fstype in _match.ENCRYPTED_FS:
                _layout.die("volume %s is encrypted (%s): a copy of the ciphertext is not a collection of the "
                            "evidence in it, so it is not made and the image stays blocked from deletion. "
                            "Get the key or keep the image." % (vid, v.fstype), 1)
            if not _match.raw_copy_candidate(v.to_dict(), dicts):
                _layout.die("volume %s (%s, %s) is not collected with --raw-volume: it is %s" % (
                    vid, v.kind, v.fstype,
                    "readable (use --lists)" if v.supported else "covered by other rows (gap, swap-volume) or volumes"))
        for v, d in zip(self.vols, dicts):
            if v.fstype in _match.ENCRYPTED_FS:
                self.warnings.append("volume %s is encrypted (%s): nothing in it can be collected and no raw "
                                     "copy is made; the image cannot pass the deletion gate" % (v.id, v.fstype))
                continue
            if not _match.raw_copy_candidate(d, dicts):
                continue
            ranges = volume_alloc_ranges(v, self.disks, self.alloc_cache)
            held = sum(e - s for s, e in ranges)
            over = held > _match.UNSUPPORTED_AUTO_LIMIT and v.id not in self.raw_volumes
            if over:
                self.warnings.append("volume %s (%s, %d bytes, %d held by the disk container) is not readable by "
                                     "this skill and is above the automatic limit of %d bytes: it is NOT collected. "
                                     "Collect it whole with --raw-volume %s, or the image cannot pass the gate."
                                     % (v.id, v.fstype, v.size, held, _match.UNSUPPORTED_AUTO_LIMIT, v.id))
            self._object(v.id, "whole-volume", v.size, [self.builtin],
                         {"kind": "volume", "vol": v, "size": v.size, "ranges": ranges, "name": "volume.bin",
                          "est": held, "over": over, "held": held})

    def _raw_objects(self, raw: dict) -> None:
        if self.builtin is not None:
            self._whole_volumes()
        if raw.get("boot"):
            for n, disk in enumerate(self.disks, 1):
                size = min(disk.size, DISK_BOOT_BYTES)
                self._object("d%d" % n, "disk-first-1MiB", size, raw["boot"],
                             {"kind": "disk", "disk": disk, "size": size, "name": "disk-first-1MiB.bin"})
            for v in self.vols:
                if v.kind == "gap" or not v.size:
                    continue
                size = min(v.size, VOLUME_BOOT_BYTES if v.supported else HEADER_BYTES)
                self._object(v.id, "boot-region", size, raw["boot"],
                             {"kind": "region", "vol": v, "size": size, "name": "boot-region.bin"})
        for v in self.vols:
            if v.fstype == "xfs" and v.supported and raw.get("xfs-log"):
                try:
                    rng = self.fs(v)[1].log_range()
                except Exception as x:
                    rng = None
                    self.warnings.append("volume %s: filesystem could not be opened (%s)" % (v.id, one_line(x)))
                if rng:
                    self._object(v.id, "xfs-log", rng[1], raw["xfs-log"],
                                 {"kind": "region", "vol": v, "offset": rng[0], "size": rng[1], "name": "xfs-log.bin"})
            if v.fstype == "swap" and raw.get("swap-volume"):
                ranges = volume_alloc_ranges(v, self.disks, self.alloc_cache)
                self._object(v.id, "swap-volume", v.size, raw["swap-volume"],
                             {"kind": "swap", "vol": v, "size": v.size, "ranges": ranges, "name": "swap.bin",
                              "est": sum(e - s for s, e in ranges)})
            if v.kind == "gap" and raw.get("gap"):
                ranges = volume_alloc_ranges(v, self.disks, self.alloc_cache)
                self._object(v.id, "gap", 0, raw["gap"],
                             {"kind": "gap", "vol": v, "size": v.size, "ranges": ranges, "name": "gap.bin",
                              "est": sum(e - s for s, e in ranges)})

    def scan_manual(self, lines: list, rule: Rule) -> list:
        """lines: [(volume id, glob)]. -> lines that matched nothing."""
        by_vol = {}
        vols = {v.id: v for v in self.vols}
        for vid, pat in lines:
            v = vols.get(vid)
            if v is None:
                _layout.die("paths file names volume %r; known volumes: %s" % (vid, ", ".join(sorted(vols))))
            if not v.supported:
                _layout.die("volume %s (%s) is not a filesystem this skill can read" % (vid, v.fstype))
            ci = v.fstype == "ntfs"
            try:
                rx = _common.compile_glob(pat, ci)
            except (ValueError, re.error) as x:
                _layout.die("bad pattern %r: %s" % (pat, x))
            by_vol.setdefault(vid, []).append([pat, rx, ci and ":" in pat[1:], 0, 0])
        for v in self.supported():
            pats = by_vol.get(v.id)
            if not pats:
                continue
            combined = re.compile("|".join("(?:%s)" % p[1].pattern for p in pats if not p[2]) or r"(?!)",
                                  re.S | (re.I if v.fstype == "ntfs" else 0))
            spats = [p for p in pats if p[2]]
            is_ext = v.fstype in EXT_FS
            guard = VolumeMatcher(self.shadow, is_ext, _match.volume_prefix(self.mount(v), not is_ext)) \
                if self.shadow else None
            for row in _common.read_tsv(_layout.listing_tsv(self.evidence, v.id)):
                flags = row.get("flags") or ""
                if "extension" in flags and "extension" in _match.flags_of(row):
                    continue
                names = _match.names_of(row)
                before = self.counter
                if names:
                    self._note_log(v.id, row, names[0], v.fstype == "ntfs")
                for name in names:
                    if combined.match(name) is not None:
                        for p in pats:
                            if not p[2] and p[1].match(name) is not None:
                                if row.get("type") in ("file", "link"):
                                    p[3] += 1
                                else:
                                    p[4] += 1
                        if row.get("type") in ("file", "link"):
                            self._hit(self._cand(row, v.id, "", name, None), rule)
                        break
                if spats and row.get("streams"):
                    for sname, ssize in _match.parse_streams(row["streams"]):
                        for name in names:
                            hit = [p for p in spats if p[1].match("%s:%s" % (name, sname)) is not None]
                            if hit:
                                for p in hit:
                                    p[3] += 1
                                self._hit(self._cand(row, v.id, sname, name, ssize), rule)
                                break
                if guard is not None and self.counter != before:
                    # a secret row of an applied list decides the class of what the line selects
                    _n, ph, sh = guard.entry(row)
                    live = row.get("state") == "live"
                    for r, i in ph:
                        c = self.cands.get((v.id, row["id"], "", "" if live else names[i]))
                        if c is not None:
                            c.guard = stricter(c.guard, _match.SECRET_CLASS[r.secret])
                    for r, i, sname, _s in sh:
                        c = self.cands.get((v.id, row["id"], sname, "" if live else names[i]))
                        if c is not None:
                            c.guard = stricter(c.guard, _match.SECRET_CLASS[r.secret])
        absent = []
        for vid, pat in lines:
            for p in by_vol.get(vid, []):
                if p[0] == pat and p[3] == 0:
                    absent.append((vid, pat, "matches only directories; name the files, e.g. %s/**" % pat.rstrip("/")
                                   if p[4] else "matches nothing in the listing"))
                    break
        return absent

    # -- decisions
    def decide(self, window_rule: Rule) -> list:
        prios = self.prios
        order = lambda r: (RANK[r.priority], r.order)
        for c in list(self.cands.values()):
            if c.parent is not None:
                continue                # a named stream already decided together with its file
            rules = sorted(c.rules.values(), key=lambda r: r.order)
            if c.forced:
                w = min(rules, key=order)
                c.winner, c.priority, c.action, c.reason = w, w.priority, "skip", c.forced
                c.rowtext = ",".join([w.row] + [r.row for r in rules if r is not w])
                continue
            # Destination class. It does not depend on what selects the entry (a list row, the
            # window rule, a hive-log sibling, a paths-file line): the strictest of
            #   1. every file / stream row that matches the entry, of every priority, requested or
            #      not, in the lists of this run (quarantine > restricted > files);
            #   2. c.guard: the same for the lists earlier runs applied (class-only shadow rules);
            #   3. --class of a paths-file run (it can raise the class, never lower it);
            #   4. at extraction time, the class the entry already has in MANIFEST.tsv
            #      (Extractor._target: a re-run never moves anything to a less restrictive class).
            copy = [r for r in rules if r.kind != "hash"]
            secrets = set(r.secret for r in copy)
            c.cls = stricter("quarantine" if "quarantine" in secrets else ("restricted" if "yes" in secrets else "files"),
                             c.guard)
            req_copy = [r for r in copy if r.priority in prios]
            req_hash = [r for r in rules if r.kind == "hash" and r.priority in prios]
            accept = [r for r in req_copy if r.priority == "P0" or r.max_size is None or c.size <= r.max_size]
            best_hash = min(req_hash, key=order) if req_hash else None
            if accept:
                w = min(accept, key=order)
                c.action, c.also_hash = "extract", best_hash
            elif c.window:
                w = window_rule
                if c.size <= self.wcap:
                    c.action, c.also_hash = "extract", best_hash
                else:
                    c.action, c.reason = "hash", "window-over-cap"
            elif req_copy:
                w = min(req_copy, key=order)
                c.action, c.reason = ("hash" if best_hash else "skip"), "over-max-size:%d" % w.max_size
            elif best_hash is not None:
                w = best_hash
                c.action = "hash"
            elif rules:
                w = min(rules, key=order)
                c.action, c.reason = "skip", "priority-not-requested:%s" % w.priority
            else:               # nothing matched
                continue
            c.winner, c.priority = w, w.priority
            names = [w.row] + [r.row for r in rules if r is not w]
            if c.window and w is not window_rule:
                names.append(window_rule.row)
            c.rowtext = ",".join(names)
            if c.obj is not None:
                c.est = c.obj.get("est", c.size)
                if c.obj.get("over"):
                    c.action = "skip"
                    c.reason = "unsupported-volume-over-auto-limit:%d-bytes-held:use---raw-volume-%s" % (
                        c.obj["held"], c.vol)
            elif c.action == "extract":
                c.est = min(c.size, w.tail) if w.tail else c.size
            if c.state == "deleted":
                if c.action == "extract":
                    if not c.path_ok or "inode_reused" in c.flags:
                        c.action, c.reason = "deleted", "not-attempted:path-or-inode-not-trustworthy"
                    elif "dup_of_live" in c.flags:
                        c.action, c.reason = "deleted", "not-attempted:stale-copy-of-a-live-entry"
                    elif c.size <= 0:
                        c.action, c.reason = "deleted", "not-attempted:no-data-left(size-0)"
                    else:
                        c.action = "recover"
                elif c.action == "hash":
                    c.action, c.reason = "deleted", "not-attempted:" + (c.reason or "hash-row")
                else:
                    c.action, c.reason = "deleted", "not-attempted:" + c.reason
            if c.action == "extract" and c.live and c.stream == "" and c.streams and c.obj is None:
                self._named_streams(c)
        self._one_copy_per_deleted_record()
        if self.logrows:
            for c in [c for c in self.cands.values()
                      if c.action == "extract" and c.state == "live" and c.stream == "" and c.obj is None
                      and not c.logof]:
                self._hive_logs(c)
        tasks = [c for c in self.cands.values() if c.action]
        tasks.sort(key=lambda c: c.n)
        return tasks

    def _one_copy_per_deleted_record(self) -> None:
        """Several deleted directory entries can name one record / inode. The data is the same
        and MANIFEST.tsv holds one row per (volume, id, stream), so it is read back once: under
        the name the manifest already has, else the first name in the listing. The other names
        go to DELETED.tsv with reason same-inode-as:<that name>."""
        groups = {}
        for c in self.cands.values():
            if c.action == "recover" and c.state == "deleted":
                groups.setdefault(c.key, []).append(c)
        for key, cs in groups.items():
            if len(cs) < 2:
                continue
            cs.sort(key=lambda c: c.n)
            old = self.old_manifest.get(key)
            keep = cs[0]
            if old is not None:
                keep = next((c for c in cs if c.src == (old.get("src_path") or "")), keep)
            for c in cs:
                if c is not keep:
                    c.action, c.reason, c.est = "deleted", "same-inode-as:" + keep.src, None

    def _named_streams(self, c: Cand) -> None:
        """Every named $DATA stream of a file that is being collected is collected with it
        (Zone.Identifier and the like), up to ADS_MAX bytes; a larger one goes to SKIPPED.tsv."""
        for sname, ssize in _match.parse_streams(c.streams):
            if sname in ADS_SKIP or sname.startswith("$"):
                continue
            key = (c.vol, c.id, sname, "")
            sc = self.cands.get(key)
            if sc is not None and (sc.rules or sc.action or sc.forced):
                continue            # a stream row or a paths-file line decides for it
            if sc is None:          # else: only a class-only rule matched the stream; it sets the class
                self.counter += 1
                sc = Cand(c.vol, c.id, sname, c.src, self.counter)
            sc.seq, sc.state, sc.type, sc.mtime, sc.size = c.seq, c.state, c.type, c.mtime, ssize
            sc.flags, sc.path_ok, sc.cls = frozenset(), True, stricter(c.cls, sc.guard)
            sc.rules, sc.winner, sc.priority, sc.parent = dict(c.rules), c.winner, c.priority, c
            sc.rowtext = c.rowtext
            if ssize <= ADS_MAX:
                sc.action, sc.est = "extract", ssize
            else:
                sc.action, sc.reason = "skip", "named-stream-over-%d-bytes" % ADS_MAX
            self.cands[key] = sc

    def present(self, c: Cand) -> bool:
        """The entry already has a manifest row whose destination file has the recorded size."""
        old = self.old_manifest.get(c.key)
        if old is None:
            return False
        try:
            full = _common.safe_join(self.evidence, old.get("dest") or "")
            return os.path.isfile(full) and not os.path.islink(full) and \
                os.path.getsize(full) == to_int(old.get("bytes_written"), -1)
        except (ValueError, OSError):
            return False

    def apply_budget(self, tasks: list, force: bool) -> dict:
        budget = to_int(self.case.get("budget_bytes"))
        used = sum(to_int(r.get("bytes_written")) for r in self.old_manifest.values())
        info = {"budget": budget, "already": used, "p0": 0, "other": 0, "cut": 0, "cut_bytes": 0}
        todo = [c for c in tasks if c.action in ("extract", "recover")]
        todo.sort(key=lambda c: (RANK.get(c.priority, 3), c.winner.order, c.n))
        cut = False
        for c in todo:
            if not force and self.present(c):
                continue
            est = c.est or 0
            if c.priority == "P0":
                used += est
                info["p0"] += est
                continue
            if budget and (cut or used + est > budget):
                cut = True
                info["cut"] += 1
                info["cut_bytes"] += est
                if c.state == "deleted":
                    c.action, c.reason = "deleted", "not-attempted:budget"
                else:
                    c.action, c.reason = ("hash" if c.also_hash is not None else "skip"), "budget"
                continue
            used += est
            info["other"] += est
        info["total"] = used
        return info


# --------------------------------------------------------------------------- extraction

class Extractor(object):
    def __init__(self, sel: Selection, force: bool):
        self.sel, self.e, self.force = sel, sel.evidence, force
        self.res = Results(self.e)
        self.mappers = load_mappers(sel.old_manifest.values())
        self.volmap = {v.id: v for v in sel.vols}
        self.stats = {"extracted": 0, "bytes": 0, "present": 0, "hashed": 0, "hash_present": 0, "failed": 0,
                      "deleted": 0, "recovered": 0, "skipped": 0, "reclassified": 0, "removed": 0}
        self.referenced = None          # destinations named by a manifest row (built when first needed)

    # -- bookkeeping
    def _issue(self, name: str, c: Cand, reason: str) -> None:
        row = {"volume": c.vol, "mount": self._mount(c), "id": c.id, "seq": c.seq, "stream": c.stream,
               "src_path": c.src, "state": c.state, "size_listing": c.size if c.obj is None else "",
               "row": c.rowtext, "priority": c.priority, "reason": one_line(reason)}
        if name == "deleted" and c.window and not reason.startswith("window:"):
            # the window rule looked at this deleted entry: say so, whatever else matched it
            row["reason"] = one_line("window:" + reason)
        self.res.issues[name][(c.key, c.src)] = row
        self.res.handled.add((c.key, c.src))
        self.stats[name] += 1

    def _mount(self, c: Cand) -> str:
        v = self.volmap.get(c.vol)
        return self.sel.mount(v) if v is not None else ""

    def _fail(self, c: Cand, reason: str) -> None:
        if c.state == "deleted":
            self._issue("deleted", c, "recovery-failed:" + reason)
        else:
            self._issue("failed", c, reason)

    # -- checks before reading
    def _verify(self, kind: str, fs, c: Cand) -> None:
        rid = int(c.id)
        if kind == "ntfs":
            rec, _ok = fs._record(rid)
            if rec is None:
                raise Changed("record %d is not a FILE record any more" % rid)
            seq = struct.unpack_from("<H", rec, 0x10)[0]
            in_use = bool(struct.unpack_from("<H", rec, 0x16)[0] & 1)
            if c.seq != "" and to_int(c.seq, -1) != seq:
                raise Changed("record %d has sequence number %d, the listing says %s" % (rid, seq, c.seq))
            if in_use != (c.state == "live"):
                raise Changed("record %d is %s, the listing says %s" % (rid, "in use" if in_use else "not in use", c.state))
            return
        ino = fs.inode(rid)
        if not ino.readable:
            raise Changed("inode %d cannot be read" % rid)
        if ino.type != c.type:
            raise Changed("inode %d is a %s, the listing says %s" % (rid, ino.type, c.type))
        if ino.size != c.size:
            raise Changed("inode %d is %d bytes, the listing says %d" % (rid, ino.size, c.size))
        if c.state == "deleted" and ino.in_use:
            raise Changed("inode %d is in use again" % rid)

    def _open(self, c: Cand) -> tuple:
        """-> (stream, notes, wof_size or None)"""
        vol = self.volmap[c.vol]
        kind, fs = self.sel.fs(vol)
        self._verify(kind, fs, c)
        notes = []
        if kind == "ext":
            s = fs.open(int(c.id))
            if c.type == "link":
                notes.append("symlink-target")
            return s, notes, None
        import _ntfs
        try:
            s = fs.open(int(c.id), c.stream)
        except _ntfs.NTFSError as x:
            if c.stream == "" and c.size == 0 and "no such attribute" in str(x) and "incomplete" not in str(x):
                return EmptyStream(), ["no-data-attribute"], None
            raise
        if c.stream == "" and ("wof" in s.flags or "wof" in c.flags):
            try:
                w = fs.open(int(c.id), "WofCompressedData")
            except _ntfs.NTFSError as x:
                raise ReadFailure("wof-unreadable:%s" % one_line(x))
            return w, ["wof:WofCompressedData-stream-saved:logical-size=%d" % s.size], w.size
        if c.stream == "" and "content-elsewhere" in s.flags:
            raise ContentElsewhere("reparse:%08x:content-is-not-in-the-file(%d-bytes-logical):"
                                   "deduplicated-or-placeholder" % (s.reparse_tag, s.size))
        if s.size != c.size:
            raise Changed("stream is %d bytes, the listing says %d" % (s.size, c.size))
        if c.state == "deleted" and "incomplete" in s.flags:
            raise NotRecoverable("not-recoverable:data-runs-incomplete")
        if "compressed" in s.flags:
            notes.append("compressed:lznt1")
        return s, notes, None

    def _dest(self, c: Cand, area: str, mclass: str, gz: bool) -> str:
        old = self.sel.old_manifest.get(c.key)
        voldir = _common.volume_dirname(c.vol)
        prefix = "02_extract/%s/%s/" % (area, voldir)
        if old is not None and (old.get("dest") or "").startswith(prefix) and old.get("class") == mclass \
                and (old["dest"].endswith(".gz") or old["dest"].endswith(".gz.quarantine")) == gz:
            return old["dest"]
        if c.obj is not None:
            name = "/" + c.obj["name"]
        elif area == "raw":
            name = "/" + RAW_NAMES[c.winner.raw]
        else:
            name = c.src + (":" + c.stream if c.stream else "")
            if c.state == "deleted":
                name += ".deleted-%s" % c.id
        name += (".gz" if gz else "") + (".quarantine" if mclass == "quarantine" else "")
        mapper = self.mappers.setdefault((area, voldir), _common.DestMapper())
        return prefix + mapper.dest(name, c.id or "x")

    # -- class, and keeping "one file on disk <=> one manifest row"
    def _target(self, c: Cand) -> tuple:
        """-> (area directory, manifest class, gzip) for the entry. The class is the one decide()
        chose, or the one the entry already has in MANIFEST.tsv when that is stricter: a re-run
        never moves anything to a less restrictive class."""
        w = c.winner
        cls = c.cls
        old = self.sel.old_manifest.get(c.key)
        if old is not None:
            cls = stricter(cls, old.get("class") or "files")
        raw_area = c.obj is not None or bool(w.raw and w.raw != "vss-store")
        if raw_area:
            return "raw", ("raw" if cls == "files" else "restricted"), w.gzip
        return cls, cls, w.gzip

    def _unlink(self, rel: str) -> None:
        """Remove a destination file and its runs sidecar; a missing file is not an error."""
        for suffix in ("", ".runs.tsv"):
            try:
                os.unlink(_common.safe_join(self.e, rel + suffix))
            except (OSError, ValueError):
                pass

    def _withdraw(self, c: Cand, dest_rel: str) -> None:
        """A destination was written and the entry then failed: the file must not stay without a
        manifest row. When it replaced the file of an existing row, that row goes too."""
        self._unlink(dest_rel)
        old = self.sel.old_manifest.get(c.key)
        if old is not None and old.get("dest") == dest_rel:
            self.res.dropped.add(c.key)

    def _reclass(self, c: Cand) -> bool:
        """The entry is already in the evidence set. When its class is now stricter (a secret row
        was added to a list, or a secret row matches a file the window rule collected), the file
        is moved to the directory of the new class and its manifest row is rewritten: same bytes,
        same hash, new class and dest, note reclassified:<old>-to-<new>. Never two copies; the
        row never names a missing file (a run killed between the move and the manifest write
        leaves the old row, and the next run extracts the entry again over the moved file).
        -> False when the stored form differs as well (gzip): the caller extracts again."""
        old = self.sel.old_manifest[c.key]
        area, mclass, gz = self._target(c)
        if (old.get("class") or "") == mclass:
            return True
        odest = old.get("dest") or ""
        if (odest.endswith(".gz") or odest.endswith(".gz.quarantine")) != gz:
            return False
        if odest.startswith("02_extract/raw/") and area == "raw":
            dest_rel = odest                    # raw objects keep their place; only the class changes
        else:
            dest_rel = self._dest(c, area, mclass, gz)
            try:
                make_dirs(self.e, dest_rel.rsplit("/", 1)[0])
                src, dst = _common.safe_join(self.e, odest), _common.safe_join(self.e, dest_rel)
                os.replace(src, dst)
                os.chmod(dst, 0o600)
                if os.path.isfile(src + ".runs.tsv"):
                    os.replace(src + ".runs.tsv", dst + ".runs.tsv")
            except (OSError, ValueError) as x:
                raise DestError("cannot move %s to %s: %s" % (odest, dest_rel, x))
        row = dict(old)
        note = [n for n in (old.get("note") or "").split(";") if n and not n.startswith("reclassified:")]
        note.append("reclassified:%s-to-%s" % (old.get("class") or "files", mclass))
        row.update({"class": mclass, "dest": dest_rel, "row": c.rowtext, "priority": c.priority, "note": ";".join(note)})
        self.res.manifest[c.key] = row
        self.res.handled.add((c.key, c.src))
        self.res.success.add(c.key)
        self.stats["reclassified"] += 1
        return True

    def _same_record(self, c: Cand) -> None:
        """Another deleted name of a record that is read back under one name (reason
        same-inode-as:...). A copy an earlier version wrote under this name has no manifest row:
        it is removed."""
        if self.referenced is None:
            self.referenced = set(r.get("dest") or "" for r in self.sel.old_manifest.values())
            self.referenced.update(r.get("dest") or "" for r in self.res.manifest.values())
        voldir = _common.volume_dirname(c.vol)
        name = c.src + (":" + c.stream if c.stream else "") + ".deleted-%s" % c.id
        for cls in ("files", "restricted", "quarantine"):
            for gz in ("", ".gz"):
                rel = "02_extract/%s/%s/%s" % (cls, voldir, _common.DestMapper().dest(
                    name + gz + (".quarantine" if cls == "quarantine" else ""), c.id or "x"))
                if rel in self.referenced:
                    continue
                try:
                    full = _common.safe_join(self.e, rel)
                except ValueError:
                    continue
                if os.path.isfile(full) and not os.path.islink(full):
                    self._unlink(rel)
                    self.stats["removed"] += 1

    # -- one entry
    def extract(self, c: Cand) -> None:
        if not self.force and self.sel.present(c) and self._reclass(c):
            self.stats["present"] += 1
            if c.state == "deleted" and c.window:
                self._issue("deleted", c, "window:recovered:unverified:see-MANIFEST")
            return
        w = c.winner
        written = None                  # destination written by this call, until its manifest row exists
        try:
            source = None
            if c.obj is None:
                stream, notes, wof_size = self._open(c)
            else:
                notes, wof_size = [], None
                o = c.obj
                if o["kind"] == "disk":
                    stream = RegionStream(o["disk"], 0, o["size"])
                elif o["kind"] == "region":
                    stream = RegionStream(o["vol"], o.get("offset", 0), o["size"])
                elif o["kind"] in ("swap", "volume"):
                    stream = RegionStream(o["vol"], 0, o["size"], runs=o["ranges"])
                    stream.flags.add("sparse")
                    if o["kind"] == "volume":
                        notes.append("whole-volume:%s" % (o["vol"].fstype or "unknown"))
                else:
                    source = GapSource(o["vol"], o["ranges"], w.max_size or DEFAULT_GAP_CAP)
                    stream = None
            area, mclass, gz = self._target(c)
            dest_rel = self._dest(c, area, mclass, gz)
            dest = _common.safe_join(self.e, dest_rel)
            make_dirs(self.e, dest_rel.rsplit("/", 1)[0])
            mode = 0o600                # every class: an evidence set is private to its owner
            runs_rows = None
            if source is not None:
                packed = gz or not w.sparse
                out = write_dest(dest, mode, source.packed() if packed else source.sparse(), gz, not packed)
                written = dest_rel
                notes.append("gap:nonzero-content-only:%d-ranges:%d-of-%d-bytes" % (
                    len(source.runs), source.kept, c.obj["size"]))
                if not packed and out["holes"]:
                    notes.append("sparse:holes-preserved")
                runs_rows = [(a, n, fo if packed else a) for a, n, fo in source.runs]
                if source.capped:
                    notes.append("capped:%d" % source.cap)
            else:
                total = stream.size
                start = 0
                if w.tail and total > w.tail:
                    start = total - w.tail
                    notes.append("tail:%d" % w.tail)
                flags = set(stream.flags)
                use_runs = ("sparse" in flags or w.sparse) and "resident" not in flags
                out = write_dest(dest, mode, stream_pieces(stream, start, total, use_runs), gz, use_runs and not gz)
                written = dest_rel
                if out["logical"] != total - start:
                    raise ReadFailure("read %d bytes, expected %d" % (out["logical"], total - start))
                if out["holes"] and not gz:
                    notes.append("sparse:holes-preserved")
                if stream.initialized < total:
                    notes.append("initialized:%d" % stream.initialized)
                if "encrypted" in flags:
                    notes.append("raw-encrypted")
                if "tail-unit-raw-unpadded" in stream.flags:
                    notes.append("compressed:tail-unit-stored-raw-without-sparse-padding")
                if c.obj is not None:
                    notes.append("raw-region:offset=0:length=%d" % total)
                if w.raw == "usnjrnl" or (c.obj is not None and c.obj["kind"] in ("swap", "volume")):
                    runs_rows = [(a, n, a) for a, n in stream.runs()]
            if gz:
                notes.append("gzip:%s:%d" % (out["logical_sha256"], out["logical"]))
            if w.note:
                notes.append(w.note)
            if c.state == "deleted":
                notes.append("deleted:resident-data-from-the-mft-record" if stream is not None and "resident" in stream.flags
                             else "deleted:clusters-may-have-been-reused")
                notes.append("recovered-deleted:unverified")
            if c.via:
                notes.append("via-link:%s" % c.via)
            if c.parent is not None:
                notes.append("named-stream-of-collected-file")
            if c.logof:
                notes.append("hive-log-of:%s" % c.logof.replace(";", "_"))
            if runs_rows is not None:
                _common.write_tsv(dest + ".runs.tsv", RUNS_COLUMNS, runs_rows, mode=mode)
                notes.append("runs-sidecar")
        except BaseException as x:
            # Whatever went wrong after the destination was written (sidecar, short read, an
            # interrupt): the file does not stay on disk without a manifest row.
            if written is not None:
                self._withdraw(c, written)
            if isinstance(x, _vmdk.UnreadableRange):
                return self._fail(c, "unreadable-range:%d-%d:%s" % (x.start, x.end, one_line(x.reason)))
            if isinstance(x, Changed):
                return self._fail(c, "changed-since-listing:%s" % one_line(x))
            if isinstance(x, NotRecoverable):
                return self._issue("deleted", c, str(x))
            if isinstance(x, ContentElsewhere):
                return self._fail(c, str(x))
            if isinstance(x, DestError) or not isinstance(x, READ_ERRORS):
                raise
            text = one_line(x)
            return self._fail(c, text if text.startswith("wof-unreadable") else "read-error:%s:%s" % (type(x).__name__, text))
        old = self.sel.old_manifest.get(c.key)
        if old is not None and (old.get("dest") or "") not in ("", dest_rel):
            self._unlink(old["dest"])           # the entry moved (class or stored form changed): one copy only
        if c.obj is not None:
            size_listing = ""
        elif wof_size is not None:
            size_listing = dict(_match.parse_streams(c.streams)).get("WofCompressedData", wof_size)
        else:
            size_listing = c.size
        self.res.manifest[c.key] = {
            "volume": c.vol, "mount": self._mount(c), "id": c.id, "seq": c.seq, "stream": c.stream,
            "src_path": c.src, "state": c.state, "size_listing": size_listing, "bytes_written": out["stored"],
            "sha256": out["sha256"], "mtime": c.mtime, "row": c.rowtext, "priority": c.priority,
            "class": mclass, "dest": dest_rel, "note": ";".join(notes)}
        self.res.handled.add((c.key, c.src))
        self.res.success.add(c.key)
        self.stats["extracted"] += 1
        self.stats["bytes"] += out["stored"]
        if c.state == "deleted":
            self.stats["recovered"] += 1
            if c.window:
                # every deleted entry of the incident window is listed in DELETED.tsv, read back or not
                self._issue("deleted", c, "window:recovered:unverified:see-MANIFEST")
        if "raw-encrypted" in notes:
            # stored as found, but the content cannot be used without the key: it stays a failure
            self._issue("failed", c, "efs-encrypted" if self.volmap[c.vol].fstype == "ntfs" else "encrypted")
        if source is not None and source.capped:
            self._issue("skipped", c, "gap-over-cap:first-%d-bytes-of-nonzero-content-saved" % source.kept)
        if mclass == "raw" and c.window and c.stream == "" and c.id != "" and not (w.tail and "tail:%d" % w.tail in notes):
            # raw-class rows do not count for the window coverage check; the content hash does
            self.res.hashes[(c.vol, c.id)] = {"volume": c.vol, "id": c.id, "path": c.src, "size": out["logical"],
                                              "sha256": out["logical_sha256"], "row": c.rowtext}

    def hash_only(self, c: Cand) -> None:
        """SHA-256 of the content into hash-only.tsv, nothing copied. When the entry is here
        because a copy was left out (c.reason), that is recorded in SKIPPED.tsv as well."""
        encrypted = "efs-encrypted" if self.volmap[c.vol].fstype == "ntfs" else "encrypted"
        old = self.sel.old_hashes.get((c.vol, c.id))
        if old is not None and not self.force and to_int(old.get("size"), -1) == c.size:
            self.stats["hash_present"] += 1
            if c.reason:
                self._issue("skipped", c, c.reason)
            return
        try:
            stream, _notes, wof_size = self._open(c)
            if wof_size is not None:
                return self._issue("skipped", c, "wof-compressed:content-not-hashed" + (":" + c.reason if c.reason else ""))
            flags = set(stream.flags)
            if "encrypted" in flags:
                return self._issue("failed", c, encrypted)
            sha, n = hash_pieces(stream_pieces(stream, 0, stream.size, "sparse" in flags and "resident" not in flags))
            if n != stream.size:
                raise ReadFailure("read %d bytes, expected %d" % (n, stream.size))
        except _vmdk.UnreadableRange as x:
            return self._issue("failed", c, "unreadable-range:%d-%d:%s" % (x.start, x.end, one_line(x.reason)))
        except Changed as x:
            return self._issue("failed", c, "changed-since-listing:%s" % one_line(x))
        except ContentElsewhere as x:
            return self._issue("failed", c, str(x))
        except READ_ERRORS as x:
            return self._issue("failed", c, "read-error:%s:%s" % (type(x).__name__, one_line(x)))
        self.res.hashes[(c.vol, c.id)] = {"volume": c.vol, "id": c.id, "path": c.src, "size": n, "sha256": sha,
                                          "row": c.rowtext}
        self.stats["hashed"] += 1
        if c.reason:
            self._issue("skipped", c, c.reason)
        else:
            self.res.handled.add((c.key, c.src))
            self.res.success.add(c.key)

    def run(self, tasks: list) -> None:
        total = len(tasks)
        tick = _common.Ticker("extract", total)
        last = time.monotonic()
        try:
            for n, c in enumerate(tasks, 1):
                if c.action in ("extract", "recover"):
                    self.extract(c)
                elif c.action == "hash":
                    self.hash_only(c)
                elif c.action == "skip":
                    self._issue("skipped", c, c.reason)
                else:
                    if c.reason.startswith("same-inode-as:"):
                        self._same_record(c)
                    self._issue("deleted", c, c.reason)
                st = self.stats
                if tick.tick(n, "extracted %d (%d bytes), hashed %d, failed %d" % (
                        st["extracted"], st["bytes"], st["hashed"], st["failed"])):
                    _common.stage_update(self.e, "extract", "%d of %d entries; extracted %d, failed %d" % (
                        n, total, st["extracted"], st["failed"]))
                if time.monotonic() - last > CHECKPOINT_SECONDS:
                    self.res.write()
                    last = time.monotonic()
        finally:
            self.res.write()


# --------------------------------------------------------------------------- companion files

def companion_files(case: dict) -> list:
    """Real paths of the files recorded at intake with role 'companion' (.vmem, .vmsn, .vmx, ...)."""
    return [f["path"] for f in case.get("image_files", []) if f.get("role") == "companion" and f.get("path")]


def intake_hashes(ev: str) -> dict:
    out = {}
    try:
        for r in _common.read_tsv(_layout.image_hashes(ev)):
            if r.get("phase") == "intake":
                out[r.get("path")] = r
    except OSError:
        pass
    return out


def file_pieces(path: str):
    """Content of a host file; a block of zeros is passed on as a hole."""
    with open(path, "rb") as f:
        while True:
            data = f.read(MIB)
            if not data:
                return
            if len(data) == MIB and data == ZEROS:
                yield MIB
            else:
                yield data


def companion_dests(paths: list, old: dict) -> dict:
    """path -> dest (relative). Earlier destinations are kept; equal base names get a suffix."""
    out, used = {}, set()
    for p in paths:
        row = old.get((COMPANION_VOLUME, "", "", p))
        if row is not None and (row.get("dest") or "").startswith(COMPANION_DIR + "/"):
            out[p] = row["dest"]
            used.add(row["dest"])
    for p in paths:
        if p in out:
            continue
        base = os.path.basename(p) or "file"
        dest, n = "%s/%s" % (COMPANION_DIR, base), 1
        while dest in used:
            n += 1
            dest = "%s/%s.%d" % (COMPANION_DIR, base, n)
        out[p] = dest
        used.add(dest)
    return out


def companion_bytes(case: dict, old: dict) -> int:
    """Bytes the companion copy would add (files not yet present)."""
    total = 0
    for p in companion_files(case):
        if (COMPANION_VOLUME, "", "", p) in old:
            continue
        try:
            total += os.path.getsize(p)
        except OSError:
            pass
    return total


def copy_companions(ev: str, case: dict, res: Results, old: dict, force: bool, stats: dict) -> None:
    """Copy every companion file into 02_extract/restricted/_companions/ and compare it with
    the hash taken at intake. They hold guest memory and VM state: restricted, P0, never cut
    by the budget. A read error or a hash that differs from intake goes to FAILED.tsv."""
    paths = companion_files(case)
    if not paths:
        return
    hashes = intake_hashes(ev)
    dests = companion_dests(paths, old)
    for path in paths:
        key = (COMPANION_VOLUME, "", "", path)

        def issue(reason: str) -> None:
            res.issues["failed"][(key, path)] = {
                "volume": COMPANION_VOLUME, "mount": "", "id": "", "seq": "", "stream": "", "src_path": path,
                "state": "", "size_listing": "", "row": COMPANION_ROW, "priority": "P0", "reason": one_line(reason)}
            res.handled.add((key, path))
            stats["failed"] += 1

        rel = dests[path]
        row = old.get(key)
        full = _common.safe_join(ev, rel)
        if row is not None and not force and os.path.isfile(full) and not os.path.islink(full) \
                and os.path.getsize(full) == to_int(row.get("bytes_written"), -1):
            stats["present"] += 1
            continue
        want = hashes.get(path)
        if want is None:
            issue("no-intake-hash-for-this-companion-file:run-intake-again")
            continue
        make_dirs(ev, COMPANION_DIR)
        try:
            st = os.stat(path)
            out = write_dest(full, 0o600, file_pieces(path), False, True)
        except DestError:
            raise
        except OSError as x:
            issue("read-error:%s:%s" % (type(x).__name__, one_line(x)))
            continue
        if out["logical_sha256"] != (want.get("sha256") or ""):
            try:
                os.unlink(full)
            except OSError:
                pass
            issue("sha256-differs-from-intake:copy-removed")
            continue
        notes = ["companion-file", "sha256-equals-intake"]
        if out["holes"]:
            notes.append("sparse:holes-preserved")
        res.manifest[key] = {
            "volume": COMPANION_VOLUME, "mount": "", "id": "", "seq": "", "stream": "", "src_path": path,
            "state": "", "size_listing": st.st_size, "bytes_written": out["stored"], "sha256": out["sha256"],
            "mtime": "", "row": COMPANION_ROW, "priority": "P0", "class": "restricted", "dest": rel,
            "note": ";".join(notes)}
        res.handled.add((key, path))
        res.success.add(key)
        stats["extracted"] += 1
        stats["bytes"] += out["stored"]


# --------------------------------------------------------------------------- evidence filesystem

def keeps_holes(ev: str) -> bool:
    """True when the filesystem under the evidence root stores a hole without using space."""
    name = os.path.join(ev, ".sparse-test-%d" % os.getpid())
    size = 16 * MIB
    try:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.lseek(fd, size, os.SEEK_SET)
            os.write(fd, b"x")
            os.fsync(fd)
            st = os.fstat(fd)
        finally:
            os.close(fd)
        return getattr(st, "st_blocks", 0) * 512 < size // 2
    except OSError:
        return False
    finally:
        try:
            os.unlink(name)
        except OSError:
            pass


def space_check(ev: str, sel: Selection, tasks: list, force: bool, extra: int, probe_holes: bool = True) -> tuple:
    """-> (bytes the run needs, bytes free, holes kept?, bytes needed if holes are not kept)"""
    sparse_need = full_need = extra
    vols = {v.id: v for v in sel.vols}

    def held(c, est: int) -> int:
        # a large sparse stream ($UsnJrnl:$J, lastlog): what its data runs hold, not its logical size
        if c.obj is not None or not c.id or est < SPACE_MARGIN or c.winner is None or c.winner.tail:
            return est
        if not (c.winner.sparse or "sparse" in c.flags):
            return est
        try:
            kind, fs = sel.fs(vols[c.vol])
            st = fs.open(int(c.id), c.stream) if kind == "ntfs" else fs.open(int(c.id))
            return min(est, sum(n for _o, n in st.runs()))
        except Exception:
            return est

    for c in tasks:
        if c.action not in ("extract", "recover") or (not force and sel.present(c)):
            continue
        est = c.est or 0
        sparse_need += held(c, est)
        if c.obj is not None and c.obj.get("kind") in ("volume", "swap"):
            full_need += max(est, c.obj.get("size") or 0)
        else:
            full_need += max(est, c.size if c.winner is not None and not c.winner.tail else est)
    try:
        st = os.statvfs(ev)
        free = st.f_bavail * st.f_frsize
    except (OSError, AttributeError):
        free = -1
    holes = keeps_holes(ev) if probe_holes else True
    return (sparse_need if holes else full_need), free, holes, full_need


# --------------------------------------------------------------------------- commands

def parse_priorities(text: str) -> set:
    out = set(p.strip().upper() for p in (text or "").split(",") if p.strip())
    if not out or not out <= set(_layout.PRIORITIES):
        _layout.die("--priority takes a comma-separated subset of P0,P1,P2")
    return out


def read_paths_file(path: str) -> list:
    lines = []
    try:
        with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
            for n, line in enumerate(f, 1):
                line = line.rstrip("\r\n")
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                vid, sep, pat = line.partition("\t")
                if not sep or not vid.strip() or not pat.strip().startswith("/"):
                    _layout.die("%s line %d: expected '<volume id><TAB></path or glob>'" % (path, n))
                lines.append((vid.strip(), _common.tsv_unescape(pat.strip())))
    except OSError as x:
        _layout.die("cannot read %s: %s" % (path, x))
    if not lines:
        _layout.die("%s names no paths" % path)
    return lines


def prepare(a, planning: bool) -> tuple:
    """Common part of plan and run. -> (evidence, selection, tasks, budget info, rules, absent manual lines)"""
    ev = _layout.check_evidence_root(a.evidence, allow_git=a.allow_git)
    case = _layout.load_case(ev)
    manual = getattr(a, "paths_file", None)
    if manual and (a.lists or a.window):
        _layout.die("--paths-file cannot be combined with --lists or --window")
    raw_volumes = list(getattr(a, "raw_volume", None) or [])
    if manual and raw_volumes:
        _layout.die("--paths-file cannot be combined with --raw-volume")
    if not manual and not a.lists and not a.window and not raw_volumes:
        _layout.die("give --lists NAME [...] (and/or --window, --raw-volume ID), or --paths-file FILE --reason TEXT")
    if manual and not (a.reason or "").strip():
        _layout.die("--paths-file needs --reason TEXT (it is recorded in every manifest row)")
    window = None
    if a.window:
        window = _match.window_of(case)
        if window is None:
            _layout.die("--window needs an incident window in case.json (intake.py set --window-start ... --window-end ...)")
    prios = parse_priorities(a.priority)
    wcap = a.window_max_size if getattr(a, "window_max_size", None) is not None else DEFAULT_WINDOW_MAX
    if wcap < 0:
        _layout.die("--window-max-size must not be negative")
    seen = set()
    rules = load_rules(a.lists, 0, seen) if a.lists else []
    lines = read_paths_file(manual) if manual else []
    # Shadow rules: secret rows of the lists earlier runs applied (they choose the class of
    # whatever this run selects) and, for a list / window run, the P0 rows of the role lists
    # nobody applied (counted, reported, never selecting). Matched in the same pass.
    earlier = [x[5:] for x in applied_lists(ev, [])]
    class_rules, probe_rules, probed, shadow_warnings = shadow_rules(earlier, a.lists or [], len(rules), seen,
                                                                     probe=not manual)
    disks, vols = open_image(case)
    sel = Selection(ev, case, disks, vols, prios, wcap)
    sel.shadow, sel.probed = class_rules + probe_rules, probed
    sel.warnings.extend(shadow_warnings)
    window_rule = Rule("window", "P1", "file", list_name="(window)", order=1 << 30)
    absent_manual = []
    if manual:
        cls = a.cls or "files"
        reason = re.sub(r"[\s,]+", " ", a.reason).strip()
        # --class can raise the class; a secret row of an applied list that matches the path
        # decides when it is stricter (see Selection.decide)
        rule = Rule("manual:" + reason, "P0", "file", list_name="(manual)",
                    secret={"files": "no", "restricted": "yes", "quarantine": "quarantine"}[cls],
                    order=(1 << 30) + 2)
        sel.prios = set(_layout.PRIORITIES)
        absent_manual = sel.scan_manual(lines, rule)
    else:
        sel.raw_volumes = set(raw_volumes)
        sel.builtin = Rule(_match.UNSUPPORTED_ROW, "P0", "raw", list_name="(built-in)", order=(1 << 30) + 1)
        sel.builtin.raw = _match.UNSUPPORTED_ROW
        sel.scan_lists(rules, window)
    tasks = sel.decide(window_rule)
    info = sel.apply_budget(tasks, getattr(a, "force", False))
    return ev, sel, tasks, info, rules, absent_manual


def applied_lists(ev: str, names: list) -> list:
    """'list:<name>' for every artifact list an extract run has applied to this evidence set:
    those already recorded in progress.json plus `names`. A --paths-file run adds none and
    removes none."""
    st = _common.load_progress(ev)["stages"].get("extract") or {}
    out = [x for x in st.get("artifacts") or [] if isinstance(x, str) and x.startswith("list:")]
    for n in names or []:
        if "list:" + n not in out:
            out.append("list:" + n)
    return out


def set_stage_artifacts(ev: str, artifacts: list) -> None:
    prog = _common.load_progress(ev)
    prog["stages"].setdefault("extract", {})["artifacts"] = list(artifacts)
    _common.write_json_atomic(_common.progress_path(ev), prog)


def absent_rules(sel: Selection, rules: list) -> list:
    return [r for r in rules if r.priority in sel.prios and not sel.hits.get(r.order)]


def summarize(sel: Selection, tasks: list) -> dict:
    by_list, by_prio, by_class = {}, {}, {}
    present = 0
    for c in tasks:
        L = by_list.setdefault(c.winner.list, {"matched": 0, "copy": 0, "bytes": 0, "hash": 0, "skipped": 0, "deleted": 0})
        L["matched"] += 1
        if c.action in ("extract", "recover"):
            if sel.present(c):
                present += 1
            est = c.est or 0
            L["copy"] += 1
            L["bytes"] += est
            P = by_prio.setdefault(c.priority, [0, 0])
            P[0] += 1
            P[1] += est
            raw_area = c.obj is not None or bool(c.winner.raw and c.winner.raw != "vss-store")
            cls = c.cls if not raw_area else ("raw" if c.cls == "files" else "restricted")
            C = by_class.setdefault(cls, [0, 0])
            C[0] += 1
            C[1] += est
        elif c.action == "hash":
            L["hash"] += 1
            if c.reason:
                L["skipped"] += 1
        elif c.action == "skip":
            L["skipped"] += 1
        else:
            L["deleted"] += 1
    return {"by_list": by_list, "by_priority": by_prio, "by_class": by_class, "present": present}


def window_over_cap(tasks: list) -> list:
    """Live window files that are only hashed because they are above --window-max-size,
    largest first."""
    out = [c for c in tasks if c.action == "hash" and c.reason == "window-over-cap"]
    out.sort(key=lambda c: (-c.size, c.vol, c.src))
    return out


def unapplied_lists(sel: Selection) -> dict:
    """{role list not applied: {"matches": live entries matching any of its P0 rows,
                               "rows": [{"row", "pattern", "matches"}, ...] most matches first}}
    for every role list evaluated as a probe, also those with no match."""
    out = dict((name, {"matches": sel.probe_lists.get(name, 0), "rows": []}) for name in sel.probed)
    for r in sel.shadow:
        n = sel.probe_rows.get(r.order, 0)
        if r.shadow == "probe" and n:
            out[r.list]["rows"].append({"row": r.row, "pattern": r.pattern, "matches": n})
    for doc in out.values():
        doc["rows"].sort(key=lambda x: -x["matches"])
    return out


def write_reports(ev: str, sel: Selection, tasks: list, window: bool, planning: bool = False) -> tuple:
    """The two planning reports under 02_extract/ (plan and run both write them; nothing in
    them is evidence): window-over-cap.tsv when the window rule was applied, also when it is
    empty; unapplied-lists.json for every list / window run. -> (over-cap candidates, doc)

    SHA256SUMS covers every file under 02_extract/. A plan on a set that already has
    SHA256SUMS therefore prints the reports and leaves the files alone: looking at "what if"
    must not make a verified set fail its hash check. A run rewrites them (it changes the set
    and is followed by verify.py anyway)."""
    over = window_over_cap(tasks) if window else []
    doc = unapplied_lists(sel)
    if planning and os.path.isfile(_layout.sums(ev)):
        print("note: SHA256SUMS exists, so the planning reports under 02_extract/ are printed here and not rewritten")
        return over, doc
    try:
        make_dirs(ev, "02_extract")
        if window:
            _common.write_tsv(_layout.window_over_cap_tsv(ev), _layout.WINDOW_OVER_CAP_COLUMNS,
                              [(c.vol, c.id, c.src, c.size, c.mtime, c.rowtext) for c in over], mode=0o600)
        _common.write_json_atomic(_layout.unapplied_lists_json(ev), doc)
        os.chmod(_layout.unapplied_lists_json(ev), 0o600)
    except (OSError, DestError) as x:
        _layout.die("cannot write the planning reports under %s/02_extract: %s" % (ev, x))
    return over, doc


TOP_OVER_CAP = 20


def print_reports(sel: Selection, over: list, doc: dict, info: dict, window: bool) -> None:
    if window:
        total = sum(c.size for c in over)
        if over:
            print("incident window: %d files are above --window-max-size %d and are hashed, not copied: "
                  "%d bytes in all. Largest %d:" % (len(over), sel.wcap, total, min(len(over), TOP_OVER_CAP)))
            for c in over[:TOP_OVER_CAP]:
                print("  over-cap %-8s %15d  %s" % (c.vol, c.size, _common.tsv_escape(c.src)))
            print("  to copy all of them add --window-max-size %d (adds %d bytes); a smaller value copies the "
                  "files up to that size. Full list: 02_extract/window-over-cap.tsv" % (over[0].size, total))
            if info["budget"]:
                left = info["budget"] - info["total"]
                print("  budget_bytes %d: %d bytes unused after this run; all over-cap files %s"
                      % (info["budget"], max(left, 0), "fit" if total <= left else "do not fit"))
            else:
                print("  budget_bytes is not set: no budget limits this choice (free space is shown below)")
        else:
            print("incident window: no file is above --window-max-size %d" % sel.wcap)
    for name in sorted(doc):
        d = doc[name]
        if d["matches"]:
            print("role list %s not applied: %d live entries would match (e.g. %s)"
                  % (name, d["matches"], d["rows"][0]["pattern"]))


def print_warnings(sel: Selection, rules: list, absent_manual: list) -> None:
    for w in sel.warnings:
        print("warning: %s" % w)
    for vid, pat, why in absent_manual:
        print("absent  %s\t%s  (%s)" % (vid, pat, why))
    for r in absent_rules(sel, rules):
        print("absent  %-12s %s  %-22s %s" % (r.row, r.priority, r.list, r.pattern))


def cmd_plan(a) -> int:
    ev, sel, tasks, info, rules, absent_manual = prepare(a, True)
    try:
        s = summarize(sel, tasks)
        print("extract plan for %s (nothing is extracted; only the planning reports under 02_extract/ are written)" % ev)
        print("volumes: " + ", ".join("%s=%s%s" % (v.id, v.fstype, (" at " + sel.mount(v)) if sel.mount(v) else "")
                                      for v in sel.vols))
        print("%-24s %9s %9s %15s %9s %9s %9s" % ("list", "matched", "copy", "bytes", "hash", "skipped", "deleted"))
        for name, L in s["by_list"].items():
            print("%-24s %9d %9d %15d %9d %9d %9d" % (name, L["matched"], L["copy"], L["bytes"], L["hash"],
                                                     L["skipped"], L["deleted"]))
        for p in sorted(s["by_priority"]):
            print("priority %-4s copy %9d files %15d bytes" % (p, s["by_priority"][p][0], s["by_priority"][p][1]))
        for cl in sorted(s["by_class"]):
            print("class %-11s copy %5d files %15d bytes" % (cl, s["by_class"][cl][0], s["by_class"][cl][1]))
        print("already extracted: %d of these entries; evidence set holds %d bytes" % (s["present"], info["already"]))
        if info["budget"]:
            print("budget_bytes %d: P0 adds %d, other priorities add %d, total after this run %d (%s)" % (
                info["budget"], info["p0"], info["other"], info["total"],
                "within budget" if info["total"] <= info["budget"] else "P0 alone exceeds the budget; P0 is never cut"))
            if info["cut"]:
                print("budget: %d entries (%d bytes) of lower priority do not fit and would go to SKIPPED.tsv "
                      "with reason 'budget'" % (info["cut"], info["cut_bytes"]))
        else:
            print("budget_bytes is not set: nothing is cut; P0 adds %d bytes, other priorities %d" % (info["p0"], info["other"]))
            print("warning: no space budget recorded (intake.py set --budget-gb N)")
        comp = companion_files(sel.case)
        if comp:
            print("companion files (.vmem, .vmsn, ...): %d recorded at intake, %d bytes still to copy into %s"
                  % (len(comp), companion_bytes(sel.case, sel.old_manifest), COMPANION_DIR))
        if sel.window_deleted:
            print("incident window: %d deleted entries fall in the window; each goes to DELETED.tsv and is read "
                  "back where the record still allows it" % sel.window_deleted)
        if not getattr(a, "paths_file", None):
            over, doc = write_reports(ev, sel, tasks, bool(a.window), planning=True)
            print_reports(sel, over, doc, info, bool(a.window))
        need, free, _holes, full = space_check(ev, sel, tasks, False, companion_bytes(sel.case, sel.old_manifest),
                                               probe_holes=False)
        if free >= 0:
            print("space: this run adds about %d bytes (%d if the evidence filesystem does not keep holes); "
                  "%d bytes are free%s" % (need, full, free, "" if need + SPACE_MARGIN <= free else
                                           "  -- DOES NOT FIT: extract.py run would stop"))
        print_warnings(sel, rules, absent_manual)
    finally:
        for d in sel.disks:
            d.close()
    return 0


def cmd_run(a) -> int:
    ev, sel, tasks, info, rules, absent_manual = prepare(a, False)
    try:
        _layout.check_not_near_image(ev, _layout.image_files(sel.case))
        # The artifact lists applied so far, by this run and earlier ones: the gate reads them
        # from here to know which rows it must find collected. Recorded before anything is read,
        # so that a run that stops early still counts as having applied its lists.
        lists = applied_lists(ev, a.lists)
        extra = companion_bytes(sel.case, sel.old_manifest)
        need, free, holes, _full = space_check(ev, sel, tasks, a.force, extra)
        if not holes:
            print("warning: the evidence filesystem does not keep holes in files: sparse objects (whole-volume "
                  "copies, swap, $UsnJrnl, lastlog) are counted and written at their full size")
        if free >= 0 and need + SPACE_MARGIN > free:
            sys.stderr.write("error: this run needs about %d bytes and %d are free on the evidence filesystem (%s). "
                             "Nothing was written. Free space is not made by deleting evidence or images: choose "
                             "another evidence location, lower the priorities, or ask the user.\n" % (need, free, ev))
            return 2
        _common.stage_start(ev, "extract", "%d entries selected" % len(tasks))
        set_stage_artifacts(ev, lists)
        reports = write_reports(ev, sel, tasks, bool(a.window)) if not a.paths_file else None
        ex = Extractor(sel, a.force)
        try:
            try:
                copy_companions(ev, sel.case, ex.res, sel.old_manifest, a.force, ex.stats)
            except DestError:
                ex.res.write()
                raise
            ex.run(tasks)
        except DestError as x:
            _common.stage_finish(ev, "extract", "failed", lists, note="stopped: %s" % one_line(x))
            sys.stderr.write("error: %s\nStopped. What was written so far is recorded in MANIFEST.tsv; free space is "
                             "not made by deleting evidence or images. Re-run after the cause is fixed.\n" % x)
            return 2
        st = ex.stats
        arts = [os.path.relpath(p, ev) for p in (_layout.manifest(ev), _layout.failed(ev), _layout.deleted(ev),
                                                 _layout.skipped(ev), _layout.hash_only(ev))]
        note = ("extracted %d (%d bytes), already present %d, hashed %d, failed %d, deleted-record matches %d "
                "(recovered %d), skipped %d" % (st["extracted"], st["bytes"], st["present"], st["hashed"],
                                              st["failed"], st["deleted"], st["recovered"], st["skipped"]))
        if st["reclassified"]:
            note += ", moved to a stricter class %d" % st["reclassified"]
        if st["removed"]:
            note += ", removed %d copies without a manifest row" % st["removed"]
        _common.stage_finish(ev, "extract", "done", arts + lists, note)
        print(note)
        if reports is not None:
            print_reports(sel, reports[0], reports[1], info, bool(a.window))
        if info["cut"]:
            print("budget: %d entries (%d bytes) did not fit budget_bytes %d and are in SKIPPED.tsv" % (
                info["cut"], info["cut_bytes"], info["budget"]))
        if sel.window_deleted:
            print("incident window: %d deleted entries fall in the window; all are in DELETED.tsv (reason window:...)"
                  % sel.window_deleted)
        print_warnings(sel, rules, absent_manual)
        print("wrote MANIFEST.tsv, FAILED.tsv (%d new), DELETED.tsv (%d new), SKIPPED.tsv (%d new), 02_extract/hash-only.tsv"
              % (st["failed"], st["deleted"], st["skipped"]))
        if st["failed"]:
            sys.stderr.write("error: %d live entries were not extracted; each needs a cause (FAILED.tsv)\n" % st["failed"])
            return 1
        return 0
    finally:
        for d in sel.disks:
            d.close()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="extract.py",
        description="Extract stage. Reads the image and the listings; writes only inside the evidence root. "
                    "File content is never printed.")
    sub = p.add_subparsers(dest="cmd")
    for name in ("plan", "run"):
        s = sub.add_parser(
            name,
            help="show what would be extracted, writing nothing" if name == "plan" else "extract",
            description=(
                "Prints matched entries and bytes per list, per priority and per class against budget_bytes, "
                "the largest incident-window files that would only be hashed, role lists that were not applied "
                "but would match, warnings (Linux volume with no mount point recorded) and the rows that match "
                "nothing (absent). Extracts nothing; writes only the two planning reports "
                "02_extract/window-over-cap.tsv and 02_extract/unapplied-lists.json." if name == "plan" else
                "Applies the artifact rows (and --window), or the paths of --paths-file, to every readable volume. "
                "P0 is always extracted; other priorities in row order until budget_bytes would be exceeded, the "
                "rest goes to SKIPPED.tsv with reason 'budget'. P2 only when named in --priority. Matches on "
                "deleted records go to DELETED.tsv, or to MANIFEST.tsv with state=deleted when the data could be "
                "read back. A file whose manifest row and destination size already agree is not written again."))
        s.add_argument("--evidence", required=True, metavar="ROOT")
        s.add_argument("--lists", nargs="+", default=[], metavar="NAME",
                       help="artifact lists from assets/artifacts (windows, linux, role-...)")
        s.add_argument("--priority", default="P0,P1", metavar="P0,P1", help="priorities to extract (default P0,P1)")
        s.add_argument("--window", action="store_true",
                       help="add every live file created, modified or metadata-changed inside the incident window "
                            "(access times never select a file)")
        s.add_argument("--window-max-size", type=int, default=None, metavar="BYTES",
                       help="window files above this size are hashed into hash-only.tsv and listed in SKIPPED.tsv "
                            "with reason window-over-cap (default %d); plan prints the largest of them and the "
                            "value that would copy them all" % DEFAULT_WINDOW_MAX)
        s.add_argument("--raw-volume", action="append", default=[], metavar="ID",
                       help="save this volume whole (02_extract/raw/<volume>/volume.bin). Only needed for a volume "
                            "the skill cannot list of which the disk container holds more than 1 GiB (2**30 "
                            "bytes); smaller ones are saved automatically. Refused for encrypted volumes. Repeatable.")
        s.add_argument("--allow-git", action="store_true")
        if name == "run":
            s.add_argument("--paths-file", metavar="FILE", help="lines '<volume id><TAB></path or glob>'; "
                           "on NTFS '/path:stream' names a named stream")
            s.add_argument("--reason", metavar="TEXT", help="why these paths (recorded as row = manual:<reason>)")
            s.add_argument("--class", dest="cls", choices=("files", "restricted", "quarantine"), default=None,
                           help="destination class for --paths-file (default files). A secret row of an applied "
                                "list that matches a path still decides when it is stricter")
            s.add_argument("--force", action="store_true", help="extract again even when already present")
        s.set_defaults(func=cmd_plan if name == "plan" else cmd_run)
    return p


def main(argv=None) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    if not getattr(a, "func", None):
        p.print_usage(sys.stderr)
        return 2
    return a.func(a)


if __name__ == "__main__":
    sys.exit(_common.logged_main("extract.py", main))
