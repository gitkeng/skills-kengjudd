# Handing over to checks on live machines

Contents: [Purpose](#purpose) · [What this stage writes](#what-this-stage-writes) ·
[Rules](#rules) · [Deriving an expected fact](#deriving-an-expected-fact) ·
[The hand-over](#the-hand-over) · [Package layout](#package-layout) ·
[Indicator file](#indicator-file) · [What not to do](#what-not-to-do)

## Purpose

What the image shows about one machine is the best guide to what to look for
on the others: production servers still running, and machines nobody has an
image of. This stage turns findings into **facts to look for**, with their
evidence. It writes no command and no script for a live machine.

Checking a running server is the work of the skill `incident-live-host-audit`:
it fixes the criteria first, uses a collector that is shipped and tested, takes
the owner's consent for each run, and treats what comes back as untrusted. A
command written on the spot has none of that, and it runs as root on a machine
that customers use.

## What this stage writes

- `indicators.json`: the indicators found in the image, in a form that
  `incident-brief` takes as a source.
- `look-for.tsv`: one expected fact per finding (columns below).
- `README.md`: which machines could be affected and why, what each fact means,
  what the image could not show, and the hand-over.

## Rules

- **Every fact traces to evidence.** No line from general knowledge alone. A
  reader must be able to go from the line to the finding in the evidence set.
- **Say what a hit means, and what "not seen" does not rule out.** An intruder
  who changed one name defeats a search by name.
- **Nothing on a machine that is going to be imaged** until the image is taken:
  a check writes, and overwrites unallocated space.
- **The intruder may be watching.** A search for their file names tells them
  what is known. Say so in the README; the owner decides.
- **No secrets.** Indicators that are themselves secrets (passwords the
  attacker used) are not written; name the account or the file instead.
- **A live machine answers with its own tools, which may lie.** If the image
  showed a preload library or an unexpected kernel module, a "not seen" from a
  machine hit the same way means nothing. Recommend an offline image of it.

## Deriving an expected fact

For each finding marked confirmed in the triage report, ask what would be
observable on another machine hit the same way:

| Finding in the image | Fact to look for on a live machine |
|---|---|
| attacker file at a path or with a name pattern | the path or pattern exists; its hash is the known one |
| web shell in a web root | files in web roots newer than the last deployment; script files in upload folders |
| new account, key or group membership | the same account or key; members of administrator groups against a list the owner confirms |
| scheduled task, service, cron or unit | entries in the places a program can be started from, against a known state |
| connection from or to an address | the address in logs and in current connections |
| listener on a port | listening sockets and their owning program |
| log gap or cleared log | the first and last record time of each log |
| tool execution trace | the same kind of trace |

`look-for.tsv` has the columns `id`, `looks_for`, `from` (file in the evidence
set and source path), `level` (`confirmed` or `inferred`), `hit_means`,
`not_seen_means`, `hosts` (which machines, or `any`).

## The hand-over

Write in the README, and tell the user:

1. Register `05_report/triage.md` and `indicators.json` as sources of an
   incident brief with the skill `incident-brief`. It derives the list of items
   that an audit has to verify, for the user to accept.
2. Audit each running machine with `incident-live-host-audit`, one at a time,
   from that brief.

When these skills are not installed, say so and name them; the files of this
stage stand on their own, and a person can work from them. Do the same for a
machine that the audit skill cannot collect from: its release names the
systems it covers. Asked to write the commands anyway, say why this skill does not, and
offer the table.

## Package layout

```
live-checks/
  README.md          machines, facts, limits, hand-over
  look-for.tsv       expected facts
  indicators.json    machine-readable indicators (below)
```

When the stage is finished, mark it:
`intake.py stage --evidence E --done live-checks --artifact 05_report/live-checks/README.md`.
If no finding gives a fact to look for, the README says so and the stage is
still marked.

## Indicator file

```json
{
  "generated": "2026-01-01T00:00:00Z",
  "source_evidence": "<evidence set name>",
  "indicators": [
    {"type": "ip", "value": "203.0.113.7", "level": "confirmed",
     "context": "source of web shell requests",
     "evidence": "02_extract/files/d1p2/inetpub/logs/LogFiles/W3SVC1/u_ex260101.log:1182"}
  ]
}
```

Types: `ip`, `domain`, `url`, `file_name`, `file_path`, `sha256`, `account`,
`port`, `service`, `task`, `registry_key`, `process`, `string`. Each has a
level and a citation. Where the project has its own indicator format, write
that as well.

## What not to do

- Do not write or run a command for a live machine, and do not edit one that
  somebody else wrote so that it fits.
- Do not present a fact that was not seen as proof that a machine is clean.
- Do not list the hashes of ordinary system files as "malicious".
- Do not derive facts from deleted-record paths marked untrustworthy.
