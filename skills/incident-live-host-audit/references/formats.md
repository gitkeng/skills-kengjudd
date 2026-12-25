# Formats and folders

Loaded when a script names a file or a field you do not know. Contents: the workspace · ids ·
the brief as read · spec · ticket · bundle · findings · state outside the workspace.

Every file below is written by a script. You read through `audit.py status`, `view.py`,
`facts.py show` and `verdict.py show`.

## The workspace

| Path | Holds |
|---|---|
| `audit.json`, `intake.json` | the state of the audit; every answer with who gave it and when |
| `actions.log` | one line for each run of a script |
| `00_brief/r<n>/` | the imported revisions of the brief |
| `01_plan/` | plans by hash, the plan sheet, criterion sources; in a re-test the earlier plan |
| `02_packages/<id>/` | the package, sheet, answer, card, declaration, preview, spec |
| `03_expect/` | what the operator reported before the file came |
| `09_stops/` | stop records and hand-over files |
| `10_bundles/<id>/` | a received bundle, read-only, with its intake record |
| `11_restricted/` | files of restricted classes and the received archives |
| `20_facts/<id>/` | fact tables, unread lines, indicator search record |
| `21_views/` | renderings and the log of what was read |
| `30_offhost/` | registered records from outside the host |
| `40_verdicts/` | inputs, results, eviction, anomalies, coverage |
| `50_check/` | the check and its acknowledgements |
| `60_findings/<n>/` | findings folders |
| `kitfix/<n>/` | field fixes |

## Ids

| Form | Names |
|---|---|
| `a-` + 8 hex | an audit |
| `p-` + 16 hex | a package |
| `b-` + 12 hex | a bundle; `b-....7` is file 7 of it; `b-....:p-ident` a step |
| `T-001`, `H-01` | an item of the brief, a row of the baseline |
| `AN-001`, `S-1`, `OH-1` | an anomaly, a stop record, an off-host record |
| `B-01` to `B-78` | a data category (host-linux.md) |
| `C1` to `C16`, `A1`, `AK1` to `AK6` | consents, acceptance, acknowledgements |
| `CH-01`, `CL-01`, `I-001`, `S-01` | steps, claims, indicators and sources of the brief |

Stages: `s0` probe, `s1` baseline, `s2-<n>` gap package n.

## The brief as read

`incident-brief/1`. An audit reads the case id, the entry of its host, the item list with its
approval, the window, the chain, claims, indicators, the authorised list, the claimed
eviction and the privilege of the adversary. It refuses a brief without an accepted list and
one whose entries changed after the acceptance. The import is a copy; a later revision is
taken in with `audit.py set --brief`.

## Spec

A text file with one line for each step, fields separated by tabs:

```text
step	id=q-ident	template=rd-fixed	serves=B-03	needs=none	set=k-ident	cap=64
```

A step names a template of the kit and its parameters. It never holds a command. The runner
refuses a line, a word or a value it does not know. Specs are shipped (`probe`, `quick`,
`full`, `full-web-server`) or composed by `spec.py compose`.

## Ticket

Key and value lines that go with a package: host name, start time, limits, the plan hash, the
hashes of kit and spec, declared settings, consents that open a step. The host sees no name
of the case and no name of a person beyond the account.

## Bundle

One folder `b<nonce>-<stage>/`, packed as one archive:

| File | Holds |
|---|---|
| `RUNINFO.txt` | how the run went: gate lines, clocks, limits, waits |
| `STEPS.tsv` | begin and end of each step, its state, exit code, size |
| `FILES.tsv` | each file that was read, with its position in the output |
| `TRACE.tsv` | file times of the tools before and after they ran |
| `WITHHELD.tsv` | what the owner kept back |
| `raw/`, `logs/`, `files/` | output of steps, preserved logs, copies |
| `MANIFEST0.sha256`, `MANIFEST.sha256` | hashes at the end of the collecting, and of all |

The hash that the operator reads out is the SHA-256 of `MANIFEST.sha256`.

States of a step: `collected`, `empty`, `absent`, `truncated`, `skipped (why)`, `refused
(why)`, `denied`, `failed`, `timeout`, `interrupted`. Only `collected`, `empty` and `absent`
say something about the host.

## Findings

`findings.json` is of the form `host-audit-findings/1`: case, audit, host, status, check,
seal, acceptance, host condition, eviction, totals, one record for each item, items born in
the audit, indicators with a hit, limits. Strings from the host are escaped and addresses are
written so that no program makes a link of them. `timeline.tsv` has the columns time,
uncertainty, clock error, event, level, source. `SHA256SUMS` covers the files; its own SHA-256
is the findings hash.

## State outside the workspace

`$XDG_STATE_HOME/incident-live-host-audit/` (default `~/.local/state/...`): `audits.tsv`, the
index of audits on this machine, and `tried-on.local.tsv`, where a kit ran. They hold host
labels and folder paths, and no evidence.
