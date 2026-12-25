"""From registered evidence to a result word: elements, items, the eviction, basis, qualifiers, severity.

Everything here is computed from the bundles, the off-host register, the frozen plan and the
inputs that verdict.py recorded for an item (which element a reader found met, with citations;
severity inputs; owner). Nothing is read from an earlier result, so a check can derive every
result again and compare. A result nobody can derive is not a result.
"""
from __future__ import annotations

import datetime
import re

from . import anomalies, brief_in, bundle as bundles, core, criteria, kit, reading, winparsers

GOOD = ("closed", "compensated", "not-applicable", "none-found-in-scope", "meets")       # with a favourable answer and no-deviation-found
CAUSES = ("host-untrusted", "criterion-unsourced", "cause-not-established", "not-collected", "withheld", "unreadable", "partial-coverage",
          "out-of-window", "needs-test", "needs-off-host", "eviction-not-evidenced", "dependency-open")
SETTLED = {"fix": ("closed", "compensated", "not-applicable"), "sweep": ("none-found-in-scope",), "question": ("answered",),
           "hygiene": ("meets", "observed")}
FIRST_KINDS = ("persistence", "malware", "account")
RUNTIME = ("listeners", "sessions", "processes")
WORKED_OUT = ("met", "deviates", "missing")
ONE_DAY = datetime.timedelta(hours=24)


def first_cause(causes) -> str:
    return min(causes, key=CAUSES.index)


# ---------------------------------------------------------------- versions

def _parts(v: str) -> list:
    return re.findall(r"\d+|[A-Za-z]+|~|\^", v)


def compare_rpm(a: str, b: str) -> int:
    """The order of two version-release strings as the rpm tools have it."""
    def split(v):
        epoch, colon, rest = v.partition(":")
        epoch, rest = (epoch, rest) if colon else ("0", v)
        version, _dash, release = rest.partition("-")
        return int(epoch) if epoch.isdigit() else 0, version, release

    def segment(x, y):
        p, q = _parts(x), _parts(y)
        for n in range(max(len(p), len(q))):
            s, t = p[n] if n < len(p) else None, q[n] if n < len(q) else None
            if s == t:
                continue
            for mark, sign in (("~", -1), ("^", 1)):
                if s == mark or t == mark:
                    if s is None or t is None or mark == "~":
                        return sign if s == mark else -sign
                    return -sign if s == mark else sign             # 1.0^x is below 1.0.1
            if s is None or t is None:
                return -1 if s is None else 1
            if s.isdigit() != t.isdigit():
                return 1 if s.isdigit() else -1
            s, t = (int(s), int(t)) if s.isdigit() else (s, t)
            if s != t:
                return 1 if s > t else -1
        return 0
    (ea, va, ra), (eb, vb, rb) = split(a), split(b)
    return (ea > eb) - (ea < eb) or segment(va, vb) or (segment(ra, rb) if ra and rb else 0)


def compare_dpkg(a: str, b: str) -> int:
    """The order of two versions as dpkg has it: letters before other signs, a tilde before the end."""
    def split(v):
        epoch, colon, rest = v.partition(":")
        epoch, rest = (epoch, rest) if colon and epoch.isdigit() else ("0", v)
        upstream, _dash, revision = rest.rpartition("-") if "-" in rest else (rest, "", "")
        return int(epoch), upstream, revision

    def weight(c):
        return 0 if c is None or c.isdigit() else -1 if c == "~" else ord(c) if c.isalpha() else ord(c) + 256

    def part(x, y):
        while x or y:
            while (x and not x[0].isdigit()) or (y and not y[0].isdigit()):
                p, q = weight(x[0] if x else None), weight(y[0] if y else None)
                if p != q:
                    return 1 if p > q else -1
                x, y = x[1:] if x and not x[0].isdigit() else x, y[1:] if y and not y[0].isdigit() else y
            m, n = re.match(r"\d*", x).group(), re.match(r"\d*", y).group()
            if int(m or 0) != int(n or 0):
                return 1 if int(m or 0) > int(n or 0) else -1
            x, y = x[len(m):], y[len(n):]
        return 0
    (ea, ua, ra), (eb, ub, rb) = split(a), split(b)
    return (ea > eb) - (ea < eb) or part(ua, ub) or part(ra, rb)


# ---------------------------------------------------------------- evidence

class Evidence:
    """Everything the workspace holds that a result may rest on, read once."""

    def __init__(self, ws):
        import facts
        import plan as plans
        self.ws, self.plan, self.brief = ws, plans.in_force(ws), brief_in.current(ws)
        self.steps, self.coverage = plans.step_records(ws), {r["row"]: r for r in plans.coverage(ws)}
        self.host = ws.audit["host_label"]
        self.bundles = {}
        for ident, p in ws.audit["packages"].items():
            if p.get("state") == "received" and p.get("returned"):
                bid = p["returned"]["bundle"]
                b, record = reading.registered_bundle(ws, bid)
                self.bundles[bid] = {"b": b, "record": record, "facts": facts.derive(b), "package": dict(p, id=ident), "at": collected_at(record)}
        self.order = sorted(self.bundles, key=lambda i: (self.bundles[i]["at"], i))
        self.latest = self.order[-1] if self.order else None
        self.register = anomalies.register(ws)
        self.offhost = ws.audit.get("offhost", {})
        self.window = anomalies.window_start(ws)
        self.privilege = brief_in.adversary_privilege(ws)["value"] if self.brief else "unknown"
        self.condition = self._condition()

    def identity(self, bid) -> dict:
        return (self.bundles[bid]["facts"].rows["identity"] or [{}])[0]

    def root(self, bid):
        """Whether the run had root; None for a hand-typed bundle, which says nothing of it."""
        run = self.bundles[bid]["b"].run
        return next((g["elevated"] == "yes" if g["gate"] == "elevation" else g["euid"] == "0" for g in run["gates"]
                     if g["gate"] in ("RUNNING AS", "elevation")), None) if run else None

    @property
    def earlier(self) -> dict:
        """The result words of the audit that this one tests again."""
        path = self.ws.at("01_plan", "earlier-results.json")
        return core.read_json(path) if self.ws.audit.get("retest_of") else {}

    def same_boot(self, one, other) -> bool:
        """Whether two bundles come from one run of the system. The boot id decides; without it the boot
        time, which is computed from two clocks and so differs by a second between two runs of the kit."""
        a, b = self.identity(one), self.identity(other)
        if a.get("boot_id") and b.get("boot_id"):
            return a["boot_id"] == b["boot_id"]
        times = [core.parse_time(x["boot_time"]) if x.get("boot_time") else None for x in (a, b)]
        return one == other or (None not in times and abs((times[0] - times[1]).total_seconds()) <= SAME_BOOT)

    def _condition(self) -> int:
        if any(s["condition"] == "d" and not (s.get("closed") or {}).get("reason") == "not-adversary-activity" for s in self.ws.audit["stops"].values()
               if s["cause"] == "host-untrusted"):
            return 4
        rebuilt = [r for r in self.offhost.values() if r["kind"] == "rebuild-record" and not r["not_accepted_because"]]
        if rebuilt and self.latest and self.bundles[self.latest]["record"]["identity"]["class"] == "rebuilt" \
                and not any((c.get("when") or "") > rebuilt[-1]["fields"]["build_date"] for c in self.brief.get("chain", [])):
            return 1
        return 2 if self.privilege in ("user", "none-known") else 3

    def tactic_established(self, tactic) -> bool:
        return any(c["tactic"] == tactic and c.get("state") == "known" and self.host in c.get("hosts", []) + [c.get("to")]
                   and c["level"] in brief_in.LEVELS[:3] for c in self.brief.get("chain", []))


