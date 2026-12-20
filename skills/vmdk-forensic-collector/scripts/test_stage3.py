"""Tests for verify.py, crosscheck.py, review.py, gate.py, delete_image.py, selftest.py, _match.py.

Run:  python3 -I -B <skill-root>/scripts/test_stage3.py

Every evidence set, image file and artifact list used here is fabricated in a
temporary directory, straight from the evidence-set format. Nothing is written
into the skill directory, and the deletion tests only ever delete files they
created under their own temporary directory (enforced by a guard around the
one removal call).
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import contextlib    # noqa: E402
import gzip          # noqa: E402
import hashlib       # noqa: E402
import io            # noqa: E402
import json          # noqa: E402
import shutil        # noqa: E402
import struct        # noqa: E402
import subprocess    # noqa: E402
import tempfile      # noqa: E402
import time          # noqa: E402
import unittest      # noqa: E402
import zlib          # noqa: E402

import _common       # noqa: E402
import _layout       # noqa: E402
import _match        # noqa: E402
import crosscheck    # noqa: E402
import delete_image  # noqa: E402
import gate          # noqa: E402
import review        # noqa: E402
import verify        # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
IN = "2026-03-10T10:00:00.1234567Z"          # inside the incident window, with a fraction
OUT = "2025-01-01T00:00:00Z"                 # outside
DATA_UUID = "0a1b2c3d-1111-2222-3333-444455556666"
HASH_SOURCE = "hoster's export manifest"
WINDOW = {"start": "2026-03-01T00:00:00Z", "end": "2026-03-31T23:59:59Z", "note": "test"}

LIST_HEADER = "row\tpriority\tpattern\tkind\tcategory\tquestion\tattack\tsecret\thandling\tmax_size\tsources\n"
LINUX_LIST = LIST_HEADER + "".join("\t".join(r) + "\n" for r in [
    ("T-LOG-01", "P0", "/var/log/wtmp*", "file", "auth", "q", "", "no", "normal", "", "X"),
    ("T-SEC-01", "P0", "/etc/shadow", "file", "auth", "q", "", "yes", "normal", "", "X"),
    ("T-HASH-01", "P0", "/usr/bin/**", "hash", "bin", "q", "", "no", "normal", "", "X"),
    ("T-P1-01", "P1", "/var/log/app/*.log", "file", "app", "q", "", "no", "normal", "", "X"),
    ("T-MNT-01", "P0", "/data/*.dat", "file", "data", "q", "", "no", "normal", "", "X"),
    ("T-GAP-01", "P1", "gap", "raw", "fs", "q", "", "no", "sparse,gzip", "", "X"),
])
WINDOWS_LIST = "# case: insensitive\n" + LIST_HEADER + "".join("\t".join(r) + "\n" for r in [
    ("W-T-01", "P0", "/Windows/System32/config/SYSTEM", "file", "reg", "q", "", "yes", "normal", "", "X"),
    ("W-T-02", "P1", "/Windows/**/*.{exe,dll}", "hash", "bin", "q", "", "no", "normal", "", "X"),
    ("W-T-03", "P0", "/$Extend/$UsnJrnl:$Max", "stream", "fs", "q", "", "no", "normal", "", "X"),
    ("W-T-04", "P0", "mft", "raw", "fs", "q", "", "no", "gzip", "", "X"),
    ("W-T-05", "P2", "/Windows/Temp/**", "file", "tmp", "q", "", "quarantine", "normal", "", "X"),
])

_STATE = {}


def setUpModule():
    root = os.path.realpath(tempfile.mkdtemp(prefix="vfc-stage3-"))
    lists = os.path.join(root, "lists")
    os.makedirs(lists)
    wr(os.path.join(lists, "linux.tsv"), LINUX_LIST)
    wr(os.path.join(lists, "windows.tsv"), WINDOWS_LIST)
    _STATE.update(root=root, lists=lists, artifact_list=_layout.artifact_list, remove=delete_image._remove)
    _layout.artifact_list = lambda name: os.path.join(lists, name + ".tsv")

    def guarded_remove(path):
        if not os.path.realpath(path).startswith(root + os.sep):
            raise AssertionError("test tried to delete outside its temp dir: %s" % path)
        os.remove(path)
    delete_image._remove = guarded_remove


def tearDownModule():
    _layout.artifact_list = _STATE["artifact_list"]
    delete_image._remove = _STATE["remove"]
    shutil.rmtree(_STATE["root"], ignore_errors=True)


# --------------------------------------------------------------------------- helpers

def wr(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data.encode() if isinstance(data, str) else data)
    return path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def rd(path, mode="r"):
    with open(path, mode) as f:
        return f.read()


def sha_file(path):
    with open(path, "rb") as f:
        return sha(f.read())


def call(mod, *argv):
    """Run an entry script in-process. -> (exit code, combined output)"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            rc = mod.main([str(a) for a in argv])
        except SystemExit as x:
            rc = x.code if isinstance(x.code, int) else 2
    return rc, buf.getvalue()


def asked(res):
    """The gate's needs without `image-origin`, which every gate asks (round 3, T4)."""
    return [n for n in res["needs"] if n["key"] != "image-origin"]


def tsv(path, header, rows):
    _common.write_tsv(path, header, rows)


def tree_digest(root):
    h = hashlib.sha256()
    for d, dirs, files in os.walk(root):
        dirs.sort()
        for n in sorted(files):
            p = os.path.join(d, n)
            h.update(os.path.relpath(p, root).encode())
            h.update(sha_file(p).encode())
    return h.hexdigest()


def lrow(vol, ident, path, size=0, typ="file", state="live", t=OUT, **kw):
    r = dict((c, "") for c in _layout.LISTING_COLUMNS)
    r.update({"volume": vol, "id": str(ident), "state": state, "type": typ, "path": path, "path_ok": "1",
              "size": str(size), "alloc_size": str(size), "mtime": t, "atime": OUT, "ctime": t, "crtime": OUT})
    r.update(kw)
    return r


class Fx:
    """A complete, passing evidence set for a machine with two disks and a companion file."""

    def __init__(self, tmp, split_dirs=False):
        self.tmp = tmp
        self.e = os.path.join(tmp, "ev")
        img = os.path.join(tmp, "images")
        img2 = os.path.join(tmp, "images2") if split_dirs else img
        self.web = wr(os.path.join(img, "web.vmdk"), b"# Disk DescriptorFile\n")
        self.flat = wr(os.path.join(img, "web-flat.vmdk"), os.urandom(4096))
        self.data = wr(os.path.join(img2, "data.vmdk"), os.urandom(2048))
        self.vmx = wr(os.path.join(img, "web.vmx"), b"displayName = test\n")
        self.images = [(self.web, "descriptor", 1), (self.flat, "extent", 1),
                       (self.data, "descriptor", 2), (self.vmx, "companion", 1)]
        self.case = {
            "schema_version": 1, "created": "2026-04-01T00:00:00Z",
            "machine": {"name": "m", "ips": [], "roles": [], "os": "linux", "hostname": "m", "timezone": "UTC"},
            "provenance": "test", "disks": [self.web, self.data],
            "image_files": [{"path": p, "role": r, "disk_index": n} for p, r, n in self.images],
            "incident_window": dict(WINDOW), "budget_bytes": 0, "decision": "extract-delete",
            "mounts": {"d1p1": "/", "d2p1": "/data"},
        }
        self.disks = [{"index": n, "path": p, "size": 1 << 20, "info": {}, "integrity": {"complete": True, "problems": []}}
                      for n, p in ((1, self.web), (2, self.data))]

        def vol(vid, kind, fstype, supported, disk, size=1 << 19):
            return {"id": vid, "kind": kind, "fstype": fstype, "size": size, "supported": supported, "notes": [],
                    "backing": [{"disk_index": disk, "disk_path": self.case["disks"][disk - 1], "offset": 0, "length": size}],
                    "meta": {}, "fs_info": {}, "as_of": ""}
        self.vol = vol
        self.volumes = [vol("d1p1", "partition", "ext4", True, 1), vol("d1gap0", "gap", "unknown", False, 1, 4096),
                        vol("d2p1", "partition", "ext4", True, 2)]
        self.deps = [{"path": p, "role": r, "disk_index": n, "needed_by": [], "siblings": [], "reasons": {},
                      "flags": {"incomplete": False, "encrypted": False, "unsupported_fs": False,
                                "spans_other_disks": False, "seqno_mismatch": False, "awaiting_reexport": False},
                      "cleared_by": {}} for p, r, n in self.images]
        self.listing = {"d1p1": [lrow("d1p1", 2, "/", typ="dir")], "d2p1": [lrow("d2p1", 2, "/", typ="dir")]}
        self.listing_doc = {}
        self.manifest, self.hash_only, self.failed, self.exclusions, self.coverage_rows = [], [], [], [], []
        self.structure_rows = None
        self.progress_lists = ["list:linux"]
        self.rechecks = True
        self.intake = [{"path": p, "size": os.path.getsize(p), "mtime_ns": os.stat(p).st_mtime_ns,
                        "sha256": sha_file(p), "hashed_at": "2026-04-01T00:00:00Z", "phase": "intake"}
                       for p, _r, _n in self.images]
        self.extra_hash_rows = []
        self.crosscheck = {"tool": "dissect.target", "version": "t", "status": "done",
                           "per_volume": [{"volume": "d1p1", "files_compared": 60, "mismatches": 0, "note": ""}]}
        self.review = {"reviewer": "second reader", "findings": [], "status": "closed"}
        # collected files
        self.add("d1p1", 11, "/var/log/wtmp", b"wtmp-records" * 10, "T-LOG-01", "P0")
        self.add("d1p1", 12, "/etc/shadow", b"x" * 40, "T-SEC-01", "P0", cls="restricted")
        self.add("d1p1", 14, "/var/log/app/app.log", b"line\n" * 30, "T-P1-01", "P1")
        self.add("d1p1", 18, "/home/u/notes.txt", b"notes", "window", "")
        self.add("d2p1", 21, "/file.dat", b"d" * 100, "T-MNT-01", "P0", mount="/data")
        # the image's own fstab names the data volume by UUID, so its recorded mount is confirmed
        self.volumes[2]["fs_info"] = {"uuid": DATA_UUID}
        self.add("d1p1", 22, "/etc/fstab", ("UUID=%s /data ext4 defaults 0 2\n" % DATA_UUID).encode(), "window", "")
        self.listing["d1p1"] += [
            lrow("d1p1", 23, "/usr", typ="dir"),
            lrow("d1p1", 13, "/usr/bin/tool", 500),
            lrow("d1p1", 20, "/etc/passwd", 10),
            lrow("d1p1", 15, "/tmp/old.txt", 7),
            lrow("d1p1", 16, "/tmp/gone", 9, state="deleted", t=IN),
            lrow("d1p1", 17, "/home/u/atime.bin", 3, atime=IN),
            lrow("d1p1", 19, "/var/log", typ="dir", t=IN),
        ]
        self.hash_only.append({"volume": "d1p1", "id": "13", "path": "/usr/bin/tool", "size": "500",
                               "sha256": "ab" * 32, "row": "T-HASH-01"})
        gap = b"\0" * 4096
        self.manifest.append(self.mrow("d1gap0", "", "gap", gap, "T-GAP-01", "P1", "raw", "02_extract/raw/d1gap0/gap.bin",
                                       size_listing=""))
        self.manifest.append(self.mrow(_layout.COMPANION_VOLUME, "", self.vmx, rd(self.vmx, "rb"), _layout.COMPANION_ROW,
                                       "P0", "restricted", _layout.COMPANION_DEST_PREFIX + "web.vmx", size_listing=""))
        self.case["expected_sha256"] = [{"file": p, "expected": sha_file(p), "actual": sha_file(p), "match": True,
                                         "source": HASH_SOURCE} for p, _r, _n in self.images]
        self.stages = dict((n, {"status": "done", "started": "", "finished": "", "note": "",
                                "artifacts": ["05_report/%s.md" % n]}) for n in _layout.MANUAL_STAGES)
        self.stages["sweep"] = {"status": "done", "started": "", "finished": "", "note": "", "artifacts": []}
        self.sweep_hits = []                     # rows of 04_sweep/hit-files-not-collected.tsv
        self.unapplied = {}                      # 02_extract/unapplied-lists.json (None: not written)
        self.over_cap = None                     # rows of 02_extract/window-over-cap.tsv (None: not written)
        self.finalize()

    # -- building blocks
    def mrow(self, vol, ident, src, content, row, prio, cls, dest, note="", size_listing=None, mount="", stream=""):
        wr(os.path.join(self.e, dest), content)
        return {"volume": vol, "mount": mount, "id": str(ident), "seq": "", "stream": stream, "src_path": src,
                "state": "live", "size_listing": str(len(content)) if size_listing is None else size_listing,
                "bytes_written": str(len(content)), "sha256": sha(content), "mtime": IN, "row": row,
                "priority": prio, "class": cls, "dest": dest, "note": note}

    def add(self, vol, ident, path, content, row, prio, cls="files", t=IN, mount="", note=""):
        self.listing[vol].append(lrow(vol, ident, path, len(content), t=t))
        dest = "02_extract/%s/%s%s" % (cls, vol, path)
        self.manifest.append(self.mrow(vol, ident, path, content, row, prio, cls, dest, note=note, mount=mount))
        return dest

    def dep(self, path):
        return [d for d in self.deps if d["path"] == path][0]

    def set_fstab(self, text):
        """Replace the root volume's extracted /etc/fstab (None: the image has none)."""
        for m in self.manifest:
            if m["src_path"] == "/etc/fstab":
                os.remove(os.path.join(self.e, m["dest"]))
        self.manifest = [m for m in self.manifest if m["src_path"] != "/etc/fstab"]
        self.listing["d1p1"] = [r for r in self.listing["d1p1"] if r["path"] != "/etc/fstab"]
        if text is not None:
            self.add("d1p1", 22, "/etc/fstab", text.encode(), "window", "")

    def write_sums(self):
        e, main, restricted = self.e, [], []
        for d, _dirs, files in os.walk(os.path.join(e, "02_extract")):
            for n in files:
                full = os.path.join(d, n)
                rel = os.path.relpath(full, e).replace(os.sep, "/")
                if rel.startswith("02_extract/restricted/"):
                    if n != "SHA256SUMS" or d != os.path.join(e, "02_extract", "restricted"):
                        restricted.append((rel[len("02_extract/restricted/"):], full))
                else:
                    main.append((rel, full))
        wr(os.path.join(e, "SHA256SUMS"), "".join("%s  %s\n" % (sha_file(f), r) for r, f in sorted(main)))
        if os.path.isdir(os.path.join(e, "02_extract", "restricted")):
            wr(os.path.join(e, "02_extract", "restricted", "SHA256SUMS"),
               "".join("%s  %s\n" % (sha_file(f), r) for r, f in sorted(restricted)))

    def write_hashes(self):
        rows = list(self.intake)
        if self.rechecks:
            for p, _r, _n in self.images:
                if os.path.exists(p):
                    rows.append({"path": p, "size": os.path.getsize(p), "mtime_ns": os.stat(p).st_mtime_ns,
                                 "sha256": sha_file(p), "hashed_at": verify.now_precise(), "phase": "recheck"})
        rows += self.extra_hash_rows
        tsv(_layout.image_hashes(self.e), _layout.IMAGE_HASH_COLUMNS, rows)

    def write_review(self):
        e = self.e
        if self.review is None:
            if os.path.exists(_layout.review_json(e)):
                os.remove(_layout.review_json(e))
            return
        rv = {"reviewer": "second reader", "started_at": _common.now_utc(), "closed_at": _common.now_utc(),
              "reviewed_at": _common.now_utc(), "status": "closed", "findings": [],
              }
        rv.update(review.current_hashes(e))
        rv.update(self.review)
        _common.write_json_atomic(_layout.review_json(e), rv)

    def write_manifest(self):
        e = self.e
        tsv(_layout.manifest(e), _layout.MANIFEST_COLUMNS, self.manifest)
        old = time.time() - 10
        os.utime(_layout.manifest(e), (old, old))

    def write_listing(self):
        e = self.e
        for v, rows in self.listing.items():
            tsv(_layout.listing_tsv(e, v), _layout.LISTING_COLUMNS, rows)
            live = sum(1 for r in rows if r["state"] == "live")
            doc = {"volume": v, "entries_total": len(rows), "live": live, "deleted": len(rows) - live,
                   "in_use_expected": live, "unreadable_ranges": [], "complete": True, "generated": "x",
                   "tsv_sha256": sha_file(_layout.listing_tsv(e, v)),
                   "tsv_bytes": os.path.getsize(_layout.listing_tsv(e, v))}
            doc.update(self.listing_doc.get(v, {}))
            _common.write_json_atomic(_layout.listing_json(e, v), doc)

    def write_sweep(self):
        e = self.e
        if (self.stages.get("sweep") or {}).get("status") != "done":
            shutil.rmtree(os.path.join(e, "04_sweep"), ignore_errors=True)
            return
        tsv(_layout.hit_files_tsv(e), _layout.HIT_FILE_COLUMNS, self.sweep_hits)
        _common.write_json_atomic(_layout.sweep_summary_json(e), {
            "scope": "all", "hit_files": len(self.sweep_hits), "hit_files_not_collected": len(self.sweep_hits)})

    def write_meta(self):
        e = self.e
        _common.write_json_atomic(_layout.case_json(e), self.case)
        stages = dict(self.stages)
        stages["extract"] = {"status": "done", "started": "", "finished": "", "artifacts": self.progress_lists, "note": ""}
        _common.write_json_atomic(_common.progress_path(e), {"schema_version": 1, "stages": stages})
        for n in _layout.MANUAL_STAGES:
            wr(os.path.join(e, "05_report", n + ".md"), "result of stage %s\n" % n + "finding line\n" * 20)
        _common.write_json_atomic(_layout.disks_json(e), {"schema_version": 1, "disks": self.disks})
        _common.write_json_atomic(_layout.volumes_json(e), {"schema_version": 1, "volumes": self.volumes})
        _common.write_json_atomic(_layout.dependencies_json(e), {"schema_version": 1, "files": self.deps})

    def write_verify(self):
        e = self.e
        srows = self.structure_rows
        if srows is None:
            srows = [{"dest": m["dest"], "kind": "file", "result": "ok", "detail": ""} for m in self.manifest]
        tsv(_layout.structure_tsv(e), _layout.STRUCTURE_COLUMNS, srows)
        tsv(_layout.coverage_tsv(e), _layout.COVERAGE_COLUMNS, self.coverage_rows)
        if self.exclusions:
            tsv(_layout.exclusions_tsv(e), _layout.EXCLUSION_COLUMNS, self.exclusions)
        tsv(_layout.reextract_tsv(e), _layout.REEXTRACT_COLUMNS, [
            {"volume": m["volume"], "id": m["id"], "path": m["src_path"], "manifest_sha256": m["sha256"],
             "reextract_sha256": m["sha256"], "match": "yes"}
            for m in self.manifest if not verify.reextract_skip_reason(m)])
        _common.write_json_atomic(_layout.reextract_json(e), {
            "seed": 1, "sampled": 1, "matched": 1, "mismatched": 0, "errors": 0,
            "manifest_sha256": sha_file(_layout.manifest(e))})
        if self.crosscheck is None:
            if os.path.exists(_layout.crosscheck_json(e)):
                os.remove(_layout.crosscheck_json(e))
        else:
            _common.write_json_atomic(_layout.crosscheck_json(e), self.crosscheck)

    def finalize(self):
        e = self.e
        self.write_meta()
        self.write_listing()
        self.write_manifest()
        for name in ("FAILED.tsv", "DELETED.tsv", "SKIPPED.tsv"):
            tsv(os.path.join(e, name), _layout.ISSUE_COLUMNS, self.failed if name == "FAILED.tsv" else [])
        tsv(_layout.hash_only(e), _layout.HASH_ONLY_COLUMNS, self.hash_only)
        for path, doc in ((_layout.unapplied_lists_json(e), self.unapplied), (_layout.window_over_cap_tsv(e), self.over_cap)):
            if os.path.exists(path):
                os.remove(path)
            if isinstance(doc, dict):
                _common.write_json_atomic(path, doc)
            elif isinstance(doc, (bytes, str)):
                wr(path, doc)
            elif doc is not None:
                tsv(path, _layout.WINDOW_OVER_CAP_COLUMNS, doc)
        self.write_sweep()
        self.write_sums()
        self.write_verify()
        self.write_hashes()
        self.write_review()

    # -- running
    def gate(self):
        return gate.evaluate(self.e)

    def check(self, res, n):
        return [c for c in res["checks"] if c["n"] == n][0]

    def file(self, res, path):
        return [f for f in res["files"] if f["path"] == path][0]

    def delete(self, files, gate_id=None, execute=False, confirm=None, acks=None, drop=(), extra=()):
        gid = gate_id or self.gate()["gate_id"]
        if confirm is None:
            confirm = delete_image.expected_block(gid, files)
        a = {"--ack-legal-hold": "no duty to keep this image; the hoster keeps a copy",
             "--ack-single-copy": "I accept that the evidence set is the only copy",
             "--ack-image-origin": "the hoster sent the image and its manifest; that is enough for me"}
        a.update(acks or {})
        argv = ["run", "--evidence", self.e, "--gate-id", gid, "--confirm-text", confirm]
        for f in files:
            argv += ["--file", f]
        for k, v in a.items():
            if k not in drop:
                argv += [k, v]
        argv += list(extra)
        if execute:
            argv.append("--execute")
        return call(delete_image, *argv)


class Base(unittest.TestCase):
    split_dirs = False

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="t-", dir=_STATE["root"]))
        self.fx = Fx(self.tmp, self.split_dirs)

    def tearDown(self):
        for d, dirs, _f in os.walk(self.tmp):
            for n in dirs:
                try:
                    os.chmod(os.path.join(d, n), 0o755)
                except OSError:
                    pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def assertRefused(self, result, *needles):
        rc, text = result
        self.assertEqual(rc, 1, text)
        self.assertIn("REFUSED", text)
        for n in needles:
            self.assertIn(n, text)
        for p, _r, _n in self.fx.images:
            self.assertTrue(os.path.exists(p), "refused run must delete nothing: %s" % p)


# --------------------------------------------------------------------------- gate + delete: the passing path

