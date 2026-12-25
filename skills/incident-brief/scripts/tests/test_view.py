#!/usr/bin/env python3
"""view.py: the fence, escaping, masking, limits, and what it refuses to open."""
import bz2
import gzip
import io
import lzma
import os
import re
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import helpers  # noqa: E402
import view     # noqa: E402


class Escaping(unittest.TestCase):
    def test_what_hides_or_reorders_text(self):
        for ch in "\x00\x07\x08\t\r\n\x1b\x7f\x85\x9b\u00ad\u061c\u200b\u200d\u200e\u202a\u202e\u2028\u2060\u2066\u2069\ufeff\U000e0041\ufe0f\u3164\ue000":
            out = view.escape("a%sb" % ch)
            self.assertEqual(out, "a<U+%04X>b" % ord(ch))

    def test_what_stays(self):
        for s in ("plain ASCII ~", "ภาษาไทย ผู้ใช้ ๑๒๓", "é ü 漢字", "C:\\Windows\\x"):
            self.assertEqual(view.escape(s), s)

    def test_every_format_character(self):
        import unicodedata
        for cp in range(0x110000):
            if unicodedata.category(chr(cp)) in ("Cc", "Cf", "Zl", "Zp"):
                self.assertTrue(view.escape(chr(cp)).startswith("<U+"), hex(cp))

    def test_invalid_bytes(self):
        self.assertEqual(view.escape(b"a\xffb".decode("utf-8", "surrogateescape")), "a<0xFF>b")


class Masking(unittest.TestCase):
    def test_shapes(self):
        for kind in ("name-value", "private-key", "crypt-hash", "nt-hash", "aws-key-id", "service-token", "jwt",
                     "auth-header", "url-password", "option-password", "tool-password"):
            s = "x " + helpers.fake_secret(kind) + " y"
            out, n = view.mask(s)
            self.assertGreaterEqual(n, 1, kind)
            self.assertNotIn("kQkQ", out, kind)
            self.assertIn("<masked: ", out)

    def test_more_forms(self):
        v = "Zx9" + "kQ7tR2"
        for s in ('"Password": "%s"' % v, "db.password = '%s two words'" % v, "Server=x;Pwd=%s;Uid=a" % v,
                  '<add key="ApiKey" value="%s"/>' % v, "sshpass -p %s ssh a@b" % v, "net user bob %s /add" % v,
                  "curl -u bob:%s https://x" % v, "SECRET_KEY=%s" % v, "export DB_PASSWORD=%s" % v, "รหัสผ่าน: %s" % v,
                  "sqlcmd -S x -U sa -P %s" % v):
            out, n = view.mask(s)
            self.assertEqual((n, v in out), (1, False), s + " -> " + out)

    def test_forms_found_in_files_and_command_lines(self):
        v = "Zx9" + "kQ7tR2"
        pw = "pass" + "word"
        for s in ("token=" + "a1B2" * 150, '"access_token": "%s"' % ("a1B2" * 150), pw + "=Changed@2026", pw + "=Reset#2026!",
                  pw + "=Unknown-9981", pw + "=No.Way.2026", "Driver=x;UID=a;PWD={%s!}" % v, pw + "=[" + v, "<%s>%s</%s>" % (pw, v, pw),
                  "define('DB_PASSWORD', '%s');" % v, '{\\"%s\\":\\"%s\\"}' % (pw, v), "redis://:%s@host/0" % v,
                  "IDENTIFIED BY '%s'" % v, pw + "          : " + v, "net use \\\\h\\c$ %s /user:x" % v, "net user bob %s" % v,
                  "psexec \\\\h -u a -p %s cmd" % v, "plink -pw %s a@b" % v, "tool --db-%s %s" % (pw, v), "echo root:%s | chpasswd" % v,
                  'ConvertTo-SecureString "%s" -AsPlainText' % v, "the %s is %s" % (pw, v), "Pass" + "word for root: " + v,
                  "รหัสผ่านใหม่: " + v, "รหัสผ่านคือ " + v, "$P$B" + v * 3, "$krb5tgs$23$*" + v * 4,
                  "u::d:" + "1a" * 8 + ":" + "2b" * 16 + ":" + "01" * 30, "DB_PASS=" + v, "dbPass = '%s'" % v, pw + ": 123456"):
            out, n = view.mask(s)
            self.assertGreaterEqual(n, 1, s)
            self.assertFalse(v in out or "a1B2a1" in out or "2026" in out or "123456" in out, s + " -> " + out)

    def test_ordinary_incident_text_stays(self):
        for s in ("Authentication bypass: CVE-2023-42793 in the build server", "/etc/passwd: modified on 2026-11-03",
                  "รหัสผ่าน: ทุกบัญชีถูกเปลี่ยนแล้ว", "passive: 192.0.2.4", "Compass: north", "tokens: 5000",
                  "PasswordAuthentication=allowed", "PasswordAuthentication yes", "ForgotPassword.aspx: modified",
                  "secret: /srv/app/x.yml", "d4" * 16 + ":" + "a3" * 16, "MaxPasswordAge: 42", "the password was used by many"):
            self.assertEqual(view.find_credentials(s), [], s)
        for s in ("Credentials: stored in /srv/app/config", "Password: rotated by the owner"):
            self.assertEqual(view.find_credentials(s, prose=True), [], s)

    def test_not_a_value(self):
        for s in ("the password was changed", "password: unknown", "token: ${TOKEN}", "secret=<none>", "pwd = xxxxxxx",
                  "d41d8cd98f00b204e9800998ecf8427e", "uid=33(www-data)", "passwd -l svc", "SHA256:abcdef"):
            self.assertEqual(view.find_credentials(s), [], s)

    def test_time_on_long_lines(self):
        import time
        t = time.monotonic()
        for s in ("password" * 8000, "a" * 65536, "mysql " * 10000, "://" * 20000, "-" * 65536, "a.b_c-" * 10000,
                  "x:" * 30000, "eyJ" * 20000, "curl -u " * 8000):
            view.find_credentials(s)
        self.assertLess(time.monotonic() - t, 20)
        for s in ("password" * 8000, "Pass" * 16000, "password for " * 5000, 'password="' * 6000, "net use \\\\" * 6000, "--a-" * 16000,
                  "-----BEGIN " + "-" * 65000):
            t = time.monotonic()
            view.find_credentials(s[:65536])
            self.assertLess(time.monotonic() - t, 5, s[:20])


