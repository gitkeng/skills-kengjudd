#!/usr/bin/env python3
"""One case for each fault the second review found."""
import gzip
import json
import os
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import helpers  # noqa: E402
import view     # noqa: E402

PW = "pass" + "word"
SECRET = "Summer" + "2026!"
HOST = {"host": "a", "role": "r", "os": "o", "os_family": "linux", "status": "confirmed", "level": "reported", "said_by": "A"}
BEGIN, END = "-----BEGIN " + "RSA PRIVATE KEY-----", "-----END " + "RSA PRIVATE KEY-----"
BODY = "MIIE" + "abcd1234" * 7


class Erase(helpers.Case):
    def text(self):
        return json.dumps(self.load(), ensure_ascii=False)

    def test_a_store_of_a_host(self):
        self.init()
        store = lambda name: dict(HOST, credential_stores=[{"store": name, "level": "reported", "said_by": "A"}])   # noqa: E731
        self.add("host", store("/srv/app (Summerholiday)"))
        self.accept()
        self.add("host", store("/srv/app"), "--replace", "a", "--why", "it held a value")
        self.accept("--note", "corrected")
        self.assertIn("Summerholiday", self.text())
        self.add("claim", {"host": "a", "by": "x", "what": "w", "said_by": "A", "artefact": {"kind": "account", "id": "u"}})
        self.brief("add", "host", "--erase-old", "a", "--why", "it held a value")
        self.assertNotIn("Summerholiday", self.text())
        self.assertEqual(self.load()["hosts"][0]["credential_stores"][0]["store"], "/srv/app")
        self.accept("--note", "erased")
        self.assertNotIn("Summerholiday", self.text())
        self.assertEqual(self.rules(), set())

    def test_a_whole_host(self):
        self.init()
        self.add("host", [dict(HOST, credential_stores=[{"store": "/x (Summerholiday)", "level": "reported", "said_by": "A"}]),
                          dict(HOST, host="b")])
        self.accept()
        self.brief("add", "host", "--withdraw", "a", "--erase", "--why", "x")
        self.assertNotIn("Summerholiday", self.text())
        self.accept("--note", "gone")
        self.assertNotIn("Summerholiday", self.text())

    def test_an_indicator_leaves_its_item_alone(self):
        self.sample()
        before = [i["id"] for i in self.load()["items"]]
        self.brief("add", "indicator", "--withdraw", "I-001", "--erase", "--why", "x")
        self.accept("--note", "indicator")
        self.assertEqual([i["id"] for i in self.load()["items"]], before)

    def test_one_thing_at_a_time(self):
        self.sample()
        self.brief("add", "claim", "--withdraw", "CL-01", "--replace", "CL-02", "--why", "x", want=2)
        self.brief("add", "claim", "--erase-old", "CL-01", "--why", "x", want=1)


class Keys(helpers.Case):
    def setUp(self):
        super().setUp()
        self.init()

    def test_a_mentioned_header_hides_nothing_after_it(self):
        self.source("id_rsa starts with %s and is readable.\nweb-03\nPrivate-Lines: 99999\nweb-03 again\n" % BEGIN)
        out = self.view("S-01")
        self.assertIn(":2| web-03", out)
        self.assertIn(":4| web-03 again", out)
        self.add("host", dict(HOST, host="web-03"))

    def test_two_keys_on_one_line(self):
        self.source("\n".join([BEGIN, BODY, END + BEGIN, BODY, END, "after"]) + "\n")
        out = self.view("S-01")
        self.assertNotIn(BODY, out)
        self.assertIn(":6| after", out)

    def test_a_key_with_text_around_its_lines(self):
        self.source("\n".join(["x " + BEGIN, "12:01 log " + BODY, "12:02 log " + BODY, "12:03 log " + END, "after " + BODY[:8]]) + "\n")
        out = self.view("S-01")
        self.assertNotIn(BODY, out)
        self.assertIn("after", out)

    def test_ssh2(self):
        out, n = view.mask("---- BEGIN " + "SSH2 ENCRYPTED PRIVATE KEY ----")
        self.assertEqual(n, 1, out)


