#!/usr/bin/env python3
"""The plan of an audit: what each item needs before it counts, frozen before any evidence.

  plan.py draft    --workspace DIR [--inputs] [--show ID]   join every item with a test design
  plan.py freeze   --workspace DIR [--block]                write the plan sheet; take FREEZE
  plan.py resolve  --workspace DIR                          fill lookups from the facts of the probe
  plan.py amend    --workspace DIR [--changes | --block]    write the amendment sheet; take AMEND
  plan.py coverage --workspace DIR [--kit-fix N]            what was collected, per category and item

--inputs and --changes read JSON from standard input, --block reads the answer to the sheet.

  --inputs   {"T-001": {"design": "vuln-package/1",
                        "params": {"package": {"value": "exampled", "from": "CH-01"},
                                   "zone": {"value": "the internet", "said_by": "Anan Example"}},
                        "threshold": {"source": "CS-01", "by": "identity.release", "rows": {"9.3": "2.4.57-11"}},
                        "link": {"control": "T-009", "claim": "not-reachable", "defeats": "...", "end": "2027-03-31"},
                        "depends_on": ["T-004"]}}
  --changes  {"set": {"T-001": {..., "label": "tighten", "reason": "..."}}, "withdraw": {"T-003": "reason"},
              "add": [{"form": "fix", "kind": "persistence", "artefact": {"kind": "unit", "id": "x.service"},
                       "statement": "...", "tactic": "persistence", "anomaly": "AN-004", "reason": "..."}]}

A parameter comes from an entry of the brief, where it must stand literally, or from a
person who said it. Exit codes: 0 done, 1 refused, 2 usage or environment error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse          # noqa: E402
import copy              # noqa: E402
import json              # noqa: E402
import re                # noqa: E402

import view              # noqa: E402
from lha import brief_in, core, criteria, intake_keys, sheets      # noqa: E402
from lha.catalogue import Catalogue                                # noqa: E402

FORMAT = "lha-plan/1"
LABELS = ("add-item", "tighten", "loosen", "correct-source", "re-scope", "add-source", "withdraw")
INPUT_KEYS = ("design", "params", "threshold", "link", "depends_on", "label", "reason")
MAX_TEXT = 300
# A change in one of these changes what the item must show; the other fields only link or mark it.
# OPEN(E): the contract does not list the link to a control. It turns "open" into "compensated",
# so the reading that asks for more consent is taken.
CRITERION = ("design", "statement", "coverage", "elements", "params", "uses", "log_period", "needs_eviction", "change_time",
             "favourable", "link", "form", "kind")


# ------------------------------------------------------------ the brief

def context(ws) -> dict:
    """What the brief in force and the intake give to every row."""
    brief, host = brief_in.current(ws), ws.audit["host_label"]
    record = (ws.audit.get("briefs") or [None])[-1]
    ctx = {"brief": brief, "host": host, "revision": record["revision"] if record else None, "sha256": record["sha256"] if record else None,
           "entries": {}, "items": [], "window": None, "privilege": None, "authorised": None, "eviction": None,
           "role": ws.answer("role-list")}
    if not brief:
        return ctx
    if not record["approval"]:
        raise core.Refused("the item list of brief revision %d is not approved yet; ask the user first (audit.py set --approve-items)"
                           % record["revision"])
    for name in ("windows", "chain", "claims", "indicators", "authorised", "questions", "timeline"):
        ctx["entries"].update((e["id"], e) for e in brief[name])
    ctx["entries"]["host"] = brief_in.host_entry(ws)
    # Every item of this host, and the items of the incident as a whole.
    ctx["items"] = [i for i in brief["items"] if i["host"] in (host, None)]
    starts = [w for w in brief["windows"] if w.get("from")]
    if starts:
        first = min(starts, key=lambda w: w["from"])
        ctx["window"] = {"value": first["from"], "level": first["level"], "from": first["id"]}
    p = brief_in.adversary_privilege(ws)
    ctx["privilege"] = {"value": p["value"], "level": p["level"]}
    allowed = [{k: e[k] for k in ("id", "kind", "value", "level")} for e in brief["authorised"] if e["host"] == host and e["counts"]]
    ctx["authorised"] = {"count": len(allowed), "sha256": core.canonical_hash(allowed)}
    claim = ctx["entries"]["host"].get("eviction_claim")
    if claim:
        ctx["eviction"] = {"claimed_at": claim["claimed_at"], "claimed_by": claim["claimed_by"], "level": "reported"}
    return ctx


def match_of(item: dict, ctx: dict) -> tuple:
    """(what designs are matched against, the artefact kind, the artefact id) of an item."""
    if item.get("match"):
        return item["match"], item["artefact"]["kind"], item["artefact"]["id"]
    if item["form"] == "hygiene":
        return item["id"], "", ""
    if item["origin"] == "precondition":
        store = item["key"].split("|", 3)[3]
        return "pre:" + item["derived_from"][0], "store" if store else "", store
    if item["form"] == "fix":
        named = [ctx["entries"][i]["artefact"] for i in item["derived_from"] if ctx["entries"].get(i, {}).get("artefact")]
        if not named:
            raise core.Refused("%s names no artefact through what it was derived from" % item["id"])
        return "%s:%s" % (named[0]["kind"], named[0]["id"]), named[0]["kind"], named[0]["id"]
    return ("tactic:" + item["tactic"] if item["tactic"] else "universal:" + item["kind"]), "", ""


def level_of(item: dict, ctx: dict) -> str:
    """The strongest level among the entries an item was derived from."""
    order = [ctx["entries"][i]["level"] for i in item["derived_from"] if i in ctx["entries"] and ctx["entries"][i].get("level")]
    return min(order, key=brief_in.LEVELS.index) if order else "reported"


# -------------------------------------------------------------- inputs

def clean(value, what: str, limit: int = MAX_TEXT) -> str:
    return intake_keys.clean_text(value, what, limit)


def read_json(what: str) -> dict:
    data = sys.stdin.buffer.read(core.MAX_JSON + 1)
    obj = core.parse_json(data, what)
    if not isinstance(obj, dict):
        raise core.Refused("%s is a JSON object" % what)
    return obj


def only(d: dict, allowed, where: str) -> None:
    if not isinstance(d, dict):
        raise core.Refused("%s is a JSON object" % where)
    for k in d:
        if k not in allowed:
            raise core.Refused("%s has no field %s; its fields: %s" % (where, core.escape(str(k)[:40]), ", ".join(allowed)))


def merge_inputs(old: dict, new: dict, known) -> dict:
    """Inputs of the items: a later one replaces an earlier one, parameter by parameter; null takes one away."""
    out = copy.deepcopy(old)
    for ident, given in new.items():
        if ident not in known:
            raise core.Refused("the plan has no item %s" % core.escape(str(ident)[:40]))
        only(given, INPUT_KEYS, ident)
        have = out.setdefault(ident, {})
        for k, v in given.items():
            if k == "params":
                only(v, [p for p in v if re.fullmatch(r"[a-z]{1,20}", str(p))], "%s params" % ident)
                have["params"] = {p: x for p, x in dict(have.get("params") or {}, **v).items() if x is not None}
            elif v is None:
                have.pop(k, None)
            else:
                have[k] = v
    return out


def in_entry(value: str, entry) -> bool:
    if isinstance(entry, dict):
        return any(in_entry(value, v) for v in entry.values())
    if isinstance(entry, list):
        return any(in_entry(value, v) for v in entry)
    return isinstance(entry, str) and value in entry


def given_value(name: str, given: dict, ctx: dict) -> dict:
    """A parameter somebody gave: from an entry of the brief, or in a person's word."""
    only(given, ("value", "from", "said_by"), name)
    value = clean(given.get("value", ""), name)
    if given.get("from"):
        entry = ctx["entries"].get(given["from"])
        if entry is None:
            raise core.Refused("%s: the brief has no entry %s" % (name, core.escape(str(given["from"])[:40])))
        if not in_entry(value, entry):
            raise core.Refused("%s: the value does not stand in %s as it is written; quote it, or name who said it" % (name, given["from"]))
        return {"value": value, "level": entry.get("level", "reported"), "from": given["from"]}
    if given.get("said_by"):
        return {"value": value, "level": "reported", "from": "said by " + clean(given["said_by"], name, 100)}
    raise core.Refused("%s needs 'from', an entry of the brief, or 'said_by', a person" % name)


