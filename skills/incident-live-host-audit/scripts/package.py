#!/usr/bin/env python3
"""Plan and build one package for one host: what a person signs, what goes to the host, what the operator reads.

  package.py plan    --workspace DIR probe|quick|full|gap [--withhold STEP]... [--retrieve WAY] [--pack-later] [--hours N]
  package.py build   --workspace DIR PACKAGE        (the answer to the BUILD sheet on standard input)
  package.py preview --workspace DIR PACKAGE

plan writes the consent sheet, with the cost preview on it, to a file and
prints it. build repeats every test of plan, takes the
block, and writes the package folder, the step card and the declaration sheet.
A gap package takes the spec that spec.py compose wrote.
preview lists every command the package can start on the host.

  --retrieve operator   the operator copies the archive out of root's folder and pulls it (default)
             admin      the archive is pulled by a logon as root
             stream     nothing is packed on the host; the folder is pulled as one stream
             stay       no file leaves; the summary is read from the screen
  --pack-later          the run does not pack; for a step the owner may still keep back on the day
  --kit-fix N           the kit of field fix N of this audit (kitfix.py), in place of the released one
  --hours N             how long after the build the package can be started, 1 to 168 (default 72)

Without --kit-fix the kit is the one of this skill, and it has to be the released one.
It runs nothing on any host. Exit codes: 0 done, 1 refused, 2 usage or environment error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import argparse        # noqa: E402
import datetime        # noqa: E402
import hashlib         # noqa: E402
import re              # noqa: E402
import secrets         # noqa: E402
import shutil          # noqa: E402

import view            # noqa: E402
from lha import brief_in, bundle, cards, core, fixes, grammar, intake_keys as keys, kit, sheets, wincards   # noqa: E402
from lha.catalogue import Catalogue                                                        # noqa: E402

FORMAT = "lha-package-plan/1"
IDENT = re.compile(r"p-[0-9a-f]{16}\Z")
KINDS = tuple(grammar.MODES)
RETRIEVE = ("operator", "admin", "stream", "stay")
HOURS, MAX_HOURS = 72, 168                   # JUDGEMENT: no source gives the length of the time bracket; the examples use three days
GRACE, GRACE_LONG = 5, 30                    # seconds between the polite signal and the end; the long one for a package tool
MAX_WRITTEN_MIB = 3072                       # written to one host in one audit, archives included
MAX_EARLIER, MAX_HISTORY = 16, 8
MARGIN_DAYS = 30                             # the incident window is widened by this before its start
FILES_PER_STEP, FILES_MORE = 3, 200          # files planned for the stage
PRESERVE_FIXED = 18                          # starts of preservation that copy no log part
HALTING = re.compile(r"(space_left|admin_space_left|disk_full|disk_error):(?i:single|halt)\b")

# One row per tested combination, for one kit and one exact release. Two columns gate the label DRAFT: real_kernel
# and os_release, for the kit of the row. The others are recorded, and a difference is printed.
RECORDED = ("shell", "language_mode", "ui_language", "security_product", "role", "session_kind")
TESTED_COLUMNS = ("kit_sha256", "os_release", "real_kernel") + RECORDED + ("stage_kind", "seconds", "starts", "output_kib", "date", "evidence")


# -------------------------------------------------------------- tested on

def tested_rows(path: str = None) -> list:
    """The shipped table of tested combinations; it lies outside the kit, so a new row changes no kit hash."""
    path = path or os.path.join(core.ASSETS, "tested-on.tsv")
    rows = core.read_tsv(path)
    with open(path, encoding="utf-8") as fh:
        head = next(ln for ln in fh if not ln.startswith("#")).rstrip("\n").split("\t")
    if tuple(head) != TESTED_COLUMNS or any(r["real_kernel"] not in ("yes", "no") for r in rows):
        raise core.Environment("tested-on.tsv has not the columns or the words this release reads")
    return rows


def counting_row(rows: list, kit_hash: str, release: str):
    """The row that lifts the label DRAFT: made with this kit, on this exact release, on a real kernel."""
    return next((r for r in rows if release and r["kit_sha256"] == kit_hash and r["os_release"] == release and r["real_kernel"] == "yes"), None)


def tried_rows(kit_hash: str, release: str) -> list:
    """Rows a declared trial of this user left, for this kit and release, where the trial's workspace still holds the bundle.

    They stand beside consent C7 as information and lift nothing. A row typed in by hand has no such bundle.
    """
    path = os.path.join(core.state_dir(), "tried-on.local.tsv")
    if not release or not os.path.lexists(path):
        return []
    out = []
    for r in core.read_tsv(path):
        if r.get("kit_sha256") != kit_hash or r.get("os_release") != release:
            continue
        folder, found = os.path.join(r.get("workspace", ""), "10_bundles"), False
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            record = os.path.join(folder, name, "intake.json")
            if os.path.lexists(record):
                found = found or core.read_json(record)["manifest"]["sha256"] == r.get("manifest_sha256")
        if found:
            out.append({"audit": r.get("audit_id", "-"), "group": r.get("group", "-"), "manifest": r["manifest_sha256"], "day": r.get("date", "-")[:10]})
        else:
            sys.stderr.write("note: a row of tried-on.local.tsv is not used, no workspace holds its bundle\n")
    return out


# ------------------------------------------------- what the workspace says

def _bundle_of(p: dict) -> str:
    back = p.get("returned")
    return str((back.get("bundle") if isinstance(back, dict) else back) or "") if p.get("state") == "received" else ""


def probe_bundles(ws) -> list:
    """(package id, bundle id, intake record) of every received probe, the newest first."""
    out = []
    for ident, p in ws.audit["packages"].items():
        b = _bundle_of(p)
        if p.get("kind") == "probe" and b:
            out.append((ident, b, _intake(ws, b)))
    return sorted(out, key=lambda x: str(ws.audit["packages"][x[0]].get("built_at")), reverse=True)


def identity(ws) -> dict:
    """Host name and exact release as the newest received bundle gave them, or {}."""
    b = keys.newest_bundle(ws)
    path = ws.at("20_facts", b, "identity.tsv") if b else ""
    if not b or not os.path.lexists(path):
        return {}
    rows = core.read_tsv(path)
    return {"hostname": rows[0].get("hostname", ""), "release": " ".join(x for x in (rows[0].get("os_id"), rows[0].get("release")) if x)} if rows else {}


def place_of(ws, kind: str) -> dict:
    """What the newest bundle says of the filesystem that takes the output, or {} before the probe."""
    b = keys.newest_bundle(ws)
    info, space = (ws.at("10_bundles", b, "raw", *n) if b else "" for n in (("RUNINFO.txt",), ("raw", "run-space0.out")))
    if not b or not os.path.lexists(info) or not os.path.lexists(space):
        return {}
    gates = {g["gate"]: g for g in bundle.parse_runinfo(core.read_bytes(info, bundle.MAX_CONTROL))["gates"]}      # the last audit line wins
    m = re.match(rb"(\d{1,15}) (\d{1,9}) (\d{1,15}) (\d{1,15}) ", core.read_bytes(space, 65536))
    if "workdir" not in gates or not m:
        return {}
    # OPEN(C): the row i-space prints no size of the filesystem, so the percentage part of the floor is known on the host only.
    free, block, inodes, _all_inodes = (int(x) for x in m.groups())
    free_kib, figures = free * block // 1024, grammar.STAGE_FIGURES[kind]
    cap = figures["max-out-kib"] + figures["max-preserve-kib"]
    floor = cards.FLOOR_KIB.get(kind, cards.FLOOR_LATER_KIB)
    audit = gates.get("audit") if gates.get("audit", {}).get("log-fs") == "same" else None
    left = audit["space-left"] if audit else ""
    if re.fullmatch(r"\d{1,9}", left):
        floor = max(floor, int(left) * 1024 + cap + cap // 10)
    mount = gates["workdir"]["mount"]
    holds = (["system"] if mount == "/" else []) + (["audit-log"] if audit else [])
    return {"mount": mount, "type": gates["workdir"]["type"], "free_mib": free_kib // 1024, "free_inodes": inodes,
            "holds": holds, "audit": {"actions": audit["actions"], "space_left": left, "admin_space_left": audit["admin-space-left"]} if audit else None,
            "halting": bool(audit and HALTING.search(audit["actions"])), "floor_mib": floor // 1024, "need_mib": (2 * cap + floor) // 1024,
            "at": _intake(ws, b).get("received_at", "-"), "bundle": b}


def written_mib(ws) -> int:
    """MiB that the runs of this audit wrote to the host: the folder and its archive of each received bundle, the caps of the others."""
    total = 0
    for p in ws.audit["packages"].values():
        b = _bundle_of(p)
        if b:
            for base, _dirs, files in os.walk(ws.at("10_bundles", b, "raw")):
                total += 2 * sum(os.lstat(os.path.join(base, f)).st_size for f in files)
        elif (p.get("returned") or {}).get("reason") != "never-started":
            figures = grammar.STAGE_FIGURES[p["kind"]]
            total += 2 * 1024 * (figures["max-out-kib"] + figures["max-preserve-kib"])
    return -(-total // 1048576)


# --------------------------------------------------------------- refusals

def refuse_state(ws, kind: str) -> None:
    """What the state of the audit has to be before any package is planned or built; every refusal is one line."""
    import audit
    a = ws.audit
    end = keys.value(ws, "authorisation-end")
    if end and core.parse_time(end) <= core.utcnow():
        raise core.Refused("the owner's authorisation (C1) ended at %s" % end)
    for ident in audit.open_stops(ws):
        if not a["stops"][ident].get("continued"):
            raise core.Refused("stop record %s is open; no package is built until it is closed or continued under consent C13 (audit.py continue)" % ident)
    missing = keys.missing_for(ws, kind)
    if any(i == "person ir-contact" for i, _t in missing):
        raise core.Refused("the incident-response contact is missing: nobody is named to tell when collection must stop")
    if missing:
        raise core.Refused("%d answer(s) are missing, first: %s (audit.py questions)" % (len(missing), missing[0][0]))
    system = keys.value(ws, "os-family")
    if system not in ("linux", "windows"):
        raise core.Refused("this release has a collector for Linux and for Windows only")
    if (keys.value(ws, "privilege-path") == "elevated") != (system == "windows"):
        raise core.Refused("privilege-path is elevated on a Windows host, and sudo or su on a Linux host")
    for ident, p in a["packages"].items():
        if p.get("state") not in ("received", "not-returned"):
            raise core.Refused("package %s was issued and has not come back; receive its bundle, or record why it did not return (audit.py close-visit)" % ident)
        if not audit.visit_closing(ws, ident):
            raise core.Refused("the visit of package %s is not closed (audit.py close-visit)" % ident)
    # Consent C11 passes a ceiling by one round each time; a ceiling is never raised for good.
    passed = {k: sum(1 for x in a["limits"] if x["kind"] == k) for k in ("packages", "written")}
    used, most = keys.packages_counted(ws), MAX_WRITTEN_MIB + passed["written"] * MAX_WRITTEN_MIB // keys.CEILINGS["packages"]
    if used >= keys.CEILINGS["packages"] + passed["packages"]:
        raise core.Refused("%d packages were issued for this host, the ceiling of an audit; going on needs consent C11 (audit.py limit --ceiling packages)" % used)
    if written_mib(ws) >= most:
        raise core.Refused("the runs of this audit wrote %d MiB to the host already, the ceiling of an audit; going on needs consent C11 "
                           "(audit.py limit --ceiling written)" % written_mib(ws))
    if kind != "probe":
        if not probe_bundles(ws):
            raise core.Refused("the probe was not read: no probe bundle of this host was received")
        if not identity(ws):
            raise core.Refused("the probe was not read: the facts of the newest bundle are not parsed (facts.py parse)")


def refuse_kit(release, fix=None) -> None:
    import lint_kit
    if fix and core.OS == "windows":
        raise core.Refused("a field fix is made for the Linux kit only")
    release.check_files(fix["kit_sha256"] if fix else "")
    lint_kit.require(release, bool(fix))


def qualifying_probe(ws, kit_hash: str) -> dict:
    """The probe that a heavier package of a DRAFT kit rests on, or a refusal that names the one test that is not met.

    receive.py wrote the facts to the intake record; the decision is made here, from
    the package's own record and never from what the host echoed.
    """
    newest = _intake(ws, keys.newest_bundle(ws))
    why = []
    for ident, b, record in probe_bundles(ws):
        facts, name = record.get("qualifying") or {}, "the probe %s" % b
        states = [s for s in facts.get("counts_against", []) if ws.answer("step-state-of-host:" + s["step"]) == "host"]
        against = [s for s in facts.get("counts_against", []) if s not in states]
        if ws.audit["packages"][ident].get("kit_sha256") != kit_hash:
            why.append("%s answers package %s, which was built with another kit" % (name, ident))
        elif facts.get("package") not in (None, ident):
            why.append("%s does not answer a probe package of this workspace" % name)
        elif against:
            why.append("%s does not count: step %s ended %s" % (name, core.escape(against[0]["step"]), core.escape(against[0]["status"])))
        elif record.get("incomplete") or not facts.get("complete"):
            why.append("%s is marked incomplete (%s)" % (name, core.escape(", ".join(record.get("incomplete") or ["no record of the tests"]))[:200]))
        elif not facts.get("reached_epilogue"):
            why.append("%s did not reach the end of its run" % name)
        elif facts.get("host_class") != "same-instance":
            why.append("%s was not classified as coming from this host, the same instance" % name)
        elif not facts.get("os_release") or facts["os_release"] != newest.get("os_release"):
            why.append("%s names another exact OS release than the newest bundle of this host" % name)
        else:
            counts = facts["counts"]
            return {"package": ident, "bundle": b, "manifest": facts["manifest_sha256"], "release": facts["os_release"],
                    "accepted": [{"step": s["step"], "status": s["status"]} for s in states], "collected": counts["collected"], "counted": counts["of"],
                    "skipped_load": counts["skipped_load"], "skipped_budget": counts["skipped_budget"]}
    raise core.Refused("this kit is DRAFT for this host, and a package heavier than a probe needs a qualifying probe: "
                       + (why[0] if why else "no probe bundle was received"))


def _intake(ws, b: str) -> dict:
    path = ws.at("10_bundles", b, "intake.json") if b else ""
    return core.read_json(path) if b and os.path.lexists(path) else {}


# ------------------------------------------------------- the ticket values

def stage_of(ws, kind: str) -> str:
    if kind == "gap":
        return "s2-%d" % (1 + sum(p.get("kind") == "gap" for p in ws.audit["packages"].values()))
    return "s0" if kind == "probe" else "s1"


def folders_of(ws, stage: str) -> dict:
    """Where the package and its output lie on the host. A folder that an earlier package was given is never given again."""
    work, issued = keys.value(ws, "work-directory"), ws.audit["packages"].values()
    n = 1 + sum(p.get("stage") == stage for p in issued)
    name = stage if n == 1 else "%s-%d" % (stage, n)
    earlier = [f for p in issued for f in (p.get("folder"), p.get("out")) if f]
    listed = [] if core.OS == "windows" else [f for f in earlier if grammar.under(f, work)][-MAX_EARLIER:]
    sep = "\\" if core.OS == "windows" else "/"
    return {"work": work, "name": name, "package": sep.join((work, name)), "out": sep.join((work, "out-" + name)), "later": bool(issued),
            "earlier": listed, "earlier_left_out": [f for f in earlier if f not in listed]}


def month_start(day: str, back: int) -> str:
    t = datetime.date(int(day[:4]), int(day[5:7]), int(day[8:10])) - datetime.timedelta(days=back)
    return t.strftime("%Y-%m-01T00:00:00Z")


def yes_no(ws, key: str) -> str:
    """The ticket has no word for "unknown": "no" is the declaration under which a stricter host stops the run."""
    return "yes" if keys.value(ws, key) == "yes" else "no"


def ticket_values(ws, kind: str, stage: str, folders: dict, plan_in_force: dict, spec, release, options: dict) -> dict:
    """Every value of the ticket that is known before the build: all but the nonce and the time bracket."""
    import spec as spec_check
    figures, load, labels, host = grammar.STAGE_FIGURES[kind], keys.load_keys(ws, kind), keys.ticket_labels(ws), identity(ws)
    delcopy = kind == "probe" and keys.value(ws, "probe-c8") == "yes" and keys.value(ws, "probe-c10") == "yes"
    counts = release.starts(spec, kind, delcopy=delcopy, earlier=bool(folders["earlier"]), max_load_wait=load["max-load-wait"])
    preserve, limit = figures["max-preserve-kib"], keys.value(ws, "transfer-limit-mib")
    if preserve and limit != "none":
        preserve = max(0, min(preserve, limit * 1024 - figures["max-out-kib"]))
    big_logs = kind == "probe" and keys.value(ws, "heavy-probe-logs") == "yes" and preserve
    since, history = spec_check.shipped_default("preserve-since", core.now()), []
    # OPEN(C): only a probe reads these two on the host, so a later ticket carries the default and no value of the incident.
    windows = core.OS == "windows"                      # there every stage reads it: what changed, and the events, since then
    if kind == "probe" and keys.value(ws, "probe-c8") == "yes" or windows and ws.answer("probe-c8") != "no":
        window = plan_in_force["frozen"].get("window")
        since = month_start(window["value"], MARGIN_DAYS) if window else since
        history = [] if windows else sorted(a for a in spec_check._artefacts(ws, "account") if grammar.is_type("name", a))[:MAX_HISTORY]
    values = {
        "case": labels["case"][0], "host": labels["host"][0], "expect-hostname": keys.value(ws, "expect-hostname") if kind == "probe" else host["hostname"],
        "stage": stage, "mode": kind, "role": keys.value(ws, "role-list"), "plan": plan_in_force["hash"], "spec": core.sha256_bytes(spec.data),
        "spec-bytes": len(spec.data), "kit-version": core.SKILL_VERSION, "kit": release.hash, "withhold": options["withhold"],
        "declared": ["audit-halt:" + yes_no(ws, "declared-audit-halt"), "exec-audit:" + yes_no(ws, "declared-exec-audit")]
                    + ["preload:" + x for x in keys.value(ws, "declared-preload") or []],
        "max-wall": figures["max-wall"], "max-starts": counts["max_starts"], "max-timer-starts": counts["max_timer_starts"],
        "max-preserve-starts": figures["max-preserve-starts"], "max-steps": len(spec.steps), "max-out-kib": figures["max-out-kib"],
        "max-read-kib": release.read_kib(spec, kind), "max-preserve-kib": preserve, "preserve-since": since, "preserve-days": 30,
        "gap-days": keys.value(ws, "gap-days"), "central-logs": yes_no(ws, "central-logs"), "earlier": folders["earlier"], "history-of": history,
        "max-log-kib": preserve if big_logs else 262144, **load}
    offset = clock_offset(ws)
    if offset is not None:
        values["clock-offset"] = "%+d" % offset
    return values


def clock_offset(ws):
    """The host's clock less the trusted one, in seconds, by the newest bundle that knows it; None where none does."""
    known = [p for p in ws.audit["packages"].values() if _bundle_of(p)]
    for p in sorted(known, key=lambda p: str(p.get("built_at")), reverse=True):
        error = (_intake(ws, _bundle_of(p)).get("clock") or {}).get("error_seconds")
        if error is not None:
            return error
    return None