def collected_at(record: dict) -> str:
    """When the run began on the host's clock, else when the bundle came in."""
    return next((s["began"] for s in record["steps"] if s.get("began")), None) or record["received_at"]


# ------------------------------------------------------------ steps of an element

def groups_of(element: dict, templates: dict) -> list:
    """[[collect words that are alternatives]]: from the table of links, one group for each needed letter of a category."""
    out = []
    for cat in element["categories"]:
        letters = {}
        for link in criteria.library().links:
            if link["category"] == cat and link["need"] != "x" and link["template"] in templates:
                spec = " ".join([link["template"]] + sorted(link["select"]))
                if any(spec == _norm(c) for c in element["collect"]):
                    letters.setdefault(link["need"], []).append(link)
        out += [links for links in letters.values() if links not in out]
    if not out:                                           # a cross-check stands alone as the evidence of this element
        out = [[link] for link in criteria.library().links if any(" ".join([link["template"]] + sorted(link["select"])) == _norm(c) for c in element["collect"])
               and link["category"] in element["categories"]]
    return out


def _norm(collect: str) -> str:
    words = collect.replace(",", " ").split()
    return " ".join([words[0]] + sorted(words[1:]))


SAME_BOOT = 60                                             # seconds between two computed boot times of one boot
CAUSE_OF = {"none": "not-collected", "withheld": "withheld", "cannot": "unreadable", "partial": "partial-coverage"}


def look(ev: Evidence, element: dict, item: str) -> dict:
    """Which steps stand behind an element: {bundle: [step records]}, and why something is missing."""
    import plan as plans
    templates = kit.load().templates
    used, short, why = [], [], []
    own = [r for r in ev.steps if r["serves"] == item and any(plans.fits_link(r, {"template": _norm(c).split()[0], "select": _norm(c).split()[1:]}) for c in element["collect"])]
    for links in groups_of(element, templates):
        found = [r for r in ev.steps if any(plans.fits_link(r, link) for link in links)]
        ranked = sorted(found, key=lambda r: ev.order.index(r["bundle"]) if r["bundle"] in ev.order else -1, reverse=True)
        best = None
        for r in ranked:                                  # the newest bundle whose step gave something; an earlier one is not read past it
            grade, word = plans.grade(r)
            if grade in ("complete", "partial"):
                best = (r, grade, word)
                break
        if best is None:
            grade, word = min((plans.grade(r) for r in found), key=lambda g: plans.GRADES.index(g[0]), default=("none", "not-packaged"))
            nothing_there = word in plans._NOTHING_THERE
            short.append((CAUSE_OF[grade], "%s: %s" % (links[0]["template"], word or grade), nothing_there))
            continue
        used.append(best[0])
        if best[1] == "partial":
            short.append(("partial-coverage", "%s: %s" % (best[0]["id"], best[2]), False))
    used += [r for r in own if r not in used and r["bundle"]]
    if used:                                              # a source this host does not have takes nothing from the ones that were read
        short = [s for s in short if not s[2]]
    for r in used:
        if element["privilege"] == "root" and ev.root(r["bundle"]) is False:
            short.append(("unreadable", "%s ran without root" % r["id"], False))
    return {"used": used, "short": short, "why": why}


# ------------------------------------------------------------- conditions

def _same(column: str, cell: str, value: str) -> bool:
    if core.OS == "windows":                               # names there differ in no letter case
        cell, value = cell.lower(), value.lower()
        if column == "program":
            return re.sub(r"\.exe$", "", core.last_part(cell)) == re.sub(r"\.exe$", "", core.last_part(value))
        if column in ("name", "account"):                  # a task by its folder and name or the name alone; an account with or without its domain
            return cell == value or cell.lstrip("\\") == value.lstrip("\\") or "\\" not in value.lstrip("\\") and core.last_part(cell) == value.lstrip("\\")
        if column != "proto":
            return cell == value
    if column == "proto":                                  # a socket on every IPv6 address takes IPv4 callers too, and stands in the other table only
        return cell == value or cell == value + "6"
    if column in ("program",):
        base = value.rsplit("/", 1)[-1]
        return cell in (value, base, base[:15]) or cell.rsplit("/", 1)[-1] == base
    if column in ("name",):
        return cell == value or cell == value + ".service"
    if column == "options":
        return value in cell.split(",")
    return cell == value


class Undecided(Exception):
    """A row that is there and does not let the condition be decided; the text says why."""


def _less(kind: str, a: str, b: str, dpkg: bool) -> int:
    if kind == "version":
        return (compare_dpkg if dpkg else compare_rpm)(a, b)
    if kind == "number":
        return (int(a) > int(b)) - (int(a) < int(b))
    if len(a) != len(b):                                  # a day against a time
        if a[:10] == b[:10]:
            raise Undecided("same day: not decidable")
        a, b = a[:10], b[:10]
    return (a > b) - (a < b)