def parameters(design: dict, item: dict, given: dict, ctx: dict) -> tuple:
    """({name: {value, level, from}}, [what is missing]) of a design for one item."""
    _match, kind, ident = match_of(item, ctx)
    out, missing, known = {}, [], []
    for text in criteria.words(design["params"], ";"):
        name, shape, origin = text.split(":", 2)
        known.append(name)
        if origin == "source":
            continue
        where, _at, of_kind = origin.partition("@")
        if name in given:
            out[name] = given_value(name, given[name], ctx)
        elif where.startswith("id") and ident and of_kind in ("", kind):
            value = ident
            if len(where) == 4:                                 # id, a sign, and which part of the two
                sign, part = where[2], int(where[3]) - 1
                cut = ident.rsplit(sign, 1) if sign == ":" else ident.split(sign, 1)
                value = cut[part].strip() if len(cut) == 2 else ""
            out[name] = {"value": value.lower() if shape == "proto" else value, "level": level_of(item, ctx), "from": item["id"]}
        if name not in out:
            if origin != "input?":
                missing.append("%s is empty (takes: %s)" % (name, shape))
            continue
        problem = criteria.shape_problem(shape, out[name]["value"])
        if problem:
            missing.append("%s %s" % (name, problem))
    for name in given:
        if name not in known:
            raise core.Refused("design %s has no parameter %s" % (design["design"], core.escape(name[:40])))
    return out, missing


# --------------------------------------------------- criterion sources

def registered_sources(ws) -> dict:
    """{id: record with its text} of the criterion sources that receive.py offhost registered."""
    out = {}
    for ident, r in ws.audit.get("offhost", {}).items():
        if r["kind"] == "criterion-source":
            data = core.read_bytes(ws.at(r["file"]))
            if core.sha256_bytes(data) != r["sha256"]:
                raise core.Refused("the criterion source %s is no longer the registered file" % core.escape(ident[:20]))
            out[ident] = dict(r, id=ident, text=data.decode("utf-8", "replace"))
    return out


def threshold(given, ws_sources: dict, where: str):
    """The threshold of an item: a value of a registered source, or the rule that looks it up, or None."""
    if given is None:
        return None
    only(given, ("source", "value", "by", "rows"), where + " threshold")
    source = ws_sources.get(given.get("source"))
    if source is None:
        raise core.Refused("%s: a threshold needs a registered source; leave it out, and the plan sheet lists the item until "
                           "one is registered (receive.py offhost, kind criterion-source)" % where)
    single = "value" in given
    rows = {"": given["value"]} if single else given.get("rows")
    if single == ("rows" in given) or not isinstance(rows, dict) or not rows or (not single and given.get("by") not in ("identity.release",
                                                                                                                      "identity.os_id")):
        raise core.Refused("%s: a threshold is one 'value', or 'by' identity.release with 'rows' {release: value}" % where)
    for key, value in rows.items():
        for text in ([value] if single else [key, value]):
            if clean(text, where + " threshold", 120) not in source["text"]:
                raise core.Refused("%s: a value of the threshold does not stand in the text of %s" % (where, source["id"]))
    if single:
        return {"source": source["id"], "value": given["value"]}
    return {"source": source["id"], "value": {"lookup": {"by": given["by"], "rows": dict(sorted(rows.items()))}}}


# ---------------------------------------------------------------- rows

def build_row(item: dict, given: dict, ctx: dict, sources: dict) -> tuple:
    """(row, what is missing in it) - the join of one item with its design."""
    ident, what = item["id"], []
    match, _kind, artefact = match_of(item, ctx)
    names = criteria.designs_for(item["form"], item["kind"], match)
    if not names:
        raise core.Refused("%s: no test design fits a %s item of kind %s (%s)" % (ident, item["form"], item["kind"], core.escape(match[:80])))
    chosen = given.get("design") or names[0]
    if chosen not in names:
        raise core.Refused("%s: design %s does not fit it; these do: %s" % (ident, core.escape(str(chosen)[:40]), ", ".join(names)))
    design = criteria.library().designs[chosen]
    params, missing = parameters(design, item, given.get("params") or {}, ctx)
    what += missing
    values = {k: v["value"] for k, v in params.items()}
    limit = threshold(given.get("threshold"), sources, ident)
    if limit and "threshold:" not in design["params"]:
        raise core.Refused("%s: design %s has no threshold" % (ident, chosen))
    if limit:
        values["threshold"] = limit
    elements = [criteria.bind_element(e, values, {"@window-start": ctx["window"]}) for e in design["elements"]
                if e["role"] in ("-", ctx["role"])]
    for e in elements:
        if e["period"] == "window" and not ctx["window"]:
            what.append("%s: the brief gives no start of the incident window; enter one, of level inferred or reported if nothing "
                        "better is known" % e["el"])
        elif not missing:
            what += ["%s: %s" % (e["el"], p) for p in criteria.element_problems(e)]
    if not elements:
        what.append("the design has no element")
    if item["form"] in ("sweep", "question") and not any(e["categories"] for e in elements):
        what.append("the design names no category")
    if item["form"] == "fix" and item["kind"] == "malware" and not artefact:
        what.append("a malware item names an artefact; \"no malware remains\" is a sweep")
    entry_steps = [ctx["entries"][i] for i in item["derived_from"] if i.startswith("CH-") and i in ctx["entries"]]
    entry_point = item["form"] == "fix" and item["kind"] == "credential" and any(c["tactic"] == "initial-access" for c in entry_steps)
    uses = {k: ctx[k] for k in criteria.words(design["uses"])}
    row = {
        "id": ident, "form": item["form"], "kind": item["kind"], "host": item["host"], "tactic": item["tactic"], "origin": item["origin"],
        "derived_from": item["derived_from"], "statement": item["statement"], "design": chosen, "params": params,
        "coverage": design["coverage"], "elements": elements, "uses": uses,
        "log_period": {"from": "@window-start", "to": "the collection"} if design["log_period"] == "window" else None,
        "needs_eviction": design["needs_eviction"] == "yes" and not entry_point, "eviction": None,
        "change_time": bound_time(design["change_time"], values), "shut_time": bound_time(design["shut_time"], values),
        "access_path": item["access_path"], "entry_point": entry_point, "favourable": design["favourable"],
        "depends_on": [], "waits_for": criteria.words(design["depends_on"]), "control_claims": criteria.words(design["control_claims"]), "link": None,
        "claimed": [{k: ctx["entries"][i][k] for k in ("id", "when", "by")} for i in item["derived_from"]
                    if i.startswith("CL-") and i in ctx["entries"]],
        "severity_inputs": item["severity_inputs"], "voids": criteria.words(design["voids"]), "retest": criteria.words(design["retest"]),
        "outside": criteria.words(design["outside"]), "wrong": design["wrong"], "cannot": design["cannot"],
        "sources": criteria.words(design["source"]), "withdrawn": None}
    if item.get("anomaly"):
        row["anomaly"] = item["anomaly"]
    if row["needs_eviction"]:
        row["eviction"] = dict({"rule": "as computed at judgement"}, **(ctx["eviction"] or {"claimed_at": None, "claimed_by": None, "level": None}))
    if (item["access_path"] or entry_point) and not row["shut_time"]:
        what.append("the design names no fact that dates when the way in was shut")
    return row, what


def bound_time(text: str, values: dict):
    """The fact that dates a change, as a field with its filter, or one of the two words for a time no fact gives."""
    if text == "-":
        return None
    if text in criteria.TIME_WORDS:
        return text
    field = criteria.parse_conditions(text + " present")[0]
    return {k: v for k, v in criteria.bind(field, values).items() if k in ("field", "where")}


def hygiene_items(ctx: dict) -> list:
    return [{"id": d["match"], "form": "hygiene", "kind": "-", "host": ctx["host"], "tactic": None, "origin": criteria.BASELINE, "derived_from": [],
             "statement": "", "access_path": False, "severity_inputs": {}}
            for d in criteria.library().designs.values() if d["form"] == "hygiene"]


