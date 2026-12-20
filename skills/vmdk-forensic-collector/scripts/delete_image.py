#!/usr/bin/env python3
"""Checked deletion of image files. The only code in the skill that removes anything.

  delete_image.py plan --evidence E --gate-id ID --file /full/path [--file ...]
  delete_image.py run  --evidence E --gate-id ID --confirm-text TEXT --file /full/path [--file ...]
        --ack-legal-hold TEXT (--backup-path DIR | --ack-single-copy TEXT)
        [--waive-row ROW=TEXT ...] [--ack-no-crosscheck TEXT] [--ack-failed-p1 TEXT]
        [--ack-review-findings TEXT] [--ack-exclusions TEXT] [--ack-unidentified-volumes TEXT]
        [--ack-window TEXT] [--ack-hash-only TEXT] [--ack-mount-unknown TEXT] [--ack-mounts TEXT]
        [--ack-image-origin TEXT] [--ack-no-sweep TEXT] [--ack-sweep-hits TEXT]
        [--ack-shadow-copies TEXT] [--ack-replacement TEXT] [--ack-unapplied-lists TEXT]
        [--ack-other-evidence-root TEXT] [--execute]

Every TEXT is the user's own words from the current turn, passed verbatim; the
acknowledgements are stored verbatim in E/07_gate/deletion-log.tsv so that they
can be compared with the conversation later.

`run` evaluates the whole gate again and refuses unless the gate id is the one
given, the gate passed, every file is an absolute path to a regular file
recorded at intake, unchanged since the last re-hash and deletable in the gate,
the confirmation is the block the user sent, which must equal the one `plan`
prints, and every acknowledgement the gate asks for is present (and none it
did not ask for). An agent shows the block and waits for the user to send it
in their own message; it never composes or sends it.

Removal: the file is opened and hashed through that descriptor; its name is
then moved to a private name in the same directory
(`.<basename>.deleting-<gate-id>`), the private name must be the very file the
descriptor has open (same device and inode, a regular file with one link), and
only the private name is removed. A file put in the image's place while it was
being hashed is therefore never the one removed; on any mismatch the name is
moved back and nothing is deleted. The deletion log records the hash computed
on that descriptor. Without --execute every check except that last hash runs
and nothing is deleted. There is no option that skips a check.

Confirmation: a fixed block and nothing else. Line 1 is `DELETE <gate-id>`;
then one line per file with the full path recorded at intake. Line endings,
spaces and tabs at the end of a line and empty lines at either end are ignored,
the order of the path lines is free; any other line or word is refused. A sentence cannot be
parsed for intent ("keep a.vmdk, delete data.vmdk"), a block can only be equal
or not.

Acknowledgements: each one is its own option, given once, holding at least one
letter or digit, and is
stored verbatim in the deletion log next to the gate's statement it answers,
so a reader sees question and answer side by side. There is no minimum length,
they need not differ, and they are not compared with the evidence files: such
a comparison refused genuine answers (an answer that repeats the question's
words, any Thai sentence sharing a few words with the report) and so pushed
towards rewording the user. Whether the user said it is checked by reading the
deletion log against the conversation; the script cannot check that.

Exit codes: 0 done (or dry run passed), 1 refused or stopped, 2 usage or I/O error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse      # noqa: E402
import hashlib       # noqa: E402
import json          # noqa: E402
import stat          # noqa: E402

import _common       # noqa: E402
import _layout       # noqa: E402
import gate          # noqa: E402
import verify        # noqa: E402

_remove = os.remove          # the one call that deletes


def _device(path: str) -> int:
    return os.stat(path).st_dev

ACK_OPTIONS = (
    ("--ack-legal-hold", "ack_legal_hold"),
    ("--ack-single-copy", "ack_single_copy"),
    ("--ack-no-crosscheck", "ack_no_crosscheck"),
    ("--ack-failed-p1", "ack_failed_p1"),
    ("--ack-review-findings", "ack_review_findings"),
    ("--ack-exclusions", "ack_exclusions"),
    ("--ack-unidentified-volumes", "ack_unidentified_volumes"),
    ("--ack-window", "ack_window"),
    ("--ack-hash-only", "ack_hash_only"),
    ("--ack-mount-unknown", "ack_mount_unknown"),
    ("--ack-mounts", "ack_mounts"),
    ("--ack-image-origin", "ack_image_origin"),
    ("--ack-no-sweep", "ack_no_sweep"),
    ("--ack-sweep-hits", "ack_sweep_hits"),
    ("--ack-replacement", "ack_replacement"),
    ("--ack-shadow-copies", "ack_shadow_copies"),
    ("--ack-unapplied-lists", "ack_unapplied_lists"),
    ("--ack-other-evidence-root", "ack_other_evidence_root"),
)

LOST_FOR_GOOD = (
    "reading unallocated space, file slack and directory-index ($I30) slack",
    "reading Volume Shadow Copies (earlier versions of files and of the registry): this skill cannot read them",
    "recovering deleted files beyond what was already attempted",
    "re-checking the extraction with another tool",
    "answering any question that needs a file that was not collected",
    "using the image itself as evidence (an extract is not equivalent to an image)",
)


def out(msg: str = "") -> None:
    sys.stdout.write(msg + "\n")


def human(n: int) -> str:
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or unit == "TiB":
            return "%d %s" % (n, unit) if unit == "B" else "%.1f %s" % (n, unit)
        n /= 1024.0
    return str(n)


# --------------------------------------------------------------------------- file checks

def file_problems(path: str, recorded: set, hashes: dict, gate_files: dict, chosen: list) -> list:
    """Every reason this path must not be deleted; [] when it may."""
    if not os.path.isabs(path):
        return ["not an absolute path (give the full path recorded at intake)"]
    if os.path.normpath(path) != path:
        return ["path is not in normal form (no '.', '..', doubled or trailing '/')"]
    try:
        st = os.lstat(path)
    except OSError:
        return ["does not exist (wildcards are not expanded; name each file)"]
    if stat.S_ISLNK(st.st_mode):
        return ["is a symbolic link; only the regular file recorded at intake can be deleted"]
    if stat.S_ISDIR(st.st_mode):
        return ["is a directory; directories are never deleted"]
    if not stat.S_ISREG(st.st_mode):
        return ["is not a regular file"]
    why = []
    cur = os.path.dirname(path)
    while True:
        if os.path.islink(cur):
            why.append("path component %s is a symbolic link; the file must be named by its real path" % cur)
            break
        nxt = os.path.dirname(cur)
        if nxt == cur:
            break
        cur = nxt
    real = os.path.realpath(path)
    if path not in recorded:
        why.append("is not an image file recorded at intake (case.json image_files)" + (
            "; it resolves to %s, which is: name the file by that path" % real if real in recorded else ""))
    elif real != path:
        why.append("resolves to %s, which is not the path recorded at intake" % real)
    if st.st_nlink > 1:
        why.append("has %d hard links: another name reaches the same data, so removing this name would "
                   "neither free the space nor remove the image; resolve the links first" % st.st_nlink)
    marker = download_marker(path)
    if marker:
        why.append("a download or copy marker now sits beside it (%s): the file may be being replaced" % marker)
    hs = hashes.get(path)
    if hs is None or hs["intake"] is None:
        why.append("has no intake hash in image-hashes.tsv")
    elif hs["recheck"] is None:
        why.append("has no recheck row in image-hashes.tsv (verify.py image --rehash)")
    else:
        rc = hs["recheck"]
        if str(st.st_size) != rc.get("size") or str(st.st_mtime_ns) != rc.get("mtime_ns"):
            why.append("size or modification time differs from the newest recheck (file changed after it was re-hashed)")
    gf = gate_files.get(path)
    if gf is None:
        why.append("is not listed by the gate")
    elif gf["state"] == "deleted":
        why.append("is already recorded as deleted")
    elif not gf["deletable"]:
        why.extend("gate: not deletable: %s" % r for r in gf["reasons"])
    else:
        missing = [p for p in gf.get("requires_with") or [] if p not in chosen]
        if missing:
            why.append("is a companion file and may only go together with, or after, the disks it belongs to; "
                       "not in this request: %s" % ", ".join(missing))
    return why


def download_marker(path: str) -> str:
    d, base = os.path.dirname(path), os.path.basename(path)
    try:
        names = os.listdir(d)
    except OSError:
        return ""
    for name in sorted(names):
        if name != base and _common.is_download_marker(name, base):
            return name
    return ""


def last_look(path: str, recheck: dict) -> str:
    """Re-check by name immediately before removal. '' when nothing visible changed. The content
    is checked by remove_verified, through the descriptor of the file that is then removed."""
    try:
        st = os.lstat(path)
    except OSError as x:
        return "cannot stat (%s)" % (x.strerror or type(x).__name__)
    if not stat.S_ISREG(st.st_mode):
        return "is no longer a regular file"
    if st.st_nlink > 1:
        return "now has %d hard links" % st.st_nlink
    if os.path.realpath(path) != path:
        return "no longer resolves to itself"
    if str(st.st_size) != recheck.get("size") or str(st.st_mtime_ns) != recheck.get("mtime_ns"):
        return "size or modification time changed since the checks"
    if download_marker(path):
        return "a download or copy marker now sits beside it"
    return ""


def private_name(path: str, gate_id: str) -> str:
    """The name a file carries between its final check and its removal."""
    return os.path.join(os.path.dirname(path), ".%s.deleting-%s" % (os.path.basename(path), gate_id))


def _hash_fd(fd: int) -> str:
    h = hashlib.sha256()
    while True:
        b = os.read(fd, 1 << 20)
        if not b:
            return h.hexdigest()
        h.update(b)


def _move_back(private: str, path: str) -> str:
    try:
        if not os.path.lexists(path):
            os.rename(private, path)
            return "The name was moved back; nothing was deleted."
    except OSError:
        pass
    return ("Nothing was deleted; what was found under the name is now %s (the original name is taken or "
            "could not be restored): look at both before doing anything else." % private)


def remove_verified(path: str, recheck: dict, gate_id: str) -> tuple:
    """Remove `path` only if it is the verified file. -> (why not, sha256 computed on the descriptor).

    The final check and the removal act on one inode: the file is opened, checked and hashed
    through that descriptor; its name is moved to a private name in the same directory; the
    private name must be the file the descriptor has open; only the private name is removed.
    Checking by name and removing by name would delete whatever a transfer tool had renamed
    into place in between."""
    why = last_look(path, recheck)
    if why:
        return why, ""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
    except OSError as x:
        return "cannot be opened for the final hash (%s)" % (x.strerror or type(x).__name__), ""
    private = private_name(path, gate_id)
    digest = ""
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or \
                str(st.st_size) != recheck.get("size") or str(st.st_mtime_ns) != recheck.get("mtime_ns"):
            return "is not the file that was verified (it changed between the checks and the final hash)", ""
        try:
            digest = _hash_fd(fd)
            after = os.fstat(fd)
        except OSError as x:
            return "cannot be read for the final hash (%s)" % (x.strerror or type(x).__name__), ""
        if (after.st_size, after.st_mtime_ns) != (st.st_size, st.st_mtime_ns):
            return "changed while it was hashed for the last time", digest
        if digest != recheck.get("sha256"):
            return "its SHA-256 is no longer the one recorded: the content changed although size and time did not", digest
        if os.path.lexists(private):
            return ("the private name %s already exists (left by an interrupted run, or put there): look at it "
                    "by hand; nothing was deleted" % private), digest
        try:
            os.rename(path, private)
        except OSError as x:
            return "could not be removed (moving it to its private name failed: %s)" % (
                x.strerror or type(x).__name__), digest
        try:
            ps = os.lstat(private)
            same = stat.S_ISREG(ps.st_mode) and ps.st_nlink == 1 and (ps.st_dev, ps.st_ino) == (st.st_dev, st.st_ino)
        except OSError:
            same = False
        if not same:
            return ("the file at this path was replaced while it was being hashed: what carried the name at "
                    "the moment of removal is not the file that was verified (another inode). "
                    + _move_back(private, path)), digest
        try:
            _remove(private)
        except OSError as x:
            return "could not be removed (%s). %s" % (x.strerror or type(x).__name__, _move_back(private, path)), digest
        return "", digest
    finally:
        os.close(fd)


# --------------------------------------------------------------------------- texts

def expected_block(gate_id: str, files: list) -> str:
    """The one confirmation text that is accepted for this gate and these files."""
    return "\n".join(["DELETE %s" % gate_id] + list(files))


def confirmation_lines(text: str) -> list:
    # only line endings, spaces and tabs are dropped: other white space can be part of a file name
    lines = [ln.rstrip(" \t") for ln in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return lines


def confirmation_problems(text: str, gate_id: str, files: list) -> list:
    """[] only when the text is the expected block: `DELETE <gate-id>`, then exactly the
    files' recorded paths, one per line, in any order, and nothing else."""
    lines = confirmation_lines(text)
    ok = bool(lines) and lines[0] == "DELETE %s" % gate_id and \
        len(lines) - 1 == len(files) and sorted(lines[1:]) == sorted(f.rstrip(" \t") for f in files)
    if ok:
        return []
    return ["--confirm-text is not the confirmation block for this gate and these files. The block is exactly "
            "these %d line(s) and nothing else (no sentence around them; the order of the path lines is free):\n%s\n"
            "    Show this block to the user and wait for them to send it in their own message. Do not send it "
            "yourself: an agent must not compose, complete or repair the confirmation; a block that was not "
            "typed or pasted by the user is not a confirmation, whatever they said before."
            % (len(files) + 1, "\n".join("      " + ln for ln in expected_block(gate_id, files).split("\n")))]


