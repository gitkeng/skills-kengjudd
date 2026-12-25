#!/usr/bin/env python3
"""A field fix: correct the collector for this audit, inside narrow rules, and show a person exactly what changed.

  kitfix.py open --workspace DIR --step BUNDLE:STEP | --failed PACKAGE | --item T-NNN [--from M]
  kitfix.py diff --workspace DIR N --source tool-manual|annex|host-error-text:VIEW-ID [--source ...]
  kitfix.py export --workspace DIR N

open looks the reason up itself and writes the runner and the table of commands to kitfix/N/kit/. Those two
files are then edited, and nothing else. diff checks the change against the release, writes the fix sheet
with the whole change in it, and prints it. A fix has one sheet; a further change is a
new fix. Exit codes: 0 done, 1 refused, 2 usage or environment error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse          # noqa: E402
import collections       # noqa: E402
import csv               # noqa: E402
import difflib           # noqa: E402
import io                # noqa: E402
import re                # noqa: E402

import lint_kit          # noqa: E402
from lha import core, fixes, kit, reading, sheets, winfix        # noqa: E402
from lha.catalogue import Catalogue                              # noqa: E402

CELLS = ("pattern", "deadline", "exit_ok", "err_ok")       # what a fix may change in a row the release has
MOST_ROWS, MOST_LINES, MOST_FIXES, MOST_SECONDS = 2, 60, 3, 300
SHELL_WORDS = set("if then else elif fi case esac for while until do done in function select time ! [[ ]]".split())
CHECK_WORDS = {"[", "[[", "test", "case", "if", "elif", "while", "until", "&&", "||", "return", "exit"}
FLOW_WORDS = SHELL_WORDS | {"&&", "||", "continue", "break", "return", "exit"}


def grounds_of(ws, args) -> list:
    """Why a fix may be opened: looked up in the records, never taken from an argument."""
    if args.step:
        bundle, _colon, step = args.step.partition(":")
        rec = reading.record_of(ws, bundle)
        got = next((s for s in rec["steps"] if s["id"] == step), None)
        if not got or got["status"] not in ("failed", "timeout", "skipped (no-tool)"):
            raise core.Refused("a fix answers a step that failed, timed out or had no tool; %s is %s" % (core.escape(step[:40]), got["status"] if got else "not in that bundle"))
        return ["step %s of bundle %s (manifest %s): %s" % (step, bundle, rec["manifest"]["sha256"], got["status"])]
    if args.failed:
        if args.failed not in ws.audit["packages"]:
            raise core.Refused("no such package")
        said = [r["value"] for r in ws.intake["answers"].get("failed-line:" + args.failed, [])]
        back = ws.audit["packages"][args.failed].get("returned")
        if back and any(c == "failed-line" for c in [s["cause"] for s in ws.audit["stops"].values() if s.get("package") == args.failed]):
            said.append("FAILED: (in the bundle %s)" % back["bundle"])
        said = [x for x in said if x.startswith("FAILED:") and not x.startswith("FAILED: host-busy")]
        if not said:
            raise core.Refused("no FAILED: line is recorded for that package; a busy host is no reason for a fix")
        return ["package %s: %s" % (args.failed, said[-1])]
    import plan as plans
    row = next((r for r in plans.coverage(ws) if r["row"] == args.item), None)
    if not row or row["status"] != "no-method" and "no-method" not in row["why"]:
        raise core.Refused("the coverage of that item does not say no-method")
    return ["item %s: no method (%s)" % (args.item, row["why"] or "no-template")]


def ceiling(ws) -> None:
    made = sum(1 for r in ws.audit["fixes"].values() if r.get("kit_sha256"))
    if made >= MOST_FIXES + sum(1 for x in ws.audit["limits"] if x["kind"] == "fixes"):
        raise core.Refused("%d field fixes have a sheet, the ceiling of an audit; going on needs consent C11 (audit.py limit --ceiling fixes)" % made)


def cmd_open(ws, args, ids) -> None:
    ceiling(ws)
    grounds = grounds_of(ws, args)
    release = kit.load()
    release.check_files()
    files, chain = {n: release.data[n] for n in fixes.files()}, []
    if args.parent:
        parent = fixes.record(ws, args.parent)
        fixes.load(ws, args.parent)
        files, chain = fixes.two_files(ws, args.parent), parent["chain"] + [int(args.parent)]
    n = 1 + max([int(x) for x in ws.audit["fixes"]] or [0])
    folder = core.make_dir(ws.at("kitfix", str(n), "kit"))
    for name, data in files.items():
        core.write_file(os.path.join(folder, name), data, replace=False)
    ws.audit["fixes"][str(n)] = {"n": n, "base": "release %s" % core.SKILL_VERSION if not chain else "fix %d, from %s" % (n, ", ".join(map(str, chain))), "chain": chain,
                                 "grounds": grounds, "opened_at": core.now(), "sources": [], "kit_sha256": None, "diff_sha256": None, "sheet_sha256": None,
                                 "sheet_serial": None, "packages": [], "bundles": [], "confirmed": None}
    ws.save()
    ids.append(n)
    print("field fix %d opened: %s\nedit only these two files, then run kitfix.py diff %d:" % (n, "; ".join(core.escape(g) for g in grounds), n))
    print("\n".join(os.path.join(folder, x) for x in fixes.files()))


# ------------------------------------------------------------ the runner

def words_of(line: str) -> list:
    return [re.sub(r"^[${}]+|[{}$]+$", "", w) for w in re.split(r"[\s;&|()<>=\"'`]+", line)]


def names_in(lines) -> tuple:
    """(functions a region defines, variables it assigns, variables it reads)."""
    text = "\n".join(re.sub(r"(^|\s)#.*$", "", x) for x in lines)
    return set(re.findall(r"(?m)^([a-z_]\w*)\(\) *\{", text)), set(re.findall(r"\b([A-Za-z_]\w*)(?:\[[^\]\n]*\])?\+?=", text)), set(re.findall(r"\$\{?[#!]?([A-Za-z_]\w*)", text))


def changed_lines(old: list, new: list) -> tuple:
    diff = list(difflib.unified_diff(old, new, lineterm="", n=0))[2:]
    return [x[1:] for x in diff if x[:1] == "+"], [x[1:] for x in diff if x[:1] == "-"]


def runner_change(old: bytes, new: bytes) -> dict:
    """What changed in the runner, region by region; a change of a fixed one is refused."""
    if core.OS == "windows":
        return winfix.runner_change(old, new)
    a, b = fixes.regions(old), fixes.regions(new)
    if [(n, k) for n, k, _l in a] != [(n, k) for n, k, _l in b]:
        raise core.Refused("a mark of a region was changed, moved, added or dropped")
    out = {"regions": [], "guards": [], "added": [], "removed": [], "checks": [], "status": False}
    guarded = [names_in(l) for _n, k, l in a if k in ("fixed", "guard")]
    functions, assigned, read = (set().union(*(g[i] for g in guarded)) for i in range(3))
    for (name, kind, x), (_n, _k, y) in zip(a, b):
        if x == y:
            continue
        if kind == "fixed":
            raise core.Refused("the region %s decides what is started and how it is stopped, and no field fix changes it; that is corrected by a release" % (name or "before the first mark"))
        plus, minus = changed_lines(x, y)
        out["regions"].append(name)
        out["added"] += plus
        out["removed"] += minus
        out["status"] = out["status"] or name == "status"
        out["checks"] += [m for m in minus if CHECK_WORDS & set(m.split()) or functions & set(words_of(m))]

        def known(line):                                     # the two kinds of line whose words the lint holds one by one
            return bool(re.match(r"\s*find_tool [A-Za-z0-9._-]+\s*$", line) or re.search(r"\brun_step\b", line))
        touched = any(functions & set(words_of(m)) for m in minus) or any(((functions | assigned) & set(words_of(p))) and not known(p) for p in plus) \
            or any(FLOW_WORDS & set(p.split()) for p in plus) or any(read & names_in([p])[1] for p in plus)
        if kind == "guard" or touched:
            out["guards"].append(name)
    return out


# ------------------------------------------------------------- the table

def table_of(data: bytes) -> tuple:
    text = data.decode("utf-8")
    head = [ln for ln in text.split("\n") if ln.startswith("#")]
    rows = list(csv.reader((ln for ln in text.split("\n") if ln and not ln.startswith("#")), delimiter="\t", quoting=csv.QUOTE_NONE))
    if any(len(r) != len(rows[0]) for r in rows):
        raise core.Refused("a row of the table has another number of cells")
    return head, rows[0], [dict(zip(rows[0], r)) for r in rows[1:]]


def denied(program: str) -> str:
    names = {r["program"]: r["kind"] for r in core.read_tsv(os.path.join(core.SCRIPTS, "kitfix-denied.tsv"))}
    return next((names[x] for x in (program, re.sub(r"[0-9.-]+$", "", program), re.split(r"[.-]", program)[0]) if x in names), "")


def slash_words(rows: list) -> set:
    return {w for r in rows for w in re.split(r"[\s']+", r["pattern"]) if "/" in w}


def table_change(old: bytes, new: bytes) -> tuple:
    """(what changed, the table as it then stands). An added row takes the most guarded value of every other cell."""
    head, cols, a = table_of(old)
    head2, cols2, b = table_of(new)
    if cols != cols2 or head != head2:
        raise core.Refused("the heading of the table is not the release's")
    if core.OS == "windows":
        return {"cells": winfix.table_change(cols, a, b, MOST_SECONDS), "rows": [], "programs": [], "failure": []}, new
    have, out = {r["id"]: r for r in a}, {"cells": [], "rows": [], "programs": [], "failure": []}
    if [r["id"] for r in b[:len(a)]] != [r["id"] for r in a]:
        raise core.Refused("the rows of the release stay where they are, in their order; a new row goes behind them")
    paths = slash_words(a)
    for r in b[:len(a)]:
        for c in cols:
            if r[c] == have[r["id"]][c]:
                continue
            if c not in CELLS:
                raise core.Refused("row %s, cell %s: a fix changes only %s" % (r["id"], c, ", ".join(CELLS)))
            if c == "deadline" and not (re.fullmatch(r"[1-9]\d{0,2}", r[c]) and int(r[c]) <= MOST_SECONDS):
                raise core.Refused("row %s: a deadline is 1 to %d seconds" % (r["id"], MOST_SECONDS))
            if c == "pattern" and slash_words([r]) - paths:
                raise core.Refused("row %s: the pattern names a path that no pattern of the release has" % r["id"])
            out["cells"].append((r["id"], c, have[r["id"]][c], r[c]))
            out["failure"] += [(r["id"], r[c])] if c in ("exit_ok", "err_ok") else []
    lowest = min(int(r["cap_kib"]) for r in a if r["runner"] != "yes" and re.fullmatch(r"\d+", r["cap_kib"]))
    runner_only = {r["program"] for r in a if r["runner"] == "yes"}
    for r in b[len(a):]:
        if not re.fullmatch(r"[a-z][a-z0-9-]{1,30}", r["id"]) or r["id"] in have or r["id"].startswith("i-"):
            raise core.Refused("a new row needs an id of its own that does not begin with i-")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,40}", r["program"]) or r["program"] in runner_only:
            raise core.Refused("row %s: a program is one name without a path, and none that only the runner uses" % r["id"])
        if denied(r["program"]):
            raise core.Refused("row %s: %s is of a kind that no fix adds (%s)" % (r["id"], core.escape(r["program"]), denied(r["program"])))
        if slash_words([r]) - paths:
            raise core.Refused("row %s: the pattern names a path that no pattern of the release has" % r["id"])
        if not (re.fullmatch(r"[1-9]\d{0,2}", r["deadline"]) and int(r["deadline"]) <= MOST_SECONDS):
            raise core.Refused("row %s: a deadline is 1 to %d seconds" % (r["id"], MOST_SECONDS))
        # A row that reads one named file whole, with consent, is the shape every other cell is copied from.
        base = dict(next(x for x in a if x["id"] == "rd-config"))
        forced = {c: r[c] for c in ("id", "program", "pattern", "params", "param_if", "deadline", "exit_ok", "exit_ok_note", "err_ok", "privilege", "time_basis", "serves")}
        base.update(forced, order=r["order"], kind="template", output="raw/<step>.out", stages="G", needs="c10", gate="-", daemon="-", kill="term-kill", cap_kib=str(lowest), heavy="yes",
                    after_cap="untested", content="whole", provenance="setting", step_class="-", source="field fix")
        base["class"] = "config(C10)"
        for c in cols:
            if c + "_measured" in cols:
                base[c], base[c + "_measured"] = "not-known", "not measured"
        r.update(base)
        out["rows"].append(dict(r))
        out["programs"] += [r["program"]] if r["program"] not in {x["program"] for x in a} else []
        out["failure"] += [(r["id"], "%s %s" % (r["exit_ok"], r["err_ok"]))]
    text = io.StringIO()
    for ln in head:
        text.write(ln + "\n")
    text.write("\t".join(cols) + "\n" + "".join("\t".join(r[c] for c in cols) + "\n" for r in b))
    return out, text.getvalue().encode("utf-8")


# -------------------------------------------------------------- the sheet

def seen_in_bundles(ws, new_words: set, text: bytes) -> list:
    """Words of the change that stand in something collected, and paths collected that stand in the change."""
    out = set()
    words = {w.encode("utf-8") for w in new_words if len(w) >= 4}
    for p in ws.audit["packages"].values():
        if not p.get("returned"):
            continue
        for f in reading.record_of(ws, p["returned"]["bundle"])["files"]:
            data = core.read_bytes(ws.at(f["place"], f["path"]), 1 << 30)
            out |= {"%s in %s" % (w.decode(), f["id"]) for w in words if w in data}
            out |= {"%s in %s" % (t.decode("latin-1")[:120], f["id"]) for t in set(re.findall(rb"[A-Za-z]:\\\\[^\"\x00-\x1f]{3,200}" if core.OS == "windows" else rb"/[^\s\"'\x00-\x1f]{3,200}", data)) if t.replace(b"\\\\", b"\\") in text or t in text}
    return sorted(out)


def cmd_diff(ws, args, ids) -> None:
    rec, release = fixes.record(ws, args.n), kit.load()
    ids.append(args.n)
    if rec["kit_sha256"]:
        raise core.Refused("field fix %s has its sheet; a further change is a new fix (kitfix.py open --from %s)" % (args.n, args.n))
    ceiling(ws)
    if not args.source or any(not re.fullmatch(r"tool-manual|annex|host-error-text:[A-Za-z0-9.-]{3,60}", s) for s in args.source):
        raise core.Refused("--source names where the change comes from: tool-manual, annex, or host-error-text:VIEW-ID; from the host's text only the name of an option is taken")
    release.check_files()
    files = fixes.two_files(ws, args.n)
    name = fixes.files()[0]
    run = runner_change(release.data[name], files[name])
    tab, table = table_change(release.data["templates.tsv"], files["templates.tsv"])
    if not run["regions"] and not tab["cells"] and not tab["rows"]:
        raise core.Refused("nothing was changed")
    passed = any(x["kind"] == "fixes" for x in ws.audit["limits"])
    if (len(tab["rows"]) > MOST_ROWS or len(run["added"]) + len(run["removed"]) > MOST_LINES) and not passed:
        raise core.Refused("one fix adds at most %d rows and changes at most %d lines of the runner, against the release: here %d and %d; more needs consent C11"
                           % (MOST_ROWS, MOST_LINES, len(tab["rows"]), len(run["added"]) + len(run["removed"])))
    if table != files["templates.tsv"]:                       # the guarded values of an added row are written, whatever stood there
        core.write_file(ws.at("kitfix", str(args.n), "kit", "templates.tsv"), table)
        files["templates.tsv"] = table
    text = files[name].decode("latin-1")
    with open(os.path.join(core.ASSETS, "catalogues", "screen.tsv"), encoding="utf-8") as fh:
        must = [r["form"].split("<")[0].strip() for r in csv.DictReader((ln for ln in fh if not ln.startswith("#")), delimiter="\t", quoting=csv.QUOTE_NONE)]
    was = release.data[name].decode("latin-1")
    gone = [m for m in must if m and m in was and m not in text]
    if gone:
        raise core.Refused("the runner no longer holds a line that the step card tells the operator to look for: %s" % core.escape(gone[0]))
    made = fixes.merged(release, files)
    found = lint_kit.lint(made, True)
    if found:
        raise core.Refused("the kit check has %d finding(s), first %s %s: %s" % (len(found), found[0].rule, core.escape(found[0].place), core.escape(found[0].text)))
    diff = "".join("".join(difflib.unified_diff(release.data[n].decode("latin-1").splitlines(True), files[n].decode("latin-1").splitlines(True), "release/" + n, "fix-%s/%s" % (args.n, n)))
                   for n in fixes.files())
    old_words = {w for ln in was.split("\n") for w in words_of(ln)}
    tokens = collections.Counter(w for ln in run["added"] for w in set(words_of(ln)) if w and w not in SHELL_WORDS)
    cell_words = {w for _i, _c, _o, v in tab["cells"] for w in words_of(v)} | {w for r in tab["rows"] for w in words_of(r["pattern"])}
    new = {w for w in tokens if w not in old_words}
    seen = seen_in_bundles(ws, new | cell_words, "\n".join(run["added"] + [v for _i, _c, _o, v in tab["cells"]] + [r["pattern"] for r in tab["rows"]]).encode("latin-1", "replace"))
    say = Catalogue(ws.audit["language"])
    chain = ", ".join([str(args.n)] + (["from " + ", ".join(map(str, rec["chain"]))] if rec["chain"] else []))
    counts = "runner +%d -%d lines, %d rows added, %d cells changed, %d new words, %d seen in a bundle, %d guards changed, %d checks removed" % (
        len(run["added"]), len(run["removed"]), len(tab["rows"]), len(tab["cells"]), len(new), len(seen), len(run["guards"]), len(run["checks"]))
    lines = [say("fx.title", chain=chain, host=ws.audit["host_label"]), "", say("fx.what"), "", say("fx.why") + ":"] + ["  " + g for g in rec["grounds"]]
    lines += [say("fx.sources") + ": " + ", ".join(args.source), say("fx.files") + ": " + counts, "", say("fx.runner"), "  " + say("fx.regions", names=", ".join(run["regions"]) or "-")]
    lines += ["  GUARD CHANGED: " + g for g in run["guards"]] + ["  " + say("fx.status", word="yes" if run["status"] else "no"), "  " + say("fx.tokens")]
    lines += ["    %s  (%d)" % (w, tokens[w]) for w in sorted(new)] + ["  " + say("fx.removed")] + ["    " + c.strip() for c in run["checks"]] + ["  " + say("fx.miss"), "", say("fx.table")]
    for ident, cell, was_cell, now_cell in tab["cells"]:
        lines += ["  %s %s:" % (ident, cell), "    - " + was_cell, "    + " + now_cell]
    for r in tab["rows"]:
        lines += ["  + %s" % r["id"]] + ["    %s: %s" % (c, v) for c, v in r.items() if v not in ("-", "")]
    lines += ["  " + say("fx.program", name=x) for x in tab["programs"]] + ["", say("fx.failure")] + ["  %s: %s" % x for x in tab["failure"] + run.get("quiet", [])] + [say("fx.effects"), ""]
    rows, count = lint_kit.sizes(made)
    lines += ["@seen", say("fx.lint", rows=rows, lines=count), say("fx.hash", hash=made.hash), "", say("fx.diff")] + diff.split("\n")
    core.write_file(ws.at("kitfix", str(args.n), "SHA256SUMS"), made.data[kit.LIST_FILE], read_only=True)
    core.write_file(ws.at("kitfix", str(args.n), "fix.diff"), diff.encode("latin-1", "replace"), read_only=True)
    at = lines.index("@seen")
    full = lines[:at] + [say("fx.seen")] + ["  " + s for s in seen] + [""] + lines[at + 1:]
    shown = sheets.fix_sheet(ws, args.n, full, say)
    # The marked words are the host's: the agent sees their number only.
    if seen:
        block = "\n".join("  " + core.escape(s) for s in seen)
        shown = shown.replace(block, "  (%d; in the file)" % len(seen))
    serial, sheet = sheets.current(ws, "FIX", str(args.n))
    rec.update(kit_sha256=made.hash, diff_sha256=core.sha256_path(ws.at("kitfix", str(args.n), "fix.diff")), sheet_sha256=sheet["body_sha256"], sheet_serial=serial, sources=args.source,
               counts=counts, programs=tab["programs"], rows=sorted({c[0] for c in tab["cells"]} | {r["id"] for r in tab["rows"]}), made_at=core.now())
    ws.save()
    print(shown, end="")


def cmd_export(ws, args, ids) -> None:
    rec = fixes.record(ws, args.n)
    ids.append(args.n)
    fixes.load(ws, args.n)
    folder = core.make_dir(ws.at("kitfix", str(args.n), "export"))
    core.write_file(os.path.join(folder, "fix.diff"), core.read_bytes(ws.at("kitfix", str(args.n), "fix.diff")))
    core.write_file(os.path.join(folder, "fix.json"), core.dump_json({k: v for k, v in rec.items() if k not in ("packages", "bundles", "confirmed")}))
    print("written: %s\nthis fix exists only in this workspace; bring it into the skill through its repository, with tests" % folder)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="kitfix.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")
    o = sub.add_parser("open", help="look up the reason and copy the two files")
    why = o.add_mutually_exclusive_group(required=True)
    why.add_argument("--step", metavar="BUNDLE:STEP")
    why.add_argument("--failed", metavar="PACKAGE")
    why.add_argument("--item", metavar="T-NNN")
    o.add_argument("--from", dest="parent", metavar="M")
    d = sub.add_parser("diff", help="check the change and write the fix sheet")
    d.add_argument("--source", action="append", default=[])
    e = sub.add_parser("export", help="what is needed to bring the fix into the skill's repository")
    for p, f in ((o, cmd_open), (d, cmd_diff), (e, cmd_export)):
        p.set_defaults(func=f)
        p.add_argument("--workspace", metavar="DIR", required=True)
    for p in (d, e):
        p.add_argument("n", metavar="N")
    args = ap.parse_args(argv)
    ws = core.Workspace(args.workspace)
    ids, rc = [], 2
    try:
        args.func(ws, args, ids)
        rc = 0
    except core.Refused:
        rc = 1
        raise
    finally:
        ws.log("kitfix.py", args.cmd, ids, rc)
    return rc


if __name__ == "__main__":
    sys.exit(core.run_main(main))