class Words(helpers.Case):
    def setUp(self):
        super().setUp()
        self.init()

    def test_a_plain_word_in_a_source_blocks_nothing(self):
        self.source("define('DB_PASSWORD', 'wordpress');\n%s=postgres\n" % PW)
        self.add("host", dict(HOST, role="wordpress site", os="postgresql 14"))

    def test_a_value_is_found_in_every_kind_of_source(self):
        self.add("host", HOST)
        line = "%s=%s\n" % (PW, SECRET)
        row = {"time": "t", "time_basis": "unknown", "host": "a", "event": "used " + SECRET, "level": "reported", "said_by": "A"}
        for n, (data, extra) in enumerate(((gzip.compress(line.encode()), ()), (line.encode("utf-16"), ()), (line, ("--reference",))), 1):
            self.source(data, "host", *extra)
            self.assertIn("(S-%02d line 1)" % n, self.add("timeline", row, want=1))
            self.brief("add-source", "--withdraw", "S-%02d" % n, "--why", "next")

    def test_prose(self):
        for s in ("The web shell was identified by the SOC", "ran net user and net group", "net user tmpadm created a local account",
                  "The password is SHA-256 hashed", "The token was JWT-based", "did not pass: HTTP 403", "Secret: CWE-798 in the code",
                  "รหัสผ่านเป็น SHA-256 ในตาราง users", "รหัสผ่าน: svc_app และ svc_backup ถูกเปลี่ยนแล้ว",
                  "เปลี่ยนรหัสผ่าน : 2026-11-20 โดยทีม Network", "รีเซ็ตรหัสผ่าน: administrator ของ web-03 แล้ว"):
            self.assertEqual(view.find_credentials(s, prose=True), [], s)
        self.assertEqual(view.mask("identified as China Chopper")[1], 0)

    def test_real_passwords_in_sentences(self):
        for s in ("รหัสผ่านใหม่คือ %s", "รหัสผ่าน root คือ %s", "the password for root is %s", "password is: %s", "the root password was %s",
                  "CREATE USER x IDENTIFIED BY %s", "IDENTIFIED BY '%s'"):
            for prose in (True, False):
                self.assertNotIn(SECRET, view.mask(s % SECRET, prose)[0], s)

    def test_an_invisible_character_in_a_path(self):
        self.assertEqual(view.escape("/var/www/html/\u3164.php"), "/var/www/html/<U+3164>.php")

    def test_the_owner_reads_what_was_accepted(self):
        self.add("host", HOST)
        self.add("claim", {"host": "a", "by": "x", "what": "reset the password: administrator of web-03", "said_by": "A",
                           "artefact": {"kind": "account", "id": "u"}})
        self.brief("render")
        with open(os.path.join(self.dir, "brief.md"), encoding="utf-8") as fh:
            self.assertNotIn("masked", fh.read())


