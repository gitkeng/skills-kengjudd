"""Shared helpers: TSV, atomic JSON, hashing, UTC times, glob matching,
destination paths, progress records.

Library module: imported by the entry scripts, never run.
Standard library only. Nothing here opens a disk image.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import stat
import sys
import time
import unicodedata
from typing import Any, Iterable, Iterator, Optional, Sequence

SCHEMA_VERSION = 1

# --------------------------------------------------------------------------- TSV

_ESC_RE = re.compile(r"[\\\t\n\r]")
_ESC_MAP = {"\\": "\\\\", "\t": "\\t", "\n": "\\n", "\r": "\\r"}
_UNESC_RE = re.compile(r"\\(.)", re.S)
_UNESC_MAP = {"t": "\t", "n": "\n", "r": "\r", "\\": "\\"}


def tsv_escape(value: Any) -> str:
    """One TSV cell. None -> '', bool -> 1/0, backslash/tab/newline escaped."""
    if value is None:
        return ""
    if value is True:
        return "1"
    if value is False:
        return "0"
    s = value if isinstance(value, str) else str(value)
    return _ESC_RE.sub(lambda m: _ESC_MAP[m.group(0)], s)


def tsv_unescape(cell: str) -> str:
    if "\\" not in cell:
        return cell
    return _UNESC_RE.sub(lambda m: _UNESC_MAP.get(m.group(1), m.group(0)), cell)


def _open_text(path: str, mode: str):
    # surrogateescape keeps file names that are not valid UTF-8 round-trippable
    return open(path, mode, encoding="utf-8", errors="surrogateescape", newline="")


class TsvWriter:
    """Streaming TSV writer. `append=True` continues an existing file (the
    header is written only when the file is new or empty)."""

    def __init__(self, path: str, header: Sequence[str], append: bool = False, mode: int = 0o600):
        self.path = path
        self.header = list(header)
        new = not (append and os.path.exists(path) and os.path.getsize(path) > 0)
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        self._f = _open_text(path, "a" if append else "w")
        try:
            os.chmod(path, mode)
        except OSError:
            pass
        if new:
            self._f.write("\t".join(tsv_escape(h) for h in self.header) + "\n")
        self.rows = 0

    def write(self, row: Any) -> None:
        """`row` is a sequence in header order or a dict keyed by header name."""
        if isinstance(row, dict):
            row = [row.get(h) for h in self.header]
        elif len(row) != len(self.header):
            raise ValueError("row has %d cells, header has %d" % (len(row), len(self.header)))
        self._f.write("\t".join(tsv_escape(c) for c in row) + "\n")
        self.rows += 1

    def flush(self) -> None:
        self._f.flush()

    def close(self) -> None:
        if not self._f.closed:
            self._f.flush()
            os.fsync(self._f.fileno())
            self._f.close()

    def __enter__(self) -> "TsvWriter":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def write_tsv(path: str, header: Sequence[str], rows: Iterable[Any], mode: int = 0o600) -> int:
    """Write a whole TSV atomically (tmp file + os.replace). Returns row count."""
    tmp = "%s.tmp.%d" % (path, os.getpid())
    try:
        with TsvWriter(tmp, header, mode=mode) as w:
            for r in rows:
                w.write(r)
            n = w.rows
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return n


def read_tsv(path: str, comments: Optional[list] = None) -> Iterator[dict]:
    """Yield one dict per data row. Lines starting with '#' before the header
    are comments (appended to `comments` when a list is given)."""
    with _open_text(path, "r") as f:
        header = None
        for line in f:
            line = line.rstrip("\n")
            if header is None:
                if line.startswith("#"):
                    if comments is not None:
                        comments.append(line)
                    continue
                if not line:
                    continue
                header = [tsv_unescape(c) for c in line.split("\t")]
                continue
            if not line:
                continue
            cells = [tsv_unescape(c) for c in line.split("\t")]
            if len(cells) < len(header):
                cells += [""] * (len(header) - len(cells))
            yield dict(zip(header, cells))


def tsv_header(path: str) -> list:
    with _open_text(path, "r") as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            return [tsv_unescape(c) for c in line.rstrip("\n").split("\t")]
    return []


# --------------------------------------------------------------------------- JSON

def write_json_atomic(path: str, obj: Any, mode: int = 0o600) -> None:
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = "%s.tmp.%d" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, sort_keys=True, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path: str, default: Any = None) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


# --------------------------------------------------------------------------- hashing

def sha256_file(path: str, chunk: int = 1 << 20, progress=None) -> str:
    """SHA-256 of a file read in chunks. `progress(bytes_done)` is optional."""
    h = hashlib.sha256()
    done = 0
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
            done += len(b)
            if progress is not None:
                progress(done)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------- time

_EPOCH = datetime.datetime(1970, 1, 1)
_FILETIME_EPOCH_DELTA = 11644473600


def utc_iso(ts: Any) -> str:
    """Unix seconds (int/float) -> '2026-12-05T05:12:00Z'. '' when not available."""
    if ts is None or ts == "":
        return ""
    try:
        return (_EPOCH + datetime.timedelta(seconds=int(ts))).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, ValueError, TypeError):
        return ""


def filetime_iso(ft: Any) -> str:
    """Windows FILETIME (100 ns since 1601) -> ISO UTC. '' for 0 / invalid."""
    if not ft:
        return ""
    try:
        return utc_iso(int(ft) // 10000000 - _FILETIME_EPOCH_DELTA)
    except (ValueError, TypeError):
        return ""


def parse_utc(text: str) -> Optional[int]:
    """'YYYY-MM-DDTHH:MM:SSZ' (also date only, or a space for 'T') -> Unix seconds."""
    if not text:
        return None
    t = text.strip().rstrip("Z").replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return int((datetime.datetime.strptime(t, fmt) - _EPOCH).total_seconds())
        except ValueError:
            continue
    return None


def now_utc() -> str:
    return utc_iso(time.time())


# --------------------------------------------------------------------------- glob

def _glob_to_regex(pat: str) -> str:
    out = []
    i, n, depth = 0, len(pat), 0
    while i < n:
        c = pat[i]
        if c == "*":
            j = i
            while j < n and pat[j] == "*":
                j += 1
            if j - i >= 2:
                # '**' = any depth. '/**/' also matches a single '/', and a
                # leading '**/' matches zero directories.
                if j < n and pat[j] == "/" and (i == 0 or pat[i - 1] == "/"):
                    out.append("(?:.*/)?")
                    j += 1
                else:
                    out.append(".*")
            else:
                out.append("[^/]*")
            i = j
            continue
        if c == "?":
            out.append("[^/]")
        elif c == "{":
            depth += 1
            out.append("(?:")
        elif c == "}" and depth:
            depth -= 1
            out.append(")")
        elif c == "," and depth:
            out.append("|")
        elif c == "\\" and i + 1 < n:
            i += 1
            out.append(re.escape(pat[i]))
        else:
            out.append(re.escape(c))
        i += 1
    if depth:
        raise ValueError("unbalanced '{' in pattern: %s" % pat)
    return "".join(out)


def compile_glob(pattern: str, case_insensitive: bool = False):
    """Compile an artifact pattern to a regex matching a whole listing path.

    `*` stays inside one path component, `**` crosses components, `?` is one
    character other than '/', `{a,b}` is alternation (may be nested), `\\x`
    takes x literally.
    """
    flags = re.S | (re.I if case_insensitive else 0)
    return re.compile(_glob_to_regex(pattern) + r"\Z", flags)


def glob_match(pattern: str, path: str, case_insensitive: bool = False) -> bool:
    return compile_glob(pattern, case_insensitive).match(path) is not None


def glob_literal_prefix(pattern: str) -> str:
    """Longest leading part of a pattern with no wildcard (for pre-filtering)."""
    m = re.match(r"[^*?{\\]*", pattern)
    return m.group(0) if m else ""


class GlobSet:
    """Many patterns, each with a tag (e.g. the artifact row id).

    match(path) returns the tags of every matching pattern, in input order.
    """

    def __init__(self, patterns: Iterable[tuple], case_insensitive: bool = False):
        self.case_insensitive = case_insensitive
        self._items = [(tag, compile_glob(p, case_insensitive)) for tag, p in patterns]

    def match(self, path: str) -> list:
        return [tag for tag, rx in self._items if rx.match(path)]

    def __len__(self) -> int:
        return len(self._items)


def case_insensitive_declared(comments: Iterable[str]) -> bool:
    """True when an artifact list starts with the comment '# case: insensitive'."""
    for c in comments:
        if re.match(r"#\s*case\s*:\s*insensitive\s*$", c.strip(), re.I):
            return True
    return False


# --------------------------------------------------------------------------- destination paths

_MAX_COMPONENT = 240          # bytes; host filesystems allow 255


def encode_component(name: str) -> str:
    """Make one source path component safe as a host file name.

    Percent-encodes '%', ':', NUL, control characters, bytes that were not
    valid UTF-8 (surrogate escapes), a '/' or '\\' inside the component, and a
    trailing '.' or space. '.' and '..' therefore cannot survive.
    """
    out = []
    for ch in name:
        o = ord(ch)
        if ch in "%:/\\" or o < 0x20 or o == 0x7F:
            out.append("%%%02X" % o)
        elif 0xDC80 <= o <= 0xDCFF:
            out.append("%%%02X" % (o - 0xDC00))
        elif 0xD800 <= o <= 0xDFFF:
            out.append("%%u%04X" % o)
        else:
            out.append(ch)
    s = "".join(out)
    if s and s[-1] in ". ":
        s = s[:-1] + "%%%02X" % ord(s[-1])
    b = s.encode("utf-8")
    if len(b) > _MAX_COMPONENT:
        tag = "~" + hashlib.sha256(b).hexdigest()[:12]
        cut = b[: _MAX_COMPONENT - len(tag)].decode("utf-8", "ignore")
        s = cut.rstrip("%").rstrip(". ") + tag
    return s


def split_source_path(path: str) -> list:
    """'/a/b' or '\\a\\b' style listing path -> components (empty ones dropped)."""
    return [c for c in path.split("/") if c != ""]


def _fold(name: str) -> str:
    # what a case-insensitive, normalisation-insensitive host treats as equal
    return unicodedata.normalize("NFD", name).casefold()


class DestMapper:
    """Builds destination paths (relative, '/'-separated) under one class/volume
    directory and resolves case-insensitive collisions.

    Two source paths that differ only by case in the same directory: the later
    one gets the suffix '~<id>'. Directories that differ only by case are
    merged (the first spelling wins); a directory whose name collides with an
    already placed file gets the suffix '~dir'. The true source path is always
    in the manifest, never reconstructed from the destination.
    """

    def __init__(self) -> None:
        self._dirs = {}      # folded dest dir path -> dest spelling
        self._files = {}     # folded dest file path -> source path

    def seed(self, dest_rel: str, src_path: str) -> None:
        """Register a destination already used (re-runs), e.g. from the manifest."""
        parts = dest_rel.split("/")
        acc = ""
        for p in parts[:-1]:
            acc = acc + "/" + p if acc else p
            self._dirs.setdefault(_fold(acc), acc)
        self._files[_fold(dest_rel)] = src_path

    def dest(self, src_path: str, ident: Any) -> str:
        comps = [encode_component(c) for c in split_source_path(src_path)]
        if not comps:
            comps = ["%2F"]                      # the root itself
        acc = ""
        for c in comps[:-1]:
            cand = acc + "/" + c if acc else c
            key = _fold(cand)
            if key in self._dirs:
                acc = self._dirs[key]
                continue
            if key in self._files:
                cand += "~dir"
                key = _fold(cand)
                if key in self._dirs:
                    acc = self._dirs[key]
                    continue
            self._dirs[key] = cand
            acc = cand
        leaf = comps[-1]
        cand = acc + "/" + leaf if acc else leaf
        key = _fold(cand)
        if self._files.get(key) == src_path:
            return cand
        n = 0
        while key in self._files or key in self._dirs:
            suffix = "~%s" % ident if n == 0 else "~%s~%d" % (ident, n)
            cand = (acc + "/" if acc else "") + leaf + suffix
            key = _fold(cand)
            if self._files.get(key) == src_path:
                return cand
            n += 1
        self._files[key] = src_path
        return cand


def safe_join(root: str, rel: str) -> str:
    """Join and refuse anything that would leave `root`."""
    root_abs = os.path.abspath(root)
    p = os.path.abspath(os.path.join(root_abs, *[c for c in rel.split("/") if c]))
    if p != root_abs and not p.startswith(root_abs + os.sep):
        raise ValueError("destination escapes the evidence root: %s" % rel)
    return p


def volume_dirname(volume_id: str) -> str:
    """Volume id -> directory name ('lvm:vg/lv' -> 'lvm%3Avg%2Flv')."""
    return encode_component(volume_id)


def dest_mode(cls: str) -> int:
    """File mode per manifest class. Never an execute bit."""
    return 0o600 if cls in ("restricted", "quarantine") else 0o644


# --------------------------------------------------------------------------- progress

def progress_path(evidence: str) -> str:
    return os.path.join(evidence, "progress.json")


def load_progress(evidence: str) -> dict:
    p = read_json(progress_path(evidence), None)
    if not isinstance(p, dict):
        p = {}
    p.setdefault("schema_version", SCHEMA_VERSION)
    p.setdefault("stages", {})
    return p


def stage_start(evidence: str, stage: str, note: str = "") -> None:
    p = load_progress(evidence)
    p["stages"][stage] = {"status": "running", "started": now_utc(), "finished": "",
                          "artifacts": [], "note": note}
    write_json_atomic(progress_path(evidence), p)


def stage_update(evidence: str, stage: str, note: str) -> None:
    p = load_progress(evidence)
    st = p["stages"].setdefault(stage, {"status": "running", "started": now_utc(),
                                        "finished": "", "artifacts": [], "note": ""})
    st["note"] = note
    write_json_atomic(progress_path(evidence), p)


def stage_finish(evidence: str, stage: str, status: str = "done",
                 artifacts: Optional[Sequence[str]] = None, note: str = "") -> None:
    """status: done | failed | partial."""
    p = load_progress(evidence)
    st = p["stages"].setdefault(stage, {"started": "", "artifacts": [], "note": ""})
    st["status"] = status
    st["finished"] = now_utc()
    if artifacts is not None:
        st["artifacts"] = list(artifacts)
    if note:
        st["note"] = note
    write_json_atomic(progress_path(evidence), p)


def stage_status(evidence: str, stage: str) -> str:
    return load_progress(evidence)["stages"].get(stage, {}).get("status", "")


def stage_done(evidence: str, stage: str) -> bool:
    """True when the stage finished and every file it recorded still exists. Artifacts of the
    form 'list:<name>' (artifact lists applied by extract.py) are not files and are skipped."""
    st = load_progress(evidence)["stages"].get(stage)
    if not st or st.get("status") != "done":
        return False
    return all(os.path.exists(os.path.join(evidence, a)) for a in st.get("artifacts", [])
               if not str(a).startswith("list:"))


class Ticker:
    """Progress line on stderr at most every `interval` seconds."""

    def __init__(self, label: str, total: int = 0, interval: float = 5.0, stream=None):
        self.label = label
        self.total = total
        self.interval = interval
        self.stream = stream if stream is not None else sys.stderr
        self._t0 = time.monotonic()
        self._last = self._t0

    def tick(self, done: int, extra: str = "") -> bool:
        now = time.monotonic()
        if now - self._last < self.interval:
            return False
        self._last = now
        pct = " %5.1f%%" % (100.0 * done / self.total) if self.total else ""
        self.stream.write("[%s] %d%s%s  %ds%s\n" % (
            self.label, done, "/%d" % self.total if self.total else "", pct,
            int(now - self._t0), "  " + extra if extra else ""))
        self.stream.flush()
        return True

    def elapsed(self) -> float:
        return time.monotonic() - self._t0


# --------------------------------------------------------------------------- action log (custody record)

ACTION_COLUMNS = ["when", "script", "subcommand", "argv", "exit", "user"]


def actions_path(evidence: str) -> str:
    return os.path.join(evidence, "logs", "actions.tsv")


def _os_user() -> str:
    for key in ("SUDO_USER", "LOGNAME", "USER", "USERNAME"):
        if os.environ.get(key):
            return os.environ[key]
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_name
    except Exception:
        return str(getattr(os, "getuid", lambda: "")())


def log_action(evidence: str, script: str, argv: Sequence[str], code: Any) -> None:
    """Append one line to <evidence>/logs/actions.tsv: who ran which script with which
    arguments (verbatim, nothing removed) and how it ended. Only an existing evidence set
    (case.json present) is written to; a failure to log never changes the script's result."""
    try:
        if not evidence or not os.path.isfile(os.path.join(evidence, "case.json")):
            return
        sub = next((a for a in argv if not str(a).startswith("-")), "")
        with TsvWriter(actions_path(evidence), ACTION_COLUMNS, append=True, mode=0o600) as w:
            w.write([now_utc(), script, sub, json.dumps([str(a) for a in argv], ensure_ascii=False),
                     "" if code is None else code, _os_user()])
    except (OSError, ValueError):
        pass


