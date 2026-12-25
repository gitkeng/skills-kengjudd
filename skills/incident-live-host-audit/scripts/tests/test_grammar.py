#!/usr/bin/env python3
"""The grammar of ticket and spec, and spec.py check, against the corpus of the annex."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path[:0] = [SCRIPTS, HERE]

import corpus                               # noqa: E402
import spec as spec_script                  # noqa: E402
from lha import core, grammar, kit          # noqa: E402

KIT = kit.load()
CASES = {c.id: c for c in corpus.cases()}


def loaded(case):
    """What the loader says: the parsed pair, or the rule."""
    try:
        ticket = grammar.parse_ticket(case.ticket, corpus.WORK_DIR)
        return ticket, grammar.parse_spec(case.spec, KIT, ticket)
    except grammar.Rejected as exc:
        return exc


def step(**params):
    return grammar.Step("g1", params.pop("template"), "T-001", params.pop("needs", "none"), params)


class Corpus(unittest.TestCase):
    def test_every_row_gives_its_one_rule(self):
        """Main 13, one hostile spec corpus: accept or reject, with the rule word of the annex."""
        self.assertEqual(len(CASES), 185)
        for case in CASES.values():
            got = loaded(case)
            with self.subTest(case.id):
                if case.rule:
                    self.assertIsInstance(got, grammar.Rejected)
                    self.assertEqual((got.what, got.rule), (case.what, case.rule))
                    self.assertGreaterEqual(got.line, 1)
                else:
                    self.assertIsInstance(got, tuple)

    def test_an_accepted_spec_gives_its_values_unchanged(self):
        """Main 13: the expected parsed values; bytes above 0x7F, spaces and = stay as they are."""
        for case in CASES.values():
            if case.rule:
                continue
            _, spec = loaded(case)
            got = [[(k.encode(), str(v).encode("utf-8", "surrogateescape")) for k, v in s.fields()] for s in spec.steps]
            self.assertEqual(got, corpus.fields(case.spec), case.id)
        self.assertEqual(loaded(CASES["A02"])[1].steps[0].params["depth"], 4)
        self.assertEqual(loaded(CASES["A07"])[1].steps[0].params["path"], "/srv/app/a\u2028b")
        self.assertEqual(loaded(CASES["A22"])[1].kit_fix, 2)
        self.assertEqual([(s.base, s.slice) for s in loaded(CASES["A21"])[1].steps], [("g2-suid", 1), ("g2-suid", 2), ("g2-suid", 3)])
        self.assertEqual(loaded(CASES["A19"])[0].declared["preload"], [("/srv/app/lib/a b.so", "0" * 64)])

    def test_the_check_answers_apart_only_where_the_corpus_says_so(self):
        """Main 13: the C8 rule has one row per branch, the template-substitution rows, and both answers of loader and check."""
        for case in CASES.values():
            if case.rule:
                continue
            facts = [corpus.LOG_FACT] if case.id == "A17" else []
            found = spec_script.check(loaded(case)[1], KIT, facts=facts)
            self.assertEqual(found.refusals[0]["rule"] if found.refusals else "", case.check, case.id)
        self.assertTrue(spec_script.check(loaded(CASES["A17"])[1], KIT).refusals)

    def test_the_corpus_is_written_for_the_shell(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(corpus.write(folder), 185)
            with open(os.path.join(folder, "A06", "spec"), "rb") as fh:
                self.assertEqual(fh.read(), CASES["A06"].spec)
            with open(os.path.join(folder, "R61a", "expect"), "rb") as fh:
                self.assertTrue(fh.read().startswith(b"accept\nid=g1-root\t"))
            with open(os.path.join(folder, "index.tsv"), encoding="ascii") as fh:
                self.assertIn("R61a\tspec\taccept\tS6\n", fh.read())


class Files(unittest.TestCase):
    def rule(self, data, **kw):
        with self.assertRaises(grammar.Rejected) as caught:
            grammar.parse_spec(data, KIT, **kw)
        return caught.exception.rule, caught.exception.line

    def test_the_order_of_the_tests_is_fixed(self):
        """Several faults in one file: the first test in the order of the annex names the rule."""
        good = b"lha-spec/1\tstage=s2-1\tsteps=1\nstep\tid=a1\ttemplate=who\tserves=T-1\tneeds=none\n"
        self.assertEqual(self.rule(b"\xef\xbb\xbf" + good.replace(b"\n", b"\r\n")), ("F2", 1))
        self.assertEqual(self.rule(good.replace(b"who", b"w\0ho") + b"x" * 5000), ("F3", 2))
        self.assertEqual(self.rule(good.replace(b"id=a1", b"id=pre-1").replace(b"who", b"cat")), ("S3", 2))
        self.assertEqual(self.rule(good.replace(b"who", b"cat").replace(b"T-1", b"../x")), ("S4", 2))
        self.assertEqual(self.rule(b""), ("F4", 1))
        self.assertEqual(self.rule(b"\n"), ("F6", 1))
        self.assertEqual(self.rule(b"lha-spec/1\tstage=s2-1\tsteps=0\n"), ("F6", 1))
        two = good.replace(b"steps=1", b"steps=2") + b"step\tid=a1\ttemplate=cat\tserves=T-1\tneeds=none\n"
        self.assertEqual(self.rule(two), ("S3", 3))

    def test_a_refusal_quotes_no_value(self):
        marker = "Zq" * 10
        data = b"lha-spec/1\tstage=s2-1\tsteps=1\nstep\tid=a1\ttemplate=rd-trust\tserves=T-1\tneeds=c8\taccount=" + marker.encode() + b";\tcap=1\n"
        with self.assertRaises(core.Refused) as caught:
            grammar.parse_spec(data, KIT)
        self.assertNotIn(marker, str(caught.exception))

    def test_what_is_rendered_is_accepted_and_nothing_else_is_returned(self):
        ticket = grammar.parse_ticket(CASES["A20a"].ticket)
        self.assertEqual(grammar.render_ticket(dict(ticket)), CASES["A20a"].ticket)
        spec = grammar.parse_spec(corpus.sample_spec(), KIT)
        self.assertEqual(grammar.render_spec("s2-1", spec.steps, KIT), corpus.sample_spec())
        with self.assertRaises(grammar.Rejected):
            grammar.render_ticket(dict(ticket, host="Web 01"))
        with self.assertRaises(core.Environment):
            grammar.render_ticket(dict(ticket, colour="red"))
        with self.assertRaises(grammar.Rejected):
            grammar.render_spec("s2-1", [step(template="fs-stat", path="/etc\nstep")], KIT)

    def test_a_line_end_cannot_enter_a_value(self):
        """fullmatch, not match with $: a value with a line end at its end is no value."""
        for kind, value in (("name", "root\n"), ("uint", "4\n"), ("path", "/etc\n"), ("time", "2026-10-04T00:00:00Z\n"), ("base", "a1\n")):
            self.assertFalse(grammar.is_type(kind, value), kind)
        for value in ("\u0e52", "\u0664"):
            self.assertFalse(grammar.is_type("uint", value))

    def test_the_load_keys_and_their_relations(self):
        """AC-S45 (a) to (e), the loader's side: a load key twice, missing, no number, out of range, or against its relation."""
        want = {"R58a": "TK4", "R58g": "TK4", "R58h": "TK5", "R58i": "TK5", "R58j": "TK5", "R58k": "TK6", "R58l": "TK6", "R58n": "TK6", "R58p": "TK5"}
        self.assertEqual({i: loaded(CASES[i]).rule for i in want}, want)
        for wall, wait, accepted in ((600, 300, True), (600, 301, False), (1200, 600, True), (1200, 601, False), (3600, 1801, False)):
            text = corpus.make((("replace", "max-wall=3600", "max-wall=%d" % wall), ("replace", "max-load-wait=900", "max-load-wait=%d" % wait)), corpus.sample_spec())
            try:
                grammar.parse_ticket(text)
                self.assertTrue(accepted, wait)
            except grammar.Rejected as exc:
                self.assertEqual((exc.rule, accepted), ("TK6", False))

    def test_the_key_table(self):
        """Forty keys, each in exactly one of the two lists of the C8 rule."""
        self.assertEqual(len(grammar.TICKET_KEYS), 40)
        self.assertEqual({k.name for k in grammar.TICKET_KEYS if k.c8 == "L"}, {"preserve-since", "preserve-days", "gap-days", "history-of"})
        self.assertEqual({k.c8 for k in grammar.TICKET_KEYS}, {"L", "C"})
        self.assertEqual([k.name for k in grammar.TICKET_KEYS][16], "kit2")


