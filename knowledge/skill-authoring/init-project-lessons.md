---
type: Playbook
title: Lessons from building the init-project skill
description: >-
  What building an orchestrator-sized skill taught: canonical file plus thin
  adapters (and why imports cannot carry content), bounding every loop rather
  than only specifying it, the dead-end classes only an end-to-end run finds,
  the cost/re-run/harness classes only a review panel finds, marker
  idempotency, verbatim-vs-language conflicts, trigger wording against a
  built-in command, and how fast agent facts expire (native support that is
  conditional, renamed products, adapters other agents also read), how a
  version check against a frozen source stays green forever, and what a second
  re-verification of the agent facts found.
tags:
  - skills
  - authoring
  - orchestration
  - review
  - agents-md
  - playbook
sources:
  - resource: ../../skills/init-project/SKILL.md
    title: The skill this playbook is about (init-project 1.5.1, repo v0.23.1)
  - resource: ../../skills/init-project/references/agent-context-matrix.md
    title: The per-agent matrix, re-verified on 2026-09-23 and 2026-12-30 (sections 11 and 13 below)
  - resource: ../../docs/init-project-expert-review-2026-09-06.md
    title: The six-expert review whose 56 proposals produced 1.1.0 (section 10 below)
  - resource: ../../skills/init-project/references/expert-review-protocol.md
    title: Adaptive review protocol as shipped (roster cap, convergence, adjudication)
  - resource: ../../skills/init-project/references/context-file-guidelines.md
    title: Content budget, cut order, merge semantics, standing-rules pointer
  - resource: https://github.com/GoogleCloudPlatform/open-knowledge-format/commit/8a8ff87bfd3847c34c9ddd4fbfd9296be2aee4a3
    title: The commit that deprecated the spec repository the check was reading (section 12 below)
generated:
  by: claude-code/claude-opus-5-6
  at: "2026-12-30T04:44:16Z"
status: stable
---

# Lessons from building the init-project skill

`init-project` is the largest skill in this repo: an orchestrator that
interviews the user, researches, writes an OKF knowledge base into a target
project, generates a canonical `AGENTS.md` plus per-agent adapters, and runs an
adaptive expert review — 439 lines of SKILL.md over nine references, two
asset trees and a validator. It was built once, then **hardened three
times**: two full end-to-end runs against real directories, a four-domain
expert panel (loop, harness, context, and prompt engineering) whose findings
were all accepted and applied in one wave (59 applied as written, 6 adapted,
none dropped) followed by a second round for four breakages the wave itself
introduced, and — for 1.1.0 — a six-expert review with two-lens verification
(section 10).

This document keeps the transferable part. The per-agent facts the skill is
built on live in
[/agents/agent-init-conventions.md](/agents/agent-init-conventions.md); the
general authoring rules it obeys live in
[/skill-authoring/best-practices.md](/skill-authoring/best-practices.md).

## 1. One canonical file, thin adapters — imports cannot carry content

The design question was where the substance goes when N agents each read a
different file. The answer came from research, not preference — every per-agent
fact below is sourced in
[/agents/agent-init-conventions.md](/agents/agent-init-conventions.md):

- Only **2 of 12** target agents need an adapter at all (Claude Code and
  Gemini CLI); every other one reads `AGENTS.md` in some form.
- **5 of 12 expand no imports at all.** So a canonical file that delegates its
  substance to `@`-referenced files silently loses that substance on nearly
  half the target set.

(Counts as of 1.0.0. The 2026-09-23 re-verification — section 11 — made the
target set 14; still only Claude Code and Gemini CLI get an adapter, Goose
turned out to expand `@` after all, and four agents are now confirmed not to
expand imports with five more undocumented or opt-in.)

Hence the rule the skill enforces: **imports are an adapter mechanism, not a
content-organization one — the canonical file must be self-contained**, and an
adapter contains the import line plus only what is true of that agent and false
of the others — labeled with that agent's name since 1.2.0, because other
agents load the same file (section 11).

Generalizing: when a skill emits files for several consumers, the research
question is not "does consumer X read this file" but "does X read it *the same
way*". First-match-wins selection (in Zed a stray `.cursorrules` shadows
`AGENTS.md` entirely — see
[/specs/agents-md-standard.md](/specs/agents-md-standard.md)), concatenation,
byte caps, and import expansion all differ per agent, and each one changes what
you are allowed to write.

