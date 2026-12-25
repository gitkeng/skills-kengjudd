#!/usr/bin/env python3
"""Turn the files of a registered bundle into fact tables, and print rows of them inside a fence.

  facts.py parse --workspace DIR [BUNDLE]
  facts.py diff  --workspace DIR [BUNDLE]          what changed since the bundle before it
  facts.py anomalies --workspace DIR [BUNDLE]     run the shipped rules over the tables
  facts.py show  --workspace DIR [TABLE] [--bundle BUNDLE] [--rows FROM-TO] [--where COLUMN=VALUE]

Everything a table holds was reported by a host nobody trusts. A string from the host is stored
escaped, never raw. A parser never guesses: a line it cannot read is counted and listed, and an
output that is not empty and gives no row makes the table "unparsed", never "none".

Exit codes: 0 done, 1 refused, 2 usage or environment error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse      # noqa: E402
import base64        # noqa: E402
import binascii      # noqa: E402
import datetime      # noqa: E402
import hashlib       # noqa: E402
import re            # noqa: E402

import view                                              # noqa: E402
from lha import anomalies, bundle as bundles, core, parsers, reading, winparsers     # noqa: E402
from lha.parsers import stamp, text                      # noqa: E402

# table -> (column, type, data class of the template it comes from). An indicator is compared with the columns
# of the types address, name, path, account, port, hash and text. A word, an id and a place are made by this
# script; in the processing mode scripts-only no other column is shown.
MADE_HERE = ("id", "word", "place")
TABLES = {
    "identity": (("hostname", "name", "general"), ("os_id", "text", "general"), ("release", "text", "general"), ("arch", "text", "general"),
                 ("kernel", "text", "general"), ("machine_id", "text", "general"), ("boot_id", "text", "general"),
                 ("boot_time", "time", "general"), ("zone", "text", "general"), ("vendor", "text", "general"),
                 ("product", "text", "general"), ("product_uuid", "text", "general"), ("os_installed", "word", "-"),
                 ("filesystem_created", "word", "-"), ("boundaries", "word", "-")),
    "identifiers": (("kind", "word", "-"), ("value", "text", "general"), ("of", "name", "general")),
    "tools": (("path", "path", "general"), ("sha256", "hash", "general"), ("algorithm", "word", "-"), ("other_hash", "hash", "general"),
              ("bytes", "number", "general")),
    "sessions": (("kind", "word", "-"), ("account", "account", "general"), ("line", "name", "general"), ("start", "time", "general"),
                 ("time_basis", "word", "-"), ("printed", "text", "general"), ("idle", "text", "general"), ("pid", "number", "general"),
                 ("from", "address", "general")),
    "processes": (("sample", "word", "-"), ("pid", "number", "general"), ("ppid", "number", "general"), ("uid", "number", "general"),
                  ("euid", "number", "general"), ("account", "account", "general"), ("state", "text", "general"), ("tty", "number", "general"),
                  ("flags", "number", "general"), ("start", "time", "general"), ("start_after_reading", "word", "-"),
                  ("program", "name", "general"), ("path", "path", "general"), ("deleted", "word", "-")),
    "log-coverage": (("log", "name", "general"), ("class", "word", "-"), ("recorded", "word", "-"), ("keep_days", "number", "config"),
                     ("oldest", "time", "log"), ("oldest_basis", "word", "-"), ("newest", "time", "log"), ("newest_basis", "word", "-"),
                     ("files", "number", "general"), ("bytes", "number", "general")),
    "log-files": (("path", "path", "general"), ("type", "word", "-"), ("bytes", "number", "general"), ("mode", "text", "general"),
                  ("uid", "number", "general"), ("mtime", "time", "general"), ("ctime", "time", "general"), ("edge", "word", "-"),
                  ("record", "text", "log")),
    "log-settings": (("file", "path", "general"), ("line", "number", "general"), ("setting", "text", "config")),
    "marks": (("kind", "word", "-"), ("path", "path", "general")),
    **parsers.TABLES,
}
MAX_ROWS = 200


def columns(table: str) -> tuple:
    """(column, type, data class) of a table; the lists of states and of unread lines hold nothing from the host."""
    if table == "tables":
        return tuple((c, "word", "-") for c in ("table", "state", "rows", "unparsed", "sources"))
    if table == "unparsed":
        return (("table", "word", "-"), ("src", "place", "-"))
    return (("id", "id", "-"),) + TABLES[table] + (("src", "place", "-"),)


# ------------------------------------------------------------ collecting

class Facts:
    """Rows, unread lines and the state of every table of one bundle."""

    def __init__(self, b):
        self.b, self.base = b, bundles.base_epoch(b)
        self.rows = {t: [] for t in TABLES}
        self.unread, self.sources = [], {t: {} for t in TABLES}

    def add(self, table: str, src: str, **cells) -> None:
        self.rows[table].append(dict(cells, src=src))

    def miss(self, table: str, place: str) -> None:
        self.unread.append((table, place))

    def source(self, table: str, step: str) -> list:
        """[(part, file)] of the outputs of a step that feeds a table; the step is remembered, whatever became of it."""
        step = self.either(step)
        rec = self.b.steps.get(step)
        self.sources[table][step] = rec["status"] if rec else "no record"
        if not rec:
            return []
        out = [(n, f) for n in sorted(rec["parts"]) for f in self.b.outputs(step, n) if f.startswith("raw/") and self.b.files[f][0]]
        for _n, rel in out:
            if self.b.files[rel][0] > bundles.MAX_OUTPUT:
                self.miss(table, "%s:%s:too-large" % (step, rel))
        return [(n, f) for n, f in out if self.b.files[f][0] <= bundles.MAX_OUTPUT]

    def either(self, step: str, *_same) -> str:
        """The step of this bundle that reads what a shipped step reads: each stage has a prefix of its own before the same name."""
        if step in self.b.steps or not re.match(r"(?:p|q|f)-", step):
            return step
        return next((s for s in self.b.steps if re.sub(r"^(?:p|q|f|g\d+)-", "", s) == step[2:]), step)

    def lines(self, table: str, step: str):
        """(place, line as bytes) of every line of a step's output."""
        step = self.either(step)
        for _n, rel in self.source(table, step):
            for n, line in enumerate(self.b.data(rel).split(b"\n"), 1):
                if line:
                    yield "%s:%s:%d" % (step, rel, n), line

    def records(self, table: str, step: str):
        """(place, [name, link target]) of a listing: each of the two fields ends in a NUL byte."""
        step = self.either(step)
        for _n, rel in self.source(table, step):
            cells = self.b.data(rel).split(b"\0")
            if cells.pop() or len(cells) % 2:
                self.miss(table, "%s:%s:end" % (step, rel))
            for n in range(0, len(cells) - 1, 2):
                yield "%s:%s:%d" % (step, rel, n // 2 + 1), cells[n:n + 2]

    def members(self, table: str, step: str):
        """(place, member) of every file of an output that holds several behind name headers."""
        step = self.either(step)
        for part, rel in self.source(table, step):
            got = bundles.split_members(self.b, step, part)
            if not got:
                self.miss(table, "%s:%s:1" % (step, rel))
            for m in got:
                place = "%s:%s:%d" % (step, rel, m["line"] or 1)
                if m["imitation"]:
                    self.add("marks", place, kind="separator-imitation", path=text(m["path"]))
                if m["status"] == "failed":
                    self.miss(table, place)
                yield place, m

    def state(self, table: str) -> str:
        """What stands behind a table, in one word, so that "no row" is never read as "nothing there"."""
        bad = any(t == table for t, _p in self.unread)
        words = set(self.sources[table].values())
        if self.rows[table]:
            return "partly-parsed" if bad else "parsed"
        if bad:
            return "unparsed"
        if table == "marks" or words & {"collected", "empty"}:
            return "none"
        known = sorted(words - {"no record"})
        return "not-collected (%s)" % (bundles.worst(known) if known else "not-run")


# --------------------------------------------------------------- identity

def _os_release(got: dict) -> tuple:
    """(id, exact release). The family's own file is taken where it names a minor release that os-release leaves out."""
    fields = dict(re.findall(r"(?m)^([A-Z_]+)=[\"']?([^\"'\n]*)[\"']?$", got.get("/etc/os-release", "")))
    os_id, release = fields.get("ID", ""), fields.get("VERSION_ID", "")
    m = re.match(r"(.{2,60}?) release (\d[\d.]*)", got.get("/etc/redhat-release") or got.get("/etc/system-release") or "")
    if m:
        name = m.group(1).lower()
        os_id = os_id or ("rhel" if name.startswith("red hat") else name.split()[0])
        exact = m.group(2)
    else:
        exact = got.get("/etc/debian_version", "").strip()
        os_id = os_id or ("debian" if re.fullmatch(r"\d+(\.\d+)?", exact) else "")
    if re.fullmatch(r"\d[\d.]*", exact) and (not release or exact.startswith(release + ".")):
        release = exact
    return os_id, release


_ARCH = re.compile(r"[.-](x86_64|amd64|aarch64|arm64|i[3-6]86|ppc64le|ppc64|s390x|armv7l|riscv64)$")
_MAC = re.compile(r"([0-9a-f]{2}:){5}[0-9a-f]{2}")


def parse_identity(f: Facts) -> None:
    got, verified, exact, src = {}, True, True, ""
    for step in (f.either("p-ident", "q-ident"), "p-clockfiles"):
        for place, m in f.members("identity", step):
            if m["status"] in ("collected", "truncated"):
                path = text(m["path"])
                got[path] = m["data"].decode("utf-8", "surrogateescape")
                verified, exact, src = verified and m["verified"], exact and (m["verified"] or m["exact"]), src or place
                iface, mac = re.fullmatch(r"/sys/class/net/([^/]+)/address", path), got[path].strip()
                if iface and _MAC.fullmatch(mac) and mac != "00:00:00:00:00:00":
                    f.add("identifiers", place, kind="mac", value=mac, of=iface.group(1))
    first = {k: text(v.split("\n", 1)[0].strip().encode("utf-8", "surrogateescape")) for k, v in got.items()}
    if got:
        os_id, release = _os_release(got)
        kernel, hostname = first.get("/proc/sys/kernel/osrelease", ""), first.get("/proc/sys/kernel/hostname", "")
        arch, uuid = _ARCH.search(kernel), first.get("/sys/class/dmi/id/product_uuid", "").lower()
        f.add("identity", src, hostname=hostname, os_id=view.escape(os_id), release=view.escape(release), kernel=kernel,
              arch=arch.group(1) if arch else "", machine_id=first.get("/etc/machine-id"), boot_id=first.get("/proc/sys/kernel/random/boot_id"),
              boot_time=stamp(f.base) if f.base is not None else "", zone=first.get("/etc/timezone"),
              vendor=first.get("/sys/class/dmi/id/sys_vendor"), product=first.get("/sys/class/dmi/id/product_name"), product_uuid=uuid,
              os_installed="not-collected", filesystem_created="not-collected", boundaries="verified" if verified else "by-count" if exact else "unverified")
        for kind, value in (("hostname", hostname), ("machine-id", first.get("/etc/machine-id")), ("product-uuid", uuid)):
            if value:
                f.add("identifiers", src, kind=kind, value=value)
    for place, m in f.members("identifiers", "p-hostkeys"):
        name = text(m["path"])
        if m["status"] == "collected" and re.fullmatch(r"/etc/ssh/ssh_host_[a-z0-9_]+_key\.pub", name):
            try:
                blob = base64.b64decode(m["data"].split()[1], validate=True)
            except (IndexError, binascii.Error, ValueError):
                f.miss("identifiers", place)
                continue
            f.add("identifiers", place, kind="host-key", of=name,
                  value="SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode("ascii").rstrip("="))
    for place, (listed, target) in f.records("identifiers", "p-ids"):
        m = _LISTED.fullmatch(listed)
        if not m:
            f.miss("identifiers", place)
        elif m.group("path").startswith(b"/dev/disk/by-uuid/"):
            f.add("identifiers", place, kind="volume-uuid", value=text(m.group("path")[18:]).lower(), of=text(target.split(b"/")[-1]))


_LISTED = re.compile(rb"(?P<dev>-?\d+) (?P<ino>\d+) (?P<links>\d+) (?P<mode>[0-7]+) (?P<uid>\d+) (?P<gid>\d+) (?P<size>\d+) "
                     rb"(?P<atime>-?\d+(?:\.\d+)?) (?P<mtime>-?\d+(?:\.\d+)?) (?P<ctime>-?\d+(?:\.\d+)?) (?P<type>\S) (?P<path>/.*)", re.S)


# ------------------------------------------------------------------ tools

_HASHED = re.compile(rb"(?P<esc>\\?)(?P<hash>[0-9a-f]{64}|[0-9a-f]{40}|[0-9a-f]{32}) [ *](?P<path>/.*)")
_OPENSSL = re.compile(rb"(?P<esc>)SHA2?-?256\((?P<path>/.*)\)= (?P<hash>[0-9a-f]{64})")
_ALGORITHM = {64: "sha256", 40: "sha1", 32: "md5"}


def parse_tools(f: Facts) -> None:
    sizes = {bundles.unescape(t["path"]): t["size"] for t in f.b.trace if t["step"] == f.either("p-tools") and t["when"] == "before"}
    for place, line in f.lines("tools", "p-tools"):
        m = _HASHED.fullmatch(line) or _OPENSSL.fullmatch(line)
        if not m:
            f.miss("tools", place)
            continue
        path, digest = m.group("path"), m.group("hash").decode("ascii")
        if m.group("esc"):                   # the tool marks a name with a line end or a backslash this way
            path = re.sub(rb"\\([\\nr])", lambda x: {b"\\": b"\\", b"n": b"\n", b"r": b"\r"}[x.group(1)], path)
        kind = _ALGORITHM[len(digest)]
        f.add("tools", place, path=text(path), algorithm=kind, bytes=sizes.get(path),
              **{"sha256" if kind == "sha256" else "other_hash": digest})


# --------------------------------------------------------------- sessions

_WHEN = r"(?P<when>\d{4}-\d\d-\d\d \d\d:\d\d|[A-Z][a-z]{2} [ \d]\d \d\d:\d\d)"
_SESSIONS = [(kind, re.compile(rx)) for kind, rx in (
    ("boot", r"\s+system boot\s+%s" % _WHEN),
    ("run-level", r"\s+run-level \S\s+%s(?:\s+last=.*)?" % _WHEN),
    ("clock-change", r"\s+clock change\s+%s" % _WHEN),
    ("login-prompt", r"LOGIN\s+(?P<line>\S+)\s+%s\s+(?P<pid>\d+) id=\S*" % _WHEN),
    ("init-ended", r"\s+%s\s+(?P<pid>\d+) id=\S*\s+term=-?\d+ exit=-?\d+" % _WHEN),      # a start script of an old init: no terminal
    ("ended", r"\s+(?P<line>\S+)\s+%s\s+(?P<pid>\d+) id=\S*\s+term=-?\d+ exit=-?\d+" % _WHEN),
    ("user", r"(?P<account>\S+)\s+[+?-]?\s*(?P<line>\S+)\s+%s\s+(?P<idle>\.|old|\?|\d\d:\d\d)\s+(?P<pid>\d+)(?:\s+\((?P<from>.*)\))?\s*" % _WHEN),
)]
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _date(printed: str, now, zone: int = 0) -> tuple:
    """(time in UTC, basis) of a printed time. Without a year it is the last such day that is not later than now."""
    m = re.fullmatch(r"([A-Z][a-z]{2}) +(\d{1,2}) (\d\d):(\d\d)(?::(\d\d))?", printed)
    try:
        if not m:
            made = datetime.datetime.strptime(printed, "%Y-%m-%d %H:%M").replace(tzinfo=datetime.timezone.utc)
            return stamp(made.timestamp() - zone), "as-printed"
        for year in (now.year, now.year - 1) if now and m.group(1) in _MONTHS else ():
            made = datetime.datetime(year, _MONTHS.index(m.group(1)) + 1, int(m.group(2)), int(m.group(3)), int(m.group(4)),
                                     int(m.group(5) or 0), tzinfo=datetime.timezone.utc) - datetime.timedelta(seconds=zone)
            if made <= now + datetime.timedelta(days=1):
                return made.strftime("%Y-%m-%dT%H:%M:%SZ"), "year-inferred"
    except ValueError:
        pass
    return "", "no-year"


def _host_now(f: Facts):
    return core.parse_time(f.b.run["hostclock"][0]["utc"]) if f.b.run["hostclock"] else None


def parse_sessions(f: Facts) -> None:
    now = _host_now(f)
    for place, line in f.lines("sessions", "pre-who"):
        shown = line.decode("utf-8", "surrogateescape")
        kind, m = next(((k, rx.fullmatch(shown)) for k, rx in _SESSIONS if rx.fullmatch(shown)), ("", None))
        if not m:
            f.miss("sessions", place)
            continue
        got = m.groupdict()
        when, basis = _date(got["when"], now)
        f.add("sessions", place, kind=kind, start=when, time_basis=basis, printed=got["when"], idle=got.get("idle"), pid=got.get("pid"),
              **{k: text(got[k].encode("utf-8", "surrogateescape")) for k in ("account", "line", "from") if got.get(k)})


# -------------------------------------------------------------- processes

_PS_HEAD = re.compile(rb"\s*PID\s+PPID\s+UID\s+GID\s+STAT\s+STARTED\s+COMMAND\s*")
_PS = re.compile(rb"\s*(\d+)\s+(\d+)\s+(-?\d+)\s+(-?\d+)\s+(\S+)\s+[A-Z][a-z]{2} ([A-Z][a-z]{2}) +(\d+) (\d\d):(\d\d):(\d\d) (\d{4}) (.*)")


def _accounts(f: Facts) -> dict:
    """{user id: account} from the local account file of the bundle."""
    names = {}
    for _place, m in f.members("processes", "pre-accounts"):
        for line in m["data"].split(b"\n") if m["path"] == b"/etc/passwd" else ():
            cells = line.split(b":")
            if len(cells) == 7 and re.fullmatch(rb"\d{1,10}", cells[2]):
                names.setdefault(cells[2].decode("ascii"), text(cells[0]))
    return names


def _programs(f: Facts, step: str) -> dict:
    """{process id: {path, deleted}} from the program links."""
    out = {}
    for _place, (link, target) in f.records("processes", step):
        m = re.fullmatch(rb"/proc/(?:\./)?(\d+)/exe", link)
        if m and target:
            gone = target.endswith(b" (deleted)")
            out[m.group(1).decode("ascii")] = {"path": text(target[:-10] if gone else target), "deleted": "yes" if gone else "no"}
    return out


def parse_processes(f: Facts) -> None:
    accounts, links, again = _accounts(f), _programs(f, f.either("p-links", "q-links")), _programs(f, "x-links")
    for place, line in f.lines("processes", "s0-proc"):
        cells = line.split(b"\t")
        # OPEN(D): the parting of the fields of this built-in step is in no text; TAB, in the order the annex lists them.
        if len(cells) == 9 and set(cells[2:4]) <= {b"", b"-"}:
            cells[2:4] = b"", b""                       # it ended between the two files that were read of it: no account is known
        if len(cells) != 9 or any(not re.fullmatch(rb"-?\d{1,20}", c) for c in cells[:2] + [c for c in cells[2:4] if c] + cells[5:7] + cells[8:]):
            f.miss("processes", place)
            continue
        state, comm = text(cells[4]), text(cells[7])
        pid, ppid, uid, euid, tty, flags, ticks = [cells[i].decode("ascii") for i in (0, 1, 2, 3, 5, 6, 8)]
        seconds, read_at = int(ticks) / 100, f.b.steps["s0-proc"]["parts"][0]["begin"]
        f.add("processes", place, sample="first", pid=pid, ppid=ppid, uid=uid, euid=euid, account=accounts.get(uid), state=state,
              tty=tty, flags=flags, start=stamp(f.base + seconds) if f.base is not None else "",
              start_after_reading="yes" if read_at is not None and seconds > read_at + 1 else "no", program=comm, **links.get(pid, {}))
    for sample, step, programs in (("second", "pre-ps", links), ("repeat", "x-ps", again or links)):
        for place, line in f.lines("processes", step):
            if _PS_HEAD.fullmatch(line):
                continue
            m = _PS.fullmatch(line)
            if not m or m.group(6).decode("ascii") not in _MONTHS:
                f.miss("processes", place)
                continue
            pid, ppid, uid, _gid, _state, month, day, hh, mm, ss, year = [x.decode("ascii", "replace") for x in m.groups()[:11]]
            f.add("processes", place, sample=sample, pid=pid, ppid=ppid, uid=uid, account=accounts.get(uid), state=text(m.group(5)),
                  start="%s-%02d-%02dT%s:%s:%sZ" % (year, _MONTHS.index(month) + 1, int(day), hh, mm, ss), program=text(m.group(12)),
                  **programs.get(pid, {}))


# ----------------------------------------------------------- log coverage

_CLASS = (                                   # name of a log below /var/log/ -> event classes it would hold
    (r"(?:auth\.log|secure)", ("logon", "privilege")), (r"(?:wtmp|btmp|lastlog)", ("logon",)), (r"audit/audit\.log", ("logon", "program-start")),
    (r"(?:httpd|apache2|nginx)/.*", ("web",)), (r"(?:messages|syslog|kern\.log|boot\.log|cron)", ("system",)))
_SIBLING = re.compile(r"(?P<log>.*?)(?:\.\d+|-\d{8}(?:-\d+)?)?(?:\.(?:gz|bz2|xz|zst))?", re.S)
_PERIOD = {"daily": 1, "weekly": 7, "monthly": 30, "yearly": 365}
_FIRST = (("rfc3339", re.compile(r"(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)")),
          ("epoch", re.compile(r"(?:type=\S+ )?msg=audit\((\d{9,11})\.\d+:\d+\)")),
          ("web", re.compile(r"\S+ \S+ .{1,64} \[(\d\d)/([A-Z][a-z]{2})/(\d{4}):(\d\d:\d\d:\d\d) ([+-]\d{4})\]")),
          ("syslog", re.compile(r"([A-Z][a-z]{2} [ \d]\d \d\d:\d\d:\d\d) ")))


def _offset(word: str) -> int:
    digits = word.replace(":", "")
    return 0 if word == "Z" else (int(digits[1:3]) * 3600 + int(digits[3:5]) * 60) * (-1 if digits[0] == "-" else 1)


def record_time(line: str, now, zone: int) -> tuple:
    """(time in UTC, basis) of a log record that begins with one of four forms, or ('', 'unread')."""
    for name, rx in _FIRST:
        m = rx.match(line)
        if not m:
            continue
        g = m.groups()
        try:
            if name == "epoch":
                return stamp(g[0]), "epoch"
            if name == "syslog":
                when, basis = _date(g[0], now, zone)
                return when, "syslog-" + basis
            if name == "web":
                g = ("%s-%02d-%s" % (g[2], _MONTHS.index(g[1]) + 1, g[0]), g[3], g[4])
            made = datetime.datetime.strptime(g[0] + g[1], "%Y-%m-%d%H:%M:%S").replace(tzinfo=datetime.timezone.utc)
            return stamp(made.timestamp() - _offset(g[2])), name
        except ValueError:
            break
    return "", "unread"


def _settings(f: Facts) -> list:
    """[(step, file, setting)] in file order, from the lines that a fixed pattern picked out of the configuration."""
    out = []
    for step in map(f.either, ("p-audit-conf", "p-log-jrn", "p-log-fwd", "p-log-rot")):
        for part, rel in f.source("log-settings", step):
            files = bundles.operands(f.b, step, part)[1]
            rows = bundles.original_paths(f.b, step, files)
            for n, line in enumerate(f.b.data(rel).split(b"\n"), 1):
                if not line:
                    continue
                place = "%s:%s:%d" % (step, rel, n)
                k = next((i for i, op in enumerate(files) if re.match(re.escape(op) + rb":\d+:", line)), None)
                if k is None:
                    f.miss("log-settings", place)
                    continue
                number, _, setting = line[len(files[k]) + 1:].partition(b":")
                name = text(bundles.unescape(rows[k]["path"]) if rows[k] else files[k])
                f.add("log-settings", place, file=name, line=number.decode("ascii"), setting=text(setting.strip()))
                out.append((step, name, setting.decode("utf-8", "surrogateescape").strip()))
    return out


def _keep_days(settings: list) -> tuple:
    """([(names of a block, days it keeps)], days of the common part) of the rotation settings; None where size decides."""
    common, blocks = {}, []
    for step, file, setting in settings:
        words = setting.rstrip("{").split() if step.endswith("-log-rot") else []
        if not words:
            continue
        if setting.endswith("{"):
            blocks.append((file, words, {}))
            continue
        own = blocks[-1][2] if blocks and blocks[-1][0] == file else common if file == "/etc/logrotate.conf" else {}
        if words[0] in _PERIOD:
            own["period"] = _PERIOD[words[0]]
        elif words[0] == "rotate" and len(words) == 2 and re.fullmatch(r"\d{1,5}", words[1]):
            own["rotate"] = int(words[1])
        elif words[0] in ("size", "maxsize"):
            own["by_size"] = True

    def days(own):
        v = dict(common, **own)
        return None if v.get("by_size") or "period" not in v or "rotate" not in v else v["period"] * v["rotate"]
    return [(names, days(own)) for _f, names, own in blocks], days({})


def _is_like(pattern: str, name: str) -> bool:
    return bool(re.fullmatch("[^/]*".join(re.escape(p) for p in pattern.strip("\"'").split("*")), name))


def parse_logs(f: Facts) -> None:
    now, edges, listed, logs = _host_now(f), {}, {}, {}
    zone = _offset(f.b.run["hostclock"][0]["offset"]) if now else 0
    for place, (entry, _target) in f.records("log-files", "pre-log-list"):
        m = _LISTED.fullmatch(entry)
        if not m:
            f.miss("log-files", place)
            continue
        listed[m.group("path")] = (place, int(m.group("size")))
        f.add("log-files", place, path=text(m.group("path")), type={b"f": "file", b"d": "folder", b"l": "link"}.get(m.group("type"), "other"),
              bytes=m.group("size").decode(), mode=m.group("mode").decode(), uid=m.group("uid").decode(),
              mtime=stamp(m.group("mtime")), ctime=stamp(m.group("ctime")))
    for step, edge in (("pre-log-first", "first"), ("pre-log-last", "last")):
        for place, m in f.members("log-files", step):
            if m["status"] == "collected":
                edges[(m["path"], edge)] = (place, m["data"].rstrip(b"\n"))
                f.add("log-files", place, path=text(m["path"]), type="file", edge=edge, record=text(m["data"].rstrip(b"\n")))
    blocks, common = _keep_days(_settings(f))
    f.sources["log-coverage"] = dict(f.sources["log-files"])
    for path, (place, size) in sorted(listed.items()):
        name = path.decode("utf-8", "surrogateescape")
        if name.startswith("/var/log/"):
            log = logs.setdefault(_SIBLING.fullmatch(name).group("log"), {"src": place, "bytes": 0, "paths": []})
            log["bytes"] += size
            log["paths"].append(path)
    exec_rule = next((g["exec"] for g in reversed(f.b.run["gates"]) if g["gate"] == "audit"), "unknown")
    for name, log in sorted(logs.items()):
        classes = next((c for rx, c in _CLASS if re.fullmatch("/var/log/" + rx, name)), ())
        times = {}
        for edge in ("first", "last"):
            got = next((edges[(p, edge)] for p in log["paths"] if (p, edge) in edges), None)
            times[edge] = record_time(got[1].decode("utf-8", "surrogateescape"), now, zone) if got else ("", "not-collected")
        days = next((d for names, d in blocks if any(_is_like(n, name) for n in names)), common)
        for kind in classes:
            # Only what a collected setting shows is yes or no: that a log exists does not show what is written to it.
            f.add("log-coverage", log["src"], log=text(name.encode("utf-8", "surrogateescape")),
                  recorded=exec_rule if kind == "program-start" else "unknown", keep_days=days, oldest=times["first"][0],
                  oldest_basis=times["first"][1], newest=times["last"][0], newest_basis=times["last"][1], files=len(log["paths"]),
                  bytes=log["bytes"], **{"class": kind})


# --------------------------------------------------------- parse and store

PARSERS = (parse_identity, parse_tools, parse_sessions, parse_processes, parse_logs) + parsers.PARSERS
Facts.LISTED, Facts.stat_rows = _LISTED, parsers.stat_rows


def derive(b) -> Facts:
    """Every table of a bundle, from its files alone: the same bundle gives the same tables."""
    f = Facts(b)
    for parser in () if not b.run else winparsers.PARSERS if core.OS == "windows" else PARSERS:    # a hand-typed bundle has no steps to parse; it is read through view.py
        parser(f)
    return f


def files_of(f: Facts) -> dict:
    """{file name: text}: one file for each table, the state of the tables, the lines no parser could read."""
    def table(name, rows):
        return core.tsv([c for c, _t, _k in columns(name)], rows)

    out = {t + ".tsv": table(t, [dict(r, id="%s-%d" % (t, n)) for n, r in enumerate(rows, 1)]) for t, rows in f.rows.items()}
    out["unparsed.tsv"] = table("unparsed", [{"table": t, "src": p} for t, p in f.unread])
    out["tables.tsv"] = table("tables", [
        {"table": t, "state": f.state(t), "rows": len(f.rows[t]), "unparsed": sum(1 for u, _p in f.unread if u == t),
         "sources": ", ".join("%s %s" % s for s in f.sources[t].items())} for t in TABLES])
    return out


def parse_bundle(ws, bundle_id: str) -> list:
    """The tables of a registered bundle, derived again from its files; returns the rows of tables.tsv."""
    return store(ws, bundle_id, derive(reading.registered_bundle(ws, bundle_id)[0]))


# table -> the columns that name an object, and those whose change is reported
DIFFED = {"listeners": (("proto", "address", "port"), ("program", "account")), "accounts-keys": (("kind", "account", "key_fp", "file"), ("uid", "admin", "login",
          "hash_field_class", "last_change_day", "options", "ctime")), "persistence": (("kind", "name", "file", "runs"), ("account", "active", "sha256", "ctime")),
          "packages": (("name", "arch"), ("version",)), "identity": (("hostname",), ("release", "kernel", "machine_id", "boot_time")),
          "tools": (("path",), ("sha256",))}
DERIVED = {"diff": (("change", "word", "-"), ("table", "word", "-"), ("object", "text", "general"), ("was", "text", "general"), ("now", "text", "general")),
           "anomalies": (("id", "id", "-"), ("rule", "word", "-"), ("category", "word", "-"), ("object", "text", "general"), ("detail", "text", "config"),
                         ("place", "place", "-"), ("state", "word", "-")),
           "grouped": (("id", "id", "-"), ("category", "word", "-"), ("object", "text", "general"), ("when", "time", "-"))}


def comparable(old: Facts, new: Facts, table: str) -> bool:
    """Two tables are compared only when the same kinds of steps stood behind both: a step not run is no removal."""
    def got(f):
        return {re.sub(r"^(?:p|q|f|g\d+)-", "", s) for s, w in f.sources[table].items() if w in ("collected", "empty", "absent")}
    return got(old) == got(new) != set()


def compare(old: Facts, new: Facts) -> tuple:
    """(rows of the difference, tables that were not compared)."""
    rows, left = [], []
    for table, (keys, cells) in DIFFED.items():
        if not comparable(old, new, table) and table not in ("identity", "listeners"):
            left.append(table)
            continue
        a, b = ({tuple(str(r.get(k) or "") for k in keys): r for r in f.rows[table]} for f in (old, new))
        for k in sorted(set(a) | set(b)):
            was, now = (", ".join("%s=%s" % (c, r[c]) for c in cells if r.get(c)) if r else "" for r in (a.get(k), b.get(k)))
            if was != now or (k in a) != (k in b):
                rows.append({"change": "added" if k not in a else "removed" if k not in b else "changed", "table": table,
                             "object": " ".join(x for x in k if x), "was": was, "now": now})
    return rows, left


def reference_of(ws) -> tuple:
    """({path: SHA-256}, {SHA-256}) of the registered known-good references: lines of a hash list, as a hash tool prints them."""
    by_path, values = {}, set()
    for r in ws.audit.get("offhost", {}).values():
        if r["kind"] != "known-good-reference" or r["not_accepted_because"]:
            continue
        data = core.read_bytes(ws.at(r["file"]))
        if core.sha256_bytes(data) != r["sha256"]:
            raise core.Refused("the off-host record %s is no longer the registered file" % r["id"])
        for m in re.finditer(rb"(?m)^([0-9a-f]{64}) [ *](/.*)$", data):
            by_path.setdefault(text(m.group(2)), set()).add(m.group(1).decode())
            values.add(m.group(1).decode())
    return by_path, values


def mark(ws, bundle_id: str, b=None) -> list:
    """Run the rules on a bundle, keep the register, and open a stop record where a tool differs from its reference."""
    import audit
    f, record = derive(b or reading.registered_bundle(ws, bundle_id)[0]), reading.record_of(ws, bundle_id)
    by_path, values = reference_of(ws)
    found, d = anomalies.run(ws, f, record, frozenset(values)), anomalies.register(ws)
    differ = [t["path"] for t in f.rows["tools"] if t.get("sha256") and t["path"] in by_path and t["sha256"] not in by_path[t["path"]]]
    new = anomalies.merge(d, bundle_id, found)
    d["tools_compared"] = dict(d.get("tools_compared", {}), **{bundle_id: sum(1 for t in f.rows["tools"] if t["path"] in by_path)})
    anomalies.save(ws, d)
    if differ and not any(s["cause"] == "host-untrusted" and bundle_id in s["what"] for s in ws.audit["stops"].values()):
        audit.open_stop(ws, "facts.py anomalies", "host-untrusted", "bundle %s: %d tool(s) of the host differ from the known-good reference: %s" % (
            bundle_id, len(differ), ", ".join(differ[:10])), "facts.py anomalies")
        ws.save()
    return new


def derived_rows(ws, bundle_id: str, table: str) -> list:
    if table == "anomalies":
        return [dict(a, id=i, state="open" if anomalies.is_open(a) else "explained by " + a["resolution"]["category"],
                     rule=str(a["rule"])) for i, a in anomalies.register(ws)["rows"].items() if a["last"] == bundle_id]
    if table == "grouped":                              # what an anomaly that stands for many consists of, over all visits
        return [{"id": i, "category": cat, "object": obj, "when": when} for i, a in anomalies.register(ws)["rows"].items()
                for cat, obj, when in a.get("members", ())]
    ids = [p["returned"]["bundle"] for p in ws.audit["packages"].values() if p.get("returned")]
    before = ids[:ids.index(bundle_id)] if bundle_id in ids else []
    if not before:
        raise core.Refused("no bundle came before %s" % bundle_id)
    rows, left = compare(*(derive(reading.registered_bundle(ws, i)[0]) for i in (before[-1], bundle_id)))
    return rows + [{"change": "not-compared", "table": t, "object": "", "was": "", "now": ""} for t in left]


def store(ws, bundle_id: str, f: Facts) -> list:
    """Write the tables with their hashes."""
    folder = core.make_dir(ws.at("20_facts", bundle_id))
    sums = ["%s  %s" % (core.write_file(os.path.join(folder, name), content, read_only=True), name)
            for name, content in sorted(files_of(f).items())]
    core.write_file(os.path.join(folder, "facts.sha256"), "\n".join(sums) + "\n", read_only=True)
    return table_rows(ws, bundle_id, "tables")


def table_rows(ws, bundle_id: str, table: str) -> list:
    """Rows of a stored table; refuses a file that is no longer the one that was written."""
    folder = ws.at("20_facts", bundle_id)
    if not os.path.isfile(os.path.join(folder, "facts.sha256")):
        raise core.Refused("no fact tables of bundle %s; run facts.py parse" % bundle_id)
    want = {ln[66:]: ln[:64] for ln in core.read_bytes(os.path.join(folder, "facts.sha256")).decode("ascii").split("\n")}
    if core.sha256_path(os.path.join(folder, table + ".tsv")) != want.get(table + ".tsv"):
        raise core.Refused("the table %s was changed after it was written; run facts.py parse again" % table)
    return core.read_tsv(os.path.join(folder, table + ".tsv"))


# ------------------------------------------------------------------- show

def shown_cell(value: str, kind: str, mode: str) -> tuple:
    """(the cell as this processing mode shows it, number of values masked)."""
    if kind in MADE_HERE or not value:
        return value, 0
    if mode == "scripts-only":
        return "<not shown>", 0
    return view.mask(value) if mode == "masked" else (value, 0)


def show(ws, bundle_id: str, table: str, first: int, last: int, where: str) -> None:
    mode, cols = reading.processing_mode(ws), DERIVED.get(table) or columns(table)
    rows = derived_rows(ws, bundle_id, table) if table in DERIVED else table_rows(ws, bundle_id, table)
    if where:
        name, eq, value = where.partition("=")
        kind = next((t for c, t, _k in cols if c == name), None)
        if not eq or not kind:
            raise core.Environment("--where takes COLUMN=VALUE with a column of the table")
        if mode == "scripts-only" and kind not in MADE_HERE:
            raise core.Refused("in processing mode scripts-only no value of the host can be asked for")
        rows = [r for r in rows if r[name] == value]
    state = None if table in DERIVED else next((r for r in table_rows(ws, bundle_id, "tables") if r["table"] == table), None)
    fence = view.Fence()
    fence.open("bundle %s  table %s  mode %s" % (bundle_id, table, mode),
               *(["state %(state)s; %(rows)s row(s); %(unparsed)s line(s) that no parser could read" % state] if state else []))
    masked = used = shown = 0
    for n, r in enumerate(rows[first - 1:last], first):
        cells = [(c,) + shown_cell(str(r[c] or ""), kind, mode) for c, kind, _cls in cols]
        line = "  ".join("%s=%s" % (c, view.cut(cell, view.MAX_LINE_CHARS)) for c, cell, _k in cells if cell)
        if shown and used + len(line) > view.MAX_OUTPUT_CHARS:
            break
        fence.line(n, line)
        used, shown, masked = used + len(line), shown + 1, masked + sum(k for _c, _v, k in cells)
    foot = ["%d row(s) shown of %d%s" % (shown, len(rows), " that fit --where" if where else "")]
    if first + shown <= len(rows):
        foot.append("go on with --rows %d-%d" % (first + shown, first + shown + MAX_ROWS - 1))
    if masked:
        foot.append("%d credential-shaped value(s) masked" % masked)
    fence.close(*foot)
    reading.log_view(ws, "facts.py", "%s.%s" % (bundle_id, table), "%d-%d" % (first, first + shown - 1), mode, "%d row(s)" % shown)


# ------------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="facts.py", description="Fact tables of a registered bundle.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("parse", help="write the tables of a bundle")
    p.add_argument("bundle", nargs="?", metavar="BUNDLE", help="default: the newest")
    d = sub.add_parser("diff", help="what changed between a bundle and the one before it")
    a = sub.add_parser("anomalies", help="run the anomaly rules over the tables of a bundle")
    for x in (d, a):
        x.add_argument("bundle", nargs="?", metavar="BUNDLE", help="default: the newest")
    q = sub.add_parser("show", help="print rows inside a fence")
    q.add_argument("table", nargs="?", default="tables", metavar="TABLE", help="without it: the state of every table")
    q.add_argument("--bundle", metavar="ID", help="default: the newest")
    q.add_argument("--rows", metavar="FROM-TO", default="1-%d" % MAX_ROWS)
    q.add_argument("--where", metavar="COLUMN=VALUE", default="")
    for x in (p, d, a, q):
        x.add_argument("--workspace", required=True, metavar="DIR")
    args = ap.parse_args(argv)
    where = getattr(args, "where", "")
    ws = core.Workspace(args.workspace)
    rc, ids = 2, []
    try:
        ident = reading.bundle_id(ws, args.bundle)
        ids.append(ident)
        if args.cmd == "parse":
            for r in parse_bundle(ws, ident):
                print("%-14s %-32s rows %-6s unparsed lines %s" % (r["table"], r["state"], r["rows"], r["unparsed"]))
        elif args.cmd == "diff":
            show(ws, ident, "diff", 1, MAX_ROWS, "")
        elif args.cmd == "anomalies":
            new = mark(ws, ident)
            rows = derived_rows(ws, ident, "anomalies")
            print("%d anomalies in %s, %d of them new, %d open; read them with facts.py show anomalies" % (
                len(rows), ident, len(new), sum(1 for r in rows if r["state"] == "open")))
        else:
            if args.table not in TABLES and args.table not in ("tables", "unparsed") and args.table not in DERIVED:
                raise core.Refused("no such table; the tables: %s, tables, unparsed, %s" % (", ".join(TABLES), ", ".join(DERIVED)))
            ids.append(args.table)
            m = re.fullmatch(r"([1-9]\d{0,8})-([1-9]\d{0,8})", args.rows)
            if not m or int(m.group(2)) < int(m.group(1)):
                raise core.Environment("--rows takes FROM-TO, for example 1-200")
            show(ws, ident, args.table, int(m.group(1)), min(int(m.group(2)), int(m.group(1)) + MAX_ROWS - 1), where)
        rc = 0
    except core.Refused:
        rc = 1
        raise
    finally:
        ws.log("facts.py", args.cmd, ids, rc, **({"where": where} if where else {}))
    return rc


if __name__ == "__main__":
    sys.exit(core.run_main(main))
