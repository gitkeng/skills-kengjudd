"""Evidence-set layout: the single place that names files and columns.

Every entry script imports paths and column lists from here so that the
scripts cannot drift apart. Format description: references/evidence-format.md.
Library module: import it, do not run it.
"""
from __future__ import annotations

import os
import sys

import _common

SCHEMA_VERSION = 1

# ---------------------------------------------------------------- columns

LISTING_COLUMNS = [
    "volume", "id", "seq", "state", "type", "path", "path_ok", "size", "alloc_size",
    "mode", "uid", "gid", "mtime", "atime", "ctime", "crtime",
    "fn_mtime", "fn_atime", "fn_ctime", "fn_crtime", "dtime",
    "streams", "flags", "other_paths",
]

MANIFEST_COLUMNS = [
    "volume", "mount", "id", "seq", "stream", "src_path", "state", "size_listing",
    "bytes_written", "sha256", "mtime", "row", "priority", "class", "dest", "note",
]

# FAILED: live entries that should have been extracted and were not (blocks deletion).
# DELETED: pattern matches on deleted records. SKIPPED: skipped by design.
ISSUE_COLUMNS = [
    "volume", "mount", "id", "seq", "stream", "src_path", "state", "size_listing",
    "row", "priority", "reason",
]

HASH_ONLY_COLUMNS = ["volume", "id", "path", "size", "sha256", "row"]

IMAGE_HASH_COLUMNS = ["path", "size", "mtime_ns", "sha256", "hashed_at", "phase"]

TOOL_VERSION_COLUMNS = ["file", "sha256", "version"]

ARTIFACT_COLUMNS = [
    "row", "priority", "pattern", "kind", "category", "question", "attack",
    "secret", "handling", "max_size", "sources",
]

STRUCTURE_COLUMNS = ["dest", "kind", "result", "detail"]
REEXTRACT_COLUMNS = ["volume", "id", "path", "manifest_sha256", "reextract_sha256", "match"]
COVERAGE_COLUMNS = ["volume", "id", "path", "size", "times_in_window", "reason"]
EXCLUSION_COLUMNS = ["volume", "path", "reason", "decided_by", "recorded_at"]
INDICATOR_COLUMNS = ["kind", "value", "source"]
HIT_COLUMNS = ["indicator_index", "volume", "where", "id", "path", "offset", "count"]
DELETION_LOG_COLUMNS = [
    "when", "path", "size", "sha256", "gate_id", "confirmation_sha256", "acknowledgements",
]

CLASSES = ("files", "restricted", "quarantine", "raw")
PRIORITIES = ("P0", "P1", "P2")
STAGES = (
    "intake", "probe", "listing", "identify", "extract", "sweep",
    "verify", "link", "live-checks", "record", "review", "gate",
)

# Sibling suffixes that mean a download or copy is still in progress.
IN_PROGRESS_SUFFIXES = (
    ".cyberducksegment", ".part", ".crdownload", ".download", ".filepart",
    ".partial", ".tmp",
)
COMPANION_SUFFIXES = (".vmx", ".nvram", ".vmsn", ".vmem", ".ovf", ".mf")


# ---------------------------------------------------------------- paths

def p(evidence: str, *parts: str) -> str:
    return os.path.join(evidence, *parts)


