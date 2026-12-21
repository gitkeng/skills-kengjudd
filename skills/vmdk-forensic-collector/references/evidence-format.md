# Evidence set format

Contents: [Layout](#layout) · [Listing columns](#listing-columns) · [Manifest columns](#manifest-columns) ·
[Notes and reasons](#notes-and-reasons) · [Destination paths](#destination-paths) ·
[Artifact lists](#artifact-lists) · [General conventions](#general-conventions)

## Layout

One evidence set per machine per intake. Root is chosen by the user/agent
(`<somewhere>/<machine>-<YYYYMMDD>/`); scripts take it as `--evidence <root>`.
Directories are mode 700 and files 600 throughout.

```
case.json                 schema_version, machine{name,ips,roles,os,hostname,timezone}, provenance,
                          custody{examiner,acquisition}, incident_window{start,end,note},
                          budget_bytes, decision, mounts{vol:prefix}, mounts_unknown[vol],
                          created, disks[], image_files[], registry{written,path},
                          expected_sha256[{file, expected, actual, match, source, recorded}]
                          (source = --hash-source: who supplied the hash, as typed at intake)
                          image_files[]: path (real path), role (descriptor|extent|parent|companion),
                          disk_index, given_path (what was typed, when it came through a link)
progress.json             {schema_version, stages:{<stage>:{status,started,finished,artifacts[],note}}}
                          status: running while a script works, done when it finished (a stage
                          left running was interrupted). Stages: intake, probe, listing, identify,
                          extract, sweep, verify, link, live-checks, record, review.
                          identify, link, live-checks, record are set by `intake.py stage`; their
                          artifact is a regular file in 05_report/ of at least 200 bytes.
                          stages.extract.artifacts also holds "list:<name>" for every list applied
logs/
  actions.tsv             when, script, subcommand, argv (JSON list, verbatim), exit, user
                          one row per run of an entry script: the case's action log
00_image/
  image-hashes.tsv        path, size, mtime_ns, sha256, hashed_at, phase(intake|recheck)
  disks.json              {disks:[info + integrity() + identity{mbr_signature}], summary:{}}
  volumes.json            {volumes:[id, kind, fstype, size, supported, notes, backing, meta, fs_info, as_of]}
                          ids: d<n>p<i> partition, d<n>gap<i> gap, d<n>lost<i> filesystem found
                          without a table, d<n> whole disk, lvm:<vg>/<lv>
  dependencies.json       per image file: needed_by[], siblings[], flags{incomplete, encrypted,
                          unsupported_fs, spans_other_disks, seqno_mismatch, awaiting_reexport},
                          reasons, cleared_by{<flag>:{evidence, image_hashes_sha256, hash_sources,
                          matched[], ...}}
  tool-versions.tsv       file, sha256, version. Written at intake (every script and artifact list);
                          every later run of an entry script adds the scripts, modules and lists it
                          used whose (file, sha256, version) is not there yet, and a `python` row
                          (no hash, version = interpreter). Rows are never removed: several rows
                          for one file mean several builds worked on the set, oldest first;
                          logs/actions.tsv says when. Not a gate or review input
01_listing/
  <vol>.listing.tsv       unified columns (below)
  <vol>.listing.json      entries_total, live, deleted, in_use_expected, unreadable_ranges, complete(bool),
                          generated, newest_time, as_of_rule_applied, dated_entries, intake_time,
                          entries_dated_after_intake; on ext and XFS with needs_recovery also
                          journal_replayed (false) and journal_note; on XFS log_state
                          (clean|dirty|empty|unknown)
02_extract/
  files/<vol>/<path>              ordinary extracted files
  restricted/<vol>/<path>         anything that can hold credentials or key material
  restricted/_companions/<name>   VM memory and state files copied from beside the image
  quarantine/<vol>/<path>         attacker tools, web shells, payloads (name + ".quarantine")
  raw/<vol>/<name>                non-file data: $MFT, $LogFile, $UsnJrnl_$J, journal, swap, pagefile,
                                  boot sectors, gaps; sparse objects have a <name>.runs.tsv sidecar
  raw/<vol>/volume.bin            a whole volume the skill cannot list (row "unsupported-volume")
  raw/<vol>/carve/                windows around sweep hits in unallocated or raw space
  hash-only.tsv                   volume, id, path, size, sha256, row   (hashed, not copied)
  window-over-cap.tsv             volume, id, path, size, mtime, row   (live window files above
                                  --window-max-size, largest first; written by extract plan / run
                                  with --window, also when empty)
  unapplied-lists.json            {<role list>: {matches, rows:[{row, pattern, matches}]}} for every
                                  shipped role list no run has applied: live entries its P0 rows
                                  would match. Written by every list / window run of extract.py
                                  (a plan leaves both reports alone once SHA256SUMS exists)
                                  Every other file under 02_extract/ is the destination of a manifest
                                  row or its .runs.tsv sidecar; anything else is an orphan and fails
                                  (except a Finder .DS_Store no row names: ignored, noted)
                                  `verify.py sums` and gate check 3
MANIFEST.tsv              below
FAILED.tsv                live entries that should have been extracted and were not (blocks deletion;
                          see General conventions)
DELETED.tsv               deleted records matched by a pattern or dated in the window (does not block)
SKIPPED.tsv               skipped by design (over size cap, over budget, link target not found) with reason
SHA256SUMS                sha256sum format, every file under 02_extract/ except restricted/
02_extract/restricted/SHA256SUMS
03_verify/
  structure.tsv           dest, kind, result(ok|bad|unverified|skipped), detail
                          unverified = read back from a deleted record. Details include
                          `empty chunk (initialised, never written to): N` and
                          `dirty hive; no transaction log exists on the volume`
  reextract.tsv           volume, id, path, manifest_sha256, reextract_sha256, match
  reextract.json          sample size, seed, manifest hash the sample was taken from, eligibility (the
                          rule: live files read from their own data stream; others are skipped)
  coverage.tsv            volume, id, path, size, times_in_window, reason   (must end up empty)
  coverage-summary.json   per volume: counts, incl. hash_only and hash_only_bytes
  coverage-exclusions.tsv volume, path, reason, decided_by(rule|user), recorded_at
  crosscheck.json         {tool, version, per_volume:[{volume, files_compared, mismatches, note}], status(done|none)}
04_sweep/
  indicators.tsv          kind(ip|name|path|account|port|hash|string), value, source   (copy of the input)
  hits.tsv                indicator_index, volume, where(file|unallocated|raw), id, path, offset, count
  hit-files-not-collected.tsv   volume, id, path, indicators, hits   (paths only; rewritten by every run)
  sweep-summary.json      what was searched and not searched, hit_files, hit_files_not_collected
  carve-summary.json
05_report/                triage.md, links.md, indicators.json, live-checks/   (written by the agent)
06_review/
  review.json             reviewer, status, findings[{id,severity,text,status}], and the hashes it is bound
                          to: manifest, image hashes, coverage, exclusions, dependencies, case,
                          failed_sha256 (FAILED.tsv), stages_sha256 (stage result files),
                          sweep_sha256 (04_sweep/), listings_sha256, inventory_sha256
                          (volumes.json, disks.json), crosscheck_sha256, hash_only_sha256
07_gate/
  gate-<id>.json          result per check, inputs' hashes, gate id, per-file verdict, acknowledgements needed
  deletion-log.tsv        when, path, size, sha256, gate_id, confirmation_sha256, acknowledgements
                          acknowledgements is JSON: {"<flag>": {"asked": "...", "answer": "..."},
                          "--backup-path": "<real path>", "--confirm-text": "<the block, verbatim>"}
```

Outside the set, in its parent folder: `.vmdk-forensic-collector-images.json`
(`{schema_version, images:{<real path>:[{evidence, sha256, registered}]}}`),
which ties each image file to the evidence roots that cover it. `case.json`
records that it was written; if it is missing later, deletion is refused.

## Listing columns

`volume, id, seq, state, type, path, path_ok, size, alloc_size, mode, uid, gid, mtime, atime,
ctime, crtime, fn_mtime, fn_atime, fn_ctime, fn_crtime, dtime, streams, flags, other_paths`

- `other_paths`: further names of the same record (NTFS hard links), joined with `|`. Pattern
  matching tests `path` and every entry of `other_paths`.
- NTFS extension records are listed (flag `extension`) so in-use totals reconcile; they are never
  extraction targets.
- `id` = MFT record number or inode number. `seq` = MFT sequence (empty on ext).
- `state` = `live` | `deleted`. `type` = `file|dir|link|other`.
- NTFS: `mtime/atime/ctime/crtime` are `$STANDARD_INFORMATION` (ctime = MFT-changed);
  `fn_*` are `$FILE_NAME`. ext: `ctime` = inode change, `crtime` = creation (ext4), `dtime` = deletion.
- `path_ok` = `0` when the path of a deleted entry is not trustworthy.
- One row per MFT record / per directory entry. ext inodes with no directory entry are
  listed with path `/<orphan>/<inode>`.
- `flags` worth knowing: `inode_reused`, `dup_of_live` (deleted ext entries that no longer
  describe the file they name); `wof` (CompactOS-compressed, flagged, not decompressed);
  `reparse` and `reparse:<tag as 8 hex digits>` on every reparse point (`80000013`
  deduplicated, `9000001a` cloud placeholder, `a0000003` junction, `a000000c` symlink,
  `80000017` WOF); `content-elsewhere` on a file whose content is not in the file;
  `tail-unit-raw-unpadded` on a compressed stream with an unusual last unit.

## Manifest columns

`volume, mount, id, seq, stream, src_path, state, size_listing, bytes_written, sha256, mtime, row,
priority, class, dest, note`

- `class` = `files|restricted|quarantine|raw`. `dest` is relative to the evidence root.
- `mount` = the mount prefix recorded for the volume (ext), empty otherwise.
- `stream` = name of an NTFS named data stream, empty for the unnamed one.
- `row` = artifact row id (below), or `window`, `manual:<reason>`, `sweep:<indicator_index>`,
  `unsupported-volume`, `companion-file`.
- `bytes_written` ≠ `size_listing` without an explaining note is a failure.
- `FAILED.tsv`, `DELETED.tsv`, `SKIPPED.tsv` share the columns
  `volume, mount, id, seq, stream, src_path, state, size_listing, row, priority, reason`.

Special rows:

- Whole volume: row `unsupported-volume`, priority P0, class `raw`, empty `id`, `src_path`
  `<raw:whole-volume>`, dest `02_extract/raw/<vol>/volume.bin`.
- Companion file: row `companion-file`, priority P0, class `restricted`, volume `companion`,
  `src_path` = the real path recorded at intake, dest `02_extract/restricted/_companions/<name>`,
  `sha256` equal to the intake hash.

## Notes and reasons

Manifest `note` values (joined with `;`):

| Note | Meaning |
|---|---|
| `sparse:holes-preserved` | written sparse; holes are holes in the source |
| `gzip:<sha256>:<size>` | stored gzip-compressed; hash and size of the uncompressed content |
| `tail:<n>`, `initialized:<n>`, `wof`, `gap` | why bytes written differ from the listed size |
| `compressed:lznt1` | NTFS-compressed source, decompressed |
| `compressed:tail-unit-stored-raw-without-sparse-padding` | last compression unit read as raw data; the layout is inferred from the format description, so compare with another tool if the file matters |
| `hive-log-of:<name>` | a `.LOG`, `.LOG1` or `.LOG2` file collected because the file beside it was |
| `recovered-deleted:unverified` | content read back from a deleted record; may belong to a later file |
| `named-stream-of-collected-file` | a named data stream collected with its file |
| `via-link:<link>` | matched through a directory symlink or junction |
| `whole-volume:<fstype>`, `raw-region:offset=..:length=..`, `runs-sidecar` | raw objects |
| `companion-file;sha256-equals-intake` | copy of a VM memory or state file |
| `reclassified:<old>-to-<new>` | a later run found a stricter class for a file already extracted and moved it (hash and size unchanged; `dest`, `class`, `row`, `priority` rewritten) |

`FAILED.tsv` reasons include `unreadable-range:...`,
`reparse:<tag>:content-is-not-in-the-file(<n>-bytes-logical):deduplicated-or-placeholder`,
`read-error:<detail>`, `sha256-differs-from-intake:copy-removed`,
`no-intake-hash-for-this-companion-file:run-intake-again`.

`SKIPPED.tsv` reasons include `budget`, `window-over-cap`, `named-stream-over-1048576-bytes`,
`unsupported-volume-over-auto-limit:...`, and
`pattern-through-link:<link>-><target>:<detail>` (a pattern's directory is a link whose target
was not found, is on a drive letter that cannot be tied to a volume, or is not a path).

`DELETED.tsv` reasons starting with `window:` are deleted entries dated inside the incident
window; `window:recovered:unverified:see-MANIFEST` means the data could be read back.
`same-inode-as:<name>` (also `window:same-inode-as:<name>`) marks a further deleted name of a
record that was read back once under `<name>`.

## Destination paths

The host filesystem may be case-insensitive and dislikes some characters. Destination =
source path with each component percent-encoded for the characters `%`, `:`, NUL and
control characters, and a trailing `.` or space. If two source paths collide
case-insensitively in the same directory, the later one gets the suffix `~<id>`. The true
source path is always in the manifest. Sparse sources are written sparse (seek over holes)
when the evidence filesystem keeps holes; `extract.py` tests that and counts full sizes in
its space check when it does not. Files never get an execute bit.

## Artifact lists

`assets/artifacts/<name>.tsv`, names: `windows`, `linux`, and one per role:
`role-iis`, `role-domain-controller`, `role-mssql`, `role-exchange`, `role-webserver-windows`,
`role-database-windows`, `role-webserver-linux`, `role-database-linux`, `role-container-host`,
`role-file-transfer`, `role-java-appserver`, `role-oracle`.

Columns: `row, priority, pattern, kind, category, question, attack, secret, handling, max_size, sources`

- `row`: unique id, e.g. `W-EVT-01`, `L-AUTH-03`, `R-IIS-02`.
- `priority`: `P0|P1|P2`.
- `pattern`: glob against the listing `path`. `*` = within one component, `**` = any depth
  (`/**/` also matches no directory at all), `?` = one char, `{a,b}` alternation. One pattern
  per row.
- A list whose first comment line is `# case: insensitive` is matched without regard to case
  and applies to every volume. A list without it is case-sensitive and applies to ext volumes
  only, so `linux`, `role-webserver-linux`, `role-database-linux` and `role-container-host`
  never match NTFS.
- On ext and XFS volumes the recorded mount prefix is put in front of each listing path before
  matching, so patterns are written as full paths (`/var/log/...`).
- `kind`: `file` (match listing paths) | `stream` (NTFS named stream, pattern is `path:stream`) |
  `raw` (non-file object: `mft`, `logfile`, `usnjrnl`, `boot`, `ext-journal`, `xfs-log`,
  `swap-volume`, `gap`, `vss-store`) | `hash` (hash matching files, do not copy). `boot` is the first 1 MiB
  of every disk and the boot region of every volume. `vss-store` copies shadow-copy store
  files raw; the snapshots inside are not read.
- `secret`: `yes` → `restricted/`; `quarantine` → `quarantine/`; `no` → `files/`. When several
  rows match one file, quarantine wins over restricted over files, and the file's priority is
  that of the winning row. The class does not depend on what selected the file: every `file` and
  `stream` row of the lists of this run and of the lists earlier runs applied counts, whatever
  its priority, also for a file selected by the window rule, a hive-log rule or a paths file.
  `--class` of a paths-file run can raise the class, never lower it (a `secret` row wins over
  `--class files`), and a file already in the manifest never moves to a less restrictive class.
- `handling`: `normal|sparse|gzip|tail:<bytes>` (comma-separated allowed).
- `max_size`: bytes or empty. A match larger than this goes to SKIPPED with reason, except
  P0 rows, which are never skipped by size (budget cannot cut P0).
- `sources`: ids defined in `references/sources.md` (e.g. `KAPE`, `MS-LEARN-EVT`, `UAC`).

## General conventions

- Times are UTC, ISO 8601 with `Z`; empty when not available. Sub-second precision is kept
  where the filesystem has it (`2026-12-05T05:12:00.1234567Z`); compare by parsing, not as strings.
- TSV files are UTF-8, tab-separated, with one header row; tab, newline and backslash inside a
  value are written as `\t`, `\n`, `\\`.
- Paths use `/` and start with `/` (NTFS `\Windows\x` is `/Windows/x`).
- `FAILED.tsv` holds only live entries that should have been extracted and were not; it blocks
  deletion. Matches on deleted records go to `DELETED.tsv` and entries skipped on purpose to
  `SKIPPED.tsv`. Keeping these apart is what makes "nothing failed" mean something.
- `restricted/` holds anything that can contain credentials or key material (registry hives,
  password files, private keys, VM memory) as plain files with mode 600 and has its own
  `SHA256SUMS`. Ask the user whether the evidence filesystem is encrypted, and say that a
  backup of the set needs the same care.
- `quarantine/` holds attacker tools and payloads, renamed with `.quarantine`. Attacker files
  can also sit in `files/` under their own names (a web shell collected by a web-root row or by
  the window rule). Host antivirus may remove either after the image is gone, which is silent
  evidence loss: ask the user to keep antivirus, indexing, backup agents and cloud sync away
  from the evidence root, and re-run `verify.py sums --evidence E --check` before deletion and from time to
  time afterwards.
- The evidence set never goes into a git repository. Pass `--allow-git` only after the user
  has confirmed in the conversation that the enclosing tree ignores the evidence folder.
