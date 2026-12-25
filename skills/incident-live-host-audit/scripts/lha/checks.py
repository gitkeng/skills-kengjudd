"""The completeness check: 23 lines, each a failure, an acknowledgement to ask for, or a limit to print.

It is partial evidence that the audit is complete. It does not make a result true, and no line
of it says anything about the host.
"""
from __future__ import annotations

import collections
import os

from . import anomalies, brief_in, cites, core, criteria, judge

Found = collections.namedtuple("Found", "failures limits acks consents")
RESULTS = "40_verdicts/results"


def record_path(ws, ident: str) -> str:
    return ws.at(*RESULTS.split("/"), ident + ".json")


def stored(ws) -> dict:
    folder = ws.at(*RESULTS.split("/"))
    names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    return {n[:-5]: core.read_json(os.path.join(folder, n)) for n in names if n.endswith(".json")}


def inputs(ws) -> dict:
    path = ws.at("40_verdicts", "inputs.json")
    return core.read_json(path) if os.path.lexists(path) else {}


def block_records(ws, verb: str) -> list:
    return [r for r in ws.audit["sheets"].values() if r["verb"] == verb and r["taken_at"]]


def pending(ev) -> list:
    return sorted(i for i, r in ev.coverage.items() if r["pending"])


def limit_taken(ws, kind: str, listed) -> bool:
    return any(x["kind"] == kind and set(listed) <= set(x["items"]) for x in ws.audit["limits"])