## 2. Ask, don't assume — then gate the ask itself

The skill's first iron rule is that every consequential decision is asked, never
assumed. The panel found the hole: that rule is **unsatisfiable in a headless
run** (`-p`, CI, a subagent with no user channel), and the natural fallback is
silent default substitution — exactly what the rule exists to prevent.

The fix became iron rule 4: *if you cannot ask, do not write*. With no user
channel, create no files, emit the full question list, and stop.

Any skill whose correctness depends on a user channel needs the same capability
gate. Interactive-only assumptions are invisible until they are not.

## 3. Bound the loops, not just the content

The loop panel's verdict on the pre-panel skill was blunt: content well
specified, **9 loops, 0 bounds**. Every "for each X, do Y" in a skill is a loop,
and prose loops have no natural terminator.

The worst one: "create a knowledge concept for each technology, and expand it
into follow-up questions" is a rewrite relation with no depth limit. One
scenario produced 9 concepts and 27 extra questions; another produced none —
same instructions. The bounds now shipped:

- expansion depth **1**, expansion items terminal (second-order technologies
  become one-line mentions, not new concepts);
- expand only technologies the user chose **as a project decision** — ecosystem
  defaults accepted from a recommendation do not expand;
- a hard **25-question ceiling** with an explicit continue / recommend-the-rest
  / defer ask, deferred items joining the gap list;
- a **cost preview** — show the number of questions before spending them;
- research effort bounded at 3 fetches per technology, with per-field "not
  applicable" allowed and a gap recorded instead of a stall;
- review **convergence**: one pass plus one re-check of only what changed, never
  a third.

Measured effect on the same scenario: **44 questions → 18**, with the same
output. Bounding a loop is not a quality trade; unbounded loops were paying for
nothing.

## 4. Adaptive review is right, but adaptive means unbounded by default

The skill picks its reviewers from what the run actually produced — the agents
selected, the knowledge subjects written — instead of a fixed roster. That is
the correct shape: a run touching two agents should not pay for six reviewers.

It is also unbounded by construction. One run spawned **11 review passes**. The
protocol now caps the roster at 5 domain reviewers plus 2 standing ones, groups
technologies by shared review surface, **names the grouping in the report**, and
never drops a technology silently.

The second half of a review protocol is adjudication, and it is easy to omit.
"Apply the accepted findings" is not executable when nothing says who accepts,
against what bar, or where a rejection goes. As shipped: the orchestrator
accepts by default and rejects only against an explicit user decision, an iron
rule, or a sourced fact; anything conflicting with a user decision goes back to
the user; every rejection is recorded with a one-line reason in the final
report.

## 5. What the end-to-end runs caught that inspection did not

Two runs (empty directory; existing codebase with merge into a pre-existing
`AGENTS.md`) produced six defects, in two classes — neither visible while
reading the documents one at a time.

**(a) Data the workflow demands but never collects.** The empty-directory run
hit a hard stop in Phase 3: the templates carry `<Project name>` and a project
purpose, the skill forbids any `<...>` placeholder surviving into the target,
and its iron rules forbid inventing one — yet **no interview topic asked for
either**. The only path that produces a name and purpose was "read the existing
README", which an empty directory does not have. Fixed by adding a Project
identity topic. Same class, smaller: a reference promised that context files
hold "the commands an agent runs directly" while the template had no section to
put them in.

**(b) Rules that are individually right and jointly unsatisfiable on one
input.** The codebase run hit two:

- The KB iron rule demanded a resolvable URL for every fact, while the
  knowledge-base preset explicitly invites seeding from an in-repo README that
  has no URL. The rule was simply too narrow — the format already allows a
  path-valued source.
- A user-chosen KB update cadence ("monthly") contradicted the verbatim
  standing-rules block, which says the KB is written *after finishing any piece
  of work*. Two conflicting rules in one generated file, failing the skill's own
  "no two rules conflict" review bar, with no remedy the skill permitted.

Plus two pure-inspection defects the runs surfaced only because someone was
looking: a dangling requirement ID (`R9`) that existed in the internal plan and
in no shipped file, and a format the guide called "fixed" that contradicted the
skeleton the same skill ships.

