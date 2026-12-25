---
type: Playbook
title: Code that a person runs on a suspected production host (incident-live-host-audit)
description: >
  How a skill gets data from a machine it must never touch: one fixed runner,
  a table of the commands it may start, a data file per visit, and typed
  consent. What running the whole path showed that reviews and unit tests had
  not, and which tests to write first next time.
tags:
  - skill-authoring
  - incident-live-host-audit
  - bash
  - prompt-injection
  - testing
sources:
  - resource: file:///Users/keng/Coding/gitkeng/skills-kengjudd/skills/incident-live-host-audit/assets/kit/linux/lha-collect.sh
    title: The runner of the Linux kit, release 1.0.0
  - resource: file:///Users/keng/Coding/gitkeng/skills-kengjudd/skills/incident-live-host-audit/scripts/lint_kit.py
    title: The rules the runner and its tables are held to
  - resource: file:///Users/keng/Coding/gitkeng/skills-kengjudd/skills/incident-live-host-audit/scripts/tests/runner/test_chain.py
    title: The whole path on one container image, three visits
  - resource: https://www.rfc-editor.org/rfc/rfc3227.txt
    title: RFC 3227, Guidelines for Evidence Collection and Archiving (opened 2026-12-22)
generated:
  by: claude-code/claude-opus-5-6
  at: 2026-12-23
status: draft
---

# Code that a person runs on a suspected production host

## The shape

- **Fixed runner, data per visit.** The agent never writes a command for a host. A package holds the runner,
  the table of commands (template, words, deadline, output cap, what it may touch), a spec that names steps by
  template and parameter, and a ticket with limits and hashes. A reviewer reads one program once.
- **Values by reference.** A path from evidence goes into a spec as "row 12 of table persistence", never as text
  the agent types. That closes the way from a hostile file name into a command.
- **Consent as the user's words.** The first version asked the person to copy HMAC digits from a sheet file, one
  for each consent, so that the agent could not answer for them. The first user gave up on it: three rounds on a test
  host without a package. Now the agent sums the sheet up, asks once, and records name and words; the script binds the
  answer to one unchanged sheet. What is lost: no script can prove who wrote the words. What still holds: a person
  logs on, types the password and starts the run.
- **The result word is computed.** The agent enters what an element showed, with a citation; the script derives
  the word, its confidence and its qualifiers from the frozen plan.
- **Everything that comes back is data.** One fenced reader, opened by id; restricted files apart; names and
  settings from the host escaped before a person or an agent sees them.

## What the first full runs showed

Three review rounds of the design and more than 300 unit tests had passed. Running the path from the brief to the
draft record on containers then found, in this order:

| Fault | Why the tests had missed it | Test to write first |
|---|---|---|
| Two templates ran with an empty pattern, so whole settings files were taken | the test compared the kit's table with itself | compare the command **recorded in the bundle** with the published table |
| A second visit never compared itself with the first; later: every second visit looked like a restart | tests had one bundle | a chain of three visits as the smallest end-to-end test |
| The full baseline was refused by the reader: one step wrote under its template's name | only probe and quick had been run | run every shipped spec, and read the bundle with the real reader |
| A merge proposal printed host text without masking it | the store refused it, so the test of the store passed | plant a secret and an escape sequence in every input and look at every **output** |
| A result word of one skill was unknown to the other | each had its own synthetic sample | feed the real output of one skill to the next |
| One missing input (no mount table) refused the whole next visit | tests supplied it | take each optional input away once |

## Adding a second system (Windows, 2026-12-24)

- Keep the seams, change the ends. The bundle format, the fact tables, the category ids, the judge and the sheets
  stayed; new were the runner, the parsers into the same tables, the links from category to step, and texts with the
  suffix `.win`. One module word, set from the recorded answer when the workspace opens, picks all of them.
- A shell script on Windows needs fewer programs, not more: registry, CIM and .NET inside one process gave everything
  but the audit policy and whole event logs. That removes most of what security products react to.
