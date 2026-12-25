#!/usr/bin/env python3
"""receive.py: expect, ingest of good and hostile bundles, identity, the qualifying probe, off-host records, pack-folder."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import make_bundles as mk                                   # noqa: E402
from helpers_audit import HERE, Case, core                  # noqa: E402
from lha import kit                                         # noqa: E402

TAG = "0a1b2c3d-s0"


class Base(Case):
    def setUp(self):
        super().setUp()
        self.init()
        self.fill(expect_hostname=mk.HOST).close()
        self.mode("masked")
        self.pkg = self.issue()

    def mode(self, word):
        self.tamper(lambda d: d["consents"].append({"id": "C12", "scope": "audit", "object": "x", "sheet_serial": 1,
                                                    "taken_at": core.now(), "fields": {"mode": word}}))

    def issue(self, ident="p-" + "1" * 16, **more):
        pkg = mk.build_package(self.dir, ident, **more)
        self.tamper(lambda d: d["packages"].update({ident: {k: v for k, v in pkg.items() if k[0] != "_"}}))
        return pkg

    def send(self, tree, name="b" + TAG, **how):
        path = os.path.join(self.tmp, "in-%d.tar.gz" % len(os.listdir(self.tmp)))
        with open(path, "wb") as fh:
            fh.write(tree if isinstance(tree, bytes) else mk.archive(name, tree, **how))
        return path

    def expect(self, tree=None, want=0, clock=True, tag=TAG, **lines):
        digest = hashlib.sha256(tree["MANIFEST.sha256"]).hexdigest() if tree else None
        rows = dict({"hash": digest or "none", "clock": clock if isinstance(clock, str) else mk.when(-600) if clock else "none", "route": "photo", "by": "Busaba Example",
                     "channel": "ssh-copy encrypts yes"}, **lines)
        return self.run_script("receive.py", "expect", "--workspace", self.dir, "--block", want=want,
                               stdin="EXPECT %s\n" % tag + "".join("%s %s\n" % (k, v) for k, v in rows.items() if v is not None))

    def ingest(self, tree, want=0, *more, **how):
        path = tree if isinstance(tree, str) else self.send(tree, **how)
        return self.run_script("receive.py", "ingest", "--workspace", self.dir, path, *more, want=want)

    def record(self, n=-1):
        got = [p["returned"]["bundle"] for p in self.load()["packages"].values() if p.get("returned")]
        with open(os.path.join(self.dir, "10_bundles", got[n], "intake.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def refused(self, tree, word, **how):
        out = self.ingest(tree, want=1, **how)
        self.assertIn(word, out)
        self.assertFalse(os.listdir(os.path.join(self.dir, "10_bundles")))
        self.assertNotIn("x-evil", out)
        return out


class Expect(Base):
    def test_form_and_flags(self):
        """AC-S05 (c): a value beside a block is refused."""
        out = self.run_script("receive.py", "expect", "--workspace", self.dir)
        self.assertIn("EXPECT " + TAG, out)
        out = self.run_script("receive.py", "expect", "--workspace", self.dir, "--hash", "a" * 64, want=1)
        self.assertIn("only as the block", out)

    def test_the_archive_is_kept_as_it_came(self):
        t = mk.Run(self.pkg).tree()
        self.expect(t)
        self.ingest(t)
        rec = self.record()
        kept = os.path.join(self.dir, rec["archive_kept"])
        with open(kept, "rb") as fh:
            self.assertEqual(hashlib.sha256(fh.read()).hexdigest(), rec["archive_sha256"])
        self.assertEqual(os.stat(kept).st_mode & 0o777, 0o400)

    def test_second_block_is_kept_and_flagged(self):
        """AC-S04: the second block is recorded beside the first and flagged."""
        t = mk.Run(self.pkg).tree()
        self.expect(t)
        self.assertIn("FLAG", self.expect(t))
        self.assertEqual(len([n for n in os.listdir(os.path.join(self.dir, "03_expect")) if n.endswith(".txt")]), 2)
        self.ingest(t)
        self.assertEqual(self.record()["custody_gap"], ["second-expect-block"])

    def test_after_the_bundle_is_there(self):
        """AC-S04: expect is refused when the archive is already in the workspace."""
        t = mk.Run(self.pkg).tree()
        shutil.copy(self.send(t), os.path.join(self.dir, "b%s.tar.gz" % TAG))
        self.assertIn("already", self.expect(t, want=1))
        os.unlink(os.path.join(self.dir, "b%s.tar.gz" % TAG))
        self.ingest(t)
        self.assertIn("expect-refused-bundle-present", self.record()["custody_gap"])

    def test_bad_blocks(self):
        for lines in ({"route": "email"}, {"channel": "pigeon encrypts yes"}, {"channel": "ssh-copy"}, {"hash": "abc"}, {"clock": "yesterday"},
                      {"by": None}, {"hash16": "a b 3"}, {"extra": "x"}, {"by": mk.secret()}):
            self.assertNotIn("kQkQ", self.expect(want=1, **lines))
        self.expect(want=1, tag="ffffffff-s0")

    def test_unencrypted_channel_without_consent(self):
        """AC-S19: the bundle is still received and the record says without consent."""
        t = mk.Run(self.pkg).tree()
        self.assertIn("does not encrypt", self.expect(t, channel="file-share encrypts no"))
        self.ingest(t)
        self.assertEqual(self.record()["channel"], {"name": "file-share", "encrypts": "no", "without_consent": True})


class Good(Base):
    def test_whole_chain(self):
        t = mk.Run(self.pkg, error=2).tree()
        self.expect(t)
        out = self.ingest(t)
        r = self.record()
        self.assertEqual((r["incomplete"], r["custody_gap"], r["stops"], r["problems"]), ([], [], [], []), out)
        self.assertEqual((r["identity"]["class"], r["identity"]["grade"], r["os_release"]), ("same-instance", "soft", "centos 9.4"))
        self.assertEqual((r["real_kernel"], r["clock"]["error_seconds"] in (1, 2, 3), r["clock"]["bracket"]), ("yes", True, "inside"))
        self.assertTrue(r["account"]["same"])
        q = r["qualifying"]
        self.assertEqual((q["counts_against"], q["reached_epilogue"], q["kit_sha256_of_package"]), ([], True, self.pkg["kit_sha256"]))
        self.assertEqual(q["counts"]["of"], 49 + 9 + 22 + 5 + 1)
        self.assertNotIn(mk.instruction(), out)
        self.assertNotIn("deploy", out)
        for f in r["files"]:
            path = os.path.join(self.dir, f["place"], f["path"])
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o400)
        self.assertTrue(any(f["place"].startswith("11_restricted") and f["path"] == "raw/p-hist-admin.out" for f in r["files"]))
        self.assertEqual(self.load()["packages"]["p-" + "1" * 16]["state"], "received")

    def test_plain_tar_pax_and_rewrapped(self):
        for how in ({"packed": False}, {"fmt": tarfile.PAX_FORMAT}):
            t = mk.Run(self.pkg).tree()
            self.expect(t)
            self.ingest(t, **how)
            self.tamper(lambda d: d["packages"]["p-" + "1" * 16].update(state="built", returned=None))
            shutil.rmtree(os.path.join(self.dir, "03_expect"))
            os.makedirs(os.path.join(self.dir, "03_expect"))
            for d in ("10_bundles", "11_restricted"):
                shutil.rmtree(os.path.join(self.dir, d))
                os.makedirs(os.path.join(self.dir, d))

    def test_custody_reasons(self):
        """AC-S05 (a), (b): a hash that was not reported, or came by the bundle's own route."""
        t = mk.Run(self.pkg).tree()
        self.expect(t, route="same-as-bundle")
        self.assertIn("custody-gap: same-route-as-bundle", self.ingest(t))

    def test_no_expect(self):
        self.assertIn("no-expect-block", self.ingest(mk.Run(self.pkg).tree()))
        self.assertIn("clock-unknown", self.record()["qualifiers"])

    def test_hash16_and_none(self):
        t = mk.Run(self.pkg).tree()
        h = hashlib.sha256(t["MANIFEST.sha256"]).hexdigest()
        self.expect(hash=None, hash16="%s %s %d" % (h[:16], h[-16:].upper(), len(t["MANIFEST.sha256"])))
        self.ingest(t)
        self.assertEqual(self.record()["reported_hash"], "match")

    def test_wrong_reported_hash_stops(self):
        self.expect(hash="0" * 64)
        self.refused(mk.Run(self.pkg).tree(), "reported manifest hash")

    def test_replay(self):
        t = mk.Run(self.pkg).tree()
        self.ingest(t)
        self.assertIn("received already", self.ingest(t, want=1))
        self.assertEqual(len(self.load()["packages"]["p-" + "1" * 16]["replays"]), 1)

    def test_load_line_in_both_forms(self):
        """AC-S46: not measured, and measured with waits."""
        run = mk.Run(self.pkg)
        run.gates["load"] = "not-measured"
        self.ingest(run.tree())
        self.assertEqual((self.record()["load"]["measured"], self.record()["load"]["waits"], self.record()["skipped_load"]), (False, [], []))

    def test_load_waits(self):
        """AC-S46, second bundle; the reading of a skipped step is kept."""
        run = mk.Run(self.pkg, status={"p-fds": "skipped (load)"}, note={"p-fds": "load1=9.00 mem-avail-kib=5"})
        run.gates["load"] = "cpus=4 load1=9.42 load-pct=235 mem-avail-kib=6 mem-total-kib=8 over=load psi-cpu=1.00 psi-mem=0.00 psi-io=0.10"
        run.more.append("load-wait before=keep-ju seconds=30 load1=9.42 mem-avail-kib=6")
        self.ingest(run.tree())
        r = self.record()
        self.assertEqual((r["load"]["gate"]["over"], len(r["load"]["waits"]), r["skipped_load"][0]["reading"]), ("load", 1, "load1=9.00 mem-avail-kib=5"))

    def test_withheld(self):
        """AC-S08, the reader's half: withheld outputs are named and nothing is missing."""
        run = mk.Run(self.pkg)
        run.withhold = ["p-hist-admin"]
        self.assertIn("p-hist-admin", self.ingest(run.tree()))
        self.assertEqual((self.record()["incomplete"], list(self.record()["withheld"])), ([], ["raw/p-hist-admin.out"]))

    def test_trial_row(self):
        self.tamper(lambda d: d.update(trial={"group": "g1", "declared_by": "Dara", "confirmed": True}))
        self.ingest(mk.Run(self.pkg).tree())
        rows = core.read_tsv(os.path.join(self.state, "incident-live-host-audit", "tried-on.local.tsv"))
        self.assertEqual((rows[0]["real_kernel"], rows[0]["os_release"]), ("yes", "centos 9.4"))

    def test_log_holds_no_value(self):
        """AC-S14, for this script: ids only."""
        self.expect(by="Busaba Example")
        with open(os.path.join(self.dir, "actions.log"), encoding="utf-8") as fh:
            self.assertNotIn("Busaba", fh.read().split("receive.py")[-1])


