---
type: Playbook
title: Records an agent keeps - derived lists, fenced sources, erasable mistakes (incident-brief)
description: >
  How to build a skill whose product is a record that others act on: the
  script is the only writer, the list that matters is computed and accepted
  by the user, third-party text is read only through a fenced reader, and a
  secret entered by mistake can be erased. What two fresh reviewers and the
  evals found on the first version, and which tests they showed to be missing.
tags:
  - skill-authoring
  - incident-brief
  - prompt-injection
  - review
  - testing
sources:
  - resource: file:///Users/keng/Coding/gitkeng/skills-kengjudd/skills/incident-brief/scripts/brief.py
    title: The writer of the record, its entry checks and the rules of validate, as shipped in incident-brief 1.0.0
  - resource: file:///Users/keng/Coding/gitkeng/skills-kengjudd/skills/incident-brief/scripts/view.py
    title: The fenced reader and the credential patterns, shared by two skills
  - resource: file:///Users/keng/Coding/gitkeng/skills-kengjudd/skills/incident-brief/scripts/tests/test_brief.py
    title: The tests, one per rule of validate and one per review finding
  - resource: https://attack.mitre.org/tactics/enterprise/
    title: MITRE ATT&CK enterprise tactics - the names behind assets/tactics.tsv (shown as content v20.1 on 2026-12-22)
generated:
  by: claude-code/claude-opus-5-6
  at: 2026-12-23
status: draft
---

# Records an agent keeps

`incident-brief` writes one folder that a person reads and another skill plans from. These points are
about the kind of skill, not about incidents.

## What carried its weight

- **One writer.** `brief.py` writes `brief.json`; the agent sends typed entries as JSON on standard input,
  through a quoted heredoc. A list of entries is taken whole or not at all.
- **Derive, do not type, the list that matters.** The agent enters facts; the script computes what must be
  verified, prints it with an id over the list **and** the facts it rests on, and writes it only for that id.
  A change between "shown" and "accepted" is then refused by itself.
- **Refusals that teach.** "a claim names one artefact; a statement such as ... is entered with
  \"universal\": true" ends a wrong path in one step.
- **A fenced reader as the only door to third-party text.** Files are opened by registered id, bytes are
  compared with the registered hash, the marker changes on every call, invisible and direction characters
  are shown as code points, values shaped like credentials are masked.
- **Say what a result does not say.** `validate` ends with "this says nothing about any host", and the first
  screen of the rendering says the same.

## What the first version got wrong

| Fault | Found by | Rule to take away |
|---|---|---|
| Commands started side by side lost entries and still said "written" | adversarial reviewer | agents issue parallel tool calls: take a file lock for the whole command, and test with real parallel processes |
| A change after the acceptance did not make it stale; an indicator added later left a state nobody could leave | both reviewers | hash everything an acceptance rests on, and check that every failure has a command that clears it |
| Only the first line of a private key was masked | adversarial reviewer | masking line by line needs a state that also runs over the lines before the range |
| A secret entered by mistake stayed in the history of corrections | user-role reviewer | a record that keeps old text needs an erase |
| One sentence template for eleven cases gave nonsense in Thai | user-role reviewer | let a native reader read every generated sentence; write them one by one |
| The value the user must not store appeared in a command that checked its absence | eval | say "in no command, file or answer, not even to check" |
| Ordinary prose ("Authentication bypass: CVE-...") was refused as a credential | adversarial reviewer | use a stricter test for prose the agent writes than for text it displays |

## Testing

- For each rule of a validator: a record that breaks this rule and no other, and a test that lists the rules
  in the code and fails when one has no case, no text and no line in the reference.
- **Remove the rule and see a test fail.** Of 24 changes a reviewer tried, 20 went unnoticed by 79 tests that
  all succeeded. After the fixes 22 were tried again and 4 were left; each got a test.
- Build credential-shaped strings from parts at run time. A stored one is found by scanners and read by agents.
- Two reviewers with different jobs: one only breaks, one only uses the skill from its own text. They shared
  one finding out of about forty.

Related: [destructive-step gates](/skill-authoring/destructive-step-gates.md).
