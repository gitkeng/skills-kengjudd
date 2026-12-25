# The brief folder and `brief.json`

Contents: [Folder](#folder) · [Commands](#commands) · [Sources](#sources) · [Levels](#levels) ·
[Entries](#entries) · [Correcting an entry](#correcting-an-entry) · [Written by script only](#written-by-script-only) ·
[What validate checks](#what-validate-checks) · [Reading a source](#reading-a-source) · [For a reader of the format](#for-a-reader-of-the-format)

## Folder

```
<brief>/            directories 700, files 600
  brief.json        format "incident-brief/1"; written by brief.py and by nothing else
  brief.md          the rendering for people; made again by every render
  .lock             empty; keeps commands started side by side apart
  sources/          the registered documents, as S-01.data, S-02.data ...
  kb-draft/<n>/     drafts of a knowledge-base record; staged/ below it is the one place you write in
```

The folder lies outside the skill, outside every git work tree and outside a folder that is
synced to a cloud service. `init` tests the first two. Ask the user the other two questions —
"is this folder kept out of any cloud sync?", "is the disk encrypted?" — and pass the answers and
who gave them; the script cannot test them and only records them.

## Commands

Every command is `python3 -I -B <skill-root>/scripts/brief.py COMMAND --brief DIR ...`.
Exit 0 done, 1 refused or a check failed, 2 usage or environment error.

| Command | What it does |
|---|---|
| `init --case-id ID --language th --not-synced yes --encrypted yes --stated-by NAME` | makes the folder; `--language` is that of the item list and of `brief.md` |
| `add-source FILE --title T --supplied-by NAME --vantage V [--origin O] [--reference]` | copies one document and records its SHA-256; `--reference` keeps path and hash only |
| `add-source --statement --title T --supplied-by NAME --vantage person` | registers the words of a person, read from standard input |
| `add-source --correct S-05 --vantage V --why "..."` | corrects what was said about a source: vantage, title, supplier, origin; the file stays |
| `add-source --withdraw S-05 --why "..."` | takes out a source that no entry cites, and deletes its copy in the brief folder |
| `add TYPE` | writes one entry, or a list of entries of one type, from JSON on standard input; a list is written whole or not at all |
| `derive` | prints the proposed item list and writes nothing |
| `derive --accept P-... --approved-by NAME --words "..." [--note "..."]` | writes the list the user accepted; `--note` from the second list on |
| `validate` | prints every failure, exit 1 if there is one |
| `render` | writes `brief.md`, with every failure at its top |
| `merge-findings --folder DIR [--incomplete NAME]` | prints what the findings of an audited host would change; `--accept M-... --approved-by NAME --words "..."` writes it |
| `kb-draft` | writes `kb-draft/<n>/` from the merged brief: `incident.md`, `open-items.md`, `prevention.md`, `MANIFEST.txt` |
| `validate --staged N` | checks the text staged for a project from draft N and lists every line the draft does not hold |

Give JSON through a quoted heredoc, so that the shell changes nothing in it:

```bash
python3 -I -B <skill-root>/scripts/brief.py add --brief DIR window <<'JSON'
{"from": "2026-11-02", "to": "2026-11-19T10:00:00Z", "what": "first upload to the claimed eviction",
 "level": "corroborated-off-host", "sources": ["S-02"]}
JSON
```

## Sources

`--vantage` says where the **content** was produced. It decides what the source can support:

| Vantage | Example |
|---|---|
| `host` | a log, a disk-image report or a file list of a host that was attacked |
| `off-host` | the firewall, the proxy, the identity provider, the hypervisor, a vendor's notice |
| `person` | what somebody said or wrote: a statement, a contractor's report, a ticket, a list of accounts. It supports `reported` only |
| `unknown` | when nobody can say |

A log that an attacked host sent to a central server is `host` from the moment the intruder may
have had administrator rights there. When in doubt take `host`.

A folder is not a source: register each document of it that you use. A document that holds
credentials can be registered; `view.py` masks what is shaped like one, and none goes into an entry.

## Levels

| Level | Use it when | Needs |
|---|---|---|
| `confirmed` | the record itself shows it | a source that is not a statement |
| `corroborated-off-host` | independent records agree and at least one is from outside the host | a source of vantage `off-host` |
| `corroborated-same-host` | records agree, all from the host | a source that is not a statement |
| `inferred` | it follows from other entries; say from which | a source |
| `reported` | a person says so | `said_by` |
| `unknown` | asked, and nobody knows | `said_by` or a source |

`confirmed` is about the event, not about who did it. A claim that something was fixed is always
`reported`: only an audit changes that.

## Entries

`sources` is a list of ids; `said_by` a name. Both go with `level` in every entry marked **L**.
Times are UTC — `2026-11-19` or `2026-11-19T10:00:00Z` — or `null` when not known. A time in a document
is often local: ask for its zone, convert it, and keep the time as written in a `timeline` row. A time
whose zone nobody knows stays in the timeline with `local-no-zone` and is no window.

| Type | Fields | |
|---|---|---|
| `window` | `from`, `to`, `what` | **L** |
| `host` | `host` (a short label), `role`, `os`, `os_family` (`linux`, `windows`, `other`, `unknown`), `status` (`confirmed`, `attempted`, `unknown`, `not-audited`), `addresses` `[{address, from, to}]`, `identity` `[{kind, value, grade}]`, `adversary_privilege`, `eviction_claim`, `credential_stores` | **L** |
| `chain` | `tactic`, `state` (`known` or `excluded`), `hosts` — or `from` and `to` for a known lateral movement —, `artefact`, `kind`, `statement`, `technique`, `reached` | **L** |
| `claim` | `host`, `by` (who did the work), `when`, `what`, `artefact` and `kind`; or `"universal": true` and `kind` | `reported` |
| `indicator` | `type`, `value`, `context`, `evidence` (where in the source), `artefact` when the value identifies one | **L** |
| `authorised` | `host`, `kind` (`account`, `key`, `listener`, `task`), `value`, `basis` `{type, reference}` with type `document` or `statement` | **L** |
| `question` | `question`, `who_can_answer`, `state` (`open`, `answered`, `unknown`), `answer`, `contradicts` | **L** when answered |
| `timeline` | `time` (as recorded, unchanged), `time_basis` (`utc-binary`, `utc-text`, `local-with-zone`, `local-no-zone`, `unknown`), `host`, `event`, `citation`, `clock_note` | **L** |
| `not-covered` | `what`, `why` | |

Inside a `host` entry:

- `adversary_privilege`: `{"value": "admin"|"user"|"none-known"|"unknown", "level": ..., "sources": [...]}`.
  Leave it out while it is not known. `user` and `none-known` hold only with an off-host source that
  bounds the escalation — see `deriving-items.md`.
- `eviction_claim`: `{"claimed_at": ..., "claimed_by": NAME}`. It is a claim. No brief says that the
  intruder is out.
- `credential_stores`: `[{"store": "/srv/app/config (database account)", "level": ..., "sources": [...]}]` —
  where credentials lie, never their values.

`indicator` has the types of the indicator file of `vmdk-forensic-collector`: `ip`, `domain`, `url`,
`file_name`, `file_path`, `sha256`, `account`, `port`, `service`, `task`, `registry_key`, `process`,
`string`.

`reached` belongs to a known `privilege-escalation` step and is needed there: the rights the intruder had after
it — `admin`, `user` or `unknown`.

`technique` is `{"id": "T1505.003", "url": ..., "opened_on": today}` and is written only when the page
was opened on the day of the entry. Leave it out otherwise.

**Authorised entries.** One taken from a document does not count until the user confirms that one entry;
nor does a statement that cites a document, a list a person wrote included.
Ask about each, then record the answer:

```json
{"entry": "AU-03", "confirmed_by": "Anan Example", "words": "yes, that account is ours"}
```

as type `confirm-authorised`. A list is refused: one entry at a time.

**Contradictions.** Two sources that disagree are both kept. Add a `question` whose `contradicts` lists
the entries that disagree — or the sources, where only one of them became an entry — and let the user
settle it. While the start of the window is disputed, enter the earlier time and say so in `what`.

## Correcting an entry

`add TYPE --replace ID --why "..."` takes the corrected entry; `add TYPE --withdraw ID --why "..."` takes
an entry out. The old text stays in `superseded[]`; `brief.md` lists the id, the time and the reason. An id
is never given twice.

`add TYPE --withdraw ID --erase --why "..."` is for a password or key that was entered by mistake: the text is
removed everywhere in the brief, also from an entry withdrawn earlier, and only the id and the reason
stay. `add TYPE --erase-old ID --why "..."` does it for the earlier texts of an entry that was corrected and
stays. Then derive and render again. Tell the user: the value was in the file until then, and backups or
the transcript of this session may still hold it.

## Written by script only

`items[]`, `retired_items[]`, `approvals[]`, `indicators[].use`, the mark `access_path`, `revision` and
`counters` are computed. `add` refuses them, and `status[]`, merged timeline rows, computed eviction
times too: those come from `merge-findings` alone (`merging-findings.md`). Two entries go with a draft:
`prevention` and `kb-recorded`.

A revision holds one approved item list. The first list belongs to revision 1; accepting a changed list
opens the next revision with the note you give. A merge opens a revision itself, and its list is accepted
in that revision, also where it is the same as before.

## What validate checks

One line per failure, `FAIL <rule>: <what>`.

| Rule | It fails when |
|---|---|
| `level-or-source` | a statement has no level, or not the source its level needs |
| `source-changed` | a registered file is missing or is no longer the registered bytes |
| `host-not-listed` | a step, claim, authorised entry or timeline row names a host that is not in `hosts[]` |
| `privilege-not-bounded` | `user` or `none-known` without the off-host source |
| `no-item-list` | `derive` was never accepted |
| `claim-no-fix`, `universal-claim-no-sweep`, `step-no-fix` | an entry yields no item of its form |
| `tactic-no-sweep`, `tactic-no-question` | a kept tactic has no sweep; one that is not established has no question |
| `no-logging-item`, `no-backup-item`, `no-credential-inventory`, `no-window-start` | an item every brief carries is missing |
| `indicator-unused` | a confirmed or corroborated indicator is used by no item and not marked hunt-only |
| `credential-is-access-path`, `access-path-mark` | the mark differs from what the rule gives |
| `items-differ`, `not-approved` | the list is not what `derive` computes now, or carries no approval |
| `approval-stale` | a claim, a step, a host or an indicator changed after the user accepted the list, also where the list stays the same |
| `authorised-not-confirmed` | an entry from a document counts without the user's confirmation |
| `credential-shaped` | some text is shaped like a password, key, token or hash of one |
| `computed-without-check`, `malformed` | a computed row — a status, an eviction, a merged event, a record in a project — with no merge or check behind it; the file was not written by this script |

After any new or corrected entry run `derive`, show the difference and ask again: that settles
`items-differ`, `approval-stale`, `indicator-unused` and the rules about missing items. For the others
correct the entry.
Never change a statement so that a check stops failing: a missing source is a question to the user.

## Reading a source

```bash
python3 -I -B <skill-root>/scripts/view.py --brief DIR S-02 --lines 1-200
```

The text stands between two markers that change on every call, each line with its number. Control,
direction and invisible characters are shown as code points (`<U+202E>`), bytes that are not UTF-8 as
`<0xFF>`, credential-shaped values — and every line of a private key — as `<masked: ...>`. One call prints at most 400 lines; the footer
says how to go on. `gzip`, `bzip2` and `xz` files are read as streams and stop at a limit, and the
footer then says NOT READ TO THE END: nothing may be said about the rest.

A PDF, an office file or an image is refused as binary: register a text rendering of it as a source of
its own, with its `--origin` naming the first source and the tool.

## For a reader of the format

`brief.json` is UTF-8 JSON. A reader accepts exactly `"format": "incident-brief/1"`. An audit plans from it
only when `validate` finds no failure. The last row of `approvals[]` holds `items_sha256`, the SHA-256 of
`items[]` as compact JSON with sorted keys, and `entries_sha256`, that of the list
`[claims, chain, hosts, indicators without "use"]` in the same form; both must fit. `items[]`: `id`, `key` (what the item stands for; stable), `form`, `kind`, `host` (`null` for the
incident as a whole), `tactic` (or `null`), `statement`, `origin`, `derived_from`, `depends_on`, `access_path`,
`severity_inputs`. A synthetic sample is `scripts/tests/golden/incident-brief-1.json`.