def rows_of(table_rows: list, where: dict) -> list:
    return [r for r in table_rows if all(_same(k, str(r.get(k) or ""), v) for k, v in where.items())]


def lasting(rows: list) -> set:
    """The process ids of the last sample that an earlier one had too. A process of one sample began or ended while the kit ran."""
    seen = {}
    for r in rows:
        seen.setdefault(r.get("sample"), set()).add(r.get("pid"))
    last = next((s for s in ("repeat", "second", "first") if s in seen), None)
    others = [pids for s, pids in seen.items() if s != last]
    return seen[last] & set().union(*others) if others else set().union(*seen.values())


# Processes Windows protects: it gives no caller their file, an administrator included. Any other program shows it.
_PROTECTED = frozenset("system,system idle process,registry,memory compression,secure system,smss.exe,csrss.exe,wininit.exe,services.exe,lsaiso.exe,ngciso.exe,"
                       "vmmem,xtacache.exe,sgrmbroker.exe,securityhealthservice.exe,msmpeng.exe,nissrv.exe,mpdefendercoreservice.exe,mssense.exe,csfalconservice.exe".split(","))


def nameless(name: str, column: str, rows: list, known) -> int:
    """How many rows lack the word that says who or what they are about, where that is a gap: any of them may be the very thing asked about.

    known: whether the account asked about stands in the account files; a row with another user id is then not its own.
    """
    if name == "processes" and column in ("path", "deleted"):
        there = lasting(rows)
        if core.OS == "windows":
            rows = [r for r in rows if str(r.get("program")).lower() not in _PROTECTED]
            return len({r["pid"] for r in rows if not r.get(column) and r["pid"] in there})
        return len({r["pid"] for r in rows if not r.get(column) and r["pid"] in there and "2" not in (r["pid"], r.get("ppid")) and not str(r.get("state") or "").startswith("Z")})
    if name == "listeners" and column in ("program", "account"):
        return sum(1 for r in rows if not r.get(column))
    if column == "account":
        if name == "sessions":
            return sum(1 for r in rows if r.get("kind") == "user" and not r.get(column))
        kinds = {"processes": lambda r: not r.get(column), "accounts-keys": lambda r: r.get("kind") == "authorised-key" and not r.get(column),
                 "persistence": lambda r: str(r.get(column) or "").startswith("uid ")}
        return 0 if known or name not in kinds else sum(1 for r in rows if kinds[name](r))
    return 0


def decide(c: dict, table, dpkg: bool) -> tuple:
    """(holds, whether it held on an empty result) of one condition. table(name) gives the rows of a fact table."""
    name, column = c["field"].split(".", 1)
    everything, op, value = table(name), c["operator"], c["value"]
    rows = rows_of(everything, c["where"])
    # "None of them is X" is an answer only when every row says what it is; that holds for the rows a filter leaves out too.
    asked = str(c["where"].get("account") or (value if column == "account" else ""))
    known = any(r.get("kind") == "account" and r.get("account") == asked for r in table("accounts-keys")) if asked else False
    for k in [column] + (["account"] if "account" in c["where"] else []):
        n = nameless(name, k, rows_of(everything, {w: v for w, v in c["where"].items() if w != k}), known)
        if n and op not in ("present", "contains"):
            raise Undecided("%d row(s) of %s have no %s that could be named" % (n, name, k))
    kind = criteria.library().fields[(name, column)]["type"]
    cells = [str(r[column]) for r in rows if r.get(column) not in (None, "")]
    if any(x == "unknown" for x in cells) and kind == "word" and op not in ("present", "absent"):
        raise Undecided("%s is not known for %d row(s)" % (c["field"], cells.count("unknown")))
    if op == "present":
        return bool(cells), False
    if op == "absent":
        return not cells, True
    if op == "contains":
        if not cells:
            raise Undecided("0 of 0: %s has no value" % c["field"])
        return any(_same(column, x, str(value)) for x in cells), False
    if op == "excludes":
        return not any(_same(column, x, str(value)) for x in cells), True
    if op in ("in", "not-in"):
        if not cells:
            raise Undecided("0 of 0: %s has no value" % c["field"])
        return all((x in value) == (op == "in") for x in cells), op == "not-in"
    vacuous = False
    if isinstance(value, dict) and "field" in value:
        other_table, other = value["field"].split(".", 1)
        right = [str(r[other]) for r in rows_of(table(other_table), value["where"]) if r.get(other) not in (None, "")]
        if not cells and not [r for r in rows if not r.get(column)]:
            return True, True                              # no session and no process to compare: none is older
        if not right:
            raise Undecided("%s has no value to compare with" % value["field"])
        value, vacuous = max(right), False
    elif isinstance(value, dict) or value is None:
        raise Undecided("the threshold was not filled")
    if not cells or len(cells) < len(rows):
        raise Undecided("0 of 0: %s has no value" % c["field"] if not cells else "%s is empty in %d of %d rows" % (c["field"], len(rows) - len(cells), len(rows)))
    if op in ("=", "!="):
        same = [(_less(kind, x, str(value), dpkg) == 0) if kind in ("number", "version") else _same(column, x, str(value)) for x in cells]
        return all(s == (op == "=") for s in same), op == "!=" or str(value) == "0"
    want = {"<": (-1,), "<=": (-1, 0), ">": (1,), ">=": (1, 0)}[op]
    return all(_less(kind, x, str(value), dpkg) in want for x in cells), vacuous


# --------------------------------------------------------------- patterns

def lines_of(b, step: str) -> list:
    """[(path, line number in the output, the line of the member itself)] of a step that copies or picks text."""
    out = []
    for part in sorted(b.steps[step]["parts"]) if step in b.steps else []:
        rel = "raw/%s%s.out" % (step, "-%d" % part if part else "")
        if rel not in b.files:
            continue
        options, files = bundles.operands(b, step, part)
        if b"-H" in options and b"-n" in options:           # picked lines: name, number, line
            paths = bundles.original_paths(b, step, files)
            for n, line in enumerate(b.data(rel).split(b"\n"), 1):
                k = next((i for i, f in enumerate(files) if line.startswith(f + b":")), None)
                if k is not None:
                    out.append((bundles.unescape(paths[k]["path"]) if paths[k] else files[k], n, line[len(files[k]) + 1:].partition(b":")[2]))
            continue
        if core.OS == "windows":
            out += [(b"", n, winparsers.flat(x)) for n, x in enumerate(b.data(rel).split(b"\n"), 1) if x]
            continue
        for m in bundles.split_members(b, step, part):
            out += [(m["path"], (m["line"] or 1) + n, x) for n, x in enumerate(m["data"].split(b"\n")) if x or n == 0]
    return out