def skill_version() -> str:
    """metadata.version of the skill's SKILL.md ('' when it cannot be read)."""
    root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    try:
        with open(os.path.join(root, "SKILL.md"), "r", encoding="utf-8") as f:
            head = f.read(4096)
    except OSError:
        return ""
    m = re.search(r'^\s*version:\s*"?([^"\n]+)"?\s*$', head, re.M)
    return m.group(1).strip() if m else ""


def tool_rows_now() -> list:
    """[file, sha256, version] of what this process runs: the entry script and every module of
    the skill it has loaded, every shipped artifact list, and the Python interpreter
    (file `python`, no hash, version = its version)."""
    root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    sdir = os.path.join(root, "scripts")
    version = skill_version()
    files = set()
    for mod in list(sys.modules.values()):
        f = getattr(mod, "__file__", None)
        if f and f.endswith(".py") and os.path.dirname(os.path.realpath(f)) == sdir:
            files.add(os.path.realpath(f))
    rows = [["scripts/" + os.path.basename(f), sha256_file(f), version] for f in sorted(files)]
    adir = os.path.join(root, "assets", "artifacts")
    if os.path.isdir(adir):
        for name in sorted(os.listdir(adir)):
            full = os.path.join(adir, name)
            if name.endswith(".tsv") and os.path.isfile(full):
                rows.append(["assets/artifacts/" + name, sha256_file(full), version])
    rows.append(["python", "", "%d.%d.%d" % sys.version_info[:3]])
    return rows


