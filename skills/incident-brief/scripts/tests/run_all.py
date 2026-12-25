#!/usr/bin/env python3
"""Run every test of this skill: python3 -I -B scripts/tests/run_all.py

Each test class runs in a process of its own, several at a time.
"""
import concurrent.futures
import os
import re
import subprocess
import sys

here = os.path.dirname(os.path.realpath(__file__))


def run(job):
    p = subprocess.run([sys.executable, "-I", "-B", os.path.join(here, job[0]), job[1]],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return job, p.returncode, p.stdout.decode("utf-8", "replace")


jobs = []
for name in sorted(os.listdir(here)):
    if name.startswith("test_") and name.endswith(".py"):
        with open(os.path.join(here, name), encoding="utf-8") as fh:
            jobs += [(name, c) for c in re.findall(r"^class (\w+)\(", fh.read(), re.M)]
bad = tests = 0
with concurrent.futures.ThreadPoolExecutor(max(2, (os.cpu_count() or 2) // 2)) as pool:
    for job, rc, out in pool.map(run, jobs):
        m = re.search(r"^Ran (\d+) test", out, re.M)
        tests += int(m.group(1)) if m else 0
        if rc or not m:
            bad += 1
            print("FAILED %s %s\n%s" % (job[0], job[1], out))
print("%d tests in %d classes, %d class(es) failed" % (tests, len(jobs), bad))
sys.exit(1 if bad or not tests else 0)
