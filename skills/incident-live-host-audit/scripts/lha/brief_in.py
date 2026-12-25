"""Import of a brief folder of the format incident-brief/1, and what an audit reads from it.

A brief is third-party text: every refusal names a place in it and never quotes a value.
The reader takes the fields an audit uses and ignores the rest. Where the skill
incident-brief is installed beside this one, its own validate runs first; without it the
checks below are the only ones, and the record of the import says so.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys

import view
from . import core

# The first release of this reader has one grammar only.
FORMATS = ("incident-brief/1",)
LEVELS = ("confirmed", "corroborated-off-host", "corroborated-same-host", "inferred", "reported", "unknown")
FORMS = ("fix", "sweep", "question")
KINDS = ("vulnerability", "exposure", "credential", "account", "persistence", "malware",
         "misconfiguration", "logging", "secret-leftover", "backup", "trust")
HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}")
SIBLING = os.path.join(os.path.dirname(core.SKILL_ROOT), "incident-brief", "scripts", "brief.py")


def items_hash(items: list) -> str:
    """The first hash an approval names: items[] as compact JSON with sorted keys."""
    return core.canonical_hash(items)


def entries_hash(d: dict) -> str:
    """The second one: the entries the list was derived from. A change there makes the approval stale."""
    return core.canonical_hash([d["claims"], d["chain"], d["hosts"],
                                [{k: v for k, v in i.items() if k != "use"} for i in d["indicators"]]])


# --------------------------------------------------------------- checking

def _need(ok, text: str) -> None:
    if not ok:
        raise core.Refused("the brief is not usable: %s" % text)


def _statements(d: dict):
    for name in ("windows", "chain", "indicators", "claims", "authorised"):
        for n, x in enumerate(d[name], 1):
            yield "%s[%d]" % (name, n), x
    for n, h in enumerate(d["hosts"], 1):
        yield "hosts[%d]" % n, h
        if h["adversary_privilege"]["value"] != "unknown":
            yield "hosts[%d].adversary_privilege" % n, h["adversary_privilege"]
        if h.get("eviction_claim"):
            yield "hosts[%d].eviction_claim" % n, h["eviction_claim"]


def _strings(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _strings(v, "%s.%s" % (path, k) if path else str(k))
    elif isinstance(obj, list):
        for n, v in enumerate(obj, 1):
            yield from _strings(v, "%s[%d]" % (path, n))
    elif isinstance(obj, str):
        yield path, obj


def _check(d: dict, host: str) -> None:
    sources = {s["id"] for s in d["sources"]}
    labels = [h["host"] for h in d["hosts"]]
    _need(isinstance(d["revision"], int) and d["revision"] > 0, "'revision' is not a number above 0")
    _need(HOST.fullmatch(d["case_id"]), "'case_id' is not a short label")
    _need(all(HOST.fullmatch(x) for x in labels) and len(set(labels)) == len(labels), "a host label is not usable or stands twice")
    if host not in labels:
        raise core.Refused("the brief names no host %s; its hosts: %s"
                           % (core.escape(host[:63]), ", ".join(core.escape(x) for x in labels[:20]) or "none"))
    for where, e in _statements(d):
        cited = e.get("sources") or []
        _need(e.get("level") in LEVELS, "%s has no level of the closed list" % where)
        _need(set(cited) <= sources, "%s names a source that is not registered" % where)
        _need(cited or e.get("said_by"), "%s has neither a source nor who said it" % where)
    _need(d["items"], "it holds no item list yet; derive one in incident-brief and let the user accept it")
    ids = set()
    for n, i in enumerate(d["items"], 1):
        where = "items[%d]" % n
        _need(isinstance(i["id"], str) and re.fullmatch(r"T-\d{3,6}", i["id"]) and i["id"] not in ids, "%s has no id of its own" % where)
        ids.add(i["id"])
        _need(i["form"] in FORMS and i["kind"] in KINDS, "%s has a form or a kind outside the closed lists" % where)
        _need(i["host"] is None or i["host"] in labels, "%s names a host that is not in the brief" % where)
        _need(isinstance(i["statement"], str) and i["statement"].strip(), "%s has no statement" % where)
        _need(isinstance(i["access_path"], bool), "%s has no mark access_path" % where)
    for where, text in _strings(d):
        _need(not view.find_credentials(text, prose=True), "%s holds text shaped like a credential" % core.escape(where[:120]))


def _approval(d: dict) -> dict:
    """The user's approval of this revision's item list, or {} where nobody was asked yet."""
    last = d["approvals"][-1] if d["approvals"] else {}
    if last.get("revision") != d["revision"] or "entries_sha256" not in last:
        return {}
    if last["items_sha256"] != items_hash(d["items"]) or last["entries_sha256"] != entries_hash(d):
        raise core.Refused("the item list of revision %d is not the list that was approved, or an entry behind it changed since; "
                           "derive it again in incident-brief and let the user accept it" % d["revision"])
    return {"by": last["approved_by"], "words": last["words"], "at": last["at"], "taken_from": "brief"}


def read(folder: str, host: str) -> tuple:
    """(brief, approval, bytes of brief.json) of a brief folder; refuses what an audit cannot plan from."""
    if not os.path.isdir(folder):
        raise core.Environment("no brief folder at %s" % core.escape(folder))
    path = os.path.join(folder, "brief.json")
    if not os.path.lexists(path):
        raise core.Environment("no brief.json in %s" % core.escape(folder))
    data = core.read_bytes(path)
    d = core.parse_json(data, "brief.json")
    if not isinstance(d, dict) or d.get("format") not in FORMATS:
        raise core.Refused("brief.json is not of format %s" % " or ".join(FORMATS))
    try:
        _check(d, host)
        return d, _approval(d), data
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise core.Refused("the brief is not usable: it lacks a field or holds one of the wrong shape (%s)" % type(exc).__name__)


def sibling_check(folder: str, approved: bool) -> str:
    """What 'brief.py validate' of the installed incident-brief says; returns how the brief was checked."""
    if not os.path.isfile(SIBLING):
        return "own checks only: incident-brief is not installed beside this skill"
    try:
        p = subprocess.run([sys.executable, "-I", "-B", SIBLING, "validate", "--brief", folder],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    except subprocess.TimeoutExpired:
        raise core.Environment("brief.py validate did not end within 120 seconds")
    lines = p.stdout.decode("utf-8", "surrogateescape").split("\n")
    failed = [ln for ln in lines if ln.startswith("FAIL ")]
    # A list nobody approved yet is asked about at intake; every other failure is not.
    left = [ln for ln in failed if approved or not ln.startswith("FAIL not-approved:")]
    if left or p.returncode not in (0, 1) or (p.returncode and not failed):
        fence = view.Fence()
        fence.open("brief.py validate")
        for n, ln in enumerate((left or lines)[:60], 1):
            fence.line(n, view.cut(core.escape(view.mask(ln)[0]), 300))
        fence.close("%d failure(s)" % len(left))
        raise core.Refused("brief.py validate does not pass this brief; correct it in incident-brief first")
    return "brief.py validate of incident-brief, and own checks"


# --------------------------------------------------------------- importing

def _copy_source(folder: str, target: str, source: dict) -> None:
    """One registered document, read-only, with the bytes that were registered."""
    name = source["file"]
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}", name):
        raise core.Refused("the brief is not usable: a source has no usable file name")
    digest = hashlib.sha256()
    out = os.open(os.path.join(target, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
    with os.fdopen(view.open_regular(os.path.join(folder, "sources", name)), "rb") as src, os.fdopen(out, "wb") as dst:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(chunk)
            dst.write(chunk)
    if digest.hexdigest() != source["sha256"]:
        raise core.Refused("a source of the brief is no longer the registered file (%s)" % core.escape(str(source["id"])[:20]))


def _remove(folder: str) -> None:
    for base, dirs, files in os.walk(folder, topdown=False):
        for f in files:
            os.unlink(os.path.join(base, f))
        for d in dirs:
            os.rmdir(os.path.join(base, d))
    os.rmdir(folder)


def prepare(folder: str, host: str) -> dict:
    """Every check an import makes before anything is written."""
    d, approval, data = read(folder, host)
    return {"brief": d, "approval": approval, "data": data, "folder": folder, "checked": sibling_check(folder, bool(approval))}


def import_brief(ws, prepared: dict, by: str) -> dict:
    """Copy the revision to 00_brief/ and record it. A later import of the same audit adds a folder."""
    d, approval, data, folder = (prepared[k] for k in ("brief", "approval", "data", "folder"))
    before = ws.audit.setdefault("briefs", [])
    sha = core.sha256_bytes(data)
    if d["case_id"] != ws.audit["case_id"]:
        raise core.Refused("the brief is of another case than this audit")
    if any(b["sha256"] == sha for b in before):
        raise core.Refused("this brief is imported already")
    if before and d["revision"] < before[-1]["revision"]:
        raise core.Refused("revision %d is older than the imported revision %d" % (d["revision"], before[-1]["revision"]))
    same = sum(1 for b in before if b["revision"] == d["revision"])
    rel = os.path.join("00_brief", "r%d%s" % (d["revision"], "-%d" % (same + 1) if same else ""))
    target = core.make_dir(ws.at(rel))
    try:
        core.make_dir(os.path.join(target, "sources"))
        for s in d["sources"]:
            if s.get("stored") == "copied":
                _copy_source(folder, os.path.join(target, "sources"), s)
        core.write_file(os.path.join(target, "brief.json"), data, read_only=True)
    except (KeyError, TypeError):
        _remove(target)
        raise core.Refused("the brief is not usable: a source lacks a field")
    except BaseException:
        _remove(target)
        raise
    record = {"revision": d["revision"], "folder": rel, "sha256": sha, "items_sha256": items_hash(d["items"]),
              "items": len(d["items"]), "checked": prepared["checked"], "by": by, "at": core.now(), "approval": approval or None}
    before.append(record)
    return record


def approve_items(ws, short_hash: str, by: str, words: str) -> dict:
    """The user's approval of a list that came without one: an interview answer, once per revision."""
    record = (ws.audit.get("briefs") or [None])[-1]
    if record is None:
        raise core.Refused("this audit has no brief")
    if record["approval"]:
        raise core.Refused("the item list of revision %d is approved already" % record["revision"])
    if short_hash != record["items_sha256"][:12]:
        raise core.Refused("this is not the list that was shown; show the list again and ask")
    record["approval"] = {"by": by, "words": words, "at": core.now(), "taken_from": "intake"}
    ws.record_answer("brief-approval", record["items_sha256"], by, words=words, revision=record["revision"])
    return record


