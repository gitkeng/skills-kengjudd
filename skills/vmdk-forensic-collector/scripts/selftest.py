#!/usr/bin/env python3
"""Run every test_*.py of the scripts directory.

  selftest.py [--verbose]

Each test file runs in its own process as `python3 -I -B <file>` (isolated
mode, no bytecode written), so nothing is written into the skill directory;
the tests build their synthetic images in temporary directories.

Exit codes: 0 all passed, 1 a test file failed, 2 no test file found.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse      # noqa: E402
import re            # noqa: E402
import subprocess    # noqa: E402
import time          # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="selftest.py", description="Run the skill's unit tests.")
    ap.add_argument("--verbose", action="store_true", help="show the output of passing files too")
    args = ap.parse_args(argv)
    here = os.path.dirname(os.path.realpath(__file__))
    tests = sorted(n for n in os.listdir(here) if n.startswith("test_") and n.endswith(".py"))
    if not tests:
        sys.stderr.write("error: no test_*.py in %s\n" % here)
        return 2
    failed = 0
    for name in tests:
        t0 = time.monotonic()
        try:
            p = subprocess.run([sys.executable, "-I", "-B", os.path.join(here, name)],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=os.path.dirname(here),
                               universal_newlines=True, errors="replace", timeout=3600)
            code, text = p.returncode, p.stdout
        except subprocess.TimeoutExpired:
            code, text = -1, "timed out"
        ran = re.findall(r"^Ran (\d+) tests? in", text, re.M)
        verdict = "ok" if code == 0 else "FAILED (exit %d)" % code
        sys.stdout.write("%-22s %-18s %s tests  %.1fs\n" % (
            name, verdict, ran[-1] if ran else "?", time.monotonic() - t0))
        if code != 0:
            failed += 1
        if code != 0 or args.verbose:
            for line in text.rstrip().split("\n")[-60:]:
                sys.stdout.write("    %s\n" % line)
    sys.stdout.write("%d test file(s), %d failed\n" % (len(tests), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
