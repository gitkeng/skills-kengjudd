#!/usr/bin/env python3
"""Take in what came back from a host, and register what comes from elsewhere.

  receive.py expect --workspace DIR [TAG]          print the form of the block EXPECT
  receive.py expect --workspace DIR --block        take the block from standard input
  receive.py ingest --workspace DIR PATH [--summary FILE]
  receive.py offhost --workspace DIR FILE          the fields of the record as JSON on standard input
  receive.py pack-folder FOLDER --out DIR          one archive of a folder bundle, on a clean machine

A bundle is treated as hostile: see lha/bundle.py. ingest prints matches and counts, never text
of the bundle. It runs nothing on any host.

Exit codes: 0 done, 1 refused or a check failed, 2 usage or environment error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse      # noqa: E402
import gzip          # noqa: E402
import hashlib       # noqa: E402
import re            # noqa: E402
import shutil        # noqa: E402
import tarfile       # noqa: E402
import tempfile      # noqa: E402

import facts                                                             # noqa: E402
import view                                                              # noqa: E402
from lha import brief_in, bundle as bundles, core, criteria, grammar     # noqa: E402
from lha import intake_keys as keys, kit as kits, reading                # noqa: E402
from lha.catalogue import Catalogue                                      # noqa: E402

ROUTES = ("photo", "read-out", "written-note", "same-as-bundle")
TAG = re.compile(r"([0-9a-f]{8})-(s0|s1|s2-[1-9][0-9]?)")
PROC_MEM = ("ps-args", "px-hash", "netstat", "ss", "px-copy", "p-env")
DISK_TYPES = ("ext2", "ext3", "ext4", "xfs", "btrfs", "jfs", "reiserfs", "f2fs", "zfs")
TRIED_ON = "tried-on.local.tsv"
TRIED_COLUMNS = ("kit_sha256", "os_release", "real_kernel", "shell", "language_mode", "ui_language", "security_product", "role",
                 "session_kind", "group", "manifest_sha256", "audit_id", "workspace", "date")


# ----------------------------------------------------------- the package

def package_of(ws, tag: str) -> tuple:
    """(package id, record) of the one issued package that a bundle name or an EXPECT block names."""
    m = TAG.fullmatch(tag)
    fits = [(i, p) for i, p in ws.audit["packages"].items() if m and p["nonce"].startswith(m.group(1)) and p["stage"] == m.group(2)]
    if len(fits) != 1:
        raise core.Refused("this workspace issued %s package with that nonce and stage" % ("no" if not fits else "more than one"))
    return fits[0]


def package_data(ws, ident: str, pkg: dict) -> dict:
    """{ticket, spec, kit, sums} of a package as it was built; its files must still have the recorded hashes."""
    folder = ws.at("02_packages", ident, "package")
    ticket, spec = (core.read_bytes(os.path.join(folder, n)) for n in ("ticket", "spec"))
    kit = kits.load(os.path.join(folder, "kit"))
    for name, got in (("ticket", core.sha256_bytes(ticket)), ("spec", core.sha256_bytes(spec)), ("kit", kit.hash)):
        if pkg.get(name + "_sha256") != got:
            raise core.Refused("the stored package %s was changed after it was built (%s)" % (ident, name))
    ticket = grammar.parse_ticket(ticket)
    rows = re.findall(r"(?m)^([0-9a-f]{64})  (\S+)$", kit.data[kits.LIST_FILE].decode("ascii", "replace"))
    return {"ticket": ticket, "spec": grammar.parse_spec(spec, kit, ticket), "kit": kit, "sums": {n: h for h, n in rows}}


# ----------------------------------------------------------------- expect

def expect_path(ws, tag: str) -> str:
    return ws.at("03_expect", tag + ".json")


def expected_of(ws, tag: str) -> dict:
    path = expect_path(ws, tag)
    return core.read_json(path) if os.path.lexists(path) else {"records": [], "refused": []}


def parse_expect(text: str) -> dict:
    rows = [ln.strip() for ln in text.replace("\r", "").split("\n") if ln.strip()]
    m = re.fullmatch(r"EXPECT (\S+)", rows[0]) if rows else None
    if not m or not TAG.fullmatch(m.group(1)):
        raise core.Refused("the block does not begin with EXPECT <8 hex digits>-<stage>, as the step card prints it")
    got = {"tag": m.group(1)}
    for row in rows[1:]:
        key, _, value = row.partition(" ")
        if key in got or key not in ("hash", "hash16", "clock", "route", "by", "channel") or {"hash", "hash16"} <= set(got) | {key}:
            raise core.Refused("a line of the block is of no form that EXPECT has, or stands twice")
        got[key] = value.strip()
    missing = [k for k in ("clock", "route", "by", "channel") if k not in got]
    if missing or not {"hash", "hash16"} & set(got):
        raise core.Refused("the block lacks the line %s" % (missing[0] if missing else "hash"))
    out = {"tag": got["tag"], "hash": None, "hash16": None, "clock": None, "encrypts": None}
    if "hash16" in got:
        m = re.fullmatch(r"([0-9A-Fa-f]{16}) ([0-9A-Fa-f]{16}) ([1-9]\d{0,9})", got["hash16"])
        if not m:
            raise core.Refused("line hash16: the first 16 and the last 16 hex digits, then the size in bytes")
        out["hash16"] = [m.group(1).lower(), m.group(2).lower(), int(m.group(3))]
    elif got["hash"] != "none":
        if not re.fullmatch(r"[0-9A-Fa-f]{64}", got["hash"]):
            raise core.Refused("line hash: 64 hex digits, or none")
        out["hash"] = got["hash"].lower()
    if got["clock"] != "none":
        core.parse_time(got["clock"])
        out["clock"] = got["clock"]
    if got["route"] not in ROUTES:
        raise core.Refused("line route: one of %s" % ", ".join(ROUTES))
    m = re.fullmatch(r"(\S+) encrypts (yes|no)", got["channel"])
    if got["channel"] != "none" and (not m or m.group(1) == "none" or m.group(1) not in keys.CHANNELS):
        raise core.Refused("line channel: none, or <%s> encrypts <yes|no>" % "|".join(c for c in keys.CHANNELS if c != "none"))
    if m:
        out["encrypts"] = m.group(2)
    return dict(out, route=got["route"], by=keys.clean_text(got["by"], "line by", 120), channel=m.group(1) if m else "none")


def lies_in_workspace(ws, name: str) -> bool:
    return any(n == name or n.startswith(name + ".") for _b, dirs, files in os.walk(ws.path) for n in dirs + files)


def cmd_expect(ws, args, ids: list) -> int:
    if args.more:
        raise core.Refused("the reported values are taken only as the block EXPECT, typed by the person who received the report")
    if not args.block:
        say = Catalogue(ws.audit["language"])
        tags = ["%s-%s" % (p["nonce"][:8], p["stage"]) for p in ws.audit["packages"].values() if p["state"] in ("built", "expected")]
        tags = [args.tag] if args.tag else tags
        if not tags:
            raise core.Refused("no package of this workspace is out")
        for tag in tags:
            package_of(ws, tag)
            print("\n".join((say("receive.expect.title"), "", "EXPECT " + tag, "hash ____", "clock ____", "route ____", "by ____",
                             "channel ____ encrypts ____", "", say("receive.expect.hash"), say("receive.expect.clock"),
                             say("receive.expect.route"), say("receive.expect.channel"), "")))
        return 0
    text = sys.stdin.read(5001)
    if len(text) > 5000:
        raise core.Refused("the block is too long")
    got = parse_expect(text)
    tag = got.pop("tag")
    ident, pkg = package_of(ws, tag)
    ids.append(ident)
    kept = expected_of(ws, tag)
    if pkg["state"] == "received" or lies_in_workspace(ws, "b" + tag):
        kept["refused"].append({"at": core.now()})
        core.write_file(expect_path(ws, tag), core.dump_json(kept))
        raise core.Refused("the bundle lies in the workspace already, so a value given now could have been read from it; "
                           "ingest goes on without an expected value and records a custody gap")
    n = len(kept["records"]) + 1
    name = "EXPECT-%s.%d.txt" % (tag, n)
    core.write_file(ws.at("03_expect", name), "\n".join(ln.strip() for ln in text.split("\n") if ln.strip()) + "\n", True, replace=False)
    kept["records"].append(dict(got, at=core.now(), block=name))
    core.write_file(expect_path(ws, tag), core.dump_json(kept))
    pkg["state"] = "expected"
    ws.save()
    print("recorded: EXPECT %s for package %s" % (tag, ident))
    if n > 1:
        print("FLAG: this is block %d for that nonce; it is kept beside the first, and the bundle carries custody-gap" % n)
    if got["encrypts"] == "no" and not c16_given(ws, ident):
        print("FLAG: the channel does not encrypt and no consent C16 covers it; the findings will say so")
    return 0


def c16_given(ws, ident: str) -> bool:
    return any(c["id"] == "C16" and c.get("package") == ident for c in ws.audit["consents"])


# ----------------------------------------------------- tests of an intake

def custody(kept: dict, manifest: dict) -> tuple:
    """(what the reported hash says, reasons of a custody gap). A reported value that fits no manifest is refused."""
    gap = []
    records = kept["records"]
    if kept["refused"]:
        gap.append("expect-refused-bundle-present")
    if not records:
        gap.append("no-expect-block")
    if len(records) > 1:
        gap.append("second-expect-block")
    if any(r["route"] == "same-as-bundle" for r in records):
        gap.append("same-route-as-bundle")
    if manifest["kind"] == "no-manifest":
        gap.append("no-manifest")
    given = [r for r in records if r["hash"] or r["hash16"]]
    if records and not given:
        gap.append("hash-none")
    digest = manifest["hash"] or ""

    def fits(r):
        if r["hash"]:
            return r["hash"] == digest
        return digest and [digest[:16], digest[-16:], manifest["bytes"]] == r["hash16"]
    if given and not any(fits(r) for r in given):
        raise core.Refused("the reported manifest hash is not that of this bundle; the intake stops")
    return "match" if given else "not reported", gap


def clock_of(b, ticket: dict, reported) -> dict:
    """The host's clock error and whether the run lies in the ticket's bracket, by the clock the operator trusted."""
    first = b.run["hostclock"][0] if b.run and b.run["hostclock"] else None
    host = core.parse_time(first["utc"]) if first else None
    trusted = core.parse_time(reported) if reported else None
    low, high = core.parse_time(ticket["built"]), core.parse_time(ticket["not-after"])
    out = {"host_start": first["utc"] if first else None, "trusted_start": reported, "error_seconds": None, "flags": [],
           "bracket": "not-judged", "start_reading": bool(first), "end_reading": bool(b.run and len(b.run["hostclock"]) == 2)}
    if host and host.year > 2100:
        out["flags"].append("calendar-error")
    if trusted:
        out["bracket"] = "inside" if low <= trusted <= high else "outside"
        if host:
            out["error_seconds"] = error = int((host - trusted).total_seconds())
            quarter = round(error / 900)
            if quarter and abs(error - quarter * 900) <= 120:
                out["flags"].append("possible time-zone confusion: confirm")
    if out["bracket"] == "outside":
        raise core.Refused("the run lies outside the time bracket of its ticket by the clock the operator reported; the intake stops")
    if b.run:
        out.update(bundles.clock_signs(b))
    return out


def gate_lines(b, ticket) -> list:
    """[{gate, result, shows, cause}]: each gate line against its expected value. shows holds closed words and numbers only."""
    rows, by_name = [], {}
    for g in b.run["gates"]:
        by_name[g["gate"]] = g                       # of the audit line the last one counts: the kernel's answer
    declared = ticket.declared

    def judge(name, g):
        if name == "hostname":
            good = g["match"] == "yes" and g["ticket"] == ticket["expect-hostname"] == g["host"]
            return good, "match=%s" % ("yes" if good else "no"), "gate-line"
        if name == "elevation":
            return g["elevated"] == "yes", "elevated=" + g["elevated"], "gate-line"
        if name == "engine":
            return g["mode"] == "FullLanguage", "mode=" + g["mode"], "gate-line"
        if name == "audit-fail":
            return not (declared["audit-halt"] == "no" and g["halt"] == "yes"), "halt=" + g["halt"], "gate-line"
        if name == "inject":
            return all(g[k] == "0" for k in ("autorun", "debugger", "appinit", "appcert")), "autorun=%(autorun)s debugger=%(debugger)s appinit=%(appinit)s appcert=%(appcert)s" % g, "host-untrusted"
        if name == "place":
            return g["others"] == "none", "others=" + ("none" if g["others"] == "none" else "some"), "gate-line"
        if name == "RUNNING AS":
            return (g["euid"], g["caps"], g["pidns"], g["userns"]) == ("0", "full", "initial", "initial"), \
                "euid=%(euid)s caps=%(caps)s pidns=%(pidns)s userns=%(userns)s" % g, "gate-line"
        if name == "audit":
            worse = declared["audit-halt"] == "no" and g["halt"] != "no" or declared["exec-audit"] == "no" and g["exec"] == "yes"
            return not worse, "halt=%s exec rule: %s" % (g["halt"], g["exec"]), "gate-line"
        if name == "sessions":
            return None if g["other"] == "unknown" else g["other"] == "0", "other=%s" % g["other"], "gate-line"
        if name == "preload":
            good = g["undeclared"] == g["deleted"] == "0" and int(g["mapped-outside"]) <= len(declared["preload"]) >= int(g["declared"])
            return good, "undeclared=%(undeclared)s mapped-outside=%(mapped-outside)s deleted=%(deleted)s" % g, "host-untrusted"
        if name == "loader-vars":
            return g["names"] == "none", "none" if g["names"] == "none" else "set", "gate-line"
        if name == "workdir":
            good = (g["owner"], g["mode"], g["parents"]) == ("0", "700", "root-only") and (g["noexec"] == "no" or "C6" in ticket["grant"])
            return good, "owner=%(owner)s mode=%(mode)s parents=%(parents)s noexec=%(noexec)s" % g, "gate-line"
        if name == "clock":
            inside = g["bracket"] == "inside"
            return True if inside else None if ticket["mode"] == "probe" else False, "bracket=" + g["bracket"], "gate-line"
        shows = {"load": "not-measured" if "none" in g else "over=" + g.get("over", ""), "timer": "form=" + g.get("form", ""),
                 "logind": "kill-user-processes=" + g.get("kill", ""), "kit": "bytes=not-checked"}
        return None, shows.get(name, ""), ""
    for name in bundles.gates_of(b.run):
        if name not in by_name:
            if name != "kit":
                rows.append({"gate": name, "result": "missing", "shows": "", "cause": ""})
            continue
        good, shows, cause = judge(name, by_name[name])
        rows.append({"gate": name, "result": {True: "as-expected", False: "differs", None: "reported"}[good], "shows": shows, "cause": cause})
    return rows


def _in_container(b) -> bool:
    """A Windows container has no local session manager of its own to log on through: its image type says so."""
    return b"\"product\":\"Windows Container" in (b.data("raw/p-ident.out") if "raw/p-ident.out" in b.files else b"")


def real_kernel(b) -> str:
    if any(g["gate"] == "engine" for g in b.run["gates"]):
        return "yes" if not _in_container(b) else "no"
    g = next((g for g in b.run["gates"] if g["gate"] == "RUNNING AS"), None)
    hints = g["hints"].split(",") if g else []
    good = g and g["pidns"] == g["userns"] == "initial" and not {"container-var", "runtime-marker"} & set(hints) \
        and any(h == "rootfs:" + t for h in hints for t in DISK_TYPES)
    return "yes" if good else "no"


def judge_steps(b, expected: list, templates: dict) -> dict:
    """What became of every step a complete run has: its status, the derived words, the signs in the records."""
    for step, rec in b.steps.items():
        if rec["template"] and step not in bundles.KEEP and step in templates \
                and rec["template"] not in (templates[step], "built-in" if step.startswith("s0-") else templates[step]):
            b.problems.append("step %s is recorded with another template than its package has" % step)
    at = [n for n, s in enumerate(expected) if s in b.steps]
    last = at[-1] if at else -1
    between = [s for s in expected[:max(last, 0)] if s not in b.steps]
    not_run = [s for s in expected[last + 1:]]
    numbers = sorted(r["seq"] for r in b.steps.values())
    return {"between": between, "not_run": not_run, "gap": numbers != list(range(1, len(numbers) + 1)),
            "interrupted": [s for s, r in b.steps.items() if r["status"] == "interrupted"]}


def step_rows(b, judged: dict, base) -> list:
    """One row for each step: status, notes, times on the host's clock, sizes."""
    rows = []
    for s, r in sorted(b.steps.items(), key=lambda x: x[1]["seq"]):
        parts = [r["parts"][n] for n in sorted(r["parts"])]
        begins, ends = [p["begin"] for p in parts if p["begin"] is not None], [p["end"] for p in parts if p["end"] is not None]
        rows.append({"id": s, "status": r["status"], "notes": sorted({p["note"] for p in parts if p["note"]}), "parts": len(parts),
                     "began": facts.stamp(base + begins[0]) if base is not None and begins else None,
                     "seconds": round(ends[-1] - begins[0], 2) if begins and ends else None,
                     "bytes": sum(p["bytes"] for p in parts), "lines": sum(p["lines"] for p in parts),
                     "err_bytes": sum(p["err_bytes"] for p in parts), "truncated": any(p["truncated"] for p in parts)})
    return rows + [{"id": s, "status": "not-run", "notes": [], "parts": 0} for s in judged["not_run"]] \
        + [{"id": s, "status": "no-record", "notes": [], "parts": 0} for s in judged["between"]]


