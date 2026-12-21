"""End-to-end tests: the real entry scripts, run as separate processes, from intake to deletion.

Every image is synthetic and is built in a temporary directory; the only files ever deleted
are those images. The artifact lists are the ones shipped with the skill. Run:
  python3 -I -B <skill-root>/scripts/test_e2e.py
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest

import _common
import _layout
import _match
import extract
import test_container as tc
import test_stage2 as t2

SCRIPTS = os.path.dirname(os.path.realpath(__file__))
SECTOR = 512
MIB = 1 << 20
ESP_GUID = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
WINDOW = t2.WINDOW


def cli(script, *argv):
    p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, script)] + [str(a) for a in argv],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, errors="replace",
                       timeout=900)
    return p.returncode, p.stdout


def ntfs_disk() -> bytes:
    """MBR disk: 1 MiB, one NTFS partition, 1 MiB after it."""
    nt = bytes(t2.NtImage().buf)
    size = (2 * MIB + len(nt) + tc.COV - 1) // tc.COV * tc.COV
    img = bytearray(size)
    tc.put(img, 0, tc.mbr_sector([tc.mbr_entry(0x07, MIB // SECTOR, len(nt) // SECTOR, True)]))
    tc.put(img, MIB, nt)
    tc.put(img, MIB + len(nt) + 70000, b"E2E-GAP-TEXT")
    return bytes(img)


def uefi_disk(esp_fill: bytes = b"EFI-LOADER-BYTES") -> tuple:
    """GPT disk: FAT EFI system partition (1 MiB), ext4 root, 1 MiB after it.
    -> (image bytes, offset of the ESP, size of the ESP)"""
    rootvol, _files = t2.build_root()
    ext = t2.vol_bytes(rootvol)
    esp = bytearray(MIB)
    tc.sig_fat(esp, 0)
    for off in range(4096, MIB, 65536):
        esp[off:off + len(esp_fill)] = esp_fill
    size = (MIB + len(esp) + len(ext) + MIB + tc.COV - 1) // tc.COV * tc.COV
    img = bytearray(size)
    tc.put(img, MIB, bytes(esp))
    tc.put(img, 2 * MIB, ext)
    tc.build_gpt(img, [(ESP_GUID, MIB // SECTOR, len(esp) // SECTOR, "EFI system partition"),
                       (tc.LINUX_FS, 2 * MIB // SECTOR, len(ext) // SECTOR, "root")])
    return bytes(img), MIB, len(esp)


def write_sparse(path: str, data: bytes) -> dict:
    desc = tc.descriptor("monolithicSparse", ['RW %d SPARSE "%s"' % (len(data) // SECTOR, os.path.basename(path))])
    blob, lay = tc.build_sparse(data, desc)
    tc.write(path, blob)
    return {"blob": blob, "layout": lay}


class Flow(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="vmdkfc-e2e-"))
        self.img_dir = os.path.join(self.tmp, "images")
        os.mkdir(self.img_dir)
        self.ev = os.path.join(self.tmp, "evidence")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ok(self, script, *argv, code=0):
        rc, text = cli(script, *argv)
        self.assertEqual(rc, code, "%s %s\n%s" % (script, " ".join(str(a) for a in argv), text))
        return text

    def rows(self, path):
        return list(_common.read_tsv(path)) if os.path.isfile(path) else []

    def json(self, path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    # ------------------------------------------------------------------ the stages
    def collect(self, images: list, lists: list, mounts=(), extract_code=0, extract_extra=()):
        ev = self.ev
        args = ["init", "--evidence", ev, "--machine", "e2e-machine", "--settle-seconds", "0"]
        for i in images:
            args += ["--image", i]
        self.ok("intake.py", *args)
        args = ["set", "--evidence", ev, "--window-start", WINDOW[0], "--window-end", WINDOW[1],
                "--budget-gb", "1", "--decision", "extract-delete"]
        for m in mounts:
            args += ["--mount", m]
        self.ok("intake.py", *args)
        self.ok("probe.py", "run", "--evidence", ev)
        self.ok("listing.py", "run", "--evidence", ev)
        self.ok("extract.py", "plan", "--evidence", ev, "--lists", *lists, "--window")
        text = self.ok("extract.py", "run", "--evidence", ev, "--lists", *(list(lists) + ["--window"] + list(extract_extra)),
                       code=extract_code)
        ind = os.path.join(self.tmp, "indicators.tsv")
        with open(ind, "w", encoding="utf-8") as f:
            f.write("kind\tvalue\tsource\nstring\tE2E-GAP-TEXT\ttest\nname\tEVILHOST-ALPHA\ttest\n")
        self.ok("sweep.py", "run", "--evidence", ev, "--indicators", ind, "--scope", "all")
        return text

    def mark_stages(self):
        """The stages no script runs: the agent records them with the file each one produced."""
        ev = self.ev
        os.makedirs(os.path.join(ev, "05_report"), exist_ok=True)
        for stage in _layout.MANUAL_STAGES:
            rel = "05_report/%s.md" % stage
            with open(os.path.join(ev, rel), "w", encoding="utf-8") as f:
                f.write("# %s\n\nwritten by the end-to-end test\n" % stage + "- a finding of this stage\n" * 12)
            args = ["stage", "--evidence", ev, "--done", stage, "--artifact", rel]
            if stage == "identify":
                args += ["--note", "synthetic image: it has no operating system to identify"]
            self.ok("intake.py", *args)

    def verify_and_review(self):
        ev = self.ev
        self.mark_stages()
        self.ok("verify.py", "all", "--evidence", ev, "--sample", "50", "--rehash")
        self.ok("crosscheck.py", "none", "--evidence", ev, "--reason", "no independent reader is installed on this host")
        self.ok("review.py", "start", "--evidence", ev, "--reviewer", "independent reviewer (test)")
        self.ok("review.py", "close", "--evidence", ev)

    def gate(self, code=0) -> dict:
        self.gate_text = self.ok("gate.py", "run", "--evidence", self.ev, code=code)
        # the file this run wrote: newest by modification time (evaluated_at has one-second
        # resolution, so two runs in the same second cannot be told apart by it)
        paths = [os.path.join(_layout.gate_dir(self.ev), n) for n in os.listdir(_layout.gate_dir(self.ev))
                 if n.startswith("gate-")]
        return self.json(max(paths, key=lambda q: os.stat(q).st_mtime_ns))

    def delete(self, res: dict, files: list, with_needs=True, execute=True, code=0, drop=None):
        gid = res["gate_id"]
        args = ["run", "--evidence", self.ev, "--gate-id", gid]
        for f in files:
            args += ["--file", f]
        args += ["--confirm-text", "\n".join(["DELETE %s" % gid] + list(files)),
                 "--ack-legal-hold", "no duty to keep these test images; nobody else holds a copy",
                 "--ack-single-copy", "this evidence set is the only copy and that is accepted"]
        if with_needs:
            for i, n in enumerate(res["needs"]):
                if drop is not None and i == drop:
                    continue
                text = "user statement number %d about %s %s" % (i, n["type"], n["key"])
                if n["type"] == "needs-user-waiver":
                    args += ["--waive-row", "%s=%s" % (n["key"], text)]
                else:
                    args += [n["flag"].split(" ")[0], text]
        if execute:
            args.append("--execute")
        rc, text = cli("delete_image.py", *args)
        self.assertEqual(rc, code, text)
        return text

    def check(self, res: dict, n: int) -> dict:
        return [c for c in res["checks"] if c["n"] == n][0]

    def full_run(self, images: list, files: list, lists: list, mounts=()) -> dict:
        """Collect, verify, review, gate, plan, refuse without acknowledgements, delete."""
        self.collect(images, lists, mounts)
        # the gate cannot pass before verification, cross-check record and review exist
        early = self.gate(code=1)
        self.assertFalse(early["passed"])
        self.verify_and_review()
        res = self.gate()
        self.assertTrue(res["passed"], json.dumps(res["checks"], indent=1)[:6000])
        self.assertEqual(self.check(res, 4)["lists"], lists)
        self.assertEqual(sorted(f["path"] for f in res["files"] if f["deletable"]), sorted(files),
                         json.dumps(res["files"], indent=1))
        self.assertIn(("needs-user-ack", "no-crosscheck"), [(n["type"], n["key"]) for n in res["needs"]])
        # acknowledgements are pending: the gate never calls that "PASSED"
        self.assertNotIn("PASSED", self.gate_text)
        self.assertIn("still needed from the user", self.gate_text)
        # where the image came from is always put to the user (here: no hash from the sender at all)
        origin = [n for n in res["needs"] if n["key"] == "image-origin"]
        self.assertEqual(len(origin), 1)
        self.assertIn("no hash from the sender was given", origin[0]["why"][0])
        gid = res["gate_id"]
        plan = ["plan", "--evidence", self.ev, "--gate-id", gid]
        for f in files:
            plan += ["--file", f]
        self.ok("delete_image.py", *plan)
        # refused: no gate acknowledgements at all, then each one missing in turn
        text = self.delete(res, files, with_needs=False, code=1)
        self.assertIn("REFUSED", text)
        for i in range(len(res["needs"])):
            self.assertIn("REFUSED", self.delete(res, files, drop=i, code=1))
        # refused: a sentence holding the gate id and every path is not the confirmation block
        args = ["run", "--evidence", self.ev, "--gate-id", gid, "--execute",
                "--confirm-text", "I confirm gate %s: delete %s" % (gid, " ".join(files)),
                "--ack-legal-hold", "no duty to keep these test images", "--ack-single-copy", "one copy is accepted"]
        for f in files:
            args += ["--file", f]
        rc, text = cli("delete_image.py", *args)
        self.assertEqual(rc, 1, text)
        self.assertIn("is not the confirmation block", text)
        # refused: wrong gate id
        bad = dict(res, gate_id="0" * 12)
        self.assertIn("REFUSED", self.delete(bad, files, code=1))
        for f in files:
            self.assertTrue(os.path.isfile(f), f)
        # dry run deletes nothing
        self.assertIn("DRY RUN", self.delete(res, files, execute=False))
        for f in files:
            self.assertTrue(os.path.isfile(f), f)
        text = self.delete(res, files)
        for f in files:
            self.assertFalse(os.path.lexists(f), f)
            self.assertIn("deleted %s" % f, text)
        log = self.rows(_layout.deletion_log(self.ev))
        self.assertEqual(sorted(r["path"] for r in log), sorted(files))
        self.assertTrue(all(r["gate_id"] == gid for r in log))
        # the evidence set is intact after the deletion
        self.ok("verify.py", "sums", "--evidence", self.ev, "--check")
        # every run of an entry script is in the action log, refusals included
        acts = self.rows(_common.actions_path(self.ev))
        seen = set((r["script"], r["subcommand"], r["exit"]) for r in acts)
        for want in (("intake.py", "init", "0"), ("intake.py", "stage", "0"), ("probe.py", "run", "0"),
                     ("gate.py", "run", "1"), ("gate.py", "run", "0"), ("review.py", "close", "0"),
                     ("verify.py", "all", "0"), ("crosscheck.py", "none", "0"),
                     ("delete_image.py", "run", "1"), ("delete_image.py", "run", "0")):
            self.assertIn(want, seen)
        last = [r for r in acts if r["script"] == "delete_image.py"][-1]
        self.assertIn("--execute", last["argv"])
        self.assertIn(gid, last["argv"])
        return res


class TestWindowsDisk(Flow):
    def test_sweep_run_after_the_review_voids_it_and_its_hit_files_are_asked(self):
        """Review 3, T2, with the skill's own commands: `sweep.py run` after `review.py close`."""
        img = os.path.join(self.img_dir, "win.vmdk")
        write_sparse(img, ntfs_disk())
        self.collect([img], ["windows"])
        self.verify_and_review()
        res = self.gate()
        self.assertTrue(res["passed"], json.dumps(res["checks"], indent=1)[:4000])
        todo = self.rows(_layout.hit_files_tsv(self.ev))
        self.assertTrue(todo, "the synthetic disk holds an indicator in a file that is not collected")
        need = [n for n in res["needs"] if n["key"] == "sweep-hits"]
        self.assertEqual(len(need), 1)
        self.assertIn("%d file(s) hold a known indicator" % len(todo), need[0]["why"][0])
        self.assertIn(todo[0]["path"], need[0]["why"][0])
        self.assertEqual(self.check(res, 13)["status"], "needs-user-ack")
        text = self.ok("delete_image.py", "plan", "--evidence", self.ev, "--gate-id", res["gate_id"], "--file", img)
        self.assertIn("%d file(s) hold a known indicator and were not collected" % len(todo), text)
        self.assertIn("--ack-sweep-hits TEXT", text)
        # a sweep with other indicators after the review: new gate id, review void, nothing deletable
        ind = os.path.join(self.tmp, "indicators2.tsv")
        with open(ind, "w", encoding="utf-8") as f:
            f.write("kind\tvalue\tsource\nstring\tE2E-GAP-TEXT\ttest\nname\tEVILHOST-BETA\ttest\n")
        self.ok("sweep.py", "run", "--evidence", self.ev, "--indicators", ind, "--scope", "all")
        res2 = self.gate(code=1)
        self.assertNotEqual(res2["gate_id"], res["gate_id"])
        self.assertFalse(res2["passed"])
        self.assertIn("the indicator sweep's output or the indicators file (04_sweep/) changed",
                      " ".join(self.check(res2, 9)["detail"]))
        self.assertIn("REFUSED", self.delete(res, [img], code=1))
        self.assertTrue(os.path.isfile(img))

    def test_mbr_ntfs_from_intake_to_deletion(self):
        img = os.path.join(self.img_dir, "win.vmdk")
        write_sparse(img, ntfs_disk())
        res = self.full_run([img], [img], ["windows"])
        man = self.rows(_layout.manifest(self.ev))
        by_dest = {r["dest"]: r for r in man}
        # raw objects of the shipped windows list: $MFT, $LogFile, each volume's boot region and the disk's first 1 MiB
        rows = set(rid for r in man for rid in r["row"].split(","))
        for rid in ("W-FS-01", "W-FS-05", "window"):
            self.assertIn(rid, rows)
        self.assertIn("d1", set(r["volume"] for r in man if "W-FS-05" in r["row"].split(",")))
        self.assertIn("d1p1", set(r["volume"] for r in man if "W-FS-05" in r["row"].split(",")))
        # the files changed inside the incident window were collected
        srcs = set(r["src_path"] for r in man)
        self.assertTrue({"/docs/recent.txt", "/docs/bigrecent.bin"} <= srcs, sorted(srcs))
        for dest in by_dest:
            self.assertTrue(os.path.isfile(os.path.join(self.ev, dest)), dest)
        prog = self.json(_common.progress_path(self.ev))
        self.assertIn("list:windows", prog["stages"]["extract"]["artifacts"])
        self.assertTrue(_common.stage_done(self.ev, "extract"))
        self.assertEqual(self.check(res, 2)["status"], "pass")

    def test_memory_and_config_files_go_only_with_their_copy(self):
        img = os.path.join(self.img_dir, "win.vmdk")
        write_sparse(img, ntfs_disk())
        vmx = os.path.join(self.img_dir, "win.vmx")
        vmem = os.path.join(self.img_dir, "win-Snapshot1.vmem")
        with open(vmx, "w") as f:
            f.write('displayName = "e2e"\n')
        with open(vmem, "wb") as f:
            f.write(tc.pattern(70000, "memory"))
        self.collect([img], ["windows"])
        self.verify_and_review()
        res = self.gate()
        by_path = {f["path"]: f for f in res["files"]}
        self.assertEqual(sorted(by_path), sorted([img, vmx, vmem]))
        man = [r for r in self.rows(_layout.manifest(self.ev)) if r["volume"] == _layout.COMPANION_VOLUME]
        self.assertEqual(sorted(r["src_path"] for r in man), sorted([vmx, vmem]), "extract.py did not copy them")
        self.assertTrue(all(f["deletable"] for f in by_path.values()), json.dumps(res["files"], indent=1))
        # take the memory file's row away: that file is no longer deletable, and delete refuses it
        rows = self.rows(_layout.manifest(self.ev))
        _common.write_tsv(_layout.manifest(self.ev), _layout.MANIFEST_COLUMNS,
                          [r for r in rows if r["src_path"] != vmem])
        res2 = self.gate(code=1)
        f2 = {f["path"]: f for f in res2["files"]}[vmem]
        self.assertFalse(f2["deletable"])
        self.assertIn("companion file is not in the evidence set", " ".join(f2["reasons"]))
        self.assertIn("REFUSED", self.delete(res2, [vmem], code=1))
        self.assertTrue(os.path.isfile(vmem))

    def test_paths_file_run_keeps_the_recorded_lists(self):
        img = os.path.join(self.img_dir, "win.vmdk")
        write_sparse(img, ntfs_disk())
        self.collect([img], ["windows"])
        pf = os.path.join(self.tmp, "paths.tsv")
        with open(pf, "w", encoding="utf-8") as f:
            f.write("d1p1\t/docs/note.bin\n")
        self.ok("extract.py", "run", "--evidence", self.ev, "--paths-file", pf, "--reason", "asked for by the analyst")
        arts = self.json(_common.progress_path(self.ev))["stages"]["extract"]["artifacts"]
        self.assertEqual([a for a in arts if a.startswith("list:")], ["list:windows"])
        self.assertIn("/docs/note.bin", [r["src_path"] for r in self.rows(_layout.manifest(self.ev))])