# ------------------------------------------------------ what the plan says

def outside_items(plan_in_force: dict) -> list:
    """Items that a listing from outside the running system, or a rebuild record, would decide."""
    wanted = {"cross-view-listing", "rebuild-record"}
    return [r["id"] for r in plan_in_force["rows"] if not r.get("withdrawn")
            and any(wanted & set(e.get("offhost") or []) and e.get("on_host") != "yes" for e in r["elements"])]


def spec_of(release, kind: str, role: str, data=None, fix=None):
    """The shipped spec of a package kind, or the composed one that was handed in."""
    if data is not None:
        spec = grammar.parse_spec(data, release, mode=kind)
        if spec.kit_fix != (fix and fix["n"]):
            raise core.Refused("this spec was composed for %s; it is built only with that kit" % ("field fix %d" % spec.kit_fix if spec.kit_fix else "the released kit"))
        return spec
    names = [n for n in ("%s-%s" % (kind, role), kind) if "specs/%s.spec" % n in release.data]
    if not names:
        raise core.Refused("a gap package needs a composed spec, and this release does not compose one" if kind == "gap"
                           else "the kit of this release holds no spec for a %s package" % kind)
    return grammar.parse_spec(release.data["specs/%s.spec" % names[0]], release, mode=kind)


def facts_of_steps(release, spec, kind: str, order: list) -> dict:
    """What the sheet says of the steps: classes, side effects, programs, what waits and what never waits."""
    group = {i: g for i, (g, _s) in kit.fixed_steps().items()}
    held = [s.id for s in order if s.id == "keep-logs" or release.heavy(s) != "no"] if core.OS == "windows" else [s.id for s in order if s.id in ("keep-ju", "keep-j", "keep-logs", "keep-derived")] if kind == "probe" else [s.id for s in spec.steps]
    effects, categories, programs = {}, {}, set()
    for s in order:
        row = release.templates[s.template]
        for name, (cell, measured) in row.effects.items():
            if cell.startswith("yes"):
                e = effects.setdefault(name.replace("_", "-"), {"templates": [], "measured": True})
                e["templates"] += [row.id] if row.id not in e["templates"] else []
                e["measured"] = e["measured"] and measured != "not measured"
        if s.serves.startswith("B-"):
            c = categories.setdefault(s.serves, {"id": s.serves, "classes": [], "steps": []})
            c["steps"].append(s.id)
            cls = row.cls.split("(")[0]
            c["classes"] += [cls] if cls not in c["classes"] and cls != "-" else []
        programs.update(p for p in row.value("program", s.params).split(",") if p not in ("", "-"))
    # the logon and sudo write into the log whatever the steps are
    effects.setdefault("writes-into-log", {"templates": ["logon" if core.OS == "windows" else "sudo, su"], "measured": False})
    programs |= {"powershell.exe"} if core.OS == "windows" else {"stat", "sleep", "renice", "ionice", "tar", "gzip", "bash", "env"}
    classes = {s.id: release.data_class(s.template, s.params.get("path")) or release.templates[s.template].cls for s in order}
    readers = [s.id for s in order if s.id not in held and (s.template in cards.PROCESS_READERS or s.params.get("set") in ("k-tcp", "k-udp"))]
    return {
        "held": held, "never_held": readers, "no_deadline": [s.id for s in order if release.deadline(s) is None],
        "restricted": [i for i, c in classes.items() if c.split("(")[0] not in ("general", "config", "-")],
        "effects": [dict(e, **{"class": n}) for n, e in sorted(effects.items())], "templates": sorted({s.template for s in order}),
        "categories": [dict(c, classes=c["classes"] or ["general"]) for _i, c in sorted(categories.items())], "programs": sorted(programs),
        "services": [name for name in ("auditctl", "unit-states", "fwd-zones") if any(s.template == name for s in order)],
        "records": {"start": sum(group.get(s.id) == "start" for s in order), "prelude": sum(group.get(s.id) == "prelude" for s in order),
                    "spec": len(spec.steps), "preserve": sum(group.get(s.id) in ("preserve", "granted") for s in order),
                    "end": sum(group.get(s.id) in ("epilogue", "earlier", "end") for s in order)}}