def why_incomplete(b, judged: dict, gates: list) -> list:
    if b.hand:
        return ["hand-typed"]
    tests = (("packed-afterwards", b.manifest["kind"] == "packed-late"), ("no-manifest", b.manifest["kind"] == "no-manifest"),
             ("interrupted-step", judged["interrupted"]), ("not-run", judged["not_run"]), ("step-without-record", judged["between"] or judged["gap"]),
             ("record-cut", b.cut), ("record-form", b.problems), ("run-not-ended", b.run["one"].get("run") != "complete"),
             ("gate-line-missing", any(g["result"] == "missing" for g in gates)))
    return [word for word, true in tests if true]


# ---------------------------------------------------------------- identity

GROUPS = {"system": ("machine-id", "host-key"), "disk": ("volume-uuid",), "hardware": ("product-uuid", "mac")}
CLASSES = ("same-instance", "restored-or-cloned", "rebuilt", "different-machine", "undetermined")


def identifiers(rows: list) -> dict:
    out = {}
    for r in rows:
        out.setdefault(r["kind"], set()).add(r["value"])
    return {k: sorted(v) for k, v in out.items()}


def compare(now: dict, then: dict) -> dict:
    """{kind: same|differs|not-compared}. One value in common is enough: a host may gain a key, a disk or a card."""
    return {k: "not-compared" if not now.get(k) or not then.get(k) else "same" if set(now[k]) & set(then[k]) else "differs"
            for k in ("hostname",) + tuple(k for g in GROUPS.values() for k in g)}