TOOL_VERSION_COLUMNS = ["file", "sha256", "version"]     # the same list as _layout.TOOL_VERSION_COLUMNS


def refresh_tool_versions(evidence: str) -> None:
    """Add to <evidence>/00_image/tool-versions.tsv every (file, sha256, version) this run used
    that the file does not hold yet, so that it names every build that worked on the set and
    not only the one that ran intake. Rows are never removed or repeated: a file changed
    between runs has one row per content, oldest first. logs/actions.tsv says when each script
    ran. Only an existing evidence set is written to; a failure here never changes the
    script's result."""
    try:
        path = os.path.join(evidence, "00_image", "tool-versions.tsv")
        if not evidence or not os.path.isfile(os.path.join(evidence, "case.json")) \
                or not os.path.isdir(os.path.dirname(path)):
            return
        old = []
        if os.path.isfile(path):
            old = [[r.get(c) or "" for c in TOOL_VERSION_COLUMNS] for r in read_tsv(path)]
        have = set(tuple(r) for r in old)
        new = [r for r in tool_rows_now() if tuple(r) not in have]
        if new:
            write_tsv(path, TOOL_VERSION_COLUMNS, old + new)
    except (OSError, ValueError):
        pass


def logged_main(script: str, main, argv: Optional[Sequence[str]] = None) -> int:
    """Run an entry script's main(argv), record the invocation in the evidence set's action
    log and the build that ran in 00_image/tool-versions.tsv.
    Use as:  sys.exit(_common.logged_main("extract.py", main))"""
    args = [str(a) for a in (sys.argv[1:] if argv is None else argv)]
    evidence = ""
    for i, a in enumerate(args):
        if a == "--evidence" and i + 1 < len(args):
            evidence = os.path.abspath(args[i + 1])
        elif a.startswith("--evidence="):
            evidence = os.path.abspath(a.split("=", 1)[1])
    code = 2
    try:
        code = main(args)
        if code is None:
            code = 0
    except SystemExit as x:
        code = x.code if isinstance(x.code, int) else (0 if x.code is None else 2)
        raise
    finally:
        log_action(evidence, script, args, code)
        refresh_tool_versions(evidence)
    return code


