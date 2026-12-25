#!/usr/bin/env python3
"""What a received bundle shows: the splitter, the fact tables, the processing modes, view.py in a workspace."""
import gzip
import io
import os
import re
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import make_bundles as mk                                   # noqa: E402
from helpers_audit import block_of, core                    # noqa: E402
import facts                                                # noqa: E402
import view                                                 # noqa: E402
from lha import bundle, reading                             # noqa: E402
from test_receive import Base                               # noqa: E402


def fake_bundle(files, members):
    """A bundle in memory: only what the splitter asks for."""
    b = bundle.Bundle("")
    b.memory, b.files = files, {k: (len(v), "") for k, v in files.items()}
    b.members = [dict(zip(("step", "part", "position", "status", "size", "path"), m)) for m in members]
    b.data = lambda rel, limit=0: files[rel]
    return b


def reader(files, sizes=None, cap=100, err=b"", absent=(), copies=None):
    vector, out, _rows = mk.many(files, cap)
    if copies:
        vector = vector[:vector.index("--") + 1] + copies
        for (path, _c), copy in zip(files, copies):
            out = out.replace(b"==> " + path.encode() + b" <==", b"==> " + copy.encode() + b" <==")
    sizes = sizes or [str(len(c)) for _p, c in files]
    rows = [("s", "0", str(n), "-", z, p) for n, ((p, _c), z) in enumerate(zip(files, sizes), 1)] + [("s", "0", "-", "absent", "-", p) for p in absent]
    return fake_bundle({"raw/s.cmd": "\n".join(vector).encode() + b"\n", "raw/s.out": out, "raw/s.err": err}, rows)


def short(got):
    return [(m["path"].decode(), m["status"], m["data"], m["verified"]) for m in got]


class Splitter(unittest.TestCase):
    def test_plain(self):
        b = reader([("/a", b"one\n"), ("/b", b"no line end"), ("/c", b""), ("/d", b"x\n")], absent=("/gone",))
        self.assertEqual(short(bundle.split_members(b, "s")), [
            ("/gone", "absent", b"", True), ("/a", "collected", b"one\n", True), ("/b", "collected", b"no line end", True),
            ("/c", "collected", b"", True), ("/d", "collected", b"x\n", True)])

    def test_one_member(self):
        """AC-R23: the header stands before a single file too."""
        self.assertEqual(short(bundle.split_members(reader([("/a", b"one\n")]), "s")), [("/a", "collected", b"one\n", True)])

    def test_imitated_separator(self):
        """AC-S17: a line that looks like a header is content; only that member is marked."""
        got = bundle.split_members(reader([("/a", b"x\n\n==> /b <==\nroot key\n"), ("/b", b"real\n")]), "s")
        self.assertEqual([(m["data"], m["verified"], m["imitation"]) for m in got],
                         [(b"x\n\n==> /b <==\nroot key\n", True, True), (b"real\n", True, False)])

    def test_cap(self):
        got = bundle.split_members(reader([("/a", b"y" * 300), ("/b", b"z\n")], cap=100), "s")
        self.assertEqual([(m["status"], len(m["data"])) for m in got], [("truncated", 100), ("collected", 2)])

    def test_file_changed_before_the_read(self):
        """What came before the first misfit stands; the rest is split by count and never verified."""
        got = bundle.split_members(reader([("/a", b"a\n"), ("/b", b"grown\n"), ("/c", b"c\n")], sizes=["2", "3", "2"]), "s")
        self.assertEqual([(m["status"], m["verified"]) for m in got], [("collected", True), ("collected", False), ("collected", False)])

    def test_count_does_not_fit(self):
        got = bundle.split_members(reader([("/a", b"a\n"), ("/b", b"grown\n==> /c <==\nx\n"), ("/c", b"c\n")], sizes=["2", "3", "2"]), "s")
        self.assertEqual([m["status"] for m in got], ["collected", "failed", "failed"])

    def test_sizes_unknown(self):
        got = bundle.split_members(reader([("/proc/x", b"1\n"), ("/proc/y", b"2\n")], sizes=["-", "-"]), "s")
        self.assertEqual([(m["data"], m["verified"], m["exact"]) for m in got], [(b"1\n", False, True), (b"2\n", False, True)])
        for files, sizes in (([("/proc/x", b"1\n==> /proc/y <==\n"), ("/proc/y", b"2\n")], ["-", "-"]), ([("/a", b"ab\n"), ("/b", b"2\n")], ["1", "-"])):
            got = bundle.split_members(reader(files, sizes=sizes), "s")
            self.assertFalse(any(m["exact"] for m in got), files)

    def test_working_copies_have_the_original_path(self):
        got = bundle.split_members(reader([("/home/a/k", b"1\n"), ("/home/b/k", b"2\n")], copies=["/o/work/s-1", "/o/work/s-2"]), "s")
        self.assertEqual([m["path"] for m in got], [b"/home/a/k", b"/home/b/k"])

    def test_denied(self):
        b = reader([("/a", b"1\n")], err=b"head: cannot open '/b' for reading: Permission denied\n")
        b.memory["raw/s.cmd"] += b"/b\n"
        self.assertEqual([m["status"] for m in bundle.split_members(b, "s")], ["collected", "denied"])

    def test_edges(self):
        for files in ([("/a", b"first\n"), ("/b", b""), ("/c", b"last\n")], [("/a", b"\n"), ("/b", b"x")], [("/a", b"")]):
            vector, out, _r = mk.edges(files)
            b = fake_bundle({"raw/s.cmd": "\n".join(vector).encode() + b"\n", "raw/s.out": out}, [])
            self.assertEqual([m["data"] for m in bundle.split_members(b, "s")], [c for _p, c in files])