class TestPassAndDelete(Base):
    def test_gate_passes_and_delete_removes_exactly_the_named_files(self):
        fx = self.fx
        rc, text = call(gate, "run", "--evidence", fx.e)
        self.assertEqual(rc, 0, text)
        res = fx.gate()
        self.assertTrue(res["passed"])
        # every check passes; check 11 always asks where the image came from (round 3, T4)
        self.assertEqual([c["status"] for c in res["checks"]], ["pass"] * 10 + ["needs-user-ack"] + ["pass"] * 2, text)
        self.assertTrue(all(f["deletable"] for f in res["files"]))
        self.assertEqual([n["key"] for n in res["needs"]], ["image-origin"])
        self.assertIn("recorded as supplied by: %s" % HASH_SOURCE, res["needs"][0]["why"][0])
        gid = res["gate_id"]
        self.assertTrue(os.path.isfile(_layout.gate_json(fx.e, gid)))
        self.assertEqual(fx.file(res, fx.vmx)["requires_with"], [fx.web, fx.flat, fx.data])
        before = tree_digest(os.path.join(fx.e, "02_extract")), sha_file(_layout.manifest(fx.e))

        rc, text = call(delete_image, "plan", "--evidence", fx.e, "--gate-id", gid, "--file", fx.web, "--file", fx.flat)
        self.assertEqual(rc, 0, text)
        self.assertIn(gid, text)
        self.assertIn("--ack-legal-hold", text)
        # plan prints the one confirmation text that will be accepted
        self.assertIn("-----8<-----\nDELETE %s\n%s\n%s\n----->8-----\n" % (gid, fx.web, fx.flat), text)

        rc, text = fx.delete([fx.web, fx.flat])                       # dry run
        self.assertEqual(rc, 0, text)
        self.assertIn("DRY RUN", text)
        self.assertTrue(os.path.exists(fx.web) and os.path.exists(fx.flat))
        self.assertFalse(os.path.exists(_layout.deletion_log(fx.e)))

        # line endings, trailing blanks and the order of the path lines are free; nothing else is
        confirm = "DELETE %s\r\n%s  \r\n%s\r\n\r\n" % (gid, fx.flat, fx.web)
        rc, text = fx.delete([fx.web, fx.flat], execute=True, confirm=confirm)
        self.assertEqual(rc, 0, text)
        self.assertFalse(os.path.exists(fx.web))
        self.assertFalse(os.path.exists(fx.flat))
        self.assertTrue(os.path.exists(fx.data) and os.path.exists(fx.vmx))
        log = list(_common.read_tsv(_layout.deletion_log(fx.e)))
        self.assertEqual([r["path"] for r in log], [fx.web, fx.flat])
        for r in log:
            self.assertEqual(r["gate_id"], gid)
            self.assertEqual(r["confirmation_sha256"], sha(confirm.encode()))
            acks = json.loads(r["acknowledgements"])
            # each answer is kept verbatim beside the statement it answers
            self.assertEqual(acks["--ack-legal-hold"]["answer"], "no duty to keep this image; the hoster keeps a copy")
            self.assertIn("duty", acks["--ack-legal-hold"]["asked"])
            self.assertEqual(acks["--ack-single-copy"]["answer"], "I accept that the evidence set is the only copy")
            self.assertIn("only copy", acks["--ack-single-copy"]["asked"])
            self.assertEqual(acks["--confirm-text"], confirm)
        self.assertEqual(log[0]["sha256"], fx.intake[0]["sha256"])
        deps = dict((d["path"], d) for d in _common.read_json(_layout.dependencies_json(fx.e))["files"])
        self.assertTrue(deps[fx.web].get("deleted_at") and deps[fx.flat].get("deleted_at"))
        self.assertFalse(deps[fx.data].get("deleted_at"))
        self.assertEqual(before, (tree_digest(os.path.join(fx.e, "02_extract")), sha_file(_layout.manifest(fx.e))))

        # afterwards: a new gate id; the old one and the old acknowledgements no longer count
        res2 = fx.gate()
        self.assertTrue(res2["passed"], res2["checks"])
        self.assertNotEqual(res2["gate_id"], gid)
        self.assertEqual(fx.file(res2, fx.web)["state"], "deleted")
        rc, text = self._second(gid, gid)
        self.assertEqual(rc, 1, text)
        self.assertIn("the gate id is now", text)
        # the review made before the first deletion still stands for the files that remain
        self.assertEqual(fx.check(res2, 9)["status"], "pass")
        rc, text = fx.delete([fx.data, fx.vmx], execute=True, acks={
            "--ack-legal-hold": "second time: still no duty to keep it",
            "--ack-single-copy": "second time: one copy is accepted"})
        self.assertEqual(rc, 0, text)
        self.assertFalse(os.path.exists(fx.data) or os.path.exists(fx.vmx))
        self.assertEqual(len(list(_common.read_tsv(_layout.deletion_log(fx.e)))), 4)

    def _second(self, gid, in_text):
        fx = self.fx
        return call(delete_image, "run", "--evidence", fx.e, "--gate-id", gid, "--confirm-text",
                    delete_image.expected_block(in_text, [fx.data, fx.vmx]), "--file", fx.data, "--file", fx.vmx,
                    "--ack-legal-hold", "no duty to keep this image; the hoster keeps a copy",
                    "--ack-single-copy", "I accept that the evidence set is the only copy")

    def test_gate_writes_only_its_own_file(self):
        fx = self.fx
        before = tree_digest(fx.e)
        call(gate, "run", "--evidence", fx.e)
        gid = fx.gate()["gate_id"]
        os.remove(_layout.gate_json(fx.e, gid))
        self.assertEqual(os.listdir(_layout.gate_dir(fx.e)), [])
        os.rmdir(_layout.gate_dir(fx.e))
        self.assertEqual(before, tree_digest(fx.e))

    def test_evidence_inside_skill_directory_is_refused(self):
        inside = os.path.join(_layout.skill_root(), "no-such-evidence-set")
        for mod, argv in ((gate, ["run"]), (verify, ["sums"]), (review, ["close"]),
                          (delete_image, ["plan", "--gate-id", "x", "--file", "/x"])):
            rc, text = call(mod, *(argv + ["--evidence", inside]))
            self.assertEqual(rc, 2, text)
        self.assertFalse(os.path.exists(inside))

    def test_no_option_skips_a_check(self):
        for mod in (delete_image, gate):
            with open(mod.__file__) as f:
                src = f.read()
            self.assertNotIn("--force", src)
            self.assertNotIn("environ", src)
            self.assertNotIn("isatty", src)
        rc, text = self.fx.delete([self.fx.web], extra=["--force"])
        self.assertEqual(rc, 2, text)


# --------------------------------------------------------------------------- gate refusals

class TestGateRefusals(Base):
    def gate_fails(self, n, *needles):
        res = self.fx.gate()
        c = self.fx.check(res, n)
        self.assertEqual(c["status"], "fail", c)
        for needle in needles:
            self.assertTrue(any(needle in d for d in c["detail"]), c["detail"])
        self.assertFalse(res["passed"])
        rc, text = call(gate, "run", "--evidence", self.fx.e)
        self.assertEqual(rc, 1, text)
        self.assertRefused(self.fx.delete([self.fx.data], gate_id=res["gate_id"]), "gate check %d" % n)
        return res

    def test_missing_image_hash(self):
        fx = self.fx
        fx.intake = [r for r in fx.intake if r["path"] != fx.data]
        fx.finalize()
        self.gate_fails(1, "no intake hash")

    def test_no_recheck(self):
        fx = self.fx
        fx.rechecks = False
        fx.finalize()
        self.gate_fails(1, "no recheck row")

    def test_recheck_older_than_manifest(self):
        fx = self.fx
        later = time.time() + 5
        os.utime(_layout.manifest(fx.e), (later, later))
        self.gate_fails(1, "not newer than MANIFEST.tsv")

    def test_recheck_differs_from_intake(self):
        fx = self.fx
        fx.intake[2] = dict(fx.intake[2], sha256="0" * 64)
        fx.finalize()
        self.gate_fails(1, "differs from intake in sha256")

    def test_file_modified_after_recheck(self):
        fx = self.fx
        with open(fx.data, "ab") as f:
            f.write(b"!")
        res = self.gate_fails(1, "changed after the newest recheck")
        rc, text = fx.delete([fx.data], gate_id=res["gate_id"])
        self.assertIn("file changed after it was re-hashed", text)

    def test_image_removed_outside_the_script(self):
        fx = self.fx
        os.remove(fx.vmx)                      # the test's own temp file
        res = fx.gate()
        self.assertEqual(fx.check(res, 1)["status"], "fail")
        self.assertFalse(res["passed"])

    def test_listing_incomplete_blocks_only_its_disk(self):
        fx = self.fx
        fx.listing_doc["d1p1"] = {"complete": False}
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 2)["status"], "blocks-files")
        self.assertFalse(fx.file(res, fx.web)["deletable"])
        self.assertFalse(fx.file(res, fx.flat)["deletable"])
        self.assertFalse(fx.file(res, fx.vmx)["deletable"])
        self.assertTrue(fx.file(res, fx.data)["deletable"])
        self.assertIn("not complete", " ".join(fx.file(res, fx.web)["reasons"]))
        self.assertTrue(res["passed"])
        self.assertRefused(fx.delete([fx.web, fx.flat]), "not deletable", "listing of volume d1p1 is not complete")
        rc, text = fx.delete([fx.data])
        self.assertEqual(rc, 0, text)

    def test_listing_missing_or_miscounted(self):
        fx = self.fx
        fx.listing_doc["d2p1"] = {"entries_total": 99}
        fx.finalize()
        res = fx.gate()
        self.assertFalse(fx.file(res, fx.data)["deletable"])
        os.remove(_layout.listing_tsv(fx.e, "d2p1"))
        self.assertIn("no listing", " ".join(fx.file(fx.gate(), fx.data)["reasons"]))

    def test_unsupported_and_encrypted_volumes(self):
        for fstype, word in (("xfs", "unsupported"), ("luks", "encrypted"), ("bitlocker", "encrypted")):
            with self.subTest(fstype=fstype):
                fx = Fx(os.path.realpath(tempfile.mkdtemp(dir=self.tmp)))
                fx.volumes.append(fx.vol("d2p2", "partition", fstype, False, 2))
                fx.volumes[-1]["notes"] = ["detected %s" % fstype]
                fx.finalize()
                res = fx.gate()
                self.assertFalse(fx.file(res, fx.data)["deletable"])
                self.assertIn(word, " ".join(fx.file(res, fx.data)["reasons"]))
                self.assertTrue(fx.file(res, fx.web)["deletable"])
                self.assertTrue(fx.file(res, fx.flat)["deletable"])
                self.assertFalse(fx.file(res, fx.vmx)["deletable"])        # companion waits for every disk
                self.assertTrue(res["passed"])
                self.assertRefused(fx.delete([fx.data]), "not deletable")
                rc, text = fx.delete([fx.web, fx.flat])
                self.assertEqual(rc, 0, text)

    def test_unsupported_volume_collected_raw_in_full_does_not_block(self):
        fx = self.fx
        fx.volumes.append(fx.vol("d2p2", "partition", "fat", False, 2, size=3000))
        fx.volumes[-1]["notes"] = ["FAT"]
        fx.manifest.append(fx.mrow("d2p2", "", "volume", b"F" * 3000, "manual:raw", "", "raw",
                                   "02_extract/raw/d2p2/volume.bin", size_listing=""))
        fx.finalize()
        self.assertTrue(fx.file(fx.gate(), fx.data)["deletable"])
        fx.manifest[-1]["bytes_written"] = "2999"                         # not the whole volume
        self.assertFalse(Fx.file(fx, self._regate(fx), fx.data)["deletable"])

    def _regate(self, fx):
        fx.write_manifest()
        return fx.gate()

    def test_unidentified_partition_needs_acknowledgement(self):
        fx = self.fx
        # not collected: no acknowledgement can stand in for bytes nobody kept (review 1, F5)
        fx.volumes.append(fx.vol("d2p3", "partition", "unknown", False, 2, 4096))
        fx.finalize()
        res = fx.gate()
        f = fx.file(res, fx.data)
        self.assertFalse(f["deletable"])
        self.assertIn("volume d2p3 is unsupported (unknown) and is not collected raw in full", f["reasons"])
        self.assertEqual(asked(res), [])
        self.assertRefused(fx.delete([fx.data], extra=["--ack-unidentified-volumes", "the reserved partition may go"]),
                           "not collected raw in full")
        # collected whole: deletable, and the user is told nobody has read it
        raw = os.urandom(4096)
        fx.manifest.append(fx.mrow("d2p3", "", "<raw:whole-volume>", raw, "unsupported-volume", "P0", "raw",
                                   "02_extract/raw/d2p3/volume.bin", note="whole-volume:unknown", size_listing=""))
        fx.finalize()
        res = fx.gate()
        self.assertTrue(fx.file(res, fx.data)["deletable"], fx.file(res, fx.data))
        self.assertEqual([n["key"] for n in asked(res)], ["unidentified-volumes"])
        self.assertRefused(fx.delete([fx.data]), "--ack-unidentified-volumes")
        rc, text = fx.delete([fx.data], acks={"--ack-unidentified-volumes": "the empty reserved partition may go"})
        self.assertEqual(rc, 0, text)

    def test_multi_disk_volume_with_incomplete_sibling(self):
        fx = self.fx
        lv = fx.vol("lvm:vg/lv", "lvm-lv", "ext4", True, 1)
        lv["backing"].append({"disk_index": 2, "disk_path": fx.data, "offset": 0, "length": 10})
        fx.volumes.append(lv)
        fx.listing["lvm:vg/lv"] = [lrow("lvm:vg/lv", 2, "/", typ="dir")]
        for p in (fx.web, fx.flat, fx.data):
            fx.dep(p)["flags"]["spans_other_disks"] = True
        fx.dep(fx.web)["siblings"] = [fx.data]
        fx.dep(fx.flat)["siblings"] = [fx.data]
        fx.dep(fx.data)["siblings"] = [fx.web, fx.flat]
        fx.finalize()
        res = fx.gate()
        self.assertTrue(all(f["deletable"] for f in res["files"]), res["files"])   # all complete and listed
        fx.disks[1]["integrity"]["complete"] = False
        fx.finalize()
        res = fx.gate()
        for p in (fx.web, fx.flat, fx.data, fx.vmx):
            self.assertFalse(fx.file(res, p)["deletable"], p)
        self.assertIn("spans disks", " ".join(fx.file(res, fx.web)["reasons"]))
        self.assertFalse(res["passed"])
        self.assertEqual(call(gate, "run", "--evidence", fx.e)[0], 1)
        # a sibling whose listing is incomplete blocks every disk of the volume as well
        fx.disks[1]["integrity"]["complete"] = True
        fx.listing_doc["lvm:vg/lv"] = {"complete": False}
        fx.finalize()
        res = fx.gate()
        self.assertFalse(fx.file(res, fx.web)["deletable"] or fx.file(res, fx.data)["deletable"])

    def test_volume_on_a_disk_that_was_not_given(self):
        fx = self.fx
        fx.volumes[2]["backing"].append({"disk_index": None, "missing_pv": "uuid"})
        fx.finalize()
        self.assertIn("not part of this evidence set", " ".join(fx.file(fx.gate(), fx.data)["reasons"]))

    def test_disk_without_any_volume_record(self):
        fx = self.fx
        fx.volumes = [v for v in fx.volumes if v["id"] != "d2p1"]
        del fx.listing["d2p1"]
        fx.manifest = [m for m in fx.manifest if m["volume"] != "d2p1"]
        shutil.rmtree(os.path.join(fx.e, "02_extract/files/d2p1"))
        os.remove(_layout.listing_tsv(fx.e, "d2p1"))
        os.remove(_layout.listing_json(fx.e, "d2p1"))
        fx.finalize()
        res = fx.gate()
        self.assertIn("no volume in volumes.json is on disk 2", " ".join(fx.file(res, fx.data)["reasons"]))
        self.assertTrue(fx.file(res, fx.web)["deletable"])

    def test_each_dependency_flag(self):
        for flag in ("incomplete", "encrypted", "unsupported_fs", "seqno_mismatch", "awaiting_reexport",
                     "spans_other_disks", "some_future_flag"):
            with self.subTest(flag=flag):
                fx = Fx(os.path.realpath(tempfile.mkdtemp(dir=self.tmp)))
                fx.dep(fx.data)["flags"][flag] = True
                fx.finalize()
                res = fx.gate()
                self.assertFalse(fx.file(res, fx.data)["deletable"])
                self.assertIn(flag, " ".join(fx.file(res, fx.data)["reasons"]))
                self.assertTrue(fx.file(res, fx.web)["deletable"])
                self.assertEqual(fx.check(res, 8)["status"], "blocks-files")
                self.assertRefused(fx.delete([fx.data]), "not deletable", flag)

    def test_dependency_record_missing_or_disk_incomplete(self):
        fx = self.fx
        fx.deps = [d for d in fx.deps if d["path"] != fx.data]
        fx.finalize()
        self.assertIn("no record in dependencies.json", " ".join(fx.file(fx.gate(), fx.data)["reasons"]))
        fx2 = Fx(os.path.realpath(tempfile.mkdtemp(dir=self.tmp)))
        fx2.disks[1]["integrity"]["complete"] = False          # flag says nothing, disks.json does
        fx2.finalize()
        self.assertIn("not complete", " ".join(fx2.file(fx2.gate(), fx2.data)["reasons"]))
        # round 3 (T4): a replacement set that is not there (any more) does not release the disk
        fx2.dep(fx2.data)["cleared_by"] = {"incomplete": {"evidence": "/elsewhere"}}
        fx2.finalize()
        f = fx2.file(fx2.gate(), fx2.data)
        self.assertFalse(f["deletable"])
        self.assertIn("no longer qualifies", " ".join(f["reasons"]))

    def test_sums_mismatch_missing_extra(self):
        fx = self.fx
        target = os.path.join(fx.e, "02_extract/files/d1p1/var/log/wtmp")
        keep = rd(target, "rb")
        wr(target, keep[:-1] + b"?")
        self.gate_fails(3, "mismatch")
        os.remove(target)
        self.gate_fails(3, "missing")
        wr(target, keep)
        self.assertEqual(fx.check(fx.gate(), 3)["status"], "pass")
        wr(os.path.join(fx.e, "02_extract/files/d1p1/planted.bin"), b"x")
        self.gate_fails(3, "extra")

    def test_restricted_sums_and_manifest_hash_are_checked(self):
        fx = self.fx
        wr(os.path.join(fx.e, "02_extract/restricted/d1p1/etc/shadow"), b"y" * 40)
        self.gate_fails(3, "mismatch")
        fx.write_sums()                                   # sums rebuilt over the altered file: manifest still disagrees
        self.gate_fails(3, "differs from SHA256SUMS")

    def test_failed_live_p0_row_needs_waiver(self):
        fx = self.fx
        fx.listing["d1p1"].append(lrow("d1p1", 30, "/var/log/wtmp.1", 77))       # matches T-LOG-01, not collected
        fx.finalize()
        res = fx.gate()
        c = fx.check(res, 4)
        self.assertEqual(c["status"], "needs-user-waiver")
        self.assertTrue(res["passed"])
        self.assertEqual(call(gate, "run", "--evidence", fx.e)[0], 0)
        self.assertEqual([(n["type"], n["key"]) for n in asked(res)], [("needs-user-waiver", "T-LOG-01")])
        st = [r for r in c["rows"] if r["row"] == "T-LOG-01"][0]
        self.assertEqual((st["status"], st["live_matches"], st["missing"]), ("failed", 2, 1))
        self.assertRefused(fx.delete([fx.data]), "--waive-row T-LOG-01=TEXT")
        self.assertRefused(fx.delete([fx.data], extra=["--waive-row", "T-SEC-01=I waive the shadow file row"]),
                           "--waive-row T-LOG-01=TEXT")
        rc, text = fx.delete([fx.data], extra=["--waive-row", "T-LOG-01=the rotated wtmp is lost, I accept that"])
        self.assertEqual(rc, 0, text)

    def test_row_status_details(self):
        fx = self.fx
        res = fx.gate()
        rows = dict(((r["row"], r["volume"]), r["status"]) for r in fx.check(res, 4)["rows"])
        self.assertEqual(rows, {("T-LOG-01", "d1p1"): "extracted", ("T-SEC-01", "d1p1"): "extracted",
                                ("T-HASH-01", "d1p1"): "extracted", ("T-P1-01", "d1p1"): "extracted",
                                ("T-MNT-01", "d2p1"): "extracted", ("T-GAP-01", "d1gap0"): "extracted"})
        # hash-only entry with another size is not the listed file
        fx.hash_only[0]["size"] = "501"
        fx.finalize()
        self.assertEqual([n["key"] for n in asked(fx.gate())], ["T-HASH-01"])
        fx.hash_only[0]["size"] = "500"
        # a file row is not satisfied by a hash
        fx.listing["d1p1"].append(lrow("d1p1", 31, "/var/log/wtmp.2", 5))
        fx.hash_only.append({"volume": "d1p1", "id": "31", "path": "/var/log/wtmp.2", "size": "5",
                             "sha256": "cd" * 32, "row": "T-LOG-01"})
        fx.finalize()
        self.assertEqual([n["key"] for n in asked(fx.gate())], ["T-LOG-01"])

    def test_hard_link_name_and_manifest_size_are_matched(self):
        fx = self.fx
        fx.listing["d1p1"].append(lrow("d1p1", 32, "/srv/linked", 6, other_paths="/x/y|/var/log/wtmp.old"))
        fx.finalize()
        self.assertEqual([n["key"] for n in asked(fx.gate())], ["T-LOG-01"])
        fx.manifest.append(fx.mrow("d1p1", 32, "/var/log/wtmp.old", b"sixsix", "T-LOG-01", "P0", "files",
                                   "02_extract/files/d1p1/var/log/wtmp.old"))
        fx.finalize()
        self.assertEqual(asked(fx.gate()), [])
        fx.manifest[-1]["size_listing"] = "9"                 # manifest describes another size than the listing
        fx.manifest[-1]["note"] = "tail:6"
        fx.finalize()
        self.assertEqual([n["key"] for n in asked(fx.gate())], ["T-LOG-01"])

    def test_failed_p1_and_missing_raw_object_need_acknowledgement(self):
        fx = self.fx
        fx.manifest = [m for m in fx.manifest if m["row"] != "T-GAP-01"]
        os.remove(os.path.join(fx.e, "02_extract/raw/d1gap0/gap.bin"))
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 4)["status"], "needs-user-ack")
        self.assertEqual([n["key"] for n in asked(res)], ["failed-p1"])
        self.assertRefused(fx.delete([fx.data]), "--ack-failed-p1")
        rc, text = fx.delete([fx.data], acks={"--ack-failed-p1": "the unpartitioned gap was not collected, fine"})
        self.assertEqual(rc, 0, text)

    def test_no_record_of_applied_lists(self):
        fx = self.fx
        fx.progress_lists = ["MANIFEST.tsv"]
        fx.finalize()
        self.gate_fails(4, "no record of the artifact lists")
        # a list missing from the record is still applied when its rows are in the manifest
        fx.progress_lists = ["list:windows"]
        fx.listing["d1p1"].append(lrow("d1p1", 30, "/var/log/wtmp.1", 77))
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 4)["lists"], ["windows", "linux"])
        self.assertEqual([n["key"] for n in asked(res)], ["T-LOG-01"])

    def test_base_list_for_the_filesystem_must_have_been_applied(self):
        fx = self.fx
        fx.volumes.append(fx.vol("d2p2", "partition", "ntfs", True, 2))
        fx.listing["d2p2"] = [lrow("d2p2", 5, "/", typ="dir")]
        fx.finalize()
        self.gate_fails(4, "`windows` list was not applied")

    def test_wof_row_and_restricted_raw_volume(self):
        fx = self.fx
        fx.listing["d1p1"].append(lrow("d1p1", 33, "/var/log/wtmp.wof", 900, flags="wof"))
        fx.manifest.append(fx.mrow("d1p1", 33, "/var/log/wtmp.wof", b"c" * 300, "T-LOG-01", "P0", "files",
                                   "02_extract/files/d1p1/var/log/wtmp.wof", size_listing="300",
                                   note="wof:WofCompressedData-stream-saved:logical-size=900"))
        swap = fx.vol("d2p5", "partition", "xfs", False, 2, size=2000)
        swap["notes"] = ["xfs"]
        fx.volumes.append(swap)
        fx.manifest.append(fx.mrow("d2p5", "", "volume", b"S" * 2000, "manual:raw", "", "restricted",
                                   "02_extract/raw/d2p5/volume.bin", size_listing="",
                                   note="raw-region:offset=0:length=2000"))
        fx.finalize()
        res = fx.gate()
        self.assertEqual(asked(res), [], fx.check(res, 4)["detail"])
        self.assertTrue(fx.file(res, fx.data)["deletable"], fx.file(res, fx.data))
        fx.manifest[-1]["note"] = "raw-region:offset=0:length=2000;capped:2000"
        fx.finalize()
        self.assertFalse(fx.file(fx.gate(), fx.data)["deletable"])

    def test_live_p0_in_failed_tsv(self):
        fx = self.fx
        fx.failed = [{"volume": "d1p1", "mount": "/", "id": "40", "seq": "", "stream": "", "src_path": "/etc/shadow-",
                      "state": "live", "size_listing": "9", "row": "T-SEC-01,T-X", "priority": "P0",
                      "reason": "UnreadableRange 0-512"}]
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 5)["status"], "needs-user-waiver")
        self.assertEqual([(n["type"], n["key"]) for n in asked(res)], [("needs-user-waiver", "T-SEC-01")])
        self.assertRefused(fx.delete([fx.data]), "--waive-row T-SEC-01=TEXT")
        rc, text = fx.delete([fx.data], extra=["--waive-row", "T-SEC-01=backup shadow file unreadable, accepted"])
        self.assertEqual(rc, 0, text)
        fx.failed[0].update(priority="P1", state="live")
        fx.finalize()
        self.assertEqual([n["key"] for n in asked(fx.gate())], ["failed-p1"])
        fx.failed[0].update(priority="P0", state="deleted")          # not a live entry
        fx.finalize()
        self.assertEqual(asked(fx.gate()), [])
        os.remove(_layout.failed(fx.e))
        self.gate_fails(5, "FAILED.tsv is missing")

    def test_non_empty_coverage(self):
        fx = self.fx
        fx.listing["d2p1"].append(lrow("d2p1", 50, "/new.bin", 5, t=IN))        # changed in window, not collected
        fx.finalize()
        self.gate_fails(6, "not collected, hashed or excluded")
        fx.listing["d2p1"].pop()
        fx.coverage_rows = [{"volume": "d2p1", "id": "50", "path": "/new.bin", "size": "5",
                             "times_in_window": "mtime", "reason": "x"}]
        fx.finalize()
        self.gate_fails(6, "coverage.tsv lists 1 file")
        fx.coverage_rows = []
        fx.finalize()
        os.remove(_layout.coverage_tsv(fx.e))
        self.gate_fails(6, "coverage.tsv is missing")

    def test_exclusion_needs_acknowledgement(self):
        fx = self.fx
        fx.listing["d2p1"].append(lrow("d2p1", 50, "/cache/new.bin", 5, t=IN))
        fx.exclusions = [{"volume": "d2p1", "path": "/cache/**", "reason": "package cache", "decided_by": "rule",
                          "recorded_at": "x"}]
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 6)["status"], "needs-user-ack")
        self.assertEqual([n["key"] for n in asked(res)], ["exclusions"])
        self.assertRefused(fx.delete([fx.data]), "--ack-exclusions")
        rc, text = fx.delete([fx.data], acks={"--ack-exclusions": "leaving the package cache out is fine"})
        self.assertEqual(rc, 0, text)

    def test_structure_bad(self):
        fx = self.fx
        fx.structure_rows = [{"dest": m["dest"], "kind": "file", "result": "ok", "detail": ""} for m in fx.manifest]
        fx.structure_rows[0]["result"] = "bad"
        fx.finalize()
        self.gate_fails(7, "`bad` result")

    def test_structure_is_rederived_and_must_cover_the_manifest(self):
        fx = self.fx
        fx.add("d1p1", 60, "/var/log/app/x.evtx", b"not an event log", "manual:test", "")
        fx.finalize()                                      # structure.tsv (fabricated) says ok
        self.gate_fails(7, "evtx")
        fx2 = Fx(os.path.realpath(tempfile.mkdtemp(dir=self.tmp)))
        fx2.structure_rows = []
        fx2.finalize()
        res = fx2.gate()
        self.assertEqual(fx2.check(res, 7)["status"], "fail")
        self.assertIn("older than the manifest", " ".join(fx2.check(res, 7)["detail"]))

    def test_review_missing_open_or_stale(self):
        fx = self.fx
        fx.review = None
        fx.finalize()
        self.gate_fails(9, "review.json is missing")
        fx.review = {"findings": [{"id": "R1", "severity": "important", "text": "t", "status": "open"}]}
        fx.finalize()
        self.gate_fails(9, "finding R1 (important) is open")
        fx.review = {"status": "open", "closed_at": ""}
        fx.finalize()
        self.gate_fails(9, "not closed")
        fx.review = {"manifest_sha256": "0" * 64}           # bound to an older manifest
        fx.finalize()
        self.gate_fails(9, "MANIFEST.tsv changed")
        fx.review = {}
        fx.finalize()
        self.assertEqual(fx.check(fx.gate(), 9)["status"], "pass")
        fx.write_hashes()                                   # a re-hash after the review started
        self.gate_fails(9, "image-hashes.tsv changed")

    def test_review_user_decision_needs_acknowledgement(self):
        fx = self.fx
        fx.review = {"findings": [{"id": "R2", "severity": "minor", "text": "t", "status": "user-decision"}]}
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 9)["status"], "needs-user-ack")
        self.assertRefused(fx.delete([fx.data]), "--ack-review-findings")
        rc, text = fx.delete([fx.data], acks={"--ack-review-findings": "finding R2 is accepted as it stands"})
        self.assertEqual(rc, 0, text)

    def test_crosscheck_missing_none_and_mismatch(self):
        fx = self.fx
        fx.crosscheck = None
        fx.finalize()
        self.gate_fails(10, "crosscheck.json is missing")
        rc, text = call(crosscheck, "none", "--evidence", fx.e, "--reason", "Dissect is not installed here")
        self.assertEqual(rc, 0, text)
        # the cross-check result is part of what was reviewed (round 3): recorded afterwards, the review is void
        self.assertIn("review is void: 03_verify/crosscheck.json changed", " ".join(fx.check(fx.gate(), 9)["detail"]))
        fx.write_review()
        res = fx.gate()
        self.assertEqual(fx.check(res, 10)["status"], "needs-user-ack")
        self.assertTrue(res["passed"])
        self.assertEqual([n["key"] for n in asked(res)], ["no-crosscheck"])
        self.assertRefused(fx.delete([fx.data]), "--ack-no-crosscheck")
        rc, text = fx.delete([fx.data], acks={"--ack-no-crosscheck": "no second tool was used; I accept that"})
        self.assertEqual(rc, 0, text)
        fx.crosscheck = {"status": "done", "per_volume": [{"volume": "d1p1", "files_compared": 5, "mismatches": 1}]}
        fx.finalize()
        self.gate_fails(10, "1 mismatch")
        fx.crosscheck = {"status": "done", "per_volume": []}
        fx.finalize()
        self.gate_fails(10, "compared no file")
        # round 3 (F14): one compared file is not a cross-check; it is put to the user like none at all
        fx.crosscheck = {"status": "done", "per_volume": [{"volume": "d1p1", "files_compared": 1, "mismatches": 0}]}
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 10)["status"], "needs-user-ack")
        self.assertIn("compared only 1 file(s), fewer than 6", " ".join(fx.check(res, 10)["detail"]))
        self.assertRefused(fx.delete([fx.data]), "--ack-no-crosscheck")

    def test_no_incident_window_or_decision(self):
        fx = self.fx
        fx.case["incident_window"] = {"start": "", "end": "", "note": ""}
        fx.finalize()
        res = self.gate_fails(11, "incident window")
        self.assertEqual(fx.check(res, 6)["status"], "fail")
        fx.case["incident_window"] = {"start": WINDOW["end"], "end": WINDOW["start"]}
        fx.finalize()
        self.gate_fails(11, "incident window")
        fx.case["incident_window"] = dict(WINDOW)
        fx.case["decision"] = "keep-compressed"
        fx.finalize()
        self.gate_fails(11, "extract-delete")

    def test_reextract_missing_stale_or_differing(self):
        fx = self.fx
        os.remove(_layout.reextract_json(fx.e))
        self.gate_fails(12, "no re-extraction result")
        fx.finalize()
        tsv(_layout.reextract_tsv(fx.e), _layout.REEXTRACT_COLUMNS, [
            {"volume": "d1p1", "id": "11", "path": "/var/log/wtmp", "manifest_sha256": "a", "reextract_sha256": "b",
             "match": "no"}])
        self.gate_fails(12, "differ from the manifest")

    def test_gate_id_follows_the_manifest(self):
        fx = self.fx
        gid = fx.gate()["gate_id"]
        self.assertEqual(gid, fx.gate()["gate_id"])
        self.assertRegex(gid, r"^[0-9a-f]{12}$")
        fx.add("d1p1", 70, "/home/u/more.txt", b"more", "window", "")
        fx.finalize()
        res = fx.gate()
        self.assertTrue(res["passed"])
        self.assertNotEqual(res["gate_id"], gid)
        self.assertRefused(fx.delete([fx.data], gate_id=gid), "the gate id is now %s, not %s" % (res["gate_id"], gid))
        for path in (_layout.dependencies_json(fx.e), _layout.crosscheck_json(fx.e),
                     _layout.listing_json(fx.e, "d1p1"), _layout.review_json(fx.e), _layout.image_hashes(fx.e)):
            before = fx.gate()["gate_id"]
            with open(path, "a") as f:
                f.write("\n")
            self.assertNotEqual(fx.gate()["gate_id"], before, path)