class Hostile(Base):
    def bad(self, extra, word, **how):
        self.refused(mk.Run(self.pkg).tree(), word, extra=[extra], **how)

    def test_members(self):
        n = "b" + TAG
        L = tarfile
        for extra, word in ((mk.member("/x-evil", b"x"), "absolute"), (mk.member(n + "/../x-evil", b"x"), "climbs out"),
                            (mk.member(n + "/raw/../../x-evil", b"x"), "climbs out"), (mk.member("C:\\x-evil", b"x"), "absolute"),
                            (mk.member(n + "\\..\\x-evil", b"x"), "climbs out"), (mk.member(n + "/raw/l", kind=L.SYMTYPE, link="/x-evil"), "link"),
                            (mk.member(n + "/raw/h", kind=L.LNKTYPE, link=n + "/STEPS.tsv"), "link"), (mk.member(n + "/raw/d", kind=L.CHRTYPE), "device"),
                            (mk.member(n + "/raw/f", kind=L.FIFOTYPE), "device"), (mk.member(n + "/STEPS.tsv", b"x"), "stands twice"),
                            (mk.member(n + "/steps.TSV", b"x"), "stands twice"), (mk.member(n + "/raw/\uff50re-ps.out", b"x"), "stands twice"),
                            (mk.member("x-evil/a", b"x"), "beside the one bundle folder"), (mk.member(n + "/raw/a/b", b"x"), "deeper"),
                            (mk.member(n + "/x-evil/a", b"x"), "folder that a bundle does not have"),
                            (mk.member(n + "/raw/a\x1b[2J", b"x"), "no runner writes"), (mk.member(n + "/raw/a\u202eb", b"x"), "no runner writes"),
                            (mk.member(n + "/raw/a\nb", b"x"), "no runner writes")):
            with self.subTest(word=word, name=ascii(extra[0].name)):
                self.bad(extra, word)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "x-evil")))

    def test_streams(self):
        t = mk.Run(self.pkg).tree()
        good = mk.archive("b" + TAG, t)
        self.refused(good + b"trailing", "damaged")
        self.refused(good[:-900], "cut")
        self.refused(mk.archive("b" + TAG, t, tail=b"x" * 512), "behind the end")
        self.refused(mk.bomb("b" + TAG, 300 << 20), "beyond the limits")
        self.refused(mk.archive("b" + TAG, t, packed=False)[:9000], "cut")

    def test_too_large_for_the_ticket(self):
        """The ticket's write budgets bound what is taken."""
        pkg = self.issue("p-" + "2" * 16, stage="s1", mode="quick", nonce="77" * 16, max_out_kib=1)
        run = mk.Run(pkg)
        run.extra = {"raw/pre-ps.partial": b"x" * (17 << 20)}
        self.refused(run.tree(), "larger than its ticket", name="b77777777-s1")

    def test_manifest(self):
        def change(f):
            t = mk.Run(self.pkg).tree()
            f(t)
            return t
        self.refused(change(lambda t: t.update({"raw/pre-ps.out": b"x"})), "another hash")
        self.refused(change(lambda t: t.pop("raw/pre-ps.out")), "not in the bundle")
        self.refused(change(lambda t: t.update({"raw/pre-ps.partial": b"x"})), "has no row")
        self.refused(change(lambda t: t.update({"MANIFEST.sha256": t["MANIFEST.sha256"] + b"%s  ../x-evil\n" % (b"a" * 64)})), "climbs out")
        line = lambda t: t["MANIFEST.sha256"].split(b"\n")[0] + b"\n"                                                   # noqa: E731
        self.refused(change(lambda t: t.update({"MANIFEST.sha256": t["MANIFEST.sha256"] + line(t)})), "second time")     # AC-S18

    def test_control_files(self):
        def info(line):
            run = mk.Run(self.pkg)
            run.more.append(line)
            return run.tree()
        for line in ("account2=x", "a line break in a value", "GATE nonsense x", "GATE load cpus=x", "nonce=%s" % ("0" * 32), "GATE timer form=fifo",
                     mk.instruction(), "HOSTCLOCK utc=now"):
            self.refused(info(line), "RUNINFO.txt line")
        self.refused(info("pid=\x1b[2J"), "a byte that no control file has")
        run = mk.Run(self.pkg)
        run.keys["format"] = "lha-bundle/2"
        self.refused(run.tree(), "format")
        run = mk.Run(self.pkg)
        run.steps.insert(5, "k9-none")
        run.templates["k9-none"] = "who"
        self.refused(run.tree(), "for this package")
        t = mk.Run(self.pkg).tree()
        t["STEPS.tsv"] += b"B\t999\tk9-none\t0\twho\tB-01\t1.00\t1\t-\t-\t-\n"
        self.refused(mk.seal(t), "does not have")
        run = mk.Run(self.pkg)
        run.extra = {"WITHHELD.tsv": b"-\t../../x-evil\t5\tyes\tticket\t-\n"}
        self.refused(run.tree(), "climbs out")

    def test_values_of_another_package(self):
        for key, value in (("nonce", "0a1b2c3d" + "f" * 24), ("plan", "0" * 64), ("spec-sha256", "0" * 64), ("stage", "s1")):
            run = mk.Run(self.pkg)
            run.keys[key] = value
            self.refused(run.tree(), "RUNINFO.txt gives another " + key)
        self.refused(mk.Run(self.pkg).tree(), "issued no package", name="bdeadbeef-s0")
        self.refused(mk.Run(self.pkg).tree(), "no bundle", name="out-s0")

    def test_other_kit_opens_a_stop(self):
        run = mk.Run(self.pkg)
        run.keys["kit-sha256"] = "1" * 64
        self.refused(run.tree(), "stop record S-1 is open")
        self.assertEqual(self.load()["stops"]["S-1"]["cause"], "analyst-gate")

    def test_other_runner_opens_a_stop(self):
        pkg = self.issue("p-" + "3" * 16, nonce="88" * 16, runner=b"#!/bin/bash\n")
        run = mk.Run(pkg)
        run.keys["runner-sha256"] = "1" * 64
        self.refused(run.tree(), "runner hash", name="b88888888-s0")

    def test_folder_with_a_link(self):
        path = mk.write_folder(os.path.join(self.tmp, "b" + TAG), mk.Run(self.pkg).tree())
        os.symlink("/etc/hosts", os.path.join(path, "raw", "x-evil.out"))
        self.refused(path, "link")

    def test_windows_shapes(self):
        """Byte-order mark, carriage returns, backslashes, upper-case and spaced hex."""
        t = mk.Run(self.pkg).tree()
        for name in ("RUNINFO.txt", "STEPS.tsv"):
            t[name] = b"\xef\xbb\xbf" + t[name].replace(b"\n", b"\r\n")
        t.pop("MANIFEST0.sha256")
        rows = mk.manifest({k: v for k, v in t.items() if k != "MANIFEST.sha256"}).decode().split("\n")[:-1]
        spaced = [" ".join(r[i:i + 2] for i in range(0, 64, 2)).upper() + "  " + r[66:].replace("/", "\\") for r in rows]
        t["MANIFEST.sha256"] = b"\xef\xbb\xbf" + "\r\n".join(spaced + [""]).encode()
        body = mk.archive("b" + TAG, {k.replace("/", "\\"): v for k, v in t.items()})
        self.ingest(body)
        self.assertEqual(self.record()["incomplete"], ["packed-afterwards"])


