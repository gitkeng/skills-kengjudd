"""plan.py, lha/criteria.py and the test-design library.

Steps of bundles are stand-ins here (records()): what is tested is what the plan makes of
them. The kit is the shipped one.
"""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

from helpers_audit import Case, ROOT, SCRIPTS, block_of, core, fake_secret, write_brief  # noqa: E402
import facts  # noqa: E402
import plan  # noqa: E402
from lha import brief_in, catalogue, criteria, kit  # noqa: E402

SIBLING = os.path.join(os.path.dirname(ROOT), "incident-brief")
ACCOUNT = {"T-002": {"params": {"account": {"value": "svc-deploy", "from": "CH-01"}}}}
VULN = {"kind": "vulnerability", "id": "CVE-0000-0001"}


def with_window(brief):
    """The golden brief with a start of the incident window, which every sweep needs."""
    brief["windows"].append({"id": "W-01", "from": "2026-11-02", "to": "2026-11-19T10:00:00Z", "what": "first upload to the claimed eviction",
                             "level": "inferred", "sources": ["S-02"]})
    brief["counters"]["W"] = 1
    brief["items"][-1]["derived_from"].append("W-01")
    brief["approvals"][-1].update(items_sha256=brief_in.items_hash(brief["items"]), entries_sha256=brief_in.entries_hash(brief))


def record(step_id, template, serves, status="collected", note="", bundle="b-1", **params):
    word, _blank, reason = status.partition(" ")
    return {"id": step_id, "template": template, "serves": serves, "params": params, "parts": [(word, reason.strip("()"), note)],
            "package": "p-1", "bundle": bundle}


class PlanCase(Case):
    """Runs plan.py in this process, with stand-ins for what other scripts leave in the workspace."""
    steps = []

    def setUp(self):
        super().setUp()
        self._records, plan.step_records = plan.step_records, lambda ws: list(self.steps)

    def tearDown(self):
        plan.step_records = self._records
        super().tearDown()

    def plan(self, cmd, *args, stdin="", want=0):
        text = stdin if isinstance(stdin, str) else json.dumps(stdin)
        out, before = io.StringIO(), sys.stdin
        sys.stdin = io.TextIOWrapper(io.BytesIO(text.encode("utf-8")), encoding="utf-8")
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                rc = core.run_main(plan.main, [cmd, "--workspace", self.dir] + list(args))
        finally:
            sys.stdin = before
        self.assertEqual(rc, want, "%s %r\n%s" % (cmd, args, out.getvalue()))
        return out.getvalue()

    def start(self, change=with_window, lang="en", **answers):
        self.brief_dir = write_brief(os.path.join(self.tmp, "brief-0"), change)
        self.init("--brief", self.brief_dir, lang=lang)
        self.fill(**answers)

    def freeze(self, inputs=None):
        self.plan("draft", "--inputs", stdin=inputs or ACCOUNT)
        sheet = self.sheet(self.plan("freeze"))
        self.plan("freeze", "--block", stdin=block_of(sheet))
        return self.in_force()

    def asked(self):
        """The consents the newest sheet asks for."""
        sheets = self.load()["sheets"]
        return sheets[max(sheets, key=int)]["line_ids"]

    def in_force(self):
        ws = self.ws()
        return plan.in_force(ws)

    def row(self, ident):
        return next(r for r in self.in_force()["rows"] if r["id"] == ident)

    def amend(self, changes, want=0):
        printed = self.plan("amend", "--changes", stdin=changes, want=want)
        return self.sheet(printed) if want == 0 else printed


