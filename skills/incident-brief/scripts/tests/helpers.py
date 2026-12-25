"""Shared by the tests: run a script the way the skill runs it, build a synthetic brief.

Credential-shaped strings are assembled here from parts at run time, so no
file of the skill holds one.
"""
import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS = os.path.dirname(HERE)
ROOT = os.path.dirname(SCRIPTS)
sys.path.insert(0, SCRIPTS)


def fake_secret(kind="name-value"):
    body = "Zx9" + "kQ" * 9 + "7t"
    return {
        "name-value": "pass" + "word" + "=" + body,
        "private-key": "-----BEGIN " + "RSA PRIVATE " + "KEY-----",
        "crypt-hash": "$" + "6$" + "saltsalt$" + body * 2,
        "nt-hash": "bob:1001:" + "a1" * 16 + ":" + "b2" * 16 + ":::",
        "aws-key-id": "AK" + "IA" + "ABCDEFGH23456789",
        "service-token": "gh" + "p_" + "A1b2" * 9,
        "jwt": "ey" + "Jhbgciabc." + "ey" + "Jzdwiabcd." + "sig0123456",
        "auth-header": "Authorization: Bea" + "rer " + body,
        "url-password": "https://user:" + body + "@db.example.test/x",
        "option-password": "tool --pass" + "word " + body,
        "tool-password": "mysql -u root -p" + body,
    }[kind]


_KEEP = tempfile.mkdtemp(prefix="incident-brief-sample-")
_SAMPLES = {}
atexit.register(shutil.rmtree, _KEEP, True)


class Case(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="incident-brief-test-"))
        self.dir = os.path.join(self.tmp, "brief")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_script(self, name, *args, stdin="", want=0):
        data = stdin if isinstance(stdin, bytes) else (stdin if isinstance(stdin, str) else json.dumps(stdin)).encode("utf-8")
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, name)] + list(args),
                           input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.tmp)
        out, errtext = p.stdout.decode("utf-8"), p.stderr.decode("utf-8")
        if want is not None:
            self.assertEqual(p.returncode, want, "%s %r\n%s\n%s" % (name, args, out, errtext))
        return out + errtext

    def brief(self, cmd, *args, stdin="", want=0):
        return self.run_script("brief.py", cmd, "--brief", self.dir, *args, stdin=stdin, want=want)

    def view(self, *args, want=0):
        return self.run_script("view.py", "--brief", self.dir, *args, want=want)

    def init(self, *extra):
        return self.brief("init", "--case-id", "CASE-0001", "--not-synced", "yes", "--encrypted", "yes",
                          "--stated-by", "Anan Example", *(extra or ("--language", "en")))

    def source(self, content, vantage="off-host", *extra, want=0):
        path = os.path.join(self.tmp, "doc-%d" % len(os.listdir(self.tmp)))
        with open(path, "wb") as fh:
            fh.write(content if isinstance(content, bytes) else content.encode("utf-8"))
        self.last_source = path
        return self.brief("add-source", path, "--title", "a report", "--supplied-by", "Anan Example",
                          "--vantage", vantage, *extra, want=want)

    def load(self):
        with open(os.path.join(self.dir, "brief.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def tamper(self, change):
        """Change brief.json behind the script's back, as no user of the skill may."""
        d = self.load()
        change(d)
        with open(os.path.join(self.dir, "brief.json"), "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False)

    def add(self, kind, obj, *extra, want=0):
        return self.brief("add", kind, *extra, stdin=obj, want=want)

    def rules(self):
        out = self.brief("validate", want=None)
        return {ln.split()[1].rstrip(":") for ln in out.splitlines() if ln.startswith("FAIL ")}

    def accept(self, *extra, want=0):
        out = self.brief("derive")
        proposal = out.split()[1]
        return self.brief("derive", "--accept", proposal, "--approved-by", "Anan Example", "--words", "yes, this list",
                          *extra, want=want)

    def sample(self, accept=True):
        """One host with claims, a chain, indicators; every rule of validate holds.

        Built once per process with the scripts, then copied for each test."""
        if accept not in _SAMPLES:
            self.build_sample(accept)
            _SAMPLES[accept] = os.path.join(_KEEP, "accepted" if accept else "open")
            shutil.copytree(self.dir, _SAMPLES[accept])
        else:
            shutil.copytree(_SAMPLES[accept], self.dir)

    def build_sample(self, accept):
        self.init()
        self.source("a report from the disk image\n", "host")
        self.source("firewall log of the network team\n", "off-host")
        self.add("host", [
            {"host": "web-03", "role": "web server", "os": "Example Linux 9", "os_family": "linux", "status": "confirmed",
             "level": "confirmed", "sources": ["S-01"], "credential_stores": [
                 {"store": "/srv/app/config", "level": "confirmed", "sources": ["S-01"]}],
             "eviction_claim": {"claimed_at": "2026-11-19T10:00:00Z", "claimed_by": "Anan Example"}},
            {"host": "db-01", "role": "database", "os": "unknown", "os_family": "unknown", "status": "not-audited",
             "level": "reported", "said_by": "Anan Example"}])
        self.add("claim", [
            {"host": "web-03", "by": "the remediator", "when": "2026-11-20", "what": "The password of svc-deploy was changed.",
             "artefact": {"kind": "credential", "id": "svc-deploy/password"}, "said_by": "Anan Example"},
            {"host": "web-03", "by": "the remediator", "when": "2026-11-19", "kind": "persistence",
             "what": "The intruder's SSH key was removed.", "artefact": {"kind": "ssh-key", "id": "SHA256:abcdef"},
             "said_by": "Anan Example"},
            {"host": "web-03", "by": "the remediator", "what": "No malware remains.", "universal": True, "kind": "malware",
             "said_by": "Anan Example"}])
        self.add("chain", [
            {"tactic": "persistence", "hosts": ["web-03"], "artefact": {"kind": "ssh-key", "id": "SHA256:abcdef"},
             "kind": "persistence", "statement": "A key was added for svc-deploy", "level": "confirmed", "sources": ["S-01"]},
            {"tactic": "lateral-movement", "from": "web-03", "to": "db-01", "artefact": {"kind": "host-trust", "id": "web-03>db-01"},
             "statement": "The application account opened a session on db-01", "level": "corroborated-off-host",
             "sources": ["S-02"]},
            {"tactic": "impact", "hosts": ["web-03"], "state": "excluded", "statement": "No file was encrypted or deleted",
             "level": "confirmed", "sources": ["S-01"]}])
        self.add("indicator", [
            {"type": "string", "value": "SHA256:abcdef", "level": "confirmed", "context": "the planted key", "sources": ["S-01"]},
            {"type": "ip", "value": "192.0.2.7", "level": "confirmed", "context": "source of the uploads", "sources": ["S-02"]}])
        if accept:
            self.accept()
