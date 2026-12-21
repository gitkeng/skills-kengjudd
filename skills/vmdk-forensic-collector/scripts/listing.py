"""Listing: one TSV per readable volume with every entry, live and deleted.

  listing.py run --evidence ROOT [--volume ID ...]

The listing is the only record of what existed on a volume once the image is gone.
Only names, sizes, times and flags are written; no file content is read or printed.
Exit codes: 0 every listed volume is complete, 1 a listing is incomplete or failed, 2 usage or I/O error.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse
import time

import _common
import _layout
import _vmdk
import _volumes

HANDFUL = 5

COMPLETE_RULE = (
    "complete is true only when (1) no metadata was unreadable while listing (unreadable_ranges empty), "
    "(2) the volume does not overlap a range the disk container cannot read (volume_unreadable_ranges empty) "
    "and (3) the listing accounts for exactly the entries the filesystem marks in use. NTFS: live rows "
    "(MFT records with the in-use flag, extension records included) == bits set in $MFT:$BITMAP. ext: "
    "distinct in-use inodes listed (live directory entries plus in-use inodes without one) + in-use reserved "
    "inodes that hold nothing and are not listed (reserved_not_listed) == inodes set in the inode bitmaps "
    "(in_use_expected). Hard links give several rows per inode, so 'live' (rows) can exceed 'live_inodes'. "
    "The superblock's own count (in_use_superblock) is recorded but not used: it is stale on a filesystem "
    "that was not cleanly unmounted.")

MIN_DATED_ENTRIES = 1000        # below this the busy-day rule says little: a small volume has few entries per day

AS_OF_RULE = (
    "newest_time_raw is the newest timestamp of any kind on any entry. intake_time is the time the image "
    "was hashed at intake; nothing in the image can be later, so timestamps after it are never used and "
    "are counted in entries_dated_after_intake. Rule 'busy-day' (as_of_rule_applied), used when at least "
    "%d entries carry a timestamp: newest_time is the newest timestamp not later than intake_time on the "
    "latest UTC day on which at least %d different entries carry a timestamp; a lone file with a wrong "
    "date therefore cannot set it. Rule 'newest-not-after-intake', used on a volume with fewer dated "
    "entries or when no day qualifies: newest_time is the newest timestamp not later than intake_time. "
    "'none': no usable timestamp. volumes.json as_of is raised to newest_time when that is later than "
    "the probe's value, never lowered." % (MIN_DATED_ENTRIES, HANDFUL))

_TIME_COLS = ("mtime", "atime", "ctime", "crtime", "fn_mtime", "fn_atime", "fn_ctime", "fn_crtime", "dtime")


def time_key(text: str):
    if not text:
        return ("", "")
    return (text[:19], text[20:-1] if len(text) > 20 else "")


def ext_time(sec, nsec) -> str:
    """ext seconds + nanoseconds -> ISO UTC with the fraction's trailing zeros stripped."""
    if not sec:
        return ""
    text = _common.utc_iso(sec)
    if text and nsec:
        frac = ("%09d" % nsec).rstrip("0")
        if frac:
            return text[:-1] + "." + frac + "Z"
    return text


class Days(object):
    """Per UTC day: how many entries carry a timestamp on it, and the newest such timestamp that
    is not later than `limit` (the intake time; '' means no limit)."""

    def __init__(self, limit: str = "") -> None:
        self.days = {}                  # 'YYYY-MM-DD' -> [entries, newest text not after the limit or '']
        self.newest_raw = ""
        self.limit = limit
        self._lim = time_key(limit) if limit else None
        self.dated = 0                  # entries with at least one timestamp
        self.after_limit = 0            # entries with at least one timestamp later than the limit

    def add(self, times) -> None:
        seen = None
        late = False
        for t in times:
            if not t:
                continue
            k = time_key(t)
            if k > time_key(self.newest_raw):
                self.newest_raw = t
            if self._lim is not None and k > self._lim:
                late = True
                continue
            day = t[:10]
            d = self.days.get(day)
            if d is None:
                d = self.days[day] = [0, t]
            elif t != d[1] and k > time_key(d[1]):
                d[1] = t
            if seen is None:
                seen = day
                d[0] += 1
            elif day != seen:
                if not isinstance(seen, set):
                    seen = {seen}
                if day not in seen:
                    seen.add(day)
                    d[0] += 1
        if seen is not None or late:
            self.dated += 1
        if late:
            self.after_limit += 1

    def result(self) -> dict:
        best, rule = "", "none"
        if self.dated >= MIN_DATED_ENTRIES:
            for day in sorted(self.days, reverse=True):
                if self.days[day][0] >= HANDFUL:
                    best, rule = self.days[day][1], "busy-day"
                    break
        if not best:
            for d in self.days.values():
                if time_key(d[1]) > time_key(best):
                    best = d[1]
            rule = "newest-not-after-intake" if best else "none"
        later = sum(n for day, (n, _t) in self.days.items() if best and day > best[:10])
        return {"newest_time": best, "newest_time_raw": self.newest_raw, "as_of_rule_applied": rule,
                "dated_entries": self.dated, "intake_time": self.limit,
                "entries_dated_after_intake": self.after_limit,
                "entries_dated_after_newest_time": later + self.after_limit}


