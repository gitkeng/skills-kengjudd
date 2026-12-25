"""A bundle as it came back: copied out safely, compared with its manifest, its control files read.

Whoever controls the host wrote every byte of a bundle. Nothing here runs, follows or expands
anything a bundle holds. A refusal says which member, row or line it is about and never
quotes it. The words and forms below are those of the format lha-bundle/1: a line of any
other form refuses the file, a record with any other word marks the bundle incomplete.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import os
import re
import stat
import unicodedata
from collections import namedtuple

import view
from . import core, kit

FORMATS = ("lha-bundle/1",)
NAME = re.compile(r"b([0-9a-f]{8})-(s0|s1|s2-[1-9][0-9]?)")
HAND_TAG = "h00-tag.txt"

# JUDGEMENT: more than any budget of a ticket allows a run to write.
MAX_FILES = 20_000
SLACK = 16 * 1024 * 1024                 # control files and headers beside the ticket's write budgets
MAX_CONTROL = 64 * 1024 * 1024           # one control file
MAX_OUTPUT = 64 * 1024 * 1024            # one step output a parser loads
MAX_PAX = 64 * 1024

HEX = {"sha256": 64, "sha1": 40, "md5": 32}
CONTROL = ("RUNINFO.txt", "STEPS.tsv", "TRACE.tsv", "FILES.tsv", "WITHHELD.tsv", "SENTINEL1.txt", "SENTINEL2.txt")
KINDS_OF_FILE = {"raw": ("cmd", "out", "err", "partial"), "files": ("bin", "hex"),
                 "logs": ("bin", "gz", "tar", "export", "evtx", "xml", "txt")}

Refused = core.Refused


# ------------------------------------------------------------------ steps

RUNNER = frozenset(kit.FIXED_STEPS) | frozenset(kit.WIN_FIXED_STEPS)
KEEP = tuple(i for i, (group, _s) in kit.FIXED_STEPS.items() if group == "preserve")
# Steps a run makes only sometimes. Their absence is said and is no sign of interference.
# OPEN(D): whether a keep- step with nothing to keep gets a record is in no text.
SOMETIMES = frozenset(KEEP) | {"p-delcopy", "e-earlier"}
NO_RECORD = ("run-pack",)
# Two start-up checks need the output folder, so their records stand behind the first steps of the prelude.
_LATE_START = ("run-cap-dd", "run-cap-tar")


def expected_steps(package_kit, spec, mode: str) -> list:
    """The id of every step a complete run has a record for, in the order of the records."""
    order = [s.id for s in package_kit.order(spec, mode) if s.id not in SOMETIMES and s.id not in NO_RECORD]
    if isinstance(package_kit, kit.WindowsKit):
        return order
    first = [i for i in ("s0-proc", "s0-sock") if i in order]
    order = first + [i for i in order if i not in first and i not in _LATE_START]
    at = order.index("pre-audit-rules") + 1
    return order[:at] + list(_LATE_START) + order[at:]


# -------------------------------------------------------- names of members

def _clean_parts(name: str, what: str, most: int) -> list:
    """The parts of a member or manifest path; refuses a path that could leave the tree."""
    name = name.replace("\\", "/")
    if name.startswith("/") or re.match(r"[A-Za-z]:", name):
        raise Refused("%s: an absolute path" % what)
    parts = name.split("/")
    while len(parts) > 1 and parts[0] == ".":
        parts = parts[1:]
    if ".." in parts:
        raise Refused("%s: a path that climbs out of the bundle" % what)
    if "" in parts or "." in parts:
        raise Refused("%s: a path with an empty part" % what)
    if len(parts) > most:
        raise Refused("%s: a path deeper than a bundle has" % what)
    if any(not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", p) for p in parts):
        raise Refused("%s: a name with a character that no runner writes" % what)
    return parts


def _fold(name: str) -> str:
    """Two names of one fold may be one file on some disk."""
    return unicodedata.normalize("NFKC", name).casefold()


def place(rel: str, known) -> tuple:
    """(step id, part) a file below raw/, files/ or logs/ belongs to, or None."""
    folder, _, name = rel.partition("/")
    stem, _, ext = name.rpartition(".")
    if ext not in KINDS_OF_FILE.get(folder, ()):
        return None
    if stem in known:
        return stem, 0
    step, _, n = stem.rpartition("-")
    return (step, int(n)) if step in known and re.fullmatch(r"[1-9]\d{0,3}", n) else None


# ------------------------------------------------------------- unpacking

Limits = namedtuple("Limits", "total files")


def limits_of(ticket: dict) -> Limits:
    """What a run of this ticket may have written, with room for the control files."""
    return Limits((int(ticket["max-out-kib"]) + int(ticket["max-preserve-kib"])) * 1024 + SLACK, MAX_FILES)


class _Copy:
    """Members written one by one below a new empty folder, under the limits; no link is made or followed."""

    def __init__(self, dest: str, limits: Limits, top: str):
        self.dest, self.limits, self.top = dest, limits, top
        self.seen, self.files, self.total, self.count = set(), {}, 0, 0

    def member(self, name: str, is_dir: bool, size: int, chunks) -> None:
        self.count += 1
        what = "member %d" % self.count
        if self.count > self.limits.files:
            raise Refused("the bundle has more than %d members" % self.limits.files)
        name = name.replace("\\", "/")
        name = name[:-1] if is_dir and name.endswith("/") else name
        name = name[2:] if name.startswith("./") else name
        if _fold(name) in self.seen:
            raise Refused("%s: its name stands twice, or differs from another only in letter case or in how it is encoded" % what)
        self.seen.add(_fold(name))
        parts = _clean_parts(name, what, 3)
        if parts[0] != self.top or (len(parts) == 1 and not is_dir):
            raise Refused("%s: something stands beside the one bundle folder" % what)
        parts = parts[1:]
        folders = parts if is_dir else parts[:-1]
        if len(folders) > 1 or folders and folders[0] not in KINDS_OF_FILE:
            raise Refused("%s: a folder that a bundle does not have" % what)
        if is_dir:
            core.make_dir(os.path.join(self.dest, *parts))
            return
        too_large = Refused("the bundle is larger than its ticket allows (%d bytes)" % self.limits.total)
        if self.total + size > self.limits.total:
            raise too_large
        core.make_dir(os.path.join(self.dest, *parts[:-1]))
        digest, got = hashlib.sha256(), 0
        fd = os.open(os.path.join(self.dest, *parts), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as fh:
            for data in chunks:
                got += len(data)
                if self.total + got > self.limits.total:
                    raise too_large
                digest.update(data)
                fh.write(data)
        if got != size:
            raise Refused("%s changed while it was read, or is cut" % what)
        self.total += got
        self.files["/".join(parts)] = (got, digest.hexdigest())


def _exactly(src, n: int) -> bytes:
    data = src.read(n)
    if len(data) != n:
        raise Refused("the archive is cut, damaged, or expands beyond the limits")
    return data


def _octal(field: bytes) -> int:
    text = field.split(b"\0", 1)[0].strip(b" ")
    if not re.fullmatch(rb"[0-7]{0,12}", text):
        raise Refused("the archive has a header that cannot be read")
    return int(text or b"0", 8)


def _pax_path(data: bytes) -> str:
    """The member name an extended header gives, or ''. One that names a link, a size or a hole is refused."""
    path = ""
    while data:
        m = re.match(rb"([1-9]\d{0,6}) ", data)
        record = data[:int(m.group(1))] if m else b""
        key, eq, value = record[m.end():].partition(b"=") if m else (b"", b"", b"")
        if not eq or not record.endswith(b"\n") or len(record) != int(m.group(1)):
            raise Refused("the archive has an extended header that cannot be read")
        if key in (b"linkpath", b"size") or key.startswith(b"GNU.sparse"):
            raise Refused("the archive has an extended header that a bundle does not have")
        if key == b"path":
            path = value[:-1].decode("utf-8", "surrogateescape")
        data = data[len(record):]
    return path


def _tar_members(src):
    """(name, is a folder, size) of each member. The caller reads exactly size bytes before the next one.

    Written for this one use: the archive library follows links, sizes and sparse maps that a bundle never has.
    """
    long_name = ""
    while True:
        head = _exactly(src, 512)
        if head == b"\0" * 512:
            _exactly(src, 512)
            for chunk in iter(lambda: src.read(65536), b""):
                if chunk.strip(b"\0"):
                    raise Refused("data stands behind the end of the archive")
            return
        if _octal(head[148:156]) != sum(head[:148]) + 256 + sum(head[156:]):
            raise Refused("the archive has a header with a wrong checksum")
        kind, size = head[156:157], _octal(head[124:136])
        if kind in (b"L", b"x"):
            if size > MAX_PAX:
                raise Refused("the archive has an extended header that is too long")
            data = _exactly(src, size)
            _exactly(src, -size % 512)
            long_name = data.rstrip(b"\0").decode("utf-8", "surrogateescape") if kind == b"L" else _pax_path(data) or long_name
            continue
        if kind not in (b"0", b"\0", b"5"):
            raise Refused("the archive holds a link, a device or another member that is neither a file nor a folder")
        name = head[:100].split(b"\0", 1)[0]
        if head[257:263] == b"ustar\0" and head[345:346] != b"\0":
            name = head[345:500].split(b"\0", 1)[0] + b"/" + name
        yield long_name or name.decode("utf-8", "surrogateescape"), kind == b"5", size
        _exactly(src, -size % 512)
        long_name = ""


def _chunks(src, size: int):
    while size > 0:
        data = _exactly(src, min(size, 1024 * 1024))
        size -= len(data)
        yield data


def _open_archive(path: str, limits: Limits) -> tuple:
    """(the file, the stream of its expanded bytes, the limited stream or None)."""
    fh = os.fdopen(view.open_regular(path), "rb")
    size = os.fstat(fh.fileno()).st_size
    if size > limits.total + 1024 * limits.files:
        fh.close()
        raise Refused("the archive is larger than its ticket allows (%d bytes)" % limits.total)
    packed = fh.read(2) == b"\x1f\x8b"
    fh.seek(0)
    if not packed:
        return fh, fh, None
    # The stream may expand to the files, their headers and the padding behind them.
    limited = view.LimitedStream(gzip.GzipFile(fileobj=fh), size, max_expanded=limits.total + 2048 * limits.files)
    return fh, io.BufferedReader(limited, 1024 * 1024), limited


def top_name(path: str) -> str:
    """The name of the bundle folder: of the folder itself, or of the first member of an archive."""
    info = os.lstat(path)
    text = ""
    if stat.S_ISDIR(info.st_mode):
        tag = os.path.join(path, HAND_TAG)
        text = core.read_bytes(tag, 200).decode("ascii", "replace").strip() if os.path.lexists(tag) \
            else os.path.basename(os.path.realpath(path))
    elif stat.S_ISREG(info.st_mode):
        fh, src, _limited = _open_archive(path, Limits(view.MAX_EXPANDED * 4, MAX_FILES))
        with fh:
            first = next(_tar_members(src), ("", False, 0))[0].replace("\\", "/")
            text = next((p for p in first.split("/") if p not in ("", ".")), "")
    else:
        raise Refused("the bundle is neither a file nor a folder")
    if not NAME.fullmatch(text):
        raise Refused("this is no bundle: its top folder is not named b<8 hex digits>-<stage>"
                      " (give the bundle folder itself, not the output folder around it)")
    return text


def unpack(path: str, dest: str, limits: Limits) -> dict:
    """Copy an archive or a folder into the new empty folder dest; returns what was copied.

    Nothing keeps its mode, owner or time; nothing outside dest is written; on a refusal the
    caller removes dest.
    """
    top = top_name(path)
    copy = _Copy(dest, limits, top)
    if stat.S_ISDIR(os.lstat(path).st_mode):
        _copy_folder(path, copy, top, 0)
        return {"form": "folder", "files": copy.files, "archive_sha256": None, "archive_bytes": None}
    fh, src, limited = _open_archive(path, limits)
    with fh:
        for name, is_dir, size in _tar_members(src):
            if is_dir and size:
                raise Refused("the archive holds a folder with content")
            copy.member(name, is_dir, size, _chunks(src, size))
        if limited is not None and limited.stopped:
            raise Refused("data stands behind the end of the compressed stream, or it is damaged")
        return {"form": "archive", "files": copy.files, "archive_sha256": view.sha256_file(fh),
                "archive_bytes": os.fstat(fh.fileno()).st_size}


def _copy_folder(path: str, copy: _Copy, below: str, depth: int) -> None:
    for name in sorted(os.listdir(path)):
        full = os.path.join(path, name)
        info = os.lstat(full)
        if stat.S_ISDIR(info.st_mode):
            copy.member("%s/%s/" % (below, name), True, 0, ())
            _copy_folder(full, copy, "%s/%s" % (below, name), depth + 1)
        elif stat.S_ISREG(info.st_mode):
            with os.fdopen(view.open_regular(full), "rb") as fh:
                size = os.fstat(fh.fileno()).st_size
                copy.member("%s/%s" % (below, name), False, size, iter(lambda: fh.read(1024 * 1024), b""))
        else:
            raise Refused("the folder holds a link, a device or another entry that is neither a file nor a folder")


# ---------------------------------------------------------------- manifest

def _control_lines(data: bytes, what: str) -> tuple:
    """(lines, whether the last line was cut). A byte-order mark and carriage returns are taken off."""
    if data[:3] == b"\xef\xbb\xbf":
        data = data[3:]
    data = data.replace(b"\r\n", b"\n")
    bad = re.search(rb"[^\t\n\x20-\x7e]", data)
    if bad:
        raise Refused("%s line %d: a byte that no control file has" % (what, data.count(b"\n", 0, bad.start()) + 1))
    lines = data.decode("ascii").split("\n")
    cut = lines.pop() != ""
    return lines, cut


def parse_manifest(data: bytes, algorithm: str, what: str) -> dict:
    """{path in the tree: hash}. Hash digits may be upper case or stand in spaced pairs, paths may use backslashes."""
    lines, cut = _control_lines(data, what)
    if cut:
        raise Refused("%s is cut: its last line has no end" % what)
    out, folds = {}, set()
    for n, line in enumerate(lines, 1):
        where = "%s row %d" % (what, n)
        m = re.fullmatch(r"\\?((?:[0-9A-Fa-f]{2} ?){%d}) {0,2}\*?([^ ].*)" % (HEX[algorithm] // 2), line)
        if not m:
            raise Refused("%s is not a hash and a path" % where)
        rel = "/".join(_clean_parts(m.group(2), where, 2))
        if _fold(rel) in folds:
            raise Refused("%s lists a path a second time" % where)
        folds.add(_fold(rel))
        out[rel] = m.group(1).replace(" ", "").lower()
    return out


def _hash(path: str, algorithm: str) -> str:
    h = hashlib.new(algorithm)
    with os.fdopen(view.open_regular(path), "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def find_manifest(files: dict, number: str) -> tuple:
    """(file name, algorithm) of MANIFEST or MANIFEST0, or ('', ''). An empty file is none: its tool was missing."""
    found = [("MANIFEST%s.%s" % (number, a), a) for a in HEX if files.get("MANIFEST%s.%s" % (number, a), (0,))[0]]
    if len(found) > 1:
        raise Refused("the bundle holds two manifests of one kind")
    return found[0] if found else ("", "")


def still_written(rel: str) -> bool:
    """Files that are written after the first manifest was made.

    OPEN(D): no text says what the first manifest holds for them. They may lack a row there, and the
    first two may have grown at their end.
    """
    return rel in ("STEPS.tsv", "RUNINFO.txt", "WITHHELD.tsv", "SENTINEL2.txt") or rel.startswith("raw/run-manifest0.") \
        or rel.startswith("MANIFEST")


def _begins_with(path: str, algorithm: str, want: str) -> bool:
    """Whether the first lines of a file, up to some line end, have this hash: the file only grew."""
    h = hashlib.new(algorithm)
    with os.fdopen(view.open_regular(path), "rb") as fh:
        for line in fh:
            h.update(line)
            if h.copy().hexdigest() == want:
                return True
    return False


def _empty_error(rel: str, size: int) -> bool:
    return size == 0 and rel.startswith("raw/") and rel.endswith(".err")


def _against_first(root: str, files: dict, withheld: dict, first: str, algorithm: str) -> list:
    """Files that changed, went or came between the first manifest and the pack."""
    rows = parse_manifest(core.read_bytes(os.path.join(root, first), MAX_CONTROL), algorithm, first)
    changed = []
    for rel, digest in rows.items():
        if rel in withheld:
            same = withheld[rel]["sha256"] in (None, digest) or algorithm != "sha256"
        else:
            same = rel in files and (_hash(os.path.join(root, rel), algorithm) == digest
                                     or still_written(rel) and _begins_with(os.path.join(root, rel), algorithm, digest))
        if not same:
            changed.append(rel)
    return changed + [rel for rel, (size, _s) in files.items()
                      if rel not in rows and not still_written(rel) and not _empty_error(rel, size)]


def _against_final(root: str, files: dict, final: str, algorithm: str, hand: bool) -> int:
    rows = parse_manifest(core.read_bytes(os.path.join(root, final), MAX_CONTROL), algorithm, final)
    for n, (rel, digest) in enumerate(rows.items(), 1):
        # The typed form hashes the manifest too, while the shell had made it and nothing was in it yet.
        if hand and rel.startswith("MANIFEST"):
            continue
        if rel not in files:
            raise Refused("%s row %d names a file that is not in the bundle" % (final, n))
        if _hash(os.path.join(root, rel), algorithm) != digest:
            raise Refused("%s row %d: the file has another hash" % (final, n))
    for n, (rel, (size, _s)) in enumerate(sorted(files.items()), 1):
        if rel not in rows and rel != final and not _empty_error(rel, size) and not (hand and rel.startswith("MANIFEST")):
            raise Refused("file %d of the bundle, in name order, has no row in %s" % (n, final))
    return len(rows)


def verify(root: str, files: dict, withheld: dict, hand: bool) -> dict:
    """Compare the tree with its manifests in both directions; a difference with the one that counts is refused."""
    final, algorithm = find_manifest(files, "")
    first, algorithm0 = find_manifest(files, "0")
    first_withheld = any(r.startswith("MANIFEST0.") for r in withheld)
    out = {"manifest": final or first, "algorithm": algorithm or algorithm0, "first": first, "changed": [], "rows": 0,
           "kind": "hand-typed" if hand else "packed" if final and (first or first_withheld)
           else "packed-late" if final else "streamed" if first else "no-manifest"}
    if first:
        out["changed"] = _against_first(root, files, withheld, first, algorithm0)
        if out["changed"] and not final:
            raise Refused("%d file(s) do not fit %s: changed, missing or without a row" % (len(out["changed"]), first))
        out["rows"] = len(parse_manifest(core.read_bytes(os.path.join(root, first), MAX_CONTROL), algorithm0, first))
    if final:
        out["rows"] = _against_final(root, files, final, algorithm, hand)
    if out["manifest"]:
        out["bytes"], out["sha256"] = files[out["manifest"]]
        out["hash"] = _hash(os.path.join(root, out["manifest"]), out["algorithm"])
    else:                                    # no hash tool on the host: this list is the first one there is
        text = "".join("%s  %s\n" % (sha, rel) for rel, (_n, sha) in sorted(files.items())).encode("ascii")
        out["bytes"], out["sha256"], out["hash"] = len(text), core.sha256_bytes(text), None
    return out


# ------------------------------------------------------------ RUNINFO.txt

_TIME = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"
_X = r"\d{1,9}\.\d\d"
_NS = r"(?:initial|other|unknown)"
_PSI = r"(?: psi-cpu=(?P<psi_cpu>%s) psi-mem=(?P<psi_mem>%s) psi-io=(?P<psi_io>%s))?" % (_X, _X, _X)
GATES = {k: re.compile(v) for k, v in {
    "hostname": r"host=(?P<host>.{0,260}) ticket=(?P<ticket>[A-Za-z0-9._-]{1,253}) match=(?P<match>yes|no)",
    "RUNNING AS": r"uid=(?P<uid>\d+) euid=(?P<euid>\d+) gid=(?P<gid>\d+) caps=(?P<caps>full|partial) nnp=(?P<nnp>\d+|unknown) "
                  r"seccomp=(?P<seccomp>\d+|unknown) context=(?P<context>.{0,260}?) ns-vs-pid1=(?P<ns>same|other|unknown) "
                  r"pidns=(?P<pidns>%s) userns=(?P<userns>%s) hints=(?P<hints>.{0,400})" % (_NS, _NS),
    "audit": r"halt=(?P<halt>yes|no|unknown) halting=(?P<halting>.{1,600}?) actions=(?P<actions>.{1,900}?) "
             r"space_left=(?P<space_left>.{1,64}?) admin_space_left=(?P<admin_space_left>.{1,64}?) -f=(?P<f>0|1|2|unset) "
             r"-e=(?P<e>0|1|2|unset) exec rule: (?P<exec>yes|no) audit=(?P<audit>.{1,64}?) "
             r"log-fs=(?P<log_fs>pending|same|other|none) source=(?P<source>files|kernel)",
    "core": r"pattern=(?P<pattern>.{0,260})",
    "sessions": r"total=(?P<total>\d+|unknown) other=(?P<other>\d+|unknown) waiting=(?P<waiting>\d+|unknown)",
    "preload": r"entries=(?P<entries>\d+) declared=(?P<declared>\d+) undeclared=(?P<undeclared>\d+) "
               r"mapped-outside=(?P<mapped_outside>\d+) deleted=(?P<deleted>\d+)",
    "loader-vars": r"(?P<names>none|[A-Za-z0-9_]{1,40}(?:,[A-Za-z0-9_]{1,40})*)",
    "logind": r"kill-user-processes=(?P<kill>yes|no|unknown)",
    "load": r"(?P<none>not-measured)|cpus=(?P<cpus>\d+) load1=(?P<load1>%s) load-pct=(?P<load_pct>\d+) "
            r"mem-avail-kib=(?P<mem_avail_kib>\d+) mem-total-kib=(?P<mem_total_kib>\d+) over=(?P<over>none|load|mem|both)%s"
            r"(?P<estimate> mem=estimate)?" % (_X, _PSI),
    "workdir": r"owner=(?P<owner>\d+) mode=(?P<mode>[0-7]{3,4}) parents=(?P<parents>root-only|other) mount=(?P<mount>.{1,260}) "
               r"type=(?P<type>[A-Za-z0-9._-]{1,40}) noexec=(?P<noexec>yes|no)",
    "kit": r"bytes=not-checked algorithm=(?P<algorithm>sha1|md5|none)",
    "timer": r"form=(?P<form>fifo|sleep)",
    "clock": r"bracket=(?P<bracket>inside|outside) host=(?P<host>%s) uptime=(?P<uptime>\d+)" % _TIME,
}.items()}
# The gate lines of the Windows runner; hostname, sessions, load and clock have one form on both systems.
WIN_GATES = {k: re.compile(v) for k, v in {
    "elevation": r"elevated=(?P<elevated>yes|no) sid=(?P<sid>S-[0-9-]{3,180}) account=(?P<account>.{1,260})",
    "engine": r"version=(?P<version>[0-9.]{1,40}) mode=(?P<mode>[A-Za-z]{1,40}) policy=(?P<policy>[A-Za-z]{1,40})",
    "audit-fail": r"halt=(?P<halt>yes|no)",
    "inject": r"autorun=(?P<autorun>\d+) debugger=(?P<debugger>\d+) appinit=(?P<appinit>\d+) appcert=(?P<appcert>\d+)",
    "place": r"dir=(?P<dir>.{1,260}) others=(?P<others>none|[A-Za-z0-9,-]{1,400}) type=(?P<type>[A-Za-z0-9]{1,20})",
}.items()}
WIN_GATE_ORDER = ("hostname", "elevation", "engine", "audit-fail", "inject", "sessions", "load", "place", "clock")
_ALL_GATES = dict(GATES, **WIN_GATES)


def gates_of(run: dict) -> tuple:
    """The gate lines a run has to show, by the runner that wrote it."""
    return WIN_GATE_ORDER if any(g["gate"] in WIN_GATES for g in run["gates"]) else tuple(GATES)


_HOSTCLOCK = re.compile(r"utc=(?P<utc>%s) local=(?P<local>[0-9T:-]{19}) zone=(?P<zone>.{1,64}) offset=(?P<offset>[+-]\d{4}) "
                        r"uptime=(?P<uptime>%s)" % (_TIME, _X))
_LOAD_WAIT = re.compile(r"before=(?P<before>[a-z0-9][a-z0-9.-]{0,26}) seconds=(?P<seconds>\d+) load1=(?P<load1>%s) "
                        r"mem-avail-kib=(?P<mem_avail_kib>\d+)%s" % (_X, _PSI))
_PRIORITY = re.compile(r"cpu=(?P<cpu>lowered|not-lowered) io=(?P<io>lowered|not-lowered) nice-back=(?P<nice_back>restored|refused|not-due)")
# Lines the screen and the summary file show too: kept as they are, nothing is read from them.
SCREEN = ("END BY: ", "WAIT load ", "side effect: ", "LOG LEFT OUT: ", "skipped (load): ", "LEFT RUNNING: ", "INCOMPLETE: ",
          "WITHHELD: ", "MANIFEST0 ", "MANIFEST ", "FAILED: ")
# OPEN(D): the annex leaves the names of these lines to the first slice. ONE stands once at most, MANY may repeat.
ONE = ("format", "kit-version", "runner-sha256", "kit-sha256", "spec-sha256", "nonce", "stage", "mode", "plan", "pid", "tty",
       "loginuid", "sessionid", "account", "start-line", "hash", "bash", "interpreter", "max-read-kib", "io-sched", "autogroup",
       "cgroup", "starts", "timer-starts", "preserve-starts", "read-kib", "out-kib", "load-waited", "names-dropped", "run")
MANY = ("parent", "tool", "env", "env-names", "ns", "steps", "name-dropped")


def _values(m) -> dict:
    return {k.replace("_", "-"): v for k, v in m.groupdict().items() if v is not None}


def parse_runinfo(data: bytes) -> dict:
    """{one, many, gates, hostclock, load_waits, priority, notes, screen, cut} of RUNINFO.txt."""
    lines, cut = _control_lines(data, "RUNINFO.txt")
    out = {"one": {}, "many": {}, "gates": [], "hostclock": [], "load_waits": [], "priority": None, "notes": [], "screen": [],
           "cut": cut}
    for n, line in enumerate(lines, 1):
        bad = Refused("RUNINFO.txt line %d is of no form that %s has" % (n, FORMATS[-1]))
        again = Refused("RUNINFO.txt line %d repeats a line that stands once" % n)
        if line.startswith("GATE "):
            name = next((g for g in _ALL_GATES if line[5:].startswith(g + " ")), None)
            m = _ALL_GATES[name].fullmatch(line[6 + len(name):]) if name else None
            if not m:
                raise bad
            if sum(g["gate"] == name for g in out["gates"]) >= (3 if name == "audit" else 1):
                raise again
            out["gates"].append(dict(_values(m), gate=name))
        elif line.startswith("HOSTCLOCK "):
            m = _HOSTCLOCK.fullmatch(line[10:])
            if not m:
                raise bad
            if len(out["hostclock"]) == 2:
                raise again
            core.parse_time(m.group("utc"))
            out["hostclock"].append(_values(m))
        elif line.startswith("load-wait "):
            m = _LOAD_WAIT.fullmatch(line[10:])
            if not m:
                raise bad
            out["load_waits"].append(_values(m))
        elif line.startswith("priority "):
            m = _PRIORITY.fullmatch(line[9:])
            if not m:
                raise bad
            if out["priority"]:
                raise again
            out["priority"] = _values(m)
        elif line.startswith("note declared="):
            out["notes"].append(line[5:])
        elif line.startswith(SCREEN):
            out["screen"].append(line)
        else:
            key, eq, value = line.partition("=")
            if eq and key in MANY:
                out["many"].setdefault(key, []).append(value)
            elif eq and key in ONE:
                if key in out["one"]:
                    raise again
                out["one"][key] = value
            else:
                raise bad
    return out


# ------------------------------------------------- STEPS, FILES, TRACE, WITHHELD

STATUS = ("collected", "empty", "absent", "denied", "failed", "timeout", "truncated")
REFUSED = ("validation", "data-class", "filesystem", "path-form", "identity", "link", "size", "chain",
           "role", "not-local", "host-logging")               # the last three: reserved for Windows
SKIPPED = ("budget", "interrupt", "space", "mount-blocked", "proc-blocked", "daemon-not-running", "module-not-loaded",
           "not-in-stage", "no-tool", "gate", "load")
WORDS = frozenset(STATUS) | {"refused (%s)" % r for r in REFUSED} | {"skipped (%s)" % r for r in SKIPPED}
# From the worst to the best: the status of a step is the worst of its parts.
WORST = ("interrupted", "failed", "timeout", "denied", "truncated", "refused", "skipped", "absent", "empty", "collected")
_READING = r"(?:load1=%s|cpu-pct=\d+) mem-avail-kib=\d+(?: psi-cpu=%s psi-mem=%s psi-io=%s)?" % (_X, _X, _X, _X)
_NOTE = (r"(?:left-running pid=\d+|locked|no-deadline|errors=\d+|since=\d{4}-\d\d-\d\d|runner-limit|over-max-log-kib(?: left=\d+)?|socket-table-large|"
         r"first-skipped %s|%s(?: again %s)?|grew-past-slices)" % (_READING, _READING, _READING))
NOTES = re.compile(r"-|%s(?: %s)*" % (_NOTE, _NOTE))
_NUM = r"(?:0|[1-9]\d{0,17})"
_STEP = r"[a-z0-9][a-z0-9-]{0,23}(?:\.[1-9]\d?)?"
_WORD = r"[a-z0-9][a-z0-9-]{0,23}"
_UP = r"(?:-|\d{1,12}\.\d\d)"
RECORDS = {                                  # fields after the first letter; None: judged by its closed list
    "B": (_NUM, _STEP, _NUM, _WORD, r"[A-Za-z0-9][A-Za-z0-9.-]{0,23}", _UP, r"-|\d{1,12}", r"-|\d{1,10}", r"-|\d{1,20}", "-|" + _NUM),
    "E": (_NUM, _STEP, _NUM, None, r"-|\d{1,10}", r"-|[A-Z0-9]{1,12}", "-|" + _NUM, "-|" + _NUM, "-|" + _NUM, _UP, r"-|\d{1,12}", None, _WORD),
    "S": (_NUM, _STEP, _NUM, "-|" + _NUM, "-", "-|" + _NUM),
}


def _dash(text: str, make=int):
    return None if text == "-" else make(text)


def parse_steps(data: bytes, known) -> tuple:
    """({step id: record}, problems, whether the last line was cut) of STEPS.tsv.

    One sequence number stands for one step, its parts share it. A record of a wrong form or with a
    word of no list is a problem: the step supports no result. A step the package does not have
    refuses the file.
    """
    lines, cut = _control_lines(data, "STEPS.tsv")
    steps, problems, by_seq = {}, [], {}
    for n, line in enumerate(lines, 1):
        cells = line.split("\t")
        kind, cells = cells[0], cells[1:]
        form = RECORDS.get(kind)
        if kind == "S" and len(cells) == 7 and cells[-1] == "truncated":
            cells.pop()
        if not form or len(cells) != len(form) or any(p and not re.fullmatch(p, c) for p, c in zip(form, cells)):
            problems.append("STEPS.tsv line %d is not a step record" % n)
            continue
        seq, step, part = int(cells[0]), cells[1], int(cells[2])
        if step not in known:
            raise Refused("STEPS.tsv line %d names a step that this package does not have" % n)
        rec = steps.setdefault(step, {"id": step, "seq": seq, "template": None, "serves": None, "parts": {}})
        if by_seq.setdefault(seq, step) != step or rec["seq"] != seq:
            problems.append("STEPS.tsv line %d: a sequence number that belongs to another step" % n)
            continue
        p = rec["parts"].setdefault(part, dict(dict.fromkeys(
            ("limit_kib", "exit", "signal", "note", "encoding", "pid", "pid_start", "begin", "began", "end", "ended")), part=part, status="interrupted", closed=False, begun=False, truncated=False))
        if kind == "B":
            if p["begun"]:
                problems.append("STEPS.tsv line %d begins a part a second time" % n)
                continue
            rec["template"], rec["serves"] = cells[3], cells[4]
            p.update(begun=True, begin=_dash(cells[5], float), began=_dash(cells[6]), pid=_dash(cells[7]),
                     pid_start=_dash(cells[8]), limit_kib=_dash(cells[9]))
        elif kind == "E":
            if p["closed"] or not p["begun"]:
                problems.append("STEPS.tsv line %d ends a part that did not begin, or a second time" % n)
                continue
            if cells[3] not in WORDS or not NOTES.fullmatch(cells[11]):
                problems.append("STEPS.tsv line %d holds a word that %s does not have" % (n, FORMATS[-1]))
                p.update(closed=True, status="failed", unknown_word=True)
                continue
            p.update(closed=True, status=cells[3], exit=_dash(cells[4]), signal=_dash(cells[5], str), end=_dash(cells[9], float),
                     ended=_dash(cells[10]), note=_dash(cells[11], str), encoding=cells[12])
    return steps, problems, cut


def worst(words) -> str:
    return min(words, key=lambda w: WORST.index(w.split(" ")[0]))


_PATH = r"(?:[\x20-\x5b\x5d-\x7e]|\\\\|\\x[0-9A-Fa-f]{2})+"
_STAMP = r"-|-?\d{1,12}(?:\.\d{1,10})?"
_SIZE = "-|" + _NUM


def unescape(name: str) -> bytes:
    """The bytes of a path as the runner wrote it: a doubled backslash, any other byte as \\xNN."""
    return re.sub(rb"\\(\\|x[0-9A-Fa-f]{2})", lambda m: b"\\" if m.group(1) == b"\\" else bytes([int(m.group(1)[1:], 16)]),
                  name.encode("ascii"))


FILES_FORM = (("step", _STEP), ("part", _NUM), ("position", _SIZE), ("status", None), ("size", _SIZE), ("atime", _STAMP),
              ("mtime", _STAMP), ("ctime", _STAMP), ("path", _PATH))
TRACE_FORM = (("step", _STEP), ("when", "before|after"), ("dev", _NUM), ("ino", _NUM), ("links", _NUM), ("mode", "[0-9a-f]{1,8}"),
              ("size", _NUM), ("blocks", _NUM), ("blksize", _NUM), ("uid", _NUM), ("gid", _NUM), ("atime", _STAMP), ("mtime", _STAMP),
              ("ctime", _STAMP), ("path", _PATH))
WITHHELD_FORM = (("step", "-|" + _STEP), ("file", r"[A-Za-z0-9._/-]{1,120}"), ("size", _NUM), ("withheld", "yes|no"),
                 ("reason", "-|ticket|command line"), ("sha256", r"-|[0-9a-f]{64}"))


def _table(data: bytes, what: str, form, known, problems: list) -> list:
    lines, cut = _control_lines(data, what)
    rows = []
    for n, line in enumerate(lines, 1):
        cells = line.split("\t")
        row = dict(zip([k for k, _p in form], cells), line=n)
        if len(cells) != len(form) or any(p and not re.fullmatch(p, c) for (_k, p), c in zip(form, cells)) \
                or row.get("status", "-") not in WORDS | {"-"}:
            problems.append("%s line %d is of another form" % (what, n))
        elif row["step"] != "-" and row["step"] not in known:
            raise Refused("%s line %d names a step that this package does not have" % (what, n))
        else:
            rows.append(row)
    if cut:
        problems.append("%s ends in a cut line" % what)
    return rows


def _withheld(b: "Bundle", known) -> None:
    """Rows of WITHHELD.tsv. The pack's table also lists what it did not keep back: those files are in the tree."""
    for row in _table(b.data("WITHHELD.tsv", MAX_CONTROL), "WITHHELD.tsv", WITHHELD_FORM, known, b.problems):
        what = "WITHHELD.tsv line %d" % row["line"]
        rel = "/".join(_clean_parts(row["file"], what, 2))
        if row["withheld"] == "no":
            continue
        if rel in b.files or rel in b.withheld:
            raise Refused("%s names an output that is in the bundle, or stands twice" % what)
        b.withheld[rel] = {"step": row["step"], "bytes": int(row["size"]), "reason": row["reason"], "sha256": _dash(row["sha256"], str)}