**The principle:** run the skill on the inputs where a required field has no
source, and where two rules meet. A run is the only thing that forces every rule
to hold *at once*, on one input.

**The second-order lesson:** a fix for a jointly-unsatisfiable pair can itself be
wrong in a way only re-checking catches. The "allow in-project sources" fix
cited a spec category that does not exist (the spec defines absolute URL,
bundle-relative `/…`, and ordinary relative path — and a bare `README.md` inside
the KB folder resolves *inside* it, not to the project README above). The
cadence fix told the generator to override "the bullet it supersedes" when a
non-default cadence conflicts with **two** bullets, leaving the second one
broken. Re-check a fix against the spec text and against every rule it touches,
not just the one that failed.

## 6. What the panel caught that the runs could not

A run proves one path. It cannot see cost, second runs, other harnesses, or
drift between duplicated rules.

- **Cost** — section 3. A loop that happens to terminate looks fine in a
  transcript.
- **Harness assumptions.** No ask channel (section 2). A version check
  hard-coded as `curl | grep`, which falsely branches to "offline" on a harness
  with a fetch tool but no shell — a shell network error is not evidence of
  being offline. Unconditional skeleton instantiation that overwrites an
  existing index and log on a partial re-run. An unvalidated folder name that
  can collide with an existing directory on a case-insensitive filesystem.
- **Duplication drift.** One standing-rules block was kept byte-identical in
  two files "by contract", and the reconciliation rules referenced its bullets
  **by ordinal** — reorder the block and the overrides silently point at the
  wrong rules. Merge semantics was stated four times and had *already* drifted
  between copies. Fix: one source of truth (the template), other sites become
  pointers, and cross-references anchor to bullet **text**, never position.
- **Unmetered reads.** A 512-line reference was loaded whole when a run needs
  one section per selected agent — 71–86% dead weight. Progressive disclosure
  works at file granularity only until a file gets big; then it needs a "read
  only the `## <agent>` section" instruction and a `## Contents` list to make
  that possible.
- **Emergent behavior is a missing instruction, not a success.** Both runs
  warned the user that an agent's native `/init` could clobber the generated
  file — good behavior that appeared in no instruction. In one run that
  emergent warning contained an *invented* claim contradicting the researched
  matrix. If a run does the right thing for a reason the skill never states,
  write the reason down; you are otherwise depending on the model's mood.
- **A large fix wave needs its own review round.** Applying ~65 changes at once
  introduced four new Important contradictions (scope of "expand", where markers
  reach, when the batched ask applies, when existence checks happen). Budget the
  second round.

## 7. Marker idempotency: a writer must recognize its own writes

Originally the skill wrapped generated content in
`<!-- init-project:start -->` / `<!-- init-project:end -->` **only when merging
into a file that already existed**. Fresh files therefore carried no markers, so
a second run could not distinguish its own previous output from the user's
content and appended a full second copy of everything — 82 lines to 164, past
the file's own 150-line budget, and toward another agent's silent 32 KiB
truncation.

Markers are now **unconditional on every generated file**, including the
knowledge-base index, which makes the skill's re-run promise literally true:
*what is between the markers is replaced in place; nothing outside them is
touched*. Two consequences follow directly:

- Markers are matched literally, so they can never be translated (section 8).
- Re-run detection becomes possible at all: a Phase 0 that finds the markers can
  show the previous answers, ask only what changed, and re-research only what is
  stale — making run 2 cheaper than run 1 instead of more expensive.

For any skill that writes into files it may write again, **decide the identity
mechanism first**. Every re-run behavior you can offer is downstream of it.

## 8. A language answer and a verbatim block contradict each other

The skill asks the user which language to write in, and separately ships blocks
that must be reproduced character for character. On a Thai run those two rules
are mutually unsatisfiable, and the same instructions produced three different
behaviors across runs.

The resolution is an explicit **never-translated list** — the standing-rules and
Karpathy blocks, the four HTML markers, YAML keys and `type:` values — with
everything else following the user's answer, plus a one-line note *in the chosen
language* above each fixed block saying it is verbatim from the skill and must
not be edited. Whenever a skill offers a language/style choice, enumerate what
the choice does not apply to; silence there is a defect, not a default.