def heavy_of(ws, release, spec, found) -> tuple:
    """(heavy steps of the package with what they read, steps whose weight only the host knows)."""
    steps, heavy, by_host = {s.id: s for s in spec.steps}, [], []
    for h in found.heavy:
        if not h["applied"]:
            by_host.append(h["step"])
            continue
        s = steps[h["step"]]
        target = next((str(s.params[t]) for t in grammar.TARGETS if t in s.params), "-")
        heavy.append({"step": s.id, "reads": cards.quoted(target) if "path" in s.params else target, "deadline": release.deadline(s) or 0,
                      "cap_kib": release.cap_kib(s) or 0, "opt_in_by": keys_entry(ws, "heavy-steps:" + s.base).get("by", "-")})
    return heavy, by_host


def keys_entry(ws, key: str) -> dict:
    rows = ws.intake.get("answers", {}).get(key)
    return rows[-1] if rows else {}


# --------------------------------------------------------------- consents

def snapshot(ws) -> dict:
    """The copy of the host that exists, against the one that is recommended."""
    have, state = keys.value(ws, "snapshot-kind"), keys.value(ws, "snapshot-state") or "taken"
    return {"wanted": brief_in.snapshot_advice(ws)["kind"], "have": have, "state": state}


def consents_of(ws, p: dict, findings, plan_in_force: dict, probe, delcopy: bool) -> list:
    """Every consent the sheet lists, in the order of the block, each with the values that make its object."""
    v = lambda key: keys.value(ws, key)                                     # noqa: E731
    told, answer = v("monitoring-told"), keys.entry(ws, "owner-word")
    out = [
        ("C1", "audit", {"owner": p["people"]["owner"], "form": v("authorisation-form"), "reference": v("authorisation-reference"), "end": v("authorisation-end"),
                         "scope": v("authorisation-scope") or "", "word": v("owner-word"), "by": answer.get("by", "-")}),
        ("C2", "audit", {"told": told, "reference": v("change-reference") if told == "yes" else "", "contact": v("monitoring-contact") if told == "yes" else "",
                         "why": "" if told == "yes" else v("monitoring-not-told-because"), "exec_audit": v("declared-exec-audit"),
                         "audit_halt": v("declared-audit-halt")}),
        ("C3", "audit", {"kind": p["access"]["kind"], "account": p["access"]["account"], "privilege": p["access"]["privilege"], "home": p["access"]["home"],
                         "home_assumed": not v("account-home"), "exception": v("account-exception") or "" if "account-exception" in keys.KEYS
                         and keys.applies(ws, keys.KEYS["account-exception"]) else ""}),
    ]
    snap = snapshot(ws)
    if snap["have"] != snap["wanted"] or snap["state"] != "taken":
        out.append(("C4", "audit", dict(snap, items=outside_items(plan_in_force))))
    out.append(("C12", "audit", {"mode": v("processing-mode"), "service": v("processing-service"), "machine": v("processing-machine"),
                                 "agreed_by": v("processing-agreed-by"), "transcripts": v("transcript-retention-days")}))
    place = p["place"]
    if not place or place["holds"]:
        out.append(("C5", "package", {"place": {k: place[k] for k in place if k != "at"}}))
    noexec = [i for i in p["failed_lines"] if i[1].startswith("FAILED: workdir noexec")]
    if noexec:
        out.append(("C6", "package", {"package": noexec[-1][0]}))
    if p["kit"]["draft"]:
        out.append(("C7", "package", {"release": p["os"]["release"], "stated": p["os"]["stated"], "probe": probe}))
    if findings.c8 or delcopy:
        out.append(("C8", "package", {"values": [[r["where"], r["name"], str(r["value"])] for r in findings.c8], "delcopy": delcopy}))
    if p["c10"]:
        out.append(("C10", "package", {"steps": p["c10"]}))
    ways = [w for w in ("in", "back") if p["channels"][w]["encrypts"] == "no"]
    if ways:
        out.append(("C16", "package", {"ways": ways, "channels": [p["channels"][w]["name"] for w in ways]}))
    first = {}
    for c in ws.audit["consents"]:
        first.setdefault(c["id"], c["taken_at"])
    return [{"id": i, "scope": scope, "values": values, "given": first.get(i) if scope == "audit" else None} for i, scope, values in out]