class Library(unittest.TestCase):
    lib = criteria.library()

    def test_tables_are_consistent(self):
        """Every element has a decision rule, evidence, a collecting template or an off-host kind; every criterion is decidable."""
        self.assertEqual(criteria.library_problems(), [])

    def test_a_design_for_everything_a_brief_can_hold(self):
        """Every item kind, tactic, universal claim, precondition and hygiene row has a design."""
        if not os.path.isdir(SIBLING):
            self.skipTest("incident-brief is not installed beside this skill")
        assets = os.path.join(SIBLING, "assets")
        for a in core.read_tsv(os.path.join(assets, "artefacts.tsv")):
            for kind in a["item_kinds"].split(","):
                self.assertTrue(criteria.designs_for("fix", kind, a["kind"] + ":x/y"), (a["kind"], kind))
        with open(os.path.join(assets, "tactics.tsv"), encoding="utf-8") as fh:
            tactics = [ln.split("\t") for ln in fh if "\tyes\t" in ln]
        self.assertEqual(len(tactics), 11)
        for t in tactics:
            for form in ("sweep", "question"):
                self.assertEqual(len(criteria.designs_for(form, t[3], "tactic:" + t[0])), 1, (form, t[0]))
        with open(os.path.join(assets, "preconditions.tsv"), encoding="utf-8") as fh:
            rows = [ln.split("\t") for ln in fh if ln.startswith("P-")]
        for p in rows:
            self.assertTrue(criteria.designs_for(p[3], p[4], "pre:" + p[0]), p[0])
        for kind in ("malware", "account", "persistence", "secret-leftover"):
            self.assertEqual(len(criteria.designs_for("sweep", kind, "universal:" + kind)), 1, kind)

    def test_hygiene_baseline(self):
        """hygiene/1 has thirteen rows, H-01 to H-13."""
        rows = [d["match"] for d in self.lib.designs.values() if d["form"] == "hygiene"]
        self.assertEqual(rows, ["H-%02d" % n for n in range(1, 14)])

    def test_every_design_has_its_source(self):
        for name, d in self.lib.designs.items():
            for s in criteria.words(d["source"]):
                row = self.lib.sources[s]
                self.assertTrue(row["kind"] == "judgement" or row["kind"] == "experience"
                                or (row["url"].startswith("https://") and re.fullmatch(r"\d{4}-\d\d-\d\d", row["opened"])), (name, s))

    def test_templates_sets_and_categories_exist_in_the_kit(self):
        """Every template and category a design names exists in the template table."""
        k = kit.load()
        for link in self.lib.links:
            row = k.templates[link["template"]]
            # How far the logs reach back (B-67) is worked out from the steps of other categories.
            self.assertTrue(link["category"] == "B-67" or link["category"][2:] in row.serves, link)
            for want in link["select"]:
                if want.startswith("set="):
                    self.assertTrue(k.may_use(link["template"], want[4:]), link)
        served = {"B-" + c for t in k.templates.values() for c in t.serves} | {"B-67"}
        for c, row in self.lib.categories.items():
            self.assertEqual(c in served, row["v1"] != "no", c)
            self.assertEqual(c in {link["category"] for link in self.lib.links}, row["v1"] != "no", c)
        self.assertEqual(len(self.lib.categories), 78)

    def test_the_ssh_directives_of_the_patterns_are_collected(self):
        """A directive the collector does not print would always look absent."""
        pattern = next(p for want, p in kit.load().templates["cfg-get"].patterns if want.get("dset") == "sshd")
        printed = set(re.search(r"\(([A-Za-z|<]+)\)", pattern).group(1).split("|"))
        for name in ("sshd-directive", "sshd-setting"):
            self.assertLessEqual(set(criteria.words(self.lib.patterns[name]["values"])), printed)

    def test_words_in_both_languages(self):
        th, en = catalogue.Catalogue("th").text, catalogue.Catalogue("en").text
        self.assertEqual({k for k in th if k.startswith("plan.")}, {k for k in en if k.startswith("plan.")})
        for lang in (th, en):
            for name, d in self.lib.designs.items():
                params = {p.split(":")[0] for p in criteria.words(d["params"], ";")}
                keys = ["plan.wrong." + d["wrong"], "plan.cannot." + d["cannot"]] + ["plan.void." + v for v in criteria.words(d["voids"])] \
                    + ["plan.retest." + r.split(":")[0] for r in criteria.words(d["retest"])] + ["plan.gap." + c for c in criteria.words(d["outside"])]
                for e in d["elements"]:
                    key = "plan." + ("" if e["say"].startswith("cat.") else "say.") + e["say"]
                    keys.append(key)
                    self.assertLessEqual(set(re.findall(r"\{(\w+)\}", lang[key])), params, (name, e["el"]))
                for key in keys:
                    self.assertIn(key, lang, name)
            for c, row in self.lib.categories.items():
                self.assertIn("plan.cat." + c, lang)
                self.assertEqual("plan.gap." + c in lang, row["v1"] != "yes", c)
        for key, text in th.items():
            if key.startswith("plan."):
                self.assertEqual(set(re.findall(r"\{(\w+)\}", text)), set(re.findall(r"\{(\w+)\}", en[key])), key)

    def test_what_each_kind_needs(self):
        """What the host cannot decide is no element of the host: malware, backup, trust, a password accepted elsewhere."""
        def on_host(name):
            return {e["el"]: e["on_host"] for e in self.lib.designs[name]["elements"]}
        self.assertEqual(set(on_host("backup-copy/1").values()), {"no"})
        self.assertEqual(on_host("malware-file/1")["e1"], "after-restart")
        for name in ("malware-file/1", "malware-program/1", "sweep-malware/1"):
            self.assertTrue(any({"cross-view-listing", "rebuild-record"} <= set(criteria.words(e["offhost"]))
                                for e in self.lib.designs[name]["elements"]), name)
        for name, d in self.lib.designs.items():
            self.assertEqual(d["needs_eviction"] == "yes", name.startswith("cred-"), name)
            if d["form"] == "fix" and set(criteria.words(d["kinds"])) & {"persistence", "account", "malware", "exposure", "credential"}:
                self.assertNotEqual(d["shut_time"], "-", name)


class Criteria(unittest.TestCase):
    def problem(self, text):
        return criteria.condition_problem(criteria.parse_conditions(text)[0])

    def test_days_and_times(self):
        """A day is compared with a time by day only: later or earlier than the day, never 'at the latest'."""
        day = "accounts-keys.last_change_day [kind=password-age]"
        self.assertEqual(self.problem("sessions.start > " + day), "")
        self.assertEqual(self.problem(day + " > 2026-11-19T10:00:00Z"), "")
        for op in (">=", "<=", "=", "!="):
            self.assertIn("by day only", self.problem("sessions.start %s %s" % (op, day)))
        self.assertEqual(self.problem(day + " >= 2026-11-19"), "")

    def test_what_is_not_decidable(self):
        for text, why in (("nowhere.column = x", "no fact table"), ("sessions.start [colour=red] present", "no column"),
                          ("processes.deleted excludes maybe", "takes one of"), ("listeners.port > many", "a number"),
                          ("processes.program > sshd", "does not order"), ("processes.program in sshd", "a list"),
                          ("processes.program = (a, b)", "one value"), ("sessions.start present x", "takes no value"),
                          ("listeners.port", "not a condition"), ("listeners.port = processes.start", "not of one type"),
                          ("listeners.port ~ 3", "not a condition")):
            try:
                self.assertIn(why, self.problem(text), text)
            except core.Refused as exc:
                self.assertIn(why, str(exc), text)

    def test_a_value_changes_no_part_of_a_rule(self):
        """A value of the brief is put in after the rule was parsed."""
        hostile = "x] present ; processes.program = a"
        rule = criteria.parse_conditions("persistence.name [kind=unit, account={who}] excludes {unit}")
        bound = criteria.bind(rule, {"unit": hostile, "who": None})
        self.assertEqual(bound, [{"field": "persistence.name", "where": {"kind": "unit"}, "operator": "excludes", "value": hostile}])
        self.assertIn("control", criteria.shape_problem("name", "a\u202eb"))
        self.assertTrue(criteria.shape_problem("path", "relative/x"))
        self.assertTrue(criteria.shape_problem("port", "70000"))

    def test_patterns(self):
        """Anchored, never a commented line, a parameter outside the shipped list refused, the control matches its fixture."""
        rx = criteria.compile_pattern("sshd-directive", "AuthorizedKeysCommand")[0]
        self.assertTrue(rx.fullmatch("  authorizedkeyscommand /usr/bin/keys %u"))
        for line in ("#AuthorizedKeysCommand /usr/bin/keys", "AuthorizedKeysCommandUser nobody", "AuthorizedKeysCommand none"):
            self.assertFalse(rx.fullmatch(line), line)
        for name, parameter in (("sshd-directive", "AuthorizedPrincipalsComand"), ("sshd-directive", "AuthorizedKeysComand"),
                                ("sshd-keyfile-outside-set", "c-sshd"), ("no-such", "x"), ("names-path", "relative")):
            with self.assertRaises(core.Refused):
                criteria.compile_pattern(name, parameter)
        rx = criteria.compile_pattern("sshd-keyfile-outside-set", "t-homes-auth")[0]
        self.assertFalse(rx.fullmatch("AuthorizedKeysFile .ssh/authorized_keys .ssh/authorized_keys2"))
        self.assertFalse(rx.fullmatch("AuthorizedKeysFile %h/.ssh/authorized_keys"))
        self.assertTrue(rx.fullmatch("AuthorizedKeysFile .ssh/authorized_keys /etc/ssh/keys/%u"))
        rx = criteria.compile_pattern("names-path", "/srv/app/x.php")[0]
        self.assertTrue(rx.fullmatch("*/5 * * * * root php /srv/app/x.php -q"))
        for line in ("# php /srv/app/x.php", "php /srv/app/x.php.bak", "php /mnt/srv/app/x.php", "php /srv/app/xXphp"):
            self.assertFalse(rx.fullmatch(line), line)
        rx = criteria.compile_pattern("sshd-setting", "PermitRootLogin no")[0]
        self.assertTrue(rx.fullmatch("PermitRootLogin no"))
        self.assertFalse(rx.fullmatch("PermitRootLogin yes"))


