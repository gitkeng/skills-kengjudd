#!/usr/bin/env python3
"""The whole chain on a throwaway Windows machine: LHA_WIN=NAME LHA_WIN_SHARE=FOLDER python3 -I -B scripts/tests/runner/test_chain_win.py

NAME is a Parallels virtual machine made for this test, FOLDER a folder of this computer that the machine sees as
\\\\Mac\\<name of the folder>, or as \\\\Mac\\$LHA_WIN_SHARE_NAME. Brief, plan, freeze, package, the typed lines of the step card, the reported hash, ingest,
facts, coverage and the results; a probe, a baseline (LHA_BASELINE, quick or full) and a gap package; or, with LHA_FIX=yes,
a probe and a probe from a corrected copy of the kit. The lines are
run as SYSTEM, one PowerShell for each. The test makes and removes C:\\lha and C:\\Users\\lha-op: use no other machine.
"""
import base64
import hashlib
import os
import re
import shutil
import subprocess
import sys
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [os.path.dirname(HERE)]

import make_bundles as mk                                   # noqa: E402
from helpers_audit import block_of                          # noqa: E402
from lha import core, reading                                  # noqa: E402
from test_plan import WithVulnerability                     # noqa: E402

VM, SHARE = os.environ.get("LHA_WIN", ""), os.environ.get("LHA_WIN_SHARE", "")
NAME = os.environ.get("LHA_WIN_SHARE_NAME", os.path.basename(SHARE))
BASELINE, ROLE, HOME = os.environ.get("LHA_BASELINE", "quick"), os.environ.get("LHA_ROLE", "none"), "C:\\Users\\lha-op"


