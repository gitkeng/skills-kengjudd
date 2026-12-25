#!/usr/bin/env python3
"""Keep one incident brief: a folder with brief.json, brief.md and sources/.

  brief.py init --brief DIR --case-id ID [--language th|en]
                --not-synced yes|no|unknown --encrypted yes|no|unknown --stated-by NAME
  brief.py add-source --brief DIR (FILE [--reference] | --statement) --title T
                --supplied-by NAME --vantage host|off-host|person|unknown [--origin TEXT]
  brief.py add-source --brief DIR --correct ID --why TEXT [--vantage V] [--title T] ...
  brief.py add --brief DIR TYPE [--replace ID | --withdraw ID [--erase]] [--why TEXT]   (JSON on stdin)
  brief.py derive --brief DIR [--accept PROPOSAL --approved-by NAME --words TEXT [--note TEXT]]
  brief.py validate --brief DIR
  brief.py render --brief DIR

The script is the only writer of brief.json. Fields: references/format.md.
It runs nothing on any host and opens no network connection.

Exit codes: 0 done, 1 refused or a check failed, 2 usage or environment error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse      # noqa: E402
import copy          # noqa: E402
import datetime      # noqa: E402
import hashlib       # noqa: E402
import json          # noqa: E402
import re            # noqa: E402
import shutil        # noqa: E402
import tempfile      # noqa: E402
import time          # noqa: E402
import unicodedata   # noqa: E402

try:
    import fcntl     # noqa: E402
except ImportError:  # no advisory locks here; save() still notices a change made in between
    fcntl = None

import view          # noqa: E402

RELEASE = "1.0.0"
FORMAT = "incident-brief/1"
SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

LEVELS = ("confirmed", "corroborated-off-host", "corroborated-same-host", "inferred", "reported", "unknown")
VANTAGES = ("host", "off-host", "person", "unknown")
HOST_STATUS = ("confirmed", "attempted", "unknown", "not-audited")
PRIVILEGE = ("admin", "user", "none-known", "unknown")
TIME_BASIS = ("utc-binary", "utc-text", "local-with-zone", "local-no-zone", "unknown")
AUTHORISED_KINDS = ("account", "key", "listener", "task")
INDICATOR_TYPES = ("ip", "domain", "url", "file_name", "file_path", "sha256", "account", "port",
                   "service", "task", "registry_key", "process", "string")
ITEM_KINDS = ("vulnerability", "exposure", "credential", "account", "persistence", "malware",
              "misconfiguration", "logging", "secret-leftover", "backup", "trust")
UNIVERSAL_KINDS = ("malware", "account", "persistence", "secret-leftover")
ACCESS_KINDS = ("persistence", "account", "malware")
LISTS = {                                    # entry type -> (list in brief.json, id prefix)
    "window": ("windows", "W"), "chain": ("chain", "CH"), "indicator": ("indicators", "I"),
    "claim": ("claims", "CL"), "authorised": ("authorised", "AU"), "question": ("questions", "Q"),
    "timeline": ("timeline", "TL"), "not-covered": ("not_covered", "NC"),
}
COMPUTED = ("items", "approvals", "status", "retired_items", "access_path", "items_sha256", "entries_sha256",
            "evidenced_at", "basis_of_eviction", "time_source", "not_evidenced_because", "findings_check_id", "use")


class Refused(view.Refused):
    pass


Environment = view.Environment


# --------------------------------------------------------------- helpers

def is_statement(source) -> bool:
    """Registered with --statement: the words of a person, not a document."""
    return bool(source) and source["vantage"] == "person" and "name" not in source


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def items_hash(items: list) -> str:
    return hashlib.sha256(canonical(items)).hexdigest()


def entries_hash(d: dict) -> str:
    """What an approval rests on beside the list itself: a change here makes it stale."""
    return hashlib.sha256(canonical([d["claims"], d["chain"], d["hosts"],
                                     [{k: v for k, v in i.items() if k != "use"} for i in d["indicators"]]])).hexdigest()


def read_table(name: str) -> list:
    path = os.path.join(SKILL_ROOT, "assets", name)
    try:
        with open(path, encoding="utf-8") as fh:
            rows = [ln.rstrip("\n").split("\t") for ln in fh if ln.strip() and not ln.startswith("#")]
    except OSError as exc:
        raise Environment("cannot read %s: %s" % (path, exc))
    head = rows[0]
    out = []
    for r in rows[1:]:
        if len(r) > len(head):
            raise Environment("%s: a row has more cells than the header: %r" % (name, r[0]))
        out.append(dict(zip(head, r + [""] * (len(head) - len(r)))))
    return out


def tactics() -> list:
    return [t for t in read_table("tactics.tsv") if t["kept"] == "yes"]


def artefact_kinds() -> dict:
    return {r["kind"]: r for r in read_table("artefacts.tsv")}


def inside_git(path: str) -> str:
    p = os.path.realpath(path)
    while True:
        if os.path.lexists(os.path.join(p, ".git")):
            return p
        parent = os.path.dirname(p)
        if parent == p:
            return ""
        p = parent


def write_private(path: str, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


LOCK_SECONDS = 60


def lock_folder(folder: str):
    """Hold the brief for this process: commands started side by side run one after the other."""
    fd = os.open(os.path.join(folder, ".lock"), os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    end = time.monotonic() + LOCK_SECONDS
    while fcntl:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if time.monotonic() > end:
                raise Refused("another command has held this brief for %d seconds" % LOCK_SECONDS)
            time.sleep(0.05)
    return fd


class Brief:
    """brief.json in memory, under a lock; save() refuses when something else changed the file meanwhile."""

    def __init__(self, folder: str, read_only: bool = False):
        self.folder = os.path.abspath(folder)
        self.path = os.path.join(self.folder, "brief.json")
        view.load_brief(self.folder)             # say that there is no brief before a lock file is made
        self.lock = None if read_only else lock_folder(self.folder)     # held until the process ends
        self.data = view.load_brief(self.folder)
        with open(self.path, "rb") as fh:
            self.before = hashlib.sha256(fh.read()).hexdigest()

    def save(self) -> None:
        with open(self.path, "rb") as fh:
            if hashlib.sha256(fh.read()).hexdigest() != self.before:
                raise Refused("brief.json was changed by another run; start the command again")
        data = (json.dumps(self.data, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        write_private(self.path, data)
        self.before = hashlib.sha256(data).hexdigest()

    def new_id(self, prefix: str) -> str:
        n = self.data["counters"].get(prefix, 0) + 1
        self.data["counters"][prefix] = n
        return "%s-%0*d" % (prefix, 3 if prefix in ("T", "I", "TL") else 2, n)

    def host(self, label):
        for h in self.data["hosts"]:
            if h["host"] == label:
                return h
        return None

    def source(self, sid):
        for s in self.data["sources"]:
            if s["id"] == sid:
                return s
        return None


# ------------------------------------------------------ checking an entry

def visible(text) -> bool:
    """Something a person can see: not only blanks and invisible characters."""
    return isinstance(text, str) and any(not c.isspace() and unicodedata.category(c)[0] != "C" and view.escape(c) == c for c in text)


def text_field(e: dict, key: str, required=True, limit=2000) -> None:
    v = e.get(key)
    if v is None or (isinstance(v, str) and not visible(v)):
        if required:
            raise Refused("%r is missing or empty" % key)
        e.pop(key, None)
        return
    if not isinstance(v, str):
        raise Refused("%r must be text" % key)
    if len(v) > limit:
        raise Refused("%r is longer than %d characters; quote less and cite the source" % (key, limit))


def choice(e: dict, key: str, allowed, default=None) -> None:
    if key not in e and default is not None:
        e[key] = default
    if e.get(key) not in allowed:
        raise Refused("%r must be one of: %s" % (key, ", ".join(allowed)))


def only_keys(e: dict, allowed) -> None:
    for k in e:
        if k in allowed:
            continue
        if k in COMPUTED:
            raise Refused("%r is computed by a script and is never typed" % k)
        raise Refused("unknown field %r; allowed: %s" % (k, ", ".join(allowed)))


UTC_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,9})?)?Z)?\Z")


def utc_field(e: dict, key: str) -> None:
    v = e.get(key)
    if v is None:
        return
    if not isinstance(v, str) or not UTC_RE.match(v):
        raise Refused("%r must be a UTC time such as 2026-11-19T10:00:00Z, a day such as 2026-11-19, or null" % key)
    try:
        datetime.date(int(v[:4]), int(v[5:7]), int(v[8:10]))
        if "T" in v and (int(v[11:13]) > 23 or int(v[14:16]) > 59 or (len(v) > 17 and int(v[17:19]) > 59)):
            raise ValueError
    except ValueError:
        raise Refused("%r is not a real time: %s" % (key, v))


def check_statement(b: Brief, e: dict) -> None:
    """Rule 1: a level, and a source or - for what a person says - who said it."""
    choice(e, "level", LEVELS)
    src = e.setdefault("sources", [])
    if not isinstance(src, list) or any(not isinstance(s, str) for s in src):
        raise Refused("'sources' is a list of source ids")
    missing = [s for s in src if b.source(s) is None]
    if missing:
        raise Refused("no such source: %s; register it with add-source first" % ", ".join(missing))
    text_field(e, "said_by", required=False, limit=200)
    problem = statement_problem(b, e)
    if problem:
        raise Refused(problem)


def statement_problem(b: Brief, e: dict) -> str:
    level, src, said = e.get("level"), e.get("sources") or [], visible(e.get("said_by"))
    if level not in LEVELS:
        return "no level"
    if level == "reported":
        if not said:
            return "level reported needs 'said_by': who said it"
        return ""
    if level == "unknown":
        return "" if (src or said) else "no source: 'sources', or 'said_by' for what a person answered"
    if not src:
        return "level %s needs a registered source in 'sources'" % level
    vantages = {(b.source(s) or {}).get("vantage") for s in src}
    if level in ("confirmed", "corroborated-same-host", "corroborated-off-host") and vantages <= {"person"}:
        return "what a person says is 'reported'; level %s needs a source that is not a statement" % level
    if level == "corroborated-off-host" and "off-host" not in vantages:
        return "level corroborated-off-host needs a source of vantage off-host"
    return ""


def os_family(b: Brief, host) -> str:
    return (b.host(host) or {}).get("os_family", "unknown")


def norm(kind: str, value: str, family: str) -> str:
    v = unicodedata.normalize("NFC", value).strip()
    if family == "windows" and artefact_kinds().get(kind, {}).get("fold") == "yes":
        v = v.replace("/", "\\").casefold() if kind in ("file", "module", "process", "job") else v.casefold()
    return v


def check_artefact(e: dict) -> None:
    a, kinds = e.get("artefact"), artefact_kinds()
    if isinstance(a, list):
        raise Refused("one entry names exactly one artefact; write one entry for each")
    if not isinstance(a, dict) or set(a) != {"kind", "id"}:
        raise Refused("'artefact' is {\"kind\": ..., \"id\": ...}; kinds: %s" % ", ".join(sorted(kinds)))
    if a["kind"] not in kinds:
        raise Refused("unknown artefact kind %r; kinds: %s" % (a["kind"], ", ".join(sorted(kinds))))
    text_field(a, "id", limit=500)
    if a["kind"] == "credential" and not re.fullmatch(r"[^/\s][^/]*/[^/]*[^/\s]", a["id"]):
        raise Refused("a credential is named as whose/what, for example svc-deploy/password, and never by its value")
    if a["kind"] == "file" and not re.match(r"(?:/|[A-Za-z]:[\\/]|\\\\)", a["id"]):
        raise Refused("a file is named by its full path")
    allowed = kinds[a["kind"]]["item_kinds"].split(",")
    if "kind" not in e and len(allowed) == 1:
        e["kind"] = allowed[0]
    if e.get("kind") not in allowed:
        raise Refused("'kind' of an entry about a %s is one of: %s" % (a["kind"], ", ".join(allowed)))


def known_host(b: Brief, label) -> None:
    if b.host(label) is None:
        raise Refused("host %r is not in the brief; add it first (status not-audited until it has findings)" % (label,))


def scan_secrets(obj, path="") -> list:
    """[(where, pattern name)] of credential-shaped text in any string of obj."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            out += scan_secrets(v, "%s.%s" % (path, k) if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            tag = v.get("id") or v.get("host") if isinstance(v, dict) else None
            out += scan_secrets(v, "%s[%s]" % (path, tag or i))
    elif isinstance(obj, str):
        out += [(path, name) for name, _s, _e in view.find_credentials(obj, prose=True)]
    return out