# --------------------------------------------------------------------------- delete refusals

class TestDeleteRefusals(Base):
    def test_confirmation_is_the_fixed_block_and_nothing_else(self):
        """Review 2 N1: a sentence that merely contains the gate id and a file name is no confirmation."""
        fx = self.fx
        gid = fx.gate()["gate_id"]
        good = delete_image.expected_block(gid, [fx.data])
        self.assertEqual(good, "DELETE %s\n%s" % (gid, fx.data))
        refused = [
            "yes, go ahead and delete data.vmdk",
            "gate %s: delete data.vmdk" % gid,                              # the sentence form of round 1
            "gate %s: delete old a.vmdk, not data.vmdk" % gid,
            "gate %s: ลบ สำรองdata.vmdk" % gid,
            "gate %s: keep web.vmdk, delete data.vmdk" % gid,
            "gate %s: delete %s" % (gid, fx.data),
            "DELETE %s %s" % (gid, fx.data),                                # one line
            "DELETE %s\n%s" % (gid, os.path.basename(fx.data)),             # bare name
            "DELETE x%s\n%s" % (gid, fx.data),                              # another id
            "delete %s\n%s" % (gid, fx.data),
            "DELETE %s\n%s\n%s" % (gid, fx.data, fx.web),                   # a path too many
            "DELETE %s" % gid,                                              # a path missing
            "DELETE %s\n%s\n%s" % (gid, fx.data, fx.data),
            "please\n" + good,                                              # words in front
            good + "\nthanks",                                              # words behind
            good + " for good",
            "DELETE %s\n %s" % (gid, fx.data),                              # indented path
            "DELETE %s\n\n%s" % (gid, fx.data),                             # blank line inside
            "   ",
        ]
        for text in refused:
            with self.subTest(text=text):
                self.assertRefused(fx.delete([fx.data], confirm=text), "--confirm-text is not the confirmation block",
                                   "      DELETE %s\n      %s" % (gid, fx.data))
        for text in (good, good + "\n", "\r\n" + good.replace("\n", "  \r\n") + "\t\r\n\r\n"):
            rc, out = fx.delete([fx.data], confirm=text)
            self.assertEqual(rc, 0, out)
        # two files: both paths, in either order; one path alone is refused
        for text in ("DELETE %s\n%s\n%s" % (gid, fx.web, fx.flat), "DELETE %s\n%s\n%s" % (gid, fx.flat, fx.web)):
            rc, out = fx.delete([fx.web, fx.flat], confirm=text)
            self.assertEqual(rc, 0, out)
        self.assertRefused(fx.delete([fx.web, fx.flat], confirm="DELETE %s\n%s" % (gid, fx.web)), "these 3 line(s)")

    def test_block_printed_by_plan_is_the_one_accepted(self):
        fx = self.fx
        gid = fx.gate()["gate_id"]
        rc, text = call(delete_image, "plan", "--evidence", fx.e, "--gate-id", gid, "--file", fx.web, "--file", fx.flat)
        self.assertEqual(rc, 0, text)
        printed = text.split("-----8<-----\n")[1].split("\n----->8-----")[0]
        self.assertEqual(printed, delete_image.expected_block(gid, [fx.web, fx.flat]))
        # the block is fixed text: that a report of the evidence set also shows it changes nothing
        wr(os.path.join(fx.e, "05_report", "triage.md"), "Block to confirm:\n%s\n" % printed)
        rc, text = fx.delete([fx.web, fx.flat], confirm=printed)
        self.assertEqual(rc, 0, text)

    def test_relative_path_directory_and_unknown_file(self):
        fx = self.fx
        rel = os.path.relpath(fx.data, os.getcwd())
        self.assertRefused(fx.delete([rel]), "not an absolute path")
        d = os.path.dirname(fx.data)
        self.assertRefused(fx.delete([d]), "is a directory")
        self.assertRefused(fx.delete([os.path.join(d, "*.vmdk")]), "does not exist")
        self.assertRefused(fx.delete([os.path.join(d, ".", "data.vmdk")]), "not in normal form")
        other = wr(os.path.join(d, "other.vmdk"), b"not part of the intake")
        self.assertRefused(fx.delete([other]), "not an image file recorded at intake", "is not listed by the gate")
        self.assertTrue(os.path.exists(other))
        self.assertRefused(fx.delete([fx.data, fx.data]), "named more than once")

    def test_file_recorded_in_case_but_not_in_image_hashes(self):
        fx = self.fx
        fx.intake = [r for r in fx.intake if r["path"] != fx.data]
        fx.finalize()
        self.assertRefused(fx.delete([fx.data]), "no intake hash in image-hashes.tsv")

    def test_symlink_and_symlinked_directory(self):
        fx = self.fx
        link = os.path.join(self.tmp, "link.vmdk")
        os.symlink(fx.data, link)
        self.assertRefused(fx.delete([link]), "is a symbolic link")
        dlink = os.path.join(self.tmp, "imglink")
        os.symlink(os.path.dirname(fx.data), dlink)
        self.assertRefused(fx.delete([os.path.join(dlink, "data.vmdk")]), "path component", "symbolic link")
        self.assertTrue(os.path.exists(fx.data))

    def test_recorded_path_that_is_itself_a_symlink(self):
        fx = self.fx
        real = fx.data + ".real"
        os.rename(fx.data, real)
        os.symlink(real, fx.data)
        fx.finalize()                         # hashes follow the link, like an intake that recorded a link
        self.assertRefused(fx.delete([fx.data]), "is a symbolic link")
        self.assertTrue(os.path.exists(real))

    def test_hard_link(self):
        fx = self.fx
        os.link(fx.data, os.path.join(self.tmp, "second-name.vmdk"))
        self.assertRefused(fx.delete([fx.data]), "has 2 hard links")
        self.assertEqual(os.stat(fx.data).st_nlink, 2)

    def test_missing_legal_hold_and_copy_acknowledgements(self):
        fx = self.fx
        self.assertRefused(fx.delete([fx.data], drop=("--ack-legal-hold",)), "missing --ack-legal-hold")
        self.assertRefused(fx.delete([fx.data], drop=("--ack-single-copy",)), "missing --backup-path DIR")

    def test_backup_path(self):
        fx = self.fx
        backup = os.path.join(self.tmp, "backup")
        shutil.copytree(fx.e, backup)
        # a copy of the evidence set kept near it is another set that records the image (round 3, T5)
        self.assertRefused(fx.delete([fx.data], drop=("--ack-single-copy",), extra=["--backup-path", backup]),
                           "another evidence set records this file", "--ack-other-evidence-root")
        real_delete = fx.delete
        fx.delete = lambda files, **kw: real_delete(files, **dict(kw, acks=dict(
            kw.get("acks") or {}, **{"--ack-other-evidence-root": "that folder is my backup of this set"})))
        # same device as the evidence set: a copy that is lost together with it (review 1)
        self.assertRefused(fx.delete([fx.data], drop=("--ack-single-copy",), extra=["--backup-path", backup]),
                           "on the same device")
        real_device = delete_image._device
        delete_image._device = lambda path: 7 if os.path.realpath(path).startswith(backup) else 3
        self.addCleanup(setattr, delete_image, "_device", real_device)
        rc, text = fx.delete([fx.data], drop=("--ack-single-copy",), extra=["--backup-path", backup])
        self.assertEqual(rc, 0, text)
        with open(os.path.join(backup, "SHA256SUMS"), "a") as f:
            f.write("%s  02_extract/files/ghost\n" % ("0" * 64))
        self.assertRefused(fx.delete([fx.data], drop=("--ack-single-copy",), extra=["--backup-path", backup]),
                           "backup's SHA256SUMS differs")
        shutil.copy(os.path.join(fx.e, "SHA256SUMS"), os.path.join(backup, "SHA256SUMS"))
        wr(os.path.join(backup, "02_extract/files/d1p1/var/log/wtmp"), b"damaged copy")
        self.assertRefused(fx.delete([fx.data], drop=("--ack-single-copy",), extra=["--backup-path", backup]),
                           "backup: mismatch")
        self.assertRefused(fx.delete([fx.data], drop=("--ack-single-copy",), extra=["--backup-path", fx.e]),
                           "not another copy")
        self.assertRefused(fx.delete([fx.data], drop=("--ack-single-copy",),
                                     extra=["--backup-path", os.path.join(fx.e, "02_extract")]), "not another copy")
        self.assertRefused(fx.delete([fx.data], drop=("--ack-single-copy",),
                                     extra=["--backup-path", os.path.join(self.tmp, "nowhere")]), "is not a directory")

    def test_acknowledgements_are_separate_verbatim_and_not_empty(self):
        fx = self.fx
        for empty in ("", "       "):
            self.assertRefused(fx.delete([fx.data], acks={"--ack-legal-hold": empty}), "--ack-legal-hold is empty")
        self.assertRefused(fx.delete([fx.web, fx.flat], extra=["--waive-row", "T-LOG-01"]), "ROW=TEXT")
        self.assertRefused(fx.delete([fx.web, fx.flat], extra=["--waive-row", "T-LOG-01=a", "--waive-row", "T-LOG-01=b"]),
                           "waived twice")
        # a short answer to a specific question is an answer; nothing forces padding (review 1, skill I3)
        rc, text = fx.delete([fx.data], acks={"--ack-legal-hold": "ยอมรับ", "--ack-single-copy": "ยอมรับ"}, execute=True)
        self.assertEqual(rc, 0, text)
        log = list(_common.read_tsv(_layout.deletion_log(fx.e)))
        self.assertEqual(json.loads(log[0]["acknowledgements"])["--ack-legal-hold"]["answer"], "ยอมรับ")
        # each acknowledgement under its own option, once
        gid = fx.gate()["gate_id"]
        rc, text = call(delete_image, "run", "--evidence", fx.e, "--gate-id", gid, "--confirm-text", "x", "--file", fx.web,
                        "--ack-legal-hold", "one", "--ack-legal-hold", "two")
        self.assertEqual(rc, 2, text)
        self.assertIn("given more than once", text)

    def test_acknowledgement_wording_is_free_but_only_for_what_the_gate_asked(self):
        fx = self.fx
        # review 2 N3: a user who repeats the sentence the report put to them has answered
        said = "There is no legal or contractual duty to keep this image and nobody else holds a copy."
        wr(os.path.join(fx.e, "05_report", "draft.md"), "Question put to the user:\n> %s\n" % said)
        rc, text = fx.delete([fx.data], acks={"--ack-legal-hold": said, "--ack-single-copy": "ยอมรับว่าเหลือสำเนาเดียว"})
        self.assertEqual(rc, 0, text)
        # review 2 N10: an acknowledgement of something this gate result did not ask is refused
        self.assertRefused(fx.delete([fx.data], acks={"--ack-window": "fine"}),
                           "--ack-window was given but the gate did not ask for it")
        self.assertRefused(fx.delete([fx.data], extra=["--waive-row", "T-LOG-01=not needed"]),
                           "--waive-row T-LOG-01 was given but the gate did not ask for it")
        self.assertRefused(fx.delete([fx.data], acks={"--ack-other-evidence-root": "there is none"}),
                           "--ack-other-evidence-root was given but the gate did not ask for it")
        # when the gate does ask, the deletion log keeps the question beside the answer
        fx.case["incident_window"] = {"start": "2026-03-10T10:00:00Z", "end": "2026-03-10T10:00:01Z", "note": ""}
        fx.finalize()
        rc, text = fx.delete([fx.data], acks={"--ack-window": "หนึ่งวินาทีคือช่วงที่ต้องการ"}, execute=True)
        self.assertEqual(rc, 0, text)
        got = json.loads(list(_common.read_tsv(_layout.deletion_log(fx.e)))[0]["acknowledgements"])
        self.assertEqual(got["--ack-window"]["answer"], "หนึ่งวินาทีคือช่วงที่ต้องการ")
        self.assertIn("the incident window is 1 second(s) long", got["--ack-window"]["asked"])

    def test_companion_only_with_or_after_its_disks(self):
        fx = self.fx
        self.assertRefused(fx.delete([fx.vmx]), "companion file", "not in this request")
        self.assertRefused(fx.delete([fx.vmx, fx.web, fx.flat]), "not in this request", "data.vmdk")
        rc, text = fx.delete([fx.vmx, fx.web, fx.flat, fx.data])
        self.assertEqual(rc, 0, text)

    def test_file_changed_between_gate_and_run(self):
        fx = self.fx
        gid = fx.gate()["gate_id"]
        st = os.stat(fx.data)
        os.utime(fx.data, ns=(st.st_atime_ns, st.st_mtime_ns + 1000000000))
        self.assertRefused(fx.delete([fx.data], gate_id=gid), "file changed after it was re-hashed")

    def test_usage_errors(self):
        fx = self.fx
        rc, _t = call(delete_image, "run", "--evidence", fx.e, "--gate-id", "x", "--file", fx.data)
        self.assertEqual(rc, 2)                                     # --confirm-text is required
        rc, _t = call(delete_image, "run", "--evidence", fx.e, "--gate-id", "x", "--confirm", "x", "--file", fx.data)
        self.assertEqual(rc, 2)                                     # no abbreviations
        rc, _t = call(delete_image, "plan", "--evidence", fx.e, "--gate-id", "x")
        self.assertEqual(rc, 2)

    def test_plan_reports_refusals_and_deletes_nothing(self):
        fx = self.fx
        rc, text = call(delete_image, "plan", "--evidence", fx.e, "--gate-id", "000000000000", "--file", fx.vmx)
        self.assertEqual(rc, 1, text)
        self.assertIn("the gate id is now", text)
        self.assertIn("companion file", text)
        self.assertTrue(os.path.exists(fx.vmx))


class TestFailureMidway(Base):
    split_dirs = True

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores directory permissions")
    def test_failure_midway_leaves_later_files_untouched(self):
        fx = self.fx
        os.chmod(os.path.dirname(fx.data), 0o555)                   # removal of data.vmdk will fail
        try:
            rc, text = fx.delete([fx.web, fx.data, fx.flat], execute=True)
        finally:
            os.chmod(os.path.dirname(fx.data), 0o755)
        self.assertEqual(rc, 1, text)
        self.assertIn("STOPPED", text)
        self.assertIn("left untouched", text)
        self.assertFalse(os.path.exists(fx.web))
        self.assertTrue(os.path.exists(fx.data))
        self.assertTrue(os.path.exists(fx.flat), "files after the failure must not be touched")
        log = list(_common.read_tsv(_layout.deletion_log(fx.e)))
        self.assertEqual([r["path"] for r in log], [fx.web])
        deps = dict((d["path"], d) for d in _common.read_json(_layout.dependencies_json(fx.e))["files"])
        self.assertTrue(deps[fx.web].get("deleted_at"))
        self.assertFalse(deps[fx.data].get("deleted_at") or deps[fx.flat].get("deleted_at"))

    def test_last_look_stops_before_removal(self):
        fx = self.fx
        calls = []
        guarded = delete_image._remove

        def remove_and_touch(path):
            guarded(path)
            calls.append(path)
            with open(fx.flat, "ab") as f:                          # the next file changes under our feet
                f.write(b"!")
        delete_image._remove = remove_and_touch
        fx.gate_id_used = fx.gate()["gate_id"]
        try:
            rc, text = fx.delete([fx.web, fx.flat, fx.data], execute=True)
        finally:
            delete_image._remove = guarded
        self.assertEqual(rc, 1, text)
        # what is removed is the private name the verified file was moved to (round 3, T1)
        self.assertEqual(calls, [delete_image.private_name(fx.web, fx.gate_id_used)])
        self.assertIn("changed since the checks", text)
        self.assertTrue(os.path.exists(fx.flat) and os.path.exists(fx.data))