class Incomplete(Base):
    def test_killed_run(self):
        """AC-R03, the reader's half: a run that died is accepted as incomplete."""
        run = mk.Run(self.pkg, status={"pre-ps": "interrupted"})
        del run.steps[run.steps.index("pre-ps") + 1:]
        run.keys.pop("run")
        t = run.tree(first=False)
        out = self.ingest(t)
        r = self.record()
        self.assertIn("INCOMPLETE", out)
        for word in ("packed-afterwards", "interrupted-step", "not-run", "run-not-ended"):
            self.assertIn(word, r["incomplete"])
        self.assertNotIn("qualifying", r)
        self.assertEqual(r["stops"], [])
        self.assertFalse(r["reached_epilogue"])

    def test_cut_last_line(self):
        run = mk.Run(self.pkg)
        t = run.tree(first=False)
        t["STEPS.tsv"] = t["STEPS.tsv"][:-20]
        self.ingest(mk.seal(t))
        self.assertIn("record-cut", self.record()["incomplete"])

    def test_folder_with_final_manifest_is_complete(self):
        """AC-S27 (e): a folder bundle is not an incomplete run."""
        self.ingest(mk.write_folder(os.path.join(self.tmp, "b" + TAG), mk.Run(self.pkg).tree()))
        self.assertEqual((self.record()["incomplete"], self.record()["form"]), ([], "folder"))

    def test_streamed_pull(self):
        """A tree with the first manifest only is identified by it and is complete."""
        t = mk.Run(self.pkg).tree(final=False)
        self.expect(hash=hashlib.sha256(t["MANIFEST0.sha256"]).hexdigest())
        self.ingest(t)
        self.assertEqual((self.record()["incomplete"], self.record()["manifest"]["kind"], self.record()["reported_hash"]), ([], "streamed", "match"))

    def test_unknown_word(self):
        run = mk.Run(self.pkg, status={"p-fds": "ok"})
        self.ingest(run.tree())
        self.assertIn("record-form", self.record()["incomplete"])

    def test_reserved_windows_words(self):
        run = mk.Run(self.pkg, status={"p-fds": "refused (host-logging)", "p-env": "refused (role)", "p-dmesg": "refused (not-local)"})
        self.ingest(run.tree())
        self.assertEqual(self.record()["incomplete"], [])

    def test_missing_record_is_a_sign(self):
        run = mk.Run(self.pkg)
        run.steps.remove("pre-who")
        self.ingest(run.tree())
        self.assertIn("pre-who", self.load()["stops"]["S-1"]["what"])

    def test_changed_between_run_and_pack(self):
        t = mk.Run(self.pkg).tree()
        t["raw/pre-ps.out"] += b"x"
        self.ingest(mk.seal(t))
        self.assertEqual(self.record()["changed_before_pack"], ["raw/pre-ps.out"])
        self.assertIn("S-1", self.load()["stops"])

    def test_truncated_is_computed_here(self):
        """AC-R04 (b): the size at the recorded limit counts, not the host's word."""
        run = mk.Run(self.pkg)
        run.out["p-dmesg"] = (["/usr/bin/dmesg"], b"x" * 2048, [])
        run.limits["p-dmesg"] = 2
        self.ingest(run.tree())
        self.assertEqual([s["status"] for s in self.record()["steps"] if s["id"] == "p-dmesg"], ["truncated"])

    def test_no_hash_tool(self):
        t = mk.Run(self.pkg).tree(first=False, final=False)
        self.ingest(t)
        self.assertIn("no-manifest", self.record()["custody_gap"])

    def test_sha1_manifest(self):
        t = mk.Run(self.pkg).tree(final=False)
        t.pop("MANIFEST0.sha256")
        for name in ("MANIFEST0.sha1", "MANIFEST.sha1"):
            t[name] = "".join("%s  %s\n" % (hashlib.sha1(d).hexdigest(), r) for r, d in t.items() if d).encode()
            t[name] += "".join("%s  %s\n" % (hashlib.sha1(d).hexdigest(), r) for r, d in t.items() if not d and not r.endswith(".err")).encode()
        self.ingest(t)
        self.assertIn("weak-transfer-hash", self.record()["qualifiers"])

    def test_hand_typed(self):
        """Fallback acceptance: matched by its tag, always incomplete, every file typed."""
        t = {"h00-tag.txt": b"b%s\n" % TAG.encode(), "h02-id.txt": b"0\n%s\n" % mk.HOST.encode(), "h07-ps.txt": b"x\n", "h09-exe.err": b""}
        rows = "".join("%s  %s\n" % (hashlib.sha256(d).hexdigest(), r) for r, d in list(t.items()) + [("MANIFEST.sha256", b"")])
        t["MANIFEST.sha256"] = rows.encode()
        self.ingest(mk.write_folder(os.path.join(self.tmp, "hand"), t))
        r = self.record()
        self.assertEqual((r["incomplete"], {s["status"] for s in r["steps"]}, r["identity"]["class"]), (["hand-typed"], {"typed"}, "same-instance"))