def twin_problems(files: list, recorded) -> list:
    """Two recorded image files whose paths differ only in white space at the end cannot be told
    apart by a confirmation line (trailing blanks are dropped when the block is compared)."""
    why = []
    for p in files:
        twins = sorted(q for q in recorded if q != p and q.rstrip() == p.rstrip())
        if twins:
            why.append("%r: another recorded image file, %r, has the same path except for white space at the "
                       "end; a confirmation line cannot tell them apart. Rename one of them and make a new "
                       "evidence set" % (p, twins[0]))
    return why


def gather_acks(args) -> tuple:
    """({label: text}, [usage problems])"""
    acks, why = {}, []
    for flag, attr in ACK_OPTIONS:
        v = getattr(args, attr, None)
        if v is not None:
            acks[flag] = v
    for item in args.waive_row or []:
        if "=" not in item:
            why.append("--waive-row needs ROW=TEXT (got a value without '=')")
            continue
        row, text = item.split("=", 1)
        label = "--waive-row " + row.strip()
        if label in acks:
            why.append("row %s is waived twice" % row.strip())
        acks[label] = text
    return acks, why


ALWAYS_ASKED = {
    "--ack-legal-hold": "no legal, contractual, partner or privacy-law duty requires keeping the image; "
                        "who else holds a copy",
    "--ack-single-copy": "the evidence set is the only copy (no --backup-path was given)",
}


