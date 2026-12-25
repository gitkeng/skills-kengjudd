"""Reading in a workspace: which file an id names, what the processing mode shows of it, and the record of it.

Everything that came from a host or a third party reaches the agent through view.py and
facts.py show, and both ask here. A file is opened by the id that receive.py or audit.py gave
it, never by a path. A sheet, a stored answer, audit.json and intake.json have
no id, so no reader can print them.
"""
from __future__ import annotations

import io
import os
import re
import sys

import view
from . import brief_in, bundle as bundles, core, intake_keys as keys, sheets
from .catalogue import Catalogue

MODES = ("scripts-only", "masked", "all")            # from the strictest to the widest
NOT_RESTRICTED = ("general", "config", "-")          # every other data class limits what the agent may open
NUL_RECORDS = ("fs-list", "fs-walk", "ps-links")     # templates that end each of two fields with a NUL byte
BUNDLE_ID = re.compile(r"b-[0-9a-f]{12}")
VIEWS = "views.tsv"
VIEW_COLUMNS = ("time", "reader", "id", "range", "mode", "shown", "rendering")


def restricted(cls: str) -> bool:
    return cls not in NOT_RESTRICTED


# --------------------------------------------------------- processing mode

def processing_mode(ws) -> str:
    """The mode that consent C12 confirmed, or the recorded answer where that is stricter.

    An answer can be recorded without a block, so it can only narrow what a block allowed.
    OPEN(D): the field of the consent record that holds the mode is read as "mode"; a consent that
    names no mode, and an audit without the consent, count as scripts-only.
    """
    given = [c for c in ws.audit.get("consents", []) if c.get("id") == "C12"]
    fields = (given[-1].get("fields") or {}) if given else {}
    confirmed = next((fields[k] for k in ("mode", "processing-mode") if fields.get(k) in MODES), MODES[0])
    stated = ws.answer("processing-mode")
    return min((m for m in (confirmed, stated) if m in MODES), key=MODES.index)


# --------------------------------------------------------------- registry

def bundle_id(ws, ident=None) -> str:
    """A received bundle of this workspace; the newest one without an id."""
    ident = ident or keys.newest_bundle(ws)
    if not ident:
        raise core.Refused("this workspace has no received bundle")
    if not BUNDLE_ID.fullmatch(ident) or not os.path.isfile(ws.at("10_bundles", ident, "intake.json")):
        raise core.Refused("no bundle %s is registered in this workspace" % core.escape(ident[:40]))
    return ident


def record_of(ws, ident: str) -> dict:
    return core.read_json(ws.at("10_bundles", bundle_id(ws, ident), "intake.json"))


def registered_bundle(ws, ident: str) -> tuple:
    """(Bundle, intake record). Refuses when a file is no longer the one that was received."""
    record = record_of(ws, ident)
    moved = ws.at("11_restricted", ident)
    b = bundles.read(ws.at("10_bundles", ident, "raw"), record["steps_known"], restricted=moved if os.path.isdir(moved) else "")
    want = {f["path"]: (f["bytes"], f["sha256"]) for f in record["files"] if f["member"]}
    if b.files != want:
        raise core.Refused("a file of bundle %s was changed, removed or added after it was received" % ident)
    return b, record


def resolve(ws, ident: str) -> dict:
    """{path, sha256, cls, origin, nul, vantage} of a registered file; an id is the only way to name one."""
    m = re.fullmatch(r"(b-[0-9a-f]{12})\.(\d{1,6})", ident)
    if m:
        for f in record_of(ws, m.group(1))["files"]:
            if f["id"] == ident:
                return {"path": ws.at(f["place"], f["path"]), "sha256": f["sha256"], "cls": f["class"], "origin": "bundle",
                        "nul": f["template"] in NUL_RECORDS and f["path"].endswith(".out")}
    record = ws.audit.get("offhost", {}).get(ident)
    if record:
        return {"path": ws.at(record["file"]), "sha256": record["sha256"], "cls": "off-host", "origin": "off-host",
                "nul": False, "vantage": record["vantage"]}
    if re.fullmatch(r"S-\d{2,6}", ident) and ws.audit.get("briefs"):
        for s in brief_in.current(ws).get("sources", []):
            if s["id"] == ident:
                path = s["path"] if s.get("stored") == "referenced" else ws.at(ws.audit["briefs"][-1]["folder"], "sources", s["file"])
                return {"path": path, "sha256": s["sha256"], "cls": "brief", "origin": "brief", "nul": False}
    raise core.Refused("no file of the id %s is registered; a file is opened by its id, never by a path" % core.escape(ident[:60]))


def listing(ws, ident) -> list:
    """Lines that name the registered files: ids, sizes, classes, status words. No host text stands in them."""
    if ident:
        record = record_of(ws, ident)
        status = {s["id"]: s["status"] for s in record["steps"]}
        return ["%-22s %10d  %-12s %-28s %s" % (f["id"], f["bytes"], f["class"], status.get(f["step"], "-"), f["path"]) for f in record["files"]]
    out = ["%-22s bundle of package %s, stage %s" % (p["returned"]["bundle"], i, p["stage"])
           for i, p in ws.audit["packages"].items() if p.get("state") == "received" and p.get("returned")]
    out += ["%-22s off-host record, %s, vantage %s" % (i, r["kind"], r["vantage"]) for i, r in ws.audit.get("offhost", {}).items()]
    out += ["%-22s source of the brief, revision %d" % (s["id"], ws.audit["briefs"][-1]["revision"])
            for s in brief_in.current(ws).get("sources", []) if re.fullmatch(r"S-\d{2,6}", s["id"])]
    return out


# ------------------------------------------------------------ the record