class TestUefiLinuxDisk(Flow):
    def test_gpt_fat_esp_and_ext4_from_intake_to_deletion(self):
        data, esp_off, esp_size = uefi_disk()
        desc = tc.flat_disk(self.img_dir, "lin", data)
        flat = os.path.join(self.img_dir, "lin-flat.vmdk")
        res = self.full_run([desc], [desc, flat], ["linux"], mounts=["d1p2=/"])
        man = self.rows(_layout.manifest(self.ev))
        # the EFI system partition cannot be listed: it is in the evidence set whole
        whole = [r for r in man if r["volume"] == "d1p1" and r["dest"].endswith("/volume.bin")]
        self.assertEqual(len(whole), 1, [r["dest"] for r in man if r["volume"] == "d1p1"])
        r = whole[0]
        self.assertEqual((r["row"], r["priority"], r["class"], r["bytes_written"]),
                         (_match.UNSUPPORTED_ROW, "P0", "raw", str(esp_size)))
        self.assertEqual(r["dest"], "02_extract/raw/d1p1/volume.bin")
        with open(os.path.join(self.ev, r["dest"]), "rb") as f:
            self.assertEqual(f.read(), data[esp_off:esp_off + esp_size])
        self.assertIn("whole-volume:fat", r["note"])
        self.assertTrue(any("d1p1" in line and "collected raw in full" in line for line in self.check(res, 2)["detail"]),
                        self.check(res, 2))
        self.assertTrue(any("unsupported_fs" in line and "collected raw in full" in line
                            for line in self.check(res, 8)["detail"]), self.check(res, 8))
        srcs = set((x["volume"], x["src_path"]) for x in man)
        for p in ("/etc/passwd", "/etc/shadow", "/data/recent.log"):
            self.assertIn(("d1p2", p), srcs)
        shadow = [x for x in man if x["src_path"] == "/etc/shadow"][0]
        self.assertEqual(shadow["class"], "restricted")
        self.assertEqual(os.stat(os.path.join(self.ev, shadow["dest"])).st_mode & 0o777, 0o600)

    def xfs_flat_disk(self, name: str) -> tuple:
        """MBR disk: 1 MiB, one partition holding the XFS fixture ``name``, 1 MiB after it, written
        sparsely. -> (descriptor path, flat extent path, fixture volume)"""
        import test_xfs
        v = test_xfs.Vol(name)
        flat = os.path.join(self.img_dir, "xfs-flat.vmdk")
        total = MIB + v.size + MIB
        with open(flat, "wb") as f:
            f.truncate(total)
            f.write(tc.mbr_sector([tc.mbr_entry(0x83, MIB // SECTOR, v.size // SECTOR)]))
            for k, b in v.blocks.items():
                f.seek(MIB + k * v.bs)
                f.write(b)
        desc = tc.write(os.path.join(self.img_dir, "xfs.vmdk"),
                        tc.descriptor("monolithicFlat", ['RW %d FLAT "xfs-flat.vmdk" 0' % (total // SECTOR)]))
        return desc, flat, v

    def test_xfs_from_intake_to_deletion(self):
        desc, flat, v = self.xfs_flat_disk("xfs-v5")
        res = self.full_run([desc], [desc, flat], ["linux"], mounts=["d1p1=/"])
        vols = self.json(_layout.volumes_json(self.ev))["volumes"]
        x = [vv for vv in vols if vv["id"] == "d1p1"][0]
        self.assertEqual((x["fstype"], x["supported"]), ("xfs", True))
        lj = self.json(_layout.listing_json(self.ev, "d1p1"))
        self.assertTrue(lj["complete"], lj)
        self.assertEqual(lj["log_state"], "clean")
        self.assertFalse(lj["needs_recovery"])
        man = self.rows(_layout.manifest(self.ev))
        srcs = {(r["volume"], r["src_path"]): r for r in man}
        truth = v.truth()
        # /etc/passwd has a hard link: the inode is collected once, under one of its two names
        pw = [srcs[k] for k in (("d1p1", "/etc/passwd"), ("d1p1", "/opt/app/hardlink-to-passwd")) if k in srcs]
        self.assertEqual([r["sha256"] for r in pw], [truth["/etc/passwd"]["sha256"]])
        self.assertEqual(srcs[("d1p1", "/var/log/frag.log")]["sha256"], truth["/var/log/frag.log"]["sha256"])
        log = [r for r in man if r["volume"] == "d1p1" and r["dest"].endswith("/xfs-log.bin.gz")]
        self.assertEqual(len(log), 1, [r["dest"] for r in man if r["volume"] == "d1p1"][:20])
        self.assertEqual((log[0]["priority"], log[0]["src_path"]), ("P0", "<raw:xfs-log>"))
        import gzip
        import hashlib
        import _xfs
        off, ln = _xfs.XfsFS(v).log_range()
        with gzip.open(os.path.join(self.ev, log[0]["dest"]), "rb") as f:
            got = f.read()
        self.assertEqual(len(got), ln)
        self.assertEqual(got, v.read(off, ln))
        with open(os.path.join(self.ev, log[0]["dest"]), "rb") as f:          # sha256 is of the stored file
            self.assertEqual(log[0]["sha256"], hashlib.sha256(f.read()).hexdigest())
        self.assertTrue(res["passed"])

    def test_without_the_esp_copy_the_gate_blocks_the_disk(self):
        """What the built-in rule is for: take the whole-volume row away and nothing is deletable."""
        data, _off, _size = uefi_disk()
        img = os.path.join(self.img_dir, "lin.vmdk")
        write_sparse(img, data)
        self.collect([img], ["linux"], mounts=["d1p2=/"])
        man = self.rows(_layout.manifest(self.ev))
        keep = [r for r in man if not (r["volume"] == "d1p1" and r["dest"].endswith("/volume.bin"))]
        self.assertEqual(len(keep), len(man) - 1)
        os.remove(os.path.join(self.ev, "02_extract/raw/d1p1/volume.bin"))
        os.remove(os.path.join(self.ev, "02_extract/raw/d1p1/volume.bin.runs.tsv"))
        _common.write_tsv(_layout.manifest(self.ev), _layout.MANIFEST_COLUMNS, keep)
        self.verify_and_review()
        res = self.gate(code=1)
        self.assertEqual([f["path"] for f in res["files"] if f["deletable"]], [])
        reasons = " ".join(res["files"][0]["reasons"])
        self.assertIn("d1p1", reasons)
        self.assertIn("not collected raw in full", reasons)
        self.assertIn("REFUSED", self.delete(res, [img], code=1))
        self.assertTrue(os.path.isfile(img))

    def test_esp_in_a_damaged_container_is_a_failure_not_zeros(self):
        """The container has lost the grains that hold the ESP: FAILED, no file of zeros."""
        rootvol, _files = t2.build_root()
        ext = t2.vol_bytes(rootvol)
        esp = bytearray(MIB)
        tc.sig_fat(esp, 0)
        esp[4096:] = tc.pattern(MIB - 4096, "esp")
        esp_off = (MIB + len(ext) + tc.GB - 1) // tc.GB * tc.GB           # the ESP is the last data on the disk
        size = (esp_off + MIB + MIB + tc.COV - 1) // tc.COV * tc.COV
        img = bytearray(size)
        tc.put(img, MIB, ext)
        tc.put(img, esp_off, bytes(esp))
        tc.build_gpt(img, [(tc.LINUX_FS, MIB // SECTOR, len(ext) // SECTOR, "root"),
                           (ESP_GUID, esp_off // SECTOR, MIB // SECTOR, "EFI system partition")])
        path = os.path.join(self.img_dir, "cut.vmdk")
        made = write_sparse(path, bytes(img))
        blob = made["blob"]
        # Grains are stored in ascending order and the file ends with them: the last ones are the
        # three grains of the backup GPT, before them the 128 grains of the ESP. Cut the file so
        # that the backup GPT and the second half of the ESP are gone.
        cut = len(blob) - (3 + 64) * tc.GB
        self.assertGreater(cut, made["layout"]["overhead"] * SECTOR)
        with open(path, "r+b") as f:
            f.truncate(cut)
        ev = self.ev
        self.ok("intake.py", "init", "--evidence", ev, "--machine", "e2e-cut", "--settle-seconds", "0", "--image", path)
        self.ok("intake.py", "set", "--evidence", ev, "--window-start", WINDOW[0], "--window-end", WINDOW[1],
                "--decision", "extract-delete", "--mount", "d1p1=/")
        rc, text = cli("probe.py", "run", "--evidence", ev)
        disks = self.json(_layout.disks_json(ev))
        self.assertFalse(disks["disks"][0]["integrity"]["complete"], text)
        cli("listing.py", "run", "--evidence", ev)
        rc, text = cli("extract.py", "run", "--evidence", ev, "--lists", "linux")
        self.assertEqual(rc, 1, text)
        failed = [r for r in self.rows(_layout.failed(ev)) if r["row"] == _match.UNSUPPORTED_ROW]
        self.assertEqual([(r["volume"], r["priority"]) for r in failed], [("d1p2", "P0")], text)
        self.assertTrue(failed[0]["reason"].startswith("unreadable-range:"), failed[0]["reason"])
        self.assertFalse(os.path.exists(os.path.join(ev, "02_extract/raw/d1p2/volume.bin")))
        self.assertEqual([r for r in self.rows(_layout.manifest(ev)) if r["dest"].endswith("volume.bin")], [])
        raw_dir = os.path.join(ev, "02_extract/raw/d1p2")
        left = os.listdir(raw_dir) if os.path.isdir(raw_dir) else []
        self.assertEqual([x for x in left if x.startswith(".part-") or x.startswith("volume.bin")], [])


class TestWholeVolumeRule(Flow):
    def run_in_process(self, mod, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = mod.main([str(a) for a in argv])
            except SystemExit as x:
                code = x.code if isinstance(x.code, int) else (0 if x.code is None else 2)
        return code, out.getvalue() + err.getvalue()

    def prepare(self, data: bytes, mount: str) -> str:
        img = os.path.join(self.img_dir, "disk.vmdk")
        write_sparse(img, data)
        ev = self.ev
        self.ok("intake.py", "init", "--evidence", ev, "--machine", "e2e-machine", "--settle-seconds", "0", "--image", img)
        self.ok("intake.py", "set", "--evidence", ev, "--window-start", WINDOW[0], "--window-end", WINDOW[1],
                "--decision", "extract-delete", "--mount", mount)
        self.ok("probe.py", "run", "--evidence", ev)
        self.ok("listing.py", "run", "--evidence", ev)
        return img

    def test_volume_above_the_automatic_limit_needs_to_be_named(self):
        data, esp_off, esp_size = uefi_disk()
        self.prepare(data, "d1p2=/")
        ev = self.ev
        limit = _match.UNSUPPORTED_AUTO_LIMIT
        _match.UNSUPPORTED_AUTO_LIMIT = 4096             # the test ESP holds more than this
        try:
            self.assertEqual(limit, 1 << 30)
            code, text = self.run_in_process(extract, "run", "--evidence", ev, "--lists", "linux")
            self.assertEqual(code, 0, text)
            self.assertIn("--raw-volume d1p1", text)
            self.assertFalse(os.path.exists(os.path.join(ev, "02_extract/raw/d1p1/volume.bin")))
            skipped = [r for r in self.rows(_layout.skipped(ev)) if r["row"] == _match.UNSUPPORTED_ROW]
            self.assertEqual([(r["volume"], r["priority"]) for r in skipped], [("d1p1", "P0")])
            self.assertTrue(skipped[0]["reason"].startswith("unsupported-volume-over-auto-limit:"), skipped[0]["reason"])
            # the gate does not accept the disk without it
            rc, out = cli("gate.py", "run", "--evidence", ev)
            self.assertEqual(rc, 1)
            self.assertIn("volume d1p1 is unsupported (fat) and is not collected raw in full", out)
            # a volume that is readable, a gap, or unknown is not accepted by --raw-volume
            for vid in ("d1p2", "d1gap0", "nope"):
                code, text = self.run_in_process(extract, "run", "--evidence", ev, "--lists", "linux", "--raw-volume", vid)
                self.assertEqual(code, 2, text)
            pf = os.path.join(self.tmp, "p.tsv")
            with open(pf, "w") as f:
                f.write("d1p2\t/etc/passwd\n")
            code, text = self.run_in_process(extract, "run", "--evidence", ev, "--paths-file", pf, "--reason", "r",
                                             "--raw-volume", "d1p1")
            self.assertEqual(code, 2, text)
            # named: collected, and the earlier SKIPPED row is gone
            code, text = self.run_in_process(extract, "run", "--evidence", ev, "--raw-volume", "d1p1")
            self.assertEqual(code, 0, text)
            with open(os.path.join(ev, "02_extract/raw/d1p1/volume.bin"), "rb") as f:
                self.assertEqual(f.read(), data[esp_off:esp_off + esp_size])
            self.assertEqual([r for r in self.rows(_layout.skipped(ev)) if r["row"] == _match.UNSUPPORTED_ROW], [])
            arts = self.json(_common.progress_path(ev))["stages"]["extract"]["artifacts"]
            self.assertEqual([a for a in arts if a.startswith("list:")], ["list:linux"])     # kept by the later run
        finally:
            _match.UNSUPPORTED_AUTO_LIMIT = limit

    def test_holes_of_a_sparse_container_stay_holes(self):
        """A volume with unrecognised content: only what the container holds is read; the rest are zeros."""
        rootvol, _files = t2.build_root()
        ext = t2.vol_bytes(rootvol)
        part = 8 * MIB
        size = (MIB + len(ext) + part + MIB + tc.COV - 1) // tc.COV * tc.COV
        img = bytearray(size)
        tc.put(img, MIB, ext)
        p_off = MIB + len(ext)
        p_off += -p_off % tc.GB
        tc.put(img, p_off + 5 * MIB, b"something unrecognised" * 10)
        tc.build_gpt(img, [(tc.LINUX_FS, MIB // SECTOR, len(ext) // SECTOR, "root"),
                           (tc.MS_DATA, p_off // SECTOR, part // SECTOR, "data")])
        self.prepare(bytes(img), "d1p1=/")
        ev = self.ev
        self.ok("extract.py", "run", "--evidence", ev, "--lists", "linux")
        row = [r for r in self.rows(_layout.manifest(ev)) if r["dest"] == "02_extract/raw/d1p2/volume.bin"][0]
        self.assertEqual(row["bytes_written"], str(part))
        self.assertIn("sparse:holes-preserved", row["note"])
        self.assertIn("whole-volume:unknown", row["note"])
        dest = os.path.join(ev, row["dest"])
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), bytes(img[p_off:p_off + part]))
        runs = self.rows(dest + ".runs.tsv")
        self.assertEqual([(r["offset"], r["length"]) for r in runs], [(str(5 * MIB), str(tc.GB))])
        self.ok("verify.py", "structure", "--evidence", ev)

    def test_encrypted_volume_is_never_copied_and_blocks(self):
        rootvol, _files = t2.build_root()
        ext = t2.vol_bytes(rootvol)
        size = (MIB + len(ext) + 2 * MIB + tc.COV - 1) // tc.COV * tc.COV
        img = bytearray(size)
        tc.put(img, MIB, ext)
        l_off = MIB + len(ext)
        tc.sig_luks(img, l_off)
        tc.build_gpt(img, [(tc.LINUX_FS, MIB // SECTOR, len(ext) // SECTOR, "root"),
                           (tc.LINUX_FS, l_off // SECTOR, MIB // SECTOR, "secret")])
        self.prepare(bytes(img), "d1p1=/")
        ev = self.ev
        text = self.ok("extract.py", "run", "--evidence", ev, "--lists", "linux")
        self.assertIn("volume d1p2 is encrypted (luks)", text)
        rc, text = cli("extract.py", "run", "--evidence", ev, "--lists", "linux", "--raw-volume", "d1p2")
        self.assertEqual(rc, 1, text)
        self.assertIn("ciphertext", text)
        self.assertFalse(os.path.exists(os.path.join(ev, "02_extract/raw/d1p2/volume.bin")))
        self.assertEqual([r for r in self.rows(_layout.manifest(ev)) if r["row"] == _match.UNSUPPORTED_ROW], [])
        self.verify_and_review()
        res = self.gate(code=1)
        self.assertEqual([f for f in res["files"] if f["deletable"]], [])
        self.assertIn("encrypted", " ".join(res["files"][0]["reasons"]))


class TestSymlinkedImageFolder(Flow):
    def test_image_given_through_a_symlinked_folder(self):
        real_dir = os.path.join(self.tmp, "store", "vm")
        os.makedirs(real_dir)
        link_dir = os.path.join(self.tmp, "incoming")
        os.symlink(real_dir, link_dir)
        real = os.path.join(real_dir, "win.vmdk")
        write_sparse(real, ntfs_disk())
        with open(os.path.join(real_dir, "notes.txt"), "w") as f:
            f.write("not an image; must survive\n")
        given = os.path.join(link_dir, "win.vmdk")
        self.assertNotEqual(given, real)
        self.collect([given], ["windows"])
        case = self.json(_layout.case_json(self.ev))
        self.assertEqual(case["disks"], [real])
        self.assertEqual(case["image_files"], [{"path": real, "role": "descriptor", "disk_index": 1, "given_path": given}])
        self.assertEqual([r["path"] for r in self.rows(_layout.image_hashes(self.ev))], [real])
        self.verify_and_review()
        res = self.gate()
        self.assertTrue(res["passed"])
        self.assertEqual([f["path"] for f in res["files"] if f["deletable"]], [real])
        # named through the link: refused, with the recorded name in the message; nothing deleted
        text = self.delete(res, [given], code=1)
        self.assertIn("symbolic link", text)
        self.assertIn(real, text)
        self.assertTrue(os.path.isfile(real))
        # named by the recorded (real) path: deleted; the folder, its other file and the link stay
        self.delete(res, [real])
        self.assertFalse(os.path.lexists(real))
        self.assertTrue(os.path.islink(link_dir))
        self.assertTrue(os.path.isdir(real_dir))
        self.assertEqual(os.listdir(real_dir), ["notes.txt"])
        deps = self.json(_layout.dependencies_json(self.ev))
        entry = [f for f in deps["files"] if f["path"] == real][0]
        self.assertTrue(entry.get("deleted_at"))


class TestNoSideEffects(unittest.TestCase):
    def test_nothing_written_into_the_skill_directory(self):
        for base, dirs, files in os.walk(_layout.skill_root()):
            self.assertNotIn("__pycache__", dirs, base)
            for f in files:
                self.assertFalse(f.endswith((".pyc", ".partial")) or f.startswith(".part-"), os.path.join(base, f))


if __name__ == "__main__":
    unittest.main()