def asked_statements(res: dict, others: list, backup: str) -> dict:
    """{option label: the statement the user is asked to acknowledge} for this gate result."""
    asked = {"--ack-legal-hold": ALWAYS_ASKED["--ack-legal-hold"]}
    if not backup:
        asked["--ack-single-copy"] = ALWAYS_ASKED["--ack-single-copy"]
    if others:
        asked["--ack-other-evidence-root"] = " | ".join(others)
    for n in res["needs"]:
        label = ("--waive-row " + n["key"]) if n["type"] == gate.WAIVER else gate.ACK_FLAGS[n["key"]]
        asked[label] = " | ".join(n["why"]) if n["why"] else n["type"]
    return asked


def ack_problems(acks: dict, asked: dict) -> list:
    """Empty acknowledgements, and acknowledgements of something the gate did not ask."""
    why = []
    for label in sorted(acks):
        if not any(ch.isalnum() for ch in acks[label]):
            why.append("%s is empty (it holds no letter or digit); pass the user's words" % label)
        if label not in asked:
            why.append("%s was given but the gate did not ask for it: an acknowledgement answers a statement "
                       "of this gate result, and there is none for it. Remove it." % label)
    return why


SCAN_DEPTH = 3                 # directory levels below the evidence root's parent that are searched
SCAN_MAX_DIRS = 50000