# --------------------------------------------------------- what an audit reads

def current(ws) -> dict:
    """brief.json of the revision in force, or {}. Refuses a copy that is no longer the imported one."""
    record = (ws.audit.get("briefs") or [None])[-1]
    if record is None:
        return {}
    data = core.read_bytes(ws.at(record["folder"], "brief.json"))
    if core.sha256_bytes(data) != record["sha256"]:
        raise core.Refused("the imported brief was changed after the import")
    return core.parse_json(data, "brief.json")


def host_entry(ws) -> dict:
    """The entry of the audited host in the brief in force, or {}."""
    return next((h for h in current(ws).get("hosts", []) if h["host"] == ws.audit["host_label"]), {})


def adversary_privilege(ws) -> dict:
    """{"value", "level", "stated"}: user and none-known hold only where an off-host source bounds the escalation."""
    d, host = current(ws), ws.audit["host_label"]
    stated = host_entry(ws).get("adversary_privilege") or {"value": "unknown", "level": "unknown"}
    out = {"value": stated["value"], "level": stated["level"], "stated": stated["value"]}
    if out["value"] in ("user", "none-known"):
        off_host = {s["id"] for s in d["sources"] if s.get("vantage") == "off-host"}
        rows = [c for c in d["chain"] if c.get("tactic") == "privilege-escalation" and host in c.get("hosts", [])]
        known = [c for c in rows if c.get("state") == "known"]
        higher = any(c.get("reached") != "user" for c in known) or (known and out["value"] == "none-known")
        bounded = any(off_host & set(c.get("sources") or [])
                      and c["level"] in (("confirmed", "corroborated-off-host") if c.get("state") == "excluded" else LEVELS[:3])
                      for c in rows)
        if higher or not bounded:
            out.update(value="unknown", level="unknown")
    return out


