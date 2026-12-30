# Knowledge Base Log

## 2026-12-30

- **Agent matrix re-verified** (`init-project` 1.5.1, repo v0.23.1): all 14 agents against official
  sources, previous pass 2026-09-23. No adapter rule changed; only Zed had no changed fact.
  Cursor is now Grok Build (2026-11-30). Plain `@path` no longer inlines in Antigravity or in Grok
  Build rules; Kimi Code states it expands no imports; Amp dropped absolute paths. opencode V2 falls
  back to `CLAUDE.md` per directory. Kiro CLI V3 is the default. VS Code's Copilot harness replaced
  the Local one. ZCode documents `/init`. Antigravity's Workflows were not retired on 2026-11-01.
  `agents/agent-init-conventions.md` and `specs/agents-md-standard.md` updated; the latter's tool
  list from agents.md was not re-checked.
- **Decided by the owner (2026-12-30):** Claude Code 2.1.281 removed the feature-flag limit on native
  `AGENTS.md` reading, the main reason of 2026-09-23 for the adapter. The adapter stays, because a
  personal `CLAUDE.local.md` still switches native reading off
  ([decision](decisions/2026-09-23-claude-code-keeps-import-adapter.md)).
- Not covered here: `agents/skill-discovery-matrix.md` and `scripts/install.sh` still say Cursor; Grok Build's
  skill folders need their own check.
- `check-spec-versions.sh` exit 0 before the KB edits. Changelogs were searched by keyword; only
  Claude Code was tested by running it. Eval cases for `init-project`: none exist; the scenarios were
  *not run* for 1.5.1.
- **Migrated the bundle to OKF 0.3** (repo v0.23.0), from the spec's new home
  `open-knowledge-format/open-knowledge-format`. `check-spec-versions.sh` had read
  the repository deprecated on 2026-11-18 and so never reported the drift; it now
  detects that case. `specs/okf-spec.md` rewritten; root index gains `title` and
  `description`; unquoted `: ` in the source titles of six documents and one
  malformed `generated` fixed; no path field needed a change.
  `decisions/2026-08-29-repo-design.md` was amended (new repository, `type:` is a
  repo rule since 0.3), so its human review of 2026-08-29 no longer counts until
  the owner confirms the new text.
- **`init-project` 1.5.0**: OKF 0.3, moved-source guard, upgrade-only re-run, stricter
  validator with tests. Lessons in section 12 of
  [init-project lessons](skill-authoring/init-project-lessons.md); new scenario F in
  [init-project scenarios](skill-authoring/init-project-scenarios.md).