def scan_evidence_sets(parent: str, me: str) -> tuple:
    """Evidence sets (directories holding case.json) up to SCAN_DEPTH levels below `parent`.
    -> ([paths], stopped early). Symbolic links are not followed; evidence sets are not entered."""
    found, seen, level = [], 0, [parent]
    for _depth in range(SCAN_DEPTH):
        nxt = []
        for d in level:
            try:
                entries = sorted(os.scandir(d), key=lambda x: x.name)
            except OSError:
                continue
            for entry in entries:
                try:
                    if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                seen += 1
                if seen > SCAN_MAX_DIRS:
                    return found, True
                if os.path.realpath(entry.path) == me:
                    continue
                if os.path.isfile(_layout.case_json(entry.path)):
                    found.append(entry.path)
                else:
                    nxt.append(entry.path)
        level = nxt
    return found, False


def other_roots(evidence: str, files: list) -> tuple:
    """-> ({image path: [other evidence sets that record it]}, [notes]). Two sources, so that
    losing one does not blind the check: the registry beside the evidence roots, and every
    evidence set found up to SCAN_DEPTH levels below this evidence root's parent. A set counts
    whatever its own gate says and also when its case.json equals this one's (a copy is still
    another place that vouches for the image). Notes: registry rows that point at nothing."""
    me = os.path.realpath(evidence)
    found = dict((p, []) for p in files)
    notes = []

    def add(p, other):
        other = os.path.realpath(other)
        if other != me and other not in found[p]:
            found[p].append(other)

    doc = _common.read_json(_layout.image_registry(evidence), None)
    images = doc.get("images") if isinstance(doc, dict) else None
    if isinstance(images, dict):
        for p in files:
            for row in images.get(p) or []:
                if not (isinstance(row, dict) and row.get("evidence")):
                    continue
                other = os.path.realpath(str(row["evidence"]))
                if other == me:
                    continue
                if os.path.isfile(_layout.case_json(other)):
                    add(p, other)
                else:
                    notes.append("%s: the registry lists an evidence set made from this file at %s, and no "
                                 "evidence set is there now: it was moved, renamed or removed. Find out where "
                                 "it went before this file goes" % (p, other))
    sets, stopped = scan_evidence_sets(os.path.dirname(me), me)
    if stopped:
        notes.append("the search for other evidence sets below %s stopped after %d directories: sets beyond "
                     "that were not looked at" % (os.path.dirname(me), SCAN_MAX_DIRS))
    for sib in sets:
        case = _common.read_json(_layout.case_json(sib), None)
        if not isinstance(case, dict):
            continue
        try:
            theirs = set(_layout.image_files(case))
        except Exception:
            continue
        for p in files:
            if p in theirs:
                add(p, sib)
    return found, notes