def classify(inputs: dict) -> str:
    """The class of a host against one earlier picture of it.

    OPEN(D): the design names the four classes and their inputs, not the table between them. This is the table
    taken, first row that fits; "undetermined" is said where nothing that tells instances apart could be compared.
    """
    def group(name):
        words = [inputs[k] for k in GROUPS[name]]
        return "same" if "same" in words else "differs" if "differs" in words else ""
    system, disk, hardware = group("system"), group("disk"), group("hardware")
    if "same" in (system, disk):
        return "restored-or-cloned" if hardware == "differs" else "same-instance"
    if "differs" not in (system, disk):
        return "different-machine" if hardware == "differs" and inputs["hostname"] != "same" else "undetermined"
    return "rebuilt" if hardware == "same" or inputs["hostname"] == "same" else "different-machine"


def identity_of(ws, now: dict, ticket: dict, before: str) -> dict:
    """The class of the host with every input: the bundle before this one, and the registered anchors."""
    named = now.get("hostname") == [ticket["expect-hostname"]]
    out = {"identifiers": now, "against": before or "the declared name", "inputs": {}, "anchors": [], "grade": "soft",
           "os_installed": "not collected", "filesystem_created": "not collected"}
    if before:
        out["inputs"] = compare(now, reading.record_of(ws, before)["identity"]["identifiers"])
        out["class"] = classify(out["inputs"])
    else:
        out["inputs"] = {"hostname": "same" if named else "differs" if now.get("hostname") else "not-compared"}
        out["class"] = "same-instance" if named else "different-machine" if now.get("hostname") else "undetermined"
    for ident, r in ws.audit.get("offhost", {}).items():
        if r["kind"] != "hypervisor-record" or r["vantage"] != "outside" or not r["fields"].get("identifiers"):
            continue
        got = compare(now, {k: [x.lower() if k != "host-key" else x for x in v] for k, v in r["fields"]["identifiers"].items()})
        told = [v for k, v in got.items() if k != "hostname" and v != "not-compared"]
        out["anchors"].append({"record": ident, "inputs": got})
        if "same" in told:
            out["grade"] = "hard"
        if told and classify(got) != "same-instance" and out["class"] == "same-instance" and ("differs" in told):
            out["class"] = classify(got)
    return out