class Judged(Base):
    def test_gate_lines(self):
        for gate, value, cause in (("sessions", "total=2 other=1 waiting=0", "gate-line"),
                                   ("preload", "entries=1 declared=0 undeclared=1 mapped-outside=0 deleted=0", "host-untrusted"),
                                   ("RUNNING AS", "uid=0 euid=0 gid=0 caps=full nnp=0 seccomp=0 context=x ns-vs-pid1=same pidns=other userns=initial "
                                    "hints=pid1:sh,runtime-marker,rootfs:overlay", "gate-line")):
            ident = "p-%016x" % len(self.load()["packages"])
            pkg = self.issue(ident, nonce="%08x" % (len(self.load()["packages"]) + 10) + "e" * 24)
            run = mk.Run(pkg)
            run.gates[gate] = value
            self.ingest(run.tree(), name=run.name)
            stops = self.load()["stops"]
            self.assertEqual(stops["S-%d" % len(stops)]["cause"], cause)
        self.assertEqual(self.record()["real_kernel"], "no")

    def test_clock(self):
        """AC-R18: outside by the host's clock is a qualifier in a probe; the trusted clock decides; divergence is flagged."""
        run = mk.Run(self.pkg, error=7 * 3600)
        run.gates["clock"] = run.gates["clock"].replace("inside", "outside")
        run.host_end = mk.when(run.start + 7 * 3600 + 100)
        t = run.tree()
        self.expect(t)
        out = self.ingest(t)
        r = self.record()
        self.assertIn("time-zone confusion", out)
        self.assertIn("clock-outside-bracket", r["qualifiers"])
        self.assertTrue(r["clock"]["parted"])
        self.assertEqual(r["stops"], [])

    def test_outside_by_the_trusted_clock(self):
        t = mk.Run(self.pkg).tree()
        self.expect(t, clock="2020-01-01T00:00:00Z")
        self.refused(t, "time bracket")

    def test_clock_backwards_is_a_sign(self):
        run = mk.Run(self.pkg)
        run.host_end = mk.when(run.start - 500)
        self.ingest(run.tree())
        self.assertIn("backwards", self.load()["stops"]["S-1"]["what"])

    def second(self, **facts):
        self.ingest(mk.Run(self.pkg).tree())
        pkg = self.issue("p-" + "4" * 16, nonce="99" * 16)
        run = mk.Run(pkg, **facts)
        self.ingest(run.tree(), name=run.name)
        return self.record()

    def test_restored_or_cloned(self):
        """AC-S27 (c): another instance than the host of the audit."""
        r = self.second(uuid="ffff", mac="52:54:00:00:00:09")
        self.assertEqual((r["identity"]["class"], r["qualifying"]["host_class"]), ("restored-or-cloned",) * 2)

    def test_rebuilt(self):
        self.assertEqual(self.second(machine="1e" * 16, key=mk.KEY[:-4] + b"AAAA", volume="9999")["identity"]["class"], "rebuilt")

    def test_different(self):
        r = self.second(host="db-01", machine="1e" * 16, key=mk.KEY[:-4] + b"AAAA", volume="9999", uuid="ffff", mac="52:54:00:00:00:09")
        self.assertEqual(r["identity"]["class"], "different-machine")

    def test_same(self):
        self.assertEqual(self.second()["identity"]["class"], "same-instance")

    def test_counts_against_a_probe(self):
        """AC-S28 (a) to (d): what takes a step out of the count, and what does not."""
        run = mk.Run(self.pkg, status={"p-ps-args": "timeout", "p-moddir": "failed", "pre-mods": "failed", "p-fds": "skipped (budget)"},
                     note={"p-ps-args": "left-running pid=12", "p-moddir": "locked"})
        self.ingest(run.tree())
        q = self.record()["qualifying"]
        self.assertEqual([(x["step"], x["status"]) for x in q["counts_against"]], [("pre-mods", "failed")])
        self.assertEqual(q["counts"]["skipped_budget"], 1)

    def test_later_fix(self):
        """AC-S28 (f): collected before, absent in the probe of a fix; skipped for load does not count."""
        self.ingest(mk.Run(self.pkg).tree())
        pkg = self.issue("p-" + "5" * 16, nonce="55" * 16, kit_fix=1)
        run = mk.Run(pkg, status={"p-ident": "absent", "p-tools": "skipped (load)"}, note={"p-tools": "load1=9.00 mem-avail-kib=5"})
        self.ingest(run.tree(), name=run.name)
        self.assertEqual([x["step"] for x in self.record()["qualifying"]["counts_against"]], ["p-ident"])