## 9. Trigger wording: name the built-in you are not

Trigger testing (best-practices §7) showed the description matching Claude
Code's built-in `/init` slash command. One anti-trigger clause naming it — and
what it does instead (writes a single `CLAUDE.md`, no knowledge base) — fixed
it. Final tests: **7/7**, including a bare `/init` prompt where the model
correctly named the built-in rather than the skill.

The harness panel added the other half: some agents inject only ~250 characters
of a description. A description that opens with a capability blurb and ends with
its triggers shows **zero triggers** in that window. Front-load "Use when …" and
the concrete trigger phrases (English before Thai, since the truncation is by
character), put the capability blurb after, and anti-triggers last. Re-run the
trigger tests after any description rewrite — they are cheap and they are the
only evidence that a rewrite did not break discovery.

## 10. What a verified review panel adds to a working skill

1.0.0 passed its runs and its first panel. A second panel of six experts
(prompt, context, agent, knowledge-base, harness, loop engineering) plus a
completeness critic, with every proposal re-checked by two independent
reviewers — one asking *is the quoted evidence real and the priority
right*, the other *can this be applied as written without breaking a repo
rule or another proposal* — found 56 defects and refuted none. Almost every
one lived **at a seam**, not inside a rule:

- **Two correct rules, one input.** The 25-question ceiling counted consent
  asks and offered "take recommendations" as an exit — which for a replace
  ask is a silent overwrite. The fix is a *type system for questions*:
  interview questions count, consent asks are a closed set that never
  counts and is never answered by recommendation, and the post-plan consent
  turns are a fixed number (four), not "one per artifact".
- **State the workflow demands but nobody records.** Phase 0 promised to
  recover the previous answers; no file held them. Now one run record
  (`init-project-run.md`, an OKF `Decision` with flat, namespaced,
  parser-safe keys) is written the moment `<kb>/` exists and is the arbiter
  of every Phase 0 state — before that moment, a chat ledger re-emitted at
  two fixed points survives compaction.
- **Idempotency claimed in prose, contradicted in detail.** The index block
  was "replaced" in one file and "never overwritten" in another; a merge
  into a marked file overwrote a consumer's in-block edits without showing
  them. The block is now rebuilt as a *union*, marked files get one batched
  block diff, and skill-owned files are exempt from the batched-amend ask
  by a frontmatter key, not by filename.
- **Checks that are orders, not checks.** `grep <` could never come back
  clean because the markers start with `<`. Every deterministic check moved
  into `scripts/validate_output.py` (stdlib, failure-only, exit codes, a
  pinned YAML subset, `--self` for the skill itself) with a normative
  `self-check.md` and a two-retry fix loop — the same shape the sibling
  skills already shipped.
- **The generated project outlives the run.** Standing rules told every
  consumer to write the KB, but nothing in the project said how. A
  maintenance asset now travels with every bundle, the standing block was
  rewritten to point at it, and every shipped version of that block is
  archived so a re-run can recognize its own older output.
- **Verification amends more than it refutes.** Of 56 proposals, 55 were
  amended by at least one lens. The recurring amendments were the same
  three every time: the proposal cited a file another proposal creates
  (order the wave), it added lines to a SKILL.md that had one line of
  headroom (cut first, then add pointers), or its wording collided with a
  rule that stays. Ordering the wave (labels → cut → new references →
  content → validator → description tests → bookkeeping last) mattered more
  than any single change, and the bookkeeping proposal — two commits had
  touched the skill after a release without a version bump — went last so
  that the recorded numbers were final.

The one-line lesson: **a skill's second review is about its seams, and a
seam fix needs a place to live** (a reference section, a record key, a
validator check) — a sentence in SKILL.md is where the last review's fixes
went to conflict with each other.

## 11. Agent facts expire in weeks — re-verify, and read "native" as a condition

The matrix was verified on 2026-08-31. Re-verifying it on 2026-09-23 (1.2.0)
found, in three weeks:

- **The headline change was conditional.** Claude Code 2.1.277 reads
  `AGENTS.md` natively — but only without a `CLAUDE.md` or
  `CLAUDE.local.md`, and only in sessions that fetch feature flags. On the
  maintainer's own machine the flag fetch was off, and a `claude -p` session
  in a directory holding only `AGENTS.md` saw no instructions. Following the
  headline ("now native, drop the adapter") would have silently disabled
  the skill's output for its own author. The Fallback rule now asks whether
  direct reading can be switched off by conditions the agent's own file is
  not subject to
  ([/decisions/2026-09-23-claude-code-keeps-import-adapter.md](/decisions/2026-09-23-claude-code-keeps-import-adapter.md)).
- **Products are facts too.** Windsurf had become Devin Desktop (2026-06-02)
  and its agent was removed (2026-09-08); the Python Kimi CLI was archived
  in favor of Kimi Code; Goose and the AGENTS.md spec repo changed GitHub
  organizations. A re-verification must check identity and ownership, not
  only field values — a researcher told to "document Windsurf" correctly
  stopped at the rename and asked.
- **Readers of other agents' files.** Cursor, GitHub Copilot and Devin load
  a root `CLAUDE.md` next to `AGENTS.md`; Antigravity and Copilot load
  `GEMINI.md`. An adapter's notes, written as "true of this agent and false
  of the others", therefore reach the others. The fix went into the asset
  (each note line carries `**<Agent name>:**`) rather than into prose —
  SKILL.md had 82 bytes of headroom, and a template line cannot be skipped.
- **Undocumented behavior ships.** ZCode 3.14.3 has a built-in `/init` that
  edits `AGENTS.md`; its docs still list two other commands. Only local
  inspection of the installed app found it. Codex's "untrusted projects load
  no project instructions" exists only in source and a merged PR.
- **An old record can simply be wrong.** Goose's `@` include had been
  documented since at least 2025-12, yet the matrix said "No". Every "No" and
  "none" in a matrix deserves the same re-check as every "Yes".
- **Restatements drift first.** SKILL.md's edge case restated each agent's
  init-command behavior; it was the first sentence to go stale, and now
  points at the extract instead.

Practice that came out of it: fan the re-verification out per agent group
with the recorded text as the diff baseline, demand a verbatim quote and URL
for every change, then spot-check each finding that changes a decision
before writing it down — about ten researcher claims were reworded or
dropped at that step because the cited page did not say them. The concept that mirrors the matrix now carries
`stale_after`.

## 12. A check against a frozen source never fails (1.5.0)

OKF moved to its own GitHub organisation on 2026-11-18 and published 0.3
there. This repo's freshness script, the skill, and every project the skill
had generated went on reading the old repository, which stays at 0.2, and
reported "up to date" for six weeks. The owner noticed, not the check.

- **Compare the source, not only the version.** A version check has a third
  answer besides *same* and *newer*: *this source proves nothing*. The signals
  are a deprecation notice above the version line, a version older than the
  one already known, or a 404. The script and the skill now read down to the
  version line instead of grepping for it; the old grep skipped the notice.
- **A URL shipped into other projects cannot be recalled.** Projects made by
  1.4.0 or earlier will never discover 0.3 alone. The one repair is a re-run
  of the updated skill, so a re-run needed a cheap *upgrade only* path:
  without it, an upgrade meant a fresh interview and up to ten technologies
  re-researched.
- **"Nothing to convert" is still a migration.** For bundles this skill wrote,
  0.2 to 0.3 changes no concept, and an agent that concludes "nothing to do"
  leaves the old version in place for good. The guide says so explicitly.
- **Declaring a version can change the meaning of old text.** Under 0.3 a
  `verified` entry older than `generated.at` stops counting. The skill had
  always stamped research time before write time, so every technology concept
  it wrote reads as unverified. Both now share one timestamp.
- **A tolerant validator hides what it cannot read.** The hand-written
  frontmatter reader skipped anything unfamiliar with exit 0, `tags: [a, b]`
  included, and accepted `title: Vitest: getting started`, which no YAML
  parser does. Six documents in this very bundle had that defect. "Could not
  read" is now a failure for files the run wrote.
- **A stricter validator can lock users out.** The first version of the fix
  classed a record with one bad line as *foreign*, which means "stop": the
  projects most in need of the upgrade could not start it. After tightening a
  parser, run it over what the old release accepted.