# ------------------------------------------------------- qualifying probe

def qualifying(ws, ident: str, pkg: dict, rec: dict, templates: dict, expected: list) -> dict:
    """The facts by which package.py decides whether this probe qualifies its kit for the host."""
    counted = [s for s in rec["steps"] if s["id"] in expected]
    earlier = []
    for i, p in ws.audit["packages"].items():
        if i != ident and p["kind"] == "probe" and p.get("state") == "received" and p.get("returned"):
            earlier.append((p, {s["id"]: s["status"] for s in reading.record_of(ws, p["returned"]["bundle"])["steps"]}))
    against = []
    for s in counted:
        word, notes = s["status"], " ".join(s["notes"])
        excused = "locked" in notes or "left-running" in notes and templates.get(s["id"]) in PROC_MEM
        bad = word in ("failed", "timeout", "interrupted", "not-run", "no-record") and not excused
        if pkg.get("kit_fix") and word not in ("collected", "empty", "skipped (load)", "skipped (budget)") and not excused:
            bad = bad or any(p.get("kit_fix") != pkg["kit_fix"] and got.get(s["id"]) in ("collected", "empty") for p, got in earlier)
        if bad:
            against.append({"step": s["id"], "status": word, "notes": s["notes"],
                            "also_in": [p["returned"]["bundle"] for p, got in earlier if got.get(s["id"]) == word]})
    words = [s["status"] for s in counted]
    return {"package": ident, "kit_sha256_of_package": pkg["kit_sha256"], "kit_sha256_echoed": rec["kit"]["echoed"],
            "host_class": rec["identity"]["class"], "os_release": rec["os_release"], "manifest_sha256": rec["manifest"]["sha256"],
            "complete": not rec["incomplete"], "reached_epilogue": rec["reached_epilogue"], "counts_against": against,
            "counts": {"collected": words.count("collected"), "of": len(words), "skipped_load": words.count("skipped (load)"),
                       "skipped_budget": words.count("skipped (budget)")}}


# ----------------------------------------------------------------- ingest

def _load_of(b) -> dict:
    g = next((g for g in b.run["gates"] if g["gate"] == "load"), {})
    return {"measured": bool(g) and "none" not in g, "gate": {k: v for k, v in g.items() if k not in ("gate", "none")},
            "waits": b.run["load_waits"], "priority": b.run["priority"]}


_LEFT_OUT = re.compile(r"LOG LEFT OUT: log=(.*) files=(\d+) kib=(\d+) cause=(over-max-log-kib|budget|load)")


def _screen(b, label: str) -> list:
    return [ln for ln in b.run["screen"] if ln.startswith(label)]


def _refuse_stop(ws, ident: str, cause: str, what: str) -> None:
    import audit
    stop = audit.open_stop(ws, "receive.py ingest", cause, what, "receive.py ingest", ident)
    ws.save()
    raise core.Refused("%s; the intake stops and stop record %s is open" % (what, stop))


def check_run(ws, b, ident: str, pkg: dict, data: dict) -> dict:
    """The values the run repeats must be those of its package. Another kit or runner is a sign of interference."""
    one, ticket = b.run["one"], data["ticket"]
    for key, want in (("nonce", ticket["nonce"]), ("stage", ticket["stage"]), ("plan", ticket["plan"]), ("spec-sha256", ticket["spec"])):
        if one.get(key) != want:
            raise core.Refused("RUNINFO.txt gives another %s than the package that was issued" % key)
    unchecked = any(g["gate"] == "kit" for g in b.run["gates"])
    runner = data["sums"].get(kits.WIN_RUNNER_FILE if core.OS == "windows" else kits.RUNNER_FILE)
    out = {"echoed": one.get("kit-sha256"), "kit": "match", "runner": "match" if runner else "not compared: the kit holds no runner"}
    for name, key, want in (("kit", "kit-sha256", pkg["kit_sha256"]), ("runner", "runner-sha256", runner)):
        if want and one.get(key) != want:
            if unchecked and one.get(key) in (None, "-"):
                out[name] = "not computed on the host"
                continue
            _refuse_stop(ws, ident, "analyst-gate", "the %s hash that the host repeated is not that of the package" % name)
    # OPEN(D): a kit was compared with the release when its package was built; a skill updated since then has another constant.
    out["of_this_release"] = not pkg.get("kit_fix") and pkg["kit_sha256"] == (kits.RELEASE_WIN_KIT_SHA256 if core.OS == "windows" else kits.RELEASE_KIT_SHA256)
    return out


def same_account(shown: str, consent: str) -> bool:
    """Windows prints an account with its domain or machine; a consent that names none is about the name alone."""
    if core.OS != "windows":
        return shown == consent
    shown, consent = shown.lower(), consent.lower()
    return shown == consent or "\\" not in consent and core.last_part(shown) == consent


def index_files(b, bid: str, templates: dict, kit, mode: str) -> list:
    """One row for each file: id, hash, data class from the package's own table, and where it will lie."""
    rows = []
    for n, (rel, (size, sha)) in enumerate(sorted(b.files.items()), 1):
        at = bundles.place(rel, frozenset(templates)) if not b.hand else None
        template = templates[at[0]] if at else None
        if b.hand:
            cls = "log" if rel.endswith((".bin", ".evtx")) or rel.startswith("h13-") else \
                "cmdline" if rel.startswith(("h07-", "h08-services", "h09-tasks")) else "general"
        else:
            cls = kit.templates[template].cls if at and not rel.endswith(".cmd") else "general"
        moved = mode != "all" and reading.restricted(cls)
        rows.append({"id": "%s.%d" % (bid, n), "path": rel, "bytes": size, "sha256": sha, "class": cls, "step": at[0] if at else None,
                     "template": template, "place": "11_restricted/%s" % bid if moved else "10_bundles/%s/raw" % bid, "member": True})
    return rows


