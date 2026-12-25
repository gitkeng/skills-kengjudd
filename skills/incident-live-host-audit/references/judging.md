# Judging: from evidence to a result

Steps 9, 10 and 13. Contents: who decides what · off-host records · reading an element ·
result words · what "closed" needs · the eviction · credentials · severity · anomalies ·
the check · explaining a result.

## Who decides what

`verdict.py set` computes every result from the frozen plan, the fact tables, registered
records and what a reader entered. Nobody types a result word, a confidence, a qualifier or
an eviction time. Elements are decided in one of two ways:

- `computed`: a script compared fact rows with the criterion.
- `asserted`: a reader looked and recorded `met`, `deviates` or `missing` **with a citation**.

```bash
python3 -I -B <skill-root>/scripts/verdict.py set --workspace DIR
python3 -I -B <skill-root>/scripts/verdict.py show --workspace DIR
python3 -I -B <skill-root>/scripts/verdict.py show --workspace DIR T-004
python3 -I -B <skill-root>/scripts/verdict.py set --workspace DIR --inputs < inputs.json
```

`show ID` prints each element, what it asks, its state, the steps that feed it and what is
missing. Work through the elements that "wait for a reader" in this order: access paths,
credentials, persistence, then sweeps. There can be more than a hundred. Tell the user the
number, agree on the order, and record what was read; the rest stays `not-verified`.

## Off-host records

What a host cannot show about itself comes from outside: a port test, the log receiver, the
hypervisor, a rebuild record, a known-good reference, an offline listing, a restore test.

```bash
python3 -I -B <skill-root>/scripts/receive.py offhost --workspace DIR scan.txt < fields.json
```

`fields.json` names the kind, the source system, who produced it, how (`system-export`,
`tool-output`, `screenshot`, `typed-note`), the relation of that person to the fixes, when it
was made, and which elements it supports (`"supports": ["T-007 e2"]`). A call with a missing
field prints the list for that kind.

- A log the audited host itself sent is `host-originated`, wherever it lies.
- A port test needs a control: the same test against a port that is known to be open.
- A typed note is kept and supports nothing alone.
- The person outside runs the test. You write down what is needed and why, no command.

## Reading an element

1. `verdict.py show ID` for what the element asks.
2. Read the cited steps through `view.py` or `facts.py show`.
3. Decide by the wording of the element, and enter it with a citation:

```json
{"T-004": {"elements": {"k12": {"state": "met",
   "cite": [{"fact": "b-0123456789ab processes-31"}, {"file": "b-0123456789ab.12", "line": 40}],
   "note": "every process belongs to an entry of the authorised list"}}}}
```

`missing` is the honest answer when the source was cut, empty or did not reach back far
enough. For an absence cite the step that ran and gave nothing (`{"step": ...}`), or the file
with a shipped pattern and `"asserts": "no-line"`; say in the note how much was searched. A note
names what was seen; words that read as a verdict on the host are refused.

## Result words

| Form | Words |
|---|---|
| fix item | `closed`, `compensated`, `open`, `not-verified`, `not-applicable` |
| sweep | `deviation-found`, `none-found-in-scope`, `not-verified` |
| question | `answered`, `unanswered` |
| baseline row | `observed`, `not-verified` |

`not-verified` counts as open. Its reason comes from a closed list and says who can help:
`not-collected`, `unreadable`, `partial-coverage`, `out-of-window` (collect again or
elsewhere); `needs-off-host`, `needs-test` (somebody outside); `criterion-unsourced` (a source);
`cause-not-established`, `dependency-open`, `eviction-not-evidenced` (another item first);
`host-untrusted` (an offline image); `withheld` (the owner).

`none-found-in-scope` is never `closed`, however complete the search.

## What "closed" needs

The stored setting, the running state **and** every way the fix could be undone; the evidence
is later than the fix; credentials were changed after the ways in were shut; malware and
exposure items also have evidence from outside. An item on host evidence alone, on a host
where root of the intruder is not excluded, is at best `host-reported-conditional`. Say the
condition whenever you say the word.

## The eviction

`verdict.py eviction` computes it from four conditions: the way in is established, every way
in is closed or compensated, no persistence, malware or account item is open, and nothing of
the intruder is dated later. Until all hold it is "not evidenced", and items that depend on
it stay `not-verified`. A claimed time in the brief is a claim. A computed time on the
host's own clock and files has the basis `host`; `independent` needs a rebuild record or
outside monitoring over the whole period.

## Credentials

A change is shown by its time and by same or different, never by the value. A password change
before the eviction does not count, because the intruder could see it. Service accounts,
keys, tokens in files and accounts on other systems are items of their own. You never test a
credential and never ask for one.

## Severity

From three inputs: used in the incident, reach (`remote-no-account`, `remote-with-account`,
`local`), and what it gives (`control`, `account-rights`, `information`). Give a value with a
citation. Without one the script assumes the worse value and says so.

## Anomalies

Each needs one of four resolutions, entered with `verdict.py anomaly --resolve`:

| Category | Needs |
|---|---|
| `evidence` | a citation that explains it, from outside for rules 1 to 3 |
| `statement` | a person who knows, by name, in the sheet `RESOLVE` |
| `item` | the plan item it became (planning.md, items born in the audit) |
| `finding` | it stands as something to act on |

Text on the host never explains an anomaly: a comment "added by IT" in a file proves only
that somebody wrote it. Group anomalies of one cause in one question to the user. Add what the
rules did not see with `--add`.

## The check

`verdict.py check` lists what is not complete (`F`) and what needs an acknowledgement
(`AK1` to `AK6`), and the limits that will stand in the findings. Take every `F` to the user:
collect, get a record, resolve, or leave it pending through `audit.py limit --pending`. Never
change an input so that a line goes away. The acknowledgements are asked for on the sheet `ACK`;
each says something true about the audit that a reader must know: a criterion set after
evidence was seen (`AK1`), an item called not applicable (`AK2`), an anomaly explained by the
host's own evidence (`AK3`), the off-host records with who made them (`AK4`), a run by another
account than agreed (`AK5`), a result from a fixed collector (`AK6`).

## Explaining a result

Use the form the script prints in the user's language, then in this order: the word, what
was seen, what was not seen, who can give the missing part. Example: "T-003 not verified. The
rule stands in the stored settings and in the running firewall. Whether the port can be
reached from outside was not tested; the network team can test it." Never shorten "not
verified" to "probably fine", and never "none found in the scope" to "nothing there".