# ------------------------------------------------------------------- plan

def options_of(kind: str, withhold=(), retrieve: str = "operator", pack_later: bool = False, hours: int = HOURS, kit_fix=None) -> dict:
    if retrieve not in RETRIEVE:
        raise core.Refused("--retrieve is one of: %s" % ", ".join(RETRIEVE))
    if not 1 <= hours <= MAX_HOURS:
        raise core.Refused("--hours is a whole number from 1 to %d" % MAX_HOURS)
    out = {"withhold": sorted(set(withhold)), "retrieve": retrieve, "pack_later": bool(pack_later), "hours": hours}
    return dict(out, kit_fix=str(kit_fix)) if kit_fix else out


def prepare(ws, kind: str, options: dict, release=None, spec_data=None, provenance=None) -> tuple:
    """(p, spec, kit): every test before a package, and every value of it that is known before the build. Writes nothing."""
    import plan as plans
    import spec as spec_check
    if kind not in KINDS:
        raise core.Refused("a package is one of: %s" % ", ".join(KINDS))
    fix = fixes.record(ws, options["kit_fix"]) if options.get("kit_fix") else None
    release = release or (fixes.load(ws, fix["n"]) if fix else kit.load())
    refuse_kit(release, fix)
    in_force = plans.in_force(ws)
    refuse_state(ws, kind)
    stage, now = stage_of(ws, kind), core.utcnow()
    folders, os_now = folders_of(ws, stage), identity(ws).get("release", "")
    spec = spec_of(release, kind, keys.value(ws, "role-list"), spec_data, fix)
    if spec.stage != stage:
        raise core.Refused("the spec is of stage %s and this package is of stage %s" % (spec.stage, stage))
    values = ticket_values(ws, kind, stage, folders, in_force, spec, release, options)
    delcopy = kind == "probe" and keys.value(ws, "probe-c8") == "yes" and keys.value(ws, "probe-c10") == "yes"

    # the figures: one above its ceiling is refused and never lowered in silence
    earlier, ceilings = bool(folders["earlier"]), grammar.CEILINGS[kind]
    counts = release.starts(spec, kind, delcopy=delcopy, earlier=earlier, max_load_wait=values["max-load-wait"])
    for key, text in (("max-starts", "program starts (the expected %d plus one quarter)" % counts["expected"]), ("max-timer-starts", "timer starts")):
        if values[key] > ceilings[key]:
            raise core.Refused("%s of this package: %d, above the ceiling of a %s package, %d" % (text, values[key], kind, ceilings[key]))
    for total, ids in release.stretches(spec, kind, delcopy):
        if 4 * total > values["max-out-kib"]:
            raise core.Refused("the output caps from step %s to step %s add up to %d KiB, more than a quarter of the write budget between two size checks"
                               % (ids[0], ids[-1], total))

    order = release.order(spec, kind, delcopy, earlier)
    known = {s.id.split(".")[0] for s in order if not s.id.startswith("run-")}
    for step in options["withhold"]:
        if step not in known:
            raise core.Refused("no step %s in this package, so its output cannot be withheld" % core.escape(step[:40]))
    if core.OS == "windows" and (options["withhold"] or options["pack_later"] or options["retrieve"] not in ("operator", "stay")):
        raise core.Refused("on Windows the collector packs by itself and withholds nothing: --withhold, --pack-later, --retrieve admin and stream are for Linux")
    if options["retrieve"] == "stream":
        if options["withhold"] or options["pack_later"]:
            raise core.Refused("a withheld output leaves the folder only when the run is packed, so it cannot go with --retrieve stream")
        if keys.value(ws, "privilege-path") != "sudo" or keys.value(ws, "channel-back") != "ssh-copy":
            raise core.Refused("--retrieve stream needs ssh-copy as the way back and sudo on the host")
    if options["retrieve"] == "admin" and keys.value(ws, "channel-back") != "ssh-copy":
        raise core.Refused("--retrieve admin needs ssh-copy as the way back")
    if keys.value(ws, "channel-back") == "none" and options["retrieve"] != "stay":
        raise core.Refused("the way back is \"none\": plan the package with --retrieve stay")

    place = place_of(ws, kind)
    if place.get("halting"):
        raise core.Refused("the output would lie on the filesystem of the audit log, and an action of the audit daemon halts the host; "
                           "no consent lifts that: another volume, or a change by the owner")
    lines = [(key.split(":", 1)[1], r["value"]) for key, rows in ws.intake["answers"].items() if key.startswith("failed-line:") for r in rows]
    own_place = bool(place) and not place["holds"]
    # the ticket is checked as a dict, so a value that breaks a rule is refused here and not on the host
    first = spec_check.check(spec, release, ws, dict(values, built=core.now()), kind, provenance=provenance)
    grants = set(first.grants) | ({"C8", "C10:p-delcopy"} if delcopy else set()) | (set() if own_place else {"C5"})
    row = None if fix else counting_row(tested_rows(), release.hash, os_now)
    grants |= (set() if row else {"C7"}) | ({"C6"} if any(t.startswith("FAILED: workdir noexec") for _i, t in lines) else set())
    values["grant"] = sorted(grants, key=lambda g: (int(re.match(r"C(\d+)", g).group(1)), g))
    found = spec_check.check(spec, release, ws, dict(values, built=core.now()), kind, provenance=provenance)
    if found.refusals:
        r = found.refusals[0]
        raise core.Refused("the spec does not pass the check, %d finding(s), first %s%s: %s" % (len(found.refusals), r["rule"], " " + r["step"] if r["step"] else "", r["text"]))
    probe = None if kind == "probe" or row else qualifying_probe(ws, release.hash)

    end, latest = keys.value(ws, "authorisation-end"), (now + datetime.timedelta(hours=options["hours"])).strftime("%Y-%m-%dT%H:%M:%SZ")
    if latest > end:
        raise core.Refused("the package could be started until %s, after the end of the owner's authorisation (C1), %s; give fewer --hours" % (latest, end))
    grammar.render_ticket(dict(values, nonce="0" * 32, built=core.now(), **{"not-after": latest}), folders["work"])

    heavy, by_host = heavy_of(ws, release, spec, found)
    logs = keys.entry(ws, "heavy-probe-logs")
    account = keys.value(ws, "collection-account")
    c10 = [{"step": c["step"], "class": c["class"].split("(")[0]} for c in found.c10] + ([{"step": "p-delcopy", "class": "suspect-file"}] if delcopy else [])
    steps = facts_of_steps(release, spec, kind, order)
    p = {
        "format": FORMAT, "audit": ws.audit["audit_id"], "case": ws.audit["case_id"], "host": ws.audit["host_label"], "language": ws.audit["language"],
        "stage": stage, "kind": kind, "hours": options["hours"], "options": options, "folders": folders, "ticket": values, "ceilings": ceilings,
        "names": {"hostname": values["expect-hostname"], "connect": keys.value(ws, "connect-name") or values["expect-hostname"]},
        "kit": {"version": core.SKILL_VERSION, "sha256": release.hash, "draft": row is None,
                "row": {"os": row["os_release"], "day": row["date"]} if row else None,
                "not_tried": [d for d in RECORDED if row and row[d] not in ("", "-", "any")] if row else []},
        "os": {"release": os_now, "stated": keys.value(ws, "host-os")},
        "declared": {"audit-halt": yes_no(ws, "declared-audit-halt"), "exec-audit": yes_no(ws, "declared-exec-audit"),
                     "preload": len(keys.value(ws, "declared-preload") or [])},
        "counts": {k: n for k, n in counts.items() if k != "by_step"}, "files": FILES_PER_STEP * len(spec.steps) + FILES_MORE,
        "log_parts": wincards.LISTED if core.OS == "windows" and values["max-preserve-starts"] else (values["max-preserve-starts"] - PRESERVE_FIXED) * 10 // 11 if values["max-preserve-starts"] else 0,
        "time": wincards.run_time(values["max-wall"]) if core.OS == "windows" else cards.run_time(release, order, values["max-wall"], GRACE, GRACE_LONG, bool(options["withhold"])),
        "measured": {"seconds": int(row["seconds"])} if row and row["seconds"].isdigit() and row["stage_kind"] == kind else None,
        "load": {"keys": {k: values[k] for k in keys.load_defaults(kind)}, "defaults": keys.load_defaults(kind)},
        "floor": bool(values["stop-load-pct"] or values["stop-mem-avail-pct"]),
        "gap_default": ws.answer("gap-days") is None, "probe_logs": {"answer": keys.value(ws, "heavy-probe-logs"), "by": logs.get("by", "-")},
        "heavy": heavy, "by_host": by_host, "left_out": [{"step": x["step"], "serves": x["serves"]} for x in ws.audit.get("heavy_left_out", [])],
        "c8": found.c8, "c10": c10, "consent_only": [c["step"] for c in c10], "database": keys.value(ws, "output-volume-has-database"),
        "place": place, "written": {"mib": written_mib(ws)}, "failed_lines": lines, "tried": tried_rows(release.hash, os_now) if row is None else [],
        "access": {"account": account, "kind": keys.value(ws, "collection-account-kind"), "privilege": keys.value(ws, "privilege-path"),
                   "home": keys.value(ws, "account-home") or "C:\\Users\\" + account.split("\\")[-1] if core.OS == "windows" else keys.value(ws, "account-home") or ("/root" if account == "root" else "/home/" + account)},
        "people": dict({r: keys.person(ws, r)["name"] for r in ("owner", "operator", "analyst")}, channel=keys.value(ws, "out-of-band-channel")),
        "channels": {w: {"name": keys.value(ws, "channel-" + w), "encrypts": {"-": "none"}.get(keys.channel_encrypts(ws, w), keys.channel_encrypts(ws, w))}
                     for w in ("in", "back")},
        "stops": [{"id": i, "at": r["continued"]["at"]} for i, r in ws.audit["stops"].items() if r.get("continued") and not r.get("closed")]}
    if fix:
        ran = {s.template for s in release.order(spec_of(release, "probe", keys.value(ws, "role-list")), "probe")} if kind != "probe" else set()
        p["fix"] = {"n": fix["n"], "chain": ", ".join([str(fix["n"])] + ["from %d" % x for x in fix["chain"]]), "counts": fix["counts"], "programs": fix["programs"],
                    "confirmed": (fix.get("confirmed") or {}).get("at"), "file": ws.at("kitfix", str(fix["n"]), "fix.sheet.txt"),
                    "not_run": [r for r in fix["rows"] if r not in ran] if kind != "probe" else []}
    p.update(steps)
    p["records"]["total"] = sum(p["records"].values())
    p["consents"] = consents_of(ws, p, found, in_force, probe, delcopy)
    p["package"] = package_id(p)
    if p["package"] in ws.audit["packages"]:
        raise core.Refused("package %s was built already" % p["package"])
    return p, spec, release