def link_rows(rows: list, inputs: dict, problems: dict) -> None:
    """depends_on[] and the link to a compensating control: both name other rows of the plan."""
    by_id = {r["id"]: r for r in rows if not r["withdrawn"]}
    entry = [r["id"] for r in by_id.values() if r["form"] == "fix" and r["tactic"] == "initial-access"] \
        or [r["id"] for r in by_id.values() if r["form"] == "question" and r["tactic"] == "initial-access"]
    standing = {"logging-item": [r["id"] for r in by_id.values() if r["derived_from"] == ["P-LOG"]], "entry-point": entry}
    for row in by_id.values():
        given = inputs.get(row["id"], {})
        ids = [i for token in row.pop("waits_for") for i in standing[token]] + list(given.get("depends_on") or [])
        for i in ids:
            if i not in by_id:
                raise core.Refused("%s cannot wait for %s: the plan has no such row" % (row["id"], core.escape(str(i)[:40])))
        row["depends_on"] = sorted(set(ids) - {row["id"]})
        if given.get("link"):
            row["link"] = control_link(row, given["link"], by_id, problems)
    for row in rows:
        row.pop("waits_for", None)
    for row in by_id.values():
        if waits_for_itself(row["id"], by_id):
            raise core.Refused("%s waits for itself through depends_on" % row["id"])


def waits_for_itself(ident: str, by_id: dict) -> bool:
    todo, seen = list(by_id[ident]["depends_on"]), set()
    while todo:
        i = todo.pop()
        if i == ident:
            return True
        if i not in seen:
            seen.add(i)
            todo += by_id[i]["depends_on"]
    return False


def control_link(row: dict, given: dict, by_id: dict, problems: dict) -> dict:
    only(given, ("control", "claim", "defeats", "end"), "%s link" % row["id"])
    control, claim = by_id.get(given.get("control")), given.get("claim")
    if row["form"] != "fix" or control is None or control["form"] != "fix" or control is row:
        raise core.Refused("%s: a link joins a fix item with another fix item of the plan" % row["id"])
    if claim not in criteria.CONTROL_CLAIMS:
        raise core.Refused("%s: a control claims one of %s" % (row["id"], ", ".join(criteria.CONTROL_CLAIMS)))
    if control["kind"] != criteria.CONTROL_CLAIMS[claim] or claim not in control["control_claims"]:
        raise core.Refused("%s: a control that claims %s is an item of kind %s with a design that shows it; %s is of kind %s, design %s"
                           % (row["id"], claim, criteria.CONTROL_CLAIMS[claim], control["id"], control["kind"], control["design"]))
    end = intake_keys.clean_day(str(given.get("end") or ""), "%s link end" % row["id"])
    if end < core.now()[:10]:
        problems.setdefault(row["id"], []).append("the end date of its control has passed")
    return {"control": control["id"], "claim": claim, "defeats": clean(given.get("defeats", ""), "%s link defeats" % row["id"]), "end": end}


# ------------------------------------------------------- the whole plan

def version_of(row: dict) -> str:
    return core.canonical_hash(row)


def plan_hash(versions: list) -> str:
    return core.canonical_hash([[v["id"], v["version"]] for v in versions])


def frozen_values(ctx: dict) -> dict:
    """What is frozen beside the rows. It has a version of its own, so the plan hash covers it."""
    return {"host": ctx["host"], "brief_revision": ctx["revision"], "brief_sha256": ctx["sha256"], "window": ctx["window"],
            "privilege": ctx["privilege"], "authorised": ctx["authorised"], "eviction": ctx["eviction"], "role": ctx["role"],
            "baseline": criteria.BASELINE}


def assemble(ws, ctx: dict, inputs: dict, added=(), withdrawn=None, before=None, facts=None) -> dict:
    """Every row of the plan. A row of the plan before stays as it was unless something it is made from changed."""
    withdrawn, sources, problems, basis = withdrawn or {}, registered_sources(ws), {}, {}
    old = {r["id"]: r for r in before["rows"]} if before else {}
    old_basis = before["basis"] if before else {}
    old_version = {v["id"]: v for v in before["versions"]} if before else {}
    items = ctx["items"] + list(added)
    gone = [before["items"][i] for i in withdrawn if i not in {x["id"] for x in items}]
    rows, versions = [], []
    for item in items + gone + hygiene_items(ctx):
        row, missing = build_row(item, inputs.get(item["id"], {}), ctx, sources)
        if item["id"] in withdrawn:
            row["withdrawn"] = {"reason": withdrawn[item["id"]]}
        elif missing:
            problems[item["id"]] = missing
        rows.append(row)
    link_rows(rows, inputs, problems)
    for n, row in enumerate(rows):
        ident = row["id"]
        basis[ident] = version_of(row)
        if old_basis.get(ident) == basis[ident]:
            rows[n] = old[ident]                         # with the lookups that were filled since
            versions.append(old_version[ident])
            continue
        fresh = version_of(row)
        filled = bool(facts) and fill_lookups(row, facts, sources)
        versions.append({"id": ident, "version": version_of(row), "resolved_from": fresh if filled else None})
    values = frozen_values(ctx)
    versions.insert(0, {"id": "FROZEN", "version": version_of(values), "resolved_from": None})
    return {"format": FORMAT, "hash": plan_hash(versions), "audit_id": ws.audit["audit_id"], "frozen": values, "rows": rows, "versions": versions,
            "basis": basis, "inputs": inputs, "added": list(added), "withdrawn": withdrawn, "items": {i["id"]: i for i in items + gone},
            "problems": problems}


def plan_path(ws, digest: str) -> str:
    return ws.at("01_plan", "plan-%s.json" % digest[:16])


def hash_in_force(ws) -> str:
    p = ws.audit.get("plan") or {}
    return p.get("f1_hash") or p.get("f0_hash") or ""


def read_plan(ws, digest: str) -> dict:
    """A frozen plan by its hash; every version and the hash are computed again."""
    plan = core.read_json(plan_path(ws, digest))
    have = {"FROZEN": version_of(plan["frozen"])}
    have.update((r["id"], version_of(r)) for r in plan["rows"])
    if plan["hash"] != digest or plan_hash(plan["versions"]) != digest or {v["id"]: v["version"] for v in plan["versions"]} != have:
        raise core.Refused("the stored plan %s was changed after it was frozen" % digest[:16])
    return plan


def in_force(ws) -> dict:
    """The plan in force. Refuses where none is frozen."""
    digest = hash_in_force(ws)
    if not digest:
        raise core.Refused("no plan is frozen; run plan.py draft, then plan.py freeze")
    return read_plan(ws, digest)


def store(ws, plan: dict, kind: str, **more) -> None:
    """Keep the plan under its hash for ever, and put it in force."""
    path = plan_path(ws, plan["hash"])
    if not os.path.exists(path):
        core.write_file(path, core.dump_json({k: v for k, v in plan.items() if k != "problems"}), read_only=True)
    state = ws.audit["plan"]
    before = hash_in_force(ws)
    if kind == "freeze":
        state.update(state="F0", f0_hash=plan["hash"], f1_hash=None)
    elif kind == "resolve":
        state.update(state="F1", f1_hash=plan["hash"])
    else:                                              # an amendment replaces the hash in force and leaves the state
        state["f1_hash" if state.get("f1_hash") else "f0_hash"] = plan["hash"]
    state["pending"] = None
    state.setdefault("history", []).append(dict({"kind": kind, "hash": plan["hash"], "from": before or None, "at": core.now()}, **more))
    ws.save()


# --------------------------------------------------------------- words

def phrase(say, key: str, values: dict) -> str:
    """A catalogue text with the parameters it names; one that was left out reads "any"."""
    names = set(re.findall(r"\{(\w+)\}", say.text.get(key, "")))
    return say(key, **{n: view.cut(str(values[n]), 160) if values.get(n) else say("plan.any") for n in names})


def element_text(say, row: dict, e: dict) -> str:
    """What must be seen for one element: its phrase, or the name of the category that a sweep reads."""
    return phrase(say, "plan." + ("" if e["say"].startswith("cat.") else "say.") + e["say"], {k: v["value"] for k, v in row["params"].items()})


def reader_sentence(say, row: dict, e: dict) -> str:
    """The sentence that must be true for an element a person reads."""
    text = element_text(say, row, e)
    return say("plan.read.category", category=text) if e["say"].startswith("cat.") else text