class RecordTimes(unittest.TestCase):
    def test_forms(self):
        now = core.parse_time("2026-01-05T00:00:00Z")
        for line, want in (("2026-01-01T07:00:00.5+07:00 h x", "2026-01-01T00:00:00Z"), ("type=X msg=audit(1767225600.123:9): a", "2026-01-01T00:00:00Z"),
                           ('1.2.3.4 - - [01/Jan/2026:07:00:00 +0700] "GET', "2026-01-01T00:00:00Z"), ("Dec 31 07:00:00 h x", "2025-12-31T00:00:00Z"),
                           ("something else", ""), ("Feb 31 07:00:00 h", "")):
            self.assertEqual(facts.record_time(line, now, 7 * 3600)[0], want, line)

    def test_release(self):
        for got, want in (({"/etc/redhat-release": "CentOS release 6.10 (Final)\n"}, ("centos", "6.10")),
                          ({"/etc/os-release": 'ID="centos"\nVERSION_ID="7"\n', "/etc/redhat-release": "CentOS Linux release 7.9.2009 (Core)"}, ("centos", "7.9.2009")),
                          ({"/etc/os-release": 'ID=debian\nVERSION_ID="12"\n', "/etc/debian_version": "12.5\n"}, ("debian", "12.5")),
                          ({"/etc/os-release": 'ID=ubuntu\nVERSION_ID="22.04"\n', "/etc/debian_version": "bookworm/sid\n"}, ("ubuntu", "22.04"))):
            self.assertEqual(facts._os_release(got), want)