class Freeze(PlanCase):
    def test_from_draft_to_a_frozen_plan(self):
        """Empty fields are refused; the sheet has one sentence per item ; the answer freezes the plan."""
        self.start()
        out = self.plan("draft")
        self.assertRegex(out, r"T-002 +fix +persistence +persist-ssh-key/1")
        self.assertIn("missing: account is empty (takes: account)", out)
        self.assertIn("T-002: account", self.plan("freeze", want=1))
        self.plan("draft", "--inputs", stdin=ACCOUNT)
        printed = self.plan("freeze")
        path = self.sheet(printed)
        block = block_of(path)
        digest = self.load()["plan"]["pending"]["hash"]
        self.assertRegex(block, r"\AFREEZE %s\nsheet \d+\nby " % digest)
        self.assertEqual(os.path.dirname(path), os.path.join(self.dir, "01_plan"))
        with self.subTest("a plan is not in force before its block"):
            self.assertIsNone(self.load()["plan"]["f0_hash"])
        self.plan("freeze", "--block", stdin="FREEZE %s\nsheet 99\nby A\nwords yes\n" % digest, want=1)
        self.plan("freeze", "--block", stdin=block)
        state = self.load()["plan"]
        self.assertEqual((state["state"], state["f0_hash"], state["f1_hash"], state["pending"]), ("F0", digest, None, None))
        frozen = self.in_force()
        self.assertEqual(frozen["approved"]["by"], "Dara Example")
        rows = {r["id"]: r for r in frozen["rows"]}
        brief = self.load(os.path.join("00_brief", "r1", "brief.json"))
        mine = [i["id"] for i in brief["items"] if i["host"] in ("web-03", None)]
        self.assertEqual(list(rows), mine + ["H-%02d" % n for n in range(1, 14)])
        for ident in rows:
            self.assertEqual(len(re.findall(r"^  %s (?!\[)" % ident, printed, re.M)), 1, ident)
        self.assertIn("frozen already", self.plan("freeze", want=1))
        self.assertIn("amendment", self.plan("draft", want=1))

    def test_rows_hold_what_a_verdict_will_need(self):
        """The worked example: a planted key, an access path; a changed password, which needs the eviction and has no element for it."""
        self.start()
        self.freeze()
        key, password = self.row("T-002"), self.row("T-001")
        self.assertEqual((key["design"], key["access_path"], key["needs_eviction"], key["coverage"]), ("persist-ssh-key/1", True, False, "all-instances"))
        c1 = key["elements"][0]["conditions"][0]
        self.assertEqual((c1["field"], c1["where"], c1["operator"], c1["value"]),
                         ("accounts-keys.key_fp", {"kind": "authorised-key", "account": "svc-deploy"}, "excludes", "SHA256:abcdef"))
        self.assertEqual(key["params"]["fingerprint"]["level"], "confirmed")
        self.assertEqual(key["shut_time"], {"field": "accounts-keys.ctime", "where": {"kind": "key-file", "account": "svc-deploy"}})
        self.assertEqual({e["el"] for e in key["elements"] if e["guard"]}, {"e5", "e8", "r1"})
        self.assertTrue(all(e["needs_control"] for e in key["elements"] if e["rule"] == "shipped-pattern"))
        self.assertEqual([e["offhost"] for e in key["elements"] if e["on_host"] == "no"], [["deployment-source", "change-log"]])
        self.assertEqual((password["design"], password["needs_eviction"], password["access_path"], password["entry_point"]),
                         ("cred-local-pw/1", True, False, False))
        self.assertEqual(password["eviction"], {"rule": "as computed at judgement", "claimed_at": "2026-11-19T10:00:00Z", "claimed_by": "Anan Example",
                                                "level": "reported"})
        self.assertNotIn("2026-11-19", json.dumps(password["elements"]))
        self.assertEqual(password["change_time"]["field"], "accounts-keys.last_change_day")
        self.assertEqual(password["claimed"], [{"id": "CL-01", "when": "2026-11-20", "by": "the remediator"}])

    def test_forms(self):
        """A sweep has one element per category; a question names its favourable answer and waits for the logging item; a role adds its own."""
        self.start()
        self.freeze()
        sweep, question, window = self.row("T-009"), self.row("T-022"), self.row("T-053")
        self.assertEqual([e["categories"] for e in sweep["elements"]], [[c] for c in sorted({c for e in sweep["elements"] for c in e["categories"]})])
        self.assertIn("B-72", {c for e in sweep["elements"] for c in e["categories"]})
        self.assertEqual(sweep["uses"]["window"], {"value": "2026-11-02", "level": "inferred", "from": "W-01"})
        self.assertEqual((question["favourable"], question["depends_on"]), ("negative", ["T-024"]))
        self.assertEqual({e["period"] for e in question["elements"]}, {"-", "window"})
        self.assertEqual((window["favourable"], window["host"]), ("positive", None))
        self.assertEqual(self.row("T-024")["depends_on"], [])

    def test_no_role_no_role_categories(self):
        self.start(role_list="none")
        self.freeze()
        self.assertNotIn("B-72", {c for e in self.row("T-009")["elements"] for c in e["categories"]})

    def test_inputs_come_from_the_brief_or_from_a_person(self):
        """AC-V10 (the plan's part): no field of the plan takes an eviction time."""
        self.start()
        for given, why in (({"value": "root", "from": "CH-01"}, "does not stand in CH-01"), ({"value": "svc-deploy", "from": "CH-99"}, "no entry"),
                           ({"value": "svc-deploy"}, "'from'"), ({"value": fake_secret(), "said_by": "Anan Example"}, "credential"),
                           ({"value": "a\nb", "said_by": "Anan Example"}, "line end")):
            out = self.plan("draft", "--inputs", stdin={"T-002": {"params": {"account": given}}}, want=1)
            self.assertIn(why, out)
            self.assertNotIn(fake_secret(), out)
        self.plan("draft", "--inputs", stdin={"T-002": {"params": {"account": {"value": "svc-deploy", "said_by": "Anan Example"}}}})
        for bad, why in (({"T-099": {}}, "no item"), ({"T-002": {"design": "backup-copy/1"}}, "does not fit"), ({"T-002": {"verdict": "x"}}, "no field"),
                         ({"T-001": {"eviction": "2026-11-19T10:00:00Z"}}, "no field"),
                         ({"T-009": {"depends_on": ["T-099"]}}, "no such row"),
                         ({"T-001": {"depends_on": ["T-009"]}, "T-009": {"depends_on": ["T-001"]}}, "waits for itself")):
            self.assertIn(why, self.plan("draft", "--inputs", stdin=bad, want=1))

    def test_no_start_of_the_window(self):
        """A criterion that needs the start of the window is not decidable without one."""
        self.start(change=None)
        self.plan("draft", "--inputs", stdin=ACCOUNT)
        out = self.plan("freeze", want=1)
        self.assertIn("no start of the incident window", out)
        self.assertNotIn("sheet.txt", out)

    def test_without_a_brief(self):
        """Only the hygiene rows, and the sheet says that no item is verified."""
        self.init()
        self.fill()
        self.plan("draft")
        printed = self.plan("freeze")
        self.assertIn("no item of an incident is verified", printed)
        self.plan("freeze", "--block", stdin=block_of(self.sheet(printed)))
        self.assertEqual(len(self.in_force()["rows"]), 13)

    def test_stale_and_tampered(self):
        """A draft that changed after its sheet, a plan file edited by hand, a plan with no analyst on record."""
        self.start()
        self.plan("draft", "--inputs", stdin=ACCOUNT)
        block = block_of(self.sheet(self.plan("freeze")))
        self.plan("draft", "--inputs", stdin={"T-009": {"depends_on": ["T-024"]}})
        self.assertIn("changed after its sheet", self.plan("freeze", "--block", stdin=block, want=1))
        self.plan("draft", "--inputs", stdin={"T-009": {"depends_on": None}})
        self.plan("freeze", "--block", stdin=block)
        path = plan.plan_path(self.ws(), self.load()["plan"]["f0_hash"])
        os.chmod(path, 0o600)
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.replace('"excludes"', '"contains"', 1))
        self.assertIn("changed after it was frozen", self.plan("coverage", want=1))

    def test_the_approver_is_the_recorded_analyst(self):
        self.start()
        self.tamper(lambda d: d["people"].pop("analyst"))
        self.plan("draft", "--inputs", stdin=ACCOUNT)
        self.assertIn("analyst", self.plan("freeze", want=1))

    def test_thai_sheet(self):
        self.start(lang="th")
        self.plan("draft", "--inputs", stdin=ACCOUNT)
        printed = self.plan("freeze")
        self.assertIn("นับว่าปิดแล้วต่อเมื่อเห็นว่า", printed)
        self.assertIn("persist-ssh-key/1", printed)
        self.assertNotIn("ยังไม่มีเกณฑ์ที่มีแหล่งอ้างอิง จึงเป็นค่าที่อ่านได้ ไม่ใช่การตัดสิน\nSHEET", printed)

    def test_command_line_and_show(self):
        """The way the skill runs it; --show prints one row and writes nothing."""
        self.start()
        self.run_script("plan.py", "draft", "--workspace", self.dir, "--inputs", stdin=json.dumps(ACCOUNT))
        before = self.load()
        out = self.run_script("plan.py", "draft", "--workspace", self.dir, "--show", "T-002")
        self.assertIn("accounts-keys.key_fp [account=svc-deploy, kind=authorised-key] excludes SHA256:abcdef", out)
        self.assertIn("sshd-directive [AuthorizedKeysCommand] no-line", out)
        self.assertEqual(self.load(), before)
        self.run_script("plan.py", "freeze", "--workspace", self.dir)
        self.run_script("plan.py", "thaw", "--workspace", self.dir, want=2)
        with open(os.path.join(self.dir, "actions.log"), encoding="utf-8") as fh:
            self.assertRegex(fh.read(), r"plan\.py freeze [0-9a-f]{16} rc=0")