class Check(unittest.TestCase):
    """What spec.py check adds to the grammar."""

    def spec(self, *steps, stage="s2-1"):
        return grammar.parse_spec(grammar.render_spec(stage, list(steps), KIT), KIT)

    def test_values_of_a_ticket(self):
        """Main 6.7: a shipped default needs no C8, another value does, and a typed label is listed with class answer."""
        ticket = grammar.parse_ticket(CASES["A24"].ticket)
        need, held, unlisted = spec_script.ticket_values(ticket, KIT)
        self.assertEqual((need, unlisted), ([], []))
        self.assertEqual({r["name"] for r in held}, {"preserve-since", "preserve-days", "gap-days"})
        need, _, _ = spec_script.ticket_values(grammar.parse_ticket(CASES["A20a"].ticket), KIT, typed=[("label host", "web01")])
        self.assertEqual([(r["name"], r["provenance"]) for r in need],
                         [("preserve-since", "incident"), ("gap-days", "answer"), ("history-of", "incident"), ("declared preload", "answer"), ("label host", "answer")])

    def test_a_key_or_a_type_in_neither_list_fails(self):
        """Main 13, round 3: a ticket key or a spec field that is in neither list of the C8 rule."""
        keys, types = grammar.TICKET_KEYS, spec_script.CONTROL_TYPES
        ticket = grammar.parse_ticket(CASES["A20a"].ticket)
        spec = self.spec(step(template="ip", obj="route"))
        try:
            grammar.TICKET_KEYS = keys[:-1] + (keys[-1]._replace(c8=""),)
            self.assertIn("C8", [r["rule"] for r in spec_script.check(spec, KIT, ticket=ticket).refusals])
        finally:
            grammar.TICKET_KEYS = keys
        try:
            spec_script.CONTROL_TYPES = ("uint",)
            self.assertIn("C8", [r["rule"] for r in spec_script.check(spec, KIT).refusals])
        finally:
            spec_script.CONTROL_TYPES = types

    def test_consent_only_classes_and_the_grants(self):
        spec = self.spec(step(template="rd-config", needs="c10", set="c-login", cap=64), stage="s2-1")
        found = spec_script.check(spec, KIT)
        self.assertEqual(found.c10, [{"step": "g1", "template": "rd-config", "class": "config(C10)"}])
        self.assertEqual((found.grants, found.tested), ({"C10:g1"}, ["g1"]))
        ticket = grammar.parse_ticket(CASES["A20b"].ticket)
        self.assertIn("grant=C10:g1", spec_script.check(spec, KIT, ticket=ticket).refusals[0]["text"])

    def test_the_never_copy_list(self):
        spec = self.spec(step(template="fs-hash", needs="c8", path="/etc/shadow"))
        self.assertEqual([r["rule"] for r in spec_script.check(spec, KIT).refusals], ["S10"])

    def test_the_files_that_define_access(self):
        """Main 6.8: they have a template of their own, and no other one reads their content."""
        for one in (step(template="rd-config", needs="c10", path="/etc/sudoers", cap=64), step(template="cfg-get", path="/etc/sudoers", dset="login")):
            self.assertEqual([r["rule"] for r in spec_script.check(self.spec(one), KIT).refusals], ["S7"])
        self.assertEqual(spec_script.check(self.spec(step(template="fs-hash", path="/etc/sudoers")), KIT).refusals, [])

    def test_a_shipped_spec_applies_no_mark(self):
        """AC-S48, the shipped probe: the rows that are heavy on some hosts are named and stand without an opt-in."""
        found = spec_script.check(KIT.shipped("probe"), KIT, mode="probe")
        self.assertEqual([(h["step"], h["applied"]) for h in found.heavy], [("p-fds", False), ("p-logins", False), ("p-jr-boots", False)])
        self.assertEqual((found.c8, found.c10, found.refusals, found.grants), ([], [], [], set()))

    def test_command_line(self):
        def run(*args):
            return subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "spec.py"), "check"] + list(args), stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, universal_newlines=True)

        self.assertEqual(run("--shipped", "probe").returncode, 0)
        self.assertEqual(run().returncode, 2)
        with tempfile.TemporaryDirectory() as folder:
            corpus.write(folder)
            good = run(os.path.join(folder, "A07", "spec"))
            self.assertEqual(good.returncode, 0)
            self.assertIn("<U+2028>", good.stdout)              # host text is escaped and fenced
            self.assertIn("UNTRUSTED TEXT", good.stdout)
            bad = run(os.path.join(folder, "R64b", "spec"))
            self.assertEqual(bad.returncode, 1)
            self.assertIn("rd-config or cp-inert", bad.stderr)   # the template that would be allowed
            self.assertEqual(run(os.path.join(folder, "R05", "spec")).returncode, 1)


