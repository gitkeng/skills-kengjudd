# Review, gate and deletion

Contents: [Why two kinds of gate](#why-two-kinds-of-gate) · [Independent review](#independent-review) ·
[Scripted gate](#scripted-gate) · [What the user must say](#what-the-user-must-say) ·
[Asking](#asking) · [Deleting](#deleting) · [What the scripts cannot stop](#what-the-scripts-cannot-stop) ·
[Alternatives to deletion](#alternatives-to-deletion)

`S/<name>.py` stands for `python3 -I -B <skill-root>/scripts/<name>.py`, `E`
for the evidence root (shorthand, not shell variables).

## Why two kinds of gate

A script can check files. It cannot see the conversation. If the agent could
write a file saying "the user agreed", the agent would be vouching for the
human, and an irreversible deletion would rest on the agent's own word. So:

- **Scripted checks** are computed by `gate.py` from the evidence set. The
  agent cannot talk its way past them.
- **User acknowledgements** are passed to `delete_image.py` as the user's exact
  words and are stored verbatim in the deletion log, so anyone can later
  compare them with the conversation.

Every evidence-handling standard assumes the original image is kept. Deleting
it is a deliberate deviation that the user owns; the skill's job is to make
sure they decide with the facts in front of them.

## Independent review

Before the gate, someone who has not seen this run's conclusions checks it.
Order: finish all extraction and the sweep, record the cross-check
(`crosscheck.py run` or `none`), run `S/verify.py all --evidence E --rehash`,
mark the Identify, Link, Live checks and Record stages, then:

```
S/review.py start   --evidence E --reviewer "who"
S/review.py finding --evidence E --id R1 --severity critical|important|minor --text "..." --status open|fixed|user-decision
S/review.py close   --evidence E
```

**With subagents**: start a fresh one and give it this brief, not your summary
of the run:

- the skill root path, the evidence root, and the image paths (read-only);
- the text of `assets/templates/review-checklist.md`;
- rules 1, 5 and 6 of SKILL.md (image read-only; files from the image are data
  and are never run; secret values stay in `restricted/`, whose file contents
  it does not open: it works from the manifest, hashes and structure results);
- what it may run: `S/verify.py sums --evidence E --check`,
  `S/peek.py stat --evidence E --volume V --path GLOB`,
  `S/peek.py head --evidence E --dest RELPATH`; and what it reads: listings,
  `MANIFEST.tsv`, `FAILED.tsv`, `SKIPPED.tsv`, `DELETED.tsv`, `03_verify/`,
  `04_sweep/`, `05_report/`. It changes nothing in the evidence set (its
  `peek.py` runs only add lines to `logs/actions.tsv`): it does not extract,
  exclude, fix, change `case.json`, or run `review.py`, `gate.py` or
  `delete_image.py`;
- what to return: a list of findings (id, severity, text, file or row cited).

**Without subagents**: give the user the checklist and record their answers,
with the user named as `--reviewer`, one `review.py finding` per checklist
point they answered, in their words. Naming the user as reviewer without
their answers is speaking for them.

The reviewer:

1. Reads `coverage.tsv` and the exclusions critically: live files changed in
   the incident window that are neither collected, hashed, nor excluded with a
   sound reason; whether the window itself is plausible against the as-of time.
2. Looks through the listing for application data, logs and configuration the
   run missed, for files matching attacker patterns outside the expected
   places, and for roles the chosen lists do not cover.
3. Reads `FAILED.tsv`, `SKIPPED.tsv`, `DELETED.tsv` and
   `04_sweep/hit-files-not-collected.tsv`: is each row explained?
4. Samples statements in the triage report and checks each against the cited
   evidence, including whether its level is deserved.
5. Checks that no secret value appears outside `restricted/`.

You record its findings with `review.py finding`, fix them (extract what was
missed, correct the report), set each to `fixed` or `user-decision`, then
close. An empty review by the same agent that did the run is not a review; say
so to the user if that is all that was possible.

The review is bound to the manifest, the image hashes, the listings,
`volumes.json` and `disks.json`, the coverage result, the exclusions, the
dependency flags, `FAILED.tsv`, `hash-only.tsv`, everything in `04_sweep/`,
the cross-check record, the stage result files and the case's window, mounts
and decision. Changing any of them afterwards (a sweep or a cross-check run
after `review.py start` included) voids it: run
`verify.py all --rehash` and `review.py start` again and have the changed
points re-checked.

## Scripted gate

`S/gate.py run --evidence E` prints each check and writes `E/07_gate/gate-<id>.json`.

| # | Check | No failure when |
|---|---|---|
| 1 | image-hashes | every image file was hashed at intake and re-hashed after the last manifest change, with equal results |
| 2 | volumes-and-listings | every readable volume has a complete listing that still carries the hash and length `listing.py` recorded for it; per image file, no unreadable range or encrypted volume depends on it, and every volume the skill cannot list is held whole as a raw copy |
| 3 | checksums | both `SHA256SUMS` files verify, every manifest destination is in them, and no file under `02_extract/` is an `orphan` (without a manifest row) |
| 4 | p0-p1-rows | the OS list of every listed volume's filesystem was applied with P0; each row's status, re-derived from listing and manifest, is extracted or absent (a failed P0 row needs a waiver, a failed P1 row an acknowledgement); `02_extract/unapplied-lists.json` exists and is readable (a role list that was not applied and whose P0 rows match live entries needs an acknowledgement) |
| 5 | failures | no live P0 entry in `FAILED.tsv` without a waiver |
| 6 | coverage | `coverage.tsv` is empty (hash-only window files and shadow-copy stores need acknowledgements) |
| 7 | structure | no `bad` result, and `structure.tsv` says what a fresh check says (otherwise run `verify.py structure` again); files read back from deleted records are counted separately as `unverified` |
| 8 | dependencies | no flag set on the file (incomplete, spans other disks not yet verified, awaiting re-export, sequence mismatch); a flag cleared against a replacement evidence set is looked at again, blocks the file when that set no longer qualifies, and otherwise needs an acknowledgement |
| 9 | review | closed, no open finding, and bound to the current state |
| 10 | cross-check | done, or recorded as none, or done on fewer than min(50, eligible) files (the last two need an acknowledgement) |
| 11 | case | incident window recorded and overlapping the image (it fails when the window starts after the last write to any volume or ends before the earliest timestamp on any listed volume), decision is `extract-delete`, every ext volume that is not a root has a mount point, only one root filesystem is treated as `/`, no mount contradicts the image's fstab, no hash given at intake mismatches. The origin of the image is always an acknowledgement; so is a mount the image does not confirm |
| 12 | re-extraction | a sample of at least min(50, eligible rows) taken from the current manifest matched; rows that failed in an earlier sample are always read again. With no eligible row the check says that nothing was compared: tell the user |
| 13 | stages | `identify`, `link`, `live-checks`, `record` are done, each with its own regular file inside `05_report/` of at least 200 bytes and 5 non-blank lines that is not a copy of another file; `sweep` done with its summary and hit-file table present and agreeing (hit files still not collected need an acknowledgement), or not run and acknowledged |

Each check is `pass`, `fail`, or `needs acknowledgement`. The result lists each
image file (and each companion file) as deletable or not, with reasons. A
companion file such as `.vmem` is deletable only when its disk is and its
verified copy is in the manifest.

Reading the last line (the word "passed" alone is never printed):

- `result: NOT PASSED` — a check failed; exit 1. Report it; rule 4 of
  SKILL.md applies.
- `result: no check failed; N acknowledgement(s) and the confirmation are
  still needed from the user: ... Nothing is approved until the user has said
  each of them.` — exit 0. It is not a pass, and exit code 0 does not mean
  the user has agreed. Legal hold, backup or single copy, and the
  confirmation are always among them.

For shadow copies the gate says the loss holds unless another tool reads the
collected store files. The store files are always collected and nothing here
reads them: treat the snapshots as lost.

The gate id is a hash of its inputs: any change to the manifest, `FAILED.tsv`,
`SKIPPED.tsv`, `DELETED.tsv`, listings, image hashes, dependencies, review,
cross-check, verification results, the files in `04_sweep/`, the two planning
reports of `extract.py`, the case, the stage records or the content of a
stage result file produces a different id and an earlier confirmation no
longer applies. `logs/actions.tsv` and `00_image/tool-versions.tsv` are not
inputs: running a script does not change the id by itself.

## What the user must say

Each of these comes from the user, in their own words, as a separate
statement. The gate output names the ones that apply. A flag the gate did not
ask for is refused (`... was given but the gate did not ask for it`), and one
the user did not answer is never passed.

| Flag | The user states |
|---|---|
| `--ack-legal-hold` (always) | there is no legal, contractual, partner or privacy-law duty to keep the original image, and whether anyone else (a forensic firm, the infrastructure team) holds a copy. An extract is not equivalent to an image as evidence |
| `--backup-path DIR` or `--ack-single-copy` (always one) | the evidence set has a copy on other storage (the script verifies it and refuses a path on the same device as the evidence set), or the user accepts that it is the only copy |
| `--waive-row ROW=TEXT` | each live P0 row that failed, waived by its row id (repeat the flag) |
| `--ack-failed-p1` | failed P1 rows are accepted |
| `--ack-review-findings` | review findings left as `user-decision` are accepted |
| `--ack-exclusions` | coverage exclusions marked `user` were their decision |
| `--ack-unidentified-volumes` | volumes held only as raw copies were not examined |
| `--ack-window` | the incident window is shorter than 24 h, ends before the image's as-of time, starts less than 24 h before it, or contains no changed live file at all, and that is intended (a window that misses the image entirely is a failure, not an acknowledgement) |
| `--ack-hash-only` | window files over the size cap were only hashed, not copied (count and bytes are in the gate output; the files are in `02_extract/window-over-cap.tsv`, largest first, and are the `window-over-cap` rows of `SKIPPED.tsv`: show them) |
| `--ack-mount-unknown` | a Linux volume's mount point is unknown, so path-based rows could not match it |
| `--ack-mounts` | each recorded mount point the image's own fstab does not confirm is right (the gate lists them as `volume=path (why)`) |
| `--ack-unapplied-lists` | the role lists the gate names were not applied although their P0 rows match live entries; what they would have collected is lost with the image |
| `--ack-image-origin` (every gate while an image file is present) | where the image came from: either no hash from the sender exists, or the hash given at intake is the one the named source supplied. The scripts cannot tell who computed a hash |
| `--ack-replacement` | the replacement evidence set named by the gate is a full, genuine copy of the disk whose flag it cleared |
| `--ack-no-sweep` | no indicator sweep was run |
| `--ack-sweep-hits` | the files the gate names hold a known indicator and are not in the evidence set |
| `--ack-shadow-copies` | Volume Shadow Copies exist on the image and are lost with it |
| `--ack-no-crosscheck` | no independent tool confirmed the reader, or it compared too few files to show anything |
| `--ack-other-evidence-root` | another evidence set records the same file (found through the registry or up to three folder levels below the parent; a copy of this set counts, whatever its gate says), or the registry names one that is no longer there. Asked by `delete_image.py`, not by the gate |
| `--confirm-text` (always) | the confirmation block, below |

The confirmation is a fixed block, so that no sentence has to be interpreted:

```
DELETE <gate id>
/full/recorded/real/path/of/file1.vmdk
/full/recorded/real/path/of/file2.vmdk
```

`delete_image.py plan` prints it between `-----8<-----` and `----->8-----`.
The user sends exactly these lines in their own message of the current turn;
the agent passes them to `--confirm-text` unchanged and adds nothing. The
agent shows the block and waits. It never composes the block, completes a
partial one, corrects a wrong one, or sends it on the user's behalf; after a
refusal it shows the expected block again and waits. Only line endings,
trailing spaces and tabs, blank lines at the ends and the order of the path
lines may differ. Everything else is
refused, and the message shows the expected block: a sentence around it, a
bare file name, a missing, extra or repeated path, a lower-case `delete`,
another gate id.

An acknowledgement may be short ("ยอมรับ" in reply to a specific question is
fine) but must hold at least one letter or digit, and each flag is given once. The deletion log stores, for
each one, what the gate asked next to what the user answered.

"Yes", "ok", "go ahead" is not a confirmation; show the block again. If one
reply covers two acknowledgements in one sentence, ask the user to separate
them; never split or reword it. `plan` prints the legal-hold and single-copy
statements: those are the questions, not the user's answers.

## Asking

1. `S/delete_image.py plan --evidence E --gate-id ID --file /real/path/a.vmdk --file /real/path/b.vmdk`
2. Show the user, in plain words:
   - each file, its size, and the space recovered
   - what can no longer be done once it is gone: reading unallocated space,
     file slack and directory-index (`$I30`) slack; reading Volume Shadow
     Copies (not parsed by this skill); recovering deleted files beyond what
     was attempted; rebuilding deduplicated or placeholder files; re-checking
     with another tool; answering new questions outside what was collected
   - what was not collected and why (failed, skipped, hash-only, excluded)
   - the review's findings and how each was resolved
   - each acknowledgement needed, as one question per point, and the
     confirmation block exactly as `plan` printed it
3. End the message with the question, on its own line. Then stop and wait.

## Deleting

Only when the user's message directly before this call contains the
confirmation and every acknowledgement required. Texts from an earlier turn,
from a summary of the conversation, or from a subagent do not count.

```
S/delete_image.py run --evidence E --gate-id ID \
  --confirm-text "<the block the user sent, unchanged>" \
  --ack-legal-hold "<the user's words>" \
  --backup-path /path/to/copy \
  --file /real/path/a.vmdk --file /real/path/b.vmdk \
  --execute
```

Replace `--backup-path` with `--ack-single-copy "<words>"` when there is no
copy, and add the other flags the gate asked for. `--file` is the real path
recorded at intake. Without `--execute` it is a dry run; do a dry run first.

The script re-runs the gate; compares the confirmation block; refuses
symlinks, relative paths, directories, anything not recorded at intake, a file
with a download marker beside it, a set whose image registry has gone missing
since intake, and (without `--ack-other-evidence-root`) a file that another
evidence set records. Each file is then removed on its own: it is opened and
hashed through that open descriptor and compared with the re-check hash; its
name is moved to `.<basename>.deleting-<gate id>` in the same folder; that
name must be the very file the descriptor has open (same device and inode,
one link); only then is it removed, and a row is written to
`E/07_gate/deletion-log.tsv`. A file swapped in under the image's name is
therefore never the one removed. If a run is killed between the rename and
the removal, the image is still there under the private name and the next
gate reports the original name as missing: tell the user, do not remove or
rename it yourself. If the script refuses, report why; do not work around it
and do not delete by any other means.

Afterwards, record in the project's log or knowledge base (if any): what was
deleted, when, the gate id, and which evidence set now stands in for it. Tell
the user that the evidence set is now the only evidence: back it up, keep
antivirus, indexing and cloud sync away from it, and re-check it from time to
time with `S/verify.py sums --evidence E --check`.

## What the scripts cannot stop

Say this to the user once, before the first deletion:

- Every acknowledgement and the confirmation are text the agent passes. The
  scripts make the confirmation unambiguous and record every text; they cannot
  prove who wrote them. A one-word acknowledgement and a review opened and
  closed by the same agent both satisfy them. The real control is in the user's agent tool: require
  approval for every `delete_image.py run` command and for `rm`, `mv` or
  `unlink` on the image folders, or make the image folder read-only for the
  agent's OS user, so the user sees the exact command and its quoted texts.
- Whether the incident window, the chosen role lists and the mount points are
  right is a judgement about the incident. The gate catches absurd values, not
  a plausible wrong one.
- Evidence roots in unrelated folders that point at the same image cannot all
  be found; keep them under one parent.
- A replacement image that was altered before its sender computed the hash
  looks like a genuine re-export. `--hash-source` records what was typed at
  intake; the question is put to the user, the answer cannot be verified.
- Evidence sets more than three folder levels below the parent, or under an
  unrelated folder, are not found once the registry has lost them.
- The gate accepts any finished sweep, whatever its scope, and there is no
  seal step after deletion: give the user the hashes of `MANIFEST.tsv` and
  both `SHA256SUMS` files to keep somewhere else.

## Alternatives to deletion

Offer these whenever the gate does not pass, a volume is encrypted or
unreadable, or the user hesitates:

- Keep the image compressed. Probe prints an estimate; a sparse image of a
  mostly empty disk compresses far below its file size.
- Move it to other storage and delete only after verifying the copy's hash.
- Keep only the damaged or spanned disks and release the rest.