# ------------------------------------------------------------- the bundle

class Bundle:
    """The control files of a bundle, parsed, and where its members lie."""

    def __init__(self, root: str, restricted: str = ""):
        self.root, self.restricted = root, restricted
        self.files, self.steps, self.run, self.withheld, self.members, self.trace = {}, {}, None, {}, [], []
        self.problems, self.cut, self.hand, self.manifest = [], False, False, {}

    def path(self, rel: str) -> str:
        """Where a member lies: restricted ones may have been moved out of the tree."""
        moved = os.path.join(self.restricted, rel) if self.restricted else ""
        return moved if moved and os.path.lexists(moved) else os.path.join(self.root, rel)

    def data(self, rel: str, limit: int = MAX_OUTPUT) -> bytes:
        return core.read_bytes(self.path(rel), limit)

    def outputs(self, step: str, part: int) -> list:
        """The output files of one part of a step: not its argument vector, its errors or a capped copy."""
        stem = "%s-%d" % (step, part) if part else step
        return [r for r in self.files if "/" in r and r.split("/")[1].rpartition(".")[0] == stem
                and r.rpartition(".")[2] not in ("cmd", "err", "partial")]


def _walk(root: str) -> dict:
    out = {}
    for base, dirs, names in os.walk(root):
        dirs.sort()
        for n in sorted(names):
            full = os.path.join(base, n)
            with os.fdopen(view.open_regular(full), "rb") as fh:
                out[os.path.relpath(full, root).replace(os.sep, "/")] = (os.fstat(fh.fileno()).st_size, view.sha256_file(fh))
    return out