class CheckInAWorkspace(unittest.TestCase):
    """What needs the brief, the plan and the recorded opt-ins."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ws = core.Workspace.create(os.path.join(self.temp.name, "w"), {"host_label": "web-03", "labels": {"case": "c1", "host": "h1"}}, {})
        self.brief = {"items": [{"id": "T-001", "key": "fix|web-03|file|/srv/app/x.php", "host": "web-03", "kind": "malware"}],
                      "chain": [{"artefact": {"kind": "account", "id": "svc-app"}, "hosts": ["web-03"]}], "indicators": []}
        old = spec_script._brief, spec_script._plan_ids
        self.addCleanup(lambda: (setattr(spec_script, "_brief", old[0]), setattr(spec_script, "_plan_ids", old[1])))
        spec_script._brief = lambda ws: self.brief if ws is not None else {}
        spec_script._plan_ids = lambda ws: {"T-001"}

    def rules(self, *steps, **kw):
        spec = grammar.parse_spec(grammar.render_spec("s2-1", list(steps), KIT), KIT)
        return [r["rule"] for r in spec_script.check(spec, KIT, self.ws, **kw).refusals]

    def test_a_heavy_step_needs_its_opt_in(self):
        """AC-S24 (a) to (c): no opt-in, one for another step, one for this step, which covers its slices."""
        slices = [grammar.Step("g1.%d" % n, "fs-walk", "T-001", "c8", {"path": p, "sel": "suid"}) for n, p in ((1, "/usr"), (2, "/opt"))]
        self.assertEqual(self.rules(*slices), ["heavy", "heavy"])
        self.ws.record_answer("heavy-steps:g2", "yes", "Anan Example")
        self.assertEqual(self.rules(*slices), ["heavy", "heavy"])
        self.ws.record_answer("heavy-steps:g1", "yes", "Anan Example")
        self.assertEqual(self.rules(*slices), [])

    def test_history_and_suspected_files_need_c10(self):
        self.assertEqual(self.rules(step(template="rd-history", needs="c8", account="svc-app", cap=64)), [])
        self.assertEqual(self.rules(step(template="rd-history", needs="c8", account="someone", cap=64)), ["S6"])
        self.ws.record_answer("heavy-steps:g1", "yes", "Anan Example")
        self.assertEqual(self.rules(step(template="fs-hash", needs="c8", path="/srv/app/x.php")), ["S6"])
        self.assertEqual(self.rules(step(template="fs-hash", needs="c8-c10", path="/srv/app/x.php")), [])

    def test_serves_is_an_item_of_the_plan_or_a_category(self):
        for serves, want in (("T-001", []), ("B-13", []), ("B-79", ["S5"]), ("T-999", ["S5"])):
            self.assertEqual(self.rules(grammar.Step("g1", "who", serves, "none", {})), want, serves)

    def test_a_quick_baseline_holds_no_slice(self):
        self.ws.record_answer("heavy-steps:g1", "yes", "Anan Example")
        one = grammar.Step("g1.1", "cp-log", "T-001", "c8", {"path": "/var/log/app.log", "skip": 0})
        self.assertEqual(self.rules(one, mode="quick"), ["S3"])


if __name__ == "__main__":
    unittest.main()
