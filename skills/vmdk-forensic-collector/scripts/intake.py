"""Intake: fix which files make up the machine's disks and hash them.

  intake.py init --evidence ROOT --machine NAME --image PATH [--image PATH ...]
  intake.py set  --evidence ROOT [--window-start ISO --window-end ISO ...]
  intake.py stage --evidence ROOT --done identify|link|live-checks|record --artifact RELPATH [--note TEXT]

Images are only ever opened with open(path, 'rb'); nothing is created next to them.
Besides the evidence root, `init` writes one file in the root's PARENT directory: the
registry of image files and the evidence sets made from them (_layout.image_registry).
Exit codes: 0 done, 1 refused by a check (missing file, download in progress, file still
changing, hash differs from the expected one), 2 usage or I/O error.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse
import re
import time

import _common
import _layout
import _vmdk

HASH_CHUNK = 4 << 20
_sleep = time.sleep            # replaced by tests to inject a change during the settle window


def refuse(message: str) -> None:
    _layout.die(message, 1)


# --------------------------------------------------------------------------- file set

def _stem(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0]


def expand_images(images: list) -> tuple:
    """-> (disks, files). disks: the real path (symbolic links resolved) of each image given.
    files: [{path, role, disk_index[, given_path]}] for every file the disks need plus companion
    files, in a stable order. `path` is always the real path, because that is the name the
    deletion step accepts; `given_path` keeps the name as it was given when that differs."""
    disks, files, seen = [], [], set()
    givens = {}                     # real path of an image -> the name it was given by

    def add(path: str, role: str, index: int) -> None:
        key = os.path.realpath(path)
        if key not in seen:
            seen.add(key)
            row = {"path": key, "role": role, "disk_index": index}
            if os.path.abspath(path) != key:
                row["given_path"] = os.path.abspath(path)
            files.append(row)

    real = set()
    for n, img in enumerate(images, 1):
        given = os.path.abspath(img)
        path = os.path.realpath(given)
        if path.lower().endswith(".ova"):
            _layout.die("%s is an OVA archive and is not unpacked here. Unpack it (tar) into a NEW folder, "
                        "never next to the original, check the hashes in its .mf file, then run "
                        "init --image on the unpacked .vmdk file(s)." % path)
        if not os.path.isfile(path):
            _layout.die("no such image file: %s" % path)
        if os.path.realpath(path) in real:
            _layout.die("the same image was given twice: %s" % path)
        real.add(os.path.realpath(path))
        try:
            disk = _vmdk.open_disk(path)
        except ValueError as x:
            _layout.die("unsupported createType or not a VMDK: %s" % x)
        except OSError as x:
            _layout.die("cannot read %s: %s" % (path, x))
        try:
            for depth, layer in enumerate(disk.layers):
                for i, fp in enumerate(layer.files()):
                    role = "parent" if depth else ("descriptor" if i == 0 else "extent")
                    add(fp, role, n)
            if disk.missing_parent:
                add(disk.missing_parent, "parent", n)
        finally:
            disk.close()
        disks.append(path)
        if given != path:
            givens[path] = given
    # companions: same directory, same stem as an image (also the stem without "-diskN",
    # which is how exports name the machine-level files)
    for n, path in enumerate(disks, 1):
        d = os.path.dirname(path)
        stems = {_stem(path), re.sub(r"-disk\d+$", "", _stem(path))}
        try:
            names = sorted(os.listdir(d))
        except OSError as x:
            _layout.die("cannot list %s: %s" % (d, x))
        for name in names:
            if is_companion(name, stems):
                full = os.path.join(d, name)
                if os.path.isfile(full):
                    add(full, "companion", n)
    for row in files:
        if row["path"] in givens:
            row["given_path"] = givens[row["path"]]
    return disks, files


_SNAP_RE = re.compile(r"-(snapshot\d+|[0-9a-f]{8})$", re.I)
_VMWARE_LOG_RE = re.compile(r"^vmware(-\d+)?\.log$", re.I)


def is_companion(name: str, stems: set) -> bool:
    """A machine-level file that belongs to a disk with one of `stems`: same stem and a
    companion suffix; a memory or snapshot-state file named <stem>-SnapshotN or <stem>-<8 hex>
    (.vmsn, .vmem, .vmss); or the hypervisor log of the folder (vmware.log, vmware-N.log)."""
    base, ext = os.path.splitext(name.lower())           # names differ in case between exports
    stems = {s.lower() for s in stems}
    if ext in _layout.COMPANION_SUFFIXES and base in stems:
        return True
    if ext in _layout.MEMORY_SUFFIXES and _SNAP_RE.search(base) and _SNAP_RE.sub("", base) in stems:
        return True
    return bool(_VMWARE_LOG_RE.match(name))


def register_images(ev: str, files: list, hashes: dict) -> None:
    """Record every image file of this evidence set in the registry beside the evidence roots.
    delete_image.py reads it to see other evidence sets made from the same file."""
    path = _layout.image_registry(ev)
    doc = _common.read_json(path, None)
    if not isinstance(doc, dict) or not isinstance(doc.get("images"), dict):
        doc = {"schema_version": _layout.SCHEMA_VERSION, "images": {}}
    for f in files:
        rows = [r for r in doc["images"].get(f["path"], []) if isinstance(r, dict) and r.get("evidence") != ev]
        rows.append({"evidence": ev, "sha256": hashes.get(f["path"], ""), "registered": _common.now_utc()})
        doc["images"][f["path"]] = rows
    _common.write_json_atomic(path, doc, mode=0o600)


def in_progress_markers(files: list) -> tuple:
    """-> (blocking, others): directory entries that mark an unfinished download. `blocking`
    belong to one of the needed files (same stem); `others` are in the same folders."""
    blocking, others = [], []
    by_dir = {}
    for f in files:
        by_dir.setdefault(os.path.dirname(f["path"]), []).append(os.path.basename(f["path"]))
    for d, bases in sorted(by_dir.items()):
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for name in names:
            if name in bases:
                continue
            mine = any(_common.is_download_marker(name, b) for b in bases)
            if not mine and not name.lower().endswith(_layout.IN_PROGRESS_SUFFIXES + (".aria2", ".!qb", ".opdownload")):
                continue
            (blocking if mine else others).append(os.path.join(d, name))
    return blocking, others


def trailing_space_twins(paths: list):
    """Two paths that are equal once white space at the end is dropped, or None."""
    seen = {}
    for p in paths:
        key = p.rstrip()
        if key in seen and seen[key] != p:
            return seen[key], p
        seen[key] = p
    return None


def stat_all(files: list) -> dict:
    out = {}
    for f in files:
        st = os.stat(f["path"])
        out[f["path"]] = (st.st_size, st.st_mtime_ns)
    return out


def parse_expected(items: list, files: list) -> dict:
    """--expected-sha256 FILE=HEX -> {absolute path: hex}."""
    out = {}
    for item in items or []:
        name, sep, hexd = item.rpartition("=")
        hexd = hexd.strip().lower()
        if not sep or not re.match(r"^[0-9a-f]{64}$", hexd):
            _layout.die("--expected-sha256 takes FILE=<64 hex digits>: %s" % item)
        hits = [f["path"] for f in files
                if f["path"] == os.path.realpath(name) or os.path.basename(f["path"]) == name]
        if len(hits) != 1:
            _layout.die("--expected-sha256 %s: %s" % (name, "matches several image files; give the full path"
                                                      if hits else "is not one of the image files"))
        out[hits[0]] = hexd
    return out


# --------------------------------------------------------------------------- tool versions

def skill_version() -> str:
    try:
        with open(os.path.join(_layout.skill_root(), "SKILL.md"), "r", encoding="utf-8") as f:
            head = f.read(4096)
    except OSError:
        return ""
    m = re.search(r'^\s*version:\s*"?([^"\n]+)"?\s*$', head, re.M)
    return m.group(1).strip() if m else ""


def tool_version_rows() -> list:
    root = _layout.skill_root()
    version = skill_version()
    rows = []
    for sub, ext in (("scripts", ".py"), (os.path.join("assets", "artifacts"), ".tsv")):
        d = os.path.join(root, sub)
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            full = os.path.join(d, name)
            if name.endswith(ext) and os.path.isfile(full):
                rows.append([sub.replace(os.sep, "/") + "/" + name, _common.sha256_file(full), version])
    return rows


# --------------------------------------------------------------------------- init

def cmd_init(a) -> int:
    ev = _layout.check_evidence_root(a.evidence, allow_git=a.allow_git, must_exist=False)
    if a.settle_seconds < 0:
        _layout.die("--settle-seconds must be 0 or more")
    disks, files = expand_images(a.image)
    _layout.check_not_near_image(ev, [f["path"] for f in files])
    existing = _common.read_json(_layout.case_json(ev), None) if os.path.isfile(_layout.case_json(ev)) else None
    if existing is not None and not a.force:
        _layout.die("%s is already an evidence set (case.json exists, intake %s). Nothing was hashed or "
                    "changed. Use a new evidence root for a new intake; --force re-hashes these files and "
                    "APPENDS rows to image-hashes.tsv (earlier rows are kept)."
                    % (ev, _common.stage_status(ev, "intake") or "not finished"))
    if existing is not None and existing.get("disks") and existing["disks"] != disks:
        _layout.die("--force on an evidence set made for different disks (%s). Use a new evidence root."
                    % ", ".join(existing["disks"]))
    expected = parse_expected(a.expected_sha256, files)
    hash_source = " ".join((a.hash_source or "").split())
    if expected and not any(ch.isalnum() for ch in hash_source):
        _layout.die("--expected-sha256 needs --hash-source TEXT: who supplied the hash and how (for example "
                    "\"hoster's export manifest, e-mail of 2026-01-05\"). A hash proves nothing about where it "
                    "came from, so its origin is recorded and shown to the user at the gate. Do not pass a hash "
                    "you computed from the file yourself.")
    if hash_source and not expected:
        _layout.die("--hash-source is given without --expected-sha256")
    twins = trailing_space_twins([f["path"] for f in files])
    if twins:
        refuse("two image files have names that differ only in white space at the end (%r and %r). A "
               "confirmation line cannot tell them apart; rename one of them first." % twins)

    missing = [f["path"] for f in files if not os.path.isfile(f["path"])]
    if missing:
        refuse("needed image file(s) missing: %s. A disk without all its extents and snapshot parents "
               "is not an image; nothing was hashed." % ", ".join(missing))
    blocking, others = in_progress_markers(files)
    if blocking:
        refuse("download or copy still in progress (marker next to an image file): %s. Wait until it "
               "has finished; nothing was hashed." % ", ".join(blocking))
    if others:
        sys.stderr.write("note: %d unfinished download(s) in the image folder that are not part of the "
                         "given disks: %s\n" % (len(others), ", ".join(os.path.basename(o) for o in others)))

    before = stat_all(files)
    _sleep(a.settle_seconds)
    after = stat_all(files)
    changed = [p for p in before if before[p] != after[p]]
    if changed:
        refuse("file size or modification time changed during the %s s settle window: %s. The file is "
               "still being written; nothing was hashed." % (a.settle_seconds, ", ".join(changed)))

    os.makedirs(ev, mode=0o700, exist_ok=True)
    try:
        os.chmod(ev, 0o700)                      # the set holds secrets and attacker tools
    except OSError:
        pass
    os.makedirs(_layout.image_dir(ev), exist_ok=True)
    os.makedirs(_layout.logs_dir(ev), exist_ok=True)
    _common.stage_start(ev, "intake", "hashing %d file(s)" % len(files))

    # rows from an interrupted earlier run are reused when size and mtime still agree
    done = {}
    hashes_path = _layout.image_hashes(ev)
    if os.path.isfile(hashes_path) and not a.force:
        for r in _common.read_tsv(hashes_path):
            if r.get("phase") == "intake":
                done[r["path"]] = r
    total = sum(s for s, _m in after.values())
    ticker = _common.Ticker("intake hash", total)
    results = {}
    t0 = time.monotonic()
    base = 0
    with _common.TsvWriter(hashes_path, _layout.IMAGE_HASH_COLUMNS, append=True) as w:
        for f in files:
            path = f["path"]
            size, mtime_ns = after[path]
            prev = done.get(path)
            if prev and prev["size"] == str(size) and prev["mtime_ns"] == str(mtime_ns):
                results[path] = prev["sha256"]
                base += size
                continue

            def progress(n, _base=base, _name=os.path.basename(path)):
                if ticker.tick(_base + n, _name):
                    _common.stage_update(ev, "intake", "hashing %s: %d of %d bytes in total"
                                         % (_name, _base + n, total))
            try:
                digest = _common.sha256_file(path, HASH_CHUNK, progress)
                st = os.stat(path)
            except OSError as x:
                _common.stage_finish(ev, "intake", "failed", note="cannot read %s: %s" % (path, x))
                _layout.die("cannot read %s: %s" % (path, x))
            if (st.st_size, st.st_mtime_ns) != (size, mtime_ns):
                _common.stage_finish(ev, "intake", "failed", note="%s changed while it was hashed" % path)
                refuse("%s changed while it was being hashed; its hash was not recorded." % path)
            w.write([path, size, mtime_ns, digest, _common.now_utc(), "intake"])
            w.flush()
            results[path] = digest
            base += size
    elapsed = time.monotonic() - t0

    checks = [{"file": p, "expected": h, "actual": results[p], "match": results[p] == h,
               "source": hash_source, "recorded": _common.now_utc()}
              for p, h in sorted(expected.items())]
    if not os.path.isfile(_layout.tool_versions(ev)):     # a repeated init keeps the rows of earlier builds;
        # the build that runs now is added by _common.logged_main, as for every entry script
        _common.write_tsv(_layout.tool_versions(ev), _layout.TOOL_VERSION_COLUMNS, tool_version_rows())

    case = existing or {"schema_version": _layout.SCHEMA_VERSION, "created": _common.now_utc(),
                        "machine": {"name": "", "ips": [], "roles": [], "os": "", "hostname": "", "timezone": ""},
                        "provenance": "", "incident_window": {"start": "", "end": "", "note": ""},
                        "budget_bytes": 0, "decision": "", "mounts": {}}
    m = case.setdefault("machine", {})
    m["name"] = a.machine
    m["ips"] = _merge_list(m.get("ips"), a.ip)
    m["roles"] = _merge_list(m.get("roles"), a.role)
    for k in ("os", "hostname", "timezone"):
        m.setdefault(k, "")
    if a.provenance or "provenance" not in case:
        case["provenance"] = a.provenance or ""
    case["disks"] = disks
    case["image_files"] = files
    if checks:
        case["expected_sha256"] = checks
    cust = case.setdefault("custody", {"examiner": "", "acquisition": ""})
    if a.examiner:
        cust["examiner"] = a.examiner
    if a.acquisition:
        cust["acquisition"] = a.acquisition
    case["registry"] = {"written": True, "path": _layout.image_registry(ev)}
    _layout.save_case(ev, case)
    register_images(ev, files, results)

    bad = [c for c in checks if not c["match"]]
    arts = ["case.json", "00_image/image-hashes.tsv", "00_image/tool-versions.tsv"]
    note = "%d file(s), %d bytes, hashed in %d s" % (len(files), total, int(elapsed))
    if bad:
        _common.stage_finish(ev, "intake", "failed", arts, note + "; expected hash mismatch")
    else:
        _common.stage_finish(ev, "intake", "done", arts, note)

    print("evidence root: %s" % ev)
    linked = [f for f in files if f.get("given_path")]
    if linked:
        print("note: %d image file(s) were reached through a symbolic link and are recorded by their real "
              "path (the name every later step, deletion included, uses): %s"
              % (len(linked), ", ".join("%s -> %s" % (f["given_path"], f["path"]) for f in linked[:5])))
    print("machine: %s   disks: %d   image files: %d   bytes: %d" % (a.machine, len(disks), len(files), total))
    for f in files:
        print("  disk %d  %-10s %14d  %s  %s" % (f["disk_index"], f["role"], after[f["path"]][0],
                                                 results[f["path"]], f["path"]))
    print("hashing took %d s; wrote case.json, 00_image/image-hashes.tsv, 00_image/tool-versions.tsv" % int(elapsed))
    if bad:
        for c in bad:
            sys.stderr.write("error: SHA-256 of %s is %s, expected %s\n" % (c["file"], c["actual"], c["expected"]))
        sys.stderr.write("error: the image is not the file the sender described. Stop and tell the user.\n")
        return 1
    if checks:
        print("expected SHA-256: %d of %d match; recorded as supplied by: %s" % (len(checks), len(checks), hash_source))
    unhashed = [f["path"] for f in files if f["path"] not in expected]
    if unhashed:
        print("note: no sender hash (--expected-sha256) for %d file(s); nothing shows these are the files "
              "the sender made." % len(unhashed))
    print("note: the gate always asks the user about the origin of the image (--ack-image-origin) and shows "
          "them who is recorded as having supplied each hash: a hash says nothing about where it came from.")
    print("next: probe.py run, then listing.py run; ask the user for the incident window, budget and decision once both have printed (intake.py set)")
    return 0


def _merge_list(old, new) -> list:
    out = list(old or [])
    for x in new or []:
        if x not in out:
            out.append(x)
    return out


# --------------------------------------------------------------------------- set

def _iso_arg(name: str, text: str) -> str:
    t = _common.parse_utc(text)
    if t is None:
        _layout.die("%s: give a UTC time as YYYY-MM-DDTHH:MM:SSZ (got %r)" % (name, text))
    return _common.utc_iso(t)


def cmd_set(a) -> int:
    ev = _layout.check_evidence_root(a.evidence, allow_git=a.allow_git)
    case = _layout.load_case(ev)
    changed = []
    w = case.setdefault("incident_window", {"start": "", "end": "", "note": ""})
    if a.window_start is not None:
        w["start"] = _iso_arg("--window-start", a.window_start)
        changed.append("incident_window.start")
    if a.window_end is not None:
        w["end"] = _iso_arg("--window-end", a.window_end)
        changed.append("incident_window.end")
    if a.window_note is not None:
        w["note"] = a.window_note
        changed.append("incident_window.note")
    s, e = _common.parse_utc(w.get("start", "")), _common.parse_utc(w.get("end", ""))
    if s is not None and e is not None and s > e:
        _layout.die("incident window start (%s) is after its end (%s)" % (w["start"], w["end"]))
    if a.budget_gb is not None:
        if a.budget_gb < 0:
            _layout.die("--budget-gb must not be negative")
        case["budget_bytes"] = int(a.budget_gb * 1000 ** 3)
        changed.append("budget_bytes")
    m = case.setdefault("machine", {})
    for arg, key in ((a.timezone, "timezone"), (a.os, "os"), (a.hostname, "hostname")):
        if arg is not None:
            m[key] = arg
            changed.append("machine." + key)
    if a.role:
        m["roles"] = _merge_list(m.get("roles"), a.role)
        changed.append("machine.roles")
    if a.decision is not None:
        case["decision"] = a.decision
        changed.append("decision")
    if a.mount:
        known = None
        vols = _common.read_json(_layout.volumes_json(ev), None)
        if vols:
            known = {v["id"] for v in vols.get("volumes", [])}
        mounts = case.setdefault("mounts", {})
        for item in a.mount:
            vol, sep, prefix = item.rpartition("=")
            if not sep or not vol or not (prefix.startswith("/") or prefix == "none"):
                _layout.die("--mount takes VOLUME=/prefix, or VOLUME=none when the volume was not mounted "
                            "or its mount point is unknown: %s" % item)
            if known is not None and vol not in known:
                _layout.die("--mount: no volume %r in volumes.json (known: %s)" % (vol, ", ".join(sorted(known))))
            unknown = [v for v in case.get("mounts_unknown") or [] if v != vol]
            if prefix == "none":
                mounts.pop(vol, None)
                unknown.append(vol)
            else:
                mounts[vol] = prefix if prefix == "/" else prefix.rstrip("/")
            case["mounts_unknown"] = unknown
        changed.append("mounts")
    if not changed:
        _layout.die("nothing to set: give at least one option (see --help)")
    _layout.save_case(ev, case)
    print("updated case.json: %s" % ", ".join(changed))
    print("incident window: %s .. %s   budget_bytes: %s   decision: %s" % (
        w.get("start") or "-", w.get("end") or "-", case.get("budget_bytes", 0), case.get("decision") or "-"))
    return 0


# --------------------------------------------------------------------------- stage

def cmd_stage(a) -> int:
    """Mark a stage that has no script of its own as done, pointing at what it produced."""
    ev = _layout.check_evidence_root(a.evidence, allow_git=a.allow_git)
    case = _layout.load_case(ev)
    arts = []
    for rel in a.artifact:
        if os.path.isabs(rel) or ".." in rel.replace("\\", "/").split("/"):
            _layout.die("--artifact is a path inside the evidence root, relative to it: %s" % rel)
        rel = os.path.normpath(rel).replace(os.sep, "/")
        why = _common.stage_artifact_problem(ev, rel)
        if why:
            refuse("--artifact %s %s. A stage is done when its result is written: a report file of at least "
                   "%d bytes under %s/" % (rel, why, _common.STAGE_ARTIFACT_MIN_BYTES, _common.STAGE_ARTIFACT_DIR))
        arts.append(rel)
    if len(set(arts)) != len(arts):
        refuse("an --artifact is named twice")
    prog = _common.read_json(_common.progress_path(ev), None) or {}
    others = []
    for other, st in sorted((prog.get("stages") or {}).items()):
        if other != a.done and other in _common.MANUAL_STAGES and isinstance(st, dict):
            shared = sorted(set(arts) & set(str(x) for x in st.get("artifacts") or []))
            if shared:
                refuse("--artifact %s is already the result of stage %s; each stage has its own result file"
                       % (shared[0], other))
            others.extend(str(x) for x in st.get("artifacts") or [])
    for rel in arts:
        twin = _common.stage_artifact_twin(ev, rel, others + [x for x in arts if x != rel])
        if twin:
            refuse("--artifact %s has the same content as %s: a stage result is a report written for that "
                   "stage, not a copy of another file" % (rel, twin))
    note = (a.note or "").strip()
    if a.done == "identify":
        m = case.get("machine") or {}
        missing = [k for k in ("os", "hostname") if not str(m.get(k) or "").strip()]
        if missing and not note:
            refuse("identify: %s not recorded (intake.py set --os ... --hostname ...). If the image does not "
                   "show it, say why with --note." % " and ".join(missing))
    _common.stage_finish(ev, a.done, "done", arts, note)
    print("stage %s marked done: %s" % (a.done, ", ".join(arts)))
    return 0


# --------------------------------------------------------------------------- main

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="intake.py",
        description="Intake stage. Reads image files only; writes only inside the evidence root.")
    sub = p.add_subparsers(dest="cmd")
    i = sub.add_parser(
        "init",
        help="find every file of the image, refuse unfinished downloads, hash, start the evidence set",
        description="Writes ROOT/case.json, ROOT/00_image/image-hashes.tsv (phase 'intake'), "
                    "ROOT/00_image/tool-versions.tsv and ROOT/progress.json. Refuses (exit 1) when a needed "
                    "file is missing, a download marker sits next to an image file, a file changes during "
                    "the settle window or while hashed, or a hash differs from --expected-sha256. On an "
                    "existing evidence set it refuses (exit 2) unless --force, which appends new hash rows.")
    i.add_argument("--evidence", required=True, metavar="ROOT", help="new evidence root (created)")
    i.add_argument("--machine", required=True, metavar="NAME")
    i.add_argument("--image", required=True, action="append", metavar="PATH",
                   help="a .vmdk descriptor or monolithic file; repeat for every disk of the machine")
    i.add_argument("--ip", action="append", default=[], metavar="IP")
    i.add_argument("--role", action="append", default=[], metavar="ROLE")
    i.add_argument("--provenance", default="", metavar="TEXT", help="who sent the image, when, which snapshot")
    i.add_argument("--expected-sha256", action="append", default=[], metavar="FILE=HEX",
                   help="a hash that came with the image from its sender; needs --hash-source")
    i.add_argument("--hash-source", default="", metavar="TEXT",
                   help="who supplied the --expected-sha256 values and how; shown to the user at the gate")
    i.add_argument("--examiner", default="", metavar="TEXT", help="who is doing this collection")
    i.add_argument("--acquisition", default="", metavar="TEXT",
                   help="how the image was acquired and transferred (export method, tool, by whom)")
    i.add_argument("--settle-seconds", type=float, default=10, metavar="N",
                   help="wait this long and refuse if a file's size or mtime changed (default 10)")
    i.add_argument("--force", action="store_true", help="re-hash on an existing evidence set (rows are appended)")
    i.add_argument("--allow-git", action="store_true",
                   help="the user confirmed the enclosing git work tree ignores the evidence folder")
    i.set_defaults(func=cmd_init)
    s = sub.add_parser(
        "set", help="record the user's answers and identity facts",
        description="Writes ROOT/case.json (only the fields given).")
    s.add_argument("--evidence", required=True, metavar="ROOT")
    s.add_argument("--window-start", metavar="ISO", help="UTC, YYYY-MM-DDTHH:MM:SSZ")
    s.add_argument("--window-end", metavar="ISO", help="UTC, YYYY-MM-DDTHH:MM:SSZ")
    s.add_argument("--window-note", metavar="TEXT", help="time zone the user spoke in, how the window was chosen")
    s.add_argument("--budget-gb", type=float, metavar="N", help="space budget for this evidence set (1 GB = 10^9 bytes)")
    s.add_argument("--timezone", metavar="TEXT", help="the machine's time zone")
    s.add_argument("--os", metavar="TEXT")
    s.add_argument("--hostname", metavar="TEXT")
    s.add_argument("--role", action="append", default=[], metavar="ROLE")
    s.add_argument("--decision", choices=("keep-compressed", "move", "extract-delete"))
    s.add_argument("--mount", action="append", default=[], metavar="VOL=PREFIX",
                   help="mount point of a Linux volume, e.g. 'lvm:vg/var=/var', or VOL=none when it was not "
                        "mounted or the mount point is unknown (the gate then asks the user); repeatable")
    s.add_argument("--allow-git", action="store_true")
    s.set_defaults(func=cmd_set)
    g = sub.add_parser(
        "stage", help="mark identify, link, live-checks or record as done",
        description="Writes ROOT/progress.json. These stages are the agent's own work, so the record is "
                    "the file they produced: --artifact must exist and not be empty (exit 1 otherwise). "
                    "identify also needs the OS and hostname recorded with `set`, or --note saying why "
                    "the image does not show them. The gate checks the artifacts again.")
    g.add_argument("--evidence", required=True, metavar="ROOT")
    g.add_argument("--done", required=True, choices=_layout.MANUAL_STAGES)
    g.add_argument("--artifact", required=True, action="append", metavar="RELPATH",
                   help="file inside the evidence root that holds the stage's result; repeatable")
    g.add_argument("--note", metavar="TEXT")
    g.add_argument("--allow-git", action="store_true")
    g.set_defaults(func=cmd_stage)
    return p


def main(argv=None) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    if not getattr(a, "func", None):
        p.print_usage(sys.stderr)
        return 2
    return a.func(a)


if __name__ == "__main__":
    sys.exit(_common.logged_main("intake.py", main))