class OffHost(Base):
    def give(self, want=0, content="record\n", **fields):
        path = os.path.join(self.tmp, "record")
        with open(path, "w") as fh:
            fh.write(content)
        base = {"kind": "perimeter-ruleset", "source_system": "fw-01", "produced_by": "Net Team", "relation": "independent", "how": "system-export",
                "collected_at": mk.when(-100), "collected_clock": "fw-01, synchronised", "data_produced": mk.when(-100), "targets": [{"address": "192.0.2.9"}]}
        base.update(fields)
        return self.run_script("receive.py", "offhost", "--workspace", self.dir, path, want=want,
                               stdin=json.dumps({k: v for k, v in base.items() if v is not None}))

    def test_vantage(self):
        self.assertIn("vantage outside", self.give())
        self.assertIn("the audited host", self.give(source_system="WEB-03.example.test"))
        self.assertIn("vantage host-originated", self.give(kind="monitoring-telemetry", sensor="edr", sensor_on_host="yes",
                                                           period_from=mk.when(-9000), period_to=mk.when(-10)))
        self.assertIn("no target mapping", self.give(targets=None))
        self.assertEqual(list(self.load()["offhost"]), ["OH-1", "OH-2", "OH-3", "OH-4"])

    def test_required_fields(self):
        """AC-V11 (a), AC-V12: a record that lacks a field of its kind is not registered."""
        self.assertIn("missing", self.give(want=1, kind="known-good-reference"))
        self.assertIn("missing", self.give(want=1, kind="rebuild-record"))
        self.give(want=1, kind="gossip")
        self.give(want=1, supports=["T-007"])
        self.give(supports=["T-007 r2"])
        self.assertEqual(self.load()["offhost"]["OH-1"]["supports"], ["T-007 r2"])
        self.assertNotIn("x-odd", self.give(want=1, **{"x-odd": "1"}))
        self.assertIn("credential", self.give(want=1, produced_by=mk.secret()))

    def test_hard_anchor(self):
        self.give(kind="hypervisor-record", snapshot_kind="none", memory_included="no", quiesced="no", taken_at=mk.when(-100),
                  exported_then_removed="no", identifiers={"product-uuid": "4C4C4544-0001"})
        self.ingest(mk.Run(self.pkg).tree())
        self.assertEqual(self.record()["identity"]["grade"], "hard")

    def test_anchor_of_another_machine(self):
        self.give(kind="hypervisor-record", snapshot_kind="none", memory_included="no", quiesced="no", taken_at=mk.when(-100),
                  exported_then_removed="no", identifiers={"product-uuid": "other", "machine-id": "ff" * 16})
        self.ingest(mk.Run(self.pkg).tree())
        self.assertNotEqual(self.record()["identity"]["class"], "same-instance")


