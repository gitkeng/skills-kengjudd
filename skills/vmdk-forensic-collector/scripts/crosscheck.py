#!/usr/bin/env python3
"""Cross-check of extracted files with an independent reader (Dissect).

  crosscheck.py run  --evidence E [--sample 100] [--seed N]
  crosscheck.py none --evidence E --reason TEXT

`run` needs the third-party package `dissect.target` (Python >= 3.10) to be
importable. It is the one import in this skill that is not standard library,
and it is imported only inside `run`. When it is missing the script says so
and exits 2; it never installs anything. The image is opened read-only through
Dissect, a random sample of manifest rows is read again and hashed, and the
result goes to E/03_verify/crosscheck.json (hashes and counts only).

`none` records that no cross-check was done and why; the gate then asks the
user to accept that explicitly.

NOT RUN AGAINST A REAL DISSECT INSTALLATION. The Dissect calls below
(Target.open, target.filesystems, filesystem.get(path).open()) were written
from knowledge of the documented API and have not been executed. On the first
real run, treat an unexpected exception as a defect of this script, not as a
finding about the image, and record `none` with that reason if it cannot be
fixed.

Exit codes: 0 compared and equal, 1 mismatch or nothing compared, 2 usage,
I/O error, or Dissect not importable.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse      # noqa: E402
import hashlib       # noqa: E402
import random        # noqa: E402

import _common       # noqa: E402
import _layout       # noqa: E402
import verify        # noqa: E402


def out(msg: str) -> None:
    sys.stdout.write(msg + "\n")


def _hash_fh(fh, start: int, length) -> tuple:
    h, n = hashlib.sha256(), 0
    if start:
        fh.seek(start)
    while length is None or n < length:
        b = fh.read(1 << 20 if length is None else min(1 << 20, length - n))
        if not b:
            break
        h.update(b)
        n += len(b)
    return h.hexdigest(), n


def cmd_none(args) -> int:
    e = args.evidence
    reason = args.reason.strip()
    if len(reason) < 8:
        _layout.die("--reason must say why no cross-check was done (at least 8 characters)")
    os.makedirs(_layout.verify_dir(e), exist_ok=True)
    _common.write_json_atomic(_layout.crosscheck_json(e), {
        "tool": "", "version": "", "per_volume": [], "status": "none", "reason": reason,
        "recorded_at": _common.now_utc()})
    out("recorded: no cross-check (%s). The gate will ask the user to accept this." % reason)
    return 0


def cmd_run(args) -> int:
    e = args.evidence
    try:
        from dissect.target import Target            # third-party, optional
    except Exception as x:                            # ImportError, or a broken installation
        sys.stderr.write(
            "error: dissect.target cannot be imported (%s). This script does not install anything.\n"
            "Ask the user whether to install it (it needs Python >= 3.10); if they decline, record\n"
            "  crosscheck.py none --evidence E --reason \"...\"\n" % type(x).__name__)
        return 2
    version = ""
    try:
        from importlib import metadata
        version = metadata.version("dissect.target")
    except Exception:
        pass
    case = _layout.load_case(e)
    if not os.path.isfile(_layout.manifest(e)):
        _layout.die("no MANIFEST.tsv in %s" % e)
    rows = verify.read_rows(_layout.manifest(e))
    eligible = [i for i, r in enumerate(rows)
                if not verify.reextract_skip_reason(r) and not r.get("stream")
                and verify.note_value(r, "tail:") is None]
    seed = args.seed if args.seed is not None else int.from_bytes(os.urandom(6), "big")
    sample = sorted(random.Random(seed).sample(eligible, min(max(args.sample, 0), len(eligible))))
    vol_size = dict((v["id"], v.get("size")) for v in verify.volumes_of(e))

    filesystems = []                                  # (filesystem, size of its volume or None)
    targets = []
    for p in _layout.disk_entry_points(case):
        try:
            t = Target.open(p)
        except Exception as x:
            out("cannot open %s through Dissect (%s)" % (p, type(x).__name__))
            continue
        targets.append(t)
        for fs in t.filesystems:
            size = getattr(getattr(fs, "volume", None), "size", None)
            filesystems.append((fs, size))
    per = {}
    for i in sample:
        r = rows[i]
        vid = r.get("volume") or ""
        st = per.setdefault(vid, {"volume": vid, "files_compared": 0, "mismatches": 0, "not_found": 0, "note": ""})
        want = r.get("sha256") or ""
        gz = verify.note_value(r, "gzip:")
        if gz:
            want = gz.split(":")[0]
        length = None
        init = verify.to_int(verify.note_value(r, "initialized:"))
        if init is not None and init == verify.to_int(r.get("bytes_written")):
            length = init
        ordered = sorted(filesystems, key=lambda f: 0 if f[1] is not None and f[1] == vol_size.get(vid) else 1)
        verdict = "not_found"
        for fs, _size in ordered:
            try:
                entry = fs.get(r.get("src_path") or "")
                if not entry.is_file():
                    continue
                fh = entry.open()
                try:
                    got, _n = _hash_fh(fh, 0, length)
                finally:
                    close = getattr(fh, "close", None)
                    if close:
                        close()
            except Exception:
                continue
            if got == want:
                verdict = "equal"
                break
            verdict = "differs"
        if verdict == "not_found":
            st["not_found"] += 1
        else:
            st["files_compared"] += 1
            if verdict == "differs":
                st["mismatches"] += 1
                out("MISMATCH  %s %s %s" % (vid, r.get("id"), r.get("src_path")))
    for st in per.values():
        if st["not_found"]:
            st["note"] = "%d sampled file(s) were not found through Dissect (volume not assembled or path differs)" % st["not_found"]
    compared = sum(s["files_compared"] for s in per.values())
    mism = sum(s["mismatches"] for s in per.values())
    os.makedirs(_layout.verify_dir(e), exist_ok=True)
    _common.write_json_atomic(_layout.crosscheck_json(e), {
        "tool": "dissect.target", "version": version, "status": "done",
        "per_volume": [per[k] for k in sorted(per)], "seed": seed, "sampled": len(sample),
        "eligible": len(eligible), "filesystems_opened": len(filesystems),
        "manifest_sha256": _common.sha256_file(_layout.manifest(e)), "recorded_at": _common.now_utc()})
    out("cross-check with dissect.target %s: seed %d, %d compared, %d differ, %d not found -> %s" % (
        version or "?", seed, compared, mism, sum(s["not_found"] for s in per.values()), _layout.crosscheck_json(e)))
    if compared == 0:
        out("nothing could be compared; this is not a cross-check. Find out why, or record `none` with the reason.")
    return 0 if (compared > 0 and mism == 0) else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="crosscheck.py", description="Cross-check with an independent reader.")
    sub = ap.add_subparsers(dest="cmd")
    sp = sub.add_parser("run")
    sp.add_argument("--evidence", required=True)
    sp.add_argument("--allow-git", action="store_true")
    sp.add_argument("--sample", type=int, default=100)
    sp.add_argument("--seed", type=int, default=None)
    sp = sub.add_parser("none")
    sp.add_argument("--evidence", required=True)
    sp.add_argument("--allow-git", action="store_true")
    sp.add_argument("--reason", required=True)
    args = ap.parse_args(argv)
    if args.cmd not in ("run", "none"):
        ap.print_usage(sys.stderr)
        return 2
    args.evidence = _layout.check_evidence_root(args.evidence, allow_git=args.allow_git)
    try:
        return cmd_run(args) if args.cmd == "run" else cmd_none(args)
    except OSError as x:
        sys.stderr.write("error: %s: %s\n" % (type(x).__name__, x))
        return 2


if __name__ == "__main__":
    sys.exit(_common.logged_main("crosscheck.py", main))