- Scenario F, Claude Code (a subagent with the user's answers given in advance): validator
  exit 0, every expected artifact present; its 14 remarks on unclear wording led to further
  edits, after which the scenario was not repeated. Scenarios A, C and E: *not run* (they need an
  interactive session or a paid headless one). The agent matrix was not re-verified; it stands at 2026-09-23.

## 2026-12-25

- **`incident-live-host-audit` 1.1.0** (repo v0.22.0): field fix for the Windows kit. How a script in a rich shell
  is held to small changes is in [host-run collectors](skill-authoring/host-run-collectors.md).

## 2026-12-23

- **`incident-live-host-audit` collects from Windows hosts** (2026-12-24): what a second system taught is in
  [host-run collectors](skill-authoring/host-run-collectors.md).
- **New skills `incident-brief` 1.0.0 and `incident-live-host-audit` 1.0.0**, and
  **`vmdk-forensic-collector` 1.2.0** (repo v0.21.0). The brief records an attack and
  derives what must be verified; the audit checks one running Linux host with a shipped
  collector that a person runs; the live-checks stage of the VMDK skill now hands over
  to the audit instead of writing commands. New concepts
  `skill-authoring/records-an-agent-keeps.md` and
  `skill-authoring/host-run-collectors.md` (both draft). `check-spec-versions.sh`
  exit 0 before the KB edits. Tested in containers of nine Linux releases; no real
  machine yet, so the kit marks itself DRAFT. Open: Windows collection, a run on a
  real host, a native reader for the Thai texts.

## 2026-12-21

- **`vmdk-forensic-collector` 1.1.0** (repo v0.20.0): XFS v4/v5 reader with
  log clean/dirty check and the `xfs-log` raw row. Tested on images made by a
  real kernel in privileged Docker, expected values from the kernel and
  xfsprogs; accepted on a real image outside the repository (read-only, no
  deletion, no data recorded here). New concept
  `skill-authoring/kernel-made-filesystem-fixtures.md` (draft); one line added
  to `destructive-step-gates.md`. `check-spec-versions.sh` exit 0 before the
  KB edits. Open: fixtures from older mkfs versions (RHEL 7) not made.

## 2026-12-20

- **New skill `vmdk-forensic-collector` 1.0.0** (repo v0.19.0), built at
  Kongsak's request: collects evidence from VMDK images of attacked servers
  into a traceable evidence set and gates deleting the image. Standard-library
  Python scripts (container, volume and filesystem readers, extract, sweep,
  verify, review, gate, delete), 14 sourced artifact lists (490 rows), a
  self-test of 415 cases on synthetic images. Three review rounds with fresh
  reviewers; acceptance on real images was done outside this repository,
  read-only, without any deletion, and none of its data is recorded here.
  New concept `skill-authoring/destructive-step-gates.md` (draft): the gate
  as a script, the fixed confirmation block the user types, acknowledgements
  only when the gate asks, review bound to the evidence by hashes, the bug
  classes the reviews kept finding, and what the stdlib parsers do not read
  (XFS, FAT, shadow-copy stores). Three eval cases added
  (`vmdk-forensic-collector-thai-collect`, `-refuses-delete`,
  `-ignores-convert-question`) on one synthetic image; their result is in
  `CHANGELOG.md`. `check-spec-versions.sh` exit 0 before the KB edits.
  Open: cross-check with an independent tool never exercised; XFS reader.

## 2026-11-08

- **Open items of the review closed** (repo v0.18.0; init-project 1.4.0,
  doc2markdown 1.2.1), unattended at Kongsak's request ("ทำทั้ง 3 ข้อ").
  init-project: Phase 2 and 3 full text to `references/phase-research.md`
  and `references/phase-kb.md`, body ≈4,094 tokens — within 2% of the 4,000
  target the review set; the bold-label grep and the `--self` gate both
  pass. doc2markdown: a synthetic Thai PDF fixture (reportlab + the macOS
  Ayuthaya font, every ำ written as ํ + า) exercised the repair path and
  exposed a gap — a pair split by a line break (`ขอกํ` / `าหนด`) was left
  unrepaired because the adjacent-pair replacement runs per line; fixed at
  block level in `pdf_text.py` (1.2.1), pinned by `no-stray-nikhahit` and a
  `กำหนด` requirement in the new `doc2markdown-thai-pdf` case (2/2 runs,
  7/7 graders). The first fixture draft had a SARA AM ratio of 0.4 and
  tripped the "text layer unreliable → OCR everything" heuristic
  (`SARA_AM_RATIO_LIMIT = 0.35`): a reminder that the heuristic assumes
  natural ำ density; the fixture was rewritten to 0.08. Eval Δ for both
  doc2markdown cases stays 0 — Claude reads PDFs and docx visually without
  the skill — so those cases guard the scripts' behaviour, not a baseline
  gap. **codebase-analysis parallel mode ran end to end** on a
  synthetic 14-file Python service (`evals/codebase-analysis-parallel-smoke`,
  1 run, 20 min, ≈$8.78): 6 subagents, resolver and validator ran, `.work/`
  removed, no placeholder left — 8/8 graders. The run surfaced two defects:
  the skill's own validator could not parse the `>-` description that
  release 0.15.0 introduced (so every output-tree validation would have
  failed on the frontmatter group — the sequential path was affected too,
  undetected because no run happened between 0.15.0 and now), and the
  resolver's `delta` included non-finding keys the validator rejects. Both
  fixed in codebase-analysis 2.1.1 and re-validated on the kept tree (7/7
  groups). Observations for the protocol: the orchestrator assigned registry
  ownership per phase on its own and had no duplicate registrations (now a
  rule in parallel-phases.md); one subagent was refused a file write by the
  harness and the orchestrator wrote it from the returned content (now a
  documented fallback); Apple's git shim is unusable in the sandbox, so the
  run had no churn data. Lesson for the repo: a description rewrite is a
  skill-content change for any skill whose validator reads its own
  SKILL.md — run that validator, not just `claude plugin validate`.

- **Phase 5 of the review** (repo v0.17.0; codebase-analysis 2.1.0). The
  skill gains an optional parallel mode: Phases 2–5 then 6–7 as concurrent
  subagents, aliases minted once at Phase 8 by the new
  `scripts/resolve_aliases.py` from canonical keys and `{{alias:…}}`
  placeholders (Playbook /skill-authoring/parallel-phase-skills.md). The
  resolver was tested on synthetic fragments only; no end-to-end parallel run
  yet — recorded as the open item. `scripts/check-spec-versions.sh` now also
  compares `spec_source_commit` in /specs/agent-skills-spec.md (217be548739f,
  2026-08-04) with the last commit touching `docs/specification.mdx`, so
  CLAUDE.md rule 5 covers both specs; both checks passed on 2026-11-08.
  Still open from the review: init-project Phase 2–3 to references for the
  4,000-token target (needs the maintainer's OK), and a doc2markdown fixture
  with damaged Thai text so the eval Δ reflects the extractor's value.

- **Phase 4 of the review** (repo v0.16.0; doc2markdown 1.2.0, init-project
  1.3.0). doc2markdown: the eval fixture exposed two extractor defects — list
  items numbered through the paragraph *style* came out as paragraphs, and
  merged-cell detection keyed on `id()` of lxml proxies blanked unrelated
  table cells — both fixed in `extract_docx.py` and pinned by a new
  `bullets-preserved` grader; SKILL.md split into `references/{pdf,docx-xlsx,
  pptx}.md` read by kind (≈4,320 → ≈2,311 tokens). Eval
  `doc2markdown-thai-docx` with 1.2.0: 3/3 runs, 5/5 graders, 42–50 s, ≈$0.22
  per run. init-project: Phase 1 topics and Phase 4 steps summarised to one
  line each with full text in `references/phase-interview.md` and
  `references/phase-context-files.md` (≈6,350 → ≈4,926 tokens, under the
  5,000-token re-attach budget; the 4,000 target would need Phase 2–3 moved
  too — not done); `--self` gate exit 0. Technique note: the bold step
  labels other references cite stayed in SKILL.md so no cross-reference
  broke — checked by grep before the gate.

- **Phase 3 of the review — first eval suite** (repo v0.15.1, no skill
  changed). Four cases under `evals/` for `claude plugin eval` (Claude Code
  2.1.319), run the same day with 3 runs per arm, `--threshold 0.8`: **4/4
  cases pass, suite score 1.00, cost ≈ $3.95, 200 s at `-j 4`**. Per case:
  `git-commit-thai-commit` with 1.00 / without 0.33, **Δ +0.67** — without
  the skill Claude never produced an emoji + type subject and never split
  the two concerns, with it 3/3 runs proposed two commits and stopped for
  approval (no `git commit` ran in any arm); `doc2markdown-thai-docx` with
  1.00 / without 1.00, **Δ 0** — the skill fired and ran the bundled
  extractor every time, but on a clean python-docx fixture the baseline
  wrote its own docx reader and reached the same graders in 6 turns / 26 s
  against 9 turns / 60 s with the skill, so this fixture does not exercise
  what the scripts exist for (Thai SARA AM repair, body order, OCR); both
  anti-trigger cases 1.00 in both arms (the skills stayed silent, the task
  was still done). Runner lessons: a pattern grant such as `Bash(git *)`
  fails as soon as a skill chains commands with `&&`, so the suite grants
  `Bash` whole and relies on the sandbox; Apple's `/usr/bin/git` shim cannot
  write its xcrun cache inside the sandbox, and the agent fell back to
  Homebrew git on its own; `--case` takes one glob. Skill defect observed:
  `extract_docx.py` rendered Word bullet items as plain paragraphs and the
  agent fixed them by hand (3/3 runs) — a candidate for doc2markdown 1.2.0.
  Decision /decisions/2026-11-08-eval-suite-layout.md amended to the layout
  the runner supports (fixtures inside the case directory via `scaffold.sh`).

- **Phase 2 of the review** (repo v0.15.0; every skill a patch,
  creating-skills 1.3.0) — the shared format: `## Updating` cut to the
  template's short form in all seven skills (≈100 tokens saved per
  activation each) and the reload fact corrected (hot reload, `/reload-skills`
  for new dirs); five descriptions rewritten so the trigger sits in the first
  240 characters (business-rules-extraction's "Triggers on:" started at ~300;
  init-project 915 → 654 chars; git-commit 611 → 488); git-commit's
  `allowed-tools` converted to the spec's space-separated string after the
  Claude Code docs confirmed they accept "a space- or comma-separated string,
  or a YAML list" while the spec and other agents define only the string; a
  `## Contents` list added to the 14 reference files over 100 lines that lacked
  one; creating-skills gained the first-240 and 5,000-token rules, eval steps
  pointing at `evals/`, and moved its ~50-line Skill prefixes section to
  `references/skill-prefixes.md`. Hot reload observed live: the new
  descriptions appeared in the running session's skill list without a
  restart, and disabling the plugin removed the `kengjudd:` duplicates.
  /skill-authoring/update-mechanism.md records the short form.

- **Skill quality review** (repo v0.14.1, no skill changed) — all seven
  skills reviewed against the Agent Skills spec and Claude Code 2.1.319 at
  Kongsak's request ("review the current skills, research how to raise
  quality, save tokens, work faster; remove what is outdated"). Research ran
  as two parallel researchers over the official pages; every number kept was
  read on the cited page that day. Proposal and the maintainer's four
  decisions: `docs/skill-quality-review-2026-11-08.md` (outside this bundle).
  Findings that became knowledge: new Playbook
  /skill-authoring/context-budgets.md (Claude Code lists at most 1,536 chars
  of a description inside a 1% listing budget and re-attaches only the first
  5,000 tokens of a skill after compaction; ZCode shows ~250 chars, Kimi 240,
  Codex shortens first; one install channel per machine — this machine had
  the project symlinks and the `kengjudd` plugin both active, doubling the
  description cost); new Decision
  /decisions/2026-11-08-eval-suite-layout.md (`evals/` at the plugin root for
  `claude plugin eval`, synthetic fixtures, trigger + anti-trigger case per
  skill), closing the question /skill-authoring/best-practices.md §6 had
  parked. /skill-authoring/best-practices.md §1, §3, §6, §8 updated;
  /specs/agent-skills-spec.md records the 2026-10-22 donation to the Agentic
  AI Foundation, the 46-client showcase, the absence of a spec version, and
  `claude plugin eval`; /agents/skill-discovery-matrix.md re-verified: Codex
  docs moved to learn.chatgpt.com, Gemini CLI page carries the Antigravity
  CLI banner, Amp's official docs now exist (gap closed), Kimi docs URL
  updated, Claude Code still does not read `.agents/skills/` (#31005).
- **Tooling:** `plugin.json` gains `license: MIT` and the repo a root
  `LICENSE` (the plugin directory refuses a submission without one);
  `install.sh` warns when the plugin is installed alongside the symlinks;
  CLAUDE.md states the one-channel rule.
- **Deferred to the next releases** (plan in the review doc §8): shorter
  `## Updating` in every skill, descriptions rewritten so the trigger sits in
  the first 240 chars, `allowed-tools` as a string in git-commit, TOCs in 14
  reference files, the first eval cases, doc2markdown split by document
  type, init-project body under 4,000 tokens.

## 2026-09-23

- **init-project 1.2.0** (repo v0.14.0) — the agent matrix re-verified
  against official sources three weeks after 1.1.0, at Kongsak's request
  ("Claude now supports AGENTS.md; bring it and the other agents up to
  date"), and extended to fourteen agents. Research ran as six parallel
  read-only researchers with the recorded matrix text as the diff baseline;
  every finding that changed a field was spot-checked against the cited page
  or source before it was written, and roughly ten researcher claims were
  dropped or reworded at that step. Maintainer decisions (asked, not
  assumed): **keep Claude Code as `import-adapter`**
  (/decisions/2026-09-23-claude-code-keeps-import-adapter.md); **add GitHub
  Copilot and Windsurf** — and, when research found Windsurf renamed, **add
  Devin (CLI + Desktop) in its place**.
- **What changed, per agent** (all in
  /agents/agent-init-conventions.md and the skill's matrix):
  Claude Code — native `AGENTS.md` since 2.1.277 (2026-09-18) only without
  a `CLAUDE.md`/`CLAUDE.local.md` and only with feature-flag fetching;
  `/init` offers `/import`. Codex — untrusted projects load no project
  `AGENTS.md` (source, PR merged 2026-08-21); `/init` refuses to modify an
  existing file; cloud-managed config layer in the docs. Cursor — reads a
  root `CLAUDE.md` like `AGENTS.md`; `~/.cursor/rules`; more rule
  generators. opencode — one filename chosen per path, then every file of
  that name; `/init` edits `AGENTS.md`; repo now `anomalyco/opencode`.
  Gemini CLI — `context.fileName` adds to `GEMINI.md`; `/init` leaves an
  existing `GEMINI.md` alone; #28227 open; system files need secure
  ownership since v0.60.0. Zed — unchanged except the moved config page.
  Kiro — two self-contradictions recorded (custom-agent steering, CLI
  inclusion modes); Configuration Sync; workspace-roots permissions.
  Kimi CLI — archived; the section now describes Kimi Code CLI, whose
  `/init` rewrites `AGENTS.md`. Amp — workspace and web Global AGENTS.md;
  server-side managed settings. Goose — `@` includes documented since at
  least 2025-12 (the record said "No"); moved to `aaif-goose/goose`.
  ZCode — undocumented built-in `/init` that edits `AGENTS.md` (local
  inspection of 3.14.3); subagents inject `AGENTS.md` since 3.7.1.
  Antigravity — IDE read `AGENTS.md` from v1.20.5 (2026-03-09), closing the
  old "when did support land" gap; Workflows retire 2026-11-01.
- **New cross-agent fact:** Cursor, GitHub Copilot and Devin load a root
  `CLAUDE.md`; Antigravity and Copilot a root `GEMINI.md`. The adapter
  template now labels each note with its agent's name; Copilot CLI expands
  `@AGENTS.md` inside `CLAUDE.md` and so loads `AGENTS.md` twice when Claude
  Code is also selected (recorded as a known cost of the Claude Code
  decision).
- **Fallback rule** reworded: a literal reading of 1.1.0's step 1 made
  Claude Code and Gemini CLI `native`. **SKILL.md** now points at the
  extract instead of restating init-command behavior; 439 lines, 25,518
  bytes.
- **Local evidence** (Claude Code 2.1.280 on the maintainer's machine,
  `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` set): a directory with only
  `AGENTS.md` gave a `claude -p` session no instructions; adding a
  `CLAUDE.md` with `@AGENTS.md` fixed it; `/import` "isn't available in this
  environment".
- **Knowledge:** /agents/agent-init-conventions.md rewritten (fourteen
  agents, "loads another agent's file" column, `stale_after` 2026-10-23);
  /specs/agents-md-standard.md — Claude Code section rewritten, Copilot and
  Devin rows, spec repo moved to `agentsmd/agents.md`, a stale claim that
  Gemini CLI was the only non-Claude tool with `@` imports removed;
  /skill-authoring/init-project-lessons.md §11; new decision record.
- **Tests:** `validate_output.py --self` exit 0. A hand-built output with a
  labeled `CLAUDE.md` adapter passed the validator (exit 0), and the same
  file with an unreplaced `<Agent name>` failed C2 (exit 1). **Scenario E**
  passed (Claude Code 2.1.280, skill copied into a scratch directory's
  `.claude/skills/`, the 0.13.0 plugin disabled for the run): zero files
  written; the last message was the target-root consent ask. The
  description did not change, so trigger tests were not re-run. Scenarios
  A and C (interactive): not run at the time of this entry.

## 2026-09-07

- **init-project 1.1.0** (repo v0.13.0) — the fix wave from the six-expert
  review recorded in `docs/init-project-expert-review-2026-09-06.md` (56
  verified proposals, 11 maintainer decisions, 23 dropped findings) was
  applied in one release. Structural changes: every step now has a label and
  is cited by it; SKILL.md was cut to 439 lines / 25.6 KB with the Phase 6
  report, the run lifecycle (target root, detection signals, marker forms,
  Phase 0 states, run record, write plan, resume, rollback, headless gate,
  chat ledger) and the self-check moved into three new references; a fourth
  new reference archives every shipped standing-rules block. Questions now
  have a type — interview questions count toward the 25 ceiling, consent
  asks are a closed set (target root, write plan, then at most four
  post-plan turns) that never counts. Run state lives in
  `<kb>/init-project-run.md`, an OKF `Decision` with flat namespaced keys
  and double-quoted user text; the index block is rebuilt as a union on
  re-run; marked context files get one batched block diff; skill-owned files
  are marked by `init_project_asset` / `init_project_version` and bypass the
  batched-amend ask. Two assets now ship into every bundle:
  `kb-maintenance.md` (the consumer-facing format contract; standing rules
  1, 5 and 6 were rewritten to point at it, bullets 2–3 keep their anchor
  text) and, on opt-in, `karpathy-guidelines.md` vendored verbatim from
  `multica-ai/andrej-karpathy-skills` at commit `2c60614` (MIT), replacing
  the "fuller guidelines from memory" gap. `scripts/validate_output.py`
  (Python 3.9 stdlib) implements the nine checks of `self-check.md` plus
  `--detect`, `--probe-folder` and the maintainer `--self` gate; it was
  exercised on a hand-built positive fixture (exit 0) and a broken one
  (C2, C4, C6, C9 all caught). Two earlier commits (`f890369`, `baae7e5`)
  that touched the skill without a version bump are now logged in the
  CHANGELOG. Maintainer decisions: bump 1.1.0 not 2.0.0 (1.0.0 output is
  still read), single release, all panel recommendations accepted for Q-2
  to Q-11. Recorded in `/skill-authoring/init-project-lessons.md` §10 and
  the new `/skill-authoring/init-project-scenarios.md`.
- **init-project 1.1.0 — test results** (same day, Claude Code 2.1.263,
  `claude -p` with the project-scope symlink install). Trigger tests
  **5/5**: "init this project for Claude Code", "set up AGENTS.md for this
  repo", "ตั้งต้นโครงการให้ agent หน่อย", "generate CLAUDE.md and GEMINI.md
  for this project", "ตั้งค่า knowledge base ให้โปรเจกต์นี้" each invoked
  `init-project` as the first tool call. Anti-trigger tests **4/4**: bare
  `/init`, "run codex /init to create an AGENTS.md here", "I'm on Gemini
  CLI, run /init to make a GEMINI.md" invoked no skill; "analyze this
  codebase in depth and document its architecture and tech debt" invoked
  `codebase-analysis`. **Scenario E passed twice** — in this repository's
  root and in an empty scratch directory: zero files written in all nine
  headless runs; the last message was the target-root consent ask (the model
  cannot see the `-p` flag, so the ask is the probe — the scenarios playbook
  now accepts that outcome). In the repository run, `--detect` correctly
  reported *fresh* although `knowledge/` is an OKF bundle: an index without
  the markers is somebody else's bundle (signal (b) alone). Harness note,
  not a skill defect: in the scratch directory the skill was a symlink
  pointing outside the working directory, and `claude -p` denied every Read
  of its `references/` — a symlink-channel install only works headlessly
  when the skill directory resolves inside the working tree (or with
  `--add-dir`).
- **init-project 1.1.0 — scenarios A and C** (same day, interactive, Kongsak
  answering, target `/tmp/ip-scenario-a`; Claude Code). **A** (empty dir;
  coding + a free-text `backend` task type; Claude Code + Codex + ZCode; Go,
  Echo, PostgreSQL, golangci-lint; Thai files): 24/25 interview questions,
  validator exit 0, review 18 findings (15 applied, 1 user-conflict ask
  accepted — `gofmt -l` never fails — 2 rejected), re-check 4 regressions
  fixed, `--detect` reports *re-run* afterwards. **C** (re-run of A changing
  `backend/auth` to JWT): Phase 0 recovered every answer by key and asked 4
  questions; the write plan backed up six files to
  `.init-project-backup/<ts>/`; the index was rebuilt as a union (7 kept +
  1); the block diff listed 5 dropped lines and the user kept the one
  review-added line; everything outside the markers survived; record went to
  run 2 with `init_project_previous_started`; review 9 findings applied,
  re-check 2 regressions fixed; validator exit 0. **Defects the runs found
  in the skill, fixed on the branch before release:** (1) the validator's
  YAML subset rejected `description: >-`, which the skill's own assets use,
  so C4/C7 were silently skipped on every file — block scalars are now
  accepted and `self-check.md` says so; (2) the template's Karpathy line
  "Opt-out: delete this block" contradicted standing rule 5 (a re-run
  regenerates the block) — reworded; (3) the template's "Read-first rule"
  line restated standing rule 1 — removed. **Observations left open for the
  next release** (recorded here, not in the skill): the adjudication's
  closed reject list has no reason for "contradicts a reference rule" and
  no rule for two reviewers' findings contradicting each other; the bullets
  added below the verbatim standing block have no separator in the
  template, so a re-run's block diff drops the separator line a review
  added; review-applied in-block edits are not stored in the run record and
  survive a re-run only through the block-diff keep answer, which is by
  design but worth stating in `run-lifecycle.md`.

## 2026-08-31

- **codebase-analysis 2.0.0** (repo v0.12.0) — the skill formerly named
  `comprehensive-codebase-analysis` was renamed to `codebase-analysis`, a
  breaking change on both install channels (no alias is shipped; symlink
  installs must be re-created). Live references were updated across the three
  skill-authoring playbooks, the consuming `codebase-analysis-report` skill,
  `init-project`'s delegation pointer, and `business-rules-extraction`'s port
  attribution — including a `sources:` `file://` path in
  `/skill-authoring/validating-generated-artifacts.md` that would otherwise have
  dangled. Dated records keep the old name deliberately: the rename does not
  make `/decisions/2026-08-29-repo-design.md` or earlier entries of this log
  wrong, and rewriting them would misstate what was decided then. The import
  inventory in `/skill-authoring/importing-skills.md` notes the rename inline,
  following the precedent its `doc2markdown` row already set. `metadata.upstream`
  keeps the upstream's own path, which is unaffected by our renaming.
- **business-rules-extraction 1.1.0** (repo v0.11.0) — the Mermaid fix made for
  `comprehensive-codebase-analysis` in 0.9.0 was ported here, where the same gap
  was wider: the skill mandates three diagrams per domain (sequence, component,
  workflow/state) and shipped **no Mermaid check at all**, no syntax reference,
  and an acceptance bar that never mentioned rendering. Ported as check class 11
  of `scripts/validate_output.py` — the type-aware linter rule for rule, lint
  applied to every ```mermaid block anywhere under the output directory rather
  than only where a diagram is required — plus `references/mermaid-syntax.md`
  wired into step 13, worked diagram examples with the `actor`/node-id hazard in
  `references/output-templates.md`, and acceptance restated as "every block
  renders; the lint is necessary, not sufficient". **Re-calibrated in its new
  home** against mermaid 11.17.2 on a 20-block fixture shaped like a real output
  tree: 20/20 agreement, 10/10 fatal constructs caught, 0 false positives,
  including the traps that broke the original draft. Two findings recorded in
  `/skill-authoring/validating-generated-artifacts.md`: the parser confirmed
  that `;` inside a *quoted* sequence message is still fatal while the lint is
  silent on that form (an accepted false negative, now written down for the
  author rather than left implicit in the code), and that this validator reads
  nothing but the output directory named on its command line — so the 0.9.1
  self-scanning defect has no counterpart here and that property is worth
  preserving deliberately as checks are added. **Review of the port found two
  more:** the three-diagram presence check shared `flowchart` between its
  component and workflow type sets, so two blocks satisfied three requirements —
  now a one-block-per-slot bipartite matching (a two-block domain fails, a
  three-block domain passes, both re-calibrated) — and `;` inside a sequence
  `note` is fatal in both note forms while the lint is silent, a blind spot the
  "message"-only wording had excluded for a release.

- **comprehensive-codebase-analysis 1.1.2** (repo v0.11.0) — documentation-only
  fix to `references/mermaid-syntax.md`: its `;` bullet implied quoting rescues a
  `;` in a `sequenceDiagram` message and never mentioned notes. Verified against
  mermaid 11.17.2 that quoting rescues nothing and both note forms are equally
  fatal; both skills' references now enumerate all three positions and state that
  the lint cannot see most of them.

- **init-project 1.0.0** (repo v0.10.0) — the repo's first orchestrator-sized
  skill: it interviews the user, researches, writes an OKF knowledge base into a
  *target* project, generates a canonical `AGENTS.md` plus only the per-agent
  adapters that agent actually needs, and runs an adaptive expert review.
  Built on the per-agent research below, then hardened twice. **Two end-to-end
  runs** (empty directory; existing codebase with a merge) found six defects in
  two classes: data the workflow demands but never collects (the templates
  require a project name and purpose; no interview topic asked, and the only
  path that produces one is "read the README", which an empty directory lacks),
  and rules that are individually right but jointly unsatisfiable on one input
  (URL-only sources vs. a preset that seeds from an in-repo README; a
  user-chosen KB cadence vs. a verbatim standing-rules block that fixes the
  cadence — two conflicting rules in one generated file, failing the skill's own
  review bar). A **four-domain expert panel** (loop, harness, context, prompt
  engineering, parallel read-only reviewers) then found what a run cannot see:
  nine unbounded loops, an iron rule that is unsatisfiable headlessly, a
  skeleton write that overwrites an existing index and log on re-run, a
  standing-rules block duplicated byte-identically with cross-references by
  *ordinal*, a 512-line reference loaded whole for one section, and markers
  written only on merge so a second run duplicated everything. All findings
  accepted; 59 applied as written, 6 adapted, none dropped — and the wave itself
  introduced four contradictions needing a second round. Post-fix validation:
  triggers 7/7, both scenarios green, interview cost 44 questions → 18 with the
  same output.

- **Creation** of /skill-authoring/init-project-lessons.md (`Playbook`)
  alongside that skill: the transferable half — imports are an adapter
  mechanism and never a content-organization one (5 of 12 agents expand no
  imports at all, so a canonical file that delegates its substance loses it);
  every "for each X" is a loop needing a depth, a ceiling, an exit, and a cost
  preview shown before it is spent; adaptive reviewer rosters need a cap and a
  named adjudicator with a recorded reason per rejection; a skill that writes
  files it may write again must decide its **write-identity mechanism first**
  (unconditional markers, not merge-only ones) because every re-run behavior is
  downstream of it; a language choice must enumerate what it does *not* apply to
  (verbatim blocks, markers, YAML keys); and a description must name the
  built-in command it is not — trigger testing caught this skill matching the
  built-in `/init`, and some agents show only ~250 characters, so triggers go
  first. Also records what only a run finds vs. what only a panel finds, and
  that emergent good behavior is a missing instruction rather than a success.

- **Correction** in /specs/agents-md-standard.md, closing the follow-up owed
  below: the Gemini CLI opt-in setting is the nested `context.fileName`, not the
  flat `contextFileName` recorded there on 2026-08-29 — verified against
  `google-gemini/gemini-cli` `docs/cli/gemini-md.md` on 2026-08-31, with the
  repo-docs URL added as a source and the docs-site entry re-titled to say which
  name it backs. The setting takes a list and can include `AGENTS.md`. No
  official changelog entry names the rename, so the old key's removal and any
  compatibility alias remain unconfirmed; the known gap in
  /agents/agent-init-conventions.md was rewritten from "a live conflict inside
  this bundle" (with an action item) to that narrower open question.

- **Per-agent init conventions** — new `Reference` concept
  `/agents/agent-init-conventions.md`, the research foundation for the upcoming
  `init-project` skill. For all 12 target agents (Claude Code, Codex, Cursor,
  opencode, Gemini CLI, Zed, Kiro, Kimi CLI, Amp, Goose, ZCode, Antigravity) it
  records the instruction/context files read and their precedence, import
  syntax, native init command, and config file locations — every claim from
  official docs, official repos, or vendor changelogs. Four agents had no
  context-file coverage in this bundle before: **Kiro** (steering files under
  `.kiro/steering/`, with `AGENTS.md` accepted as an always-included steering
  source and `#[[file:…]]` embeds), **Amp** (the widest AGENTS.md search of the
  twelve — cwd up to `$HOME`, subtrees on access, two user paths, three system
  paths, `AGENT.md`/`CLAUDE.md` fallback, `@`-mentions with globs), **Goose**
  (`["AGENTS.md", ".goosehints"]` at every level, overridable via
  `CONTEXT_FILE_NAMES`), and **Antigravity** (Google's agentic IDE: reads
  workspace `GEMINI.md` *and* `AGENTS.md`, global `~/.gemini/GEMINI.md`, rules
  under `.agents/rules` capped at 12,000 chars, `@path/to/file` inlining since
  v2.11.0).

- **Two findings that change how the skill must be built.** First, only **two**
  of the twelve need an import adapter — Claude Code (`CLAUDE.md` with
  `@AGENTS.md`) and Gemini CLI (`GEMINI.md` with `@AGENTS.md`, since it reads
  AGENTS.md only when `context.fileName` is configured); every other agent reads
  `AGENTS.md` in some form, including Kiro and Antigravity, whose behavior was
  unknown when the spec was written. Second, **five agents expand no imports at
  all** (ZCode explicitly, plus Codex, opencode, Zed, Goose), so a canonical
  AGENTS.md that delegates its substance to `@`-referenced files silently loses
  that substance on nearly half the target set. Imports are an adapter
  mechanism, not a content-organization one — the generated file must be
  self-contained.

- **Follow-up owed to `/specs/agents-md-standard.md`.** That concept records the
  Gemini CLI opt-in setting as flat `contextFileName` (verified 2026-08-29); the
  current Gemini CLI docs give the nested `context.fileName`, matching the
  documented move of `settings.json` to a nested structure. The new concept
  records the verified name and flags the divergence as a known gap; the older
  concept was deliberately left untouched because it sits outside the change
  that surfaced this, and should be corrected in its own edit.

- **Ten questions parked as known gaps rather than guessed**, notably
  Antigravity's AGENTS.md-vs-GEMINI.md precedence and the version at which it
  began reading AGENTS.md (third-party guides state one; no official entry
  does), Cursor's `@filename` expansion inside AGENTS.md as opposed to `.mdc`
  rules, Kimi CLI's two config homes (`~/.kimi/` in the repo docs vs
  `$KIMI_CODE_HOME` default `~/.kimi-code/` on kimi.com), and ZCode's split
  between `~/.zcode/v2/config.json` (provider settings) and
  `~/.zcode/cli/config.json` (`mcp.servers`, and the per-skill `enable: false`
  this bundle recorded from engine inspection) with no documented rule for which
  keys belong where. Several entries are "not documented" rather than
  "confirmed absent" — for missing init commands (Zed, Amp, Antigravity) the
  distinction is stated explicitly so a later reader does not upgrade silence
  into a fact.

## 2026-08-30

- **comprehensive-codebase-analysis 1.1.1** — the skill's validator rejected its
  own `SKILL.md`: `check_skill_frontmatter` flattened the frontmatter block, so
  `metadata.version` counted as a top-level key and the "only name and
  description" rule failed on every run. **Third instance of the same class in
  two days** (after the neutrality self-hit in codebase-analysis-report 1.1.0):
  a check inherited at import enforcing the source repository's conventions
  against a destination that mandates different ones. Fixed by parsing the
  nested `metadata` map separately, checking top-level keys against the six
  portable Agent Skills fields by name, and adding SemVer/date checks on
  `metadata.version` and `metadata.updated`, which had never been validated.
  Confirms the checklist in `/skill-authoring/imported-self-checks.md` — grep an
  imported skill's checks against this repo's mandated conventions *before* the
  import commit — and that the cost of skipping it is one silent broken gate per
  imported skill.

- **comprehensive-codebase-analysis 1.1.0** — Mermaid diagrams the skill
  produced sometimes failed to render. Root cause: the shipped check was a
  bracket-balance matcher plus a first-token test, so it reported
  `PASS: Mermaid v11 syntax` on a real output tree carrying three diagrams that
  render nothing. All three had balanced brackets — a node shape attached to an
  edge instead of an id (`docugent -->[("MongoDB")]`), a `sequenceDiagram`
  keyword used in a flowchart (`actor caller["…"]`), and a `;` inside a sequence
  message, which is a statement separator and truncates the text. A Mermaid
  parse error blanks the entire block, so each cost a whole diagram. Added a
  type-aware heuristic linter (6 rules, stdlib only, offline), extended the scan
  from the six files where a diagram is *required* to every Mermaid block in the
  tree (`architecture/dependencies.md` had never been checked despite a template
  asking for a diagram there), and rewrote the acceptance criterion from "passes
  the shipped lint" — circular — to "every Mermaid block renders", with the lint
  named as partial evidence. Verified against mermaid 11.17.2 as oracle: 26/26
  agreement, **zero false positives**, all 6 offending lines caught, silent on
  the skill's own 11 template blocks; applying the suggested fixes to a copy of
  the failing tree made 14/14 blocks parse.
  Concept: `/skill-authoring/validating-generated-artifacts.md`.

- **Progressive disclosure starves cross-cutting rules** — found while fixing
  the above, and not reported by the expert review. Four phases write Mermaid
  (architecture, behavior, reference-analysis, operations-diagrams) but the
  syntax guidance sat in `playbook-diagrams.md`, which only the last of them
  loads; three phases never saw it, and the first real bug came from one of
  those three. `Load only <files>` is what keeps context lean and is exactly
  what hides a concern spanning phases. Extracted the rules into
  `references/mermaid-syntax.md` and added it to all four phase load lists.
  Also fixed the example that taught the mistake: templates used `actor` as a
  flowchart node id in one place and as a sequence keyword in another, while the
  playbook asked for several actors in one view — a node id cannot be reused, so
  the agent reached for the declaration form and produced a parse error.

- **Review round** on the Mermaid defect: one domain expert (Mermaid v11),
  scoped explicitly to Mermaid-related files at the user's instruction. The
  expert disclosed on its own that it had read a vendored `mermaid.min.js` from
  a sibling skill to use as a parser oracle, which exceeded the scope it was
  given — disclosed to the user rather than buried. Its diagnosis matched an
  independent parser run done here with the npm `mermaid` package; the
  cross-phase loading gap above was found outside the review and verified
  directly. Reinforces: give a scoped reviewer the scope in writing, and expect
  to verify its factual claims yourself.

- **codebase-analysis-report 1.1.0** — repaired an imported self-check that
  rejected the skill itself. The vendor-neutrality scanner (inherited from
  `aws-kiro-atx-lab` at import, repo v0.4.0) scanned this skill's own
  `SKILL.md`, whose `metadata.upstream` names the source repository as
  `CLAUDE.md` requires — so `aws`/`atx` matched the denylist and every render
  failed at the publication gate. Present since commit `dea8c66`; unnoticed
  because the imported test suite had never been run (it failed 31 of 94 for the
  same reason). Split the scan by blast radius — `scan_emitted_assets()` guards
  publication (only what reaches `index.html`), `scan_authored_docs()` runs in
  the suite — and exempted `metadata.upstream` in every YAML form while keeping
  `name`/`description` in scope. Removing the doc scan from the gate exposed two
  pre-existing holes in the surviving gate, both closed: chrome was matched
  against a narrower second denylist (bare provider tokens never checked against
  it) and extracted by a triple-quote regex (wording in ordinary literals
  escaped); chrome is now walked via AST against a single denylist. Also: gate
  messages now carry file, line, text, and skill root; the renderer retains and
  prints the unpublished temp directory on validation failure, which SKILL.md
  gate 5 had always instructed but a `finally: rmtree` made impossible; and a
  new `validate_report.py --self-check` runs both tiers with no fixture, so
  documentation edits are checkable in the authoring loop. Separately, the suite
  hardcoded `BR-007`/`TC-008`/`CMP-001`/`"AWS SDK"` while the skill promised
  "any completed v2 output tree is a valid fixture"; cases now synthesize the
  shape they need into the temp copy, preserving the renderer's cross-manifest
  invariants. Verified: 100 tests pass on four fixtures, including trees with no
  vulnerabilities, with no tests, and with no registries populated at all.
  Concept: `/skill-authoring/imported-self-checks.md`.

- **Review round** on the codebase-analysis-report neutrality fix, on a frozen
  working tree: three-domain expert review (prompt engineering, context
  engineering, business analysis — parallel subagents), following the 0.7.0
  precedent. Six findings overlapped across two or more reviewers and were
  applied. Two were raised by a single reviewer and applied only after
  independent verification by execution: the publication-gate holes (proved by
  planting a branded literal outside a triple-quoted string and observing the
  gate return no error) and the unfollowable temp-path instruction (proved by
  reading the `finally` block). One reviewer claim was checked and confirmed by
  running the exemption against folded, literal, and CRLF frontmatter forms —
  all three leaked before the fix. Reinforces the standing rule: overlapping
  findings are a truth signal, single-reviewer findings need verification
  against the files or a run before they are acted on.

- **Review round** on the creating-skills 1.2.0 prefix work, before its
  first commit: three-domain expert review (skill authoring, prompt
  engineering, context engineering — parallel subagents on a frozen
  draft), mirroring the 0.6.0 two-domain precedent. Overlapping findings
  treated as truth signal; single-reviewer findings verified against the
  files before applying; one prompt-engineering suggestion (reduce the
  checklist prefix item to a bare pointer) rejected 2:1 — both other
  reviewers wanted the checklist self-contained. Applied: the no-plugin
  branch is now executable (step 8 declares registration mandatory with
  the no-plugin branch as its one exception); the exact user-facing
  question is spelled out as a quotable block that explains the mechanism
  (the old "do you want prefixed invocation?" presupposed the
  plugin-name-is-the-prefix mechanism) and the **user** picks the plugin
  name (never derived silently from the repo name); the import workflow is
  routed through the prefix gate ("steps 4-11" skipped step 1, and import
  step 1 *is* the copying); the SKILL.md section now links
  /skill-authoring/skill-prefixes.md as its canonical expansion (the flow
  lived in three places with no declared source of truth) and the concept
  points back for the normative question wording; the update workflow
  re-runs the checklist with trigger/anti-trigger tests whenever the
  description changed (it was the only path that never validated); the
  create workflow validates *before* version bookkeeping (a failed
  trigger test after the bump would force a second bump across all four
  repo-level fields); "Name it" and the checklist gained the
  installed-name uniqueness check CLAUDE.md mandates; `metadata.upstream`
  is recorded as one combined string (steps 4-5 wrote two values into one
  string-only key); and "Before you start" guards against the skill being
  loaded from the plugin cache with no clone on the machine. Description
  trigger words extended with "named, prefixed".
- **Creation** of /skill-authoring/skill-prefixes.md alongside
  **creating-skills 1.2.0** (repo v0.7.0): the skill-creation workflow now
  handles invocation prefixes explicitly for every new skill — a repo that
  already ships a plugin reuses it (registration in
  `.claude-plugin/plugin.json` makes the skill inherit
  `kengjudd:<skill-name>`), and a repo with no plugin packaging must ask the
  user "prefix or none?" *before* scaffolding, recording the answer in the
  knowledge base. The playbook records where a prefix can and cannot come
  from (the plugin name only; the skill's own `name` is spec-limited to
  `a-z0-9-`, and symlink/skills-dir installs have no prefix on any agent),
  how to choose a plugin name when creating one (it is the prefix users
  type, and need not match the repository name), and that renaming a plugin
  later is breaking (links /decisions/2026-08-30-plugin-name-kengjudd.md).
  The authoring checklist gained the matching prefix check, and
  /skill-authoring/best-practices.md §2 cross-links the playbook.
- **Creation** of /decisions/2026-08-30-plugin-name-kengjudd.md alongside the
  plugin rename in repo v0.7.0: the Claude Code plugin shipped from this repo
  was renamed `skills-kengjudd` → `kengjudd` (plugin.json `name` +
  marketplace `plugins[0].name`) so plugin-channel skills invoke with a short
  prefix — `kengjudd:git-commit` — mirroring obra/superpowers
  (`superpowers:<skill>`). Mechanism recorded with sources: the official docs
  state "Plugin skills are namespaced by the plugin name". Also recorded:
  what deliberately did not change (GitHub repo name, clone URLs, marketplace
  name `kengjudd`, and the symlink channel, where personal skills have no
  prefix on any agent — platform behavior, since the Agent Skills spec allows
  only `a-z0-9-` in a skill's own name), and the one-time migration for
  pre-rename installs (uninstall old id, then qualified install of
  `kengjudd@kengjudd`, which refreshes the marketplace by itself).
  /specs/claude-code-plugins.md gained the namespaced-by-plugin-name rule
  with the superpowers sources, and the `kengjudd@kengjudd` command was
  swept through /skill-authoring/update-mechanism.md,
  /skill-authoring/best-practices.md, and the live-guidance passages of
  /decisions/2026-08-29-repo-design.md (its two plugin-channel command
  references state current mechanics, not 2026-08-29 history, so binding
  rule 7 applies).
- **Creation** of /skill-authoring/command-to-skill.md alongside the
  promotion of the `/commit` slash command (`~/.claude/commands/commit.md`)
  into the `git-commit` skill (repo v0.6.0). Recorded: a command's
  `description` is help text for humans while a skill's description is the
  model-matched trigger; `!`-injected command context must become an explicit
  survey step the agent runs; `allowed-tools` permission syntax carries over
  verbatim; and both the scope widening (staged-only → whole working tree)
  and deleting the source command afterwards are owner decisions to ask
  about, not defaults. This was also the first skill authored through
  two-domain expert review (git expert + senior developer subagents on a
  frozen draft; 20 findings applied in a single pass; overlapping findings
  from the independent reviewers treated as a truth signal, single-reviewer
  claims verified against real git behaviour before applying).

## 2026-08-29

- **Update** of /skill-authoring/importing-skills.md alongside the import of
  `doc2markdown` (repo v0.5.0), renamed on import from the machine-local
  `~/.claude/skills/doc-to-markdown` (deferred-inventory row U1). Two new cases
  recorded: sources with no git history (record the local path and say so —
  never invent a commit or version for `metadata.upstream`) and rename on
  import (frontmatter `name` must match the new directory, sweep the skill's
  files for the old name, and warn that the original stays installed and
  competes on description-match). Import-status table: 4 of 23 imported.
- **Extension** of `doc2markdown` in the same v0.5.0 release: the import
  landed at 1.0.0 (the source has PDF/DOCX/XLSX only), then PPTX support was
  added in the working tree before the first commit — new
  `scripts/extract_pptx.py`, pptx fidelity rules (slide headings, speaker
  notes, page furniture), pptx manifest summary keys
  (`slides_needing_ocr`, `slides_with_overlay_text`, `slides_render_unavailable`,
  …), and the Thai "แปลงสไลด์"/"พาวเวอร์พอยต์" trigger words, taking the
  skill to 1.1.0. Recorded here because the changelog entry alone would hide
  that the PPTX half of this skill is new work in this repo, not part of the
  imported source.
- **Creation** of /skill-authoring/importing-skills.md alongside the first skill
  import (repo v0.4.0): `business-rules-extraction`,
  `comprehensive-codebase-analysis`, and `codebase-analysis-report` imported from
  `gitkeng/aws-kiro-atx-lab` (`.kiro/skills/`). Records what an import actually
  requires — `metadata.upstream` provenance including a dirty source working
  tree, renumbering to 1.0.0 with the upstream number preserved only in
  metadata, the two-channel `## Updating` section, re-anchoring skill-relative
  script paths that symlink installs break, replacing Kiro-specific README
  install instructions, and keeping a bundled LICENSE that a `license:` field
  refers to. Also documents the hard v2-output data contract that makes
  `codebase-analysis-report` and `comprehensive-codebase-analysis` a pair, and
  carries an import-status table for the deferred inventory in
  /decisions/2026-08-29-repo-design.md (3 of 23 imported; the other 20 rows
  stand).
- **Update** from the final review round (repo v0.3.0), per binding rule 7:
  brought /skill-authoring/update-mechanism.md, /skill-authoring/best-practices.md
  and /decisions/2026-08-29-repo-design.md back in line with the revised
  CLAUDE.md — two-channel `## Updating` contract, unconditional lockstep bump of
  the four repo-level version fields via the new `scripts/bump-version.sh`, the
  five `install.sh` user-scope targets, and corrected `--force` / unknown-tool
  script behaviour. Removed hardcoded OKF version strings so the version lives
  only in `knowledge/index.md` and /specs/okf-spec.md. Reframed the evals
  section as upstream guidance that this repo does not require, rather than an
  implied convention it does not have.
- **Update** from the expert review of `CLAUDE.md`/`AGENTS.md` (repo v0.2.0):
  documented ZCode (Z.ai) in /agents/skill-discovery-matrix.md and
  /specs/agents-md-standard.md — it reads AGENTS.md and *only* AGENTS.md, never
  `CLAUDE.md` at runtime, which makes this repo's adapter pointer load-bearing
  rather than merely acceptable; recorded its skill-discovery roots
  (`~/.zcode/skills` primary, `~/.agents/skills` secondary) and frontmatter
  limits; added `zcode` to the documented `install.sh --tool` mapping.
  Corrected the opencode claim in both /agents/skill-discovery-matrix.md and
  /specs/agent-skills-spec.md: it recognizes five of the six spec frontmatter
  fields, silently ignoring `allowed-tools`.
- **Update** after adversarial verification against live sources: corrected the
  status of anthropics/claude-code#6235 (closed "completed" 2026-08-17, docs
  still show no native AGENTS.md support) and #50778 (closed 2026-04-19, docs
  still list no `.agents/skills` path) in /specs/agents-md-standard.md and
  /decisions/2026-08-29-repo-design.md; replaced the dead Zed rules URL with
  zed.dev/docs/ai/instructions; annotated the private ACT repo source with its
  local-clone verification path; added the missing opencode source to
  /specs/agent-skills-spec.md.
- **Creation** of the knowledge bundle (OKF 0.2) during repository initialization:
  spec summaries (agent-skills, agents-md, okf, claude-code-plugins), agent skill
  discovery matrix, skill-authoring playbooks, and the founding design decision
  record. All content researched from primary sources on this date.
