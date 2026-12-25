# Timeline, acceptance, findings, re-test

Steps 11, 14 and 16. Contents: the timeline · acceptance · the seal · writing the findings ·
handing them on · field fixes · re-test · correcting a findings folder.

## The timeline

```bash
echo '{"cite": {"fact": "b-0123456789ab persistence-12"}, "event": "a unit file was changed",
       "time_column": "ctime", "level": "confirmed"}' |
  python3 -I -B <skill-root>/scripts/findings.py timeline --workspace DIR --add
```

The time is copied from the cited row; you type only the event. Each row carries its
uncertainty: whether the clock error of the host was measured, whether a year was inferred,
whether the time can be set by whoever has root (`mtime`), and the error in seconds. Events of
two hosts whose clocks were not both measured have no order between them.

Only events that carry the case: the way in, first persistence, each fix, the eviction. A
list of everything belongs into the bundle.

## Acceptance

When the check passed, `verdict.py accept` writes the sheet with the table and its hash. The
assessor types `ACCEPT`. Where the assessor is not at the keyboard: `--how relayed
--reference TEXT`, and the findings say so. `--independence` records what the assessor had to
do with the fixes. You never accept, and you never call the acceptance a formality.

## The seal

`verdict.py seal` makes one hash over plan, bundles, records, results, check and acceptance.
Any later change to one of them breaks it and the next findings are a draft again.

## Writing the findings

`findings.py write` makes `60_findings/<n>/` with `findings.md`, `findings.json`,
`timeline.tsv` and `SHA256SUMS`, and `fix-<n>.diff` where a field fix was used. The title says
DRAFT until check, acceptance and seal are all there. A draft is useful: it lists what is
missing and who can give it. `--language en` writes it in the other language.

Totals, risks, the conclusion and what is needed next are computed. Add no sentence of your
own to the file. In your message to the user give, in their language:

1. final or draft, and the as-of date;
2. how many items are closed of how many, then every `open` and `deviation-found` item;
3. what was not verified and who can give it, the most serious first;
4. the eviction line as printed;
5. the re-test date and the hash of the findings folder.

Use no word that means clean, safe, patched or passed. "9 of 9 are not closed" is a result.

## Handing them on

- The folder stands on its own. Give it with its hash, by the channel agreed at intake.
- `incident-brief` takes it back: `brief.py merge-findings`, new items for the user's
  approval, then `brief.py kb-draft` for a project's own records.
- This skill writes nothing into a project, a ticket system or a knowledge base.
- Findings name accounts, files and weaknesses of a host. They are as sensitive as the host.

## Field fixes

Name each field fix: what was wrong, that it exists only in this workspace, and that
`kitfix.py export --workspace DIR N` writes the patch and its record for whoever maintains
this skill. Host values are not in the export; look through it before it leaves.

## Re-test

Results age. Each carries the day until which it should be tested again and what voids it
earlier (a restore, a redeployment, a changed object). Nobody watches for those events.

```bash
python3 -I -B <skill-root>/scripts/audit.py init --workspace NEW --retest-of OLD \
  --host web-03 --brief BRIEF-DIR --language th --stated-by "Name" --not-synced yes --encrypted yes
```

- The new workspace takes over the plan rows, the parameters, the thresholds with their
  registered sources, and each earlier result word. The old workspace is only read.
- Give it the newest brief revision, after the findings were merged: items born in the
  first audit are then ordinary items.
- The intake is asked again; people, channels and load may have changed.
- `plan.py freeze` lists which rows are the same as before and which are not. Keep them the
  same unless the user has a reason; a changed criterion makes two results incomparable.
- Evidence is collected anew, off-host records too. An old record proves the old day.
- An item that was closed and is not now carries `regressed`. Say it first.

## Correcting a findings folder

A folder is never edited. Correct the input, run `verdict.py set`, the check, acceptance and
seal again, and write the next number. The old one stays, and its hash tells which one
somebody holds.