- Some questions start a service: `Win32_ShadowCopy` starts VSS, `Win32_QuickFixEngineering` the servicing stack.
  Compare the services before and after the run and print what started.
- A generated table needs its own lint. The generator left the data class empty, and nothing failed: restricted files
  simply stayed readable. The rule "every row has a class" was written after that.
- A flag the collector sets is worth nothing until a rule reads it. On the first real server the web step marked every
  exploit attempt and no rule asked about them; a person found them by reading. For each field of a step, name the rule,
  table or reader that uses it.
- "Runs already" must cover everything a question wakes. Asking for shadow copies while one of two services ran started the
  other; only a machine that had just started showed it.
- Ask for a class, not a command: where a product was taken off its commands can stay behind and fail in words of the
  host's language, and "absent" is then reported as "failed".
- Write the report once for a real host before calling the reader done. Without an incident the first pages held only zeros
  while the faults that were found stood in a table at the end; what stands to be acted on now comes first.
- What a system brings by the hundred is one question with its members. A clean Windows raised 193 questions, then 80.
- Run it as an ordinary administrator too, not only as SYSTEM.
- A look-back day is a limit of the answer. A step that saw events or changes only from a later day than the incident
  counts as partial, whatever its status word says.
- Porting finds faults of the first system: comparing `tcp` with `tcp6` had made a port that is open on IPv6 alone "closed".

## Letting an agent correct a script in the field

- Users in the field cannot update an installed skill, so the correction is a copy that lives in one audit, never a
  change of the release: the published hash and the machines it was tested on stay valid.
- In a rich shell a list of words does not hold, neither of bad ones nor of the ones the release uses. The first gate
  compared words, passed its own 60 refusals, and an independent reviewer went around it in twelve ways: a comment that
  starts behind a quote, `./cmd.exe`, `ForEach-Object('Delete')`, a name put together from two texts.
- What held: walk the changed text beside the release, word by word. A word is the release's in its place or part of a
  few forms that are read by a small grammar; what fits no form is refused. That costs some honest changes.
- A comment can be code: `#Requires` loads a module before the first line runs. And a harmless report cell can print
  what the release keeps back on purpose, such as a stored password.
- A line can be a guard without looking like one: a filter that asks whether a service runs stands before the question
  that would start it.
- Test that a refusal is for the line and not for its place: the first cases were refused because nothing could be
  added where they stood.
- The release must pass its own check, and a list of forbidden lines must fail it, each for the reason meant.

## Rules to take away

- Write the end-to-end chain before the second feature, on real images, and keep it in the repository.
- A shell needs its own linter: which programs may be named, where a variable may reach a command, one place that
  starts programs, one place that writes to the screen.
- Old shells decide the style. bash 3.2 has no associative arrays and an empty array under `set -u` is an error;
  test on the oldest image from the first day.
- Emulated old images need four times the deadline. Do not run other container tests beside a full matrix: the
  timeouts look like faults.
- Run the rules on a machine nobody attacked and count what they raise. On three fresh virtual machines the anomaly
  rules asked 892 to 1,098 questions, in containers a few dozen: no container has units, hundreds of packages
  installed in one go, or kernel workers that end while they are read.
- Compare what the program says about itself with the files. The runner looked for its own output below `/`, so it never
  read back one size: caps were counted from reservations, and whole log groups were skipped without a word. Three
  hundred unit tests and a nine-image matrix passed; a figure of 506 MB beside 2 MB of files gave it away.
- An old kernel is a system of its own: on 2.6.18 there are no namespaces, `dd` has no `nofollow`, and a new `scp`
  cannot copy a folder there. A container of CentOS 5 runs on a new kernel and shows none of it.
- A container is no machine: no kernel audit, no service manager, no own disks. Say "tested in containers", keep
  the DRAFT mark until a real machine was seen.
- Count the reader's work. One host gave about 140 parts that a person or an agent has to read. A skill that
  hides that number promises more than it gives.
