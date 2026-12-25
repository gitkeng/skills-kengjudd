#!/usr/bin/env python3
"""Turn registered evidence into results, resolve anomalies, check that the audit is complete, accept and seal.

  verdict.py set --workspace DIR [--inputs]          judge every item; --inputs reads what a reader found, as JSON
  verdict.py show --workspace DIR [ID]               one line for each result, or one record in full
  verdict.py eviction --workspace DIR                the computed eviction
  verdict.py anomaly --workspace DIR --add|--resolve JSON on standard input
  verdict.py anomaly --workspace DIR --sheet|--block the block RESOLVE for explanations that rest on a person's word
  verdict.py check --workspace DIR [--block]         the completeness check; --block takes ACK
  verdict.py accept --workspace DIR [--how typed|relayed --reference TEXT --independence WORD] [--block]
  verdict.py seal --workspace DIR

The inputs of set, by item. A script decides every element it can; the reader decides only the others:
  {"T-004": {"elements": {"e1": {"state": "met|deviates|missing", "cite": [CITATION, ...], "note": "..."}},
             "severity": {"reach": {"value": "remote-no-account|remote-with-account|local", "cite": [...]},
                          "gives": {"value": "control|account-rights|information", "cite": [...]}, "reason": "..."},
             "not_applicable": {"ground": "wrong-os|component-absent|belongs-to-other-host", "cite": [...]},
             "statement": "...", "owner": "...", "action": "...", "note": "...",
             "acceptance": {"by": "...", "role": "...", "at": "YYYY-MM-DD", "reference": "...", "said_by": "..."}}}
A citation: {"fact": "BUNDLE TABLE-N"} | {"file": "BUNDLE.N", "line": L} | {"record": "OH-N"} | {"step": "BUNDLE:STEP"} |
{"raw": "BUNDLE:PLACE"} | {"file": ..., "pattern": P, "parameter": X, "asserts": "a-line|no-line"} | {"entry": "CH-01"}.

Nobody types a result word, a time of the eviction, a confidence or a qualifier. Exit codes: 0 done,
1 refused or the check is not complete, 2 usage or environment error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse          # noqa: E402

import view              # noqa: E402
from lha import anomalies, checks, cites, core, intake_keys as keys, judge, sheets      # noqa: E402
from lha.catalogue import Catalogue                                                     # noqa: E402

ITEM_KEYS = ("elements", "severity", "not_applicable", "statement", "owner", "action", "note", "acceptance")
REACH, GIVES = ("remote-no-account", "remote-with-account", "local"), ("control", "account-rights", "information")
INDEPENDENCE = ("independent", "same-line", "self")


def read_json(what: str) -> dict:
    obj = core.parse_json(sys.stdin.buffer.read(core.MAX_JSON + 1), what)
    if not isinstance(obj, dict):
        raise core.Refused("%s is a JSON object" % what)
    return obj


def only(d, allowed, where: str) -> dict:
    if not isinstance(d, dict) or set(d) - set(allowed):
        raise core.Refused("%s takes only: %s" % (where, ", ".join(allowed)))
    return d


def sentence(value, where: str, limit: int = 500) -> str:
    text = keys.clean_text(value, where, limit)
    if cites.banned_word(text):
        raise core.Refused("%s holds the word %s, which reads as a verdict on the host" % (where, cites.banned_word(text)))
    if view.find_credentials(text):
        raise core.Refused("%s holds text shaped like a credential; name the file and the line instead" % where)
    return text


def citations(ev, given, where: str) -> list:
    if not isinstance(given, list) or len(given) > 200:
        raise core.Refused("%s: cite is a list" % where)
    for c in given:
        cites.check(ev, c)
    return given


# --------------------------------------------------------------------- set

def take_inputs(ev, new: dict) -> dict:
    """The recorded inputs with the new ones laid over them, element by element; null takes one away."""
    rows, out = {r["id"]: r for r in ev.plan["rows"] if not r["withdrawn"]}, checks.inputs(ev.ws)
    for ident, given in new.items():
        if ident not in rows:
            raise core.Refused("the plan has no item %s" % core.escape(str(ident)[:20]))
        row, have = rows[ident], out.setdefault(ident, {})
        only(given, ITEM_KEYS, ident)
        by_el = {e["el"]: e for e in row["elements"]}
        for el, x in (given.get("elements") or {}).items():
            where = "%s %s" % (ident, core.escape(str(el)[:10]))
            if el not in by_el:
                raise core.Refused("%s: the design has the elements %s" % (where, ", ".join(by_el)))
            if x is None:
                have.get("elements", {}).pop(el, None)
                continue
            only(x, ("state", "cite", "note"), where)
            if x.get("state") not in judge.WORKED_OUT + (None,):
                raise core.Refused("%s: state is met, deviates or missing" % where)
            by_script = by_el[el]["rule"] != "assessor-read" and by_el[el]["on_host"] == "yes"
            if by_script and x.get("state"):
                raise core.Refused("%s: a script decides this element; only citations of unread lines are taken" % where)
            got = [cites.check(ev, c) for c in citations(ev, x.get("cite") or [], where)]
            if x.get("state") in ("met", "deviates") and not got:
                raise core.Refused("%s: %s needs a citation" % (where, x["state"]))
            cats = {c for e in row["elements"] for c in e["categories"]}
            for c in got:
                if c.get("step") and not checks.linked(ev, ident, c, cats):
                    raise core.Refused("%s: step %s gives none of the categories this item reads" % (where, c["step"]))
            have.setdefault("elements", {})[el] = {"state": x.get("state"), "cite": x.get("cite") or [], "note": sentence(x["note"], where) if x.get("note") else ""}
        if given.get("severity") is not None:
            s = only(given["severity"], ("reach", "gives", "reason"), ident + " severity")
            for name, values in (("reach", REACH), ("gives", GIVES)):
                if s.get(name) is None:
                    continue
                only(s[name], ("value", "cite"), "%s %s" % (ident, name))
                if s[name].get("value") not in values:
                    raise core.Refused("%s %s is one of %s" % (ident, name, ", ".join(values)))
                citations(ev, s[name].get("cite") or [], "%s %s" % (ident, name))
            if s.get("reason"):
                s = dict(s, reason=sentence(s["reason"], ident + " reason"))
            have["severity"] = dict(have.get("severity") or {}, **s)
        if "not_applicable" in given:
            g = given["not_applicable"]
            if g is not None:
                only(g, ("ground", "cite", "host", "os"), ident + " not_applicable")
                if g.get("ground") not in ("wrong-os", "component-absent", "belongs-to-other-host"):
                    raise core.Refused("%s: the ground is wrong-os, component-absent or belongs-to-other-host" % ident)
                citations(ev, g.get("cite") or [], ident + " not_applicable")
            have["not_applicable"] = g
        if given.get("acceptance") is not None:
            a = only(given["acceptance"], ("by", "role", "at", "reference", "said_by"), ident + " acceptance")
            have["acceptance"] = {k: keys.clean_text(v, "%s acceptance" % ident, 200) for k, v in a.items()}
        for k in ("statement", "owner", "action", "note"):
            if given.get(k) is not None:
                have[k] = sentence(given[k], "%s %s" % (ident, k))
    return out


def write_results(ev, given: dict) -> tuple:
    """Judge everything, and write the records that differ from what is stored. A record keeps what it said before."""
    ws = ev.ws
    results, evicted = judge.judge(ev, given)
    have, changed = checks.stored(ws), []
    core.make_dir(ws.at(*checks.RESULTS.split("/")))
    for ident, r in results.items():
        digest = core.canonical_hash(r)
        old = have.get(ident)
        if old and old["sha256"] == digest:
            continue
        history = (old["history"] + [{"at": old["at"], "result": old["record"]["result"], "reasons": old["record"]["reasons"], "sha256": old["sha256"]}]) if old else []
        core.write_file(checks.record_path(ws, ident), core.dump_json({"record": r, "sha256": digest, "at": core.now(), "history": history}))
        ws.log_line("record %s %s" % (ident, digest))
        changed.append(ident)
    for ident in set(have) - set(results):
        os.unlink(checks.record_path(ws, ident))           # withdrawn by an amendment; the plan lists it
        ws.log_line("record %s withdrawn" % ident)
    core.write_file(ws.at("40_verdicts", "eviction.json"), core.dump_json(evicted))
    return results, evicted, changed


def line_of(say, r: dict) -> str:
    word = say("fi." + r["result"])
    if r["result"] == "answered":
        word += ": " + say("fi.answer." + r["answer"])
    if r["reasons"]:
        word += " - " + say("fi." + r["reasons"][0])
    return "%-6s %-20s %s  [%d/%d]" % (r["id"], r["result"], word, sum(1 for e in r["elements"] if e["state"] == "met"), len(r["elements"]))


def cmd_set(ws, args, ids) -> int:
    ev, say = judge.Evidence(ws), Catalogue(ws.audit["language"])
    if not ev.bundles:
        raise core.Refused("no bundle was received yet")
    given = take_inputs(ev, read_json("the inputs")) if args.inputs else checks.inputs(ws)
    core.write_file(ws.at("40_verdicts", "inputs.json"), core.dump_json(given))
    results, evicted, changed = write_results(ev, given)
    ids += changed[:20]
    for i in changed:
        print(line_of(say, results[i]))
    open_ = [e for r in results.values() for e in r["elements"] if e["state"] == "missing" and e["by"] == "asserted" and "no reader" in e["why"]]
    print("%d results, %d changed; %d parts were collected and wait for a reader (verdict.py show ID)" % (len(results), len(changed), len(open_)))
    return 0


def cmd_show(ws, args, ids) -> int:
    say, have = Catalogue(ws.audit["language"]), checks.stored(ws)
    if not args.id:
        for r in have.values():
            print(line_of(say, r["record"]))
        return 0
    if args.id not in have:
        raise core.Refused("no result for %s" % core.escape(args.id[:20]))
    r = have[args.id]["record"]
    ids.append(args.id)
    fence = view.Fence()
    fence.open("result %s" % args.id, "parts, what each rests on, and what is missing")
    for n, e in enumerate(r["elements"], 1):
        fence.line(n, "%s %s %s: %s%s  %s%s" % (e["el"], e["part"], e["by"], e["state"], " (%s)" % e["cause"] if e["cause"] else "", view.cut(e["why"], 300),
                                               "  steps: " + ", ".join(e["steps"]) if e["steps"] else ""))
    fence.close("%s; confidence %s; qualifiers: %s" % (r["result"], r["confidence"], ", ".join(r["qualifiers"]) or "none"))
    return 0


def cmd_eviction(ws, args, ids) -> int:
    ev, say = judge.Evidence(ws), Catalogue(ws.audit["language"])
    _results, evicted, _changed = write_results(ev, checks.inputs(ws))
    print(eviction_text(say, evicted))
    for c in evicted["conditions"]:
        print("condition %d: %s%s" % (c["n"], {True: "holds", False: "fails", None: "not evaluated"}[c["holds"]], "  " + ", ".join(c["items"]) if c["items"] else ""))
    return 0


def eviction_text(say, e: dict) -> str:
    if e["evidenced_at"]:
        return say("fi.shut-outside", time=e["evidenced_at"], source=e["time_source"]) if e["basis"] == "independent" else say("fi.shut-host", time=e["evidenced_at"])
    why = "; ".join("%s%s" % (say("fi.evcond.%d" % c["n"]), " (%s)" % ", ".join(c["items"]) if c["items"] else "") for c in e["conditions"] if c["holds"] is False) or say("fi.evcond.0")
    return say("fi.evict-claimed", time=e["claimed_at"] or "-", who=e["claimed_by"] or "-", why=why)


# --------------------------------------------------------------- anomalies

def cmd_anomaly(ws, args, ids) -> int:
    ev, d = judge.Evidence(ws), anomalies.register(ws)
    if args.add:
        g = only(read_json("the anomaly"), ("category", "object", "detail", "cite"), "an anomaly")
        got = [cites.check(ev, c) for c in citations(ev, g.get("cite") or [], "the anomaly")]
        if not got or not ev.latest:
            raise core.Refused("an anomaly names what shows it")
        ident = "AN-%03d" % (len(d["rows"]) + 1)
        d["rows"][ident] = {"rule": "reader", "category": keys.clean_text(g.get("category") or "", "category", 10), "object": keys.clean_text(g.get("object") or "", "object", 300),
                            "detail": sentence(g.get("detail") or "", "detail", 300), "place": "", "cite": g["cite"], "first": ev.latest, "last": ev.latest, "resolution": None, "by": "reader"}
        anomalies.save(ws, d)
        ids.append(ident)
        print("%s added" % ident)
        return 0
    if args.resolve:
        for ident, g in read_json("the resolutions").items():
            resolve(ev, d, ident, g)
            ids.append(ident)
        anomalies.save(ws, d)
        waiting = [i for i, a in d["rows"].items() if (a["resolution"] or {}).get("category") == "statement" and not a["resolution"].get("sheet_serial")]
        print("%d resolved; %d still have none%s" % (len(ids), sum(1 for a in d["rows"].values() if not a["resolution"]),
                                                    "; %d rest on a person's word and count only after the block RESOLVE (--sheet)" % len(waiting) if waiting else ""))
        return 0
    say = Catalogue(ws.audit["language"])
    waiting = {i: a for i, a in d["rows"].items() if (a["resolution"] or {}).get("category") == "statement" and not a["resolution"].get("sheet_serial")}
    if not waiting:
        raise core.Refused("no explanation waits for a block")
    digest = core.canonical_hash({i: a["resolution"] for i, a in waiting.items()})[:16]
    ids.append(digest)
    if args.sheet:
        lines = [say("vd.resolve.title", host=ev.host), "", say("vd.resolve.what"), ""]
        for i, a in waiting.items():
            lines += [say("vd.resolve.row", id=i, object=a["object"]), "  " + a["detail"], say("vd.resolve.says", who=a["resolution"]["who"], text=a["resolution"]["text"])]
        print(sheets.write_sheet(ws, "40_verdicts", "RESOLVE", digest, lines, say=say), end="")
        return 0
    taken = sheets.take_block(ws, "RESOLVE", digest, read_block())
    for a in waiting.values():
        a["resolution"].update(sheet_serial=taken["serial"], confirmed_at=taken["taken_at"])
    anomalies.save(ws, d)
    ws.save()
    print("%d explanations recorded as somebody's statement" % len(waiting))
    return 0


def resolve(ev, d: dict, ident: str, g: dict) -> None:
    """One anomaly, one way. An object that no list explains is explained by an outside record or a listed entry, never by the host."""
    a = d["rows"].get(ident)
    if not a:
        raise core.Refused("no anomaly %s" % core.escape(str(ident)[:20]))
    if g is None:
        a["resolution"] = None
        return
    only(g, ("category", "cite", "item", "text", "who"), ident)
    if g.get("category") not in anomalies.RESOLUTIONS:
        raise core.Refused("%s: category is one of %s" % (ident, ", ".join(anomalies.RESOLUTIONS)))
    out = {"category": g["category"], "cite": citations(ev, g.get("cite") or [], ident), "at": core.now()}
    if g["category"] == "evidence":
        if not out["cite"]:
            raise core.Refused("%s: an explanation by evidence needs a citation" % ident)
        if a["rule"] in anomalies.LISTED_ONLY:
            for c in out["cite"]:
                r = ev.offhost.get(c.get("record"))
                entry = next((e for e in ev.brief.get("authorised", []) if e["id"] == c.get("entry") and e["counts"]), None)
                if not entry and not (r and r["vantage"] == "outside" and not r["not_accepted_because"]):
                    raise core.Refused("%s: only an accepted record from outside the host or a confirmed entry of the authorised list explains it; what the host says can make it an item or a finding" % ident)
        elif all(c.get("fact", "").split(" ", 1)[-1] == a["place"] for c in out["cite"]):
            raise core.Refused("%s: the object cannot explain itself; cite something else" % ident)
    elif g["category"] == "statement":
        out.update(text=sentence(g.get("text") or "", ident + " text"), who=keys.clean_text(g.get("who") or "", ident + " who", 120))
    elif g["category"] == "item":
        if g.get("item") not in {r["id"] for r in ev.plan["rows"]}:
            raise core.Refused("%s: the plan has no such item; add it first with plan.py amend" % ident)
        out["item"] = g["item"]
    if g.get("text") and "text" not in out:
        out["text"] = sentence(g["text"], ident + " text")
    a["resolution"] = out


def read_block() -> str:
    text = sys.stdin.read(20001)
    if len(text) > 20000:
        raise core.Refused("the block is too long")
    return text


# ------------------------------------------------------------------- check

def state_of(ws, ev, found) -> tuple:
    """(check id, state word, what is still asked)."""
    ident = checks.check_id(ev)
    given = [a for a in ws.audit.get("acks", []) if a["check"] == ident]
    asked = [k for k, rows in found.acks.items() if rows and not any(k in a["ids"] for a in given)]
    if found.failures:
        return ident, "not-complete", asked + found.consents
    return ident, "acknowledgements" if asked or found.consents else "passed", asked + found.consents


def cmd_check(ws, args, ids) -> int:
    ev, say = judge.Evidence(ws), Catalogue(ws.audit["language"])
    found = checks.run(ev)
    ident, state, asked = state_of(ws, ev, found)
    ids.append(ident)
    if args.block:
        taken = sheets.take_block(ws, "ACK", ident, read_block())
        ws.audit.setdefault("acks", []).append({"check": ident, "ids": taken["line_ids"], "at": taken["taken_at"], "sheet_serial": taken["serial"],
                                                "lists": {k: found.acks[k] for k in taken["line_ids"]}})
        ws.save()
        ident, state, asked = state_of(ws, ev, found)
    core.write_file(ws.at("50_check", "check.json"), core.dump_json({"id": ident, "state": state, "at": core.now(), "failures": found.failures, "limits": found.limits,
                                                                    "acks": found.acks, "asked": asked}))
    for n, text in found.failures:
        print("F %2d  %s" % (n, core.escape(view.cut(text, 400))))
    print("%d limit(s) go into the findings" % len(found.limits))
    if state == "not-complete":
        print("result: NOT COMPLETE: %d line(s) fail" % len(found.failures))
        return 1
    if state == "passed":
        print("result: completeness check passed; this line says nothing about the host")
        return 0
    lists = [k for k in asked if k.startswith("AK")]
    if found.consents:
        print("first the block LIMIT: %s (audit.py limit)" % ", ".join(found.consents))
    elif lists:
        lines = [say("vd.ack.title", id=ident, host=ev.host), "", say("vd.ack.what"), ""]
        for k in lists:
            lines += [say("vd.ack." + k)] + ["  - " + x for x in found.acks[k]] + [""]
        print(sheets.write_sheet(ws, "50_check", "ACK", ident, lines, line_ids=tuple(lists), say=say), end="")
    print("result: no check failed; %d acknowledgement(s) still needed from the user: %s" % (len(asked), ", ".join(asked)))
    return 1


# ------------------------------------------------------- acceptance, seal

def table_hash(ws, limits: list) -> str:
    return core.canonical_hash({"results": {i: r["sha256"] for i, r in checks.stored(ws).items()}, "limits": limits})[:16]


def cmd_accept(ws, args, ids) -> int:
    ev, say = judge.Evidence(ws), Catalogue(ws.audit["language"])
    found = checks.run(ev)
    ident, state, _asked = state_of(ws, ev, found)
    if state != "passed":
        raise core.Refused("the completeness check has not passed for the workspace as it stands; run verdict.py check")
    name = keys.person(ws, "assessor").get("name")
    if not name or name == "unknown":
        raise core.Refused("the assessor of record is not named; record the person first (audit.py set)")
    results = {i: r["record"] for i, r in checks.stored(ws).items()}
    digest = table_hash(ws, found.limits)
    ids.append(digest)
    if args.block:
        waiting = ws.audit.get("acceptance_asked") or {}
        if waiting.get("table") != digest:
            raise core.Refused("the results changed after the sheet was written; write a new sheet")
        taken = sheets.take_block(ws, "ACCEPT", digest, read_block())
        ws.audit["acceptance"] = dict(waiting, at=taken["taken_at"], sheet_serial=taken["serial"], check=ident)
        ws.save()
        print("accepted by %s at %s (%s)" % (core.escape(name), taken["taken_at"], waiting["how"]))
        return 0
    if args.how not in ("typed", "relayed") or args.independence not in INDEPENDENCE:
        raise core.Environment("--how typed|relayed and --independence %s are needed" % "|".join(INDEPENDENCE))
    if args.how == "relayed" and not args.reference:
        raise core.Refused("an acceptance that somebody passes on names the document that holds it (--reference)")
    people = ws.audit["people"]
    if (people.get("remediator") or {}).get("name") in (name, (people.get("analyst") or {}).get("name")) and args.independence != "self":
        raise core.Refused("the examiner or the assessor is the person who made the fixes: --independence self")
    ws.audit["acceptance_asked"] = {"table": digest, "name": name, "how": args.how, "independence": args.independence,
                                    "reference": keys.clean_text(args.reference, "--reference", 200) if args.reference else None}
    lines = [say("vd.accept.title", host=ev.host, id=ident, state=say("fi.check.passed")), "", say("vd.accept.what", name=name), "", say("fi.condition.%d" % ev.condition),
             eviction_text(say, core.read_json(ws.at("40_verdicts", "eviction.json"))), "", say("vd.accept.good")]
    lines += ["  " + line_of(say, r) + "  " + ", ".join([r["confidence"]] + r["qualifiers"]) for r in results.values() if r["good_news"]] or ["  " + say("fi.none")]
    lines += ["", say("vd.accept.rest")] + ["  " + line_of(say, r) for r in results.values() if not r["good_news"]]
    lines += ["", say("vd.accept.acks")]
    for a in ws.audit.get("acks", []):
        if a["check"] == ident:
            for k, rows in a["lists"].items():
                lines += ["  " + say("vd.ack." + k)] + ["    - " + x for x in rows]
    lines += ["", say("vd.accept.limits")] + ["  %d %s" % (n, t) for n, t in found.limits]
    print(sheets.write_sheet(ws, "50_check", "ACCEPT", digest, lines, line_ids=("A1",), say=say), end="")
    return 0


def seal_value(ev) -> str:
    ws, audit = ev.ws, ev.ws.audit
    return core.canonical_hash({"check": checks.check_id(ev), "acks": audit.get("acks", []), "acceptance": audit.get("acceptance"),
                                "state": core.read_json(ws.at("50_check", "check.json"))["state"]})


def cmd_seal(ws, args, ids) -> int:
    ev = judge.Evidence(ws)
    ident, state, _asked = state_of(ws, ev, checks.run(ev))
    if state != "passed":
        raise core.Refused("the completeness check has not passed for the workspace as it stands; run verdict.py check")
    value = seal_value(ev)
    core.write_file(ws.at("50_check", "seal.json"), core.dump_json({"seal": value, "check": ident, "at": core.now(), "accepted": bool(ws.audit.get("acceptance"))}))
    ids.append(value[:16])
    print("sealed: %s" % value)
    return 0


# ------------------------------------------------------------ command line

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="verdict.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    def command(name, text, func):
        p = sub.add_parser(name, help=text)
        p.set_defaults(func=func)
        p.add_argument("--workspace", metavar="DIR", required=True)
        return p
    command("set", "judge every item", cmd_set).add_argument("--inputs", action="store_true", help="read what a reader found as JSON from standard input")
    command("show", "print results", cmd_show).add_argument("id", nargs="?", metavar="ID")
    command("eviction", "compute the eviction", cmd_eviction)
    p = command("anomaly", "add or resolve anomalies", cmd_anomaly)
    what = p.add_mutually_exclusive_group(required=True)
    for o in ("--add", "--resolve", "--sheet", "--block"):
        what.add_argument(o, action="store_true")
    command("check", "the completeness check", cmd_check).add_argument("--block", action="store_true", help="read the answer to the ACK sheet from standard input")
    p = command("accept", "acceptance by the assessor of record", cmd_accept)
    p.add_argument("--how", choices=("typed", "relayed"))
    p.add_argument("--independence", choices=INDEPENDENCE)
    p.add_argument("--reference", metavar="TEXT")
    p.add_argument("--block", action="store_true", help="read the answer to the ACCEPT sheet from standard input")
    command("seal", "one hash over everything the findings rest on", cmd_seal)
    args = ap.parse_args(argv)
    ws = core.Workspace(args.workspace)
    ids, rc = [], 2
    try:
        rc = args.func(ws, args, ids)
        ws.save()
    except core.Refused:
        rc = 1
        raise
    finally:
        ws.log("verdict.py", args.cmd, ids, rc)
    return rc


if __name__ == "__main__":
    sys.exit(core.run_main(main))
