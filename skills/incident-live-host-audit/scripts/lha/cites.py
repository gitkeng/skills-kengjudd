"""Citations: what a result points at, read again every time it is used.

  {"fact": "BUNDLE TABLE-N"}                    a row of a fact table
  {"file": "BUNDLE.N", "line": L}               a line of a registered file; with "pattern" and "parameter" the
                                                shipped pattern that this line matches ("asserts": "a-line")
  {"file": "BUNDLE.N", "pattern": P, "parameter": X, "asserts": "no-line"}   no line of the file matches
  {"step": "BUNDLE:STEP"}                       a step that ran and gave nothing (empty or absent)
  {"raw": "BUNDLE:PLACE"}                       a line no parser could read, that somebody read
  {"record": "OH-N"}                            a registered record from outside the host
  {"entry": "ID"}                               an entry of the brief
"""
from __future__ import annotations

import os
import re

import view

from . import core, criteria, reading

KEYS = {"fact": (), "file": ("line", "pattern", "parameter", "asserts"), "step": (), "raw": (), "record": (), "entry": ()}
BANNED = ("clean", "safe", "secure", "passed", "no issues", "all clear", "ปลอดภัย", "สะอาด", "ผ่านการตรวจ", "เรียบร้อยดี", "ไม่มีปัญหา")


def banned_word(text: str) -> str:
    """The first word of the shipped list that reads as a verdict on the host; the list is a net, not a proof."""
    low = text.lower()
    for w in BANNED:
        if re.search(r"(?<![a-z])%s(?![a-z])" % re.escape(w), low) if w.isascii() else w in low:
            return w
    return ""


def check(ev, c: dict) -> dict:
    """The citation with what it resolved to; refuses one that does not resolve or does not match."""
    if not isinstance(c, dict) or sum(k in c for k in KEYS) != 1:
        raise core.Refused("a citation has exactly one of: %s" % ", ".join(KEYS))
    kind = next(k for k in KEYS if k in c)
    if set(c) - {kind} - set(KEYS[kind]):
        raise core.Refused("a citation of a %s takes only: %s" % (kind, ", ".join((kind,) + KEYS[kind])))
    value = str(c[kind])
    shown = core.escape(value[:60])
    if kind == "record":
        if value not in ev.offhost:
            raise core.Refused("no off-host record %s" % shown)
        return dict(c)
    if kind == "entry":
        if not any(e.get("id") == value for name in ("windows", "chain", "claims", "authorised", "questions", "indicators") for e in ev.brief.get(name, [])):
            raise core.Refused("the brief has no entry %s" % shown)
        return dict(c)
    if kind == "fact":
        m = re.fullmatch(r"(b-[0-9a-f]{12}) ([a-z-]+)-([1-9]\d{0,6})", value)
        rows = ev.bundles[m.group(1)]["facts"].rows.get(m.group(2)) if m and m.group(1) in ev.bundles else None
        if not rows or int(m.group(3)) > len(rows):
            raise core.Refused("no fact row %s" % shown)
        return dict(c, step=rows[int(m.group(3)) - 1]["src"].split(":")[0], bundle=m.group(1))
    if kind == "step":
        bundle, _colon, step = value.partition(":")
        rec = ev.bundles[bundle]["b"].steps.get(step) if bundle in ev.bundles else None
        if not rec or rec["status"] not in ("empty", "absent"):
            raise core.Refused("%s is no step that ran and gave nothing" % shown)
        return dict(c, step=step, bundle=bundle)
    if kind == "raw":
        bundle, _colon, place = value.partition(":")
        if bundle not in ev.bundles or not any(p == place for _t, p in ev.bundles[bundle]["facts"].unread):
            raise core.Refused("%s is no line that the parsers left unread" % shown)
        return dict(c, step=place.split(":")[0], bundle=bundle)
    return _file(ev, c, value, shown)


def _file(ev, c: dict, value: str, shown: str) -> dict:
    where = reading.resolve(ev.ws, value)
    if where["origin"] != "bundle":
        raise core.Refused("%s is no file of a bundle; cite an off-host record by its id" % shown)
    bundle = value.split(".")[0]
    row = next(f for f in ev.bundles[bundle]["record"]["files"] if f["id"] == value)
    out = dict(c, step=row["step"], bundle=bundle)
    if "pattern" in c:
        from . import judge
        if c.get("asserts", "a-line") not in ("a-line", "no-line"):
            raise core.Refused("asserts is a-line or no-line")
        rx = criteria.compile_pattern(str(c["pattern"]), str(c.get("parameter") or ""))[0]
        status = ev.bundles[bundle]["b"].steps[row["step"]]["status"]
        lines = judge.lines_of(ev.bundles[bundle]["b"], row["step"])
        hits = [n for _p, n, line in lines if rx.fullmatch(line.decode("utf-8", "surrogateescape"))]
        if c.get("asserts") == "no-line":
            if hits or status != "collected":
                raise core.Refused("%s: %s" % (shown, "a line matches" if hits else "the step is %s, which proves no absence" % status))
        elif c.get("line") not in hits:
            raise core.Refused("%s: the line does not match the pattern" % shown)
        return out
    if not isinstance(c.get("line"), int) or c["line"] < 1:
        raise core.Refused("a citation of a file names a line")
    with os.fdopen(view.open_regular(where["path"]), "rb") as fh:
        n = sum(chunk.count(b"\n") for chunk in iter(lambda: fh.read(1 << 20), b""))
    if c["line"] > n + 1:
        raise core.Refused("%s has no line %d" % (shown, c["line"]))
    return out