def sentence(say, row: dict) -> list:
    """The one sentence of an item, and the short lines that belong to it."""
    form, texts = row["form"], {"seen": [], "revert": [], "outside": []}
    for e in row["elements"]:
        group = "outside" if e["on_host"] == "no" else "revert" if e["part"] == "revert" else "seen"
        texts[group].append("%s (%s)" % (element_text(say, row, e), e["categories"][0] if e["say"].startswith("cat.") else e["el"]))
    join = (", " if form in ("sweep", "question") else "; ").join
    outside = say("plan.part." + ("outside" if form == "fix" else "also"), list=join(texts["outside"])) if texts["outside"] else ""
    if form == "fix" and not texts["seen"] and not texts["revert"]:
        out = [say("plan.line.fix.outside", id=row["id"], outside=join(texts["outside"]))]
    elif form == "fix":
        revert = say("plan.part.revert", list=join(texts["revert"])) if texts["revert"] else ""
        out = [say("plan.line.fix", id=row["id"], seen=join(texts["seen"]), revert=revert, outside=outside)]
    elif form == "hygiene":
        out = [say("plan.line.hygiene", id=row["id"], seen=join(texts["seen"]))]
    else:
        key = "plan.line.sweep" if form == "sweep" else "plan.line.question." + row["favourable"]
        out = [say(key, id=row["id"], seen=join(texts["seen"]), outside=outside)]
    if row["needs_eviction"]:
        out.append(say("plan.line.eviction"))
    for c in (c for e in row["elements"] for c in e["conditions"] if c.get("threshold")):
        if c["unsourced"]:
            out.append(say("plan.line.threshold.none"))
        elif isinstance(c["value"], dict):
            out.append(say("plan.line.threshold.lookup", source=c["source"]))
        else:
            out.append(say("plan.line.threshold.value", value=c["value"], source=c["source"]))
    if row["outside"]:
        out.append(say("plan.line.outside", list=", ".join(say("plan.gap." + c) for c in row["outside"])))
    if row["link"]:
        out.append(say("plan.line.link", **row["link"]))
    if row["depends_on"]:
        out.append(say("plan.line.depends", ids=", ".join(row["depends_on"])))
    return out


def item_lines(say, row: dict) -> list:
    marks = [say("plan.mark." + m) for m, on in (("way-in", row["access_path"]), ("entry-point", row["entry_point"])) if on]
    head = "%s  %s  %s%s" % (row["id"], row["kind"] if row["form"] != "hygiene" else criteria.BASELINE, row["design"],
                             "  [%s]" % ", ".join(marks) if marks else "")
    quoted = ['  "%s"' % view.cut(row["statement"], 500)] if row["statement"] else []
    return [head] + quoted + ["  " + t for t in sentence(say, row)]


def frozen_lines(say, f: dict) -> list:
    if f["brief_revision"] is None:
        return []
    out = [say("plan.frozen.window", value=f["window"]["value"], level=f["window"]["level"]) if f["window"] else say("plan.frozen.nowindow"),
           say("plan.frozen.privilege", **f["privilege"]),
           say("plan.frozen.authorised", count=f["authorised"]["count"], revision=f["brief_revision"]),
           say("plan.frozen.eviction", when=f["eviction"]["claimed_at"], who=f["eviction"]["claimed_by"]) if f["eviction"]
           else say("plan.frozen.noeviction")]
    return ["  " + t for t in out]


def unsourced(plan: dict) -> list:
    return [r["id"] for r in plan["rows"] if not r["withdrawn"] and any(c.get("unsourced") for e in r["elements"] for c in e["conditions"])]


def rule_counts(plan: dict) -> dict:
    count = {r: 0 for r in criteria.RULES}
    for e in (e for r in plan["rows"] if not r["withdrawn"] for e in r["elements"]):
        count[e["rule"]] += 1
    return count


def retest_lines(ws, say, plan: dict) -> list:
    """In a re-test: which rows are those of the earlier audit."""
    if not ws.audit.get("retest_of"):
        return []
    folder = ws.at("01_plan", "earlier")
    names = sorted(n for n in os.listdir(folder) if n.endswith(".json")) if os.path.isdir(folder) else []
    if not names:
        raise core.Refused("this audit tests an earlier one again, and the plan rows of that audit are not here")
    # A row whose lookups were filled from the probe is compared as it was before that.
    earlier = {v["id"]: v.get("resolved_from") or v["version"] for v in core.read_json(os.path.join(folder, names[-1]))["versions"]}
    same = [v["id"] for v in plan["versions"][1:] if earlier.get(v["id"]) == v["version"]]
    other = [v["id"] for v in plan["versions"][1:] if v["id"] not in same]
    return [say("plan.freeze.unchanged", ids=", ".join(same) or "-"), say("plan.freeze.changed", ids=", ".join(other) or "-"), ""]


def say_of(ws) -> Catalogue:
    return Catalogue(ws.audit["language"])


# --------------------------------------------------------------- draft

def draft_inputs(ws) -> dict:
    path = ws.at("01_plan", "draft.json")
    return core.read_json(path)["inputs"] if os.path.exists(path) else {}


def cmd_draft(ws, args, ids) -> None:
    if args.show:
        return show(ws, args.show)
    if hash_in_force(ws):
        raise core.Refused("the plan is frozen; a change is an amendment (plan.py amend)")
    ctx, inputs = context(ws), draft_inputs(ws)
    if args.inputs:
        known = {i["id"] for i in ctx["items"] + hygiene_items(ctx)}
        inputs = merge_inputs(inputs, read_json("the inputs"), known)
    plan = assemble(ws, ctx, inputs)
    core.write_file(ws.at("01_plan", "draft.json"), core.dump_json({"inputs": inputs, "hash": plan["hash"], "at": core.now()}))
    ws.audit["plan"]["state"] = "draft"
    ws.save()
    ids.append(plan["hash"][:16])
    print("draft %s: %d rows" % (plan["hash"][:16], len(plan["rows"])))
    for row in plan["rows"]:
        others = [n for n in criteria.designs_for(row["form"], row["kind"], match_of(plan["items"][row["id"]], ctx)[0]) if n != row["design"]] \
            if row["form"] != "hygiene" else []
        print("%-6s %-9s %-16s %-28s%s" % (row["id"], row["form"], row["kind"], row["design"], "  also fits: " + ", ".join(others) if others else ""))
        for p in plan["problems"].get(row["id"], []):
            print("       missing: " + core.escape(p))
    no_source = unsourced(plan)
    if no_source:
        print("no source for the threshold yet: %s" % ", ".join(no_source))
    if ctx["role"] is None:
        print("missing: the intake answer role-list (audit.py set role-list ...)")
    print("%d item(s) with something missing" % len(plan["problems"]))


def show(ws, ident: str) -> None:
    """One row in full: of the plan in force, else of the draft."""
    say, plan = say_of(ws), in_force(ws) if hash_in_force(ws) else assemble(ws, context(ws), draft_inputs(ws))
    row = next((r for r in plan["rows"] if r["id"] == ident), None)
    if row is None:
        raise core.Refused("the plan has no row %s" % core.escape(ident[:40]))
    out = item_lines(say, row)
    for e in row["elements"]:
        rule = ["%s %s %s" % (_field_text(c), c["operator"], "" if c["value"] is None else _value_text(c["value"])) for c in e["conditions"]] \
            + ["%s [%s] %s" % (p["pattern"], p["parameter"], p["asserts"]) for p in e["patterns"]] \
            + ([reader_sentence(say, row, e)] if e["rule"] == "assessor-read" else [])
        out.append("  %-4s %-10s on host: %-13s %s%s: %s" % (e["el"], e["part"], e["on_host"], e["rule"], " (guard)" if e["guard"] else "", "; ".join(rule)))
        out.append("       from: %s" % ("; ".join(e["collect"]) if e["collect"] else "off-host: " + ", ".join(e["offhost"])))
    out += ["  done wrongly when: " + say("plan.wrong." + row["wrong"]), "  cannot prove: " + say("plan.cannot." + row["cannot"]),
            "  void when: " + "; ".join(say("plan.void." + v) for v in row["voids"]),
            "  test again: " + "; ".join(phrase(say, "plan.retest." + r.partition(":")[0], {"n": r.partition(":")[2]}) for r in row["retest"]),
            "  sources: " + ", ".join(row["sources"])]
    print("\n".join(core.escape(line) for line in out))


def _field_text(f: dict) -> str:
    return f["field"] + (" [%s]" % ", ".join("%s=%s" % kv for kv in sorted(f["where"].items())) if f["where"] else "")


def _value_text(v) -> str:
    if isinstance(v, dict) and "lookup" in v:
        return "the row for %s of %s" % (v["lookup"]["by"], ", ".join("%s: %s" % kv for kv in v["lookup"]["rows"].items()))
    return _field_text(v) if isinstance(v, dict) else "(%s)" % ", ".join(v) if isinstance(v, list) else str(v)


