#!/usr/bin/env python3
"""Check this installation of the skill, in a few seconds. It reads the skill's own files and runs nothing on any host.

  selftest.py          every check, one line each
  selftest.py --tests  the unit tests after them (minutes; no container)

Exit codes: 0 every check holds, 1 one does not, 2 usage or environment error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse      # noqa: E402
import re            # noqa: E402
import subprocess    # noqa: E402
import tempfile      # noqa: E402

import lint_kit      # noqa: E402
import view          # noqa: E402
from lha import core, criteria, intake_keys, kit, reading       # noqa: E402
from lha.catalogue import LANGUAGES, Catalogue                  # noqa: E402

SCRIPTS = os.path.join(core.SKILL_ROOT, "scripts")
MIN_PYTHON = (3, 9)
# Files of a workspace that no reader may print: each stands for one kind.
WITHOUT_AN_ID = ("audit.json", "intake.json", "02_packages/build-p-1.sheet.txt", "02_packages/build-p-1.answer.1.txt")


def python():
    return sys.version_info[:2] >= MIN_PYTHON, "python %d.%d; 3.9 or later is needed" % sys.version_info[:2]


def as_bytes(text):
    return text if isinstance(text, bytes) else text.encode("ascii")


def sealed_kit(path=None):
    k = kit.load(path)
    if core.read_bytes(os.path.join(k.path, kit.LIST_FILE)) != as_bytes(k.sums()):
        return False, "a file of the kit differs from its hash list; install the skill again"
    return k.hash == k.release_hash, "kit %s, the release records %s" % (k.hash[:16], (k.release_hash or "none")[:16])


def kit_rules():
    found = lint_kit.lint(kit.load()) + lint_kit.lint(kit.load(kit.WIN_KIT_DIR))
    return not found, "%d finding(s) of lint_kit.py" % len(found)


def shipped_specs():
    k = kit.load()
    names = [n[len("specs/"):-len(".spec")] for n in k.spec_names()]
    return all(k.shipped(n).steps for n in names) and "probe" in names, "shipped specs: %s" % ", ".join(names)


def versions():
    text = core.read_bytes(os.path.join(core.SKILL_ROOT, "SKILL.md")).decode("utf-8")
    found = re.search(r'(?m)^  version: "([^"]+)"', text)
    return bool(found) and found.group(1) == core.SKILL_VERSION, "SKILL.md %s, scripts %s" % (found.group(1) if found else "none", core.SKILL_VERSION)


def catalogues():
    texts = {lang: Catalogue(lang).text for lang in LANGUAGES}
    one, two = (texts[lang] for lang in LANGUAGES)
    odd = sorted(set(one) ^ set(two)) + sorted(k for k in set(one) & set(two) if set(re.findall(r"\{\w+\}", one[k])) != set(re.findall(r"\{\w+\}", two[k])))
    return not odd, "%d texts in %d languages%s" % (len(one), len(texts), "; differ: " + ", ".join(odd[:5]) if odd else "")


def designs():
    counts, was = [], core.OS
    try:
        for core.OS in ("linux", "windows"):
            counts.append(len(criteria.library().designs) if not criteria.library_problems() else 0)
    finally:
        core.OS = was
    return all(counts), "%d test designs for Linux, %d for Windows" % tuple(counts)


def questions():
    return bool(intake_keys.KEYS), "%d intake questions" % len(intake_keys.KEYS)


def references():
    """Every reference that SKILL.md names is here, and every one that is here is named."""
    text = core.read_bytes(os.path.join(core.SKILL_ROOT, "SKILL.md")).decode("utf-8")
    folder = os.path.join(core.SKILL_ROOT, "references")
    have = {n[:-3] for n in os.listdir(folder) if n.endswith(".md")} if os.path.isdir(folder) else set()
    unnamed = sorted(n for n in have if not re.search(r"\b%s\b" % re.escape(n), text))
    lost = sorted(set(re.findall(r"`([a-z-]+)\.md`", text)) - have)
    return bool(have) and not unnamed and not lost, "%d references%s%s" % (len(have), "; not named: " + ", ".join(unnamed) if unnamed else "", "; missing: " + ", ".join(lost) if lost else "")


def readers():
    """A file that holds a sheet or answers cannot be named to a reader."""
    with tempfile.TemporaryDirectory(prefix="lha-selftest-") as tmp:
        class Ws:
            audit = {"packages": {}, "offhost": {}, "briefs": [], "fixes": {}}
            path = tmp

            @staticmethod
            def at(*parts):
                return os.path.join(tmp, *parts)
        printed = []
        for name in WITHOUT_AN_ID:
            os.makedirs(os.path.dirname(Ws.at(name)), exist_ok=True)
            core.write_file(Ws.at(name), "x\n")
            try:
                reading.resolve(Ws, name)
                printed.append(name)
            except core.Refused:
                pass
        return not printed, "%d kinds of files that no reader prints%s" % (len(WITHOUT_AN_ID), "; printed: " + ", ".join(printed) if printed else "")


def sibling():
    path = os.path.join(os.path.dirname(core.SKILL_ROOT), "incident-brief", "scripts", "view.py")
    if not os.path.isfile(path):
        return True, "incident-brief is not installed beside this skill; a brief is then checked by this skill alone"
    return core.read_bytes(path) == core.read_bytes(view.__file__), "view.py is the same file in incident-brief"


CHECKS = (("python", python), ("kit seal", sealed_kit), ("Windows kit", lambda: sealed_kit(kit.WIN_KIT_DIR)), ("kit rules", kit_rules), ("kit specs", shipped_specs), ("version", versions), ("references", references),
          ("texts", catalogues), ("designs", designs), ("intake", questions), ("readers", readers), ("incident-brief", sibling))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="selftest.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tests", action="store_true")
    args = ap.parse_args(argv)
    bad = 0
    for name, check in CHECKS:
        try:
            ok, text = check()
        except (core.Refused, core.Environment, OSError, KeyError, ValueError) as exc:
            ok, text = False, "%s: %s" % (type(exc).__name__, core.escape(str(exc))[:200])
        bad += not ok
        print("%-4s %-15s %s" % ("ok" if ok else "FAIL", name, text))
    print("%d check(s), %d do(es) not hold" % (len(CHECKS), bad))
    if args.tests and not bad:
        return subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "tests", "run_all.py")]).returncode
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(core.run_main(main))