def read(root: str, known=None, files=None, restricted: str = "") -> Bundle:
    """Parse every control file of an unpacked bundle and compare it with its manifests.

    known: the step ids of the package; without them those that the records name.
    files: {path: (size, SHA-256)} from unpack; without it every member is hashed again.
    restricted: the folder its restricted members were moved to; the manifests are not compared then.
    """
    b = Bundle(root, restricted)
    b.files = dict(files) if files is not None else dict(_walk(root), **(_walk(restricted) if restricted else {}))
    b.hand = HAND_TAG in b.files
    if b.hand:
        if any(not re.fullmatch(r"h\d\d-[a-z0-9]{1,20}\.(?:txt|err|bin|evtx)|MANIFEST\.(?:sha256|sha1|md5)", rel) for rel in b.files):
            raise Refused("a hand-typed bundle holds a file that its list does not write")
        b.manifest = {} if restricted else verify(root, b.files, {}, True)
        return b
    if "RUNINFO.txt" not in b.files or "STEPS.tsv" not in b.files:
        raise Refused("the bundle has no RUNINFO.txt or no STEPS.tsv")
    b.run = parse_runinfo(b.data("RUNINFO.txt", MAX_CONTROL))
    if b.run["one"].get("format") not in FORMATS:
        raise Refused("the bundle names no format, or another than %s" % " or ".join(FORMATS))
    if known is None:
        known = {m.decode("ascii") for m in re.findall(rb"(?m)^B\t\d+\t(%s)\t" % _STEP.encode("ascii"), b.data("STEPS.tsv", MAX_CONTROL))}
    known = frozenset(known) | RUNNER | SOMETIMES
    for n, rel in enumerate(sorted(b.files), 1):
        if rel not in CONTROL and not re.fullmatch(r"MANIFEST0?\.(?:sha256|sha1|md5)", rel) and place(rel, known) is None:
            raise Refused("file %d of the bundle, in name order, is none that %s has for this package" % (n, FORMATS[-1]))
    b.steps, b.problems, b.cut = parse_steps(b.data("STEPS.tsv", MAX_CONTROL), known)
    b.cut = b.cut or b.run["cut"]
    for name, form, target in (("FILES.tsv", FILES_FORM, "members"), ("TRACE.tsv", TRACE_FORM, "trace")):
        if name in b.files:
            setattr(b, target, _table(b.data(name, MAX_CONTROL), name, form, known, b.problems))
    if "WITHHELD.tsv" in b.files:
        _withheld(b, known)
    if not restricted:
        b.manifest = verify(root, b.files, b.withheld, False)
    _measure(b)
    return b