# -------------------------------------------------------------- freeze

def check_templates(plan: dict) -> None:
    """Every template a row names is one of the kit."""
    from lha import kit
    known = kit.load().templates
    for row in plan["rows"]:
        for name in {c.split()[0] for e in row["elements"] for c in e["collect"]}:
            if name not in known:
                raise core.Refused("%s: the kit has no template %s" % (row["id"], name))


def ready(ws) -> dict:
    """The draft as it would be frozen now; refuses while something in it is empty or not decidable."""
    if hash_in_force(ws):
        raise core.Refused("the plan is frozen already; a change is an amendment (plan.py amend)")
    if not os.path.exists(ws.at("01_plan", "draft.json")):
        raise core.Refused("there is no draft; run plan.py draft first")
    ctx = context(ws)
    if ctx["role"] is None:
        raise core.Refused("the intake answer role-list is missing: it decides which categories the sweeps name")
    plan = assemble(ws, ctx, draft_inputs(ws))
    if plan["problems"]:
        for ident, what in plan["problems"].items():
            for p in what:
                print("%s: %s" % (ident, core.escape(p)))
        raise core.Refused("%d item(s) have an empty field or a criterion that cannot be decided; see the lines above" % len(plan["problems"]))
    check_templates(plan)
    return plan


def approver(ws) -> str:
    name = intake_keys.person(ws, "analyst").get("name")
    if not name:
        raise core.Refused("nobody is recorded as the analyst, who approves the plan (audit.py set --person analyst)")
    return name


def freeze_lines(ws, say, plan: dict) -> list:
    rows, f = plan["rows"], plan["frozen"]
    hygiene = sum(1 for r in rows if r["form"] == "hygiene")
    count, missing = rule_counts(plan), unsourced(plan)
    out = [say("plan.freeze.title", host=ws.audit["host_label"], case=ws.audit["case_id"]), say("plan.freeze.hash", hash=plan["hash"]), "",
           say("plan.freeze.what"), say("plan.freeze.approver", name=approver(ws)), "",
           say("plan.freeze.rows", total=len(rows), items=len(rows) - hygiene, revision=f["brief_revision"], hygiene=hygiene, baseline=criteria.BASELINE)
           if f["brief_revision"] is not None else say("plan.freeze.nobrief", hygiene=hygiene, baseline=criteria.BASELINE),
           say("plan.freeze.rules", facts=count["fact-condition"], patterns=count["shipped-pattern"], reads=count["assessor-read"]),
           say("plan.freeze.nosource", ids=", ".join(missing)) if missing else say("plan.freeze.allsourced"), ""]
    if f["brief_revision"] is not None:
        out += [say("plan.frozen.head")] + frozen_lines(say, f) + [""]
    out += retest_lines(ws, say, plan)
    for form in criteria.FORMS:
        part = [r for r in rows if r["form"] == form]
        if part:
            out += ["== " + say("plan.head." + form)] + ([say("plan.head.hygiene.note"), ""] if form == "hygiene" else [])
            out += [line for r in part for line in item_lines(say, r) + [""]]
    return out


def cmd_freeze(ws, args, ids) -> None:
    if args.block:
        return take_freeze(ws, ids)
    say, plan = say_of(ws), ready(ws)
    ids.append(plan["hash"][:16])
    ws.audit["plan"]["pending"] = {"verb": "FREEZE", "hash": plan["hash"]}
    print(sheets.write_sheet(ws, "01_plan", "FREEZE", plan["hash"], freeze_lines(ws, say, plan), say=say), end="")


def read_block() -> str:
    return sys.stdin.read(64 * 1024)


def pending(ws, verb: str) -> str:
    p = ws.audit["plan"].get("pending") or {}
    if p.get("verb") != verb:
        raise core.Refused("no %s sheet waits for a block" % verb)
    return p["hash"]


def take_freeze(ws, ids) -> None:
    digest = pending(ws, "FREEZE")
    ids.append(digest[:16])
    plan = ready(ws)
    if plan["hash"] != digest:
        raise core.Refused("the draft changed after its sheet was written; write a new sheet")
    name = approver(ws)
    taken = sheets.take_block(ws, "FREEZE", digest, read_block())
    store(ws, dict(plan, approved={"by": name, "at": taken["taken_at"], "sheet_serial": taken["serial"]}), "freeze",
          by=name, sheet_serial=taken["serial"])
    print("plan frozen: %s, approved by %s at %s" % (digest, core.escape(name), taken["taken_at"]))


# ------------------------------------------------------------- resolve

def fill_lookups(row: dict, facts: dict, sources: dict) -> bool:
    """Replace every lookup rule of a row whose fact is known by the value of its row in the source."""
    done = False
    for c in (c for e in row["elements"] for c in e["conditions"]):
        rule = c["value"].get("lookup") if isinstance(c["value"], dict) else None
        fact = facts.get(rule["by"]) if rule else None
        if not fact or fact["value"] not in rule["rows"]:
            continue
        value = rule["rows"][fact["value"]]
        lines = sources[c["source"]]["text"].split("\n")
        c.update(value=value, resolved={"by": rule["by"], "fact": fact["value"], "cite": fact["cite"], "source": c["source"],
                                        "source_line": next((n for n, ln in enumerate(lines, 1) if value in ln), None)})
        done = True
    return done


def open_lookups(plan: dict) -> list:
    return [(r["id"], c["value"]["lookup"]) for r in plan["rows"] if not r["withdrawn"] for e in r["elements"] for c in e["conditions"]
            if isinstance(c["value"], dict) and "lookup" in c["value"]]


def identity_facts(ws) -> dict:
    """{"identity.release": {value, cite}, ...} from the newest received bundle."""
    import facts
    bundle = intake_keys.newest_bundle(ws)
    if not bundle:
        raise core.Refused("no bundle was received yet; the lookups of the plan are filled from the facts of the probe")
    rows = facts.table_rows(ws, bundle, "identity")
    # A value whose place in the output is not proven may belong to another file: it chooses no threshold.
    rows = [r for r in rows if r.get("boundaries") != "unverified"]
    return {"identity." + k: {"value": rows[0][k], "cite": "%s %s" % (bundle, rows[0]["id"])} for k in ("release", "os_id") if rows and rows[0][k]}


def cmd_resolve(ws, args, ids) -> None:
    plan = in_force(ws)
    facts = identity_facts(ws)
    sources = registered_sources(ws)
    before = plan["hash"]
    for row, v in zip(plan["rows"], plan["versions"][1:]):
        old = v["version"]
        if not row["withdrawn"] and fill_lookups(row, facts, sources):
            v.update(version=version_of(row), resolved_from=v["resolved_from"] or old)
            print("%s: filled from %s" % (row["id"], "; ".join(
                "%s line %s for %s (%s)" % (c["resolved"]["source"], c["resolved"]["source_line"], core.escape(c["resolved"]["fact"]), c["resolved"]["cite"])
                for e in row["elements"] for c in e["conditions"] if c.get("resolved"))))
    plan["hash"] = plan_hash(plan["versions"])
    ws.audit["plan"]["facts"] = facts
    store(ws, plan, "resolve")
    ids.append(plan["hash"][:16])
    for ident, rule in open_lookups(plan):
        print("%s: the source has no row for %s %s; that needs an amendment" % (
            ident, rule["by"], core.escape((facts.get(rule["by"]) or {"value": "(not collected)"})["value"][:80])))
    print("plan resolved: %s%s" % (plan["hash"], "" if plan["hash"] != before else " (no row changed)"))


# ----------------------------------------------- steps that were collected

def kit_with(folder: str = ""):
    """The kit of this skill, with the template table of a field fix laid over it where folder names one."""
    from lha import kit
    release = kit.load()
    if not folder:
        return release
    return type(release)(release.path, dict(release.data, **{"templates.tsv": core.read_bytes(os.path.join(folder, "templates.tsv"))}))


