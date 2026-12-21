# Findings, linking and recording

Contents: [Why the rules are strict](#why-the-rules-are-strict) · [Levels](#levels) ·
[Citing evidence](#citing-evidence) · [Time](#time) · [Not found](#not-found) ·
[Triage report](#triage-report) · [Linking to earlier incidents](#linking-to-earlier-incidents) ·
[Recording](#recording) · [Chain of custody](#chain-of-custody) ·
[Secrets in reports](#secrets-in-reports)

## Why the rules are strict

A wrong conclusion sends people to close the wrong hole, or to declare a
machine clean when it is not. After the image is deleted nobody can go back
and check. Write so that a reader can verify every statement from the evidence
set alone.

## Levels

Mark every factual statement:

- **Confirmed** — the record exists in the evidence set and says this. Cite
  it. Confirmed describes the record, not the event: log text can be supplied
  by an attacker, timestamps can be set, and a single artifact can be planted.
  Write "Security.evtx record N records a logon of X", not "X logged on".
- **Corroborated** — two or more independent sources agree (for example an
  event record and a filesystem time). Name both.
- **Inferred** — follows from confirmed facts plus reasoning. Say from what,
  and what else would explain the same facts.
- **Unknown** — say what evidence would settle it and whether this image could
  ever have held it.

A fact that came from the user or a project record and not from the image is
written "reported (not from the image)" with who said it.

Do not let a chain of inferences read as confirmed. Before reporting a count
or a key conclusion, open the source file again and check it. Content marked
`recovered-deleted:unverified` in the manifest and paths of deleted entries
with `path_ok = 0` or `inode_reused` are leads: never higher than inferred.

## Citing evidence

Each citation has two parts: where it is in the evidence set and where it came
from in the image.

`02_extract/files/d1p2/Windows/System32/winevt/Logs/Security.evtx` record 48213
(source `/Windows/System32/winevt/Logs/Security.evtx`, volume d1p2, MFT 91234)

For listing-only facts cite the listing file and row id. For sweep hits cite
`04_sweep/hits.tsv` and the offset. Never cite "the image" in general.

## Time

- Store and compare in UTC. State the machine's time zone, taken from the
  image, once at the top of the report, and give local time in brackets where
  it helps the reader.
- Say for each log type whether it writes local time or UTC, from
  [artifacts-windows.md](artifacts-windows.md) or [artifacts-linux.md](artifacts-linux.md).
- Access times are inferred evidence at best. Before using one, check whether
  the system updated access times at all (NTFS `NtfsDisableLastAccessUpdate`,
  mount options `noatime`/`relatime`), and remember that backups and scanners
  touch everything.
- NTFS: report `$STANDARD_INFORMATION` and `$FILE_NAME` times together. A
  creation time in `$SI` earlier than `$FN`, or zeroed sub-seconds, suggests
  the times were set by a tool; that is an inference to state, not a fact.
  The same pattern arises without tampering (archive extraction, copy tools
  that preserve times, moves between volumes). Never report timestomping from
  this alone.
- The as-of time is evidence of when the disk was last written (the newest
  timestamp found), not a hard bound. Say how it was derived, and how many
  timestamps lie after the intake time if any do.
- The guest clock's offset from true time is unknown from a dead image. Say
  so, and use hypervisor logs or network logs to bound it where they exist.
- An ext or XFS volume listed with `journal_replayed: false` shows the on-disk
  state without the last journalled changes. Say so when the newest minutes matter.

## Not found

"Not found" is a statement about a search, so give its scope:

- what was searched (which volumes, live files only or unallocated too)
- what could not be read (unreadable ranges, encrypted or unsupported volumes)
- what period the logs actually cover (first and last record)
- what an attacker could have removed (cleared logs, deleted files)

A list row that matched nothing is "absent at the default path", not "does not
exist": before writing "absent", check for a relocated path, a directory link,
a wrong mount mapping and an unreadable volume. Content that was never read
cannot be "not found": compressed and encrypted files are not swept, shadow
copies are not parsed, deduplicated files are not rebuilt, and a volume held
only as a raw copy was not examined at all.

No trace found does not mean not compromised. Say which it is.

## Triage report

Use `assets/templates/triage-report.md`. It is a first triage, not the full
analysis: machine identity, image facts and limits, what was collected, what
was not collected and is lost with the image, what stands out (unexpected
accounts, persistence, files in the incident window, indicator hits, signs of
log removal), and open questions. Keep deep analysis for a separate task; mark
leads as leads. Take counts from `MANIFEST.tsv`, `FAILED.tsv`, `SKIPPED.tsv`
and `DELETED.tsv`; do not estimate. The section "Not collected and lost with
the image" stays in every report, even when the answer is short.

## Linking to earlier incidents

If the project has incident records, a machine register or an indicator list,
read its index first and open only what this machine relates to.

Compare, in both directions:

- indicators (IPs, file names, paths, ports, accounts, hashes)
- source and destination of connections seen in logs
- time ranges, after converting to UTC
- file hashes of tools and payloads

Report as a table (`assets/templates/links-table.md`):

| Kind | What it shows | Requirement |
|---|---|---|
| Match | the same thing seen on both sides | cite evidence on **both** sides |
| Contradiction | this image disagrees with an earlier conclusion | cite both; do not silently pick one |
| Answer | an open question about another machine that this image settles | cite the question and the evidence |

A similar name or an overlapping time alone is an inference. Earlier records
can be wrong: when this image contradicts one, say so plainly and let the user
decide which stands.

## Recording

- With a project knowledge base: follow its own maintenance rules and format.
  Typical outputs are a record for this machine and incident, an updated row in
  the machine register, a log entry, and gaps opened or closed. Show the user
  the draft before changing an existing record.
- Without one: leave everything in `E/05_report/` and tell the user where it is.
- After a deletion: record what was deleted, when, the gate id, and which
  evidence set replaces it.
- Mark each stage when its file exists; the full `intake.py stage` commands
  are in workflow.md. Each stage needs its own file in `05_report/` (for
  example `links.md`, `live-checks/README.md`, `record.md`). The gate checks
  them.

## Chain of custody

After deletion the evidence set is the only evidence, so it must show who
handled what, when and how. The scripts keep most of it; the report points at
it and fills the human part:

- **Who and how acquired**: `case.json` `custody.examiner` and
  `custody.acquisition` (who exported the disk, with what, from a running or
  powered-off VM, when, how it reached this machine) and `provenance`. These
  come from the user at intake; an empty field is written as unknown, never
  guessed.
- **Source hash**: whether the sender gave one (`--expected-sha256`) and who
  supplied it (`--hash-source`, kept in `case.json` `expected_sha256[].source`).
  Without it, the intake hash proves only that the file did not change after
  arrival. A hash computed on this machine is not a source hash.
- **Hashes**: `00_image/image-hashes.tsv` (intake and every re-check) and the
  `SHA256SUMS` files.
- **Tools**: `00_image/tool-versions.tsv` holds the hash of every script,
  module and artifact list that worked on the set; more than one row for a
  file means the skill changed between runs, which the report states.
- **Every action**: `logs/actions.tsv` (time, script, arguments, exit code,
  OS user), and `07_gate/deletion-log.tsv` with the user's texts verbatim.
- **Where the set lives** and where its backup is, and whether either
  filesystem is encrypted: ask the user and write it in the report.

## Secrets in reports

Reports, knowledge-base entries and chat never contain secret values. Refer to
a secret by the file and line where it sits, and say what kind it is ("a
database password in clear text"). Files outside `restricted/` can still hold
secrets (command lines in logs, tokens in web logs, connection strings in
application logs): mask anything credential-shaped when quoting, for example
`password=<masked>`.