class Matching(helpers.Case):
    def test_ports_and_accounts(self):
        import brief
        for a, b, same in (("8443/tcp", "tcp/8443", True), ("8443/tcp", "22/tcp", False), ("tcp/53", "udp/53", False), ("443", "tcp/443", True)):
            self.assertEqual(brief.same_port(a, b), same, (a, b))
        for a, b, same in (("DOM\\svc", "svc", True), ("svc@d", "svc", True), ("A\\svc", "B\\svc", False), ("svc", "svc2", False)):
            self.assertEqual(brief.same_account(a, b), same, (a, b))

    def test_a_package_is_no_account(self):
        self.sample(accept=False)
        self.add("chain", {"tactic": "execution", "hosts": ["web-03"], "statement": "s", "level": "confirmed", "sources": ["S-01"],
                           "artefact": {"kind": "package", "id": "nginx"}, "kind": "malware"})
        self.add("authorised", {"host": "web-03", "kind": "account", "value": "nginx", "level": "reported", "said_by": "A",
                                "basis": {"type": "statement", "reference": "r"}})
        self.assertNotIn("the intruder used it", self.brief("derive"))

    def test_an_id_is_not_shared_by_two_linux_paths(self):
        self.init()
        self.add("host", HOST)
        c = {"host": "a", "by": "x", "said_by": "A", "kind": "malware"}
        self.add("claim", dict(c, what="one", artefact={"kind": "file", "id": "/srv/Data/a"}))
        self.accept()
        self.brief("add", "claim", "--withdraw", "CL-01", "--why", "x")
        self.accept("--note", "out")
        self.add("claim", dict(c, what="two", artefact={"kind": "file", "id": "/srv/data/a"}))
        self.accept("--note", "in")
        d = self.load()
        self.assertNotIn([i["id"] for i in d["items"] if i["statement"] == "two"][0], [r["id"] for r in d["retired_items"]])
        self.assertEqual(len(d["retired_items"]), 1)


class Trust(helpers.Case):
    def test_a_list_a_person_wrote_waits_for_the_user(self):
        self.sample(accept=False)
        self.source("tmpadm\n", "person")
        self.add("authorised", {"host": "web-03", "kind": "account", "value": "tmpadm", "level": "reported", "said_by": "contractor",
                                "sources": ["S-03"], "basis": {"type": "statement", "reference": "S-03"}})
        self.assertFalse(self.load()["authorised"][0]["counts"])

    def test_words_of_a_person_stay_that(self):
        self.init()
        self.brief("add-source", "--statement", "--title", "t", "--supplied-by", "B", "--vantage", "person", stdin="hello\n")
        self.brief("add-source", "--correct", "S-01", "--vantage", "off-host", "--why", "x", want=1)

    def test_root_is_not_bounded(self):
        self.sample(accept=False)
        h = dict(self.load()["hosts"][1], adversary_privilege={"value": "user", "level": "confirmed", "sources": ["S-01"]})
        h.pop("eviction_claim")
        self.add("host", h, "--replace", "db-01", "--why", "x")
        self.add("chain", {"tactic": "privilege-escalation", "state": "excluded", "hosts": ["db-01"], "statement": "s",
                           "level": "confirmed", "sources": ["S-02"]})
        self.assertNotIn("privilege-not-bounded", self.rules())
        self.add("chain", {"tactic": "initial-access", "hosts": ["db-01"], "statement": "s", "level": "confirmed", "sources": ["S-01"],
                           "artefact": {"kind": "credential", "id": "root/password"}})
        self.assertIn("privilege-not-bounded", self.rules())

    def test_references_hold(self):
        self.sample(accept=False)
        self.source("other\n")
        self.add("question", {"question": "q", "who_can_answer": "w", "contradicts": ["S-03", "CL-01"]})
        self.assertIn("Q-01", self.brief("add-source", "--withdraw", "S-03", "--why", "x", want=1))
        self.add("chain", {"tactic": "lateral-movement", "from": "web-03", "to": "db-01", "statement": "s", "level": "confirmed",
                           "sources": ["S-01"], "artefact": {"kind": "host-trust", "id": "web-03>nas-9"}}, want=1)

    def test_an_open_end_is_shown(self):
        self.init()
        w = {"what": "w", "level": "reported", "said_by": "A"}
        self.add("window", [dict(w, **{"from": "2026-11-02"}), dict(w, **{"from": "2026-11-03", "to": "2026-11-05"})])
        self.brief("render")
        with open(os.path.join(self.dir, "brief.md"), encoding="utf-8") as fh:
            self.assertIn("2026-11-02 to ?", fh.read())

    def test_validate_reads_only(self):
        self.sample()
        os.unlink(os.path.join(self.dir, ".lock"))
        self.assertEqual(self.rules(), set())
        self.assertFalse(os.path.exists(os.path.join(self.dir, ".lock")))


if __name__ == "__main__":
    unittest.main()