def signed(p: dict) -> dict:
    """What the package id is made of: the kit, the spec, the options of the ticket and of the visit, and the consents with their objects."""
    return {"kit": p["ticket"]["kit"], "spec": p["ticket"]["spec"], "ticket": p["ticket"], "options": p["options"], "folder": p["folders"]["package"],
            "consents": {c["id"]: c["values"] for c in p["consents"]}}


def package_id(p: dict) -> str:
    return "p-" + core.canonical_hash(signed(p))[:16]


def changed(old: dict, new: dict) -> str:
    """The first thing that is no longer as the sheet says, named and without its value."""
    a, b = signed(old), signed(new)
    for part, word in (("consents", "consent"), ("ticket", "ticket key")):
        for key in sorted(set(a[part]) | set(b[part])):
            if key not in a[part]:
                return "%s %s is needed now, and the sheet has no line for it" % (word, key)
            if core.canonical_hash(a[part].get(key)) != core.canonical_hash(b[part].get(key)):
                return "%s %s" % (word, key)
    return next((k for k in a if core.canonical_hash(a[k]) != core.canonical_hash(b[k])), "something the sheet shows")


def plan(ws, kind: str, release=None, spec_data=None, provenance=None, **options) -> str:
    """Write the consent sheet of a package; returns the text to show. release, spec_data: for callers from Python."""
    options = options_of(kind, **options)
    p, spec, release = prepare(ws, kind, options, release, spec_data, provenance)
    say, rel = Catalogue(p["language"]), os.path.join("02_packages", p["package"])
    folder = core.make_dir(ws.at(rel))
    for name, data in (("plan.json", core.dump_json(p)), ("spec", spec.data), ("preview.txt", preview_text(release, spec, p)),
                       ("provenance.json", core.dump_json([[*k, *v] for k, v in (provenance or {}).items()]))):
        path = os.path.join(folder, name)
        if os.path.lexists(path):
            os.unlink(path)
        core.write_file(path, data, read_only=True)
    lines, ids = cards.sheet(say, p)
    return sheets.write_sheet(ws, rel, "BUILD", p["package"], lines, ids, say=say)