ONE_OF = "run-cap-dd"                                          # two tries of the same copy: an old dd takes only the second
NO_OUTPUT = ("i-mkdir", "i-mkfifo", "i-tar", "cp-log")        # nothing, or a file outside the tree in the start-up checks


def _work_copy(b: Bundle, step: str, part: int) -> bool:
    """A part that made the working copy its step's tool then read: the runner deletes work/ and packs only the tool's output."""
    name = "raw/%s-%d.cmd" % (step, part)
    if not part or name not in b.files:
        return False
    with open(b.path(name), "rb") as fh:
        args = re.split(rb"[\0\n]", fh.read(65536))
    return any(re.fullmatch(rb"of=/.*/work/" + re.escape(("%s-%d" % (step, part)).encode()), a) for a in args)


def _measure(b: Bundle) -> None:
    """Sizes, line counts and the word truncated, from the files; the worst status of the parts of each step."""
    for rec in b.steps.values():
        for p in rec["parts"].values():
            files = b.outputs(rec["id"], p["part"])
            kept = [w["bytes"] for r, w in b.withheld.items() if place(r, {rec["id"]}) == (rec["id"], p["part"])]
            sizes = [b.files[f][0] for f in files] + kept
            p["bytes"] = sum(sizes)
            p["lines"] = sum(_count_lines(b.path(f)) for f in files if f.startswith("raw/"))
            p["err_bytes"] = b.files.get("raw/%s%s.err" % (rec["id"], "-%d" % p["part"] if p["part"] else ""), (0,))[0]
            # The size counts, not the word the host gave: an output that reached its limit is cut.
            p["truncated"] = bool(p["limit_kib"]) and any(s >= p["limit_kib"] * 1024 for s in sizes)
            if p["truncated"] and p["status"] in ("collected", "empty"):
                p["status"] = "truncated"
            if p["status"] == "collected" and not sizes and rec["template"] not in NO_OUTPUT and not _work_copy(b, rec["id"], p["part"]):
                b.problems.append("step %s is recorded as collected and the bundle holds no output of it" % rec["id"])
        words = [p["status"] for p in rec["parts"].values()]
        rec["status"] = "collected" if rec["id"] == ONE_OF and "collected" in words else worst(words)