def registry_problems(evidence: str, files: list) -> list:
    """intake.py init always writes the registry and notes that in case.json; a registry that
    is gone, unreadable or no longer lists this evidence set was removed or replaced."""
    case = _layout.load_case(evidence)
    reg = case.get("registry")
    if not isinstance(reg, dict) or not reg.get("written"):
        return []          # evidence set made before the registry existed: the sibling scan still runs
    path = _layout.image_registry(evidence)
    doc = _common.read_json(path, None)
    images = doc.get("images") if isinstance(doc, dict) else None
    if not isinstance(images, dict):
        return ["the registry of image files %s was written at intake and is now missing or unreadable: "
                "it is how other evidence sets made from the same image are found. Restore it or run "
                "intake.py init again on this evidence set with its re-hash option (which writes it again); "
                "do not delete meanwhile" % path]
    me = os.path.realpath(evidence)
    why = []
    for p in files:
        rows = images.get(p) or []
        if not any(isinstance(r, dict) and os.path.realpath(str(r.get("evidence") or "")) == me for r in rows):
            why.append("%s: the registry %s no longer lists this evidence set for the file; it was edited or "
                       "replaced. Run intake.py init again on this evidence set with its re-hash option to "
                       "write it again" % (p, path))
    return why


def other_root_problems(evidence: str, files: list) -> list:
    """Statements about other evidence sets that record the same image file. Each one needs the
    user's --ack-other-evidence-root, whatever that set's own gate says: a gate file there can
    be stale, and a copy of this set is still a second place that relies on the image.
    Seen: sets named in the registry, and sets up to SCAN_DEPTH levels below this evidence
    root's parent. A set under an unrelated directory whose registry row is gone is not seen
    (residual risk, stated in references/deletion-gates.md)."""
    why = []
    found, notes = other_roots(evidence, files)
    for p, roots in sorted(found.items()):
        for other in roots:
            why.append("%s: another evidence set records this file: %s. Deleting the file ends what that set "
                       "can still do with it (re-extraction, its own gate). Finish or discard that set first, or "
                       "pass --ack-other-evidence-root TEXT with the user's words" % (p, other))
    why.extend(notes)
    return why