# --------------------------------------------------------------------------- per filesystem

def list_ntfs(vol, write, days, tick) -> dict:
    import _ntfs
    fs = _ntfs.NTFS(vol)
    live = deleted = 0
    vid = vol.id
    for e in fs.iter_entries():
        if e.in_use:
            live += 1
        else:
            deleted += 1
        ext = "extension" in e.flags
        row = (vid, e.record, e.seq, "live" if e.in_use else "deleted",
               "other" if ext else ("dir" if e.is_dir else "file"), e.path, 1 if e.path_ok else 0,
               e.size, e.alloc_size, "", "", "", e.si_mtime, e.si_atime, e.si_ctime, e.si_crtime,
               e.fn_mtime, e.fn_atime, e.fn_ctime, e.fn_crtime, "", "|".join(e.streams), ",".join(e.flags),
               "|".join(e.other_paths))
        write(row)
        days.add(row[12:20])
        tick(live + deleted)
    st = fs.stats
    bad = []
    if st.get("unreadable_records"):
        rs = fs.record_size
        for r in st.get("unreadable_first", []):
            bad.append({"kind": "mft-record", "record": r, "offset": r * rs, "length": rs,
                        "detail": "MFT record could not be read"})
    expected = None
    try:
        expected = fs.in_use_count()
    except Exception as x:
        bad.append({"kind": "mft-bitmap", "offset": 0, "length": 0, "detail": "%s: %s" % (type(x).__name__, x)})
    return {"live": live, "deleted": deleted, "in_use_expected": expected, "accounted": live,
            "unreadable": bad, "unreadable_count": st.get("unreadable_records", 0) + (1 if expected is None else 0),
            "fs_stats": {k: v for k, v in st.items() if k != "unreadable_first"}}