def _count_lines(path: str) -> int:
    with os.fdopen(view.open_regular(path), "rb") as fh:
        return sum(c.count(b"\n") for c in iter(lambda: fh.read(1024 * 1024), b""))


# ----------------------------------------------- several files in one output

def vector(b: Bundle, step: str, part: int) -> list:
    """The argument vector of one start: one element on each line of raw/<step>.cmd."""
    rel = "raw/%s%s.cmd" % (step, "-%d" % part if part else "")
    if rel not in b.files:
        return []
    data = b.data(rel, MAX_CONTROL)
    return data[:-1].split(b"\n") if data.endswith(b"\n") else data.split(b"\n")


def operands(b: Bundle, step: str, part: int) -> tuple:
    """(options, files) of an argument vector: the words before and after the two dashes."""
    args = vector(b, step, part)
    at = args.index(b"--") if b"--" in args else len(args)
    return args[:at], args[at + 1:]


def original_paths(b: Bundle, step: str, files: list) -> list:
    """For each operand its row of FILES.tsv, or None: a working copy has the path of the file it was made from there."""
    rows = [m for m in b.members if m["step"] == step and m["status"] == "-"]
    if all(m["position"] != "-" for m in rows):
        rows.sort(key=lambda m: int(m["position"]))
    return rows if len(rows) == len(files) else [None] * len(files)