def need_problems(res: dict, acks: dict, backup: str, others: list = ()) -> list:
    why = []
    if others and "--ack-other-evidence-root" not in acks:
        why.extend(others)
    if "--ack-legal-hold" not in acks:
        why.append("missing --ack-legal-hold TEXT: the user's statement that no legal, contractual or "
                   "privacy-law duty requires keeping the image, and who else holds a copy")
    if not backup and "--ack-single-copy" not in acks:
        why.append("missing --backup-path DIR (a verified copy of the evidence set on other storage) or "
                   "--ack-single-copy TEXT (the user accepts that the evidence set is the only copy)")
    for n in res["needs"]:
        label = ("--waive-row " + n["key"]) if n["type"] == gate.WAIVER else gate.ACK_FLAGS[n["key"]]
        if label not in acks:
            why.append("missing %s: %s" % (n["flag"], n["why"][0] if n["why"] else n["type"]))
    return why


def backup_problems(evidence: str, backup: str) -> list:
    e, b = os.path.realpath(evidence), os.path.realpath(backup)
    if not os.path.isdir(b):
        return ["--backup-path %s is not a directory" % backup]
    if b == e or b.startswith(e + os.sep) or e.startswith(b + os.sep):
        return ["--backup-path is the evidence set itself, inside it, or contains it; that is not another copy"]
    try:
        if _device(b) == _device(e):
            return ["--backup-path is on the same device as the evidence set: a copy on the same disk is lost "
                    "together with it. Copy the set to other storage, or give --ack-single-copy TEXT instead"]
    except OSError as x:
        return ["--backup-path cannot be examined (%s)" % (x.strerror or type(x).__name__)]
    why = []
    names = [(_layout.sums(e), _layout.sums(b)), (_layout.manifest(e), _layout.manifest(b))]
    if os.path.isdir(_layout.class_dir(e, "restricted")):
        names.append((_layout.restricted_sums(e), _layout.restricted_sums(b)))
    for mine, theirs in names:
        rel = os.path.relpath(mine, e)
        if not os.path.isfile(mine):
            why.append("the evidence set has no %s" % rel)
        elif not os.path.isfile(theirs):
            why.append("the backup has no %s" % rel)
        elif os.path.samefile(mine, theirs):
            why.append("the backup's %s is the same file as the evidence set's (a link, not a copy)" % rel)
        elif _common.sha256_file(mine) != _common.sha256_file(theirs):
            why.append("the backup's %s differs from the evidence set's" % rel)
    if not why:
        why.extend("backup: %s: %s" % (k, p) for k, p in verify.check_sums(b)[:20])
    return why


# --------------------------------------------------------------------------- evaluation shared by plan and run

def prepare(args) -> tuple:
    e = args.evidence
    res = gate.evaluate(e)
    case = _layout.load_case(e)
    recorded = set(_layout.image_files(case))
    hashes = verify.image_hash_state(e)
    gate_files = dict((f["path"], f) for f in res["files"])
    refusals = []
    if res["gate_id"] != args.gate_id:
        refusals.append("the gate id is now %s, not %s: the evidence set changed since that gate was run. "
                        "Run gate.py again and ask the user to confirm against the new id." % (res["gate_id"], args.gate_id))
    if not res["passed"]:
        for c in res["checks"]:
            if c["status"] == gate.FAIL:
                refusals.append("gate check %d (%s) failed%s" % (
                    c["n"], c["name"], ": " + c["detail"][0] if c["detail"] else ""))
    files = list(args.file)
    if len(set(files)) != len(files):
        refusals.append("a file is named more than once")
    refusals.extend(twin_problems(files, recorded))
    per_file = {}
    for p in files:
        per_file[p] = file_problems(p, recorded, hashes, gate_files, files)
        refusals.extend("%s: %s" % (p, w) for w in per_file[p])
    return res, hashes, gate_files, refusals, recorded


def describe(res: dict, files: list, hashes: dict) -> int:
    total = 0
    out("image files named for deletion:")
    for p in files:
        try:
            size = os.lstat(p).st_size
        except OSError:
            size = 0
        total += size
        out("  %s  %s (%d bytes)" % (p, human(size), size))
    out("space recovered: %s" % human(total))
    return total


