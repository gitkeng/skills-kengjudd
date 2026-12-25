#!/usr/bin/env python3
"""brief.py: entries, the derived item list, every rule of validate, rendering."""
import json
import os
import stat
import subprocess
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import helpers  # noqa: E402

TACTICS = 11


class Folder(helpers.Case):
    def test_private_folder_and_files(self):
        self.sample()
        self.brief("render")
        for base, dirs, files in os.walk(self.dir):
            self.assertEqual(stat.S_IMODE(os.stat(base).st_mode), 0o700)
            for f in files:
                self.assertEqual(stat.S_IMODE(os.stat(os.path.join(base, f)).st_mode), 0o600, f)

    def test_refused_places(self):
        os.mkdir(os.path.join(self.tmp, ".git"))
        out = self.brief("init", "--case-id", "C1", "--not-synced", "yes", "--encrypted", "yes", "--stated-by", "A", want=1)
        self.assertIn("git work tree", out)
        os.rmdir(os.path.join(self.tmp, ".git"))
        out = self.brief("init", "--case-id", "C1", "--not-synced", "no", "--encrypted", "yes", "--stated-by", "A", want=1)
        self.assertIn("synced", out)
        os.mkdir(self.dir)
        open(os.path.join(self.dir, "x"), "w").close()
        self.brief("init", "--case-id", "C1", "--not-synced", "yes", "--encrypted", "yes", "--stated-by", "A", want=1)
        import shutil
        copy = os.path.join(self.tmp, "skill")             # outside any git tree, so only the skill rule can refuse
        shutil.copytree(helpers.ROOT, copy)
        self.dir = os.path.join(copy, "brief-in-the-skill")
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(copy, "scripts", "brief.py"), "init", "--brief", self.dir,
                            "--case-id", "C1", "--not-synced", "yes", "--encrypted", "yes", "--stated-by", "A"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual((p.returncode, b"skill directory" in p.stderr), (1, True), p.stderr)
        self.assertFalse(os.path.exists(self.dir))

    def test_statements_about_the_place_are_recorded(self):
        self.brief("init", "--case-id", "C1", "--not-synced", "unknown", "--encrypted", "no", "--stated-by", "Anan Example")
        s = self.load()["storage"]
        self.assertEqual((s["not_cloud_synced"], s["encrypted_disk"], s["stated_by"]), ("unknown", "no", "Anan Example"))


class Sources(helpers.Case):
    def test_copy_reference_statement(self):
        self.init()
        self.source("one\n")
        self.source("two\n", "host", "--reference")
        self.brief("add-source", "--statement", "--title", "call", "--supplied-by", "B", "--vantage", "person", stdin="it was fixed\n")
        s = self.load()["sources"]
        self.assertEqual([x["stored"] for x in s], ["copied", "referenced", "copied"])
        self.assertIn("one", self.view("S-01"))
        self.assertIn("two", self.view("S-02"))
        self.assertIn("it was fixed", self.view("S-03"))

    def test_refusals(self):
        self.init()
        self.source("one\n")
        self.assertIn("already registered as S-01", self.source("one\n", want=1))
        self.brief("add-source", self.tmp, "--title", "t", "--supplied-by", "B", "--vantage", "host", want=1)
        self.brief("add-source", "--title", "t", "--supplied-by", "B", "--vantage", "host", want=2)
        self.brief("add-source", self.last_source, "--title", "t", "--supplied-by", " \u200b", "--vantage", "host", want=2)
        self.assertIn("credential-shaped", self.brief("add-source", self.last_source, "--title", helpers.fake_secret(),
                                                      "--supplied-by", "B", "--vantage", "host", want=1))
        bad = os.path.join(self.tmp, "reset-" + "token=" + "ab12cd34.txt")
        open(bad, "w").close()
        self.brief("add-source", bad, "--title", "t", "--supplied-by", "B", "--vantage", "host", want=1)
        self.assertEqual(os.listdir(os.path.join(self.dir, "sources")), ["S-01.data"], "a refused source left a file")
        out = self.brief("add-source", "--statement", "--title", "t", "--supplied-by", "B", "--vantage", "person",
                         stdin=helpers.fake_secret(), want=1)
        self.assertNotIn("kQkQ", out)
        self.assertEqual(len(self.load()["sources"]), 1)

    def test_a_source_can_be_corrected(self):
        self.sample()
        out = self.brief("add-source", "--correct", "S-02", "--vantage", "host", "--why", "the log came from the host")
        self.assertIn("no longer fit their level: CH-02", out)
        d = self.load()
        self.assertEqual((d["sources"][1]["vantage"], d["superseded"][0]["entry"]["vantage"]), ("host", "off-host"))
        self.assertIn("level-or-source", self.rules())
        self.brief("add-source", "--correct", "S-02", "--vantage", "host", want=2)
        self.brief("add-source", "--correct", "S-09", "--vantage", "host", "--why", "x", want=1)

    def test_a_source_can_be_withdrawn(self):
        self.sample()
        self.assertIn("cited by", self.brief("add-source", "--withdraw", "S-01", "--why", "x", want=1))
        self.source("not part of it\n")
        self.brief("add-source", "--withdraw", "S-03", "--why", "another case")
        self.assertFalse(os.path.exists(os.path.join(self.dir, "sources", "S-03.data")))
        self.assertEqual(self.rules(), set())
        self.source("a later one\n")
        self.assertEqual(self.load()["sources"][-1]["id"], "S-04")

    def test_commands_side_by_side_lose_nothing(self):
        self.sample(accept=False)
        row = {"time": "t", "time_basis": "unknown", "host": "web-03", "level": "reported", "said_by": "A"}
        jobs = []
        for n in range(8):
            jobs.append(subprocess.Popen([sys.executable, "-I", "-B", os.path.join(helpers.SCRIPTS, "brief.py"), "add", "--brief",
                                          self.dir, "timeline"], stdin=subprocess.PIPE, stdout=subprocess.PIPE))
            jobs[-1].stdin.write(json.dumps(dict(row, event="event %d" % n)).encode())
            jobs.append(subprocess.Popen([sys.executable, "-I", "-B", os.path.join(helpers.SCRIPTS, "brief.py"), "add-source",
                                          "--brief", self.dir, "--statement", "--title", "t", "--supplied-by", "B", "--vantage",
                                          "person"], stdin=subprocess.PIPE, stdout=subprocess.PIPE))
            jobs[-1].stdin.write(b"statement %d\n" % n)
        for j in jobs:
            j.stdin.close()
        self.assertEqual([j.wait() for j in jobs], [0] * 16)
        for j in jobs:
            j.stdout.close()
        d = self.load()
        self.assertEqual(sorted(t["event"] for t in d["timeline"]), ["event %d" % n for n in range(8)])
        self.assertEqual(len({t["id"] for t in d["timeline"]}), 8)
        self.assertEqual(len(d["sources"]), 10)
        self.assertEqual(self.rules(), {"no-item-list"})

    def test_a_document_of_a_person_supports_reported_only(self):
        self.sample(accept=False)
        self.source("the contractor writes: nothing found\n", "person")
        w = {"what": "w", "sources": ["S-03"], "said_by": "the contractor"}
        self.add("window", dict(w, level="confirmed"), want=1)
        self.add("window", dict(w, level="reported"))

    def test_changed_source_is_found(self):
        self.sample()
        self.assertEqual(self.rules(), set())
        p = os.path.join(self.dir, "sources", "S-01.data")
        with open(p, "a") as fh:
            fh.write("added later\n")
        self.assertEqual(self.rules(), {"source-changed"})
        self.assertIn("changed since it was registered", self.view("S-01", want=1))


