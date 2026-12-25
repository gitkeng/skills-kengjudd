#!/usr/bin/env python3
"""Check a spec before a package is built from it.

  spec.py check --shipped probe [--workspace DIR]
  spec.py check FILE [--mode quick|full] [--workspace DIR]
  spec.py compose --workspace DIR [--steps] [--kit-fix N]

compose writes the spec of the next gap package from what coverage shows as pending: whole shipped sets,
never a value somebody typed. --steps reads more steps as JSON, each value by reference:
  [{"template": "fs-stat", "serves": "T-004", "refs": {"path": {"fact": "BUNDLE persistence-12", "column": "file"}}}]
A reference is a fact row and its column, a brief entry {"entry": "CH-01"} (its artefact), an indicator {"entry": "I-003"},
or a recorded answer {"answer": KEY}. "params" takes only words of a closed list, sets and numbers.

The check adds to the grammar what a runner cannot decide on a host: which
values are literals and need consent C8, which steps are of a class that needs
consent C10, whether a template may read the path it is given, and whether a
heavy step was asked for. It prints what it found and changes nothing.

Exit codes: 0 done, 1 refused, 2 usage or environment error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import argparse        # noqa: E402
import collections     # noqa: E402
import datetime        # noqa: E402
import re              # noqa: E402

import view            # noqa: E402
from lha import core, grammar, kit   # noqa: E402

# c8: values that need C8, {"where", "name", "value", "provenance", "source"}
# members: literal-typed values that a shipped set or default holds, the same way
# c10: steps of a class that needs C10, {"step", "template", "class"}
# heavy: steps with a mark, {"step", "mark", "applied", "opt_in"}; the mark is not applied in a shipped spec
# classes: step id -> data class; tested: ids whose read falls under the content test
# grants: the grant lines the ticket has to hold for this spec and these values
# refusals: {"rule", "step", "text"}; a spec with one of them is not built
Findings = collections.namedtuple("Findings", "c8 members c10 heavy classes tested grants refusals")

# Every type of a spec field is in one of two lists; a type in neither fails the check.
LITERAL_TYPES, CONTROL_TYPES = ("path", "name", "time"), ("uint", "enum")
CATEGORY = re.compile(r"B-(0[1-9]|[1-6][0-9]|7[0-8])\Z")
ADMIN = ("root",)                # the one administrative account every Linux host has
INSTEAD = "a file outside is taken with rd-config or cp-inert, and with C10 for the step"


def shipped_default(name: str, built: str):
    """The value the kit fixes for a literal ticket key without knowing the case, or None."""
    days = grammar.TICKET_KEYS[[k.name for k in grammar.TICKET_KEYS].index("preserve-days")].default
    if name == "preserve-since":
        return (core.parse_time(built) - datetime.timedelta(days=days)).strftime("%Y-%m-01T00:00:00Z")
    return {k.name: k.default for k in grammar.TICKET_KEYS if k.c8 == "L" and k.default != ""}.get(name)


def ticket_values(ticket: dict, package_kit, typed=()) -> tuple:
    """(values that need C8, values a default or a set holds, keys in neither list) of a ticket's values.

    typed: (name, label) of labels a person worded in place of the drawn ones.
    """
    need, held, unlisted = [], [], []
    for key in grammar.TICKET_KEYS:
        if key.c8 not in ("L", "C"):
            unlisted.append(key.name)
        if key.c8 != "L" or key.name not in ticket:
            continue
        for value in ticket[key.name] if isinstance(ticket[key.name], list) else [ticket[key.name]]:
            row = {"where": "ticket", "name": key.name, "value": value, "source": "",
                   "provenance": "incident" if key.name in ("preserve-since", "history-of") else "answer"}
            (held if value == shipped_default(key.name, ticket["built"]) else need).append(row)
    for line in ticket.get("declared", []):
        if line.startswith("preload:"):
            path = line[len("preload:"):-65]
            (held if package_kit.is_member(path) else need).append(
                {"where": "ticket", "name": "declared preload", "value": path, "provenance": "answer", "source": ""})
    need += [{"where": "ticket", "name": n, "value": v, "provenance": "answer", "source": "a label a person typed"} for n, v in typed]
    return need, held, unlisted


# ------------------------------------------------- what the workspace says

def _brief(ws) -> dict:
    from lha import brief_in
    return brief_in.current(ws) if ws is not None else {}


def _artefacts(ws, kind: str, item_kinds=()) -> set:
    """Identifiers of one artefact kind that the brief names for the audited host."""
    brief, out = _brief(ws), set()
    host = ws.audit["host_label"] if ws is not None else ""
    for i in brief.get("items", []):
        parts = i.get("key", "").split("|", 3)
        if len(parts) == 4 and parts[2] == kind and i["host"] in (host, None) and (not item_kinds or i["kind"] in item_kinds):
            out.add(parts[3])
    for c in brief.get("chain", []):
        art = c.get("artefact") or {}
        if art.get("kind") == kind and host in c.get("hosts", []) + [c.get("from"), c.get("to")] and (not item_kinds or c.get("kind") in item_kinds):
            out.add(art["id"])
    return out


def _suspected_files(ws) -> set:
    """Files the brief names as suspected malware: artefacts of that kind, and file indicators."""
    return _artefacts(ws, "file", ("malware",)) | {i["value"] for i in _brief(ws).get("indicators", []) if i.get("type") == "file_path"}


def _plan_ids(ws) -> set:
    import plan
    return {r["id"] for r in plan.in_force(ws)["rows"]}


def fact_paths(ws) -> list:
    """(kind, path) of the fact rows that may name a path outside the class locations."""
    # OPEN(B): no script writes fact rows of the kinds log-location, key-file and job-definition yet. Until one
    # does the list is empty, so such a path is refused here: the narrower reading.
    return []


def opt_in(ws, step_id: str):
    from lha import intake_keys
    return intake_keys.heavy_opt_in(ws, step_id) if ws is not None else None


# ------------------------------------------------------------------ check

def check(spec, package_kit, ws=None, ticket=None, mode: str = "", facts=(), provenance=None) -> Findings:
    """What the grammar cannot see. Nothing is taken out of a spec; a refusal names the step and the rule.

    ws: the workspace, for the brief, the plan and the opt-ins; without one the
    tests that need it are left out. ticket: its values, for their literals and
    the grants. facts: more (kind, path) rows. provenance: (step id, name) ->
    (class, source), as spec.py compose records them.
    """
    out = Findings([], [], [], [], {}, [], set(), [])
    shipped = spec.data in [package_kit.data[n] for n in package_kit.spec_names()]
    facts = list(facts) + (fact_paths(ws) if ws is not None else [])

    def refuse(rule, step, text):
        out.refusals.append({"rule": rule, "step": step.id if step else "", "text": text})

    if ticket is not None:
        typed = []
        if ws is not None:
            from lha import intake_keys
            typed = [("label " + k, v) for k, (v, is_typed) in sorted(intake_keys.ticket_labels(ws).items()) if is_typed]
        need, held, unlisted = ticket_values(ticket, package_kit, typed)
        out.c8.extend(need)
        out.members.extend(held)
        for name in unlisted:
            refuse("C8", None, "the ticket key %s is in neither list, literal or control" % name)
        if need:
            out.grants.add("C8")

    suspected, named = _suspected_files(ws), _artefacts(ws, "account")
    plan_ids = _plan_ids(ws) if ws is not None and any(not CATEGORY.match(s.serves) for s in spec.steps) else None
    never, access = ({m for n in names if n in package_kit.sets for m in package_kit.sets[n].literal} for names in (("s-never",), ("c-authz", "c-fw")))
    for step in spec.steps:
        row, path = package_kit.templates[step.template], step.params.get("path")
        for p in row.params:
            if p.kind not in LITERAL_TYPES + CONTROL_TYPES:
                refuse("C8", step, "the field %s is in neither list, literal or control" % p.name)

        # C8: every literal that no shipped set holds
        literals = package_kit.literals(step)
        for name, value in literals:
            # OPEN(B): spec.py compose records the class of a value; a value without a record was typed by somebody.
            cls, source = (provenance or {}).get((step.id, name), ("answer", "no reference recorded"))
            out.c8.append({"where": step.id, "name": name, "value": value, "provenance": cls, "source": source})
        if path is not None and not any(n == "path" for n, _ in literals):
            out.members.append({"where": step.id, "name": "path", "value": path, "provenance": "", "source": "member of a shipped set"})
        if literals and "c8" not in step.consents:
            refuse("S6", step, "a literal value, and needs= has no c8")

        # the class is a function of the template and the path
        cls = package_kit.data_class(row.id, path, facts)
        out.classes[step.id] = cls or row.cls
        if not cls:
            refuse("S6", step, "%s may not read this path as %s: it lies in no location of that class and no fact row of kind %s names it; %s"
                   % (row.id, row.cls, row.fact_kind, INSTEAD))
        if package_kit.content_tested(step):
            out.tested.append(step.id)
        if path in never and row.stats == 2:
            refuse("S10", step, "the file is on the never-copy list: its metadata only, with fs-stat")
        if path in access and row.stats == 2 and row.id != "fs-hash":
            refuse("S7", step, "the content of the files that define access is read by rd-access alone, with their set")
        if row.id == "rd-history" and "account" in step.params and ws is not None and "c10" not in step.consents \
                and step.params["account"] not in named | set(ADMIN):
            refuse("S6", step, "the history of an account that is neither administrative nor named in the brief needs c8-c10")
        if row.id == "fs-hash" and path in suspected and "c10" not in step.consents:
            refuse("S6", step, "the hash of a file that the brief names as suspected needs c8-c10")
        if "c10" in step.consents:
            out.c10.append({"step": step.id, "template": row.id, "class": out.classes[step.id]})

        # grants, heavy marks, what the step was written for
        out.grants.update("C10:" + step.base if c == "c10" else "C8" for c in step.consents)
        mark = package_kit.heavy(step)
        if mark != "no":
            answer = opt_in(ws, step.id)
            out.heavy.append({"step": step.id, "mark": mark, "applied": not shipped or mark == "yes", "opt_in": answer})
            if shipped and mark == "yes":
                refuse("K40", step, "a shipped spec names a row that is always heavy")
            elif not shipped and ws is not None and answer != "yes":
                refuse("heavy", step, "a heavy step, and no opt-in for %s is recorded" % step.base)
        if plan_ids is not None and not CATEGORY.match(step.serves) and step.serves not in plan_ids:
            refuse("S5", step, "serves names no item of the plan and no category")
        if mode == "quick" and step.slice is not None:
            refuse("S3", step, "a spec of a quick baseline holds no slice")
    if not shipped and len(spec.steps) > grammar.MAX_COMPOSED_STEPS:
        refuse("F6", None, "more than %d steps" % grammar.MAX_COMPOSED_STEPS)
    if ticket is not None:
        have = set(ticket.get("grant", []))
        for grant in sorted(out.grants - have):
            refuse("S6", None, "the ticket does not hold grant=%s" % grant)
    return out


# ---------------------------------------------------------------- command

def show(found: Findings, spec, mode: str, name: str) -> None:
    print("spec.py check   %s   stage %s   mode %s   %d steps   grammar: no line refused" % (name, spec.stage, mode, len(spec.steps)))
    if found.c8:
        fence = view.Fence()
        fence.open("literal values that no shipped set and no shipped default holds: each needs C8", "step  field  value  provenance  source")
        for n, v in enumerate(found.c8, 1):
            fence.line(n, "%s  %s  \"%s\"  %s  %s" % (v["where"], v["name"], view.cut(core.escape(str(v["value"])), 200), v["provenance"], v["source"]))
        fence.close()
    else:
        print("literal values outside the shipped sets and defaults (C8): none")
    print("steps of a consent-only class (C10): %s" % (", ".join("%s (%s, %s)" % (c["step"], c["template"], c["class"]) for c in found.c10) or "none"))
    marks = {"yes": "always", "host": "on some hosts", "size": "by the size of its input"}
    for h in found.heavy:
        print("heavy: %s %s; %s" % (h["step"], marks[h["mark"]], "opt-in: %s" % (h["opt_in"] or "not asked") if h["applied"]
                                    else "a shipped spec: the mark is not applied, the step stands behind its deadline and its caps"))
    if not found.heavy:
        print("heavy: none")
    if found.tested:
        print("content test: %s" % ", ".join(found.tested))
    print("grants the ticket needs: %s" % (", ".join(sorted(found.grants)) or "none"))


def cmd_check(args) -> int:
    release = kit.load()
    ws = core.Workspace(args.workspace) if args.workspace else None
    if bool(args.shipped) == bool(args.file):
        raise core.Environment("name a shipped spec with --shipped, or one file")
    if args.shipped:
        name, mode = args.shipped, args.mode or release.mode_of(args.shipped)
        spec = release.shipped(args.shipped)
    else:
        name, data = os.path.basename(args.file), core.read_bytes(args.file, 1024 * 1024)
        stage = grammar.parse_spec(data, release).stage
        mode = args.mode or {"s0": "probe", "s1": ""}.get(stage, "gap")
        if not mode:
            raise core.Environment("stage s1 is a quick or a full baseline: say which with --mode")
        spec = grammar.parse_spec(data, release, mode=mode)
        if spec.kit_fix is not None:
            raise core.Refused("this spec was composed for field fix %d; it is checked with that option only" % spec.kit_fix)
    found = check(spec, release, ws, mode=mode)
    show(found, spec, mode, core.escape(name))
    if ws is not None:
        ws.log("spec.py", "check", [spec.stage], 1 if found.refusals else 0)
    if found.refusals:
        for r in found.refusals:
            sys.stderr.write("%s%s: %s\n" % (r["rule"], " " + r["step"] if r["step"] else "", core.escape(r["text"])))
        raise core.Refused("%d finding(s); no package is built from this spec" % len(found.refusals))
    return 0


# ---------------------------------------------------------------- compose

def referred(ws, ref: dict) -> tuple:
    """(value, provenance class, source) of a value taken by reference; the bytes are copied, never typed."""
    import facts
    from lha import brief_in, reading
    if not isinstance(ref, dict) or len(set(ref) & {"fact", "entry", "answer"}) != 1:
        raise core.Refused("a value is taken by reference: a fact row, a brief entry or a recorded answer")
    if "fact" in ref:
        m = re.fullmatch(r"(b-[0-9a-f]{12}) ([a-z-]+)-([1-9]\d{0,6})", str(ref["fact"]))
        if not m:
            raise core.Refused("a fact row is named BUNDLE TABLE-N")
        rows, column = facts.derive(reading.registered_bundle(ws, m.group(1))[0]).rows.get(m.group(2), []), str(ref.get("column"))
        value = rows[int(m.group(3)) - 1].get(column) if int(m.group(3)) <= len(rows) else None
        if not value or "<U+" in str(value) or "<0x" in str(value) or "<cut:" in str(value):
            raise core.Refused("the row has no value in %s that a spec can carry; collect the enclosing set" % core.escape(column[:30]))
        return str(value), "setting" if m.group(2) == "log-settings" else "observed", ref["fact"]
    if "entry" in ref:
        brief = brief_in.current(ws)
        e = next((e for n in ("chain", "claims", "indicators") for e in brief.get(n, []) if e["id"] == ref["entry"]), None)
        value = (e.get("artefact") or {}).get("id") or e.get("value") if e else None
        if not value:
            raise core.Refused("the brief has no entry %s with a value" % core.escape(str(ref["entry"])[:20]))
        return str(value), "incident", ref["entry"]
    value = ws.answer(str(ref["answer"]))
    if value in (None, ""):
        raise core.Refused("no answer is recorded for %s" % core.escape(str(ref["answer"])[:40]))
    return str(value), "answer", str(ref["answer"])


def shipped_steps(release) -> dict:
    """{(template, set, other words): (name without its stage, params)} of every step a shipped spec has."""
    out = {}
    for n in release.spec_names():
        for s in release.shipped(n[len("specs/"):-len(".spec")]).steps:
            out.setdefault(_shape(s.template, s.params), (re.sub(r"^[a-z]-", "", s.id), dict(s.params)))
    return out


def _shape(template: str, params: dict) -> tuple:
    return (template,) + tuple(sorted((k, str(v)) for k, v in params.items() if k not in ("cap", "depth")))


def compose(ws, more=(), kit_fix=None) -> tuple:
    """(spec bytes, stage, provenance, steps left out, needs that no whole set answers, searches with no mount table)."""
    import plan as plans
    from lha import anomalies, criteria, fixes
    release = fixes.load(ws, kit_fix) if kit_fix else kit.load()
    stage = "s2-%d" % (1 + sum(p.get("kind") == "gap" for p in ws.audit["packages"].values()))
    known, steps, provenance, left, open_, unmounted = shipped_steps(release), [], {}, [], [], []
    prefix, taken, window = "g%s-" % stage.split("-")[1], set(), anomalies.window_start(ws)

    def add(name, template, serves, params, refs):
        row = release.templates.get(template)
        if row is None or not row.in_spec:
            raise core.Refused("no template %s that a spec can name" % core.escape(str(template)[:30]))
        rank = {n: k for k, n in enumerate(["set", "path", "account"] + [p.name for p in row.params])}
        params = {k: params[k] for k in sorted(params, key=lambda k: rank.get(k, 99))}
        shape = _shape(template, params)
        if shape in {_shape(s[0].template, s[0].params) for s in steps}:
            return
        ident = base = (prefix + (name or template))[:20].rstrip("-")
        if template == "fs-walk":
            ident = "%s.%d" % (base, 1 + sum(1 for s, _r in steps if s.id.startswith(base + ".")))
        n = 1
        while ident in taken:
            n += 1
            ident = "%s-%d" % (base[:20], n)
        step = grammar.Step(ident, template, serves, "none", dict(params))
        needs = set() if row.value("needs", params) in ("none", "-") else set(row.value("needs", params).split("-"))
        if release.literals(step):
            needs.add("c8")
        if package_class(release, step).endswith("(C10)"):
            needs.add("c10")
        step = grammar.Step(ident, template, serves, "-".join(sorted(needs, key=lambda c: int(c[1:]))) or "none", dict(params))
        if release.heavy(step) != "no" and opt_in(ws, ident) != "yes":
            name = ident.split(".")[0]
            same = next((x for x in left if x["step"] == name), None)
            if same is None:
                left.append({"step": name, "serves": serves, "template": template, "places": 1, "shapes": [shape]})
            elif shape not in same["shapes"]:
                same.update(places=same["places"] + 1, shapes=same["shapes"] + [shape])
            return
        taken.add(ident)
        steps.append((step, refs))
        for k, r in refs.items():
            provenance[(ident, k)] = r

    for r in plans.coverage(ws, int(kit_fix) if kit_fix else None):
        if not r["pending"] or not r["row"].startswith("B-"):
            continue
        done = False
        for text in r["untried"]:
            template, *select = text.split()
            params = dict(w.split("=", 1) for w in select if "=" in w and not w.startswith("step="))
            refs = {}
            if "path" in select or any(w.startswith("step=") for w in select):
                continue
            # The whole set of a shipped step: the one that has every word the link asks for.
            name, shipped = known.get(_shape(template, params)) or next(
                (v for k, v in known.items() if k[0] == template and params and all(v[1].get(x) == y for x, y in params.items())), (None, None))
            if name is None:                                  # the values a shipped step leaves to its row, at their usual size
                for p in release.templates[template].params if template in release.templates else ():
                    if p.name == "cap" and "cap" not in params:
                        params["cap"] = "1024"
                    elif p.name == "depth" and "depth" not in params:
                        params["depth"] = "1"
                    elif p.kind == "time" and p.name == "since" and window and \
                            all(params.get(k) == v for w in release.templates[template].cell["param_if"].split() if w.startswith("since:") for k, v in [w[6:].split("=")]):
                        params["since"] = window[:10] + ("T00:00:00Z" if not grammar.is_type("time", window[:10]) else "")
                        refs["since"] = ("incident", "window start")
                if template == "fs-walk" and "path" not in params:
                    if walk(ws, add, template, r["row"], params, refs):
                        done = True
                    else:                                     # the mount table is pending itself; the visit after next can search
                        unmounted.append(r["row"])
                    continue
            else:
                params = shipped
            add(name, template, r["row"], params, refs)
            done = True
        if not done and r["row"] not in unmounted:
            open_.append(r["row"])
    for g in more:
        if not isinstance(g, dict) or set(g) - {"template", "serves", "params", "refs"}:
            raise core.Refused("a step has template, serves, params and refs")
        params, refs = {str(k): str(v) for k, v in (g.get("params") or {}).items()}, {}
        for k, v in params.items():
            row = release.templates.get(g.get("template"))
            kinds = [p.kind for p in row.params if p.name == k] if row else []
            if k != "set" and (not kinds or set(kinds) & set(LITERAL_TYPES) and not (k == "path" and release.is_member(v))):
                raise core.Refused("%s: a path, a name or a time is taken by reference (refs)" % core.escape(k[:20]))
        for k, ref in (g.get("refs") or {}).items():
            value, cls, source = referred(ws, ref)
            if k in ("since", "until"):
                value = value[:10] + "T00:00:00Z"
            params[str(k)], refs[str(k)] = value, (cls, source)
        name = known.get(_shape(str(g.get("template")), params), (None,))[0]
        add(name, str(g.get("template")), str(g.get("serves")), params, refs)
    if not steps:
        raise core.Refused("nothing to compose: %d heavy step(s) wait for an opt-in (%s); %d categories need a path by reference (--steps)" % (
            len(left), ", ".join(x["step"] for x in left) or "-", len(open_)))
    # Every bundle says which machine it came from, or nobody can tell a later one is of the same host.
    add("ident", *(("win-ident", "B-03", {}) if core.OS == "windows" else ("rd-fixed", "B-03", {"set": "k-ident", "cap": "64"})), {})
    steps.sort(key=lambda x: x[0].id != prefix + "ident")
    if len(steps) > grammar.MAX_COMPOSED_STEPS:
        raise core.Refused("%d steps, more than %d in one spec; take the first and compose again after its bundle" % (len(steps), grammar.MAX_COMPOSED_STEPS))
    return grammar.render_spec(stage, [s for s, _r in steps], release, int(kit_fix) if kit_fix else None, mode="gap"), stage, provenance, left, open_, unmounted


DISKS = ("ext2", "ext3", "ext4", "xfs", "btrfs", "jfs", "reiserfs", "f2fs")


def walk(ws, add, template: str, serves: str, params: dict, refs: dict) -> bool:
    """A search below every disk file system the probe saw: one slice for each, because a walk stays on one."""
    import facts
    from lha import intake_keys, reading
    places = []
    for bid in [p["returned"]["bundle"] for p in ws.audit["packages"].values() if p.get("returned")]:
        f = facts.derive(reading.registered_bundle(ws, bid)[0])
        for _place, m in f.members("marks", "p-mounts"):
            for line in m["data"].split(b"\n") if m["path"].endswith(b"mounts") else ():
                c = line.split(b" ")
                if len(c) > 2 and c[2].decode("ascii", "replace") in DISKS:
                    path = re.sub(rb"\\(\d{3})", lambda x: bytes([int(x.group(1), 8)]), c[1]).decode("utf-8", "surrogateescape")
                    # A container has single files mounted over its own; none of them is a folder to search.
                    if grammar.is_type("path", path) and path not in places + ["/etc/hosts", "/etc/hostname", "/etc/resolv.conf"]:
                        places.append(path)
    # A file system mounted below a folder that another path already walks is a file system of its own, and a walk does not enter it.
    for path in sorted(places)[:40]:
        add("walk-%s" % params["sel"], template, serves, dict(params, path=path), dict(refs, path=("observed", "the mount table of the probe")))
    return bool(places)


def package_class(release, step) -> str:
    row = release.templates[step.template]
    return release.data_class(row.id, step.params.get("path"), []) or row.cls


def composed_path(ws, stage: str, name: str) -> str:
    return ws.at("02_packages", "composed-%s.%s" % (stage, name))


def cmd_compose(args) -> int:
    ws, rc, ids = core.Workspace(args.workspace), 1, []
    try:
        more = core.parse_json(sys.stdin.buffer.read(core.MAX_JSON + 1), "the steps") if args.steps else []
        if not isinstance(more, list):
            raise core.Refused("the steps are a JSON list")
        data, stage, provenance, left, open_, unmounted = compose(ws, more, args.kit_fix)
        core.write_file(composed_path(ws, stage, "spec"), data)
        core.write_file(composed_path(ws, stage, "provenance.json"), core.dump_json([[*k, *v] for k, v in provenance.items()]))
        left = [{k: v for k, v in x.items() if k != "shapes"} for x in left]
        ws.audit["heavy_left_out"] = left
        ws.save()
        ids.append(stage)
        spec = grammar.parse_spec(data, __import__("lha.fixes", fromlist=["load"]).load(ws, args.kit_fix) if args.kit_fix else kit.load(), mode="gap")
        print("composed: stage %s, %d steps, SHA-256 %s; next: package.py plan gap" % (stage, len(spec.steps), core.sha256_bytes(data)))
        for s in spec.steps:
            print("  %-22s %-12s %s  needs=%s" % (s.id, s.template, s.serves, s.needs))
        for x in left:
            print("left out, heavy: %s (%s, %s%s); it runs only when the user opts in: %s" % (
                x["step"], x["template"], x["serves"], ", %d file systems" % x["places"] if x["places"] > 1 else "", "audit.py record heavy-steps:%s yes" % x["step"]))
        if open_:
            print("needs a path by reference: %s" % ", ".join(open_))
        if unmounted:
            print("not searched yet: %s; no bundle lists the mounted file systems, so a search cannot be cut by them" % ", ".join(sorted(set(unmounted))))
        rc = 0
    finally:
        ws.log("spec.py", "compose", ids, rc)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="spec.py", description="Compose or check the spec of a package.")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check", help="the consents, classes and heavy marks of a spec")
    p.add_argument("file", nargs="?", metavar="FILE", help="the spec file of a package")
    p.add_argument("--shipped", metavar="NAME", help="a spec of the kit, for example probe")
    p.add_argument("--mode", choices=tuple(grammar.MODES), help="the kind of the package; needed for stage s1")
    p.add_argument("--workspace", metavar="DIR", help="for the brief, the plan and the recorded opt-ins")
    c = sub.add_parser("compose", help="write the spec of the next gap package from what is pending")
    c.add_argument("--workspace", metavar="DIR", required=True)
    c.add_argument("--steps", action="store_true", help="read more steps as JSON from standard input")
    c.add_argument("--kit-fix", metavar="N", help="use the table of this field fix")
    args = ap.parse_args(argv)
    return cmd_compose(args) if args.command == "compose" else cmd_check(args)


if __name__ == "__main__":
    sys.exit(core.run_main(main))