def powershell(line, timeout=900):
    """(exit code, text) of one line in a new PowerShell of the machine."""
    code = base64.b64encode(("$ProgressPreference='SilentlyContinue'; " + line + "; if ($LASTEXITCODE) { exit $LASTEXITCODE }").encode("utf-16-le")).decode()
    for _again in range(3):
        p = subprocess.run(["prlctl", "exec", VM, "powershell", "-NoProfile", "-OutputFormat", "Text", "-EncodedCommand", code], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        text = p.stdout.decode("utf-8", "replace").replace("\r", "")
        if not text.startswith("PrlJob_"):                      # the call was refused before the line reached the machine
            break
    return p.returncode, text


class ChainWindows(WithVulnerability):
    def test_chain(self):
        clean = "Remove-Item -Recurse -Force -ErrorAction SilentlyContinue C:\\lha, %s" % HOME
        powershell(clean)
        self.addCleanup(powershell, clean)
        name = powershell("[Net.Dns]::GetHostName()")[1].strip()
        self.start(os_family="windows", expect_hostname=name, role_list=ROLE, privilege_path="elevated", host_os="Windows test machine")
        self.freeze(self.inputs())
        probe = self.visit("probe")
        self.closed(probe, baseline=True)
        base = self.visit(BASELINE)
        self.run_script("plan.py", "coverage", "--workspace", self.dir)
        self.closed(base)
        facts = os.path.join(self.dir, "20_facts", self.load()["packages"][base]["returned"]["bundle"], "persistence.tsv")
        with open(facts, encoding="utf-8") as fh:
            rows = [ln.split("\t") for ln in fh.read().split("\n")[1:-1]]
        named = next(r for r in rows if r[1] == "unit" and r[4].lower().endswith(("\\spoolsv.exe", "\\svchost.exe")))
        steps = '[{"template": "win-path", "serves": "B-32", "refs": {"path": {"fact": "%s %s", "column": "file"}}}]' % (
            self.load()["packages"][base]["returned"]["bundle"], named[0])
        print(self.run_script("spec.py", "compose", "--workspace", self.dir, "--steps", stdin=steps))
        self.visit("gap")
        self.run_script("plan.py", "coverage", "--workspace", self.dir)
        self.run_script("verdict.py", "set", "--workspace", self.dir)
        print(self.run_script("verdict.py", "check", "--workspace", self.dir, want=1)[-600:])
        if os.environ.get("LHA_KEEP"):
            shutil.copytree(self.dir, os.environ["LHA_KEEP"])

    def test_fix(self):
        """A corrected copy of the kit, from its reason to a probe with it: LHA_FIX=yes. The failed line is made up; a plain machine gives none."""
        clean = "Remove-Item -Recurse -Force -ErrorAction SilentlyContinue C:\\lha, %s" % HOME
        powershell(clean)
        self.addCleanup(powershell, clean)
        self.start(os_family="windows", expect_hostname=powershell("[Net.Dns]::GetHostName()")[1].strip(), role_list=ROLE, privilege_path="elevated", host_os="Windows test machine")
        self.freeze(self.inputs())
        probe = self.visit("probe")
        self.closed(probe, baseline=True)
        ws = self.ws()
        ws.record_answer("failed-line:" + probe, "FAILED: made up by the test", "Dara Example")
        ws.save()
        self.run_script("kitfix.py", "open", "--workspace", self.dir, "--failed", probe)
        path = os.path.join(self.dir, "kitfix", "1", "kit", "lha-collect.ps1")
        with open(path, "rb") as fh:
            data = fh.read()
        old = b"type = $d.DriveType;"
        self.assertEqual(data.count(old), 1)
        with open(path, "wb") as fh:
            fh.write(data.replace(old, b"type = [string]$d.DriveType; fixed = 1 + 1;"))
        print(self.run_script("kitfix.py", "diff", "--workspace", self.dir, "1", "--source", "tool-manual"))
        fixed = self.visit("probe", "--kit-fix", "1")
        self.assertEqual(self.load()["packages"][fixed]["kit_fix"], 1)
        self.run_script("plan.py", "coverage", "--workspace", self.dir)
        self.run_script("verdict.py", "set", "--workspace", self.dir)
        self.assertIn(b"modified-collector", self.all_of("40_verdicts"))
        self.assertRegex(self.all_of("11_restricted") + self.all_of("10_bundles"), rb'"fixed":\s*"?2')     # the corrected line ran on the machine

    def all_of(self, folder):
        out = b""
        for base, _dirs, files in os.walk(os.path.join(self.dir, folder)):
            for name in files:
                with open(os.path.join(base, name), "rb") as fh:
                    out += fh.read()
        return out

    def closed(self, ident, baseline=False):
        self.audit("close-visit", "--package", ident, "--moved-off", "yes", "--kit-removed", "yes", "--account-rotated", "yes", "--by", "Dara Example")
        ws = self.ws()
        ws.record_answer("host-changes:" + self.load()["packages"][ident]["returned"]["bundle"], "no", "Dara Example")
        if baseline:
            ws.record_answer("baseline-kind", BASELINE, "Dara Example")
        ws.save()

    def visit(self, kind, *more):
        sheet = self.sheet(self.run_script("package.py", "plan", "--workspace", self.dir, kind, *more))
        ident = re.search(r"build-(p-[0-9a-f]{16})", sheet).group(1)
        self.run_script("package.py", "build", "--workspace", self.dir, ident, stdin=block_of(sheet))
        folder = os.path.join(self.dir, "02_packages", ident)
        with open(os.path.join(folder, "card.en.md"), encoding="utf-8") as fh:
            front = fh.read().split("STEP CARD - BACK")[0]
        steps = {int(m.group(1)): m.group(2) for m in re.finditer(r"(?ms)^ ?(\d+) (.*?)(?=^ ?\d+ [A-Z]|\Z)", front.split("\nSTEPS\n")[1])}

        def typed(n):
            return [ln.strip() for ln in steps[n].split("\n") if re.match(r"     \S", ln)]

        def enter(line, want=0):
            code, text = powershell(line)
            self.assertEqual(code, want, line + "\n" + text[-3000:])
            self.assertNotRegex(text, r"CategoryInfo|FAILED|DIFFERENT", line)
            return text
        enter(typed(2)[0])
        shared = os.path.join(SHARE, "p")
        shutil.rmtree(shared, ignore_errors=True)
        shutil.copytree(os.path.join(folder, "package"), shared)
        enter("Copy-Item -Recurse \\\\Mac\\%s\\p\\* %s\\lha-in" % (NAME, HOME))
        lines = typed(3)
        if kind != "probe" or more:                             # the work folder is there from the first visit
            self.assertEqual(enter(lines[0]).strip(), "True")
            lines = lines[4:]
        for ln in lines:
            enter(ln)
        check = enter("; ".join(typed(4)))
        self.assertIn(core.sha256_path(os.path.join(folder, "package", "SHA256SUMS")).upper(), check)
        code, run = powershell(typed(5)[0])
        self.assertEqual(code, 0, run[-3000:])
        # Windows starts services by itself; these it starts only when somebody asks for what they keep
        self.assertNotRegex(run, r"side effect: \S+ (?:VSS|swprv|TrustedInstaller|msiserver|RemoteRegistry|WinRM|seclogon) ")
        digest = re.search(r"(?m)^MANIFEST .*?([0-9a-f]{64})", run).group(1)
        for ln in typed(9)[:2]:
            enter(ln)
        name = re.search(r"([^\\ ]+\.tar\.gz) ", typed(9)[1]).group(1)
        enter("Copy-Item %s\\lha-out\\%s \\\\Mac\\%s\\" % (HOME, name, NAME))
        path = os.path.join(self.tmp, name)
        shutil.move(os.path.join(SHARE, name), path)
        inner = subprocess.run(["tar", "-xzOf", path, name[:-7] + "/MANIFEST.sha256"], check=True, stdout=subprocess.PIPE).stdout
        self.assertEqual(hashlib.sha256(inner).hexdigest(), digest)
        clock = re.search(r"(?m)^HOSTCLOCK .*?(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", run).group(1) + "Z"
        self.run_script("receive.py", "expect", "--workspace", self.dir, "--block", stdin="EXPECT %s\nhash %s\nclock %s\nroute read-out\nby Busaba Example\n"
                        "channel ssh-copy encrypts yes\n" % (name[1:-7], digest, clock))
        out = self.run_script("receive.py", "ingest", "--workspace", self.dir, path)
        print("== %s\n%s\n%s" % (kind, run[-900:], out))
        self.assertRegex(out, r"run +complete")
        self.assertRegex(out, r"custody +no gap")
        if kind == "probe":
            self.assertIn("counts against it: nothing", out)
        else:
            self.assertRegex(out, r"(?m)^host +same-instance, against b-[0-9a-f]{12}; hostname same")
        got = reading.registered_bundle(self.ws(), self.load()["packages"][ident]["returned"]["bundle"])[0]
        self.assertEqual(sorted(s for s, r in got.steps.items() if r["status"].split(" ")[0] in ("failed", "timeout", "denied")), [])
        with open(os.path.join(self.dir, "20_facts", self.load()["packages"][ident]["returned"]["bundle"], "unparsed.tsv"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "table\tsrc\n")
        for ln in typed(11):
            enter(ln)
        self.assertEqual([s["cause"] for s in self.load().get("stops", {}).values()], [], "a plain machine gives no reason to stop")
        return ident


if __name__ == "__main__":
    if not VM or not os.path.isdir(SHARE):
        sys.exit("LHA_WIN and LHA_WIN_SHARE name the machine and the shared folder")
    unittest.main(argv=[sys.argv[0], "ChainWindows.test_fix" if os.environ.get("LHA_FIX") else "ChainWindows.test_chain"])
