#!/usr/bin/env python3
"""The whole chain on one image: LHA_IMAGE=NAME python3 -I -B scripts/tests/runner/test_chain.py

Brief, plan, freeze, package, the typed lines of the step card in a container, the
reported hash, ingest, facts, resolve, and then a quick package the same way. The
released kit and the scripts of this tree are used as they are. The image has no
sudo, so that word is taken off the card's lines and they are typed as root. A
container shares the kernel's process space, so its gate line pidns=other opens a
stop record; the test answers it with the block, as a person would.

LHA_VM=NAME LHA_SSH_CONFIG=FILE runs it on a throwaway virtual machine instead (vm.py):
there the lines are typed by the operator account, with their sudo, and no gate may differ.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import box                                                  # noqa: E402
import vm                                                   # noqa: E402
import argv                                                 # noqa: E402
import make_bundles as mk                                   # noqa: E402
from helpers_audit import block_of                          # noqa: E402
from lha import grammar, kit, reading                       # noqa: E402
from test_plan import WithVulnerability                     # noqa: E402

VM = os.environ.get("LHA_VM")
IMAGE = VM or os.environ.get("LHA_IMAGE", "rockylinux:9")
BASELINE = os.environ.get("LHA_BASELINE", "quick")           # quick or full: the second visit
RELEASES = {"centos:7": "7.9.2009", "rockylinux:8": "8.9", "rockylinux:9": "9.3", "debian:12-slim": "12", "ubuntu:24.04": "24.04"}


class Chain(WithVulnerability):
    def test_chain(self):
        release = os.environ.get("LHA_RELEASE") or None
        b = vm.Machine(VM, os.environ["LHA_SSH_CONFIG"], mk.HOST) if VM else box.Box(IMAGE, host=mk.HOST)
        self.addCleanup(b.close)
        if not VM:
            b.sh("rmdir %s; echo 0123456789abcdef0123456789abcdef > /etc/machine-id; mkdir -p /home/lha-op; echo 'lha-op:x:990:990::/home/lha-op:/bin/sh' >> /etc/passwd" % box.WORK)
        # the exact release, by the family's own file; the table under test must find the same one
        text = b.sh("cat /etc/redhat-release /etc/debian_version 2>/dev/null; . /etc/os-release; echo $VERSION_ID", check=False)
        release = release or re.search(r"\d+(\.\d+)*", text).group(0)
        if "ubuntu" in IMAGE:
            release = text.split()[-1]
        role = os.environ.get("LHA_ROLE", "none")               # web-server adds its steps to the full baseline
        if role == "web-server":
            b.sh("mkdir -p /etc/httpd/conf /etc/nginx /etc/apache2 /var/www/html /var/log/httpd /var/log/nginx; echo 'DocumentRoot /var/www/html' | tee /etc/httpd/conf/httpd.conf > /etc/apache2/apache2.conf;"
                 " echo 'http { server { root /var/www/html; } }' > /etc/nginx/nginx.conf; echo x > /var/www/html/index.php; echo x | tee /var/log/nginx/access.log > /var/log/httpd/access_log")
        self.start(expect_hostname=mk.HOST, role_list=role)
        self.source("release %s: exampled-2.4.57-11 fixes it\n" % release)
        self.freeze(self.inputs(threshold={"source": "CS-01", "by": "identity.release", "rows": {release: "2.4.57-11"}}))
        probe = self.visit(b, "probe")
        out = self.plan("resolve")
        self.assertIn("CS-01 line 1 for %s" % release, out)
        self.audit("close-visit", "--package", probe, "--moved-off", "yes", "--kit-removed", "yes", "--account-rotated", "yes", "--by", "Dara Example")
        ws = self.ws()
        ws.record_answer("host-changes:" + self.load()["packages"][probe]["returned"]["bundle"], "no", "Dara Example")
        ws.record_answer("baseline-kind", BASELINE, "Dara Example")
        ws.save()
        self.visit(b, BASELINE)
        self.run_script("plan.py", "coverage", "--workspace", self.dir)
        self.gap(b)
        if os.environ.get("LHA_KEEP"):                          # to look at a finished collection by hand
            shutil.copytree(self.dir, os.environ["LHA_KEEP"])

    def gap(self, b):
        """What is still pending goes into a composed spec; a heavy search only after the opt-in, cut by file system."""
        quick = [i for i, p in self.load()["packages"].items() if p["kind"] == BASELINE][0]
        self.audit("close-visit", "--package", quick, "--moved-off", "yes", "--kit-removed", "yes", "--account-rotated", "yes", "--by", "Dara Example")
        ws = self.ws()
        ws.record_answer("host-changes:" + self.load()["packages"][quick]["returned"]["bundle"], "no", "Dara Example")
        ws.save()
        if not (BASELINE == "quick" and os.environ.get("LHA_ROLE") == "web-server"):      # nothing is left but the heavy searches
            self.assertRegex(self.run_script("spec.py", "compose", "--workspace", self.dir, want=1), r"wait for an opt-in \(.*g1-walk-suid")
        else:
            out = self.run_script("spec.py", "compose", "--workspace", self.dir)
            self.assertRegex(out, r"left out, heavy: g1-walk-suid \(fs-walk, B-33, \d+ file systems\)")
            self.assertNotIn("  g1-walk-suid", out)
        ws = self.ws()
        ws.record_answer("heavy-steps:g1-walk-suid", "yes", "Anan Example")
        ws.save()
        self.assertIn("  g1-walk-suid.%d" % (1 if VM else 2), self.run_script("spec.py", "compose", "--workspace", self.dir))    # one step for a file system
        gap = self.visit(b, "gap")
        self.run_script("plan.py", "coverage", "--workspace", self.dir)
        with open(os.path.join(self.dir, "40_verdicts", "coverage.tsv"), encoding="utf-8") as fh:
            row = next(ln for ln in fh if ln.startswith("B-33"))
        self.assertRegex(row, r"\tcomplete\t|\tno-tool\t")      # an image without find has nothing to search with
        self.run_script("verdict.py", "set", "--workspace", self.dir)
        folder = os.path.join(self.dir, "40_verdicts", "results")
        for name in os.listdir(folder):                         # three visits to one running system
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                self.assertNotIn("the host was restarted since", fh.read(), name)
        print(gap, self.run_script("verdict.py", "check", "--workspace", self.dir, want=1)[-300:])

    def visit(self, b, kind):
        printed = self.run_script("package.py", "plan", "--workspace", self.dir, kind)
        sheet = self.sheet(printed)
        ident = re.search(r"build-(p-[0-9a-f]{16})", sheet).group(1)
        self.run_script("package.py", "build", "--workspace", self.dir, ident, stdin=block_of(sheet))
        folder = os.path.join(self.dir, "02_packages", ident)
        with open(os.path.join(folder, "card.en.md"), encoding="utf-8") as fh:
            front = fh.read().split("STEP CARD - BACK")[0]
        steps = {int(m.group(1)): m.group(2) for m in re.finditer(r"(?ms)^ ?(\d+) (.*?)(?=^ ?\d+ [A-Z]|\Z)", front.split("\nSTEPS\n")[1])}

        def typed(n):
            return [ln.strip() if VM else ln.strip().replace("/usr/bin/sudo ", "") for ln in steps[n].split("\n") if re.match(r"     \S", ln)]

        def enter(line):
            if not VM:
                return b.sh(line)
            done = b.typed(line)
            self.assertEqual(done.code, 0, line + "\n" + done.out[-2000:])
            return done.out
        lines = typed(2)
        enter(lines[0])
        files = {}
        for base, _d, names in os.walk(os.path.join(folder, "package")):
            for n in names:
                with open(os.path.join(base, n), "rb") as fh:
                    files[os.path.relpath(os.path.join(base, n), os.path.join(folder, "package"))] = fh.read()
        b.put(files, "/home/lha-op/lha-in")
        for ln in typed(3):
            if "mkdir" in ln and ln.endswith(" /root/lha") and kind != "probe":
                continue                                        # the folder of the first visit is there
            self.assertEqual(enter(ln), "WORKDIR-PRESENT\n" if "WORKDIR-PRESENT" in ln else "", ln)
        for ln in typed(4):
            self.assertNotRegex(enter(ln), r"FAILED|WARNING")
        run = b.typed(typed(6)[0], tty=True) if VM else b.call(["/bin/sh", "-c", typed(6)[0]], timeout=600)
        self.assertEqual(run.code, 0, run.out[-3000:])
        self.assertNotRegex(run.out, r"line \d+:|command not found|syntax error|INCOMPLETE")
        digest = re.search(r"(?m)^MANIFEST .*?([0-9a-f]{64})", run.out).group(1)
        lines = typed(10)
        enter(lines[0])
        copy = next(ln for ln in lines if "install -m" in ln)
        enter(copy)
        name = re.search(r"/([^/ ]+\.tar\.gz) ", copy).group(1)
        path = os.path.join(self.tmp, name)
        if VM:
            b.fetch("/home/lha-op/lha-out/" + name, path)
        else:
            subprocess.run(["docker", "cp", "%s:/home/lha-op/lha-out/%s" % (b.name, name), path], check=True, stdout=subprocess.DEVNULL)
        inner = subprocess.run(["tar", "-xzOf", path, name[:-7] + "/MANIFEST.sha256"], check=True, stdout=subprocess.PIPE).stdout
        self.assertEqual(hashlib.sha256(inner).hexdigest(), digest)
        clock = re.search(r"(?m)^HOSTCLOCK .*?(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", run.out).group(1) + "Z"
        self.run_script("receive.py", "expect", "--workspace", self.dir, "--block", stdin="EXPECT %s\nhash %s\nclock %s\nroute read-out\nby Busaba Example\n"
                        "channel ssh-copy encrypts yes\n" % (name[1:-7], digest, clock))
        out = self.run_script("receive.py", "ingest", "--workspace", self.dir, path)
        self.assertRegex(out, r"run +complete")
        self.assertRegex(out, r"custody +no gap")
        if kind == "probe":
            self.assertIn("counts against it: nothing", out)
        else:                                                   # a later visit is held against the probe
            self.assertRegex(out, r"(?m)^host +same-instance, against b-[0-9a-f]{12}; hostname same")
        print("== %s %s\n%s\n%s" % (IMAGE, kind, run.out[-900:], out))
        got, table = reading.registered_bundle(self.ws(), self.load()["packages"][ident]["returned"]["bundle"])[0], kit.load()
        params = {i: s.params for i, (_g, s) in kit.FIXED_STEPS.items()}
        with open(os.path.join(folder, "package", "spec"), "rb") as fh:
            params.update((s.id, s.params) for s in grammar.parse_spec(fh.read(), table, mode=kind).steps)
        self.assertEqual(argv.mismatches(got, table, params), [], "a command that the published table does not show")
        facts = os.path.join(self.dir, "20_facts", self.load()["packages"][ident]["returned"]["bundle"])
        with open(os.path.join(facts, "unparsed.tsv"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "table\tsrc\n")
        enter("; ".join(typed(12)))
        if VM:
            self.assertEqual([s["cause"] for s in self.load().get("stops", {}).values()], [], "a plain machine gives no reason to stop")
        for ident_, stop in list(self.load().get("stops", {}).items()):
            if not stop.get("continued") and not stop.get("closed"):
                sheet = self.sheet(self.audit("continue", ident_, "--told", "Ekkachai Example", "--told-at", mk.when(-60), "--heard", "first-hand", "--by", "Dara Example"))
                self.audit("continue", ident_, "--block", stdin=block_of(sheet))
        return ident


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], "Chain.test_chain"])