# ------------------------------------------------------------ entry types

def check_window(b, e):
    only_keys(e, ("id", "from", "to", "what", "level", "sources", "said_by"))
    e.setdefault("from", None)
    e.setdefault("to", None)
    utc_field(e, "from")
    utc_field(e, "to")
    if e["from"] and e["to"] and e["to"] < e["from"][:len(e["to"])]:
        raise Refused("'to' lies before 'from'")
    text_field(e, "what")
    check_statement(b, e)


def check_chain(b, e):
    only_keys(e, ("id", "tactic", "state", "hosts", "from", "to", "artefact", "kind", "statement", "level",
                  "sources", "said_by", "technique", "reached"))
    names = [t["tactic"] for t in tactics()]
    choice(e, "tactic", names)
    choice(e, "state", ("known", "excluded"), "known")
    if e["tactic"] == "lateral-movement" and e["state"] == "known":
        for k in ("from", "to"):
            if e.get(k) is None:
                raise Refused("a lateral-movement step names 'from' and 'to'")
            known_host(b, e[k])
        if e.pop("hosts", None):
            raise Refused("a lateral-movement step has 'from' and 'to', not 'hosts'")
        if e["from"] == e["to"]:
            raise Refused("'from' and 'to' are the same host")
    else:
        if "from" in e or "to" in e:
            raise Refused("'from' and 'to' belong to a known lateral-movement step")
        if not isinstance(e.get("hosts"), list) or not e["hosts"]:
            raise Refused("'hosts' is a list with at least one host label")
        for h in e["hosts"]:
            known_host(b, h)
        if len(set(e["hosts"])) != len(e["hosts"]):
            raise Refused("'hosts' names a host twice")
    text_field(e, "statement")
    if e["tactic"] == "privilege-escalation" and e["state"] == "known":
        choice(e, "reached", ("admin", "user", "unknown"))
    elif e.pop("reached", None) is not None:
        raise Refused("'reached' belongs to a known privilege-escalation step: the rights the intruder had after it")
    if e["state"] == "excluded":
        if "artefact" in e or "kind" in e:
            raise Refused("an excluded tactic names no artefact")
    elif e.get("artefact") is not None:
        check_artefact(e)
        if e["artefact"]["kind"] == "host-trust":
            for h in e["artefact"]["id"].split(">"):
                known_host(b, h.strip())
    else:
        e.pop("artefact", None)
        e.pop("kind", None)
    check_statement(b, e)
    if e["state"] == "excluded" and (e["level"] in ("reported", "unknown") or not e["sources"]):
        raise Refused("a tactic is ruled out only by a source that would have shown it; what a person says does not rule it out")
    if e["level"] == "unknown":
        raise Refused("a step of level unknown is no step: leave it out, and the tactic counts as not established")
    if e.get("technique") is not None:
        t = e["technique"]
        if not isinstance(t, dict) or set(t) != {"id", "url", "opened_on"} or not re.fullmatch(r"T\d{4}(\.\d{3})?", str(t["id"])):
            raise Refused("'technique' is {\"id\": \"T1505.003\", \"url\": ..., \"opened_on\": \"YYYY-MM-DD\"}")
        today = {datetime.date.today().isoformat(), now()[:10]}
        if t["opened_on"] not in today:
            raise Refused("a technique id is written only when its page was opened today")
    else:
        e.pop("technique", None)


def check_indicator(b, e):
    only_keys(e, ("id", "type", "value", "level", "context", "evidence", "sources", "said_by", "artefact"))
    choice(e, "type", INDICATOR_TYPES)
    text_field(e, "value", limit=1000)
    text_field(e, "context")
    text_field(e, "evidence", required=False, limit=1000)
    if e.get("artefact") is not None:
        a = e["artefact"]
        if not isinstance(a, dict) or set(a) != {"kind", "id"} or a["kind"] not in artefact_kinds():
            raise Refused("'artefact' is {\"kind\": ..., \"id\": ...} of the artefact this value identifies")
        text_field(a, "id", limit=500)
    else:
        e.pop("artefact", None)
    check_statement(b, e)


def check_claim(b, e):
    only_keys(e, ("id", "host", "by", "when", "what", "artefact", "kind", "universal", "level", "sources", "said_by"))
    known_host(b, e.get("host"))
    text_field(e, "what")
    text_field(e, "by", limit=200)
    utc_field(e, "when")
    e.setdefault("when", None)
    if e.get("universal") not in (None, True, False):
        raise Refused("'universal' is true or false")
    if e.get("universal"):
        if e.get("artefact") is not None:
            raise Refused("a universal claim names no artefact; a claim that names one is not universal")
        e["universal"] = True
        e.pop("artefact", None)
        choice(e, "kind", UNIVERSAL_KINDS)
    else:
        e.pop("universal", None)
        if e.get("artefact") is None:
            raise Refused("a claim names one artefact; a statement such as \"no malware remains\" is entered with "
                          "\"universal\": true and a kind (%s)" % ", ".join(UNIVERSAL_KINDS))
        check_artefact(e)
    e.setdefault("level", "reported")
    if e["level"] != "reported":
        raise Refused("a claim stays 'reported' until an audit verifies it")
    check_statement(b, e)


def check_authorised(b, e):
    only_keys(e, ("id", "host", "kind", "value", "basis", "level", "sources", "said_by"))
    known_host(b, e.get("host"))
    choice(e, "kind", AUTHORISED_KINDS)
    text_field(e, "value", limit=500)
    basis = e.get("basis")
    if not isinstance(basis, dict) or set(basis) != {"type", "reference"} or basis["type"] not in ("document", "statement"):
        raise Refused("'basis' is {\"type\": \"document\"|\"statement\", \"reference\": ...}")
    text_field(basis, "reference", limit=500)
    check_statement(b, e)
    if basis["type"] == "document" and not e["sources"]:
        raise Refused("an entry from a document names the registered source it was taken from")
    if basis["type"] == "statement" and not e.get("said_by"):
        raise Refused("an entry from a statement names who made it in 'said_by'")
    e["added_at"] = now()
    # What a document lists counts only after the user confirmed that one entry.
    e["counts"] = basis["type"] == "statement" and all(is_statement(b.source(x)) for x in e["sources"])
    e["confirmed"] = None


def check_question(b, e):
    only_keys(e, ("id", "question", "who_can_answer", "state", "answer", "level", "sources", "said_by", "contradicts"))
    text_field(e, "question")
    text_field(e, "who_can_answer", limit=300)
    choice(e, "state", ("open", "answered", "unknown"), "open")
    if e.get("contradicts") is not None:
        known = known_ids(b)
        c = e["contradicts"]
        if not isinstance(c, list) or len(c) < 2 or any(x not in known for x in c):
            raise Refused("'contradicts' lists at least two ids of this brief that disagree")
    else:
        e.pop("contradicts", None)
    if e["state"] == "answered":
        text_field(e, "answer")
        check_statement(b, e)
    else:
        if any(e.get(k) for k in ("answer", "level", "sources")):
            raise Refused("a question of state %s has no answer, level or sources" % e["state"])
        for k in ("answer", "level", "sources"):
            e.pop(k, None)
        text_field(e, "said_by", required=e["state"] == "unknown", limit=200)
        e["revision"] = b.data["revision"]


def check_timeline(b, e):
    only_keys(e, ("id", "time", "time_basis", "host", "event", "level", "sources", "said_by", "citation", "clock_note"))
    text_field(e, "time", limit=60)
    choice(e, "time_basis", TIME_BASIS)
    known_host(b, e.get("host"))
    text_field(e, "event")
    text_field(e, "citation", required=False, limit=500)
    text_field(e, "clock_note", required=False, limit=500)
    check_statement(b, e)
    e["origin"] = "typed"


def check_not_covered(b, e):
    only_keys(e, ("id", "what", "why"))
    text_field(e, "what")
    text_field(e, "why")
    e["origin"] = "typed"


