"""Tests for intake.py, probe.py, listing.py, peek.py, _regf.py and _evtx.py.

Builds small synthetic images in a temp directory and runs the stages end to end.
Writes nothing anywhere else. Run:  python3 -I -B <skill-root>/scripts/test_stage1.py
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import contextlib
import hashlib
import io
import json
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib

import _common
import _evtx
import _layout
import _regf
import intake
import listing
import probe
import test_container as tc
import test_ext
import test_ntfs

SCRIPTS = os.path.dirname(os.path.realpath(__file__))
SECTOR = 512
NTFS_LBA = 2048


def run(mod, *argv):
    """Call a script's main(); -> (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = mod.main([str(a) for a in argv])
        except SystemExit as x:
            code = x.code if isinstance(x.code, int) else (0 if x.code is None else 2)
    return code, out.getvalue(), err.getvalue()


def cli(script, *argv):
    p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, script)] + [str(a) for a in argv],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    return p.returncode, p.stdout, p.stderr


def machine_image() -> bytes:
    """One disk: MBR, partition 1 = the NTFS test volume, partition 2 = the ext3 test volume."""
    ntfs = bytes(test_ntfs.IMG.buf)
    vol, _facts = test_ext.build_a()
    ext = vol.read(0, vol.size)
    ext += bytes(-len(ext) % SECTOR)
    ext_lba = NTFS_LBA + len(ntfs) // SECTOR
    size = (ext_lba * SECTOR + len(ext) + tc.COV - 1) // tc.COV * tc.COV
    img = bytearray(size)
    tc.put(img, 0, tc.mbr_sector([tc.mbr_entry(0x07, NTFS_LBA, len(ntfs) // SECTOR, True),
                                  tc.mbr_entry(0x83, ext_lba, len(ext) // SECTOR)]))
    tc.put(img, NTFS_LBA * SECTOR, ntfs)
    tc.put(img, ext_lba * SECTOR, ext)
    return bytes(img)


def write_mono(path: str, data: bytes):
    name = os.path.basename(path)
    desc = tc.descriptor("monolithicSparse", ['RW %d SPARSE "%s"' % (len(data) // SECTOR, name)])
    blob, lay = tc.build_sparse(data, desc)
    tc.write(path, blob)
    return lay


IMAGE = machine_image()


class Case(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="vmdkfc-stage1-"))
        self.img_dir = os.path.join(self.d, "images")
        os.makedirs(self.img_dir)
        self._sleep = intake._sleep
        intake._sleep = lambda s: None

    def tearDown(self):
        intake._sleep = self._sleep
        shutil.rmtree(self.d, ignore_errors=True)

    def ev(self, name="ev"):
        return os.path.join(self.d, name)

    def image(self, name="m1.vmdk", data=IMAGE):
        path = os.path.join(self.img_dir, name)
        self.lay = write_mono(path, data)
        return path

    def init(self, ev, *images, machine="m1", extra=()):
        args = ["init", "--evidence", ev, "--machine", machine, "--settle-seconds", "0"]
        for i in images:
            args += ["--image", i]
        return run(intake, *(args + list(extra)))

    def json(self, path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def raw(self, path):
        with open(path, "rb") as f:
            return f.read()

    def rows(self, path):
        return list(_common.read_tsv(path))


# --------------------------------------------------------------------------- end to end

class TestEndToEnd(Case):
    def test_pipeline(self):
        img = self.image()
        ev = self.ev()
        code, out, err = self.init(ev, img, extra=["--ip", "192.0.2.10", "--role", "fileserver",
                                                   "--provenance", "unit test"])
        self.assertEqual(code, 0, err)
        case = self.json(_layout.case_json(ev))
        self.assertEqual(case["schema_version"], 1)
        self.assertEqual(case["machine"]["name"], "m1")
        self.assertEqual(case["machine"]["ips"], ["192.0.2.10"])
        self.assertEqual(case["machine"]["roles"], ["fileserver"])
        self.assertEqual(case["disks"], [img])
        self.assertEqual(case["image_files"], [{"path": img, "role": "descriptor", "disk_index": 1}])
        for k in ("created", "provenance", "incident_window", "budget_bytes", "decision", "mounts"):
            self.assertIn(k, case)
        self.assertEqual(_common.tsv_header(_layout.image_hashes(ev)), _layout.IMAGE_HASH_COLUMNS)
        rows = self.rows(_layout.image_hashes(ev))
        self.assertEqual(len(rows), 1)
        with open(img, "rb") as f:
            self.assertEqual(rows[0]["sha256"], hashlib.sha256(f.read()).hexdigest())
        self.assertEqual((rows[0]["path"], rows[0]["phase"], rows[0]["size"]), (img, "intake", str(os.path.getsize(img))))
        self.assertEqual(rows[0]["mtime_ns"], str(os.stat(img).st_mtime_ns))
        tools = {r["file"]: r for r in self.rows(_layout.tool_versions(ev))}
        self.assertEqual(_common.tsv_header(_layout.tool_versions(ev)), _layout.TOOL_VERSION_COLUMNS)
        for name in sorted(os.listdir(SCRIPTS)):
            if name.endswith(".py"):
                self.assertIn("scripts/" + name, tools)
        self.assertEqual(tools["scripts/intake.py"]["sha256"], _common.sha256_file(os.path.join(SCRIPTS, "intake.py")))
        art = os.path.join(_layout.skill_root(), "assets", "artifacts")
        for name in os.listdir(art):
            if name.endswith(".tsv"):
                self.assertIn("assets/artifacts/" + name, tools)
        self.assertTrue(_common.stage_done(ev, "intake"))

        # set
        code, out, err = run(intake, "set", "--evidence", ev, "--window-start", "2024-05-01T00:00:00Z",
                             "--window-end", "2024-05-07", "--window-note", "user said UTC+7", "--budget-gb", "2",
                             "--decision", "extract-delete", "--mount", "d1p2=/var/", "--os", "Test OS",
                             "--hostname", "host1", "--timezone", "UTC+7", "--role", "web")
        self.assertEqual(code, 0, err)
        case = self.json(_layout.case_json(ev))
        self.assertEqual(case["incident_window"], {"start": "2024-05-01T00:00:00Z", "end": "2024-05-07T00:00:00Z",
                                                   "note": "user said UTC+7"})
        self.assertEqual((case["budget_bytes"], case["decision"], case["mounts"]),
                         (2 * 1000 ** 3, "extract-delete", {"d1p2": "/var"}))
        self.assertEqual(case["machine"]["roles"], ["fileserver", "web"])
        self.assertEqual((case["machine"]["os"], case["machine"]["hostname"]), ("Test OS", "host1"))
        self.assertIsNotNone(_layout.incident_window(case))
        self.assertEqual(run(intake, "set", "--evidence", ev, "--window-start", "yesterday")[0], 2)
        self.assertEqual(run(intake, "set", "--evidence", ev, "--window-end", "2020-01-01T00:00:00Z")[0], 2)

        # probe
        code, out, err = run(probe, "run", "--evidence", ev)
        self.assertEqual(code, 0, err)
        disks = self.json(_layout.disks_json(ev))
        d = disks["disks"][0]
        self.assertEqual((d["index"], d["path"], d["size"]), (1, img, len(IMAGE)))
        self.assertTrue(d["integrity"]["complete"])
        self.assertEqual(d["info"]["create_type"], "monolithicSparse")
        est = disks["summary"]["compressed_estimate"]
        self.assertEqual(est["allocated_bytes"], d["integrity"]["allocated_bytes"])
        self.assertTrue(0 < est["estimated_compressed_bytes"] <= est["allocated_bytes"] * 1.1)
        self.assertIn("compressed-size estimate:", out)
        vols = {v["id"]: v for v in self.json(_layout.volumes_json(ev))["volumes"]}
        self.assertEqual((vols["d1p1"]["fstype"], vols["d1p1"]["supported"]), ("ntfs", True))
        self.assertEqual((vols["d1p2"]["fstype"], vols["d1p2"]["supported"]), ("ext3", True))
        for key in ("id", "kind", "fstype", "size", "supported", "notes", "backing", "meta", "fs_info", "as_of"):
            self.assertIn(key, vols["d1p1"])
        # NTFS: newest write evidence is the last $UsnJrnl record
        self.assertEqual(vols["d1p1"]["as_of"], "2024-05-06T07:08:10Z")
        # ext: the superblock write time, never the mount time
        info = vols["d1p2"]["fs_info"]
        self.assertEqual(vols["d1p2"]["as_of"], test_ext.iso(test_ext.T + 8000))
        self.assertEqual(info["mtime"], test_ext.iso(test_ext.T + 7000))
        self.assertNotEqual(vols["d1p2"]["as_of"], info["mtime"])
        self.assertIn("linux", disks["summary"]["os_guess"])        # ext volume, no /Windows directory
        deps = self.json(_layout.dependencies_json(ev))
        self.assertEqual([f["path"] for f in deps["files"]], [img])
        self.assertEqual(deps["files"][0]["flags"], {k: False for k in probe.FLAGS})
        self.assertIn("d1p1", deps["files"][0]["needed_by"])
        self.assertIn("flags: none set", out)
        # a second run is skipped and still prints the stored summary
        code, out2, _ = run(probe, "run", "--evidence", ev)
        self.assertEqual(code, 0)
        self.assertIn("already complete", out2)

        # listing
        code, out, err = run(listing, "run", "--evidence", ev)
        self.assertEqual(code, 0, out + err)
        for vid in ("d1p1", "d1p2"):
            self.assertEqual(_common.tsv_header(_layout.listing_tsv(ev, vid)), _layout.LISTING_COLUMNS)
            j = self.json(_layout.listing_json(ev, vid))
            for key in ("entries_total", "live", "deleted", "in_use_expected", "unreadable_ranges", "complete",
                        "generated", "newest_time"):
                self.assertIn(key, j)
            self.assertIs(j["complete"], True, j)
            self.assertEqual(j["unreadable_ranges"], [])
            rows = self.rows(_layout.listing_tsv(ev, vid))
            self.assertEqual(j["entries_total"], len(rows))
            self.assertEqual(j["live"], sum(1 for r in rows if r["state"] == "live"))
            self.assertEqual(j["deleted"], sum(1 for r in rows if r["state"] == "deleted"))
            self.assertEqual(j["tsv_sha256"], _common.sha256_file(_layout.listing_tsv(ev, vid)))
            self.assertTrue(all(r["volume"] == vid for r in rows))
        nt = {r["path"]: r for r in self.rows(_layout.listing_tsv(ev, "d1p1"))}
        j = self.json(_layout.listing_json(ev, "d1p1"))
        self.assertEqual(j["live"], j["in_use_expected"])
        self.assertEqual(j["in_use_expected"], len(test_ntfs.IMG.in_use))
        # sub-second precision and hard links survive
        self.assertEqual(nt["/docs/sub/tworuns.bin"]["mtime"], "2021-02-03T04:05:06.1234567Z")
        self.assertEqual(nt["/resident.txt"]["mtime"], "2021-02-03T04:05:06Z")
        self.assertEqual(nt["/attrlist2.bin"]["other_paths"], "/docs/link2.bin")
        self.assertIn("hardlinks", nt["/attrlist2.bin"]["flags"].split(","))
        self.assertEqual((nt["/docs/gone.txt"]["state"], nt["/docs/gone.txt"]["path_ok"]), ("deleted", "1"))
        self.assertEqual(nt["/ads.txt"]["streams"].split("|")[0], "Zone.Identifier:%d" % len(test_ntfs.IMG.expect["ads_zone"]))
        self.assertEqual((nt["/docs"]["type"], nt["/resident.txt"]["type"], nt["/resident.txt"]["seq"]), ("dir", "file", "1"))
        self.assertTrue(any("extension" in r["flags"].split(",") for r in nt.values()))
        ex = {r["path"]: r for r in self.rows(_layout.listing_tsv(ev, "d1p2"))}
        j = self.json(_layout.listing_json(ev, "d1p2"))
        self.assertEqual(j["live_inodes"] + j["reserved_not_listed"], j["in_use_expected"])
        self.assertEqual(j["in_use_expected"], j["in_use_group_descriptors"])
        self.assertGreaterEqual(j["live"], j["live_inodes"])
        r = ex["/small.txt"]
        self.assertEqual((r["state"], r["type"], r["uid"], r["gid"], r["size"], r["seq"]),
                         ("live", "file", "501", "20", "3000", ""))
        self.assertEqual(r["mtime"], test_ext.iso(test_ext.T + 11))
        self.assertEqual(r["mode"][:2], "10")
        self.assertIn("/<orphan>/8", ex)
        # as_of never drops below the probe value and the probe value is kept
        vols = {v["id"]: v for v in self.json(_layout.volumes_json(ev))["volumes"]}
        for vid in ("d1p1", "d1p2"):
            v = vols[vid]
            self.assertGreaterEqual(listing.time_key(v["as_of"]), listing.time_key(v["as_of_probe"]))
            self.assertIn("listing_newest_time", v)
        self.assertEqual(vols["d1p1"]["as_of"], "2024-05-06T07:08:10Z")
        self.assertTrue(_common.stage_done(ev, "listing"))
        # re-run: skipped
        code, out, err = run(listing, "run", "--evidence", ev)
        self.assertEqual(code, 0)
        self.assertIn("already listed", out)
        # nothing was created next to the image
        self.assertEqual(os.listdir(self.img_dir), ["m1.vmdk"])

        # inspect stat on the listing
        code, out, err = cli("peek.py", "stat", "--evidence", ev, "--volume", "d1p1", "--path", "/DOCS/link2.*")
        self.assertEqual(code, 0, err)
        self.assertIn("/attrlist2.bin", out)
        self.assertEqual(cli("peek.py", "stat", "--evidence", ev, "--volume", "d1p1", "--path", "/nope")[0], 1)

    def test_ext4_rows_keep_nanoseconds_and_reconcile(self):
        vol, facts = test_ext.build_b()
        vol.id, vol.fstype, vol.backing = "x", "ext4", []
        rows = []
        res = listing.list_ext(vol, rows.append, listing.Days(), lambda n: None)
        cols = _layout.LISTING_COLUMNS
        by = {r[cols.index("path")]: dict(zip(cols, r)) for r in rows}
        r = by["/stamp.txt"]
        self.assertEqual(r["mtime"], test_ext.iso(test_ext.T + 1)[:-1] + ".123456789Z")
        self.assertEqual(r["ctime"], test_ext.iso(test_ext.T + 2)[:-1] + ".000000007Z")
        self.assertEqual(r["crtime"], test_ext.iso(test_ext.T - 1000)[:-1] + ".000000005Z")
        self.assertEqual(res["in_use_expected"], facts["used"])
        self.assertEqual(res["accounted"], res["in_use_expected"])
        self.assertEqual(res["unreadable_count"], 0)
        self.assertTrue(any("inode_reused" in r["flags"].split(",") for r in by.values()))

    def test_ext_time(self):
        self.assertEqual(listing.ext_time(0, 5), "")
        self.assertEqual(listing.ext_time(86400, None), "1970-01-02T00:00:00Z")
        self.assertEqual(listing.ext_time(86400, 0), "1970-01-02T00:00:00Z")
        self.assertEqual(listing.ext_time(86400, 500000000), "1970-01-02T00:00:00.5Z")

    def test_far_future_file_does_not_become_as_of(self):
        lim = "2024-06-01T00:00:00Z"
        d = listing.Days(lim)
        for i in range(listing.MIN_DATED_ENTRIES):
            d.add(["2024-03-01T10:%02d:%02dZ" % (i // 60 % 60, i % 60), "2024-03-01T10:59:59.5Z"])
        d.add(["2024-03-02T08:00:00Z"])                     # one entry only on the next day
        d.add(["2099-01-01T00:00:00Z", "2099-01-01T00:00:00Z"])
        r = d.result()
        self.assertEqual(r["as_of_rule_applied"], "busy-day")
        self.assertEqual(r["newest_time"], "2024-03-01T10:59:59.5Z")
        self.assertEqual(r["newest_time_raw"], "2099-01-01T00:00:00Z")
        self.assertEqual((r["entries_dated_after_intake"], r["entries_dated_after_newest_time"]), (1, 2))
        self.assertEqual(r["intake_time"], lim)
        # a whole day of entries dated after the intake time is not accepted either
        d2 = listing.Days(lim)
        for i in range(listing.MIN_DATED_ENTRIES):
            d2.add(["2024-03-01T10:00:%02dZ" % (i % 60)])
            d2.add(["2030-01-01T10:00:%02dZ" % (i % 60)])
        r2 = d2.result()
        self.assertEqual((r2["newest_time"], r2["as_of_rule_applied"]), ("2024-03-01T10:00:59Z", "busy-day"))
        self.assertEqual(r2["entries_dated_after_intake"], listing.MIN_DATED_ENTRIES)
        r3 = listing.Days(lim).result()
        self.assertEqual((r3["newest_time"], r3["as_of_rule_applied"]), ("", "none"))

    def test_small_volume_uses_the_newest_time_not_after_intake(self):
        d = listing.Days("2024-06-01T12:00:00Z")
        for i in range(10):
            d.add(["2020-01-01T10:00:%02dZ" % i])           # install day: the only busy day
        d.add(["2024-05-30T09:00:00.25Z"])                  # one file changed just before the image was taken
        d.add(["2024-06-01T12:00:01Z"])                     # same day as intake but later than it
        d.add(["2031-01-01T00:00:00Z"])
        r = d.result()
        self.assertEqual(r["as_of_rule_applied"], "newest-not-after-intake")
        self.assertEqual(r["newest_time"], "2024-05-30T09:00:00.25Z")
        self.assertEqual((r["dated_entries"], r["entries_dated_after_intake"]), (13, 2))
        # only timestamps after intake: nothing usable
        d = listing.Days("2024-06-01T12:00:00Z")
        d.add(["2031-01-01T00:00:00Z"])
        self.assertEqual((d.result()["newest_time"], d.result()["as_of_rule_applied"]), ("", "none"))
        # no intake time recorded: no limit
        d = listing.Days()
        d.add(["2031-01-01T00:00:00Z"])
        self.assertEqual(d.result()["newest_time"], "2031-01-01T00:00:00Z")

    def test_listing_raises_as_of_but_never_lowers_it(self):
        ev = self.ev()
        os.makedirs(_layout.image_dir(ev))
        vols = {"volumes": [{"id": "a", "as_of": "2024-01-01T00:00:00Z", "as_of_source": "probe"},
                            {"id": "b", "as_of": "2024-01-01T00:00:00Z", "as_of_source": "probe"}]}
        _common.write_json_atomic(_layout.volumes_json(ev), vols)
        listing.update_as_of(ev, {"a": {"newest_time": "2024-02-02T00:00:00.5Z"},
                                  "b": {"newest_time": "2023-12-31T00:00:00Z"}})
        got = {v["id"]: v for v in self.json(_layout.volumes_json(ev))["volumes"]}
        self.assertEqual(got["a"]["as_of"], "2024-02-02T00:00:00.5Z")
        self.assertTrue(got["a"]["as_of_source"].startswith("listing"))
        self.assertEqual((got["a"]["as_of_probe"], got["b"]["as_of"], got["b"]["as_of_source"]),
                         ("2024-01-01T00:00:00Z", "2024-01-01T00:00:00Z", "probe"))


# --------------------------------------------------------------------------- intake refusals

class TestIntakeRefusals(Case):
    def test_in_progress_sibling(self):
        img = self.image()
        os.makedirs(img + ".cyberducksegment")
        code, _out, err = self.init(self.ev(), img)
        self.assertEqual(code, 1)
        self.assertIn("in progress", err)
        self.assertFalse(os.path.exists(self.ev()))
        os.rmdir(img + ".cyberducksegment")
        tc.write(os.path.join(self.img_dir, "m1.part"), b"x")           # same stem, other suffix
        self.assertEqual(self.init(self.ev(), img)[0], 1)
        os.remove(os.path.join(self.img_dir, "m1.part"))
        base = os.path.basename(img)
        for marker in (base + ".aria2", "." + base + ".AbCd12", base + ".!qb", base + ".opdownload"):
            tc.write(os.path.join(self.img_dir, marker), b"x")           # aria2, rsync temp, qBittorrent, Opera
            self.assertEqual(self.init(self.ev(), img)[0], 1, marker)
            self.assertTrue(_common.is_download_marker(marker, base), marker)
            os.remove(os.path.join(self.img_dir, marker))
        self.assertFalse(_common.is_download_marker(base, base))
        self.assertFalse(_common.is_download_marker("other.vmdk.aria2", base))

    def test_marker_of_another_disk_does_not_block(self):
        img = self.image()
        os.makedirs(os.path.join(self.img_dir, "m2.vmdk.cyberducksegment"))
        code, _out, err = self.init(self.ev(), img)
        self.assertEqual(code, 0, err)
        self.assertIn("m2.vmdk.cyberducksegment", err)

    def test_missing_extent(self):
        desc = tc.flat_disk(self.img_dir, "flat", IMAGE[:1 << 20])
        os.remove(os.path.join(self.img_dir, "flat-flat.vmdk"))
        code, _out, err = self.init(self.ev(), desc)
        self.assertEqual(code, 1)
        self.assertIn("flat-flat.vmdk", err)
        self.assertFalse(os.path.exists(self.ev()))

    def test_flat_disk_lists_descriptor_and_extent(self):
        desc = tc.flat_disk(self.img_dir, "flat", IMAGE[:1 << 20])
        tc.write(os.path.join(self.img_dir, "flat.vmx"), b"config")
        self.assertEqual(self.init(self.ev(), desc)[0], 0)
        files = self.json(_layout.case_json(self.ev()))["image_files"]
        self.assertEqual([(os.path.basename(f["path"]), f["role"]) for f in files],
                         [("flat.vmdk", "descriptor"), ("flat-flat.vmdk", "extent"), ("flat.vmx", "companion")])
        self.assertEqual(len(self.rows(_layout.image_hashes(self.ev()))), 3)

    def test_size_changing_during_settle(self):
        img = self.image()

        def grow(_seconds):
            with open(img, "ab") as f:
                f.write(b"more")
        intake._sleep = grow
        code, _out, err = self.init(self.ev(), img)
        self.assertEqual(code, 1)
        self.assertIn("settle", err)
        self.assertFalse(os.path.exists(self.ev()))

    def test_wrong_expected_hash(self):
        img = self.image()
        src = ["--hash-source", "hoster's export manifest, e-mail of 5 Jan"]
        code, _out, err = self.init(self.ev(), img, extra=["--expected-sha256", "m1.vmdk=" + "0" * 64] + src)
        self.assertEqual(code, 1)
        self.assertIn("expected", err)
        self.assertEqual(_common.stage_status(self.ev(), "intake"), "failed")
        self.assertFalse(self.json(_layout.case_json(self.ev()))["expected_sha256"][0]["match"])
        # probe refuses to build on a failed intake
        self.assertEqual(run(probe, "run", "--evidence", self.ev())[0], 2)
        good = _common.sha256_file(img)
        self.assertEqual(self.init(self.ev("ev2"), img, extra=["--expected-sha256", "m1.vmdk=" + good] + src)[0], 0)
        self.assertEqual(self.init(self.ev("ev3"), img, extra=["--expected-sha256", "other.vmdk=" + good] + src)[0], 2)

    def test_expected_hash_needs_its_source(self):
        """Review 3, T4: a hash says nothing about where it came from; who supplied it is recorded."""
        img = self.image()
        good = _common.sha256_file(img)
        for extra in (["--expected-sha256", "m1.vmdk=" + good],
                      ["--expected-sha256", "m1.vmdk=" + good, "--hash-source", "  \u200b "],
                      ["--hash-source", "the hoster"]):
            code, _out, err = self.init(self.ev(), img, extra=extra)
            self.assertEqual(code, 2, err)
            self.assertIn("--hash-source", err)
            self.assertFalse(os.path.exists(self.ev()))
        code, out, err = self.init(self.ev(), img, extra=["--expected-sha256", "m1.vmdk=" + good,
                                                          "--hash-source", "hoster's   export manifest"])
        self.assertEqual(code, 0, err)
        row = self.json(_layout.case_json(self.ev()))["expected_sha256"][0]
        self.assertEqual(row["source"], "hoster's export manifest")
        self.assertTrue(row["match"])
        self.assertIn("recorded as supplied by: hoster's export manifest", out)
        self.assertIn("--ack-image-origin", out)

    def test_image_names_that_differ_only_in_trailing_white_space_are_refused(self):
        """Review 3, T9: a confirmation line cannot tell `a.vmdk` from `a.vmdk ` (also with NBSP)."""
        self.assertEqual(intake.trailing_space_twins(["/x/a.vmdk", "/x/b.vmdk"]), None)
        self.assertEqual(intake.trailing_space_twins(["/x/a.vmdk", "/x/a.vmdk\u00a0"]), ("/x/a.vmdk", "/x/a.vmdk\u00a0"))
        img = self.image()
        twin = img + " "
        shutil.copy(img, twin)
        code, _out, err = self.init(self.ev(), img, twin)
        self.assertEqual(code, 1, err)
        self.assertIn("differ only in white space at the end", err)
        self.assertFalse(os.path.exists(self.ev()))

    def test_rerun_refuses_then_force_appends(self):
        img = self.image()
        self.assertEqual(self.init(self.ev(), img)[0], 0)
        before = self.raw(_layout.image_hashes(self.ev()))
        code, _out, err = self.init(self.ev(), img)
        self.assertEqual(code, 2)
        self.assertIn("--force", err)
        self.assertEqual(self.raw(_layout.image_hashes(self.ev())), before)
        run(intake, "set", "--evidence", self.ev(), "--decision", "move")
        self.assertEqual(self.init(self.ev(), img, extra=["--force"])[0], 0)
        after = self.raw(_layout.image_hashes(self.ev()))
        self.assertTrue(after.startswith(before))
        rows = self.rows(_layout.image_hashes(self.ev()))
        self.assertEqual([r["phase"] for r in rows], ["intake", "intake"])
        self.assertEqual(rows[0]["sha256"], rows[1]["sha256"])
        self.assertEqual(self.json(_layout.case_json(self.ev()))["decision"], "move")

    def test_interrupted_hashing_resumes_without_rehashing(self):
        a = tc.flat_disk(self.img_dir, "flat", IMAGE[:1 << 20])
        ev = self.ev()
        os.makedirs(_layout.image_dir(ev))
        st = os.stat(a)
        with _common.TsvWriter(_layout.image_hashes(ev), _layout.IMAGE_HASH_COLUMNS) as w:
            w.write([a, st.st_size, st.st_mtime_ns, "f" * 64, "2024-01-01T00:00:00Z", "intake"])
        self.assertEqual(self.init(ev, a)[0], 0)
        rows = self.rows(_layout.image_hashes(ev))
        self.assertEqual([r["sha256"] == "f" * 64 for r in rows], [True, False])

    def test_ova_is_not_unpacked(self):
        ova = tc.write(os.path.join(self.img_dir, "m.ova"), b"tar")
        code, _out, err = self.init(self.ev(), ova)
        self.assertEqual(code, 2)
        self.assertIn("NEW folder", err)

    def test_git_work_tree(self):
        img = self.image()
        repo = os.path.join(self.d, "repo")
        os.makedirs(os.path.join(repo, ".git"))
        ev = os.path.join(repo, "evidence", "m1")
        code, _out, err = self.init(ev, img)
        self.assertEqual(code, 2)
        self.assertIn("git work tree", err)
        self.assertFalse(os.path.exists(ev))
        self.assertEqual(self.init(ev, img, extra=["--allow-git"])[0], 0)
        self.assertEqual(run(probe, "run", "--evidence", ev)[0], 2)
        self.assertEqual(run(probe, "run", "--evidence", ev, "--allow-git")[0], 0)

    def test_evidence_inside_skill_directory(self):
        img = self.image()
        ev = os.path.join(_layout.skill_root(), "scripts", "zz-test-evidence")
        code, _out, err = self.init(ev, img, extra=["--allow-git"])
        self.assertEqual(code, 2)
        self.assertIn("skill directory", err)
        self.assertFalse(os.path.exists(ev))

    def test_evidence_next_to_image(self):
        img = self.image()
        self.assertEqual(self.init(os.path.join(self.img_dir, "ev"), img)[0], 2)
        self.assertEqual(os.listdir(self.img_dir), ["m1.vmdk"])


# --------------------------------------------------------------------------- probe flags, damaged images

class TestProbeFlags(Case):
    def damaged(self, name="bad"):
        """Evidence set over an image whose file was cut short (its last stored grains are gone)."""
        img = self.image("m1.vmdk")
        with open(img, "r+b") as f:
            f.truncate(os.path.getsize(img) - 3 * tc.GB - 100)
        ev = self.ev(name)
        self.assertEqual(self.init(ev, img)[0], 0)
        return ev, img

    def good(self, name, machine="m1", data=IMAGE, sender_hash=True):
        os.makedirs(os.path.join(self.d, name + "-img"))
        img = os.path.join(self.d, name + "-img", "m1.vmdk")
        write_mono(img, data)
        ev = self.ev(name)
        extra = ("--expected-sha256", "%s=%s" % (img, _common.sha256_file(img)),
                 "--hash-source", "hoster's export manifest") if sender_hash else ()
        self.assertEqual(self.init(ev, img, machine=machine, extra=extra)[0], 0)
        return ev

    def flags(self, ev, path):
        deps = self.json(_layout.dependencies_json(ev))
        return next(f for f in deps["files"] if f["path"] == path)

    def test_damaged_image_sets_incomplete_and_listing_is_not_complete(self):
        ev, img = self.damaged()
        code, out, err = run(probe, "run", "--evidence", ev)
        self.assertEqual(code, 0, err)
        d = self.json(_layout.disks_json(ev))["disks"][0]
        self.assertFalse(d["integrity"]["complete"])
        self.assertTrue(d["integrity"]["unreadable_ranges"])
        f = self.flags(ev, img)
        self.assertTrue(f["flags"]["incomplete"])
        self.assertTrue(f["reasons"]["incomplete"])
        self.assertIn("NOT COMPLETE", out)
        self.assertIn("FLAGS %s: incomplete" % img, out)
        code, out, err = run(listing, "run", "--evidence", ev)
        self.assertEqual(code, 1, out + err)
        j1 = self.json(_layout.listing_json(ev, "d1p1"))
        j2 = self.json(_layout.listing_json(ev, "d1p2"))
        self.assertIs(j1["complete"], True)                       # the NTFS volume lies before the damage
        self.assertIs(j2["complete"], False)
        self.assertTrue(j2["unreadable_ranges"] or j2["volume_unreadable_ranges"])
        self.assertEqual(_common.stage_status(ev, "listing"), "partial")
        self.assertFalse(_common.stage_done(ev, "listing"))

    def test_clear_needs_qualifying_replacement(self):
        ev, img = self.damaged()
        self.assertEqual(run(probe, "run", "--evidence", ev)[0], 0)
        clear = ["flag", "--evidence", ev, "--file", img, "--clear", "incomplete", "--replacement-evidence"]
        # itself
        self.assertEqual(run(probe, *(clear + [ev]))[0], 1)
        # not an evidence set
        self.assertEqual(run(probe, *(clear + [self.d]))[0], 1)
        # intake done but not probed
        good = self.good("good")
        code, _out, err = run(probe, *(clear + [good]))
        self.assertEqual(code, 1)
        self.assertIn("probe", err)
        # another machine
        other = self.good("other", machine="m2")
        self.assertEqual(run(probe, "run", "--evidence", other)[0], 0)
        self.assertEqual(run(probe, *(clear + [other]))[0], 1)
        # a replacement that is itself damaged
        img2 = os.path.join(self.d, "bad2-img", "m1.vmdk")
        os.makedirs(os.path.dirname(img2))
        write_mono(img2, IMAGE)
        with open(img2, "r+b") as f:
            f.truncate(os.path.getsize(img2) - 3 * tc.GB - 100)
        bad2 = self.ev("bad2")
        self.assertEqual(self.init(bad2, img2)[0], 0)
        self.assertEqual(run(probe, "run", "--evidence", bad2)[0], 0)
        code, _out, err = run(probe, *(clear + [bad2]))
        self.assertEqual(code, 1)
        self.assertIn("not complete", err)
        self.assertTrue(self.flags(ev, img)["flags"]["incomplete"])
        # flags that describe the image are never cleared
        self.assertEqual(run(probe, "run", "--evidence", good)[0], 0)
        for flag in ("encrypted", "unsupported_fs", "spans_other_disks"):
            self.assertEqual(run(probe, "flag", "--evidence", ev, "--file", img, "--clear", flag,
                                 "--replacement-evidence", good)[0], 1)
        # a complete image of ANOTHER disk filed under the same machine name: same capacity,
        # nothing in common with the flagged disk
        blank = bytearray(len(IMAGE))
        tc.put(blank, 0, tc.mbr_sector([tc.mbr_entry(0x83, NTFS_LBA, 2048)]))
        blank[440:444] = b"\x11\x22\x33\x44"
        wrong = self.good("wrong", data=bytes(blank))
        self.assertEqual(run(probe, "run", "--evidence", wrong)[0], 0)
        self.assertTrue(self.json(_layout.disks_json(wrong))["disks"][0]["integrity"]["complete"])
        self.assertEqual(self.json(_layout.disks_json(wrong))["disks"][0]["identity"]["mbr_signature"], "44332211")
        code, _out, err = run(probe, *(clear + [wrong]))
        self.assertEqual(code, 1)
        self.assertIn("none of its disks is the flagged disk", err)
        self.assertTrue(self.flags(ev, img)["flags"]["incomplete"])
        # the right disk but another capacity
        longer = self.good("longer", data=IMAGE + bytes(tc.COV))
        self.assertEqual(run(probe, "run", "--evidence", longer)[0], 0)
        code, _out, err = run(probe, *(clear + [longer]))
        self.assertEqual(code, 1)
        self.assertIn("same capacity", err)
        # complete and the same disk, but never listed: nothing shows it is readable
        code, _out, err = run(probe, *(clear + [good]))
        self.assertEqual(code, 1)
        self.assertIn("listing", err)
        self.assertTrue(self.flags(ev, img)["flags"]["incomplete"])
        # the damaged file padded back to its full length with zeros (a pre-allocating download,
        # or `truncate -s`): right size, right identity, complete for Probe - but its
        # filesystems do not list completely
        img3 = os.path.join(self.d, "padded-img", "m1.vmdk")
        os.makedirs(os.path.dirname(img3))
        write_mono(img3, IMAGE)
        full_len = os.path.getsize(img3)
        with open(img3, "r+b") as f:
            f.truncate(full_len - 3 * tc.GB - 100)
            f.truncate(full_len)
        padded = self.ev("padded")
        self.assertEqual(self.init(padded, img3)[0], 0)
        self.assertEqual(run(probe, "run", "--evidence", padded)[0], 0)
        run(listing, "run", "--evidence", padded)
        code, _out, err = run(probe, *(clear + [padded]))
        self.assertEqual(code, 1, "a zero-padded copy of the damaged image must not clear the flag")
        self.assertIn("no hash from the sender", err)
        self.assertTrue(self.flags(ev, img)["flags"]["incomplete"])
        # complete, listed, the same disk, but nobody checked it against the sender's hash
        nohash = self.good("nohash", sender_hash=False)
        self.assertEqual(run(probe, "run", "--evidence", nohash)[0], 0)
        self.assertEqual(run(listing, "run", "--evidence", nohash)[0], 0)
        code, _out, err = run(probe, *(clear + [nohash]))
        self.assertEqual(code, 1)
        self.assertIn("no hash from the sender", err)
        # the qualifying one
        self.assertEqual(run(listing, "run", "--evidence", good)[0], 0)
        code, out, err = run(probe, *(clear + [good]))
        self.assertEqual(code, 0, err)
        f = self.flags(ev, img)
        self.assertFalse(f["flags"]["incomplete"])
        self.assertEqual(f["cleared_by"]["incomplete"]["evidence"], good)
        matched = f["cleared_by"]["incomplete"]["matched"]
        self.assertEqual(matched[0]["size"], len(IMAGE))
        self.assertTrue(any(i.startswith(("fs-uuid:", "ntfs-serial:")) for i in matched[0]["identities"]), matched)
        self.assertEqual(f["cleared_by"]["incomplete"]["hash_sources"], ["hoster's export manifest"])
        # review 3, T4: the gate looks at the replacement set again and always asks the user about it
        import gate
        cb = f["cleared_by"]["incomplete"]
        g = gate.Gate(ev)
        g.check_replacement(img, 1, "incomplete", cb)
        self.assertEqual(g.file_blocks, {})
        need = g.needs["needs-user-ack:replacement"]
        self.assertEqual(need["flag"], "--ack-replacement TEXT")
        self.assertIn("matched by disk 1, %d bytes" % len(IMAGE), need["why"][0])
        self.assertIn(good, need["why"][0])
        self.assertIn("recorded as supplied by: hoster's export manifest", need["why"][0])
        # ... its hashes file changed since the flag was cleared
        hashes = _layout.image_hashes(good)
        kept = self.raw(hashes)
        with open(hashes, "ab") as fh:
            fh.write(b"\n")
        g = gate.Gate(ev)
        g.check_replacement(img, 1, "incomplete", cb)
        self.assertIn("image-hashes.tsv is not the one recorded", " ".join(g.file_blocks[img]))
        self.assertEqual(g.needs, {})
        with open(hashes, "wb") as fh:
            fh.write(kept)
        # ... the reviewer's attack: replacement set and its image removed after the flag was cleared
        os.rename(good, good + ".gone")
        g = gate.Gate(ev)
        g.check_replacement(img, 1, "incomplete", cb)
        self.assertIn("no longer qualifies", " ".join(g.file_blocks[img]))
        self.assertEqual(g.needs, {})
        os.rename(good + ".gone", good)
        # a forced re-probe keeps the clearance but still records what it computed
        self.assertEqual(run(probe, "run", "--evidence", ev, "--force")[0], 0)
        f = self.flags(ev, img)
        self.assertFalse(f["flags"]["incomplete"])
        self.assertTrue(f["computed"]["incomplete"])

    def test_set_and_clear_awaiting_reexport(self):
        ev = self.good("g1")
        img = self.json(_layout.case_json(ev))["disks"][0]
        self.assertEqual(run(probe, "run", "--evidence", ev)[0], 0)
        self.assertEqual(run(probe, "flag", "--evidence", ev, "--file", img, "--set", "awaiting_reexport")[0], 2)
        self.assertEqual(run(probe, "flag", "--evidence", ev, "--file", img, "--set", "awaiting_reexport",
                             "--note", "sender re-exports disk 1")[0], 0)
        self.assertTrue(self.flags(ev, img)["flags"]["awaiting_reexport"])
        self.assertEqual(run(probe, "run", "--evidence", ev, "--force")[0], 0)      # survives a re-probe
        self.assertTrue(self.flags(ev, img)["flags"]["awaiting_reexport"])
        self.assertEqual(run(probe, "flag", "--evidence", ev, "--file", img, "--clear", "awaiting_reexport",
                             "--replacement-evidence", self.d)[0], 1)
        self.assertEqual(run(probe, "flag", "--evidence", ev, "--file", "/nope.vmdk", "--set", "awaiting_reexport",
                             "--note", "x")[0], 2)
        g2 = self.good("g2")
        self.assertEqual(run(probe, "run", "--evidence", g2)[0], 0)
        self.assertEqual(run(listing, "run", "--evidence", g2)[0], 0)
        self.assertEqual(run(probe, "flag", "--evidence", ev, "--file", img, "--clear", "awaiting_reexport",
                             "--replacement-evidence", g2)[0], 0)
        self.assertFalse(self.flags(ev, img)["flags"]["awaiting_reexport"])

    def lvm(self, **kw):
        a, b, _home, _small = tc.TestVolumes.lvm_disks(None, **kw)
        pa = tc.flat_disk(self.img_dir, "a", a)
        pb = tc.flat_disk(self.img_dir, "b", b)
        ev = self.ev("lvm%d" % len(os.listdir(self.d)))
        self.assertEqual(self.init(ev, pb, pa)[0], 0)
        code, out, err = run(probe, "run", "--evidence", ev)
        self.assertEqual(code, 0, err)
        return ev, pa, pb, out

    def test_lvm_across_two_disks_sets_spans_other_disks(self):
        ev, pa, pb, out = self.lvm()
        deps = self.json(_layout.dependencies_json(ev))
        by = {f["path"]: f for f in deps["files"]}
        self.assertEqual(len(by), 4)                               # two descriptors, two flat extents
        for f in by.values():
            self.assertTrue(f["flags"]["spans_other_disks"], f)
            self.assertFalse(f["flags"]["seqno_mismatch"])
            self.assertFalse(f["flags"]["incomplete"])
        self.assertEqual(sorted(by[pa]["siblings"]), sorted([pb, os.path.join(self.img_dir, "b-flat.vmdk")]))
        self.assertEqual(sorted(by[os.path.join(self.img_dir, "b-flat.vmdk")]["siblings"]),
                         sorted([pa, os.path.join(self.img_dir, "a-flat.vmdk")]))
        self.assertIn("lvm:vgdata/lvhome", by[pa]["needed_by"])
        self.assertTrue(by[pa]["flags"]["unsupported_fs"])         # lvsmall is XFS
        self.assertIn("spans_other_disks", out)

    def test_lvm_sequence_numbers_differ(self):
        ev, pa, pb, out = self.lvm(seq_a=7, seq_b=9)
        by = {f["path"]: f for f in self.json(_layout.dependencies_json(ev))["files"]}
        self.assertTrue(by[pa]["flags"]["seqno_mismatch"])
        self.assertTrue(by[pb]["flags"]["seqno_mismatch"])
        self.assertIn("seqno_mismatch", out)

    def test_single_disk_of_a_two_disk_volume_group(self):
        a, _b, _home, _small = tc.TestVolumes.lvm_disks(None)
        pa = tc.flat_disk(self.img_dir, "a", a)
        ev = self.ev()
        self.assertEqual(self.init(ev, pa)[0], 0)
        self.assertEqual(run(probe, "run", "--evidence", ev)[0], 0)
        f = self.flags(ev, pa)
        self.assertTrue(f["flags"]["spans_other_disks"])
        self.assertTrue(f["flags"]["unsupported_fs"])

    def test_disk_without_table_whose_filesystem_was_found_is_not_flagged(self):
        ntfs = bytes(test_ntfs.IMG.buf)
        img = bytearray(NTFS_LBA * SECTOR + len(ntfs) + (1 << 20))
        tc.put(img, 0, tc.mbr_sector([]))                          # boot signature, empty partition table
        tc.put(img, NTFS_LBA * SECTOR, ntfs)
        p = tc.flat_disk(self.img_dir, "lost", bytes(img))
        ev = self.ev()
        self.assertEqual(self.init(ev, p)[0], 0)
        self.assertEqual(run(probe, "run", "--evidence", ev)[0], 0)
        vols = {v["id"]: v for v in self.json(_layout.volumes_json(ev))["volumes"]}
        self.assertEqual((vols["d1lost0"]["fstype"], vols["d1lost0"]["supported"]), ("ntfs", True))
        f = self.flags(ev, p)
        self.assertFalse(f["flags"]["unsupported_fs"])
        self.assertEqual(f["unidentified_volumes"], ["d1"])
        # a table-less disk with nothing recognisable on it is flagged
        p2 = tc.flat_disk(self.img_dir, "blank", tc.pattern(1 << 20, "blank"))
        ev2 = self.ev("ev2")
        self.assertEqual(self.init(ev2, p2)[0], 0)
        self.assertEqual(run(probe, "run", "--evidence", ev2)[0], 0)
        self.assertTrue(self.flags(ev2, p2)["flags"]["unsupported_fs"])

    def test_encrypted_volume(self):
        img = bytearray(4 << 20)
        tc.put(img, 0, tc.mbr_sector([tc.mbr_entry(0x83, 2048, 4096)]))
        tc.sig_luks(img, 2048 * SECTOR)
        p = tc.flat_disk(self.img_dir, "luks", bytes(img))
        ev = self.ev()
        self.assertEqual(self.init(ev, p)[0], 0)
        self.assertEqual(run(probe, "run", "--evidence", ev)[0], 0)
        f = self.flags(ev, p)
        self.assertTrue(f["flags"]["encrypted"])
        self.assertFalse(f["flags"]["unsupported_fs"])
        code, out, _err = run(listing, "run", "--evidence", ev)
        self.assertEqual(code, 0)
        self.assertEqual(os.listdir(_layout.listing_dir(ev)), [])


# --------------------------------------------------------------------------- registry hive

FT_KEY = (1700000000 + 11644473600) * 10000000 + 1234500


class TestCustodyAndRegistry(Case):
    """Review round 1: who collected, which evidence sets hold an image, who can read the set."""

    def test_init_records_custody_and_restricts_the_evidence_root(self):
        img = self.image()
        ev = self.ev()
        code, out, err = self.init(ev, img, extra=["--examiner", "A. Examiner", "--acquisition",
                                                    "exported by the sender from the hypervisor, sent over sftp"])
        self.assertEqual(code, 0, err)
        case = self.json(_layout.case_json(ev))
        self.assertEqual(case["custody"]["examiner"], "A. Examiner")
        self.assertIn("sftp", case["custody"]["acquisition"])
        self.assertEqual(os.stat(ev).st_mode & 0o777, 0o700)
        for path in (_layout.case_json(ev), _layout.image_hashes(ev), _common.progress_path(ev)):
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600, path)
        self.assertIn("no sender hash", out)                    # no sender hash was given: said, not hidden
        self.assertIn("--ack-image-origin", out)

    def test_registry_lists_every_evidence_set_made_from_an_image(self):
        img = self.image()
        a, b = self.ev("a"), self.ev("b")
        self.assertEqual(self.init(a, img)[0], 0)
        self.assertEqual(self.init(b, img)[0], 0)
        reg = _layout.image_registry(a)
        self.assertEqual(os.path.dirname(reg), self.d)
        self.assertEqual(os.stat(reg).st_mode & 0o777, 0o600)
        rows = self.json(reg)["images"][img]
        self.assertEqual(sorted(r["evidence"] for r in rows), [a, b])
        self.assertTrue(all(len(r["sha256"]) == 64 for r in rows))

    def test_every_entry_script_run_is_logged(self):
        img = self.image()
        ev = self.ev()
        self.assertEqual(cli("intake.py", "init", "--evidence", ev, "--machine", "m1", "--image", img,
                             "--settle-seconds", "0")[0], 0)
        self.assertEqual(cli("probe.py", "run", "--evidence", ev)[0], 0)
        self.assertEqual(cli("intake.py", "set", "--evidence", ev, "--mount", "nope=/x")[0], 2)
        rows = self.rows(_common.actions_path(ev))
        self.assertEqual([(r["script"], r["subcommand"], r["exit"]) for r in rows],
                         [("intake.py", "init", "0"), ("probe.py", "run", "0"), ("intake.py", "set", "2")])
        self.assertIn("nope=/x", rows[2]["argv"])
        self.assertTrue(all(r["user"] and r["when"].endswith("Z") for r in rows), rows)
        self.assertEqual(os.stat(_common.actions_path(ev)).st_mode & 0o777, 0o600)

    def test_mount_none_is_recorded_apart_from_the_mount_points(self):
        img = self.image()
        ev = self.ev()
        self.assertEqual(self.init(ev, img)[0], 0)
        self.assertEqual(run(probe, "run", "--evidence", ev)[0], 0)
        self.assertEqual(run(intake, "set", "--evidence", ev, "--mount", "d1p2=/data")[0], 0)
        self.assertEqual(self.json(_layout.case_json(ev))["mounts"], {"d1p2": "/data"})
        self.assertEqual(run(intake, "set", "--evidence", ev, "--mount", "d1p2=none")[0], 0)
        case = self.json(_layout.case_json(ev))
        self.assertEqual((case["mounts"], case["mounts_unknown"]), ({}, ["d1p2"]))
        self.assertEqual(run(intake, "set", "--evidence", ev, "--mount", "d1p2=/")[0], 0)
        case = self.json(_layout.case_json(ev))
        self.assertEqual((case["mounts"], case["mounts_unknown"]), ({"d1p2": "/"}, []))
        self.assertEqual(run(intake, "set", "--evidence", ev, "--mount", "d1p2=data")[0], 2)

    def test_companion_names(self):
        stems = {"web", "web-disk1"}
        for name in ("web.vmx", "web.vmxf", "web.nvram", "web.vmsd", "web-Snapshot2.vmsn", "web-Snapshot2.vmem",
                     "web-1a2b3c4d.vmem", "web-1a2b3c4d.vmss", "vmware.log", "vmware-3.log", "WEB.VMX"):
            self.assertTrue(intake.is_companion(name, stems), name)
        for name in ("other.vmx", "web.txt", "web-notes.vmem", "vmware.log.txt", "webserver.vmx", "notvmware.log"):
            self.assertFalse(intake.is_companion(name, stems), name)

    def test_memory_and_log_files_beside_an_image_are_recorded(self):
        img = self.image()
        for name in ("m1.vmx", "m1-Snapshot1.vmem", "vmware.log", "unrelated.vmem"):
            with open(os.path.join(self.img_dir, name), "wb") as f:
                f.write(b"x" * 10)
        ev = self.ev()
        self.assertEqual(self.init(ev, img)[0], 0)
        case = self.json(_layout.case_json(ev))
        comp = sorted(os.path.basename(f["path"]) for f in case["image_files"] if f["role"] == "companion")
        self.assertEqual(comp, ["m1-Snapshot1.vmem", "m1.vmx", "vmware.log"])
        hashed = {os.path.basename(r["path"]) for r in self.rows(_layout.image_hashes(ev)) if r.get("sha256")}
        self.assertTrue(set(comp) <= hashed)


class HiveBuilder(object):
    def __init__(self):
        self.data = bytearray(b"hbin" + bytes(28))

    def cell(self, payload: bytes) -> int:
        off = len(self.data)
        size = (4 + len(payload) + 7) & ~7
        self.data += struct.pack("<i", -size) + payload + bytes(size - 4 - len(payload))
        return off

    def value(self, name: str, vtype: int, data: bytes) -> int:
        if len(data) <= 4:
            size, off = len(data) | 0x80000000, struct.unpack("<I", data.ljust(4, b"\0"))[0]
        else:
            size, off = len(data), self.cell(data)
        return self.cell(b"vk" + struct.pack("<HIIIHH", len(name), size, off, vtype, 1, 0) + name.encode("latin-1"))

    def key(self, name: str, subkeys=(), values=(), list_type=b"lf", utf16=False) -> int:
        sub = 0xFFFFFFFF
        if subkeys:
            if list_type == b"li":
                sub = self.cell(b"li" + struct.pack("<H", len(subkeys)) + b"".join(struct.pack("<I", o) for o in subkeys))
            elif list_type == b"ri":
                parts = [self.cell(b"li" + struct.pack("<HI", 1, o)) for o in subkeys]
                sub = self.cell(b"ri" + struct.pack("<H", len(parts)) + b"".join(struct.pack("<I", o) for o in parts))
            else:
                sub = self.cell(list_type + struct.pack("<H", len(subkeys)) +
                                b"".join(struct.pack("<I4s", o, b"hash") for o in subkeys))
        vals = 0xFFFFFFFF
        if values:
            vals = self.cell(b"".join(struct.pack("<I", o) for o in values))
        raw = name.encode("utf-16-le") if utf16 else name.encode("latin-1")
        nk = (b"nk" + struct.pack("<HQ", 0 if utf16 else 0x20, FT_KEY) +
              struct.pack("<IIIIIIIII", 0, 0, len(subkeys), 0, sub, 0xFFFFFFFF, len(values), vals, 0xFFFFFFFF) +
              struct.pack("<IIIIII", 0xFFFFFFFF, 0, 0, 0, 0, 0) + struct.pack("<HH", len(raw), 0) + raw)
        return self.cell(nk)

    def finish(self, root: int, seq=(5, 5), name="\\SystemRoot\\System32\\Config\\SOFTWARE") -> bytes:
        self.data += bytes(-len(self.data) % 4096)
        struct.pack_into("<II", self.data, 4, 0, len(self.data))
        base = bytearray(4096)
        struct.pack_into("<4sIIQIIIIIII", base, 0, b"regf", seq[0], seq[1], FT_KEY, 1, 3, 0, 1, root, len(self.data), 1)
        enc = name[-31:].encode("utf-16-le")                    # real hives keep the tail of the path
        base[48:48 + len(enc)] = enc
        struct.pack_into("<I", base, 508, _regf.header_checksum(bytes(base)))
        return bytes(base) + bytes(self.data)


def build_hive(seq=(5, 5), name="\\SystemRoot\\System32\\Config\\SOFTWARE") -> bytes:
    b = HiveBuilder()
    sz = lambda s: (s + "\0").encode("utf-16-le")
    cv = b.key("CurrentVersion", values=[
        b.value("ProductName", 1, sz("Test OS 1")),
        b.value("PathName", 2, sz("%SystemRoot%\\x")),
        b.value("InstallDate", 4, struct.pack("<I", 1600000000)),
        b.value("Big", 11, struct.pack("<Q", 1 << 40)),
        b.value("Multi", 7, sz("one") + sz("two") + b"\0\0"),
        b.value("DigitalProductId", 3, bytes(range(16))),
        b.value("DefaultPassword", 1, sz("hunter2")),
        b.value("", 1, sz("default value")),
    ])
    nt = b.key("Windows NT", subkeys=[cv], list_type=b"lh")
    unicode_key = b.key("Caf\u00e9 \u0e44\u0e17\u0e22", utf16=True)
    ms = b.key("Microsoft", subkeys=[nt, unicode_key], list_type=b"li")
    secrets = b.key("Secrets", subkeys=[b.key("NL$KM", values=[b.value("CurrVal", 3, b"\x01" * 32)])])
    policy = b.key("Policy", subkeys=[secrets])
    cache = b.key("Cache", values=[b.value("NL$1", 3, b"\x02" * 32)])
    root = b.key("ROOT", subkeys=[ms, policy, cache], list_type=b"ri")
    return b.finish(root, seq, name)


class TestRegf(Case):
    def test_header_and_checksum(self):
        raw = build_hive()
        with _regf.Hive(raw) as h:
            self.assertTrue(h.header["signature_ok"] and h.header["checksum_ok"] and h.header["sequences_match"])
            self.assertEqual((h.header["primary_sequence"], h.header["secondary_sequence"]), (5, 5))
            self.assertEqual(h.header["file_name"], "emRoot\\System32\\Config\\SOFTWARE")
            self.assertEqual(h.header["last_written"], "2023-11-14T22:13:20.12345Z")
        broken = bytearray(raw)
        broken[20] ^= 0xFF
        self.assertFalse(_regf.parse_header(bytes(broken[:4096]))["checksum_ok"])
        with _regf.Hive(build_hive(seq=(8, 7))) as h:
            self.assertFalse(h.header["sequences_match"])
            self.assertTrue(h.header["checksum_ok"])
        with self.assertRaises(_regf.RegfError):
            _regf.Hive(b"nope" + bytes(8000))
        self.assertFalse(_regf.parse_header(b"")["signature_ok"])
        p = tc.write(os.path.join(self.d, "SOFTWARE"), raw)
        self.assertTrue(_regf.check_header(p)["checksum_ok"])

    def test_keys_and_values(self):
        with _regf.Hive(build_hive()) as h:
            root = h.root()
            self.assertEqual(root.name, "ROOT")
            self.assertEqual([k.name for k in root.subkeys()], ["Microsoft", "Policy", "Cache"])
            self.assertEqual([k.name for k in h.open_key("Microsoft").subkeys()], ["Windows NT", "Caf\u00e9 \u0e44\u0e17\u0e22"])
            key = h.open_key("microsoft\\WINDOWS nt/CurrentVersion")
            self.assertIsNotNone(key)
            self.assertEqual(key.last_written, "2023-11-14T22:13:20.12345Z")
            self.assertIsNotNone(h.open_key("ROOT\\Microsoft"))
            self.assertIsNone(h.open_key("Microsoft\\Nope"))
            self.assertEqual(h.open_key("").name, "ROOT")
            v = {x.name: x for x in key.values()}
            self.assertEqual(len(v), 8)
            self.assertEqual(v["ProductName"].decoded(), "Test OS 1")
            self.assertEqual((v["PathName"].type_name, v["PathName"].decoded()), ("REG_EXPAND_SZ", "%SystemRoot%\\x"))
            self.assertEqual(v["InstallDate"].decoded(), 1600000000)
            self.assertTrue(v["InstallDate"].inline)
            self.assertEqual(v["Big"].decoded(), 1 << 40)
            self.assertEqual(v["Multi"].decoded(), ["one", "two"])
            self.assertIsNone(v["DigitalProductId"].decoded())
            self.assertEqual((v["DigitalProductId"].type_name, v["DigitalProductId"].size), ("REG_BINARY", 16))
            self.assertEqual(key.value("(default)").decoded(), "default value")
            self.assertEqual(key.value("productname").decoded(), "Test OS 1")
            self.assertIsNone(key.value("nope"))

    def test_damaged_cell_raises_regf_error(self):
        raw = bytearray(build_hive())
        with _regf.Hive(bytes(raw)) as h:
            off = h.open_key("Microsoft").offset
        struct.pack_into("<i", raw, 4096 + off, -(1 << 30))
        with _regf.Hive(bytes(raw)) as h:
            with self.assertRaises(_regf.RegfError):
                h.open_key("Microsoft\\Windows NT")


class TestInspectHive(Case):
    def hive(self, fname="SOFTWARE", **kw):
        return tc.write(os.path.join(self.d, fname), build_hive(**kw))

    def test_prints_values_but_not_binary_or_secrets(self):
        p = self.hive()
        code, out, err = cli("peek.py", "hive", "--file", p, "--key", "Microsoft\\Windows NT\\CurrentVersion")
        self.assertEqual(code, 0, err)
        self.assertIn("Test OS 1", out)
        self.assertIn("1600000000", out)
        self.assertIn("one | two", out)
        self.assertIn("DigitalProductId\tREG_BINARY\t<16 bytes, not shown>", out)
        self.assertNotIn("hunter2", out)
        self.assertIn("last written: 2023-11-14T22:13:20.12345Z", out)
        self.assertIn("header checksum: ok", out)
        code, out, err = cli("peek.py", "hive", "--file", p, "--key", "Microsoft\\Windows NT\\CurrentVersion",
                             "--value", "DigitalProductId")
        self.assertEqual(code, 0, err)
        self.assertIn("size: 16", out)
        self.assertNotIn("00010203", out.replace(" ", ""))
        code, out, _ = cli("peek.py", "hive", "--file", p, "--key", "Microsoft\\Windows NT\\CurrentVersion",
                           "--value", "DefaultPassword")
        self.assertNotIn("hunter2", out)
        code, out, _ = cli("peek.py", "hive", "--file", p, "--key", "Microsoft")
        self.assertIn("Windows NT", out)
        self.assertEqual(cli("peek.py", "hive", "--file", p, "--key", "Microsoft\\Nope")[0], 1)
        self.assertEqual(cli("peek.py", "hive", "--file", p + ".missing", "--key", "x")[0], 2)

    def test_sequence_mismatch_is_stated(self):
        p = self.hive(seq=(9, 8))
        code, out, _ = cli("peek.py", "hive", "--file", p, "--key", "Microsoft")
        self.assertEqual(code, 0)
        self.assertIn("NOT replayed", out)

    def test_refusals(self):
        for name in ("SAM", "SECURITY", "security", "Sam~123"):
            p = self.hive(name)
            code, out, err = cli("peek.py", "hive", "--file", p, "--key", "Microsoft")
            self.assertEqual((code, out), (1, ""), name)
            self.assertIn("refused", err)
        # a SECURITY hive under another file name is recognised by the name stored in its header
        p = self.hive("renamed.bin", name="\\SystemRoot\\System32\\Config\\SECURITY")
        code, out, err = cli("peek.py", "hive", "--file", p, "--key", "Microsoft")
        self.assertEqual((code, out), (1, ""))
        p = self.hive()
        for key in ("Policy\\Secrets", "Policy\\Secrets\\NL$KM", "policy/secrets/NL$KM", "Cache", "cache\\x",
                    "SAM\\Domains\\Account\\Users", "ROOT\\Policy\\Secrets"):
            code, out, err = cli("peek.py", "hive", "--file", p, "--key", key)
            self.assertEqual((code, out), (1, ""), key)
            self.assertIn("refused", err)
        code, out, _ = cli("peek.py", "hive", "--file", p, "--key", "Policy")     # names only
        self.assertEqual(code, 0)
        self.assertIn("Secrets", out)


# --------------------------------------------------------------------------- evtx

def evtx_record(rid: int, ft: int, payload: int = 40) -> bytes:
    size = 24 + payload + 4
    return struct.pack("<IIQQ", 0x2A2A, size, rid, ft) + b"\x0f" * payload + struct.pack("<I", size)


def evtx_chunk(first_id: int, times: list) -> bytes:
    recs = b"".join(evtx_record(first_id + i, t) for i, t in enumerate(times))
    buf = bytearray(65536)
    buf[512:512 + len(recs)] = recs
    free = 512 + len(recs)
    last_off = free - len(evtx_record(0, 0))
    struct.pack_into("<8sQQQQIIII", buf, 0, b"ElfChnk\0", first_id, first_id + len(times) - 1, first_id,
                     first_id + len(times) - 1, 128, last_off, free, zlib.crc32(bytes(buf[512:free])) & 0xFFFFFFFF)
    struct.pack_into("<I", buf, 124, zlib.crc32(bytes(buf[:120]) + bytes(buf[128:512])) & 0xFFFFFFFF)
    return bytes(buf)


def evtx_file(chunks: list, flags: int = 0) -> bytes:
    head = bytearray(4096)
    struct.pack_into("<8sQQQIHHHH", head, 0, b"ElfFile\0", 0, len(chunks) - 1, 100, 128, 1, 3, 4096, len(chunks))
    struct.pack_into("<I", head, 120, flags)
    struct.pack_into("<I", head, 124, zlib.crc32(bytes(head[:120])) & 0xFFFFFFFF)
    return bytes(head) + b"".join(chunks)


FT0 = (1700000000 + 11644473600) * 10000000


class TestEvtx(Case):
    def build(self, **kw):
        c1 = evtx_chunk(1, [FT0 + 5000000, FT0 + 20000000, FT0 + 30000000])
        c2 = evtx_chunk(4, [FT0 + 40000000, FT0 + 50000001])
        return [c1, c2, bytes(65536)]

    def test_good_file(self):
        p = tc.write(os.path.join(self.d, "a.evtx"), evtx_file(self.build(), flags=1))
        r = _evtx.check_file(p)
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["chunks_total"], r["chunks_ok"], r["chunks_bad"], r["chunks_empty"]), (3, 2, 0, 1))
        self.assertEqual(r["records"], 5)
        self.assertEqual((r["first_record_id"], r["first_record_time"]), (1, "2023-11-14T22:13:20.5Z"))
        self.assertEqual((r["last_record_id"], r["last_record_time"]), (5, "2023-11-14T22:13:25.0000001Z"))
        self.assertTrue(r["dirty"])
        code, out, err = cli("peek.py", "evtx", "--file", p)
        self.assertEqual(code, 0, err)
        self.assertIn("records: 5", out)
        self.assertIn("result: ok", out)

    def test_corrupted_chunk(self):
        chunks = self.build()
        bad = bytearray(chunks[1])
        bad[600] ^= 0xFF                                        # inside the event records
        p = tc.write(os.path.join(self.d, "b.evtx"), evtx_file([chunks[0], bytes(bad)]))
        r = _evtx.check_file(p)
        self.assertFalse(r["ok"])
        self.assertEqual((r["chunks_ok"], r["chunks_bad"]), (1, 1))
        self.assertEqual(r["bad_chunks"][0]["index"], 1)
        self.assertIn("event records CRC mismatch", r["bad_chunks"][0]["problems"])
        code, out, _ = cli("peek.py", "evtx", "--file", p)
        self.assertEqual(code, 1)
        self.assertIn("bad chunk 1", out)
        bad = bytearray(chunks[0])
        bad[30] ^= 0xFF                                         # inside the chunk header
        p = tc.write(os.path.join(self.d, "c.evtx"), evtx_file([bytes(bad), chunks[1]]))
        r = _evtx.check_file(p)
        self.assertIn("chunk header CRC mismatch", r["bad_chunks"][0]["problems"])
        garbage = b"\x55" * 65536
        p = tc.write(os.path.join(self.d, "d.evtx"), evtx_file([chunks[0], garbage]))
        self.assertEqual(_evtx.check_file(p)["bad_chunks"][0]["problems"], ["no chunk signature"])
        p = tc.write(os.path.join(self.d, "e.evtx"), evtx_file(chunks)[:-1000])
        self.assertFalse(_evtx.check_file(p)["ok"])                # truncated last chunk

    def test_initialised_chunk_without_events(self):
        """A log that never received an event: last record number and both identifiers are -1."""
        def empty(first=1, free=512, last_off=0, crc=0):
            buf = bytearray(65536)
            buf[600:700] = b"\x77" * 100          # stale bytes past the free-space offset are not covered by any CRC
            m = 0xFFFFFFFFFFFFFFFF
            struct.pack_into("<8sQQQQIIII", buf, 0, b"ElfChnk\0", first, m, m, m, 128, last_off, free, crc)
            struct.pack_into("<I", buf, 124, zlib.crc32(bytes(buf[:120]) + bytes(buf[128:512])) & 0xFFFFFFFF)
            return buf
        p = tc.write(os.path.join(self.d, "empty.evtx"), evtx_file([bytes(empty())]))
        r = _evtx.check_file(p)
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["chunks_ok"], r["chunks_bad"], r["chunks_initialised_empty"], r["records"]), (1, 0, 1, 0))
        bad = empty()
        bad[20] ^= 1                                # header changed after its CRC was written
        p = tc.write(os.path.join(self.d, "empty-badcrc.evtx"), evtx_file([bytes(bad)]))
        self.assertFalse(_evtx.check_file(p)["ok"])
        p = tc.write(os.path.join(self.d, "empty-reccrc.evtx"), evtx_file([bytes(empty(crc=5))]))
        self.assertFalse(_evtx.check_file(p)["ok"])  # the CRC of the empty record area must be 0
        # a chunk that claims records but holds none stays bad
        claims = bytearray(evtx_chunk(1, [FT0, FT0 + 1]))
        claims[512:700] = bytes(188)
        struct.pack_into("<I", claims, 124, zlib.crc32(bytes(claims[:120]) + bytes(claims[128:512])) & 0xFFFFFFFF)
        p = tc.write(os.path.join(self.d, "claims.evtx"), evtx_file([bytes(claims)]))
        self.assertFalse(_evtx.check_file(p)["ok"])

    def test_header(self):
        raw = bytearray(evtx_file(self.build()))
        raw[20] ^= 1
        p = tc.write(os.path.join(self.d, "h.evtx"), bytes(raw))
        r = _evtx.check_file(p)
        self.assertTrue(r["signature_ok"])
        self.assertFalse(r["header_crc_ok"] or r["ok"])
        p = tc.write(os.path.join(self.d, "n.evtx"), b"not an event log" * 1000)
        r = _evtx.check_file(p)
        self.assertFalse(r["signature_ok"] or r["ok"])
        self.assertEqual(cli("peek.py", "evtx", "--file", p)[0], 1)


# --------------------------------------------------------------------------- inspect head

class TestInspectHead(Case):
    def setUp(self):
        Case.setUp(self)
        self.e = self.ev()
        for cls in ("files", "restricted", "quarantine"):
            os.makedirs(os.path.join(self.e, "02_extract", cls, "d1p1"))
        _common.write_json_atomic(_layout.case_json(self.e), {"schema_version": 1})
        tc.write(os.path.join(self.e, "02_extract", "files", "d1p1", "log.txt"), "line1\nline2 \x1b[31m\nline3\n")
        tc.write(os.path.join(self.e, "02_extract", "restricted", "d1p1", "shadow"), "root:SECRETHASH\n")
        tc.write(os.path.join(self.e, "02_extract", "quarantine", "d1p1", "tool.quarantine"), "PAYLOAD\n")

    def head(self, dest, lines=2):
        return cli("peek.py", "head", "--evidence", self.e, "--dest", dest, "--lines", lines)

    def test_shows_ordinary_file(self):
        code, out, err = self.head("02_extract/files/d1p1/log.txt")
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "line1\nline2 \\x1b[31m\n")

    def test_refuses_restricted_and_quarantine(self):
        for dest in ("02_extract/restricted/d1p1/shadow", "02_extract/quarantine/d1p1/tool.quarantine",
                     "02_extract/files/../restricted/d1p1/shadow", "02_extract/restricted"):
            code, out, err = self.head(dest)
            self.assertEqual((code, out), (1, ""), dest)
            self.assertIn("refused", err)
        os.symlink(os.path.join(self.e, "02_extract", "restricted", "d1p1", "shadow"),
                   os.path.join(self.e, "02_extract", "files", "d1p1", "link"))
        self.assertEqual(self.head("02_extract/files/d1p1/link")[:2], (1, ""))
        self.assertEqual(self.head("../outside")[0], 1)
        self.assertEqual(self.head("02_extract/files/d1p1/nope")[0], 2)

    def test_refuses_what_the_manifest_classes_as_restricted(self):
        with _common.TsvWriter(_layout.manifest(self.e), _layout.MANIFEST_COLUMNS) as w:
            w.write({"dest": "02_extract/files/d1p1/log.txt", "class": "restricted"})
        self.assertEqual(self.head("02_extract/files/d1p1/log.txt")[:2], (1, ""))


class TestNoSideEffects(unittest.TestCase):
    def test_no_script_is_named_like_a_standard_module(self):
        std = set(getattr(sys, "stdlib_module_names", ())) | set(sys.builtin_module_names) | {"inspect"}
        for f in os.listdir(SCRIPTS):
            if f.endswith(".py"):
                self.assertNotIn(f[:-3], std, f)
        code = ("import sys; sys.path.insert(0, %r); import dataclasses, inspect; "
                "assert hasattr(inspect, 'signature'); import _ntfs; print(inspect.__name__)" % SCRIPTS)
        p = subprocess.run([sys.executable, "-I", "-B", "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "inspect"), p.stderr)

    def test_help_states_what_is_written(self):
        for script, sub, word in (("intake.py", "init", "Writes"), ("intake.py", "set", "Writes"),
                                  ("probe.py", "run", "Writes"), ("probe.py", "flag", "Writes"),
                                  ("listing.py", "run", "Writes"), ("peek.py", "hive", "Writes nothing"),
                                  ("peek.py", "evtx", "Writes nothing"), ("peek.py", "head", "Writes nothing"),
                                  ("peek.py", "stat", "Writes nothing")):
            code, out, err = cli(script, sub, "--help")
            self.assertEqual(code, 0, err)
            self.assertIn(word, out)
        self.assertEqual(cli("intake.py")[0], 2)

    def test_nothing_written_into_the_skill_directory(self):
        root = _layout.skill_root()
        for base, dirs, files in os.walk(root):
            self.assertNotIn("__pycache__", dirs, base)
            for f in files:
                self.assertFalse(f.endswith((".pyc", ".partial")) or ".tmp." in f, os.path.join(base, f))


if __name__ == "__main__":
    unittest.main()
