"""Workspace, state directory, files, action log: the one place that names them.

A workspace is one audit of one host in one case. Only scripts write in it.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import time

try:
    import fcntl
except ImportError:              # no advisory locks here; save() still notices a change made in between
    fcntl = None

import view                      # the escaping routine and the two exceptions live there

SKILL_VERSION = "1.0.0"
AUDIT_FORMAT = "lha-audit/1"
SCRIPTS = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SKILL_ROOT = os.path.dirname(SCRIPTS)
ASSETS = os.path.join(SKILL_ROOT, "assets")
MAX_JSON = 32 * 1024 * 1024
MAX_DEPTH = 40

DIRS = ("00_brief", "01_plan", "02_packages", "03_expect", "09_stops", "10_bundles", "11_restricted",
        "20_facts", "21_views", "30_offhost", "40_verdicts", "50_check", "60_findings", "kitfix")

Refused = view.Refused
Environment = view.Environment
escape = view.escape


# ------------------------------------------------------------------ time

def utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def now() -> str:
    return utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


_TIME = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)Z\Z")


def parse_time(text: str) -> datetime.datetime:
    """A time as every file of this skill writes it: 2026-11-19T10:00:00Z."""
    m = _TIME.match(text or "")
    try:
        if not m:
            raise ValueError
        return datetime.datetime(*[int(x) for x in m.groups()], tzinfo=datetime.timezone.utc)
    except ValueError:
        raise Refused("not a time of the form 2026-11-19T10:00:00Z: %s" % escape(str(text)[:40]))


# ----------------------------------------------------------------- files

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_path(path: str) -> str:
    with os.fdopen(view.open_regular(path), "rb") as fh:
        return view.sha256_file(fh)


def read_bytes(path: str, limit: int = MAX_JSON) -> bytes:
    with os.fdopen(view.open_regular(path), "rb") as fh:
        data = fh.read(limit + 1)
    if len(data) > limit:
        raise Refused("%s is larger than %d bytes" % (escape(os.path.basename(path)), limit))
    return data


def write_file(path: str, data, read_only: bool = False, replace: bool = True) -> str:
    """Write a private file at once or not at all; returns its SHA-256."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    if not replace and os.path.lexists(path):
        raise Refused("%s exists already" % escape(path))
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o400 if read_only else 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return sha256_bytes(data)


def make_dir(path: str) -> str:
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def _depth(obj, level=1) -> int:
    if level > MAX_DEPTH:
        return level
    if isinstance(obj, dict):
        return max([_depth(v, level + 1) for v in obj.values()] or [level])
    if isinstance(obj, list):
        return max([_depth(v, level + 1) for v in obj] or [level])
    return level


def _no_duplicates(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise ValueError("a key stands twice")
    return d


def parse_json(data: bytes, what: str):
    """JSON with limits on size and depth; a key that stands twice is refused."""
    if len(data) > MAX_JSON:
        raise Refused("%s is larger than %d bytes" % (what, MAX_JSON))
    try:
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=_no_duplicates)
    except (ValueError, RecursionError) as exc:
        raise Refused("%s is not usable JSON (%s)" % (what, escape(str(exc))[:200] or type(exc).__name__))
    if _depth(obj) > MAX_DEPTH:
        raise Refused("%s is nested deeper than %d levels" % (what, MAX_DEPTH))
    return obj


def read_json(path: str):
    return parse_json(read_bytes(path), os.path.basename(path))


def dump_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


def canonical_hash(obj) -> str:
    return sha256_bytes(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))


# ---------------------------------------------------------------- tables

def read_tsv(path: str) -> list:
    """Rows of a shipped or script-written table as dicts. '#' starts a comment line."""
    try:
        text = read_bytes(path, 256 * 1024 * 1024).decode("utf-8")
    except UnicodeDecodeError:
        raise Refused("%s is not UTF-8" % os.path.basename(path))
    rows = [ln.split("\t") for ln in text.split("\n") if ln and not ln.startswith("#")]
    if not rows:
        raise Refused("%s holds no header" % os.path.basename(path))
    head, out = rows[0], []
    if len(set(head)) != len(head):
        raise Refused("%s names a column twice" % os.path.basename(path))
    for n, r in enumerate(rows[1:], 2):
        if len(r) != len(head):
            raise Refused("%s, data row %d: %d cells, the header has %d" % (os.path.basename(path), n - 1, len(r), len(head)))
        out.append(dict(zip(head, r)))
    return out