def check_host(b, e):
    only_keys(e, ("host", "role", "os", "os_family", "addresses", "identity", "status", "adversary_privilege",
                  "eviction_claim", "credential_stores", "level", "sources", "said_by"))
    if not isinstance(e.get("host"), str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}", e["host"]):
        raise Refused("'host' is a short label: letters, digits, dot, dash, underscore; at most 63 characters")
    text_field(e, "role", limit=300)
    text_field(e, "os", limit=300)
    choice(e, "os_family", ("linux", "windows", "other", "unknown"))
    choice(e, "status", HOST_STATUS)
    for key, fields in (("addresses", ("address", "from", "to")), ("identity", ("kind", "value", "grade"))):
        rows = e.setdefault(key, [])
        if not isinstance(rows, list) or any(not isinstance(r, dict) or not set(r) <= set(fields) for r in rows):
            raise Refused("%r is a list of objects with the fields %s" % (key, ", ".join(fields)))
        for r in rows:
            for f in fields:
                if key == "addresses" and f != "address":
                    utc_field(r, f)
                else:
                    text_field(r, f, limit=300)
    check_statement(b, e)
    p = e.get("adversary_privilege")
    if p is None:
        p = {"value": "unknown", "level": "unknown"}
    if not isinstance(p, dict):
        raise Refused("'adversary_privilege' is an object with value, level, sources")
    only_keys(p, ("value", "level", "sources", "said_by"))
    choice(p, "value", PRIVILEGE)
    if p["value"] == "unknown":
        text_field(p, "said_by", required=False, limit=200)
        e["adversary_privilege"] = dict({"value": "unknown", "level": "unknown", "sources": []},
                                        **({"said_by": p["said_by"]} if p.get("said_by") else {}))
    else:
        check_statement(b, p)
        e["adversary_privilege"] = p
    c = e.get("eviction_claim")
    if c is not None:
        if not isinstance(c, dict):
            raise Refused("'eviction_claim' is an object with claimed_at and claimed_by")
        only_keys(c, ("claimed_at", "claimed_by", "sources"))
        utc_field(c, "claimed_at")
        text_field(c, "claimed_by", limit=200)
        if not c.get("claimed_at"):
            raise Refused("'claimed_at' is missing")
        c["level"], c["said_by"] = "reported", c["claimed_by"]
        check_statement(b, c)
        e["eviction_claim"] = c
    else:
        e["eviction_claim"] = None
    stores = e.setdefault("credential_stores", [])
    if not isinstance(stores, list):
        raise Refused("'credential_stores' is a list")
    for s in stores:
        if not isinstance(s, dict):
            raise Refused("a credential store is an object with store, level, sources")
        only_keys(s, ("store", "level", "sources", "said_by"))
        text_field(s, "store", limit=300)
        check_statement(b, s)
    if len({s["store"] for s in stores}) != len(stores):
        raise Refused("a credential store is listed twice")


CHECKS = {"window": check_window, "chain": check_chain, "indicator": check_indicator, "claim": check_claim,
          "authorised": check_authorised, "question": check_question, "timeline": check_timeline,
          "not-covered": check_not_covered, "host": check_host}


SCAN_CHARS, SCAN_ALL = 1024 * 1024, 4 * 1024 * 1024


def masked_values(b: Brief) -> dict:
    """{value: where} of what view.py masks at the start of each source, in memory only.

    A plain word is left out: it would refuse every entry that uses the word.
    """
    out, total = {}, 0
    for s in b.data["sources"]:
        used = 0
        try:
            path, _sha = view.brief_source(b.folder, s["id"])
            with os.fdopen(view.open_regular(path), "rb") as fh:
                text = view.open_text(fh, os.fstat(fh.fileno()).st_size)[0]
                masker = view.LineMasker()
                for n, (line, _dropped, _cr) in enumerate(view.iter_lines(text), 1):
                    used += len(line) + 1
                    if used > SCAN_CHARS or total + used > SCAN_ALL:
                        break
                    found = [line.strip()] if masker.feed(line) else \
                        [line[a:z].strip("\"'") for _n, a, z in view.find_credentials(line[:view.MASK_CHARS])]
                    for v in found:
                        if len(v) >= 6 and not re.fullmatch(r"[A-Za-z]?[a-z]+|[A-Z]+|[0-9]{1,7}", v):
                            out.setdefault(v, "%s line %d" % (s["id"], n))
        except (view.Refused, OSError, UnicodeError):
            pass
        total += used
    return out


def repeated_value(texts, hidden: dict) -> str:
    """Where a masked value that one of the texts repeats as a whole word stands, or ''."""
    for v, where in hidden.items():
        for t in texts:
            if v in t and re.search(r"(?<!\w)%s(?!\w)" % re.escape(v) if v[:1].isalnum() and v[-1:].isalnum() else re.escape(v), t):
                return where
    return ""


