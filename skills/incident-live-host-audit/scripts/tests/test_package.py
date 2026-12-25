"""package.py and lha/cards.py, by the command line of a sealed copy of the skill.

The kit of the source tree carries no release hash until a release. So each class
copies the skill once, writes the list of its kit, puts the hash where a release
puts it, and runs the scripts of that copy. Plan, intake, receive and facts are the
real ones; bundles come from make_bundles.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import make_bundles as mk                                                    # noqa: E402
from helpers_audit import ROOT, Case, block_of, core, write_brief            # noqa: E402
import package                                                               # noqa: E402
from lha import cards, catalogue, grammar, kit                               # noqa: E402
from test_plan import ACCOUNT, with_window                                   # noqa: E402

RUNNER = b"#!/bin/bash\n# stand-in of the tests: it holds no collector\nexit 1\n"


def seal(root, runner=True):
    """Write the kit list and the release hash of a copied skill; returns the kit hash."""
    folder, code = os.path.join(root, "assets", "kit", "linux"), os.path.join(root, "scripts", "lha", "kit.py")
    if os.path.exists(os.path.join(folder, "SHA256SUMS")):
        os.unlink(os.path.join(folder, "SHA256SUMS"))
    k = kit.load(folder)
    with open(os.path.join(folder, "SHA256SUMS"), "wb") as fh:
        fh.write(k.sums())
    digest = kit.load(folder).hash
    with open(code, encoding="utf-8") as fh:
        text = fh.read()
    text, n = re.subn(r'(?m)^RELEASE_KIT_SHA256 = "[0-9a-f]*"', 'RELEASE_KIT_SHA256 = "%s"' % digest, text)
    assert n == 1
    with open(code, "w", encoding="utf-8") as fh:
        fh.write(text)
    return digest


class Sealed(Case):
    lang = "en"

    @classmethod
    def setUpClass(cls):
        cls.base = os.path.realpath(tempfile.mkdtemp(prefix="lha-skill-"))
        cls.skill = os.path.join(cls.base, "skill")
        shutil.copytree(ROOT, cls.skill, ignore=shutil.ignore_patterns("tests", "__pycache__", "references"))
        cls.kit_dir = os.path.join(cls.skill, "assets", "kit", "linux")
        cls.kit_hash = seal(cls.skill)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, ignore_errors=True)

    def run_script(self, name, *args, stdin="", want=0):
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(self.skill, "scripts", name)] + list(args), input=stdin.encode("utf-8"),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.tmp, env=self.env)
        out = p.stdout.decode("utf-8") + p.stderr.decode("utf-8")
        if want is not None:
            self.assertEqual(p.returncode, want, "%s %r\n%s" % (name, args, out))
        return out

    def ready(self, freeze=True, **answers):
        """An audit with a brief, every answer and a frozen plan."""
        self.init("--brief", write_brief(os.path.join(self.tmp, "brief-0"), with_window), lang=self.lang)
        self.fill(**dict({"expect_hostname": mk.HOST}, **answers))
        if freeze:
            self.run_script("plan.py", "draft", "--workspace", self.dir, "--inputs", stdin=json.dumps(ACCOUNT))
            sheet = self.sheet(self.run_script("plan.py", "freeze", "--workspace", self.dir))
            self.run_script("plan.py", "freeze", "--workspace", self.dir, "--block", stdin=block_of(sheet))

    def answer(self, key, value):
        self.tamper(lambda d: d["answers"].setdefault(key, []).append({"value": value, "by": "Dara Example", "at": core.now(), "level": "reported"}), "intake.json")

    def plan(self, kind="probe", *args, want=0):
        return self.run_script("package.py", "plan", "--workspace", self.dir, kind, *args, want=want)

    def refused(self, text, kind="probe", *args):
        out = self.plan(kind, *args, want=1)
        self.assertIn(text, out)
        self.assertEqual(out.count("\n"), 1, out)
        return out

    def build(self, printed, want=0, block=None):
        sheet = self.sheet(printed)
        ident = re.search(r"build-(p-[0-9a-f]{16})", sheet).group(1)
        out = self.run_script("package.py", "build", "--workspace", self.dir, ident, stdin=block_of(sheet) if block is None else block, want=want)
        return ident if want == 0 else out

    def read(self, ident, *name):
        with open(os.path.join(self.dir, "02_packages", ident, *name), encoding="utf-8") as fh:
            return fh.read()

    def ticket(self, ident):
        return grammar.parse_ticket(self.read(ident, "package", "ticket").encode())

    def bundle_back(self, ident, close=True, **run):
        """The package runs, comes back, is received and its visit is closed."""
        p = self.load()["packages"][ident]
        folder = os.path.join(self.dir, "02_packages", ident, "package")
        k = kit.load(os.path.join(folder, "kit"))
        t = self.ticket(ident)
        with open(os.path.join(folder, "spec"), "rb") as fh:
            p.update(_kit=k, _ticket=t, _spec=grammar.parse_spec(fh.read(), k, t), _runner=hashlib.sha256(k.data[kit.RUNNER_FILE]).hexdigest() if kit.RUNNER_FILE in k.data else "-")
        r = mk.Run(p, start=5, **run)
        r.keys["plan"] = t["plan"]
        r.gates["clock"] = "bracket=inside host=%s uptime=86400" % r.host_start
        path = os.path.join(self.tmp, "in-%d.tar.gz" % len(os.listdir(self.tmp)))
        with open(path, "wb") as fh:
            fh.write(mk.archive(p["bundle_name"], r.tree()))
        self.run_script("receive.py", "ingest", "--workspace", self.dir, path)
        if close:
            self.audit("close-visit", "--package", ident, "--moved-off", "yes", "--kit-removed", "yes", "--account-rotated", "yes", "--by", "Dara Example")
            self.answer("host-changes:" + self.load()["packages"][ident]["returned"]["bundle"], "no")
            self.answer("baseline-kind", "quick")


class Plan(Sealed):
    def test_no_plan_is_refused(self):
        """AC-S09: a package.py call with no frozen plan is refused."""
        self.ready(freeze=False)
        self.refused("no plan is frozen")

    def test_state_refusals(self):
        """AC-S16 and the refusals about the state of the audit; each is one line."""
        self.ready()
        self.tamper(lambda d: d["people"].pop("ir-contact"))
        self.refused("incident-response contact is missing")
        self.tamper(lambda d: d["people"].update({"ir-contact": {"name": "Ekkachai Example"}}))
        self.answer("authorisation-end", "2020-01-01T00:00:00Z")
        self.refused("(C1) ended")
        self.answer("authorisation-end", (core.utcnow() + package.datetime.timedelta(hours=10)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.refused("after the end of the owner's authorisation")
        self.plan("probe", "--hours", "5")
        self.answer("authorisation-end", "2099-12-31T23:59:59Z")
        self.audit("stop", "--cause", "live-attack", "--what", "somebody is on the host", "--by", "Dara Example")
        self.refused("stop record S-1 is open")
        self.audit("stop", "--close", "S-1", "--reason", "not-adversary-activity", "--why", "the administrator", "--decided-by", "Anan Example", "--by", "Dara Example")
        self.refused("no spec was composed", "gap")
        self.package(state="built")
        self.refused("has not come back")
        self.package(state="not-returned", returned={"reason": "never-started"})
        self.refused("is not closed")

    def test_ceiling_of_packages(self):
        self.ready()
        for n in range(6):
            ident = self.package("p-%016d" % n, state="not-returned", returned={"reason": "never-started"})
            self.tamper(lambda d: d["visits"].append({"package": ident, "closing": {"moved_off": {}}, "closed_at": "x"}))
        self.refused("C11")

    def test_what_the_owner_does_not_know(self):
        """An answer "unknown" stands on the sheet as unknown, although the ticket declares the stricter "no"."""
        self.ready(declared_exec_audit="unknown", declared_audit_halt="unknown")
        out = self.plan()
        self.assertNotIn("The owner says this host does not audit", out)
        self.assertIn("not known whether this host writes an audit record", out)
        self.assertIn("not known whether this host stops", out)

    def test_channels(self):
        """AC-S19: an unencrypted channel gets a C16 line for its direction; a sheet from before has none, so it builds nothing."""
        self.ready()
        before = self.plan()
        self.assertNotIn("\nC16 ", before)
        self.answer("channel-back", "file-share")
        self.refused("channel-back-encrypts")
        self.answer("channel-back-encrypts", "no")
        self.assertIn("consent C16 is needed now", self.build(before, want=1))
        out = self.plan()
        self.assertIn("\nC16  The bundle", out)
        self.assertIn("travels back over file-share", out)
        self.assertNotIn("travels in over", out)
        card = self.read(self.build(out), "card.en.md")
        self.assertIn("in by ssh-copy", card)
        self.assertIn("back by file-share", card)

    def test_load_keys(self):
        """AC-S45: ranges and relations are refused, defaults and the four sentences are printed."""
        self.ready()
        out = self.plan()
        self.assertIn("max-load-pct=80, min-mem-avail-pct=10, max-load-wait=120", out)
        self.assertIn("stop floor: none — the run starts whatever the load", out)
        for key, bad, good in (("max-load-pct", 1001, 500), ("max-load-wait", 301, 0), ("min-mem-avail-pct", 51, 0), ("stop-load-pct", 400, 900)):
            self.answer(key, bad)
            self.plan(want=1)
            self.answer(key, good)
        out = self.plan()
        for text in ("max-load-pct=500 (default 80)", "at this value the load half holds a step only on an overloaded host", "memory half: off", "stop-load-pct=900"):
            self.assertIn(text, out)

    def test_options(self):
        self.ready()
        self.refused("no step nothing", "probe", "--withhold", "nothing")
        self.refused("cannot go with --retrieve stream", "probe", "--withhold", "p-hist-admin", "--retrieve", "stream")
        self.refused("--hours is", "probe", "--hours", "999")
        ident = self.build(self.plan("probe", "--withhold", "p-hist-admin", "--retrieve", "admin"))
        self.assertEqual(self.ticket(ident)["withhold"], ["p-hist-admin"])
        self.assertIn("Withheld steps: p-hist-admin", self.read(ident, "card.en.md").replace("\n   ", " "))

    def test_values_that_need_c8(self):
        """The incident's values travel only with C8, made coarse; without it the ticket holds the defaults."""
        self.ready()
        out = self.plan()
        self.assertNotIn("\nC8 ", out)
        self.assertIn("no value outside the shipped sets", out)
        self.answer("probe-c8", "yes")
        self.answer("probe-c10", "yes")
        out = self.plan()
        self.assertIn('"2026-10-01T00:00:00Z"  incident', out)
        t = self.ticket(self.build(out))
        self.assertEqual(t["preserve-since"], "2026-10-01T00:00:00Z")
        self.assertTrue({"C8", "C10:p-delcopy"} <= set(t["grant"]))

    def test_long_value_cannot_imitate_a_line(self):
        value = "x" * 130 + "\nC1 00000000\u202e"
        self.assertNotIn("\n", cards.quoted(value))
        self.assertRegex(cards.quoted(value), r'^"x{120}" <cut> [0-9a-f]{8}$')