def _missing(errors: bytes, operand: bytes) -> str:
    """The status an error stream gives a file the tool could not read, or ''. The runner fixes the locale."""
    for line in errors.split(b"\n"):
        if b"'" + operand + b"'" in line or b"`" + operand + b"'" in line or b" " + operand + b": " in line:
            return "absent" if b"No such file" in line else "denied" if b"ermission denied" in line else "failed"
    return ""


def _member(path: bytes, status: str, data: bytes = b"", verified: bool = True, line: int = 0, exact: bool = False) -> dict:
    return {"path": path, "status": status, "data": data, "verified": verified, "line": line, "exact": exact,
            "imitation": verified and bool(re.search(rb"(?m)^==> .* <==$", data))}


def split_members(b: Bundle, step: str, part: int = 0) -> list:
    """[{path, status, data, verified, line, imitation}] of an output that holds several files behind name headers.

    The splitter walks the recorded argument vector and the sizes seen before the read; a header
    inside a file is content. Where a size is unknown or does not fit, what is left is split only when
    it holds exactly one header for each argument left, in order, and is never verified. exact marks
    those of an output whose sizes are all unknown (files of the kernel have none): the headers of the
    whole output are then the arguments, one for one. line is the line of the output on which the content begins.
    """
    options, files = operands(b, step, part)
    rel = "raw/%s%s" % (step, "-%d" % part if part else "")
    if not files or rel + ".out" not in b.files:
        return []
    cap = next((int(options[i + 1]) for i, a in enumerate(options[:-1]) if a == b"-c" and options[i + 1].isdigit()), None)
    one_line = b"-n" in options and options[options.index(b"-n") + 1:][:1] == [b"1"]
    data = b.data(rel + ".out")
    errors = b.data(rel + ".err", MAX_CONTROL) if rel + ".err" in b.files else b""
    rows = original_paths(b, step, files)
    out = [_member(unescape(m["path"]), m["status"]) for m in b.members if m["step"] == step and m["status"] != "-"]
    off, i = 0, 0
    while i < len(files):
        row = rows[i]
        head = (b"\n" if off else b"") + b"==> " + files[i] + b" <==\n"
        name = unescape(row["path"]) if row else files[i]
        if not data.startswith(head, off):
            word = _missing(errors, files[i])
            if not word:
                break
            out.append(_member(name, word))
            i += 1
            continue
        start = off + len(head)
        size = int(row["size"]) if row and row["size"] != "-" else None
        if one_line:
            end = _line_end(data, start)
        elif size is None:
            break
        else:
            end = start + (size if cap is None else min(size, cap))
        if not (end == len(data) or end < len(data) and data.startswith(b"\n==> ", end)):
            break
        cut = not one_line and cap is not None and size > cap
        out.append(_member(name, "truncated" if cut else "collected", data[start:end], True, data.count(b"\n", 0, start) + 1))
        off, i = end, i + 1
    if i == len(files):
        return out
    left = _by_count(data, off, files[i:], rows[i:], errors)
    if off == 0 and data.startswith(b"==> ") and not any(r and r["size"] != "-" for r in rows):
        for m in left:
            m["exact"] = m["status"] != "failed"
    return out + left


