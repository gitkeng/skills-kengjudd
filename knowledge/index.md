---
okf_version: "0.3"
title: skills-kengjudd knowledge base
description: >-
  Specs, per-agent facts, skill-authoring lessons and decisions behind the
  skills in this repository. Use it before creating or changing a skill here.
---

# skills-kengjudd Knowledge Base

Project knowledge bundle in OKF format. Canonical spec:
[open-knowledge-format](https://github.com/open-knowledge-format/open-knowledge-format).

# Specs

* [Agent Skills specification](specs/agent-skills-spec.md) - SKILL.md format, frontmatter fields, constraints, progressive disclosure
* [AGENTS.md standard](specs/agents-md-standard.md) - the open agent-instruction file standard and CLAUDE.md interop
* [OKF specification](specs/okf-spec.md) - Open Knowledge Format rules this bundle follows, and how to check for spec updates
* [Claude Code plugins](specs/claude-code-plugins.md) - plugin.json / marketplace.json mechanics, install and update commands

# Agents

* [Skill discovery matrix](agents/skill-discovery-matrix.md) - where each supported agent discovers skills, per scope
* [Per-agent init conventions](agents/agent-init-conventions.md) - context files, init commands, config locations for the 14 init-project agents, and which agents also load another agent's file

# Skill authoring

* [Best practices](skill-authoring/best-practices.md) - how to write skills that trigger correctly and work across agents
* [Update mechanism](skill-authoring/update-mechanism.md) - how per-skill updates work in this repo
* [Importing skills](skill-authoring/importing-skills.md) - what must change when a skill is imported from another project, and the import status of the deferred inventory
* [Command to skill](skill-authoring/command-to-skill.md) - what must change when a slash command is promoted into a portable skill
* [Skill prefixes](skill-authoring/skill-prefixes.md) - where an invocation prefix comes from (the plugin name, never the skill name), and the reuse-or-ask flow when creating skills
* [Self-checks inside imported skills](skill-authoring/imported-self-checks.md) - when an imported skill's own validation gate rejects this repo's mandated provenance, over-reaches past the artifact it guards, or encodes one fixture's shape
* [Validating generated artifacts](skill-authoring/validating-generated-artifacts.md) - why a hand-written checker drifts from "will the consumer accept this", how to calibrate it against the real parser, and how progressive disclosure starves cross-cutting rules
* [init-project lessons](skill-authoring/init-project-lessons.md) - building an orchestrator-sized skill: canonical file plus adapters, bounding every loop, what e2e runs catch that inspection cannot, what a review panel catches that runs cannot, marker idempotency, what a verified second review adds (seams, question types, run state, checks as scripts), why a version check against a frozen source stays green, and what a second re-verification of the agent facts found
* [Context budgets](skill-authoring/context-budgets.md) - what each agent loads from a skill and when: description caps (Claude Code 1,536, ZCode 250, Kimi 240), listing budgets, the 5,000-token post-compaction re-attach, and the authoring rules that follow
* [Parallel phase skills](skill-authoring/parallel-phase-skills.md) - letting a phase-based skill's phases run as concurrent subagents without breaking stable aliases: canonical keys + {{alias:…}} placeholders + one deterministic resolver at synthesis
* [init-project scenarios](skill-authoring/init-project-scenarios.md) - the six end-to-end scenarios (empty dir, existing codebase, re-run, 1.0.0 output, headless, OKF upgrade) and the `validate_output.py --self` gate a release must pass
* [Destructive-step gates](skill-authoring/destructive-step-gates.md) - a skill whose last step destroys its input (vmdk-forensic-collector): the gate as a script, a fixed confirmation block the user types, acknowledgements only when asked, review bound by hashes, what three review rounds kept finding, stdlib-only parsers and what they do not read
* [Kernel-made filesystem fixtures](skill-authoring/kernel-made-filesystem-fixtures.md) - testing a filesystem reader on images a real Linux kernel made in privileged Docker, with expected values from stat/sha256sum/xfs_logprint (the XFS reader of vmdk-forensic-collector 1.1.0)
* [Records an agent keeps](skill-authoring/records-an-agent-keeps.md) - a skill whose product is a record others act on (incident-brief): one writer, a derived list the user accepts, a fenced reader for third-party text, an erase for secrets, and what two reviewers and the evals found
* [Host-run collectors](skill-authoring/host-run-collectors.md) - code that a person runs on a suspected production host (incident-live-host-audit): fixed runner plus data file, values by reference, consent as digits in a file, computed results, and what the first end-to-end runs found that reviews and unit tests had missed

# Decisions

* [2026-11-08 Eval suite layout](decisions/2026-11-08-eval-suite-layout.md) - evals/ at the plugin root for `claude plugin eval`, synthetic fixtures only, a trigger and an anti-trigger case per skill; manual fresh-session tests stay only as the fallback
* [2026-09-23 Claude Code keeps the import adapter](decisions/2026-09-23-claude-code-keeps-import-adapter.md) - native AGENTS.md reading in Claude Code is conditional, so init-project still writes CLAUDE.md with @AGENTS.md; a revisit condition was met on 2026-12-30
* [2026-08-30 plugin name kengjudd](decisions/2026-08-30-plugin-name-kengjudd.md) - plugin renamed skills-kengjudd → kengjudd so skills invoke as kengjudd:<skill>; mechanism, unchanged parts, migration
* [2026-08-29 repository design](decisions/2026-08-29-repo-design.md) - founding decisions, spec-conflict rationale, deferred imports inventory
