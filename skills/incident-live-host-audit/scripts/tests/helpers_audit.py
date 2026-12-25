"""Shared by the tests of the audit scripts: run a script the way the skill runs it, make a workspace.

Credential-shaped strings are assembled here from parts at run time, so no file of
the skill holds one. The state directory of every test lies in its own temporary folder.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS = os.path.dirname(HERE)
ROOT = os.path.dirname(SCRIPTS)
GOLDEN_BRIEF = os.path.join(HERE, "golden", "incident-brief-1.json")
sys.path.insert(0, SCRIPTS)

from lha import core, intake_keys  # noqa: E402

# One answer for every question a first package waits for: an ordinary Linux server.
ANSWERS = {
    "transcript-retention-days": 90, "os-family": "linux", "host-os": "Example Linux 9", "role-list": "web-server",
    "expect-hostname": "web-03.example.test", "platform": "virtual-machine", "snapshot-kind": "none", "duty-to-preserve": "no",
    "declared-audit-halt": "no", "declared-exec-audit": "no", "declared-preload": [], "central-logs": "no",
    "security-products": "none known", "product-can-act": "no", "owner-word": "relayed", "authorisation-form": "written",
    "authorisation-reference": "AUTH-0001", "authorisation-end": "2099-12-31T23:59:59Z", "monitoring-told": "yes",
    "change-reference": "CHG-0001", "monitoring-contact": "Example monitoring team", "collection-account-kind": "existing-dedicated",
    "collection-account": "lha-op", "privilege-path": "sudo", "output-volume-has-database": "no", "processing-mode": "masked",
    "processing-service": "Example AI service", "processing-machine": "the analyst's laptop", "processing-agreed-by": "Anan Example",
    "channel-in": "ssh-copy", "channel-back": "ssh-copy", "out-of-band-channel": "telephone",
}
PEOPLE = {"owner": "Anan Example", "operator": "Busaba Example", "analyst": "Dara Example", "ir-contact": "Ekkachai Example"}


def fake_secret() -> str:
    return "pass" + "word" + "=" + "Zx9" + "kQ" * 9 + "7t"


def write_brief(folder: str, change=None) -> str:
    """The golden brief as a folder; change(dict) edits it before it is written."""
    os.makedirs(os.path.join(folder, "sources"))
    for name, text in (("S-01.data", "a report from the disk image\n"), ("S-02.data", "firewall log of the network team\n")):
        with open(os.path.join(folder, "sources", name), "w", encoding="utf-8") as fh:
            fh.write(text)
    if change is None:
        shutil.copyfile(GOLDEN_BRIEF, os.path.join(folder, "brief.json"))
        return folder
    with open(GOLDEN_BRIEF, encoding="utf-8") as fh:
        brief = json.load(fh)
    change(brief)
    with open(os.path.join(folder, "brief.json"), "w", encoding="utf-8") as fh:
        json.dump(brief, fh, ensure_ascii=False)
    return folder


def block_of(sheet_path: str) -> str:
    """The answer to a sheet file: its verb and serial, a name, and the words of the person."""
    with open(sheet_path, encoding="utf-8") as fh:
        lines = fh.read().rstrip("\n").split("\n")
    return "\n".join(lines[lines.index("----- 8< -----") + 3:][:2] + ["by Dara Example", "words yes, go on"]) + "\n"


class Case(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="lha-test-"))
        self.dir = os.path.join(self.tmp, "ws")
        self.state = os.path.join(self.tmp, "state")
        self.env = dict(os.environ, XDG_STATE_HOME=self.state)
        self._before = os.environ.get("XDG_STATE_HOME")
        os.environ["XDG_STATE_HOME"] = self.state               # for functions called in this process

    def tearDown(self):
        if self._before is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = self._before
        for base, _dirs, _files in os.walk(self.tmp):
            os.chmod(base, 0o700)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_script(self, name, *args, stdin="", want=0):
        data = stdin if isinstance(stdin, bytes) else stdin.encode("utf-8")
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, name)] + list(args), input=data,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.tmp, env=self.env)
        out = p.stdout.decode("utf-8") + p.stderr.decode("utf-8")
        if want is not None:
            self.assertEqual(p.returncode, want, "%s %r\n%s" % (name, args, out))
        return out

    def audit(self, cmd, *args, stdin="", want=0):
        return self.run_script("audit.py", cmd, "--workspace", self.dir, *args, stdin=stdin, want=want)

    def init(self, *extra, lang="en", want=0):
        return self.audit("init", "--language", lang, "--not-synced", "yes", "--encrypted", "yes", "--stated-by", "Dara Example",
                          "--host", "web-03", *(extra or ("--no-brief", "--case-id", "CASE-0001")), want=want)

    def init_with_brief(self, change=None, *extra, want=0):
        self.brief_dir = write_brief(os.path.join(self.tmp, "brief-%d" % len(os.listdir(self.tmp))), change)
        return self.init("--brief", self.brief_dir, *extra, want=want)

    def ws(self):
        """The workspace in memory. The lock is given back at once: the next call runs a script on it."""
        ws = core.Workspace(self.dir)
        ws.close()
        return ws

    def fill(self, **other):
        """Answer everything the first package waits for, without a run of the script for each."""
        ws = self.ws()
        for role, name in PEOPLE.items():
            ws.audit["people"][role] = {"name": name, "relation": None, "by": "Dara Example", "at": core.now()}
        for key, value in dict(ANSWERS, **{k.replace("_", "-"): v for k, v in other.items()}).items():
            ws.record_answer(key, value, "Dara Example")
        ws.save()
        return ws

    def load(self, name="audit.json"):
        with open(os.path.join(self.dir, name), encoding="utf-8") as fh:
            return json.load(fh)

    def tamper(self, change, name="audit.json"):
        """Change a state file behind the scripts' back."""
        d = self.load(name)
        change(d)
        with open(os.path.join(self.dir, name), "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False)

    def package(self, ident="p-" + "1" * 16, stage="s0", kind="probe", state="built", **more):
        """A package record as package.py leaves one, for the parts that only read it."""
        rec = dict({"stage": stage, "kind": kind, "nonce": "0a" * 16, "built_at": "2026-12-01T00:00:00Z", "state": state,
                    "kit_fix": None, "returned": None}, **more)
        self.tamper(lambda d: d["packages"].update({ident: rec}))
        return ident

    def sheet(self, printed: str) -> str:
        """The path of the sheet file, from what the script printed."""
        found = re.findall(r"^(/.*\.sheet\.txt)$", printed, re.M)
        self.assertEqual(len(found), 1, printed)
        return found[0]


__all__ = ["ANSWERS", "Case", "GOLDEN_BRIEF", "HERE", "PEOPLE", "ROOT", "SCRIPTS", "block_of", "core", "fake_secret",
           "intake_keys", "write_brief"]