def _line_end(data: bytes, start: int) -> int:
    """End of the one line a member of 'first line' or 'last line' may have."""
    if start == len(data) or data.startswith(b"\n==> ", start):
        return start                                          # an empty file: the next header follows at once
    end = data.find(b"\n", start)
    if end < 0:
        return len(data)
    return end if data.startswith(b"\n==> ", end) else end + 1


def _by_count(data: bytes, off: int, files: list, rows: list, errors: bytes) -> list:
    words = [_missing(errors, f) for f in files]
    heads = list(re.compile(rb"(?m)^==> (.*) <==\n").finditer(data, off))
    fits = [m.group(1) for m in heads] == [f for f, w in zip(files, words) if not w]
    out, k = [], 0
    for f, row, word in zip(files, rows, words):
        name = unescape(row["path"]) if row else f
        if word or not fits:
            out.append(_member(name, word or "failed", verified=False))
            continue
        start, k = heads[k].end(), k + 1
        end = heads[k].start() - 1 if k < len(heads) else len(data)
        out.append(_member(name, "collected", data[start:max(start, end)], False, data.count(b"\n", 0, start) + 1))
    return out


# ------------------------------------------------------------------ time

def base_epoch(b: Bundle):
    """The host's clock at uptime 0, in epoch seconds, from the first HOSTCLOCK line; None without one."""
    if not b.run or not b.run["hostclock"]:
        return None
    first = b.run["hostclock"][0]
    return core.parse_time(first["utc"]).timestamp() - float(first["uptime"])


def clock_signs(b: Bundle) -> dict:
    """What the two counters of the records say about the clock during the run: did they part, did it go back."""
    ticks = []
    for rec in sorted(b.steps.values(), key=lambda r: r["seq"]):
        for p in rec["parts"].values():
            ticks += [(p[u], p[s]) for u, s in (("begin", "began"), ("end", "ended")) if p[u] is not None and p[s] is not None]
    parted = [0.0]
    back = any(later[1] < earlier[1] for earlier, later in zip(ticks, ticks[1:]))
    if ticks:
        parted.append((ticks[-1][1] - ticks[0][1]) - (ticks[-1][0] - ticks[0][0]))
    if b.run and len(b.run["hostclock"]) == 2:
        first, last = b.run["hostclock"]
        by_clock = (core.parse_time(last["utc"]) - core.parse_time(first["utc"])).total_seconds()
        parted.append(by_clock - (float(last["uptime"]) - float(first["uptime"])))
        back = back or by_clock < 0
    seconds = round(max(parted, key=abs), 2)
    # Whole seconds on one side, hundredths on the other: up to two seconds are rounding.
    return {"parted_seconds": seconds, "parted": abs(seconds) > 2, "backwards": back}