# --------------------------------------------------------------------------- review round 1: attacks that must stay blocked

class TestReviewRound1(Base):
    def needs(self, res):
        """Keys the gate asks for, without `image-origin`, which is asked on every gate (round 3, T4)."""
        return sorted(n["key"] for n in res["needs"] if n["key"] != "image-origin")

    # -- F1 / review 2 N1: files are named by their full recorded path, one per line
    def test_block_names_files_by_full_path(self):
        a, b = "/srv/a/disk.vmdk", "/srv/b/disk.vmdk"
        cp = delete_image.confirmation_problems
        self.assertEqual(cp("DELETE G1\n%s\n%s" % (b, a), "G1", [a, b]), [])
        self.assertEqual(len(cp("DELETE G1\n%s" % a, "G1", [a, b])), 1)
        self.assertEqual(len(cp("DELETE G1\ndisk.vmdk\ndisk.vmdk", "G1", [a, b])), 1)
        self.assertEqual(len(cp("DELETE G1\n%s\n%s" % (a, a), "G1", [a, b])), 1)
        self.assertEqual(len(cp("DELETE G1\n%s\n/srv/a/mydisk.vmdk" % b, "G1", [a, b])), 1)
        self.assertEqual(len(cp("DELETE G1\n%s\n%s.bak" % (b, a), "G1", [a, b])), 1)
        self.assertIn("      DELETE G1\n      /srv/a/disk.vmdk\n      /srv/b/disk.vmdk", cp("x", "G1", [a, b])[0])

    def test_companion_without_a_verified_copy_is_not_deletable(self):
        fx = self.fx
        row = [m for m in fx.manifest if m["row"] == _layout.COMPANION_ROW][0]
        fx.manifest.remove(row)
        os.remove(os.path.join(fx.e, row["dest"]))
        fx.finalize()
        res = fx.gate()
        f = fx.file(res, fx.vmx)
        self.assertFalse(f["deletable"])
        self.assertIn("not in the evidence set", " ".join(f["reasons"]))
        self.assertTrue(fx.file(res, fx.web)["deletable"])
        self.assertRefused(fx.delete([fx.vmx, fx.web, fx.flat, fx.data]), "companion file is not in the evidence set")
        # a copy whose hash is not the intake hash, or in the wrong place, does not count
        for change in ({"sha256": "ab" * 32}, {"dest": "02_extract/files/web.vmx"}, {"volume": "d1p1"}):
            with self.subTest(change=change):
                fx.manifest = [m for m in fx.manifest if m["row"] != _layout.COMPANION_ROW]
                bad = fx.mrow(_layout.COMPANION_VOLUME, "", fx.vmx, rd(fx.vmx, "rb"), _layout.COMPANION_ROW, "P0",
                              "restricted", change.get("dest", _layout.COMPANION_DEST_PREFIX + "web.vmx"), size_listing="")
                bad.update(change)
                fx.manifest.append(bad)
                fx.finalize()
                self.assertFalse(fx.file(fx.gate(), fx.vmx)["deletable"])

    def test_memory_and_log_files_are_companions(self):
        import intake
        stems = {"web", "web-disk1"}
        for name in ("web.vmem", "web.vmsn", "web.vmss", "web.vmsd", "web.nvram", "web.vmx", "web.vmxf",
                     "web-Snapshot2.vmsn", "web-Snapshot2.vmem", "web-1a2b3c4d.vmem", "web-1a2b3c4d.vmss",
                     "vmware.log", "vmware-3.log"):
            self.assertTrue(intake.is_companion(name, stems), name)
        for name in ("other.vmem", "web-server2.vmx", "web-flat.vmdk", "notes.log", "web-backup.vmem"):
            self.assertFalse(intake.is_companion(name, stems), name)

    # -- F3 / F7 / DFIR I3: the incident window
    def test_narrow_window_or_window_ending_before_the_last_write_needs_acknowledgement(self):
        fx = self.fx
        fx.case["incident_window"] = {"start": "2026-03-10T10:00:00Z", "end": "2026-03-10T10:00:01Z", "note": ""}
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 11)["status"], "needs-user-ack")
        self.assertEqual(self.needs(res), ["window"])
        self.assertRefused(fx.delete([fx.data]), "--ack-window")
        rc, text = fx.delete([fx.data], acks={"--ack-window": "one second is what I want"})
        self.assertEqual(rc, 0, text)
        fx.case["incident_window"] = dict(WINDOW)
        fx.volumes[0]["as_of"] = "2026-04-05T08:00:00Z"                # written after the window's end
        fx.finalize()
        res = fx.gate()
        self.assertEqual(self.needs(res), ["window"])
        self.assertIn("was written until 2026-04-05T08:00:00Z", " ".join(fx.check(res, 11)["detail"]))
        fx.case["incident_window"]["end"] = "2026-04-06T00:00:00Z"
        fx.finalize()
        self.assertEqual(asked(fx.gate()), [])

    def test_review_is_void_when_window_mounts_exclusions_or_flags_change(self):
        fx = self.fx
        self.assertTrue(fx.gate()["passed"])

        def void(what):
            res = fx.gate()
            self.assertEqual(fx.check(res, 9)["status"], "fail", what)
            self.assertIn("review is void", " ".join(fx.check(res, 9)["detail"]))
            self.assertFalse(res["passed"])
            rc, text = call(review, "close", "--evidence", fx.e)
            self.assertEqual(rc, 1, text)
            fx.write_review()                                            # a new review
            self.assertEqual(fx.check(fx.gate(), 9)["status"], "pass", what)

        case = _common.read_json(_layout.case_json(fx.e))
        case["incident_window"]["end"] = "2026-03-02T00:00:00Z"          # shrink the window after the review
        _common.write_json_atomic(_layout.case_json(fx.e), case)
        void("window")
        case["mounts"]["d2p1"] = "/srv"
        _common.write_json_atomic(_layout.case_json(fx.e), case)
        void("mounts")
        tsv(_layout.exclusions_tsv(fx.e), _layout.EXCLUSION_COLUMNS, [
            {"volume": "d1p1", "path": "/nothing/**", "reason": "added afterwards", "decided_by": "rule", "recorded_at": "x"}])
        void("exclusions")
        deps = _common.read_json(_layout.dependencies_json(fx.e))
        deps["files"][2]["cleared_by"] = {"incomplete": {"evidence": "/x"}}
        _common.write_json_atomic(_layout.dependencies_json(fx.e), deps)
        void("dependency flags")

    # -- F4 / DFIR I4: hashed, not copied
    def test_window_files_that_were_only_hashed_need_acknowledgement(self):
        fx = self.fx
        for r in fx.listing["d1p1"]:
            if r["path"] == "/usr/bin/tool":
                r["mtime"] = IN
        fx.finalize()
        res = fx.gate()
        self.assertEqual(self.needs(res), ["hash-only"])
        self.assertEqual(fx.check(res, 6)["hash_only_in_window"], {"files": 1, "bytes": 500})
        self.assertRefused(fx.delete([fx.data]), "--ack-hash-only", "1 file(s), 500 bytes")
        rc, text = fx.delete([fx.data], acks={"--ack-hash-only": "the binary's hash is enough for me"})
        self.assertEqual(rc, 0, text)

    # -- review 3 I-7: role lists nobody applied, and the over-cap report
    def test_role_lists_that_were_not_applied_need_acknowledgement(self):
        fx = self.fx
        gid0 = fx.gate()["gate_id"]
        fx.unapplied = {"role-web": {"matches": 12, "rows": [{"row": "R-1", "pattern": "/srv/www/**", "matches": 12}]},
                        "role-db": {"matches": 0, "rows": []},
                        "linux": {"matches": 5, "rows": []}}          # applied since: not asked about
        fx.finalize()
        res = fx.gate()
        self.assertNotEqual(res["gate_id"], gid0)                     # the report is a gate input
        self.assertTrue(res["passed"])
        self.assertEqual(fx.check(res, 4)["status"], "needs-user-ack")
        self.assertEqual(self.needs(res), ["unapplied-lists"])
        why = [n for n in res["needs"] if n["key"] == "unapplied-lists"][0]["why"][0]
        self.assertIn("role-web 12 match(es)", why)
        self.assertNotIn("role-db", why)
        self.assertNotIn("linux 5", why)
        self.assertRefused(fx.delete([fx.data]), "--ack-unapplied-lists", "role-web 12 match(es)")
        rc, text = fx.delete([fx.data], acks={"--ack-unapplied-lists": "this machine is not a web server"})
        self.assertEqual(rc, 0, text)
        # nothing to ask: the acknowledgement is refused like any other the gate did not ask for
        fx.unapplied = {"role-web": {"matches": 0, "rows": []}}
        fx.finalize()
        self.assertEqual(self.needs(fx.gate()), [])
        self.assertRefused(fx.delete([fx.data], acks={"--ack-unapplied-lists": "fine"}),
                           "--ack-unapplied-lists was given but the gate did not ask for it")

    def test_missing_or_unreadable_unapplied_lists_report_fails(self):
        fx = self.fx
        fx.unapplied = None
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 4)["status"], "fail")
        self.assertIn("unapplied-lists.json is missing", " ".join(fx.check(res, 4)["detail"]))
        self.assertFalse(res["passed"])
        for bad in ("{not json", "[1, 2]", '{"role-web": {"matches": "many"}}', '{"role-web": 3}'):
            fx.unapplied = bad
            fx.finalize()
            res = fx.gate()
            self.assertEqual(fx.check(res, 4)["status"], "fail", bad)
            self.assertIn("cannot be read", " ".join(fx.check(res, 4)["detail"]))

    def test_over_cap_report_is_shown_and_bound_without_a_second_question(self):
        fx = self.fx
        for r in fx.listing["d1p1"]:
            if r["path"] == "/usr/bin/tool":
                r["mtime"] = IN
        fx.finalize()
        gid0 = fx.gate()["gate_id"]
        fx.over_cap = [{"volume": "d1p1", "id": "13", "path": "/usr/bin/tool", "size": "500", "mtime": IN, "row": "window"}]
        fx.finalize()
        res = fx.gate()
        self.assertNotEqual(res["gate_id"], gid0)
        self.assertEqual(self.needs(res), ["hash-only"])
        self.assertIn("window-over-cap.tsv lists 1 file(s), 500 bytes", " ".join(fx.check(res, 6)["detail"]))
        # an empty report says nothing and changes no status
        fx.listing["d1p1"] = [dict(r, mtime=OUT) if r["path"] == "/usr/bin/tool" else r for r in fx.listing["d1p1"]]
        fx.over_cap = []
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 6)["status"], "pass", fx.check(res, 6))

    # -- the examiner's file manager drops .DS_Store into an opened folder: not content, not an orphan
    def test_finder_ds_store_is_left_out_of_sums_and_is_no_orphan(self):
        fx = self.fx
        wr(os.path.join(fx.e, "02_extract/restricted/.DS_Store"), b"\x00\x00\x00\x01Bud1")
        wr(os.path.join(fx.e, "02_extract/files/d1p1/.DS_Store"), b"\x00\x00\x00\x01Bud1")
        self.assertEqual(verify.orphan_files(fx.e), [])
        self.assertEqual(len(verify.host_noise(fx.e)), 2)
        rc, text = call(verify, "sums", "--evidence", fx.e, "--check")       # sums written before they appeared
        self.assertEqual(rc, 0, text)
        self.assertIn("note: 2 file(s) named .DS_Store", text)
        rc, text = call(verify, "sums", "--evidence", fx.e)
        self.assertEqual(rc, 0, text)
        for name in ("SHA256SUMS", "02_extract/restricted/SHA256SUMS"):
            with open(os.path.join(fx.e, name), encoding="utf-8") as f:
                self.assertNotIn(".DS_Store", f.read())
        # any other stray name is still an orphan
        wr(os.path.join(fx.e, "02_extract/files/d1p1/Thumbs.db"), b"x")
        self.assertEqual(verify.orphan_files(fx.e), ["02_extract/files/d1p1/Thumbs.db"])

    # -- review 3 I-3: a file under 02_extract/ that no manifest row names
    def test_file_without_a_manifest_row_fails_sums_and_gate(self):
        fx = self.fx
        self.assertEqual(verify.orphan_files(fx.e), [])
        for i in range(25):
            wr(os.path.join(fx.e, "02_extract/files/d1p1/left-behind/%02d.bin" % i), b"orphan %d" % i)
        wr(os.path.join(fx.e, "02_extract/restricted/d1p1/etc/shadow.runs.tsv"), "offset\tlength\tfile_offset\n")
        wr(os.path.join(fx.e, "02_extract/restricted/d1p1/stray.runs.tsv"), "offset\tlength\tfile_offset\n")
        fx.write_sums()                       # SHA256SUMS covers them: only the manifest shows they are strays
        self.assertEqual(len(verify.orphan_files(fx.e)), 26)
        self.assertIn("02_extract/restricted/d1p1/stray.runs.tsv", verify.orphan_files(fx.e))
        self.assertNotIn("02_extract/restricted/d1p1/etc/shadow.runs.tsv", verify.orphan_files(fx.e))
        rc, text = call(verify, "sums", "--evidence", fx.e, "--check")
        self.assertEqual(rc, 1, text)
        self.assertEqual(("\n" + text).count("\norphan"), 20 + 1, text)      # twenty paths and the count
        self.assertIn("26 file(s) under 02_extract/ have no MANIFEST.tsv row", text)
        self.assertNotIn("mismatch", text)
        rc, text = call(verify, "sums", "--evidence", fx.e)           # building the sums says so too
        self.assertEqual(rc, 1, text)
        self.assertIn("orphan", text)
        res = fx.gate()
        self.assertEqual(fx.check(res, 3)["status"], "fail")
        self.assertIn("orphan", " ".join(fx.check(res, 3)["detail"]))
        self.assertFalse(res["passed"])
        self.assertRefused(fx.delete([fx.data]), "gate check 3")

    def test_tool_versions_gain_one_row_per_build_and_never_repeat(self):
        fx = self.fx
        path = _layout.tool_versions(fx.e)
        tsv(path, _layout.TOOL_VERSION_COLUMNS, [["scripts/gate.py", "0" * 64, "0.0.1"]])
        gid = fx.gate()["gate_id"]
        self.assertEqual(_common.logged_main("gate.py", lambda argv: 0, ["run", "--evidence", fx.e]), 0)
        rows = list(_common.read_tsv(path))
        files = [r["file"] for r in rows]
        self.assertEqual(rows[0], {"file": "scripts/gate.py", "sha256": "0" * 64, "version": "0.0.1"})   # kept
        self.assertEqual(files.count("scripts/gate.py"), 2)           # the build that ran now is added
        self.assertEqual([r["sha256"] for r in rows if r["file"] == "scripts/gate.py"][1], sha_file(gate.__file__))
        self.assertIn("scripts/_common.py", files)
        self.assertIn("python", files)
        self.assertTrue(any(f.startswith("assets/artifacts/") for f in files))
        before = rd(path)
        _common.logged_main("gate.py", lambda argv: 1, ["run", "--evidence", fx.e])
        self.assertEqual(rd(path), before)                            # same build: nothing is added
        self.assertEqual(fx.gate()["gate_id"], gid)                   # not a gate input, so no review is voided
        self.assertEqual(fx.check(fx.gate(), 9)["status"], "pass")
        # no evidence set, no file
        _common.logged_main("gate.py", lambda argv: 0, ["run", "--evidence", os.path.join(fx.tmp, "nowhere")])
        self.assertFalse(os.path.exists(os.path.join(fx.tmp, "nowhere")))

    # -- F6 / sysadmin I8: mount points
    def test_root_filesystem_recorded_under_another_mount_fails(self):
        fx = self.fx
        fx.case["mounts"] = {"d1p1": "/srv", "d2p1": "/data"}            # d1p1 holds /etc/shadow, /etc/passwd
        fx.listing["d1p1"].append(lrow("d1p1", 30, "/etc/passwd", 10))
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 11)["status"], "fail")
        self.assertIn("is a root filesystem", " ".join(fx.check(res, 11)["detail"]))
        self.assertFalse(res["passed"])
        self.assertRefused(fx.delete([fx.data]), "gate check 11")

    def test_every_ext_volume_needs_a_mount_or_an_explicit_none(self):
        fx = self.fx
        fx.case["mounts"] = {"d1p1": "/"}
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 11)["status"], "fail")
        self.assertIn("volume d2p1 has no recorded mount point", " ".join(fx.check(res, 11)["detail"]))
        fx.case["mounts_unknown"] = ["d2p1"]
        fx.finalize()
        res = fx.gate()
        self.assertEqual(self.needs(res), ["mount-unknown"])
        self.assertRefused(fx.delete([fx.data]), "--ack-mount-unknown")

    def test_recorded_mount_that_contradicts_the_images_fstab_fails(self):
        fx = self.fx
        fx.volumes[2]["fs_info"] = {"uuid": "1111aaaa-2222-3333-4444-555566667777", "volume_name": "DATA"}
        fx.set_fstab("# comment\nUUID=9999aaaa-0000-0000-0000-000000000000 / ext4 defaults 1 1\n"
                     "UUID=1111AAAA-2222-3333-4444-555566667777 /var ext4 defaults 1 2\n/dev/sdb9 swap swap defaults 0 0\n")
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 11)["status"], "fail")
        self.assertIn("mounts UUID=1111AAAA-2222-3333-4444-555566667777 (volume d2p1) at /var, but the recorded mount is /data",
                      " ".join(fx.check(res, 11)["detail"]))
        fx.case["mounts"]["d2p1"] = "/var"
        fx.manifest = [m for m in fx.manifest if m["volume"] != "d2p1"]  # nothing matches /data any more
        fx.listing["d2p1"] = fx.listing["d2p1"][:1]
        fx.finalize()
        res = fx.gate()
        self.assertNotEqual(fx.check(res, 11)["status"], "fail")
        self.assertEqual(self.needs(res), [])                        # confirmed by fstab: nothing to ask
        # the same by label
        fx.set_fstab("LABEL=DATA /opt ext4 defaults 1 2\n")
        fx.finalize()
        self.assertEqual(fx.check(fx.gate(), 11)["status"], "fail")

    def test_mount_that_the_image_does_not_confirm_is_put_to_the_user(self):
        """Round 3, T6. Reviewer's attacks: an invented mount point on a non-root volume passed
        with nothing asked; a data volume with etc/passwd at its top counted as a root."""
        fx = self.fx
        self.assertEqual(self.needs(fx.gate()), [])                  # /data is named in the image's fstab
        # fstab has no line for the volume: the recorded mount is the agent's word only
        fx.set_fstab("UUID=9999aaaa-0000-0000-0000-000000000000 / ext4 defaults 1 1\n")
        fx.finalize()
        res = fx.gate()
        self.assertTrue(res["passed"])
        self.assertEqual(self.needs(res), ["mounts"])
        why = [n for n in res["needs"] if n["key"] == "mounts"][0]["why"][0]
        self.assertIn("d2p1=/data (the image's /etc/fstab has no line naming this volume", why)
        self.assertRefused(fx.delete([fx.data]), "missing --ack-mounts")
        rc, text = fx.delete([fx.data], acks={"--ack-mounts": "the admin told me the data disk sat at /data"})
        self.assertEqual(rc, 0, text)
        # an invented path is asked about just the same
        fx.case["mounts"]["d2p1"] = "/nowhere"
        fx.manifest = [m for m in fx.manifest if m["volume"] != "d2p1"]
        os.remove(os.path.join(fx.e, "02_extract/files/d2p1/file.dat"))      # no row, no file (else an orphan)
        fx.listing["d2p1"] = fx.listing["d2p1"][:1]
        fx.finalize()
        res = fx.gate()
        self.assertEqual(self.needs(res), ["mounts"])
        self.assertIn("d2p1=/nowhere", [n for n in res["needs"] if n["key"] == "mounts"][0]["why"][0])
        # no fstab extracted at all
        fx.set_fstab(None)
        fx.finalize()
        res = fx.gate()
        self.assertEqual(self.needs(res), ["mounts"])
        self.assertIn("no /etc/fstab was extracted from a root volume", " ".join(fx.check(res, 11)["detail"]))
        # a data volume that holds etc/passwd (an SFTP chroot) is not a root: it needs its own mount record
        fx.listing["d2p1"].append(lrow("d2p1", 40, "/etc/passwd", 10))
        del fx.case["mounts"]["d2p1"]
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 11)["status"], "fail")
        self.assertIn("volume d2p1 has no recorded mount point and is not a root filesystem",
                      " ".join(fx.check(res, 11)["detail"]))
        # and two volumes that both look like a root cannot both be `/`
        fx.listing["d2p1"].append(lrow("d2p1", 41, "/usr", typ="dir"))
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 11)["status"], "fail")
        self.assertIn("volumes d1p1, d2p1 each look like a root filesystem", " ".join(fx.check(res, 11)["detail"]))
        # recorded elsewhere, it is one more mount the image must confirm or the user must accept
        fx.case["mounts"]["d2p1"] = "/mnt/backup-root"
        fx.finalize()
        res = fx.gate()
        self.assertTrue(res["passed"], [c for c in res["checks"] if c["status"] == "fail"])
        self.assertEqual(self.needs(res), ["mounts"])

    # -- F8: a second evidence set on the same image
    def test_another_evidence_set_on_the_same_image_always_needs_the_user(self):
        """Round 3, T5. Reviewer's attacks: the other set moved one directory down; a stale gate
        file there that "releases" the image; a copy with the same case.json; a registry row that
        points at nothing. Each one now needs --ack-other-evidence-root."""
        fx = self.fx
        other = os.path.join(self.tmp, "ev-first")
        _common.write_json_atomic(_layout.case_json(other), {"image_files": [{"path": fx.data}]})
        _common.write_json_atomic(_layout.image_registry(fx.e), {"schema_version": 1, "images": {
            fx.data: [{"evidence": other, "sha256": "x"}, {"evidence": fx.e, "sha256": "x"}]}})
        self.assertRefused(fx.delete([fx.data]), "another evidence set records this file", "ev-first",
                           "--ack-other-evidence-root")
        rc, text = call(delete_image, "plan", "--evidence", fx.e, "--gate-id", fx.gate()["gate_id"], "--file", fx.data)
        self.assertIn("--ack-other-evidence-root", text)
        ack = {"--ack-other-evidence-root": "the first set was a failed attempt, ignore it"}
        rc, text = fx.delete([fx.data], acks=ack)
        self.assertEqual(rc, 0, text)
        # a gate file there that says "passed, deletable" releases nothing: it may be stale
        _common.write_json_atomic(_layout.gate_json(other, "bbbbbbbbbbbb"), {
            "gate_id": "bbbbbbbbbbbb", "passed": True, "evaluated_at": "2026-04-03T00:00:00Z",
            "files": [{"path": fx.data, "deletable": True}]})
        self.assertRefused(fx.delete([fx.data]), "another evidence set records this file")
        # a file that the other set does not record is not held back by it
        rc, text = fx.delete([fx.web, fx.flat])
        self.assertEqual(rc, 0, text)
        # moved two directories down and gone from the registry: still found
        os.remove(_layout.image_registry(fx.e))
        deep = os.path.join(self.tmp, "old", "2026", "ev-first")
        os.makedirs(os.path.dirname(deep))
        os.rename(other, deep)
        self.assertRefused(fx.delete([fx.data]), "another evidence set records this file", deep)
        # a copy whose case.json is this set's own is not waved through as "a backup"
        shutil.rmtree(os.path.join(self.tmp, "old"))
        twin = os.path.join(self.tmp, "copy-of-ev")
        os.makedirs(twin)
        shutil.copy(_layout.case_json(fx.e), _layout.case_json(twin))
        self.assertRefused(fx.delete([fx.data]), "another evidence set records this file", "copy-of-ev")
        shutil.rmtree(twin)
        rc, text = fx.delete([fx.data])
        self.assertEqual(rc, 0, text)
        # a registry row that points at nothing is reported, not dropped
        _common.write_json_atomic(_layout.image_registry(fx.e), {"schema_version": 1, "images": {
            fx.data: [{"evidence": other, "sha256": "x"}, {"evidence": fx.e, "sha256": "x"}]}})
        self.assertRefused(fx.delete([fx.data]), "the registry lists an evidence set made from this file",
                           "no evidence set is there now")
        rc, text = fx.delete([fx.data], acks=ack)
        self.assertEqual(rc, 0, text)
        # the answer is logged beside what was asked
        rc, text = fx.delete([fx.data], acks=ack, execute=True)
        self.assertEqual(rc, 0, text)
        row = list(_common.read_tsv(_layout.deletion_log(fx.e)))[0]
        self.assertIn("no evidence set is there now", json.loads(row["acknowledgements"])["--ack-other-evidence-root"]["asked"])

    # -- F10 / skill C1 / DFIR I2: what "passed" means
    def test_extraction_without_p0_fails_instead_of_asking_for_waivers(self):
        fx = self.fx
        fx.manifest = [m for m in fx.manifest if m["priority"] != "P0" or m["row"] == _layout.COMPANION_ROW]
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 4)["status"], "fail")
        self.assertIn("P0 extraction did not run", fx.check(res, 4)["detail"][0])
        self.assertFalse(res["passed"])
        rc, text = call(gate, "run", "--evidence", fx.e)
        self.assertEqual(rc, 1, text)
        self.assertIn("result: NOT PASSED", text)
        self.assertRefused(fx.delete([fx.data], extra=["--waive-row", "T-LOG-01=never mind", "--waive-row",
                                                       "T-SEC-01=never mind", "--waive-row", "T-MNT-01=never mind"]),
                           "gate check 4")

    def test_the_word_passed_is_not_printed_while_acknowledgements_are_pending(self):
        fx = self.fx
        fx.crosscheck = {"status": "none", "reason": "dissect not installed"}
        fx.finalize()
        rc, text = call(gate, "run", "--evidence", fx.e)
        self.assertEqual(rc, 0, text)
        self.assertNotIn("PASSED", text)
        self.assertIn("4 acknowledgement(s) and the confirmation are still needed from the user", text)
        self.assertIn("--ack-no-crosscheck", text.splitlines()[-2])
        self.assertIn("--ack-image-origin", text.splitlines()[-2])
        # round 3 (T13): the text says whose block it is
        self.assertIn("the block the user sent in their own message", text)
        self.assertIn("never composes or sends it", text)

    def test_stages_without_a_script_must_be_marked_done_with_a_result(self):
        import intake
        fx = self.fx
        for name in _layout.MANUAL_STAGES:
            with self.subTest(stage=name):
                keep = fx.stages.pop(name)
                fx.finalize()
                res = fx.gate()
                self.assertEqual(fx.check(res, 13)["status"], "fail")
                self.assertFalse(res["passed"])
                self.assertRefused(fx.delete([fx.data]), "gate check 13")
                fx.stages[name] = keep
        fx.finalize()
        os.remove(os.path.join(fx.e, "05_report", "record.md"))            # the artifact must still be there
        self.assertIn("artifact 05_report/record.md does not exist", " ".join(fx.check(fx.gate(), 13)["detail"]))
        fx.finalize()
        fx.case["machine"]["hostname"] = ""                                # identify: facts or a reason
        fx.finalize()
        self.assertIn("hostname not recorded", " ".join(fx.check(fx.gate(), 13)["detail"]))
        # intake.py stage refuses a result that does not exist and records one that does
        rc, text = call(intake, "stage", "--evidence", fx.e, "--done", "identify", "--artifact", "05_report/none.md")
        self.assertEqual(rc, 1, text)
        rc, text = call(intake, "stage", "--evidence", fx.e, "--done", "identify", "--artifact", "05_report/identify.md")
        self.assertEqual(rc, 1, text)
        self.assertIn("hostname not recorded", text)
        rc, text = call(intake, "stage", "--evidence", fx.e, "--done", "identify", "--artifact", "../x")
        self.assertEqual(rc, 2, text)
        rc, text = call(intake, "stage", "--evidence", fx.e, "--done", "identify", "--artifact", "05_report/identify.md",
                        "--note", "no hostname file on this appliance image")
        self.assertEqual(rc, 0, text)
        st = _common.read_json(_common.progress_path(fx.e))["stages"]["identify"]
        self.assertEqual((st["status"], st["artifacts"]), ("done", ["05_report/identify.md"]))
        self.assertEqual(fx.check(fx.gate(), 13)["status"], "pass")

    def test_stage_result_must_be_a_report_of_its_own(self):
        """Review 2 N7: a stage cannot be marked done by pointing at a one-byte file or a state file."""
        import intake
        fx = self.fx
        big = "finding\n" * 60
        wr(os.path.join(fx.e, "05_report", "tiny.md"), "x")
        wr(os.path.join(fx.e, "notes-outside.md"), big)
        os.symlink(_layout.manifest(fx.e), os.path.join(fx.e, "05_report", "sym.md"))
        os.makedirs(os.path.join(self.tmp, "elsewhere"))
        wr(os.path.join(self.tmp, "elsewhere", "r.md"), big)
        os.symlink(os.path.join(self.tmp, "elsewhere"), os.path.join(fx.e, "05_report", "dirlink"))
        os.makedirs(os.path.join(fx.e, "05_report", "folder"))
        cases = [("05_report/tiny.md", "holds 1 byte(s), fewer than 200"),
                 ("case.json", "is not inside 05_report/"),
                 ("MANIFEST.tsv", "is not inside 05_report/"),
                 ("progress.json", "is not inside 05_report/"),
                 ("notes-outside.md", "is not inside 05_report/"),
                 ("05_report/sym.md", "symbolic link"),
                 ("05_report/dirlink/r.md", "symbolic link"),
                 ("05_report/folder", "is not a regular file"),
                 ("05_report/none.md", "does not exist"),
                 ("05_report/sym.md", "symbolic link")]
        for rel, why in cases:
            with self.subTest(rel=rel):
                rc, text = call(intake, "stage", "--evidence", fx.e, "--done", "link", "--artifact", rel)
                self.assertEqual(rc, 1, text)
                self.assertIn(why, text)
                # the same file named by a hand-edited progress.json fails the gate
                keep = fx.stages["link"]
                fx.stages["link"] = dict(keep, artifacts=[rel])
                fx.write_meta()
                res = fx.gate()
                self.assertEqual(fx.check(res, 13)["status"], "fail")
                self.assertIn(why, " ".join(fx.check(res, 13)["detail"]))
                self.assertFalse(res["passed"])
                fx.stages["link"] = keep
        for rel in ("05_report/../case.json", "/etc/hosts"):
            rc, text = call(intake, "stage", "--evidence", fx.e, "--done", "link", "--artifact", rel)
            self.assertEqual(rc, 2, text)
            fx.stages["link"] = dict(keep, artifacts=[rel])
            fx.write_meta()
            self.assertEqual(fx.check(fx.gate(), 13)["status"], "fail")
            fx.stages["link"] = keep
        # one file cannot be the result of two stages
        fx.write_meta()
        rc, text = call(intake, "stage", "--evidence", fx.e, "--done", "link", "--artifact", "05_report/record.md")
        self.assertEqual(rc, 1, text)
        self.assertIn("already the result of stage record", text)
        fx.stages["link"] = dict(keep, artifacts=["05_report/record.md"])
        fx.write_meta()
        res = fx.gate()
        self.assertIn("is already the result of stage", " ".join(fx.check(res, 13)["detail"]))
        self.assertRefused(fx.delete([fx.data]), "gate check 13")
        fx.stages["link"] = keep
        fx.finalize()
        self.assertTrue(fx.gate()["passed"])

    # -- review 2 N2: a window that does not touch the image
    def test_window_that_does_not_overlap_the_image_fails(self):
        fx = self.fx
        fx.volumes[0]["as_of"] = "2026-04-05T08:00:00Z"
        fx.volumes[2]["as_of"] = "2026-04-01T00:00:00Z"
        for start, end, why in (("2027-03-01T00:00:00Z", "2027-03-31T00:00:00Z", "after the last write to any volume"),
                                ("2016-03-01T00:00:00Z", "2016-03-31T00:00:00Z", "before the earliest timestamp")):
            with self.subTest(start=start):
                fx.case["incident_window"] = {"start": start, "end": end, "note": "typo"}
                fx.finalize()
                res = fx.gate()
                self.assertEqual(fx.check(res, 11)["status"], "fail")
                self.assertIn(why, " ".join(fx.check(res, 11)["detail"]))
                self.assertIn("does not overlap this image at all", " ".join(fx.check(res, 11)["detail"]))
                self.assertFalse(res["passed"])
                self.assertEqual(self.needs(res), [])                      # nothing to acknowledge: it is a failure
                self.assertRefused(fx.delete([fx.data], acks={"--ack-window": "it is fine"}), "gate check 11")
        # a window that ends before the last write but does overlap stays an acknowledgement
        fx.case["incident_window"] = dict(WINDOW)
        fx.finalize()
        res = fx.gate()
        self.assertEqual((fx.check(res, 11)["status"], self.needs(res)), ("needs-user-ack", ["window"]))

    # -- review 2 N4: the registry is not the only way another evidence set is seen
    def test_removed_registry_or_unregistered_sibling_set_is_noticed(self):
        fx = self.fx
        other = os.path.join(self.tmp, "ev-first")
        _common.write_json_atomic(_layout.case_json(other), {"image_files": [{"path": fx.data}]})
        # no registry at all: the set beside this one is still found
        self.assertFalse(os.path.exists(_layout.image_registry(fx.e)))
        self.assertRefused(fx.delete([fx.data]), "another evidence set records this file", "ev-first")
        rc, text = call(delete_image, "plan", "--evidence", fx.e, "--gate-id", fx.gate()["gate_id"], "--file", fx.data)
        self.assertIn("--ack-other-evidence-root", text)
        shutil.rmtree(other)
        rc, text = fx.delete([fx.data])
        self.assertEqual(rc, 0, text)
        # a registry that intake wrote and that is gone, or no longer lists this set, refuses
        fx.case["registry"] = {"written": True, "path": _layout.image_registry(fx.e)}
        fx.finalize()
        self.assertRefused(fx.delete([fx.data]), "was written at intake and is now missing or unreadable")
        rc, text = call(delete_image, "plan", "--evidence", fx.e, "--gate-id", fx.gate()["gate_id"], "--file", fx.data)
        self.assertIn("REFUSED: the registry of image files", text)
        _common.write_json_atomic(_layout.image_registry(fx.e), {"schema_version": 1, "images": {}})
        self.assertRefused(fx.delete([fx.data]), "no longer lists this evidence set")
        _common.write_json_atomic(_layout.image_registry(fx.e), {"schema_version": 1, "images": {
            fx.data: [{"evidence": fx.e, "sha256": "x"}]}})
        rc, text = fx.delete([fx.data])
        self.assertEqual(rc, 0, text)

    # -- review 2 N5: a lone ext volume that is not a root filesystem
    def test_single_ext_volume_without_a_mount_fails_unless_it_is_a_root(self):
        fx = self.fx
        fx.volumes[2]["fstype"] = "ntfs"                                    # leave one ext volume: d1p1
        fx.listing["d1p1"] = [r for r in fx.listing["d1p1"] if r["path"] != "/etc/passwd"]
        fx.set_fstab(None)
        fx.case["mounts"] = {}
        fx.progress_lists = ["list:linux", "list:windows"]
        fx.finalize()
        res = fx.gate()
        text = " ".join(fx.check(res, 11)["detail"])
        self.assertEqual(fx.check(res, 11)["status"], "fail")
        self.assertIn("volume d1p1 has no recorded mount point and is not a root filesystem", text)
        self.assertFalse(res["passed"])
        fx.case["mounts_unknown"] = ["d1p1"]                                # the explicit `none` is an acknowledgement
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 11)["status"], "needs-user-ack")
        self.assertIn("mount-unknown", self.needs(res))
        # the same volume with /etc/passwd at its top is a root: no record needed, and `none` is refused
        fx.listing["d1p1"].append(lrow("d1p1", 20, "/etc/passwd", 10))
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 11)["status"], "fail")
        self.assertIn("its mount is recorded as `none`", " ".join(fx.check(res, 11)["detail"]))
        fx.case["mounts_unknown"] = []
        fx.finalize()
        res = fx.gate()
        self.assertNotEqual(fx.check(res, 11)["status"], "fail")
        self.assertFalse(set(self.needs(res)) & set(("mounts", "mount-unknown")))
        # round 3 (T6): /etc/passwd alone does not make a root; /bin, /sbin or /usr must sit beside /etc
        fx.listing["d1p1"] = [r for r in fx.listing["d1p1"] if r["path"] != "/usr"]
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 11)["status"], "fail")
        self.assertIn("is not a root filesystem", " ".join(fx.check(res, 11)["detail"]))

    # -- fix round 2, item 9: content read back from a deleted record is never `ok`
    def test_recovered_deleted_file_is_unverified_in_structure_and_gate(self):
        fx = self.fx
        fx.listing["d1p1"].append(lrow("d1p1", 40, "/tmp/dropper.sh", 20, state="deleted", t=IN))
        dest = "02_extract/files/d1p1/tmp/dropper.sh"
        row = fx.mrow("d1p1", 40, "/tmp/dropper.sh", b"#!/bin/sh\necho hi\n\n", "window", "", "files", dest,
                      note="recovered-deleted:unverified")
        row["state"] = "deleted"
        fx.manifest.append(row)
        fx.finalize()
        rc, text = call(verify, "structure", "--evidence", fx.e)
        self.assertEqual(rc, 0, text)
        self.assertIn("1 unverified", text)
        got = dict((r["dest"], r) for r in _common.read_tsv(_layout.structure_tsv(fx.e)))
        self.assertEqual(got[dest]["result"], "unverified")
        self.assertIn("not verified", got[dest]["detail"])
        fx.write_review()
        res = fx.gate()
        c = fx.check(res, 7)
        self.assertEqual((c["status"], c["unverified"], c["counts"]["unverified"]), ("pass", 1, 1))
        self.assertIn("1 file(s) were read back from deleted records and are unverified", " ".join(c["detail"]))
        # a structure.tsv that calls the row `ok` (written by hand, or by an older script) does not stand
        rows = list(_common.read_tsv(_layout.structure_tsv(fx.e)))
        for r in rows:
            if r["dest"] == dest:
                r["result"] = "ok"
        tsv(_layout.structure_tsv(fx.e), _layout.STRUCTURE_COLUMNS, rows)
        fx.write_review()
        res = fx.gate()
        self.assertEqual(fx.check(res, 7)["status"], "fail")
        self.assertIn("does not say what a fresh check says", " ".join(fx.check(res, 7)["detail"]))

    # -- review 2 (F4 residual): the review is bound to FAILED.tsv and to the stage results
    def test_review_is_void_when_failures_or_stage_results_change(self):
        fx = self.fx
        self.assertTrue(fx.gate()["passed"])
        with open(os.path.join(fx.e, "05_report", "link.md"), "a") as f:
            f.write("a paragraph added after the review\n")
        res = fx.gate()
        self.assertEqual(fx.check(res, 9)["status"], "fail")
        self.assertIn("review is void", " ".join(fx.check(res, 9)["detail"]))
        fx.write_review()
        self.assertEqual(fx.check(fx.gate(), 9)["status"], "pass")
        tsv(os.path.join(fx.e, "FAILED.tsv"), _layout.ISSUE_COLUMNS, [dict((c, "") for c in _layout.ISSUE_COLUMNS)])
        res = fx.gate()
        self.assertEqual(fx.check(res, 9)["status"], "fail")
        self.assertIn("review is void", " ".join(fx.check(res, 9)["detail"]))

    def test_no_sweep_needs_acknowledgement(self):
        fx = self.fx
        del fx.stages["sweep"]
        fx.finalize()
        res = fx.gate()
        self.assertEqual(fx.check(res, 13)["status"], "needs-user-ack")
        self.assertEqual(self.needs(res), ["no-sweep"])
        self.assertRefused(fx.delete([fx.data]), "--ack-no-sweep")

    # -- DFIR C2: shadow copies
    def test_shadow_copy_stores_need_acknowledgement(self):
        fx = self.fx
        fx.volumes[2]["fstype"] = "ntfs"
        fx.progress_lists = ["list:linux", "list:windows"]
        fx.case["mounts"] = {"d1p1": "/"}
        fx.manifest = [m for m in fx.manifest if m["volume"] != "d2p1"]
        fx.listing["d2p1"] = [lrow("d2p1", 5, "/", typ="dir"), lrow(
            "d2p1", 40, "/System Volume Information/{aaaa1111-0000-0000-0000-000000000000}{3808876b-c176-4e48-b7ae-04046e6cc752}",
            1 << 20)]
        fx.finalize()
        res = fx.gate()
        self.assertIn("shadow-copies", self.needs(res))
        rc, text = call(delete_image, "plan", "--evidence", fx.e, "--gate-id", res["gate_id"], "--file", fx.data)
        self.assertIn("Volume Shadow Copies", text)
        self.assertIn("$I30", text)
        self.assertIn("--ack-shadow-copies", text)

    # -- DFIR I10: the sender's hash
    def test_origin_of_the_image_is_always_asked_and_names_who_supplied_the_hash(self):
        """Round 3, T4: a hash proves nothing about where it came from. Reviewer's attack: the
        agent passes the hash it computed itself as "the sender's", and the question disappeared."""
        fx = self.fx
        res = fx.gate()
        why = " ".join(n["why"][0] for n in res["needs"] if n["key"] == "image-origin")
        self.assertIn("a hash given at intake matches 4 image file(s)", why)
        self.assertIn("recorded as supplied by: %s" % HASH_SOURCE, why)
        self.assertIn("cannot tell who computed it", why)
        self.assertRefused(fx.delete([fx.data], drop=("--ack-image-origin",)), "missing --ack-image-origin")
        self.assertRefused(fx.delete([fx.data], acks={"--ack-image-origin": "\u200b"}), "--ack-image-origin is empty")
        rc, text = call(delete_image, "run", "--evidence", fx.e, "--gate-id", res["gate_id"], "--file", fx.data,
                        "--confirm-text", "x", "--ack-no-source-hash", "old flag")
        self.assertEqual(rc, 2, text)                               # the old option no longer exists
        # no hash for three files, a hash without a recorded source for one
        fx.case["expected_sha256"] = [dict(fx.case["expected_sha256"][0], source="")]
        fx.finalize()
        res = fx.gate()
        self.assertEqual(self.needs(res), [])
        why = " ".join(n["why"][0] for n in res["needs"] if n["key"] == "image-origin")
        self.assertIn("no hash from the sender was given for 3 image file(s)", why)
        self.assertIn("recorded as supplied by: nobody (no source was recorded)", why)
        fx.case["expected_sha256"] = [{"file": p, "expected": "0" * 64, "actual": sha_file(p), "match": False}
                                      for p, _r, _n in fx.images]
        fx.finalize()
        self.assertEqual(fx.check(fx.gate(), 11)["status"], "fail")

    # -- delete hardening
    def test_content_changed_with_size_and_time_restored_is_caught_by_the_final_hash(self):
        fx = self.fx
        st = os.stat(fx.data)
        with open(fx.data, "r+b") as f:
            f.write(b"X" * 16)
        os.utime(fx.data, ns=(st.st_atime_ns, st.st_mtime_ns))
        rc, text = fx.delete([fx.data], execute=True)
        self.assertEqual(rc, 1, text)
        self.assertIn("STOPPED", text)
        self.assertIn("SHA-256 is no longer the one recorded", text)
        self.assertTrue(os.path.exists(fx.data))

    def test_reextraction_sample_must_be_large_enough(self):
        fx = self.fx
        rows = list(_common.read_tsv(_layout.reextract_tsv(fx.e)))
        self.assertGreater(len(rows), 1)
        tsv(_layout.reextract_tsv(fx.e), _layout.REEXTRACT_COLUMNS, rows[:1])   # `verify.py reextract --sample 1`
        fx.write_review()
        res = fx.gate()
        self.assertEqual(fx.check(res, 12)["status"], "fail")
        self.assertIn("only 1 of %d eligible" % len(rows), fx.check(res, 12)["detail"][0])

    def test_download_marker_beside_the_image_refuses(self):
        fx = self.fx
        marker = wr(fx.data + ".cyberducksegment", b"")
        self.assertRefused(fx.delete([fx.data]), "download or copy marker")
        os.remove(marker)
        rc, text = fx.delete([fx.data])
        self.assertEqual(rc, 0, text)