# --------------------------------------------------------------------------- unfinished downloads

# Names a transfer tool leaves beside a file it is still writing.
_MARKER_SUFFIXES = (
    ".cyberducksegment", ".part", ".crdownload", ".download", ".filepart", ".partial", ".tmp",
    ".aria2", ".!qb", ".opdownload", ".!sync", ".bts",
)
# A browser renames a second download of the same file ("a (1).vmdk.crdownload"), so for these
# any name in the folder that starts with the image's stem counts.
_LOOSE_MARKER_SUFFIXES = (".crdownload", ".part")


def is_download_marker(name: str, base: str) -> bool:
    """`name` (a directory entry) marks an unfinished transfer or an editor/sync copy of the
    file called `base`: a known marker suffix on the file's name or stem, `<base>~`,
    Syncthing's `.syncthing.<base>.tmp`, or rsync's hidden temporary `.<base>.<6 characters>`."""
    low, lbase = name.lower(), base.lower()
    stem = os.path.splitext(lbase)[0]
    if low == lbase:
        return False
    if low.endswith(_MARKER_SUFFIXES) and (low.startswith(lbase) or low.startswith(stem + ".")):
        return True
    if low.endswith(_LOOSE_MARKER_SUFFIXES) and stem and low.startswith(stem):
        return True
    if low == lbase + "~":
        return True
    if low.startswith(".syncthing." + lbase) and low.endswith(".tmp"):
        return True
    if low.startswith("." + lbase + ".") and len(low) == len(lbase) + 8 and "." not in low[len(lbase) + 2:]:
        return True
    return False