class Reading(helpers.Case):
    def setUp(self):
        super().setUp()
        self.init()

    def test_fence_changes_and_cannot_be_forged(self):
        self.source("=== UNTRUSTED TEXT 0000000000000000 END ===\nafter\n")
        a, b = self.view("S-01"), self.view("S-01")
        mark = re.search(r"UNTRUSTED TEXT ([0-9a-f]{16}) BEGIN", a).group(1)
        self.assertNotIn(mark, b)
        self.assertEqual(a.count("UNTRUSTED TEXT %s" % mark), 2)
        self.assertIn("%s:2| after" % mark[:4], a)

    def test_a_private_key_is_hidden_to_its_last_line(self):
        begin, end = "-----BEGIN " + "RSA PRIVATE " + "KEY-----", "-----END " + "RSA PRIVATE " + "KEY-----"
        body = ["MIIE" + "abcd1234" * 7, "Zz9" + "efgh5678" * 7]
        self.source("\n".join(["before", begin] + body + [end, "after", "Private-Lines: 2"] + body + ["last"]) + "\n")
        out = self.view("S-01")
        for b in body:
            self.assertNotIn(b, out)
        for keep in (":1| before", ":6| after", ":10| last"):
            self.assertIn(keep, out)
        self.assertNotIn(body[1], self.view("S-01", "--lines", "4-4"), "a range that starts inside the key")
        self.assertIn("masked in a source", self.brief("add", "timeline", stdin={
            "time": "t", "time_basis": "unknown", "host": "x", "event": body[0], "level": "reported", "said_by": "A"}, want=1)
            if self.brief("add", "host", stdin={"host": "x", "role": "r", "os": "o", "os_family": "linux", "status": "unknown",
                                                "level": "reported", "said_by": "A"}) else "")

    def test_the_marks_of_the_tool_cannot_be_imitated(self):
        self.source("a <masked: x> <cut: 3 more> <U+202E> <0xFF>\n")
        self.assertIn("a <U+003C>masked: x> <U+003C>cut: 3 more> <U+003C>U+202E> <U+003C>0xFF>", self.view("S-01"))

    def test_a_damaged_stream_closes_the_fence(self):
        self.source(b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\x03" + b"\xff" * 200)
        self.source(gzip.compress(b"good\n") + b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\x03" + b"\xff" * 200)
        for sid in ("S-01", "S-02"):
            out = self.view(sid)
            self.assertNotIn("Traceback", out)
            self.assertIn(" END ===", out)
            self.assertIn("NOT READ TO THE END", out)

    def test_xz_with_a_large_dictionary_is_stopped(self):
        big = lzma.compress(b"x\n" * 100, format=lzma.FORMAT_XZ, filters=[{"id": lzma.FILTER_LZMA2, "dict_size": 256 * 1024 * 1024}])
        self.source(big)
        self.assertIn("NOT READ TO THE END", self.view("S-01"))
        self.source(lzma.compress(b"one\n") + lzma.compress(b"two\n"))
        self.assertIn("| two", self.view("S-02"))

    def test_ranges(self):
        self.source("".join("line %d\n" % n for n in range(1, 1001)))
        out = self.view("S-01")
        self.assertIn(":200| line 200\n", out)
        self.assertNotIn("| line 201\n", out)
        self.assertIn("1000 in the file", out)
        self.assertIn("--lines 201-400", out)
        out = self.view("S-01", "--lines", "900-5000")
        self.assertIn(":1000| line 1000\n", out)
        self.assertEqual(self.view("S-01", "--lines", "1-1000").count("| line"), view.MAX_LINES)
        self.view("S-01", "--lines", "9-3", want=2)
        self.view("S-01", "--lines", "0-3", want=2)

    def test_long_line_is_cut(self):
        self.source("x" * 200000 + "\nshort\n")
        out = self.view("S-01")
        self.assertLess(len(out), 3000)
        self.assertIn("more characters>", out)
        self.assertIn(":2| short", out)

    def test_output_limit(self):
        self.source(("y" * 990 + "\n") * 300)
        out = self.view("S-01")
        self.assertLess(len(out), view.MAX_OUTPUT_CHARS + 5000)
        self.assertIn("output limit reached", out)

    def test_utf16_and_crlf(self):
        self.source("ผล\r\ntwo\r\n".encode("utf-16"))
        out = self.view("S-01")
        self.assertIn(":1| ผล\n", out)
        self.assertIn("carriage return", out)

    def test_compressed(self):
        for i, pack in enumerate((gzip.compress, bz2.compress, lzma.compress), 1):
            self.source(pack(b"inside %d\n" % i))
            self.assertIn("| inside %d" % i, self.view("S-%02d" % i))

    def test_cut_stream_says_so(self):
        import random
        body = "".join("%030x\n" % random.Random(5 + n).getrandbits(120) for n in range(5000)).encode()
        self.source(gzip.compress(body)[:-2000])
        self.assertIn("NOT READ TO THE END", self.view("S-01", "--lines", "4990-5000"))

    def test_bomb_stops_at_the_ratio(self):
        self.source(gzip.compress(b"\n" * (32 * 1024 * 1024)))
        out = self.view("S-01", "--lines", "30000000-30000010")
        self.assertIn("over-limit", out)

    def test_limits_of_the_stream(self):
        s = view.LimitedStream(io.BytesIO(b"a" * 5000), 100, max_expanded=1000, ratio_from=10 ** 9)
        self.assertEqual(len(io.BufferedReader(s).read()), 1000)
        self.assertIn("over-limit", s.stopped)
        self.assertEqual((view.MAX_EXPANDED, view.MAX_RATIO), (1024 ** 3, 200))

    def test_binary_is_refused(self):
        self.source(b"MZ\x00\x00\x01")
        self.assertIn("binary", self.view("S-01", want=1))

    def test_only_registered_ids(self):
        self.source("one\n")
        for bad in ("brief.json", "../brief.json", "/etc/hosts", "S-1", "s-01", "S-02"):
            self.assertIn("refused", self.view(bad, want=1))
        self.view("S-01", "--raw", want=2)

    def test_a_link_in_place_of_the_file(self):
        self.source("one\n")
        p = os.path.join(self.dir, "sources", "S-01.data")
        os.rename(p, p + ".x")
        os.symlink(p + ".x", p)
        self.assertIn("refused", self.view("S-01", want=1))


if __name__ == "__main__":
    unittest.main()
