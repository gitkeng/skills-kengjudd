"""Run every test, each in a process of its own: python3 scripts/tests/run_all.py [FILE-PART]

The tests share nothing but the read-only skill directory, so they run side by side.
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
    if name.startswith("test_") and name.endswith(".py") and (len(sys.argv) < 2 or sys.argv[1] in name):
        with open(os.path.join(here, name), encoding="utf-8") as fh:
            for part in re.split(r"(?m)^(?=class )", fh.read())[1:]:
                cls = re.match(r"class (\w+)\(", part).group(1)
                jobs += [(name, "%s.%s" % (cls, t)) for t in re.findall(r"(?m)^    def (test_\w+)\(", part)]
bad = tests = 0
with concurrent.futures.ThreadPoolExecutor(max(2, (os.cpu_count() or 4) - 2)) as pool:
    for job, rc, out in pool.map(run, jobs):
        m = re.search(r"^Ran (\d+) test", out, re.M)
        tests += int(m.group(1)) if m else 0
        if rc or not m:
            bad += 1
            print("FAILED %s %s\n%s" % (job[0], job[1], out))
print("%d tests, %d failed" % (tests, bad))
sys.exit(1 if bad or not tests else 0)