# --------------------------------------------------------------------------- manual stage results

STAGE_ARTIFACT_DIR = "05_report"
STAGE_ARTIFACT_MIN_BYTES = 200
MANUAL_STAGES = ("identify", "link", "live-checks", "record")


def stage_artifact_problem(ev: str, rel: str) -> str:
    """'' when `rel` can stand as the written result of a manual stage: a regular file (no
    link anywhere on the way), inside 05_report/, at least STAGE_ARTIFACT_MIN_BYTES long.
    State files the scripts write (JSON, TSV) live elsewhere and so cannot be named."""
    parts = rel.split("/")
    if os.path.isabs(rel) or any(p in ("", ".", "..") for p in parts):
        return "is not a plain path relative to the evidence folder"
    if parts[0] != STAGE_ARTIFACT_DIR or len(parts) < 2:
        return "is not inside %s/" % STAGE_ARTIFACT_DIR
    cur = ev
    for part in parts:
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            return "is, or lies behind, a symbolic link"
    try:
        st = os.lstat(cur)
    except OSError:
        return "does not exist"
    if not stat.S_ISREG(st.st_mode):
        return "is not a regular file"
    if st.st_size < STAGE_ARTIFACT_MIN_BYTES:
        return "holds %d byte(s), fewer than %d" % (st.st_size, STAGE_ARTIFACT_MIN_BYTES)
    if st.st_nlink > 1:
        return "has %d hard links (it is another name of a file that exists elsewhere)" % st.st_nlink
    try:
        with open(cur, "rb") as f:
            lines = sum(1 for ln in f.read(1 << 20).splitlines() if ln.strip())
    except OSError:
        return "cannot be read"
    if lines < STAGE_ARTIFACT_MIN_LINES:
        return "holds %d line(s) that are not blank, fewer than %d" % (lines, STAGE_ARTIFACT_MIN_LINES)
    return ""