def step_records(ws) -> list:
    """Every step of every package: what the bundle records, or not-run where no bundle came back or it has no record."""
    from lha import anomalies, grammar, kit, reading
    out, window = [], anomalies.window_start(ws)

    def in_time(word, reason, note):
        """A step that looked back to a day after the start of the window saw a part of it, whatever its status says."""
        m = re.search(r"\bsince=(\d{4}-\d\d-\d\d)", note)
        return word, reason, note + " since-after-window" if m and window and m.group(1) > window[:10] else note
    for ident, p in ws.audit["packages"].items():
        spec, path = {}, ws.at("02_packages", ident, "package", "spec")
        if os.path.exists(path):
            table = kit_with(ws.at("02_packages", ident, "kitfix") if p.get("kit_fix") else "")
            spec = {s.id: s for s in grammar.parse_spec(core.read_bytes(path), table, mode=p.get("kind") or "").steps}
        back = p.get("returned") if p.get("state") == "received" else None
        got = (back.get("bundle") or back.get("id")) if isinstance(back, dict) else back
        records, withheld = {}, set()
        if got:
            b, _record = reading.registered_bundle(ws, got)
            records, withheld = b.steps, {w["step"] for w in b.withheld.values()}
        for step_id, r in records.items():
            step = spec.get(step_id) or (kit.fixed_steps().get(step_id) or (None, None))[1]
            out.append({"id": step_id, "template": r["template"], "serves": r["serves"] or "", "params": step.params if step else {},
                        "parts": [("withheld", "", "") if step_id in withheld else in_time(*split_status(x)) for x in r["parts"].values()],
                        "package": ident, "bundle": got})
        out += [{"id": s.id, "template": s.template, "serves": s.serves, "params": s.params, "parts": [("not-run", "", "")],
                 "package": ident, "bundle": ""} for i, s in spec.items() if i not in records]
    return joined(out)


def joined(records: list) -> list:
    """The slices of one step as one record: it gave its answer only where every slice did."""
    out, whole = [], {}
    for r in records:
        base, dot, _k = r["id"].partition(".")
        if not dot:
            out.append(dict(r, ids=[r["id"]]))
            continue
        k = (r["package"], base)
        if k not in whole:
            whole[k] = dict(r, id=base, ids=[], parts=[])
            out.append(whole[k])
        whole[k]["ids"].append(r["id"])
        whole[k]["parts"] += r["parts"]
    return out


def split_status(part: dict) -> tuple:
    """(status word, its reason, note) of one part of a step."""
    m = re.fullmatch(r"([a-z-]+)(?: \((.+)\))?", part["status"])
    return m.group(1), m.group(2) or "", part.get("note") or ""


# What a step gave, by its status word. "cannot": no other run of the same step can do better.
_RETRY = ("budget", "interrupt", "space", "not-in-stage", "mount-blocked", "proc-blocked", "load")
_NOTHING_THERE = ("module-not-loaded", "daemon-not-running", "gate")
GRADES = ("complete", "partial", "withheld", "none", "cannot")


def grade_part(status: str, reason: str, note: str) -> tuple:
    """(grade, the one word of why), by the decision table from the status of a step to the result of an element."""
    if status in ("collected", "empty", "absent"):
        short = next((w for w, sign in (("errors", "errors="), ("runner-limit", "runner-limit"), ("since-after-window", "since-after-window")) if sign in note), "")
        return "partial" if short else "complete", short
    if status in ("truncated", "timeout"):
        return "partial", status
    if status == "withheld":
        return "withheld", ""
    if "over-max-log-kib" in note:
        return "none", "over-max-log-kib"
    if status == "skipped":
        return ("none" if reason in _RETRY else "cannot"), reason
    if status == "refused":
        return ("none", "refused (validation)") if reason == "validation" else ("cannot", reason)
    if status in ("failed", "interrupted", "not-run", "boundaries-unverified"):
        return "none", status
    return "cannot", status                                  # denied, typed


def grade(r: dict) -> tuple:
    """The parts of one step together: some usable and some not is partial, with the word of the first that is not."""
    parts = [grade_part(*p) for p in r["parts"]]
    short = [p for p in parts if p[0] != "complete"]
    if not short:
        return "complete", ""
    if any(g in ("complete", "partial") for g, _w in parts):
        return "partial", short[0][1]
    return min(short, key=lambda p: GRADES.index(p[0]))


def fits_link(r: dict, link: dict) -> bool:
    for want in link["select"]:
        k, _eq, v = want.partition("=")
        if k == "step":
            return r["id"] == v
        if want == "path":
            if "path" not in r["params"]:
                return False
        elif v not in str(r["params"].get(k, "")).split(","):
            return False
    return r["template"] == link["template"]


def categories_of(r: dict) -> set:
    """Every category a step gives: the one its record names, and the rest by the table of links."""
    return {link["category"] for link in criteria.library().links if fits_link(r, link)} | ({r["serves"]} if r["serves"].startswith("B-") else set())


def row_categories(row: dict) -> list:
    return sorted({c for e in row["elements"] for c in e["categories"]})


# --------------------------------------------------------------- amend

def evidence(ws, rows: list) -> dict:
    """{item id: [bundle:step or record id]} of what is in the workspace already for each row."""
    here = [(r, categories_of(r)) for r in step_records(ws) if any(p[0] not in ("skipped", "refused", "not-run") for p in r["parts"])]
    # OPEN(E): "supports" as in the worked example, ["T-007 r2"]; receive.py offhost, which writes it, is not built yet.
    offhost = {i: r.get("supports") or [] for i, r in ws.audit.get("offhost", {}).items() if r["kind"] != "criterion-source"}
    out = {}
    for row in rows:
        wanted = set(row_categories(row))
        found = ["%s:%s" % (r["bundle"], r["id"]) for r, cats in here if r["serves"] == row["id"] or cats & wanted]
        found += [i for i, supports in offhost.items() if any(s.split()[0] == row["id"] for s in supports)]
        if found:
            out[row["id"]] = sorted(set(found))
    return out


def new_item(given: dict, ctx: dict, number: int) -> dict:
    """An item born from an anomaly. It has an artefact like every fix item, so a design can be joined to it."""
    only(given, ("form", "kind", "artefact", "statement", "tactic", "anomaly", "reason", "design", "params", "threshold"), "add")
    if given.get("form") != "fix" or given.get("kind") not in criteria.KINDS:
        raise core.Refused("add: an item born from an anomaly has form fix and a kind of the closed list")
    a = given.get("artefact")
    only(a, ("kind", "id"), "add artefact")
    kind, ident = clean(a.get("kind", ""), "add artefact kind", 40), clean(a.get("id", ""), "add artefact id")
    tactic = given.get("tactic")
    if tactic is not None and "tactic:%s" % tactic not in {d["match"].split(",")[0] for d in criteria.library().designs.values()}:
        raise core.Refused("add: no such tactic")
    return {"id": "T-%03d" % number, "form": "fix", "kind": given["kind"], "host": ctx["host"], "tactic": tactic, "origin": "anomaly", "derived_from": [],
            "statement": clean(given.get("statement", ""), "add statement", 500), "anomaly": clean(given.get("anomaly", ""), "add anomaly", 40),
            "access_path": given["kind"] in ("persistence", "account", "malware"), "severity_inputs": {}, "match": "%s:%s" % (kind, ident),
            "artefact": {"kind": kind, "id": ident}}


def changed_plan(ws, changes: dict) -> tuple:
    """(plan in force, the plan after the changes, {id: {label, reason}})."""
    only(changes, ("set", "add", "withdraw"), "the changes")
    base, ctx, notes = in_force(ws), context(ws), {}
    added, withdrawn, inputs = list(base["added"]), dict(base["withdrawn"]), base["inputs"]
    numbers = [int(i[2:]) for i in list(base["items"]) + [x["id"] for x in ctx["items"]] if i.startswith("T-")]
    number = max(numbers + [(ctx["brief"].get("counters") or {}).get("T", 0)])
    for given in changes.get("add") or []:
        number += 1
        item = new_item(given, ctx, number)
        added.append(item)
        inputs = merge_inputs(inputs, {item["id"]: {k: given[k] for k in ("design", "params", "threshold") if k in given}}, {item["id"]})
        notes[item["id"]] = {"label": "add-item", "reason": clean(given.get("reason", ""), "add reason")}
    # An item of the brief may not take the id of one that was born here.
    clash = {i["id"] for i in added} & {i["id"] for i in ctx["items"]}
    if clash:
        raise core.Refused("the brief now uses %s, the id of an item that was born in this audit; correct the brief" % ", ".join(sorted(clash)))
    for ident, given in (changes.get("set") or {}).items():
        only(given, INPUT_KEYS, str(ident)[:40])
        given = dict(given)
        label = given.pop("label", None)
        if label is not None and label not in LABELS:
            raise core.Refused("a label is one of %s" % ", ".join(LABELS))
        notes[ident] = {"label": label, "reason": clean(given.pop("reason", None) or "", "%s reason" % str(ident)[:40])}
        inputs = merge_inputs(inputs, {ident: given}, set(base["items"]) | {r["id"] for r in base["rows"]})
    for ident, reason in (changes.get("withdraw") or {}).items():
        if ident not in base["items"] or ident in withdrawn:
            raise core.Refused("no item %s to withdraw; a hygiene row is never withdrawn" % core.escape(str(ident)[:40]))
        withdrawn[ident] = clean(reason, "%s reason" % ident)
    # What a new revision of the brief no longer holds stays listed as withdrawn.
    now = {i["id"] for i in ctx["items"] + added}
    for ident in base["items"]:
        if ident not in now and ident not in withdrawn:
            withdrawn[ident] = "no longer an item of brief revision %s" % ctx["revision"]
    facts = ws.audit["plan"].get("facts") if ws.audit["plan"].get("f1_hash") else None
    return base, assemble(ws, ctx, inputs, added, withdrawn, base, facts), notes


