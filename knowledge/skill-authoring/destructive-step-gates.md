---
type: Playbook
title: Gating a destructive step in a skill — lessons from vmdk-forensic-collector
description: >
  How to build a skill whose last step destroys its own input (here: deleting
  a disk image once the evidence is out): the gate is a script, not prose; the
  user's go-ahead is a fixed block they type, bound to one gate result;
  acknowledgements are accepted only when the gate asked for them; an
  independent review is bound to the evidence by hashes. Also what three
  review rounds kept finding, why the parsers are standard-library only and
  what that costs, and how to accept the skill on real inputs without letting
  any of them into the repository.
tags:
  - skill-authoring
  - destructive-operations
  - gates
  - review
  - forensics
  - vmdk-forensic-collector
sources:
  - resource: file:///Users/keng/Coding/gitkeng/skills-kengjudd/skills/vmdk-forensic-collector/references/deletion-gates.md
    title: The gate, the acknowledgements and the confirmation block as shipped in vmdk-forensic-collector 1.0.0
  - resource: file:///Users/keng/Coding/gitkeng/skills-kengjudd/skills/vmdk-forensic-collector/references/sources.md
    title: The skill's source register (every artifact row and format claim, with what was and was not opened)
  - resource: file:///Users/keng/Coding/gitkeng/skills-kengjudd/skills/vmdk-forensic-collector/scripts/selftest.py
    title: The self-test runner (seven test files, synthetic images only; 415 cases on 2026-12-20)
  - resource: https://nvlpubs.nist.gov/nistpubs/Legacy/SP/nistspecialpublication800-86.pdf
    title: NIST SP 800-86 — logical copy versus bit-stream image, message digests, file times (why a logical evidence set must say what it leaves behind)
  - resource: https://www.rfc-editor.org/rfc/rfc3227.txt
    title: RFC 3227 — notes and chain of custody (why every script run is logged with who, when and what)
  - resource: https://www.swgde.org/wp-content/uploads/2025/09/2025-08-05-Best-Practices-for-Computer-Forensic-Acquisitions-17-F-002-2.1.pdf
    title: SWGDE 17-F-002-2.1 — targeted collection and verification of acquisitions
  - resource: https://github.com/libyal/libvmdk/blob/main/documentation/VMWare%20Virtual%20Disk%20Format%20(VMDK).asciidoc
    title: libyal libvmdk — VMDK format (the container the stdlib reader implements, incl. known corruptions)
  - resource: https://raw.githubusercontent.com/libyal/libvshadow/main/documentation/Volume%20Shadow%20Snapshot%20(VSS)%20format.asciidoc
    title: libyal libvshadow — VSS format (shadow-copy stores the skill detects but does not parse)
  - resource: https://righteousit.com/2024/07/09/recovering-deleted-files-in-xfs/
    title: Hal Pomeranz — recovering deleted files in XFS (XFS is detected, not read, in 1.0.0; read from 1.1.0)
  - resource: https://docs.dissect.tools/en/latest/supported-targets.html
    title: Dissect — supported targets (the independent tool the cross-check step is written for; never exercised)
  - resource: https://agentskills.io/skill-creation/evaluating-skills
    title: Agent Skills — Evaluating skills (trigger, anti-trigger and behaviour cases)
generated:
  by: claude-code/claude-mythos-5-2
  at: "2026-12-20T10:06:02Z"
status: draft
---

# Gating a destructive step in a skill

`vmdk-forensic-collector` pulls evidence out of a disk image and then lets the
image be deleted. Everything below is what building it taught about a skill
whose final step cannot be undone. Related:
[/skill-authoring/validating-generated-artifacts.md](/skill-authoring/validating-generated-artifacts.md),
[/skill-authoring/init-project-lessons.md](/skill-authoring/init-project-lessons.md),
[/decisions/2026-11-08-eval-suite-layout.md](/decisions/2026-11-08-eval-suite-layout.md).