# --------------------------------------------------------------------------- review round 3: the reviewer's attacks

class TestReviewRound3(Base):
    """Each test repeats an attack from review 3 (adversarial) and shows it refused."""

    def needs(self, res):
        return sorted(n["key"] for n in res["needs"] if n["key"] != "image-origin")

    def why(self, res, key):
        return " ".join(w for n in res["needs"] if n["key"] == key for w in n["why"])

    # -- T1: the final check and the removal act on one inode
    def during_final_hash(self, action):
        real = delete_image._hash_fd

        def hash_then(fd):
            digest = real(fd)
            action()
            return digest
        delete_image._hash_fd = hash_then
        self.addCleanup(setattr, delete_image, "_hash_fd", real)

    def test_file_renamed_over_the_image_during_the_final_hash_is_not_deleted(self):
        fx = self.fx
        gid = fx.gate()["gate_id"]
        fresh = wr(os.path.join(os.path.dirname(fx.data), "incoming.tmp-x"), b"the re-export that just finished")
        self.during_final_hash(lambda: os.rename(fresh, fx.data))        # what a transfer tool does at the end
        rc, text = fx.delete([fx.data], execute=True)
        self.assertEqual(rc, 1, text)
        self.assertIn("STOPPED", text)
        self.assertIn("was replaced while it was being hashed", text)
        self.assertIn("The name was moved back; nothing was deleted", text)
        self.assertEqual(rd(fx.data, "rb"), b"the re-export that just finished")   # the new file is still there
        self.assertFalse(os.path.lexists(delete_image.private_name(fx.data, gid)))
        self.assertEqual(list(_common.read_tsv(_layout.deletion_log(fx.e))), [])
        stopped = [r for r in _common.read_tsv(_layout.actions_tsv(fx.e)) if r["subcommand"] == "stopped"]
        self.assertEqual(len(stopped), 1)                               # the stopped removal is logged
        self.assertIn("was replaced while it was being hashed", stopped[0]["argv"])
        deps = dict((d["path"], d) for d in _common.read_json(_layout.dependencies_json(fx.e))["files"])
        self.assertFalse(deps[fx.data].get("deleted_at"))

    def test_symlink_put_in_place_during_the_final_hash_is_not_followed(self):
        fx = self.fx
        gid = fx.gate()["gate_id"]
        keep = wr(os.path.join(self.tmp, "precious.vmdk"), b"another machine's disk")

        def swap():
            os.rename(fx.data, fx.data + ".moved")
            os.symlink(keep, fx.data)
        self.during_final_hash(swap)
        rc, text = fx.delete([fx.data], execute=True)
        self.assertEqual(rc, 1, text)
        self.assertIn("was replaced while it was being hashed", text)
        self.assertTrue(os.path.islink(fx.data))
        self.assertEqual(rd(keep, "rb"), b"another machine's disk")
        self.assertTrue(os.path.exists(fx.data + ".moved"))
        self.assertFalse(os.path.lexists(delete_image.private_name(fx.data, gid)))
        self.assertEqual(list(_common.read_tsv(_layout.deletion_log(fx.e))), [])

    def test_private_name_and_logged_hash(self):
        fx = self.fx
        gid = fx.gate()["gate_id"]
        private = delete_image.private_name(fx.data, gid)
        self.assertEqual(private, os.path.join(os.path.dirname(fx.data), ".data.vmdk.deleting-%s" % gid))
        wr(private, b"left by something else")
        rc, text = fx.delete([fx.data], execute=True)
        self.assertEqual(rc, 1, text)
        self.assertIn("already exists", text)
        self.assertTrue(os.path.exists(fx.data))
        self.assertEqual(rd(private, "rb"), b"left by something else")
        os.remove(private)
        # the log carries the hash computed on the descriptor of the removed file, not a copied value
        seen = []
        real = delete_image._hash_fd
        delete_image._hash_fd = lambda fd: seen.append(real(fd)) or seen[-1]
        self.addCleanup(setattr, delete_image, "_hash_fd", real)
        want = sha_file(fx.data)
        rc, text = fx.delete([fx.data], gate_id=fx.gate()["gate_id"], execute=True)
        self.assertEqual(rc, 0, text)
        self.assertFalse(os.path.lexists(fx.data) or os.path.lexists(private))
        row = list(_common.read_tsv(_layout.deletion_log(fx.e)))[0]
        self.assertEqual((row["path"], row["sha256"]), (fx.data, want))
        self.assertEqual(seen, [want])
        src = rd(delete_image.__file__)
        self.assertNotIn('"sha256": rc.get("sha256")', src)

    # -- T2: indicator hits in files that were not collected
    def test_sweep_hit_files_not_collected_reach_gate_review_and_plan(self):
        fx = self.fx
        hit = {"volume": "d1p1", "id": "77", "path": "/docs/sub/tworuns.bin", "indicators": "1", "hits": "2"}
        gid0 = fx.gate()["gate_id"]
        # the reviewer's run: the sweep is run after `review.py close`
        fx.sweep_hits = [hit]
        fx.write_sweep()
        res = fx.gate()
        self.assertNotEqual(res["gate_id"], gid0)                       # 04_sweep/ is part of the gate id
        self.assertFalse(res["passed"])
        self.assertIn("review is void: the indicator sweep's output or the indicators file (04_sweep/) changed",
                      " ".join(fx.check(res, 9)["detail"]))
        rc, text = call(review, "close", "--evidence", fx.e)
        self.assertEqual(rc, 1, text)
        self.assertIn("04_sweep/", text)
        fx.write_review()                                               # reviewed again, with the sweep result
        res = fx.gate()
        self.assertTrue(res["passed"])
        self.assertEqual(fx.check(res, 13)["status"], "needs-user-ack")
        self.assertEqual(self.needs(res), ["sweep-hits"])
        self.assertIn("1 file(s) hold a known indicator and are not in the evidence set", self.why(res, "sweep-hits"))
        self.assertIn("d1p1 /docs/sub/tworuns.bin", self.why(res, "sweep-hits"))
        self.assertIn("04_sweep/hit-files-not-collected.tsv", self.why(res, "sweep-hits"))
        self.assertRefused(fx.delete([fx.data]), "missing --ack-sweep-hits")
        rc, text = call(delete_image, "plan", "--evidence", fx.e, "--gate-id", res["gate_id"], "--file", fx.data)
        self.assertEqual(rc, 0, text)
        self.assertIn("1 file(s) hold a known indicator and were not collected", text)
        self.assertIn("/docs/sub/tworuns.bin", text)
        self.assertIn("--ack-sweep-hits TEXT", text)
        rc, text = fx.delete([fx.data], acks={"--ack-sweep-hits": "that file is a known tool of ours, leave it"})
        self.assertEqual(rc, 0, text)
        # collected since: nothing left to ask
        fx.listing["d1p1"].append(lrow("d1p1", 77, "/docs/sub/tworuns.bin", 4))
        dest = "02_extract/files/d1p1/docs/sub/tworuns.bin"
        fx.manifest.append(fx.mrow("d1p1", 77, "/docs/sub/tworuns.bin", b"data", "manual:sweep", "", "files", dest))
        fx.finalize()
        res = fx.gate()
        self.assertEqual((fx.check(res, 13)["status"], self.needs(res)), ("pass", []))
        # the summary and the table must agree, and a finished sweep must have left them
        _common.write_json_atomic(_layout.sweep_summary_json(fx.e), {"hit_files_not_collected": 0})
        self.assertIn("lists 1", " ".join(fx.check(fx.gate(), 13)["detail"]))
        os.remove(_layout.hit_files_tsv(fx.e))
        res = fx.gate()
        self.assertEqual(fx.check(res, 13)["status"], "fail")
        self.assertIn("what the sweep found cannot be read", " ".join(fx.check(res, 13)["detail"]))

    # -- T3: a window that only touches the image's last moments, or nothing at all
    def test_window_on_the_last_second_or_with_no_file_in_it_needs_acknowledgement(self):
        fx = self.fx
        fx.volumes[0]["as_of"] = "2026-03-20T00:00:00Z"
        fx.case["incident_window"] = {"start": "2026-03-19T23:59:59Z", "end": "2099-01-01T00:00:00Z", "note": ""}
        fx.finalize()
        res = fx.gate()
        self.assertTrue(res["passed"])
        self.assertEqual(self.needs(res), ["window"])
        self.assertIn("less than 24 hours before the last write to the image", self.why(res, "window"))
        self.assertIn("no live file on any listed volume changed inside the incident window", self.why(res, "window"))
        self.assertRefused(fx.delete([fx.data]), "missing --ack-window")
        # start equal to the as-of time
        fx.case["incident_window"]["start"] = "2026-03-20T00:00:00Z"
        fx.finalize()
        self.assertEqual(self.needs(fx.gate()), ["window"])
        # a week before the last write but with nothing in it: still asked
        fx.case["incident_window"] = {"start": "2026-03-12T00:00:00Z", "end": "2026-03-25T00:00:00Z", "note": ""}
        fx.finalize()
        res = fx.gate()
        self.assertEqual(self.needs(res), ["window"])
        self.assertNotIn("less than 24 hours", self.why(res, "window"))
        self.assertIn("coverage had nothing to look at", self.why(res, "window"))
        # the real window: nothing asked
        fx.case["incident_window"] = {"start": "2026-03-01T00:00:00Z", "end": "2026-03-25T00:00:00Z", "note": ""}
        fx.finalize()
        self.assertEqual(self.needs(fx.gate()), [])

    # -- T7: the listing is protected by the hash stored for it, and is part of what was reviewed
    def test_listing_edited_after_listing_py_fails(self):
        fx = self.fx
        e = fx.e
        tsv_path, json_path = _layout.listing_tsv(e, "d1p1"), _layout.listing_json(e, "d1p1")
        rows = list(_common.read_tsv(tsv_path))
        doc = _common.read_json(json_path)
        # the reviewer's edit: two rows removed, entries_total lowered by two
        tsv(tsv_path, _layout.LISTING_COLUMNS, rows[:-2])
        _common.write_json_atomic(json_path, dict(doc, entries_total=doc["entries_total"] - 2))
        res = fx.gate()
        self.assertFalse(res["passed"])
        self.assertEqual(fx.check(res, 2)["status"], "fail")
        self.assertIn("listing of volume d1p1 was changed after listing.py wrote it", " ".join(fx.check(res, 2)["detail"]))
        self.assertRefused(fx.delete([fx.data]), "gate check 2")
        # both files rewritten to agree (forgery): the gate's hash check passes, the review does not
        _common.write_json_atomic(json_path, dict(doc, entries_total=doc["entries_total"] - 2,
                                                  tsv_sha256=sha_file(tsv_path), tsv_bytes=os.path.getsize(tsv_path)))
        res = fx.gate()
        self.assertFalse(res["passed"])
        self.assertIn("review is void: a file listing", " ".join(fx.check(res, 9)["detail"]))
        # a summary without the stored hash vouches for nothing
        tsv(tsv_path, _layout.LISTING_COLUMNS, rows)
        _common.write_json_atomic(json_path, dict((k, v) for k, v in doc.items() if k != "tsv_sha256"))
        res = fx.gate()
        self.assertIn("records no tsv_sha256", " ".join(fx.check(res, 2)["detail"]))
        # the listings are hashed once for the gate id; neither the listing check nor the review reads them again
        _common.write_json_atomic(json_path, doc)
        fx.write_review()
        real, opened = _common.sha256_file, []

        def counting(path, *a, **kw):
            opened.append(path)
            return real(path, *a, **kw)
        _common.sha256_file = counting
        try:
            res = fx.gate()
        finally:
            _common.sha256_file = real
        self.assertTrue(res["passed"], res["checks"])
        self.assertEqual(opened.count(tsv_path), 2)                     # before and after: the gate id's own two reads

    def test_review_is_bound_to_volumes_disks_crosscheck_and_hash_only(self):
        fx = self.fx
        for path, name in ((_layout.volumes_json(fx.e), "00_image/volumes.json or 00_image/disks.json"),
                           (_layout.disks_json(fx.e), "00_image/volumes.json or 00_image/disks.json"),
                           (_layout.crosscheck_json(fx.e), "03_verify/crosscheck.json"),
                           (_layout.hash_only(fx.e), "02_extract/hash-only.tsv")):
            with self.subTest(path=path):
                fx.finalize()
                self.assertTrue(fx.gate()["passed"])
                with open(path, "ab") as f:
                    f.write(b"\n")
                self.assertIn("review is void: %s changed" % name, " ".join(fx.check(fx.gate(), 9)["detail"]))
        # the reviewer's example: as_of set back in volumes.json makes a window question disappear
        fx.finalize()

    # -- T8: stage results that are filler
    def test_stage_result_that_is_filler_a_hard_link_or_a_copy_is_refused(self):
        import intake
        fx = self.fx
        rep_dir = os.path.join(fx.e, "05_report")
        wr(os.path.join(rep_dir, "spaces.md"), " " * 200)
        wr(os.path.join(rep_dir, "oneline.md"), "x" * 400 + "\n")
        os.link(os.path.join(rep_dir, "record.md"), os.path.join(rep_dir, "linked.md"))
        shutil.copy(_layout.manifest(fx.e), os.path.join(rep_dir, "x.md"))
        shutil.copy(os.path.join(rep_dir, "record.md"), os.path.join(rep_dir, "copy.md"))
        keep = fx.stages["link"]
        cases = [("05_report/spaces.md", "holds 0 line(s) that are not blank, fewer than 5"),
                 ("05_report/oneline.md", "holds 1 line(s) that are not blank"),
                 ("05_report/linked.md", "has 2 hard links"),
                 ("05_report/x.md", "has the same content as MANIFEST.tsv"),
                 ("05_report/copy.md", "has the same content as 05_report/record.md")]
        for rel, why in cases:
            with self.subTest(rel=rel):
                rc, text = call(intake, "stage", "--evidence", fx.e, "--done", "link", "--artifact", rel)
                self.assertEqual(rc, 1, text)
                self.assertIn(why, text)
                fx.stages["link"] = dict(keep, artifacts=[rel])        # a hand-edited progress.json fails the gate
                fx.write_meta()
                res = fx.gate()
                self.assertEqual(fx.check(res, 13)["status"], "fail")
                self.assertIn(why, " ".join(fx.check(res, 13)["detail"]))
                fx.stages["link"] = keep
        os.remove(os.path.join(rep_dir, "linked.md"))
        fx.finalize()
        self.assertTrue(fx.gate()["passed"])

    # -- T9: names that differ only in white space at the end
    def test_trailing_white_space_cannot_confirm_another_file(self):
        gid = "0123456789ab"
        a = "/img/a.vmdk"
        for twin in (a + " ", a + "\u00a0", a + "\u2003"):
            with self.subTest(twin=repr(twin)):
                recorded = set((a, twin))
                self.assertTrue(delete_image.twin_problems([a], recorded))
                self.assertTrue(delete_image.twin_problems([twin], recorded))
        self.assertEqual(delete_image.twin_problems([a], set((a, "/img/b.vmdk"))), [])
        # only CR, space and tab are dropped from a line: NBSP is part of a name
        self.assertTrue(delete_image.confirmation_problems("DELETE %s\n%s\u00a0" % (gid, a), gid, [a]))
        self.assertEqual(delete_image.confirmation_problems("DELETE %s\r\n%s \t\r\n" % (gid, a), gid, [a]), [])
        self.assertEqual(delete_image.confirmation_problems("DELETE %s\n%s" % (gid, a + "\u00a0"), gid, [a + "\u00a0"]), [])
        # end to end: an evidence set that records such a pair refuses deletion of either
        fx = self.fx
        twin = fx.data + " "
        shutil.copy(fx.data, twin)
        fx.images.append((twin, "descriptor", 2))
        fx.case["image_files"].append({"path": twin, "role": "descriptor", "disk_index": 2})
        fx.case["expected_sha256"].append({"file": twin, "expected": sha_file(twin), "actual": sha_file(twin),
                                           "match": True, "source": HASH_SOURCE})
        fx.deps.append(dict(fx.dep(fx.data), path=twin))
        fx.intake.append({"path": twin, "size": os.path.getsize(twin), "mtime_ns": os.stat(twin).st_mtime_ns,
                          "sha256": sha_file(twin), "hashed_at": "2026-04-01T00:00:00Z", "phase": "intake"})
        fx.finalize()
        gid = fx.gate()["gate_id"]
        self.assertRefused(fx.delete([fx.data], confirm="DELETE %s\n%s" % (gid, twin)), "same path except for white space")
        self.assertRefused(fx.delete([fx.data]), "same path except for white space")
        self.assertRefused(fx.delete([twin]), "same path except for white space")

    # -- T10: the gate id covers what the user is shown
    def test_gate_id_follows_skipped_deleted_sweep_and_stage_results(self):
        fx = self.fx
        gid = fx.gate()["gate_id"]
        e = fx.e
        row = dict((c, "") for c in _layout.ISSUE_COLUMNS)
        changes = [
            ("SKIPPED.tsv", lambda: tsv(_layout.skipped(e), _layout.ISSUE_COLUMNS, [row])),
            ("DELETED.tsv", lambda: tsv(_layout.deleted(e), _layout.ISSUE_COLUMNS, [row])),
            ("04_sweep/hits.tsv", lambda: wr(os.path.join(e, "04_sweep", "hits.tsv"), "volume\twhere\n")),
            ("04_sweep/indicators.tsv", lambda: wr(_layout.indicators_tsv(e), "n\tkind\tvalue\n1\tascii\tx\n")),
            ("05_report/link.md", lambda: wr(os.path.join(e, "05_report", "link.md"), "rewritten\n" * 30)),
        ]
        for name, change in changes:
            with self.subTest(name=name):
                change()
                new = fx.gate()["gate_id"]
                self.assertNotEqual(new, gid, name)
                self.assertRefused(fx.delete([fx.data], gate_id=gid), "the gate id is now")
                gid = new

    # -- T11: more names an unfinished transfer leaves
    def test_more_transfer_and_sync_markers(self):
        base = "a.vmdk"
        for name in ("a.vmdk.!sync", "a.vmdk.bts", "a (1).vmdk.crdownload", "a.vmdk~", ".syncthing.a.vmdk.tmp",
                     "a.vmdk.part", "a-copy.part", "A.VMDK.!SYNC", ".a.vmdk.AbCd12", "a.vmdk.cyberducksegment"):
            self.assertTrue(_common.is_download_marker(name, base), name)
        for name in ("a.vmdk", "b.vmdk.!sync", "a.vmx", "a-flat.vmdk", "b.crdownload", "notes.txt", "a.vmdk.sha256"):
            self.assertFalse(_common.is_download_marker(name, base), name)
        fx = self.fx
        for name in (os.path.basename(fx.data) + ".!sync", os.path.basename(fx.data) + "~",
                     ".syncthing.%s.tmp" % os.path.basename(fx.data), "data (1).vmdk.crdownload"):
            with self.subTest(name=name):
                marker = wr(os.path.join(os.path.dirname(fx.data), name), b"")
                self.assertRefused(fx.delete([fx.data]), "download or copy marker", name)
                os.remove(marker)
        rc, text = fx.delete([fx.data])
        self.assertEqual(rc, 0, text)

    # -- T12: re-extraction that compared nothing says so
    def test_reextraction_with_no_eligible_row_is_said_not_passed_over_silently(self):
        fx = self.fx
        real = verify.reextract_skip_reason
        verify.reextract_skip_reason = lambda row: "raw object"
        self.addCleanup(setattr, verify, "reextract_skip_reason", real)
        fx.finalize()
        res = fx.gate()
        c = fx.check(res, 12)
        self.assertEqual((c["status"], c["eligible"]), ("pass", 0))
        self.assertIn("re-extraction compared nothing", " ".join(c["detail"]))
        rc, text = call(delete_image, "plan", "--evidence", fx.e, "--gate-id", res["gate_id"], "--file", fx.data)
        self.assertIn("re-extraction            compared nothing", text)

    # -- T13: wording at the moment of pressure
    def test_refusal_and_plan_say_who_sends_the_block(self):
        fx = self.fx
        gid = fx.gate()["gate_id"]
        rc, text = fx.delete([fx.data], confirm="yes, delete them")
        self.assertEqual(rc, 1, text)
        self.assertIn("Show this block to the user and wait for them to send it in their own message", text)
        self.assertIn("Do not send it yourself", text)
        self.assertIn("an agent must not compose", text)
        rc, text = call(delete_image, "plan", "--evidence", fx.e, "--gate-id", gid, "--file", fx.data)
        self.assertIn("must not compose, complete or send the block itself", text)
        self.assertIn("an option or button the agent wrote is the agent's text", text)
        res = fx.gate()
        self.assertIn("the block the user sent in their own message", " ".join(res["always_needed"]))
        # an acknowledgement with no letter or digit says nothing
        for empty in ("\u200b", "\u200b \u200b", "...", " \t"):
            self.assertRefused(fx.delete([fx.data], acks={"--ack-legal-hold": empty}), "--ack-legal-hold is empty")
        rc, text = fx.delete([fx.data], acks={"--ack-legal-hold": "ตกลง ไม่มีข้อผูกพันให้เก็บ"})
        self.assertEqual(rc, 0, text)