def case_json(e): return p(e, "case.json")
def image_dir(e): return p(e, "00_image")
def image_hashes(e): return p(e, "00_image", "image-hashes.tsv")
def disks_json(e): return p(e, "00_image", "disks.json")
def volumes_json(e): return p(e, "00_image", "volumes.json")
def dependencies_json(e): return p(e, "00_image", "dependencies.json")
def tool_versions(e): return p(e, "00_image", "tool-versions.tsv")
def listing_dir(e): return p(e, "01_listing")
def listing_tsv(e, vol): return p(e, "01_listing", _common.volume_dirname(vol) + ".listing.tsv")
def listing_json(e, vol): return p(e, "01_listing", _common.volume_dirname(vol) + ".listing.json")
def extract_dir(e): return p(e, "02_extract")
def class_dir(e, cls): return p(e, "02_extract", cls)
def hash_only(e): return p(e, "02_extract", "hash-only.tsv")
def manifest(e): return p(e, "MANIFEST.tsv")
def failed(e): return p(e, "FAILED.tsv")
def deleted(e): return p(e, "DELETED.tsv")
def skipped(e): return p(e, "SKIPPED.tsv")
def sums(e): return p(e, "SHA256SUMS")
def restricted_sums(e): return p(e, "02_extract", "restricted", "SHA256SUMS")
def verify_dir(e): return p(e, "03_verify")
def structure_tsv(e): return p(e, "03_verify", "structure.tsv")
def reextract_tsv(e): return p(e, "03_verify", "reextract.tsv")
def coverage_tsv(e): return p(e, "03_verify", "coverage.tsv")
def exclusions_tsv(e): return p(e, "03_verify", "coverage-exclusions.tsv")
def crosscheck_json(e): return p(e, "03_verify", "crosscheck.json")
def sweep_dir(e): return p(e, "04_sweep")
def hits_tsv(e): return p(e, "04_sweep", "hits.tsv")
def report_dir(e): return p(e, "05_report")
def review_json(e): return p(e, "06_review", "review.json")
def gate_dir(e): return p(e, "07_gate")
def gate_json(e, gate_id): return p(e, "07_gate", "gate-%s.json" % gate_id)
def deletion_log(e): return p(e, "07_gate", "deletion-log.tsv")
def logs_dir(e): return p(e, "logs")


def skill_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def artifact_list(name: str) -> str:
    return os.path.join(skill_root(), "assets", "artifacts", name + ".tsv")


# ---------------------------------------------------------------- guards

def _inside(path: str, parent: str) -> bool:
    path = os.path.realpath(path)
    parent = os.path.realpath(parent)
    return path == parent or path.startswith(parent + os.sep)


def git_work_tree(path: str):
    """Return the enclosing git work tree of path, or None."""
    cur = os.path.realpath(path)
    while True:
        if os.path.exists(os.path.join(cur, ".git")):
            return cur
        nxt = os.path.dirname(cur)
        if nxt == cur:
            return None
        cur = nxt


def check_evidence_root(evidence: str, allow_git: bool = False, must_exist: bool = True) -> str:
    """Validate the evidence root. Exits 2 with a message on refusal."""
    evidence = os.path.abspath(evidence)
    if _inside(evidence, skill_root()):
        die("evidence root must not be inside the skill directory: %s" % evidence)
    if must_exist and not os.path.isfile(case_json(evidence)):
        die("not an evidence set (no case.json): %s — run intake.py init first" % evidence)
    probe = evidence if os.path.exists(evidence) else os.path.dirname(evidence)
    tree = git_work_tree(probe)
    if tree and not allow_git:
        die("evidence root is inside a git work tree (%s). Evidence must not enter a repository. "
            "Choose another location, or pass --allow-git if the user confirmed this tree "
            "ignores the evidence folder." % tree)
    return evidence


def check_not_near_image(path: str, image_paths) -> None:
    """Refuse to write into a directory that holds an image file."""
    d = os.path.realpath(path)
    for img in image_paths:
        if _inside(d, os.path.dirname(os.path.realpath(img))):
            die("refusing to write next to an image: %s" % path)


def die(message: str, code: int = 2):
    sys.stderr.write("error: %s\n" % message)
    sys.exit(code)


# ---------------------------------------------------------------- case

def load_case(evidence: str) -> dict:
    case = _common.read_json(case_json(evidence), None)
    if case is None:
        die("cannot read %s" % case_json(evidence))
    return case


def save_case(evidence: str, case: dict) -> None:
    _common.write_json_atomic(case_json(evidence), case)


def image_files(case: dict) -> list:
    """Every image file recorded at intake (real paths: symbolic links resolved)."""
    return [f["path"] for f in case.get("image_files", [])]


def recorded_image_path(case: dict, name: str) -> str:
    """The recorded path of the image file `name` refers to (through any symbolic link),
    or the absolute form of `name` when it is not a recorded image file."""
    real = os.path.realpath(name)
    for f in case.get("image_files", []):
        if f.get("path") == real:
            return real
    return os.path.abspath(name)