def cmd_ingest(ws, args, ids: list) -> int:
    if not os.path.lexists(args.path):
        raise core.Environment("no such file or folder")
    name = bundles.top_name(args.path)
    ident, pkg = package_of(ws, name[1:])
    ids.append(ident)
    if pkg["state"] == "received":
        pkg.setdefault("replays", []).append({"at": core.now()})
        ws.save()
        raise core.Refused("a bundle of package %s was received already; one is taken for each nonce, and this one is flagged" % ident)
    data = package_data(ws, ident, pkg)
    incoming = tempfile.mkdtemp(prefix=".incoming-", dir=ws.at("10_bundles"))
    try:
        return _ingest(ws, args, ids, name, ident, pkg, data, incoming)
    except (LookupError, ValueError, TypeError, AttributeError, ArithmeticError, RecursionError, MemoryError) as exc:
        # A bundle this code did not foresee is refused; what the error says could be text of the host.
        raise core.Refused("the bundle cannot be read (%s); nothing was taken in" % type(exc).__name__) from None
    finally:
        shutil.rmtree(incoming, ignore_errors=True)


def _ingest(ws, args, ids, name, ident, pkg, data, incoming) -> int:
    import audit
    ticket, kit, mode = data["ticket"], data["kit"], reading.processing_mode(ws)
    order = kit.order(data["spec"], ticket["mode"], True, True)
    templates = {s.id: s.template for s in order}
    expected = bundles.expected_steps(kit, data["spec"], ticket["mode"])
    tree = core.make_dir(os.path.join(incoming, "raw"))
    got = bundles.unpack(args.path, tree, bundles.limits_of(ticket))
    b = bundles.read(tree, known=frozenset(templates), files=got["files"])
    kept = expected_of(ws, name[1:])
    reported, gap = custody(kept, b.manifest)
    kit_says = check_run(ws, b, ident, pkg, data) if b.run else {"echoed": None, "kit": "no kit ran", "runner": "no kit ran"}
    clock = clock_of(b, ticket, next((r["clock"] for r in reversed(kept["records"]) if r["clock"]), None))
    bid = "b-" + b.manifest["sha256"][:12]
    if os.path.lexists(ws.at("10_bundles", bid)):
        raise core.Refused("a bundle with this manifest is registered already")
    gates = gate_lines(b, ticket) if b.run else []
    judged = judge_steps(b, expected, templates) if b.run else {"between": [], "not_run": [], "gap": False, "interrupted": []}
    f = facts.derive(b)
    row = (f.rows["identity"] or [{}])[0]
    now = identifiers(f.rows["identifiers"])
    if b.hand and "h02-id.txt" in b.files:
        host = b.data("h02-id.txt", 4096).split(b"\n")[1:2]
        now = {"hostname": [facts.text(host[0])]} if host and host[0] else {}
    before = keys.newest_bundle(ws)
    closing = [i for i, (group, _s) in kits.fixed_steps().items() if group == "epilogue"]
    epilogue = [s for s in closing if s in b.steps and b.steps[s]["status"] != "interrupted"]
    steps = step_rows(b, judged, f.base) if b.run else [{"id": r, "status": "typed", "notes": [], "parts": 1} for r in sorted(b.files) if r.startswith("h")]
    channel = kept["records"][-1] if kept["records"] else {}
    consent = ws.answer("collection-account")
    account = b.run["one"].get("account") if b.run else None
    rec = {"format": "lha-intake/1", "bundle": bid, "name": name, "package": ident, "stage": pkg["stage"], "kind": pkg["kind"],
           "received_at": core.now(), "bundle_format": b.run["one"]["format"] if b.run else "hand-typed", "form": got["form"],
           "archive_sha256": got["archive_sha256"], "archive_bytes": got["archive_bytes"],
           "archive_kept": "11_restricted/archives/%s%s" % (bid, ".tar.gz" if args.path.endswith(".gz") else ".tar") if got["archive_sha256"] else None,
           "manifest": {k: b.manifest[k] for k in ("kind", "manifest", "algorithm", "sha256", "hash", "bytes", "rows")},
           "reported_hash": reported, "custody_gap": gap, "expect_blocks": len(kept["records"]),
           "channel": {"name": channel.get("channel"), "encrypts": channel.get("encrypts"),
                       "without_consent": channel.get("encrypts") == "no" and not c16_given(ws, ident)},
           "kit": kit_says, "kit_fix": pkg.get("kit_fix"), "clock": clock, "gates": gates,
           "account": {"consent": consent, "same": None if not account or account == "-" or not consent else same_account(account, consent)},
           "real_kernel": real_kernel(b) if b.run else "no", "load": _load_of(b) if b.run else None,
           "incomplete": why_incomplete(b, judged, gates), "problems": b.problems[:200], "reached_epilogue": len(epilogue) == len(closing),
           "steps": steps, "steps_known": sorted(templates), "step_gap": judged["gap"],
           "skipped_load": [{"step": s, "part": p["part"], "reading": p["note"]} for s, r in b.steps.items() for p in r["parts"].values()
                            if p["status"] == "skipped (load)"],
           "logs_left_out": [dict(zip(("log", "files", "kib", "cause"), (facts.text(m.group(1).encode("ascii")),) + m.groups()[1:]))
                             for m in map(_LEFT_OUT.fullmatch, _screen(b, "LOG LEFT OUT:") if b.run else []) if m],
           "left_running": len(_screen(b, "LEFT RUNNING:")) if b.run else 0, "side_effects": len(_screen(b, "side effect:")) if b.run else 0,
           "withheld": b.withheld, "changed_before_pack": b.manifest["changed"], "os_release": ("%s %s" % (row.get("os_id", ""), row.get("release", ""))).strip(),
           "identity": identity_of(ws, now, ticket, before)}
    if rec["skipped_load"] and not rec["load"]["measured"]:
        rec["problems"].append("a step is skipped for load in a run whose gate measured nothing")
    rec["qualifiers"] = [q for q, true in (
        ("custody-gap", gap), ("clock-unknown", clock["error_seconds"] is None), ("incomplete-run", rec["incomplete"]),
        ("clock-outside-bracket", any(g["gate"] == "clock" and g["shows"] == "bracket=outside" for g in gates)),
        ("preload-declared", ticket.declared["preload"] and any(g["gate"] == "preload" and g["declared"] != "0" for g in (b.run or {"gates": []})["gates"])),
        ("kit-unverified-on-host", any(g["gate"] == "kit" for g in gates)), ("weak-transfer-hash", b.manifest["algorithm"] in ("sha1", "md5")),
        ("identity-as-declared", rec["identity"]["grade"] == "soft")) if true]
    if pkg["kind"] == "probe" and not rec["incomplete"]:
        rec["qualifying"] = qualifying(ws, ident, pkg, rec, templates, expected)
    rec["files"] = index_files(b, bid, templates, kit, mode)
    stops = signs(rec, judged, clock, b)
    if args.summary:
        text = core.read_bytes(args.summary, 4 * 1024 * 1024)
        core.write_file(os.path.join(incoming, "summary.txt"), text, read_only=True)
        rec["files"].append({"id": "%s.%d" % (bid, len(rec["files"]) + 1), "path": "summary.txt", "bytes": len(text), "sha256": core.sha256_bytes(text),
                             "class": "general", "step": None, "template": None, "place": "10_bundles/%s" % bid, "member": False})
    rec["stops"] = [audit.open_stop(ws, "receive.py ingest", cause, "bundle %s: %s" % (bid, what), "receive.py ingest", ident) for cause, what in stops]
    moved = register(ws, bid, rec, incoming, args.path)
    facts.store(ws, bid, f)
    pkg.update(state="received", returned={"bundle": bid, "at": rec["received_at"], "manifest_sha256": rec["manifest"]["sha256"]})
    if pkg.get("kit_fix") and str(pkg["kit_fix"]) in ws.audit.get("fixes", {}):
        ws.audit["fixes"][str(pkg["kit_fix"])].setdefault("bundles", []).append(rec["manifest"]["sha256"])
    ws.save()
    rec["new_anomalies"] = len(facts.mark(ws, bid))
    import indicators
    _rows, hits, late, _limit = indicators.run(ws, bid)
    rec["new_anomalies"] += len(hits)
    rec["indicators"] = {"hits": len(hits), "after_eviction": late}
    trial = ws.audit.get("trial")
    if trial and trial.get("confirmed"):
        core.append_state(TRIED_ON, TRIED_COLUMNS, {
            "kit_sha256": pkg["kit_sha256"], "os_release": rec["os_release"], "real_kernel": rec["real_kernel"],
            "shell": facts.text((b.run["one"].get("bash", "") if b.run else "").encode("ascii")), "language_mode": "-", "ui_language": "-",
            "security_product": ws.answer("security-products"), "role": ticket["role"], "session_kind": ws.answer("privilege-path"),
            "group": trial.get("group"), "manifest_sha256": rec["manifest"]["sha256"], "audit_id": ws.audit["audit_id"],
            "workspace": ws.path, "date": rec["received_at"][:10]})
    ids.append(bid)
    report(rec, got, len(expected), moved, mode)
    return 0