def tsv(columns, rows) -> str:
    """A table; every cell goes through the escaping routine, so no cell can hold a tab or a line end."""
    out = ["\t".join(columns)]
    for r in rows:
        cells = [escape(str(r.get(c, "") if r.get(c, "") is not None else "")) for c in columns]
        if cells[0].startswith("#"):
            cells[0] = "<U+0023>" + cells[0][1:]
        out.append("\t".join(cells))
    return "\n".join(out) + "\n"


# --------------------------------------------------------------- places

def git_above(path: str) -> str:
    p = os.path.realpath(path)
    while True:
        if os.path.lexists(os.path.join(p, ".git")):
            return p
        up = os.path.dirname(p)
        if up == p:
            return ""
        p = up


def check_place(path: str) -> None:
    """A workspace lies outside the skill and outside every git work tree."""
    real = os.path.realpath(path)
    if (real + os.sep).startswith(SKILL_ROOT + os.sep):
        raise Refused("a workspace is not kept in the skill directory")
    git = git_above(real)
    if git:
        raise Refused("the workspace would lie in a git work tree (%s)" % escape(git))


def state_dir() -> str:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
    else:
        base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    if not os.path.isabs(base):
        raise Environment("the state directory is not an absolute path")
    return os.path.join(base, "incident-live-host-audit")


def append_state(name: str, columns, row: dict) -> None:
    folder = make_dir(state_dir())
    os.chmod(folder, 0o700)
    path = os.path.join(folder, name)
    lock = lock_folder(folder)                 # two first rows at one moment would write the header twice
    try:
        new = not os.path.exists(path)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            text = tsv(columns, [row])
            fh.write(text if new else text.split("\n", 1)[1])
    finally:
        os.close(lock)


# ------------------------------------------------------------- workspace

LOCK_SECONDS = 120


