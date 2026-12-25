# From what happened to what must be verified

Contents: [Interview](#interview) · [The chain](#the-chain) · [Claims](#claims) · [Artefacts](#artefacts) ·
[What derive makes](#what-derive-makes) · [Ways in](#ways-in) · [Privilege](#how-far-the-intruder-got) ·
[Credentials](#the-credential-inventory) · [Showing the proposal](#showing-the-proposal)

## Interview

First read what is registered, then ask only what it leaves open. Say how many questions there are — at
most 20 in one pass — and ask one at a time. Useful ones, in this order:

1. Which hosts were attacked, tried, or could be reached from one that was? Role and OS of each?
2. When was the first sign, and what shows it? When is the intruder said to have been shut out, by whom?
   In which time zone is each of these times?
3. How did they get in? What shows it?
4. What was run, left behind, changed, taken? For each tactic below: known, ruled out, or not known?
5. What was fixed, on which host, by whom, when — one thing at a time?
6. Which accounts, keys, ports and jobs on each host are yours?
7. Which credentials were stored on the host, used from it, or accepted by it?
8. What evidence exists outside the hosts: firewall, proxy, central log, directory, hypervisor, backup?

Register the answers as a statement (`add-source --statement`) and enter them with level `reported`. "I
don't know" becomes a `question` with state `unknown`; do not ask it again in this revision.

## The chain

One `chain` entry is one step. Eleven tactics are kept, because they leave something on a server:
`initial-access`, `execution`, `persistence`, `privilege-escalation`, `defence-impairment-and-stealth`,
`credential-access`, `lateral-movement`, `collection`, `command-and-control`, `exfiltration`, `impact`.

For every tactic and host there are three cases, and no fourth:

| Case | How it is entered |
|---|---|
| a step is known | `state` `known`, with the artefact that was used |
| looked for and ruled out | `state` `excluded`, with the source that rules it out |
| not established | no entry |

"We found nothing" is **not established**, unless a source would have shown it. A known step for which
nobody can name the artefact is entered without one; the question "what was used?" then stays open.

**The way in is two steps.** For `initial-access` write the weakness that let the intruder in —
a `vulnerability`, a `package`, or a `setting` for a fault in your own application, such as an upload form
that takes scripts — and, as a step of its own, what was dropped through it (`file`, usually
`execution`). With the file alone, nothing in the list says that the hole is closed.

A step that touched another host names both: `from` and `to`. Add the other host first, with status
`not-audited`. For the host that was reached enter an `initial-access` step too, with the credential or the
weakness that let the intruder in there; otherwise that host still asks how it was entered.

An attempt that was blocked is no step: it goes into the timeline, and the host gets status `attempted`.

A tactic is ruled out only by a source that would have shown it. What a person says does not rule it out.

## Claims

Everything that is said to be fixed is a claim, on one host, about **one** artefact:

- "The key was removed and the password was changed" is two claims: a key (`persistence`) and a
  credential.
- "No malware remains", "no other account was added" names no artefact. Enter it with
  `"universal": true` and the kind it speaks of: `malware`, `account`, `persistence` or
  `secret-leftover`. It becomes a sweep, which can never be reported as closed.

Write `what` as a sentence that can turn out to be false ("The account tmpadm does not exist on this
host"), because it becomes the text of the item.

## Artefacts

An artefact is a kind and an identifier. It is how the script knows that a claim and a step speak of the
same thing, so write the same identifier in both.

| Kind | Identifier | Kinds of item |
|---|---|---|
| `account` | `name`, `DOMAIN\name` | `account` |
| `credential` | whose, a slash, what: `svc-deploy/password` — **never the value** | `credential` |
| `ssh-key` | fingerprint of the public key | `persistence`, `account` |
| `file` | full path | `malware`, `persistence`, `misconfiguration`, `secret-leftover` |
| `vulnerability` | CVE or advisory id | `vulnerability` |
| `package` | package name | `vulnerability`, `malware` |
| `unit`, `job`, `autorun`, `module` | its name | `persistence`, and for some `malware`, `misconfiguration`, `exposure` |
| `listener`, `firewall-rule`, `destination` | `tcp/8443`; the rule; the outside address | `exposure` (`listener` also `malware`) |
| `setting` | where it is and its name | `misconfiguration`, `exposure`, `logging`, `trust` |
| `process`, `container`, `host-trust`, `backup`, `log-source` | see `assets/artefacts.tsv` | |

Where a kind allows several kinds of item, the entry needs `kind`. A claim and a step about one artefact
need the same `kind`; `derive` stops otherwise.

## What derive makes

`brief.py derive` computes the list from the entries and three shipped tables (`assets/`). Nobody adds,
drops or rewords a row: correct the entry it comes from and derive again.

| From | Item |
|---|---|
| each artefact of a claim or of a known step, per host | one `fix` item; a claim and a step with the same artefact share it |
| each universal claim | one `sweep` |
| each kept tactic, on every host | one `sweep`: "no other means is left" |
| each tactic that is not established | one `question`: "what was used?" |
| every host | logging that would show a return; a backup from before; the credential inventory |
| the incident | "is the start of the window supported by evidence?" |

So a host carries about 25 rows before the first claim. Every host in the brief gets them, also one that was
only reached: "this tactic does not concern that host" is a result, not a reason to leave it out.

A confirmed or corroborated indicator is linked to the item whose artefact it identifies; the others are
marked for hunting only. An authorised account, key, port or task that a step or an indicator also names is
pointed out: ask the owner about it before anything else.

The three tables are the skill's judgement, not a standard. Before the first use show the user
`assets/preconditions.tsv`: those rows appear in every brief.

## Ways in

The script marks an item as a way in (`access_path`) when closing it is part of shutting the intruder
out: a `fix` item from a known step of initial access, persistence, command and control, or lateral
movement **into** that host; and every `fix` item of kind `persistence`, `account` or `malware`. A
`credential` item is never one: a password is changed **after** the ways in are shut, or it must be
changed again.

## How far the intruder got

`adversary_privilege` decides how much an audit may believe of what the host says about itself. `admin`
and `unknown` are treated alike. `user` or `none-known` holds only when something **outside** the host
bounds it: a row that rules `privilege-escalation` out, or a known step whose `reached` is `user`, of level
corroborated or better with an off-host source — and no other row of that tactic that says
more, and no known step on that host with an account such as root or Administrator. The script sees only
that; if any other step shows higher rights, enter it as `privilege-escalation`. "We saw no sign of it on the host" does not bound it — an intruder with
administrator rights decides what the host shows.

## The credential inventory

On a host where administrator rights are not excluded, every credential that was stored on it, used
from it or accepted by it during the window counts as exposed: service accounts, database passwords in
configuration files, API keys, SSH keys, saved sessions, backup and monitoring accounts, the
administrators who logged on. List each **store** in the host's `credential_stores` — where it is, never the
value. Each gives one item, and one more stands for the stores nobody listed yet.

## Showing the proposal

Show the printed proposal to the user as it is: its size first, then every row with what it was derived
from. Say that a sweep can never be reported as closed. Then ask whether they accept this list. Only their
own answer counts, and only for the proposal they saw: pass its id, their name and their words to
`derive --accept`. If an entry changes in between, the id no longer fits and the script refuses.

With nobody to ask, stop before this step. The brief then says that its item list is not approved.