# ------------------------------------------------------------------ build

def stored_plan(ws, ident: str) -> tuple:
    """(p, the spec that was handed in or None, its provenance) of a planned package."""
    if not IDENT.match(ident or "") or not os.path.lexists(ws.at("02_packages", ident, "plan.json")):
        raise core.Refused("no package of this id was planned (package.py plan)")
    p = core.read_json(ws.at("02_packages", ident, "plan.json"))
    provenance = {(a, b): (c, d) for a, b, c, d in core.read_json(ws.at("02_packages", ident, "provenance.json"))}
    return p, core.read_bytes(ws.at("02_packages", ident, "spec")) if p["kind"] == "gap" else None, provenance


def build(ws, ident: str, block_text: str, release=None) -> dict:
    """Take the answer to the sheet and write the package, the step card and the declaration sheet; returns the record of the package."""
    if ident in ws.audit["packages"]:
        raise core.Refused("package %s was built already; another package needs a plan of its own" % ident)
    old, spec_data, provenance = stored_plan(ws, ident)
    p, spec, release = prepare(ws, old["kind"], options_of(old["kind"], **old["options"]), release, spec_data, provenance)
    if p["package"] != ident:
        raise core.Refused("what the sheet of %s says is no longer so: %s; plan the package again" % (ident, changed(old, p)))
    # Only what the person read is built: the sheet has to be the one this state writes, whatever its serial number.
    say = Catalogue(p["language"])
    if not block_text.strip():
        raise core.Refused("no answer was given; show the sheet, ask, and pass on what the person wrote")
    fix = p.get("fix")
    if fix and not fix["confirmed"]:
        sheets.check_fix(ws, fix["n"])
    taken = sheets.take_block(ws, "BUILD", ident, block_text)

    built = core.utcnow()
    nonce, name = secrets.token_hex(16), "%Y-%m-%dT%H:%M:%SZ"
    ticket = dict(p["ticket"], nonce=nonce, built=built.strftime(name))
    ticket["not-after"] = (built + datetime.timedelta(hours=p["hours"])).strftime(name)
    data = grammar.render_ticket(ticket, p["folders"]["work"])
    grammar.parse_spec(spec.data, release, grammar.parse_ticket(data))          # the tests the loader makes on the host
    home = ws.at("02_packages", ident)
    root = write_package(os.path.join(home, "package"), release, spec.data, data)

    given = {c["id"]: c["given"] or taken["taken_at"] for c in p["consents"] if c["scope"] == "audit"}
    p["issued"] = {"nonce": nonce, "bundle": "b%s-%s" % (nonce[:8], p["stage"]), "tag": "%s-%s" % (nonce[:8], p["stage"]), "built": ticket["built"],
                   "not_after": ticket["not-after"], "root": {a: hashlib.new(a, root).hexdigest() for a in ("sha256", "sha1", "md5")},
                   "lists": {"package": root.count(b"\n"), "kit": len(release.data) - 1}, "given": given, "taken_at": taken["taken_at"],
                   "files": dict({"kit/" + n: core.sha256_bytes(d) for n, d in sorted(release.data.items())}, spec=core.sha256_bytes(spec.data), ticket=core.sha256_bytes(data))}
    papers = {"card.%s.md" % p["language"]: cards.step_card(say, p), "declaration.%s.md" % p["language"]: cards.declaration(say, p)}
    if p["kind"] == "probe":
        papers["hand-typed.%s.md" % p["language"]] = cards.hand_typed(say, p)
    for file, text in papers.items():
        core.write_file(os.path.join(home, file), text, read_only=True, replace=False)

    for c in p["consents"]:
        ws.audit["consents"].append({"id": c["id"], "scope": c["scope"], "object": p["host"] if c["scope"] == "audit" else ident, "sheet_serial": taken["serial"],
                                     "taken_at": taken["taken_at"], "package": ident, "fields": c["values"]})
    record = {"stage": p["stage"], "kind": p["kind"], "nonce": nonce, "kit_sha256": release.hash, "spec_sha256": core.sha256_bytes(spec.data),
              "ticket_sha256": core.sha256_bytes(data), "package_sha256": p["issued"]["root"]["sha256"], "kit_fix": fix["n"] if fix else None, "built_at": ticket["built"],
              "not_after": ticket["not-after"], "state": "built", "returned": None, "folder": p["folders"]["package"], "out": p["folders"]["out"],
              "bundle_name": p["issued"]["bundle"], "draft": p["kit"]["draft"], "sheet_serial": taken["serial"], "papers": sorted(papers)}
    ws.audit["packages"][ident] = record
    if fix:
        kept = ws.audit["fixes"][str(fix["n"])]
        kept["packages"].append({"package": ident, "at": taken["taken_at"], "sheet_serial": taken["serial"]})
        kept["confirmed"] = kept["confirmed"] or {"at": taken["taken_at"], "package": ident}
        folder = core.make_dir(os.path.join(home, "kitfix"))
        for name in fixes.FILES + (kit.LIST_FILE,):
            core.write_file(os.path.join(folder, name), release.data[name], read_only=True)
        core.write_file(os.path.join(folder, "fix.diff"), core.read_bytes(ws.at("kitfix", str(fix["n"]), "fix.diff")), read_only=True)
    ws.save()
    return record