class Entries(helpers.Case):
    def setUp(self):
        super().setUp()
        self.sample(accept=False)

    def refused(self, kind, obj, text, *extra):
        before = self.load()
        out = self.add(kind, obj, *extra, want=1)
        self.assertIn(text, out)
        self.assertEqual(self.load(), before, "a refused entry changed the brief")

    def test_a_claim_names_one_artefact(self):
        c = {"host": "web-03", "by": "x", "what": "key removed and password changed", "said_by": "A"}
        two = [{"kind": "ssh-key", "id": "a"}, {"kind": "credential", "id": "a/password"}]
        self.refused("claim", dict(c, artefact=two, kind="persistence"), "exactly one artefact")
        self.refused("claim", c, "a claim names one artefact")
        self.refused("claim", dict(c, universal=True, kind="malware", artefact=two[0]), "universal")
        self.refused("claim", dict(c, universal=True, kind="exposure"), "'kind' must be one of")
        self.refused("claim", dict(c, artefact=two[0], kind="persistence", level="confirmed"), "stays 'reported'")

    def test_computed_fields_are_never_typed(self):
        for kind in ("items", "status", "approvals", "merges", "merged_items", "retired_items"):
            self.refused(kind, {}, "is not a typed entry")
        c = {"host": "web-03", "by": "x", "what": "w", "said_by": "A", "artefact": {"kind": "account", "id": "a"}}
        self.refused("claim", dict(c, access_path=True), "never typed")
        self.refused("claim", dict(c, id="CL-99"), "ids are given by the script")
        h = {"host": "x", "role": "r", "os": "o", "os_family": "linux", "status": "unknown", "level": "reported", "said_by": "A"}
        self.refused("host", dict(h, evidenced_at="2026-01-01"), "never typed")

    def test_level_and_source(self):
        w = {"from": "2026-11-01", "to": None, "what": "start"}
        self.refused("window", dict(w), "'level' must be one of")
        self.refused("window", dict(w, level="confirmed"), "needs a registered source")
        self.refused("window", dict(w, level="reported"), "who said it")
        self.refused("window", dict(w, level="confirmed", sources=["S-77"]), "no such source")
        self.refused("window", dict(w, level="corroborated-off-host", sources=["S-01"]), "vantage off-host")
        self.brief("add-source", "--statement", "--title", "call", "--supplied-by", "B", "--vantage", "person", stdin="it was fixed\n")
        self.refused("window", dict(w, level="confirmed", sources=["S-03"]), "what a person says is 'reported'")
        self.refused("window", dict(w, level="reported", said_by="A", to="2026-10-01"), "before 'from'")
        self.refused("window", dict(w, level="reported", said_by="A", to="2026-13-01"), "not a real time")
        self.add("window", dict(w, level="corroborated-off-host", sources=["S-02"]))

    def test_wrong_shapes_are_refused_not_crashed(self):
        c = {"host": "web-03", "by": "x", "what": "w", "said_by": "A", "artefact": {"kind": "account", "id": "a"}}
        for bad in (dict(c, artefact={"kind": ["file"], "id": "a"}), dict(c, artefact={"kind": {}, "id": 1}), dict(c, sources=[{}]),
                    dict(c, universal="false"), dict(c, host=[]), dict(c, when=5), 7, [[]], dict(c, what=["x"]),
                    dict(c, said_by=" \u200b"), dict(c, what="\u00a0 "), dict(c, when="2026-01-01T00:00:99Z"),
                    dict(c, when="\u0e52026-01-01")):
            before = self.load()
            out = self.add("claim", bad, want=1)
            self.assertNotIn("Traceback", out)
            self.assertEqual(self.load(), before)
        for text in ("[" * 200000, '{"what": "\\ud800"}', "{", ""):
            self.assertNotIn("Traceback", self.brief("add", "claim", stdin=text, want=2))
        self.refused("question", {"question": "q", "who_can_answer": "w", "contradicts": [{}, []]}, "wrong kind")

    def test_a_statement_that_cites_a_document_is_not_counted_at_once(self):
        a = {"host": "web-03", "kind": "account", "value": "x", "level": "reported", "said_by": "the report", "sources": ["S-01"],
             "basis": {"type": "statement", "reference": "S-01 page 3"}}
        self.add("authorised", a)
        self.assertFalse(self.load()["authorised"][0]["counts"])

    def test_what_every_brief_leaves_out_stays(self):
        self.brief("add", "not-covered", "--withdraw", "NC-01", "--why", "x", want=1)

    def test_hosts_are_known_everywhere(self):
        for kind, e in (("claim", {"by": "x", "what": "w", "said_by": "A", "artefact": {"kind": "account", "id": "a"}}),
                        ("authorised", {"kind": "account", "value": "v", "level": "reported", "said_by": "A",
                                        "basis": {"type": "statement", "reference": "r"}}),
                        ("timeline", {"time": "t", "time_basis": "unknown", "event": "e", "level": "reported", "said_by": "A"})):
            self.refused(kind, dict(e, host="nas-9"), "is not in the brief")

    def test_text_beside_an_entry_is_looked_at_too(self):
        w = {"what": "start", "level": "reported", "said_by": "A"}
        self.add("window", w)
        s = helpers.fake_secret()
        self.brief("add", "window", "--withdraw", "W-01", "--why", s, want=1)
        self.add("authorised", {"host": "web-03", "kind": "account", "value": "v", "level": "confirmed", "sources": ["S-01"],
                                "basis": {"type": "document", "reference": "r"}})
        self.refused("confirm-authorised", {"entry": "AU-01", "confirmed_by": "A", "words": s}, "credential-shaped")
        self.brief("derive", "--accept", self.brief("derive").split()[1], "--approved-by", "A", "--words", s, want=1)

    def test_no_secret_value(self):
        for kind in ("name-value", "private-key", "crypt-hash", "nt-hash", "aws-key-id", "service-token", "jwt",
                     "auth-header", "url-password", "option-password", "tool-password"):
            out = self.add("timeline", {"time": "2026-11-01 10:00", "time_basis": "unknown", "host": "web-03",
                                        "event": "seen: " + helpers.fake_secret(kind), "level": "reported", "said_by": "A"}, want=1)
            self.assertIn("credential-shaped", out, kind)
            self.assertNotIn("kQkQ", out, kind)

    def test_a_value_masked_in_a_source_is_refused_in_an_entry(self):
        value = "Zebra" + "!Kite-" + "4417"
        self.source("the pass" + "word: " + value + "\n")
        out = self.add("indicator", {"type": "string", "value": value, "level": "reported", "context": "c", "said_by": "A"}, want=1)
        self.assertIn("masked in a source", out)
        self.assertNotIn(value, out)

    def test_a_secret_entered_by_mistake_can_be_erased(self):
        value = "Zebra" + "!Kite-" + "4417"
        c = {"host": "web-03", "by": "x", "said_by": "A", "artefact": {"kind": "account", "id": "tmp"}, "what": "removed " + value}
        self.add("claim", c)
        self.accept()
        self.brief("add", "claim", "--withdraw", "CL-04", "--why", "wrong")
        self.assertIn(value, json.dumps(self.load()))
        self.brief("add", "claim", "--withdraw", "CL-04", "--erase", "--why", "it held a value")
        self.assertNotIn(value, json.dumps(self.load()))
        self.accept("--note", "erased")
        self.assertNotIn(value, json.dumps(self.load()))
        self.assertEqual(self.rules(), set())

    def test_a_file_has_a_full_path(self):
        c = {"host": "web-03", "by": "x", "what": "w", "said_by": "A", "kind": "malware"}
        self.refused("claim", dict(c, artefact={"kind": "file", "id": "malware"}), "full path")
        for p in ("/srv/x.php", "C:\\web\\x.aspx", "\\\\srv\\share\\x"):
            self.add("claim", dict(c, artefact={"kind": "file", "id": p}))

    def test_a_claim_about_two_things_is_pointed_out(self):
        c = {"host": "web-03", "by": "x", "said_by": "A", "artefact": {"kind": "account", "id": "a"}}
        self.assertIn("enter two claims", self.add("claim", dict(c, what="ลบบัญชีและเปลี่ยนรหัสผ่านแล้ว")))
        self.assertNotIn("enter two claims", self.add("claim", dict(c, what="ลบบัญชีแล้ว")))

    def test_plain_words_about_credentials_are_accepted(self):
        for text in ("The password of svc-deploy was changed.", "password: changed on 2026-11-20", "token: <redacted>",
                     "รหัสผ่าน: เปลี่ยนแล้วเมื่อวาน", "hash 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
                     "key SHA256:n0tARealFingerprintButShapedLikeOne0123456789A", "secret = ********"):
            self.add("timeline", {"time": "t " + text[:20], "time_basis": "unknown", "host": "web-03", "event": text,
                                  "level": "reported", "said_by": "A"})

    def test_technique_only_when_opened_today(self):
        c = {"tactic": "execution", "hosts": ["web-03"], "statement": "s", "level": "confirmed", "sources": ["S-01"]}
        t = {"id": "T1059", "url": "https://attack.mitre.org/techniques/T1059/", "opened_on": "2020-01-01"}
        self.refused("chain", dict(c, technique=t), "opened today")

    def test_chain_shapes(self):
        c = {"tactic": "execution", "hosts": ["web-03"], "statement": "s", "level": "confirmed", "sources": ["S-01"]}
        self.refused("chain", dict(c, hosts=["nas-9"]), "is not in the brief")
        self.refused("chain", dict(c, hosts=[]), "at least one host")
        self.refused("chain", dict(c, tactic="discovery"), "'tactic' must be one of")
        self.refused("chain", dict(c, level="unknown", said_by="A"), "not established")
        self.refused("chain", dict(c, tactic="lateral-movement"), "'from' and 'to'")
        self.refused("chain", dict(c, artefact={"kind": "file", "id": "/x"}), "'kind' of an entry about a file")
        self.refused("chain", dict(c, state="excluded", artefact={"kind": "file", "id": "/x"}, kind="malware"), "names no artefact")
        self.refused("chain", dict(c, artefact={"kind": "credential", "id": "svc-deploy"}), "whose/what")

    def test_replace_and_withdraw_keep_the_old_text(self):
        w = {"from": "2026-11-01", "what": "start", "level": "reported", "said_by": "A"}
        self.add("window", w)
        self.refused("window", w, "the same entry exists")
        self.brief("add", "window", "--replace", "W-01", stdin=w, want=2)
        self.add("window", dict(w, **{"from": "2026-10-30"}), "--replace", "W-01", "--why", "the log reaches back further")
        d = self.load()
        self.assertEqual(d["windows"][0]["from"], "2026-10-30")
        self.assertEqual(d["superseded"][0]["entry"]["from"], "2026-11-01")
        out = self.brief("add", "host", "--withdraw", "db-01", "--why", "x", want=1)
        self.assertIn("CH-02", out)
        self.brief("add", "window", "--withdraw", "W-01", "--why", "wrong case")
        self.assertEqual(self.load()["windows"], [])
        self.add("window", w)
        self.assertEqual(self.load()["windows"][0]["id"], "W-02", "an id was given twice")

    def test_a_contradiction_is_recorded_not_settled(self):
        self.add("question", {"question": "Was the key removed on 19 or 20 November?", "who_can_answer": "the remediator",
                              "contradicts": ["CL-01", "CL-02"]})
        self.refused("question", {"question": "q", "who_can_answer": "w", "contradicts": ["CL-01"]}, "at least two")
        self.brief("render")
        self.assertIn("contradiction between CL-01, CL-02", self.read_md())

    def read_md(self):
        with open(os.path.join(self.dir, "brief.md"), encoding="utf-8") as fh:
            return fh.read()

    def test_authorised_from_a_document_waits_for_the_user(self):
        a = {"host": "web-03", "kind": "account", "value": "backup-op", "level": "confirmed", "sources": ["S-01"],
             "basis": {"type": "document", "reference": "S-01 line 1"}}
        self.add("authorised", a)
        self.assertFalse(self.load()["authorised"][0]["counts"])
        yes = {"entry": "AU-01", "confirmed_by": "Anan Example", "words": "yes, that one is ours"}
        self.refused("confirm-authorised", [yes], "one entry at a time")
        self.add("confirm-authorised", yes)
        self.assertTrue(self.load()["authorised"][0]["counts"])
        self.accept()
        self.assertEqual(self.rules(), set())

    def test_a_list_is_written_whole_or_not_at_all(self):
        w = {"from": "2026-11-01", "what": "start", "level": "reported", "said_by": "A"}
        self.refused("window", [w, dict(w, level="confirmed")], "entry 2")

    def test_a_change_from_outside_is_noticed(self):
        code = ("import sys; sys.path.insert(0, %r); import brief\n"
                "a = brief.Brief(%r); open(a.path, 'a').write(' ')\n"
                "try:\n    a.save()\nexcept brief.Refused as e:\n    print('refused', e)\n" % (helpers.SCRIPTS, self.dir))
        out = subprocess.run([sys.executable, "-I", "-B", "-c", code], stdout=subprocess.PIPE).stdout.decode()
        self.assertIn("refused brief.json was changed by another run", out)