def cmd_plan(args) -> int:
    e = args.evidence
    res, hashes, gate_files, refusals, recorded = prepare(args)
    out("gate %s: %s" % (res["gate_id"], "no check failed" if res["passed"] else "NOT passed"))
    describe(res, args.file, hashes)
    out("once these files are gone, this is no longer possible:")
    for line in LOST_FOR_GOOD:
        out("  - " + line)
    out("not collected (tell the user what and why):")
    for label, path in (("FAILED.tsv", _layout.failed(e)), ("SKIPPED.tsv", _layout.skipped(e)),
                        ("DELETED.tsv", _layout.deleted(e)), ("coverage-exclusions.tsv", _layout.exclusions_tsv(e))):
        out("  %-24s %d row(s)" % (label, len(verify.read_rows(path))))
    hits = verify.read_rows(_layout.hit_files_tsv(e))
    out("  %-24s %d file(s) hold a known indicator and were not collected when the sweep ran (04_sweep/"
        "hit-files-not-collected.tsv)%s" % ("sweep hit files", len(hits),
                                           ": " + "; ".join("%s %s" % (r.get("volume"), r.get("path"))
                                                            for r in hits[:5]) if hits else ""))
    for c in res["checks"]:
        if c["n"] == 12 and c.get("eligible") == 0:
            out("  re-extraction            compared nothing: no manifest row can be re-read from the image")
    rv = _common.read_json(_layout.review_json(e), None) or {}
    for f in rv.get("findings") or []:
        if isinstance(f, dict):
            out("  review finding %s (%s): %s" % (f.get("id"), f.get("severity"), f.get("status")))
    keep = [f["path"] for f in res["files"] if f["state"] == "present" and f["path"] not in args.file]
    if keep:
        out("image files that stay:")
        for f in res["files"]:
            if f["path"] in keep:
                out("  %s%s" % (f["path"], "" if f["deletable"] else "  (not deletable: %s)" % "; ".join(f["reasons"][:2])))
    out("the user must say, in their own words, in the current turn:")
    out("  --ack-legal-hold TEXT        no legal, contractual, partner or privacy-law duty to keep the image; who else holds a copy")
    out("  --backup-path DIR            a copy of the evidence set on other storage (verified by the script)")
    out("    or --ack-single-copy TEXT  the user accepts that the evidence set is the only copy")
    for n in res["needs"]:
        out("  %-28s %s" % (n["flag"], n["why"][0] if n["why"] else ""))
        for extra in n["why"][1:5]:
            out("  %-28s %s" % ("", extra))
    others = other_root_problems(e, args.file)
    for o in others:
        out("  %-28s %s" % ("--ack-other-evidence-root TEXT", o))
    for r in registry_problems(e, args.file):
        refusals.append(r)
    out("  --confirm-text TEXT          the confirmation block below, typed or pasted by the user, and nothing else")
    out("confirmation block (the user sends exactly these lines in their own message; any other wording is "
        "refused. An agent shows it and waits: it must not compose, complete or send the block itself, and an "
        "option or button the agent wrote is the agent's text, not the user's):")
    out("-----8<-----")
    out(expected_block(res["gate_id"], args.file))
    out("----->8-----")
    out("each acknowledgement is its own statement by the user, passed verbatim under its own option.")
    if refusals:
        out("as things stand `run` would refuse:")
        for r in refusals:
            out("  REFUSED: " + r)
        return 1
    out("nothing was deleted. Show this to the user, ask, and wait for their reply.")
    return 0


def mark_deleted(evidence: str, paths: list, gate_id: str) -> None:
    path = _layout.dependencies_json(evidence)
    doc = _common.read_json(path, None)
    entries = verify.dependency_entries(doc)
    now = _common.now_utc()
    for p in paths:
        if p in entries:
            entries[p]["deleted_at"] = now
            entries[p]["deleted_gate_id"] = gate_id
    _common.write_json_atomic(path, doc)


