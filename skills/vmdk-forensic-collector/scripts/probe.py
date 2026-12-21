"""Probe: container integrity, volumes, filesystem facts, as-of time, deletion blockers.

  probe.py run  --evidence ROOT
  probe.py flag --evidence ROOT --file PATH --set awaiting_reexport --note TEXT
  probe.py flag --evidence ROOT --file PATH --clear FLAG --replacement-evidence ROOT2

Images are only read. An unreadable range never stops the probe: it is recorded.
Exit codes: 0 done (flags may be set: read the summary), 1 a flag change was refused, 2 usage or I/O error.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse
import collections
import time
import zlib

import _common
import _layout
import _vmdk
import _volumes

FLAGS = ("incomplete", "encrypted", "unsupported_fs", "spans_other_disks", "seqno_mismatch", "awaiting_reexport")
CLEARABLE = ("incomplete", "awaiting_reexport")
SAMPLE_BLOCK = 1 << 20
SAMPLE_COUNT = 64
_ENCRYPTED = ("luks", "bitlocker")
_NOT_A_FS = ("swap", "lvm2-pv") + _ENCRYPTED

FLAG_RULES = {
    "incomplete": "the disk's integrity() is not complete (missing file, lost grain table, truncated extent, "
                  "unreadable range)",
    "encrypted": "the disk holds a LUKS or BitLocker volume",
    "unsupported_fs": "the disk holds a volume this skill cannot list: a detected but unreadable filesystem "
                      "(btrfs, fat, ...), an LVM layout it cannot map, a whole disk or LVM volume with no "
                      "recognised content, or a supported filesystem that failed to open. A partition with no "
                      "recognised content and no detection note, and a whole disk without a partition table on which "
                      "filesystems were nevertheless found (ids d<n>lost<k>), are listed under unidentified_volumes, "
                      "not flagged",
    "spans_other_disks": "a volume or LVM volume group on this disk also uses other disks (or disks that were "
                         "not given); siblings lists their files",
    "seqno_mismatch": "the physical volumes of one LVM volume group carry different metadata sequence numbers: "
                      "the disks were not exported at the same moment",
    "awaiting_reexport": "set by hand with 'probe.py flag --set awaiting_reexport'",
}


def time_key(text: str):
    """Sortable key of an ISO time ('' sorts first). Fractions compare correctly, unlike raw strings."""
    if not text:
        return ("", "")
    return (text[:19], text[20:-1] if len(text) > 20 else "")


def newest(pairs) -> tuple:
    """pairs of (time text, source) -> the newest, or ('', '')."""
    best = ("", "")
    for t, src in pairs:
        if t and time_key(t) > time_key(best[0]):
            best = (t, src)
    return best


# --------------------------------------------------------------------------- filesystems

def _ntfs_facts(vol) -> dict:
    import _ntfs
    fs = _ntfs.NTFS(vol)
    info = dict(fs.info)
    state = fs.volume_state()
    info["volume_state"] = state
    cands = []
    usn = state.get("usn") or {}
    if usn.get("last_usn_time"):
        cands.append((usn["last_usn_time"], "newest $UsnJrnl record"))
    records = [(0, "$MFT"), (2, "$LogFile")]
    if usn.get("record") is not None:
        records.append((usn["record"], "$UsnJrnl"))
    rs = fs.record_size
    for recno, name in records:
        try:
            e = fs._entry(recno, bytearray(fs._mft.read(recno * rs, rs)), collections.defaultdict(int))
        except Exception as x:
            info.setdefault("notes", []).append("record %d (%s) not readable: %s" % (recno, name, type(x).__name__))
            continue
        for t in (e.si_mtime, e.si_ctime, e.si_crtime, e.si_atime):
            cands.append((t, "$STANDARD_INFORMATION of %s" % name))
    as_of, src = newest(cands)
    has_windows = False
    try:
        has_windows = fs.find("/Windows/System32/config") is not None
    except Exception:
        pass
    return {"fs_info": info, "as_of": as_of, "as_of_source": src, "windows_dir": has_windows}


def _ext_facts(vol) -> dict:
    import _ext
    fs = _ext.ExtFS(vol)
    info = dict(fs.info)
    # wtime = last superblock write. mtime is the last MOUNT (a boot time) and is never used here.
    return {"fs_info": info, "as_of": info.get("wtime", ""), "as_of_source": "ext superblock last-write time (wtime)",
            "windows_dir": False}


def _xfs_facts(vol) -> dict:
    import _xfs
    fs = _xfs.XfsFS(vol)
    info = dict(fs.info)
    # The XFS superblock records no write time, so the probe gives none; listing.py sets as_of
    # from the file times it lists.
    return {"fs_info": info, "as_of": "", "as_of_source": "none: the XFS superblock holds no write time",
            "windows_dir": False}


def fs_facts(vol) -> dict:
    """Never raises: a filesystem that cannot be opened is reported in fs_info['error']."""
    try:
        if vol.fstype == "ntfs":
            return _ntfs_facts(vol)
        if vol.fstype == "xfs":
            return _xfs_facts(vol)
        return _ext_facts(vol)
    except Exception as x:
        return {"fs_info": {"error": "%s: %s" % (type(x).__name__, x)}, "as_of": "", "as_of_source": "",
                "windows_dir": False, "failed": True}


# --------------------------------------------------------------------------- compressed-size estimate

def compression_estimate(disks: list) -> dict:
    """Allocated bytes x ratio sampled from up to 64 evenly spaced 1 MiB allocated blocks (zlib level 1)."""
    ranges = []                                 # (disk, start, end)
    total = 0
    for d in disks:
        try:
            for s, e in d.allocated_ranges():
                ranges.append((d, s, e))
                total += e - s
        except Exception:
            continue
    out = {"allocated_bytes": total, "samples": 0, "sampled_bytes": 0, "sample_compressed_bytes": 0,
           "ratio": None, "estimated_compressed_bytes": None, "unreadable_samples": 0,
           "method": "up to %d evenly spaced %d-byte blocks of allocated data, zlib level 1" % (SAMPLE_COUNT, SAMPLE_BLOCK)}
    if not total:
        return out
    k = min(SAMPLE_COUNT, max(1, total // SAMPLE_BLOCK))
    targets = [int((i + 0.5) * total / k) for i in range(k)]
    acc = 0
    ti = 0
    raw = comp = 0
    for d, s, e in ranges:
        while ti < len(targets) and targets[ti] < acc + (e - s):
            off = s + targets[ti] - acc
            n = min(SAMPLE_BLOCK, e - off)
            ti += 1
            try:
                data = d.read(off, n)
            except Exception:
                out["unreadable_samples"] += 1
                continue
            raw += len(data)
            comp += len(zlib.compress(data, 1))
            out["samples"] += 1
        acc += e - s
    if raw:
        out.update({"sampled_bytes": raw, "sample_compressed_bytes": comp, "ratio": round(comp / raw, 4),
                    "estimated_compressed_bytes": int(total * comp / raw)})
    return out


# --------------------------------------------------------------------------- dependencies

def disk_indexes(vol) -> set:
    return {b["disk_index"] for b in vol.backing if b.get("disk_index")}


def build_dependencies(case: dict, disk_rows: list, vols: list, facts: dict, old: dict) -> dict:
    n_disks = len(disk_rows)
    reasons = {n: collections.defaultdict(list) for n in range(1, n_disks + 1)}
    needed = {n: [] for n in range(1, n_disks + 1)}
    unidentified = {n: [] for n in range(1, n_disks + 1)}
    siblings = {n: set() for n in range(1, n_disks + 1)}
    for row in disk_rows:
        if not row["integrity"].get("complete"):
            probs = row["integrity"].get("problems") or ["integrity check not complete"]
            reasons[row["index"]]["incomplete"].extend(probs[:5])
    groups = collections.defaultdict(list)       # vg uuid -> [(disk index, pv uuid, seqno)]
    for v in vols:
        idx = disk_indexes(v)
        for n in idx:
            needed[n].append(v.id)
        missing_part = any(b.get("disk_index") is None for b in v.backing)
        if len(idx) > 1 or (missing_part and v.kind == "lvm-lv" and any("missing_pv" in b for b in v.backing)):
            for n in idx:
                siblings[n] |= idx - {n}
                reasons[n]["spans_other_disks"].append(
                    "%s uses disk(s) %s%s" % (v.id, ", ".join(str(i) for i in sorted(idx)),
                                              " and physical volume(s) that were not given" if missing_part else ""))
        if v.kind == "lvm-pv" and v.meta.get("vg_uuid"):
            for n in idx:
                groups[v.meta["vg_uuid"]].append((n, v.meta.get("pv_uuid", ""), v.meta.get("vg_seqno")))
        if v.fstype in _ENCRYPTED:
            for n in idx:
                reasons[n]["encrypted"].append("%s is %s" % (v.id, v.fstype))
            continue
        if v.kind == "gap" or v.fstype in _NOT_A_FS:
            continue
        failed = v.supported and facts.get(v.id, {}).get("failed")
        if v.supported and not failed:
            continue
        lost_found = v.kind == "whole-disk" and any(o.id.startswith(v.id + "lost") for o in vols)
        if v.fstype == "unknown" and ((v.kind == "partition" and not v.notes) or lost_found):
            for n in idx:
                unidentified[n].append(v.id)
            continue
        why = "%s: %s" % (v.id, "filesystem %s failed to open (%s)" % (v.fstype, facts[v.id]["fs_info"].get("error"))
                          if failed else "%s (%s)" % (v.fstype, "; ".join(v.notes[:2]) or "content not recognised"))
        for n in idx:
            reasons[n]["unsupported_fs"].append(why)
    for vg, members in groups.items():
        dset = {n for n, _u, _s in members}
        if len(dset) > 1:
            for n in dset:
                siblings[n] |= dset - {n}
                reasons[n]["spans_other_disks"].append("LVM volume group %s has physical volumes on disks %s"
                                                       % (vg, ", ".join(str(i) for i in sorted(dset))))
        if len({s for _n, _u, s in members}) > 1:
            text = "LVM volume group %s: sequence numbers %s" % (
                vg, ", ".join("disk %d=%s" % (n, s) for n, _u, s in sorted(members)))
            for n in dset:
                reasons[n]["seqno_mismatch"].append(text)
    files_of = collections.defaultdict(list)
    for f in case.get("image_files", []):
        files_of[f.get("disk_index")].append(f["path"])
    old_by = {f["path"]: f for f in (old or {}).get("files", [])}
    out = []
    for f in case.get("image_files", []):
        n = f.get("disk_index")
        prev = old_by.get(f["path"], {})
        cleared = dict(prev.get("cleared_by") or {})
        manual = dict(prev.get("manual") or {})
        rs = {k: list(dict.fromkeys(v)) for k, v in reasons.get(n, {}).items()} if f["role"] != "companion" else {}
        computed = {k: bool(rs.get(k)) for k in FLAGS if k != "awaiting_reexport"}
        flags = dict(computed)
        if cleared.get("incomplete"):
            flags["incomplete"] = False
        flags["awaiting_reexport"] = bool((prev.get("flags") or {}).get("awaiting_reexport"))
        if manual.get("awaiting_reexport"):
            rs["awaiting_reexport"] = [manual["awaiting_reexport"].get("note", "")]
        sib = []
        for i in sorted(siblings.get(n, ())) if f["role"] != "companion" else []:
            sib.extend(files_of.get(i, []))
        out.append({"path": f["path"], "role": f["role"], "disk_index": n,
                    "needed_by": list(needed.get(n, [])) if f["role"] != "companion" else [],
                    "flags": flags, "computed": computed, "reasons": rs, "siblings": sib,
                    "unidentified_volumes": list(unidentified.get(n, [])) if f["role"] != "companion" else [],
                    "cleared_by": cleared, "manual": manual})
    return {"schema_version": _layout.SCHEMA_VERSION, "generated": _common.now_utc(),
            "flag_rules": FLAG_RULES, "files": out}


# --------------------------------------------------------------------------- run

def os_guess(vol_rows: list) -> str:
    if any(v.get("windows_dir") for v in vol_rows):
        return "windows (an NTFS volume holds /Windows/System32/config)"
    kinds = {v["fstype"] for v in vol_rows}
    if kinds & {"ext2", "ext3", "ext4", "xfs", "btrfs", "swap", "lvm2-pv"}:
        return "linux or other unix (ext/xfs/btrfs/swap/LVM volumes present); confirm from release files"
    if "ntfs" in kinds:
        return "windows data disk(s) (NTFS without a Windows directory)"
    return "unknown"


def print_summary(disks_doc: dict, vols_doc: dict, deps: dict) -> None:
    for d in disks_doc["disks"]:
        i = d["integrity"]
        print("disk %d  %s  %d bytes  integrity: %s  allocated: %d  unreadable: %d bytes in %d range(s)" % (
            d["index"], d["info"].get("create_type", "?"), d["size"],
            "complete" if i.get("complete") else "NOT COMPLETE", i.get("allocated_bytes", 0),
            i.get("unreadable_bytes", 0), len(i.get("unreadable_ranges", []))))
        for prob in (i.get("problems") or [])[:5]:
            print("    problem: %s" % prob)
    for v in vols_doc["volumes"]:
        print("volume %-22s %-10s %-9s %14d  supported: %-3s  as_of: %s%s" % (
            v["id"], v["kind"], v["fstype"], v["size"], "yes" if v["supported"] else "no",
            v.get("as_of") or "-", "  [filesystem failed to open]" if v.get("fs_info", {}).get("error") else ""))
    print("as-of times are latest-write evidence; a last-mount time is never used. listing.py refines them.")
    print("OS guess: %s" % disks_doc["summary"]["os_guess"])
    est = disks_doc["summary"]["compressed_estimate"]
    if est.get("estimated_compressed_bytes") is not None:
        print("compressed-size estimate: %d bytes (%.1f GB) = allocated %d bytes x ratio %.3f from %d sample(s)" % (
            est["estimated_compressed_bytes"], est["estimated_compressed_bytes"] / 1e9, est["allocated_bytes"],
            est["ratio"], est["samples"]))
    else:
        print("compressed-size estimate: not available (no allocated data could be sampled)")
    any_flag = False
    for f in deps["files"]:
        on = [k for k in FLAGS if f["flags"].get(k)]
        if on:
            any_flag = True
            print("FLAGS %s: %s" % (f["path"], ", ".join(on)))
            for k in on:
                for r in f["reasons"].get(k, [])[:3]:
                    print("    %s: %s" % (k, r))
    if not any_flag:
        print("flags: none set")


def cmd_run(a) -> int:
    ev = _layout.check_evidence_root(a.evidence, allow_git=a.allow_git)
    case = _layout.load_case(ev)
    if _common.stage_status(ev, "intake") != "done":
        _layout.die("intake is not complete for %s (progress.json); run intake.py init first" % ev)
    outputs = (_layout.disks_json(ev), _layout.volumes_json(ev), _layout.dependencies_json(ev))
    if not a.force and _common.stage_done(ev, "probe") and all(os.path.isfile(p) for p in outputs):
        print("probe already complete for this evidence set (use --force to run it again); stored result:")
        print_summary(_common.read_json(outputs[0]), _common.read_json(outputs[1]), _common.read_json(outputs[2]))
        return 0
    _common.stage_start(ev, "probe")
    t0 = time.monotonic()
    disks = []
    try:
        for p in _layout.disk_entry_points(case):
            try:
                disks.append(_vmdk.open_disk(p))
            except (ValueError, OSError) as x:
                _common.stage_finish(ev, "probe", "failed", note="cannot open %s: %s" % (p, x))
                _layout.die("cannot open %s: %s" % (p, x))
        disk_rows = []
        for n, d in enumerate(disks, 1):
            disk_rows.append({"index": n, "path": d.path, "size": d.size, "info": d.info,
                              "integrity": d.integrity(), "identity": {"mbr_signature": mbr_signature(d)}})
        vols = _volumes.scan(disks)
        facts = {}
        vol_rows = []
        for v in vols:
            row = v.to_dict()
            row.update({"fs_info": {}, "as_of": "", "as_of_source": ""})
            if v.supported:
                f = fs_facts(v)
                facts[v.id] = f
                row.update({"fs_info": f["fs_info"], "as_of": f["as_of"], "as_of_source": f["as_of_source"],
                            "windows_dir": f["windows_dir"]})
                if f.get("failed"):
                    row["notes"].append("filesystem could not be opened: %s" % f["fs_info"]["error"])
            row["as_of_probe"] = row["as_of"]
            vol_rows.append(row)
        estimate = compression_estimate(disks)
    finally:
        for d in disks:
            d.close()
    now = _common.now_utc()
    disks_doc = {"schema_version": _layout.SCHEMA_VERSION, "generated": now, "disks": disk_rows,
                 "summary": {"os_guess": os_guess(vol_rows), "compressed_estimate": estimate,
                             "elapsed_seconds": round(time.monotonic() - t0, 1)}}
    vols_doc = {"schema_version": _layout.SCHEMA_VERSION, "generated": now, "volumes": vol_rows,
                "as_of_note": "as_of is latest-write evidence (ext: superblock wtime; XFS: none in the superblock, "
                              "left empty; NTFS: newest of the last "
                              "$UsnJrnl record and the $STANDARD_INFORMATION times of $MFT, $LogFile, $UsnJrnl). "
                              "A last-mount time is never used. listing.py refines as_of; as_of_probe keeps "
                              "this stage's value."}
    deps = build_dependencies(case, disk_rows, vols, facts, _common.read_json(outputs[2], None))
    _common.write_json_atomic(outputs[0], disks_doc)
    _common.write_json_atomic(outputs[1], vols_doc)
    _common.write_json_atomic(outputs[2], deps)
    flagged = sum(1 for f in deps["files"] if any(f["flags"].values()))
    _common.stage_finish(ev, "probe", "done",
                         ["00_image/disks.json", "00_image/volumes.json", "00_image/dependencies.json"],
                         "%d disk(s), %d volume(s), %d image file(s) flagged" % (len(disk_rows), len(vol_rows), flagged))
    print_summary(disks_doc, vols_doc, deps)
    print("wrote 00_image/disks.json, 00_image/volumes.json, 00_image/dependencies.json")
    return 0


# --------------------------------------------------------------------------- flag

def mbr_signature(disk) -> str:
    """The 32-bit disk signature of an MBR ('' when there is no MBR or it is zero)."""
    try:
        sec = disk.read(0, 512, strict=False)
    except Exception:
        return ""
    if len(sec) < 512 or sec[510:512] != b"\x55\xaa" or sec[440:444] == b"\0\0\0\0":
        return ""
    return sec[440:444][::-1].hex()


def disk_identities(ev: str, index) -> tuple:
    """-> (size, {identity strings}) of disk `index` of an evidence set, from disks.json and
    volumes.json: MBR disk signature, GPT disk GUID, filesystem UUID or serial, LVM PV UUID."""
    size, ids = None, set()
    doc = _common.read_json(_layout.disks_json(ev), None) or {}
    for d in doc.get("disks") or []:
        if d.get("index") == index:
            size = d.get("size")
            sig = (d.get("identity") or {}).get("mbr_signature")
            if sig:
                ids.add("mbr-signature:" + sig)
    vdoc = _common.read_json(_layout.volumes_json(ev), None) or {}
    for v in vdoc.get("volumes") or []:
        if index not in {b.get("disk_index") for b in v.get("backing") or [] if isinstance(b, dict)}:
            continue
        meta, info = v.get("meta") or {}, v.get("fs_info") or {}
        for label, value in (("gpt-disk-guid", meta.get("disk_guid")), ("lvm-pv-uuid", meta.get("pv_uuid")),
                             ("fs-uuid", info.get("uuid")), ("ntfs-serial", info.get("serial"))):
            if value and set(str(value).lower()) - set("0-"):
                ids.add("%s:%s" % (label, str(value).lower()))
    return size, ids

def replacement_problems(ev: str, other: str, target: str, matched: list = None) -> list:
    """Why ROOT2 does not qualify as verified replacement evidence ([] when it does).
    `matched` receives what identified the replacement as the same disk."""
    probs = []
    other = os.path.abspath(other)
    if os.path.realpath(other) == os.path.realpath(ev):
        return ["the replacement evidence is this same evidence set"]
    if not os.path.isfile(_layout.case_json(other)):
        return ["%s is not an evidence set (no case.json)" % other]
    for stage in ("intake", "probe", "listing"):
        if not _common.stage_done(other, stage):
            probs.append("stage %s is not complete there" % stage)
    mine, theirs = _layout.load_case(ev), _layout.load_case(other)
    if (mine.get("machine") or {}).get("name") != (theirs.get("machine") or {}).get("name"):
        probs.append("it is for a different machine (%r)" % (theirs.get("machine") or {}).get("name"))
    doc = _common.read_json(_layout.disks_json(other), None)
    rows = (doc or {}).get("disks") or []
    if not rows:
        probs.append("it has no disks.json")
    for d in rows:
        if not (d.get("integrity") or {}).get("complete"):
            probs.append("its disk %s is not complete" % d.get("index"))
    if os.path.realpath(target) in {os.path.realpath(p) for p in _layout.image_files(theirs)}:
        probs.append("it was made from the same file that carries the flag")
    hashed = set()
    if os.path.isfile(_layout.image_hashes(other)):
        hashed = {r["path"] for r in _common.read_tsv(_layout.image_hashes(other)) if r.get("sha256")}
    if not set(_layout.image_files(theirs)) <= hashed or not hashed:
        probs.append("not every image file there has a recorded hash")
    # It must be the same disk, not merely a complete image filed under the same machine name.
    index = next((f.get("disk_index") for f in mine.get("image_files", []) if f.get("path") == target), None)
    size, ids = disk_identities(ev, index)
    if not ids:
        probs.append("nothing identifies the flagged disk (no MBR signature, GPT GUID, filesystem UUID or LVM PV "
                     "UUID could be read from it), so no replacement can be shown to be the same disk")
    else:
        same = []
        for d in rows:
            osize, oids = disk_identities(other, d.get("index"))
            if osize == size and ids & oids:
                same.append({"disk": d.get("index"), "size": osize, "identities": sorted(ids & oids)})
        if not same:
            probs.append("none of its disks is the flagged disk: a replacement must have the same capacity (%s "
                         "bytes) and share an identity with it (%s)" % (size, ", ".join(sorted(ids))))
        else:
            for m in same:
                probs.extend(replacement_listing_problems(other, m["disk"]))
            # A file of the right length that lists cleanly can still hold zeros where the data
            # was (padding that falls in file content). Only the sender's own hash rules that out.
            sent = {c.get("file") for c in theirs.get("expected_sha256") or []
                    if isinstance(c, dict) and c.get("match") is True}
            want = [f.get("path") for f in theirs.get("image_files") or []
                    if f.get("disk_index") in {m["disk"] for m in same} and f.get("role") != "companion"]
            lacking = [w for w in want if w not in sent]
            if lacking:
                probs.append("no hash from the sender was checked for its image file(s) %s (intake.py init "
                             "--expected-sha256 FILE=HEX --hash-source TEXT): a file padded or pre-allocated to "
                             "full length reads as complete, so a replacement counts only when it equals what the "
                             "sender made. The hash must come from the sender: one computed here from the file "
                             "shows nothing, and its recorded source is put to the user at the gate"
                             % ", ".join(os.path.basename(w) for w in lacking))
            if matched is not None:
                matched.extend(same)
    return probs


def replacement_listing_problems(other: str, index) -> list:
    """A replacement disk must be readable as well as full-length: every volume on it that
    holds a filesystem this skill reads has a complete listing, and at least one such volume
    exists. A download tool that pre-allocates, or a truncated file padded back with zeros,
    gives a container of the right size whose filesystems do not list completely.
    Residual: padding that happens to fall only in space no filesystem uses is not seen."""
    probs = []
    vdoc = _common.read_json(_layout.volumes_json(other), None) or {}
    listed = 0
    for v in vdoc.get("volumes") or []:
        if index not in {b.get("disk_index") for b in v.get("backing") or [] if isinstance(b, dict)}:
            continue
        if not v.get("supported"):
            continue
        doc = _common.read_json(_layout.listing_json(other, v.get("id")), None)
        if not isinstance(doc, dict):
            probs.append("its volume %s on disk %s has no listing" % (v.get("id"), index))
        elif doc.get("complete") is not True:
            probs.append("the listing of its volume %s on disk %s is not complete (%s unreadable range(s)): "
                         "the replacement is not readable in full" % (
                             v.get("id"), index, len(doc.get("unreadable_ranges") or [])))
        else:
            listed += 1
    if not listed and not probs:
        probs.append("no volume on its disk %s could be listed, so nothing shows that the replacement is "
                     "readable (a file of the right length filled with zeros would look the same)" % index)
    return probs


def cmd_flag(a) -> int:
    ev = _layout.check_evidence_root(a.evidence, allow_git=a.allow_git)
    path = _layout.dependencies_json(ev)
    deps = _common.read_json(path, None)
    if not deps:
        _layout.die("no dependencies.json in %s; run probe.py run first" % ev)
    target = _layout.recorded_image_path(_layout.load_case(ev), a.file)
    entry = next((f for f in deps["files"] if f["path"] == target), None)
    if entry is None:
        _layout.die("%s is not an image file of this evidence set" % target)
    if a.set:
        if not a.note:
            _layout.die("--set needs --note TEXT (why a re-export is awaited)")
        entry["flags"]["awaiting_reexport"] = True
        entry.setdefault("manual", {})["awaiting_reexport"] = {"note": a.note, "when": _common.now_utc()}
        entry.setdefault("reasons", {})["awaiting_reexport"] = [a.note]
        (entry.get("cleared_by") or {}).pop("awaiting_reexport", None)
        _common.write_json_atomic(path, deps)
        print("set awaiting_reexport on %s; wrote 00_image/dependencies.json" % target)
        return 0
    flag = a.clear
    if flag not in CLEARABLE:
        _layout.die("flag %r is never cleared by hand: it describes the image itself. Only %s can be cleared, "
                    "and only against verified replacement evidence." % (flag, ", ".join(CLEARABLE)), 1)
    if not a.replacement_evidence:
        _layout.die("--clear needs --replacement-evidence ROOT2")
    matched = []
    probs = replacement_problems(ev, a.replacement_evidence, target, matched)
    if probs:
        _layout.die("refusing to clear %s on %s: %s does not qualify as replacement evidence: %s"
                    % (flag, target, a.replacement_evidence, "; ".join(probs)), 1)
    if not entry["flags"].get(flag):
        print("flag %s is not set on %s; nothing changed" % (flag, target))
        return 0
    other = os.path.abspath(a.replacement_evidence)
    entry["flags"][flag] = False
    entry.setdefault("cleared_by", {})[flag] = {
        "evidence": other, "when": _common.now_utc(), "matched": matched,
        "hash_sources": sorted(set(str(c.get("source") or "") for c in
                                   _layout.load_case(other).get("expected_sha256") or [] if isinstance(c, dict))),
        "image_hashes_sha256": _common.sha256_file(_layout.image_hashes(other))}
    if flag == "awaiting_reexport":
        entry.get("manual", {}).pop("awaiting_reexport", None)
        entry.get("reasons", {}).pop("awaiting_reexport", None)
    _common.write_json_atomic(path, deps)
    print("cleared %s on %s (replacement evidence: %s); wrote 00_image/dependencies.json" % (flag, target, other))
    print("the gate checks the replacement set again and asks the user about it (--ack-replacement): keep %s "
          "where it is and unchanged" % other)
    return 0


# --------------------------------------------------------------------------- main

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="probe.py",
                                description="Probe stage. Reads the image; writes only inside the evidence root.")
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser(
        "run", help="integrity, volumes, filesystem facts, as-of times, deletion blockers",
        description="Writes ROOT/00_image/disks.json, volumes.json and dependencies.json and updates "
                    "ROOT/progress.json. Prints per-disk integrity, per-volume type and as-of time, an OS "
                    "guess, the estimated compressed size of the image and the flags that block deletion.")
    r.add_argument("--evidence", required=True, metavar="ROOT")
    r.add_argument("--force", action="store_true", help="probe again although the stage is complete")
    r.add_argument("--allow-git", action="store_true")
    r.set_defaults(func=cmd_run)
    f = sub.add_parser(
        "flag", help="set awaiting_reexport, or clear incomplete/awaiting_reexport against replacement evidence",
        description="Writes ROOT/00_image/dependencies.json. --clear works only for 'incomplete' and "
                    "'awaiting_reexport' and only when ROOT2 is an evidence set of the same machine whose intake "
                    "and probe stages are complete, whose disks are all complete, and one of whose disks is the "
                    "flagged disk: same capacity and a shared MBR signature, GPT disk GUID, filesystem UUID or "
                    "serial, or LVM PV UUID (exit 1 otherwise). "
                    "'encrypted', 'unsupported_fs', 'spans_other_disks' and 'seqno_mismatch' are never cleared.")
    f.add_argument("--evidence", required=True, metavar="ROOT")
    f.add_argument("--file", required=True, metavar="PATH", help="an image file of this evidence set (full path)")
    g = f.add_mutually_exclusive_group(required=True)
    g.add_argument("--set", choices=("awaiting_reexport",))
    g.add_argument("--clear", metavar="FLAG")
    f.add_argument("--note", metavar="TEXT")
    f.add_argument("--replacement-evidence", metavar="ROOT2")
    f.add_argument("--allow-git", action="store_true")
    f.set_defaults(func=cmd_flag)
    return p


def main(argv=None) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    if not getattr(a, "func", None):
        p.print_usage(sys.stderr)
        return 2
    return a.func(a)


if __name__ == "__main__":
    sys.exit(_common.logged_main("probe.py", main))