# --------------------------------------------------------------------------- verify: structure

def evtx_file(records=3, corrupt=False):
    recs = b""
    for i in range(records):
        body = struct.pack("<IIQQ", 0x00002A2A, 40, i + 1, 132223104000000000 + i * 10000000) + b"\x0f" * 12
        recs += body + struct.pack("<I", 40)
    free = 512 + len(recs)
    last_off = free - 40
    ch = bytearray(65536)
    ch[0:8] = b"ElfChnk\x00"
    struct.pack_into("<QQQQIII", ch, 8, 1, records, 1, records, 128, last_off, free)
    ch[512:free] = recs
    struct.pack_into("<I", ch, 52, zlib.crc32(bytes(ch[512:free])) & 0xFFFFFFFF)
    struct.pack_into("<I", ch, 124, zlib.crc32(bytes(ch[:120]) + bytes(ch[128:512])) & 0xFFFFFFFF)
    if corrupt:
        ch[600] ^= 0xFF
    head = bytearray(4096)
    head[0:8] = b"ElfFile\x00"
    struct.pack_into("<QQQIHHHH", head, 8, 0, 0, records + 1, 128, 1, 3, 4096, 1)
    struct.pack_into("<I", head, 124, zlib.crc32(bytes(head[:120])) & 0xFFFFFFFF)
    return bytes(head) + bytes(ch)


def hive_file(seq1=7, seq2=7, bad_checksum=False):
    b = bytearray(4096)
    b[0:4] = b"regf"
    struct.pack_into("<IIQIIIIII", b, 4, seq1, seq2, 132223104000000000, 1, 5, 0, 1, 32, 4096)
    x = 0
    for (v,) in struct.iter_unpack("<I", bytes(b[:508])):
        x ^= v
    struct.pack_into("<I", b, 508, (x ^ 1) if bad_checksum else x)
    return bytes(b) + b"hbin" + bytes(4092)


def sqlite_file(page=4096, pages=2):
    b = bytearray(page * pages)
    b[0:16] = b"SQLite format 3\x00"
    struct.pack_into(">H", b, 16, page)
    return bytes(b)