def cmd_run(args) -> int:
    e = args.evidence
    res, hashes, gate_files, refusals, recorded = prepare(args)
    acks, usage = gather_acks(args)
    refusals.extend(usage)
    refusals.extend(confirmation_problems(args.confirm_text, res["gate_id"], args.file))
    refusals.extend(registry_problems(e, args.file))
    others = other_root_problems(e, args.file)
    asked = asked_statements(res, others, args.backup_path)
    refusals.extend(ack_problems(acks, asked))
    refusals.extend(need_problems(res, acks, args.backup_path, others))
    if args.backup_path and not refusals:
        refusals.extend(backup_problems(e, args.backup_path))
    elif args.backup_path:
        out("note: --backup-path is verified once the other checks pass")
    if refusals:
        out("REFUSED. Nothing was deleted. Report these reasons to the user; do not work around them "
            "and do not delete by any other means:")
        for r in refusals:
            out("  - " + r)
        return 1
    order = [p for p in args.file if gate_files[p].get("role") != "companion"] + \
            [p for p in args.file if gate_files[p].get("role") == "companion"]
    describe(res, order, hashes)
    if not args.execute:
        out("DRY RUN: every check passed; the files above would be deleted. Nothing was deleted. "
            "Add --execute to delete (each file is hashed once more through an open descriptor, moved to a "
            "private name and removed only if that name is the file that was hashed).")
        return 0
    confirmation_sha = hashlib.sha256(args.confirm_text.encode("utf-8", "surrogateescape")).hexdigest()
    record = dict((label, {"asked": asked.get(label, ""), "answer": acks[label]}) for label in acks)
    if args.backup_path:
        record["--backup-path"] = os.path.realpath(args.backup_path)
    record["--confirm-text"] = args.confirm_text
    ack_cell = json.dumps(record, ensure_ascii=False, sort_keys=True)
    os.makedirs(_layout.gate_dir(e), exist_ok=True)
    _common.write_json_atomic(_layout.gate_json(e, res["gate_id"]), res)
    done, stopped = [], ""
    log = _common.TsvWriter(_layout.deletion_log(e), _layout.DELETION_LOG_COLUMNS, append=True)
    try:
        for p in order:
            rc = hashes[p]["recheck"]
            why, digest = remove_verified(p, rc, res["gate_id"])
            if why:
                stopped = "%s: %s" % (p, why)
                break
            # the hash computed on the descriptor of the file that was removed, not a copied value
            log.write({"when": _common.now_utc(), "path": p, "size": rc.get("size"), "sha256": digest,
                       "gate_id": res["gate_id"], "confirmation_sha256": confirmation_sha,
                       "acknowledgements": ack_cell})
            log.flush()
            os.fsync(log._f.fileno())
            done.append(p)
            out("deleted %s" % p)
    finally:
        log.close()
        if done:
            mark_deleted(e, done, res["gate_id"])
    out("deleted %d of %d file(s); log: %s" % (len(done), len(order), _layout.deletion_log(e)))
    if stopped:
        left = [p for p in order if p not in done]
        out("STOPPED: %s" % stopped)
        # a removal that was stopped is recorded too (logs/actions.tsv, subcommand `stopped`)
        _common.log_action(e, "delete_image.py", ["stopped", "--gate-id", res["gate_id"], stopped], 1)
        out("left untouched: %s" % ", ".join(left))
        out("The evidence set changed (dependencies.json), so the gate id is new: run gate.py and ask the user again.")
        return 1
    out("Record in the project's log: what was deleted, when, gate %s, and that this evidence set stands in for it."
        % res["gate_id"])
    return 0


class Once(argparse.Action):
    """An acknowledgement is given once, under its own option."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            parser.error("%s is given more than once" % option_string)
        setattr(namespace, self.dest, values)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="delete_image.py", allow_abbrev=False,
                                 description="Checked deletion of image files after the gate and the user's confirmation.")
    sub = ap.add_subparsers(dest="cmd")
    for name in ("plan", "run"):
        sp = sub.add_parser(name, allow_abbrev=False)
        sp.add_argument("--evidence", required=True)
        sp.add_argument("--gate-id", required=True)
        sp.add_argument("--file", action="append", required=True, metavar="FULLPATH")
        if name == "run":
            sp.add_argument("--confirm-text", required=True)
            for flag, _attr in ACK_OPTIONS:
                sp.add_argument(flag, action=Once, metavar="TEXT")
            sp.add_argument("--backup-path")
            sp.add_argument("--waive-row", action="append", metavar="ROW=TEXT")
            sp.add_argument("--execute", action="store_true")
    return ap


def main(argv=None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.cmd not in ("plan", "run"):
        ap.print_usage(sys.stderr)
        return 2
    # The git-tree guard protects repositories from evidence; it has no bearing on deletion.
    args.evidence = _layout.check_evidence_root(args.evidence, allow_git=True)
    try:
        return cmd_plan(args) if args.cmd == "plan" else cmd_run(args)
    except OSError as x:
        sys.stderr.write("error: %s: %s\n" % (type(x).__name__, x))
        return 2


if __name__ == "__main__":
    sys.exit(_common.logged_main("delete_image.py", main))