def write_package(folder: str, release, spec: bytes, ticket: bytes) -> bytes:
    """Exactly what goes to the host; returns the bytes of its SHA256SUMS. What was written is read again and compared."""
    if os.path.lexists(folder):                       # left by a build that did not end; no package of this id was issued
        shutil.rmtree(folder)
    files = {"kit/" + n: d for n, d in release.data.items()}
    files.update(spec=spec, ticket=ticket)
    listed = ("kit/" + kit.LIST_FILE, "spec", "ticket")
    files[kit.LIST_FILE] = "".join("%s  %s\n" % (core.sha256_bytes(files[n]), n) for n in listed).encode()
    for name, data in files.items():
        path = os.path.join(folder, *name.split("/"))
        core.make_dir(os.path.dirname(path))
        # Not read-only: the operator's rm -r on the staging copy would stop and ask for every file.
        core.write_file(path, data, replace=False)
    found = kit.read_dir(folder)
    if found != files:
        raise core.Environment("the package folder does not hold what was written")
    return files[kit.LIST_FILE]


# ---------------------------------------------------------------- preview

def preview_text(release, spec, p: dict) -> str:
    """Every command the package can start. An alternative is shown where the host decides; <...> is filled in on the host."""
    say = Catalogue(p["language"])
    kind, delcopy = p["kind"], any(c["step"] == "p-delcopy" for c in p["c10"])
    out = [say("pv.title", package=p["package"], stage=p["stage"], kind=kind), say("pv.dirs", dirs=" ".join(kit.PATH_DIRS if core.OS != "windows" else ("%SystemRoot%\\System32",))), say("pv.values"), say("pv.around"), ""]
    order = release.order(spec, kind, delcopy, bool(p["folders"]["earlier"]))
    for s in order:
        out += _calls(release, s, s.id, kit.fixed_steps().get(s.id, ("",))[0] == "preserve")
    out += ["", say("pv.own")]
    for row in release.templates.values():
        if core.OS != "windows" and (row.runner and row.kind == "template" and row.id.startswith("i-") or row.id == "fs-stat"):
            out += _calls(release, grammar.Step(row.id, row.id, "B-01", "none", {}), "-", True)
    out += ["", say("pv.sets")]
    for name in sorted({x for s in order for x in str(s.params.get("set", "")).split(",") if x}):
        out.append("%s: %s" % (name, " ".join(release.sets[name].members)))
    return "\n".join(core.escape(ln) for ln in out) + "\n"