def run(ev) -> Found:
    """Every line of the check for this workspace. ev holds the evidence, read again from the bundles."""
    ws, audit, rows = ev.ws, ev.ws.audit, {r["id"]: r for r in ev.plan["rows"]}
    failures, limits, acks, consents = [], [], collections.OrderedDict(("AK%d" % n, []) for n in range(1, 7)), []

    def fail(n, text):
        failures.append((n, text))

    def limit(n, text):
        limits.append((n, text))

    records, given = stored(ws), inputs(ws)
    fresh, evicted = judge.judge(ev, given)
    good = {i: r for i, r in fresh.items() if r["good_news"]}

    # 1, 2, 21: bundles, packages, nonces
    nonces = [p["nonce"] for p in audit["packages"].values()]
    if len(set(nonces)) != len(nonces):
        fail(1, "a nonce was issued twice")
    for bid, b in ev.bundles.items():
        rec = b["record"]
        if any(s["status"] == "no-record" for s in rec["steps"]) or rec["step_gap"]:
            fail(1, "%s: a step between two recorded ones has no record" % bid)
        if rec["incomplete"]:
            limit(1, "%s is incomplete: %s; %s" % (bid, ", ".join(rec["incomplete"]), "whether the run changed modules, services or listeners is not known"
                                                  if not rec["reached_epilogue"] else "whether a file changed between run and pack may not be known"))
        if rec["custody_gap"]:
            limit(1, "%s has a custody gap: %s" % (bid, ", ".join(rec["custody_gap"])))
        if rec["account"]["same"] is False:
            acks["AK5"].append("%s: run by another account than consent C3 names" % bid)
        if rec["channel"].get("encrypts") == "no":
            limit(2, "%s travelled back over %s, which does not encrypt%s" % (bid, rec["channel"].get("name"), "; without consent" if rec["channel"]["without_consent"] else ""))
        if rec["skipped_load"]:
            limit(12, "%s: skipped for load: %s" % (bid, ", ".join(s["step"] for s in rec["skipped_load"])))
        for x in rec["logs_left_out"]:
            limit(12, "%s: log part left out: %s, %s KiB, cause %s" % (bid, x["log"], x["kib"], x["cause"]))
    taken = {r["id"] for r in block_records(ws, "BUILD")}
    for ident, p in audit["packages"].items():
        if ident not in taken:
            fail(2, "%s was not answered on its sheet" % ident)
        if p.get("draft"):
            limit(2, "%s was built with a collector never tried on this release (DRAFT)" % ident)
        if p.get("kit_fix"):
            fix = audit["fixes"].get(str(p["kit_fix"]))
            kept = ws.at("02_packages", ident, "kitfix")
            if not fix or p["kit_sha256"] != fix["kit_sha256"] or core.sha256_path(os.path.join(kept, "SHA256SUMS")) != fix["kit_sha256"] \
                    or core.sha256_path(os.path.join(kept, "fix.diff")) != fix["diff_sha256"]:
                fail(2, "%s: the kit is not the one of field fix %s" % (ident, p["kit_fix"]))
        if p["state"] not in ("received", "not-returned"):
            fail(21, "%s was issued and neither came back nor was recorded as not returned" % ident)
        elif p["state"] == "not-returned":
            limit(21, "%s was issued and did not come back" % ident)
    for n, fix in sorted(audit.get("fixes", {}).items()):
        limit(2, "field fix %s, from %s: kit %s, diff %s; why: %s" % (n, fix["base"], fix.get("kit_sha256"), fix.get("diff_sha256"), "; ".join(fix.get("grounds", []))))
    used = [x for x in audit["packages"].values() if x["kind"] != "probe"]
    if len(used) > 6 and not any(x["kind"] == "packages" for x in audit["limits"]):
        consents.append("packages")

    # 3, 4: the plan and the items
    for i, r in good.items():
        if "criterion-after-evidence" in r["qualifiers"]:
            acks["AK1"].append("%s %s: the criterion was set or changed after evidence had come in" % (i, r["result"]))
    for i, r in rows.items():
        if r["withdrawn"]:
            limit(4, "%s was withdrawn: %s" % (i, r["withdrawn"]["reason"]))
        elif i not in records:
            fail(4, "%s has no result" % i)
    wanted = {x["id"] for x in ev.brief.get("items", []) if x["host"] in (ev.host, None)} | {x["id"] for x in ev.plan["added"]}
    for i in sorted(wanted - set(rows)):
        fail(4, "%s of the brief stands in no plan row" % i)
    for d in criteria.library().designs.values():
        if d["form"] == "hygiene" and d["match"] not in rows:
            fail(4, "%s of the baseline stands in no plan row" % d["match"])
    if not ev.brief:
        limit(4, "basic host facts only - no incident item was verified")

    # 5: citations
    for i, g in sorted(given.items()):
        if i not in rows:
            continue
        cats = {c for e in rows[i]["elements"] for c in e["categories"]}
        for el, x in (g.get("elements") or {}).items():
            for c in x.get("cite", []):
                try:
                    got = cites.check(ev, c)
                    if got.get("step") and not linked(ev, i, got, cats):
                        fail(5, "%s %s cites step %s, which gives none of its categories" % (i, el, got["step"]))
                except core.Refused as exc:
                    fail(5, "%s %s: %s" % (i, el, exc))

    # 6 to 9, 11, 13, 19, 20 hold by the way a result is derived; 22 compares what is stored with what is derived.
    log = core.read_bytes(ws.at("actions.log"), 1 << 28).decode("utf-8", "replace")
    for i, r in fresh.items():
        have = records.get(i)
        if not have:
            continue
        if core.canonical_hash(have["record"]) != core.canonical_hash(r):
            fail(22, "%s: the stored result is not the one the evidence gives now; run verdict.py set" % i)
        if "record %s %s" % (i, have["sha256"]) not in log.replace("_", " ") or core.canonical_hash(have["record"]) != have["sha256"]:
            fail(22, "%s: the record was not written by verdict.py" % i)
        if r["result"] == "not-applicable":
            acks["AK2"].append("%s: %s" % (i, r["not_applicable"]["ground"]))
        if r["result"] == "compensated" and not r["control"]["defeats"]:
            fail(9, "%s does not say what defeats its control" % i)
        if r["good_news"] and any(e["state"] != "met" for e in r["elements"]) and r["result"] not in ("compensated", "not-applicable"):
            fail(6, "%s is good news with an element that is not met" % i)
        if r["good_news"] and r["elements"] and ev.latest and not any(s.startswith(ev.latest + ":") for e in r["elements"] for s in e["steps"]) and any(e["steps"] for e in r["elements"]):
            limit(20, "%s: not collected again in the latest bundle; a later change would not have been seen" % i)
        if r["form"] == "fix" and r["result"] not in ("closed", "not-applicable") and r["owner"] == "unassigned":
            limit(23, "%s has no owner" % i)
        fixes = {str(b["package"]["kit_fix"]) for b in (ev.bundles[s.split(":")[0]] for e in r["elements"] for s in e["steps"]) if b["package"].get("kit_fix")}
        for n in sorted(fixes) if r["good_news"] else []:
            acks["AK6"].append("%s %s relies on a bundle made with field fix %s" % (i, r["result"], n))
    kept = ws.at("40_verdicts", "eviction.json")
    if not os.path.lexists(kept) or core.canonical_hash(core.read_json(kept)) != core.canonical_hash(evicted):
        fail(11, "the eviction record is not current; run verdict.py eviction")
    import facts
    for bid, b in ev.bundles.items():
        folder = ws.at("20_facts", bid)
        for name, content in facts.files_of(b["facts"]).items():
            path = os.path.join(folder, name)
            if not os.path.isfile(path) or core.sha256_path(path) != core.sha256_bytes(content.encode("utf-8")):
                fail(22, "%s: the table %s is not what the bundle gives" % (bid, name))

    # 10: anomalies
    waiting = [i for i, a in ev.register["rows"].items() if not a["resolution"]]
    if waiting:
        fail(10, "%d anomalies have no resolution: %s" % (len(waiting), ", ".join(waiting[:12])))
    for i, a in ev.register["rows"].items():
        res = a["resolution"]
        if res and res["category"] == "evidence" and not any("record" in c or "entry" in c for c in res["cite"]):
            acks["AK3"].append("%s explained by evidence of the host" % i)
        if res and res["category"] == "statement" and not res.get("sheet_serial"):
            fail(10, "%s rests on a person's word and was not answered on its sheet" % i)
        if res and res["category"] == "item" and res["item"] not in rows:
            fail(10, "%s was made an item, and the plan has no %s" % (i, res["item"]))
    for word, why in anomalies.NOT_EVALUATED.items():
        limit(12, "anomaly rule %s is not evaluated in this version: %s" % (word, why))

    # 12: coverage
    left = pending(ev)
    if left and not limit_taken(ws, "pending", left):
        consents.append("pending")
    for i, r in ev.coverage.items():
        if r["status"] not in ("complete", "not applicable") and not r["pending"] and i.startswith("B-"):
            limit(12, "%s %s%s" % (i, r["status"], " (%s)" % r["why"] if r["why"] else ""))
    for x in audit.get("heavy_left_out", []):
        limit(12, "heavy step %s left out" % x["step"])

    # 14, 16, 17
    for i, r in sorted(ev.offhost.items()):
        f = r["fields"]
        acks["AK4"].append("%s %s, %s, from %s (%s, as declared)%s" % (i, r["kind"], r["vantage"], f["produced_by"], f["relation"], "" if not r["not_accepted_because"]
                                                                          else "; not accepted: " + "; ".join(r["not_accepted_because"])))
    people = audit["people"]
    names = {}
    for role, p in people.items():
        names.setdefault((p or {}).get("name"), []).append(role)
    for name, roles in names.items():
        if name and len(roles) > 1:
            limit(16, "one person has the roles %s" % ", ".join(sorted(roles)))
    if (people.get("remediator") or {}).get("name") in [(people.get(r) or {}).get("name") for r in ("analyst", "assessor") if people.get(r)] and people.get("remediator"):
        limit(16, "self-assessment: the person who fixed the host also judges it")
    limit(16, "no second person derived the results again")
    for v in audit["visits"]:
        undone = [k for k, x in v["closing"].items() if not x.get("done")]
        if undone:
            limit(16, "visit of %s: not done: %s" % (v["package"], ", ".join(undone)))
    stops = [i for i, s in audit["stops"].items() if not s.get("closed")]
    if stops:
        fail(17, "stop record %s is open" % ", ".join(stops))
    texts = [(i, k, g.get(k)) for i, g in given.items() for k in ("action", "note", "statement") if g.get(k)] \
        + [(i, "reason", (g.get("severity") or {}).get("reason")) for i, g in given.items() if (g.get("severity") or {}).get("reason")]
    for i, k, t in texts:
        if cites.banned_word(t):
            fail(15, "%s %s holds the word %s, which reads as a verdict on the host" % (i, k, cites.banned_word(t)))
    limit(20, "nobody watches for the events that void a result once the audit ends")
    return Found(sorted(set(failures)), sorted(set(limits)), acks, consents)


