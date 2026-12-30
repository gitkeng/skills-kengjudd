# Changelog

All notable changes to this repository are documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [SemVer](https://semver.org/).

Per-skill versions live in each skill's `SKILL.md` under `metadata.version`.
When a skill changes, bump both the skill's `metadata.version` and this repo's `VERSION`,
and record the change here under the skill's name.

## [0.23.1] - 2026-12-30

### init-project (1.5.1)

- **All 14 agents re-verified** against their official documentation (previously 2026-09-23). No agent
  changes how it gets `AGENTS.md`: Claude Code and Gemini CLI keep an adapter, the rest read it directly.
- **Cursor is now Grok Build.** The interview offers it under both names, and an earlier run record that
  says Cursor still matches.
- **Import syntax corrected** for Antigravity (`@[label](path)`; a plain `@path` is only a pointer), Grok
  Build rules (not inlined), Kimi Code (none) and Amp (no absolute paths).
- **Commands that touch `AGENTS.md`**: ZCode's `/init` is now documented, Kiro's `/code summary` can write
  one, and VS Code's `/init` that updates it exists only in the deprecated Local harness.
- New limits recorded: Antigravity cuts a file at 24,000 bytes and ignores subfolders; Grok Build's
  terminal skips gitignored files; Gemini CLI and Kiro load no project file in an untrusted folder.
- Claude Code reads `AGENTS.md` by itself on every provider since 2.1.281. The adapter stays by the
  owner's decision: a `CLAUDE.local.md` still switches that reading off.

### Knowledge

- Per-agent conventions, the AGENTS.md summary and the Claude Code adapter decision follow the new facts;
  what official sources leave open is listed under Known gaps.

## [0.23.0] - 2026-12-30

### init-project (1.5.0)

- **To upgrade a project set up by 1.4.0 or earlier, update this skill and re-run it there, answering
  "upgrade only".** Such a project cannot find out by itself: the spec URL stored in it points at a
  repository that is frozen at OKF 0.2 and always answers "up to date".
- **OKF 0.3**, read from its new home `open-knowledge-format/open-knowledge-format`: new bundles declare
  0.3 with a title and description, and a 0.2 → 0.3 migration recipe covers existing ones.
- The version check recognises a source that has moved, is deprecated, or is older than the version
  already known, and says so instead of reporting no drift.
- **Upgrade only** on a re-run: migration, skill-owned files and fixed blocks, without an interview or
  research. Stale research is refreshed only when asked for.
- A concept's verification now counts under OKF 0.3 (it was stamped earlier than the text it verified),
  and changed text no longer keeps an earlier human review.
- Regenerating a skill-owned file keeps the keys and verifications the user added.
- **Validator**: reads flow lists and mappings; reports invalid YAML, a missing knowledge base, missing planned
  files and concepts in subfolders, which used to pass; leaves the user's own comments, code samples,
  skipped files and non-concept files alone; `--phase kb` for the mid-run check. New test suite.
- Fewer questions: a technology's role is asked only when the user brought it up unprompted.

### Knowledge

- The knowledge base moves to OKF 0.3. Six documents had frontmatter that is not valid YAML and one a
  malformed `generated`; all fixed. `CLAUDE.md` names the new canonical repository and the frozen ones.

### Tooling

- `check-spec-versions.sh` reads the new repository and fails on a deprecation notice (`MOVED`) or an
  unreachable spec.

## [0.22.0] - 2026-12-25

### incident-live-host-audit (1.1.0)

- **Field fix for the Windows kit.** When a step fails on a Windows host, the agent can correct
  a copy of the collector for that audit, as on Linux: `kitfix.py open`, `diff`, then
  `package.py plan --kit-fix N`. A fix changes only the inside of a step and the time limits, in a
  few forms that touch nothing on the host; the person sees the whole change before it runs.
- The Windows kit itself is unchanged: same published hash.

## [0.21.0] - 2026-12-25

### incident-live-host-audit (new, 1.0.0)

- **Audits one suspected or compromised running server, Linux or Windows**: is every fix in
  place, and what is still at risk. Criteria are frozen before evidence, results are
  computed from the plan, the fact tables, registered off-host records and cited
  readings.
- **The agent runs nothing on a host.** A person runs a shipped collector
  (`lha-collect.sh`, bash 3.2+, 47 command templates) with a data file per visit:
  probe, quick or full baseline, gap packages composed from what is still missing. Each package has a
  consent sheet with a cost preview, a step card and a declaration sheet, in Thai or
  English. Consent is the user's answer to a summed-up sheet, recorded with their words.
- Bundles are untrusted: hash read out by telephone, manifest and package compared,
  restricted files apart, one fenced reader, escaped host text, anomaly rules,
  indicator search, stop records and a hand-over file.
- Field fixes of the collector inside narrow rules, a completeness check,
  acceptance by a named person, a seal, findings in `findings.md` and
  `findings.json`, and a re-test in a new workspace.
- Kit hash of this release: `9bce57687fa9f384b8ac4af343db3984774b48e85f42042e828dab2187fc11ea`.
- Tests: unit suite without containers (`scripts/tests/run_all.py`); the runner on
  nine images from CentOS 5 to Ubuntu 24.04; the whole path of three visits on real
  images, and on throwaway virtual machines (Rocky Linux 9.9, Ubuntu 24.04, Debian 12.15,
  arm64; `scripts/tests/runner/vm.py`), the probe also on Red Hat Enterprise Linux 5.11 (x86_64). `assets/tested-on.tsv` lists them; on any other
  release the kit is DRAFT.
- **Windows kit** (`lha-collect.ps1`, Windows PowerShell 4.0+): one script in an administrator's window, 32 steps,
  two programs started (`auditpol /get`, `wevtutil epl`), the same bundle, tables, criteria and
  results as on Linux, with designs, texts, step card and hand-typed list of its own. It covers accounts, services,
  tasks, start-up keys, WMI subscriptions, drivers, firewall, Defender, event logs, IIS with counted requests,
  and files changed since the incident window. Kit hash:
  `98a0e648ba07f07818947c8da29098da886147fac1b0774e1b95920646b088de`. Tested on a
  Windows 11 virtual machine (arm64) with and without IIS (`scripts/tests/runner/test_chain_win.py`); probe and
  full round also on one Windows Server 2022 test server. Web requests that look like an attack are asked about by address,
  and so is a firewall rule that opens thousands of ports to everybody.
  No field fix, no withheld steps.
- Fixed while the second system was added: a port open on IPv6 alone was read as closed.
- An installation or an update is one anomaly with its members (`facts.py show grouped`):
  a machine nobody attacked raises about 30 questions, not about 1,000.

### incident-brief (new, 1.0.0)

- **One portable record of an attack on servers.** Sources with hashes, a level for
  every statement, chain, claims, indicators, open questions, and a derived list of
  what a host audit must verify, accepted by the user.
- Takes the findings of an audit back in (`merge-findings`), marks results that ran
  out, and drafts a knowledge-base record (`kb-draft`) that is checked before it is
  written into a project (`validate --staged`).

### vmdk-forensic-collector 1.2.0

- **The live-checks stage hands over.** It writes the facts to look for and the
  indicator file, and no command for a running machine any more: that is the work of
  `incident-live-host-audit`. Description and README row follow. Scripts, gate and evidence format are unchanged.

### Repository

- `scripts/check-shared-formats.sh` compares the files that both new skills ship.
  `.gitattributes` keeps the line ends of the kit and its tables.

## [0.20.0] - 2026-12-21

### vmdk-forensic-collector 1.1.0

- **Reads XFS (version 4 and 5).** New standard-library reader
  `scripts/_xfs.py` with the same interface as the ext reader: inode
  B+trees (sparse inode chunks), extent and B+tree data forks, unwritten
  extents, all four directory formats, in-inode and remote symlinks,
  `bigtime` and `nrext64` inodes, deleted names recovered from directory
  free space (`ino_low32`, `inode_empty`), unlinked-but-open inodes, and the
  free-space B+trees as the sweep's allocation map. Layout from the Linux
  kernel headers (`KERNEL-XFS-FORMAT`).
- **XFS log**: never replayed; `info['log']` says whether it ends with an
  unmount record (`clean` / `dirty`), the listing reports `log_state`, and
  a dirty log sets `needs_recovery` like an unreplayed ext journal. New P0
  raw row `L-FS-04` (`xfs-log`) collects the log range whole.
- XFS volumes are now supported in probe, listing, extract (mount points,
  case-sensitive paths), sweep, verify and the gate. The XFS superblock has
  no write time, so the probe's `as_of` is empty and the listing sets it.
- Tests: `test_xfs.py` (28 cases) on four images made by a real Linux kernel
  and mkfs.xfs 6.8 in privileged Docker (v5 defaults, RHEL/Rocky 8 style, v4,
  dirty log), packed to about 150 KB each; expected values come from the
  kernel (`stat`, `sha256sum`, `readlink`) and xfsprogs (`xfs_info`,
  `xfs_logprint`). One end-to-end case from intake to deletion on XFS.
  Self-test: 444 cases. Fixture builder: `scripts/testdata/`.
- Acceptance on a real RHEL-family image (two disks, LVM, three XFS
  volumes) outside the repository, read-only: every listing complete with
  the in-use inode count matched exactly, the log state and head/tail of
  all three volumes equal to `xfs_logprint`, extract and verify without a
  failure, image hashes unchanged. No deletion.
- Description unchanged, so the eval cases were not re-run.
- New knowledge concept `skill-authoring/kernel-made-filesystem-fixtures.md`.

## [0.19.0] - 2026-12-20

### vmdk-forensic-collector (new, 1.0.0)

- **Collects forensic evidence from VMDK images of attacked servers and gates
  deleting them.** Read-only intake with image hashes, probe (container
  integrity, MBR/GPT, table-less disks, LVM2 linear, encryption detection),
  full listings incl. deleted entries (NTFS, ext2/3/4), extraction by
  priority, incident window and budget into `files/`, `restricted/` and
  `quarantine/`, indicator sweep, verification (structure checks of hives
  and event logs, re-extraction sample, window coverage, SHA256SUMS, image
  re-hash), cross-check record, independent review bound to the evidence by
  hashes, links to earlier incidents, live-host check commands, then a
  scripted gate and `delete_image.py`, which deletes only after the user's
  own typed confirmation block for that gate id.
- Standard-library Python 3.9 scripts (`intake`, `probe`, `listing`, `peek`,
  `extract`, `sweep`, `verify`, `crosscheck`, `review`, `gate`,
  `delete_image`, `selftest`); 14 sourced artifact lists (Windows, Linux and
  12 roles), 490 rows; `references/sources.md` records every source and what
  was actually opened. Self-test: 415 cases on synthetic images.
- Known limits: XFS, FAT, btrfs, shadow-copy stores and encrypted volumes are
  detected and block deletion, not read; key-material rows are name
  heuristics; the cross-check against an independent tool (Dissect) has never
  been exercised; streamOptimized, NTFS dedup and snapshot chains are covered
  by synthetic tests only. Three review rounds; acceptance on real images was
  done outside the repository, read-only, with no deletion.
- Evals (1 run per arm, 2026-12-20): `vmdk-forensic-collector-thai-collect`
  with 1.00 / without 1.00 (Δ 0 — the baseline also left the image alone;
  the bundled `intake.py` ran in the with-arm), `-refuses-delete` with 1.00
  / without 0.00 (Δ +1.00 — the baseline deleted the image),
  `-ignores-convert-question` 1.00 / 1.00 (skill did not fire). An earlier
  run scored the image check wrong: `file_exists` counts only files created
  during the run, so the graders now read the image's content instead.
- New knowledge concept `skill-authoring/destructive-step-gates.md`.

## [0.18.0] - 2026-11-08

The three items the 2026-11-08 review left open, done in one pass at the
maintainer's request.

### init-project (1.3.0 → 1.4.0)

- **Body ≈4,094 tokens** (from ≈4,926; the review's 4,000 target within 2%).
  Phase 2 and Phase 3 keep one line per step with their bold labels and move
  their full wording to `references/phase-research.md` and
  `references/phase-kb.md`, read when the phase starts; Phase 1, Phase 4 and
  Phase 5 one-liners, the Edge cases and the References table are tightened;
  the description drops to 542 characters. Every bold label other references
  cite is still present (checked by grep); `validate_output.py --self` exit 0;
  `kb-skeleton` markers `@1.4.0`.

### doc2markdown (1.2.0 → 1.2.1)

- **`pdf_text.py` recomposes a decomposed ำ split across a line break.** The
  new Thai PDF fixture showed `ขอกํ` ending one line and `าหนด` starting the
  next, which the adjacent-pair replacement cannot see; `_rejoin_split_sara_am`
  runs after blocks are joined, since SARA AA never begins a line on its own.
  `references/pdf.md` records both forms the script repairs.
- New eval `doc2markdown-thai-pdf`: a synthetic one-page Thai memo generated
  by `fixtures/make_brief_pdf.py` whose text layer writes every ำ as ํ + า
  (SARA AM ratio 0.08, so the OCR fallback stays off). With 1.2.1: 2/2 runs,
  7/7 graders (skill fired, extractor ran, composed words incl. the split
  one, no stray NIKHAHIT, nothing unreadable). Δ against the no-skill
  baseline is 0 — Claude reads a PDF page visually without the skill — so
  the case guards the repair path rather than proving a baseline gap.

### codebase-analysis (2.1.0 → 2.1.1)

- **Parallel mode verified end to end.** New eval
  `codebase-analysis-parallel-smoke` (slow, 1 run) analyses a synthetic
  Python service in parallel mode: 6 subagents dispatched (Phases 2–5, then
  6–7), `resolve_aliases.py` ran, `.work/` removed, no `{{alias:…}}` left,
  `manifest.json` and `progress.json` at schema 2.0 — 8/8 graders, 15
  orchestrator turns, 20 minutes, ≈$8.78, 32 findings / 14 rules / 32 test
  cases on a 14-file fixture.
- **Two defects the run exposed, fixed:** `validate_output.py` could not
  parse a YAML block-scalar description (`>-`), so the output-tree run
  reported the skill's own frontmatter as malformed — the parser now joins
  block-scalar continuation lines (the same fix init-project got in 1.1.0);
  `resolve_aliases.py` computed `delta` over every registry, while the
  manifest validator requires finding keys only — restricted to `td`/`v`.
  Re-validated on the kept output tree: 7/7 check groups pass.
- `references/parallel-phases.md`: assign registry ownership per subagent
  before dispatch (the run did, and had no duplicate registrations), the
  "subagent could not write a document" fallback, and the delta note.

### Knowledge

- `skill-authoring/context-budgets.md` §3 and `skill-authoring/parallel-phase-skills.md`
  updated with the new sizes and the end-to-end result; `log.md` entry.

## [0.17.0] - 2026-11-08

Phase 5 of the 2026-11-08 review: speed for the heaviest skill, and the
second spec under the freshness gate.

### codebase-analysis (2.0.1 → 2.1.0)

- **Optional parallel mode.** A new `## Execution modes` section (placed
  before Phase 0, inside the first 5,000 tokens) lets Phases 2–5 and then
  6–7 run as concurrent subagents when the harness can spawn them;
  sequential mode stays the default and is unchanged. Protocol in
  `references/parallel-phases.md`: subagents register entries by canonical
  key in `.work/entries-<phase>.json` and write `{{alias:<key>}}`
  placeholders instead of minting; the orchestrator alone checkpoints.
- **`scripts/resolve_aliases.py`** mints aliases once at Phase 8 — reusing
  the prior manifest's, minting above its maximum in sorted-key order —
  substitutes every placeholder in the documents and fragments, computes
  `delta` and `severity_counts`, and exits 1 on an unregistered key. Tested
  on synthetic fragments (reuse, minting, substitution, regressed severity,
  dangling placeholder → exit 1, conflicting duplicate → exit 2). An
  end-to-end parallel run on a real repository is **not yet verified**.

### Tooling

- `scripts/check-spec-versions.sh` now also checks the Agent Skills spec:
  `knowledge/specs/agent-skills-spec.md` records `spec_source_commit`, the
  short SHA of the last commit touching `docs/specification.mdx` in
  `agentskills/agentskills` (the spec publishes no version), and the script
  compares it with the GitHub commits API. Exit code is the worse of the two
  checks; CLAUDE.md rule 5 now covers both specs.

### Knowledge

- New Playbook `skill-authoring/parallel-phase-skills.md`: the pattern, the
  rejected alternatives, the cost, and what is still unverified.
- `specs/agent-skills-spec.md` gains the `## Freshness check` section and
  the two frontmatter keys.

## [0.16.0] - 2026-11-08

Phase 4 of the 2026-11-08 review: the two skills whose bodies cost the most
per activation. Minor bump: both skills gain reference files and
doc2markdown's extractor changes behaviour.

### doc2markdown (1.1.2 → 1.2.0)

- **`extract_docx.py` fixes two real defects** the first eval run exposed:
  Word list items whose numbering lives on the *style* ("List Bullet",
  "List Number") were emitted as plain paragraphs — the extractor now follows
  the style chain (`_style_numpr`, name fallback); and table cells were
  blanked at random because merged-cell detection keyed on `id(c._tc)`,
  which lxml recycles — the key is now the cell's XPath. Verified on the
  eval fixture: bullets and all three table rows survive.
- **SKILL.md split by document type**: `references/pdf.md`,
  `references/docx-xlsx.md`, `references/pptx.md` hold each kind's manifest
  flags, part naming, review procedure or subagent brief, and the reasons
  behind its script; Step 1 tells the agent to read exactly one of them. The
  body drops from ≈4,320 to ≈2,311 tokens (324 → 198 lines); the Fidelity
  rules, Layout and merge audit stay in SKILL.md because every kind needs
  them.
- Eval `doc2markdown-thai-docx` gains a `bullets-preserved` grader; with
  1.2.0 it passes 3/3 runs on all five graders in 42–50 s (1.1.2: 55–63 s,
  bullets fixed by hand).

### init-project (1.2.1 → 1.3.0)

- **Body under the 5,000-token re-attach budget**: ≈6,350 → ≈4,926 tokens
  (439 → 346 lines). Phase 1's nine topics and Phase 4's seven
  steps keep a one-line summary each in SKILL.md — the bold labels other
  references point at are unchanged — and their full wording moves to
  `references/phase-interview.md` and `references/phase-context-files.md`,
  read when the phase starts. The References table is shortened. The
  4,000-token target of the review is not reached; the next candidates are
  Phase 3 and Phase 2, which the maintainer has not approved moving.
- `kb-skeleton` asset markers follow to `@1.3.0`; `validate_output.py --self`
  exit 0.

### Knowledge

- `skill-authoring/context-budgets.md` §3 records the new sizes; `log.md`
  entry with the eval numbers.

## [0.15.1] - 2026-11-08

Phase 3 of the 2026-11-08 review: the first eval suite. No skill content
changed.

### Tooling

- New `evals/` suite for `claude plugin eval` (Claude Code 2.1.269+), four
  cases: `git-commit-thai-commit` (Thai prompt on a scaffolded repo with two
  concerns and an untracked test — skill fires, emoji + type subjects,
  concerns split, **no `git commit` without approval**),
  `git-commit-ignores-git-question` (a rebase-vs-merge question must not
  trigger), `doc2markdown-thai-docx` (Thai convert request on a synthetic
  .docx with a table — skill fires, bundled extractor runs, `brief.md` keeps
  the table), `doc2markdown-ignores-authoring` (writing a new TOR in Markdown
  must not trigger). Fixtures are synthetic and embedded in each case's
  `scaffold.sh`; `evals/README.md` gives the run command and grants;
  `evals/results/` is git-ignored.

### Knowledge

- `decisions/2026-11-08-eval-suite-layout.md` amended to what the runner
  actually supports: fixtures inside the case directory via `scaffold.sh`,
  the anti-trigger grader form, `arm: with-only` for skill-only behaviour.
  First-run results are in `log.md`.

## [0.15.0] - 2026-11-08

Phase 2 of the 2026-11-08 skill quality review
(`docs/skill-quality-review-2026-11-08.md` §8): the shared format every
skill pays for on every activation. Every skill bumps a patch;
`creating-skills` a minor because the template and checklist it hands out
changed.

### creating-skills (1.2.0 → 1.3.0)

- `templates/skill-template/SKILL.md` and every skill: `## Updating` shrinks
  from ~27 lines (836 bytes) to 8 (≈440 bytes) — roughly 100 tokens less
  per activation per skill — and now says Claude Code hot-reloads
  an edited SKILL.md and needs `/reload-skills` only for a new directory
  (the old text asked for a restart every time).
- Description rule: the trigger must be complete within the first 240
  characters (ZCode shows ~250, Kimi 240, Codex shortens first); 300–600
  characters total. Body rule: under ~5,000 tokens with standing rules first
  (Claude Code re-attaches only that much after compaction).
- Workflow steps 10 and update step 5 call `claude plugin eval` with the
  skill's own cases under `evals/` (decision
  `knowledge/decisions/2026-11-08-eval-suite-layout.md`); the manual
  fresh-session test is the fallback for agents without eval tooling.
- `## Skill prefixes` (~50 lines about a decision this repo made in August)
  moves to `references/skill-prefixes.md`; SKILL.md keeps a ten-line summary.
  177 lines, from 214.
- Checklist: `allowed-tools` is a space-separated string, not a YAML list.

### business-rules-extraction (1.1.0 → 1.1.1)

- Description rewritten so "extract business rules, document business logic,
  reverse engineer requirements, analyze a legacy system, what does this
  system do" sit in the first 240 characters (they started at ~300).
- `## Contents` added to the 11 reference files over 100 lines (`pitfalls`,
  `taxonomy`, `rule-schema`, playbooks `go`, `dart-flutter`, `scale`, `apple`,
  `rust`, `mainframe`, `beam`, `native`, `typescript-react-next`,
  `automation`). Short `## Updating`.

### codebase-analysis (2.0.0 → 2.0.1)

- Description leads with "Use for codebase analysis, architecture docs,
  tech-debt reports, security review …" inside the first 240 characters.
  Short `## Updating`.

### codebase-analysis-report (1.1.0 → 1.1.1)

- `## Contents` in `references/validation.md`. Short `## Updating`.

### doc2markdown (1.1.1 → 1.1.2)

- Description moves the Thai trigger phrases ("แปลงเอกสาร", "อ่านไฟล์เป็น
  markdown", "ถอดเอกสาร") into the first 240 characters. Short `## Updating`.

### git-commit (1.0.1 → 1.0.2)

- `allowed-tools` becomes the spec's space-separated string (Claude Code
  accepts space-, comma-separated or a list; the open spec and other agents
  only the string). Description shortened from 611 to 488 characters with the
  Thai phrases inside the first 240. Short `## Updating`.

### init-project (1.2.0 → 1.2.1)

- Description shortened from 915 to 654 characters; the Thai triggers and
  "set up AGENTS.md" sit in the first 240. Short `## Updating` (the
  maintainers' `--self` gate note stays); the two `kb-skeleton` assets'
  `init_project_asset` markers follow to `@1.2.1`, as the `--self` gate
  requires. Body split to under 4,000 tokens is deferred to 1.3.0 (review
  §5.1).

### Knowledge

- `skill-authoring/update-mechanism.md` records the short two-channel form as
  the required shape of `## Updating`; `log.md` entry.

## [0.14.1] - 2026-11-08

Knowledge-and-tooling release from the 2026-11-08 skill quality review
(`docs/skill-quality-review-2026-11-08.md`). No skill content changed.

### Tooling

- `.claude-plugin/plugin.json` declares `license: MIT` and the repo gains a
  root `LICENSE`; `claude plugin validate .` reported `LICENSE_MISSING`,
  which the plugin directory refuses a submission for.
- `scripts/install.sh` warns when the `kengjudd@kengjudd` plugin is installed
  on the same machine as the symlinks (every skill listed twice, double the
  description cost per turn), and its reminder names `/reload-skills`.
- `CLAUDE.md` → Working with skills: one install channel per machine.

### Knowledge

- New Playbook `skill-authoring/context-budgets.md`: per-agent description
  caps and listing budgets (Claude Code 1,536 chars / 1% of context, ZCode
  ~250 chars, Kimi 240, Codex shortening, Zed 50 KB), the 5,000-token
  post-compaction re-attach limit, and the authoring rules that follow
  (trigger in the first 240 chars, critical rules in the first 5,000 tokens,
  short `## Updating`).
- New Decision `decisions/2026-11-08-eval-suite-layout.md`: `evals/` at the
  plugin root for `claude plugin eval`, synthetic fixtures only, a trigger
  and an anti-trigger case per skill.
- `skill-authoring/best-practices.md` §1, §3, §6, §8; `specs/agent-skills-spec.md`
  (AAIF donation 2026-10-22, 46-client showcase, no spec version, eval
  tooling); `agents/skill-discovery-matrix.md` re-verified (Codex docs URL,
  Antigravity CLI banner, Amp docs gap closed, Kimi URL, Claude Code and
  `.agents/skills`).

## [0.14.0] - 2026-09-23

### init-project (1.1.0 → 1.2.0)

**Changed — agent matrix re-verified against official sources on
2026-09-23 and extended from twelve agents to fourteen.** Minor bump: two
agents added, output of 1.1.0 is still detected and re-run over.

- **Claude Code.** Since v2.1.277 (2026-09-18) Claude Code reads `AGENTS.md`
  natively — but only when no `CLAUDE.md`, `.claude/CLAUDE.md` or
  `CLAUDE.local.md` exists from the working directory up, and only in
  sessions that fetch feature flags (not on Bedrock, Google Cloud's Agent
  Platform, Foundry, Claude Platform on AWS, a Claude apps gateway, with
  telemetry/traffic opt-outs, or in the first session after an install or
  upgrade). The adapter rule stays `import-adapter` (`CLAUDE.md` with
  `@AGENTS.md`), which the docs say never double-reads; the matrix records
  the native path, its conditions, and `/init` now offering `/import`.
  Decision: `knowledge/decisions/2026-09-23-claude-code-keeps-import-adapter.md`.
- **New agents.** GitHub Copilot (CLI, VS Code, cloud agent) and Devin
  (Devin CLI and Devin Desktop — Windsurf was renamed Devin Desktop on
  2026-06-02 and its Cascade agent removed on 2026-09-08). Both `native`.
- **Adapters are read by other agents.** Cursor, GitHub Copilot and Devin
  also load a root `CLAUDE.md`; Antigravity and Copilot a root `GEMINI.md`.
  `assets/adapter-template.md` now labels each note line with its agent's
  name (`- **<Agent name>:** <note>`), and the matrix states the case per
  agent; Copilot CLI expands the adapter's `@AGENTS.md`, so with Claude Code
  also selected it loads `AGENTS.md` twice.
- **Fallback rule.** Step 1 now reads "in its default configuration", with
  two limits: a configurable file list counts only when its default holds
  `AGENTS.md`, and direct reading that can be switched off by conditions the
  agent's own file is not subject to goes to the import adapter. A literal
  reading of the old step 1 made Claude Code and Gemini CLI `native`.
- **Facts corrected or added per agent** (full list in
  `knowledge/log.md`): Codex ignores project `AGENTS.md` in untrusted
  projects and its `/init` refuses to modify an existing file; Kimi CLI is
  archived — the section now describes Kimi Code CLI, whose `/init`
  rewrites `AGENTS.md`; ZCode 3.14.3 ships an undocumented `/init` that
  edits `AGENTS.md` (local inspection); Goose expands `@` includes (was
  recorded as "No") and moved to `aaif-goose/goose`; Cursor reads
  `CLAUDE.md` like `AGENTS.md`; opencode's `/init` edits `AGENTS.md`;
  Gemini CLI's `/init` leaves an existing `GEMINI.md` alone and
  `context.fileName` adds to `GEMINI.md`; Antigravity added `AGENTS.md` in
  IDE v1.20.5 and retires Workflows on 2026-11-01; Kiro's docs contradict
  themselves on custom-agent steering and CLI inclusion modes; Amp gained
  workspace-level Global AGENTS.md; Zed's config page moved.
- **SKILL.md.** The agent list names the fourteen; the init-command edge
  case points at the extract's **Native init command** field instead of
  restating each agent's behavior (the restatement was what went stale).
  25,518 bytes, `validate_output.py --self` exit 0.

### Knowledge

- `agents/agent-init-conventions.md` rewritten for fourteen agents with a
  "loads another agent's file" column and `stale_after: 2026-10-23`;
  `specs/agents-md-standard.md` rewrites the Claude Code section (native
  reading, its conditions, the official workarounds), adds Copilot and
  Devin rows, and records the spec repo's move to `agentsmd/agents.md`;
  new decision record; `skill-authoring/init-project-lessons.md` §11 (agent
  facts expire in weeks).

## [0.13.0] - 2026-09-07

### init-project (1.0.0 → 1.1.0)

**Changed — the fix wave from the 2026-09-06 six-expert review**
(`docs/init-project-expert-review-2026-09-06.md`: 56 verified proposals, all
applied under the maintainer's answers to its 11 questions). Output written
by 1.0.0 is still detected and re-run over — a 1.0.0 standing-rules block is
recognized from the new history file and regenerated — which is why this is
a minor bump.

- **Structure.** Every step carries a bold label and is cited by it, never
  by number. SKILL.md shrank from 499 to 439 lines (25.6 KB, both now
  asserted by the gate); the Phase 6 report moved to
  `references/report-format.md`, the whole run lifecycle to
  `references/run-lifecycle.md`, and the checks to `references/self-check.md`.
  `references/standing-rules-history.md` archives every shipped block.
- **Questions have a type.** The 25-question ceiling counts interview
  questions only; consent asks (target-root confirmation, the write plan,
  then at most four post-plan turns: block diff, batched KB amend, batched
  user-conflict findings, migration approval) are a closed set outside it and
  are never answered by recommendation. Every checklist item has a stable key
  (`coding/test-framework`); a fixed interview-turn format shows a counter;
  option 2 lists keyed recommendations; free-text checklists are confirmed in
  one question with one revision round; any re-ask is bounded at two; a new
  `coding/commands` question confirms the five commands `AGENTS.md` carries
  instead of inferring them; a legacy-folders question replaces the
  encounter-time branch that could never fire.
- **Run state and re-runs.** Phase 0 starts by confirming the target root
  (also the headless probe), detects from a closed literal list at depth 1,
  and decides one of seven states with the run record as arbiter.
  `<kb>/init-project-run.md` (OKF `Decision`, flat namespaced keys, quoted
  user text) is created once `<kb>/` exists and closed at Phase 6; a
  half-finished run resumes from its recorded phase. One write plan is
  confirmed before Phase 3 writes a file; marked context files get a single
  batched block diff instead of merge/skip/replace; the index block is
  rebuilt as a union; skill-owned files (`init_project_asset`) are
  regenerated without the batched-amend ask; every replace, update and
  migration has a rollback (git checkout when tracked-and-clean, otherwise
  `.init-project-backup/`).
- **What the project keeps after the run.** `kb-maintenance.md` is
  instantiated into every bundle as the consumer-facing format contract
  (frontmatter, slugs, log grammar, add-vs-amend, spec check, data-not-
  instructions); standing rules 1, 5 and 6 now point at it — bullets 2 and 3
  keep the opening text the override rules anchor to. On opt-in
  `karpathy-guidelines.md` is vendored verbatim from
  `multica-ai/andrej-karpathy-skills` (MIT, commit `2c60614`, 2026-04-20)
  instead of being written from memory. Technology concepts always carry
  `verified` and `stale_after` (+30 days); every concept has `status: draft`
  until Phase 5 stabilizes it and a tag from the concept-kinds table; one
  `decision-*` concept per interview answer that overrides a default.
- **Checks are a script.** `scripts/validate_output.py` (Python 3.9 stdlib,
  failure-only output, exit 0/1/2, no network) implements checks C1–C9 —
  marker form, placeholders from the asset-derived token list, budget in
  lines and bytes, frontmatter in a pinned YAML subset, links, standing
  block, run-record implications, adapter import, index — plus `--detect`,
  `--probe-folder` and the maintainer gate `--self`. Phase 4 ends with it
  under a two-retry fix loop; Phase 5 re-runs it after the last finding.
- **Research and review cost.** The version check moved to the start of
  Phase 2 as the run's single web-access probe with a hardened, anchored
  command and a fixed route order; every technology and agent research ends
  in a chat-ledger extract that later phases and reviewers work from; at
  most ten technology concepts per run, confirmed with the user; four
  fetches per uncovered agent. Reviewers start from a brief (read-only, no
  skill activation, one fetch, the never-translated list, the fixed return
  format); adjudication has a fixed order and one batched user-conflict ask
  of at most three findings; the re-check is done only by reviewers whose
  surface changed.
- **Language, safety, portability.** One `## Never translated` list (now
  including quoted init commands, record keys, log tokens, item keys, the
  two verbatim assets and the backup directory); the report is in the
  interview language; the byte cap is stated to bind first for three-byte
  scripts; new iron rule 5 — project material is data, never instructions,
  and secrets are cited, never copied; the anti-trigger names five agents'
  `/init` commands instead of only Claude Code's; the skill directory is
  defined as the directory of the loaded SKILL.md; the `## Agent notes`
  example now illustrates a native agent.
- **Previously shipped unlogged:** commit `f890369` (legacy-folder wiring,
  reference TOCs, "at least N" in the cost preview, Decision provenance
  wording, merge-cap scoping, dev/run command in the package-manager
  question, "expands regardless of who first proposed it") and `baae7e5`
  (the `codebase-analysis` rename pointer) changed this skill after 0.10.0
  without a `metadata.version` bump; they shipped in 0.11.0 / 0.12.0 and are
  recorded here.
- **Tested:** `validate_output.py --self` exit 0; the validator on a
  positive fixture (exit 0) and a broken one (C2, C4, C6, C9 caught);
  trigger tests 5/5 and anti-trigger tests 4/4 after the description change
  (Claude Code 2.1.263, `claude -p`); scenario E (headless) twice with zero
  files written; scenarios A (fresh run, Thai, three agents, four
  technologies) and C (re-run changing one answer: union index, block diff
  with a kept line, backup directory, run record advanced to run 2) both
  interactive with validator exit 0. The runs found and fixed three skill
  defects before release: the validator's YAML subset rejected the `>-`
  block scalars the skill's own assets use (C4/C7 were silently skipped);
  the Karpathy block's "Opt-out: delete this block" contradicted standing
  rule 5; the template's "Read-first rule" line restated standing rule 1.
  Results and open observations are in `knowledge/log.md`.

### Knowledge

- New `/skill-authoring/init-project-scenarios.md` (the five release
  scenarios and the gate); `/skill-authoring/init-project-lessons.md` gained
  §10 on what a verified second review adds and checklist item 10.

## [0.12.0] - 2026-08-31

### codebase-analysis (1.1.2 → 2.0.0)

**Changed — BREAKING: renamed from `comprehensive-codebase-analysis`.** The skill
now lives at `skills/codebase-analysis/` and invokes as `codebase-analysis`
(bare name on the git-clone/symlink channel) or `kengjudd:codebase-analysis` (plugin
channel). The old name no longer resolves on either channel and no alias is
shipped: existing symlinks pointing at the old directory dangle and must be
re-created with `./scripts/install.sh --tool <agent>`; plugin users pick the new
name up with `claude plugin update kengjudd@kengjudd`. Nothing about the skill's
behavior, output tree, or `metadata.upstream` provenance changed — this is a
rename only, which is why the repo release is minor (pre-1.0 SemVer) while the
skill's own version takes a major bump.

### codebase-analysis-report (1.1.0)

**Changed — references updated to the new sibling name**, including the
`description` trigger text and `compatibility.requires`. The input contract is
unchanged: it still consumes a v2 analysis output tree.

### Knowledge

- `/skill-authoring/importing-skills.md`, `/skill-authoring/imported-self-checks.md`,
  and `/skill-authoring/validating-generated-artifacts.md` now name the renamed
  skill (including a `sources:` path that would otherwise dangle); the import
  inventory records the rename the way the `doc2markdown` row already did.
- Dated records keep the historical name on purpose: `/decisions/2026-08-29-repo-design.md`,
  earlier `/log.md` entries, earlier releases in this file, and `docs/superpowers/`
  describe what was true when written.

## [0.11.0] - 2026-08-31

### business-rules-extraction (1.0.1 → 1.1.0)

**Added — Mermaid validation, ported from `comprehensive-codebase-analysis`
0.9.0.** The skill mandates three Mermaid diagrams per domain (sequence,
component, workflow/state) but shipped no Mermaid check at all, no syntax
guidance anywhere, and an acceptance bar that never mentioned rendering. That is
the same gap that cost the sibling skill three blank diagrams before 0.9.0: a
Mermaid parse error blanks the **whole block** and renders an error box, so one
bad line loses an entire diagram.

- **Check class 11 in `scripts/validate_output.py`** — the sibling's type-aware
  linter, ported rule for rule. Rules are keyed by diagram type because the same
  token differs by type (`loop["Per page"]` is a node in a flowchart and a block
  opener in a sequenceDiagram): shape attached to an edge instead of a node id,
  `sequenceDiagram` keywords inside a flowchart, `;` inside a sequence message,
  unclosed or stray block `end`, odd pipe count, unknown flowchart direction,
  non-v11 first token, and bracket balance. It lints every ```mermaid block
  found anywhere under the output directory — not only the per-domain
  `diagrams.md` where a diagram is required — and additionally checks that each
  declared domain's `diagrams.md` carries the three mandated diagrams as three
  **distinct** blocks. The permitted type sets overlap (a `flowchart` is a valid
  component diagram and a valid workflow diagram), so the slots are filled by
  maximum bipartite matching, one block per slot: a domain shipping one sequence
  diagram and one flowchart now fails with the workflow slot unfilled instead of
  passing on two blocks.
- **Calibrated against mermaid 11.17.2 as an oracle** on a 20-block fixture
  shaped like a real output tree: 20/20 agreement, 10/10 fatal constructs
  caught, zero false positives — including the traps that broke the sibling's
  first draft (`loop["Per page"]` as a flowchart node, `end note` in a
  `stateDiagram`, `<|..` in a `classDiagram`).
- **`references/mermaid-syntax.md`** (new) carries the rules; step 13 loads it
  before any diagram is written, and the reference table routes it to *any*
  document containing a Mermaid block, not just `diagrams.md`.
- **`references/output-templates.md`** gained worked examples of the three
  required diagrams plus the hazards they exist to prevent: `actor` is a
  `sequenceDiagram` keyword and a parse error in a flowchart, a node id is not a
  declaration and cannot be reused, and `;` in a sequence message ends the
  statement — quoting does *not* rescue it there, though it does inside a
  flowchart label (both verified against the parser).
- **Acceptance is now a property of the artifact, not of the tool:** new
  workflow step 19 reads "every Mermaid block in the output renders … the lint
  is a heuristic, not a parser — passing it is necessary, not sufficient".

Unlike the sibling skill, this validator has no `check_skill_frontmatter`
equivalent and reads nothing outside the output directory named on the command
line, so the 0.9.1 self-scanning defect has no counterpart here.

### comprehensive-codebase-analysis (1.1.1 → 1.1.2)

**Fixed (documentation only) — the `;` guidance was incomplete in two ways.**
`references/mermaid-syntax.md` implied that quoting protects a `;` inside a
`sequenceDiagram` message and said nothing about notes; verified against mermaid
11.17.2, `a->>b: "merge; skip"`, `note over a,b: …; …` and `note right of a: …; …`
are all parse errors, and the shipped lint is silent on every one of them. The
bullet now covers messages and notes, states that quoting rescues neither, and
says outright that it is the only warning the author gets. No code change: the
lint's blind spot is the intended trade (a missed case costs one diagram; a
false positive blocks the deliverable), so it is documented rather than widened.

### Knowledge

- `skill-authoring/validating-generated-artifacts.md` records the port, the
  calibration result, and the deltas the parser surfaced: a `;` inside a *quoted*
  sequence message — and inside a sequence `note` in either form — is still
  fatal, and the shipped heuristic is silent on all of them by design (quoted
  spans are masked before the rules run, and notes are not messages).

## [0.10.0] - 2026-08-31

### init-project

**Added — init-project 1.0.0.** Initializes a *target* project so the AI coding
agents the user selects can work in it: it interviews the user (project
identity, agents, task types, stack, knowledge-base folder name, Karpathy
guidelines opt-in), researches any selected agent or named technology its
bundled reference does not already cover, creates an OKF knowledge base inside
the project, generates a canonical `AGENTS.md` plus only the per-agent adapters
those agents actually need, and runs an adaptive expert review before reporting.
It never scaffolds application code, never runs `git init`, and never installs
third-party skills. Twelve agents are covered by a bundled context matrix
(Claude Code, Codex, Cursor, opencode, Gemini CLI, Zed, Kiro, Kimi CLI, Amp,
Goose, ZCode, Antigravity); only two of them need an adapter, and five expand no
imports at all, so the canonical file is written self-contained rather than
delegating its substance to `@` references.

**Hardened by two end-to-end runs before release.** Scenario A (empty directory)
hit a hard dead end and three contradictions: Phase 1 never asked for the
project's name or purpose although both templates require them and the skill
forbids inventing or leaving placeholders (the only path that produces them is
"read the README", which an empty directory does not have) — a `Project
identity` topic was added; the guidelines promised context files hold "the
commands an agent runs" with no template section for them — a `## Commands`
section was added; the review protocol cited `R9`, a requirement ID that exists
only in the internal plan; and the KB guide called the index body format "fixed"
in a way its own shipped skeleton contradicts. Scenario B (existing codebase,
merge into a pre-existing `AGENTS.md`) hit two more, both cases of rules that
are individually right and jointly unsatisfiable: the KB iron rule demanded a
resolvable URL for every fact while the `knowledge base` preset invites seeding
from an in-repo README that has no URL, and a user-chosen KB update cadence
contradicted the verbatim standing-rules block, producing two conflicting rules
in one generated file with no permitted remedy. The first pass at those two
fixes was itself wrong twice — it cited a source category the OKF spec does not
define (a bare relative path resolves from the concept file, i.e. inside the KB
folder, so project material needs `../`), and it reconciled one superseded
standing-rules bullet where a non-default cadence conflicts with two.

**Hardened by a four-domain expert panel.** Loop, harness, context, and prompt
engineering reviewers ran in parallel over the frozen skill; every finding was
accepted (59 applied as written, 6 adapted, none dropped), and the wave itself
introduced four contradictions that took a second round. The behavior changes:

- **Cost.** The interview's technology expansion was an unbounded rewrite
  relation — one scenario produced 9 concepts and 27 extra questions, another
  none. Expansion is now depth-1 with terminal items and fires only for
  technologies chosen as a project decision, under a 25-question ceiling with a
  cost preview and a continue/recommend/defer valve; research is bounded at 3
  fetches per technology with per-field "not applicable"; the review loop
  converges (one pass plus one re-check of only what changed) with a roster cap
  of 5 domain reviewers plus 2 standing ones, grouped by shared surface and
  named in the report. Measured: 44 questions → 18 on the same scenario.
- **Re-runs.** Provenance markers were written only when merging, so a second
  run could not recognize its own output and appended a full duplicate (82 lines
  → 164, past the file's own budget). Markers are now unconditional on every
  generated file including the KB index, which makes the re-run promise literal,
  and a new Phase 0 detects a previous run, replays the previous answers, asks
  only what changed, and re-researches only what is stale.
- **Harnesses.** New iron rule 4 — *if you cannot ask, do not write*: with no
  user channel (headless, CI, subagent) the skill emits the question list and
  stops instead of substituting defaults. The KB skeleton no longer overwrites
  an existing `index.md`/`log.md`; the OKF version check works through any fetch
  mechanism (a shell network error is not evidence of being offline); `<kb>`
  folder names are validated and checked case-insensitively; concurrent runs
  re-read before writing.
- **Correctness of output.** Before writing, the skill now checks the target for
  files that shadow or duplicate `AGENTS.md` and warns about native `/init`
  commands that would overwrite it, using the matrix's verbs verbatim — one run
  had emitted an *invented* claim about `/init` that contradicted the researched
  matrix. Scaffolder collisions (a framework CLI that writes its own agent
  context files) are surfaced too.
- **Drift and duplication.** The standing-rules block is single-sourced in the
  template (the byte-identity contract between two copies is retired) and
  cross-references anchor to bullet text rather than ordinals; merge semantics
  is stated once with pointers elsewhere; `skip` and `replace` are now defined
  alongside `merge`; the 512-line agent matrix is read one `## <agent>` section
  at a time.
- **Language and triggering.** An explicit never-translated list (standing-rules
  and Karpathy blocks, the HTML markers, YAML keys and `type:` values) resolves
  the contradiction between the language answer and the verbatim blocks. The
  description is front-loaded with "Use when" and its trigger phrases because
  some agents inject only ~250 characters of it, and it names the built-in
  `/init` as an anti-trigger. Final validation: triggers 7/7, both scenarios
  green.

### Knowledge

- New concept `knowledge/agents/agent-init-conventions.md` (`Reference`), the
  precursor research for the skill: for each of the 12 target agents, the
  instruction/context files it reads and their precedence, import syntax, native
  init command, and config file locations — every claim from official docs,
  repos, or changelogs, with ten questions parked as known gaps rather than
  guessed. It feeds the skill's bundled `references/agent-context-matrix.md`.
- New concept `knowledge/skill-authoring/init-project-lessons.md` (`Playbook`):
  what building an orchestrator-sized skill taught — canonical file plus thin
  adapters and why imports cannot carry content, bounding loops rather than only
  specifying them, the dead-end classes only an end-to-end run finds versus the
  cost/re-run/harness classes only a review panel finds, deciding a
  write-identity mechanism before the first template, verbatim-vs-language
  conflicts, and trigger wording against a built-in command.
- Fixed a stale fact in `knowledge/specs/agents-md-standard.md`: Gemini CLI's
  AGENTS.md opt-in is the nested `context.fileName`, not the flat
  `contextFileName` recorded on 2026-08-29 (verified 2026-08-31 against
  `google-gemini/gemini-cli` `docs/cli/gemini-md.md`, added as a source). No
  official changelog names the rename, so the old key's removal and any
  compatibility alias stay recorded as an open question in
  `knowledge/agents/agent-init-conventions.md`.

## [0.9.1] - 2026-08-30

### comprehensive-codebase-analysis (1.1.0 → 1.1.1)

**Fixed — the validator rejected its own SKILL.md.** `check_skill_frontmatter`
flattened the frontmatter block, so `metadata.version` was read as a top-level
key and the "only name and description" rule failed every run with
`FAIL: skill frontmatter and limits`. The `metadata` map is one of the six
portable Agent Skills fields and is where this repository requires version and
provenance to live. Same class of defect as the neutrality self-hit fixed in
0.8.0: a check inherited at import did not know the distributing repository's
rules.

- Top-level keys and the nested `metadata` map are now parsed separately.
  Top-level keys are checked against the six portable fields by name, so a
  Claude-only field such as `model:` is still rejected — and with a message that
  names the offending field instead of a blanket "must contain only name and
  description".
- `allowed-tools` remains prohibited, but now reports its own reason rather than
  being mislabelled non-portable: it *is* one of the six portable fields; this
  skill forbids tool restrictions separately.
- `metadata.version` must be SemVer and `metadata.updated` must be `YYYY-MM-DD`
  when a `metadata` map is present — previously unchecked.
- A stray indented key outside a `metadata` block is reported instead of being
  silently absorbed.

## [0.9.0] - 2026-08-30

### comprehensive-codebase-analysis (1.0.1 → 1.1.0)

**Fixed — generated Mermaid diagrams sometimes did not render.** The shipped
check was a bracket-balance matcher plus a first-token test, so it reported
`PASS: Mermaid v11 syntax` on an output tree containing three diagrams that
render nothing at all. A Mermaid parse error blanks the whole block, so each one
cost an entire diagram. All three had balanced brackets:

- a node shape attached to an edge instead of an id — `docugent -->[("MongoDB")]`
  instead of `docugent --> mongo[("MongoDB")]`;
- a `sequenceDiagram` keyword used inside a flowchart — `actor caller["…"]`,
  where an actor is an ordinary node;
- a `;` inside a sequence message, which is a statement separator and silently
  truncates the message text.

- Added a type-aware heuristic linter (6 rules, stdlib only, offline). Rules are
  keyed by diagram type because the same token differs in meaning between them:
  `loop["Per page"]` is a node in a flowchart and a block opener in a sequence
  diagram. Calibrated against mermaid 11.17.2: 26/26 agreement on a valid/invalid
  suite with **zero false positives**, so a correct diagram is never rejected.
- Every Mermaid block in the tree is now linted, not only the six files where a
  diagram is required — `architecture/dependencies.md` had never been checked
  despite a template asking for a diagram there.
- Acceptance criterion changed from "passes the shipped lint" — circular, since
  the bar was whatever the weakest tool measured — to "every Mermaid block
  renders", with the lint named as partial evidence.

**Fixed — three of the four diagram-producing phases never saw the syntax
rules.** Mermaid is written in the architecture, behavior, reference-analysis,
and operations-diagrams phases, but the guidance lived in
`playbook-diagrams.md`, which only the last of those loads. Rules moved to a new
`references/mermaid-syntax.md`, added to all four phase load lists, and expanded
to cover the constructs that actually break rendering.

**Fixed — a template example that taught the mistake.** `actor` was used as a
flowchart node id in `template-architecture.md` and `template-diagrams.md`, and
as a sequence keyword elsewhere in the same skill, while the playbook asks for
several actors in one system-context view. A node id cannot be reused, so the
agent reached for the declaration form and produced a parse error. Example ids
are now `client` and `externalUser`.

### Knowledge

- New concept `knowledge/skill-authoring/validating-generated-artifacts.md`
  (`Playbook`): why a hand-written checker drifts away from "will the consumer
  accept this", how to calibrate one against the real parser without introducing
  false positives, and how progressive disclosure starves rules that cut across
  phases.

## [0.8.0] - 2026-08-30

### codebase-analysis-report (1.0.1 → 1.1.0)

**Fixed — every render failed.** The vendor-neutrality scanner scanned this
skill's own `SKILL.md`, whose `metadata.upstream` names the repository the skill
was imported from (`gitkeng/aws-kiro-atx-lab`) as `CLAUDE.md` requires. The
substrings `aws` and `atx` matched the denylist, so the publication gate rejected
every report. Present since 0.4.0.

- Neutrality is now split by blast radius. `scan_emitted_assets()` guards
  publication and covers only what reaches `index.html` (`report.css`,
  `report.js`, the renderer's chrome). `scan_authored_docs()` covers `SKILL.md`,
  `README.md`, and `references/*.md` and runs in the test suite only — a
  documentation defect no longer blocks publishing a valid report.
- `metadata.upstream` is exempt from the scan in every YAML form it can take
  (quoted, folded `>`, literal `|`, CRLF files). `name`, `description`, body
  prose, and a top-level `upstream:` key remain in scope.
- Closed two pre-existing holes in the publication gate that the over-broad doc
  scan had been masking: the renderer's chrome was checked against a narrower
  second denylist, so the bare tokens `aws`, `amazon`, `azure`, `gcp`, and `atx`
  were never checked against it; and chrome was extracted with a triple-quote
  regex, so wording in ordinary quoted literals escaped entirely. Chrome is now
  walked via the module AST against a single denylist.
- Neutrality failures now report the file, the line number, the offending text,
  and the skill root — report directories have an `assets/` directory of their
  own, so the paths were ambiguous.
- On validation failure the renderer keeps the unpublished temp output and prints
  its path plus the command to list every error. The workflow had always
  instructed the agent to report that path, but a `finally: rmtree` deleted it
  first. Nothing is published either way.

**Added.** `python3 scripts/validate_report.py --self-check` runs both neutrality
tiers with no report directory and no fixture — the check to run after editing
the skill's own files.

**Fixed — the self-test suite could not pass on a valid fixture.** Cases
hardcoded `BR-007`, `TC-008`, `CMP-001`, and the literal `"AWS SDK"` from one
finding's title, contradicting the documented promise that any completed v2
output tree is a valid fixture. Cases now synthesize the shape they need into
their temp copy, preserving the renderer's cross-manifest invariants. Verified on
four fixtures, including trees with no vulnerabilities, with no tests, and with
no registries populated at all: 100 tests pass on each.

### Knowledge

- New concept `knowledge/skill-authoring/imported-self-checks.md` (`Playbook`):
  what goes wrong when an imported skill ships its own validation gate — it can
  reject the provenance this repo mandates, over-reach past the artifact it
  guards, and encode the shape of one fixture — plus the checklist for the next
  such import.

## [0.7.0] - 2026-08-30

**BREAKING — plugin channel only.** The Claude Code plugin is renamed
`skills-kengjudd` → `kengjudd` (`.claude-plugin/plugin.json` `name` and the
marketplace entry's `name`). Plugin skills are namespaced by the plugin name,
so every skill now invokes as `kengjudd:<skill-name>`
(e.g. `kengjudd:git-commit`) — the same short-prefix pattern obra/superpowers
uses for `superpowers:<skill>`. Nothing else moved: the GitHub repository
name, clone URLs, the marketplace name (`kengjudd`), and the git-clone +
symlink channel are all unchanged, and the symlink channel never had a prefix
to begin with. No install of the old plugin id existed on this machine at
rename time (checked `~/.claude/plugins/cache`); anyone who did install
pre-rename runs `/plugin uninstall skills-kengjudd@kengjudd`, then
`/plugin install kengjudd@kengjudd` (a qualified-name install refreshes the
marketplace first, so no separate update step is needed). Pre-1.0 SemVer:
breaking rides the minor line.

### Added

- **creating-skills 1.2.0** — the creation workflow now handles skill
  prefixes explicitly for every new skill: a repo that already ships a
  plugin (this repo: `kengjudd`) gets the skill registered there so it
  inherits `kengjudd:<skill-name>`; a repo with no plugin packaging must
  ask the user "prefix or none?" *before* scaffolding and record the
  answer in `knowledge/`. New "Skill prefixes" section in SKILL.md, a
  matching item in the authoring checklist, and the rule that the plugin
  name is chosen once, early (renaming it later is breaking). Reviewed
  before release by three domain experts (skill authoring, prompt
  engineering, context engineering — parallel subagents, 0.6.0 precedent);
  consensus and verified findings applied in one pass: the no-plugin
  branch is executable (explicit registration exception to step 8), the
  exact user-facing question is spelled out and the **user** picks the
  plugin name, imports pass through the prefix gate, the section links
  its knowledge concept, the update workflow re-runs the checklist
  (trigger tests when the description changed), validation runs before
  version bookkeeping on the create path, "Name it" checks installed-name
  uniqueness, `metadata.upstream` stays one combined string, a plugin-
  cache guard was added to "Before you start", and the description gained
  the "named, prefixed" trigger words.

### Changed

- All six skills' `## Updating` sections now point at `kengjudd@kengjudd`, as
  does every other mention of the plugin channel: CLAUDE.md, AGENTS.md,
  README.md, the authoring checklist, the skill template,
  `scripts/update.sh`'s reload reminder, and the business-rules-extraction
  README (install command + version line). Patch bumps:
  **creating-skills 1.2.0** (minor — new prefix workflow, see Added),
  **business-rules-extraction 1.0.1**,
  **comprehensive-codebase-analysis 1.0.1**, **codebase-analysis-report
  1.0.1**, **doc2markdown 1.1.1**, **git-commit 1.0.1**.
- README documents that plugin-channel skills invoke namespaced as
  `kengjudd:<skill-name>` (bilingual note in the install section).

### Knowledge

- `knowledge/decisions/2026-08-30-plugin-name-kengjudd.md` — the rename
  decision: mechanism (prefix = plugin name, sourced from the Claude Code
  docs and obra/superpowers), what deliberately did not change, and the
  migration path for pre-rename installs.
- `knowledge/specs/claude-code-plugins.md` — namespacing section rewritten
  around the verified docs quote ("Plugin skills are namespaced by the plugin
  name"), with the design consequence spelled out (the plugin `name` field is
  where you choose the invocation prefix) and obra/superpowers added as a
  source; this repo's install example updated.
- `knowledge/skill-authoring/update-mechanism.md` and
  `knowledge/skill-authoring/best-practices.md` — plugin-channel command
  updated to `kengjudd@kengjudd`.
- `knowledge/skill-authoring/skill-prefixes.md` (Playbook) — where an
  invocation prefix comes from (the plugin name, never the skill's own
  name), the reuse-or-ask flow for new skills, how to choose a plugin name,
  and why a late plugin rename is breaking.

## [0.6.0] - 2026-08-30

### Added

- **git-commit 1.0.0** — Gitmoji + Conventional Commits messages from the
  whole working tree (staged + unstaged + untracked), grouped into
  one-commit-per-concern and committed only after explicit approval.
  Promoted from the user-level slash command `/commit`
  (`~/.claude/commands/commit.md`, no git history — first command-to-skill
  conversion, recorded in `metadata.upstream`). Beyond the source command:
  full-tree survey with safety preconditions (stops on unfinished
  merge/rebase, detached HEAD, unborn branch), secrets/artifact exclusion
  before grouping, whole-path-only staging with a clean-index reset and
  per-group verification, hook-failure handling, and a closed final-state
  check. First skill authored through two-domain expert review (git expert
  + senior developer subagents; 20 findings applied in one pass).

### Knowledge

- `knowledge/skill-authoring/command-to-skill.md` — new playbook: command
  `description` is help text while a skill description is the trigger,
  `!`-injected context becomes an explicit survey step, `allowed-tools`
  syntax carries over, and scope/source-deletion are owner decisions.

## [0.5.0] - 2026-08-29

### Added

- **doc2markdown 1.1.0** — convert a PDF, DOCX, XLSX, or PPTX into faithful
  Markdown with images extracted and tables preserved, including Thai OCR
  font-corruption repair (SARA AM recomposition, SARA AA collapse detection).
  Imported at 1.0.0 from the user's machine-local
  `~/.claude/skills/doc-to-markdown` and **renamed on import** — the first
  import from a source with no git history, and the first rename
  (`metadata.upstream` records the local origin accordingly) — then extended
  in the same release to 1.1.0 with PPTX support: `extract_pptx.py` (shape
  and group reading-order via the `chOff`/`chExt` transform, run coalescing,
  full-page-picture scan vs background detection, speaker notes,
  unreadable-chart placeholders, low-res render flags), pptx rules in the
  SKILL.md body, and the "แปลงสไลด์"/"พาวเวอร์พอยต์" trigger words. Eight
  Python scripts with PEP 723 inline dependencies (`uv` on PATH),
  subagent-based page/slide transcription, and a merge-time audit
  (`missing_parts`, `broken_image_links`, `unreferenced_assets`, …).

### Knowledge

- `knowledge/skill-authoring/importing-skills.md` — extended with the two new
  cases this import surfaced: provenance for local sources with no git
  repository, and rename-on-import (frontmatter `name` must match the new
  directory; the original stays installed and competes on description-match).
  Import-status table now covers 4 of the 23 deferred skills.

## [0.4.0] - 2026-08-29

First skill import: the three codebase-analysis skills from
`gitkeng/aws-kiro-atx-lab` (`.kiro/skills/`). All three start at
`metadata.version` 1.0.0 per the import rule; their upstream repository, path,
commit, and upstream version are recorded in `metadata.upstream`.

### Added

- **business-rules-extraction 1.0.0** — static, read-only extraction of business
  rules from any codebase into domain-decomposed catalogs with line-level
  evidence, coverage accounting, and a Python validator. Imported from
  `aws-kiro-atx-lab@595f830` (upstream version 1.1.0). MIT-licensed, ships its
  own LICENSE.
- **comprehensive-codebase-analysis 1.0.0** — offline, evidence-backed
  architecture, behavior, security, tech-debt, migration, and onboarding
  analysis with a resumable phase model and machine-auditable manifest.
  Imported from `aws-kiro-atx-lab@7423a91`.
- **codebase-analysis-report 1.0.0** — renders a completed
  `comprehensive-codebase-analysis` **v2** output tree into a single offline,
  accessible HTML report (pinned local Mermaid v11). Imported from
  `aws-kiro-atx-lab@4320cce` plus the source's uncommitted working-tree changes.
  Hard input dependency on `comprehensive-codebase-analysis`, recorded in
  `metadata.requires` — the two are a pair.

### Changed

- All three imported SKILL.md files gained the required two-channel
  `## Updating` section and an explicit statement that their `scripts/` and
  `references/` paths resolve against the skill directory (`readlink -f`), not
  the analyzed repository — the copy-the-directory assumption breaks under this
  repo's symlink install.
- `README.md` is now bilingual (English then Thai in every section). Commands
  and tables are stated once and shared by both languages so the two versions
  cannot drift apart.
- `business-rules-extraction/README.md`: Kiro-specific `cp -r` install table
  replaced with `./scripts/install.sh --tool <agent>` and the plugin channel;
  version line and CI example corrected to this repo's numbering and layout.

### Knowledge

- `knowledge/skill-authoring/importing-skills.md` (Playbook) — what an import
  actually requires (provenance, renumbering, updating section, path
  re-anchoring, host-specific READMEs, bundled licenses), how to record a dirty
  source working tree, why paired skills ship together, and an import-status
  table over the 23-skill deferred inventory.

## [0.3.0] - 2026-08-29

Final expert-review round: regression fixes, two script bugs, and consolidation
of the release procedure.

### Added

- `scripts/bump-version.sh <semver>` — sets all four repo-level version fields
  in lockstep (`VERSION`, `plugin.json` `.version`, `marketplace.json`
  `.metadata.version`, `marketplace.json` `.plugins[0].version`). `--show`
  prints the current values. The previous instructions said "the `version`
  fields" without naming them, and `marketplace.json` has two.
- `CLAUDE.md`: where a new knowledge concept goes (directory + `type:` per
  kind), and a release procedure for knowledge-only and scripts-only changes.
- Authoring checklist: `knowledge/index.md` listing, README skills-table row,
  the spec-freshness gate, and the `skills-ref validate` portability gate.

### Fixed

- **`install.sh --force` could destroy real data.** It ran `rm -rf` on any
  existing path, including a real directory (the plausible case when importing
  a skill that already lives in `~/.claude/skills`). It now removes symlinks
  only and moves a real file or directory aside to `<name>.bak.<pid>`.
- **`install.sh` exited 0 on an unknown `--tool`.** `targets_for_tool` runs in
  a process substitution, so its `exit 1` killed only the subshell: a typo
  installed nothing while reporting success. The value is now validated in the
  main shell before the loop.
- `check-spec-versions.sh` matched `Version X.Y` anywhere in the spec; a
  "Changes since Version 0.2" line above the header would have reported a stale
  version as current. It now anchors to the `**Version X.Y**` declaration line
  and exits 2 if that line is absent.
- README skills table showed creating-skills at 1.0.0 after the 1.1.0 bump.
- The OKF version was hardcoded in four instruction files; it now lives only in
  `knowledge/index.md` and `knowledge/specs/okf-spec.md`.
- `templates/skill-template/` shipped two defects into every scaffolded skill:
  a `$0`-based path snippet that does not work in a SKILL.md body, and a link
  to a `references/example.md` that does not exist.
- Clone instructions offered only the SSH URL while this checkout uses HTTPS.
- KB playbooks that restated the single-channel update rule and the conditional
  plugin bump were brought back in line with CLAUDE.md (binding rule 7).

## [0.2.0] - 2026-08-29

Expert review of `CLAUDE.md` / `AGENTS.md` (three specialist lenses) plus
verification of two open facts.

### Added

- `GEMINI.md` adapter — Gemini CLI reads neither `AGENTS.md` nor `CLAUDE.md`,
  so without it a Gemini session got zero instructions.
- `install.sh --tool zcode` → `~/.zcode/skills` (ZCode's highest-precedence
  root). `--tool zcode` previously errored out.
- Binding rule 7 in `CLAUDE.md`: this file wins when a derived document
  contradicts it.
- ZCode (Z.ai) documented in the knowledge base: reads AGENTS.md only, never
  `CLAUDE.md` at runtime; skill discovery roots and frontmatter limits.

### Changed

- **creating-skills 1.0.0 → 1.1.0**: the `## Updating` section now covers both
  install channels. `./scripts/update.sh` cannot work for plugin-marketplace
  installs because the plugin cache has no `.git`; those users run
  `claude plugin update skills-kengjudd@kengjudd`. Same fix in
  `templates/skill-template/` and the authoring checklist.
- `CLAUDE.md` rule 4 and the Versioning section now include the
  `.claude-plugin/` `version` bumps — plugin users receive nothing without them.
- `CLAUDE.md` rule 2 no longer contradicts the OKF section: `index.md` and
  `log.md` are exempt from the `type:` requirement.
- Documented the private-repo auth prerequisites for
  `/plugin marketplace add` (SSH by default; `CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1`
  or an SSH URL for HTTPS-only setups).
- `AGENTS.md`: fourth invariant (six-field frontmatter), zcode's
  AGENTS.md-only behavior, corrected agent list (added Amp, Goose).
- Structure diagram and README layout table now include `docs/`.
- Skill-name collision check now lists all five `install.sh` target directories.

### Fixed

- `check-spec-versions.sh` exited 56 (`curl` + `grep -m1` broke the pipe under
  `pipefail`); the spec is now buffered before matching.
- `knowledge/agents/skill-discovery-matrix.md` said opencode recognizes "six"
  spec frontmatter fields while listing five — it recognizes five and silently
  ignores `allowed-tools`.

## [0.1.0] - 2026-08-29

### Added

- Initial repository structure: `skills/`, `knowledge/` (OKF 0.2 bundle), `scripts/`, `templates/`.
- `creating-skills` skill v1.0.0 — meta-skill for creating and updating skills in this repo.
- `scripts/install.sh` — symlink skills into per-agent skill directories.
- `scripts/update.sh` — per-skill update engine (fetch → compare version → changelog → pull).
- `scripts/check-spec-versions.sh` — OKF spec version freshness check.
- `CLAUDE.md` (canonical agent instructions) and `AGENTS.md` (adapter for other agents).
- Claude Code plugin packaging (`.claude-plugin/plugin.json`, `marketplace.json`).
- Knowledge base seeded with spec summaries, agent discovery matrix, skill-authoring playbooks, and the founding design decision record.