class Kit(Sealed):
    def test_changed_kit(self):
        """AC-S01: a kit file that differs refuses plan and build, by its name, with and without a trial."""
        self.ready()
        printed = self.plan()
        path = os.path.join(self.kit_dir, "never-run.tsv")
        with open(path, "rb") as fh:
            released = fh.read()
        with open(path, "wb") as fh:
            fh.write(released[:-2] + b"X\n")
        try:
            self.assertIn("never-run.tsv", self.refused("differs from the release"))
            self.assertIn("never-run.tsv", self.build(printed, want=1))
            self.tamper(lambda d: d.update(trial={"group": "g", "declared_by": "x", "confirmed": None}))
            self.refused("differs from the release")
            self.assertEqual(self.load()["packages"], {})
        finally:
            with open(path, "wb") as fh:
                fh.write(released)

    def test_lint_runs_inside(self):
        """AC-S03: a kit that fails a rule of the linter is not packaged."""
        self.ready()
        path = os.path.join(self.kit_dir, "templates.tsv")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text.replace("-e -o pid,ppid,uid,gid,stat,lstart,comm", "-e -o pid,ppid,user,gid,stat,lstart,comm"))
            seal(self.skill)
            self.refused("lint_kit.py")
        finally:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            seal(self.skill)

    def test_no_option_selects_a_kit(self):
        """--kit-fix names a numbered fix of this audit, which stands on its own approved diff; no path of a kit is taken."""
        out = self.run_script("package.py", "plan", "--help")
        self.assertEqual(sorted(set(re.findall(r"--[a-z-]+", out))), ["--help", "--hours", "--kit-fix", "--pack-later", "--retrieve", "--withhold", "--workspace"])

    def test_the_source_tree_without_a_release_hash(self):
        """The kit of the source tree is refused as long as no release recorded its hash."""
        if kit.RELEASE_KIT_SHA256:
            self.skipTest("a release hash is recorded")
        with self.assertRaises(core.Refused):
            package.refuse_kit(kit.load())