def log_view(ws, reader: str, ident: str, lines: str, mode: str, shown, rendering: str = "") -> None:
    """One row in 21_views/views.tsv for every open, by any reader."""
    path = ws.at("21_views", VIEWS)
    text = core.tsv(VIEW_COLUMNS, [dict(zip(VIEW_COLUMNS, (core.now(), reader, ident, lines, mode, shown, rendering)))])
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text if os.fstat(fh.fileno()).st_size == 0 else text.split("\n", 1)[1])


def _nul_lines(fh):
    """The records of a listing as lines. A name may hold a line end but never a NUL, so the NUL stays as the parting."""
    rest, fields, dropped, limit = b"", [], 0, 65536
    while True:
        chunk = fh.read(65536)
        parts = (rest + chunk).split(b"\0")
        rest = parts.pop()
        if len(rest) > limit:
            dropped, rest = dropped + len(rest) - limit, rest[:limit]
        for p in parts if chunk else parts + [rest] * bool(rest or fields):
            fields.append(p)
            if len(fields) == 2:
                yield b"\0".join(fields).decode("utf-8", "surrogateescape"), dropped, False
                fields, dropped = [], 0
        if not chunk:
            if fields:
                yield fields[0].decode("utf-8", "surrogateescape"), dropped, False
            return


def show(ws, ident: str, first: int, last: int) -> int:
    f, mode = resolve(ws, ident), processing_mode(ws)
    if mode == "scripts-only" and (f["origin"] == "bundle" or f.get("vantage") == "host-originated"):
        raise core.Refused("in processing mode scripts-only no text of a host is shown; facts.py show gives counts and states")
    masked = mode != "all" or f["origin"] != "bundle"
    out, name = io.StringIO(), ""
    try:
        view.print_file(f["path"], f["sha256"], ident, first, last, out, masked, _nul_lines if f["nul"] else None)
    finally:
        sys.stdout.write(out.getvalue())
    if masked and f["origin"] == "bundle" and restricted(f["cls"]):
        # What the agent saw of a restricted file is kept: the rendering of exactly these lines.
        n = sum(1 for x in os.listdir(ws.at("21_views")) if x.startswith(ident + ".") and x.endswith(".masked.txt")) + 1
        name = "%s.%d.masked.txt" % (ident, n)
        core.write_file(ws.at("21_views", name), out.getvalue(), read_only=True, replace=False)
    log_view(ws, "view.py", ident, "%d-%d" % (first, last), mode, "masked" if masked else "unmasked", name)
    return 0


# ------------------------------------------------ one raw restricted file

def ask_raw(ws, ident: str, first: int, last: int, because: str) -> None:
    f, mode, say = resolve(ws, ident), processing_mode(ws), Catalogue(ws.audit["language"])
    if mode != "masked" or f["origin"] != "bundle":
        raise core.Refused("--raw opens a file of a bundle in processing mode masked; the mode here is %s" % mode)
    because = keys.clean_text(because, "--because")
    lines = [say("open.title", id=ident, audit=ws.audit["audit_id"], host=ws.audit["host_label"]), "",
             say("open.file", id=ident, cls=f["cls"], sha=f["sha256"]), say("open.lines", first=first, last=last),
             say("open.because", why=because), say("open.effect"), "", "C15  " + say("open.c15", id=ident, first=first, last=last)]
    printed = sheets.write_sheet(ws, "21_views", "OPEN", ident, lines, line_ids=("C15",), say=say)
    ws.audit["sheets"][str(ws.audit["serial"])].update(range=[first, last], because=because)
    ws.save()
    print(printed)


def take_raw(ws, ident: str, text: str) -> int:
    f = resolve(ws, ident)
    if processing_mode(ws) != "masked":
        raise core.Refused("--raw opens a file of a bundle in processing mode masked only")
    taken = sheets.take_block(ws, "OPEN", ident, text)
    first, last = taken["range"]
    ws.audit["consents"].append({"id": "C15", "scope": "file", "object": ident, "sheet_serial": taken["serial"], "taken_at": taken["taken_at"],
                                 "fields": {"lines": "%d-%d" % (first, last), "because": taken["because"]}})
    ws.save()
    log_view(ws, "view.py", ident, "%d-%d" % (first, last), "masked", "raw, consent C15")
    return view.print_file(f["path"], f["sha256"], ident, first, last, None, False, _nul_lines if f["nul"] else None)


def main(args) -> int:
    """view.py --workspace; args are the parsed options of view.py."""
    if (args.block or args.because) and not args.raw or args.raw and not args.id:
        raise core.Environment("--raw takes an ID; --because and --block stand beside --raw")
    first, last = view.parse_range(args.lines)
    ws = core.Workspace(args.workspace)
    rc, what = 2, "raw --block" if args.block else "raw" if args.raw else "show" if args.id else "list"
    try:
        if args.raw and args.block:
            text = sys.stdin.read(20001)
            if len(text) > 20000:
                raise core.Refused("the block is too long")
            take_raw(ws, args.id, text)
        elif args.raw:
            if not args.lines or not args.because:
                raise core.Environment("--raw needs --lines FROM-TO and --because TEXT")
            ask_raw(ws, args.id, first, last, args.because)
        elif args.id and not BUNDLE_ID.fullmatch(args.id):
            show(ws, args.id, first, last)
        else:
            rows = listing(ws, args.id)
            what, last = "list", last if args.lines else len(rows)
            print("\n".join(rows[first - 1:last]) or "nothing is registered yet")
        rc = 0
    except core.Refused:
        rc = 1
        raise
    finally:
        ws.log("view.py", what, [core.escape(args.id[:60])] if args.id else [], rc, **({"because": args.because} if args.because else {}))
    return rc