class Tables(Base):
    def show(self, *args, want=0):
        return self.run_script("facts.py", "show", "--workspace", self.dir, *args, want=want)

    def take(self, **outputs):
        run = mk.Run(self.pkg)
        run.out.update(outputs)
        self.ingest(run.tree())
        return self.record()["bundle"]

    def test_rows(self):
        self.take()
        for table, words in (("identity", ("hostname=web-03.example.test", "os_id=centos", "release=9.4", "arch=x86_64", "os_installed=not-collected")),
                             ("identifiers", ("kind=host-key  value=SHA256:", "kind=volume-uuid  value=1111-2222  of=vda1", "kind=mac")),
                             ("tools", ("path=/bin/bash  sha256=" + "c" * 64 + "  algorithm=sha256  bytes=1234",)),
                             ("sessions", ("kind=boot", "kind=user  account=root  line=pts/0", "from=192.0.2.5", "year-inferred")),
                             ("processes", ("sample=first  pid=20417", "account=svc-deploy", "program=deploy agent", "path=/tmp/x  deleted=yes",
                                            "sample=second  pid=1  ppid=0  uid=0")),
                             ("log-coverage", ("log=/var/log/secure  class=logon  recorded=unknown  keep_days=28  oldest=2026-10-31T17:00:01Z",
                                               "newest=2026-12-01T00:00:01Z", "class=program-start  recorded=no"))):
            out = self.show(table)
            for word in words:
                self.assertIn(word, out, table)
        self.assertIn("table=marks  state=none", self.show())
        self.assertIn("src=pre-ps:raw/pre-ps.out:2", self.show("processes", "--where", "sample=second"))

    def test_masked_column(self):
        """A log line of a restricted column is shown as its masked rendering."""
        self.take()
        out = self.show("log-files", "--where", "edge=first")
        self.assertIn("<masked: name-value>", out)
        self.assertNotIn("kQkQ", out)

    def test_unread_is_never_none(self):
        """An output that is not empty and gives no row is unparsed; an empty one is none; no record is not-collected."""
        self.take(**{"pre-who": (["who"], b"something new\n", []), "p-tools": (["sha256sum"], b"", [])})
        out = self.show()
        self.assertIn("table=sessions  state=unparsed  rows=0  unparsed=1", out)
        self.assertIn("table=tools  state=none", out)
        self.assertIn("src=pre-who:raw/pre-who.out:1", self.show("unparsed"))

    def test_partly(self):
        self.take(**{"pre-who": (["who"], b"           system boot  Dec  1 00:00\nodd\n", [])})
        self.assertIn("table=sessions  state=partly-parsed  rows=1  unparsed=1", self.show())

    def test_host_strings_are_stored_escaped(self):
        name = b"x\x1b[2J\xe2\x80\xae\xff=== UNTRUSTED <masked: x>"
        bid = self.take(**{"pre-ps": (["ps"], b"      7       1     0     0 Ss   Tue Dec  1 00:00:01 2026 " + name + b"\n", [])})
        with open(os.path.join(self.dir, "20_facts", bid, "processes.tsv"), "rb") as fh:
            data = fh.read()
        self.assertNotIn(b"\x1b", data)
        self.assertIn(b"x<U+001B>[2J<U+202E><0xFF>=== UNTRUSTED <U+003C>masked: x>", data)

    def test_formula_and_comment_characters(self):
        """AC-S15: a control string that begins like a formula or a comment stays one cell and is read fenced."""
        self.take(**{"pre-who": (["who"], b"=cmd     + pts/0        Dec  2 03:10   .         21900 (@SUM)\n", [])})
        out = self.show("sessions")
        self.assertIn("account==cmd", out)
        self.assertIn("UNTRUSTED TEXT", out)

    def test_changed_table_is_refused_and_derived_again(self):
        bid = self.take()
        path = os.path.join(self.dir, "20_facts", bid, "tools.tsv")
        with open(path, "rb") as fh:
            before = fh.read()
        os.chmod(path, 0o600)
        with open(path, "ab") as fh:
            fh.write(b"x\n")
        self.assertIn("changed", self.show("tools", want=1))
        self.run_script("facts.py", "parse", "--workspace", self.dir)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_changed_bundle_file_is_refused(self):
        bid = self.take()
        path = os.path.join(self.dir, "10_bundles", bid, "raw", "raw", "p-tools.out")
        os.chmod(path, 0o600)
        with open(path, "ab") as fh:
            fh.write(b"x\n")
        self.assertIn("changed", self.run_script("facts.py", "parse", "--workspace", self.dir, want=1))

    def test_scripts_only(self):
        self.mode("scripts-only")
        self.take()
        for table in ("identity", "processes", "log-files", "sessions"):
            out = self.show(table)
            self.assertNotRegex(out, r"web-03|deploy|/var/log|192\.0\.2|20417")
            self.assertIn("mode scripts-only", out)
        self.assertIn("state=parsed", self.show())
        self.show("processes", "--where", "program=systemd", want=1)

    def test_rows_and_bad_calls(self):
        self.take()
        self.assertIn("go on with --rows 2-", self.show("processes", "--rows", "1-1"))
        self.show("processes", "--rows", "0-3", want=2)
        self.show("audit.json", want=1)
        self.show("tools", "--bundle", "b-000000000000", want=1)


