"""The modified kit of a field fix: two files of the workspace laid over the released kit.

Every hash comes from the fix record in audit.json and is computed again from the files. A file
that stands where none should, a link, or a difference refuses.
"""
from __future__ import annotations

import os
import re
import stat

import view

from . import core, kit



def files() -> tuple:
    """The two files a fix may change: the runner and the table of its steps."""
    return (kit.WIN_RUNNER_FILE if core.OS == "windows" else kit.RUNNER_FILE, "templates.tsv")


BESIDE = ("kit", "SHA256SUMS", "fix.diff", "fix.sheet.txt", "export")


def record(ws, n) -> dict:
    """The record of fix n; n is decimal digits and nothing else."""
    if not re.fullmatch(r"[1-9]\d{0,2}", str(n)):
        raise core.Refused("--kit-fix takes the number of a field fix")
    rec = ws.audit.get("fixes", {}).get(str(n))
    if not rec:
        raise core.Refused("this audit has no field fix %s" % n)
    return rec


def two_files(ws, n) -> dict:
    """{name: bytes} of the runner and the table of fix n; each is opened once and never through a link."""
    folder = ws.at("kitfix", str(n))
    for where, allowed in ((folder, BESIDE), (os.path.join(folder, "kit"), files())):
        for name in sorted(os.listdir(where)):
            if name not in allowed:
                raise core.Refused("something stands under kitfix/%s that no script writes: %s" % (n, core.escape(name[:60])))
    out = {}
    for name in files():
        path = os.path.join(folder, "kit", name)
        if not os.path.lexists(path) or not stat.S_ISREG(os.lstat(path).st_mode):
            raise core.Refused("kitfix/%s/kit/%s is missing or no regular file" % (n, name))
        with os.fdopen(view.open_regular(path), "rb") as fh:
            out[name] = fh.read(8 * 1024 * 1024)
    return out


def merged(release, changed: dict):
    """The kit with the two files laid over it and a list of its own."""
    data = {k: v for k, v in dict(release.data, **changed).items() if k != kit.LIST_FILE}
    data[kit.LIST_FILE] = type(release)("", data).sums()
    return type(release)(release.path, data)


def load(ws, n):
    """The modified kit of fix n, as its sheet described it."""
    rec, release = record(ws, n), kit.load()
    release.check_files()
    if not rec.get("kit_sha256"):
        raise core.Refused("field fix %s has no fix sheet yet (kitfix.py diff %s)" % (n, n))
    made = merged(release, two_files(ws, n))
    diff = core.read_bytes(ws.at("kitfix", str(n), "fix.diff"))
    if made.hash != rec["kit_sha256"] or core.sha256_bytes(diff) != rec["diff_sha256"] \
            or core.read_bytes(ws.at("kitfix", str(n), "SHA256SUMS")) != made.data[kit.LIST_FILE]:
        raise core.Refused("the files of field fix %s are not the ones its sheet describes; a further change is a new fix (kitfix.py open --from %s)" % (n, n))
    return made


def regions(runner: bytes) -> list:
    """[(name, kind, lines)] cut at the mark lines; what stands before the first mark is part of it."""
    out, name, kind, lines = [], "", "fixed", []
    for line in runner.decode("latin-1").split("\n"):
        m = re.fullmatch(r"#@region ([a-z]+) ([a-z]+)", line)
        if m:
            out.append((name, kind, lines))
            name, kind, lines = m.group(1), m.group(2), []
        lines.append(line)
    return out + [(name, kind, lines)]