class WithVulnerability(PlanCase):
    """A brief with a claim about a vulnerability and one about a port, made with incident-brief's own script."""
    base = None

    @classmethod
    def setUpClass(cls):
        if not os.path.isdir(SIBLING):
            raise unittest.SkipTest("incident-brief is not installed beside this skill")

    def start(self, change=with_window, lang="en", **answers):
        folder = write_brief(os.path.join(self.tmp, "brief-0"), change)

        def brief(*args, stdin=""):
            p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SIBLING, "scripts", "brief.py"), args[0], "--brief", folder] + list(args[1:]),
                               input=json.dumps(stdin).encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual(p.returncode, 0, p.stdout.decode("utf-8"))
            return p.stdout.decode("utf-8")
        brief("add", "claim", stdin=[
            {"host": "web-03", "by": "the remediator", "when": "2026-11-18", "what": "exampled was updated.", "artefact": VULN, "said_by": "Anan Example"},
            {"host": "web-03", "by": "the remediator", "when": "2026-11-18", "what": "Port tcp/8443 is blocked from the internet.",
             "artefact": {"kind": "listener", "id": "tcp/8443"}, "kind": "exposure", "said_by": "Anan Example"}])
        proposal = brief("derive").split()[1]
        brief("derive", "--accept", proposal, "--approved-by", "Anan Example", "--words", "yes", "--note", "two claims more")
        self.brief_dir = folder
        self.init("--brief", folder, lang=lang)
        self.fill(**answers)
        items = brief_in.current(self.ws())["items"]
        self.vuln = next(i["id"] for i in items if i["kind"] == "vulnerability")
        self.port = next(i["id"] for i in items if i["kind"] == "exposure" and i["form"] == "fix")

    def source(self, text="release 9.3: exampled-2.4.57-11 fixes it\nrelease 9.4: exampled-2.4.62-1 fixes it\n", ident="CS-01"):
        """A criterion source as receive.py offhost registers one."""
        name = os.path.join("01_plan", ident + ".data")
        digest = core.write_file(os.path.join(self.dir, name), text)
        self.tamper(lambda d: d.setdefault("offhost", {}).update({ident: {
            "kind": "criterion-source", "file": name, "sha256": digest, "vantage": "outside", "id": ident, "supports": [], "not_accepted_because": [],
            "fields": {"source_system": "vendor.example.test", "produced_by": "Example Vendor", "relation": "independent", "how": "system-export",
                       "collected_at": "2026-12-01T00:00:00Z", "collected_clock": "analyst", "data_produced": "2026-12-01T00:00:00Z", "title": "https://vendor.example.test/a"}}}))

    def inputs(self, **vuln):
        return dict(ACCOUNT, **{self.vuln: dict({"params": {"package": {"value": "exampled", "from": "CL-04"}}}, **vuln),
                                self.port: {"params": {"zone": {"value": "the internet", "from": "CL-05"}}}})

    LOOKUP = {"source": "CS-01", "by": "identity.release", "rows": {"9.3": "2.4.57-11", "9.4": "2.4.62-1"}}

    def facts(self, release="9.3", boundaries="verified"):
        """The identity table of a received probe, as facts.py leaves it."""
        bundle = "b-" + "1" * 12
        self.package(state="received", returned=bundle)
        folder = core.make_dir(os.path.join(self.dir, "20_facts", bundle))
        row = dict.fromkeys(facts.columns("identity")[n][0] for n in range(len(facts.columns("identity"))))
        row.update(id="identity-1", os_id="example", release=release, boundaries=boundaries)
        digest = core.write_file(os.path.join(folder, "identity.tsv"), core.tsv(list(row), [row]))
        core.write_file(os.path.join(folder, "facts.sha256"), "%s  identity.tsv\n" % digest)

    def test_frozen_without_a_source(self):
        """The item is frozen as it is and named on the sheet; the rule stands, only the document is missing."""
        self.start()
        self.plan("draft", "--inputs", stdin=self.inputs())
        printed = self.plan("freeze")
        self.assertRegex(printed, r"No source is registered yet .*%s" % self.vuln)
        self.plan("freeze", "--block", stdin=block_of(self.sheet(printed)))
        c = self.row(self.vuln)["elements"][0]["conditions"][0]
        self.assertEqual((c["field"], c["operator"], c["value"], c["unsourced"]), ("packages.version", ">=", None, True))

    def test_threshold_must_stand_in_its_source(self):
        self.start()
        self.assertIn("registered source", self.plan("draft", "--inputs", stdin=self.inputs(threshold=self.LOOKUP), want=1))
        self.source()
        for bad in ({"source": "CS-01", "value": "2.4.99-1"}, {"source": "CS-01", "by": "identity.release", "rows": {"9.5": "2.4.57-11"}},
                    {"source": "CS-01", "by": "processes.program", "rows": {"9.3": "2.4.57-11"}}, {"source": "CS-01"}):
            self.plan("draft", "--inputs", stdin=self.inputs(threshold=bad), want=1)
        self.plan("draft", "--inputs", stdin=self.inputs(threshold=self.LOOKUP))
        with open(os.path.join(self.dir, "01_plan", "CS-01.data"), "a", encoding="utf-8") as fh:
            fh.write("9.5\n")
        self.assertIn("no longer the registered file", self.plan("draft", want=1))

    def test_resolve_fills_lookups_and_nothing_else(self):
        """F1: the row of the probed release, the source line used, a version marked resolved-from; no other row changes."""
        self.start()
        self.source()
        before = self.freeze(self.inputs(threshold=self.LOOKUP))
        self.assertIn("no bundle was received", self.plan("resolve", want=1))
        self.facts()
        self.assertIn("CS-01 line 1 for 9.3", self.plan("resolve"))
        after, state = self.in_force(), self.load()["plan"]
        c = next(r for r in after["rows"] if r["id"] == self.vuln)["elements"][0]["conditions"][0]
        self.assertEqual((c["value"], c["source"], c["resolved"]["source_line"], c["resolved"]["cite"]),
                         ("2.4.57-11", "CS-01", 1, "b-%s identity-1" % ("1" * 12)))
        old, new = ({v["id"]: v for v in p["versions"]} for p in (before, after))
        self.assertEqual({i for i in new if new[i]["version"] != old[i]["version"]}, {self.vuln})
        self.assertEqual(new[self.vuln]["resolved_from"], old[self.vuln]["version"])
        self.assertEqual((state["state"], state["f0_hash"], state["f1_hash"]), ("F1", before["hash"], after["hash"]))
        self.assertEqual(plan.read_plan(self.ws(), before["hash"])["hash"], before["hash"])

    def test_resolve_with_no_row_for_the_release(self):
        self.start()
        self.source()
        before = self.freeze(self.inputs(threshold=self.LOOKUP))
        self.facts("8.10")
        out = self.plan("resolve")
        self.assertIn("no row for identity.release 8.10", out)
        self.assertEqual(self.load()["plan"]["f1_hash"], before["hash"])

    def test_a_release_read_from_unproven_output_chooses_no_threshold(self):
        self.start()
        self.source()
        self.freeze(self.inputs(threshold=self.LOOKUP))
        self.facts(boundaries="unverified")
        self.assertIn("(not collected)", self.plan("resolve"))

    def test_a_control_is_of_the_kind_its_claim_gives(self):
        """not-reachable is an exposure item whose design asks for an outside test."""
        self.start()
        good = {"control": self.port, "claim": "not-reachable", "defeats": "a rule change at the perimeter", "end": "2099-12-31"}
        for change, why in (({"claim": "setting"}, "kind misconfiguration"), ({"control": "T-024"}, "kind exposure"), ({"control": "T-009"}, "fix item"),
                            ({"claim": "trusted"}, "claims one of"), ({"end": "soon"}, "is a day"), ({"defeats": ""}, "is empty")):
            self.assertIn(why, self.plan("draft", "--inputs", stdin=self.inputs(link=dict(good, **change)), want=1))
        self.plan("draft", "--inputs", stdin=self.inputs(link=dict(good, end="2020-01-01")))
        self.assertIn("end date of its control has passed", self.plan("freeze", want=1))
        self.freeze(self.inputs(link=good))
        self.assertEqual(self.row(self.vuln)["link"], good)
        self.assertEqual([e["claim"] for e in self.row(self.port)["elements"] if e["on_host"] == "no"], ["behaviour", "state"])

    def test_a_source_registered_after_the_evidence_needs_c14(self):
        """A document chosen late can be chosen to fit the build that was found: consent C14, both rows on the sheet."""
        self.start()
        before = self.freeze(self.inputs())
        self.steps = [record("q-rpm", "pkg-rpm", "B-60")]
        self.source()
        path = self.amend({"set": {self.vuln: {"threshold": self.LOOKUP, "reason": "the advisory came late"}}})
        block = block_of(path)
        self.assertRegex(block, r"\AAMEND [0-9a-f]{64}\nsheet \d+\nby ")
        self.assertEqual(self.asked(), ["C14"])
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        for part in ("label add-source", "until now:", "from now on:", "b-1:q-rpm", "C14 - the criterion changes"):
            self.assertIn(part, text)
        self.plan("amend", "--block", stdin=block)
        now = self.in_force()
        self.assertEqual(now["amendment"]["base"], before["hash"])
        self.assertTrue(now["amendment"]["c14"])
        consent = self.load()["consents"][-1]
        self.assertEqual((consent["id"], consent["fields"]["items"]), ("C14", [self.vuln]))
        old, new = ({v["id"]: v["version"] for v in p["versions"]} for p in (before, now))
        self.assertEqual({i for i in new if new[i] != old[i]}, {self.vuln})