class Block(Sealed):
    def test_sheet_and_block(self):
        """AC-S12: serial and file name first, one use, no replay."""
        self.ready()
        first = self.plan()
        path = self.sheet(first)
        old = block_of(path)
        self.assertTrue(first.rstrip().endswith(path))
        with open(path, encoding="utf-8") as fh:
            self.assertIn(os.path.basename(path), fh.readline())
        self.assertIn("no answer was given", self.build(first, want=1, block=""))
        self.assertIn("the first line", self.build(first, want=1, block="ok, do everything\n"))
        second = self.plan()
        new = block_of(self.sheet(second))
        self.assertNotEqual(old.split("\n")[1], new.split("\n")[1])
        out = self.build(second, want=1, block=old)
        self.assertIn("for another sheet", out)
        ident = self.build(second)
        self.assertIn("built already", self.build(second, want=1, block=new))
        a = self.load()
        self.assertEqual([c["id"] for c in a["consents"]], ["C1", "C2", "C3", "C4", "C12", "C5", "C7"])
        self.assertEqual(next(c for c in a["consents"] if c["id"] == "C12")["fields"]["mode"], "masked")
        self.assertEqual((a["packages"][ident]["state"], len(a["packages"][ident]["nonce"])), ("built", 32))

    def test_a_change_after_the_sheet(self):
        """What the person read is what is built: a changed answer asks for a new sheet, and the key is named."""
        self.ready()
        printed = self.plan()
        self.answer("gap-days", 14)
        self.assertIn("plan the package again", self.build(printed, want=1))
        self.assertEqual(self.load()["packages"], {})

    def test_unknown_package(self):
        self.ready()
        for ident in ("p-" + "0" * 16, "../x"):
            self.run_script("package.py", "build", "--workspace", self.dir, ident, stdin="x", want=1)