def _calls(release, step, label: str, all_forms: bool) -> list:
    row = release.templates[step.template]
    if row.kind != "template":
        return ["%-20s %s" % (label, "(built in: no program is started)")]
    programs = [x for x in (row.value("program", step.params) or ",".join(row.programs())).split(",") if x]
    out = []
    for want, text in row.patterns:
        if any(k in step.params and str(step.params[k]) != v for k, v in want.items() if v) and not all_forms:
            continue
        tool = [x for x in programs if want.get("tool") in (None, "", x) and not (want.get("tool") is None and x == "openssl" and any("tool" in w for w, _t in row.patterns))]
        words = re.sub(r"\{(\w+)\}", lambda m: _value(step, m.group(1)), text)
        if "cap" in step.params:
            words = words.replace("<cap-bytes>", str(int(step.params["cap"]) * 1024))
        out.append("%-20s %s %s" % (label, "|".join(tool), words if words != "-" else ""))
    return [ln.rstrip() for ln in out]


def _value(step, name: str) -> str:
    if name == "T":
        return next(("<%s %s>" % (t, step.params[t]) if t != "path" else str(step.params[t]) for t in grammar.TARGETS if t in step.params), "<files>")
    return str(step.params.get(name, "<%s>" % name))


# ----------------------------------------------------------- command line

def cmd_plan(ws, args, ids) -> None:
    composed, provenance = None, None
    if args.kind == "gap":
        import spec as composer
        stage = stage_of(ws, "gap")
        path = composer.composed_path(ws, stage, "spec")
        if not os.path.lexists(path):
            raise core.Refused("no spec was composed for stage %s (spec.py compose)" % stage)
        composed = core.read_bytes(path)
        provenance = {(a, b): (c, d) for a, b, c, d in core.read_json(composer.composed_path(ws, stage, "provenance.json"))}
    text = plan(ws, args.kind, None, composed, provenance, withhold=args.withhold, retrieve=args.retrieve, pack_later=args.pack_later, hours=args.hours, kit_fix=args.kit_fix)
    ids.append(re.search(r"BUILD (p-[0-9a-f]{16})", text).group(1))
    print(text, end="")


def cmd_build(ws, args, ids) -> None:
    ids.append(args.package)
    block = sys.stdin.read(20001)
    if len(block) > 20000:
        raise core.Refused("the block is too long")
    same_fix(ws, args)
    r = build(ws, args.package, block)
    say, home = Catalogue(ws.audit["language"]), ws.at("02_packages", args.package)
    print("package %s built: stage %s, bundle name %s, can be started until %s" % (args.package, r["stage"], r["bundle_name"], r["not_after"]))
    print(say("pk.built.package", path=os.path.join(home, "package")))
    for name in r["papers"]:
        print(say("pk.built." + name.split(".")[0], path=os.path.join(home, name)))
    print(say("pk.built.next", nonce=r["nonce"][:8] + "-" + r["stage"]))


def same_fix(ws, args):
    """The field fix a package was planned with. The option repeats it and selects nothing."""
    planned = stored_plan(ws, args.package)[0]["options"].get("kit_fix")
    if args.kit_fix and str(args.kit_fix) != str(planned):
        raise core.Refused("package %s was planned with %s" % (args.package, "field fix %s" % planned if planned else "the released kit"))
    return planned


def cmd_preview(ws, args, ids) -> None:
    ids.append(args.package)
    p, spec_data, _provenance = stored_plan(ws, args.package)
    fix = same_fix(ws, args)
    release = fixes.load(ws, fix) if fix else kit.load()
    refuse_kit(release, fixes.record(ws, fix) if fix else None)
    if release.hash != p["ticket"]["kit"]:
        raise core.Refused("this package was planned with another kit")
    spec = grammar.parse_spec(core.read_bytes(ws.at("02_packages", args.package, "spec")), release, mode=p["kind"])
    fence = view.Fence()                              # a path in a composed spec was chosen by a host
    fence.open("package.py preview %s" % args.package)
    for n, line in enumerate(preview_text(release, spec, p).rstrip("\n").split("\n"), 1):
        fence.line(n, line)
    fence.close()


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="package.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    def command(name, text, func):
        s = sub.add_parser(name, help=text)
        s.set_defaults(func=func)
        s.add_argument("--workspace", metavar="DIR", required=True)
        return s

    s = command("plan", "write the consent sheet of a package", cmd_plan)
    s.add_argument("kind", choices=KINDS)
    s.add_argument("--withhold", metavar="STEP", action="append", default=[], help="a step whose output stays with the owner")
    s.add_argument("--retrieve", choices=RETRIEVE, default="operator")
    s.add_argument("--pack-later", action="store_true")
    s.add_argument("--hours", type=int, default=HOURS, metavar="N")
    s.add_argument("--kit-fix", metavar="N", help="build from the kit of this field fix")
    for name, text, func in (("build", "take the block BUILD and write the package", cmd_build), ("preview", "every command the package can start", cmd_preview)):
        s = command(name, text, func)
        s.add_argument("package", metavar="PACKAGE")
        s.add_argument("--kit-fix", metavar="N", help="repeats the field fix the package was planned with")
    return ap


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    ws = core.Workspace(args.workspace)
    ids, rc = [args.kind] if args.cmd == "plan" else [], 2
    try:
        args.func(ws, args, ids)
        rc = 0
    except core.Refused:
        rc = 1
        raise
    finally:
        ws.log("package.py", args.cmd, ids, rc)
    return 0


if __name__ == "__main__":
    sys.exit(core.run_main(main))