def match(b, steps: list, p: dict) -> list:
    rx = criteria.compile_pattern(p["pattern"], p["parameter"])[0]
    return ["%s:%d" % (s, n) for s in steps for _path, n, line in lines_of(b, s) if rx.fullmatch(line.decode("utf-8", "surrogateescape"))]


# -------------------------------------------------------------- off-host

def defects(ev: Evidence, r: dict, row: dict, element: dict) -> list:
    """Why a registered record supports no element of an item; empty when it is accepted."""
    f, out = r["fields"], list(r["not_accepted_because"])
    claimed = max((c["when"] for c in row["claimed"] if c.get("when")), default=None)
    if r["kind"] not in element["offhost"]:
        out.append("%s is no kind this element takes" % r["kind"])
    if "%s %s" % (row["id"], element["el"]) not in r["supports"]:
        out.append("the record does not name %s %s" % (row["id"], element["el"]))
    if claimed and f["collected_at"][:len(claimed)] < claimed:
        out.append("collected before the claimed fix")
    if r["kind"] in ("monitoring-telemetry", "log-receiver-export") and not f.get("coverage_control"):
        out.append("an absence needs a coverage control: a known event of this host in the same period")
    if r["kind"] == "cross-view-listing":
        disk, live = core.parse_time(f["disk_captured_at"]), core.parse_time(f["live_listing_at"])
        if claimed and f["disk_captured_at"][:len(claimed)] < claimed:
            out.append("the disk state is older than the claimed fix")
        if abs(disk - live) > ONE_DAY:
            out.append("the disk state and the live listing lie more than 24 hours apart")
        path = (row["params"].get("path") or {}).get("value")
        if path and not any(path == c or path.startswith(str(c).rstrip("/") + "/") for c in f["covers"] if isinstance(c, str)):
            out.append("the covered paths do not hold the artefact")
    if host_class(ev, r):
        out.append("made on the audited host after the intruder may have had administrative rights: counts as host evidence")
    return out


def host_class(ev: Evidence, r: dict) -> bool:
    return r["vantage"] == "host-originated" and ev.privilege not in ("user", "none-known") and (not ev.window or r["fields"]["data_produced"][:len(ev.window)] >= ev.window)


# --------------------------------------------------------------- elements

def decidable(ev: Evidence, row: dict, element: dict, used: list) -> bool:
    if element["on_host"] != "after-restart":
        return element["on_host"] == "yes"
    if ev.privilege in ("user", "none-known"):
        return True
    claimed = max((c["when"] for c in row["claimed"] if c.get("when")), default=None)
    boot = ev.identity(used[-1]["bundle"]).get("boot_time") if used else None
    return bool(claimed and boot and boot[:len(claimed)] > claimed)


def element_result(ev: Evidence, row: dict, element: dict, given: dict) -> dict:
    """One element: met, deviates or missing with one cause; who decided it; what it rests on."""
    out = {"el": element["el"], "part": element["part"], "say": element["say"], "claim": element["claim"], "state": "missing", "cause": None, "by": "computed",
           "why": "", "steps": [], "records": [], "cites": given.get("cite", []), "class": "host", "times": [], "coverage": "", "control": "", "paths": element["paths"]}
    seen = look(ev, element, row["id"]) if element["on_host"] != "no" else {"used": [], "short": []}
    used = seen["used"]
    out["steps"] = ["%s:%s" % (r["bundle"], r["id"]) for r in used]
    out["times"] = [ev.bundles[r["bundle"]]["at"] for r in used]
    on_host = decidable(ev, row, element, used)

    def missing(cause, why=""):
        out.update(state="missing", cause=cause, why=(why or out["why"])[:300])
        return out

    if not on_host:
        accepted, reasons = [], []
        for ident, r in ev.offhost.items():
            if "%s %s" % (row["id"], element["el"]) in r["supports"] or ident in [c.get("record") for c in out["cites"]]:
                why = defects(ev, r, row, element)
                accepted += [ident] if not why else []
                reasons += ["%s: %s" % (ident, "; ".join(why))] if why else []
        out["by"] = "asserted"
        if given.get("state") == "deviates" and (accepted or out["cites"]):
            out.update(state="deviates", records=accepted, why=given.get("note", ""))
            return out
        if not accepted:
            return missing("needs-test" if element["claim"] == "behaviour" else "needs-off-host", "; ".join(reasons))
        out.update(records=accepted, times=[ev.offhost[i]["fields"]["data_produced"] for i in accepted])
        out["class"] = "off-host"
        if given.get("state") != "met":
            return missing("needs-test" if element["claim"] == "behaviour" else "needs-off-host", "a record is registered and nobody has read it for this element")
        out.update(state="met", why=given.get("note", ""))
        return out

    causes = [(c, w) for c, w, _n in seen["short"]]
    holds, why, empty = None, "", False
    dpkg = any((ev.identity(r["bundle"]).get("os_id") or "") in ("debian", "ubuntu") for r in used)
    if element["rule"] == "assessor-read":
        out["by"] = "asserted"
        if given.get("state") in ("met", "deviates") and out["cites"]:
            holds, why = given["state"] == "met", given.get("note", "")
        elif used:
            causes.append(("withheld", "in this processing mode nobody read it") if reading.processing_mode(ev.ws) == "scripts-only"
                          else ("not-collected", "collected, and no reader has recorded what it shows"))
    elif used or any(c["field"].startswith("anomalies.") for c in element["conditions"]):
        try:
            holds, why, empty = _computed(ev, element, used, dpkg, out)
        except Undecided as exc:
            causes.append(("unreadable", str(exc)))
    if holds is False and row["form"] == "hygiene":
        return missing("unreadable", "the fact was not seen: " + why)      # a basic fact is reported, never judged
    if holds is False:
        if element["guard"]:
            return missing("unreadable", why or "what was found makes the other parts undecidable")
        out.update(state="deviates", why=why)
        return out
    if any(c.get("unsourced") for c in element["conditions"]):
        causes.append(("criterion-unsourced", "the threshold has no registered source"))
    causes += _too_old(ev, row, element, used)
    unread = ["%s:%s" % (r["bundle"], p) for r in used for t, p in ev.bundles[r["bundle"]]["facts"].unread if p.split(":")[0] == r["id"]]
    if unread and element["rule"] == "fact-condition" and not all(any(c.get("raw") == u for c in out["cites"]) for u in unread):
        causes.append(("unreadable", "%d line(s) no parser could read: %s" % (len(unread), ", ".join(unread[:3]))))
    if element["period"] == "window" and holds:
        causes += _period(ev, used)
    if empty and holds:
        out["control"] = _control(ev, element, used)
        if not out["control"]:
            causes.append(("not-collected", "nothing was found and no control shows that the query would have found it"))
    if ev.condition == 4 and holds:
        causes.append(("host-untrusted", "signs were found that the host reports falsely"))
    if causes or holds is None:
        cause = first_cause([c for c, _w in causes] or ["not-collected"])
        return missing(cause, next((w for c, w in causes if c == cause), ""))
    out.update(state="met", why=why, coverage="%d step(s), each complete" % len(used))
    return out