class Derive(helpers.Case):
    def test_nothing_is_written_before_the_acceptance(self):
        self.sample(accept=False)
        before = self.load()
        out = self.brief("derive")
        self.assertEqual(self.load(), before)
        self.assertIn("nothing is written until the user accepts", out)
        self.assertIn("I-002", out.split("to hunt for; tied to no item")[1].splitlines()[0])
        self.brief("derive", "--accept", "P-000000000000", "--approved-by", "A", "--words", "y", want=1)
        self.brief("derive", "--accept", out.split()[1], want=2)
        self.assertEqual(self.load(), before)

    def test_the_list(self):
        self.sample()
        d = self.load()
        items = d["items"]
        web = [i for i in items if i["host"] == "web-03"]
        key = [i for i in web if i["kind"] == "persistence" and i["form"] == "fix"]
        self.assertEqual(len(key), 1, "claim and chain step with one artefact give one item")
        self.assertEqual(key[0]["derived_from"], ["CL-02", "CH-01", "I-001"])
        self.assertTrue(key[0]["access_path"])
        cred = [i for i in web if "CL-01" in i["derived_from"]][0]
        self.assertEqual((cred["kind"], cred["access_path"]), ("credential", False))
        universal = [i for i in web if "CL-03" in i["derived_from"]]
        self.assertEqual([(i["form"], i["kind"]) for i in universal], [("sweep", "malware")])
        for h in ("web-03", "db-01"):
            sweeps = [i for i in items if i["host"] == h and i["form"] == "sweep" and i["tactic"]]
            self.assertEqual(len(sweeps), TACTICS, h)
        asked = {i["tactic"] for i in web if i["form"] == "question"}
        self.assertNotIn("impact", asked, "an excluded tactic gets no question")
        self.assertNotIn("persistence", asked)
        self.assertEqual(len(asked), TACTICS - 3)
        trust = {i["host"]: i["access_path"] for i in items if i["kind"] == "trust" and i["form"] == "fix"}
        self.assertEqual(trust, {"web-03": False, "db-01": True}, "a way in only on the host the step leads to")
        stores = [i for i in web if "P-CREDSTORE" in i["derived_from"]]
        self.assertEqual(len(stores), 1)
        self.assertIn("/srv/app/config", stores[0]["statement"])
        self.assertEqual([i["host"] for i in items if "P-WINDOW" in i["derived_from"]], [None])
        self.assertEqual([i["id"] for i in items], ["T-%03d" % n for n in range(1, len(items) + 1)])
        self.assertEqual(d["indicators"][1]["use"], "hunt-only")
        self.assertEqual(d["approvals"][0]["words"], "yes, this list")

    def test_ways_in(self):
        self.sample(accept=False)
        base = {"hosts": ["web-03"], "statement": "s", "level": "confirmed", "sources": ["S-01"]}
        self.add("chain", [
            dict(base, tactic="initial-access", artefact={"kind": "vulnerability", "id": "CVE-2026-0001"}),
            dict(base, tactic="command-and-control", artefact={"kind": "destination", "id": "192.0.2.9"}),
            dict(base, tactic="collection", artefact={"kind": "setting", "id": "x:y"}, kind="misconfiguration"),
            dict(base, tactic="credential-access", artefact={"kind": "credential", "id": "svc/password"})])
        self.accept()
        got = {i["tactic"]: i["access_path"] for i in self.load()["items"] if i["form"] == "fix" and i["origin"] == "chain"
               and i["host"] == "web-03"}
        self.assertEqual(got, {"initial-access": True, "command-and-control": True, "collection": False,
                               "credential-access": False, "lateral-movement": False})

    def test_indicators_find_their_item(self):
        self.sample(accept=False)
        c = {"host": "web-03", "by": "x", "said_by": "A"}
        self.add("claim", [dict(c, what="file gone", kind="malware", artefact={"kind": "file", "id": "/srv/up/a.php"}),
                           dict(c, what="port shut", kind="exposure", artefact={"kind": "listener", "id": "tcp/8443"})])
        i = {"level": "confirmed", "context": "c", "sources": ["S-01"]}
        self.add("indicator", [dict(i, type="file_name", value="a.php"), dict(i, type="port", value="8443"),
                               dict(i, type="file_name", value="up")])
        self.accept()
        d = self.load()
        of = {x["id"]: x["use"] for x in d["indicators"]}
        item = {x["statement"]: x["id"] for x in d["items"]}
        self.assertEqual((of["I-003"], of["I-004"], of["I-005"]), ([item["file gone"]], [item["port shut"]], "hunt-only"))

    def test_an_id_is_not_given_to_another_matter(self):
        self.sample(accept=False)
        c = {"host": "web-03", "by": "x", "said_by": "A", "artefact": {"kind": "file", "id": "/srv/x"}}
        self.add("claim", dict(c, what="malware gone", kind="malware"))
        self.accept()
        old = [i["id"] for i in self.load()["items"] if i["statement"] == "malware gone"]
        self.brief("add", "claim", "--withdraw", "CL-04", "--why", "wrong")
        self.add("claim", dict(c, what="leftover gone", kind="secret-leftover"))
        self.accept("--note", "corrected")
        new = [i["id"] for i in self.load()["items"] if i["statement"] == "leftover gone"]
        self.assertNotEqual(old, new)

    def test_an_id_survives_a_corrected_system(self):
        self.init()
        h = {"host": "a", "role": "r", "os": "o", "os_family": "unknown", "status": "confirmed", "level": "reported", "said_by": "A"}
        self.add("host", h)
        self.add("claim", {"host": "a", "by": "x", "said_by": "A", "what": "gone", "kind": "malware",
                           "artefact": {"kind": "file", "id": "C:\\Web\\Up.aspx"}})
        self.accept()
        before = {i["statement"]: i["id"] for i in self.load()["items"]}
        self.add("host", dict(h, os_family="windows"), "--replace", "a", "--why", "it is Windows")
        self.accept("--note", "system")
        self.assertEqual({i["statement"]: i["id"] for i in self.load()["items"]}, before)

    def test_a_step_without_artefact_stays_a_question(self):
        self.sample(accept=False)
        self.add("chain", {"tactic": "execution", "hosts": ["web-03"], "statement": "something ran", "level": "inferred",
                           "sources": ["S-01"]})
        self.assertIn("CH-04 names no artefact", self.brief("derive"))
        self.accept()
        self.assertEqual(self.rules(), set())
        q = [i for i in self.load()["items"] if i["tactic"] == "execution" and i["host"] == "web-03"]
        self.assertEqual(sorted(i["form"] for i in q), ["question", "sweep"])

    def test_known_and_excluded_is_for_the_user(self):
        self.sample(accept=False)
        self.add("chain", {"tactic": "impact", "hosts": ["web-03"], "statement": "files are gone", "level": "confirmed",
                           "sources": ["S-01"], "artefact": {"kind": "file", "id": "/srv/x"}, "kind": "malware"})
        self.assertIn("record the contradiction", self.brief("derive", want=1))

    def test_two_kinds_for_one_artefact(self):
        self.sample(accept=False)
        c = {"host": "web-03", "by": "x", "said_by": "A", "artefact": {"kind": "file", "id": "/srv/x.php"}}
        self.add("claim", [dict(c, what="removed", kind="malware"), dict(c, what="cleaned", kind="misconfiguration")])
        self.assertIn("different kinds", self.brief("derive", want=1))

    def test_ids_stay_and_an_approval_goes_stale(self):
        self.sample()
        before = {i["key"]: i["id"] for i in self.load()["items"]}
        self.add("claim", {"host": "web-03", "by": "x", "what": "The account tmpadm was deleted.", "said_by": "A",
                           "artefact": {"kind": "account", "id": "tmpadm"}})
        self.assertIn("items-differ", self.rules())
        self.assertIn("claim-no-fix", self.rules())
        self.assertIn("--note", self.accept(want=2))
        self.assertIn("1 added, 0 changed, 0 dropped", self.brief("derive"))
        self.accept("--note", "one more claim")
        d = self.load()
        self.assertEqual((d["revision"], len(d["approvals"]), d["revisions"][1]["note"]), (2, 2, "one more claim"))
        now = {i["key"]: i["id"] for i in d["items"]}
        for k, v in before.items():
            self.assertEqual(now[k], v)
        self.assertEqual(max(now.values()), "T-%03d" % len(now))
        self.assertEqual(self.rules(), set())
        self.brief("add", "claim", "--withdraw", "CL-04", "--why", "said by mistake")
        self.assertIn("approval-stale", self.rules())
        self.accept("--note", "claim withdrawn")
        self.assertEqual(self.load()["retired_items"][0]["id"], now["fix|web-03|account|tmpadm|account"])
        self.add("claim", {"host": "web-03", "by": "x", "what": "A task was removed.", "said_by": "A",
                           "artefact": {"kind": "job", "id": "/etc/cron.d/x"}})
        self.accept("--note", "a task")
        self.assertEqual(max(i["id"] for i in self.load()["items"]), "T-%03d" % (len(now) + 1), "a retired id came back")

    def test_an_authorised_entry_does_not_make_the_list_stale(self):
        self.sample()
        self.add("authorised", {"host": "web-03", "kind": "account", "value": "ops", "level": "reported", "said_by": "A",
                                "basis": {"type": "statement", "reference": "call of 2026-12-01"}})
        self.assertEqual(self.rules(), set())

    def test_a_new_indicator_needs_a_new_acceptance_and_gets_one(self):
        self.sample()
        items = self.load()["items"]
        self.add("indicator", {"type": "port", "value": "8443", "level": "confirmed", "context": "c", "sources": ["S-01"]})
        self.assertEqual(self.rules(), {"indicator-unused", "approval-stale"})
        self.assertIn("the list is the same", self.brief("derive"))
        self.accept("--note", "one more indicator")
        d = self.load()
        self.assertEqual((d["items"], d["revision"], d["indicators"][2]["use"]), (items, 2, "hunt-only"))
        self.assertEqual(self.rules(), set())

    def test_a_host_can_be_withdrawn_after_an_approval(self):
        self.sample()
        self.add("host", {"host": "x-9", "role": "r", "os": "o", "os_family": "linux", "status": "attempted", "level": "reported",
                          "said_by": "A"})
        self.accept("--note", "a host")
        self.brief("add", "host", "--withdraw", "x-9", "--why", "not part of it")
        self.accept("--note", "host withdrawn")
        self.assertEqual(self.rules(), set())

    def test_an_account_the_intruder_used_is_pointed_out(self):
        self.sample(accept=False)
        self.add("chain", {"tactic": "lateral-movement", "from": "web-03", "to": "db-01", "statement": "a login",
                           "artefact": {"kind": "credential", "id": "svc-deploy/password"}, "level": "confirmed", "sources": ["S-01"]})
        self.add("authorised", {"host": "db-01", "kind": "account", "value": "svc-deploy", "level": "reported", "said_by": "A",
                                "basis": {"type": "statement", "reference": "call"}})
        self.assertIn("AU-01 lists svc-deploy as authorised, and the intruder used it: CH-04", self.brief("derive"))

    def test_every_tactic_has_its_own_words(self):
        import brief
        rows = brief.tactics()
        for col in ("sweep_en", "sweep_th", "question_en", "question_th"):
            self.assertEqual(len({t[col] for t in rows} - {""}), TACTICS, col)

    def test_windows_names_compare_without_case(self):
        self.init()
        self.add("host", {"host": "app-01", "role": "r", "os": "Windows Server", "os_family": "windows", "status": "confirmed",
                          "level": "reported", "said_by": "A"})
        c = {"host": "app-01", "by": "x", "said_by": "A", "kind": "malware"}
        self.add("claim", [dict(c, what="one", artefact={"kind": "file", "id": "C:\\Web\\Up.aspx"}),
                           dict(c, what="two", artefact={"kind": "file", "id": "c:/web/up.ASPX"})])
        self.accept()
        self.assertEqual(len([i for i in self.load()["items"] if i["kind"] == "malware" and i["form"] == "fix"]), 1)

    def test_privilege_below_admin_needs_an_off_host_source(self):
        self.sample(accept=False)
        self.add("chain", {"tactic": "privilege-escalation", "state": "excluded", "hosts": ["db-01"], "statement": "nobody saw it",
                           "level": "reported", "said_by": "A"}, want=1)
        h = dict(self.load()["hosts"][1], adversary_privilege={"value": "user", "level": "confirmed", "sources": ["S-01"]})
        h.pop("eviction_claim")
        self.add("host", h, "--replace", "db-01", "--why", "privilege")
        self.accept()
        self.assertEqual(self.rules(), {"privilege-not-bounded"})
        esc = {"tactic": "privilege-escalation", "hosts": ["db-01"], "statement": "s"}
        self.add("chain", dict(esc, state="known", level="confirmed", sources=["S-02"]), want=1)
        for n, row in enumerate((dict(esc, state="excluded", level="confirmed", sources=["S-01"]),            # not from outside
                                 dict(esc, state="excluded", level="inferred", sources=["S-02"]),             # too weak
                                 dict(esc, state="known", reached="user", level="inferred", sources=["S-02"]),
                                 dict(esc, state="known", reached="admin", level="confirmed", sources=["S-02"]),   # says the opposite
                                 dict(esc, state="known", reached="unknown", level="confirmed", sources=["S-02"]))):
            self.add("chain", row)
            self.assertIn("privilege-not-bounded", self.rules(), row)
            self.brief("add", "chain", "--withdraw", "CH-%02d" % (n + 4), "--why", "test")
        inventory = [i["host"] for i in self.load()["items"] if "P-CREDINV" in i["derived_from"]]
        self.assertEqual(inventory, ["web-03", "db-01"])
        self.add("chain", {"tactic": "privilege-escalation", "state": "excluded", "hosts": ["db-01"],
                           "statement": "the central log shows no elevated session", "level": "corroborated-off-host",
                           "sources": ["S-02"]})
        self.accept("--note", "escalation ruled out")
        self.assertEqual(self.rules(), set())
        self.assertIn("approved already", self.accept("--note", "once more", want=1))
        h["credential_stores"] = [{"store": "/etc/app", "level": "confirmed", "sources": ["S-01"]}]
        for value, stores in (("user", 0), ("admin", 1)):
            h["adversary_privilege"] = {"value": value, "level": "confirmed", "sources": ["S-01"]}
            self.add("host", h, "--replace", "db-01", "--why", "stores")
            self.accept("--note", "stores, " + value)
            self.assertEqual(len([i for i in self.load()["items"] if "P-CREDSTORE" in i["derived_from"] and i["host"] == "db-01"]), stores)
        h["adversary_privilege"], h["credential_stores"] = {"value": "user", "level": "confirmed", "sources": ["S-01"]}, []
        self.add("host", h, "--replace", "db-01", "--why", "back")
        self.accept("--note", "back")
        self.assertEqual([i["host"] for i in self.load()["items"] if "P-CREDINV" in i["derived_from"]], ["web-03"])