class Package(Sealed):
    def setUp(self):
        super().setUp()
        self.ready()
        self.ident = self.build(self.plan())
        self.home = os.path.join(self.dir, "02_packages", self.ident)

    def test_what_goes_to_the_host(self):
        have = kit.read_dir(os.path.join(self.home, "package"))
        self.assertEqual({n[4:]: d for n, d in have.items() if n.startswith("kit/")}, kit.read_dir(self.kit_dir))
        self.assertEqual({n for n in have if not n.startswith("kit/")}, {"ticket", "spec", "SHA256SUMS"})
        t, p = self.ticket(self.ident), self.load()["packages"][self.ident]
        self.assertEqual((t["kit"], t["nonce"], t["grant"], t["max-starts"] <= 300), (self.kit_hash, p["nonce"], ["C5", "C7"], True))
        self.assertEqual(p["package_sha256"], hashlib.sha256(have["SHA256SUMS"]).hexdigest())
        self.assertEqual(core.parse_time(t["not-after"]) - core.parse_time(t["built"]), package.datetime.timedelta(hours=72))

    def card_commands(self):
        front = self.read(self.ident, "card.en.md").split("```text\n")[1]
        return [ln.strip() for ln in front.split("\n") if "sha256sum" in ln and "sudo" not in ln and ln.startswith("     ")][:3]

    @unittest.skipUnless(shutil.which("sha256sum"), "no sha256sum here")
    def test_check_lines_of_the_card(self):
        """AC-S02: the card's own lines, on the package as built and with one kit file replaced in transit."""
        lines, target = self.card_commands(), os.path.join(self.home, "package")
        self.assertEqual(len(lines), 3)

        def run():
            return [subprocess.run(["/bin/sh", "-c", c], cwd=target, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode().splitlines() for c in lines]
        root, first, second = run()
        self.assertEqual(root[0].split()[0], self.load()["packages"][self.ident]["package_sha256"])
        card = " ".join(self.read(self.ident, "card.en.md").split())
        self.assertIn("exactly %d lines, the third exactly %d lines" % (len(first), len(second)), card)
        self.assertTrue(all(ln.endswith(cards.TOOL_WORD) for ln in first + second))
        with open(os.path.join(target, "kit", "sets.tsv"), "ab") as fh:
            fh.write(b"x")
        _root, first, second = run()
        self.assertFalse(all(ln.endswith(cards.TOOL_WORD) for ln in second))

    def test_card(self):
        card, name = self.read(self.ident, "card.en.md"), self.load()["packages"][self.ident]["bundle_name"]
        for text in ("(DRAFT)", "Anan Example", "This card did not come with the package", "unset HISTFILE", "/root/lha/out-s0/%s.tar.gz" % name, name[1:],
                     "/usr/bin/sudo /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C TZ=UTC0 HOME=/ /bin/bash /root/lha/s0/kit/lha-collect.sh --out /root/lha/out-s0\n",
                     "WAIT load", "FAILED: host-busy", "FAILED: workdir noexec", "Do not press it only because the host is busy"):
            self.assertIn(text, card)
        for row in cards.screen().values():
            if row["kind"] == "gate":
                self.assertIn(row["start"], card)
        self.assertNotRegex(card, r"T-\d{3}|svc-deploy")                # no item and no indicator

    def test_declaration_and_hand_typed(self):
        text = self.read(self.ident, "declaration.en.md")
        self.assertIn("This sheet is not an authorisation", text)
        self.assertIn("published hash: `%s`" % cards.groups(self.kit_hash), text)
        for name, data in kit.read_dir(os.path.join(self.home, "package")).items():
            if name != "SHA256SUMS":
                self.assertIn("`%s` | `%s`" % (name, cards.groups(hashlib.sha256(data).hexdigest())), text)
        self.assertIn("11. everything only a memory image holds", text)
        self.assertIn(self.load()["packages"][self.ident]["bundle_name"], self.read(self.ident, "hand-typed.en.md"))

    def test_preview(self):
        """Every step of the run stands in the preview, fenced, with no placeholder that the spec decides."""
        out = self.run_script("package.py", "preview", "--workspace", self.dir, self.ident)
        k = kit.load(self.kit_dir)
        for s in k.order(k.shipped("probe"), "probe"):
            self.assertIn("| %s " % s.id, out)
        self.assertNotRegex(out, r"\{\w+\}")
        self.assertIn("UNTRUSTED TEXT", out)

    def test_log_holds_no_value(self):
        with open(os.path.join(self.dir, "actions.log"), encoding="utf-8") as fh:
            log = fh.read()
        self.assertIn("package.py build %s rc=0" % self.ident, log)
        self.assertNotIn(self.load()["packages"][self.ident]["nonce"][:8], log)


class Later(Sealed):
    """A package after a probe: the qualifying probe, the values the probe gave, a composed spec."""

    def probe(self, **run):
        self.ready()
        ident = self.build(self.plan())
        self.bundle_back(ident, **run)
        return ident

    def composed(self, *steps, stage="s2-1"):
        k = kit.load(self.kit_dir)
        return grammar.render_spec(stage, list(steps) or [grammar.Step("g1-who", "who", "B-10", "none", {})], k, mode="gap"), k

    def gap(self, spec, k, **more):
        before, kit.RELEASE_KIT_SHA256 = kit.RELEASE_KIT_SHA256, self.kit_hash
        ws = core.Workspace(self.dir)
        try:
            return package.plan(ws, "gap", release=k, spec_data=spec, **more)
        finally:
            ws.close()
            kit.RELEASE_KIT_SHA256 = before

    def test_gap_after_a_probe(self):
        """AC-S07 (d), AC-S27 (e): a probe with skipped steps qualifies; the C7 line names it and the sheet still says DRAFT."""
        ident = self.probe(status={"keep-logs": "skipped (load)", "p-fds": "skipped (budget)"})
        out = self.gap(*self.composed())
        p = self.load()["packages"][ident]["returned"]
        for text in (p["bundle"], p["manifest_sha256"], "skipped (budget) 1", "DRAFT", "/root/lha/out-s2-1"):
            self.assertIn(text, out)
        plan = json.loads(self.read(re.search(r"BUILD (p-\w+)", out).group(1), "plan.json"))
        self.assertEqual((plan["ticket"]["expect-hostname"], plan["ticket"]["earlier"]), (mk.HOST, ["/root/lha/s0", "/root/lha/out-s0"]))
        self.assertTrue(plan["folders"]["later"])

    def test_place_of_the_output(self):
        """C5 shows what the last visit read; a halting action of the audit daemon on the same filesystem is a refusal no consent lifts."""
        for action, refused in (("SYSLOG", False), ("HALT", True)):
            with self.subTest(action=action):
                if refused:
                    self.tearDown()
                    self.setUp()
                self.ready()
                ident = self.build(self.plan())
                before = mk.Run.__init__

                def init(run, *a, **k):
                    before(run, *a, **k)
                    run.gates["audit"] = run.gates["audit"].replace("log-fs=other", "log-fs=same").replace("SYSLOG", action).replace("halt=no", "halt=no")
                    run.out["run-space0"] = (["/usr/bin/stat", "-f"], b"10485760 4096 2400000 5000000 xfs\n", [])
                mk.Run.__init__ = init
                try:
                    self.bundle_back(ident)
                finally:
                    mk.Run.__init__ = before
                spec, k = self.composed()
                if refused:
                    with self.assertRaisesRegex(core.Refused, "halts the host"):
                        self.gap(spec, k)
                else:
                    out = self.gap(spec, k)
                    self.assertIn("/ (xfs), free 40,960 MiB, 2,400,000 inodes free. It also holds: system files, the audit log", out)
                    self.assertIn("space_left=75", out)

    def test_failed_step(self):
        """AC-S28 (d), (g): a failed prelude step refuses by name; with the recorded answer the C7 line prints it."""
        self.probe(status={"pre-mods": "failed"})
        spec, k = self.composed()
        with self.assertRaisesRegex(core.Refused, "step pre-mods ended failed"):
            self.gap(spec, k)
        self.answer("step-state-of-host:pre-mods", "host")
        self.assertIn("pre-mods ended failed: accepted as a state of this host", self.gap(spec, k))

    def test_other_probes_do_not_count(self):
        """AC-S07 (a) to (c), (e), AC-S27: each missing test is named, and no row of a trial stands in for it."""
        ident = self.probe()
        spec, k = self.composed()
        path = os.path.join(self.dir, "10_bundles", self.load()["packages"][ident]["returned"]["bundle"], "intake.json")
        good = core.read_json(path)

        def record(change):
            r = json.loads(json.dumps(good))
            change(r)
            core.write_file(path, core.dump_json(r))
        os.makedirs(os.path.join(self.state, "incident-live-host-audit"), exist_ok=True)
        with open(os.path.join(self.state, "incident-live-host-audit", "tried-on.local.tsv"), "w") as fh:
            fh.write("kit_sha256\tos_release\tmanifest_sha256\taudit_id\tworkspace\tgroup\tdate\n%s\tcentos 9.4\t%s\ta-1\t/nowhere\tg\t2026-12-01\n" % (self.kit_hash, "0" * 64))
        for change, text in ((lambda r: r["qualifying"].update(host_class="rebuilt"), "same instance"), (lambda r: r["qualifying"].update(os_release="centos 9.3"), "OS release"),
                             (lambda r: r["qualifying"].update(reached_epilogue=False), "end of its run"),
                             (lambda r: (r.pop("qualifying"), r.update(incomplete=["interrupted-step"])), "incomplete")):
            record(change)
            with self.assertRaisesRegex(core.Refused, text):
                self.gap(spec, k)
        record(lambda r: None)
        self.assertNotIn("a-1", self.gap(spec, k))
        self.tamper(lambda d: d["packages"][ident].update(kit_sha256="0" * 64))
        with self.assertRaisesRegex(core.Refused, "another kit"):
            self.gap(spec, k)

    def test_heavy_step(self):
        """AC-S24 (a) to (c): refused without the opt-in for that id; with it built, slices covered, listed on the sheet."""
        self.probe()
        steps = [grammar.Step("g1-suid.%d" % n, "fs-walk", "B-33", "none", {"path": p, "sel": "suid"}) for n, p in ((1, "/usr/bin"), (2, "/usr/sbin"))]
        steps = [s for s in steps if s.params["path"]]
        k = kit.load(self.kit_dir)
        for s in steps:
            if k.literals(s):
                s.needs = "c8"
        spec, k = self.composed(*steps)
        with self.assertRaisesRegex(core.Refused, "no opt-in"):
            self.gap(spec, k)
        self.answer("heavy-steps:other", "yes")
        with self.assertRaisesRegex(core.Refused, "no opt-in"):
            self.gap(spec, k)
        self.answer("heavy-steps:g1-suid", "yes")
        out = self.gap(spec, k)
        self.assertIn('g1-suid.1: reads "/usr/bin"', out)
        self.assertIn("opted in by Dara Example", out)

    def test_a_gap_package_needs_a_composed_spec(self):
        self.probe()
        self.refused("no spec was composed", "gap")

    def test_quick(self):
        self.probe()
        if not any(n.startswith("quick") for n in os.listdir(os.path.join(self.kit_dir, "specs"))):
            return self.refused("no spec for a quick package", "quick")
        ident = self.build(self.plan("quick"))
        t = self.ticket(ident)
        self.assertLessEqual(t["max-starts"], 405)
        self.assertIn("WORKDIR-ABSENT", self.read(ident, "card.en.md"))


class Papers(Sealed):
    def test_catalogues(self):
        """AC-S13: both languages hold the same keys with the same values to fill in."""
        th, en = (catalogue.Catalogue(x).text for x in ("th", "en"))
        self.assertEqual(set(th), set(en))
        for key in th:
            self.assertEqual(set(re.findall(r"\{(\w+)\}", th[key])), set(re.findall(r"\{(\w+)\}", en[key])), key)

    def variants(self):
        """A planned and issued probe, then every form of the papers with the longest values the intake takes."""
        self.ready()
        ident = self.build(self.plan())
        p = json.loads(self.read(ident, "plan.json"))
        nonce = "0a1b2c3d" + "e" * 24
        p["issued"] = {"nonce": nonce, "bundle": "b0a1b2c3d-s0", "tag": "0a1b2c3d-s0", "built": "2026-12-01T00:00:00Z", "not_after": "2026-12-04T00:00:00Z",
                       "root": {"sha256": "a" * 64, "sha1": "b" * 40, "md5": "c" * 32}, "lists": {"package": 3, "kit": 8}, "taken_at": "2026-12-01T00:00:00Z",
                       "given": {c: "2026-11-01T00:00:00Z" for c in ("C1", "C2", "C3", "C4", "C12")}, "files": {"ticket": "d" * 64}}
        for lang in ("th", "en"):
            for retrieve in package.RETRIEVE:
                for privilege in ("sudo", "su"):
                    for later in (False, True):
                        if retrieve == "stream" and (privilege == "su" or later):
                            continue
                        q = json.loads(json.dumps(p))
                        q["options"].update(retrieve=retrieve, pack_later=later)
                        q["access"].update(privilege=privilege)
                        q["folders"]["later"] = later
                        yield lang, q

    def test_every_form_fits_the_sheet(self):
        """The longest form of each side stays inside the rows of one page; every step has its four labels."""
        most = {"front": 0, "back": 0}
        for lang, p in self.variants():
            say = catalogue.Catalogue(lang)
            q = json.loads(json.dumps(p))
            q["people"].update(owner="W" * 120, analyst="W" * 120, channel="W" * 300)
            q["access"]["kind"], q["options"]["withhold"] = "created-for-this-audit", ["p-hist-admin", "keep-derived"]
            for side, lines in (("front", cards.card_front(say, q)), ("back", cards.card_back(say, q))):
                most[side] = max(most[side], cards.printed_rows(lines))
                self.assertLessEqual(cards.printed_rows(lines), cards.ROWS, (lang, side, q["options"], q["access"]["privilege"]))
            text = cards.step_card(say, p).split(say("card.gate.title"))[0]
            self.assertEqual(text.count(say("card.see") + ":"), len(cards.step_numbers(p)))
            if p["access"]["privilege"] == "su":
                self.assertNotIn("sudo", text)
                self.assertIn("/bin/su\n", text)
            cards.declaration(say, p)
        self.assertGreater(min(most.values()), 40)


class Screen(unittest.TestCase):
    rows = cards.screen()

    def sample(self, form):
        words = {"n": "7", "n.nn": "0.42", "name": "web-03", "time": "2026-12-01T00:00:00Z", "octal": "700", "path": "/x", "type": "xfs", "value": "75", "list": "none",
                 "words": "pid1:systemd", "text": "core", "none|names": "none", "n|unknown": "0"}
        return re.sub(r"<([^>]*)>", lambda m: words.get(m.group(1), m.group(1).split("|")[0]), form)

    def test_reader_of_a_bundle_takes_every_gate_line(self):
        """The table and receive.py read one form of each gate line."""
        from lha import bundle
        for r in self.rows.values():
            if r["kind"] == "gate":
                self.assertEqual(len(bundle.parse_runinfo((self.sample(r["form"]) + "\n").encode())["gates"]), 1, r["form"])

    def test_runner_holds_every_line(self):
        """The fixed words of every form stand in the runner's text, byte for byte."""
        path = os.path.join(kit.KIT_DIR, kit.RUNNER_FILE)
        if not os.path.exists(path):
            self.skipTest("the runner is not in the kit yet")
        with open(path, encoding="ascii") as fh:
            text = fh.read()
        missing = sorted(r["start"] for r in self.rows.values() if r["start"] not in text and not re.search(r"fail [\"']" + re.escape(r["start"][8:]), text))
        self.assertEqual(missing, [])


class Tested(unittest.TestCase):
    def test_a_row_counts_for_one_kit_and_release(self):
        for r in package.tested_rows():                  # a row for another kit lifts nothing and would only look as if it did
            self.assertEqual((r["kit_sha256"], r["real_kernel"]), (kit.RELEASE_WIN_KIT_SHA256 if r["os_release"].startswith("windows-") else kit.RELEASE_KIT_SHA256, "yes"), r["os_release"])
        row = dict.fromkeys(package.TESTED_COLUMNS, "-")
        row.update(kit_sha256="a", os_release="ubuntu 24.04", real_kernel="yes")
        self.assertIs(package.counting_row([row], "a", "ubuntu 24.04"), row)
        for kit_hash, release, real in (("b", "ubuntu 24.04", "yes"), ("a", "ubuntu 24.10", "yes"), ("a", "", "yes"), ("a", "ubuntu 24.04", "no")):
            self.assertIsNone(package.counting_row([dict(row, real_kernel=real)], kit_hash, release))


if __name__ == "__main__":
    unittest.main()