def _computed(ev, element, used, dpkg, out) -> tuple:
    def table(name, column=None):
        if name == "anomalies":
            newest = _newest_with(ev, element["categories"])
            return [{"category": c, "open": sum(1 for a in ev.register["rows"].values() if a["category"] == c and a["last"] in newest and anomalies.is_open(a))}
                    for c in element["categories"]]
        ids = {r["id"] for r in used}
        behind = [b for b in reversed(ev.order) if any(r["bundle"] == b for r in used)]
        fed = [b for b in behind if ids & set(ev.bundles[b]["facts"].sources[name])] or behind
        # A later visit may list the processes and not their files; the column is then read where it was collected.
        source = next((b for b in fed if column and any(r.get(column) for r in ev.bundles[b]["facts"].rows[name])), fed[0])
        f = ev.bundles[source]["facts"]
        if f.state(name) == "unparsed":
            raise Undecided("no line of %s could be read" % name)
        return f.rows[name]
    empty, why = False, []
    if element["rule"] == "shipped-pattern":
        by_bundle = {}
        for r in used:
            by_bundle.setdefault(r["bundle"], []).append(r["id"])
        ok = True
        for p in element["patterns"]:
            hits = ["%s:%s" % (b, h) for b, steps in by_bundle.items() for h in match(ev.bundles[b]["b"], steps, p)]
            if bool(hits) != (p["asserts"] == "a-line"):
                ok = False
                why.append("%s [%s]: %s" % (p["pattern"], p["parameter"], ", ".join(hits[:5]) or "no line"))
            empty = empty or p["asserts"] == "no-line"
        return ok, "; ".join(why), empty
    ok = True
    for c in element["conditions"]:
        if c.get("unsourced"):
            continue
        column = c["field"].split(".", 1)[1]
        holds, on_empty = decide(c, lambda name: table(name, column if c["field"].startswith(name + ".") else None), dpkg)
        empty = empty or on_empty
        if holds and on_empty and not rows_of(table(c["field"].split(".", 1)[0], column), c["where"]):
            why.append("no row of %s for %s" % (c["field"].split(".", 1)[0], ", ".join("%s=%s" % x for x in c["where"].items()) or "this host"))
        if not holds:
            ok = False
            why.append("%s %s %s does not hold" % (c["field"], c["operator"], _value_text(c["value"])))
    if not ok:
        why = [w for w in why if not w.startswith("no row of ")]
    return (None if not ok and not why else ok), "; ".join(why), empty and not all(c["field"].startswith("anomalies.") for c in element["conditions"])


def _value_text(v) -> str:
    return "" if v is None else v["field"] if isinstance(v, dict) and "field" in v else ", ".join(v) if isinstance(v, list) else str(v)[:120]


def _newest_with(ev, categories) -> set:
    """The newest bundle that holds each category; an anomaly not seen there again is history."""
    import plan as plans
    out = set()
    for c in categories:
        with_it = [r["bundle"] for r in ev.steps if r["bundle"] and c in plans.categories_of(r) and plans.grade(r)[0] in ("complete", "partial")]
        if with_it:
            out.add(max(with_it, key=ev.order.index))
    return out


def _too_old(ev, row, element, used) -> list:
    claimed = max((c["when"] for c in row["claimed"] if c.get("when")), default=None)
    out = []
    for r in used:
        at = ev.bundles[r["bundle"]]["at"]
        if claimed and at[:len(claimed)] < claimed:
            out.append(("not-collected", "%s was collected before the claimed fix" % r["id"]))
    if element["part"] == "effective" and not all(ev.same_boot(r["bundle"], ev.latest) for r in used):
        out.append(("not-collected", "the host was restarted since; the running state has to be read again"))
    return out


def _period(ev, used) -> list:
    """A log decides only what lies in the time it reaches back over, and only for events it was recording."""
    if not ev.window:
        return [("out-of-window", "the brief gives no start of the incident window")]
    rows = [r for x in used for r in ev.bundles[x["bundle"]]["facts"].rows["log-coverage"] if r["oldest"]]
    reach = [r["log"] for r in rows if r["oldest"][:len(ev.window)] <= ev.window]
    return [] if reach else [("out-of-window", "no log collected reaches back to %s; the oldest record is of %s" % (ev.window, min((r["oldest"] for r in rows), default="no known time")))]


def _control(ev, element, used) -> str:
    """What shows that an empty answer is an answer: the same query of the same run gave something known to exist."""
    if element["rule"] == "shipped-pattern":
        return "each pattern matches its shipped fixture line with the same parameter; every file was read whole"
    templates = kit.load().templates

    def program(template):
        return templates[template].cell["program"] if template in templates else template
    for r in used:
        steps = ev.bundles[r["bundle"]]["b"].steps
        # The same program with the same rights read an object that exists; first choice is the same row of the table.
        for like in (lambda t: t == r["template"], lambda t: program(t) == program(r["template"]) != "-"):
            same = [s for s, x in steps.items() if like(x["template"]) and x["status"] == "collected"]
            if same:
                return "%s of the same run returned something (%s)" % (steps[same[0]]["template"], same[0])
    return ""


