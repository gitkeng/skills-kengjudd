#!/usr/bin/env python3
"""Scripted deletion gate.

  gate.py run --evidence E

Re-derives every check from the files of the evidence set, prints the result
of each, says per image file whether it may be proposed for deletion and why
not, lists the acknowledgements only the user can give, and writes
E/07_gate/gate-<id>.json. Beyond that only the bookkeeping every entry script
does (logs/actions.tsv, new rows in 00_image/tool-versions.tsv; neither is a
gate input). It never opens an image (image files are only stat'ed).

The gate id is the first 12 hex digits of a SHA-256 over the hashes of the
inputs (manifest, image hashes, listings, dependencies, review, cross-check
and the other files the checks read). Any change to them gives another id.

Exit codes: 0 no check failed and at least one image file is deletable
(acknowledgements may still be needed), 1 not passed, 2 usage or I/O error.

Checks: 1 image-hashes, 2 volumes-and-listings, 3 checksums (and files without a
manifest row), 4 p0-p1-rows (and role lists that were not applied),
5 failures, 6 coverage, 7 structure, 8 dependencies, 9 review, 10 cross-check,
11 case (window, decision, mounts, source hashes), 12 re-extraction,
13 stages (identify, sweep and its uncollected hit files, link, live-checks, record).
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse      # noqa: E402
import glob          # noqa: E402
import hashlib       # noqa: E402
import json          # noqa: E402
import re            # noqa: E402

import _common       # noqa: E402
import _layout       # noqa: E402
import _match        # noqa: E402
import review        # noqa: E402
import verify        # noqa: E402

PASS, FAIL, BLOCKS = "pass", "fail", "blocks-files"
WAIVER, ACK = "needs-user-waiver", "needs-user-ack"
DECISION_FOR_DELETION = "extract-delete"
ENCRYPTED = _match.ENCRYPTED_FS
BASE_LISTS = {"ntfs": "windows", "ext2": "linux", "ext3": "linux", "ext4": "linux", "xfs": "linux"}
REVIEW_STATUSES = ("open", "fixed", "user-decision")

# Acknowledgements the gate can ask for: key -> delete_image.py flag.
ACK_FLAGS = {
    "no-crosscheck": "--ack-no-crosscheck",
    "failed-p1": "--ack-failed-p1",
    "review-findings": "--ack-review-findings",
    "exclusions": "--ack-exclusions",
    "unidentified-volumes": "--ack-unidentified-volumes",
    "window": "--ack-window",
    "hash-only": "--ack-hash-only",
    "mount-unknown": "--ack-mount-unknown",
    "image-origin": "--ack-image-origin",
    "sweep-hits": "--ack-sweep-hits",
    "replacement": "--ack-replacement",
    "mounts": "--ack-mounts",
    "no-sweep": "--ack-no-sweep",
    "shadow-copies": "--ack-shadow-copies",
    "unapplied-lists": "--ack-unapplied-lists",
}
EXT_FS = ("ext2", "ext3", "ext4", "xfs")          # Linux filesystems: mount points apply
ROOT_MARKERS = ("/etc/passwd", "/etc/fstab")
ROOT_SYSTEM_DIRS = ("/bin", "/sbin", "/usr")      # a root filesystem has one of these beside /etc
LATE_WINDOW_SECONDS = 24 * 3600                  # a window starting later than this before the last write
MIN_WINDOW_SECONDS = 24 * 3600
MIN_REEXTRACT_SAMPLE = 50
SWEEP_STAGE = "sweep"


def stage_records(evidence: str) -> dict:
    """The progress.json records of the stages check 13 looks at (status, artifacts)."""
    prog = _common.read_json(_common.progress_path(evidence), None)
    stages = prog.get("stages") if isinstance(prog, dict) else None
    res = {}
    for name in _layout.MANUAL_STAGES + (SWEEP_STAGE,):
        st = stages.get(name) if isinstance(stages, dict) else None
        if isinstance(st, dict):
            res[name] = {"status": st.get("status"), "note": st.get("note") or "",
                         "artifacts": [str(a) for a in st.get("artifacts") or []]}
    return res


def _sha(path: str) -> str:
    try:
        return _common.sha256_file(path)
    except OSError:
        return "missing"


def _rel(evidence: str, path: str) -> str:
    return os.path.relpath(path, evidence).replace(os.sep, "/")


def derived_lists(evidence: str) -> list:
    """Lists that own a row id found in MANIFEST, hash-only, FAILED, SKIPPED or DELETED:
    they were applied whatever progress.json says."""
    ids = set()
    for path in (_layout.manifest(evidence), _layout.hash_only(evidence), _layout.failed(evidence),
                 _layout.skipped(evidence), _layout.deleted(evidence)):
        for r in verify.read_rows(path):
            ids.update(x.strip() for x in (r.get("row") or "").split(","))
    names = []
    for n in _match.available_lists():
        try:
            if any(r["row"] in ids for r in _match.ArtifactList(n).rows):
                names.append(n)
        except (OSError, ValueError):
            continue
    return names


def applied_lists(evidence: str) -> list:
    """Artifact list names extract.py recorded in progress.json (stage extract -> artifacts)."""
    prog = _common.read_json(_common.progress_path(evidence), None)
    arts = []
    if isinstance(prog, dict):
        st = (prog.get("stages") or {}).get("extract") or {}
        arts = st.get("artifacts") or []
    names = []
    for a in arts if isinstance(arts, list) else []:
        n = str(a)
        for prefix in ("lists:", "list:"):
            if n.startswith(prefix):
                n = n[len(prefix):]
        n = os.path.basename(n)
        if n.endswith(".tsv"):
            n = n[:-4]
        if _match.list_exists(n) and n not in names:
            names.append(n)
    return names


def input_hashes(evidence: str, lists: list, recorded: list = ()) -> dict:
    e = evidence
    paths = [_layout.manifest(e), _layout.image_hashes(e), _layout.dependencies_json(e),
             _layout.review_json(e), _layout.crosscheck_json(e),
             _layout.case_json(e), _layout.volumes_json(e), _layout.disks_json(e),
             _layout.failed(e), _layout.hash_only(e), _layout.sums(e), _layout.restricted_sums(e),
             _layout.structure_tsv(e), _layout.reextract_tsv(e), _layout.reextract_json(e),
             _layout.coverage_tsv(e), _layout.exclusions_tsv(e),
             _layout.skipped(e), _layout.deleted(e),
             _layout.unapplied_lists_json(e), _layout.window_over_cap_tsv(e)]
    paths += sorted(glob.glob(os.path.join(glob.escape(_layout.listing_dir(e)), "*.listing.json")))
    paths += sorted(glob.glob(os.path.join(glob.escape(_layout.listing_dir(e)), "*.listing.tsv")))
    paths += review.sweep_files(e)                 # everything in 04_sweep/, the indicators file included
    res = dict((_rel(e, p), _sha(p)) for p in paths)
    for n in lists:
        res["list:" + n] = _sha(_layout.artifact_list(n))
    res["recorded-lists"] = ",".join(recorded)
    recs = stage_records(e)
    res["stages"] = json.dumps(recs, sort_keys=True)
    for name in _layout.MANUAL_STAGES:             # the content of the stage results, not only their names
        for rel in (recs.get(name) or {}).get("artifacts") or []:
            plain = not os.path.isabs(rel) and not any(x in ("", ".", "..") for x in rel.split("/"))
            res["stage-file:" + rel] = _sha(os.path.join(e, rel)) if plain else "not-a-plain-path"
    return res


def gate_id_of(inputs: dict) -> str:
    h = hashlib.sha256()
    for k in sorted(inputs):
        h.update(("%s\0%s\n" % (k, inputs[k])).encode("utf-8", "surrogateescape"))
    return h.hexdigest()[:12]


class Gate:
    def __init__(self, evidence: str, inputs: dict = None):
        self.e = evidence
        self.inputs = inputs or {}                 # hashes already taken for the gate id (reused, not re-read)
        self.checks = {}
        self.needs = {}
        self.file_blocks = {}
        self.disk_blocks = {}

    # ---------------------------------------------------------------- bookkeeping
    def check(self, n: int, name: str, status: str, detail, extra: dict = None) -> None:
        c = {"n": n, "name": name, "status": status, "detail": list(detail)}
        if extra:
            c.update(extra)
        self.checks[n] = c

    def need(self, kind: str, key: str, why: str) -> None:
        ident = "%s:%s" % (kind, key)
        item = self.needs.setdefault(ident, {"type": kind, "key": key, "why": []})
        item["flag"] = ("--waive-row %s=TEXT" % key) if kind == WAIVER else (ACK_FLAGS[key] + " TEXT")
        if why not in item["why"] and len(item["why"]) < 20:
            item["why"].append(why)

    def block_disk(self, n, why: str) -> None:
        lst = self.disk_blocks.setdefault(n, [])
        if why not in lst:
            lst.append(why)

    def block_file(self, path: str, why: str) -> None:
        lst = self.file_blocks.setdefault(path, [])
        if why not in lst:
            lst.append(why)

    # ---------------------------------------------------------------- load
    def load(self) -> None:
        e = self.e
        case = _common.read_json(_layout.case_json(e), None)
        if not isinstance(case, dict):
            _layout.die("cannot read %s" % _layout.case_json(e))
        self.case = case
        self.images = [f for f in case.get("image_files") or [] if isinstance(f, dict) and f.get("path")]
        self.deps = verify.dependency_entries(_common.read_json(_layout.dependencies_json(e), None))
        self.vols = verify.volumes_of(e)
        d = _common.read_json(_layout.disks_json(e), None)
        if isinstance(d, dict):
            d = d.get("disks")
        self.disks = {}
        for i, row in enumerate(d if isinstance(d, list) else [], 1):
            if isinstance(row, dict):
                self.disks[verify.to_int(row.get("index"), i)] = row
        self.manifest = verify.read_rows(_layout.manifest(e))
        self.man_idx, self.man_rows_by_vol = {}, {}
        for m in self.manifest:
            self.man_idx.setdefault((m.get("volume"), m.get("id"), m.get("stream") or ""), []).append(m)
            for rid in (m.get("row") or "").split(","):
                self.man_rows_by_vol.setdefault((m.get("volume"), rid.strip()), []).append(m)
        self.man_idx_by_src = {}
        for m in self.manifest:
            if m.get("state") in ("", "live", None) and not m.get("stream"):
                self.man_idx_by_src.setdefault((m.get("volume"), m.get("src_path")), []).append(m)
        self.hash_idx = dict(((r.get("volume"), r.get("id")), r) for r in verify.read_rows(_layout.hash_only(e)))
        self.failed = verify.read_rows(_layout.failed(e))
        self.deleted_log = set(r.get("path") for r in verify.read_rows(_layout.deletion_log(e)))
        self.window = _match.window_of(case)
        self.recorded_lists = applied_lists(e)
        self.lists = self.recorded_lists + [n for n in derived_lists(e) if n not in self.recorded_lists]

    def is_deleted(self, path: str) -> bool:
        return bool((self.deps.get(path) or {}).get("deleted_at"))

    def disk_complete(self, n) -> bool:
        row = self.disks.get(n)
        if not row:
            return False
        integ = row.get("integrity") if isinstance(row.get("integrity"), dict) else row
        return integ.get("complete") is True

    def raw_collected(self, vol: dict) -> bool:
        """The whole volume is in the evidence set as one raw object."""
        size = verify.to_int(vol.get("size"))
        if not size:
            return False
        for m in self.manifest:
            if m.get("volume") != vol["id"]:
                continue
            if m.get("class") != "raw" and not (m.get("dest") or "").startswith("02_extract/raw/"):
                continue
            if any(n.startswith(("tail:", "capped:", "gap:", "carve:")) for n in verify.notes_of(m)):
                continue
            gz = verify.note_value(m, "gzip:")
            n = verify.to_int(gz.split(":")[1]) if gz and ":" in gz else verify.to_int(m.get("bytes_written"))
            if n == size:
                return True
        return False

    # ---------------------------------------------------------------- 1 image hashes
    def check_image_hashes(self) -> None:
        e, problems = self.e, []
        if not self.images:
            problems.append("case.json records no image files")
        state = verify.image_hash_state(e)
        try:
            man_mtime = os.stat(_layout.manifest(e)).st_mtime
        except OSError:
            man_mtime = None
            problems.append("MANIFEST.tsv is missing")
        for f in self.images:
            path = f["path"]
            if self.is_deleted(path):
                if os.path.lexists(path):
                    problems.append("%s: marked deleted in dependencies.json but the file exists" % path)
                elif path not in self.deleted_log:
                    problems.append("%s: marked deleted in dependencies.json but deletion-log.tsv has no row for it" % path)
                continue
            st = state.get(path)
            if st is None or st["intake"] is None:
                problems.append("%s: no intake hash in image-hashes.tsv" % path)
                continue
            intake = st["intake"]
            if st["conflict"]:
                problems.append("%s: image-hashes.tsv holds conflicting intake rows" % path)
            if not verify.HEX64.match(intake.get("sha256") or ""):
                problems.append("%s: intake row has no valid sha256" % path)
            rc = st["recheck"]
            if rc is None:
                problems.append("%s: no recheck row; run `verify.py image --rehash` after the last extraction" % path)
                continue
            diff = [k for k in ("sha256", "size", "mtime_ns") if rc.get(k) != intake.get(k)]
            if diff:
                problems.append("%s: newest recheck differs from intake in %s" % (path, ", ".join(diff)))
            t = _match.parse_time(rc.get("hashed_at"))
            if t is None or man_mtime is None or t <= man_mtime:
                problems.append("%s: newest recheck (%s) is not newer than MANIFEST.tsv (modified %s); "
                                "re-run `verify.py image --rehash`" % (
                                    path, rc.get("hashed_at") or "no time",
                                    _common.utc_iso(man_mtime) if man_mtime is not None else "?"))
            try:
                s = os.lstat(path)
                if str(s.st_size) != rc.get("size") or str(s.st_mtime_ns) != rc.get("mtime_ns"):
                    problems.append("%s: size or mtime changed after the newest recheck" % path)
            except OSError:
                problems.append("%s: image file is missing but not recorded as deleted by delete_image.py" % path)
        self.check(1, "image-hashes", FAIL if problems else PASS, problems)

    # ---------------------------------------------------------------- 2 volumes and listings
    def check_volumes(self) -> None:
        e, notes, problems = self.e, [], []
        n_disks = len(self.case.get("disks") or [])
        for n in range(1, n_disks + 1):
            if n not in self.disks:
                self.block_disk(n, "disk %d has no integrity record in disks.json" % n)
        if not self.vols:
            problems.append("volumes.json is missing or lists no volume; run probe.py")
        self.listed = []
        groups = {}
        for v in self.vols:
            vid, kind, fstype = v["id"], v.get("kind") or "", v.get("fstype") or ""
            backing = v.get("backing") or []
            idx = sorted(set(b.get("disk_index") for b in backing if isinstance(b, dict) and b.get("disk_index")))
            v["_disks"] = idx
            why = []
            if any(not (isinstance(b, dict) and b.get("disk_index")) for b in backing):
                why.append("volume %s uses a physical volume or disk that is not part of this evidence set" % vid)
            if kind == "lvm-pv":
                meta = v.get("meta") or {}
                if meta.get("vg_uuid"):
                    groups.setdefault(meta["vg_uuid"], []).append((idx, meta.get("vg_seqno")))
            elif kind == "gap" or fstype == "swap":
                pass                                   # collected by raw rows (check 4)
            elif fstype in ENCRYPTED:
                why.append("volume %s is encrypted (%s)" % (vid, fstype))
            elif not v.get("supported"):
                if self.raw_collected(v):
                    notes.append("volume %s (%s) is not readable as a filesystem but is collected raw in full" % (vid, fstype))
                    if fstype in ("", "unknown"):
                        self.need(ACK, "unidentified-volumes",
                                  "volume %s (%s bytes) has no recognised content; it is kept only as a raw copy "
                                  "that nobody has read" % (vid, v.get("size")))
                elif _match.has_found_children(v, self.vols):
                    notes.append("disk volume %s has no partition table; the filesystems found on it and the "
                                 "gaps between them are separate volumes, checked on their own" % vid)
                else:
                    why.append("volume %s is unsupported (%s) and is not collected raw in full" % (vid, fstype or "unknown"))
            else:
                doc = _common.read_json(_layout.listing_json(e, vid), None)
                tsv = _layout.listing_tsv(e, vid)
                if not isinstance(doc, dict) or not os.path.isfile(tsv):
                    why.append("volume %s has no listing; run listing.py" % vid)
                else:
                    self.listed.append(v)
                    v["_listing"] = doc
                    if doc.get("complete") is not True:
                        why.append("listing of volume %s is not complete" % vid)
                    if doc.get("unreadable_ranges"):
                        why.append("listing of volume %s has unreadable ranges" % vid)
                    problems.extend(self.listing_hash_problems(vid, tsv, doc))
            if len(idx) > 1:
                for n in idx:
                    if not self.disk_complete(n) and not self._incomplete_cleared(n):
                        why.append("volume %s spans disks %s and disk %d is not complete" % (
                            vid, ",".join(str(i) for i in idx), n))
            for n in idx:
                for w in why:
                    self.block_disk(n, w)
            if why and not idx:
                problems.extend(why)
        accounted = set(n for v in self.vols for n in v.get("_disks", []))
        for n in range(1, n_disks + 1):
            if n not in accounted:
                self.block_disk(n, "no volume in volumes.json is on disk %d, so nothing shows its content was examined" % n)
        for vg, members in groups.items():
            if len(set(str(s) for _i, s in members)) > 1:
                for idx, _s in members:
                    for n in idx:
                        self.block_disk(n, "LVM volume group %s: the disks carry different metadata sequence "
                                           "numbers (not one snapshot)" % vg)
        known = set(os.path.basename(_layout.listing_json(e, v["id"])) for v in self.vols)
        for p in glob.glob(os.path.join(glob.escape(_layout.listing_dir(e)), "*.listing.json")):
            if os.path.basename(p) not in known:
                notes.append("listing %s belongs to no volume in volumes.json" % os.path.basename(p))
        self._volume_notes = notes
        self._volume_problems = problems

    def listing_hash_problems(self, vid: str, tsv: str, doc: dict) -> list:
        """listing.py stores the SHA-256 and length of the listing it wrote; a listing edited
        afterwards (rows removed, count lowered to match) no longer carries them."""
        want = str(doc.get("tsv_sha256") or "")
        if not verify.HEX64.match(want):
            return ["listing of volume %s: its summary records no tsv_sha256, so nothing shows the listing is "
                    "the one listing.py wrote; run listing.py again" % vid]
        got = self.inputs.get(_rel(self.e, tsv)) or _sha(tsv)
        if got != want:
            return ["listing of volume %s was changed after listing.py wrote it (its SHA-256 is not the "
                    "tsv_sha256 in its summary); run listing.py again and repeat the steps after it" % vid]
        size = verify.to_int(doc.get("tsv_bytes"))
        try:
            if size is not None and os.path.getsize(tsv) != size:
                return ["listing of volume %s: length differs from tsv_bytes in its summary" % vid]
        except OSError:
            pass
        return []

    def _incomplete_cleared(self, n) -> bool:
        files = [f["path"] for f in self.images if f.get("disk_index") == n and f.get("role") != "companion"]
        return bool(files) and all(((self.deps.get(p) or {}).get("cleared_by") or {}).get("incomplete") for p in files)

    def finish_listing_counts(self, counts: dict) -> None:
        for v in self.listed:
            doc = v["_listing"]
            total = verify.to_int(doc.get("entries_total"))
            if total is not None and total != counts.get(v["id"]):
                for n in v["_disks"]:
                    self.block_disk(n, "listing of volume %s has %s rows but its summary says %d" % (
                        v["id"], counts.get(v["id"]), total))
        blocked = sorted(n for n in self.disk_blocks if self.disk_blocks[n])
        detail = list(self._volume_problems)
        for n in blocked:
            detail.extend("disk %s: %s" % (n, w) for w in self.disk_blocks[n])
        status = FAIL if self._volume_problems else (BLOCKS if blocked else PASS)
        if any(k.startswith(ACK + ":unidentified") for k in self.needs) and status == PASS:
            status = ACK
        self.check(2, "volumes-and-listings", status, detail + self._volume_notes,
                   {"listed_volumes": [v["id"] for v in self.listed]})

    # ---------------------------------------------------------------- 8 dependencies
    def check_dependencies(self) -> None:
        notes = []
        raw_ok = [v["id"] for v in self.vols if not v.get("supported") and self.raw_collected(v)]
        present = set(f["path"] for f in self.images)
        for f in self.images:
            path, n = f["path"], f.get("disk_index")
            if self.is_deleted(path):
                continue
            entry = self.deps.get(path)
            if entry is None:
                self.block_file(path, "no record in dependencies.json; run probe.py")
                continue
            flags = entry.get("flags")
            if not isinstance(flags, dict):
                self.block_file(path, "dependencies.json record has no flags")
                continue
            companion = f.get("role") == "companion"
            if not companion and not self.disk_complete(n):
                if (entry.get("cleared_by") or {}).get("incomplete"):
                    notes.append("%s: disk is incomplete; cleared by a replacement evidence set (checked again below)" % path)
                else:
                    self.block_file(path, "disk %s is not complete (disks.json)" % n)
            for flag, cb in sorted((entry.get("cleared_by") or {}).items()):
                if isinstance(cb, dict) and not flags.get(flag):
                    self.check_replacement(path, n, flag, cb)
            for flag in sorted(flags):
                if not flags[flag]:
                    continue
                if flag == "spans_other_disks":
                    for sib in entry.get("siblings") or []:
                        if sib not in present:
                            self.block_file(path, "flag spans_other_disks: sibling %s is not part of this evidence set" % sib)
                    sib_disks = set(x.get("disk_index") for x in self.images if x["path"] in (entry.get("siblings") or []))
                    for sn in sorted(d for d in sib_disks if d):
                        if not self.disk_complete(sn) and not self._incomplete_cleared(sn):
                            self.block_file(path, "flag spans_other_disks: sibling disk %s is not complete" % sn)
                    if not entry.get("siblings") and not any(len(v.get("_disks", [])) > 1 and n in v["_disks"]
                                                             for v in self.vols):
                        self.block_file(path, "flag spans_other_disks is set but the other disks are not identified")
                elif flag == "unsupported_fs":
                    reasons = (entry.get("reasons") or {}).get("unsupported_fs") or []
                    unresolved = [r for r in reasons if not any(str(r).startswith(vid + ": ") for vid in raw_ok)]
                    if not reasons or unresolved:
                        self.block_file(path, "flag unsupported_fs: the disk holds a volume the skill cannot read "
                                              "that is not collected raw in full")
                    else:
                        notes.append("%s: flag unsupported_fs; every such volume is collected raw in full" % path)
                else:
                    self.block_file(path, "flag %s is set in dependencies.json" % flag)
        self._dep_notes = notes

    def check_replacement(self, path: str, n, flag: str, cb: dict) -> None:
        """A flag cleared against a replacement evidence set holds only while that set still
        qualifies; it is looked at again here, and the user is always asked about it."""
        import probe                               # reads disks.json / volumes.json of both sets; opens no image
        other = str(cb.get("evidence") or "")
        matched, probs = [], []
        if not other:
            probs.append("the record names no replacement evidence set")
        else:
            try:
                probs = probe.replacement_problems(self.e, other, path, matched)
            except Exception as x:                 # an unreadable replacement set is a result, not a crash
                probs = ["it cannot be read (%s)" % type(x).__name__]
            if not probs and cb.get("image_hashes_sha256") != _sha(_layout.image_hashes(other)):
                probs.append("its image-hashes.tsv is not the one recorded when the flag was cleared")
        if probs:
            self.block_file(path, "flag %s was cleared against the replacement evidence set %s, which no longer "
                                  "qualifies: %s" % (flag, other or "(none)", "; ".join(probs[:4])))
            return
        theirs = _common.read_json(_layout.case_json(other), None) or {}
        sources = sorted(set(str(c.get("source") or "").strip() or "nobody recorded"
                             for c in theirs.get("expected_sha256") or [] if isinstance(c, dict)))
        self.need(ACK, "replacement",
                  "%s (disk %s): flag %s was cleared because evidence set %s is taken to hold the same disk in "
                  "full: matched by %s; the hash checked for that set is recorded as supplied by: %s. If that "
                  "set is not a full, genuine copy, deleting this file loses the disk"
                  % (path, n, flag, other,
                     "; ".join("disk %s, %s bytes, %s" % (m.get("disk"), m.get("size"), ", ".join(m.get("identities") or []))
                               for m in matched) or "nothing recorded",
                     "; ".join(sources) or "nobody recorded"))

    # ---------------------------------------------------------------- 3 checksums
    def check_sums(self) -> None:
        e = self.e
        problems = ["%s: %s" % (k, p) for k, p in verify.check_sums(e)]
        if not self.manifest:
            problems.append("MANIFEST.tsv is missing or empty")
        maps = {}
        for sums_path, base, _rels in verify.sums_plan(e):
            try:
                maps[base] = verify.parse_sums(sums_path)
            except (OSError, ValueError):
                maps[base] = {}
        rdir = _layout.class_dir(e, "restricted")
        rprefix = _rel(e, rdir) + "/"
        seen = set()
        for m in self.manifest:
            dest = m.get("dest") or ""
            if dest in seen:
                problems.append("manifest: destination used twice: %s" % dest)
            seen.add(dest)
            if dest.startswith(rprefix):
                got = maps.get(rdir, {}).get(dest[len(rprefix):])
            else:
                got = maps.get(e, {}).get(dest)
            if got is None:
                problems.append("manifest: %s is not in SHA256SUMS" % dest)
            elif got != m.get("sha256"):
                problems.append("manifest: sha256 of %s differs from SHA256SUMS" % dest)
        self.check(3, "checksums", FAIL if problems else PASS, problems)

    # ---------------------------------------------------------------- 4 rows, 6 coverage (one listing pass)
    def _manifest_ok(self, mrows, lsize) -> bool:
        for m in mrows or ():
            if m.get("state") not in ("", "live", None):
                continue
            if not verify.size_explained(m):
                continue
            a, b = verify.to_int(m.get("size_listing")), verify.to_int(lsize)
            wof = any(n == "wof" or n.startswith("wof:") for n in verify.notes_of(m))
            if a is not None and b is not None and a != b and not wof:
                continue
            return True
        return False

    def check_rows_and_coverage(self) -> None:
        e = self.e
        problems = []
        lists = []
        if not self.recorded_lists:
            problems.append("progress.json has no record of the artifact lists extract.py applied "
                            "(stage extract -> artifacts, e.g. \"list:windows\"); row status cannot be vouched for")
        if self.lists:
            try:
                lists = _match.load_lists(self.lists)
            except (OSError, ValueError) as x:
                problems.append("cannot load the artifact lists: %s" % x)
        for v in self.listed:
            base = BASE_LISTS.get(v.get("fstype") or "")
            if base and base not in self.lists:
                problems.append("volume %s is %s but the `%s` list was not applied" % (v["id"], v.get("fstype"), base))
        matcher = _match.Matcher(lists, ("P0", "P1"))
        keys = verify.collected_keys(e)
        mkeys = verify.manifest_keys(e)
        excl = verify.load_exclusions(e, self.vols)
        stats = {}
        counts, cov_stats, uncovered = {}, {}, []
        facts_by_vol = {}
        # [any timestamp seen, any timestamp at or before the window's end]
        seen = self.times_seen = [False, self.window is None]
        w_end = self.window[1] if self.window is not None else 0
        time_columns = tuple(_match.WINDOW_COLUMNS) + tuple(_match.ATIME_COLUMNS)

        def stat(r, vid):
            return stats.setdefault((r["list"], r["row"], vid), {
                "row": r["row"], "list": r["list"], "priority": r["priority"], "kind": r["kind"],
                "volume": vid, "live_matches": 0, "missing": 0, "examples": []})

        for v in self.listed:
            vid = v["id"]
            mount = _layout.mount_of(self.case, vid)
            facts = facts_by_vol.setdefault(vid, {})

            ntfs = _match.is_ntfs(v)

            def on_row(row, vid=vid, mount=mount, facts=facts, ntfs=ntfs):
                _match.listing_facts(row, facts)
                if not seen[1]:
                    for c in time_columns:
                        t = _match.parse_time(row.get(c) or "")
                        if t is not None and t > 0:
                            seen[0] = True
                            if t <= w_end:
                                seen[1] = True
                                break
                if not ntfs and row.get("state") == "live":
                    if row.get("path") in ROOT_MARKERS:
                        facts["root-etc"] = True
                    elif row.get("path") in ROOT_SYSTEM_DIRS:
                        facts["root-system-dir"] = True
                for r, name, sname in matcher.match(row, mount, ntfs):
                    st = stat(r, vid)
                    st["live_matches"] += 1
                    rid = row.get("id")
                    if r["kind"] == "stream":
                        size = dict(_match.parse_streams(row.get("streams") or "")).get(sname)
                        ok = self._manifest_ok(self.man_idx.get((vid, rid, sname)), size)
                    else:
                        ok = self._manifest_ok(self.man_idx.get((vid, rid, "")), row.get("size"))
                        if not ok and r["kind"] == "hash":
                            h = self.hash_idx.get((vid, rid))
                            ok = h is not None and verify.HEX64.match(h.get("sha256") or "") is not None \
                                and verify.to_int(h.get("size")) == verify.to_int(row.get("size"))
                    if not ok:
                        st["missing"] += 1
                        if len(st["examples"]) < 5:
                            st["examples"].append(name + (":" + sname if sname else ""))

            try:
                unc, cs = verify.coverage_scan(e, v, self.window, keys, excl, on_row, mkeys)
            except OSError as x:
                problems.append("cannot read the listing of %s (%s)" % (vid, type(x).__name__))
                continue
            counts[vid] = cs["entries"]
            cov_stats[vid] = cs
            uncovered.extend(unc)
        self.finish_listing_counts(counts)
        self.facts_by_vol = facts_by_vol
        self.cov_stats = cov_stats

        failed_rows = set((r.get("volume"), rid.strip()) for r in self.failed for rid in (r.get("row") or "").split(","))
        n_disks = len(self.case.get("disks") or [])
        for al, r in _match.raw_rows(lists, ("P0", "P1")):
            if r["pattern"] == "boot":
                # besides each volume's boot region (below): the first 1 MiB of every disk
                for did in _match.disk_boot_ids(n_disks):
                    st = stat(r, did)
                    st["live_matches"] += 1
                    if not self.man_rows_by_vol.get((did, r["row"])):
                        st["missing"] += 1
                        st["examples"].append("first 1 MiB of disk %s" % did[1:])
            for v in self.vols:
                vid = v["id"]
                exp = _match.raw_expected(r["pattern"], v, facts_by_vol.get(vid, {}))
                have = bool(self.man_rows_by_vol.get((vid, r["row"])))
                if exp is False and not have:
                    continue
                if exp is None and not have and (vid, r["row"]) not in failed_rows:
                    continue
                st = stat(r, vid)
                st["live_matches"] += 1
                if not have:
                    st["missing"] += 1
                    st["examples"].append("raw object %s of volume %s" % (r["pattern"], vid))

        unapplied = self.unapplied_lists(problems)
        rows = []
        for key in sorted(stats):
            st = stats[key]
            st["status"] = "failed" if st["missing"] else "extracted"
            rows.append(st)
        detail = list(problems)
        if unapplied:
            detail.append(unapplied)
        for st in rows:
            if st["status"] != "failed":
                continue
            text = "%s %s on %s: %d of %d live match(es) not collected, e.g. %s" % (
                st["priority"], st["row"], st["volume"], st["missing"], st["live_matches"],
                "; ".join(st["examples"][:3]))
            detail.append(text)
            if st["priority"] == "P0":
                self.need(WAIVER, st["row"], text)
            else:
                self.need(ACK, "failed-p1", text)
        n_fail0 = sum(1 for s in rows if s["status"] == "failed" and s["priority"] == "P0")
        n_fail1 = sum(1 for s in rows if s["status"] == "failed" and s["priority"] == "P1")
        n_ok0 = sum(1 for s in rows if s["status"] == "extracted" and s["priority"] == "P0")
        if n_fail0 and n_fail0 >= n_ok0:
            # Waivers are for exceptions. When as many P0 rows are missing as were collected,
            # extraction did not run with P0 (or failed wholesale) and no waiver makes up for it.
            problems.append("%d P0 row(s) with live matches were not collected against %d that were: P0 "
                            "extraction did not run or failed wholesale; run `extract.py run` with the lists "
                            "and P0 included" % (n_fail0, n_ok0))
            detail.insert(0, problems[-1])
        total_rows = sum(1 for al in lists for r in al.rows if r["priority"] in ("P0", "P1")) * max(1, len(self.listed))
        status = FAIL if problems else (WAIVER if n_fail0 else (ACK if n_fail1 or unapplied else PASS))
        self.check(4, "p0-p1-rows", status, detail, {
            "lists": list(self.lists), "rows": rows,
            "summary": {"extracted": sum(1 for s in rows if s["status"] == "extracted"),
                        "failed_p0": n_fail0, "failed_p1": n_fail1,
                        "absent": max(0, total_rows - len(rows))}})

        # 6 coverage
        cdetail = []
        if self.window is None:
            cdetail.append("case.json has no usable incident window, so coverage cannot be derived")
        if uncovered:
            cdetail.append("%d live file(s) changed in the incident window are not collected, hashed or excluded, e.g. %s"
                           % (len(uncovered), "; ".join("%s %s" % (u["volume"], u["path"]) for u in uncovered[:5])))
        ctsv = _layout.coverage_tsv(e)
        if not os.path.isfile(ctsv):
            cdetail.append("03_verify/coverage.tsv is missing; run `verify.py coverage`")
        else:
            n = len(verify.read_rows(ctsv))
            if n:
                cdetail.append("03_verify/coverage.tsv lists %d file(s)" % n)
        used = [x for lst in excl.values() for _rx, x in lst if x["files"]]
        status = FAIL if cdetail else PASS
        ho_files = sum(cs.get("hash_only", 0) for cs in cov_stats.values())
        ho_bytes = sum(cs.get("hash_only_bytes", 0) for cs in cov_stats.values())
        if ho_files:
            text = ("%d file(s), %d bytes, changed in the incident window were hashed, not copied (over the "
                    "size cap, or matched by a hash-only row): their content is not in the evidence set"
                    % (ho_files, ho_bytes))
            self.need(ACK, "hash-only", text)
            cdetail.append(text)
            if status == PASS:
                status = ACK
        over = verify.read_rows(_layout.window_over_cap_tsv(e))
        if over:
            # a statement, not a further question: these files are among the hashed-only ones above
            cdetail.append("note: 02_extract/window-over-cap.tsv lists %d file(s), %d bytes, changed in the "
                           "window and above the size cap of the last extract run (hashed, not copied)"
                           % (len(over), sum(verify.to_int(r.get("size"), 0) for r in over)))
        for vid in sorted(facts_by_vol):
            if facts_by_vol[vid].get("vss-store"):
                text = ("volume %s holds Volume Shadow Copy store files: earlier versions of files live in "
                        "them and this skill cannot read them; they are lost with the image unless the store "
                        "files were collected and another tool reads them" % vid)
                self.need(ACK, "shadow-copies", text)
                cdetail.append(text)
                if status == PASS:
                    status = ACK
        for x in used:
            text = "exclusion %s %s (decided by %s) leaves out %d file(s) changed in the window" % (
                x.get("volume"), x.get("path"), x.get("decided_by"), x["files"])
            self.need(ACK, "exclusions", text)
            cdetail.append(text)
        if used and status == PASS:
            status = ACK
        self.check(6, "coverage", status, cdetail, {"per_volume": cov_stats,
                                                    "hash_only_in_window": {"files": ho_files, "bytes": ho_bytes}})

    def unapplied_lists(self, problems: list) -> str:
        """extract.py counts, for every shipped role list no run applied, the live entries its P0
        rows would match (02_extract/unapplied-lists.json). A role that was never identified
        leaves its files behind without any row failing, so matches are put to the user.
        -> the statement asked ('' when there is none); failures go to `problems`."""
        path = _layout.unapplied_lists_json(self.e)
        rel = _rel(self.e, path)
        if not os.path.isfile(path):
            if self.recorded_lists:
                problems.append("%s is missing although artifact lists were applied: nothing shows whether a "
                                "role list that was not applied would have matched; run `extract.py run` with "
                                "the lists again (it rewrites the report), then verify again" % rel)
            return ""
        try:
            doc = _common.read_json(path, None)
        except (OSError, ValueError):
            doc = None
        if not isinstance(doc, dict) or any(
                not isinstance(d, dict) or verify.to_int(d.get("matches")) is None for d in doc.values()):
            problems.append("%s cannot be read as the report extract.py writes; run `extract.py run` with the "
                            "lists again" % rel)
            return ""
        todo = sorted((name, verify.to_int(d.get("matches"))) for name, d in doc.items()
                      if verify.to_int(d.get("matches")) > 0 and name not in self.lists)
        if not todo:
            return ""
        text = ("%d role list(s) were not applied although their P0 rows match live entries of this image "
                "(%s): %s. Apply each list that fits a role of this machine with `extract.py run --lists ...` "
                "and verify again, or the user accepts that what those lists name is lost with the image"
                % (len(todo), rel, "; ".join("%s %d match(es)" % t for t in todo)))
        self.need(ACK, "unapplied-lists", text)
        return text

    # ---------------------------------------------------------------- 5 FAILED.tsv
    def check_failed(self) -> None:
        e, detail, status = self.e, [], PASS
        if not os.path.isfile(_layout.failed(e)):
            self.check(5, "failures", FAIL, ["FAILED.tsv is missing, so it cannot be said that nothing failed"])
            return
        for r in self.failed:
            if r.get("state") not in ("", "live", None):
                continue
            text = "FAILED.tsv: %s %s %s (%s): %s" % (r.get("priority") or "-", r.get("row") or "-",
                                                     r.get("volume"), r.get("src_path"), r.get("reason") or "no reason")
            detail.append(text)
            if r.get("priority") == "P0":
                self.need(WAIVER, (r.get("row") or "").split(",")[0].strip() or "unnamed-row", text)
                status = WAIVER
            else:
                self.need(ACK, "failed-p1", text)
                if status == PASS:
                    status = ACK
        self.check(5, "failures", status, detail)

    # ---------------------------------------------------------------- 7 structure
    def check_structure(self) -> None:
        e, detail = self.e, []
        fresh = verify.structure_results(e, self.manifest)     # the same code `verify.py structure` runs
        bad = 0
        counts = {"ok": 0, "bad": 0, "skipped": 0, "unverified": 0}
        for o in fresh:
            counts[o["result"]] = counts.get(o["result"], 0) + 1
            if o["result"] == "bad":
                bad += 1
                if len(detail) < 30:
                    detail.append("%s %s: %s" % (o["kind"], o["dest"], o["detail"]))
        if bad > 30:
            detail.append("... %d bad in total" % bad)
        stsv = _layout.structure_tsv(e)
        if not os.path.isfile(stsv):
            detail.append("03_verify/structure.tsv is missing; run `verify.py structure`")
        else:
            srows = verify.read_rows(stsv)
            n = sum(1 for r in srows if r.get("result") == "bad")
            if n:
                detail.append("03_verify/structure.tsv has %d `bad` result(s)" % n)
            missing = set(m.get("dest") for m in self.manifest) - set(r.get("dest") for r in srows)
            if missing:
                detail.append("03_verify/structure.tsv is older than the manifest (%d destination(s) not checked)" % len(missing))
            told = dict((r.get("dest"), r.get("result")) for r in srows)
            differ = [o["dest"] for o in fresh if o["dest"] in told and told[o["dest"]] != o["result"]]
            if differ:
                detail.append("03_verify/structure.tsv does not say what a fresh check says for %d destination(s), "
                              "e.g. %s; run `verify.py structure` again" % (len(differ), differ[0]))
        notes = []
        if counts["unverified"]:
            notes.append("%d file(s) were read back from deleted records and are unverified (result `unverified`, "
                         "never `ok`): their clusters or blocks may have been reused since" % counts["unverified"])
        self.check(7, "structure", FAIL if detail else PASS, detail + notes,
                   {"counts": counts, "unverified": counts["unverified"]})

    # ---------------------------------------------------------------- 9 review
    def check_review(self) -> None:
        e, detail, status = self.e, [], PASS
        rv = _common.read_json(_layout.review_json(e), None)
        if not isinstance(rv, dict):
            self.check(9, "review", FAIL, ["06_review/review.json is missing; an independent review is required "
                                          "(review.py start / finding / close)"])
            return
        if not str(rv.get("reviewer") or "").strip():
            detail.append("review has no reviewer")
        cur = review.current_hashes(e, self.inputs)
        for key in sorted(cur):
            if rv.get(key) != cur[key]:
                detail.append("review is void: %s changed after `review.py start`%s; start the review again and "
                              "have the changed points re-checked" % (
                                  review.BOUND[key], " (re-hash first, then start the review)"
                                  if key == "image_hashes_sha256" else ""))
        findings = rv.get("findings") if isinstance(rv.get("findings"), list) else []
        for f in findings:
            st = f.get("status") if isinstance(f, dict) else None
            if st not in REVIEW_STATUSES:
                detail.append("finding %s has an unknown status" % (f.get("id") if isinstance(f, dict) else "?"))
            elif st == "open":
                detail.append("finding %s (%s) is open" % (f.get("id"), f.get("severity")))
        if rv.get("status") != "closed" or not rv.get("closed_at"):
            detail.append("review is not closed (`review.py close`)")
        if detail:
            status = FAIL
        else:
            for f in findings:
                if f.get("status") == "user-decision":
                    self.need(ACK, "review-findings", "review finding %s (%s) is left to the user's decision" % (
                        f.get("id"), f.get("severity")))
                    detail.append("finding %s (%s): user-decision" % (f.get("id"), f.get("severity")))
                    status = ACK
        self.check(9, "review", status, detail, {"reviewer": rv.get("reviewer"), "findings": len(findings)})

    # ---------------------------------------------------------------- 10 cross-check
    def check_crosscheck(self) -> None:
        cc = _common.read_json(_layout.crosscheck_json(self.e), None)
        if not isinstance(cc, dict):
            self.check(10, "cross-check", FAIL, ["03_verify/crosscheck.json is missing; run `crosscheck.py run`, "
                                                "or record `crosscheck.py none --reason ...` if no independent tool is available"])
            return
        if cc.get("status") == "none":
            why = "no cross-check with an independent tool was done (%s)" % (cc.get("reason") or "no reason recorded")
            self.need(ACK, "no-crosscheck", why)
            self.check(10, "cross-check", ACK, [why])
            return
        detail = []
        if cc.get("status") != "done":
            detail.append("crosscheck.json has status %r" % cc.get("status"))
        per = cc.get("per_volume") if isinstance(cc.get("per_volume"), list) else []
        compared = sum(verify.to_int(p.get("files_compared"), 0) for p in per if isinstance(p, dict))
        mism = sum(verify.to_int(p.get("mismatches"), 0) for p in per if isinstance(p, dict))
        if compared <= 0:
            detail.append("cross-check compared no file")
        if mism:
            detail.append("cross-check found %d mismatch(es)" % mism)
        if cc.get("manifest_sha256") and cc.get("manifest_sha256") != _sha(_layout.manifest(self.e)):
            detail.append("cross-check was run against an older MANIFEST.tsv; run it again")
        status = FAIL if detail else PASS
        eligible = sum(1 for m in self.manifest if not verify.reextract_skip_reason(m))
        if not detail and compared < min(MIN_REEXTRACT_SAMPLE, eligible):
            why = ("the cross-check with an independent tool compared only %d file(s), fewer than %d: it shows "
                   "little about the extraction" % (compared, min(MIN_REEXTRACT_SAMPLE, eligible)))
            self.need(ACK, "no-crosscheck", why)
            detail.append(why)
            status = ACK
        self.check(10, "cross-check", status, detail, {"tool": cc.get("tool"), "files_compared": compared})

    # ---------------------------------------------------------------- 11 case
    def check_case(self) -> None:
        detail = []
        if self.window is None:
            detail.append("case.json has no usable incident window (start and end, start not after end)")
        decision = self.case.get("decision") or ""
        if decision != DECISION_FOR_DELETION:
            detail.append("the recorded decision is %r; deletion needs the user's decision `%s` recorded with "
                          "`intake.py set --decision`" % (decision, DECISION_FOR_DELETION))
        ack = []
        if self.window is not None:
            start, end = self.window
            if end - start < MIN_WINDOW_SECONDS:
                ack.append(("window", "the incident window is %d second(s) long (%s .. %s): coverage only looks at "
                            "files changed inside it" % (end - start, _common.utc_iso(start), _common.utc_iso(end))))
            latest, which = None, ""
            for v in self.vols:
                t = _match.parse_time(str(v.get("as_of") or ""))
                if t is not None and (latest is None or t > latest):
                    latest, which = t, v["id"]
            if latest is not None and start > latest:
                detail.append("the incident window starts %s, after the last write to any volume (%s, volume %s): "
                              "the window does not overlap this image at all, so coverage has nothing to look at. "
                              "Correct it with `intake.py set --incident-start/--incident-end`, then run "
                              "`verify.py coverage` again" % (
                                  _common.utc_iso(start), _common.utc_iso(latest), which))
            elif self.listed and getattr(self, "times_seen", [False, True]) == [True, False]:
                detail.append("the incident window ends %s, before the earliest timestamp on any listed volume: "
                              "the window does not overlap this image at all, so coverage has nothing to look at. "
                              "Correct it with `intake.py set --incident-start/--incident-end`, then run "
                              "`verify.py coverage` again" % _common.utc_iso(end))
            else:
                if latest is not None and end < latest:
                    ack.append(("window", "the incident window ends %s but volume %s was written until %s: what "
                                "changed after the window's end is not covered" % (
                                    _common.utc_iso(end), which, _common.utc_iso(latest))))
                if latest is not None and start > latest - LATE_WINDOW_SECONDS:
                    ack.append(("window", "the incident window starts %s, less than 24 hours before the last write "
                                "to the image (%s, volume %s): it covers only the image's last moments" % (
                                    _common.utc_iso(start), _common.utc_iso(latest), which)))
                stats = getattr(self, "cov_stats", {})
                if self.listed and stats and not any(cs.get("in_window") for cs in stats.values()):
                    ack.append(("window", "no live file on any listed volume changed inside the incident window "
                                "(%s .. %s): coverage had nothing to look at, so it shows nothing" % (
                                    _common.utc_iso(start), _common.utc_iso(end))))
        detail.extend(self.mount_problems(ack))
        checks = self.case.get("expected_sha256") if isinstance(self.case.get("expected_sha256"), list) else []
        vouched = set(c.get("file") for c in checks if isinstance(c, dict) and c.get("match") is True
                      and c.get("expected") and c.get("expected") == c.get("actual"))
        state = verify.image_hash_state(self.e)
        for c in checks:
            if isinstance(c, dict) and c.get("match") is not True:
                detail.append("%s: the hash the sender gave does not match the file" % c.get("file"))
        nohash, sourced = [], {}
        for f in self.images:
            path = f["path"]
            if self.is_deleted(path):
                continue
            intake = (state.get(path) or {}).get("intake") or {}
            exp = [c for c in checks if isinstance(c, dict) and c.get("file") == path]
            if path in vouched and exp and exp[0].get("expected") == intake.get("sha256"):
                src = " ".join(str(exp[0].get("source") or "").split()) or "nobody (no source was recorded)"
                sourced.setdefault(src, []).append(path)
            else:
                nohash.append(path)
        # A hash proves nothing about where it came from: the question is always asked.
        parts = []
        if nohash:
            parts.append("no hash from the sender was given for %d image file(s), e.g. %s: nothing shows the "
                         "files are what the sender made" % (len(nohash), os.path.basename(nohash[0])))
        for src in sorted(sourced):
            parts.append("a hash given at intake matches %d image file(s), e.g. %s, and is recorded as supplied "
                         "by: %s. The scripts cannot tell who computed it; a hash computed from the file on this "
                         "machine shows nothing about the sender" % (
                             len(sourced[src]), os.path.basename(sourced[src][0]), src))
        if parts:
            ack.append(("image-origin", "origin of the image: " + "; ".join(parts)))
        for key, text in ack:
            self.need(ACK, key, text)
            detail.append(text)
        self.check(11, "case", FAIL if len(detail) > len(ack) else (ACK if ack else PASS), detail)

    def _volume_names(self, v: dict) -> set:
        """Device names an fstab may use for this volume."""
        names = set()
        info = v.get("fs_info") if isinstance(v.get("fs_info"), dict) else {}
        if info.get("uuid"):
            names.add("uuid=" + str(info["uuid"]).lower())
        if info.get("volume_name"):
            names.add("label=" + str(info["volume_name"]))
        meta = v.get("meta") if isinstance(v.get("meta"), dict) else {}
        if (v.get("kind") or "") == "lvm-lv" and meta.get("vg_name") and "/" in v["id"]:
            vg, lv = str(meta["vg_name"]), v["id"].split("/", 1)[1]
            names.add("/dev/%s/%s" % (vg, lv))
            names.add("/dev/mapper/%s-%s" % (vg.replace("-", "--"), lv.replace("-", "--")))
        return names

    def mount_problems(self, ack: list) -> list:
        """Where each ext volume was mounted decides which artifact rows can match it, so a wrong
        or missing mount silently empties the collection. -> failures; acknowledgements go to `ack`.
        A root filesystem is known by content (/etc/passwd or /etc/fstab, and /bin, /sbin or /usr
        at its top). Any other recorded mount counts only when the image's own /etc/fstab names
        the volume there; otherwise the user is asked (`mounts`)."""
        probs = []
        mounts = self.case.get("mounts") if isinstance(self.case.get("mounts"), dict) else {}
        unknown = set(self.case.get("mounts_unknown") or [])
        facts = getattr(self, "facts_by_vol", {})
        ext = [v for v in self.listed if (v.get("fstype") or "") in EXT_FS]
        rooty = [v["id"] for v in ext if facts.get(v["id"], {}).get("root-etc")
                 and facts.get(v["id"], {}).get("root-system-dir")]
        root_ok = [vid for vid in rooty if mounts.get(vid, "/") == "/" and vid not in unknown]
        marks = "/etc/passwd or /etc/fstab beside /bin, /sbin or /usr at its top"
        if len(root_ok) > 1:
            probs.append("volumes %s each look like a root filesystem (%s) and are all treated as `/`: only one "
                         "was the root. Record the mount each of the others had (`intake.py set --mount "
                         "VOL=/path`, or `=none` for a copy that was not mounted) and extract again"
                         % (", ".join(root_ok), marks))
        for vid in rooty:
            m = "none" if vid in unknown else mounts.get(vid, "")
            if m == "none":
                probs.append("volume %s holds %s, so it is a root filesystem, "
                             "but its mount is recorded as `none`. Record `intake.py set --mount %s=/` (or the "
                             "path it really had) and extract again" % (vid, marks, vid))
            elif m not in ("", "/") and not root_ok:
                probs.append("volume %s holds %s, so it is a root filesystem, "
                             "but its recorded mount is %r and no other volume is recorded as `/`: the Linux rows "
                             "matched the wrong paths. Record `intake.py set --mount %s=/` and extract again"
                             % (vid, marks, m, vid))
        for v in ext:
            vid = v["id"]
            if vid in rooty:
                continue                                  # a root filesystem: `/` unless recorded otherwise
            if vid in unknown:
                ack.append(("mount-unknown", "volume %s has no known mount point (recorded as `none`): the "
                            "artifact lists matched it as if it were mounted at `/`" % vid))
            elif vid not in mounts:
                probs.append("volume %s has no recorded mount point and is not a root filesystem (not %s; "
                             "%d ext volume(s) listed): record `intake.py set --mount "
                             "%s=/path` with the path the image's /etc/fstab gives for it, or `--mount %s=none` "
                             "when it was not mounted or cannot be known. Do not guess a path: a mount the "
                             "image does not confirm is put to the user" % (vid, marks, len(ext), vid, vid))
        # the image's own /etc/fstab, where it was extracted
        seen_unknown, confirmed, fstab_read = [], {}, False
        for rid in root_ok:
            for m in self.man_idx_by_src.get((rid, "/etc/fstab"), []):
                try:
                    with open(os.path.join(self.e, m.get("dest") or ""), "r", encoding="utf-8", errors="replace") as f:
                        lines = f.read(1 << 20).splitlines()
                except OSError:
                    continue
                fstab_read = True
                for line in lines:
                    parts = line.split("#", 1)[0].split()
                    if len(parts) < 3 or parts[2] == "swap" or not parts[1].startswith("/"):
                        continue
                    dev = parts[0].replace('"', "")
                    low = dev.lower()
                    key = low if low.startswith("uuid=") else ("label=" + dev[6:] if low.startswith("label=") else dev)
                    mp = parts[1] if parts[1] == "/" else parts[1].rstrip("/")
                    hit = [v for v in self.vols if key in self._volume_names(v)]
                    if not hit:
                        if dev.startswith(("/dev/", "UUID=", "LABEL=")) and len(seen_unknown) < 10:
                            seen_unknown.append("%s on %s" % (dev, mp))
                        continue
                    for v in hit:
                        vid = v["id"]
                        confirmed.setdefault(vid, set()).add(mp)
                        rec = "none" if vid in unknown else mounts.get(vid, "/" if vid == rid else "")
                        if rec and rec != mp:
                            probs.append("the image's /etc/fstab mounts %s (volume %s) at %s, but the recorded "
                                         "mount is %s: correct it with `intake.py set --mount %s=%s` and extract "
                                         "again" % (dev, vid, mp, rec, vid, mp))
                break
        if seen_unknown:
            self._mount_notes = ["fstab device(s) not matched to a volume by UUID, label or LV name (not checked): "
                                 + "; ".join(seen_unknown)]
        pairs = []
        for v in ext:
            vid = v["id"]
            if vid in unknown or vid not in mounts:
                continue
            m = str(mounts[vid])
            m = m if m == "/" else m.rstrip("/")
            if (vid in root_ok and m == "/") or vid in confirmed:
                continue                  # a root by content; or named by fstab (a different path failed above)
            pairs.append("%s=%s (%s)" % (vid, m, "the image's /etc/fstab has no line naming this volume by UUID, "
                                                "label or LV path" if fstab_read else
                                                "no /etc/fstab was extracted from a root volume of this image"))
        if pairs:
            ack.append(("mounts", "recorded mount point(s) the image itself does not confirm: %s. The artifact "
                        "lists matched these volumes under the recorded path; if a path is wrong, the rows for "
                        "the real path matched nothing and those files were not collected" % "; ".join(pairs)))
        return probs

    # ---------------------------------------------------------------- 13 stages
    def check_stages(self) -> None:
        e, detail, ack = self.e, [], []
        recs = stage_records(e)
        used = {}
        all_arts = [str(a) for name in _layout.MANUAL_STAGES for a in (recs.get(name) or {}).get("artifacts") or []]
        for name in _layout.MANUAL_STAGES:
            st = recs.get(name)
            if not st or st.get("status") != "done":
                detail.append("stage %s is not marked done (`intake.py stage --done %s --artifact FILE`)" % (name, name))
                continue
            arts = st.get("artifacts") or []
            if not arts:
                detail.append("stage %s names no artifact" % name)
            for rel in arts:
                why = _common.stage_artifact_problem(e, str(rel))
                if why:
                    detail.append("stage %s: artifact %s %s; a stage result is a regular file of at least %d bytes "
                                  "inside %s/" % (name, rel, why, _common.STAGE_ARTIFACT_MIN_BYTES,
                                                  _common.STAGE_ARTIFACT_DIR))
                elif used.setdefault(os.path.normpath(str(rel)), name) != name:
                    detail.append("stage %s: artifact %s is already the result of stage %s; each stage needs its "
                                  "own result file" % (name, rel, used[os.path.normpath(str(rel))]))
                else:
                    twin = _common.stage_artifact_twin(e, str(rel), all_arts)
                    if twin:
                        detail.append("stage %s: artifact %s has the same content as %s; a stage result is a "
                                      "report written for that stage, not a copy of another file" % (name, rel, twin))
            if name == "identify":
                m = self.case.get("machine") if isinstance(self.case.get("machine"), dict) else {}
                missing = [k for k in ("os", "hostname") if not str(m.get(k) or "").strip()]
                if missing and not st.get("note"):
                    detail.append("stage identify: %s not recorded in case.json and no note says why"
                                  % " and ".join(missing))
        sw = recs.get(SWEEP_STAGE)
        if not sw or sw.get("status") != "done":
            text = ("the indicator sweep was not run (stage sweep is %s): known indicators were not searched for "
                    "in the image, including unallocated space" % ((sw or {}).get("status") or "not started"))
            self.need(ACK, "no-sweep", text)
            ack.append(text)
        else:
            self.check_sweep_hits(detail, ack)
        self.check(13, "stages", FAIL if detail else (ACK if ack else PASS), detail + ack)

    def check_sweep_hits(self, detail: list, ack: list) -> None:
        """The sweep itself records files that hold a known indicator and are not in the evidence
        set (04_sweep/hit-files-not-collected.tsv). They are put to the user, never passed over."""
        e = self.e
        summ = _common.read_json(_layout.sweep_summary_json(e), None)
        hit_path = _layout.hit_files_tsv(e)
        if not isinstance(summ, dict) or not os.path.isfile(hit_path):
            detail.append("stage sweep is marked done but 04_sweep/sweep-summary.json or 04_sweep/"
                          "hit-files-not-collected.tsv is missing: what the sweep found cannot be read; run "
                          "`sweep.py run` again")
            return
        rows = verify.read_rows(hit_path)
        said = verify.to_int(summ.get("hit_files_not_collected"))
        if said is not None and said != len(rows):
            detail.append("04_sweep/sweep-summary.json says %d hit file(s) were not collected but 04_sweep/"
                          "hit-files-not-collected.tsv lists %d; run `sweep.py run` again" % (said, len(rows)))
            return
        todo = [r for r in rows if not self._manifest_ok(self.man_idx.get((r.get("volume"), r.get("id"), "")), None)]
        if todo:
            text = ("%d file(s) hold a known indicator and are not in the evidence set (04_sweep/"
                    "hit-files-not-collected.tsv), e.g. %s: collect them with extract.py, or the user accepts "
                    "that they are lost with the image" % (
                        len(todo), "; ".join("%s %s" % (r.get("volume"), r.get("path")) for r in todo[:5])))
            self.need(ACK, "sweep-hits", text)
            ack.append(text)
        self.sweep_hits_open = len(todo)

    # ---------------------------------------------------------------- 12 re-extraction
    def check_reextract(self) -> None:
        e, detail = self.e, []
        doc = _common.read_json(_layout.reextract_json(e), None)
        rows = verify.read_rows(_layout.reextract_tsv(e))
        if not isinstance(doc, dict) or not os.path.isfile(_layout.reextract_tsv(e)):
            detail.append("no re-extraction result; run `verify.py reextract`")
        else:
            if doc.get("manifest_sha256") != _sha(_layout.manifest(e)):
                detail.append("re-extraction was run against an older MANIFEST.tsv; run it again")
            no = sum(1 for r in rows if r.get("match") == "no")
            err = sum(1 for r in rows if (r.get("match") or "").startswith("error"))
            yes = sum(1 for r in rows if r.get("match") == "yes")
            if no:
                detail.append("%d re-read file(s) differ from the manifest" % no)
            if err:
                detail.append("%d file(s) could not be re-read" % err)
            eligible = sum(1 for m in self.manifest if not verify.reextract_skip_reason(m))
            if yes == 0 and eligible:
                detail.append("no file was re-read and compared")
            elif yes + no + err < min(MIN_REEXTRACT_SAMPLE, eligible):
                detail.append("only %d of %d eligible file(s) were re-read; the sample must be at least %d "
                              "(`verify.py reextract --sample N`)" % (
                                  yes + no + err, eligible, min(MIN_REEXTRACT_SAMPLE, eligible)))
            if not detail and not eligible:
                notes = ["no manifest row can be re-read from the image (raw objects, deleted records, companion "
                         "files only), so re-extraction compared nothing: this check says nothing about this "
                         "evidence set. Tell the user"]
                self.check(12, "re-extraction", PASS, notes, {"eligible": 0, "compared": 0})
                return
        self.check(12, "re-extraction", FAIL if detail else PASS, detail)

    # ---------------------------------------------------------------- files
    def file_results(self) -> list:
        res = []
        disk_files = [f for f in self.images if f.get("role") != "companion"]
        for f in disk_files:
            path = f["path"]
            if self.is_deleted(path):
                res.append({"path": path, "role": f.get("role"), "disk_index": f.get("disk_index"),
                            "state": "deleted", "deletable": False, "reasons": ["already deleted"], "requires_with": []})
                continue
            reasons = list(self.file_blocks.get(path, []))
            n = f.get("disk_index")
            if not n:
                reasons.append("no disk index recorded for this file")
            reasons.extend(self.disk_blocks.get(n, []))
            res.append({"path": path, "role": f.get("role"), "disk_index": n, "state": "present",
                        "deletable": not reasons, "reasons": reasons, "requires_with": []})
        by_path = dict((r["path"], r) for r in res)
        for f in self.images:
            if f.get("role") != "companion":
                continue
            path = f["path"]
            if self.is_deleted(path):
                res.append({"path": path, "role": "companion", "disk_index": f.get("disk_index"),
                            "state": "deleted", "deletable": False, "reasons": ["already deleted"], "requires_with": []})
                continue
            reasons = list(self.file_blocks.get(path, []))
            why = self.companion_copy_problem(path)
            if why:
                reasons.append(why)
            together = []
            for d in disk_files:
                r = by_path[d["path"]]
                if r["state"] == "deleted":
                    continue
                if not r["deletable"]:
                    reasons.append("companion file: disk file %s is not deletable" % d["path"])
                else:
                    together.append(d["path"])
            res.append({"path": path, "role": "companion", "disk_index": f.get("disk_index"),
                        "state": "present", "deletable": not reasons, "reasons": reasons,
                        "requires_with": together})
        return res


def _companion_copy_problem(self, path: str) -> str:
    """'' when MANIFEST holds a copy of this companion file with the hash taken at intake."""
    intake = ((verify.image_hash_state(self.e).get(path) or {}).get("intake") or {}).get("sha256") or ""
    rows = [m for m in self.manifest if m.get("volume") == _layout.COMPANION_VOLUME and m.get("src_path") == path
            and _layout.COMPANION_ROW in [x.strip() for x in (m.get("row") or "").split(",")]]
    if not rows:
        return ("companion file is not in the evidence set (no `%s` row in MANIFEST.tsv): memory and "
                "configuration files are evidence and are copied before they may go" % _layout.COMPANION_ROW)
    for m in rows:
        dest = m.get("dest") or ""
        full = os.path.join(self.e, dest)
        if not dest.startswith(_layout.COMPANION_DEST_PREFIX) or ".." in dest.split("/"):
            continue
        if not verify.HEX64.match(intake) or m.get("sha256") != intake:
            continue
        try:
            if os.path.getsize(full) != verify.to_int(m.get("bytes_written"), -1):
                continue
        except OSError:
            continue
        return ""
    return ("companion file: its copy in the evidence set is missing, misplaced, or does not carry the "
            "SHA-256 recorded at intake")


Gate.companion_copy_problem = _companion_copy_problem


def evaluate(evidence: str) -> dict:
    """Run every check. Pure with respect to the evidence set: reads only."""
    g = Gate(evidence)
    g.load()
    before = input_hashes(evidence, g.lists, g.recorded_lists)
    g.inputs = before
    g.check_image_hashes()
    g.check_volumes()
    g.check_dependencies()
    g.check_sums()
    g.check_rows_and_coverage()
    g.check_failed()
    g.check_structure()
    g.check_review()
    g.check_crosscheck()
    g.check_case()
    g.check_reextract()
    g.check_stages()
    files = g.file_results()
    blocked = [f for f in files if f["state"] == "present" and not f["deletable"]]
    detail = list(g._dep_notes) + list(getattr(g, "_mount_notes", []))
    for f in blocked:
        for w in g.file_blocks.get(f["path"], []):
            detail.append("%s: %s" % (f["path"], w))
    repl = g.needs.get("%s:replacement" % ACK)
    if repl:
        detail.extend(repl["why"])
    g.check(8, "dependencies", BLOCKS if any(g.file_blocks.get(f["path"]) for f in blocked)
            else (ACK if repl else PASS), detail)
    after = input_hashes(evidence, g.lists, g.recorded_lists)
    checks = [g.checks[n] for n in sorted(g.checks)]
    if after != before:
        checks.append({"n": 99, "name": "stable-inputs", "status": FAIL,
                       "detail": ["the evidence set changed while the gate was running; run it again"]})
    deletable = [f["path"] for f in files if f["deletable"]]
    if not deletable:
        checks.append({"n": 98, "name": "deletable-files", "status": FAIL,
                       "detail": ["no image file is deletable (see the reasons per file)"]})
    passed = not any(c["status"] == FAIL for c in checks)
    return {
        "schema_version": _layout.SCHEMA_VERSION, "gate_id": gate_id_of(after), "evidence": evidence,
        "evaluated_at": _common.now_utc(), "passed": passed, "inputs": after, "checks": checks,
        "files": files, "needs": [g.needs[k] for k in sorted(g.needs)],
        "always_needed": ["--ack-legal-hold TEXT", "--backup-path DIR or --ack-single-copy TEXT",
                          "--confirm-text TEXT: the block the user sent in their own message, which must equal the "
                          "one `delete_image.py plan` prints (line 1 `DELETE <gate id>`, then the full path of every "
                          "image file to delete, one per line). An agent shows the block and waits; it never composes "
                          "or sends it"],
    }


def print_result(res: dict, stream=None) -> None:
    w = (stream or sys.stdout).write
    w("gate %s   evidence %s\n" % (res["gate_id"], res["evidence"]))
    for c in res["checks"]:
        w("[%2d] %-22s %s\n" % (c["n"], c["name"], c["status"]))
        lines = c["detail"]
        for line in lines[:15]:
            w("       %s\n" % line)
        if len(lines) > 15:
            w("       ... %d more line(s) in the gate file\n" % (len(lines) - 15))
    w("image files:\n")
    for f in res["files"]:
        ok = "deletable" if res["passed"] else "gate not passed"
        label = "deleted" if f["state"] == "deleted" else (ok if f["deletable"] else "NOT deletable")
        w("  %-15s %s\n" % (label, f["path"]))
        if f["state"] == "present":
            for r in f["reasons"][:8]:
                w("       %s\n" % r)
            if f["requires_with"]:
                w("       only together with: %s\n" % ", ".join(f["requires_with"]))
    if res["passed"]:
        w("acknowledgements the user must give in their own words (delete_image.py run):\n")
        for a in res["always_needed"]:
            w("  %s\n" % a)
        for n in res["needs"]:
            w("  %s   [%s] %s\n" % (n["flag"], n["type"], n["why"][0] if n["why"] else ""))
    if not res["passed"]:
        w("result: NOT PASSED\n")
    else:
        w("result: no check failed; %d acknowledgement(s) and the confirmation are still needed from the user: %s. "
          "Nothing is approved until the user has said each of them.\n" % (
              len(res["needs"]) + 2, ", ".join(["--ack-legal-hold", "--backup-path or --ack-single-copy"]
                                               + [n["flag"].split(" ")[0] + (" " + n["key"] if n["type"] == WAIVER else "")
                                                  for n in res["needs"]])))


def cmd_run(args) -> int:
    res = evaluate(args.evidence)
    os.makedirs(_layout.gate_dir(args.evidence), exist_ok=True)
    _common.write_json_atomic(_layout.gate_json(args.evidence, res["gate_id"]), res)
    print_result(res)
    sys.stdout.write("wrote %s\n" % _layout.gate_json(args.evidence, res["gate_id"]))
    return 0 if res["passed"] else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gate.py", description="Evaluate the scripted deletion gate.")
    sub = ap.add_subparsers(dest="cmd")
    sp = sub.add_parser("run")
    sp.add_argument("--evidence", required=True)
    sp.add_argument("--allow-git", action="store_true",
                    help="the user confirmed the enclosing git tree ignores the evidence folder")
    args = ap.parse_args(argv)
    if args.cmd != "run":
        ap.print_usage(sys.stderr)
        return 2
    args.evidence = _layout.check_evidence_root(args.evidence, allow_git=args.allow_git)
    try:
        return cmd_run(args)
    except OSError as x:
        sys.stderr.write("error: %s: %s\n" % (type(x).__name__, x))
        return 2


if __name__ == "__main__":
    sys.exit(_common.logged_main("gate.py", main))