class Validate(helpers.Case):
    """AC-S06: one brief per rule. Each starts from a brief without a failure."""

    def fails(self, rule, change):
        self.sample()
        self.assertEqual(self.rules(), set())
        self.tamper(change)
        self.assertIn(rule, self.rules())

    def drop(self, test):
        return lambda d: d.update(items=[i for i in d["items"] if not test(i)])

    def test_level_or_source(self):
        self.fails("level-or-source", lambda d: d["chain"][0].update(sources=[]))

    def test_level_missing(self):
        self.fails("level-or-source", lambda d: d["indicators"][0].pop("level"))

    def test_malformed(self):
        self.fails("malformed", lambda d: d["hosts"][0].pop("credential_stores"))

    def test_claim_no_fix(self):
        self.fails("claim-no-fix", self.drop(lambda i: "CL-01" in i["derived_from"]))

    def test_universal_claim_no_sweep(self):
        self.fails("universal-claim-no-sweep", self.drop(lambda i: "CL-03" in i["derived_from"]))

    def test_step_no_fix(self):
        self.fails("step-no-fix", self.drop(lambda i: i["form"] == "fix" and "CH-02" in i["derived_from"] and i["host"] == "db-01"))

    def test_tactic_no_sweep(self):
        self.fails("tactic-no-sweep", self.drop(lambda i: i["form"] == "sweep" and i["tactic"] == "collection"))

    def test_tactic_no_question(self):
        self.fails("tactic-no-question", self.drop(lambda i: i["form"] == "question" and i["tactic"] == "collection"))

    def test_no_logging_item(self):
        self.fails("no-logging-item", self.drop(lambda i: "P-LOG" in i["derived_from"]))

    def test_no_backup_item(self):
        self.fails("no-backup-item", self.drop(lambda i: "P-BACKUP" in i["derived_from"]))

    def test_no_credential_inventory(self):
        self.fails("no-credential-inventory", self.drop(lambda i: "P-CREDINV" in i["derived_from"]))

    def test_no_window_start(self):
        self.fails("no-window-start", self.drop(lambda i: "P-WINDOW" in i["derived_from"]))

    def test_indicator_unused(self):
        self.fails("indicator-unused", lambda d: d["indicators"][1].update(use=[]))

    def test_host_not_listed_in_claims_and_timeline(self):
        self.fails("host-not-listed", lambda d: d["claims"][0].update(host="nas-9"))

    def test_unregistered_source(self):
        self.fails("level-or-source", lambda d: d["chain"][0].update(sources=["S-01", "S-77"]))

    def test_host_not_listed(self):
        self.fails("host-not-listed", lambda d: d["chain"][1].update(to="nas-9"))

    def test_credential_is_access_path(self):
        self.fails("credential-is-access-path",
                   lambda d: [i.update(access_path=True) for i in d["items"] if "CL-01" in i["derived_from"]])

    def test_access_path_mark(self):
        self.fails("access-path-mark",
                   lambda d: [i.update(access_path=False) for i in d["items"] if "CL-02" in i["derived_from"]])

    def test_items_differ(self):
        self.fails("items-differ", lambda d: d["items"][0].update(statement="reworded"))

    def test_not_approved(self):
        self.fails("not-approved", lambda d: d.update(approvals=[]))

    def test_approval_stale(self):
        for change in (lambda d: d["claims"][0].update(by="someone else"), lambda d: d["hosts"][1].update(role="cache"),
                       lambda d: d["chain"][2].update(statement="other"), lambda d: d["indicators"][0].update(context="other")):
            if os.path.isdir(self.dir):
                import shutil
                shutil.rmtree(self.dir)
            self.fails("approval-stale", change)

    def test_no_item_list(self):
        self.sample(accept=False)
        self.assertEqual(self.rules(), {"no-item-list"})

    def test_status_row(self):
        self.fails("computed-without-check", lambda d: d.update(status=[{"item": "T-001", "host": "web-03"}]))

    def test_merged_timeline_row(self):
        self.fails("computed-without-check", lambda d: d["timeline"].append(
            {"id": "TL-001", "time": "t", "time_basis": "utc-text", "host": "web-03", "event": "e", "level": "confirmed",
             "sources": ["S-01"], "origin": "merged"}))

    def test_computed_eviction(self):
        self.fails("computed-without-check", lambda d: d["hosts"][0].update(eviction={"evidenced_at": "2026-11-19"}))

    def test_kb_recorded(self):
        self.fails("computed-without-check", lambda d: d.update({"kb-recorded": [{"draft": 1}]}))

    def test_authorised_not_confirmed(self):
        self.fails("authorised-not-confirmed", lambda d: d["authorised"].append(
            {"id": "AU-01", "host": "web-03", "kind": "account", "value": "x", "level": "confirmed", "sources": ["S-01"],
             "basis": {"type": "document", "reference": "S-01"}, "added_at": "t", "counts": True, "confirmed": None}))

    def test_credential_shaped(self):
        self.sample()
        self.tamper(lambda d: d["windows"].append({"id": "W-01", "from": None, "to": None, "what": helpers.fake_secret(),
                                                   "level": "reported", "sources": [], "said_by": "A"}))
        out = self.brief("validate", want=1)
        self.assertIn("credential-shaped: windows", out)
        self.assertNotIn("kQkQ", out)

    def test_every_rule_has_a_test(self):
        import re
        with open(os.path.join(helpers.SCRIPTS, "brief.py"), encoding="utf-8") as fh:
            text = fh.read()
        rules = set(re.findall(r'fail\("([a-z-]+)"', text)) | {"no-logging-item", "no-backup-item"}
        with open(os.path.join(helpers.ROOT, "assets", "labels.tsv"), encoding="utf-8") as fh:
            words = fh.read()
        with open(os.path.join(helpers.ROOT, "references", "format.md"), encoding="utf-8") as fh:
            documented = fh.read()
        for r in rules:
            self.assertIn("\nrule.%s\t" % r, words)
            self.assertIn("`%s`" % r, documented)
        with open(os.path.realpath(__file__), encoding="utf-8") as fh:
            tests = fh.read()
        self.assertEqual([r for r in sorted(rules) if tests.count('"%s"' % r) == 0], [])


