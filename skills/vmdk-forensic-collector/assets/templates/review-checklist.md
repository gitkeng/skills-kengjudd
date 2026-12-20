# Independent review checklist

For a reviewer who has not seen the run's conclusions. Work from the evidence
set, not from the run's summary. Do not open file contents under
`restricted/`; do not run anything from the image; write nothing into the
evidence set. Return findings as a list (id, severity critical, important or
minor, text, the file or row it rests on); the agent that did the run records
them with `review.py finding`.

Next to each tick write what you looked at: the file, the count, or the row
ids. A tick with nothing beside it counts as not checked.

- [ ] Image hashes at intake exist for every image file, and the re-hash after extraction matches.
- [ ] Every disk is reported complete, or the unreadable ranges are listed and the file is flagged.
- [ ] Every volume is accounted for: readable and listed, or named as unreadable with the reason.
- [ ] The as-of time of the image is stated and makes sense against the incident window;
      the window is not suspiciously narrow and does not end before the as-of time.
- [ ] `05_report/triage.md`, `links.md`, `record.md` and `live-checks/` exist, say something real, and OS, hostname and
      time zone in `case.json` are filled or explained.
- [ ] Linux: each volume's recorded mount point agrees with the image's `/etc/fstab`.
- [ ] VM memory and state files beside the disks (`.vmem`, `.vmsn`, `.vmss`) are in the
      manifest as `companion-file` rows.
- [ ] Own check: live files changed in the incident window that are not in the manifest,
      not hashed, and not excluded with a sound reason. List any.
- [ ] Exclusions marked `user` correspond to something the user actually decided.
- [ ] Application data, logs and configuration outside the standard lists were looked for.
- [ ] Non-file evidence was collected: filesystem metadata and journals, swap or pagefile,
      volumes without a filesystem, gaps.
- [ ] `FAILED.tsv` entries each have a cause; no live P0 entry is unexplained. Files whose
      content was not in the file (`reparse:` reasons) are named to the user.
- [ ] `SKIPPED.tsv`: hash-only window files, link targets not found and over-limit volumes
      were each looked at. `04_sweep/hit-files-not-collected.tsv` is empty or explained.
- [ ] Roles present on the machine each have their list applied (see `progress.json`
      stage `extract`, items `list:<name>`).
- [ ] `03_verify/reextract.tsv`: sample size (give count), every row matches.
- [ ] Structure checks have no bad result, or each is explained.
- [ ] Five or more statements from the triage report checked against their citations;
      the level is deserved in each ("confirmed" describes the record, not the event).
- [ ] No secret value appears in reports, the knowledge base, or outside `restricted/` listings.
- [ ] Cross-check with an independent tool was done, or its absence is stated.
- [ ] What deleting the image would make impossible is written down for the user
      (triage report section 3a), including shadow copies if the image has any.
