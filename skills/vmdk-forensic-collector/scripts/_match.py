"""Artifact-list matching against listings, and listing time helpers.

One implementation of the matching rules (mount prefix, case, hard-link names,
named streams, raw objects) so that extraction, verification and the gate
cannot disagree about what a row matches.

Library module: import it, do not run it. Standard library only.
"""
from __future__ import annotations

import datetime
import os
import re
from typing import Iterator, Optional

import _common
import _layout

# --------------------------------------------------------------------------- time

_TIME_RE = re.compile(
    r"^(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d)(?::(\d\d)(?:\.(\d+))?)?)?Z?$")
_DAY_CACHE = {}

# A live file belongs to the incident window when one of these is inside it.
WINDOW_COLUMNS = ("mtime", "ctime", "crtime", "fn_mtime", "fn_ctime", "fn_crtime")
# Access times are counted, never required.
ATIME_COLUMNS = ("atime", "fn_atime")


def parse_time(text) -> Optional[float]:
    """ISO 8601 UTC ('2026-12-05T05:12:00.1234567Z', date only allowed) -> Unix
    seconds as float, None when empty or not a time. Never compares strings."""
    if not text:
        return None
    m = _TIME_RE.match(text.strip())
    if not m:
        return None
    key = m.group(1) + m.group(2) + m.group(3)
    day = _DAY_CACHE.get(key)
    if day is None:
        try:
            day = (datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).toordinal()
                   - 719163) * 86400
        except ValueError:
            return None
        if len(_DAY_CACHE) > 100000:
            _DAY_CACHE.clear()
        _DAY_CACHE[key] = day
    hh, mm, ss = int(m.group(4) or 0), int(m.group(5) or 0), int(m.group(6) or 0)
    if hh > 23 or mm > 59 or ss > 60:
        return None
    frac = float("0." + m.group(7)) if m.group(7) else 0.0
    return day + hh * 3600 + mm * 60 + ss + frac


def window_of(case: dict):
    """(start, end) of the incident window as floats, or None when it is not
    recorded, not parseable, or reversed."""
    w = case.get("incident_window") or {}
    if not isinstance(w, dict):
        return None
    s, e = parse_time(str(w.get("start") or "")), parse_time(str(w.get("end") or ""))
    if s is None or e is None or s > e:
        return None
    return s, e


_WINDOW_DAYS = {}