class Render(helpers.Case):
    def md(self):
        self.brief("render")
        with open(os.path.join(self.dir, "brief.md"), encoding="utf-8") as fh:
            return fh.read()

    def test_failures_stand_at_the_top(self):
        self.sample(accept=False)
        self.assertLess(self.md().index("was not accepted yet"), self.md().index("## In short"))

    def test_host_text_cannot_draw(self):
        self.sample(accept=False)
        self.add("indicator", {"type": "file_name", "value": "a`b|c\u202e<img src=x>\x1b[2J", "level": "inferred",
                               "context": "see [this](http://192.0.2.9/x) | <b>x</b>", "sources": ["S-01"]})
        t = self.md()
        self.add("window", {"from": None, "what": "ดูจากhttp://a.example/x www.b.example c@d.example &rlm; ~~x~~ [1](2)",
                            "level": "reported", "said_by": "A"})
        self.add("indicator", {"type": "file_path", "value": "C:\\a\\|b\\", "level": "inferred", "context": "c", "sources": ["S-01"]})
        t = self.md()
        for bad in ("\u202e", "\x1b", "http:", "<b>", "a`b", "www.b", "c@d", "&rlm;", "~~x", "[1](", "a\\|b"):
            self.assertNotIn(bad, t)
        h = dict(self.load()["hosts"][1])
        h.pop("eviction_claim")
        self.add("host", dict(h, addresses=[{"address": "192.0.2.1", "from": "<img src=x>\n# Forged"}]), "--replace", "db-01",
                 "--why", "x", want=1)
        row = [ln for ln in t.splitlines() if ln.startswith("| I-003 ")][0]
        self.assertEqual(row.replace("\\|", "").count("|"), 7)

    def test_both_languages_have_every_word(self):
        with open(os.path.join(helpers.ROOT, "assets", "labels.tsv"), encoding="utf-8") as fh:
            for ln in fh:
                if ln.strip() and not ln.startswith("#"):
                    self.assertEqual(len([c for c in ln.rstrip("\n").split("\t") if c]), 3, ln)
        self.init("--language", "th")
        self.add("host", {"host": "x", "role": "r", "os": "o", "os_family": "linux", "status": "unknown",
                          "level": "reported", "said_by": "ก"})
        self.accept()
        self.assertIn("ต้องถือว่าผู้บุกรุกอาจได้สิทธิ์ผู้ดูแลระบบแล้ว", self.md())

    def test_privilege_not_known_reads_as_admin_not_excluded(self):
        self.sample()
        self.assertIn("administrator rights of the intruder are not excluded", self.md())

    def test_a_value_that_slipped_in_is_masked(self):
        self.sample()
        self.tamper(lambda d: d["chain"][0].update(statement="used " + helpers.fake_secret()))
        self.assertNotIn("kQkQ", self.md())
        self.assertNotIn("kQkQ", self.brief("derive"))

    def test_a_claimed_eviction_is_a_claim(self):
        self.sample()
        self.assertEqual(self.load()["hosts"][0]["eviction_claim"]["level"], "reported")
        self.assertIn("a claim, not evidence", self.md())


class Golden(helpers.Case):
    def test_the_stored_sample_is_a_brief_of_this_format(self):
        """The sample other skills test their reader with still passes this release's rules."""
        with open(os.path.join(helpers.HERE, "golden", "incident-brief-1.json"), encoding="utf-8") as fh:
            d = json.load(fh)
        self.sample()
        have = self.load()
        self.assertEqual(sorted(d), sorted(have))
        for name in ("hosts", "chain", "claims", "indicators", "items", "approvals", "sources"):
            self.assertEqual(sorted(d[name][0]), sorted(have[name][0]), name)
        self.assertEqual([{k: i[k] for k in i} for i in d["items"]], have["items"])


if __name__ == "__main__":
    unittest.main()