class TestStructure(Base):
    def run_structure(self):
        fx = self.fx
        fx.write_manifest()
        rc, text = call(verify, "structure", "--evidence", fx.e)
        rows = dict((r["dest"].split("/")[-1], r) for r in _common.read_tsv(_layout.structure_tsv(fx.e)))
        return rc, text, rows

    def test_good_files(self):
        fx = self.fx
        fx.add("d1p1", 80, "/w/Security.evtx", evtx_file(), "manual:t", "")
        fx.add("d1p1", 81, "/w/SYSTEM", hive_file(), "manual:t", "")
        fx.add("d1p1", 82, "/w/places.sqlite", sqlite_file(), "manual:t", "")
        plain = b"log line\n" * 500
        gz = gzip.compress(plain)
        fx.manifest.append(fx.mrow("d1p1", 83, "/w/big.log", gz, "manual:t", "", "files", "02_extract/files/d1p1/w/big.log.gz",
                                   note="gzip:%s:%d" % (sha(plain), len(plain)), size_listing=str(len(plain))))
        fx.add("d1p1", 84, "/w/rotated.log.gz", gzip.compress(b"older\n" * 9), "manual:t", "")
        tail = b"t" * 100
        fx.manifest.append(fx.mrow("d1p1", 85, "/w/huge.log", tail, "manual:t", "", "files", "02_extract/files/d1p1/w/huge.log",
                                   note="tail:100", size_listing="100000"))
        rc, text, rows = self.run_structure()
        self.assertEqual(rc, 0, text)
        self.assertEqual((rows["Security.evtx"]["kind"], rows["Security.evtx"]["result"]), ("evtx", "ok"))
        self.assertIn("records 3", rows["Security.evtx"]["detail"])
        self.assertEqual((rows["SYSTEM"]["kind"], rows["SYSTEM"]["result"]), ("regf", "ok"))
        self.assertEqual((rows["places.sqlite"]["kind"], rows["places.sqlite"]["result"]), ("sqlite", "ok"))
        self.assertEqual((rows["big.log.gz"]["kind"], rows["big.log.gz"]["result"]), ("gzip", "ok"))
        self.assertEqual((rows["rotated.log.gz"]["kind"], rows["rotated.log.gz"]["result"]), ("gzip-source", "ok"))
        self.assertEqual(rows["huge.log"]["result"], "ok")
        self.assertEqual(len(rows), len(fx.manifest))

    def test_bad_evtx(self):
        fx = self.fx
        fx.add("d1p1", 80, "/w/Security.evtx", evtx_file(corrupt=True), "manual:t", "")
        fx.add("d1p1", 86, "/w/Empty.evtx", b"", "manual:t", "")
        rc, text, rows = self.run_structure()
        self.assertEqual(rc, 1, text)
        self.assertEqual(rows["Security.evtx"]["result"], "bad")
        self.assertIn("bad chunks 1", rows["Security.evtx"]["detail"])
        self.assertEqual(rows["Empty.evtx"]["result"], "bad")
        self.assertNotIn("\x0f\x0f", text)

    def test_evtx_and_hive_checkers_agree_with_the_fallbacks(self):
        good, bad = wr(os.path.join(self.tmp, "g.evtx"), evtx_file()), wr(os.path.join(self.tmp, "b.evtx"), evtx_file(corrupt=True))
        for fn in (verify.evtx_check, verify._evtx_fallback):
            r = fn(good)
            self.assertTrue(r["ok"] and r["header_ok"])
            self.assertEqual((r["chunks"], r["bad_chunks"], r["records"]), (1, 0, 3))
            self.assertTrue(r["first_time"].startswith("2020-01-01T") and r["last_time"] >= r["first_time"])
            r = fn(bad)
            self.assertFalse(r["ok"])
            self.assertEqual(r["bad_chunks"], 1)
        # a chunk Windows initialised and never wrote to passes in both, and counts no record
        ch = bytearray(65536)
        ch[0:8] = b"ElfChnk\x00"
        struct.pack_into("<QQQQIII", ch, 8, 1, 0xFFFFFFFFFFFFFFFF, 0xFFFFFFFFFFFFFFFF, 0xFFFFFFFFFFFFFFFF, 128, 0, 512)
        struct.pack_into("<I", ch, 124, zlib.crc32(bytes(ch[:120]) + bytes(ch[128:512])) & 0xFFFFFFFF)
        both = wr(os.path.join(self.tmp, "e.evtx"), evtx_file() + bytes(ch))
        for fn in (verify.evtx_check, verify._evtx_fallback):
            r = fn(both)
            self.assertTrue(r["ok"], r)
            self.assertEqual((r["bad_chunks"], r["records"]), (0, 3))
        ch[300] ^= 0xFF                                                  # the same chunk with a damaged header
        both = wr(os.path.join(self.tmp, "e2.evtx"), evtx_file() + bytes(ch))
        for fn in (verify.evtx_check, verify._evtx_fallback):
            r = fn(both)
            self.assertFalse(r["ok"], r)
            self.assertEqual(r["bad_chunks"], 1)
        h1, h2 = wr(os.path.join(self.tmp, "h1"), hive_file(5, 6)), wr(os.path.join(self.tmp, "h2"), hive_file(bad_checksum=True))
        for fn in (verify.regf_check, verify._regf_fallback):
            r = fn(h1)
            self.assertTrue(r["checksum_ok"])
            self.assertEqual((r["seq_primary"], r["seq_secondary"]), (5, 6))
            self.assertFalse(fn(h2)["checksum_ok"])
        self.assertEqual(set(verify.checker_sources()), {"regf", "evtx"})

    def test_hive_with_and_without_logs(self):
        fx = self.fx
        fx.add("d1p1", 81, "/w/config/SOFTWARE", hive_file(9, 8), "manual:t", "", cls="restricted")
        fx.write_listing()
        rc, text, rows = self.run_structure()               # no log exists on the volume: nothing to collect
        self.assertEqual(rc, 0, text)
        self.assertEqual(rows["SOFTWARE"]["result"], "ok")
        self.assertIn("dirty hive; no transaction log exists on the volume", rows["SOFTWARE"]["detail"])
        fx.listing["d1p1"].append(lrow("d1p1", 86, "/w/config/software.LOG2", 10))    # other case: ext is exact
        fx.listing["d1p1"].append(lrow("d1p1", 89, "/w/config/SOFTWARE.LOG", 10, state="deleted"))
        fx.write_listing()
        rc, text, rows = self.run_structure()
        self.assertEqual((rc, rows["SOFTWARE"]["result"]), (0, "ok"), text)
        fx.listing["d1p1"].append(lrow("d1p1", 90, "/w/config/SOFTWARE.LOG2", 10))
        fx.write_listing()
        rc, text, rows = self.run_structure()               # a live log exists and was left behind
        self.assertEqual(rc, 1, text)
        self.assertEqual(rows["SOFTWARE"]["result"], "bad")
        self.assertIn("/w/config/SOFTWARE.LOG2", rows["SOFTWARE"]["detail"])
        self.assertNotIn("SOFTWARE.LOG,", rows["SOFTWARE"]["detail"] + ",")
        fx.add("d1p1", 87, "/w/config/SOFTWARE.LOG1", hive_file(9, 9), "manual:t", "", cls="restricted")
        rc, text, rows = self.run_structure()
        self.assertEqual(rc, 0, text)
        self.assertEqual(rows["SOFTWARE"]["result"], "ok")
        self.assertIn("transaction logs collected", rows["SOFTWARE"]["detail"])
        self.assertEqual(rows["SOFTWARE.LOG1"]["kind"], "regf-log")
        fx.add("d1p1", 88, "/w/config/SAM", hive_file(bad_checksum=True), "manual:t", "", cls="restricted")
        rc, text, rows = self.run_structure()
        self.assertEqual(rows["SAM"]["result"], "bad")
        self.assertIn("checksum", rows["SAM"]["detail"])

    def test_bad_gzip_sqlite_and_sizes(self):
        fx = self.fx
        plain = b"abc" * 1000
        gz = gzip.compress(plain)
        fx.manifest.append(fx.mrow("d1p1", 83, "/w/a.log", gz[:-9] + b"\0" * 9, "manual:t", "", "files",
                                   "02_extract/files/d1p1/w/a.log.gz", note="gzip:%s:%d" % (sha(plain), len(plain)),
                                   size_listing=str(len(plain))))
        fx.manifest.append(fx.mrow("d1p1", 89, "/w/b.log", gz, "manual:t", "", "files", "02_extract/files/d1p1/w/b.log.gz",
                                   note="gzip:%s:%d" % ("0" * 64, len(plain)), size_listing=str(len(plain))))
        fx.add("d1p1", 82, "/w/broken.sqlite", sqlite_file()[:-100], "manual:t", "")
        fx.add("d1p1", 90, "/w/short.bin", b"12345", "manual:t", "")
        fx.manifest[-1]["size_listing"] = "9"                     # 5 written of 9, no note
        fx.add("d1p1", 91, "/w/grown.bin", b"12345", "manual:t", "")
        fx.manifest[-1]["bytes_written"] = "4"                    # file on disk has another size
        fx.add("d1p1", 92, "/w/gone.bin", b"x", "manual:t", "")
        os.remove(os.path.join(fx.e, "02_extract/files/d1p1/w/gone.bin"))
        rc, text, rows = self.run_structure()
        self.assertEqual(rc, 1, text)
        for name in ("a.log.gz", "b.log.gz", "broken.sqlite", "short.bin", "grown.bin", "gone.bin"):
            self.assertEqual(rows[name]["result"], "bad", name)
        self.assertEqual(rows["short.bin"]["kind"], "size")
        self.assertIn("no note explains", rows["short.bin"]["detail"])
        self.assertEqual(rows["wtmp"]["result"], "ok")


# --------------------------------------------------------------------------- verify: coverage, sums, image

class TestCoverage(Base):
    def test_window_rule_exclusions_and_atime(self):
        fx = self.fx
        rc, text = call(verify, "coverage", "--evidence", fx.e)
        self.assertEqual(rc, 0, text)
        doc = _common.read_json(_layout.coverage_summary_json(fx.e))
        self.assertEqual(doc["per_volume"]["d1p1"]["atime_only"], 1)
        self.assertEqual(doc["per_volume"]["d1p1"]["in_window"], 5)
        self.assertEqual(doc["totals"]["uncovered"], 0)
        self.assertIn("only an access time", text)

        fx.listing["d1p1"] += [
            lrow("d1p1", 100, "/srv/app/new.jsp", 10, t=IN),                         # mtime + ctime in window
            lrow("d1p1", 101, "/srv/app/cr.bin", 10, crtime="2026-03-31T23:59:59Z"),   # creation on the last second
            lrow("d1p1", 102, "/srv/cache/a.tmp", 10, t=IN),
            lrow("d1p1", 103, "/srv/cache/b.tmp", 10, t=IN, other_paths="/srv/app/b-link"),
            lrow("d1p1", 104, "/srv/app/after.bin", 10, t="2026-04-01T00:00:00Z"),    # one second too late
            lrow("d1p1", 105, "/srv/app/fn.bin", 10, fn_crtime="2026-03-02T00:00:00.5Z"),
            lrow("d1p1", 106, "/srv/app/dir", typ="dir", t=IN),
            lrow("d1p1", 107, "/srv/app/atime2.bin", 10, fn_atime=IN),
            lrow("d1p1", 108, "/<extension>/5/108", 10, t=IN, flags="extension"),
            lrow("d1p1", 109, "/srv/app/hashed.bin", 10, t=IN),
        ]
        fx.hash_only.append({"volume": "d1p1", "id": "109", "path": "/srv/app/hashed.bin", "size": "10",
                             "sha256": "ef" * 32, "row": "window"})
        fx.finalize()
        rc, text = call(verify, "coverage", "--evidence", fx.e)
        self.assertEqual(rc, 1, text)
        rows = list(_common.read_tsv(_layout.coverage_tsv(fx.e)))
        self.assertEqual(sorted(r["path"] for r in rows),
                         ["/srv/app/cr.bin", "/srv/app/fn.bin", "/srv/app/new.jsp", "/srv/cache/a.tmp", "/srv/cache/b.tmp"])
        by = dict((r["path"], r) for r in rows)
        self.assertEqual(by["/srv/app/new.jsp"]["times_in_window"], "mtime,ctime")
        self.assertEqual(by["/srv/app/cr.bin"]["times_in_window"], "crtime")
        self.assertEqual(by["/srv/app/fn.bin"]["times_in_window"], "fn_crtime")
        self.assertEqual(_common.read_json(_layout.coverage_summary_json(fx.e))["per_volume"]["d1p1"]["atime_only"], 2)

        rc, text = call(verify, "exclude", "--evidence", fx.e, "--volume", "d1p1", "--path", "/srv/cache/**",
                        "--reason", "regenerated cache files", "--decided-by", "rule")
        self.assertEqual(rc, 0, text)
        rc, text = call(verify, "exclude", "--evidence", fx.e, "--volume", "d2p1", "--path", "/srv/app/*",
                        "--reason", "wrong volume, must not apply", "--decided-by", "user")
        self.assertEqual(rc, 0, text)
        rc, text = call(verify, "coverage", "--evidence", fx.e)
        self.assertEqual(rc, 1, text)
        self.assertEqual(sorted(r["path"] for r in _common.read_tsv(_layout.coverage_tsv(fx.e))),
                         ["/srv/app/cr.bin", "/srv/app/fn.bin", "/srv/app/new.jsp"])
        doc = _common.read_json(_layout.coverage_summary_json(fx.e))
        self.assertEqual(doc["per_volume"]["d1p1"]["excluded"], 2)
        used = dict(((x["volume"], x["path"]), x) for x in doc["exclusions"])
        self.assertEqual(used[("d1p1", "/srv/cache/**")]["files"], 2)
        self.assertEqual(used[("d1p1", "/srv/cache/**")]["decided_by"], "rule")
        self.assertEqual(used[("d2p1", "/srv/app/*")]["files"], 0)
        ex = list(_common.read_tsv(_layout.exclusions_tsv(fx.e)))
        self.assertEqual([(r["volume"], r["decided_by"]) for r in ex], [("d1p1", "rule"), ("d2p1", "user")])
        self.assertTrue(all(r["reason"] and r["recorded_at"] for r in ex))

    def test_exclude_refusals(self):
        fx = self.fx
        base = ["exclude", "--evidence", fx.e, "--reason", "a reason that is long enough", "--decided-by", "rule"]
        for vol, path in (("d1p1", "/**"), ("d1p1", "**"), ("d1p1", "/*/**"), ("nope", "/x/**"), ("d1p1", "x/y")):
            rc, text = call(verify, *(base + ["--volume", vol, "--path", path]))
            self.assertEqual(rc, 2, (vol, path, text))
        rc, _t = call(verify, "exclude", "--evidence", fx.e, "--volume", "d1p1", "--path", "/x/**", "--reason", "no",
                      "--decided-by", "rule")
        self.assertEqual(rc, 2)
        rc, _t = call(verify, "exclude", "--evidence", fx.e, "--volume", "d1p1", "--path", "/x/**", "--reason",
                      "long enough reason", "--decided-by", "agent")
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(_layout.exclusions_tsv(fx.e)))

    def test_no_window(self):
        fx = self.fx
        fx.case["incident_window"] = {}
        fx.finalize()
        rc, text = call(verify, "coverage", "--evidence", fx.e)
        self.assertEqual(rc, 1, text)


class TestSumsAndImage(Base):
    def test_sums_build_and_check(self):
        fx = self.fx
        e = fx.e
        independent = rd(os.path.join(e, "SHA256SUMS")), rd(_layout.restricted_sums(e))
        rc, text = call(verify, "sums", "--evidence", e, "--check")       # verifies the independently written files
        self.assertEqual(rc, 0, text)
        os.remove(os.path.join(e, "SHA256SUMS"))
        os.remove(_layout.restricted_sums(e))
        self.assertEqual(call(verify, "sums", "--evidence", e, "--check")[0], 1)
        rc, text = call(verify, "sums", "--evidence", e)
        self.assertEqual(rc, 0, text)
        self.assertEqual((rd(os.path.join(e, "SHA256SUMS")), rd(_layout.restricted_sums(e))), independent)
        main = rd(os.path.join(e, "SHA256SUMS")).splitlines()
        self.assertTrue(all(line[64:66] == "  " and line[66:].startswith("02_extract/") for line in main))
        self.assertIn("02_extract/hash-only.tsv", [line[66:] for line in main])
        self.assertFalse(any("restricted" in line for line in main))
        self.assertEqual([line[66:] for line in rd(_layout.restricted_sums(e)).splitlines()],
                         ["_companions/web.vmx", "d1p1/etc/shadow"])
        self.assertEqual(os.stat(_layout.restricted_sums(e)).st_mode & 0o777, 0o600)
        self.assertEqual(call(verify, "sums", "--evidence", e, "--check")[0], 0)

        target = os.path.join(e, "02_extract/files/d2p1/file.dat")
        keep = rd(target, "rb")
        wr(target, b"e" * 100)
        rc, text = call(verify, "sums", "--evidence", e, "--check")
        self.assertEqual(rc, 1)
        self.assertIn("mismatch", text)
        os.remove(target)
        rc, text = call(verify, "sums", "--evidence", e, "--check")
        self.assertEqual(rc, 1)
        self.assertIn("missing", text)
        wr(target, keep)
        extra = wr(os.path.join(e, "02_extract/restricted/d1p1/etc/planted"), b"x")
        rc, text = call(verify, "sums", "--evidence", e, "--check")
        self.assertEqual(rc, 1)
        self.assertIn("extra", text)
        os.remove(extra)
        os.symlink(target, os.path.join(e, "02_extract/files/d2p1/link"))
        rc, text = call(verify, "sums", "--evidence", e, "--check")
        self.assertEqual(rc, 1, text)
        os.remove(os.path.join(e, "02_extract/files/d2p1/link"))
        with open(os.path.join(e, "SHA256SUMS"), "a") as f:
            f.write("not a sum line\n")
        rc, text = call(verify, "sums", "--evidence", e, "--check")
        self.assertEqual(rc, 1)
        self.assertIn("malformed", text)

    def test_sums_names_with_newline_and_backslash(self):
        fx = self.fx
        odd = os.path.join(fx.e, "02_extract/files/d1p1/odd\nna\\me")
        fx.manifest.append(fx.mrow("d1p1", 99, "/odd\nna\\me", b"odd", "window", "", "files",
                                   "02_extract/files/d1p1/odd\nna\\me"))
        fx.write_manifest()
        self.assertEqual(call(verify, "sums", "--evidence", fx.e)[0], 0)
        parsed = verify.parse_sums(os.path.join(fx.e, "SHA256SUMS"))
        self.assertEqual(parsed["02_extract/files/d1p1/odd\nna\\me"], sha(b"odd"))
        self.assertEqual(call(verify, "sums", "--evidence", fx.e, "--check")[0], 0)
        os.remove(odd)

    def test_image_check_and_rehash(self):
        fx = self.fx
        fx.rechecks = False
        fx.finalize()
        rc, text = call(verify, "image", "--evidence", fx.e)
        self.assertEqual(rc, 0, text)
        self.assertEqual(len(list(_common.read_tsv(_layout.image_hashes(fx.e)))), 4)
        self.assertEqual(fx.check(fx.gate(), 1)["status"], "fail")
        rc, text = call(verify, "image", "--evidence", fx.e, "--rehash")
        self.assertEqual(rc, 0, text)
        rows = list(_common.read_tsv(_layout.image_hashes(fx.e)))
        self.assertEqual([r["phase"] for r in rows], ["intake"] * 4 + ["recheck"] * 4)
        for a, b in zip(rows[:4], rows[4:]):
            self.assertEqual((a["path"], a["size"], a["mtime_ns"], a["sha256"]), (b["path"], b["size"], b["mtime_ns"], b["sha256"]))
            self.assertGreater(_match.parse_time(b["hashed_at"]), os.stat(_layout.manifest(fx.e)).st_mtime)
        fx.extra_hash_rows = rows[4:]
        fx.write_review()
        self.assertEqual(fx.check(fx.gate(), 1)["status"], "pass")
        first = rd(fx.flat, "rb")[0]
        with open(fx.flat, "r+b") as f:
            f.write(bytes([first ^ 0xFF]))
        rc, text = call(verify, "image", "--evidence", fx.e, "--rehash")
        self.assertEqual(rc, 1, text)
        self.assertIn("sha256 differs from intake", text)
        self.assertEqual(len(list(_common.read_tsv(_layout.image_hashes(fx.e)))), 12)
        self.assertEqual(fx.check(fx.gate(), 1)["status"], "fail")           # the newest recheck is the one that counts


# --------------------------------------------------------------------------- verify: reextract on a synthetic image

class TestReextract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import test_container
        import test_ext
        import _vmdk
        import _volumes
        cls.tmp = os.path.realpath(tempfile.mkdtemp(prefix="re-", dir=_STATE["root"]))
        vol, cls.f = test_ext.build_a()
        data = vol.read(0, vol.size)
        data += bytes(-len(data) % 512)
        cls.disk = test_container.flat_disk(cls.tmp, "lin", data)
        d = _vmdk.open_disk(cls.disk)
        try:
            vols = [v for v in _volumes.scan([d]) if v.supported]
        finally:
            d.close()
        assert len(vols) == 1, vols
        cls.vid = vols[0].id
        cls.e = os.path.join(cls.tmp, "ev")
        os.makedirs(cls.e)
        _common.write_json_atomic(_layout.case_json(cls.e), {
            "schema_version": 1, "disks": [cls.disk], "incident_window": dict(WINDOW), "mounts": {},
            "image_files": [{"path": cls.disk, "role": "descriptor", "disk_index": 1}]})
        cls.before = sha_file(cls.disk), sha_file(os.path.join(cls.tmp, "lin-flat.vmdk")), \
            sorted(n for n in os.listdir(cls.tmp) if n != "ev")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def row(self, ino, path, digest, written, note="", size=None, cls_="files", state="live"):
        return {"volume": self.vid, "mount": "", "id": str(ino), "seq": "", "stream": "", "src_path": path,
                "state": state, "size_listing": str(written if size is None else size), "bytes_written": str(written),
                "sha256": digest, "mtime": "", "row": "manual:t", "priority": "", "class": cls_,
                "dest": "02_extract/files/x" + path, "note": note}

    def manifest(self, rows):
        tsv(_layout.manifest(self.e), _layout.MANIFEST_COLUMNS, rows)

    def result(self):
        return dict((r["path"], r) for r in _common.read_tsv(_layout.reextract_tsv(self.e)))

    def test_sample_matches_including_gzip_tail_and_sparse(self):
        f = self.f
        small, big, sparse, deep = f["small"], f["big"], f["sparse"], f["deep"]
        gz = gzip.compress(big[1])
        rows = [
            self.row(small[0], "/small.txt", sha(small[1]), len(small[1])),
            self.row(big[0], "/big.bin", sha(gz), len(gz), note="gzip:%s:%d" % (sha(big[1]), len(big[1])), size=len(big[1])),
            self.row(sparse[0], "/sparse.bin", sha(sparse[1]), len(sparse[1]), note="sparse:holes-preserved"),
            self.row(big[0], "/big.bin.tail", sha(big[1][-1000:]), 1000, note="tail:1000", size=len(big[1])),
            self.row(deep[0], "/dir1/dir2/deep.txt", sha(deep[1]), len(deep[1])),
            self.row(small[0], "/secret.efs", "0" * 64, 5, note="raw-encrypted"),
            self.row(small[0], "/compact.dll", "0" * 64, 5, note="wof"),
            self.row("", "/$raw", "0" * 64, 5, cls_="raw"),
            self.row(small[0], "/was-deleted", "0" * 64, 5, state="deleted"),
            self.row(small[0], "/dir-or-stub", "0" * 64, 0, note="no-data-attribute"),
        ]
        self.manifest(rows)
        rc, text = call(verify, "reextract", "--evidence", self.e, "--sample", "50", "--seed", "42")
        self.assertEqual(rc, 0, text)
        res = self.result()
        for p in ("/small.txt", "/big.bin", "/sparse.bin", "/big.bin.tail", "/dir1/dir2/deep.txt"):
            self.assertEqual(res[p]["match"], "yes", p)
        self.assertEqual(res["/big.bin"]["reextract_sha256"], sha(big[1]))        # compared uncompressed
        self.assertEqual(res["/secret.efs"]["match"], "skipped:note raw-encrypted")
        self.assertEqual(res["/compact.dll"]["match"], "skipped:note wof")
        self.assertEqual(res["/$raw"]["match"], "skipped:raw object")
        self.assertEqual(res["/was-deleted"]["match"], "skipped:deleted record")
        # review 2 N8: a record with no data attribute has nothing to re-read; skipped, not an error
        self.assertEqual(res["/dir-or-stub"]["match"], "skipped:note no-data-attribute")
        self.assertFalse(any(r["match"].startswith("error") for r in res.values()))
        doc = _common.read_json(_layout.reextract_json(self.e))
        self.assertEqual((doc["seed"], doc["eligible"], doc["sampled"], doc["matched"], doc["mismatched"], doc["skipped"]),
                         (42, 5, 5, 5, 0, 5))
        self.assertEqual(doc["eligibility"], verify.REEXTRACT_ELIGIBILITY)
        self.assertIn("no-data-attribute", doc["eligibility"])
        self.assertEqual(doc["manifest_sha256"], sha_file(_layout.manifest(self.e)))
        self.assertNotIn("deep content", text)
        # the image was only read
        self.assertEqual(self.before, (sha_file(self.disk), sha_file(os.path.join(self.tmp, "lin-flat.vmdk")),
                                       sorted(n for n in os.listdir(self.tmp) if n != "ev")))

    def test_mismatch_error_and_sampling(self):
        f = self.f
        rows = [self.row(f["small"][0], "/small.txt", sha(f["small"][1]), len(f["small"][1])),
                self.row(f["deep"][0], "/deep.txt", "1" * 64, len(f["deep"][1])),
                self.row(99999999, "/no-such-inode", "2" * 64, 1)]
        self.manifest(rows)
        rc, text = call(verify, "reextract", "--evidence", self.e, "--sample", "10")
        self.assertEqual(rc, 1, text)
        res = self.result()
        self.assertEqual(res["/small.txt"]["match"], "yes")
        self.assertEqual(res["/deep.txt"]["match"], "no")
        self.assertTrue(res["/no-such-inode"]["match"].startswith("error:"))
        doc = _common.read_json(_layout.reextract_json(self.e))
        self.assertEqual((doc["matched"], doc["mismatched"], doc["errors"]), (1, 1, 1))
        self.assertIsInstance(doc["seed"], int)
        # a recorded seed reproduces the sample
        many = [self.row(f["small"][0], "/copy%02d" % i, sha(f["small"][1]), len(f["small"][1])) for i in range(30)]
        self.manifest(many)
        picks = []
        for _ in range(2):
            self.assertEqual(call(verify, "reextract", "--evidence", self.e, "--sample", "7", "--seed", "5")[0], 0)
            picks.append(sorted(p for p, r in self.result().items() if r["match"] == "yes"))
        self.assertEqual(picks[0], picks[1])
        self.assertEqual(len(picks[0]), 7)
        self.assertEqual(call(verify, "reextract", "--evidence", self.e, "--sample", "7")[0], 0)
        self.assertNotEqual(_common.read_json(_layout.reextract_json(self.e))["seed"], 5)

    def test_a_failed_row_is_read_again_whatever_sample_is_drawn(self):
        """Review 3, T12: with more than 50 eligible rows a bad result could be re-drawn away."""
        f = self.f
        rows = [self.row(f["small"][0], "/copy%02d" % i, sha(f["small"][1]), len(f["small"][1])) for i in range(60)]
        rows.append(self.row(f["deep"][0], "/differs", "1" * 64, len(f["deep"][1])))
        rows.append(self.row(99999999, "/no-such-inode", "2" * 64, 1))
        self.manifest(rows)
        rc, text = call(verify, "reextract", "--evidence", self.e, "--sample", "62", "--seed", "1")
        self.assertEqual(rc, 1, text)
        for seed in ("2", "3", "4"):
            rc, text = call(verify, "reextract", "--evidence", self.e, "--sample", "50", "--seed", seed)
            self.assertEqual(rc, 1, text)
            self.assertIn("2 row(s) that failed in an earlier run on this manifest are read again", text)
            res = self.result()
            self.assertEqual(res["/differs"]["match"], "no")
            self.assertTrue(res["/no-such-inode"]["match"].startswith("error:"))
        rc, text = call(verify, "reextract", "--evidence", self.e, "--sample", "0")
        self.assertEqual(rc, 1, text)
        self.assertEqual(_common.read_json(_layout.reextract_json(self.e))["sampled"], 2)
        # another manifest starts afresh
        self.manifest(rows[:60])
        rc, text = call(verify, "reextract", "--evidence", self.e, "--sample", "50", "--seed", "2")
        self.assertEqual(rc, 0, text)
        self.assertNotIn("read again", text)