## Contents

- [The gate is a script](#the-gate-is-a-script)
- [The user's go-ahead is a typed block](#the-users-go-ahead-is-a-typed-block)
- [Acknowledgements only when asked](#acknowledgements-only-when-asked)
- [Bind the review to the evidence](#bind-the-review-to-the-evidence)
- [What three review rounds kept finding](#what-three-review-rounds-kept-finding)
- [Standard-library parsers and their price](#standard-library-parsers-and-their-price)
- [Accepting the skill on real inputs](#accepting-the-skill-on-real-inputs)
- [What is still untested](#what-is-still-untested)

## The gate is a script

Prose such as "only delete when everything is verified" does not survive a
long run: after context compaction the agent keeps a summary, and a summary
that says "verification passed" reads like permission. So the decision lives
in code. `gate.py` reads the evidence set, runs a fixed list of checks and
writes a result file whose id is a hash over its inputs; `delete_image.py`
recomputes that id itself and refuses when it differs. The skill body only
tells the agent to run the two scripts and to relay what they print.

Two details mattered:

- The gate never prints a word that reads as permission. A clean run ends
  with "no check failed; N acknowledgement(s) and the confirmation are still
  needed from the user". An earlier build printed `PASSED`, and a reviewer
  showed an agent quoting it as the go-ahead.
- The delete script does the whole destructive sequence itself and makes it
  safe against a file swapped in at the last moment: hash through an open file
  descriptor, rename to a marker name that carries the gate id, compare the
  inode again, then unlink. An interrupted run leaves the marker file, never
  half a decision.

What code cannot stop: an agent that fabricates the confirmation text, or one
that runs a plain `rm`. Those need the harness (a permission prompt on the
delete script and on `rm`), and the skill says so under its known limits.

## The user's go-ahead is a typed block

The confirmation is a fixed block: the word `DELETE`, the gate id, and the
full recorded path of every image file, one per line. The script compares it
exactly (only CR, spaces and tabs at line ends are stripped; path lines may
come in any order).

Earlier forms each failed a review:

| Form | How it failed |
|---|---|
| Any message containing "yes, delete" | Matched an instruction the user gave hours earlier, before any evidence existed |
| A sentence that had to contain the file names and the gate id | Substring match: a quoted status report from the agent satisfied it |
| The agent passes the user's sentence along | The agent "tidied" a near-miss into a match |

The rule that came out of it, stated in the skill: the block must arrive in
the user's own message in the current turn; the agent prints the block for
them to copy but must not compose, complete or repair what they send; a
subagent report, a compaction summary or an earlier approval is not a
confirmation.

## Acknowledgements only when asked

Some gate findings are not failures but need the user to accept a known gap
(no second-tool cross-check, files recorded by hash only, a volume that could
not be read, role lists that match files but were not applied). Each has its
own `--ack-*` flag, and the gate rejects a flag it did not ask for. Without
that rule an agent learns to pass every flag up front, and the acknowledgement
stops meaning anything.

A check that tried to prove the user really wrote the acknowledgement — by
looking for text "copied" from the gate output — was removed: it produced
false positives on non-English replies and proved nothing. A flag records
that the agent says the user accepted; the typed block is the only thing that
is checked.

## Bind the review to the evidence

The skill requires an independent review before the gate can come out clean.
The review record stores hashes of what the reviewer saw (manifest, listings,
verification results). Any later run that changes one of those — another
extraction, a new sweep — makes the review stale, and the gate says so. A
review that is only a "done" flag is satisfied by a review of something else.

## What three review rounds kept finding

Each round used fresh reviewers with no access to the earlier reviews, split
by angle (skill quality, adversarial, system administrator, forensic
examiner; later an adversarial pass on the gate and an evidence-correctness
pass on real output). The findings fall into a few classes worth checking in
any skill of this kind:

1. **Text matching used as authorisation** — substring and sentence
   confirmations, "copied acknowledgement" checks. Replace with exact
   comparison of a fixed block, or drop the check.
2. **State the gate never read** — sweep results, an unapplied role list, a
   second evidence folder for the same image, a hash the examiner computed
   and then recorded as "the sender's". Every file a stage writes is either a
   gate input or explicitly declared not to be.
3. **Files with no row** — content under the evidence folder that no manifest
   row names (two deleted names pointing at one record produced two copies and
   one row). The checksum step now fails on such orphans. The one exception is
   `.DS_Store`, which the examiner's file manager drops into any folder that
   was opened: it is left out of the checksums and reported as a note, unless
   a manifest row names it.
4. **Class decided by who selected the file** — a secret landed in the
   ordinary folder because a broader rule matched it first. Now a file that
   matches any secret row goes to the restricted folder, whichever rule
   selected it, and even against an explicit class option.
5. **"ok" for something unverifiable** — data read back from deleted records
   was reported as verified; it is now `unverified`, never `ok`.
6. **Results from an older build** — verification output produced by scripts
   that have since changed. The tool-version record is refreshed on every run
   so the evidence shows which build produced it.

Tests alone did not find these: each round's fixes shipped with passing tests,
and the next round still found a new instance of an old class.

## Standard-library parsers and their price

The scripts use only the Python standard library: no install step on an
examiner's machine, nothing fetched from a network, and the same behaviour on
every agent. The price is that every format is implemented by hand — VMDK
sparse and flat extents, MBR/GPT, LVM2 linear volumes, NTFS, ext2/3/4,
registry hive and event-log structure checks — and that the list stops there.

What 1.0.0 does **not** read: XFS, FAT, btrfs, shadow-copy stores, encrypted
volumes, deduplicated NTFS data. (1.1.0 reads XFS v4 and v5; how it was tested is in
[kernel-made filesystem fixtures](kernel-made-filesystem-fixtures.md).) The rule for all of them is the same: detect
it, say so, and raise a flag that blocks deletion of that image until the
user accepts the gap or another tool has covered it. A skill that silently
skips what it cannot parse would report full coverage of a disk it never
opened. A small unreadable volume is copied whole instead.

Artifact rows are sourced (the skill's `references/sources.md` names the page
each row came from and whether it was actually opened). The rows that find
private keys and credential stores are different: they are name heuristics
with no published source, they miss keys with neutral names and keys inside
archives, and they match look-alikes such as password dictionaries shipped
with a browser. They are marked as heuristics in the reference files.

## Accepting the skill on real inputs

The eval cases in this repository use one small synthetic image built by the
skill's own test builders. Acceptance on real images happened outside the
repository, read-only, stopping before the delete step, with the evidence
folder kept out of any git tree. Real runs found what synthetic fixtures did
not:

- an event-log chunk that is initialised but empty was reported as corrupt;
- registry hives need their transaction-log siblings collected with them;
- the probe's "state as of" time, read from a filesystem header, lagged the
  newest file by days — it is now provisional until the listing refines it;
- skipping the identify stage meant no role list was applied, and files a
  role list would have taken were never collected — the plan now reports what
  each unapplied list would match, and the gate asks about it;
- an image whose every filesystem is one the skill cannot read is refused
  cleanly, which is the correct outcome and worth an acceptance run of its own.

Nothing from those runs — names, addresses, paths, findings — is recorded
here or anywhere else in this repository.

## What is still untested

- The cross-check against an independent tool has never been run; every
  acceptance run recorded "no cross-check" and the gate asked the user about
  it.
- No real image used the streamOptimized container, NTFS deduplication or a
  snapshot chain; those paths are covered by synthetic tests only.
- No VMDK has been deleted through the skill outside the test suite.
- The eval cases added with 1.0.0 are recorded in `CHANGELOG.md` with the
  result actually obtained.