# ------------------------------------------------------------------ times

def fact_time(ev, field, used_bundles=None):
    """The latest value of a time a design names, over the rows it filters; None where no row has it."""
    if not isinstance(field, dict):
        return None
    table, column = field["field"].split(".", 1)
    for b in reversed(ev.order):
        cells = [r[column] for r in rows_of(ev.bundles[b]["facts"].rows[table], field["where"]) if r.get(column)]
        if cells:
            return max(cells)
    return None


def shut_time(ev, row, result) -> tuple:
    """(time, where it comes from) at which a way in was shut."""
    if row["shut_time"] in ("off-host-record",):
        times = [t for e in result["elements"] if e["class"] == "off-host" for t in e["times"]]
        if times:
            return max(times), "collection-time"
    at = fact_time(ev, row["shut_time"])
    if at:
        return at, "host-time"
    times = sorted(t for e in result["elements"] for t in e["times"])
    return (times[-1], "collection-time") if times else (None, None)


def eviction(ev: Evidence, results: dict) -> dict:
    """The four conditions, the time and its basis. Nobody types an eviction time."""
    rows = {r["id"]: r for r in ev.plan["rows"] if not r["withdrawn"] and r["form"] == "fix"}
    claim = brief_in.host_entry(ev.ws).get("eviction_claim") or {}
    rebuilt = ev.condition == 1
    paths = [i for i, r in rows.items() if r["access_path"] or r["entry_point"]]
    needed = [i for i in paths if not (rebuilt and rows[i]["kind"] in ("persistence", "malware") and rows[i]["tactic"] != "initial-access")]
    word = {i: results[i]["result"] for i in rows if i in results}
    not_shut = [i for i in needed if word.get(i) not in ("closed", "compensated")]
    still = [i for i, r in rows.items() if r["kind"] in FIRST_KINDS and word.get(i) == "open" and not (rebuilt and r["kind"] != "account")]
    conditions = [{"n": 1, "holds": ev.tactic_established("initial-access"), "items": []}, {"n": 2, "holds": bool(needed) and not not_shut, "items": not_shut},
                  {"n": 3, "holds": not still, "items": still}]
    times = []
    for i in needed:
        r = results.get(i, {})
        if word.get(i) == "compensated" and rows[i]["link"]:
            i = rows[i]["link"]["control"]
            r = results.get(i, {})
        if r and i in rows:
            times.append(shut_time(ev, rows[i], r))
    at, source = max(((t, s) for t, s in times if t), default=(None, None))
    if rebuilt and not at:
        at, source = next(r["fields"]["build_date"] for r in ev.offhost.values() if r["kind"] == "rebuild-record"), "rebuild-record"
    if all(c["holds"] for c in conditions) and at:
        late = [s["id"] for s in ev.ws.audit["stops"].values() if s["condition"] == "c" and (s["sign_at"] or "") > at
                and (s.get("closed") or {}).get("reason") != "not-adversary-activity"]
        conditions.append({"n": 4, "holds": not late, "items": late})
    else:
        conditions.append({"n": 4, "holds": None, "items": []})
    done = bool(at) and all(c["holds"] for c in conditions)
    telemetry = [i for i, r in ev.offhost.items() if done and r["kind"] == "monitoring-telemetry" and r["vantage"] == "outside" and r["fields"].get("coverage_control")
                 and r["fields"]["period_from"] <= at and ev.latest and r["fields"]["period_to"] >= ev.bundles[ev.latest]["at"] and not r["not_accepted_because"]]
    return {"claimed_at": claim.get("claimed_at"), "claimed_by": claim.get("claimed_by"), "evidenced_at": at if done else None,
            "basis": "independent" if done and (rebuilt or telemetry) else "host", "time_source": source if done else None, "conditions": conditions,
            "not_evidenced_because": [] if done else (["no item dates the eviction"] if not paths else []) + [c["n"] for c in conditions if c["holds"] is False]}


def relation(ev, row, evicted: dict) -> str:
    changed = fact_time(ev, row["change_time"])
    if row["change_time"] == "off-host-record":
        changed = max((r["fields"]["data_produced"] for r in ev.offhost.values() if any(s.split()[0] == row["id"] for s in r["supports"])), default=None)
    at = evicted["evidenced_at"] or evicted["claimed_at"]
    if not changed or not at:
        return "undated"
    if len(changed) != len(at) or len(changed) == 10:
        if changed[:10] == at[:10]:
            return "same-day"
        changed, at = changed[:10], at[:10]
    if changed <= at:
        return "before"
    return "after-shut" if evicted["evidenced_at"] else "after-claimed"


# ------------------------------------------------------------------ items

BACKSTOP_OFFHOST = ("backup", "trust")          # kinds no evidence of the host alone may close


def severity(ev, row, given: dict) -> dict:
    """High, medium or low, as if the item were open. An input nobody showed is assumed, at its worst value."""
    chain = [c for c in ev.brief.get("chain", []) if c["id"] in row["derived_from"]]
    level = min((c["level"] for c in chain), key=brief_in.LEVELS.index, default=None)
    used = bool(chain) and level in brief_in.LEVELS[:3]
    inputs = {"used-in-incident": {"value": "yes" if used else "no" if chain else "unknown", "basis": "evidenced" if used else "assumed", "cite": [c["id"] for c in chain]}}
    for name, worst in (("reach", "remote-no-account"), ("gives", "control")):
        g = (given.get("severity") or {}).get(name) or {}
        inputs[name] = {"value": g.get("value") or worst, "basis": "evidenced" if g.get("cite") else "assumed", "cite": g.get("cite") or []}
    cell = {"control": (2, 2, 1), "account-rights": (2, 1, 0), "information": (1, 0, 0)}[inputs["gives"]["value"]][
        ("remote-no-account", "remote-with-account", "local").index(inputs["reach"]["value"])]
    return {"rating": ("low", "medium", "high")[min(2, cell + used)], "inputs": inputs, "reason": (given.get("severity") or {}).get("reason", "")}