def signs(rec: dict, judged: dict, clock: dict, b) -> list:
    """[(cause, what)]: the stop conditions this intake can see. what holds step ids, closed words and counts only."""
    out = []
    for cause in ("gate-line", "host-untrusted"):
        rows = ["%s (%s)" % (g["gate"], g["shows"]) for g in rec["gates"] if g["result"] == "differs" and g["cause"] == cause]
        if rows:
            out.append((cause, "gate lines that differ from the step card: " + ", ".join(rows)))
    found = []
    if judged["between"] or judged["gap"]:
        found.append("no record between two recorded steps: %s" % (", ".join(judged["between"][:20]) or "a gap in the sequence numbers"))
    if rec["changed_before_pack"]:
        found.append("%d file(s) changed between the run and the pack" % len(rec["changed_before_pack"]))
    if clock.get("backwards"):
        found.append("the host's clock moved backwards during the run")
    if found:
        out.append(("analyst-gate", "; ".join(found)))
    failed = [re.match(r"FAILED: ([a-z-]+(?: [a-z]+(?=[ ]|$))?)", ln) for ln in (_screen(b, "FAILED:") if b.run else [])]
    words = [m.group(1) if m else "?" for m in failed]
    # A run that merely did not end, or a pack that was refused, is no sign of somebody on the host.
    if any(w.split(" ")[0] not in ("ended", "pack", "space", "out", "host-busy") for w in words):
        out.append(("failed-line", "the run ended with a FAILED: line (%s)" % ", ".join(words)))
    return out


def register(ws, bid: str, rec: dict, incoming: str, archive: str) -> int:
    """Move the tree to its place, read-only, the restricted files out of it, and keep the archive."""
    if rec["archive_kept"]:
        # The original as it came, beside the restricted files because it holds them too; no reader opens it.
        kept = ws.at(rec["archive_kept"])
        core.make_dir(os.path.dirname(kept))
        if not os.path.lexists(kept):
            shutil.copyfile(archive, kept + ".tmp")
            os.chmod(kept + ".tmp", 0o400)
            os.replace(kept + ".tmp", kept)
        with open(kept, "rb") as fh:
            if view.sha256_file(fh) != rec["archive_sha256"]:
                raise core.Refused("the archive changed while it was taken in; its copy is %s" % rec["archive_kept"])
    moved = 0
    for f in rec["files"]:
        if not f["member"]:
            continue
        at = os.path.join(incoming, "raw", f["path"])
        os.chmod(at, 0o400)
        if f["place"].startswith("11_restricted"):
            target = ws.at(f["place"], f["path"])
            core.make_dir(os.path.dirname(target))
            os.replace(at, target)
            moved += 1
    core.write_file(os.path.join(incoming, "intake.json"), core.dump_json(rec), read_only=True)
    os.replace(incoming, ws.at("10_bundles", bid))
    return moved