class PackFolder(Base):
    def test_round_trip(self):
        t = mk.Run(self.pkg).tree()
        path = mk.write_folder(os.path.join(self.tmp, "b" + TAG), t)
        out = self.run_script("receive.py", "pack-folder", path, "--out", self.tmp)
        self.assertIn("archive sha256", out)
        self.expect(t)
        self.ingest(os.path.join(self.tmp, "b%s.tar.gz" % TAG))
        self.assertEqual(self.record()["reported_hash"], "match")
        with open(os.path.join(path, "raw", "pre-ps.out"), "ab") as fh:
            fh.write(b"x")
        os.unlink(os.path.join(self.tmp, "b%s.tar.gz" % TAG))
        self.run_script("receive.py", "pack-folder", path, "--out", self.tmp, want=1)


def _image() -> str:
    try:
        p = subprocess.run(["docker", "images", "-q", "debian:12-slim"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
        return "debian:12-slim" if p.stdout.strip() else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


class Stub(Base):
    @unittest.skipUnless(_image(), "no container image debian:12-slim")
    def test_bundle_of_the_stub_runner(self):
        """The chain of slice 1a: the stub runs in a container without a network and its bundle is received and parsed."""
        import io
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w") as tar:
            tar.add(os.path.join(self.dir, "02_packages", "p-" + "1" * 16, "package"), "package")
            tar.add(os.path.join(HERE, "stub_runner.sh"), "stub_runner.sh")
            fixed = "".join("step\tid=%s\ttemplate=%s\tserves=%s\n" % (i, s.template, s.serves) for i, (_g, s) in kit.FIXED_STEPS.items())
            info, data = mk.member("fixed-steps.txt", fixed.encode())
            tar.addfile(info, io.BytesIO(data))
        run = "mkdir -p /root/lha && cd /root/lha && tar -xf - && bash stub_runner.sh package out >&2 && cat out/*.tar.gz"
        p = subprocess.run(["docker", "run", "--rm", "-i", "--network", "none", "--hostname", mk.HOST, _image(), "bash", "-c", run],
                           input=out.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=55)
        self.assertEqual(p.returncode, 0, p.stderr.decode()[-2000:])
        text = self.ingest(p.stdout)
        r = self.record()
        self.assertEqual((r["incomplete"], r["problems"], r["real_kernel"]), ([], [], "no"), text)
        self.assertTrue(r["os_release"].startswith("debian 12"), r["os_release"])
        self.assertEqual(r["identity"]["class"], "same-instance")
        shown = self.run_script("facts.py", "show", "--workspace", self.dir)
        for table in ("identity", "tools", "processes"):
            self.assertRegex(shown, r"table=%s  state=parsed  rows=[1-9]" % table)


if __name__ == "__main__":
    unittest.main()