class Amend(PlanCase):
    def setUp(self):
        super().setUp()
        self.start()
        self.before = self.freeze()

    def test_withdrawing_an_item(self):
        """AC-V23: an AMEND that withdraws an item, offered as its first line alone, is refused; the item stays listed as withdrawn."""
        block = block_of(self.amend({"withdraw": {"T-003": "the trust never existed on this host"}}))
        self.assertRegex(block, r"\AAMEND [0-9a-f]{64}\nsheet \d+\nby ")
        self.assertEqual(self.asked(), ["SHEET"])
        self.plan("amend", "--block", stdin=block.split("\n")[0] + "\n", want=1)
        self.assertEqual(self.in_force()["hash"], self.before["hash"])
        self.plan("amend", "--block", stdin=block)
        self.assertEqual(self.row("T-003")["withdrawn"], {"reason": "the trust never existed on this host"})
        self.assertEqual(self.load()["plan"]["f0_hash"], self.in_force()["hash"])
        self.assertEqual([h["kind"] for h in self.load()["plan"]["history"]], ["freeze", "amend"])
        self.assertIn("no item H-01", self.plan("amend", "--changes", stdin={"withdraw": {"H-01": "x"}}, want=1))

    def test_c14_only_with_evidence_and_a_changed_criterion(self):
        """AC-V23: a criterion changed while evidence is present needs C14, whatever label the change is given."""
        change = {"set": {"T-002": {"params": {"account": {"value": "root", "said_by": "Anan Example"}}, "label": "correct-source", "reason": "wrong account"}}}
        self.amend(change)
        self.assertEqual(self.asked(), ["SHEET"])
        self.steps = [record("pre-keys-stat", "fs-stat", "B-41", set="t-homes-auth")]
        self.amend(change)
        self.assertEqual(self.asked(), ["C14"])
        # a skipped step is no evidence
        self.steps = [record("pre-keys-stat", "fs-stat", "B-41", "skipped (load)", set="t-homes-auth")]
        self.amend(change)
        self.assertEqual(self.asked(), ["SHEET"])
        # neither is a change of what the item waits for a change of its criterion
        self.steps = [record("pre-keys-stat", "fs-stat", "B-41", set="t-homes-auth")]
        path = self.amend({"set": {"T-002": {"depends_on": ["T-024"], "reason": "x"}}})
        self.assertEqual(self.asked(), ["SHEET"])

    def test_evidence_that_arrives_after_the_sheet(self):
        """The sheet asked for no C14; then a bundle came in. The block no longer fits what it would do."""
        block = block_of(self.amend({"set": {"T-002": {"params": {"account": {"value": "root", "said_by": "Anan Example"}}, "reason": "x"}}}))
        self.steps = [record("pre-keys-stat", "fs-stat", "B-41", set="t-homes-auth")]
        self.assertIn("changed after the sheet", self.plan("amend", "--block", stdin=block, want=1))

    def test_an_item_born_from_an_anomaly(self):
        """It gets its criterion when it is created, the next free id, and the mark of a way in by its kind."""
        born = {"form": "fix", "kind": "persistence", "artefact": {"kind": "unit", "id": "x.service"}, "statement": "x.service is gone.",
                "anomaly": "AN-004", "reason": "changed in the window"}
        self.plan("amend", "--block", stdin=block_of(self.amend({"add": [born]})))
        row = self.row("T-054")
        self.assertEqual((row["origin"], row["design"], row["access_path"], row["anomaly"]), ("anomaly", "persist-unit/1", True, "AN-004"))
        self.assertEqual({v["id"] for v in self.in_force()["versions"]} - {v["id"] for v in self.before["versions"]}, {"T-054"})
        for bad in (dict(born, form="sweep"), dict(born, artefact={"kind": "unit", "id": ""}), dict(born, statement="")):
            self.plan("amend", "--changes", stdin={"add": [bad]}, want=1)

    def test_malware_needs_an_artefact(self):
        """A malware fix item that names no artefact is refused."""
        self.plan("amend", "--changes", stdin={"add": [{"form": "fix", "kind": "malware", "artefact": {"kind": "file", "id": " "},
                                                       "statement": "No malware remains.", "anomaly": "AN-001", "reason": "x"}]}, want=1)

    def test_a_brief_imported_again(self):
        """The item diff is shown; an item the brief no longer holds stays listed as withdrawn; a changed window touches the rows that use it."""
        def change(d):
            with_window(d)
            d["windows"][0]["from"] = "2026-10-20"
            d["claims"] = [c for c in d["claims"] if c["id"] != "CL-03"]
            d["items"] = [i for i in d["items"] if i["id"] != "T-004"]
            d["revision"] = 2
            d["approvals"][-1].update(revision=2, count=len(d["items"]), items_sha256=brief_in.items_hash(d["items"]),
                                      entries_sha256=brief_in.entries_hash(d))
        ws = self.ws()
        prepared = {"brief": None}
        with open(os.path.join(write_brief(os.path.join(self.tmp, "brief-1"), change), "brief.json"), "rb") as fh:
            data = fh.read()
        prepared["brief"] = json.loads(data.decode("utf-8"))
        folder = core.make_dir(ws.at("00_brief", "r2"))
        core.write_file(os.path.join(folder, "brief.json"), data)
        ws.audit["briefs"].append(dict(ws.audit["briefs"][-1], revision=2, folder="00_brief/r2", sha256=core.sha256_bytes(data)))
        ws.save()
        path = self.amend({})
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("revision 1 becomes 2", text)
        self.assertIn("T-004 is withdrawn", text)
        self.plan("amend", "--block", stdin=block_of(path))
        self.assertEqual(self.row("T-004")["withdrawn"]["reason"], "no longer an item of brief revision 2")
        old, new = ({v["id"]: v["version"] for v in p["versions"]} for p in (self.before, self.in_force()))
        changed = {i for i in new if new[i] != old[i]}
        self.assertIn("T-009", changed)                       # a sweep: created or changed in the window
        self.assertFalse({"T-001", "T-003", "T-024", "H-01"} & changed)

    def test_nothing_changes(self):
        self.assertIn("nothing changes", self.plan("amend", want=1))
        self.assertIn("a label is one of", self.plan("amend", "--changes", stdin={"set": {"T-002": {"label": "fine", "reason": "x"}}}, want=1))


