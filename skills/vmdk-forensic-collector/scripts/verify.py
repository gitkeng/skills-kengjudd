#!/usr/bin/env python3
"""Verification of an evidence set: structure checks, re-extraction of a random
sample from the image, incident-window coverage, SHA256SUMS, image re-check.

  verify.py structure --evidence E
  verify.py reextract --evidence E [--sample 200] [--seed N]
  verify.py coverage  --evidence E
  verify.py exclude   --evidence E --volume ID --path GLOB --reason TEXT --decided-by rule|user
  verify.py sums      --evidence E [--check]
  verify.py image     --evidence E [--rehash]
  verify.py all       --evidence E [--sample 200] [--rehash]

Exit codes: 0 pass, 1 a check failed, 2 usage or I/O error. Prints paths,
counts, sizes and hashes only, never file content. Images are opened read-only.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse      # noqa: E402
import datetime      # noqa: E402
import gzip          # noqa: E402
import hashlib       # noqa: E402
import random        # noqa: E402
import re            # noqa: E402
import struct        # noqa: E402
import zlib          # noqa: E402

import _common       # noqa: E402
import _layout       # noqa: E402
import _match        # noqa: E402

try:                                    # structural checkers written alongside peek.py
    import _regf                        # noqa: E402
except Exception:                       # absent or broken: use the minimal fallback below
    _regf = None
try:
    import _evtx                        # noqa: E402
except Exception:
    _evtx = None

HEX64 = re.compile(r"^[0-9a-f]{64}$")
# Manifest notes that explain bytes_written != size_listing: stored compressed (gzip), only
# the end kept (tail), valid data shorter than the file (initialized), the WofCompressedData
# stream saved in place of the file's logical content (wof), holes kept as holes (sparse),
# only the non-zero content of a gap kept (gap).
EXPLAINING_NOTES = ("gzip:", "tail:", "initialized:", "wof", "sparse", "gap")
# Manifest notes whose rows are not re-read by `reextract`.
NO_REEXTRACT_NOTES = ("raw-encrypted", "wof", "no-data-attribute")
REEXTRACT_ELIGIBILITY = (
    "a manifest row is eligible when it is a live file with a record id on a listed volume, in class "
    "files, restricted or quarantine, whose content was read from the file's own data stream. Not eligible "
    "(reported as skipped, never as error): companion files beside the image; raw objects (class raw); rows "
    "of deleted records; rows without a record id; rows noted raw-encrypted, wof or no-data-attribute "
    "(a file with no unnamed data stream, such as $UsnJrnl or $Volume: there is no content to read again). "
    "An error on an eligible row is an error."
)
UNVERIFIED_NOTE = "recovered-deleted:unverified"


def out(msg: str) -> None:
    sys.stdout.write(msg + "\n")


def now_precise() -> str:
    """UTC now with sub-second precision, trailing zeros stripped."""
    t = datetime.datetime.utcnow()
    s = t.strftime("%Y-%m-%dT%H:%M:%S")
    frac = ("%06d" % t.microsecond).rstrip("0")
    return s + ("." + frac if frac else "") + "Z"


def read_rows(path: str) -> list:
    """All rows of a TSV, [] when the file does not exist."""
    if not os.path.isfile(path):
        return []
    return list(_common.read_tsv(path))


def notes_of(row: dict) -> list:
    return [n.strip() for n in re.split(r"[;,|\s]+", row.get("note") or "") if n.strip()]


def note_value(row: dict, prefix: str):
    for n in notes_of(row):
        if n.startswith(prefix):
            return n[len(prefix):]
    return None


def to_int(text, default=None):
    try:
        return int(text)
    except (TypeError, ValueError):
        return default


def size_explained(row: dict) -> bool:
    """bytes_written equals size_listing, or a note explains the difference."""
    sl, bw = to_int(row.get("size_listing")), to_int(row.get("bytes_written"))
    if bw is None:
        return False
    if sl is None or sl == bw:
        return True
    return any(n.startswith(EXPLAINING_NOTES) for n in notes_of(row))


def volumes_of(evidence: str) -> list:
    v = _common.read_json(_layout.volumes_json(evidence), None)
    if isinstance(v, dict):
        v = v.get("volumes", [])
    return [x for x in (v or []) if isinstance(x, dict) and x.get("id")]


def listed_volumes(evidence: str) -> list:
    """Volumes of volumes.json that have a listing TSV."""
    return [v for v in volumes_of(evidence) if os.path.isfile(_layout.listing_tsv(evidence, v["id"]))]


# --------------------------------------------------------------------------- image hashes

def image_hash_state(evidence: str) -> dict:
    """path -> {intake: row|None, conflict: bool, recheck: newest recheck row|None, rechecks: n}"""
    state = {}
    for r in read_rows(_layout.image_hashes(evidence)):
        st = state.setdefault(r.get("path", ""), {"intake": None, "conflict": False,
                                                 "recheck": None, "rechecks": 0})
        if r.get("phase") == "intake":
            if st["intake"] is not None and any(st["intake"].get(k) != r.get(k)
                                                for k in ("size", "mtime_ns", "sha256")):
                st["conflict"] = True
            elif st["intake"] is None:
                st["intake"] = r
        elif r.get("phase") == "recheck":
            st["rechecks"] += 1
            cur = st["recheck"]
            if cur is None or (_match.parse_time(r.get("hashed_at")) or 0) >= \
                    (_match.parse_time(cur.get("hashed_at")) or 0):
                st["recheck"] = r
    return state


def dependency_entries(obj) -> dict:
    """dependencies.json -> {path: entry}. Accepts {path: entry}, {"files": [...]} or a list
    of entries carrying `path` (or `file`). The entries are the objects inside `obj`."""
    res = {}
    if isinstance(obj, dict) and isinstance(obj.get("files"), (list, dict)):
        obj = obj["files"]
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, dict):
                res[v.get("path") or v.get("file") or k] = v
    elif isinstance(obj, list):
        for v in obj:
            if isinstance(v, dict) and (v.get("path") or v.get("file")):
                res[v.get("path") or v.get("file")] = v
    return res


def deleted_images(evidence: str) -> set:
    deps = dependency_entries(_common.read_json(_layout.dependencies_json(evidence), None))
    return set(p for p, e in deps.items() if e.get("deleted_at"))


def cmd_image(args) -> int:
    e = args.evidence
    case = _layout.load_case(e)
    files = _layout.image_files(case)
    if not files:
        _layout.die("case.json records no image files")
    state = image_hash_state(e)
    gone = deleted_images(e)
    bad = 0
    new_rows = []
    for path in files:
        if path in gone:
            out("deleted   %s (recorded in dependencies.json)" % path)
            continue
        st = state.get(path)
        if st is None or st["intake"] is None:
            out("FAIL      %s: no intake hash recorded" % path)
            bad += 1
            continue
        intake = st["intake"]
        try:
            s = os.stat(path)
        except OSError as x:
            out("FAIL      %s: cannot stat (%s)" % (path, x.strerror or type(x).__name__))
            bad += 1
            continue
        problems = []
        if str(s.st_size) != intake.get("size"):
            problems.append("size %d, intake %s" % (s.st_size, intake.get("size")))
        if str(s.st_mtime_ns) != intake.get("mtime_ns"):
            problems.append("mtime_ns %d, intake %s" % (s.st_mtime_ns, intake.get("mtime_ns")))
        if args.rehash:
            started = now_precise()
            tick = _common.Ticker("rehash " + os.path.basename(path), s.st_size)
            try:
                digest = _common.sha256_file(path, progress=lambda done: tick.tick(done))
            except OSError as x:
                out("FAIL      %s: cannot read (%s)" % (path, x.strerror or type(x).__name__))
                bad += 1
                continue
            s2 = os.stat(path)
            if (s2.st_size, s2.st_mtime_ns) != (s.st_size, s.st_mtime_ns):
                problems.append("changed while it was being hashed")
            new_rows.append({"path": path, "size": s2.st_size, "mtime_ns": s2.st_mtime_ns,
                             "sha256": digest, "hashed_at": started, "phase": "recheck"})
            if digest != intake.get("sha256"):
                problems.append("sha256 differs from intake")
        if problems:
            out("FAIL      %s: %s" % (path, "; ".join(problems)))
            bad += 1
        else:
            out("ok        %s%s" % (path, "  sha256 equal to intake" if args.rehash else "  size and mtime_ns equal to intake"))
    if new_rows:
        with _common.TsvWriter(_layout.image_hashes(e), _layout.IMAGE_HASH_COLUMNS, append=True) as w:
            for r in new_rows:
                w.write(r)
        out("appended %d recheck row(s) to %s" % (len(new_rows), _layout.image_hashes(e)))
    return 1 if bad else 0


# --------------------------------------------------------------------------- SHA256SUMS

def _sum_line(digest: str, rel: str) -> str:
    if "\\" in rel or "\n" in rel or "\r" in rel:
        rel = rel.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r")
        return "\\%s  %s\n" % (digest, rel)
    return "%s  %s\n" % (digest, rel)


def parse_sums(path: str) -> dict:
    """SHA256SUMS -> {relative path: hex}. Raises ValueError on a malformed line."""
    res = {}
    with open(path, "r", encoding="utf-8", errors="surrogateescape", newline="") as f:
        for n, line in enumerate(f.read().split("\n"), 1):
            if not line:
                continue
            esc = line.startswith("\\")
            if esc:
                line = line[1:]
            if len(line) < 67 or line[64:66] not in ("  ", " *") or not HEX64.match(line[:64]):
                raise ValueError("%s line %d is not sha256sum format" % (path, n))
            rel = line[66:]
            if esc:
                rel = re.sub(r"\\(.)", lambda m: {"n": "\n", "r": "\r", "\\": "\\"}.get(m.group(1), m.group(0)),
                             rel, flags=re.S)
            if rel in res:
                raise ValueError("%s line %d repeats a path" % (path, n))
            res[rel] = line[:64]
    return res


def _walk_files(base: str, skip_dirs=(), skip_files=()) -> list:
    """Relative '/'-separated paths of everything under base that is not a directory."""
    res = []
    for d, dirs, files in os.walk(base, followlinks=False):
        dirs[:] = sorted(x for x in dirs if os.path.join(d, x) not in skip_dirs
                         and not os.path.islink(os.path.join(d, x)))
        for name in sorted(files) + [x for x in os.listdir(d) if os.path.islink(os.path.join(d, x))
                                     and os.path.isdir(os.path.join(d, x))]:
            full = os.path.join(d, name)
            if full in skip_files:
                continue
            res.append(os.path.relpath(full, base).replace(os.sep, "/"))
    return sorted(set(res))


HOST_NOISE_NAMES = (".DS_Store",)


def host_noise(root: str) -> list:
    """Full paths of files under 02_extract/ that the examiner's own machine drops into a folder
    opened in its file manager (macOS Finder: .DS_Store) and that no MANIFEST.tsv row names.
    They are not content of the image: SHA256SUMS leaves them out and they are not orphans.
    A file of that name that a manifest row names is evidence and is treated like any other."""
    ext = _layout.extract_dir(root)
    if not os.path.isdir(ext):
        return []
    dests = set()
    if os.path.isfile(_layout.manifest(root)):
        dests = set(m.get("dest") or "" for m in read_rows(_layout.manifest(root)))
    res = []
    for d, dirs, files in os.walk(ext, followlinks=False):
        dirs[:] = [x for x in dirs if not os.path.islink(os.path.join(d, x))]
        for name in files:
            full = os.path.join(d, name)
            if name in HOST_NOISE_NAMES and not os.path.islink(full) \
                    and os.path.relpath(full, root).replace(os.sep, "/") not in dests:
                res.append(full)
    return sorted(res)


def sums_plan(root: str) -> list:
    """[(sums file, base dir for its relative paths, [relative paths])] for an evidence root
    (or a copy of one). The restricted set is listed only when restricted/ exists."""
    ext = _layout.extract_dir(root)
    rdir = _layout.class_dir(root, "restricted")
    plan = []
    main = []
    noise = tuple(host_noise(root))
    if os.path.isdir(ext):
        main = ["02_extract/" + p for p in _walk_files(ext, skip_dirs=(rdir,), skip_files=noise)]
    plan.append((_layout.sums(root), root, main))
    if os.path.isdir(rdir):
        plan.append((_layout.restricted_sums(root), rdir,
                     _walk_files(rdir, skip_files=(_layout.restricted_sums(root),) + noise)))
    return plan


def build_sums(root: str) -> int:
    total = 0
    for sums_path, base, rels in sums_plan(root):
        lines = []
        for rel in rels:
            full = os.path.join(base, *rel.split("/"))
            if os.path.islink(full):
                raise ValueError("symbolic link inside the evidence set: %s" % full)
            lines.append(_sum_line(_common.sha256_file(full), rel))
        tmp = "%s.tmp.%d" % (sums_path, os.getpid())
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write("".join(lines))
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600 if base != root else 0o644)
        os.replace(tmp, sums_path)
        total += len(lines)
        out("wrote %s (%d files)" % (sums_path, len(lines)))
    return total


ORPHANS_SHOWN = 20


def orphan_files(root: str) -> list:
    """Files under 02_extract/ that no MANIFEST.tsv row accounts for: not the destination of a
    row, not the `.runs.tsv` sidecar of one, not one of the report files the scripts keep there
    (_layout.extract_reports). Such a file is content nobody can trace to the image.
    -> paths relative to the evidence root. Nothing is said about a root without MANIFEST.tsv."""
    ext = _layout.extract_dir(root)
    if not os.path.isfile(_layout.manifest(root)) or not os.path.isdir(ext):
        return []
    known = set(os.path.relpath(p, root).replace(os.sep, "/") for p in _layout.extract_reports(root))
    for m in read_rows(_layout.manifest(root)):
        dest = m.get("dest") or ""
        known.add(dest)
        known.add(dest + ".runs.tsv")
    return [rel for rel in ("02_extract/" + p for p in _walk_files(ext, skip_files=tuple(host_noise(root))))
            if rel not in known]


def orphan_problems(root: str) -> list:
    """Orphans as check_sums problems: the first ORPHANS_SHOWN paths, then the count."""
    orphans = orphan_files(root)
    res = [("orphan", os.path.join(root, *rel.split("/"))) for rel in orphans[:ORPHANS_SHOWN]]
    if len(orphans) > ORPHANS_SHOWN:
        res.append(("orphan", "... %d file(s) under 02_extract/ have no MANIFEST.tsv row in all" % len(orphans)))
    return res


def check_sums(root: str) -> list:
    """Verify both SHA256SUMS files of an evidence root. Returns problems as
    (kind, path) with kind in no-sums | malformed | missing | extra | mismatch | symlink |
    unreadable | orphan (a file under 02_extract/ without a MANIFEST.tsv row)."""
    problems = orphan_problems(root)
    for sums_path, base, rels in sums_plan(root):
        if not os.path.isfile(sums_path):
            problems.append(("no-sums", sums_path))
            continue
        try:
            listed = parse_sums(sums_path)
        except (ValueError, OSError) as x:
            problems.append(("malformed", str(x)))
            continue
        present = set(rels)
        for rel in sorted(present - set(listed)):
            problems.append(("extra", os.path.join(base, rel)))
        for rel in sorted(listed):
            full = os.path.join(base, *rel.split("/"))
            if rel not in present or rel.startswith("/") or ".." in rel.split("/"):
                problems.append(("missing", full))
                continue
            if os.path.islink(full):
                problems.append(("symlink", full))
                continue
            try:
                if _common.sha256_file(full) != listed[rel]:
                    problems.append(("mismatch", full))
            except OSError:
                problems.append(("unreadable", full))
    return problems


def cmd_sums(args) -> int:
    e = args.evidence
    noise = host_noise(e)
    if noise:
        out("note: %d file(s) named %s under 02_extract/ were put there by this machine's file manager, not "
            "by the scripts; they are left out of SHA256SUMS and are not counted as orphans, e.g. %s"
            % (len(noise), "/".join(HOST_NOISE_NAMES), noise[0]))
    if not args.check:
        try:
            build_sums(e)
        except ValueError as x:
            out("FAIL %s" % x)
            return 1
        orphans = orphan_problems(e)
        for kind, path in orphans:
            out("%-10s %s" % (kind, path))
        if orphans:
            out("FAIL file(s) under 02_extract/ have no MANIFEST.tsv row (orphan): nothing ties them to the "
                "image. Find out which run left them; `extract.py run` removes copies it knows, anything else "
                "is moved out of 02_extract/ by hand after the user has seen the list")
            return 1
        return 0
    problems = check_sums(e)
    for kind, path in problems:
        out("%-10s %s" % (kind, path))
    out("SHA256SUMS: %s" % ("%d problem(s)" % len(problems) if problems else "all files verify"))
    return 1 if problems else 0


# --------------------------------------------------------------------------- structure

def _filetime_iso(ft: int) -> str:
    if not ft:
        return ""
    try:
        t = datetime.datetime(1601, 1, 1) + datetime.timedelta(microseconds=ft // 10)
    except OverflowError:
        return ""
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _evtx_fallback(path: str) -> dict:
    """Minimal EVTX check: file header CRC, per-chunk header and record-data CRCs."""
    res = {"ok": False, "header_ok": False, "chunks": 0, "bad_chunks": 0, "records": 0,
           "first_time": "", "last_time": "", "detail": ""}
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        head = f.read(4096)
        if len(head) < 128 or head[:8] != b"ElfFile\x00":
            res["detail"] = "no ElfFile header"
            return res
        res["header_ok"] = zlib.crc32(head[:120]) & 0xFFFFFFFF == struct.unpack_from("<I", head, 124)[0]
        if not res["header_ok"]:
            res["detail"] = "file header checksum mismatch"
        pos, first, last = 4096, 0, 0
        while pos + 512 <= size:
            f.seek(pos)
            ch = f.read(65536)
            pos += 65536
            if ch[:8] != b"ElfChnk\x00":
                continue                          # unused slot
            res["chunks"] += 1
            free = struct.unpack_from("<I", ch, 48)[0]
            last_off = struct.unpack_from("<I", ch, 44)[0]
            ok = len(ch) == 65536 and 512 <= free <= 65536
            ok = ok and zlib.crc32(ch[:120] + ch[128:512]) & 0xFFFFFFFF == struct.unpack_from("<I", ch, 124)[0]
            ok = ok and zlib.crc32(ch[512:free]) & 0xFFFFFFFF == struct.unpack_from("<I", ch, 52)[0]
            if not ok:
                res["bad_chunks"] += 1
                continue
            lo, hi = struct.unpack_from("<QQ", ch, 24)
            if hi >= lo and free > 512:
                res["records"] += hi - lo + 1
                if ch[512:516] == b"\x2a\x2a\x00\x00":
                    t = struct.unpack_from("<Q", ch, 512 + 16)[0]
                    first = t if not first else min(first, t)
                if 512 <= last_off <= 65536 - 24 and ch[last_off:last_off + 4] == b"\x2a\x2a\x00\x00":
                    last = max(last, struct.unpack_from("<Q", ch, last_off + 16)[0])
        res["first_time"], res["last_time"] = _filetime_iso(first), _filetime_iso(last)
    res["ok"] = res["header_ok"] and res["bad_chunks"] == 0
    if res["bad_chunks"]:
        res["detail"] = (res["detail"] + "; " if res["detail"] else "") + \
            "%d of %d chunks fail their checksum" % (res["bad_chunks"], res["chunks"])
    return res


def _regf_fallback(path: str) -> dict:
    """Minimal registry hive check: base block signature, XOR checksum, sequence numbers."""
    res = {"ok": False, "checksum_ok": False, "seq_primary": 0, "seq_secondary": 0, "detail": ""}
    with open(path, "rb") as f:
        head = f.read(512)
    if len(head) < 512 or head[:4] != b"regf":
        res["detail"] = "no regf base block"
        return res
    x = 0
    for v in struct.unpack_from("<127I", head, 0):
        x ^= v
    if x == 0xFFFFFFFF:
        x = 0xFFFFFFFE
    elif x == 0:
        x = 1
    res["seq_primary"], res["seq_secondary"] = struct.unpack_from("<II", head, 4)
    res["checksum_ok"] = x == struct.unpack_from("<I", head, 508)[0]
    res["ok"] = res["checksum_ok"]
    if not res["checksum_ok"]:
        res["detail"] = "base block checksum mismatch"
    return res


def _pick(module, names) -> str:
    for n in names:
        if module is not None and callable(getattr(module, n, None)):
            return n
    return ""


def checker_sources() -> dict:
    """Which implementation backs each structural check (for reports and tests)."""
    r, v = _pick(_regf, ("check", "check_header")), _pick(_evtx, ("check", "check_file"))
    return {"regf": "_regf." + r if r else "fallback", "evtx": "_evtx." + v if v else "fallback"}


def evtx_check(path: str) -> dict:
    """-> dict(ok, header_ok, chunks, bad_chunks, records, first_time, last_time, detail)"""
    fn = _pick(_evtx, ("check", "check_file"))
    if fn == "check":
        return _evtx.check(path)
    if fn == "check_file":
        r = _evtx.check_file(path)
        return {"ok": bool(r.get("ok")),
                "header_ok": bool(r.get("signature_ok")) and bool(r.get("header_crc_ok")),
                "chunks": (r.get("chunks_total") or 0) - (r.get("chunks_empty") or 0),
                "bad_chunks": r.get("chunks_bad") or 0, "records": r.get("records") or 0,
                "first_time": r.get("first_record_time") or "", "last_time": r.get("last_record_time") or "",
                "detail": "; ".join([str(x) for x in (r.get("problems") or [])[:3]] + (
                    ["empty chunk (initialised, never written to): %d" % r["chunks_initialised_empty"]]
                    if r.get("chunks_initialised_empty") else []))}
    return _evtx_fallback(path)


def regf_check(path: str) -> dict:
    """-> dict(ok, checksum_ok, seq_primary, seq_secondary, detail)"""
    fn = _pick(_regf, ("check", "check_header"))
    if fn == "check":
        return _regf.check(path)
    if fn == "check_header":
        h = _regf.check_header(path)
        good = bool(h.get("signature_ok")) and bool(h.get("checksum_ok"))
        return {"ok": good, "checksum_ok": bool(h.get("checksum_ok")),
                "seq_primary": h.get("primary_sequence"), "seq_secondary": h.get("secondary_sequence"),
                "detail": "" if good else "base block signature or checksum is wrong"}
    return _regf_fallback(path)


def _gunzip_hash(path: str) -> tuple:
    """(sha256, size) of the decompressed content; raises on a damaged stream."""
    h, n = hashlib.sha256(), 0
    with gzip.open(path, "rb") as g:
        while True:
            b = g.read(1 << 20)
            if not b:
                break
            h.update(b)
            n += len(b)
    return h.hexdigest(), n


def _sqlite_check(head: bytes, size: int) -> str:
    """'' when the header is plausible, else what is wrong."""
    if len(head) < 100:
        return "shorter than the 100-byte header"
    page = struct.unpack_from(">H", head, 16)[0]
    page = 65536 if page == 1 else page
    if page < 512 or page & (page - 1):
        return "page size %d is not valid" % page
    if size % page:
        return "size %d is not a multiple of page size %d" % (size, page)
    return ""


_LOG_SUFFIX = re.compile(r"\.LOG[12]?$", re.I)
NO_LOGS_PREFIX = "dirty hive and no .LOG/.LOG1/.LOG2 of it is in the manifest"


def resolve_dirty_hives(evidence: str, rows: list, res: list) -> None:
    """Second look at every hive reported with NO_LOGS_PREFIX. The listing decides: when no live
    sibling <name>.LOG/.LOG1/.LOG2 exists on the volume there was nothing to collect and the row
    becomes ok; when siblings exist the row stays bad and names them. A volume without a listing
    leaves the row bad."""
    pend = {}
    for r, out_row in zip(rows, res):
        if out_row["result"] == "bad" and str(out_row["detail"]).startswith(NO_LOGS_PREFIX):
            pend.setdefault(r.get("volume") or "", []).append((r, out_row))
    if not pend:
        return
    vols = dict((v["id"], v) for v in volumes_of(evidence))
    for vid, items in pend.items():
        v = vols.get(vid)
        if v is None or not os.path.isfile(_layout.listing_tsv(evidence, vid)):
            for _r, o in items:
                o["detail"] += "; volume %s has no listing, so it cannot be said whether logs exist" % vid
            continue
        ntfs = _match.is_ntfs(v)
        want = {}
        for r, o in items:
            src = r.get("src_path") or ""
            prefix = _match.volume_prefix(r.get("mount") or "", ntfs)
            rel = src[len(prefix):] if prefix and src.startswith(prefix + "/") else src
            for name in (src, rel):
                for suf in (".LOG", ".LOG1", ".LOG2"):
                    k = name + suf
                    want.setdefault(k.lower() if ntfs else k, []).append(o)
            o["_found"] = []
        for row in _match.iter_listing(evidence, vid):
            if not _match.is_live_file(row):
                continue
            for name in _match.names_of(row):
                for o in want.get(name.lower() if ntfs else name, ()):
                    if name not in o["_found"]:
                        o["_found"].append(name)
        for _r, o in items:
            found = o.pop("_found")
            seq = o["detail"][len(NO_LOGS_PREFIX):]
            if found:
                o["detail"] = "%s%s; these live transaction logs exist on the volume and were not collected: %s" % (
                    NO_LOGS_PREFIX, seq, ", ".join(sorted(found)))
            else:
                o["result"] = "ok"
                o["detail"] = "dirty hive; no transaction log exists on the volume" + seq


def structure_row(evidence: str, row: dict, log_sources: set) -> tuple:
    """(kind, result, detail) for one manifest row."""
    dest = row.get("dest") or ""
    try:
        full = _common.safe_join(evidence, dest)
    except ValueError:
        return "path", "bad", "destination leaves the evidence root"
    if not dest or os.path.islink(full) or not os.path.isfile(full):
        return "file", "bad", "destination file is missing or not a regular file"
    size = os.path.getsize(full)
    bw = to_int(row.get("bytes_written"))
    if bw is None or bw != size:
        return "size", "bad", "file is %d bytes, manifest bytes_written is %s" % (size, row.get("bytes_written"))
    if not size_explained(row):
        return "size", "bad", "bytes_written %d differs from size_listing %s and no note explains it" % (
            bw, row.get("size_listing"))
    src = row.get("src_path") or ""
    gz = note_value(row, "gzip:")
    with open(full, "rb") as f:
        head = f.read(100)
    try:
        if gz is not None:
            want = gz.split(":")
            digest, n = _gunzip_hash(full)
            if len(want) != 2 or digest != want[0] or str(n) != want[1]:
                return "gzip", "bad", "decompressed content does not match the note (%d bytes)" % n
            return "gzip", "ok", "decompressed %d bytes, sha256 equal to the note" % n
        if head[:8] == b"ElfFile\x00" or src.lower().endswith(".evtx"):
            r = evtx_check(full)
            detail = "chunks %s, bad chunks %s, records %s, %s .. %s" % (
                r.get("chunks"), r.get("bad_chunks"), r.get("records"),
                r.get("first_time") or "-", r.get("last_time") or "-")
            if r.get("detail"):
                detail += "; " + str(r.get("detail"))
            if size == 0:
                return "evtx", "bad", "event log is empty"
            good = bool(r.get("ok")) and bool(r.get("header_ok", True)) and not r.get("bad_chunks")
            return "evtx", "ok" if good else "bad", detail
        if head[:4] == b"regf":
            if _LOG_SUFFIX.search(src):
                return "regf-log", "ok", "transaction log, signature present"
            r = regf_check(full)
            sp, ss = r.get("seq_primary"), r.get("seq_secondary")
            if not r.get("checksum_ok") or (not r.get("ok") and sp == ss):
                return "regf", "bad", "base block checksum mismatch" if not r.get("checksum_ok") \
                    else str(r.get("detail") or "hive check failed")
            if sp != ss:
                key = (row.get("volume"), src.lower())
                logs = [s for s in (".log1", ".log2", ".log") if (key[0], key[1] + s) in log_sources]
                if logs:
                    return "regf", "ok", "sequence %s/%s differ (hive was in use); transaction logs collected: %s" % (
                        sp, ss, ",".join(logs))
                return "regf", "bad", NO_LOGS_PREFIX + " (sequence %s/%s differ)" % (sp, ss)
            return "regf", "ok", "checksum ok, sequence %s" % sp
        if head[:16] == b"SQLite format 3\x00":
            why = _sqlite_check(head, size)
            return "sqlite", "bad" if why else "ok", why or "header ok"
        if head[:2] == b"\x1f\x8b" and src.lower().endswith((".gz", ".tgz")):
            digest, n = _gunzip_hash(full)
            return "gzip-source", "ok", "decompresses to %d bytes" % n
    except (OSError, EOFError, zlib.error, struct.error, ValueError) as x:
        return "structure", "bad", "check raised %s" % type(x).__name__
    return "file", "ok", "%d bytes" % size


def is_unverified(row: dict) -> bool:
    """Content read back from a deleted record: the clusters or blocks may since have been
    reused, so nothing about it is verified."""
    return row.get("state") == "deleted" or UNVERIFIED_NOTE in notes_of(row)


def structure_results(evidence: str, rows: list, tick=None) -> list:
    """One {dest, kind, result, detail} per manifest row; result is ok, bad, skipped or
    unverified. The one implementation `verify.py structure` and the gate both use."""
    logs = set((r.get("volume"), (r.get("src_path") or "").lower()) for r in rows
               if _LOG_SUFFIX.search(r.get("src_path") or ""))
    res = []
    for i, r in enumerate(rows):
        kind, result, detail = structure_row(evidence, r, logs)
        res.append({"dest": r.get("dest"), "kind": kind, "result": result, "detail": detail})
        if tick is not None:
            tick.tick(i + 1)
    resolve_dirty_hives(evidence, rows, res)
    for r, o in zip(rows, res):
        if o["result"] == "ok" and is_unverified(r):
            o["result"] = "unverified"
            o["detail"] = "read back from a deleted record, not verified; " + str(o["detail"])
    return res


def cmd_structure(args) -> int:
    e = args.evidence
    if not os.path.isfile(_layout.manifest(e)):
        _layout.die("no MANIFEST.tsv in %s" % e)
    rows = read_rows(_layout.manifest(e))
    res = structure_results(e, rows, _common.Ticker("structure", len(rows)))
    counts = {"ok": 0, "bad": 0, "skipped": 0, "unverified": 0}
    for o in res:
        counts[o["result"]] = counts.get(o["result"], 0) + 1
        if o["result"] == "bad":
            out("bad  %s  %s: %s" % (o["kind"], o["dest"], o["detail"]))
    os.makedirs(_layout.verify_dir(e), exist_ok=True)
    _common.write_tsv(_layout.structure_tsv(e), _layout.STRUCTURE_COLUMNS, res)
    src = checker_sources()
    out("structure: %d rows, %d ok, %d bad, %d unverified (content read back from deleted records: its "
        "structure may look right and still be another file's data) (hive check: %s, event log check: %s) -> %s" % (
            len(rows), counts["ok"], counts["bad"], counts["unverified"], src["regf"], src["evtx"],
            _layout.structure_tsv(e)))
    return 1 if counts["bad"] else 0


# --------------------------------------------------------------------------- re-extraction

def _hash_stream(stream, start: int, length: int) -> tuple:
    h, pos, end = hashlib.sha256(), start, start + length
    while pos < end:
        b = stream.read(pos, min(1 << 20, end - pos))
        if not b:
            break
        h.update(b)
        pos += len(b)
    return h.hexdigest(), pos - start


def reextract_expectation(row: dict, stream_size: int) -> tuple:
    """(expected sha256, start, length) describing how extraction stored this row."""
    want = row.get("sha256") or ""
    target = to_int(row.get("bytes_written"))
    gz = note_value(row, "gzip:")
    if gz is not None:
        parts = gz.split(":")
        want = parts[0]
        target = to_int(parts[1]) if len(parts) > 1 else None
    tail = to_int(note_value(row, "tail:"))
    init = to_int(note_value(row, "initialized:"))
    if tail is not None:
        start = max(0, stream_size - tail)
        return want, start, stream_size - start
    if init is not None and init < stream_size and target == init:
        return want, 0, init
    return want, 0, stream_size


def reextract_skip_reason(row: dict) -> str:
    if row.get("volume") == _layout.COMPANION_VOLUME:
        return "companion-file"                  # a file beside the image, not read from a volume
    notes = notes_of(row)
    for n in notes:
        if n.startswith(NO_REEXTRACT_NOTES):
            return "note " + n.split(":")[0]
    if row.get("class") == "raw":
        return "raw object"
    if row.get("state") not in ("", "live", None):
        return "deleted record" if row.get("state") == "deleted" else "not a live file (%s)" % row.get("state")
    if to_int(row.get("id")) is None:
        return "no record id"
    return ""


def reextract_owed(e: str, rows: list, eligible: list) -> list:
    """Indexes of manifest rows whose last re-extraction (same MANIFEST.tsv) was `no` or an error."""
    prev = _common.read_json(_layout.reextract_json(e), None)
    try:
        if not isinstance(prev, dict) or prev.get("manifest_sha256") != _common.sha256_file(_layout.manifest(e)):
            return []
    except OSError:
        return []
    bad = set()
    for r in read_rows(_layout.reextract_tsv(e)):
        verdict = r.get("match") or ""
        if verdict == "no" or verdict.startswith("error"):
            bad.add((r.get("volume"), r.get("id"), r.get("path"), r.get("manifest_sha256")))
    if not bad:
        return []
    return [i for i in eligible
            if (rows[i].get("volume"), rows[i].get("id"), rows[i].get("src_path"), rows[i].get("sha256")) in bad]


def cmd_reextract(args) -> int:
    e = args.evidence
    case = _layout.load_case(e)
    if not os.path.isfile(_layout.manifest(e)):
        _layout.die("no MANIFEST.tsv in %s" % e)
    rows = read_rows(_layout.manifest(e))
    results, eligible = [], []
    for i, r in enumerate(rows):
        why = reextract_skip_reason(r)
        if why:
            results.append((i, r, "", "skipped:" + why))
        else:
            eligible.append(i)
    seed = args.seed if args.seed is not None else int.from_bytes(os.urandom(6), "big")
    sample = sorted(random.Random(seed).sample(eligible, min(max(args.sample, 0), len(eligible))))
    # A row that differed or could not be read in an earlier run on this same manifest is read
    # again every time: drawing another sample does not make a bad result go away.
    owed = reextract_owed(e, rows, eligible)
    if owed:
        sample = sorted(set(sample) | set(owed))
        out("reextract: %d row(s) that failed in an earlier run on this manifest are read again" % len(owed))

    import _vmdk
    import _volumes
    disks = []
    try:
        for p in _layout.disk_entry_points(case):
            disks.append(_vmdk.open_disk(p))
        vols = dict((v.id, v) for v in _volumes.scan(disks))
    except (OSError, ValueError) as x:
        for d in disks:
            d.close()
        _layout.die("cannot open the image: %s" % x)
    readers = {}

    def reader(vid: str):
        if vid not in readers:
            v = vols.get(vid)
            fs = None
            if v is not None and v.supported:
                if v.fstype == "ntfs":
                    import _ntfs
                    fs = ("ntfs", _ntfs.NTFS(v))
                elif v.fstype == "xfs":
                    import _xfs
                    fs = ("ext", _xfs.XfsFS(v))
                else:
                    import _ext
                    fs = ("ext", _ext.ExtFS(v))
            readers[vid] = fs
        return readers[vid]

    matched = mismatched = errors = 0
    tick = _common.Ticker("reextract", len(sample))
    for n, i in enumerate(sample):
        r = rows[i]
        got, verdict = "", ""
        try:
            fs = reader(r.get("volume") or "")
            if fs is None:
                verdict = "error:volume-not-readable"
            else:
                if fs[0] == "ntfs":
                    s = fs[1].open(int(r["id"]), r.get("stream") or "")
                else:
                    s = fs[1].open(int(r["id"]))
                flags = set(getattr(s, "flags", ()) or ())
                if flags & set(("wof", "encrypted")):
                    verdict = "skipped:stream is " + ",".join(sorted(flags & set(("wof", "encrypted"))))
                else:
                    want, start, length = reextract_expectation(r, s.size)
                    got, done = _hash_stream(s, start, length)
                    if done != length:
                        verdict = "error:short-read"
                    else:
                        verdict = "yes" if got == want else "no"
        except Exception as x:                    # any reader failure is a result, not a crash
            verdict = "error:" + type(x).__name__
        if verdict == "yes":
            matched += 1
        elif verdict == "no":
            mismatched += 1
            out("MISMATCH  %s %s %s" % (r.get("volume"), r.get("id"), r.get("src_path")))
        elif verdict.startswith("error"):
            errors += 1
            out("ERROR     %s %s %s (%s)" % (r.get("volume"), r.get("id"), r.get("src_path"), verdict))
        results.append((i, r, got, verdict))
        tick.tick(n + 1)
    for d in disks:
        d.close()
    results.sort(key=lambda t: t[0])
    os.makedirs(_layout.verify_dir(e), exist_ok=True)
    _common.write_tsv(_layout.reextract_tsv(e), _layout.REEXTRACT_COLUMNS, (
        {"volume": r.get("volume"), "id": r.get("id"), "path": r.get("src_path"),
         "manifest_sha256": r.get("sha256"), "reextract_sha256": got, "match": verdict}
        for _i, r, got, verdict in results))
    summary = {
        "seed": seed, "sample_requested": args.sample, "manifest_rows": len(rows),
        "eligible": len(eligible), "sampled": len(sample), "matched": matched,
        "mismatched": mismatched, "errors": errors,
        "skipped": sum(1 for t in results if t[3].startswith("skipped")),
        "manifest_sha256": _common.sha256_file(_layout.manifest(e)), "generated": _common.now_utc(),
        "eligibility": REEXTRACT_ELIGIBILITY,
    }
    _common.write_json_atomic(_layout.reextract_json(e), summary)
    out("reextract: seed %d, %d of %d eligible rows re-read, %d match, %d differ, %d errors -> %s" % (
        seed, len(sample), len(eligible), matched, mismatched, errors, _layout.reextract_tsv(e)))
    return 1 if (mismatched or errors) else 0


# --------------------------------------------------------------------------- coverage

def collected_keys(evidence: str) -> set:
    """(volume, id) of every live entry whose content is accounted for, for the coverage check.

    The rule: a file changed in the incident window is covered by
      - a manifest row for its unnamed data stream, in any class. That includes class `raw`
        rows that carry a record id ($MFT, $LogFile, the ext journal): the row holds that
        entry's content. A raw row saved with `tail:` holds only the end and does not count.
      - a hash-only.tsv row (content hashed, not copied).
    Not covered by: a row for a named stream (ADS, $UsnJrnl:$J), which is other content than the
    file's own; a raw row without a record id (boot region, gap, swap, whole volume), which is
    not a listing entry; a row of a deleted record."""
    keys = set()
    for r in read_rows(_layout.manifest(evidence)):
        if r.get("state") not in ("", "live") or r.get("stream") or not r.get("id"):
            continue
        if r.get("class") == "raw" and note_value(r, "tail:") is not None:
            continue
        keys.add((r.get("volume"), r.get("id")))
    for r in read_rows(_layout.hash_only(evidence)):
        keys.add((r.get("volume"), r.get("id")))
    return keys


def manifest_keys(evidence: str) -> set:
    """(volume, id) of live entries whose content is in the evidence set (collected_keys
    without the hash-only rows). A file in collected_keys but not here was hashed, not copied."""
    keys = set()
    for r in read_rows(_layout.manifest(evidence)):
        if r.get("state") not in ("", "live") or r.get("stream") or not r.get("id"):
            continue
        if r.get("class") == "raw" and note_value(r, "tail:") is not None:
            continue
        keys.add((r.get("volume"), r.get("id")))
    return keys


def load_exclusions(evidence: str, volumes: list) -> dict:
    """volume id -> [(regex, exclusion row)]"""
    ntfs = set(v["id"] for v in volumes if _match.is_ntfs(v))
    res = {}
    for r in read_rows(_layout.exclusions_tsv(evidence)):
        vid = r.get("volume") or ""
        try:
            rx = _common.compile_glob(r.get("path") or "", vid in ntfs)
        except (ValueError, re.error):
            continue
        r["files"] = 0
        res.setdefault(vid, []).append((rx, r))
    return res


def coverage_scan(evidence: str, volume: dict, window: tuple, keys: set, exclusions: dict,
                  on_row=None, copied: set = None) -> tuple:
    """Apply the window rule to one listing. Returns (uncovered rows, stats).
    `on_row(row)` is called for every listing row (lets the gate reuse the pass)."""
    vid = volume["id"]
    excl = exclusions.get(vid, [])
    stats = {"entries": 0, "live_files": 0, "in_window": 0, "covered": 0, "excluded": 0,
             "uncovered": 0, "atime_only": 0, "hash_only": 0, "hash_only_bytes": 0}
    uncovered = []
    for row in _match.iter_listing(evidence, vid):
        stats["entries"] += 1
        if on_row is not None:
            on_row(row)
        if window is None or not _match.is_live_file(row):
            continue
        stats["live_files"] += 1
        hit, ahit = _match.times_in_window(row, window[0], window[1])
        if not hit:
            if ahit:
                stats["atime_only"] += 1
            continue
        stats["in_window"] += 1
        if (vid, row.get("id")) in keys:
            stats["covered"] += 1
            if copied is not None and (vid, row.get("id")) not in copied:
                stats["hash_only"] += 1               # accounted for, but its content was not kept
                stats["hash_only_bytes"] += to_int(row.get("size"), 0)
            continue
        done = False
        for rx, xrow in excl:
            if any(rx.match(n) for n in _match.names_of(row)):
                xrow["files"] += 1
                done = True
                break
        if done:
            stats["excluded"] += 1
            continue
        stats["uncovered"] += 1
        uncovered.append({"volume": vid, "id": row.get("id"), "path": row.get("path"),
                          "size": row.get("size"), "times_in_window": ",".join(hit),
                          "reason": "not in MANIFEST.tsv, not in hash-only.tsv, not excluded"})
    return uncovered, stats


def cmd_coverage(args) -> int:
    e = args.evidence
    case = _layout.load_case(e)
    window = _match.window_of(case)
    if window is None:
        out("FAIL coverage: case.json has no usable incident window (intake.py set --window-start ... --window-end ...)")
        return 1
    vols = listed_volumes(e)
    if not vols:
        out("FAIL coverage: no listing found under %s" % _layout.listing_dir(e))
        return 1
    keys = collected_keys(e)
    copied = manifest_keys(e)
    excl = load_exclusions(e, vols)
    rows, per_vol = [], {}
    for v in vols:
        unc, stats = coverage_scan(e, v, window, keys, excl, None, copied)
        rows.extend(unc)
        per_vol[v["id"]] = stats
    os.makedirs(_layout.verify_dir(e), exist_ok=True)
    _common.write_tsv(_layout.coverage_tsv(e), _layout.COVERAGE_COLUMNS, rows)
    used = [{"volume": x.get("volume"), "path": x.get("path"), "decided_by": x.get("decided_by"),
             "reason": x.get("reason"), "files": x["files"]} for lst in excl.values() for _rx, x in lst]
    totals = {}
    for st in per_vol.values():
        for k, n in st.items():
            totals[k] = totals.get(k, 0) + n
    _common.write_json_atomic(_layout.coverage_summary_json(e), {
        "window": case.get("incident_window"), "per_volume": per_vol, "totals": totals,
        "exclusions": used, "generated": _common.now_utc()})
    for vid in sorted(per_vol):
        st = per_vol[vid]
        out("%s: %d live files, %d changed in window: %d accounted for (%d of them hashed only, %d bytes not "
            "copied), %d excluded, %d NOT covered; %d with only an access time in the window (counted, not "
            "required)" % (vid, st["live_files"], st["in_window"], st["covered"], st["hash_only"],
                           st["hash_only_bytes"], st["excluded"], st["uncovered"], st["atime_only"]))
    out("coverage: %d uncovered -> %s" % (len(rows), _layout.coverage_tsv(e)))
    return 1 if rows else 0


def cmd_exclude(args) -> int:
    e = args.evidence
    vols = volumes_of(e)
    if args.volume not in set(v["id"] for v in vols):
        _layout.die("volume %s is not in volumes.json; exclusions are per volume" % args.volume)
    if not args.path.startswith("/"):
        _layout.die("--path is a glob over listing paths and must start with '/'")
    try:
        _common.compile_glob(args.path)
    except (ValueError, re.error) as x:
        _layout.die("bad glob: %s" % x)
    if not re.search(r"[^*?/{},\\]", args.path):
        _layout.die("refusing an exclusion made only of wildcards (%s): name what is excluded" % args.path)
    reason = args.reason.strip()
    if len(reason) < 8:
        _layout.die("--reason must say why (at least 8 characters)")
    for r in read_rows(_layout.exclusions_tsv(e)):
        if r.get("volume") == args.volume and r.get("path") == args.path:
            out("already excluded: %s %s (%s)" % (args.volume, args.path, r.get("decided_by")))
            return 0
    os.makedirs(_layout.verify_dir(e), exist_ok=True)
    with _common.TsvWriter(_layout.exclusions_tsv(e), _layout.EXCLUSION_COLUMNS, append=True) as w:
        w.write({"volume": args.volume, "path": args.path, "reason": reason,
                 "decided_by": args.decided_by, "recorded_at": _common.now_utc()})
    out("recorded exclusion %s %s (decided by %s). Run `verify.py coverage` again." % (
        args.volume, args.path, args.decided_by))
    if args.decided_by == "user":
        out("note: `user` means the user decided this in the conversation; the gate lists every exclusion for them.")
    return 0


# --------------------------------------------------------------------------- all

def cmd_all(args) -> int:
    e = args.evidence
    _common.stage_start(e, "verify")
    steps = [("structure", cmd_structure), ("reextract", cmd_reextract), ("coverage", cmd_coverage),
             ("sums", cmd_sums), ("image", cmd_image)]
    results = {}
    args.check = False
    for name, fn in steps:
        out("== %s" % name)
        try:
            results[name] = fn(args)
        except SystemExit as x:
            results[name] = x.code if isinstance(x.code, int) else 2
    worst = max(results.values())
    out("== summary: " + ", ".join("%s %s" % (n, {0: "ok", 1: "FAILED"}.get(results[n], "ERROR"))
                                    for n, _f in steps))
    if not args.rehash:
        out("note: the gate needs `verify.py image --rehash` run after the last change to MANIFEST.tsv.")
    arts = [os.path.relpath(p, e) for p in (
        _layout.structure_tsv(e), _layout.reextract_tsv(e), _layout.coverage_tsv(e), _layout.sums(e))
        if os.path.exists(p)]
    _common.stage_finish(e, "verify", "done" if worst == 0 else "failed", arts,
                         note=", ".join("%s=%d" % (n, results[n]) for n, _f in steps))
    return worst


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="verify.py", description="Verify an evidence set.")
    sub = ap.add_subparsers(dest="cmd")

    def add(name, fn, help_):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--evidence", required=True)
        sp.add_argument("--allow-git", action="store_true",
                        help="the user confirmed the enclosing git tree ignores the evidence folder")
        sp.set_defaults(fn=fn)
        return sp

    add("structure", cmd_structure, "event logs, hives, sqlite, gzip, byte counts")
    sp = add("reextract", cmd_reextract, "re-read a random sample from the image")
    sp.add_argument("--sample", type=int, default=200)
    sp.add_argument("--seed", type=int, default=None, help="repeat an earlier sample (recorded in reextract.json)")
    add("coverage", cmd_coverage, "incident-window rule against manifest, hash-only and exclusions")
    sp = add("exclude", cmd_exclude, "record a coverage exclusion")
    sp.add_argument("--volume", required=True)
    sp.add_argument("--path", required=True)
    sp.add_argument("--reason", required=True)
    sp.add_argument("--decided-by", required=True, choices=("rule", "user"))
    sp = add("sums", cmd_sums, "build or verify both SHA256SUMS files")
    sp.add_argument("--check", action="store_true")
    sp = add("image", cmd_image, "image files against their intake record")
    sp.add_argument("--rehash", action="store_true")
    sp = add("all", cmd_all, "structure, reextract, coverage, sums, image")
    sp.add_argument("--sample", type=int, default=200)
    sp.add_argument("--seed", type=int, default=None)
    sp.add_argument("--rehash", action="store_true")
    return ap


def main(argv=None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    if not getattr(args, "fn", None):
        ap.print_usage(sys.stderr)
        return 2
    args.evidence = _layout.check_evidence_root(args.evidence, allow_git=args.allow_git)
    try:
        return args.fn(args)
    except OSError as x:
        sys.stderr.write("error: %s: %s\n" % (type(x).__name__, x))
        return 2


if __name__ == "__main__":
    sys.exit(_common.logged_main("verify.py", main))
