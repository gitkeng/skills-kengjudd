"""Read-only helpers for looking at collected evidence without printing secrets.

  peek.py hive --file PATH --key KEYPATH [--value NAME]
  peek.py evtx --file PATH
  peek.py head --evidence ROOT --dest RELPATH --lines N
  peek.py stat --evidence ROOT --volume ID --path PATH

Writes nothing. Exit codes: 0 found / check passed, 1 refused, not found or check failed,
2 usage or I/O error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

MAX_LINES = 1000
MAX_LINE_CHARS = 2000
MAX_HEAD_BYTES = 4 << 20
SECRET_HIVES = ("sam", "security")
SECRET_VALUE_WORDS = ("password", "passwd", "pwd", "secret", "credential", "passphrase")


def _die(message: str, code: int = 2):
    sys.stderr.write("error: %s\n" % message)
    sys.exit(code)


def _printable(text: str) -> str:
    """Escape control characters so evidence text cannot drive the terminal."""
    out = []
    for ch in text:
        o = ord(ch)
        if ch == "\t" or (o >= 0x20 and o != 0x7F and not 0x80 <= o < 0xA0 and not 0xD800 <= o <= 0xDFFF):
            out.append(ch)
        else:
            out.append("\\x%02x" % o if o < 0x100 else "\\u%04x" % o)
    return "".join(out)


# --------------------------------------------------------------------------- hive

def hive_refusal(path: str, internal_name: str, key_path: str) -> str:
    """Reason for refusing, or ''."""
    import _regf
    base = os.path.basename(path).split("~")[0]
    names = {os.path.splitext(base)[0].casefold(), base.casefold(),
             internal_name.replace("/", "\\").split("\\")[-1].casefold()}
    for n in names:
        if n in SECRET_HIVES:
            return "this is a %s hive: it holds account hashes or LSA secrets and is not read by this helper" % n.upper()
    parts = [p.casefold() for p in _regf.split_key_path(key_path)]
    for i, p in enumerate(parts):
        if p == "cache":
            return "keys under Cache hold cached credentials and are not read"
        if i + 1 < len(parts) and (p, parts[i + 1]) in (("policy", "secrets"), ("sam", "domains")):
            return "keys under %s\\%s hold secrets and are not read" % (p.capitalize(), parts[i + 1].capitalize())
    return ""


def _value_text(v) -> str:
    low = v.name.casefold()
    if any(w in low for w in SECRET_VALUE_WORDS):
        return "<not shown: the value name suggests a secret; %d bytes>" % v.size
    try:
        d = v.decoded()
    except Exception as x:
        return "<unreadable: %s>" % type(x).__name__
    if d is None:
        return "<%d bytes, not shown>" % v.size
    if isinstance(d, int):
        return "%d (0x%x)" % (d, d)
    if isinstance(d, list):
        return " | ".join(_printable(x) for x in d)
    return _printable(d)


def cmd_hive(a) -> int:
    import _regf
    if not os.path.isfile(a.file):
        _die("no such file: %s" % a.file)
    base = os.path.basename(a.file)
    pre = hive_refusal(a.file, "", a.key)
    if pre:
        _die("refused: %s" % pre, 1)
    try:
        hive = _regf.Hive(a.file)
    except _regf.RegfError as x:
        _die("%s: %s" % (base, x))
    except OSError as x:
        _die("cannot read %s: %s" % (a.file, x))
    with hive:
        h = hive.header
        why = hive_refusal(a.file, h["file_name"], a.key)
        if why:
            _die("refused: %s" % why, 1)
        print("hive: %s   last written: %s   header checksum: %s" % (
            base, h["last_written"] or "-", "ok" if h["checksum_ok"] else "BAD"))
        if not h["sequences_match"]:
            print("note: primary sequence %s != secondary sequence %s: the hive was not cleanly flushed. "
                  "Transaction logs (.LOG1/.LOG2) are NOT replayed by this reader, so the newest changes may "
                  "be missing from what is shown." % (h["primary_sequence"], h["secondary_sequence"]))
        try:
            key = hive.open_key(a.key)
            if key is None:
                _die("key not found: %s" % a.key, 1)
            print("key: %s   last written: %s" % (_printable(a.key) or "(root)", key.last_written or "-"))
            if a.value is not None:
                v = key.value(a.value)
                if v is None:
                    _die("value not found: %s" % a.value, 1)
                print("value: %s   type: %s   size: %d" % (_printable(v.name) or "(default)", v.type_name, v.size))
                print("data: %s" % _value_text(v))
                return 0
            subs = [k.name for k in key.subkeys()]
            print("subkeys (%d):" % len(subs))
            for n in subs:
                print("  %s" % _printable(n))
            vals = key.values()
            print("values (%d):" % len(vals))
            for v in vals:
                print("  %s\t%s\t%s" % (_printable(v.name) or "(default)", v.type_name, _value_text(v)))
        except _regf.RegfError as x:
            _die("%s: damaged structure: %s" % (base, x), 1)
    return 0


# --------------------------------------------------------------------------- evtx

def cmd_evtx(a) -> int:
    import _evtx
    if not os.path.isfile(a.file):
        _die("no such file: %s" % a.file)
    try:
        r = _evtx.check_file(a.file)
    except OSError as x:
        _die("cannot read %s: %s" % (a.file, x))
    print("file: %s   size: %d" % (os.path.basename(a.file), r["size"]))
    print("signature: %s   header CRC: %s   version: %s   dirty: %s   full: %s" % (
        "ok" if r["signature_ok"] else "BAD", "ok" if r["header_crc_ok"] else "BAD", r["version"] or "-",
        r["dirty"], r["full"]))
    print("chunks: %d total, %d ok, %d bad, %d empty" % (r["chunks_total"], r["chunks_ok"], r["chunks_bad"],
                                                        r["chunks_empty"]))
    for c in r["bad_chunks"][:20]:
        print("  bad chunk %d at offset %d: %s" % (c["index"], c["offset"], "; ".join(c["problems"])))
    print("records: %d   first: #%s %s   last: #%s %s" % (
        r["records"], r["first_record_id"], r["first_record_time"] or "-", r["last_record_id"],
        r["last_record_time"] or "-"))
    if r["dirty"]:
        print("note: the dirty flag is normal for a log copied from a running machine")
    print("result: %s" % ("ok" if r["ok"] else "FAILED (%s)" % "; ".join(r["problems"])))
    return 0 if r["ok"] else 1


# --------------------------------------------------------------------------- head

def cmd_head(a) -> int:
    import _common
    import _layout
    ev = _layout.check_evidence_root(a.evidence, allow_git=True)
    if a.lines < 1 or a.lines > MAX_LINES:
        _die("--lines must be between 1 and %d" % MAX_LINES)
    try:
        target = _common.safe_join(ev, a.dest.replace("\\", "/"))
    except ValueError as x:
        _die(str(x), 1)
    real = os.path.realpath(target)
    root = os.path.realpath(ev)
    if not real.startswith(root + os.sep):
        _die("refused: %s is outside the evidence root" % a.dest, 1)
    for cls in ("restricted", "quarantine"):
        d = os.path.realpath(_layout.class_dir(ev, cls))
        if real == d or real.startswith(d + os.sep):
            _die("refused: files under %s/ are not shown (secrets or attacker material)" % cls, 1)
    rel = os.path.relpath(real, root).replace(os.sep, "/")
    if "/carve/" in "/" + rel + "/" or os.path.basename(real) in ("indicators.tsv",):
        _die("refused: %s may hold sensitive values and is not shown" % a.dest, 1)
    if os.path.isfile(_layout.manifest(ev)):
        for r in _common.read_tsv(_layout.manifest(ev)):
            if r.get("dest") == rel and r.get("class") in ("restricted", "quarantine"):
                _die("refused: the manifest classes %s as %s" % (a.dest, r["class"]), 1)
    if not os.path.isfile(real):
        _die("no such file in the evidence set: %s" % a.dest)
    with open(real, "rb") as f:
        data = f.read(MAX_HEAD_BYTES)
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16", "replace")
    elif data[:3] == b"\xef\xbb\xbf":
        text = data[3:].decode("utf-8", "replace")
    else:
        text = data.decode("utf-8", "backslashreplace")
    lines = text.split("\n")[:a.lines]
    for line in lines:
        line = line.rstrip("\r")
        if len(line) > MAX_LINE_CHARS:
            line = line[:MAX_LINE_CHARS] + " ...[%d more characters]" % (len(line) - MAX_LINE_CHARS)
        print(_printable(line))
    return 0


# --------------------------------------------------------------------------- stat

def cmd_stat(a) -> int:
    import _common
    import _layout
    ev = _layout.check_evidence_root(a.evidence, allow_git=True)
    tsv = _layout.listing_tsv(ev, a.volume)
    if not os.path.isfile(tsv):
        _die("no listing for volume %r in %s; run listing.py run first" % (a.volume, ev))
    meta = _common.read_json(_layout.listing_json(ev, a.volume), None) or {}
    ci = meta.get("fstype") == "ntfs"
    try:
        rx = _common.compile_glob(a.path, case_insensitive=ci)
    except ValueError as x:
        _die(str(x))
    cols = _layout.LISTING_COLUMNS
    n = 0
    for r in _common.read_tsv(tsv):
        if rx.match(r["path"]) or (r.get("other_paths") and any(rx.match(p) for p in r["other_paths"].split("|"))):
            if n == 0:
                print("\t".join(cols))
            n += 1
            if n <= a.limit:
                print("\t".join(_printable(_common.tsv_escape(r.get(c, ""))) for c in cols))
    if n > a.limit:
        print("... %d more matching row(s) not shown (raise --limit)" % (n - a.limit))
    if not n:
        sys.stderr.write("no listing row on %s matches %s%s\n" % (
            a.volume, a.path, "" if meta.get("complete") else " (the listing is not complete)"))
        return 1
    return 0


# --------------------------------------------------------------------------- main

def build_parser():
    import argparse
    p = argparse.ArgumentParser(prog="peek.py", description="Read-only helpers. Nothing is written.")
    sub = p.add_subparsers(dest="cmd")
    h = sub.add_parser(
        "hive", help="registry key: subkeys, values, last-written time",
        description="Writes nothing. Prints subkey names, value names and the data of REG_SZ, REG_EXPAND_SZ, "
                    "REG_MULTI_SZ, REG_DWORD and REG_QWORD values; other types (REG_BINARY ...) show their "
                    "length only. Refuses SAM and SECURITY hives, keys under Policy\\Secrets, SAM\\Domains "
                    "or Cache, and does not show values whose name suggests a secret. Transaction logs are "
                    "not replayed.")
    h.add_argument("--file", required=True, metavar="PATH")
    h.add_argument("--key", required=True, metavar="KEYPATH", help="path below the root key; '' for the root")
    h.add_argument("--value", metavar="NAME", help="one value; '(default)' for the unnamed value")
    h.set_defaults(func=cmd_hive)
    e = sub.add_parser(
        "evtx", help="event log structure check",
        description="Writes nothing. Checks the file header and every chunk (signatures, CRCs), prints the "
                    "record count and the first and last record time. No event content is shown.")
    e.add_argument("--file", required=True, metavar="PATH")
    e.set_defaults(func=cmd_evtx)
    d = sub.add_parser(
        "head", help="first lines of an extracted file",
        description="Writes nothing. Prints the first N lines of a file in the evidence set. Refuses anything "
                    "under restricted/ or quarantine/, carved data and the indicator list.")
    d.add_argument("--evidence", required=True, metavar="ROOT")
    d.add_argument("--dest", required=True, metavar="RELPATH", help="path relative to the evidence root")
    d.add_argument("--lines", type=int, default=20, metavar="N")
    d.set_defaults(func=cmd_head)
    s = sub.add_parser(
        "stat", help="listing rows for a path",
        description="Writes nothing. Prints the listing rows of a volume whose path (or hard-link path) "
                    "matches PATH; globs allowed (* ? ** {a,b}); the path is volume-relative.")
    s.add_argument("--evidence", required=True, metavar="ROOT")
    s.add_argument("--volume", required=True, metavar="ID")
    s.add_argument("--path", required=True, metavar="PATH")
    s.add_argument("--limit", type=int, default=200, metavar="N")
    s.set_defaults(func=cmd_stat)
    return p


def main(argv=None) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    if not getattr(a, "func", None):
        p.print_usage(sys.stderr)
        return 2
    return a.func(a)


if __name__ == "__main__":
    import _common
    sys.exit(_common.logged_main("peek.py", main))
