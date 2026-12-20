# Triage: <machine> — image as of <UTC time>

Status: draft · Evidence set: `<evidence root name>` · Written: <date>
Machine time zone: <zone from image, with the file it was read from>
Incident window used: <start> to <end> UTC (<who set it>)
Examiner: <from case.json custody> · Acquisition: <who exported it, how, when; or unknown>

Every row needs a level (confirmed, corroborated, inferred, unknown) and an
evidence cell with two parts: the path in the evidence set and the source path
in the image. A fact with no evidence is written `unknown` with what would
settle it; a fact that came from the user or a project record and not from the
image is written `reported (not from the image)` with who said it. Do not fill
a cell from the folder name, the file name or general knowledge. Delete rows
that do not apply, but keep every numbered section.

## 1. Machine

| Fact | Value | Level | Evidence |
|---|---|---|---|
| Hostname | | | |
| OS and version | | | |
| Patch level / last update | | | |
| Roles and main applications | | | |
| IP addresses | | | |

## 2. Image

- Files, sizes, SHA-256: see `00_image/image-hashes.tsv`
- Type and completeness per disk; unreadable ranges:
- Volumes (id, filesystem, readable or not):
- As-of time, how it was derived, and how it compares with the incident window:
- ext volumes listed without journal replay; timestamps dated after intake:
- Limits that affect every statement below:

## 3. What was collected

| Priority | Rows extracted | Absent | Failed | Skipped | Size |
|---|---|---|---|---|---|

Counts come from `MANIFEST.tsv`, `FAILED.tsv`, `SKIPPED.tsv`, `DELETED.tsv`; do not estimate.
Count files read back from deleted records (`recovered-deleted:unverified`,
structure result `unverified`) on their own line: they are leads, not collected evidence.

Failed, skipped, hash-only and excluded items the reader should know about:

## 3a. Not collected and lost with the image

Say for each whether it applies to this machine and what is known about it:

- unallocated space, file slack and directory-index slack (only swept for the listed indicators)
- Volume Shadow Copies (store files copied raw, snapshots not read)
- deduplicated or placeholder files whose content was not in the file
- content of deleted files that could not be read back
- files outside the incident window that no list row matched
- window files kept only as hashes
- volumes held only as raw copies, and anything unreadable or encrypted
- extended attributes; named streams over 1 MiB

## 4. What stands out

One entry per item. Level is confirmed, corroborated, inferred or unknown.
"Confirmed" describes the record: write what the record says, not that the
event happened.

| # | Time (UTC) | What | Level | Evidence (set path + source path) |
|---|---|---|---|---|

## 5. Searched and not found

| Looked for | Scope searched | Could not read | Log coverage |
|---|---|---|---|

## 6. Open questions

| Question | What would answer it | Can this image answer it |
|---|---|---|

## 7. Next steps proposed

Each step names the finding number in section 4 or the question in section 6
it follows from. Analysis tasks, checks for live machines, credentials to
rotate (by name and location, never by value).