def disk_entry_points(case: dict) -> list:
    """The paths to pass to _vmdk.open_disk, one per virtual disk, in intake order."""
    return list(case.get("disks", []))


def incident_window(case: dict):
    """(start_epoch, end_epoch) or None when not recorded."""
    w = case.get("incident_window") or {}
    s, e = _common.parse_utc(w.get("start", "")), _common.parse_utc(w.get("end", ""))
    if s is None or e is None:
        return None
    return s, e


def mount_of(case: dict, volume_id: str) -> str:
    return (case.get("mounts") or {}).get(volume_id, "")


# ---------------------------------------------------------------- additions (verification, review, gate)

def coverage_summary_json(e): return p(e, "03_verify", "coverage-summary.json")
def reextract_json(e): return p(e, "03_verify", "reextract.json")
def review_dir(e): return p(e, "06_review")


# ---------------------------------------------------------------- additions (extract, sweep)

RUNS_COLUMNS = ["offset", "length", "file_offset"]      # <dest>.runs.tsv sidecar of sparse / packed raw objects


def raw_dir(e, vol): return p(e, "02_extract", "raw", _common.volume_dirname(vol))
def carve_dir(e, vol): return p(e, "02_extract", "raw", _common.volume_dirname(vol), "carve")
def indicators_tsv(e): return p(e, "04_sweep", "indicators.tsv")
def sweep_summary_json(e): return p(e, "04_sweep", "sweep-summary.json")
def carve_summary_json(e): return p(e, "04_sweep", "carve-summary.json")


# ---------------------------------------------------------------- additions (review round 1, package A)

# Machine-level files that travel with the disks. .vmem/.vmsn/.vmss hold guest memory (secret).
COMPANION_SUFFIXES = (".vmx", ".vmxf", ".nvram", ".vmsn", ".vmem", ".vmss", ".vmsd", ".ovf", ".mf")
MEMORY_SUFFIXES = (".vmsn", ".vmem", ".vmss")
COMPANION_ROW = "companion-file"                 # manifest row id of a copied companion file
COMPANION_VOLUME = "companion"                   # manifest volume of such a row
COMPANION_DEST_PREFIX = "02_extract/restricted/_companions/"
# Stages that produce no script output of their own; marked with `intake.py stage --done`.
MANUAL_STAGES = ("identify", "link", "live-checks", "record")


def image_registry(e):
    """Registry of image files and the evidence sets made from them, kept beside the evidence
    roots (in their parent directory) so that a second evidence root on the same image is seen."""
    return os.path.join(os.path.dirname(os.path.abspath(e)), ".vmdk-forensic-collector-images.json")


def actions_tsv(e): return p(e, "logs", "actions.tsv")


# ---------------------------------------------------------------- review round 1, package B (appended)

HIT_FILE_COLUMNS = ["volume", "id", "path", "indicators", "hits"]


def hit_files_tsv(e): return p(e, "04_sweep", "hit-files-not-collected.tsv")
def companions_dir(e): return p(e, "02_extract", "restricted", "_companions")


# ---------------------------------------------------------------- fix round 3, evidence side (appended)

# Planning reports of extract.py (plan and run write both; neither is evidence).
WINDOW_OVER_CAP_COLUMNS = ["volume", "id", "path", "size", "mtime", "row"]


def window_over_cap_tsv(e): return p(e, "02_extract", "window-over-cap.tsv")
def unapplied_lists_json(e): return p(e, "02_extract", "unapplied-lists.json")


# ---------------------------------------------------------------- fix round 3, leftovers (appended)

def extract_reports(e) -> list:
    """Files under 02_extract/ that the scripts write themselves and that are not collected
    content: they have no MANIFEST.tsv row by design. Every other file under 02_extract/ is
    either the destination of a manifest row, the `.runs.tsv` sidecar of one, or an orphan."""
    return [hash_only(e), window_over_cap_tsv(e), unapplied_lists_json(e), restricted_sums(e)]
