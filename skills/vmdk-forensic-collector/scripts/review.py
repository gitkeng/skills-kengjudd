#!/usr/bin/env python3
"""Record of the independent review.

  review.py start   --evidence E --reviewer TEXT
  review.py finding --evidence E --id ID --severity critical|important|minor --text TEXT --status open|fixed|user-decision
  review.py close   --evidence E

`start` binds the review to what the reviewer is shown: the SHA-256 of
MANIFEST.tsv, 00_image/image-hashes.tsv, the coverage result, the coverage
exclusions and the dependency flags, the file listings, volumes.json and
disks.json, the cross-check result, hash-only.tsv, everything in 04_sweep/
(a sweep run after the review voids it), and of the case settings that decide
what "complete" means (incident window, mount points, decision). If any of them
changes afterwards the review is void (the gate says so) and must be started again;
findings that were still open are carried into the new review. `close`
refuses while a finding is open.

Exit codes: 0 done, 1 refused, 2 usage or I/O error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse      # noqa: E402
import hashlib       # noqa: E402
import json          # noqa: E402

import _common       # noqa: E402
import _layout       # noqa: E402

SEVERITIES = ("critical", "important", "minor")
STATUSES = ("open", "fixed", "user-decision")


def out(msg: str) -> None:
    sys.stdout.write(msg + "\n")


# What a review is bound to: key in review.json -> what it is called in messages.
BOUND = {
    "manifest_sha256": "MANIFEST.tsv",
    "image_hashes_sha256": "image-hashes.tsv",
    "coverage_sha256": "03_verify/coverage.tsv",
    "exclusions_sha256": "03_verify/coverage-exclusions.tsv",
    "dependencies_sha256": "the flags in 00_image/dependencies.json",
    "case_sha256": "the incident window, mount points or decision in case.json",
    "failed_sha256": "FAILED.tsv",
    "stages_sha256": "a result file of the identify, link, live-checks or record stage (05_report/)",
    "sweep_sha256": "the indicator sweep's output or the indicators file (04_sweep/)",
    "listings_sha256": "a file listing (01_listing/*.listing.tsv or *.listing.json)",
    "inventory_sha256": "00_image/volumes.json or 00_image/disks.json",
    "crosscheck_sha256": "03_verify/crosscheck.json",
    "hash_only_sha256": "02_extract/hash-only.tsv",
}


def _json_sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8", "surrogateescape")).hexdigest()


def sweep_files(e: str) -> list:
    """Every regular file directly inside 04_sweep/ (hits, hit files not collected, summaries, indicators)."""
    d = os.path.dirname(_layout.sweep_summary_json(e))
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return []
    return [os.path.join(d, n) for n in names
            if os.path.isfile(os.path.join(d, n)) and not os.path.islink(os.path.join(d, n))]


def listing_files(e: str) -> list:
    d = _layout.listing_dir(e)
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return []
    return [os.path.join(d, n) for n in names if n.endswith((".listing.tsv", ".listing.json"))]


def current_hashes(e: str, known: dict = None) -> dict:
    """What the review is bound to. `known` maps evidence-relative paths to SHA-256 values that
    the caller already has (the gate hashes its inputs once); those files are not read again."""
    known = known or {}

    def group(paths) -> str:
        rows = []
        for path in paths:
            rel = os.path.relpath(path, e).replace(os.sep, "/")
            digest = known.get(rel)
            if not digest or digest == "missing":
                digest = _common.sha256_file(path) if os.path.isfile(path) else ""
            rows.append([rel, digest])
        return _json_sha(rows) if any(d for _r, d in rows) else ""

    res = {}
    for key, path in (("manifest_sha256", _layout.manifest(e)), ("image_hashes_sha256", _layout.image_hashes(e)),
                      ("coverage_sha256", _layout.coverage_tsv(e)), ("exclusions_sha256", _layout.exclusions_tsv(e))):
        res[key] = _common.sha256_file(path) if os.path.isfile(path) else ""
    # dependencies.json without the marks delete_image.py leaves: deleting one file of a
    # reviewed set must not void the review for the files that remain.
    deps = _common.read_json(_layout.dependencies_json(e), None)
    files = deps.get("files") if isinstance(deps, dict) else deps
    slim = []
    for f in files if isinstance(files, list) else []:
        if isinstance(f, dict):
            slim.append(dict((k, f.get(k)) for k in ("path", "role", "disk_index", "flags", "cleared_by", "siblings")))
    res["dependencies_sha256"] = _json_sha(slim) if slim else ""
    case = _common.read_json(_layout.case_json(e), None)
    case = case if isinstance(case, dict) else {}
    w = case.get("incident_window") if isinstance(case.get("incident_window"), dict) else {}
    res["case_sha256"] = _json_sha({"start": w.get("start") or "", "end": w.get("end") or "",
                                    "mounts": case.get("mounts") or {},
                                    "mounts_unknown": sorted(case.get("mounts_unknown") or []),
                                    "decision": case.get("decision") or ""})
    res["failed_sha256"] = _common.sha256_file(_layout.failed(e)) if os.path.isfile(_layout.failed(e)) else ""
    # The reviewer checks the report against the evidence; a report changed afterwards was not reviewed.
    prog = _common.read_json(_common.progress_path(e), None)
    stages = prog.get("stages") if isinstance(prog, dict) else None
    arts = []
    for name in _common.MANUAL_STAGES:
        st = (stages or {}).get(name) if isinstance(stages, dict) else None
        for rel in sorted(str(x) for x in (st.get("artifacts") or [])) if isinstance(st, dict) else []:
            full = os.path.join(e, rel)
            arts.append([name, rel, _common.sha256_file(full) if os.path.isfile(full) and not os.path.islink(full) else ""])
    res["stages_sha256"] = _json_sha(arts) if arts else ""
    # A sweep run after the review found things the reviewer never saw; a listing, volume table,
    # cross-check or hash-only table changed afterwards is not what was reviewed.
    res["sweep_sha256"] = group(sweep_files(e))
    res["listings_sha256"] = group(listing_files(e))
    res["inventory_sha256"] = group([_layout.volumes_json(e), _layout.disks_json(e)])
    res["crosscheck_sha256"] = group([_layout.crosscheck_json(e)])
    res["hash_only_sha256"] = group([_layout.hash_only(e)])
    return res


def load(e: str):
    rv = _common.read_json(_layout.review_json(e), None)
    return rv if isinstance(rv, dict) else None


def stale(e: str, rv: dict) -> list:
    cur = current_hashes(e)
    return [k for k in cur if rv.get(k) != cur[k]]


def cmd_start(args) -> int:
    e = args.evidence
    reviewer = args.reviewer.strip()
    if len(reviewer) < 2:
        _layout.die("--reviewer must say who reviewed")
    cur = current_hashes(e)
    if not cur["manifest_sha256"] or not cur["image_hashes_sha256"]:
        out("refused: MANIFEST.tsv and 00_image/image-hashes.tsv must exist before a review can be bound to them")
        return 1
    old = load(e)
    previous, carried = [], []
    if old is not None:
        previous = list(old.get("previous") or [])
        previous.append(dict((k, old.get(k)) for k in ("reviewer", "started_at", "closed_at", "status",
                                                        "findings") + tuple(BOUND)))
        carried = [dict(f) for f in old.get("findings") or [] if isinstance(f, dict) and f.get("status") == "open"]
    rv = {"schema_version": _layout.SCHEMA_VERSION, "reviewer": reviewer, "started_at": _common.now_utc(),
          "reviewed_at": "", "closed_at": "", "status": "open", "findings": carried, "previous": previous}
    rv.update(cur)
    _common.stage_start(e, "review", "reviewer: %s" % reviewer)
    _common.write_json_atomic(_layout.review_json(e), rv)
    out("review started by %s, bound to MANIFEST.tsv %s and image-hashes.tsv %s" % (
        reviewer, cur["manifest_sha256"][:12], cur["image_hashes_sha256"][:12]))
    if carried:
        out("%d open finding(s) carried over from the previous review: %s" % (
            len(carried), ", ".join(str(f.get("id")) for f in carried)))
    return 0


def cmd_finding(args) -> int:
    e = args.evidence
    rv = load(e)
    if rv is None:
        out("refused: no review; run `review.py start` first")
        return 1
    text = args.text.strip()
    if not args.id.strip() or not text:
        _layout.die("--id and --text must not be empty")
    now = _common.now_utc()
    found = None
    for f in rv.setdefault("findings", []):
        if isinstance(f, dict) and f.get("id") == args.id:
            found = f
    if found is None:
        found = {"id": args.id, "created_at": now, "history": []}
        rv["findings"].append(found)
    else:
        found.setdefault("history", []).append(
            {"at": now, "status": found.get("status"), "severity": found.get("severity"), "text": found.get("text")})
    found.update({"severity": args.severity, "text": text, "status": args.status, "updated_at": now})
    if rv.get("status") == "closed":
        rv["status"], rv["closed_at"] = "open", ""
        out("the review was closed; it is open again and must be closed again")
    _common.write_json_atomic(_layout.review_json(e), rv)
    out("finding %s: %s, %s" % (args.id, args.severity, args.status))
    return 0


def cmd_close(args) -> int:
    e = args.evidence
    rv = load(e)
    if rv is None:
        out("refused: no review; run `review.py start` first")
        return 1
    findings = [f for f in rv.get("findings") or [] if isinstance(f, dict)]
    still = [f for f in findings if f.get("status") not in ("fixed", "user-decision")]
    if still:
        out("refused: %d finding(s) are open: %s" % (len(still), ", ".join(str(f.get("id")) for f in still)))
        out("fix each one and set it to `fixed`, or to `user-decision` when the user must decide it.")
        return 1
    changed = stale(e, rv)
    if changed:
        out("refused: the review is void because %s changed after `review.py start`. Start the review again "
            "and have the changed points re-checked." % " and ".join(BOUND[k] for k in changed))
        return 1
    now = _common.now_utc()
    rv.update({"status": "closed", "closed_at": now, "reviewed_at": now})
    _common.write_json_atomic(_layout.review_json(e), rv)
    undecided = [f for f in findings if f.get("status") == "user-decision"]
    _common.stage_finish(e, "review", "done", ["06_review/review.json"],
                         "%d finding(s), %d left to the user" % (len(findings), len(undecided)))
    out("review closed: %d finding(s), %d left to the user's decision" % (len(findings), len(undecided)))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="review.py", description="Record the independent review.")
    sub = ap.add_subparsers(dest="cmd")
    fns = {"start": cmd_start, "finding": cmd_finding, "close": cmd_close}
    for name in fns:
        sp = sub.add_parser(name)
        sp.add_argument("--evidence", required=True)
        sp.add_argument("--allow-git", action="store_true",
                        help="the user confirmed the enclosing git tree ignores the evidence folder")
        if name == "start":
            sp.add_argument("--reviewer", required=True)
        if name == "finding":
            sp.add_argument("--id", required=True)
            sp.add_argument("--severity", required=True, choices=SEVERITIES)
            sp.add_argument("--text", required=True)
            sp.add_argument("--status", required=True, choices=STATUSES)
    args = ap.parse_args(argv)
    if args.cmd not in fns:
        ap.print_usage(sys.stderr)
        return 2
    args.evidence = _layout.check_evidence_root(args.evidence, allow_git=args.allow_git)
    try:
        return fns[args.cmd](args)
    except OSError as x:
        sys.stderr.write("error: %s: %s\n" % (type(x).__name__, x))
        return 2


if __name__ == "__main__":
    sys.exit(_common.logged_main("review.py", main))
