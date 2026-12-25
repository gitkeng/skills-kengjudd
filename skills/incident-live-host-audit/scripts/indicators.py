#!/usr/bin/env python3
"""Look for every indicator of the brief in every bundle: in the fact tables, and by its type in the raw files.

  indicators.py --workspace DIR [BUNDLE]        without a bundle: every bundle of the workspace

An indicator is data and never a pattern. No value of one is printed: a hit is the indicator's id
and a place. For each indicator the search record says what was searched and what could not be, so
that "no hit" is never read as "not there". A hit is an anomaly; one dated after the eviction time
in force opens a stop record. Exit codes: 0 done, 1 refused, 2 usage or environment error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse          # noqa: E402
import re                # noqa: E402

import facts                                                        # noqa: E402
import view                                                         # noqa: E402
from lha import anomalies, brief_in, bundle as bundles, core, judge, reading, winparsers    # noqa: E402

COLUMNS = ("indicator", "type", "tables", "files", "bytes", "not_searched", "hits")
# type of an indicator -> the kinds of columns that hold one
KINDS = {"ip": ("address",), "domain": ("address", "name"), "url": (), "file_name": ("name", "path"), "file_path": ("path",), "sha256": ("hash",),
         "account": ("account",), "port": ("port",), "service": ("name",), "task": ("name",), "process": ("name", "path"),
         "string": ("address", "name", "path", "account", "hash"), "registry_key": ("path",)}
VOLATILE = ("listeners", "sessions", "processes")
TIMES = ("start", "ctime", "mtime", "installed", "last_change_day", "when")
MAX_HITS = 200


def normal(kind: str, value: str) -> str:
    if kind == "registry_key":                              # the tables name a hive as the registry interface does
        value = re.sub(r"(?i)^(?:HKLM|HKEY_LOCAL_MACHINE)(?=\\\\)", "LocalMachine", re.sub(r"(?i)^(?:HKU|HKEY_USERS)(?=\\\\)", "Users", value))
    return value.lower() if kind in ("ip", "domain", "url", "sha256") or core.OS == "windows" else value


def token(kind: str, value: str):
    """The value as a literal that does not stand inside a longer word."""
    text = core.last_part(value) if kind == "file_path" else value
    flags = re.I if kind in ("ip", "domain", "url", "sha256") or core.OS == "windows" else 0
    return re.compile(r"(?<![A-Za-z0-9_.-])%s(?![A-Za-z0-9_-]|\.[A-Za-z0-9])" % re.escape(text), flags)


def in_tables(f, ind: dict) -> list:
    """[(place, time)] of the rows that hold the indicator."""
    kind, value = ind["type"], normal(ind["type"], ind["value"])
    rx, out = token(kind, ind["value"]), []
    whole = rx if kind != "file_path" else re.compile(re.escape(value), re.I if core.OS == "windows" else 0)
    for table, cols in facts.TABLES.items():
        for n, r in enumerate(f.rows[table], 1):
            for name, column_kind, _cls in cols:
                cell = r.get(name)
                if cell in (None, "") or column_kind in facts.MADE_HERE:
                    continue
                cell = str(cell)
                fits = column_kind in KINDS.get(kind, ()) and (normal(kind, cell) == value or kind in ("file_name", "process") and core.last_part(normal(kind, cell)) == value
                                                               or kind == "string" and value in normal(kind, cell))
                if fits or (column_kind == "text" and kind != "port" and whole.search(cell)):
                    # What runs or listens is seen at the time of the collection, whatever time it started.
                    out.append(("%s-%d" % (table, n), None if table in VOLATILE else next((r[t] for t in TIMES if r.get(t)), "")))
                    break
    return out


def in_files(ws, bid: str, b, record: dict, wanted: list, zone: int, now) -> tuple:
    """({id: [(place, time)]}, files read, bytes read, {reason: count}) over the text of every file of a bundle."""
    hits, count, size, left = {i["id"]: [] for i in wanted}, 0, 0, {}
    tokens = [(i["id"], token(i["type"], i["value"])) for i in wanted]
    for f in record["files"]:
        if not f["member"] or f["path"].endswith((".cmd", ".tsv", ".sha256")) or f["path"] == "RUNINFO.txt" or not f["bytes"]:
            continue
        try:
            with os.fdopen(view.open_regular(ws.at(f["place"], f["path"])), "rb") as fh:
                if f["path"].endswith(".out") and f["template"] in reading.NUL_RECORDS:
                    text, limited = None, None
                    lines = ((ln, 0, False) for ln, *_x in reading._nul_lines(fh))
                else:
                    text, limited, _note = view.open_text(fh, f["bytes"])
                    lines = view.iter_lines(text)
                for n, (line, _dropped, _cr) in enumerate(lines, 1):
                    if core.OS == "windows" and f["path"].endswith(".out"):
                        line = winparsers.flat(line.encode("utf-8", "surrogateescape")).decode("utf-8", "surrogateescape")
                    for ident, rx in tokens:
                        if len(hits[ident]) < MAX_HITS and rx.search(line):
                            hits[ident].append(("%s:%d" % (f["id"], n), facts.record_time(line, now, zone)[0]))
                count, size = count + 1, size + f["bytes"]
                if limited is not None and limited.stopped:
                    word = "over-limit" if "over-limit" in limited.stopped else "truncated"
                    left[word] = left.get(word, 0) + 1
        except (view.Refused, UnicodeError):
            left["binary-no-parser"] = left.get("binary-no-parser", 0) + 1
    if b.withheld:
        left["withheld"] = len(b.withheld)
    return hits, count, size, left


def search(ws, bid: str) -> tuple:
    """(rows of the search record, hits [(indicator, place, time)]) for one bundle."""
    wanted = brief_in.current(ws).get("indicators", [])
    b, record = reading.registered_bundle(ws, bid)
    f = facts.derive(b)
    now, zone = facts._host_now(f) if b.run else None, 0
    if now:
        zone = facts._offset(b.run["hostclock"][0]["offset"])
    texts = [i for i in wanted if i["type"] != "port"]
    raw, count, size, left = in_files(ws, bid, b, record, texts, zone, now) if texts else ({}, 0, 0, {})
    states = ["%s %s" % (t, f.state(t).split(" ")[0]) for t in facts.TABLES if f.state(t).split(" ")[0] in ("not-collected", "unparsed", "partly-parsed")]
    truncated = [s["id"] for s in record["steps"] if s.get("truncated")]
    rows, found = [], []
    hashes = {x["sha256"]: x["id"] for x in record["files"]}
    for i in wanted:
        got = [(p, t) for p, t in in_tables(f, i)] + raw.get(i["id"], [])
        if i["type"] == "sha256" and i["value"].lower() in hashes:
            got.append((hashes[i["value"].lower()], ""))
        at = judge.collected_at(record)
        got = [(p, at if t is None else t) for p, t in got]
        why = ["%s: %d file(s)" % x for x in sorted(left.items())] + ["table " + s for s in states] + (["truncated: " + ", ".join(truncated)] if truncated else [])
        if i["type"] == "port":
            why = ["raw files: not searched by rule, a bare number matches too much"] + ["table " + s for s in states]
        rows.append({"indicator": i["id"], "type": i["type"], "tables": len(facts.TABLES), "files": 0 if i["type"] == "port" else count,
                     "bytes": 0 if i["type"] == "port" else size, "not_searched": "; ".join(why) or "-", "hits": " ".join(p for p, _t in got[:50]) or "-"})
        found += [(i, p, t) for p, t in got]
    return rows, found


def eviction_in_force(ws) -> str:
    path = ws.at("40_verdicts", "eviction.json")
    kept = core.read_json(path) if os.path.lexists(path) else {}
    return kept.get("evidenced_at") or (brief_in.host_entry(ws).get("eviction_claim") or {}).get("claimed_at") or ""


def run(ws, bid: str) -> tuple:
    """Search one bundle, keep the record, make every hit an anomaly, and open a stop record for a late one."""
    import audit
    rows, found = search(ws, bid)
    path = os.path.join(core.make_dir(ws.at("20_facts", bid)), "indicators.tsv")
    core.write_file(path, core.tsv(COLUMNS, rows), read_only=True)
    d, by = anomalies.register(ws), {}
    for i, p, t in found:
        by.setdefault(i["id"], []).append((p, t))
    new = anomalies.merge(d, bid, [{"rule": 8, "category": "", "object": "indicator %s" % ident, "detail": "%d place(s): %s" % (len(ps), ", ".join(p for p, _t in ps[:8])),
                                    "place": ps[0][0]} for ident, ps in by.items()])
    anomalies.save(ws, d)
    limit = eviction_in_force(ws)
    late = sorted({ident for ident, ps in by.items() for _p, t in ps if limit and t and t[:len(limit)] > limit[:len(t)]})
    if late and not any(s["cause"] == "indicator-after-eviction" and bid in s["what"] for s in ws.audit["stops"].values()):
        at = max(t for i in late for _p, t in by[i] if t)
        audit.open_stop(ws, "indicators.py", "indicator-after-eviction", "bundle %s: %s seen after %s" % (bid, ", ".join(late), limit), "indicators.py",
                        sign_at=at if "T" in at else at + "T00:00:00Z")
        ws.save()
    return rows, new, late, limit


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="indicators.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workspace", metavar="DIR", required=True)
    ap.add_argument("bundle", nargs="?", metavar="BUNDLE")
    args = ap.parse_args(argv)
    ws = core.Workspace(args.workspace)
    rc, ids = 2, []
    try:
        known = [p["returned"]["bundle"] for p in ws.audit["packages"].values() if p.get("returned")]
        for bid in [reading.bundle_id(ws, args.bundle)] if args.bundle else known:
            ids.append(bid)
            rows, new, late, limit = run(ws, bid)
            for r in rows:
                print("%s  %-9s %s  hits: %s; files read %d; not searched: %s" % (bid, r["type"], r["indicator"], r["hits"][:200], r["files"], view.cut(r["not_searched"], 300)))
            print("%s: %d indicator(s), %d new anomalies%s" % (bid, len(rows), len(new), "" if limit else "; no time of the eviction, so no hit counts as after it"))
            if late:
                print("STOP: %s after the ways in were said to be shut; the stop record is open" % ", ".join(late))
        rc = 0
    except core.Refused:
        rc = 1
        raise
    finally:
        ws.log("indicators.py", "search", ids, rc)
    return rc


if __name__ == "__main__":
    sys.exit(core.run_main(main))