def _window_days(start: float, end: float) -> tuple:
    """'YYYY-MM-DD' of the first and last day of a window (UTC)."""
    key = (start, end)
    hit = _WINDOW_DAYS.get(key)
    if hit is None:
        try:
            hit = tuple(datetime.datetime.fromtimestamp(int(t // 86400) * 86400, datetime.timezone.utc)
                        .strftime("%Y-%m-%d") for t in (start, end))
            if len(hit[0]) != 10 or len(hit[1]) != 10:
                hit = ("", "")
        except (ValueError, OverflowError, OSError):
            hit = ("", "")                  # no shortcut: every value is parsed
        if len(_WINDOW_DAYS) > 64:
            _WINDOW_DAYS.clear()
        _WINDOW_DAYS[key] = hit
    return hit


def times_in_window(row: dict, start: float, end: float) -> tuple:
    """(names of change/creation time columns inside the window,
        names of access time columns inside the window).

    Times are compared as numbers. Only as a shortcut, a value in the canonical form
    'YYYY-MM-DDT...' whose date lies before the window's first day or after its last day is
    dropped without being parsed (zero-padded dates order like their text); everything else,
    including every value on a boundary day and every other spelling, is parsed."""
    hit, ahit = [], []
    d0, d1 = _window_days(start, end)
    for cols, out in ((WINDOW_COLUMNS, hit), (ATIME_COLUMNS, ahit)):
        for c in cols:
            v = row.get(c)
            if not v:
                continue
            if d0 and v[10:11] == "T" and v[4:5] == "-" and v[7:8] == "-" and v[:4].isdigit():
                day = v[:10]
                if day < d0 or day > d1:
                    continue
            t = parse_time(v)
            if t is not None and start <= t <= end:
                out.append(c)
    return hit, ahit


# --------------------------------------------------------------------------- listing rows

_STREAM_RE = re.compile(r"(.+?):(\d+)(?:[|,;]\s?|$)", re.S)


def parse_streams(cell: str) -> list:
    """Listing `streams` cell ('name:size' items) -> [(name, size)]."""
    if not cell:
        return []
    return [(m.group(1), int(m.group(2))) for m in _STREAM_RE.finditer(cell)]


def flags_of(row: dict) -> set:
    return set(f for f in re.split(r"[|,;\s]+", row.get("flags") or "") if f)


def names_of(row: dict) -> list:
    """Every name of the entry: `path` first, then `other_paths`."""
    out = [row.get("path") or ""]
    other = row.get("other_paths") or ""
    if other:
        out.extend(p for p in other.split("|") if p)
    return out


def is_live_file(row: dict) -> bool:
    """A live regular file that can be an extraction target."""
    if row.get("state") != "live" or row.get("type") != "file":
        return False
    return "extension" not in (row.get("flags") or "") or "extension" not in flags_of(row)


def is_live(row: dict) -> bool:
    return row.get("state") == "live" and "extension" not in flags_of(row)


def iter_listing(evidence: str, volume_id: str) -> Iterator[dict]:
    return _common.read_tsv(_layout.listing_tsv(evidence, volume_id))


def is_ntfs(volume: dict) -> bool:
    return (volume.get("fstype") or "") == "ntfs"


# --------------------------------------------------------------------------- artifact lists

RAW_OBJECTS = ("mft", "logfile", "usnjrnl", "boot", "ext-journal", "xfs-log", "swap-volume", "gap", "vss-store")
_VSS_RE = re.compile(r"^/System Volume Information/[^/]*\{3808876b-c176-4e48-b7ae-04046e6cc752\}$", re.I)
_USN_RE = re.compile(r"^/\$Extend/\$UsnJrnl$", re.I)


class ArtifactList:
    def __init__(self, name: str):
        self.name = name
        self.path = _layout.artifact_list(name)
        comments = []
        self.rows = [r for r in _common.read_tsv(self.path, comments) if r.get("row")]
        self.case_insensitive = _common.case_insensitive_declared(comments)
        for r in self.rows:
            r["list"] = name
            if r.get("priority") not in _layout.PRIORITIES:
                raise ValueError("%s: row %s has priority %r" % (name, r.get("row"), r.get("priority")))
            if r.get("kind") not in ("file", "stream", "raw", "hash"):
                raise ValueError("%s: row %s has kind %r" % (name, r.get("row"), r.get("kind")))


def available_lists() -> list:
    """Names of every artifact list shipped with the skill."""
    d = os.path.dirname(_layout.artifact_list("x"))
    try:
        return sorted(f[:-4] for f in os.listdir(d) if f.endswith(".tsv"))
    except OSError:
        return []


def list_exists(name: str) -> bool:
    return bool(name) and re.match(r"^[A-Za-z0-9_.-]+$", name) is not None \
        and os.path.isfile(_layout.artifact_list(name))


def load_lists(names) -> list:
    return [ArtifactList(n) for n in names]


def volume_prefix(mount: str, ntfs: bool) -> str:
    """What is put in front of a listing path before it is matched. A Linux (ext) volume is
    matched as `mount point + path`, whatever list the row comes from; no mount point recorded
    is treated as '/'. An NTFS volume is drive-relative: no prefix."""
    return "" if ntfs else (mount or "").rstrip("/")


class Rule(object):
    """One artifact row (or a built-in rule) in the form the matching code uses."""
    __slots__ = ("row", "priority", "kind", "pattern", "secret", "gzip", "sparse", "tail", "max_size",
                 "list", "order", "ci", "rx", "raw", "note", "src", "shadow")

    def __init__(self, row: str, priority: str, kind: str, pattern: str = "", secret: str = "no",
                 handling: str = "normal", max_size=None, list_name: str = "", order: int = 0, ci: bool = False,
                 src=None):
        self.row, self.priority, self.kind, self.pattern = row, priority, kind, pattern
        self.secret, self.max_size, self.list, self.order, self.ci = secret, max_size, list_name, order, ci
        self.gzip = self.sparse = False
        self.tail = None
        self.raw = ""
        self.note = ""
        self.rx = None
        self.src = src                  # the artifact row (dict) the rule was made from, if any
        # A shadow rule is matched in the same pass as the real rules and never selects anything:
        #   "class"  a secret / quarantine row of a list applied by an earlier run: it only decides
        #            the destination class of an entry something else selects;
        #   "probe"  a P0 row of a shipped role list that was not applied: its matches are counted.
        self.shadow = ""
        for tok in [t.strip() for t in (handling or "normal").split(",") if t.strip()]:
            if tok == "gzip":
                self.gzip = True
            elif tok == "sparse":
                self.sparse = True
            elif tok.startswith("tail:") and tok[5:].isdigit() and int(tok[5:]) > 0:
                self.tail = int(tok[5:])
            elif tok != "normal":
                raise ValueError("row %s: unknown handling %r" % (row, tok))


def literal_dir(pattern: str) -> str:
    """The directory part of a pattern that holds no wildcard: '/var/log/**' -> '/var/log',
    '/home/*/.ssh/**' -> '/home', '/etc/passwd' -> '/etc'."""
    cut = len(pattern)
    for ch in "*?[{":
        i = pattern.find(ch)
        if i != -1:
            cut = min(cut, i)
    return pattern[:cut].rsplit("/", 1)[0] if "/" in pattern[:cut] else ""


class LinkAlias(object):
    """A directory link that an artifact pattern passes through: entries under `target` are
    also matched as if they were under `link`. Paths are in the form rules are matched against
    (mount point + path on ext, drive-relative on NTFS)."""
    __slots__ = ("link", "target", "volume", "id", "path", "ntfs", "only_volume", "rules", "seen", "detail", "row")

    def __init__(self, link: str, target: str, volume: str, rid: str, path: str, ntfs: bool):
        self.link, self.target, self.volume, self.id, self.path, self.ntfs = link, target, volume, rid, path, ntfs
        self.only_volume = ""       # set when the target can only be on the link's own volume
        self.rules = []             # rules whose literal directory passes through the link
        self.seen = 0               # entries found under the target on any volume
        self.detail = ""
        self.row = None             # the link's listing row


_FIRST_LITERAL_RE = re.compile(r"^/([^*?\[\]{}\\/,]+)(?:/|$)")
_FIRST_BRACE_RE = re.compile(r"^/\{([^{}\\]*)\}(.*)$", re.S)
_WILD_RE = re.compile(r"[*?\[\]{}\\]")


def first_components(pattern: str):
    """The literal first path components a pattern can start with, or None when one of them
    holds a wildcard: '/var/log/**' -> ['var'], '/{bin,sbin}/**' -> ['bin', 'sbin'],
    '/{Users/*,Windows/Temp}/x' -> ['Users', 'Windows'], '/**/x', '/Program Files*/x' -> None.
    Used only to pre-select rules; never to match."""
    m = _FIRST_LITERAL_RE.match(pattern)
    if m is not None:
        out = [m.group(1)]
    else:
        m = _FIRST_BRACE_RE.match(pattern)
        if m is None:
            return None
        out, rest = [], m.group(2)
        for alt in m.group(1).split(","):
            if "/" in alt:
                out.append(alt.split("/", 1)[0])
            elif rest and not rest.startswith("/"):
                return None             # the component continues after the brace
            else:
                out.append(alt)
    if any((not x) or (not x.isascii()) or _WILD_RE.search(x) for x in out):
        return None
    return out


def basename_pattern(pattern: str):
    """'/**/NAME' where NAME is one path component ('*.pem', '.bash_history*', '{a,b}.key')
    -> '/NAME'; None for any other pattern. Such a rule depends on the last path component
    only, so it is tested against that component and not against the whole path: this is what
    keeps "this name anywhere on the volume" rows cheap on listings of tens of millions of rows."""
    if not pattern.startswith("/**/"):
        return None
    rest = pattern[4:]
    if not rest or "/" in rest or "**" in rest or "\\" in rest:
        return None
    return "/" + rest


def expand_braces(pattern: str) -> list:
    """Every alternative of a glob with `{a,b}` groups (nested groups too): 'x{a,b{c,d}}y' ->
    ['xay', 'xbcy', 'xbdy']. A pattern with an escape is returned as it is."""
    if "\\" in pattern:
        return [pattern]
    i = pattern.find("{")
    if i < 0:
        return [pattern]
    depth, parts, cur = 0, [], []
    for j in range(i, len(pattern)):
        ch = pattern[j]
        if ch == "{":
            depth += 1
            if depth == 1:
                continue
        elif ch == "}":
            depth -= 1
            if depth == 0:
                parts.append("".join(cur))
                out = []
                for part in parts:
                    out.extend(pattern[:i] + tail for tail in expand_braces(part + pattern[j + 1:]))
                return out
        elif ch == "," and depth == 1:
            parts.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    raise ValueError("unbalanced '{' in pattern: %s" % pattern)


_EXT_TAIL_RE = re.compile(r"\.([^.*?/]+)\Z")


class _RuleGroup(object):
    """The path rules of one case mode, split so that a path is tested against the rules that
    can match it and not against every rule:
      table  rules whose first path component is literal, by that component;
      names  '/**/NAME' rules whose NAME is a fixed name, by that name;
      exts   '/**/NAME' rules whose NAME ends in a fixed '.ext', by that extension;
      base   every other '/**/NAME' rule, tested against the last path component only;
      other  every other rule (a wildcard in the first component).
    Dictionary look-ups only pre-select; the rule's own regex always decides. table, base and
    other are one combined regex each that reports every rule of the part that matches."""

    def __init__(self, rs: list, ci: bool):
        self.ci = ci
        self.rules = rs
        flags = re.S | (re.I if ci else 0)
        other, base, keyed = [], [], {}
        self.bx = {}                    # rule.order -> regex over '/<last component>'
        self.names, self.exts = {}, {}
        for r in rs:
            keys = None if r.raw else first_components(r.pattern)
            if keys is not None:
                for k in keys:
                    keyed.setdefault(k.lower() if ci else k, []).append(r)
                continue
            bp = None if r.raw else basename_pattern(r.pattern)
            if bp is None:
                other.append(r)
                continue
            self.bx[r.order] = _common.compile_glob(bp, ci)
            index = []                  # (dict, key) per alternative, or None when one cannot be indexed
            for alt in expand_braces(bp[1:]):
                if not alt or not alt.isascii():
                    index = None
                    break
                if "*" not in alt and "?" not in alt:
                    index.append((self.names, alt.lower() if ci else alt))
                    continue
                m = _EXT_TAIL_RE.search(alt)
                if m is None:
                    index = None
                    break
                index.append((self.exts, m.group(1).lower() if ci else m.group(1)))
            if index is None:
                base.append(r)
                continue
            for d, k in index:
                if r not in d.setdefault(k, []):
                    d[k].append(r)

        def combined(rules: list, rx_of):
            # (pre-filter, which, rules). The pre-filter is a plain alternation: most paths
            # match nothing and stop there. `which` tries every rule and captures the ones that
            # match: each rule is an optional look-ahead with one capturing group (the glob
            # regexes hold none), so one call replaces one call per rule.
            if not rules:
                return None
            return (re.compile("|".join("(?:%s)" % rx_of(r).pattern for r in rules), flags),
                    re.compile("".join("(?:(?=(%s))|)" % rx_of(r).pattern for r in rules), flags), rules)

        seen = set()
        self.indexed = [r for d in (self.names, self.exts) for v in d.values() for r in v
                        if not (r.order in seen or seen.add(r.order))]
        self.other = combined(other, lambda r: r.rx)
        self.base = combined(base, lambda r: self.bx[r.order])
        self.table = dict((k, combined(v, lambda r: r.rx)) for k, v in keyed.items())

    @staticmethod
    def _collect(part, text: str, seen: set, out: list, i: int) -> None:
        if part[0].match(text) is None:
            return
        for r, g in zip(part[2], part[1].match(text).groups()):
            if g is not None and r.order not in seen:
                seen.add(r.order)
                out.append((r, i))

    def match(self, name: str, seen: set, out: list, i: int) -> None:
        """Append (rule, i) for every rule matching `name` that is not in `seen`."""
        if name[:1] != "/":             # not a rooted path: no shortcut applies
            for r in self.rules:
                if r.order not in seen and r.rx.match(name) is not None:
                    seen.add(r.order)
                    out.append((r, i))
            return
        j = name.find("/", 1)
        key = name[1:j] if j > 0 else name[1:]
        k = name.rfind("/")
        tail = name[k:]
        if self.ci and not (key.isascii() and tail.isascii()):
            # Ignoring case, a non-ASCII letter can equal an ASCII one (U+212A and k, U+017F and
            # s) where lower() does not say so: no dictionary shortcut for such a name.
            for part in self.table.values():
                self._collect(part, name, seen, out, i)
            cand = self.indexed
        else:
            part = self.table.get(key.lower() if self.ci else key)
            if part is not None:
                self._collect(part, name, seen, out, i)
            last = tail[1:].lower() if self.ci else tail[1:]
            cand = self.names.get(last)
            dot = last.rfind(".")
            if dot >= 0:
                more = self.exts.get(last[dot + 1:])
                if more is not None:
                    cand = more if cand is None else cand + more
        if cand is not None:
            bx = self.bx
            for r in cand:
                if r.order not in seen and bx[r.order].match(tail) is not None:
                    seen.add(r.order)
                    out.append((r, i))
        if self.base is not None:
            self._collect(self.base, tail, seen, out, i)
        if self.other is not None:
            self._collect(self.other, name, seen, out, i)


class VolumeMatcher(object):
    """The rules that apply to one filesystem volume, pre-selected by first path component or
    last path component and then by one combined regex (most paths match nothing).

    Which rules apply: rows of a case-insensitive (Windows) list on every volume; rows of a
    case-sensitive list on ext volumes only. `prefix` is volume_prefix() of the volume."""

    def __init__(self, rules: list, is_ext: bool, prefix: str):
        self.prefix = prefix
        self.is_ext = is_ext
        self.aliases = []           # LinkAlias objects that apply to this volume
        self.stream_rules = [r for r in rules if r.kind == "stream" and (r.ci or is_ext)]
        self.groups = []
        for ci in (True, False):
            rs = [r for r in rules if r.kind in ("file", "hash") and r.ci == ci and (r.ci or is_ext)]
            if ci and not is_ext:
                rs += [r for r in rules if r.raw == "vss-store"]
            if rs:
                self.groups.append(_RuleGroup(rs, ci))

    def paths(self, names: list) -> list:
        """-> [(rule, index of the name that matched)]"""
        out, seen = [], set()
        for g in self.groups:
            for i, n in enumerate(names):
                g.match(n, seen, out, i)
        return out

    def streams(self, names: list, streams: list) -> list:
        """-> [(rule, name index, stream name, stream size)]"""
        out, seen = [], set()
        for sname, ssize in streams:
            for i, n in enumerate(names):
                text = "%s:%s" % (n, sname)
                for r in self.stream_rules:
                    if (r.order, sname) not in seen and r.rx.match(text) is not None:
                        seen.add((r.order, sname))
                        out.append((r, i, sname, ssize))
        return out

    def entry(self, row: dict) -> tuple:
        """The rules one listing row matches.
        -> (names, [(rule, name index)], [(rule, name index, stream name, stream size)])
        Path rules (file and hash rows) apply to files and symbolic links, hash rows to files
        only; stream rows to any entry that has named streams. Extension records never match.
        Live and deleted rows are both matched: the caller decides what a deleted match means."""
        names = names_of(row)
        flags = row.get("flags") or ""
        if "extension" in flags and "extension" in flags_of(row):
            return names, [], []
        eff = [self.prefix + x for x in names] if self.prefix else names
        typ = row.get("type")
        phits = []
        if self.groups and typ in ("file", "link"):
            phits = [(r, i) for r, i in self.paths(eff) if not (r.kind == "hash" and typ != "file")]
        shits = []
        if self.stream_rules and row.get("streams"):
            shits = self.streams(eff, parse_streams(row["streams"]))
        return names, phits, shits

    def entry_via_links(self, row: dict) -> list:
        """Path-rule matches reached through a directory link: -> [(rule, name index, alias)].
        An entry under an alias target is matched again with the target replaced by the link.
        Stream rows are not matched this way."""
        if not self.aliases:
            return []
        flags = row.get("flags") or ""
        if "extension" in flags and "extension" in flags_of(row):
            return []
        typ = row.get("type")
        out = []
        for i, name in enumerate(names_of(row)):
            eff = self.prefix + name if self.prefix else name
            cmp_eff = eff if self.is_ext else eff.lower()
            for al in self.aliases:
                t = al.target if self.is_ext else al.target.lower()
                if not (cmp_eff == t or cmp_eff.startswith(t.rstrip("/") + "/")):
                    continue
                al.seen += 1
                if not self.groups or typ not in ("file", "link"):
                    continue
                alt = al.link.rstrip("/") + eff[len(t.rstrip("/")):]
                for r, _i in self.paths([alt]):
                    if not (r.kind == "hash" and typ != "file"):
                        out.append((r, i, al))
        return out


class Matcher:
    """Matches live listing rows against the file, hash and stream rows of the lists, with the
    same VolumeMatcher extraction uses.

    match(row, mount, ntfs) -> [(artifact_row, matched_name, stream_name)] for every row of
    every list that matches the live entry. Overlap resolution (which row "wins") is left to
    the caller; see winning().
    """

    def __init__(self, lists, priorities=_layout.PRIORITIES):
        self.rules = []
        for al in lists:
            for r in al.rows:
                if r["priority"] not in priorities or r["kind"] not in ("file", "hash", "stream"):
                    continue
                rule = Rule(r["row"], r["priority"], r["kind"], r.get("pattern") or "", list_name=al.name,
                            order=len(self.rules), ci=al.case_insensitive, src=r)
                rule.rx = _common.compile_glob(rule.pattern, rule.ci)
                self.rules.append(rule)
        self._vm = {}

    def match(self, row: dict, mount: str = "", ntfs: bool = False) -> list:
        if row.get("state") != "live":
            return []
        prefix = volume_prefix(mount, ntfs)
        vm = self._vm.get((ntfs, prefix))
        if vm is None:
            vm = self._vm[(ntfs, prefix)] = VolumeMatcher(self.rules, not ntfs, prefix)
        names, phits, shits = vm.entry(row)
        return [(r.src, names[i], "") for r, i in phits] + [(r.src, names[i], sname) for r, i, sname, _n in shits]


CLASS_RANK = {"files": 0, "raw": 0, "restricted": 1, "quarantine": 2}
SECRET_CLASS = {"no": "files", "yes": "restricted", "quarantine": "quarantine"}


def stricter(a: str, b: str) -> str:
    """The more restrictive of two destination classes (quarantine > restricted > files)."""
    return a if CLASS_RANK.get(a, 0) >= CLASS_RANK.get(b, 0) else b


def winning(matches: list) -> dict:
    """Overlap rule for one entry and one stream: among the rows that ask for a copy the highest
    priority wins (a hash row wins only when no row asks for a copy); the entry's priority is
    the winning row's; class is quarantine > restricted > files over the copy rows; handling
    comes from the winner. Returns {} for no matches."""
    if not matches:
        return {}
    order = {"P0": 0, "P1": 1, "P2": 2}
    ranked = sorted(matches, key=lambda m: (1 if m[0]["kind"] == "hash" else 0, order[m[0]["priority"]]))
    win = ranked[0]
    secrets = set((m[0].get("secret") or "no") for m in matches if m[0]["kind"] != "hash") or \
        set((m[0].get("secret") or "no") for m in matches)
    cls = "quarantine" if "quarantine" in secrets else ("restricted" if "yes" in secrets else "files")
    return {
        "row": win[0], "name": win[1], "stream": win[2],
        "rows": ",".join([win[0]["row"]] + [m[0]["row"] for m in ranked[1:]]),
        "priority": win[0]["priority"],
        "class": cls, "copy": any(m[0]["kind"] != "hash" for m in matches),
        "handling": win[0].get("handling") or "normal",
    }


def raw_rows(lists, priorities=_layout.PRIORITIES) -> list:
    return [(al, r) for al in lists for r in al.rows
            if r["kind"] == "raw" and r["priority"] in priorities]


def listing_facts(row: dict, facts: dict) -> None:
    """Accumulate, while a listing is read, the facts raw rows depend on."""
    if row.get("state") != "live":
        return
    p = row.get("path") or ""
    if p.startswith("/$Extend/") or p.startswith("/$EXTEND/"):
        if _USN_RE.match(p) and any(n == "$J" for n, _s in parse_streams(row.get("streams") or "")):
            facts["usnjrnl"] = True
    elif p[:27].lower() == "/system volume information/" and _VSS_RE.match(p):
        facts["vss-store"] = True


def _has_feature(obj, name: str) -> bool:
    if isinstance(obj, str):
        return obj == name
    if isinstance(obj, dict):
        return any(_has_feature(v, name) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return any(_has_feature(v, name) for v in obj)
    return False


ENCRYPTED_FS = ("luks", "bitlocker")
NOT_A_FILESYSTEM = ("swap", "lvm2-pv")
# Built-in rule: a volume the skill cannot list is collected whole (extract.py), row id below.
UNSUPPORTED_ROW = "unsupported-volume"
UNSUPPORTED_AUTO_LIMIT = 1 << 30        # 1 GiB (2**30 bytes) of data held by the disk container


def has_found_children(volume: dict, volumes: list) -> bool:
    """A disk without a partition table on which filesystems were found by signature
    (`<id>lost<n>`): those volumes and the gap volumes between them cover every byte of it."""
    if (volume.get("kind") or "") != "whole-disk":
        return False
    prefix = (volume.get("id") or "") + "lost"
    return any((v.get("id") or "").startswith(prefix) for v in volumes)


def raw_copy_candidate(volume: dict, volumes: list) -> bool:
    """A volume that is collected as one whole raw image because the skill cannot list it:
    a detected but unreadable filesystem (FAT, exFAT, btrfs, ...), an LVM layout it cannot map,
    or content it does not recognise. Not: encrypted volumes (a copy of ciphertext is not a
    collection of the evidence in it), swap, gaps and LVM physical volumes (other rows), and a
    disk whose content is covered by volumes found on it."""
    if volume.get("supported") or not volume.get("size"):
        return False
    fstype, kind = volume.get("fstype") or "", volume.get("kind") or ""
    if kind in ("gap", "lvm-pv") or fstype in ENCRYPTED_FS or fstype in NOT_A_FILESYSTEM:
        return False
    return not has_found_children(volume, volumes)


def boot_expected(volume: dict) -> bool:
    """A `boot` raw row saves the boot region of every volume that is not a gap, plus the first
    1 MiB of every disk (volume id `d<n>` in the manifest; see disk_boot_ids)."""
    return (volume.get("kind") or "") != "gap" and bool(volume.get("size"))


def disk_boot_ids(n_disks: int) -> list:
    return ["d%d" % n for n in range(1, n_disks + 1)]


def raw_expected(obj: str, volume: dict, facts: dict):
    """Whether the raw object named by a raw row exists on this volume.
    True / False, or None when that cannot be derived from the evidence files."""
    fstype, kind = volume.get("fstype") or "", volume.get("kind") or ""
    if obj == "boot":
        return boot_expected(volume)
    if obj in ("mft", "logfile"):
        return fstype == "ntfs"
    if obj == "usnjrnl":
        return fstype == "ntfs" and bool(facts.get("usnjrnl"))
    if obj == "vss-store":
        return fstype == "ntfs" and bool(facts.get("vss-store"))
    if obj == "ext-journal":
        if fstype not in ("ext3", "ext4", "ext2"):
            return False
        info = volume.get("fs_info") or {}
        return _has_feature(info.get("features"), "has_journal") and \
            not _has_feature(info.get("features"), "journal_dev")
    if obj == "xfs-log":
        if fstype != "xfs":
            return False
        info = volume.get("fs_info") or {}
        return bool(info.get("log_start_block") and info.get("log_blocks"))
    if obj == "swap-volume":
        return fstype == "swap"
    if obj == "gap":
        return kind == "gap"
    return None