def snapshot_advice(ws) -> dict:
    """Whether a snapshot or image is recommended before any package, which kind, and why (catalogue keys)."""
    why = []
    d, platform = current(ws), ws.answer("platform")
    host = ws.audit["host_label"]
    wanted = any(i["kind"] in ("malware", "persistence") and i["host"] == host for i in d.get("items", []))
    if wanted and adversary_privilege(ws)["value"] in ("admin", "unknown"):
        why.append("snapshot.why.privilege")
    if ws.answer("duty-to-preserve") in ("yes", "unknown"):
        why.append("snapshot.why.duty")
    if platform in ("virtual-machine", "cloud-instance"):
        why.append("snapshot.why.virtual")
    # Most public-cloud instances offer no snapshot with memory.
    return {"recommend": bool(why), "kind": "disk-not-quiesced" if platform == "cloud-instance" else "memory-not-quiesced", "why": why}


def print_items(ws, out=None) -> None:
    """The item list in force inside a fence, for the user to approve."""
    d, fence = current(ws), view.Fence(out)
    fence.open("item list of brief revision %d: %d items" % (d["revision"], len(d["items"])))
    for n, i in enumerate(d["items"], 1):
        fence.line(n, "%s %-8s %-16s %-12s %s%s" % (i["id"], i["form"], i["kind"], core.escape(i["host"] or "-"),
                                                   view.cut(core.escape(view.mask(i["statement"])[0]), 500),
                                                   "  [way in]" if i["access_path"] else ""))
    fence.close()