def lock_folder(folder: str) -> int:
    """Hold a workspace for this process: commands started side by side run one after the other."""
    fd = os.open(os.path.join(folder, ".lock"), os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    end = time.monotonic() + LOCK_SECONDS
    while fcntl:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if time.monotonic() > end:
                raise Refused("another command has held this workspace for %d seconds" % LOCK_SECONDS)
            time.sleep(0.05)
    return fd


OS = "linux"                     # the system of the audited host: linux or windows


def last_part(path: str) -> str:
    """The name at the end of a path of the audited host."""
    return re.split(r"[\\\\/]", path)[-1] if OS == "windows" else path.rsplit("/", 1)[-1]


class Workspace:
    """audit.json and intake.json in memory, under a lock held until close() or the end of the process.

    save() refuses when something else changed the files in between. One process
    opens a workspace once and passes the object on.
    """

    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        self._lock = info = None
        try:
            info = os.lstat(self.path)
        except OSError:
            pass
        if info is None or not stat.S_ISDIR(info.st_mode):
            raise Environment("no workspace at %s" % escape(path))
        if not os.path.exists(os.path.join(self.path, "audit.json")):
            raise Environment("no audit.json in %s" % escape(path))
        self._lock = lock_folder(self.path)
        self._seen = {}
        self.audit = self._load("audit.json")
        if self.audit.get("format") != AUDIT_FORMAT:
            raise Environment("audit.json is not of format %s" % AUDIT_FORMAT)
        self.intake = self._load("intake.json")
        self.use_os()

    def use_os(self) -> None:
        """One process works on one host: which kit, criteria and texts it takes follows from the recorded answer."""
        global OS
        rows = (self.intake.get("answers") or {}).get("os-family") or []
        OS = "windows" if rows and rows[-1]["value"] == "windows" else "linux"

    @classmethod
    def create(cls, path: str, audit: dict, intake: dict) -> "Workspace":
        path = os.path.abspath(path)
        if os.path.lexists(path) and (os.path.islink(path) or not os.path.isdir(path) or os.listdir(path)):
            raise Refused("%s exists and is not an empty folder" % escape(path))
        if not os.path.isdir(os.path.dirname(path)):
            raise Environment("the parent folder does not exist: %s" % escape(os.path.dirname(path)))
        check_place(os.path.dirname(path))
        check_place(path)
        make_dir(path)
        os.chmod(path, 0o700)
        for d in DIRS:
            make_dir(os.path.join(path, d))
        write_file(os.path.join(path, "audit.json"), dump_json(dict(audit, format=AUDIT_FORMAT, serial=0, sheets={})))
        write_file(os.path.join(path, "intake.json"), dump_json(intake))
        return cls(path)

    def close(self) -> None:
        if self._lock is not None:
            os.close(self._lock)
            self._lock = None

    __del__ = close

    def at(self, *parts) -> str:
        return os.path.join(self.path, *parts)

    def _load(self, name: str) -> dict:
        data = read_bytes(self.at(name))
        self._seen[name] = sha256_bytes(data)
        return parse_json(data, name)

    def save(self) -> None:
        for name, obj in (("audit.json", self.audit), ("intake.json", self.intake)):
            if sha256_bytes(read_bytes(self.at(name))) != self._seen[name]:
                raise Refused("%s was changed by another run; start the command again" % name)
        for name, obj in (("audit.json", self.audit), ("intake.json", self.intake)):
            text = dump_json(obj)
            if sha256_bytes(text.encode("utf-8")) != self._seen[name]:
                self._seen[name] = write_file(self.at(name), text)

    def next_serial(self) -> int:
        self.audit["serial"] += 1
        return self.audit["serial"]

    # answers: intake.json holds, per key, a list; the last one is in force
    def answer(self, key: str, default=None):
        rows = self.intake.get("answers", {}).get(key)
        return rows[-1]["value"] if rows else default

    def record_answer(self, key: str, value, by: str, **more) -> None:
        self.intake.setdefault("answers", {}).setdefault(key, []).append(
            dict({"value": value, "by": by, "at": now(), "level": "reported"}, **more))

    def log(self, script: str, subcommand: str, ids, rc: int, **masked) -> None:
        """One line in actions.log. A masked argument is logged as its kind and length."""
        parts = [now(), script, subcommand, ",".join(str(i) for i in ids) or "-", "rc=%d" % rc]
        parts += ["%s=<%s, %d>" % (k, type(v).__name__, len(v) if hasattr(v, "__len__") else 1) for k, v in sorted(masked.items())]
        self._append("actions.log", " ".join(escape(view.mask(p)[0]).replace(" ", "_") if i > 1 else p
                                             for i, p in enumerate(parts)) + "\n")
        self._versions(script)

    def log_line(self, text: str) -> None:
        self._append("actions.log", "%s %s\n" % (now(), escape(text)))

    def _versions(self, script: str) -> None:
        row = "%s\t%s\t%s\n" % (SKILL_VERSION, script, sha256_path(os.path.join(SCRIPTS, script)))
        path = self.at("tool-versions.tsv")
        have = read_bytes(path).decode("utf-8") if os.path.exists(path) else ""
        if row not in have:
            self._append("tool-versions.tsv", ("" if have else "skill_version\tscript\tsha256\n") + row)

    def _append(self, name: str, text: str) -> None:
        fd = os.open(self.at(name), os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)


# ------------------------------------------------------------------ main

def run_main(func, argv=None) -> int:
    """Exit codes of every script: 0 done, 1 refused or check failed, 2 usage or environment error."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="surrogateescape")
    os.umask(0o077)
    try:
        return func(argv)
    except Refused as exc:
        sys.stderr.write("refused: %s\n" % escape(str(exc)))
        return 1
    except (Environment, OSError, UnicodeError) as exc:
        sys.stderr.write("error: %s\n" % escape(str(exc)))
        return 2