class Coverage(PlanCase):
    def setUp(self):
        super().setUp()
        self.start()
        self.freeze()

    def rows(self, *steps):
        self.steps = list(steps)
        ws = self.ws()
        return {r["row"]: r for r in plan.coverage(ws)}

    def word(self, row):
        return row["status"] + (" (%s)" % row["why"] if row["why"] else ""), row["pending"]

    def test_why_a_row_is_not_collected(self):
        """AC-S47: a skip is named by its reason alone; load, budget, over-max-log-kib, heavy-not-opted-in, not-packaged."""
        rows = self.rows(record("q-pw", "pw-age", "B-39", "skipped (load)"), record("p-dmesg", "dmesg", "B-24", "skipped (budget)"),
                         record("keep-logs", "z-log", "B-65", "skipped (budget)", "over-max-log-kib left=300000", set="l-keep"),
                         record("p-delexe", "px-hash", "B-15", "failed", set="x-deleted-exe"),
                         record("p-logins", "cp-log", "B-11", "not-run", bundle="", set="l-logins"))
        for row, want in (("B-39", "load"), ("B-24", "budget"), ("B-65", "over-max-log-kib"), ("B-33", "heavy-not-opted-in"), ("B-16", "not-packaged"),
                          ("B-15", "failed"), ("B-11", "not-run")):
            self.assertEqual(self.word(rows[row]), ("not-collected (%s)" % want, True), row)

    def test_no_method_is_final(self):
        rows = self.rows(record("q-pw", "pw-age", "B-39", "skipped (no-tool)"), record("p-dmesg", "dmesg", "B-24", "denied"),
                         record("p-delexe", "px-hash", "B-15", "refused (chain)", set="x-deleted-exe"))
        self.assertEqual(self.word(rows["B-34"]), ("no-method (no-template)", False))
        self.assertEqual(self.word(rows["B-39"]), ("no-method (no-tool)", False))
        self.assertEqual(self.word(rows["B-24"]), ("no-method (denied)", False))
        self.assertEqual(self.word(rows["B-15"]), ("no-method (chain)", False))
        self.assertNotIn("unreadable", {r["status"] for r in rows.values()})

    def test_one_step_serves_several_categories(self):
        """The record names the first category; the links of the plan give the rest."""
        content = record("p-persist", "rd-persist", "B-46", set="p-all", cap=64)
        rows = self.rows(content)
        self.assertEqual({c for c in rows if c.startswith("B-") and rows[c]["status"] == "complete"}, {"B-44", "B-46", "B-51"})
        self.assertEqual(self.word(rows["B-47"]), ("partial (not-packaged)", True))
        rows = self.rows(content, record("p-persist-user", "rd-persist", "B-47", set="p-homes-units"), record("pre-units", "unit-states", "B-47"),
                         record("q-vendor", "fs-hash", "B-47", set="p-systemd-vendor"))
        self.assertEqual((self.word(rows["B-47"]), self.word(rows["B-53"])), (("complete", False), ("complete", False)))

    def test_a_source_that_does_not_exist_takes_nothing_away(self):
        """No nf_tables module, no firewall daemon: the rules that were read are the whole; with nothing read there is no method."""
        nft = record("q-nft", "nft-list", "B-27", "skipped (module-not-loaded)")
        ipt = [record("q-ipt%d" % f, "ipt-save", "B-27", fam=f, table="all") for f in (4, 6)]
        self.assertEqual(self.word(self.rows(nft, *ipt)["B-27"]), ("complete", False))
        self.assertEqual(self.word(self.rows(nft)["B-27"])[0].split()[0], "not-collected")
        self.assertEqual(self.word(self.rows(record("q-fwd", "fwd-zones", "B-30", "skipped (daemon-not-running)"))["B-30"]),
                         ("no-method (daemon-not-running)", False))
        no_tool = record("q-nft", "nft-list", "B-27", "skipped (no-tool)")
        self.assertEqual(self.word(self.rows(no_tool, *ipt)["B-27"]), ("partial (no-tool)", False))

    def test_partial(self):
        trunc = record("p-dmesg", "dmesg", "B-24", "truncated")
        self.assertEqual(self.word(self.rows(trunc)["B-24"]), ("partial (truncated)", False))
        self.assertEqual(self.word(self.rows(record("p-dmesg", "dmesg", "B-24", "timeout"))["B-24"]), ("partial (timeout)", True))
        self.assertEqual(self.word(self.rows(record("p-dmesg", "dmesg", "B-24", note="errors=2"))["B-24"]), ("partial (errors)", False))
        self.assertEqual(self.word(self.rows(trunc, record("g1", "dmesg", "B-24"))["B-24"]), ("complete", False))
        self.assertEqual(self.word(self.rows(record("p-dmesg", "dmesg", "B-24", "withheld"))["B-24"]), ("withheld", False))
        # a cross-check that is missing takes nothing away
        rows = self.rows(record("pre-socks", "ps-links", "B-07", view="sock"), record("pre-netstat-l", "netstat", "B-07", "skipped (no-tool)", view="listen"))
        self.assertEqual(self.word(rows["B-07"]), ("complete", False))

    def test_rows_of_items(self):
        """An item has the coverage of the categories its design reads, and of the steps composed for it."""
        rows = self.rows(record("q-pw", "pw-age", "B-39"), record("pre-who", "who", "B-10"), record("p-sessions", "fs-list", "B-10", set="k-sessions"),
                         record("pre-ps", "ps-short", "B-12"))
        self.assertEqual(self.word(rows["T-001"]), ("complete", False))
        self.assertEqual(self.word(rows["T-025"]), ("not applicable (decided-off-host)", False))
        self.assertEqual(rows["T-002"]["status"], "partial")
        self.assertIn("B-43 not-collected (not-packaged)", rows["T-002"]["why"])
        self.assertTrue(rows["T-002"]["pending"])

    def test_not_applicable(self):
        """A folder of an earlier visit before the second visit; a named file where no item names one."""
        rows = self.rows()
        self.assertEqual(self.word(rows["B-36"]), ("not applicable (no-earlier-visit)", False))
        self.assertEqual(rows["B-72"]["status"], "not-collected")

    def test_field_fix(self):
        """AC-S40 (coverage part): a template that field fix 1 added counts as a method, with the opt-in still to be asked."""
        folder = core.make_dir(os.path.join(self.dir, "kitfix", "1", "kit"))
        table = os.path.join(kit.KIT_DIR, "templates.tsv")
        with open(table, encoding="utf-8") as fh:
            lines = fh.read().rstrip("\n").split("\n")
        head = next(ln for ln in lines if not ln.startswith("#")).split("\t")
        row = dict(zip(head, next(ln for ln in lines if "\twho\t" in ln).split("\t")), id="x-caps", order="48", serves="34", heavy="yes")
        core.write_file(os.path.join(folder, "templates.tsv"), "\n".join(lines + ["\t".join(row[c] for c in head)]) + "\n")
        self.assertIn("no field fix 1", self.plan("coverage", "--kit-fix", "1", want=1))
        self.tamper(lambda d: d["fixes"].update({"1": {}}))
        ws = self.ws()
        by_row = {r["row"]: r for r in plan.coverage(ws, 1)}
        self.assertEqual(self.word(by_row["B-34"]), ("not-collected (heavy-not-opted-in)", True))
        self.assertEqual(self.word({r["row"]: r for r in plan.coverage(ws)}["B-34"]), ("no-method (no-template)", False))

    def test_written_and_printed(self):
        self.steps = [record("p-dmesg", "dmesg", "B-24", "skipped (load)")]
        out = self.plan("coverage")
        self.assertIn("B-24   pending  not-collected (load)   kernel messages", out)
        rows = core.read_tsv(os.path.join(self.dir, "40_verdicts", "coverage.tsv"))
        self.assertEqual(len(rows), 78 + len(self.in_force()["rows"]))
        self.assertEqual(tuple(rows[0]), plan.COVERAGE_COLUMNS)

    def test_no_plan_no_coverage(self):
        self.tamper(lambda d: d["plan"].update(f0_hash=None))
        self.assertIn("no plan is frozen", self.plan("coverage", want=1))


if __name__ == "__main__":
    unittest.main()
