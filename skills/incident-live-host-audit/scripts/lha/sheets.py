"""Sheets and the answers to them.

A decision reaches a script as the answer of a person to one sheet: which sheet, who
answered, and the words they wrote. The agent passes them on; no script can prove that
they were written. What is checked: the sheet is the newest for this decision, it was not
changed, and it is answered once. A yes covers the whole sheet.
"""
from __future__ import annotations

import os
import re

from . import core

MARK = "----- 8< -----"
VERBS = ("BUILD", "FREEZE", "AMEND", "LIMIT", "CONTINUE", "OPEN", "RESOLVE", "ACK", "ACCEPT", "TRIAL")
LINE_ID = re.compile(r"(?:C(?:[1-8]|1[0-6])|AK[1-9]|A1|SHEET)\Z")


def write_sheet(ws, folder: str, verb: str, ident: str, lines: list, line_ids=("SHEET",), say=None) -> str:
    """Write <folder>/<verb>-<ident>.sheet.txt; return the text of the sheet and its path.

    line_ids: the consents the sheet asks for; SHEET where it asks for none by number.
    say: a function(key) for the few fixed words around the answer.
    """
    if verb not in VERBS or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", ident):
        raise core.Refused("no such block: %s %s" % (verb, ident))
    say = say or (lambda key, **kw: {"sheet.file": "file: {name}  serial: {serial}", "sheet.answer": "Answer in your own words:",
                                     "sheet.type_these": "Lines for the script:", "sheet.in_file": "The full sheet:"}[key].format(**kw))
    name = "%s-%s.sheet.txt" % (verb.lower(), ident)
    rel = os.path.join(folder, name)
    serial = ws.next_serial()
    clean = []
    for ln in lines:
        text = core.escape(ln)
        clean.append("  " + text if text.startswith(MARK) else text)
    body = "\n".join([say("sheet.file", name=name, serial=serial)] + clean) + "\n"
    if any(not LINE_ID.match(i) for i in line_ids):
        raise core.Refused("no such line id")
    tail = [say("sheet.answer"), say("sheet.type_these"), "%s %s" % (verb, ident), "sheet %d" % serial, "by <name>", "words <...>"]
    path = ws.at(rel)
    if os.path.exists(path):
        os.unlink(path)
    core.write_file(path, body + "\n".join([MARK] + tail) + "\n", read_only=True)
    ws.audit["sheets"][str(serial)] = {"file": rel, "verb": verb, "id": ident, "line_ids": list(line_ids),
                                       "body_sha256": core.sha256_bytes(body.encode("utf-8")), "written_at": core.now(),
                                       "taken_at": None}
    ws.save()
    return body + "\n".join(tail + [say("sheet.in_file"), path]) + "\n"


def fix_sheet(ws, n: str, lines: list, say) -> str:
    """The sheet of a field fix. The first BUILD answer for a package made from the fix covers it."""
    rel, serial = os.path.join("kitfix", str(n), "fix.sheet.txt"), ws.next_serial()
    clean = [core.escape(ln) for ln in lines]
    body = "\n".join([say("sheet.file", name="fix.sheet.txt", serial=serial)] + ["  " + t if t.startswith(MARK) else t for t in clean]) + "\n"
    core.write_file(ws.at(rel), body + MARK + "\n", read_only=True, replace=False)
    ws.audit["sheets"][str(serial)] = {"file": rel, "verb": "FIX", "id": str(n), "line_ids": ["SHEET"], "body_sha256": core.sha256_bytes(body.encode("utf-8")),
                                       "written_at": core.now(), "taken_at": None}
    return body + "\n".join([say("sheet.in_file"), ws.at(rel)]) + "\n"


def unchanged(ws, rec: dict) -> None:
    body = core.read_bytes(ws.at(rec["file"])).decode("utf-8").split("\n" + MARK + "\n", 1)[0] + "\n"
    if core.sha256_bytes(body.encode("utf-8")) != rec["body_sha256"]:
        raise core.Refused("the sheet file %s was changed after it was written; write a new sheet" % os.path.basename(rec["file"]))


def check_fix(ws, n: str) -> None:
    """The person answers for the fix as its sheet shows it."""
    unchanged(ws, current(ws, "FIX", str(n))[1])


def current(ws, verb: str, ident: str) -> tuple:
    """(serial, record) of the newest sheet for this decision."""
    found = [(int(k), v) for k, v in ws.audit["sheets"].items() if v["verb"] == verb and v["id"] == ident]
    if not found:
        raise core.Refused("no sheet was written for %s %s" % (verb, ident))
    return max(found, key=lambda x: x[0])


def take_block(ws, verb: str, ident: str, text: str) -> dict:
    """Take the answer to a sheet, once: four lines, the last two with who answered and the exact words."""
    serial, rec = current(ws, verb, ident)
    if rec["taken_at"]:
        raise core.Refused("this sheet was answered already; write a new sheet")
    unchanged(ws, rec)
    rows = [ln.strip() for ln in text.replace("\r", "").split("\n") if ln.strip()]
    if not rows or rows[0] != "%s %s" % (verb, ident):
        raise core.Refused("the answer does not fit the sheet %s: the first line" % os.path.basename(rec["file"]))
    if len(rows) < 2 or rows[1] != "sheet %d" % serial:
        raise core.Refused("the answer is for another sheet; the newest is %s, serial %d: show it and ask again" % (os.path.basename(rec["file"]), serial))
    by, words = rows[2][3:].strip() if rows[2:] and rows[2].startswith("by ") else "", ""
    if len(rows) > 3 and rows[3].startswith("words "):
        words = "\n".join([rows[3][6:].strip()] + rows[4:])
    if not by or not words or by == "<name>" or words == "<...>":
        raise core.Refused("the answer needs the lines \"by NAME\" and \"words TEXT\" with what the person wrote")
    if len(by) > 120 or len(words) > 2000:
        raise core.Refused("the name or the words are too long")
    rec.update(taken_at=core.now(), by=by, words=words)
    name = rec["file"][:-len(".sheet.txt")] + ".answer.%d.txt" % serial
    core.write_file(ws.at(name), "\n".join(rows) + "\n", read_only=True, replace=False)
    rec["answer_file"] = name
    ws.save()
    return dict(rec, serial=serial)