def strings_of(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from strings_of(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings_of(v)
    elif isinstance(obj, str):
        yield obj


def known_ids(b: Brief) -> set:
    ids = {s["id"] for s in b.data["sources"]} | {h["host"] for h in b.data["hosts"]}
    for name, _p in LISTS.values():
        ids |= {x["id"] for x in b.data[name]}
    return ids | {i["id"] for i in b.data["items"]}


# ------------------------------------------------------------------- init

def cmd_init(args) -> int:
    folder = os.path.abspath(args.brief)
    parent = os.path.dirname(folder)
    if not os.path.isdir(parent):
        raise Environment("the parent folder does not exist: %s" % parent)
    git = inside_git(parent)
    if git:
        raise Refused("%s lies in a git work tree (%s); a brief is never kept in one" % (folder, git))
    real = os.path.realpath(folder)
    if (real + os.sep).startswith(SKILL_ROOT + os.sep):
        raise Refused("a brief is not kept in the skill directory")
    if os.path.lexists(folder):
        if os.path.islink(folder) or not os.path.isdir(folder) or os.listdir(folder):
            raise Refused("%s exists and is not an empty folder" % folder)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}", args.case_id):
        raise Environment("--case-id: letters, digits, dot, dash, underscore; at most 63 characters")
    if not visible(args.stated_by):
        raise Environment("--stated-by is missing")
    if args.not_synced == "no":
        raise Refused("the folder is said to be synced to a cloud service; choose another one")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    os.mkdir(os.path.join(folder, "sources"), 0o700)
    at = now()
    data = {
        "format": FORMAT, "case_id": args.case_id, "language": args.language, "revision": 1,
        "revisions": [{"revision": 1, "at": at, "note": "created"}],
        "storage": {"not_cloud_synced": args.not_synced, "encrypted_disk": args.encrypted,
                    "stated_by": args.stated_by, "stated_at": at},
        "sources": [], "windows": [], "hosts": [], "chain": [], "indicators": [], "claims": [],
        "authorised": [], "items": [], "retired_items": [], "approvals": [], "questions": [], "timeline": [],
        "status": [], "not_covered": [], "superseded": [], "counters": {},
    }
    for t in read_table("tactics.tsv"):
        if t["kept"] == "no":
            data["counters"]["NC"] = data["counters"].get("NC", 0) + 1
            data["not_covered"].append({"id": "NC-%02d" % data["counters"]["NC"], "what": t["name_" + args.language],
                                        "why": t["reason_" + args.language], "origin": "shipped"})
    write_private(os.path.join(folder, "brief.json"),
                  (json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    print("created %s (case %s, revision 1)" % (folder, args.case_id))
    for what, value in (("not cloud-synced", args.not_synced), ("on an encrypted disk", args.encrypted)):
        print("stated by %s: %s: %s" % (args.stated_by, what, value))
    return 0


# ------------------------------------------------------------- add-source

def cmd_add_source(args) -> int:
    b = Brief(args.brief)
    if args.correct or args.withdraw:
        return withdraw_source(b, args) if args.withdraw else correct_source(b, args)
    if args.statement == bool(args.file):
        raise Environment("give a FILE, or --statement with the text on standard input")
    for name in ("title", "supplied_by", "vantage"):
        if not visible(getattr(args, name)):
            raise Environment("--%s is missing" % name.replace("_", "-"))
    if scan_secrets([args.title, args.supplied_by, args.origin or ""]):
        raise Refused("the title, supplier or origin holds credential-shaped text")
    json.dumps([args.title, args.supplied_by, args.origin], ensure_ascii=False).encode("utf-8")
    sid = b.new_id("S")
    rec = {"id": sid, "title": args.title, "supplied_by": args.supplied_by, "vantage": args.vantage,
           "origin": args.origin or "", "registered_at": now()}
    if args.statement:
        if args.vantage != "person" or args.reference:
            raise Environment("--statement goes with --vantage person and without --reference")
        text = sys.stdin.read()
        if not visible(text):
            raise Refused("the statement is empty")
        hits = view.find_credentials(text, prose=True)
        if hits:
            raise Refused("the statement holds credential-shaped text (%s); write that a credential exists and where, "
                          "never its value" % ", ".join(sorted({h[0] for h in hits})))
        rec.update(stored="copied", file=sid + ".data", sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                   size=len(text.encode("utf-8")))
        write_private(os.path.join(b.folder, "sources", rec["file"]), text.encode("utf-8"))
    else:
        if os.path.isdir(args.file):
            raise Refused("that is a folder; register each file of it that you need")
        src = os.path.realpath(args.file)
        name = os.path.basename(src)
        if scan_secrets([name, src if args.reference else ""]):
            raise Refused("the file name holds credential-shaped text; rename the file first")
        with os.fdopen(view.open_regular(src), "rb") as fh:
            size = os.fstat(fh.fileno()).st_size
            sha = view.sha256_file(fh)
            same = [s["id"] for s in b.data["sources"] if s["sha256"] == sha]
            if same:
                raise Refused("already registered as %s" % same[0])
            rec.update(sha256=sha, size=size, name=name)
            if args.reference:
                rec.update(stored="referenced", path=src)
            else:
                rec.update(stored="copied", file=sid + ".data")
                dest = os.path.join(b.folder, "sources", rec["file"])
                fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(dest))
                try:
                    with os.fdopen(fd, "wb") as out:
                        shutil.copyfileobj(fh, out, 1024 * 1024)
                    with open(tmp, "rb") as chk:
                        if view.sha256_file(chk) != sha:
                            raise Refused("the copy differs from the file; it may be changing while it is read")
                    os.replace(tmp, dest)
                finally:
                    if os.path.exists(tmp):
                        os.unlink(tmp)
    b.data["sources"].append(rec)
    b.save()
    print("%s registered: %s, %d bytes, sha256 %s" % (sid, rec["stored"], rec["size"], rec["sha256"]))
    print("read it only with: view.py --brief %s %s" % (args.brief, sid))
    return 0


def withdraw_source(b: Brief, args) -> int:
    """Take a source out: its record is kept as superseded, the copy in the brief folder is deleted."""
    rec = b.source(args.withdraw)
    if rec is None:
        raise Refused("no source %s" % args.withdraw)
    if not visible(args.why):
        raise Environment("--withdraw needs --why")
    if scan_secrets(args.why):
        raise Refused("credential-shaped text in --why")
    used = [w for w, e in statements_of(b.data) if rec["id"] in (e.get("sources") or [])] + references_to(b, rec["id"])
    if used:
        raise Refused("%s is cited by %s; correct those first" % (rec["id"], ", ".join(used)))
    if scan_secrets(rec):
        rec = {"id": rec["id"], "sha256": rec["sha256"], "erased": True}
    supersede(b, "sources", rec, args.why)
    b.data["sources"] = [s for s in b.data["sources"] if s["id"] != args.withdraw]
    b.save()
    copy_path = os.path.join(b.folder, "sources", args.withdraw + ".data")
    if os.path.lexists(copy_path):
        os.unlink(copy_path)
    print("withdrawn: %s; its copy in the brief folder was deleted, the document itself was not touched" % args.withdraw)
    return 0


def correct_source(b: Brief, args) -> int:
    """Correct what was said about a source; the file and its hash stay."""
    rec = b.source(args.correct)
    if rec is None:
        raise Refused("no source %s" % args.correct)
    if args.file or args.statement or args.reference:
        raise Environment("--correct changes the title, the supplier, the origin or the vantage, not the file")
    if not visible(args.why):
        raise Environment("--correct needs --why")
    new = {k: v for k, v in (("title", args.title), ("supplied_by", args.supplied_by), ("origin", args.origin),
                             ("vantage", args.vantage)) if v}
    if not new:
        raise Environment("nothing to correct")
    if is_statement(rec) and new.get("vantage", "person") != "person":
        raise Refused("%s holds the words of a person; its vantage stays person" % rec["id"])
    if scan_secrets([new, args.why]):
        raise Refused("credential-shaped text in the correction")
    supersede(b, "sources", copy.deepcopy(rec), args.why)
    rec.update(new)
    b.save()
    print("%s corrected: %s" % (rec["id"], ", ".join(sorted(new))))
    bad = [w for w, e in statements_of(b.data) if rec["id"] in (e.get("sources") or []) and statement_problem(b, e)]
    if bad:
        print("these no longer fit their level: %s" % ", ".join(bad))
    return 0


# -------------------------------------------------------------------- add

def read_json():
    try:
        obj = json.loads(sys.stdin.read())
        json.dumps(obj, ensure_ascii=False).encode("utf-8")        # half a character pair is no text
        return obj
    except (ValueError, RecursionError) as exc:
        raise Environment("standard input is not usable JSON: %s" % (view.escape(str(exc))[:200] or type(exc).__name__))


def cmd_add(args) -> int:
    if args.type not in ("confirm-authorised", "kb-recorded", "prevention") and args.type not in CHECKS:
        raise Refused("%r is not a typed entry; types: %s, confirm-authorised, kb-recorded, prevention" % (args.type, ", ".join(sorted(CHECKS))))
    if args.erase and not args.withdraw:
        raise Environment("--erase goes with --withdraw")
    if sum(1 for x in (args.replace, args.withdraw, args.erase_old) if x) > 1:
        raise Environment("--replace, --withdraw and --erase-old are three different things; give one")
    if (args.replace or args.withdraw or args.erase_old) and not visible(args.why):
        raise Environment("--replace and --withdraw need --why (so does --erase-old)")
    if args.why and scan_secrets(args.why):
        raise Refused("--why holds credential-shaped text")
    body = None if args.withdraw or args.erase_old else read_json()     # before the lock: nobody waits for a slow writer
    b = Brief(args.brief)
    if args.type == "confirm-authorised":
        return confirm_authorised(b, body)
    if args.type in ("kb-recorded", "prevention"):
        import merge
        if scan_secrets(body):
            raise Refused("credential-shaped text in the entry")
        ident = merge.take_recorded(b, body) if args.type == "kb-recorded" else merge.take_prevention(b, body)
        b.save()
        print("written: %s" % ident)
        return 0
    if args.withdraw or args.erase_old:
        return withdraw(b, args) if args.withdraw else erase_old(b, args)
    entries = body if isinstance(body, list) else [body]
    if not entries:
        raise Refused("nothing to add")
    if args.replace and len(entries) != 1:
        raise Environment("--replace takes one entry")
    done, hidden = [], masked_values(b)
    for n, e in enumerate(entries, 1):
        try:
            if not isinstance(e, dict):
                raise Refused("an entry is a JSON object")
            e = copy.deepcopy(e)
            if "id" in e:
                raise Refused("ids are given by the script")
            CHECKS[args.type](b, e)
            hits = scan_secrets(e)
            if hits:
                raise Refused("credential-shaped text in %s (%s); write that a credential exists and where it is held, "
                              "never its value" % (hits[0][0], hits[0][1]))
            where = repeated_value(list(strings_of(e)), hidden)
            if where:
                raise Refused("the entry repeats a value that is masked in a source (" + where + "); write that a credential exists and "
                              "where it is held, never its value")
            done.append(store(b, args.type, e, args.replace, args.why))
        except Refused as exc:
            raise Refused("entry %d: %s; nothing was written" % (n, exc))
        except (TypeError, ValueError, AttributeError, KeyError, RecursionError):
            raise Refused("entry %d: a field holds a value of the wrong kind; nothing was written" % n)
    b.save()
    print("written: %s" % ", ".join(done))
    for e in entries if args.type == "claim" else []:
        if re.search(r"\band\b|\u0e41\u0e25\u0e30", e.get("what") or ""):        # "and", in Thai as well
            print("note: this claim says \"and\"; if it speaks of two things, enter two claims: %s" % view.escape(e["what"])[:120])
    if args.type in ("claim", "chain", "host", "indicator") and b.data["approvals"]:
        print("the approved item list may be stale: run derive again")
    return 0


def store(b: Brief, kind: str, e: dict, replace, why) -> str:
    if kind == "host":
        old = b.host(e["host"])
        if old is not None and replace != e["host"]:
            raise Refused("host %s exists; correct it with --replace %s --why ..." % (e["host"], e["host"]))
        if old is None and replace:
            raise Refused("no host %s to replace" % replace)
        if old is None:
            b.data["hosts"].append(e)
        else:
            supersede(b, "hosts", old, why)
            b.data["hosts"][b.data["hosts"].index(old)] = e
        return e["host"]
    name, prefix = LISTS[kind]
    if replace:
        old = next((x for x in b.data[name] if x["id"] == replace and x.get("origin") != "shipped"), None)
        if old is None:
            raise Refused("no %s entry %s" % (kind, replace))
        supersede(b, name, old, why)
        e = dict([("id", old["id"])] + list(e.items()))
        b.data[name][b.data[name].index(old)] = e
    else:
        same = [x["id"] for x in b.data[name]
                if {k: v for k, v in x.items() if k not in ("id", "added_at")} ==
                   {k: v for k, v in e.items() if k != "added_at"}]
        if same:
            raise Refused("the same entry exists as %s" % same[0])
        e = dict([("id", b.new_id(prefix))] + list(e.items()))
        b.data[name].append(e)
    return e["id"]


def supersede(b: Brief, name: str, old: dict, why: str) -> None:
    b.data["superseded"].append({"list": name, "entry": old, "why": why, "at": now(), "revision": b.data["revision"]})


def references_to(b: Brief, ident: str) -> list:
    """Ids of entries that name ident (a host label or an entry id)."""
    out = []
    for name in ("chain", "claims", "authorised", "timeline", "questions"):
        for x in b.data[name]:
            vals = [x.get("host"), x.get("from"), x.get("to")] + (x.get("hosts") or []) \
                + (x.get("contradicts") or []) + (x.get("derived_from") or [])
            if ident in vals:
                out.append(x["id"])
    return out


def withdraw(b: Brief, args) -> int:
    name = "hosts" if args.type == "host" else LISTS[args.type][0]
    key = "host" if args.type == "host" else "id"
    old = next((x for x in b.data[name] if x[key] == args.withdraw), None)
    kept = [r for r in b.data["superseded"] if r["list"] == name and r["entry"].get(key) == args.withdraw]
    if old is None and not (args.erase and kept):
        raise Refused("no %s entry %s" % (args.type, args.withdraw))
    if old is not None and old.get("origin") == "shipped":
        raise Refused("%s belongs to every brief" % args.withdraw)
    if old is not None:
        used = references_to(b, args.withdraw)
        if used:
            raise Refused("%s is named by %s; correct those first" % (args.withdraw, ", ".join(used)))
        supersede(b, name, old, args.why)
        kept.append(b.data["superseded"][-1])
        b.data[name].remove(old)
    if args.erase:                      # a value that must not be in the brief at all
        erase(b, name, key, args.withdraw)
    b.save()
    print("withdrawn: %s (%s)" % (args.withdraw, "its text was erased from brief.json; run derive and render" if args.erase
                                  else "kept in the list of superseded entries"))
    return 0


def erase_old(b: Brief, args) -> int:
    name = "hosts" if args.type == "host" else LISTS[args.type][0]
    key = "host" if args.type == "host" else "id"
    if not erase(b, name, key, args.erase_old):
        raise Refused("no earlier text of %s is kept" % args.erase_old)
    b.save()
    print("erased: the earlier texts of %s; run derive and render" % args.erase_old)
    return 0


def erase(b: Brief, name: str, key: str, ident: str) -> int:
    """Blank the superseded texts of an entry, and every item text that the entries of now do not give."""
    kept = [r for r in b.data["superseded"] if r["list"] == name and r["entry"].get(key) == ident]
    for r in kept:
        r["entry"] = {key: ident, "erased": True}
    try:
        current = {(i["key"], i["statement"]) for i in derive(b)[0]}
    except Refused:
        current = set()
    for lst in ("items", "retired_items"):
        for i in b.data[lst] if name != "indicators" else []:
            if (ident in i["derived_from"] or i["host"] == ident) and (i["key"], i["statement"]) not in current:
                i.update(statement="<erased>", key="erased|" + i["id"])
    return len(kept)


def confirm_authorised(b: Brief, e) -> int:
    if not isinstance(e, dict) or set(e) != {"entry", "confirmed_by", "words"}:
        raise Refused("one entry at a time: {\"entry\": \"AU-01\", \"confirmed_by\": ..., \"words\": ...}")
    text_field(e, "confirmed_by", limit=200)
    text_field(e, "words", limit=500)
    if scan_secrets(e):
        raise Refused("credential-shaped text in the confirmation")
    row = next((x for x in b.data["authorised"] if x["id"] == e["entry"]), None)
    if row is None:
        raise Refused("no authorised entry %s" % e["entry"])
    if row["counts"]:
        raise Refused("%s counts already" % row["id"])
    row["confirmed"] = {"by": e["confirmed_by"], "words": e["words"], "at": now()}
    row["counts"] = True
    b.save()
    print("%s confirmed by %s; it counts from now on" % (row["id"], e["confirmed_by"]))
    return 0


# ----------------------------------------------------------------- derive

def step_hosts(step: dict) -> list:
    if "from" in step:
        return [step["from"], step["to"]]
    return list(step.get("hosts") or [])


def off_host_source(b: Brief, e: dict) -> bool:
    return any((b.source(s) or {}).get("vantage") == "off-host" for s in e.get("sources") or [])


def privilege_bounded(b: Brief, host: dict) -> bool:
    """User or none-known holds only where an off-host source bounds the escalation, and no step says otherwise."""
    value = host["adversary_privilege"]["value"]
    if value not in ("user", "none-known"):
        return False
    rows = [c for c in b.data["chain"] if c["tactic"] == "privilege-escalation" and host["host"] in step_hosts(c)]
    known = [c for c in rows if c["state"] == "known"]
    if any(as_admin(c) for c in b.data["chain"] if c["state"] == "known" and host["host"] in step_hosts(c)):
        return False
    if any(c.get("reached") != "user" for c in known) or (known and value == "none-known"):
        return False
    return any(off_host_source(b, c) and c["level"] in (("confirmed", "corroborated-off-host") if c["state"] == "excluded" else
                                                       ("confirmed", "corroborated-off-host", "corroborated-same-host"))
               for c in rows)


def as_admin(step: dict) -> bool:
    """The step used an account that is an administrator by its name."""
    a = step.get("artefact") or {}
    owner = a["id"].split("/")[0] if a.get("kind") == "credential" else a.get("id", "") if a.get("kind") == "account" else ""
    return re.split(r"[\\@]", owner.casefold())[-1 if "\\" in owner else 0] in ("root", "administrator", "admin", "system", "domain admin")


def artefact_key(b: Brief, host: str, a: dict) -> tuple:
    return host, a["kind"], norm(a["kind"], a["id"], os_family(b, host))


def is_access_path(form: str, kind: str, host: str, steps: list) -> bool:
    """The rule: a fix item from a known way into this host, or of kind persistence, account, malware."""
    if form != "fix" or kind == "credential":
        return False
    if kind in ACCESS_KINDS:
        return True
    into = {t["tactic"]: t["into_host"] for t in tactics()}
    return any(into[c["tactic"]] == "yes" or (into[c["tactic"]] == "to" and c.get("to") == host) for c in steps)


STEP_TEXT = {
    "en": "{tactic}: what the intruder used is closed or gone - {kind} {id} ({text})",
    "th": "{tactic}: สิ่งที่ผู้บุกรุกใช้ถูกปิดหรือเอาออกแล้ว — {kind} {id} ({text})"}
CREDENTIAL_TEXT = {
    "en": "{tactic}: the credential the intruder used was changed or revoked - {id} ({text})",
    "th": "{tactic}: รหัสผ่านหรือกุญแจที่ผู้บุกรุกใช้ถูกเปลี่ยนหรือยกเลิกแล้ว — {id} ({text})"}


def derive(b: Brief) -> tuple:
    """(items without ids, notes, use of indicators) - computed from the entries, the same way every time."""
    d, lang, names = b.data, b.data["language"], {t["tactic"]: t for t in tactics()}
    items, notes = [], []

    def item(key, form, kind, host, statement, origin, src, access=False, tactic=None, severity=None):
        items.append({"key": key, "form": form, "kind": kind, "host": host, "tactic": tactic, "statement": statement,
                      "origin": origin, "derived_from": src, "depends_on": [], "access_path": access,
                      "severity_inputs": severity or {}})

    for h in d["hosts"]:
        host = h["host"]
        groups = {}                                    # artefact -> its claims and steps, in order
        for c in d["claims"]:
            if c["host"] == host and "artefact" in c:
                groups.setdefault(artefact_key(b, host, c["artefact"]), ([], []))[0].append(c)
        for c in d["chain"]:
            if c["state"] == "known" and "artefact" in c and host in step_hosts(c):
                groups.setdefault(artefact_key(b, host, c["artefact"]), ([], []))[1].append(c)
        for key, (claims, steps) in groups.items():
            kinds = sorted({x["kind"] for x in claims + steps})
            if len(kinds) > 1:
                raise Refused("%s name the same artefact on %s but different kinds (%s); correct one of them"
                              % (", ".join(x["id"] for x in claims + steps), host, ", ".join(kinds)))
            if claims:
                text = " / ".join(dict.fromkeys(c["what"] for c in claims))
            else:
                s = steps[0]
                form = CREDENTIAL_TEXT if s["artefact"]["kind"] == "credential" else STEP_TEXT
                text = form[lang].format(tactic=names[s["tactic"]]["name_" + lang], kind=s["artefact"]["kind"],
                                         id=s["artefact"]["id"], text=s["statement"])
            shown = [s for s in steps if s["level"] != "reported"]
            used = "%s (%s)" % ("evidenced" if shown else "reported", ", ".join("%s, %s" % (s["id"], s["level"])
                                                                                for s in shown or steps)) if steps else "assumed"
            item("fix|%s|%s|%s" % key + "|" + kinds[0], "fix", kinds[0], host, text, "claim" if claims else "chain",
                 [x["id"] for x in claims + steps], is_access_path("fix", kinds[0], host, steps),
                 steps[0]["tactic"] if steps else None, {"used-in-incident": used})
        for c in d["claims"]:
            if c["host"] == host and c.get("universal"):
                item("universal|%s|%s" % (host, c["id"]), "sweep", c["kind"], host, c["what"], "claim", [c["id"]])
        for t in names.values():
            rows = [c for c in d["chain"] if c["tactic"] == t["tactic"] and host in step_hosts(c)]
            known = [c for c in rows if c["state"] == "known"]
            excluded = [c for c in rows if c["state"] == "excluded"]
            if known and excluded:
                raise Refused("%s says that %s was used on %s and %s that it was ruled out; record the contradiction "
                              "and let the user settle it" % (known[0]["id"], t["tactic"], host, excluded[0]["id"]))
            item("sweep|%s|%s" % (host, t["tactic"]), "sweep", t["item_kind"], host,
                 t["sweep_" + lang], "chain", [c["id"] for c in rows], tactic=t["tactic"])
            if not excluded and not any("artefact" in c for c in known):
                item("question|%s|%s" % (host, t["tactic"]), "question", t["item_kind"], host,
                     t["question_" + lang], "chain", [c["id"] for c in known], tactic=t["tactic"])
        for p in read_table("preconditions.tsv"):
            if p["scope"] != "host":
                continue
            stores = [s["store"] for s in h["credential_stores"]] if p["when"] == "per-store" else [None]
            if p["when"] != "always" and privilege_bounded(b, h):
                continue
            for s in stores:
                item("pre|%s|%s|%s" % (host, p["id"], s or ""), p["form"], p["kind"], host,
                     p["statement_" + lang].replace("{store}", s or ""), "precondition", [p["id"]])
    for p in read_table("preconditions.tsv"):
        if p["scope"] == "incident":
            item("pre||%s|" % p["id"], p["form"], p["kind"], None, p["statement_" + lang], "precondition",
                 [p["id"]] + [w["id"] for w in d["windows"]])

    # indicators: linked to the items whose artefact they identify, or hunt-only
    kinds, use = artefact_kinds(), {}
    strong = ("confirmed", "corroborated-off-host", "corroborated-same-host")
    named = {}                                     # (host, artefact kind, identifier) -> its fix item
    for i in items:
        if i["key"].startswith("fix|"):
            named[tuple(i["key"].split("|", 3)[1:3]) + (i["key"].split("|", 3)[3].rsplit("|", 1)[0],)] = i
    for ind in d["indicators"]:
        linked = []
        for (host, kind, ident), i in named.items():
            if "artefact" in ind:
                hit = artefact_key(b, host, ind["artefact"]) == (host, kind, ident)
            else:
                hit = ind["type"] in kinds[kind]["match"].split(",") and \
                    same_thing(ind["type"], norm(kind, ind["value"], os_family(b, host)), ident)
            if hit:
                linked.append(i)
        for i in linked:
            i["derived_from"].append(ind["id"])
        if linked:
            use[ind["id"]] = [i["key"] for i in linked]
        elif ind.get("level") in strong:
            use[ind["id"]] = "hunt-only"
    # Items that an audit found and the user took over with a merge stand behind the derived ones.
    keys = {i["key"] for i in items}
    items += [dict(i, derived_from=list(i["derived_from"])) for i in d.get("merged_items", []) if i["key"] not in keys]
    for a in d["authorised"]:
        if used_by_intruder(b, a):
            notes.append("%s lists %s as authorised, and the intruder used it: %s" % (a["id"], a["value"], ", ".join(used_by_intruder(b, a))))
    for c in d["chain"]:
        if c["state"] == "known" and "artefact" not in c:
            notes.append("%s names no artefact: %s stays a question on %s" % (c["id"], c["tactic"], ", ".join(step_hosts(c))))
    return items, notes, use


def same_thing(kind: str, value: str, ident: str) -> bool:
    """An indicator value names the artefact: a file name its path, a port number tcp/8443, else both are equal."""
    if kind == "file_name":
        return re.split(r"[/\\]", ident)[-1] == value
    if kind == "port":
        return same_port(value, ident)
    return ident == value


def same_port(one: str, two: str) -> bool:
    """8443, tcp/8443 and 8443/tcp are one port; tcp and udp are two."""
    split = lambda t: (re.findall(r"[0-9]+", t)[-1:], re.findall(r"tcp|udp|sctp", t.casefold())[:1])      # noqa: E731
    (n1, p1), (n2, p2) = split(one), split(two)
    return bool(n1) and n1 == n2 and (p1 == p2 or not p1 or not p2)


def same_account(one: str, two: str) -> bool:
    """svc-app, DOM\\svc-app and svc-app@dom are one account unless two domains differ."""
    def split(t):
        if "\\" in t:
            return t.split("\\", 1)[1], t.split("\\", 1)[0]
        return (t.split("@", 1) + [""])[:2]
    (n1, d1), (n2, d2) = split(one), split(two)
    return n1 == n2 and (d1 == d2 or not d1 or not d2)


SAME_MATTER = {                      # authorised kind -> artefact kinds, indicator types, comparison
    "account": (("account", "credential"), ("account",), same_account),
    "key": (("ssh-key",), ("string",), lambda x, y: x == y),
    "listener": (("listener",), ("port",), same_port),
    "task": (("job", "unit", "autorun"), ("task", "service"), lambda x, y: x == y),
}


def used_by_intruder(b: Brief, entry: dict) -> list:
    """Chain steps and indicators that speak of the same account, key, listener or task on that host."""
    fam = os_family(b, entry["host"])
    kinds, types, same = SAME_MATTER[entry["kind"]]
    norm_as = {"account": "account", "key": "ssh-key", "listener": "listener", "task": "job"}[entry["kind"]]
    val = norm(norm_as, entry["value"], fam)
    out = []
    for c in b.data["chain"]:
        a = c.get("artefact") or {}
        if c["state"] == "known" and a.get("kind") in kinds and entry["host"] in step_hosts(c):
            ident = a["id"].split("/")[0] if a["kind"] == "credential" else a["id"]
            if same(norm(norm_as, ident, fam), val):
                out.append(c["id"])
    return out + [i["id"] for i in b.data["indicators"] if i["type"] in types and same(norm(norm_as, i["value"], fam), val)]


def with_ids(b: Brief, items: list) -> tuple:
    """Items with ids: an item that exists keeps its id, a new one takes the next free number."""
    have = {i["key"]: i["id"] for i in b.data["items"]}
    have.update({r["key"]: r["id"] for r in b.data["retired_items"] if r["key"] not in have})
    fold = lambda k: k.casefold().replace("/", "\\")            # noqa: E731
    want = {i["key"] for i in items}                # an item whose key changed in letter case only keeps its id
    folded = {fold(i["key"]): i["id"] for i in b.data["items"] if i["key"] not in want and os_family(b, i["host"]) == "windows"}
    n, out = b.data["counters"].get("T", 0), []
    for i in items:
        ident = have.get(i["key"]) or folded.pop(fold(i["key"]), None)
        if ident is None:
            n += 1
            ident = "T-%03d" % n
        out.append(dict([("id", ident)] + list(i.items())))
    return out, n


def resolved_use(items: list, use: dict) -> dict:
    ids = {i["key"]: i["id"] for i in items}
    return {k: v if v == "hunt-only" else [ids[x] for x in v] for k, v in use.items()}


def cmd_derive(args) -> int:
    b = Brief(args.brief)
    if not b.data["hosts"]:
        raise Refused("the brief names no host yet")
    raw, notes, use = derive(b)
    items, counter = with_ids(b, raw)
    digest, entries = items_hash(items), entries_hash(b.data)
    proposal = "P-" + hashlib.sha256((digest + entries).encode("ascii")).hexdigest()[:12]
    old = {i["id"]: i for i in b.data["items"]}
    new = {i["id"]: i for i in items}
    if args.accept is None:
        return print_proposal(b, items, old, new, notes, use, proposal)
    if args.accept != proposal:
        raise Refused("the proposal is now %s, not %s: an entry changed since it was shown; show it to the user again"
                      % (proposal, args.accept))
    for name in ("approved_by", "words"):
        if not visible(getattr(args, name)):
            raise Environment("--accept needs --approved-by and --words: who accepted the list, in their own words")
    if scan_secrets([args.approved_by, args.words, args.note or ""]):
        raise Refused("credential-shaped text in the approval")
    last = b.data["approvals"][-1] if b.data["approvals"] else {}
    if last.get("items_sha256") == digest and last.get("entries_sha256") == entries and b.data["items"] == items \
            and last["revision"] == b.data["revision"]:
        raise Refused("this list is approved already (revision %d)" % last["revision"])
    if last.get("revision") == b.data["revision"]:       # one approved list per revision; a merge has opened a new one already
        if not visible(args.note):
            raise Environment("revision %d has an approved list; the new revision needs --note: what changed"
                              % b.data["revision"])
        b.data["revision"] += 1
        b.data["revisions"].append({"revision": b.data["revision"], "at": now(), "note": args.note})
    for i in b.data["items"]:
        if i["id"] not in new:
            b.data["retired_items"].append(dict(i, retired_in=b.data["revision"]))
    b.data["retired_items"] = [r for r in b.data["retired_items"] if r["id"] not in new]
    b.data["items"], b.data["counters"]["T"] = items, counter
    links = resolved_use(items, use)
    for ind in b.data["indicators"]:
        ind["use"] = links.get(ind["id"], [])
    b.data["approvals"].append({"revision": b.data["revision"], "items_sha256": digest, "entries_sha256": entries,
                                "count": len(items),
                                "approved_by": args.approved_by, "words": args.words, "at": now()})
    b.save()
    print("item list written: %d items, revision %d, approved by %s" % (len(items), b.data["revision"], args.approved_by))
    return 0


def print_proposal(b, items, old, new, notes, use, proposal) -> int:
    esc, L = view.escape, labels(b.data["language"])
    forms = {f: sum(1 for i in items if i["form"] == f) for f in ("fix", "sweep", "question")}
    print("PROPOSAL %s - nothing is written until the user accepts it" % proposal)
    print("%d items for %d host(s): %d fix, %d sweep, %d question. A sweep can never be reported as closed."
          % (len(items), len(b.data["hosts"]), forms["fix"], forms["sweep"], forms["question"]))
    added, gone = [i for i in new if i not in old], [i for i in old if i not in new]
    changed = [i for i in new if i in old and new[i] != old[i]]
    if old:
        print("against the list of now: %d added, %d changed, %d dropped" % (len(added), len(changed), len(gone)))
        if not (added or changed or gone):
            print("the list is the same; what it rests on changed, so it needs a new acceptance")
    current = object()
    for i in items:
        if i["host"] != current:
            current = i["host"]
            print("\n== %s" % (esc(current) if current else L["incident"]))
        flag = "+" if old and i["id"] in added else "~" if i["id"] in changed else " "
        print("%s %s [%s] %s%s  <- %s" % (flag, i["id"], L["form." + i["form"]], esc(i["statement"]),
                                          "  [%s]" % L["way_in"] if i["access_path"] else "", origin_text(i, L)))
        if i["id"] in changed:
            for k in sorted(i):
                if old[i["id"]].get(k) != i[k] and k != "key":
                    print("      %s, %s: %s" % (L["was"], k, esc(json.dumps(old[i["id"]].get(k), ensure_ascii=False))))
    for ident in gone:
        print("- %s dropped: %s" % (ident, esc(old[ident]["statement"])))
    hunt = [k for k, v in use.items() if v == "hunt-only"]
    if hunt:
        print("\n%s: %s" % (L["hunt_only"], ", ".join(hunt)))
    for n in notes:
        print("note: " + esc(n))
    print("\nto record the user's acceptance: derive --accept %s --approved-by NAME --words \"...\"%s"
          % (proposal, " --note \"what changed\"" if b.data["approvals"] else ""))
    return 0


def origin_text(i: dict, L: dict) -> str:
    """What an item was derived from, for a person: entry ids, or that it is one every host needs."""
    ids = [x for x in i["derived_from"] if not x.startswith("P-")]
    if i["origin"] == "precondition":
        return ", ".join([L["precondition"]] + ids)
    return ", ".join(ids) or L["not_established"]


# --------------------------------------------------------------- validate

def statements_of(d: dict):
    """(where, entry) of everything that is a statement."""
    for name in ("windows", "chain", "indicators", "claims", "authorised", "timeline"):
        for x in d[name]:
            yield x["id"], x
    for q in d["questions"]:
        if q["state"] == "answered":
            yield q["id"], q
    for h in d["hosts"]:
        yield "host " + h["host"], h
        if h["adversary_privilege"]["value"] != "unknown":
            yield "host %s, adversary privilege" % h["host"], h["adversary_privilege"]
        if h.get("eviction_claim"):
            yield "host %s, claimed eviction" % h["host"], h["eviction_claim"]
        for s in h["credential_stores"]:
            yield "host %s, credential store" % h["host"], s


def validate(b: Brief) -> list:
    """[(rule, where, text)] - one per failure."""
    out = []
    fail = lambda rule, where, text: out.append((rule, where, text))          # noqa: E731
    try:
        validate_entries(b, fail)
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        fail("malformed", "brief.json", "brief.json lacks a field or holds one of the wrong shape (%s: %s); it was not written by "
             "this script" % (type(exc).__name__, exc))
    return out


def validate_entries(b: Brief, fail) -> None:
    d = b.data
    labels = {h["host"] for h in d["hosts"]}
    for where, e in statements_of(d):
        problem = statement_problem(b, e)
        if not problem and any(b.source(s) is None for s in e.get("sources") or []):
            problem = "names a source that is not registered"
        if problem:
            fail("level-or-source", where, problem)
    for s in d["sources"]:
        try:
            path, sha = view.brief_source(b.folder, s["id"])
            with os.fdopen(view.open_regular(path), "rb") as fh:
                if view.sha256_file(fh) != sha:
                    fail("source-changed", s["id"], "is no longer the registered file")
        except view.Refused as exc:
            fail("source-changed", s["id"], str(exc))
    bad_host = False
    for c in d["chain"]:
        for h in step_hosts(c):
            if h not in labels:
                bad_host = True
                fail("host-not-listed", c["id"], "names host %s, which is not in the brief" % h)
    for name in ("claims", "authorised", "timeline"):
        for x in d[name]:
            if x["host"] not in labels:
                bad_host = True
                fail("host-not-listed", x["id"], "names host %s, which is not in the brief" % x["host"])
    for h in d["hosts"]:
        if h["adversary_privilege"]["value"] in ("user", "none-known") and not privilege_bounded(b, h):
            fail("privilege-not-bounded", h["host"], "'%s' needs a chain row of privilege-escalation with an off-host source that bounds it, and no step that says more; "
                 "until then it counts as unknown" % h["adversary_privilege"]["value"])
    for a in d["authorised"]:
        spoken = a["basis"]["type"] == "statement" and all(is_statement(b.source(x)) for x in a.get("sources") or [])
        if a.get("counts") and not a.get("confirmed") and not spoken:
            fail("authorised-not-confirmed", a["id"], "comes from a document and counts without the user's confirmation")
    merged = {m["findings"] for m in d.get("merges") or []}
    for t in d["timeline"]:
        if t.get("origin") != "typed" and t.get("findings") not in merged:
            fail("computed-without-check", t["id"], "a merged row with no merged findings behind it")
    for h in d["hosts"]:
        if h.get("eviction") and not h["eviction"].get("findings_check_id"):
            fail("computed-without-check", h["host"], "eviction fields with no findings check id")
    for s in d.get("status") or []:
        if not s.get("findings_check_id") or s.get("findings") not in merged:
            fail("computed-without-check", str(s.get("item")), "a status row with no findings check id")
    passed = {p["draft"] for p in d.get("staged_passes") or []}
    for k in d.get("kb-recorded") or []:
        if k.get("draft") not in passed:
            fail("computed-without-check", str(k.get("id")), "a record in a project with no pass of validate --staged behind it")
    for where, name in scan_secrets({k: v for k, v in d.items() if k not in ("counters",)}):
        fail("credential-shaped", where, "holds text shaped like a credential (%s)" % name)
    if not d["items"] and not d["approvals"]:
        fail("no-item-list", "items", "no item list yet: run derive and let the user accept it")
    elif not bad_host:
        validate_items(b, fail)


def validate_items(b: Brief, fail) -> None:
    d, items = b.data, b.data["items"]
    fixes = [i for i in items if i["form"] == "fix"]
    sweeps = [i for i in items if i["form"] == "sweep"]
    questions = [i for i in items if i["form"] == "question"]
    from_id = lambda rows, ident, host=None: any(                # noqa: E731
        ident in i["derived_from"] and (host is None or i["host"] == host) for i in rows)
    for c in d["claims"]:
        if c.get("universal"):
            if not from_id(sweeps, c["id"]):
                fail("universal-claim-no-sweep", c["id"], "a universal claim with no sweep item")
        elif not from_id(fixes, c["id"]):
            fail("claim-no-fix", c["id"], "names an artefact and has no fix item")
    for c in d["chain"]:
        if c["state"] == "known" and "artefact" in c:
            for h in step_hosts(c):
                if not from_id(fixes, c["id"], h):
                    fail("step-no-fix", c["id"], "has a known artefact and no fix item on %s" % h)
    for h in d["hosts"]:
        host = h["host"]
        for t in tactics():
            if not any(i["host"] == host and i.get("tactic") == t["tactic"] for i in sweeps):
                fail("tactic-no-sweep", host, "no sweep for %s" % t["tactic"])
            rows = [c for c in d["chain"] if c["tactic"] == t["tactic"] and host in step_hosts(c)]
            settled = any(c["state"] == "excluded" or "artefact" in c for c in rows)
            if not settled and not any(i["host"] == host and i.get("tactic") == t["tactic"] for i in questions):
                fail("tactic-no-question", host, "%s is not established and has no question" % t["tactic"])
        for kind, rule in (("logging", "no-logging-item"), ("backup", "no-backup-item")):
            if not any(i["host"] == host and i["kind"] == kind and i["origin"] == "precondition" for i in items):
                fail(rule, host, "has no %s item" % kind)
        if not privilege_bounded(b, h) and not from_id(items, "P-CREDINV", host):
            fail("no-credential-inventory", host, "administrator rights of the intruder are not excluded and there is no "
                 "credential inventory item")
    if not from_id(items, "P-WINDOW"):
        fail("no-window-start", "items", "no item asks for evidence of the start of the incident window")
    for ind in d["indicators"]:
        if ind.get("level") in ("confirmed", "corroborated-off-host", "corroborated-same-host") \
                and not from_id(items, ind["id"]) and ind.get("use") != "hunt-only":
            fail("indicator-unused", ind["id"], "is used by no item and is not marked hunt-only; run derive again")
    chain = {c["id"]: c for c in d["chain"]}
    for i in items:
        if i["kind"] == "credential" and i["access_path"]:
            fail("credential-is-access-path", i["id"], "a credential item marked as a way in")
        elif i["access_path"] != is_access_path(i["form"], i["kind"], i["host"],
                                                [chain[x] for x in i["derived_from"] if x in chain]):
            fail("access-path-mark", i["id"], "the mark 'way in' differs from what the rule gives")
    try:
        now_items, _n = with_ids(b, derive(b)[0])
        if now_items != items:
            fail("items-differ", "items", "the item list differs from what derive computes now; run derive and let the user accept it")
    except Refused as exc:
        fail("items-differ", "items", str(exc))
    last = d["approvals"][-1] if d["approvals"] else {}
    if last.get("items_sha256") != items_hash(items):
        fail("not-approved", "items", "the item list carries no approval of the user")
    elif last.get("entries_sha256") != entries_hash(d):
        fail("approval-stale", "items", "a claim, a chain step, a host or an indicator changed after the user accepted the "
             "list; run derive and ask again")


def cmd_validate(args) -> int:
    if args.staged:
        import merge
        return merge.cmd_staged(args)
    failures = validate(Brief(args.brief, read_only=True))
    for rule, where, text in failures:
        print("FAIL %s: %s: %s" % (rule, view.escape(where), view.escape(text)))
    print("%d failure(s)" % len(failures) if failures else
          "no failure found by the rules of release %s; this says nothing about any host" % RELEASE)
    return 1 if failures else 0


def cmd_merge(args) -> int:
    import merge
    return merge.cmd_merge(args)


def cmd_kb_draft(args) -> int:
    import merge
    return merge.cmd_draft(args)


# ----------------------------------------------------------------- render

def labels(lang: str) -> dict:
    return {r["key"]: r[lang] for r in read_table("labels.tsv")}


def defang(s: str) -> str:
    """No text of a brief becomes a live link in a viewer."""
    s = re.sub(r"(?i)h(tt)(ps?:)", r"hxx\2", s)
    return re.sub(r"(?i)(www)\.", r"\1[.]", s).replace("@", "[at]")


def md(text) -> str:
    """Text for a table cell or a paragraph: visible controls, no markup, no live link."""
    s = defang(view.mask(view.escape("" if text is None else str(text)), prose=True)[0])
    return re.sub(r"([\\`*_\[\]<>|#~])", r"\\\1", s.replace("&", "&amp;"))


def code(text) -> str:
    s = defang(view.mask(view.escape("" if text is None else str(text)), prose=True)[0])
    return "`%s`" % s.replace("`", "<U+0060>").replace("|", "<U+007C>")


def cmd_render(args) -> int:
    b = Brief(args.brief)
    failures = validate(b)
    text = render(b, failures)
    write_private(os.path.join(b.folder, "brief.md"), text.encode("utf-8"))
    print("written: %s (%d failure(s) printed at the top)" % (os.path.join(b.folder, "brief.md"), len(failures)))
    return 0


def render(b: Brief, failures: list) -> str:
    d, L, out = b.data, labels(b.data["language"]), []
    lang = d["language"]
    say = out.append

    def basis(e) -> str:
        parts = ["%s [%s]" % (L["level." + e["level"]], e["level"])]
        if e.get("sources"):
            parts.append(", ".join(e["sources"]))
        if e.get("said_by"):
            parts.append("%s %s" % (L["said_by"], md(e["said_by"])))
        return "; ".join(parts)

    def table(head, rows, empty="none"):
        if not rows:
            say(L[empty])
        else:
            say("| " + " | ".join(L[h] for h in head) + " |")
            say("|" + "---|" * len(head))
            for r in rows:
                say("| " + " | ".join(r) + " |")
        say("")

    def section(key):
        section.n += 1
        say("## %d. %s" % (section.n, L[key]))
        say("")
    section.n = 0

    def artefact(e) -> str:
        return "%s %s" % (e["artefact"]["kind"], code(e["artefact"]["id"])) if "artefact" in e else "-"

    say("# %s %s" % (L["title"], code(d["case_id"])))
    say("")
    if failures:
        say("**%s: %d**" % (L["failures"], len(failures)))
        say("")
        for rule, where, text in failures:
            say("- %s: %s (%s)" % (code(where), md(L["rule." + rule]), code(rule) if lang == "th" else md(text)))
        say("")

    say("## " + L["h.summary"])
    say("")
    starts, ends = [w["from"] for w in d["windows"] if w["from"]], [w["to"] for w in d["windows"] if w["to"]]
    say("- " + (L["sum.window"].format(**{"from": min(starts) + ("" if len(starts) == len(d["windows"]) else " ?"), "to": max(ends) if len(ends) == len(d["windows"]) else "?"}) if starts else L["sum.no_window"]))
    count = [(x, sum(1 for h in d["hosts"] if h["status"] == x)) for x in HOST_STATUS]
    say("- " + L["sum.hosts"].format(n=len(d["hosts"]), parts=", ".join("%s %d" % (L["host." + x], n) for x, n in count if n) or "-"))
    say("- " + L["sum.claims"].format(n=len(d["claims"])))
    waiting = [q for q in d["questions"] if q["state"] != "answered"]
    say("- " + L["sum.open"].format(c=sum(1 for q in waiting if q.get("contradicts")), q=sum(1 for q in waiting if not q.get("contradicts"))))
    say("- " + L["sum.items"].format(n=len(d["items"]), f=sum(1 for i in d["items"] if i["form"] == "fix")))
    say("- **%s**" % L["sum.limit"])
    say("")
    last = d["approvals"][-1] if d["approvals"] else None
    fits = last and last["items_sha256"] == items_hash(d["items"]) and last.get("entries_sha256") == entries_hash(d)
    say("%s %d · %s · %s" % (L["revision"], d["revision"],
                             "%s: %s, %s, \"%s\"" % (L["approval"], md(last["approved_by"]), last["at"], md(last["words"]))
                             if fits else L["not_approved"], L["generated"]))
    say("")

    section("h.window")
    table(("c.id", "c.from", "c.to", "c.what", "c.basis"),
          [[w["id"], w["from"] or "?", w["to"] or "?", md(w["what"]), basis(w)] for w in d["windows"]])

    section("h.hosts")
    rows = []
    for h in d["hosts"]:
        p, c = h["adversary_privilege"], h.get("eviction_claim")
        bounded = privilege_bounded(b, h)
        rights = L["admin_not_excluded"] if p["value"] in ("unknown",) or (p["value"] != "admin" and not bounded) else ""
        if p["value"] != "unknown":
            rights = "; ".join(x for x in ("%s (%s)" % (p["value"], basis(p)), rights) if x)
        rows.append([code(h["host"]), md(h["role"]), md(h["os"]),
                     "<br>".join(code(a["address"]) + (" %s–%s" % (md(a.get("from")), md(a.get("to")))
                                                       if a.get("from") or a.get("to") else "") for a in h["addresses"]) or "-",
                     L["host." + h["status"]], rights,
                     "%s, %s (%s)" % (c["claimed_at"], md(c["claimed_by"]), L["claim_only"]) if c else "-", basis(h)])
    table(("c.host", "c.role", "c.os", "c.address", "c.status", "c.privilege", "c.eviction", "c.basis"), rows)

    for h in d["hosts"]:
        facts = [("h.identity", "%s %s (%s)" % (md(i["kind"]), code(i["value"]), md(i["grade"]))) for i in h["identity"]]
        facts += [("h.stores", "%s — %s" % (code(x["store"]), basis(x))) for x in h["credential_stores"]]
        for key, text in facts:
            say("- %s, %s: %s" % (code(h["host"]), L[key], text))
    say("")

    section("h.chain")
    for h in d["hosts"]:
        say("### " + code(h["host"]))
        say("")
        rows, rest = [], []
        for t in tactics():
            steps = [c for c in d["chain"] if c["tactic"] == t["tactic"] and h["host"] in step_hosts(c)]
            if not steps:
                rest.append(t["name_" + lang])
            for c in steps:
                route = " (%s → %s)" % (md(c["from"]), md(c["to"])) if "from" in c else ""
                rows.append([md(t["name_" + lang]), L["state." + c["state"]], md(c["statement"]) + route
                             + (" (%s)" % md(c["technique"]["id"]) if "technique" in c else "")
                             + (" (%s: %s)" % (L["reached"], c["reached"]) if "reached" in c else ""), artefact(c),
                             "%s: %s" % (c["id"], basis(c))])
        if rows:
            table(("c.tactic", "c.state", "c.what", "c.artefact", "c.basis"), rows)
        if rest:
            say("%s: %s" % (L["rest_not_established"], ", ".join(md(x) for x in rest)))
            say("")

    section("h.claims")
    say(L["claims_note"])
    say("")
    table(("c.id", "c.host", "c.what", "c.artefact", "c.by", "c.when", "c.basis"),
          [[c["id"], code(c["host"]), md(c["what"]), artefact(c) if "artefact" in c else L["universal"],
            md(c["by"]), c["when"] or "?", basis(c)] for c in d["claims"]])

    section("h.questions")
    order = {"open": 0, "unknown": 1, "answered": 2}
    table(("c.id", "c.question", "c.who", "c.state", "c.answer"),
          [[q["id"], md(q["question"]) + (" (%s %s)" % (L["contradiction"], ", ".join(md(x) for x in q["contradicts"]))
                                          if q.get("contradicts") else ""),
            md(q["who_can_answer"]), L["q." + q["state"]], "%s (%s)" % (md(q["answer"]), basis(q)) if q["state"] == "answered" else "-"]
           for q in sorted(d["questions"], key=lambda q: order[q["state"]])])

    section("h.items")
    say(L["items_note"])
    say("")
    if not d["items"]:
        say(L["no_items"])
        say("")
    for host in [h["host"] for h in d["hosts"]] + [None]:
        rows = [[i["id"], L["form." + i["form"]], L["kind." + i["kind"]], md(i["statement"]), L["yes"] if i["access_path"] else "",
                 md(origin_text(i, L))] for i in d["items"] if i["host"] == host]
        if rows:
            say("### " + (code(host) if host else L["incident"]))
            say("")
            table(("c.id", "c.form", "c.kind", "c.what", "c.way_in", "c.from_entries"), rows)

    section("h.indicators")
    table(("c.id", "c.type", "c.value", "c.context", "c.use", "c.basis"),
          [[i["id"], i["type"], code(i["value"]), md(i["context"]) + (" — " + code(i["evidence"]) if i.get("evidence") else ""),
            L["hunt_only"] if i.get("use") == "hunt-only" else ", ".join(i.get("use") or []) or "-", basis(i)] for i in d["indicators"]])

    section("h.authorised")
    rows = []
    for a in d["authorised"]:
        used = used_by_intruder(b, a)
        rows.append([a["id"], code(a["host"]), a["kind"], code(a["value"]),
                     (L["yes"] if a["counts"] else L["not_confirmed"]) + (" — %s: %s" % (L["used_by_intruder"], ", ".join(used)) if used else ""),
                     "%s; %s" % (basis(a), md(a["basis"]["reference"]))])
    table(("c.id", "c.host", "c.kind", "c.value", "c.counts", "c.basis"), rows)

    section("h.timeline")
    say(L["timeline_note"])
    say("")
    table(("c.id", "c.time", "c.time_basis", "c.host", "c.what", "c.clock", "c.basis"),
          [[t["id"], md(t["time"]), L["basis." + t["time_basis"]], code(t["host"]),
            md(t["event"]) + (" — " + L["order_not_established"] if t.get("order") else "") + (" — " + code(t["citation"]) if t.get("citation") else ""), md(t.get("clock_note") or "-"), basis(t)]
           for t in d["timeline"]])

    if d.get("status"):
        import merge
        section("h.status")
        rows = []
        for r in d["status"]:
            gone = merge.expired(r)
            rows.append([code(r["host"]), r["item"], "%s (%s)" % (L["result." + r["result"]], r["result"] + (": " + r["reasons"][0] if r["reasons"] else "")) + (" — **%s %s**" % (L["expired"], gone) if gone else ""),
                         (r["as_of"] or "-")[:10], r["retest_by"] or "-", ", ".join(r["qualifiers"]) or "-"])
        table(("c.host", "c.id", "c.result", "c.as_of", "c.retest", "c.qualifiers"), rows)
        for m in d["merges"]:
            if not m["final"]:
                say("- %s: **%s** (%s)" % (code(m["host"]), L["not_final"], md(m["insisted_by"] or "-")))
        for h in d["hosts"]:
            e = h.get("eviction")
            if e and e.get("evidenced_at"):
                say("- %s: %s" % (code(h["host"]), (L["shut_outside"] if e["basis"] == "independent" else L["shut_host"]).format(time=e["evidenced_at"])))
        recorded = d.get("kb-recorded") or []
        if recorded and any(m["revision"] > recorded[-1]["revision"] for m in d["merges"]):
            say("- " + L["record_older"].format(n=recorded[-1]["draft"]))
        say("")

    section("h.not_covered")
    for n in d["not_covered"]:
        say("- %s: %s" % (md(n["what"]), md(n["why"])))
    say("")

    section("h.sources")
    table(("c.id", "c.title", "c.supplied", "c.vantage", "c.registered", "c.sha"),
          [[s["id"], md(s["title"]), md(s["supplied_by"]), L["vantage." + s["vantage"]], s["registered_at"], "`%s`" % s["sha256"]]
           for s in d["sources"]])
    st = d["storage"]
    say("%s: %s = %s, %s = %s (%s %s)" % (L["storage"], L["not_synced"], st["not_cloud_synced"], L["encrypted"], st["encrypted_disk"],
                                          L["said_by"], md(st["stated_by"])))
    say("")
    if d["superseded"]:
        section("h.superseded")
        for s in d["superseded"]:
            say("- %s, %s: %s" % (md(s["entry"].get("id") or s["entry"].get("host")), s["at"], md(s["why"])))
        say("")
    return "\n".join(out)


# ------------------------------------------------------------------- main

def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="brief.py", description="Keep one incident brief. The only writer of brief.json.")
    ap.add_argument("--version", action="version", version=RELEASE)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    def command(name, func, text):
        p = sub.add_parser(name, help=text, description=text)
        p.add_argument("--brief", metavar="DIR", required=True, help="the brief folder")
        p.set_defaults(func=func)
        return p

    p = command("init", cmd_init, "create a brief folder outside any git work tree")
    p.add_argument("--case-id", required=True)
    p.add_argument("--language", choices=("th", "en"), default="th", help="language of the items and of brief.md")
    p.add_argument("--not-synced", choices=("yes", "no", "unknown"), required=True,
                   help="the user's answer: the folder is not synced to a cloud service")
    p.add_argument("--encrypted", choices=("yes", "no", "unknown"), required=True,
                   help="the user's answer: the folder is on an encrypted disk")
    p.add_argument("--stated-by", required=True, metavar="NAME", help="who gave the two answers")
    p = command("add-source", cmd_add_source, "register one input document, or a person's statement from standard input")
    p.add_argument("file", nargs="?", metavar="FILE")
    p.add_argument("--statement", action="store_true", help="read the words of a person from standard input")
    p.add_argument("--reference", action="store_true", help="keep path and hash only, do not copy")
    p.add_argument("--correct", metavar="ID", help="correct the title, supplier, origin or vantage of a source")
    p.add_argument("--withdraw", metavar="ID", help="take a source out that no entry cites; its copy is deleted")
    p.add_argument("--why", metavar="TEXT", help="why it is corrected or withdrawn")
    p.add_argument("--title")
    p.add_argument("--supplied-by", metavar="NAME")
    p.add_argument("--vantage", choices=VANTAGES,
                   help="where the content was produced: on an attacked host, off it, by a person, or unknown")
    p.add_argument("--origin", help="where it came from: a system, a ticket, a path")
    p = command("add", cmd_add, "write typed entries, given as JSON on standard input")
    p.add_argument("type", metavar="TYPE", help=", ".join(sorted(CHECKS)) + ", confirm-authorised")
    p.add_argument("--replace", metavar="ID", help="correct an entry; the old text is kept")
    p.add_argument("--withdraw", metavar="ID", help="take an entry out; the old text is kept")
    p.add_argument("--erase-old", metavar="ID", help="erase the earlier texts of an entry that was corrected; the entry stays")
    p.add_argument("--erase", action="store_true", help="with --withdraw: keep nothing of the text (a secret was entered)")
    p.add_argument("--why", metavar="TEXT")
    p = command("derive", cmd_derive, "compute the item list; write it only with the user's acceptance")
    p.add_argument("--accept", metavar="PROPOSAL")
    p.add_argument("--approved-by", metavar="NAME")
    p.add_argument("--words", metavar="TEXT", help="the user's own words")
    p.add_argument("--note", metavar="TEXT", help="what changed; needed from the second list on")
    command("validate", cmd_validate, "check the brief against the rules; exit 1 on a failure").add_argument(
        "--staged", type=int, metavar="N", help="check the text staged for a project from draft N")
    p = command("merge-findings", cmd_merge, "take the findings folder of an audited host into the brief")
    p.add_argument("--folder", metavar="DIR", required=True, help="a findings folder: findings.json, findings.md, timeline.tsv, SHA256SUMS")
    p.add_argument("--accept", metavar="PROPOSAL")
    p.add_argument("--approved-by", metavar="NAME")
    p.add_argument("--words", metavar="TEXT", help="the user's own words")
    p.add_argument("--incomplete", metavar="NAME", help="who insists on merging findings that are a draft")
    command("kb-draft", cmd_kb_draft, "draft the knowledge-base record of the incident from the merged brief")
    command("render", cmd_render, "write brief.md, with every failure at its top")
    return ap


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    os.umask(0o077)
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except view.Refused as exc:
        sys.stderr.write("refused: %s\n" % view.escape(str(exc)))
        return 1
    except (Environment, UnicodeDecodeError, OSError) as exc:
        sys.stderr.write("error: %s\n" % view.escape(str(exc)))
        return 2


if __name__ == "__main__":
    sys.exit(main())