def not_applicable(ev, row, given) -> dict:
    """The ground of a not-applicable as an element of its own, or None. It is claimed by a reader and tested here."""
    ground = given.get("not_applicable")
    if not ground or row["form"] != "fix" or row["origin"] in ("chain", "precondition"):
        return None
    out = {"ground": ground["ground"], "state": "missing", "cites": ground.get("cite", []), "why": ""}
    if ground["ground"] == "belongs-to-other-host":
        out["state"] = "met" if any(h["host"] == ground.get("host") and h["host"] != ev.host for h in ev.brief.get("hosts", [])) else "missing"
    elif ground["ground"] == "wrong-os":
        os_id = ev.identity(ev.latest).get("os_id") if ev.latest else None
        out["state"] = "met" if os_id and ground.get("os") and ground["os"].lower() != os_id.lower() and ev.condition != 4 else "missing"
    elif ground["ground"] == "component-absent":
        # Absent now, and never there in the window: only a record from outside, or a log over the whole window, shows the second half.
        out["state"] = "met" if any(c.get("record") in ev.offhost and not ev.offhost[c["record"]]["not_accepted_because"]
                                    and ev.offhost[c["record"]]["vantage"] == "outside" for c in out["cites"]) else "missing"
    out["why"] = "" if out["state"] == "met" else "the ground is not shown"
    return out


def item_result(ev: Evidence, row: dict, given: dict, results: dict, evicted: dict) -> dict:
    """The result record of one item, without its hash. results: the records of the items judged before it."""
    elements = [element_result(ev, row, e, (given.get("elements") or {}).get(e["el"], {})) for e in row["elements"]]
    deviates, missing = [e for e in elements if e["state"] == "deviates"], [e for e in elements if e["state"] == "missing"]
    codes = [e["cause"] for e in missing]
    unsettled = [i for i in row["depends_on"] if results.get(i, {}).get("result") not in SETTLED[_form(ev, i)]]
    rel = relation(ev, row, evicted) if row["needs_eviction"] else None
    form, control = row["form"], None
    answer = None
    if form == "sweep" and row["tactic"] and not ev.tactic_established(row["tactic"]) and not deviates:
        codes.append("cause-not-established")
    if rel and rel != "after-shut":
        codes.append("eviction-not-evidenced")
    if unsettled:
        codes.append("dependency-open")
    applies = not_applicable(ev, row, given)
    if form == "fix":
        if applies and applies["state"] == "met" and not deviates:
            word = "not-applicable"
        elif deviates:
            control = results.get(row["link"]["control"]) if row["link"] else None
            held = control and control["result"] == "closed" and row["link"]["end"] >= core.now()[:10] and not unsettled
            word = "compensated" if held else "open"
        else:
            word = "not-verified" if codes else "closed"
        if word == "closed" and row["kind"] in BACKSTOP_OFFHOST and not any(e["class"] == "off-host" for e in elements):
            word, codes = "not-verified", ["needs-off-host"]
        if word == "closed" and row["kind"] == "malware" and not any(e["class"] == "off-host" for e in elements):
            word, codes = "not-verified", ["needs-off-host"]
    elif form == "sweep":
        word = "deviation-found" if deviates else "not-verified" if codes else "none-found-in-scope"
    elif form == "question":
        if deviates:
            word, answer = "answered", "positive" if row["favourable"] != "positive" else "negative"
        elif not codes:
            word, answer = "answered", row["favourable"] if row["favourable"] != "none" else "negative"
        else:
            word = "unanswered"
    else:
        # An observation judges nothing; only a criterion with a source would, and this version ships none.
        word = "not-verified" if missing and not any(e["state"] == "met" for e in elements) else "observed"
    codes = sorted(set(codes), key=CAUSES.index) if word in ("not-verified", "unanswered") else []
    good = word in GOOD or (word == "answered" and answer == row["favourable"])
    out = {"id": row["id"], "form": form, "kind": row["kind"], "result": word, "answer": answer, "good_news": good, "reasons": codes, "elements": elements,
           "computed": sum(1 for e in elements if e["by"] == "computed"), "asserted": sum(1 for e in elements if e["by"] == "asserted"),
           "eviction_relation": rel, "depends_on": row["depends_on"], "unsettled": unsettled, "not_applicable": applies if word == "not-applicable" else None,
           "control": {"id": row["link"]["control"], "result": (control or {}).get("result"), "end": row["link"]["end"], "defeats": row["link"]["defeats"]} if row["link"] else None,
           "severity": severity(ev, row, given), "plan_version": next(v["version"] for v in ev.plan["versions"] if v["id"] == row["id"]),
           "owner": given.get("owner") or "unassigned", "action": given.get("action") or "", "acceptance": given.get("acceptance"), "statement": given.get("statement") or "",
           "note": given.get("note") or "", "sampled": False}
    host_side = [e for e, d in zip(elements, row["elements"]) if d["on_host"] != "no"]
    met = [e for e in host_side if e["state"] == "met"]
    out["examined"] = "not-examined" if not met else "no-deviation-found" if len(met) == len(host_side) and rel in (None, "after-shut", "after-claimed") else "partly"
    out["criteria"] = [{"element": e["el"], "field": c["field"], "operator": c["operator"], "value": c["value"], "source": c["source"], "level": c["value_level"]}
                       for e in row["elements"] for c in e["conditions"] if c.get("threshold") or c["value_level"]]
    weigh(ev, row, out, evicted, results)
    return out


def _form(ev, ident) -> str:
    return next((r["form"] for r in ev.plan["rows"] if r["id"] == ident), "fix")


