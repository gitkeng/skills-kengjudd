"""Results, the eviction, anomalies, the check, acceptance, the seal and the findings, on a sealed copy of the skill."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import make_bundles as mk                                                    # noqa: E402
from helpers_audit import block_of, core                                      # noqa: E402
from lha import cites, criteria, judge, parsers                              # noqa: E402
from test_package import Sealed                                              # noqa: E402


class Versions(unittest.TestCase):
    def test_rpm(self):
        for a, b, want in (("1.0-1", "1.0-1", 0), ("1.10-1", "1.9-1", 1), ("2.4.57-11", "2.4.57-5", 1), ("1.0~rc1-1", "1.0-1", -1), ("1.0-1.el9", "1.0-1", 1),
                           ("1:1.0-1", "2.0-1", 1), ("1.0a-1", "1.0-1", 1), ("1.0^git1-1", "1.0-1", 1), ("1.0^git1-1", "1.0.1-1", -1), ("1.05-1", "1.5-1", 0)):
            self.assertEqual(judge.compare_rpm(a, b), want, (a, b))
            self.assertEqual(judge.compare_rpm(b, a), -want, (b, a))

    def test_dpkg(self):
        for a, b, want in (("1.0-1", "1.0-1", 0), ("1.10-1", "1.9-1", 1), ("1.0~rc1-1", "1.0-1", -1), ("1.0-1ubuntu1", "1.0-1", 1), ("1:0.1-1", "9.9-1", 1),
                           ("1.0-1+deb12u2", "1.0-1+deb12u10", -1), ("1.0a", "1.0+", -1), ("2.4.7-1", "2.4.7-1~bpo11+1", 1)):
            self.assertEqual(judge.compare_dpkg(a, b), want, (a, b))
            self.assertEqual(judge.compare_dpkg(b, a), -want, (b, a))


class Conditions(unittest.TestCase):
    """The decision of one condition over fact rows. A row that cannot decide is an exception, never a favourable answer."""

    def ask(self, text, rows, dpkg=False):
        table = rows if callable(rows) else lambda _name: rows
        return judge.decide(criteria.parse_conditions(text)[0], table, dpkg)

    def test_excludes_and_contains(self):
        rows = [{"kind": "authorised-key", "key_fp": "SHA256:a", "options": "from,cert-authority"}]
        self.assertEqual(self.ask("accounts-keys.key_fp [kind=authorised-key] excludes SHA256:b", rows), (True, True))
        self.assertEqual(self.ask("accounts-keys.key_fp [kind=authorised-key] excludes SHA256:a", rows), (False, True))
        self.assertEqual(self.ask("accounts-keys.options excludes cert-authority", rows)[0], False)

    def test_unknown_is_never_no(self):
        with self.assertRaises(judge.Undecided):
            self.ask("accounts-keys.admin [kind=account, account=x] excludes yes", [{"kind": "account", "account": "x", "admin": "unknown"}])

    def test_a_row_that_nobody_could_name(self):
        """A process whose user id has no account, a listener without a program: neither lets "none of them is X" stand."""
        p = {"pid": "9", "ppid": "1", "program": "x", "account": "ann", "path": "/bin/x", "deleted": "no"}
        for text, rows in (("processes.account excludes bob", [p, dict(p, account="")]), ("processes.path excludes /tmp/x", [p, dict(p, path="")]),
                           ("processes.start [account=bob] > accounts-keys.last_change_day [kind=password-age, account=bob]", [dict(p, account="", start="2026-01-01T00:00:00Z")]),
                           ("listeners.program excludes x", [{"port": "1", "program": None}]), ("sessions.account excludes bob", [{"kind": "user", "account": ""}]),
                           ("accounts-keys.key_fp [kind=authorised-key, account=bob] absent", [{"kind": "authorised-key", "account": "", "key_fp": "SHA256:a"}]),
                           ("persistence.account excludes bob", [{"kind": "at", "account": "uid 1004"}])):
            with self.assertRaises(judge.Undecided, msg=text):
                self.ask(text, rows)
        for text, rows in (("processes.path excludes /tmp/x", [p, dict(p, ppid="2", path="")]), ("sessions.account excludes bob", [{"kind": "boot"}]),
                           ("persistence.account excludes bob", [{"kind": "unit", "account": ""}])):
            self.assertEqual(self.ask(text, rows), (True, True), text)
        self.assertEqual(self.ask("processes.account excludes ann", [p]), (False, True))
        # An account that exists has a user id, so a process under an id without a name (a container's) is not its own.
        rows = {"processes": [p, dict(p, account="")], "accounts-keys": [{"kind": "account", "account": "bob", "uid": "1004"}]}
        self.assertEqual(self.ask("processes.account excludes bob", rows.get), (True, True))
        # A process that one sample alone holds began or ended meanwhile; one that stayed and hides its file does not pass.
        two = [dict(p, sample=s, pid=i, path=path) for s, i, path in (("first", "9", "/a"), ("first", "10", ""), ("second", "9", "/a"), ("second", "11", ""))]
        self.assertEqual(self.ask("processes.path excludes /tmp/x", two), (True, True))
        with self.assertRaises(judge.Undecided):
            self.ask("processes.path excludes /tmp/x", two + [dict(p, sample="second", pid="10", path="")])

    def test_nothing_to_order(self):
        """0 of 0 on a kind that expects objects decides nothing; no session at all is no older session."""
        with self.assertRaises(judge.Undecided):
            self.ask("packages.version [name=x] >= 1.0", [])
        text = "sessions.start [account=x] > accounts-keys.ctime [kind=key-file, account=x]"
        self.assertEqual(self.ask(text, []), (True, True))
        with self.assertRaises(judge.Undecided):
            self.ask(text, lambda t: [{"account": "x", "start": "2026-12-01T00:00:00Z"}] if t == "sessions" else [])

    def test_days_and_times(self):
        def rows(start, day):
            return lambda t: [{"account": "x", "start": start}] if t == "sessions" else [{"account": "x", "kind": "password-age", "last_change_day": day}]
        text = "sessions.start [account=x] > accounts-keys.last_change_day [kind=password-age, account=x]"
        self.assertTrue(self.ask(text, rows("2026-12-02T00:00:00Z", "2026-12-01"))[0])
        self.assertFalse(self.ask(text, rows("2026-11-30T00:00:00Z", "2026-12-01"))[0])
        with self.assertRaises(judge.Undecided):
            self.ask(text, rows("2026-12-01T09:00:00Z", "2026-12-01"))

    def test_a_long_program_name(self):
        """The kernel cuts a program name at 15 characters; the cut name still counts."""
        rows = [{"program": "very-long-progr"}]
        self.assertFalse(self.ask("processes.program excludes very-long-program-name", rows)[0])

    def test_an_empty_cell_among_values(self):
        with self.assertRaises(judge.Undecided):
            self.ask("packages.version >= 1.0", [{"version": "2.0"}, {"version": ""}])


class SameBoot(unittest.TestCase):
    def test_same_boot(self):
        """Evidence of a first visit counts on the second unless the host was started again in between."""
        rows = {"a": {"boot_id": "x", "boot_time": "2026-12-01T00:00:00Z"}, "b": {"boot_id": "", "boot_time": "2026-12-01T00:00:01Z"},
                "c": {"boot_id": "y", "boot_time": "2026-12-01T00:00:01Z"}, "d": {"boot_id": "", "boot_time": "2026-12-01T00:05:00Z"}, "e": {}}

        class Fake:
            identity = staticmethod(rows.get)
        for one, other, want in (("a", "a", True), ("a", "b", True), ("b", "c", True), ("a", "c", False), ("b", "d", False), ("a", "e", False), ("e", "e", True)):
            self.assertEqual(judge.Evidence.same_boot(Fake, one, other), want, (one, other))


class Parsing(unittest.TestCase):
    def test_key_options(self):
        self.assertEqual(parsers.key_options(b'from="10.0.0.1, x",command="a \\"b, c\\" d",cert-authority ssh-ed25519 AAAA')[0], ["from", "command", "cert-authority"])

    def test_addresses(self):
        self.assertEqual(parsers.address(b"0100007F"), "127.0.0.1")
        self.assertEqual(parsers.address(b"7F000001", True), "127.0.0.1")
        self.assertEqual(parsers.address(b"00000000000000000000000001000000"), "::1")

    def test_jobs(self):
        got = parsers._entries(b"/etc/cron.d/x", "cron", b"LD_PRELOAD=/tmp/e.so\n# c\n*/5 * * * * root /a b\n@reboot ann /c\nodd\n")
        self.assertEqual([(n, who, runs) for n, _name, who, runs in got],
                         [(0, None, b"LD_PRELOAD=/tmp/e.so"), (2, b"root", b"/a b"), (3, b"ann", b"/c"), (4, None, None)])
        self.assertEqual(parsers._entries(b"/etc/ld.so.preload", "linker", b"/a.so /b.so\n# x\n"), [(0, b"/a.so", None, b"/a.so"), (0, b"/b.so", None, b"/b.so")])


class Words(unittest.TestCase):
    def test_words_that_read_as_a_verdict(self):
        for text, want in (("the host is clean", "clean"), ("cleanup was done", ""), ("เครื่องปลอดภัยแล้ว", "ปลอดภัย"), ("insecure setting", ""), ("all checks passed", "passed")):
            self.assertEqual(cites.banned_word(text), want, text)


class Results(Sealed):
    """A probe comes back; every item is judged, everything that asks for a person is answered by block, and the findings are written."""

    def verdict(self, cmd, *args, stdin="", want=0):
        return self.run_script("verdict.py", cmd, "--workspace", self.dir, *args, stdin=stdin if isinstance(stdin, str) else json.dumps(stdin), want=want)

    def result(self, ident):
        return self.load(os.path.join("40_verdicts", "results", ident + ".json"))["record"]

    def judged(self, **run):
        self.ready()
        self.ident = self.build(self.plan("probe"))
        self.bundle_back(self.ident, **run)
        self.verdict("set")

    def newest(self):
        return self.load()["packages"][self.ident]["returned"]["bundle"]

    def test_the_way_to_final(self):
        """AC-V: draft until the check has passed, a named person accepted and the seal fits; a later change takes it back."""
        self.judged()
        words = {n[:-5]: self.result(n[:-5])["result"] for n in os.listdir(os.path.join(self.dir, "40_verdicts", "results"))}
        self.assertNotIn("closed", words.values())
        self.assertTrue(all(w in ("observed", "not-verified") for i, w in words.items() if i.startswith("H-")))
        out = self.verdict("check", want=1)
        self.assertIn("anomalies have no resolution", out)
        self.assertIn("NOT COMPLETE", out)
        rows = self.load(os.path.join("40_verdicts", "anomalies.json"))["rows"]
        first = next(i for i, a in rows.items() if a["rule"] == 1)
        out = self.verdict("anomaly", "--resolve", stdin={first: {"category": "evidence", "cite": [{"fact": "%s %s" % (self.newest(), rows[first]["place"])}]}}, want=1)
        self.assertIn("only an accepted record from outside", out)
        self.verdict("anomaly", "--resolve", stdin={first: {"category": "finding", "text": "shut it or say who may reach it"}})
        self.assertIn("DRAFT", self.run_script("findings.py", "write", "--workspace", self.dir))
        with open(os.path.join(self.dir, "60_findings", "1", "findings.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertLess(text.index("Found on the host, to act on"), text.index("The three highest remaining risks"))
        self.assertIn("shut it or say who may reach it", text)
        self.verdict("anomaly", "--resolve", stdin={i: {"category": "statement", "text": "it belongs to the system", "who": "Anan Example"} for i in rows})
        self.assertIn("was not answered on its sheet", self.verdict("check", want=1))
        sheet = self.sheet(self.verdict("anomaly", "--sheet"))
        self.verdict("anomaly", "--block", stdin=block_of(sheet))
        self.verdict("set")
        out = self.verdict("check", want=1)
        for s in self.load()["stops"]:
            if "stop record" in out:
                self.audit("stop", "--close", s, "--reason", "not-adversary-activity", "--why", "a container", "--decided-by", "Ekkachai Example", "--by", "Dara Example")
        self.verdict("set")
        out = self.verdict("check", want=1)
        self.assertIn("first the block LIMIT: pending", out)
        sheet = self.sheet(self.audit("limit", "--pending"))
        self.audit("limit", "--block", stdin=block_of(sheet))
        out = self.verdict("check", want=0 if "passed" in out else None)
        if "ACK" in out:
            self.verdict("check", "--block", stdin=block_of(self.sheet(out)))
        self.assertIn("completeness check passed; this line says nothing about the host", self.verdict("check"))
        write = ("write", "--workspace", self.dir)
        self.assertIn("DRAFT", self.run_script("findings.py", *write))
        self.assertIn("not named", self.verdict("accept", "--how", "typed", "--independence", "independent", want=1))
        self.audit("set", "--person", "assessor", "--name", "Fon Example", "--by", "Dara Example")
        out = self.verdict("check", want=None)
        if "ACK" in out:
            self.verdict("check", "--block", stdin=block_of(self.sheet(out)))
        self.assertIn("names the document", self.verdict("accept", "--how", "relayed", "--independence", "independent", want=1))
        sheet = self.sheet(self.verdict("accept", "--how", "typed", "--independence", "independent"))
        self.verdict("accept", "--block", stdin=block_of(sheet))
        self.verdict("seal")
        self.assertIn("FINAL", self.run_script("findings.py", *write))
        folder = os.path.join(self.dir, "60_findings", "3")
        with open(os.path.join(folder, "findings.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("**FINAL**", text)
        self.assertNotIn("Found on the host, to act on", text)
        self.assertIn("does not state that the host is free of compromise", text)
        self.assertRegex(text, r"not closed for sign-off \(default rule\): (\d+) of \1")
        self.audit("stop", "--cause", "gate-line", "--what", "a new sign", "--by", "Dara Example")
        self.assertIn("DRAFT", self.run_script("findings.py", *write))

    def test_nobody_types_a_result(self):
        self.judged()
        plan = json.loads(json.dumps(self.load(os.path.join("40_verdicts", "results", "T-002.json"))))["record"]
        computed = next(e["el"] for e in plan["elements"] if e["by"] == "computed")
        self.assertIn("a script decides this element", self.verdict("set", "--inputs", stdin={"T-002": {"elements": {computed: {"state": "met", "cite": [{"entry": "CH-01"}]}}}}, want=1))
        self.assertIn("takes only", self.verdict("set", "--inputs", stdin={"T-002": {"result": "closed"}}, want=1))
        asserted = next(e["el"] for e in plan["elements"] if e["by"] == "asserted")
        self.assertIn("needs a citation", self.verdict("set", "--inputs", stdin={"T-002": {"elements": {asserted: {"state": "met"}}}}, want=1))
        self.assertIn("no fact row", self.verdict("set", "--inputs", stdin={"T-002": {"elements": {asserted: {"state": "met", "cite": [{"fact": self.newest() + " processes-99999"}]}}}}, want=1))
        self.assertIn("reads as a verdict", self.verdict("set", "--inputs", stdin={"T-002": {"note": "the host is clean"}}, want=1))

    def test_a_planted_key_is_open(self):
        """The key of the brief still stands in the file of its account: a deviation, whatever else is missing."""
        self.judged()
        fp = self.result("T-002")
        have = [e for e in fp["elements"] if e["el"] == "c1"][0]
        self.assertIn(have["state"], ("met", "missing"))
        out = self.run_script("facts.py", "show", "--workspace", self.dir, "accounts-keys")
        self.assertIn("state", out)

    def test_a_retest(self):
        """AC-V24: the earlier plan is taken over, its rows are named on the sheet, and an item that got worse says so; the old workspace is not touched."""
        self.judged()
        old, before = self.dir, {}
        for base, _d, names in os.walk(old):
            before.update((os.path.join(base, n), core.read_bytes(os.path.join(base, n), 1 << 28)) for n in names)
        self.dir = os.path.join(self.tmp, "ws-2")
        args = ("init", "--workspace", self.dir, "--stated-by", "Dara Example", "--language", "en", "--not-synced", "yes", "--encrypted", "yes", "--brief", os.path.join(self.tmp, "brief-0"), "--retest-of", old)
        self.assertIn("another host", self.run_script("audit.py", *args, "--host", "db-01", want=1))
        self.assertIn("tests audit", self.run_script("audit.py", *args, "--host", "web-03"))
        self.assertEqual({p: core.read_bytes(p, 1 << 28) for p in before}, before)
        self.fill(expect_hostname=mk.HOST)
        self.run_script("plan.py", "draft", "--workspace", self.dir)
        out = self.run_script("plan.py", "freeze", "--workspace", self.dir)
        self.assertRegex(out, r"The same as in the audit that this one tests again: .*T-002")
        self.assertIn("Not the same as in the audit that this one tests again: -", out)
        self.run_script("plan.py", "freeze", "--workspace", self.dir, "--block", stdin=block_of(self.sheet(out)))
        path = os.path.join(self.dir, "01_plan", "earlier-results.json")
        rows = core.read_json(path)
        rows["T-002"]["result"] = "closed"
        os.chmod(path, 0o600)
        with open(path, "w") as fh:
            json.dump(rows, fh)
        self.ident = self.build(self.plan("probe"))
        self.bundle_back(self.ident)
        self.verdict("set")
        self.assertIn("regressed", self.result("T-002")["qualifiers"])
        self.assertNotIn("regressed", self.result("T-004")["qualifiers"])
        self.run_script("findings.py", "write", "--workspace", self.dir)
        with open(os.path.join(self.dir, "60_findings", "1", "findings.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("In the audit before: closed", text)
        self.assertIn("This audit tests the audit a-", text)

    def test_an_edited_record_is_seen(self):
        self.judged()
        path = os.path.join("40_verdicts", "results", "T-002.json")
        self.tamper(lambda d: d["record"].update(result="closed", good_news=True), path)
        out = self.verdict("check", want=1)
        self.assertIn("T-002: the stored result is not the one the evidence gives", out)
        self.assertIn("was not written by verdict.py", out)
        self.assertIn("not the ones the evidence gives", self.run_script("findings.py", "write", "--workspace", self.dir, want=1))

    def test_an_edited_table_is_seen(self):
        self.judged()
        path = os.path.join(self.dir, "20_facts", self.newest(), "listeners.tsv")
        os.chmod(path, 0o600)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("x\n")
        self.assertIn("the table listeners.tsv is not what the bundle gives", self.verdict("check", want=1))


class Renderer(unittest.TestCase):
    def test_host_text(self):
        """AC-S15: nothing a host wrote can leave its code span, be followed, or be read as a formula or as markup."""
        import findings
        got = findings.host_text("a`b <img src=x> | http://192.0.2.7/x \u202e")
        self.assertEqual(got.count("`"), 2)
        self.assertEqual(findings.problems_of(got), [])
        self.assertIn("hxxp://192.0.2[.]7", got)
        self.assertEqual(findings.cell("=1+1"), "'=1+1")
        self.assertEqual(findings.problems_of("<b>x</b> https://x.example"), ["a live link", "raw HTML"])

    def test_totals_must_sum(self):
        import findings
        with self.assertRaises(core.Refused):
            findings.totals({}, {"rows": [{"form": "fix", "withdrawn": None}]})


if __name__ == "__main__":
    unittest.main()