def report(rec: dict, got: dict, expected: int, moved: int, mode: str) -> None:
    def line(label, value):
        print("%-20s%s" % (label, value))

    def count(words):
        return ", ".join("%s %d" % (w, words.count(w)) for w in dict.fromkeys(sorted(words))) or "none"
    m, gates = rec["manifest"], rec["gates"]
    words = [s["status"] for s in rec["steps"]]
    ended = [w for w in words if w not in ("interrupted", "not-run", "no-record")]
    load = next((g["shows"] for g in gates if g["gate"] == "load"), "no line")
    line("receive.py ingest", "bundle %s (%s) as %s" % (rec["name"], rec["form"], rec["bundle"]))
    line("members", "%d copied by the script's own loop" % len(got["files"]))
    line("manifest", "%d rows (%s, %s): match in both directions; hashed again locally: %d" % (m["rows"], m["kind"], m["algorithm"], len(got["files"]))
         if m["manifest"] else "none on the host; every file was hashed here for the first time")
    line("reported hash", rec["reported_hash"])
    line("custody", "custody-gap: " + ", ".join(rec["custody_gap"]) if rec["custody_gap"] else "no gap")
    line("nonce", "issued here for stage %s, package %s; not received before: match" % (rec["stage"], rec["package"]))
    line("kit; runner file", "%s; %s" % (rec["kit"]["kit"], rec["kit"]["runner"]))
    line("account", {True: "as consent C3 says", False: "DIFFERS from consent C3", None: "not compared"}[rec["account"]["same"]])
    line("gate lines", "%d as expected, %d reported, %d missing, %d DIFFER%s; load: %s" % (
        *(sum(g["result"] == r for g in gates) for r in ("as-expected", "reported", "missing", "differs")),
        "".join(" [%s %s]" % (g["gate"], g["shows"]) for g in gates if g["result"] == "differs"), load))
    c = rec["clock"]
    line("clock", "start reading %s, end reading %s; host error %s; bracket %s%s" % (
        "present" if c["start_reading"] else "absent", "present" if c["end_reading"] else "absent",
        "unknown" if c["error_seconds"] is None else "%+d s" % c["error_seconds"], c["bracket"],
        "".join("; FLAG " + x for x in c["flags"] + ["uptime and clock parted by %s s" % c.get("parted_seconds")] * bool(c.get("parted")))))
    line("run", "INCOMPLETE: " + ", ".join(rec["incomplete"]) if rec["incomplete"] else "complete")
    line("steps", "%d expected; %d ended, %d interrupted, %d not-run, %d without a record between two others" % (
        expected, len(ended), words.count("interrupted"), words.count("not-run"), words.count("no-record")))
    line("end records", count(ended))
    line("skipped (load)", "%s; log parts left out: %d" % (", ".join(x["step"] for x in rec["skipped_load"]) or "0", len(rec["logs_left_out"])))
    line("left running", "%d reported" % rec["left_running"])
    line("withheld", ", ".join(sorted({w["step"] for w in rec["withheld"].values()})) or "none")
    i = rec["identity"]
    line("host", "%s, against %s; %s; anchors: %s" % (i["class"], i["against"], ", ".join("%s %s" % x for x in i["inputs"].items()), i["grade"]))
    q = rec.get("qualifying")
    if q:
        line("qualifying probe", "steps collected %(collected)d of %(of)d; skipped (load) %(skipped_load)d; skipped (budget) %(skipped_budget)d" % q["counts"]
             + "; counts against it: %s" % (", ".join("%s %s" % (x["step"], x["status"]) for x in q["counts_against"]) or "nothing"))
    line("archive", "%s, SHA-256 %s" % (rec["archive_kept"], rec["archive_sha256"]) if rec["archive_kept"] else "none: a folder was taken in")
    line("restricted", "%d files moved to 11_restricted/ (mode %s)" % (moved, mode))
    line("qualifiers", ", ".join(rec["qualifiers"]) or "none")
    line("indicators", "%d with a hit%s" % (rec["indicators"]["hits"], "; after the ways in were said to be shut: %s" % ", ".join(rec["indicators"]["after_eviction"])
                                            if rec["indicators"]["after_eviction"] else ""))
    line("anomalies", "%d new; read them with facts.py show anomalies" % rec["new_anomalies"])
    line("written", "10_bundles/%s/ (read-only), its intake record, 20_facts/%s/" % (rec["bundle"], rec["bundle"]))
    if rec["stops"]:
        line("STOP", "stop record %s opened; no package is built while it is open" % ", ".join(rec["stops"]))


# ---------------------------------------------------------------- offhost

TIMES = ("collected_at", "disk_captured_at", "live_listing_at", "offline_made_at", "taken_at", "reference_date", "build_date", "period_from", "period_to")
YES_NO = ("memory_included", "quiesced", "exported_then_removed", "sensor_on_host", "produced_on_host")
COMMON = ("source_system", "produced_by", "relation", "how", "collected_at", "collected_clock", "data_produced")
CLOSED = {"relation": ("independent", "owner-side", "remediator"), "how": ("system-export", "tool-output", "screenshot", "typed-note"),
          "reference": ("vendor-package", "package-source", "deployment-source", "gold-image", "earlier-copy")}
LISTS = ("targets", "supports", "covers", "differences", "restored", "identifiers")
REQUIRED = {
    "cross-view-listing": ("live_bundle", "live_step", "live_listing_at", "offline_source", "offline_tool", "offline_made_at", "disk_captured_at", "covers"),
    "known-good-reference": ("reference", "reference_date", "population", "files_without_reference", "differences"),
    "rebuild-record": ("source_image", "image_origin", "build_date", "restored", "done_by"),
    "hypervisor-record": ("snapshot_kind", "memory_included", "quiesced", "taken_at", "exported_then_removed"),
    "monitoring-telemetry": ("sensor", "sensor_on_host", "period_from", "period_to"),
    "log-receiver-export": ("sensor", "sensor_on_host", "period_from", "period_to"),
    "outside-port-test": ("test_source", "test_tool", "test_options", "control_result"),
}
OPTIONAL = ("targets", "supports", "identifiers", "vantage", "sensor_on_host", "produced_on_host", "coverage_control", "title")


def _clean(name: str, value):
    """One field of a record: a closed word, a time, a yes/no, a short text, or a list of such things."""
    if name == "identifiers":
        if not isinstance(value, dict) or set(value) - {"hostname", "machine-id", "host-key", "volume-uuid", "product-uuid", "mac"}:
            raise core.Refused("identifiers: an object with hostname, machine-id, host-key, volume-uuid, product-uuid or mac")
        return {k: [keys.clean_text(x, "identifiers") for x in (v if isinstance(v, list) else [v])] for k, v in value.items()}
    if name in LISTS:
        if not isinstance(value, list) or len(value) > 500 or any(not isinstance(x, (str, dict)) for x in value):
            raise core.Refused("%s is a list" % name)
        if name == "supports" and any(not isinstance(x, str) or not re.fullmatch(r"[A-Z]{1,2}-\d{2,6} [a-z]\d{1,2}", x) for x in value):
            raise core.Refused("supports is a list of an item and its element each, such as \"T-007 r2\"")
        return [{keys.clean_text(k, name, 40): keys.clean_text(v, name) for k, v in x.items()} if isinstance(x, dict)
                else keys.clean_text(x, name) for x in value]
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise core.Refused("%s is one short text" % name)
    if name in TIMES:
        return core.parse_time(str(value)).strftime("%Y-%m-%dT%H:%M:%SZ")
    allowed = CLOSED.get(name) or (("yes", "no") if name in YES_NO else ("outside", "host-originated") if name == "vantage" else None)
    if allowed and value not in allowed:
        raise core.Refused("%s is one of: %s" % (name, ", ".join(allowed)))
    return keys.clean_text(value, name)