# --------------------------------------------------------------------------- review, crosscheck, match, selftest, CLI

class TestReview(Base):
    def test_lifecycle(self):
        fx = self.fx
        e = fx.e
        os.remove(_layout.review_json(e))
        self.assertEqual(call(review, "close", "--evidence", e)[0], 1)
        self.assertEqual(call(review, "finding", "--evidence", e, "--id", "R1", "--severity", "minor", "--text", "t",
                              "--status", "open")[0], 1)
        rc, text = call(review, "start", "--evidence", e, "--reviewer", "independent subagent")
        self.assertEqual(rc, 0, text)
        rv = _common.read_json(_layout.review_json(e))
        self.assertEqual(rv["manifest_sha256"], sha_file(_layout.manifest(e)))
        self.assertEqual(rv["image_hashes_sha256"], sha_file(_layout.image_hashes(e)))
        self.assertEqual((rv["reviewer"], rv["status"]), ("independent subagent", "open"))
        self.assertEqual(fx.check(fx.gate(), 9)["status"], "fail")              # started is not closed
        rc, text = call(review, "finding", "--evidence", e, "--id", "R1", "--severity", "important",
                        "--text", "application log directory was not collected", "--status", "open")
        self.assertEqual(rc, 0, text)
        rc, text = call(review, "close", "--evidence", e)
        self.assertEqual(rc, 1, text)
        self.assertIn("R1", text)
        self.assertEqual(call(review, "finding", "--evidence", e, "--id", "R1", "--severity", "important",
                              "--text", "collected now", "--status", "fixed")[0], 0)
        self.assertEqual(call(review, "finding", "--evidence", e, "--id", "R2", "--severity", "minor",
                              "--text", "cache excluded", "--status", "user-decision")[0], 0)
        rc, text = call(review, "close", "--evidence", e)
        self.assertEqual(rc, 0, text)
        rv = _common.read_json(_layout.review_json(e))
        self.assertEqual((rv["status"], len(rv["findings"])), ("closed", 2))
        self.assertEqual(rv["findings"][0]["history"][0]["status"], "open")
        res = fx.gate()
        self.assertEqual(fx.check(res, 9)["status"], "needs-user-ack")
        self.assertTrue(res["passed"])
        self.assertEqual(_common.read_json(_common.progress_path(e))["stages"]["review"]["status"], "done")

        # a finding added to a closed review opens it again
        self.assertEqual(call(review, "finding", "--evidence", e, "--id", "R3", "--severity", "critical",
                              "--text", "web root not collected", "--status", "open")[0], 0)
        self.assertEqual(fx.check(fx.gate(), 9)["status"], "fail")

        # the manifest changes: the review is void, cannot be closed, and a new start keeps the open finding
        fx.add("d1p1", 120, "/srv/www/index.jsp", b"<%%>", "manual:review", "")
        fx.write_manifest()
        self.assertEqual(call(review, "finding", "--evidence", e, "--id", "R3", "--severity", "critical",
                              "--text", "web root collected", "--status", "fixed")[0], 0)
        rc, text = call(review, "close", "--evidence", e)
        self.assertEqual(rc, 1, text)
        self.assertIn("void", text)
        self.assertIn("MANIFEST.tsv changed", " ".join(fx.check(fx.gate(), 9)["detail"]))
        self.assertEqual(call(review, "finding", "--evidence", e, "--id", "R4", "--severity", "minor",
                              "--text", "left open on purpose", "--status", "open")[0], 0)
        rc, text = call(review, "start", "--evidence", e, "--reviewer", "independent subagent, second pass")
        self.assertEqual(rc, 0, text)
        rv = _common.read_json(_layout.review_json(e))
        self.assertEqual([f["id"] for f in rv["findings"]], ["R4"])
        self.assertEqual(len(rv["previous"]), 1)
        self.assertEqual(rv["manifest_sha256"], sha_file(_layout.manifest(e)))
        self.assertEqual(call(review, "close", "--evidence", e)[0], 1)

    def test_usage(self):
        e = self.fx.e
        self.assertEqual(call(review, "finding", "--evidence", e, "--id", "R1", "--severity", "huge", "--text", "t",
                              "--status", "open")[0], 2)
        self.assertEqual(call(review, "finding", "--evidence", e, "--id", "R1", "--severity", "minor", "--text", "t",
                              "--status", "done")[0], 2)
        self.assertEqual(call(review, "start", "--evidence", e, "--reviewer", " ")[0], 2)


class TestCrosscheck(Base):
    def test_none_records_reason(self):
        e = self.fx.e
        rc, text = call(crosscheck, "none", "--evidence", e, "--reason", "user declined to install Dissect")
        self.assertEqual(rc, 0, text)
        doc = _common.read_json(_layout.crosscheck_json(e))
        self.assertEqual((doc["status"], doc["reason"]), ("none", "user declined to install Dissect"))
        self.assertEqual(call(crosscheck, "none", "--evidence", e, "--reason", "no")[0], 2)

    def test_run_without_dissect_exits_2_and_installs_nothing(self):
        e = self.fx.e
        os.remove(_layout.crosscheck_json(e))
        saved = dict((k, sys.modules[k]) for k in list(sys.modules) if k == "dissect" or k.startswith("dissect."))
        for k in saved:
            del sys.modules[k]
        sys.modules["dissect"] = None                     # makes `from dissect.target import ...` fail
        try:
            rc, text = call(crosscheck, "run", "--evidence", e)
        finally:
            del sys.modules["dissect"]
            sys.modules.update(saved)
        self.assertEqual(rc, 2, text)
        self.assertIn("cannot be imported", text)
        self.assertIn("does not install", text)
        self.assertFalse(os.path.exists(_layout.crosscheck_json(e)))
        with open(crosscheck.__file__) as f:
            src = f.read()
        self.assertNotIn("pip", src.replace("pipe", ""))
        self.assertNotIn("subprocess", src)
        self.assertIn("NOT RUN AGAINST A REAL DISSECT INSTALLATION", src)


class TestMatch(unittest.TestCase):
    def test_parse_time(self):
        p = _match.parse_time
        self.assertEqual(p("1970-01-01T00:00:00Z"), 0.0)
        self.assertEqual(p("2026-12-05T05:12:00Z"), 1796447520.0)
        self.assertAlmostEqual(p("2026-12-05T05:12:00.1234567Z") - p("2026-12-05T05:12:00Z"), 0.1234567, places=6)
        self.assertLess(p("2026-12-05T05:12:00.9Z"), p("2026-12-05T05:12:01Z"))      # strings would sort the other way
        self.assertLess("2026-12-05T05:12:00.9Z", "2026-12-05T05:12:00Z")
        self.assertEqual(p("2026-03-01"), p("2026-03-01T00:00:00Z"))
        for bad in ("", None, "yesterday", "2026-13-01T00:00:00Z", "2026-02-30T00:00:00Z", "2026-01-01T25:00:00Z"):
            self.assertIsNone(p(bad), bad)
        self.assertIsNone(_match.window_of({"incident_window": {"start": "2026-01-02", "end": "2026-01-01"}}))
        self.assertEqual(_match.window_of({"incident_window": {"start": "2026-03-01T00:00:00.5Z", "end": "2026-03-02"}})[0],
                         p("2026-03-01T00:00:00Z") + 0.5)

    def test_matcher_rules(self):
        lists = _match.load_lists(["linux", "windows"])
        self.assertEqual([al.case_insensitive for al in lists], [False, True])
        m = _match.Matcher(lists)
        ids = lambda row, mount="": sorted((r["row"], s) for r, _n, s in m.match(row, mount))
        self.assertEqual(ids(lrow("v", 1, "/var/log/wtmp.1")), [("T-LOG-01", "")])
        self.assertEqual(ids(lrow("v", 1, "/VAR/log/wtmp")), [])                          # linux list: case matters
        self.assertEqual(ids(lrow("v", 1, "/log/wtmp"), "/var"), [("T-LOG-01", "")])      # mount prefix
        self.assertEqual(ids(lrow("v", 1, "/log/wtmp"), "/var/"), [("T-LOG-01", "")])
        self.assertEqual(m.match(lrow("v", 1, "/var/log/wtmp"), "", True), [])            # linux list, NTFS volume
        self.assertEqual(len(m.match(lrow("v", 1, "/Windows/x.dll"), "", False)), 1)      # windows list, any volume
        self.assertEqual(ids(lrow("v", 1, "/var/log/wtmp", state="deleted")), [])
        self.assertEqual(ids(lrow("v", 1, "/var/log/wtmp", typ="dir")), [])
        self.assertEqual(ids(lrow("v", 1, "/var/log/wtmp", flags="sparse,extension")), [])
        # a Windows (case-insensitive) list: any volume, case ignored; NTFS is drive-relative (no prefix),
        # an ext volume is matched as mount point + path whatever list the row comes from
        self.assertEqual(ids(lrow("v", 1, "/windows/SYSTEM32/Config/system")), [("W-T-01", "")])
        self.assertEqual(sorted((r["row"], s) for r, _n, s in
                                m.match(lrow("v", 1, "/windows/SYSTEM32/Config/system"), "/mnt", True)), [("W-T-01", "")])
        self.assertEqual(ids(lrow("v", 1, "/windows/SYSTEM32/Config/system"), "/mnt"), [])
        self.assertEqual(ids(lrow("v", 1, "/SYSTEM32/Config/system"), "/windows"), [("W-T-01", "")])
        # symbolic links match path rows (extraction saves the link target), never hash rows
        self.assertEqual(ids(lrow("v", 1, "/var/log/wtmp", typ="link")), [("T-LOG-01", "")])
        self.assertEqual(ids(lrow("v", 1, "/usr/bin/x/y/z", typ="link")), [])
        self.assertEqual(ids(lrow("v", 1, "/Windows/WinSxS/x/cmd.exe", other_paths="/a|/Windows/System32/cmd.exe")),
                         [("W-T-02", "")])
        r, name, _s = m.match(lrow("v", 1, "/Windows/WinSxS/x/y.bin", other_paths="/Windows/System32/y.dll"))[0]
        self.assertEqual(name, "/Windows/System32/y.dll")                               # the name that matched
        self.assertEqual(ids(lrow("v", 1, "/$Extend/$UsnJrnl", streams="$J:1000|$Max:32")), [("W-T-03", "$Max")])
        self.assertEqual(ids(lrow("v", 1, "/usr/bin/x/y/z")), [("T-HASH-01", "")])
        p01 = _match.Matcher(lists, ("P0", "P1"))
        self.assertEqual(p01.match(lrow("v", 1, "/Windows/Temp/a.bin")), [])            # P2 left out
        self.assertEqual([r["row"] for r, _n, _s in m.match(lrow("v", 1, "/Windows/Temp/a.exe"))], ["W-T-02", "W-T-05"])
        w = _match.winning(m.match(lrow("v", 1, "/Windows/Temp/a.exe")))
        self.assertEqual((w["row"]["row"], w["rows"], w["class"], w["copy"]), ("W-T-05", "W-T-05,W-T-02", "quarantine", True))
        self.assertEqual(w["priority"], w["row"]["priority"])                           # the winning row's priority
        self.assertEqual(_match.winning([]), {})
        self.assertEqual(_match.parse_streams("$J:10|Zone.Identifier:26"), [("$J", 10), ("Zone.Identifier", 26)])
        self.assertEqual(sorted(r["pattern"] for _al, r in _match.raw_rows(lists)), ["gap", "mft"])

    def test_raw_expectations(self):
        ntfs, ext, gap, swap = ({"fstype": "ntfs", "kind": "partition"}, {"fstype": "ext4", "kind": "partition",
                                "fs_info": {"features": {"compat": ["has_journal"]}}},
                                {"fstype": "unknown", "kind": "gap"}, {"fstype": "swap", "kind": "partition"})
        self.assertTrue(_match.raw_expected("mft", ntfs, {}))
        self.assertFalse(_match.raw_expected("mft", ext, {}))
        self.assertFalse(_match.raw_expected("usnjrnl", ntfs, {}))
        facts = {}
        _match.listing_facts(lrow("v", 1, "/$Extend/$UsnJrnl", streams="$J:5|$Max:32"), facts)
        _match.listing_facts(lrow("v", 2, "/System Volume Information/{aa}{3808876b-c176-4e48-b7ae-04046e6cc752}"), facts)
        self.assertTrue(_match.raw_expected("usnjrnl", ntfs, facts) and _match.raw_expected("vss-store", ntfs, facts))
        self.assertTrue(_match.raw_expected("ext-journal", ext, {}))
        self.assertTrue(_match.raw_expected("gap", gap, {}) and _match.raw_expected("swap-volume", swap, {}))
        # boot: the boot region of every volume that is not a gap, and the first 1 MiB of every disk
        for v in (ntfs, ext, swap):
            self.assertTrue(_match.raw_expected("boot", dict(v, size=4096), {}))
        self.assertFalse(_match.raw_expected("boot", dict(gap, size=4096), {}))
        self.assertFalse(_match.raw_expected("boot", dict(ntfs, size=0), {}))
        self.assertEqual(_match.disk_boot_ids(2), ["d1", "d2"])
        # volumes saved whole by the built-in rule
        fat = {"id": "d1p1", "fstype": "fat", "kind": "partition", "size": 100, "supported": False}
        whole = {"id": "d2", "fstype": "unknown", "kind": "whole-disk", "size": 100, "supported": False}
        lost = {"id": "d2lost0", "fstype": "ntfs", "kind": "partition", "size": 50, "supported": True}
        self.assertTrue(_match.raw_copy_candidate(fat, [fat]))
        self.assertTrue(_match.raw_copy_candidate(whole, [whole]))
        self.assertFalse(_match.raw_copy_candidate(whole, [whole, lost]))           # covered by what was found on it
        for change in ({"fstype": "luks"}, {"fstype": "bitlocker"}, {"fstype": "swap"}, {"kind": "gap"},
                       {"kind": "lvm-pv", "fstype": "lvm2-pv"}, {"supported": True}, {"size": 0}):
            self.assertFalse(_match.raw_copy_candidate(dict(fat, **change), [fat]), change)
        self.assertIsNone(_match.raw_expected("something-new", ntfs, {}))


class TestNtfsRows(Base):
    def test_windows_volume_rows_streams_and_raw(self):
        fx = self.fx
        fx.volumes.append(fx.vol("d2p2", "partition", "ntfs", True, 2))
        fx.progress_lists = ["list:linux", "windows"]
        fx.listing["d2p2"] = [
            lrow("d2p2", 5, "/", typ="dir"),
            lrow("d2p2", 90, "/Windows/System32/config/SYSTEM", 0),
            lrow("d2p2", 91, "/$Extend/$UsnJrnl", 0, streams="$J:500|$Max:32"),
            lrow("d2p2", 92, "/Windows/System32/CMD.EXE", 300),
        ]
        fx.finalize()
        res = fx.gate()
        self.assertEqual(sorted((n["type"], n["key"]) for n in asked(res)),
                         [("needs-user-ack", "failed-p1"), ("needs-user-waiver", "W-T-01"),
                          ("needs-user-waiver", "W-T-03"), ("needs-user-waiver", "W-T-04")])
        fx.manifest.append(fx.mrow("d2p2", 90, "/Windows/System32/config/SYSTEM", b"", "W-T-01", "P0", "restricted",
                                   "02_extract/restricted/d2p2/Windows/System32/config/SYSTEM"))
        fx.manifest.append(fx.mrow("d2p2", 91, "/$Extend/$UsnJrnl", b"m" * 32, "W-T-03", "P0", "raw",
                                   "02_extract/raw/d2p2/$UsnJrnl_$Max", stream="$Max"))
        fx.manifest.append(fx.mrow("d2p2", 0, "/$MFT", b"FILE" * 8, "W-T-04", "P0", "raw", "02_extract/raw/d2p2/$MFT",
                                   size_listing=""))
        fx.hash_only.append({"volume": "d2p2", "id": "92", "path": "/Windows/System32/CMD.EXE", "size": "300",
                             "sha256": "aa" * 32, "row": "W-T-02"})
        fx.finalize()
        res = fx.gate()
        self.assertEqual(asked(res), [], fx.check(res, 4)["detail"])
        self.assertTrue(res["passed"])


class TestSelftestAndCli(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="cli-", dir=_STATE["root"]))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def copy_skill(self):
        """A copy of the scripts with a test artifact list, to run the real entry points with -I."""
        skill = os.path.join(self.tmp, "skill")
        os.makedirs(os.path.join(skill, "scripts"))
        for n in os.listdir(HERE):
            if n.endswith(".py") and not n.startswith("test_"):
                shutil.copy(os.path.join(HERE, n), os.path.join(skill, "scripts", n))
        wr(os.path.join(skill, "assets", "artifacts", "linux.tsv"), LINUX_LIST)
        return skill

    def run_script(self, skill, name, *argv):
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(skill, "scripts", name)] + list(argv),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
                           cwd=self.tmp, timeout=300)
        return p.returncode, p.stdout

    def test_selftest_discovers_and_reports(self):
        d = os.path.join(self.tmp, "scripts")
        os.makedirs(d)
        shutil.copy(os.path.join(HERE, "selftest.py"), d)
        body = "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(%s)\nunittest.main()\n"
        wr(os.path.join(d, "test_good.py"), body % "True")
        wr(os.path.join(d, "not_a_test.py"), "raise SystemExit(3)\n")
        rc, text = self.run_script(self.tmp, "selftest.py")
        self.assertEqual(rc, 0, text)
        self.assertIn("test_good.py", text)
        self.assertNotIn("not_a_test", text)
        self.assertIn("1 test file(s), 0 failed", text)
        wr(os.path.join(d, "test_bad.py"), body % "False")
        rc, text = self.run_script(self.tmp, "selftest.py")
        self.assertEqual(rc, 1, text)
        self.assertIn("test_bad.py", text)
        self.assertIn("FAILED", text)
        self.assertIn("2 test file(s), 1 failed", text)
        self.assertEqual(sorted(os.listdir(d)), ["not_a_test.py", "selftest.py", "test_bad.py", "test_good.py"])

    def test_entry_points_in_isolated_mode(self):
        skill = self.copy_skill()
        before = sorted(os.path.join(d, n) for d, _x, fs in os.walk(skill) for n in fs)
        fx = Fx(os.path.join(self.tmp, "case"))
        e = fx.e
        rc, text = self.run_script(skill, "verify.py", "all", "--evidence", e, "--sample", "0")
        self.assertIn("== summary", text)                 # reextract cannot open the stand-in image files
        self.assertEqual(rc, 2, text)
        fx.finalize()
        for sub in (["structure"], ["coverage"], ["sums", "--check"], ["image"]):
            rc, text = self.run_script(skill, "verify.py", *(sub + ["--evidence", e]))
            self.assertEqual(rc, 0, text)
        fx.finalize()
        rc, text = self.run_script(skill, "gate.py", "run", "--evidence", e)
        self.assertEqual(rc, 0, text)
        self.assertIn("result: no check failed", text)
        self.assertNotIn("PASSED", text)
        gid = [n[5:-5] for n in os.listdir(_layout.gate_dir(e)) if n.startswith("gate-")][0]
        self.assertIn("gate %s" % gid, text)
        rc, text = self.run_script(skill, "delete_image.py", "plan", "--evidence", e, "--gate-id", gid, "--file", fx.data)
        self.assertEqual(rc, 0, text)
        args = ["run", "--evidence", e, "--gate-id", gid, "--file", fx.data,
                "--confirm-text", "DELETE %s\n%s" % (gid, fx.data),
                "--ack-legal-hold", "nothing obliges us to keep it", "--ack-single-copy", "one copy is acceptable to me",
                "--ack-image-origin", "the hoster sent it with its manifest"]
        rc, text = self.run_script(skill, "delete_image.py", *args)
        self.assertEqual(rc, 0, text)
        self.assertIn("DRY RUN", text)
        self.assertTrue(os.path.exists(fx.data))
        rc, text = self.run_script(skill, "delete_image.py", *(args[:5] + ["--file", "data.vmdk"] + args[7:] + ["--execute"]))
        self.assertEqual(rc, 1, text)
        self.assertIn("not an absolute path", text)
        self.assertTrue(os.path.exists(fx.data))
        assert os.path.realpath(fx.data).startswith(_STATE["root"] + os.sep)
        rc, text = self.run_script(skill, "delete_image.py", *(args + ["--execute"]))
        self.assertEqual(rc, 0, text)
        self.assertFalse(os.path.exists(fx.data))
        self.assertTrue(os.path.exists(fx.web) and os.path.exists(fx.flat) and os.path.exists(fx.vmx))
        rc, text = self.run_script(skill, "review.py", "close", "--evidence", e)
        self.assertEqual(rc, 0, text)
        rc, text = self.run_script(skill, "crosscheck.py", "none", "--evidence", e, "--reason", "not installed here")
        self.assertEqual(rc, 0, text)
        rc, text = self.run_script(skill, "gate.py", "run", "--evidence", os.path.join(skill, "ev"))
        self.assertEqual(rc, 2, text)
        self.assertEqual(before, sorted(os.path.join(d, n) for d, _x, fs in os.walk(skill) for n in fs),
                         "running the scripts must not write into the skill directory")


if __name__ == "__main__":
    unittest.main()