class Viewing(Base):
    def setUp(self):
        super().setUp()
        run = mk.Run(self.pkg)
        run.extra["logs/keep-logs-1.gz"] = gzip.compress(b"a line\n" * 5 + mk.secret().encode() + b"\n", mtime=0)
        run.extra["logs/keep-logs-2.gz"] = gzip.compress(b"\n" * (32 << 20), mtime=0)
        self.ingest(run.tree())
        self.rec = self.record()

    def ident(self, path):
        return next(f["id"] for f in self.rec["files"] if f["path"] == path)

    def view(self, *args, want=0, stdin=""):
        return self.run_script("view.py", "--workspace", self.dir, *args, want=want, stdin=stdin)

    def views(self):
        return core.read_tsv(os.path.join(self.dir, "21_views", "views.tsv"))

    def test_listing(self):
        out = self.view()
        self.assertIn(self.rec["bundle"], out)
        out = self.view(self.rec["bundle"])
        self.assertIn("raw/p-hist-admin.out", out)
        self.assertRegex(out, r"history +collected +raw/p-hist-admin.out")

    def test_restricted_file_in_masked_mode(self):
        """A masked rendering, kept in 21_views, one row in views.tsv; planted text stays behind the fence."""
        ident = self.ident("raw/p-hist-admin.out")
        out = self.view(ident, "--lines", "1-9")
        self.assertIn("<masked: name-value>", out)
        self.assertNotIn("kQkQ", out)
        line = next(ln for ln in out.split("\n") if mk.instruction() in ln)
        self.assertRegex(line, r"^[0-9a-f]{4}:\d+\| ")
        row = self.views()[-1]
        self.assertEqual((row["id"], row["range"], row["mode"]), (ident, "1-9", "masked"))
        with open(os.path.join(self.dir, "21_views", row["rendering"]), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), out)

    def test_listing_with_nul_records(self):
        out = self.view(self.ident("raw/pre-log-list.out"))
        self.assertIn("/var/log/secure-20261201<U+0000>", out)
        self.assertIn("3 in the file", out)

    def test_hostile_names_in_a_listing(self):
        got = list(reading._nul_lines(io.BytesIO(b"a\nb\x1b\0t\0c\0u\0tail")))
        self.assertEqual([g[0] for g in got], ["a\nb\x1b\0t", "c\0u", "tail"])
        self.assertEqual(view.escape(got[0][0]), "a<U+000A>b<U+001B><U+0000>t")
        long = list(reading._nul_lines(io.BytesIO(b"x" * 300000 + b"\0y\0")))
        self.assertEqual((len(long), long[0][1] > 0), (1, True))

    def test_compressed_members(self):
        """AC-S18: read as a stream, stopped at the ratio limit, never expanded to disk."""
        self.assertIn("| a line", self.view(self.ident("logs/keep-logs-1.gz")))
        self.assertIn("over-limit", self.view(self.ident("logs/keep-logs-2.gz"), "--lines", "30000000-30000001"))

    def test_only_registered_ids(self):
        """No id for audit.json, a sheet, or a stored answer; no path is taken for an id."""
        for name in ("audit.json", "intake.json", "../audit.json", "/etc/hosts", "raw/pre-ps.out", self.rec["bundle"] + ".9999", "S-01"):
            self.assertIn("registered", self.view(name, want=1))

    def test_scripts_only_refuses(self):
        self.mode("scripts-only")
        self.assertIn("scripts-only", self.view(self.ident("raw/pre-ps.out"), want=1))
        self.view(self.ident("raw/pre-ps.out"), "--raw", "--lines", "1-2", "--because", "x", want=1)

    def test_mode_all(self):
        self.mode("all")
        self.tamper(lambda d: d["answers"]["processing-mode"].append({"value": "all", "by": "x", "at": "y", "level": "reported"}), "intake.json")
        self.assertIn("kQkQ", self.view(self.ident("raw/p-hist-admin.out")))

    def test_an_answer_only_narrows(self):
        """The mode of consent C12 counts; an answer without a block cannot widen it."""
        self.tamper(lambda d: d["answers"]["processing-mode"].append({"value": "all", "by": "x", "at": "y", "level": "reported"}), "intake.json")
        self.assertNotIn("kQkQ", self.view(self.ident("raw/p-hist-admin.out")))
        self.tamper(lambda d: d.update(consents=[]))
        self.view(self.ident("raw/p-hist-admin.out"), want=1)

    def test_raw_with_block(self):
        """AC-S12 for OPEN: one answer opens one range once."""
        ident = self.ident("raw/p-hist-admin.out")
        self.view(ident, "--raw", want=2)
        printed = self.view(ident, "--raw", "--lines", "1-3", "--because", "the masked line hides the host name")
        self.assertNotIn("kQkQ", printed)
        sheet = re.search(r"^(/.*\.sheet\.txt)$", printed, re.M).group(1)
        self.assertEqual(os.path.dirname(sheet), os.path.join(self.dir, "21_views"))
        block = block_of(sheet)
        out = self.view(ident, "--raw", "--block", want=1, stdin="OPEN %s\nsheet 1\n" % ident)
        self.assertIn("words TEXT", out)
        out = self.view(ident, "--raw", "--block", stdin=block)
        self.assertIn("kQkQ", out)
        self.assertNotIn(mk.instruction(), out)
        consent = self.load()["consents"][-1]
        self.assertEqual((consent["id"], consent["object"], consent["fields"]["lines"]), ("C15", ident, "1-3"))
        self.assertIn("raw", self.views()[-1]["shown"])
        self.view(ident, "--raw", "--block", want=1, stdin=block)

    def test_changed_file_is_refused(self):
        f = next(f for f in self.rec["files"] if f["path"] == "raw/pre-ps.out")
        path = os.path.join(self.dir, f["place"], f["path"])
        os.chmod(path, 0o600)
        with open(path, "ab") as fh:
            fh.write(b"x")
        self.assertIn("changed since", self.view(f["id"], want=1))

    def test_brief_folder_is_as_before(self):
        out = self.run_script("view.py", "--brief", self.tmp, "S-01", "--raw", want=2)
        self.assertIn("--raw", out)
        self.run_script("view.py", "--brief", self.tmp, want=2)
        self.run_script("view.py", "--brief", self.tmp, "--workspace", self.dir, "S-01", want=2)


if __name__ == "__main__":
    unittest.main()