def difference(ws, base: dict, plan: dict, notes: dict) -> dict:
    """What an amendment changes, row by row, computed from the two plans and from the evidence that is here."""
    old, new = {r["id"]: r for r in base["rows"]}, {r["id"]: r for r in plan["rows"]}
    versions = {v["id"]: v["version"] for v in base["versions"]}
    here, rows = evidence(ws, plan["rows"]), []
    for v in plan["versions"]:
        ident = v["id"]
        if versions.get(ident) == v["version"]:
            continue
        note = notes.get(ident, {})
        entry = {"id": ident, "old": versions.get(ident), "new": v["version"], "reason": note.get("reason", ""), "evidence": here.get(ident, []),
                 "criterion": False}
        if ident == "FROZEN":
            entry.update(change="frozen", label=None)
        elif ident not in old:
            entry.update(change="add", label="add-item")
        elif new[ident]["withdrawn"] and not old[ident]["withdrawn"]:
            entry.update(change="withdraw", label="withdraw", reason=new[ident]["withdrawn"]["reason"])
        else:
            a, b = ({k: r[k] for k in CRITERION} for r in (old[ident], new[ident]))
            entry.update(change="change", criterion=a != b, label=note.get("label") or _label(old[ident], new[ident]))
        rows.append(entry)
    return {"base": base["hash"], "plan": plan["hash"], "brief": [base["frozen"]["brief_revision"], plan["frozen"]["brief_revision"]], "rows": rows,
            "c14": any(r["criterion"] and r["evidence"] for r in rows)}


def _label(old: dict, new: dict) -> str:
    """The class of a change nobody named. It is a label and decides nothing."""
    a, b = ([(c["value"], c["source"]) for e in r["elements"] for c in e["conditions"] if c.get("threshold")] for r in (old, new))
    if a != b and any(source is None for _v, source in a):
        return "add-source"
    if [v for v, _s in a] == [v for v, _s in b] and a != b:
        return "correct-source"
    return "re-scope"


def amend_lines(ws, say, base: dict, plan: dict, diff: dict, digest: str) -> list:
    old, new = {r["id"]: r for r in base["rows"]}, {r["id"]: r for r in plan["rows"]}
    out = [say("plan.amend.title", host=ws.audit["host_label"], case=ws.audit["case_id"]),
           say("plan.amend.hash", hash=digest, old=diff["base"][:16], new=diff["plan"][:16]), "", say("plan.amend.what"),
           say("plan.freeze.approver", name=approver(ws)), ""]
    if diff["brief"][0] != diff["brief"][1]:
        out += [say("plan.amend.brief", old=diff["brief"][0], new=diff["brief"][1]), ""]
    for r in diff["rows"]:
        ident = r["id"]
        if r["change"] == "frozen":
            a, b = frozen_lines(say, base["frozen"]), frozen_lines(say, plan["frozen"])
            out += [say("plan.amend.frozen")] + ["%s %s" % (say("plan.amend.old"), x.strip()) for x in a if x not in b] \
                + ["%s %s" % (say("plan.amend.new"), x.strip()) for x in b if x not in a] + [""]
            continue
        if r["change"] == "withdraw":
            out.append(say("plan.amend.withdraw", id=ident, reason=r["reason"]))
        else:
            out.append(say("plan.amend." + r["change"], id=ident, label=r["label"]))
            if r["reason"]:
                out.append("  " + say("plan.amend.reason", reason=r["reason"]))
            if r["change"] == "change" and not r["criterion"]:
                out.append("  " + say("plan.amend.other"))
            if r["change"] == "change":
                out += ["  " + say("plan.amend.old")] + ["    " + x for x in item_lines(say, old[ident])]
                out.append("  " + say("plan.amend.new"))
            out += ["    " + x for x in item_lines(say, new[ident])]
        steps = r["evidence"][:12] + (["... %d" % (len(r["evidence"]) - 12)] if len(r["evidence"]) > 12 else [])
        out += ["  " + (say("plan.amend.evidence", id=ident, steps=", ".join(steps)) if steps else say("plan.amend.noevidence", id=ident)), ""]
    if diff["c14"]:
        out += [say("plan.amend.c14", ids=", ".join(r["id"] for r in diff["rows"] if r["criterion"] and r["evidence"])), ""]
    return out


def cmd_amend(ws, args, ids) -> None:
    if args.block:
        return take_amend(ws, ids)
    changes = read_json("the changes") if args.changes else {}
    base, plan, notes = changed_plan(ws, changes)
    if plan["problems"]:
        for ident, what in plan["problems"].items():
            for p in what:
                print("%s: %s" % (ident, core.escape(p)))
        raise core.Refused("%d item(s) have an empty field or a criterion that cannot be decided; see the lines above" % len(plan["problems"]))
    if plan["hash"] == base["hash"]:
        raise core.Refused("nothing changes: neither the brief nor --changes differs from the plan in force")
    check_templates(plan)
    diff = difference(ws, base, plan, notes)
    digest = core.canonical_hash(diff)
    ids.append(digest[:16])
    core.write_file(ws.at("01_plan", "amend-%s.json" % digest[:16]), core.dump_json({"changes": changes, "diff": diff}))
    ws.audit["plan"]["pending"] = {"verb": "AMEND", "hash": digest}
    say = say_of(ws)
    print(sheets.write_sheet(ws, "01_plan", "AMEND", digest, amend_lines(ws, say, base, plan, diff, digest),
                             line_ids=("C14",) if diff["c14"] else ("SHEET",), say=say), end="")


def take_amend(ws, ids) -> None:
    digest = pending(ws, "AMEND")
    ids.append(digest[:16])
    changes = core.read_json(ws.at("01_plan", "amend-%s.json" % digest[:16]))["changes"]
    base, plan, notes = changed_plan(ws, changes)
    diff = difference(ws, base, plan, notes)
    # The plan, the brief or the evidence may have moved since the sheet was written.
    if core.canonical_hash(diff) != digest:
        raise core.Refused("something changed after the sheet was written - the plan, the brief or the evidence; write a new sheet")
    name = approver(ws)
    taken = sheets.take_block(ws, "AMEND", digest, read_block())
    if diff["c14"]:
        ws.audit["consents"].append({"id": "C14", "scope": "diff", "object": digest, "sheet_serial": taken["serial"], "taken_at": taken["taken_at"],
                                     "fields": {"items": [r["id"] for r in diff["rows"] if r["criterion"] and r["evidence"]]}})
    store(ws, dict(plan, amendment=dict(diff, hash=digest), approved={"by": name, "at": taken["taken_at"], "sheet_serial": taken["serial"]}), "amend",
          by=name, sheet_serial=taken["serial"], diff=digest, c14=diff["c14"])
    print("plan amended: %s, approved by %s at %s" % (plan["hash"], core.escape(name), taken["taken_at"]))


# ------------------------------------------------------------ coverage

def methods(category: str, templates: dict) -> dict:
    """{letter: [links]} of the needed steps of a category that this kit has."""
    links, out = criteria.library().links, {}
    for link in links:
        if link["category"] == category and link["need"] != "x" and link["template"] in templates:
            out.setdefault(link["need"], []).append(link)
    # A template that no link names came with a field fix: a method that was never tried, and always heavy.
    known = {link["template"] for link in links}
    extra = [{"category": category, "template": t, "select": []} for t, row in templates.items() if t not in known and category[2:] in row.serves]
    return dict(out, fix=extra) if extra else out


