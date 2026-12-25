#!/usr/bin/env python3
"""Write the findings folder and the timeline from the records of this workspace.

  findings.py timeline --workspace DIR --add          one event as JSON: {"cite": CITATION, "event": "...", "time_column": "ctime", "level": "..."}
  findings.py timeline --workspace DIR --drop N       take row N out
  findings.py write --workspace DIR [--language th|en]
                                                     60_findings/<n>/: findings.md, findings.json, timeline.tsv, SHA256SUMS

Totals, risks, conclusion and what is needed next are computed from the result records; the agent
writes none of them. A time is copied from the row it is cited from. The title says DRAFT until the
completeness check has passed, the assessor of record has accepted and the seal fits the workspace.
Exit codes: 0 done, 1 refused, 2 usage or environment error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse          # noqa: E402
import re                # noqa: E402

import view              # noqa: E402
from lha import anomalies, brief_in, checks, cites, core, criteria, intake_keys as keys, judge     # noqa: E402
from lha.catalogue import Catalogue                                                 # noqa: E402

FORMAT = "host-audit-findings/1"
TIMELINE = ("time", "time_basis", "clock_error_seconds", "corrected", "uncertainty", "host", "event", "source", "level", "note")
TIME_COLUMNS = ("start", "ctime", "mtime", "installed", "last_change_day", "when", "boot_time", "oldest", "newest")
CONFIDENCE = ("effective-outside", "effective-outside-conditional", "host-reported", "host-reported-conditional")


# ----------------------------------------------------------- one renderer

_LINK = re.compile(r"(?i)\b(?:h[tx]{2}ps?|ftp|file|data|javascript)\s*:")


def defang(text: str) -> str:
    """No address in the findings can be followed by a click."""
    text = re.sub(r"(?i)\b(h)tt(ps?)://", r"\1xx\2://", text)
    return re.sub(r"\b(\d{1,3}\.\d{1,3}\.\d{1,3})\.(\d{1,3})\b", r"\1[.]\2", text)


def host_text(value) -> str:
    """A string the host chose, as a code span that nothing in it can leave."""
    text = defang(view.cut(view.escape(str(value)), 300)).replace("`", "'").replace("|", "¦").replace("<", "‹").replace(">", "›")
    return "`%s`" % text if text else ""


def plain(value) -> str:
    """A sentence somebody wrote for people."""
    text = defang(view.escape(str(value))).replace("<", "‹").replace(">", "›").replace("|", "¦")
    return re.sub(r"([\\`*_\[\]#])", r"\\\1", text)


def cell(value) -> str:
    """A cell of a table file; a spreadsheet must not read it as a formula."""
    text = defang(view.escape(str(value if value is not None else "")))
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def problems_of(text: str) -> list:
    """What must not leave the workspace: a live link, raw HTML, a credential. A net, not a proof."""
    out = []
    if _LINK.search(re.sub(r"hxxps?://", "", text)):
        out.append("a live link")
    if re.search(r"<[A-Za-z!/][^>]*>", text):
        out.append("raw HTML")
    if view.find_credentials(text, prose=True):
        out.append("text shaped like a credential")
    return out


def strings_of(obj):
    if isinstance(obj, dict):
        obj = list(obj.values())
    if isinstance(obj, list):
        for x in obj:
            yield from strings_of(x)
    elif isinstance(obj, str):
        yield obj


# --------------------------------------------------------------- timeline

def timeline_rows(ws) -> list:
    path = ws.at("60_findings", "timeline.json")
    return core.read_json(path)["rows"] if os.path.lexists(path) else []


def cmd_timeline(ws, args, ids) -> int:
    rows = timeline_rows(ws)
    if args.drop:
        if not 1 <= args.drop <= len(rows):
            raise core.Refused("the timeline has %d rows" % len(rows))
        rows.pop(args.drop - 1)
    else:
        import facts
        import verdict
        ev = judge.Evidence(ws)
        g = verdict.only(verdict.read_json("the event"), ("cite", "event", "time_column", "level", "note"), "an event")
        got = cites.check(ev, g.get("cite"))
        bundle = got.get("bundle")
        level = g.get("level") or "corroborated-same-host"
        if level not in brief_in.LEVELS:
            raise core.Refused("level is one of %s" % ", ".join(brief_in.LEVELS))
        if "fact" in got:
            table, n = got["fact"].split(" ")[1].rsplit("-", 1)
            r = ev.bundles[bundle]["facts"].rows[table][int(n) - 1]
            column = g.get("time_column") or next((c for c in TIME_COLUMNS if r.get(c)), None)
            if column not in TIME_COLUMNS or not r.get(column):
                raise core.Refused("the row has no time in %s" % core.escape(str(column)[:30]))
            when, basis = r[column], "a day, as recorded" if len(r[column]) == 10 else "utc, from the file system or the kernel; a file time can be set"
        elif "file" in got and got.get("line"):
            b = ev.bundles[bundle]["b"]
            step = got["step"]
            line = next((x for _p, k, x in judge.lines_of(b, step) if k == got["line"]), None)
            now = facts._host_now(ev.bundles[bundle]["facts"])
            zone = facts._offset(b.run["hostclock"][0]["offset"]) if now else 0
            when, basis = facts.record_time((line or b"").decode("utf-8", "surrogateescape"), now, zone)
            if not when:
                raise core.Refused("no time could be read at the start of that line")
        else:
            raise core.Refused("an event is cited from a fact row or from a line of a file")
        clock = ev.bundles[bundle]["record"]["clock"]
        marks = [q for q in ev.bundles[bundle]["record"]["qualifiers"] if q.startswith("clock-")]
        rows.append({"time": when, "time_basis": basis, "clock_error_seconds": clock["error_seconds"], "corrected": "", "uncertainty": ", ".join(["correction unknown"] + marks),
                     "host": ev.host, "event": verdict.sentence(g.get("event") or "", "event", 300), "source": g["cite"], "level": level,
                     "note": verdict.sentence(g["note"], "note", 300) if g.get("note") else ""})
        rows.sort(key=lambda r: r["time"])
    core.write_file(ws.at("60_findings", "timeline.json"), core.dump_json({"rows": rows}))
    ids.append(len(rows))
    print("the timeline has %d row(s)" % len(rows))
    return 0


# ----------------------------------------------------------------- totals

def totals(results: dict, plan: dict) -> dict:
    """The matrix. Its lines sum to the items of the host; nothing is ever added into a figure called closed."""
    out = {"closed": dict.fromkeys(CONFIDENCE, 0), "compensated": dict.fromkeys(CONFIDENCE, 0), "open": 0, "not-verified": {}, "not-applicable": 0,
           "withdrawn": sum(1 for r in plan["rows"] if r["withdrawn"]), "sweeps": {}, "questions": {}, "hygiene": {}, "memo": {}}
    for r in results.values():
        word = r["result"]
        if r["form"] == "fix":
            if word in ("closed", "compensated"):
                out[word][r["confidence"]] += 1
            elif word == "not-verified":
                k = "%s / %s" % (r["reasons"][0], r["examined"])
                out[word][k] = out[word].get(k, 0) + 1
            else:
                out[word] += 1
        elif r["form"] == "sweep":
            k = word + (" / " + r["reasons"][0] if r["reasons"] else "")
            out["sweeps"][k] = out["sweeps"].get(k, 0) + 1
        else:
            k, name = word + (" / " + r["answer"] if r["answer"] else ""), "questions" if r["form"] == "question" else "hygiene"
            out[name][k] = out[name].get(k, 0) + 1
        for q in ("criterion-after-evidence", "regressed") + (("asserted-element", "supplied-by-remediator") if r["good_news"] else ()):
            if q in r["qualifiers"]:
                out["memo"][q] = out["memo"].get(q, 0) + 1
    out["total"] = sum(out["closed"].values()) + sum(out["compensated"].values()) + out["open"] + sum(out["not-verified"].values()) + out["not-applicable"] \
        + out["withdrawn"] + sum(out["sweeps"].values()) + sum(out["questions"].values())
    items = sum(1 for r in plan["rows"] if r["form"] != "hygiene")
    if out["total"] != items:
        raise core.Refused("the lines of the totals sum to %d and the plan has %d items; run verdict.py set" % (out["total"], items))
    fixes = [r for r in results.values() if r["form"] == "fix" and r["result"] != "not-applicable"]
    out["signoff"] = [sum(1 for r in fixes if not (r["result"] == "closed" and r["confidence"] == "effective-outside")), len(fixes)]
    return out


def risks(results: dict) -> list:
    """The three highest remaining risks, picked by one fixed order."""
    order = {"open": 0, "deviation-found": 0, "not-verified": 1, "compensated": 2}
    left = [r for r in results.values() if r["form"] in ("fix", "sweep") and r["result"] in order]
    rate = {"high": 0, "medium": 1, "low": 2}

    def rank(r):
        i = r["severity"]["inputs"]
        return (rate[r["severity"]["rating"]], not (i["used-in-incident"]["value"] == "yes" and i["used-in-incident"]["basis"] == "evidenced"), order[r["result"]],
                not (i["reach"]["basis"] == i["gives"]["basis"] == "evidenced"), r["id"])
    return sorted(left, key=rank)[:3]


# ------------------------------------------------------------------ write

def status(ws, ev) -> dict:
    """final or draft, and why: the check, the acceptance and the seal, each compared with the workspace as it stands."""
    import verdict
    path = ws.at("50_check", "check.json")
    found = checks.run(ev)
    ident, state, _asked = verdict.state_of(ws, ev, found)
    kept = core.read_json(path) if os.path.lexists(path) else {}
    accepted = ws.audit.get("acceptance") or {}
    ok = accepted.get("table") == verdict.table_hash(ws, found.limits)
    seal_path = ws.at("50_check", "seal.json")
    seal = core.read_json(seal_path) if os.path.lexists(seal_path) else {}
    fits = bool(kept) and seal.get("seal") == verdict.seal_value(ev) if kept else False
    return {"check": ident, "state": state, "accepted": accepted if ok else None, "seal": seal.get("seal") if fits else None,
            "final": state == "passed" and ok and fits, "found": found}


def words_of(say, r: dict) -> str:
    word = say("fi." + r["result"])
    if r["answer"]:
        word += " — " + say("fi.answer." + r["answer"])
    if r["reasons"]:
        word += " — " + say("fi." + r["reasons"][0])
    return "%s (%s)" % (word, r["result"] + (": " + r["reasons"][0] if r["reasons"] else ""))


def item_text(plan_say, row: dict) -> str:
    """What an item says; a row of the baseline has no statement, so it is named by what it reports."""
    return plain(row["statement"]) if row["statement"] else "; ".join(part_text(plan_say, row, e["el"]) for e in row["elements"]) or row["id"]


def part_text(say, row: dict, el: str) -> str:
    import plan as plans
    e = next(x for x in row["elements"] if x["el"] == el)
    if e["say"].startswith("cat."):
        return plain(say("plan." + e["say"])) if "plan." + e["say"] in say.text else e["say"]
    return plain(plans.phrase(say, "plan.say." + e["say"], {k: v["value"] for k, v in row["params"].items()}))


def needs(say, ev, results: dict, rows: dict) -> list:
    """For each item that is not settled: what is missing first, and who can give it."""
    out = []
    for i, r in results.items():
        if r["form"] == "hygiene" or r["good_news"] or r["result"] == "answered":
            continue
        for e in r["elements"]:
            if e["state"] != "missing":
                continue
            row = next(x for x in rows[i]["elements"] if x["el"] == e["el"])
            who = ", ".join(row["offhost"]) if e["cause"] in ("needs-off-host", "needs-test") and row["offhost"] else say("fi.from.criterion") if e["cause"] == "criterion-unsourced" \
                else say("fi.from.reader") if "no reader" in e["why"] else say("fi.from.collect") if e["cause"] in ("not-collected", "partial-coverage", "out-of-window") else say("fi." + e["cause"])
            out.append((i, part_text(say, rows[i], e["el"]), who))
            break
    return out


def render(ws, ev, results: dict, evicted: dict, st: dict, matrix: dict, say) -> str:
    import verdict
    rows = {r["id"]: r for r in ev.plan["rows"]}
    a, out = ws.audit, []
    people = a["people"]
    self_ = (people.get("remediator") or {}).get("name") and (people["remediator"]["name"] in [(people.get(r) or {}).get("name") for r in ("analyst", "assessor")])
    title = say("fi.final") if st["final"] else say("fi.draft-check") if st["state"] != "passed" else say("fi.draft-accept")
    marks = [m for m, true in ((say("fi.self"), self_), (say("fi.stopped"), any(not s.get("closed") for s in a["stops"].values())), (say("fi.basic-only"), not ev.brief)) if true]
    out += ["# %s" % plain(say("fi.h.title", host=ev.host, case=a["case_id"])), "", "**%s**%s" % (title, "".join(" · " + m for m in marks)), "", say("fi.h.kind") + " " + say("fi.no-opinion"), ""]
    identity = ev.bundles[ev.latest]["record"]["identity"]["class"]
    days = sorted(b["at"][:10] for b in ev.bundles.values())
    again = min((r["retest_by"] for r in results.values() if r["retest_by"]), default="-")
    out += ["- " + plain(say("fi.h.host", host=ev.host, identity=identity, condition=say("fi.condition.%d" % ev.condition))), "- " + say("fi.asof", first=days[0], last=days[-1], date=again)]
    out += ["- " + plain(say("fi.retest-of", audit=a["retest_of"]["audit_id"]))] if a.get("retest_of") else []
    acc = st["accepted"]
    out.append("- " + (plain(say("fi.h.assessor", name=acc["name"], how=say("fi.typed") if acc["how"] == "typed" else say("fi.relayed", user=(people.get("analyst") or {}).get("name", "-"), document=acc["reference"]),
                                 independence=say("fi." + acc["independence"]))) if acc else say("fi.h.no-assessor")))
    out.append("- " + say("fi.h.ai", version=core.SKILL_VERSION))
    owner = (people.get("owner") or {}).get("name", "-")
    ref = keys.value(ws, "authorisation-reference")
    out += ["- " + plain(say("fi.h.auth", name=owner, reference=ref) if ref else say("fi.auth-reported", user=owner)), "", "## " + say("fi.h.totals"), "",
            "| %s | %s |" % (say("fi.t.result"), say("fi.t.count")), "|---|---|"]
    for word in ("closed", "compensated"):
        out += ["| %s — %s (%s) | %d |" % (say("fi." + word), say("fi." + c), c, n) for c, n in matrix[word].items() if n]
    out += ["| %s (open) | %d |" % (say("fi.open"), matrix["open"])]
    for k, n in matrix["not-verified"].items():
        code, seen = k.split(" / ")
        out.append("| %s — %s — %s (%s) | %d |" % (say("fi.not-verified"), say("fi." + code), say("fi." + seen), k, n))
    out += ["| %s | %d |" % (say("fi.not-applicable"), matrix["not-applicable"]), "| %s | %d |" % (say("fi.withdrawn"), matrix["withdrawn"])]
    for name, head in (("sweeps", "fi.h.sweeps"), ("questions", "fi.h.questions")):
        for k, n in matrix[name].items():
            word, _s, more = k.partition(" / ")
            extra = " — " + say("fi.answer." + more if word == "answered" else "fi." + more) if more else ""
            out.append("| %s: %s%s (%s) | %d |" % (say(head), say("fi." + word), extra, k, n))
    out += ["", say("fi.total", total=matrix["total"]), "", "**%s**" % say("fi.signoff", n=matrix["signoff"][0], m=matrix["signoff"][1])]
    if ev.condition == 3:
        out += ["", say("fi.cond3")]
    out += ["", say("fi.sweeps"), "", "%s %s" % (verdict.eviction_text(say, evicted), say("fi.evict-paths")), ""]
    lost = sorted({r["tactic"] for r in ev.plan["rows"] if r["form"] == "sweep" and r["tactic"] and not ev.tactic_established(r["tactic"])})
    out += [say("fi.tactics", list=", ".join(say("fi.tac." + t) for t in lost))] if lost else []
    acts = [(i, x) for i, x in ev.register["rows"].items() if (x["resolution"] or {}).get("category") == "finding"]
    if acts:                                            # what stands on the host and belongs to no item of the plan is told before the tables end
        out += ["", "## " + say("fi.h.to-act"), "", say("fi.to-act.order"), ""]
        out += ["- %s: %s: %s%s" % (i, host_text(x["object"]), host_text(x["detail"]), " — " + plain(x["resolution"]["text"]) if x["resolution"].get("text") else "") for i, x in acts]
    out += ["", "## " + say("fi.h.risks"), ""] + ([] if risks(results) else [say("fi.risks.none")])
    for n, r in enumerate(risks(results), 1):
        out.append("%d. %s — %s — %s; %s" % (n, r["id"], item_text(say, rows[r["id"]]), words_of(say, r), say("fi.sev", rating=say("fi.sev." + r["severity"]["rating"]))))
    out += ["", "## " + say("fi.h.next"), "", say("fi.needed"), "", "| %s | %s | %s |" % (say("fi.t.item"), say("fi.asks-head"), say("fi.asks-who")), "|---|---|---|"]
    out += ["| %s | %s | %s |" % x for x in needs(say, ev, results, rows)]
    out += ["", "## " + say("fi.h.conclusion"), "", "- " + say("fi.signoff", n=matrix["signoff"][0], m=matrix["signoff"][1]),
            "- " + say("fi.vector.yes" if ev.tactic_established("initial-access") else "fi.vector.no"), "- " + say("fi.rebuilt.yes" if ev.condition == 1 else "fi.rebuilt.no"),
            "- " + say("fi.no-free")]
    # provenance, scope and limits
    out += ["", "## " + say("fi.h.provenance"), "", "- " + say("fi.checkid", id=st["check"], state=say({"passed": "fi.check.passed", "not-complete": "fi.check.not"}.get(st["state"], "fi.check.ack"))),
            "- " + say("fi.seal", seal=st["seal"] or say("fi.none")), "", "## " + say("fi.h.scope"), "", "- " + say("fi.not-done"),
            "- " + plain(say("fi.others", hosts=", ".join(h["host"] for h in ev.brief.get("hosts", []) if h["host"] != ev.host) or say("fi.none")))]
    if str(ws.answer("max-verdict-age-days") or "none") == "none":
        out.append("- " + say("fi.no-age"))
    out += ["- %s" % plain(t) for _n, t in st["found"].limits]
    if ev.brief:
        out += ["", "## " + say("fi.h.chain"), "", "| | %s | %s |" % (say("fi.t.statement"), say("fi.t.level")), "|---|---|---|"]
        out += ["| %s %s | %s | %s |" % (c["id"], say("fi.tac." + c["tactic"]) if "fi.tac." + c["tactic"] in say.text else c["tactic"], plain(c["statement"]), c["level"]) for c in ev.brief["chain"] if ev.host in c.get("hosts", []) + [c.get("to")]]
    for form, head in (("fix", "fi.h.items"), ("sweep", "fi.h.sweeps"), ("question", "fi.h.questions"), ("hygiene", "fi.h.hygiene")):
        out += ["", "## " + say(head), ""]
        for i, r in results.items():
            if r["form"] == form:
                out += item_block(say, rows[i], r, evicted)
    out += ["", "## " + say("fi.h.anomalies"), "", "| | | |", "|---|---|---|"]
    for i, x in ev.register["rows"].items():
        res = x["resolution"]
        how = say("fi.unanswered") if not res else say("fi.by-statement") + ": " + plain(res["who"]) if res["category"] == "statement" else res["category"] + (" " + res["item"] if res.get("item") else "")
        out.append("| %s | %s: %s | %s |" % (i, host_text(x["object"]), host_text(x["detail"]), how))
    out += ["", "## " + say("fi.h.indicators"), "", "| | | | |", "|---|---|---|---|"]
    for bid in ev.order:
        path = ws.at("20_facts", bid, "indicators.tsv")
        for x in core.read_tsv(path) if os.path.lexists(path) else []:
            out.append("| %s | %s | %s | %s |" % (bid, x["indicator"], x["hits"], plain(x["not_searched"])))
    out += ["", "## " + say("fi.h.index"), ""]
    for bid, b in ev.bundles.items():
        rec = b["record"]
        out.append("- %s: %s, %s, manifest %s, kit %s, %s; reported hash: %s; channel %s" % (bid, b["package"]["id"], b["at"], rec["manifest"]["sha256"], rec["kit"]["kit"],
                                                                                          rec["kit"]["echoed"] or "-", rec["reported_hash"], rec["channel"].get("name") or "-"))
    for i, r in ev.offhost.items():
        f = r["fields"]
        out.append("- %s: %s, %s, %s, %s (%s — %s), SHA-256 %s" % (i, r["kind"], r["vantage"], f["how"], plain(f["produced_by"]), f["relation"], say("fi.declared"), r["sha256"]))
    out += ["- " + say("fi.not-returned", id=i) for i, p in a["packages"].items() if p["state"] == "not-returned"]
    n, m = (sum(r[k] for r in results.values()) for k in ("computed", "asserted"))
    out += ["", "## " + say("fi.h.method"), "", "- " + say("fi.sev-method"), "- " + say("fi.elements", n=n, m=m)]
    return "\n".join(out) + "\n"


def item_block(say, row: dict, r: dict, evicted: dict) -> list:
    out = ["### %s — %s" % (r["id"], item_text(say, row)), "", "- **%s**" % words_of(say, r)]
    if r.get("previous_result"):
        out.append("- %s: %s (%s)" % (say("fi.previous"), say("fi." + r["previous_result"]["result"]), (r["previous_result"]["as_of"] or "-")[:10]))
    if r["statement"]:
        out.append("- %s: %s" % (say("fi.t.statement"), plain(r["statement"])))
    if r["form"] in ("fix", "sweep"):
        weak = [q for q in ("single-method", "asserted-element") if q in r["qualifiers"]]
        out.append("- %s: %s (%s)" % (say("fi.t.confidence"), say("fi." + r["confidence"]), r["confidence"]))
        out += ["- %s: %s" % (say("fi.lower"), "; ".join(say("fi." + q) for q in weak))] if weak else []
        if not r["good_news"]:
            i = r["severity"]["inputs"]
            out.append("- %s (%s)" % (say("fi.sev", rating=say("fi.sev." + r["severity"]["rating"])), "; ".join(
                "%s=%s, %s" % (k, x["value"], say("fi." + x["basis"])) for k, x in i.items())))
            out.append("- %s: %s%s" % (say("fi.t.owner"), plain(r["owner"]) if r["owner"] != "unassigned" else say("fi.unassigned"), "; " + plain(r["action"]) if r["action"] else ""))
    if r["eviction_relation"]:
        k = r["eviction_relation"]
        out.append("- " + say("fi.rel." + (k + "-host" if k == "after-shut" and evicted["basis"] == "host" else k)))
    if r["result"] == "not-verified":
        out.append("- " + say("fi." + r["examined"]))
    rest = [q for q in r["qualifiers"] if q not in ("single-method", "asserted-element")]
    out += ["- %s" % "; ".join("%s (%s)" % (say("fi." + q), q) if "fi." + q in say.text else q for q in rest)] if rest else []
    out += ["- " + say("fi.elements", n=r["computed"], m=r["asserted"]), "", "| | %s | %s | %s |" % (say("fi.t.statement"), say("fi.t.result"), say("fi.t.why")), "|---|---|---|---|"]
    for e in r["elements"]:
        why = [say("fi." + e["cause"])] if e["cause"] else []
        why += [host_text(e["why"])] if e["why"] else []
        why += [", ".join(e["steps"] + e["records"])] if e["steps"] or e["records"] else []
        out.append("| %s | %s | %s | %s |" % (e["el"], part_text(say, row, e["el"]), say("fi.part." + e["state"]), "; ".join(why)))
    return out + [""]


def cmd_write(ws, args, ids) -> int:
    ev = judge.Evidence(ws)
    results, evicted = judge.judge(ev, checks.inputs(ws))
    have = checks.stored(ws)
    if {i: core.canonical_hash(r) for i, r in results.items()} != {i: core.canonical_hash(r["record"]) for i, r in have.items()}:
        raise core.Refused("the stored results are not the ones the evidence gives now; run verdict.py set, then the check")
    st = status(ws, ev)
    matrix = totals(results, ev.plan)
    say, rows = Catalogue(args.language or ws.audit["language"]), {r["id"]: r for r in ev.plan["rows"]}
    text = render(ws, ev, results, evicted, st, matrix, say)
    data = {"format": FORMAT, "host_strings": "escaped", "case_id": ws.audit["case_id"], "audit_id": ws.audit["audit_id"], "host": ev.host, "skill_version": core.SKILL_VERSION,
            "status": "final" if st["final"] else "draft", "check": {"id": st["check"], "state": st["state"]}, "seal": st["seal"], "accepted": st["accepted"],
            "brief_revision": ev.plan["frozen"]["brief_revision"], "host_condition": ev.condition, "eviction": evicted, "totals": matrix, "results": [dict(r, title=item_text(say, rows[i])) if r["form"] == "hygiene" else r for i, r in results.items()], "added_items": ev.plan["added"],
            "indicators": sorted({x["indicator"] for bid in ev.order for x in (core.read_tsv(ws.at("20_facts", bid, "indicators.tsv")) if os.path.lexists(ws.at("20_facts", bid, "indicators.tsv")) else [])
                                  if x["hits"] != "-"}),
            "limits": [t for _n, t in st["found"].limits], "written_at": core.now()}
    events = [{k: cell(r[k] if k != "source" else " ".join("%s=%s" % x for x in r[k].items())) for k in TIMELINE} for r in timeline_rows(ws)]
    files = {"findings.md": text, "findings.json": core.dump_json(data), "timeline.tsv": core.tsv(TIMELINE, events)}
    for n, fix in ws.audit.get("fixes", {}).items():
        path = ws.at("kitfix", str(n), "fix.diff")
        if os.path.lexists(path):
            files["fix-%s.diff" % n] = core.read_bytes(path).decode("utf-8", "replace")
    for name, content in files.items():
        # In the machine file each value is looked at by itself: the names of the fields are the script's own words.
        bad = sorted({p for v in strings_of(data) for p in problems_of(v)} - {"raw HTML"}) if name == "findings.json" \
            else [p for p in problems_of(content) if p != "raw HTML" or name == "findings.md"]
        if bad:
            raise core.Refused("%s would hold %s; nothing was written" % (name, " and ".join(bad)))
    folder = ws.at("60_findings", str(1 + sum(1 for n in os.listdir(ws.at("60_findings")) if n.isdigit())))
    core.make_dir(folder)
    sums = ["%s  %s" % (core.write_file(os.path.join(folder, n), c, read_only=True), n) for n, c in sorted(files.items())]
    digest = core.write_file(os.path.join(folder, "SHA256SUMS"), "\n".join(sums) + "\n", read_only=True)
    ids += [os.path.basename(folder), digest[:16]]
    print("%s: %s; findings hash %s" % (folder, data["status"].upper(), digest))
    print(say("fi.signoff", n=matrix["signoff"][0], m=matrix["signoff"][1]))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="findings.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")
    t = sub.add_parser("timeline", help="add or drop an event")
    what = t.add_mutually_exclusive_group(required=True)
    what.add_argument("--add", action="store_true", help="the event as JSON on standard input")
    what.add_argument("--drop", type=int, metavar="N")
    w = sub.add_parser("write", help="write the findings folder")
    w.add_argument("--language", choices=("th", "en"))
    for p, f in ((t, cmd_timeline), (w, cmd_write)):
        p.set_defaults(func=f)
        p.add_argument("--workspace", metavar="DIR", required=True)
    args = ap.parse_args(argv)
    ws = core.Workspace(args.workspace)
    ids, rc = [], 2
    try:
        rc = args.func(ws, args, ids)
    except core.Refused:
        rc = 1
        raise
    finally:
        ws.log("findings.py", args.cmd, ids, rc)
    return rc


if __name__ == "__main__":
    sys.exit(core.run_main(main))