def own_names(ws) -> set:
    names = {ws.audit["host_label"], keys.value(ws, "expect-hostname"), keys.value(ws, "connect-name")}
    if keys.newest_bundle(ws):
        names.update(reading.record_of(ws, keys.newest_bundle(ws))["identity"]["identifiers"].get("hostname", []))
    return {n.lower() for n in names if n} | {n.lower().split(".")[0] for n in names if n}


def earliest_activity(ws) -> str:
    starts = [w["from"] for w in brief_in.current(ws).get("windows", []) if w.get("from")]
    return min(starts) if starts else ""


def cmd_offhost(ws, args, ids: list) -> int:
    given = core.parse_json(sys.stdin.buffer.read(1024 * 1024), "the record")
    kind = given.pop("kind", None) if isinstance(given, dict) else None
    if kind not in criteria.OFFHOST_KINDS:
        raise core.Refused("kind is one of: %s" % ", ".join(criteria.OFFHOST_KINDS))
    need = COMMON + REQUIRED.get(kind, ())
    missing, unknown = [k for k in need if given.get(k) in (None, "")], [k for k in given if k not in need + OPTIONAL]
    if missing or unknown:
        raise core.Refused("a %s needs the fields: %s%s" % (kind, ", ".join(need), "; missing: " + ", ".join(missing) if missing else "; one field is none of them"))
    fields = {k: _clean(k, v) for k, v in given.items()}
    start = earliest_activity(ws)
    if kind == "known-good-reference" and fields["reference"] == "earlier-copy" and (not start or fields["reference_date"] >= start):
        raise core.Refused("a copy of the audited machine is a reference only when it was made before the earliest activity of the brief")
    if kind == "rebuild-record" and start and fields["build_date"] <= start:
        raise core.Refused("the build date of a rebuild is later than the earliest activity of the brief")
    system = fields["source_system"].lower()
    forwarded = kind in ("log-receiver-export", "monitoring-telemetry") and fields["sensor_on_host"] == "yes"
    same = system in own_names(ws) or system.split(".")[0] in own_names(ws)
    from_host = same or forwarded or "yes" == fields.get("produced_on_host") or fields.get("vantage") == "host-originated"
    vantage = "host-originated" if from_host else "outside"
    not_accepted = [w for w, true in (("no target mapping", not fields.get("targets") and kind != "criterion-source"),
                                      ("typed-note: counts as reported", fields["how"] == "typed-note")) if true]
    content = core.read_bytes(args.file, 512 * 1024 * 1024)
    register_ = ws.audit.setdefault("offhost", {})
    ident = "OH-%d" % (1 + max([int(i.split("-")[1]) for i in register_ if i.startswith("OH-")] or [0]))
    folder = os.path.join("01_plan", "sources") if kind == "criterion-source" else "30_offhost"
    core.make_dir(ws.at(folder))
    rel = os.path.join(folder, ident + ".data")
    sha = core.write_file(ws.at(rel), content, read_only=True, replace=False)
    register_[ident] = {"id": ident, "kind": kind, "vantage": vantage, "file": rel, "sha256": sha, "bytes": len(content), "fields": fields,
                        "supports": fields.get("supports", []),
                        "not_accepted_because": not_accepted, "registered_at": core.now()}
    core.write_file(ws.at(folder, ident + ".json"), core.dump_json(register_[ident]), read_only=True, replace=False)
    ids.append(ident)
    ws.save()
    print("registered: %s  %s  vantage %s%s  sha256 %s" % (ident, kind, vantage, " (the source system is the audited host)" if same else "", sha))
    for w in not_accepted:
        print("supports no result yet: %s" % w)
    return 0


# ------------------------------------------------------------ pack-folder

def pack_folder(args) -> int:
    """Verify a folder bundle against its manifest and write it as one archive; nothing is added to the tree."""
    name = bundles.top_name(args.folder)
    if not os.path.isdir(args.folder):
        raise core.Refused("this is a file already; ingest takes it as it is")
    target = os.path.join(args.out, name + ".tar.gz")
    if os.path.lexists(target):
        raise core.Refused("%s exists already" % core.escape(target))
    work = tempfile.mkdtemp(prefix="lha-pack-")
    try:
        got = bundles.unpack(args.folder, work, bundles.Limits(view.MAX_EXPANDED * 4, bundles.MAX_FILES))
        b = bundles.read(work, files=got["files"])
        fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=args.out)
        try:
            with os.fdopen(fd, "wb") as fh, gzip.GzipFile("", "wb", fileobj=fh, mtime=0) as gz, \
                    tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tar:
                for rel, (size, _sha) in sorted(got["files"].items()):
                    info = tarfile.TarInfo("%s/%s" % (name, rel))
                    info.size, info.mode = size, 0o600
                    with open(os.path.join(work, rel), "rb") as src:
                        tar.addfile(info, src)
            os.replace(tmp, target)
        except BaseException:
            os.unlink(tmp)
            raise
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("packed: %s" % core.escape(target))
    print("verified against: %s, %d rows" % (b.manifest["manifest"] or "nothing, the folder has no manifest", b.manifest["rows"]))
    print("archive sha256: %s" % hashlib.sha256(core.read_bytes(target, 1 << 40)).hexdigest())
    return 0


# ------------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="receive.py", description="Take in bundles and off-host records.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("expect", help="print the form of the block EXPECT, or take it")
    p.add_argument("tag", nargs="?", metavar="TAG", help="as the step card prints it: 8 hex digits, a hyphen, the stage")
    p.add_argument("--block", action="store_true")
    q = sub.add_parser("ingest", help="take in a bundle: an archive or a folder")
    q.add_argument("path", metavar="PATH")
    q.add_argument("--summary", metavar="FILE", help="the summary file that lay beside the archive")
    r = sub.add_parser("offhost", help="register a record from outside the host; fields as JSON on standard input")
    r.add_argument("file", metavar="FILE")
    s = sub.add_parser("pack-folder", help="turn a folder bundle into one archive")
    s.add_argument("folder", metavar="FOLDER")
    s.add_argument("--out", required=True, metavar="DIR")
    for x in (p, q, r):
        x.add_argument("--workspace", required=True, metavar="DIR")
    args, args_more = ap.parse_known_args(argv)
    args.more = args_more
    if args_more and args.cmd != "expect":
        ap.error("unknown arguments")
    if args.cmd == "pack-folder":
        return pack_folder(args)
    ws = core.Workspace(args.workspace)
    ids, rc = [], 2
    try:
        rc = {"expect": cmd_expect, "ingest": cmd_ingest, "offhost": cmd_offhost}[args.cmd](ws, args, ids)
    except core.Refused:
        rc = 1
        raise
    finally:
        ws.log("receive.py", args.cmd + (" --block" if getattr(args, "block", False) else ""), ids, rc)
    return rc


if __name__ == "__main__":
    sys.exit(core.run_main(main))