def linked(ev, item: str, got: dict, categories: set) -> bool:
    import plan as plans
    return any(got["step"] in r["ids"] and r["bundle"] == got["bundle"] and (r["serves"] == item or plans.categories_of(r) & categories) for r in ev.steps)


def check_id(ev) -> str:
    """A hash over every input of the check, so that any change asks for the acknowledgements again."""
    ws, audit = ev.ws, ev.ws.audit
    parts = {"plan": ev.plan["hash"], "brief": [b.get("sha256") for b in audit.get("briefs", [])], "packages": audit["packages"], "fixes": audit.get("fixes", {}),
             "stops": audit["stops"], "limits": audit["limits"], "people": audit["people"], "visits": audit["visits"], "offhost": audit.get("offhost", {}),
             "consents": [c for c in audit["consents"] if c["id"] != "A1"], "bundles": {b: x["record"]["manifest"] for b, x in ev.bundles.items()},
             "blocks": sorted((r["verb"], r["id"], r["taken_at"]) for v in ("BUILD", "FREEZE", "AMEND", "LIMIT", "RESOLVE", "CONTINUE") for r in block_records(ws, v)),
             "anomalies": ev.register, "results": {i: r["sha256"] for i, r in stored(ws).items()}, "inputs": inputs(ws),
             "facts": {b: core.sha256_path(ws.at("20_facts", b, "facts.sha256")) for b in ev.bundles},
             "eviction": core.read_json(ws.at("40_verdicts", "eviction.json")) if os.path.lexists(ws.at("40_verdicts", "eviction.json")) else None,
             "coverage": {i: [r["status"], r["why"], r["pending"]] for i, r in ev.coverage.items()}, "version": core.SKILL_VERSION}
    return core.canonical_hash(parts)[:16]