- **Two review tiers earn their cost when the second may say no.** Three
  reviewers produced 42 findings. The senior pass rejected or changed more
  than half, one of them a migration step that would have turned
  `../README.md` into `/../README.md`, and found the re-run path broken in
  seven places nobody had traced. Its last pass then found the lock-out above
  in the finished fix.

Left for a later release, with the reviewers' reasons: the standing rule that
says "edit outside the markers" while `## Commands` sits inside them; moving an
existing `CLAUDE.md`'s content into `AGENTS.md` instead of merging it; asking
one confirmation list when the manifests already answer the checklist; a
smaller review roster for small runs; splitting the preset file; eval cases.

## 13. The second re-verification: thirteen of fourteen sections moved (1.5.1)

Three months after section 11 the matrix was checked again the same way. Only
Zed had no changed fact (it gained one note). No adapter rule changed, which is the design holding:
the canonical file plus two adapters survived everything below.

- **A reason can expire while the rule stands.** The feature-flag limit that
  justified the Claude Code adapter was removed in a release published the
  day the decision was written. A decision needs its *revisit when* list, and
  a re-verification must read it: that is how this was noticed.
- **Repeat the local test, not only the reading.** The same two-directory
  `claude -p` test, on the same machine, gave the opposite answer.
- **"Yes" facts decay too.** Plain `@path` stopped inlining in Antigravity and
  in Cursor's rules, and Amp dropped absolute paths. Each had been recorded
  from a real quote that has since left the page.
- **An announced date is not an event.** Antigravity's workflows were recorded
  as retired on 2026-11-01; the date passed, and they still work.
- **A renamed product keeps its old name in users' heads.** Cursor became Grok
  Build. The section, the interview and the contents list carry both names, so
  an answer or an old run record that says "Cursor" still lands.
- **Check quotes with a script.** Fetching every URL in the file and searching
  each section's sources for each quoted sentence takes about a minute, and
  it also catches redirects. A quote that is not on the page is either stale
  or was never there.

## Checklist for the next orchestrator-sized skill

1. For every consumer of a generated artifact, record *how* it reads the file,
   not just whether — then design so the weakest reader still gets everything.
2. List the skill's loops. Give each a depth limit, a ceiling, an exit, and a
   cost preview.
3. Gate the assumptions the environment can invalidate: no user channel, no
   shell, no network, a second concurrent run.
4. Decide the write-identity mechanism (markers or equivalent) before writing
   the first template, and make it unconditional.
5. State once, point everywhere. Any rule duplicated across files will drift;
   any cross-reference by position will rot.
6. Run it end to end on the input where a required field has no source, and on
   the input where two rules meet. Then re-check each fix against the spec and
   against every rule it touches.
7. Enumerate what a user's language/style choice does *not* apply to.
8. Cap and adjudicate the review: roster limit, one pass plus one re-check, an
   explicit acceptance bar, and a recorded reason for every rejection.
9. Re-run trigger and anti-trigger tests after any description change, and name
   the built-in commands the skill must not shadow.
10. Give every question a type (counts / consent) and every consent a fixed
    slot; give run state a file with a parser-safe shape; give every
    deterministic check a script; and give every rule a single home that the
    generated output can still reach after the skill is gone.
11. Date every third-party fact and re-verify the set before each release;
    treat "supports X" as a list of conditions, check product identity as
    well as fields, ask which
    *other* consumers read each file you emit, and re-read the *revisit when*
    list of every decision that rests on those facts.
12. For every upstream you check, decide how the check notices that the
    upstream itself has moved, and how output already in the field recovers.

## Related

- [/agents/agent-init-conventions.md](/agents/agent-init-conventions.md) — the
  per-agent facts (context files, precedence, imports, native init commands)
  this skill's design conclusions rest on.
- [/skill-authoring/best-practices.md](/skill-authoring/best-practices.md) —
  description writing, progressive disclosure budgets, trigger testing.
- [/skill-authoring/validating-generated-artifacts.md](/skill-authoring/validating-generated-artifacts.md)
  — the sibling failure mode: rules that never reach every phase producing the
  artifact.
- [/specs/agents-md-standard.md](/specs/agents-md-standard.md) — the standard
  the generated canonical file follows, and why per-tool precedence is not
  portable.
