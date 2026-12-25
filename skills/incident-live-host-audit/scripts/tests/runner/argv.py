"""Hold every command a run recorded against the template table that the owner reads."""
import re

from lha import kit

_HOLE = r"(<[a-z-]+>|\{[A-Za-z-]+\})"


def fits(words, argv) -> bool:
    """The recorded arguments are the words of the pattern; a hole that stands alone takes any number of them."""
    if not words:
        return not argv
    w, optional = words[0], re.fullmatch(r"\[[a-z]+=<.*\]", words[0]) is not None
    if re.fullmatch(_HOLE, w):
        return any(fits(words[1:], argv[i:]) for i in range(len(argv) + 1))
    if optional and fits(words[1:], argv):
        return True
    rx = "".join(".*" if re.fullmatch(_HOLE, p) else re.escape(p) for p in re.split(_HOLE, w[1:-1] if optional else w))
    # "[,noatime]" at the end of a word is a part that may be missing
    rx = re.sub(r"\\\[(,.*?)\\\]", r"(?:\1)?", rx)
    return bool(argv) and re.fullmatch(rx, argv[0], re.S) is not None and fits(words[1:], argv[1:])


def mismatches(b, table, params: dict) -> list:
    """(step, arguments) of every start that no form of its row gives. A working copy has the first form of cp-log."""
    copy, out = kit.split_words(table.templates["cp-log"].patterns[0][1]), []
    for ident, rec in b.steps.items():
        row = table.templates.get(rec["template"])
        for n in rec["parts"]:
            rel = "raw/%s%s.cmd" % (ident, "-%d" % n if n else "")
            if row is None or rel not in b.files or ident == "run-cap-dd":      # that one tries dd on a file of the runner
                continue
            argv = [a.decode("latin-1") for a in b.data(rel)[:-1].split(b"\n")][1:]
            forms = [row.words(params.get(ident, {}))] + ([copy] if argv and argv[0].startswith("if=") else [])
            if rec["template"] in ("cp-log", "fs-hash", "z-log", "i-tar"):       # the form depends on the tools of the host
                forms += [kit.split_words(p) for _c, p in row.patterns]
            if not any(fits(f, argv) for f in forms):
                out.append((ident, argv))
    return out
