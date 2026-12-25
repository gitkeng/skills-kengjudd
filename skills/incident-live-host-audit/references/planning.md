# Planning: criteria before evidence

Steps 2 and 5. Contents: what a plan is · drafting · filling an item · criterion sources ·
freezing · resolving thresholds · amendments · items born in the audit · what to tell the user.

## What a plan is

Every item of the brief and the 13 rows of the baseline are joined with a **test design**
from `assets/test-designs/`. A design splits an item into elements. Each element says what
is read (a data category), what counts as met, who decides (a script or a reader), and
whether the host can show it at all.

| Part | Means |
|---|---|
| `configured` (c) | the stored setting |
| `effective` (e) | what is running now |
| `revert` (r) | what could undo the fix: a restart, a job, another key, a deployment |
| `k..`, `a..` (sweeps, questions) | one data category to read, or a rule over the anomalies |

An item is closed only when every element is met. That is why "the setting is right" alone
never closes anything.

## Drafting

```bash
python3 -I -B <skill-root>/scripts/plan.py draft --workspace DIR
python3 -I -B <skill-root>/scripts/plan.py draft --workspace DIR --show T-002
```

The list prints for each item the design taken, other designs that fit, and what is missing.
Read the elements of an item with `--show` before you discuss it.

## Filling an item

`draft --inputs` reads JSON; the shape stands in `plan.py --help`. Rules:

- A parameter comes from the brief (`"from": "CH-01"`, where it must stand literally) or from
  a person (`"said_by": "Name"`). Never from memory, never guessed.
- Choose another design only where the draft lists it for that item.
- `link` names a control that makes an open cause harmless for now (`compensated`): which
  item is the control, what defeats it, and the day it ends. A compensation without an end
  is refused.
- `depends_on` names items that must hold first.
- Severity is not a plan matter; it is judged later from reach, gain and use.

## Criterion sources

A threshold (a fixed version, a key length, a retention time) needs a source that was
registered before the freeze:

```bash
echo '{"kind": "criterion-source", ...}' | python3 -I -B <skill-root>/scripts/receive.py offhost --workspace DIR advisory.html
```

The user obtains the page or file. Fetching it yourself sends nothing about the case only
when the address names a public advisory; ask first and never put a host name, a customer
or an indicator into a query. A version without its source gives `not-verified
(criterion-unsourced)`. Distribution packages carry backported fixes, so the threshold is
the distribution's own version string for that release, never the upstream number.

Where the exact release is not known yet, write a lookup: `"by": "identity.release"` with a
row for each release the advisory names. The probe fills it.

## Freezing

`plan.py freeze` writes the plan sheet. The user types `FREEZE`. Point out before they do:

- the items that will rest on a person's reading, and those that need off-host evidence;
- criteria without a source, and what that means for the result;
- the eviction time taken over from the brief, which is a claim.

After the freeze nothing changes silently: every row has a version and the ticket of each
package carries the plan hash.

## Resolving thresholds

After the probe: `plan.py resolve`. It fills lookups from the facts of the probe and from
nothing else, and prints which row was taken. Where the release is not in the table, the
criterion stays open: get the source and amend.

## Amendments

`plan.py amend --changes` (JSON) writes an amendment sheet with the difference row by row and
the evidence that already exists for each changed row. The user types `AMEND`.

- A change after evidence was seen needs C14, and the result carries
  `criterion-after-evidence` for good.
- Labels: `tighten`, `loosen`, `correct-source`, `add-source`, `re-scope`, `add-item`,
  `withdraw`. A loosened criterion is shown in the findings with its reason.
- Never propose an amendment because a check fails. Show the failure; the user decides.

## Items born in the audit

An anomaly that must be fixed becomes an item: `amend --changes` with `"add"`, naming the
anomaly id. It goes through the same freeze and back into the brief with the findings
(`brief.py merge-findings`). When an audit adds many items, say so: the brief was wrong
about the size of the incident, and the user may want to re-scope.

## What to tell the user

Per item, one line: what will be read, what will count, what the host cannot show, and who
could give the missing part. Write no command for them to run by hand.