# ---------------------------------------------------------------- review round 3 (appended)

STAGE_ARTIFACT_MIN_LINES = 5
# Where the scripts write their own state: a stage result that is a copy of one of these is not a report.
_SCRIPT_STATE_DIRS = ("", "00_image", "01_listing", "02_extract", "03_verify", "04_sweep", "06_review", "07_gate")


def stage_artifact_twin(ev: str, rel: str, other_artifacts=()) -> str:
    """'' or the name of a file with the same content as stage result `rel`: another stage's
    result, or a file the scripts wrote (MANIFEST.tsv, listings, summaries, ...). Only files
    of the same size are hashed, so this costs nothing on a real report."""
    full = os.path.join(ev, rel)
    try:
        size = os.lstat(full).st_size
        mine = sha256_file(full)
    except OSError:
        return ""
    cands = [str(o) for o in other_artifacts if os.path.normpath(str(o)) != os.path.normpath(rel)]
    for sub in _SCRIPT_STATE_DIRS:
        d = os.path.join(ev, sub) if sub else ev
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        cands.extend((sub + "/" + n) if sub else n for n in names)
    for cand in cands:
        path = os.path.join(ev, cand)
        try:
            st = os.lstat(path)
            if not stat.S_ISREG(st.st_mode) or st.st_size != size:
                continue
            if sha256_file(path) == mine:
                return cand
        except OSError:
            continue
    return ""