def list_ext(vol, write, days, tick) -> dict:
    import _ext
    fs = _ext.ExtFS(vol)
    live = deleted = 0
    vid = vol.id
    seen = bytearray(fs.inodes_count // 8 + 2)
    live_inodes = 0
    for e in fs.walk():
        is_live = e.in_use and not e.dirent_deleted
        ino = e.inode
        if is_live:
            live += 1
            if 0 < ino <= fs.inodes_count and not seen[ino >> 3] & (1 << (ino & 7)):
                seen[ino >> 3] |= 1 << (ino & 7)
                live_inodes += 1
        else:
            deleted += 1
        flags = list(e.flags)
        if e.inode_reused:
            flags.append("inode_reused")
        if is_live and e.links > 1 and e.type != "dir":
            flags.append("hardlinks")
        row = (vid, ino, "", "live" if is_live else "deleted", e.type, e.path, 1 if e.path_ok else 0,
               e.size, e.alloc_size, "%o" % e.mode if e.mode else "", e.uid, e.gid,
               ext_time(e.mtime_sec, e.mtime_nsec), ext_time(e.atime_sec, e.atime_nsec),
               ext_time(e.ctime_sec, e.ctime_nsec), ext_time(e.crtime_sec, e.crtime_nsec),
               "", "", "", "", ext_time(e.dtime_sec, None), "", ",".join(flags), "")
        write(row)
        days.add(row[12:21])
        tick(live + deleted)
    reserved = 0
    for n in range(1, min(fs.first_ino, fs.inodes_count + 1)):
        try:
            i = fs.inode(n)
        except Exception:
            continue
        if i.in_use and not i.mode and not seen[n >> 3] & (1 << (n & 7)):
            reserved += 1
    expected = None
    try:
        expected = fs.in_use_count()
    except Exception as x:
        fs._problem("inode-bitmap", 0, 0, x)
    bad = list(fs.problems)
    return {"live": live, "deleted": deleted, "in_use_expected": expected, "accounted": live_inodes + reserved,
            "unreadable": bad[:1000], "unreadable_count": len(bad) + fs.problems_dropped,
            "extra": {"live_inodes": live_inodes, "reserved_not_listed": reserved,
                      "in_use_superblock": fs.info.get("used_inodes"),
                      "in_use_group_descriptors": fs.info.get("used_inodes_gd"),
                      "needs_recovery": fs.info.get("needs_recovery")}}


def list_xfs(vol, write, days, tick) -> dict:
    """Same rows as list_ext. XFS inode numbers are sparse 64-bit values, so inodes seen are
    kept in a set; quota and realtime inodes are listed as orphans with flag ``reserved``."""
    import _xfs
    fs = _xfs.XfsFS(vol)
    live = deleted = 0
    vid = vol.id
    seen = set()
    for e in fs.walk():
        is_live = e.in_use and not e.dirent_deleted
        if is_live:
            live += 1
            seen.add(e.inode)
        else:
            deleted += 1
        flags = list(e.flags)
        if e.inode_reused:
            flags.append("inode_reused")
        if is_live and e.links > 1 and e.type != "dir":
            flags.append("hardlinks")
        row = (vid, e.inode, "", "live" if is_live else "deleted", e.type, e.path, 1 if e.path_ok else 0,
               e.size, e.alloc_size, "%o" % e.mode if e.mode else "", e.uid, e.gid,
               ext_time(e.mtime_sec, e.mtime_nsec), ext_time(e.atime_sec, e.atime_nsec),
               ext_time(e.ctime_sec, e.ctime_nsec), ext_time(e.crtime_sec, e.crtime_nsec),
               "", "", "", "", "", "", ",".join(flags), "")
        write(row)
        days.add(row[12:21])
        tick(live + deleted)
    expected = None
    try:
        expected = fs.in_use_count()
    except Exception as x:
        fs._problem("inobt", 0, 0, x)
    bad = list(fs.problems)
    lg = fs.info.get("log") or {}
    return {"live": live, "deleted": deleted, "in_use_expected": expected, "accounted": len(seen),
            "unreadable": bad[:1000], "unreadable_count": len(bad) + fs.problems_dropped,
            "extra": {"live_inodes": len(seen), "in_use_superblock": fs.info.get("used_inodes"),
                      "needs_recovery": fs.info.get("needs_recovery"), "log_state": lg.get("state", "")}}


# --------------------------------------------------------------------------- one volume

def container_bad_ranges(vol, disks_doc: dict) -> list:
    """Parts of the volume that fall in ranges the disk container reports unreadable (volume offsets)."""
    bad_by_disk = {d["index"]: d["integrity"].get("unreadable_ranges", []) for d in (disks_doc or {}).get("disks", [])}
    out = []
    pos = 0
    for b in vol.backing:
        n = b.get("disk_index")
        if n is None:
            out.append([pos, pos + b["length"]])
        else:
            for s, e in bad_by_disk.get(n, []):
                lo, hi = max(s, b["offset"]), min(e, b["offset"] + b["length"])
                if lo < hi:
                    out.append([pos + lo - b["offset"], pos + hi - b["offset"]])
        pos += b["length"]
    return out


JOURNAL_NOTE = ("needs_recovery is set: the filesystem was not cleanly unmounted and this skill does NOT replay "
                "the journal. The listing shows the on-disk state before replay; the newest metadata and "
                "directory changes (last seconds to minutes before the image was taken) may exist only in the "
                "journal. Collect the journal (raw row ext-journal; on XFS the log, raw row xfs-log) and say this in "
                "the report.")


def list_volume(ev: str, vol, disks_doc: dict, hashed_at: str) -> dict:
    tsv = _layout.listing_tsv(ev, vol.id)
    tmp = tsv + ".partial"
    t0 = time.monotonic()
    ticker = _common.Ticker("listing %s" % vol.id)
    days = Days(hashed_at)

    def tick(n: int) -> None:
        if n % 4096 == 0 and ticker.tick(n, "entries"):
            _common.stage_update(ev, "listing", "%s: %d entries so far" % (vol.id, n))

    doc = {"schema_version": _layout.SCHEMA_VERSION, "volume": vol.id, "fstype": vol.fstype,
           "entries_total": 0, "live": 0, "deleted": 0, "in_use_expected": None, "unreadable_ranges": [],
           "unreadable_count": 0, "complete": False, "error": ""}
    res = None
    w = _common.TsvWriter(tmp, _layout.LISTING_COLUMNS)
    try:
        try:
            lister = {"ntfs": list_ntfs, "xfs": list_xfs}.get(vol.fstype, list_ext)
            res = lister(vol, w.write, days, tick)
        except Exception as x:                 # unreadable range or damaged structure: record, never raise
            doc["error"] = "%s: %s" % (type(x).__name__, x)
            if isinstance(x, _vmdk.UnreadableRange):
                doc["unreadable_ranges"].append({"kind": "volume", "offset": x.start, "length": x.end - x.start,
                                                 "detail": x.reason})
                doc["unreadable_count"] = 1
        doc["entries_total"] = w.rows
    finally:
        w.close()
    os.replace(tmp, tsv)
    vbad = container_bad_ranges(vol, disks_doc)
    if res is not None:
        doc.update({"live": res["live"], "deleted": res["deleted"], "in_use_expected": res["in_use_expected"],
                    "in_use_accounted": res["accounted"], "unreadable_ranges": res["unreadable"],
                    "unreadable_count": res["unreadable_count"]})
        doc.update(res.get("extra", {}))
        if doc.get("needs_recovery"):
            # crash-consistent export (the normal case for a clone of a running machine)
            doc["journal_replayed"] = False
            doc["journal_note"] = JOURNAL_NOTE
        if "fs_stats" in res:
            doc["fs_stats"] = res["fs_stats"]
        doc["complete"] = (res["in_use_expected"] is not None and res["accounted"] == res["in_use_expected"]
                           and not res["unreadable_count"] and not vbad)
    doc["volume_unreadable_ranges"] = vbad[:1000]
    doc["volume_unreadable_bytes"] = sum(e - s for s, e in vbad)
    doc.update(days.result())
    doc.update({"generated": _common.now_utc(), "elapsed_seconds": round(time.monotonic() - t0, 1),
                "tsv_bytes": os.path.getsize(tsv), "tsv_sha256": _common.sha256_file(tsv),
                "complete_rule": COMPLETE_RULE, "as_of_rule": AS_OF_RULE})
    _common.write_json_atomic(_layout.listing_json(ev, vol.id), doc)
    return doc


def update_as_of(ev: str, docs: dict) -> None:
    """Raise volumes.json as_of to the listing's newest_time where that is later."""
    path = _layout.volumes_json(ev)
    vols = _common.read_json(path, None)
    if not vols:
        return
    changed = False
    for v in vols.get("volumes", []):
        doc = docs.get(v["id"])
        if not doc:
            continue
        nt = doc.get("newest_time", "")
        base = v.get("as_of_probe", v.get("as_of", ""))
        base_src = v.get("as_of_probe_source", v.get("as_of_source", ""))
        if nt and time_key(nt) > time_key(base):
            as_of, src = nt, "listing: newest timestamp on the volume (as_of_rule in the volume's listing.json)"
        else:
            as_of, src = base, base_src
        new = {"as_of": as_of, "as_of_source": src, "as_of_probe": base, "as_of_probe_source": base_src,
               "listing_newest_time": nt}
        if any(v.get(k) != val for k, val in new.items()):
            v.update(new)
            changed = True
    if changed:
        _common.write_json_atomic(path, vols)


# --------------------------------------------------------------------------- run

def intake_time(ev: str) -> str:
    """Newest hashed_at of the intake rows: nothing in the image can be later than this."""
    best = ""
    try:
        for r in _common.read_tsv(_layout.image_hashes(ev)):
            if r.get("phase") == "intake" and time_key(r.get("hashed_at", "")) > time_key(best):
                best = r["hashed_at"]
    except OSError:
        pass
    return best


def cmd_run(a) -> int:
    ev = _layout.check_evidence_root(a.evidence, allow_git=a.allow_git)
    case = _layout.load_case(ev)
    disks_doc = _common.read_json(_layout.disks_json(ev), None)
    if not _common.stage_done(ev, "probe") or not disks_doc:
        _layout.die("probe is not complete for %s; run probe.py run first" % ev)
    hashed_at = intake_time(ev)
    disks = []
    try:
        for p in _layout.disk_entry_points(case):
            try:
                disks.append(_vmdk.open_disk(p))
            except (ValueError, OSError) as x:
                _layout.die("cannot open %s: %s" % (p, x))
        vols = _volumes.scan(disks)
        by_id = {v.id: v for v in vols}
        if a.volume:
            for vid in a.volume:
                if vid not in by_id:
                    _layout.die("no volume %r (known: %s)" % (vid, ", ".join(sorted(by_id))))
                if not by_id[vid].supported:
                    _layout.die("volume %s (%s) is not a filesystem this skill can list" % (vid, by_id[vid].fstype))
            todo = [by_id[vid] for vid in dict.fromkeys(a.volume)]
        else:
            todo = [v for v in vols if v.supported]
            for v in vols:
                if not v.supported and v.kind != "gap" and v.fstype not in ("swap", "lvm2-pv"):
                    print("volume %-22s %-9s not listed (not readable by this skill)" % (v.id, v.fstype))
        os.makedirs(_layout.listing_dir(ev), exist_ok=True)
        try:
            os.chmod(_layout.listing_dir(ev), 0o700)       # names and times of every file: private to the owner
        except OSError:
            pass
        _common.stage_start(ev, "listing", "%d volume(s)" % len(todo))
        docs = {}
        for v in todo:
            jpath, tpath = _layout.listing_json(ev, v.id), _layout.listing_tsv(ev, v.id)
            old = _common.read_json(jpath, None)
            if old and old.get("complete") and os.path.isfile(tpath) and not a.force \
                    and os.path.getsize(tpath) == old.get("tsv_bytes"):
                docs[v.id] = old
                print("volume %-22s already listed and complete (use --force to list again)" % v.id)
                continue
            docs[v.id] = list_volume(ev, v, disks_doc, hashed_at)
    finally:
        for d in disks:
            d.close()
    update_as_of(ev, docs)
    # the stage covers every supported volume, not only the ones named in this call
    all_docs = {}
    for v in vols:
        if v.supported:
            all_docs[v.id] = docs.get(v.id) or _common.read_json(_layout.listing_json(ev, v.id), None)
    missing = [vid for vid, d in all_docs.items() if d is None]
    incomplete = [vid for vid, d in all_docs.items() if d is not None and not d.get("complete")]
    arts = []
    for vid, d in all_docs.items():
        if d is not None:
            arts += [os.path.relpath(_layout.listing_tsv(ev, vid), ev), os.path.relpath(_layout.listing_json(ev, vid), ev)]
    status = "done" if not missing and not incomplete else "partial"
    note = "%d volume(s) listed; incomplete: %s; not listed yet: %s" % (
        len(all_docs) - len(missing), ", ".join(incomplete) or "none", ", ".join(missing) or "none")
    _common.stage_finish(ev, "listing", status, arts, note)
    for v in todo:
        d = docs[v.id]
        print("volume %-22s %-5s entries: %d  live: %d  deleted: %d  in-use expected: %s  accounted: %s  "
              "unreadable: %d  complete: %s  newest_time: %s  (%s s)" % (
                  v.id, v.fstype, d["entries_total"], d["live"], d["deleted"], d.get("in_use_expected"),
                  d.get("in_use_accounted"), d.get("unreadable_count", 0), "yes" if d.get("complete") else "NO",
                  d.get("newest_time") or "-", d.get("elapsed_seconds")))
        if d.get("error"):
            print("    listing stopped early: %s" % d["error"])
        if d.get("journal_note"):
            print("    journal NOT replayed: %s" % d["journal_note"])
        print("    as-of rule: %s (%s dated entries)" % (d.get("as_of_rule_applied"), d.get("dated_entries")))
        if d.get("entries_dated_after_newest_time"):
            print("    %d entries carry a timestamp later than newest_time, %d of them later than the intake "
                  "time (raw newest: %s); not used as as-of"
                  % (d["entries_dated_after_newest_time"], d.get("entries_dated_after_intake") or 0,
                     d.get("newest_time_raw")))
    print("wrote 01_listing/<volume>.listing.tsv and .listing.json; updated as_of in 00_image/volumes.json")
    bad_now = [v.id for v in todo if not docs[v.id].get("complete")]
    if bad_now:
        sys.stderr.write("error: listing not complete for: %s. Read unreadable_ranges and error in the "
                         "listing.json; such a volume cannot pass the deletion gate.\n" % ", ".join(bad_now))
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="listing.py",
                                description="Listing stage. Reads the image; writes only inside the evidence root.")
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser(
        "run", help="list every entry of every readable volume",
        description="Writes ROOT/01_listing/<volume>.listing.tsv (one row per MFT record / directory entry, "
                    "live and deleted) and <volume>.listing.json (counts, in-use reconciliation, unreadable "
                    "ranges, complete, newest_time), raises as_of in ROOT/00_image/volumes.json and updates "
                    "ROOT/progress.json. A volume already listed and complete is skipped unless --force.")
    r.add_argument("--evidence", required=True, metavar="ROOT")
    r.add_argument("--volume", action="append", default=[], metavar="ID", help="only this volume; repeatable")
    r.add_argument("--force", action="store_true")
    r.add_argument("--allow-git", action="store_true")
    r.set_defaults(func=cmd_run)
    return p


def main(argv=None) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    if not getattr(a, "func", None):
        p.print_usage(sys.stderr)
        return 2
    return a.func(a)


if __name__ == "__main__":
    sys.exit(_common.logged_main("listing.py", main))