def weigh(ev: Evidence, row: dict, out: dict, evicted: dict, results: dict) -> None:
    """Basis, confidence, what the result is conditional on, its qualifiers and its dates."""
    elements = out["elements"]
    effective = [e for e in elements if e["part"] == "effective"]
    outside = bool(effective) and all(e["class"] == "off-host" and e["state"] == "met" and e["records"] for e in effective) \
        and (not row["needs_eviction"] or evicted["basis"] == "independent")
    if out["result"] == "compensated":
        base = results[row["link"]["control"]]
        out["basis"], out["confidence"], out["conditional_parts"] = base["basis"], base["confidence"], base["conditional_parts"]
    else:
        out["basis"] = "independent" if outside else "host-single"
        out["conditional_parts"] = [e["el"] for e in elements if e["class"] == "host" and e["state"] == "met"] if ev.condition == 3 else []
        out["confidence"] = ("effective-outside-conditional" if out["conditional_parts"] else "effective-outside") if outside \
            else "host-reported" if ev.condition in (1, 2) else "host-reported-conditional"
    used = [ev.bundles[b] for b in sorted({s.split(":")[0] for e in elements for s in e["steps"]}) if b in ev.bundles]
    records = [ev.offhost[i] for i in sorted({i for e in elements for i in e["records"]})]
    q, marks = set(), {m for b in used for m in b["record"]["qualifiers"]}
    q |= marks & {"custody-gap", "weak-transfer-hash", "preload-declared", "kit-unverified-on-host", "clock-outside-bracket", "clock-unknown", "identity-as-declared"}
    if "incomplete-run" in marks or any(b["b"].hand for b in used):
        q.add("incomplete-run")
    q |= {"draft-collector"} if any(b["package"].get("draft", True) for b in used) else set()
    q |= {"modified-collector", "draft-collector"} if any(b["package"].get("kit_fix") for b in used) else set()
    compared = ev.register.get("tools_compared", {})
    q |= {"tools-unverified"} if any(not compared.get(b["record"]["bundle"]) for b in used) else set()
    people = ev.ws.audit["people"]
    if any((people.get("operator") or {}).get("name") == (people.get(r) or {}).get("name") for r in ("remediator",) if people.get(r)) and used:
        q.add("operator-is-remediator")
    if evicted["time_source"] == "host-time" and row["needs_eviction"]:
        q.add("eviction-time-from-host")
    if out["good_news"] and out["asserted"]:
        q.add("asserted-element")
    if out["severity"]["rating"] == "high" and out["basis"] == "host-single":
        q.add("single-method")
    if out["result"] in ("open", "not-verified", "compensated") and any(e["part"] == "revert" and e["state"] == "missing" for e in elements):
        q.add("revert-path-not-examined")
    if out["result"] in ("open", "deviation-found", "observed") and any(e["cause"] == "partial-coverage" for e in elements):
        q.add("partial-coverage")
    if records and all(r["fields"]["relation"] == "remediator" for r in records):
        q.add("supplied-by-remediator")
    if out["good_news"] and any(r["fields"]["how"] == "screenshot" for r in records):
        q.add("screenshot-record")
    if any(host_class(ev, r) for r in records):
        q.add("stored-off-host")
    if row.get("anomaly") or after_evidence(ev, row, used):
        q.add("criterion-after-evidence")
    before = ev.earlier.get(row["id"])
    out["previous_result"] = before
    if before and (before["result"] == "closed" and out["result"] not in ("closed", "not-applicable") or (before["result"], out["result"]) == ("none-found-in-scope", "deviation-found")):
        q.add("regressed")
    times = [t for e in elements for t in e["times"]]
    out["as_of"] = min(times) if times else None
    if out["as_of"] and any((c.get("when") or "")[:10] > out["as_of"][:10] for c in ev.brief.get("claims", []) if c.get("host") == ev.host):
        q.add("collected-during-remediation")
    out["qualifiers"] = sorted(q)
    days = [int(w.split(":")[1]) for w in row["retest"] if w.startswith("days:")]
    limit = ev.ws.answer("max-verdict-age-days")
    days += [int(limit)] if str(limit or "").isdigit() else []
    out["retest_by"] = (core.parse_time(out["as_of"]) + datetime.timedelta(days=min(days))).strftime("%Y-%m-%d") if out["as_of"] and days else None
    out["voids"], out["retest_when"] = row["voids"], [w for w in row["retest"] if not w.startswith("days:")]


def plan_of_ticket(ws, package: str) -> str:
    """The hash of the plan in force when a package was built, from the ticket that travelled."""
    import os
    path = ws.at("02_packages", package, "package", "ticket")
    m = re.search(rb"(?m)^plan=([0-9a-f]{64})$", core.read_bytes(path)) if os.path.exists(path) else None
    return m.group(1).decode() if m else ""


def after_evidence(ev, row, used: list) -> bool:
    """The row in force differs from the row under the ticket of the earliest bundle the result rests on, and a lookup did not fill it."""
    import plan as plans
    if not used:
        return False
    first = min(used, key=lambda b: b["at"])["package"]
    then = plan_of_ticket(ev.ws, first["id"])
    if not then or not re.fullmatch(r"[0-9a-f]{64}", str(then)):
        return False
    try:
        old = {v["id"]: v for v in plans.read_plan(ev.ws, then)["versions"]}
    except core.Refused:
        return True
    new = next(v for v in ev.plan["versions"] if v["id"] == row["id"])
    return new["version"] != old.get(row["id"], {}).get("version") and new.get("resolved_from") != old.get(row["id"], {}).get("version")


# ---------------------------------------------------------- the whole table

def order_of(ev) -> tuple:
    rows = [r for r in ev.plan["rows"] if not r["withdrawn"]]
    first = [r for r in rows if r["form"] == "fix" and (r["access_path"] or r["entry_point"] or r["kind"] in FIRST_KINDS)]
    return first, [r for r in rows if r not in first]


def judge(ev: Evidence, inputs: dict) -> tuple:
    """({item: record}, eviction record). A dependency and a control are judged before what rests on them."""
    results = {}
    nothing = {"evidenced_at": None, "claimed_at": None, "basis": "host", "time_source": None}

    def run(rows, evicted):
        waiting = list(rows)
        for _round in range(len(rows) + 2):
            ready = [r for r in waiting if not any(d in {w["id"] for w in waiting} for d in r["depends_on"] + ([r["link"]["control"]] if r["link"] else []))]
            for r in ready or waiting:                    # a circle is broken by judging what is left as unsettled
                results[r["id"]] = item_result(ev, r, inputs.get(r["id"], {}), results, evicted)
            waiting = [r for r in waiting if r not in (ready or waiting)]
            if not waiting:
                return
    first, rest = order_of(ev)
    controls = [r for r in rest if any(x["link"] and x["link"]["control"] == r["id"] for x in first)]
    run(controls + first, nothing)
    evicted = eviction(ev, results)
    run(controls + first + [r for r in rest if r not in controls], evicted)
    return results, eviction(ev, results)