def always_heavy(link: dict, templates: dict) -> bool:
    params = dict(w.split("=", 1) for w in link["select"] if "=" in w)
    return templates[link["template"]].value("heavy", params) == "yes"


def category_row(category: str, records: list, templates: dict, ctx: dict, left_out: set, needed: set) -> dict:
    """One coverage row. OPEN(E): how the results of several steps make one row is not in the contract; see the report."""
    row = {"row": category, "status": "complete", "why": "", "pending": False, "steps": [], "untried": []}
    entry, groups = criteria.library().categories[category], methods(category, templates)
    if entry["role"] not in ("-", ctx["role"]):
        return dict(row, status="not applicable", why="role-not-declared")
    if not groups:
        return dict(row, status="no-method", why="no-template")
    composed = all(link["select"] in (["path"], ["sel=since"], ["step=e-earlier"]) for g in groups.values() for link in g)
    results = []
    for links in groups.values():
        found = [(r, link) for r in records for link in links if fits_link(r, link)]
        row["steps"] += ["%s:%s" % (r["bundle"] or r["package"], r["id"]) for r, _l in found]
        tried = {id(link) for _r, link in found}
        if found:
            best = min((grade(r) for r, _l in found), key=lambda g: GRADES.index(g[0]))
        elif all(always_heavy(link, templates) for link in links) or category in left_out:
            best = ("none", "heavy-not-opted-in")
        else:
            best = ("none", "not-packaged")
        results.append((best, [link for link in links if id(link) not in tried]))
    if composed and not row["steps"] and category not in needed:
        earlier = any(link["select"] == ["step=e-earlier"] for g in groups.values() for link in g)
        return dict(row, status="not applicable", why="no-earlier-visit" if earlier else "no-item-names-a-path")
    usable = [g for (g, _w), _u in results if g in ("complete", "partial")]
    # A source that does not exist on this host takes nothing away from the ones that were read.
    results = [r for r in results if not (usable and r[0][0] == "cannot" and r[0][1] in _NOTHING_THERE)]
    short = [r for r in results if r[0][0] != "complete"]
    if not short:
        return row
    words = [w for (_g, w), _u in sorted(short, key=lambda r: (r[0][1] == "not-packaged", GRADES.index(r[0][0])))]
    if usable:
        status, why = "partial", words[0]
    elif any(g == "none" for (g, _w), _u in short):
        status, why = "not-collected", next(w for w in words if any(g == "none" and w == x for (g, x), _u in short))
    elif any(g == "withheld" for (g, _w), _u in short):
        status, why = "withheld", ""
    else:
        status, why = "no-method", words[0]
    untried = sorted({" ".join([link["template"]] + link["select"]) for _best, links in short for link in links})
    again = any(g == "none" or w == "timeout" for (g, w), _u in short)
    return dict(row, status=status, why=why, untried=untried, pending=status in ("partial", "not-collected") and bool(untried or again))


def item_row(row: dict, by_category: dict, records: list) -> dict:
    """The coverage of an item: the rows of the categories its design reads, and the steps composed for it."""
    parts = [by_category[c] for c in row_categories(row) if by_category[c]["status"] != "not applicable"]
    own = [grade(r) for r in records if r["serves"] == row["id"]]
    out = {"row": row["id"], "status": "complete", "why": "", "pending": any(p["pending"] for p in parts), "untried": [],
           "steps": ["%s:%s" % (r["bundle"] or r["package"], r["id"]) for r in records if r["serves"] == row["id"]]}
    if row["withdrawn"]:
        return dict(out, status="not applicable", why="withdrawn", pending=False)
    if not parts and not own:
        return dict(out, status="not applicable", why="decided-off-host")
    words = {p["status"] for p in parts} | {{"complete": "complete", "partial": "partial", "withheld": "withheld", "none": "not-collected",
                                             "cannot": "no-method"}[g] for g, _w in own}
    if words == {"complete"}:
        return out
    short = [p for p in parts if p["status"] != "complete"]
    status = "partial" if words & {"complete", "partial"} else next(w for w in ("not-collected", "withheld", "no-method") if w in words)
    return dict(out, status=status, why=", ".join("%s %s" % (p["row"], p["status"] + (" (%s)" % p["why"] if p["why"] else "")) for p in short)
                or next(w for g, w in own if g != "complete"))


def templates_of(ws, kit_fix=None) -> dict:
    """The template table coverage reads: that of the kit, or of one field fix of this audit."""
    if kit_fix is None:
        return kit_with().templates
    if str(kit_fix) not in ws.audit.get("fixes", {}):
        raise core.Refused("this audit has no field fix %d" % kit_fix)
    return kit_with(ws.at("kitfix", str(kit_fix), "kit")).templates


def coverage(ws, kit_fix=None) -> list:
    """One row per data category and per item: row, status, why, pending, steps, untried."""
    plan, records, templates = in_force(ws), step_records(ws), templates_of(ws, kit_fix)
    needed = {c for r in plan["rows"] if not r["withdrawn"] for c in row_categories(r)}
    # Heavy steps that spec.py compose left out, as it records them: [{"step", "serves"}].
    left_out = {c for x in ws.audit.get("heavy_left_out", []) for c in [x["serves"]]}
    ctx = {"role": plan["frozen"]["role"]}
    rows = [category_row(c, records, templates, ctx, left_out, needed) for c in criteria.library().categories]
    by_category = {r["row"]: r for r in rows}
    return rows + [item_row(r, by_category, records) for r in plan["rows"]]


COVERAGE_COLUMNS = ("row", "status", "why", "state", "steps", "untried")


def cmd_coverage(ws, args, ids) -> None:
    say, rows = say_of(ws), coverage(ws, args.kit_fix)
    flat = [dict(r, state="pending" if r["pending"] else "final", steps=" ".join(r["steps"]) or "-", untried="; ".join(r["untried"]) or "-",
                 why=r["why"] or "-") for r in rows]
    digest = core.write_file(ws.at("40_verdicts", "coverage.tsv"), core.tsv(COVERAGE_COLUMNS, flat))
    ids.append(digest[:16])
    for r in flat:
        if r["status"] == "complete":
            continue
        name = say("plan.cat." + r["row"]) if r["row"].startswith("B-") else ""
        word = r["status"] + (" (%s)" % r["why"] if r["why"] != "-" else "")
        print("%-6s %-8s %s%s" % (r["row"], r["state"], core.escape(view.cut(word, 200)), "   " + name if name else ""))
    print("%d rows; complete %d; pending %d; written to 40_verdicts/coverage.tsv" % (
        len(rows), sum(1 for r in rows if r["status"] == "complete"), sum(1 for r in rows if r["pending"])))


# --------------------------------------------------------- command line

def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="plan.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    def command(name, text, func):
        p = sub.add_parser(name, help=text)
        p.set_defaults(func=func)
        p.add_argument("--workspace", metavar="DIR", required=True)
        return p

    p = command("draft", "join every item and hygiene row with a test design", cmd_draft)
    p.add_argument("--inputs", action="store_true", help="read parameters and choices as JSON from standard input")
    p.add_argument("--show", metavar="ID", help="print one row in full and write nothing")
    p = command("freeze", "write the plan sheet, or take its block", cmd_freeze)
    p.add_argument("--block", action="store_true", help="read the answer to the FREEZE sheet from standard input")
    command("resolve", "fill the lookup rules from the facts of the probe", cmd_resolve)
    p = command("amend", "write an amendment sheet, or take its block", cmd_amend)
    what = p.add_mutually_exclusive_group()
    what.add_argument("--changes", action="store_true", help="read the changes as JSON from standard input")
    what.add_argument("--block", action="store_true", help="read the answer to the AMEND sheet from standard input")
    p = command("coverage", "what was collected, per category and per item", cmd_coverage)
    p.add_argument("--kit-fix", type=int, metavar="N", help="read the template table of this field fix")
    return ap


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    ws = core.Workspace(args.workspace)
    ids, rc = [], 2
    try:
        args.func(ws, args, ids)
        rc = 0
    except core.Refused:
        rc = 1
        raise
    finally:
        ws.log("plan.py", args.cmd + (" --block" if getattr(args, "block", False) else ""), ids, rc)
    return 0


if __name__ == "__main__":
    sys.exit(core.run_main(main))
