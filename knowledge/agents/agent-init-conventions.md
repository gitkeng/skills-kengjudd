---
type: Reference
title: Per-agent init conventions (context files, init commands, config)
description: >
  For each of the 14 agents targeted by the init-project skill: which
  instruction/context files it reads (paths + precedence), whether it also
  loads another agent's file (CLAUDE.md, GEMINI.md), import syntax, native
  init command and what it does to an existing AGENTS.md, and config file
  locations. Re-verified 2026-12-30. Feeds
  skills/init-project/references/agent-context-matrix.md.
tags: [agents, context-files, init, agents-md]
sources:
  - resource: https://code.claude.com/docs/en/memory
    title: "Claude Code docs — memory (CLAUDE.md locations, @imports, the AGENTS.md section, /init, /import)"
  - resource: https://code.claude.com/docs/en/commands
    title: "Claude Code docs — commands (/init, /import)"
  - resource: https://code.claude.com/docs/en/env-vars
    title: "Claude Code docs — features that need feature-flag fetching (/import; no longer AGENTS.md)"
  - resource: https://code.claude.com/docs/en/settings
    title: "Claude Code docs — settings scopes and precedence"
  - resource: https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md
    title: "Claude Code changelog — 2.1.277 AGENTS.md support, 2.1.281 all providers, 2.1.347 CLAUDE_CONFIG_DIR"
  - resource: https://learn.chatgpt.com/docs/agent-configuration/agents-md
    title: "OpenAI Codex docs — AGENTS.md"
  - resource: https://learn.chatgpt.com/docs/config-file/config-basic
    title: "OpenAI Codex docs — config file basics (precedence incl. cloud-managed defaults)"
  - resource: https://github.com/openai/codex/blob/main/codex-rs/core/src/agents_md.rs
    title: "openai/codex — agents_md.rs (project root markers, untrusted projects, truncation)"
  - resource: https://github.com/openai/codex/pull/39837
    title: "openai/codex PR #39837 — Ignore project instructions for untrusted projects (merged 2026-08-21)"
  - resource: https://github.com/openai/codex/blob/main/codex-rs/config/src/config_toml.rs
    title: "openai/codex — config_toml.rs (untrusted means trust_level = untrusted)"
  - resource: https://github.com/openai/codex/releases/tag/rust-v0.168.0
    title: "openai/codex 0.168.0 — truncation warning"
  - resource: https://github.com/openai/codex/releases/tag/rust-v0.175.0
    title: "openai/codex 0.175.0 — --config deprecated"
  - resource: https://learn.chatgpt.com/docs/import
    title: "OpenAI Codex docs — import"
  - resource: https://github.com/openai/codex/blob/main/codex-rs/external-agent-migration/src/service.rs
    title: "openai/codex — /import writes AGENTS.md only when missing or empty"
  - resource: https://github.com/openai/codex/blob/main/codex-rs/tui/src/slash_command.rs
    title: "openai/codex — slash_command.rs (/init description)"
  - resource: https://github.com/openai/codex/blob/main/codex-rs/tui/assets/prompt_for_init_command.md
    title: "openai/codex — /init prompt (never overwrites an existing AGENTS.md)"
  - resource: https://github.com/openai/codex/issues/21932
    title: "openai/codex issue #21932 — let /init update an existing AGENTS.md (open)"
  - resource: https://grok.com/news/cursor-is-now-grok-build
    title: "Grok news — Cursor is now Grok Build (2026-11-30)"
  - resource: https://cursor.com/blog
    title: "Cursor blog — listing (acquired by SpaceX, 2026-08-14)"
  - resource: https://docs.grok.com/build/whats-new
    title: "Grok Build docs — what's new (grok CLI replaces cursor-agent)"
  - resource: https://docs.grok.com/build/agents-window/rules
    title: "Grok Build docs — rules in the Agents Window"
  - resource: https://docs.grok.com/build/agents-window/help/customization/rules
    title: "Grok Build help — rules (CLAUDE.md read like AGENTS.md; .cursorrules legacy)"
  - resource: https://docs.grok.com/build/features/project-rules
    title: "Grok Build docs — AGENTS.md in the Terminal UI"
  - resource: https://docs.grok.com/build/modes-and-commands
    title: "Grok Build docs — modes and commands (no /init)"
  - resource: https://docs.grok.com/build/settings/reference
    title: "Grok Build docs — settings reference"
  - resource: https://docs.grok.com/build/enterprise
    title: "Grok Build docs — configuration layers"
  - resource: https://docs.grok.com/build/features/mcp-servers
    title: "Grok Build docs — MCP servers in the Terminal UI"
  - resource: https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/12-project-rules.md
    title: "xai-org/grok-build — user guide before 2.0 (folder trust for project rules)"
  - resource: https://opencode.ai/docs/instructions/
    title: "opencode docs — instructions (V2; replaces /docs/rules/)"
  - resource: https://opencode.ai/docs/migrate-v1/
    title: "opencode docs — migrate from V1 (per-directory CLAUDE.md fallback)"
  - resource: https://opencode.ai/docs/config/
    title: "opencode docs — config"
  - resource: https://opencode.ai/docs/cli/config/
    title: "opencode docs — cli.json"
  - resource: https://github.com/anomalyco/opencode/blob/dev/packages/core/src/instruction-discovery.ts
    title: "anomalyco/opencode — instruction-discovery.ts (lookup)"
  - resource: https://github.com/anomalyco/opencode/blob/dev/packages/core/src/config.ts
    title: "anomalyco/opencode — config.ts (merge order)"
  - resource: https://github.com/anomalyco/opencode/blob/dev/packages/core/src/plugin/command/initialize.txt
    title: "anomalyco/opencode — /init template"
  - resource: https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/gemini-md.md
    title: "gemini-cli docs — context files"
  - resource: https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/tools/memoryTool.ts
    title: "gemini-cli source — memoryTool.ts (default filename; context.fileName adds names)"
  - resource: https://github.com/google-gemini/gemini-cli/blob/main/docs/reference/memport.md
    title: "gemini-cli docs — memory import processor"
  - resource: https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/commands/init.ts
    title: "gemini-cli source — init.ts (existing GEMINI.md left unchanged)"
  - resource: https://github.com/google-gemini/gemini-cli/blob/main/docs/reference/configuration.md
    title: "gemini-cli docs — configuration reference"
  - resource: https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/trusted-folders.md
    title: "gemini-cli docs — trusted folders"
  - resource: https://github.com/google-gemini/gemini-cli/releases/tag/v0.60.0
    title: "gemini-cli release v0.60.0 (system-config ownership checks)"
  - resource: https://github.com/google-gemini/gemini-cli/blob/main/README.md
    title: "gemini-cli README — Enterprise Code Assist only"
  - resource: https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/context/memoryContextManager.ts
    title: "gemini-cli source — no project context in an untrusted folder"
  - resource: https://github.com/google-gemini/gemini-cli/issues/28227
    title: "gemini-cli issue #28227 — AGENTS.md not in the default context.fileName (closed not planned 2026-11-06)"
  - resource: https://zed.dev/docs/worktree-trust
    title: "Zed docs — worktree trust (Restricted Mode)"
  - resource: https://zed.dev/docs/ai/instructions
    title: "Zed docs — instructions"
  - resource: https://github.com/zed-industries/zed/blob/main/docs/src/configuring-zed.md
    title: "Zed docs source — configuring Zed (published page now redirects)"
  - resource: https://kiro.dev/docs/steering/
    title: "Kiro docs — steering"
  - resource: https://kiro.dev/docs/custom-agents/configuration-reference/
    title: "Kiro docs — custom agent configuration reference (default resources inherited)"
  - resource: https://kiro.dev/changelog/cli/3-0/
    title: "Kiro changelog — CLI 3.0 (V3 default)"
  - resource: https://kiro.dev/docs/cli/agent-harness/
    title: "Kiro docs — agent harness (V3 or V2)"
  - resource: https://kiro.dev/docs/permissions/
    title: "Kiro docs — permissions and workspace trust"
  - resource: https://kiro.dev/docs/tools/code-intelligence/
    title: "Kiro docs — code intelligence (/code summary)"
  - resource: https://kiro.dev/docs/configuration/
    title: "Kiro docs — configuration scopes"
  - resource: https://github.com/MoonshotAI/kimi-code/blob/main/docs/en/customization/agents.md
    title: "Kimi Code docs — agents and instruction files"
  - resource: https://github.com/MoonshotAI/kimi-code/blob/main/packages/agent-core-v2/src/agent/profile/context.ts
    title: "Kimi Code source — context.ts (AGENTS.md load order)"
  - resource: https://github.com/MoonshotAI/kimi-code/blob/main/packages/agent-core-v2/src/features/sessionInit/profile/init.md
    title: "Kimi Code source — /init prompt"
  - resource: https://github.com/MoonshotAI/kimi-code/blob/main/docs/en/configuration/overrides.md
    title: "Kimi Code docs — overrides (no project-level config)"
  - resource: https://github.com/MoonshotAI/kimi-code/blob/main/packages/agent-core-v2/src/features/skill/catalog/builtin/import-from-cc-codex.md
    title: "Kimi Code source — built-in import skill (no import expansion)"
  - resource: https://github.com/MoonshotAI/kimi-code/blob/main/docs/en/configuration/config-files.md
    title: "Kimi Code docs — config files (project local.toml)"
  - resource: https://github.com/MoonshotAI/kimi-code/blob/main/docs/en/configuration/managed-policy.md
    title: "Kimi Code docs — managed policy"
  - resource: https://github.com/MoonshotAI/kimi-cli
    title: "MoonshotAI/kimi-cli (archived; 1.52.0 installs Kimi Code)"
  - resource: https://ampcode.com/docs/customize/agents-md
    title: "Amp docs — AGENTS.md"
  - resource: https://ampcode.com/docs/cli/settings
    title: "Amp docs — CLI settings"
  - resource: https://goose-docs.ai/docs/guides/context-engineering/using-goosehints/
    title: "goose docs — using goosehints (@ includes, nested hints)"
  - resource: https://goose-docs.ai/docs/guides/environment-variables/
    title: "goose docs — environment variables (CONTEXT_FILE_NAMES default)"
  - resource: https://github.com/aaif-goose/goose/blob/v1.64.0/crates/goose/src/hints/load_hints.rs
    title: "goose v1.64.0 source — load_hints.rs (default list, ~/.agents/AGENTS.md)"
  - resource: https://github.com/aaif-goose/goose/blob/v1.64.0/crates/goose/src/hints/import_files.rs
    title: "goose v1.64.0 source — import_files.rs (@ limits)"
  - resource: https://goose-docs.ai/docs/guides/config-files/
    title: "goose docs — config files"
  - resource: https://github.com/aaif-goose/goose
    title: "aaif-goose/goose (moved from block/goose; AAIF at the Linux Foundation)"
  - resource: https://zcode.z.ai/en/docs/agents
    title: "ZCode docs — AGENTS.md"
  - resource: https://zcode.z.ai/en/docs/subagents
    title: "ZCode docs — subagents (injectAgentsMd)"
  - resource: https://zcode.z.ai/en/docs/commands
    title: "ZCode docs — commands"
  - resource: https://zcode.z.ai/en/docs/configuration
    title: "ZCode docs — configuration (provider_config.json)"
  - resource: https://zcode.z.ai/en/docs/mcp-services
    title: "ZCode docs — MCP servers"
  - resource: file:///Applications/ZCode.app/Contents/Resources/glm/zcode.cjs
    title: "Local inspection — ZCode 4.2.3 engine and bundled configuration guide (/init, AGENTS.md lookup, MCP precedence), 2026-12-30"
  - resource: https://antigravity.google/docs/rules/
    title: "Antigravity docs — rules (locations, includes, limits)"
  - resource: https://antigravity.google/docs/customization-discovery/
    title: "Antigravity docs — customization discovery"
  - resource: https://antigravity.google/docs/workspace-trust/
    title: "Antigravity docs — workspace trust"
  - resource: https://antigravity.google/docs/cli/gcli-migration/
    title: "Antigravity docs — migration from Gemini CLI"
  - resource: https://antigravity.google/docs/cli/best-practices/
    title: "Antigravity docs — CLI best practices"
  - resource: https://antigravity.google/docs/migration/workflows-to-skills/
    title: "Antigravity docs — workflows to skills (deprecated, still working)"
  - resource: https://antigravity.google/docs/changelog/
    title: "Antigravity changelog (App v2.11.0 @path entry)"
  - resource: https://antigravity.google/docs/slash-commands/
    title: "Antigravity docs — slash commands"
  - resource: https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-custom-instructions
    title: "GitHub Docs — custom instructions for Copilot CLI"
  - resource: https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference
    title: "GitHub Docs — Copilot CLI command reference"
  - resource: https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-config-dir-reference
    title: "GitHub Docs — Copilot CLI configuration directory"
  - resource: https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/add-custom-instructions/add-repository-instructions
    title: "GitHub Docs — repository custom instructions (cloud agent)"
  - resource: https://code.visualstudio.com/docs/agents/reference/custom-instructions-reference
    title: "VS Code docs — custom instructions reference (per harness)"
  - resource: https://code.visualstudio.com/docs/agents/run/agent-harnesses
    title: "VS Code docs — agent harnesses (Local deprecated)"
  - resource: https://code.visualstudio.com/updates/v1_143
    title: "VS Code 1.143 release notes (Copilot harness becomes the default)"
  - resource: https://code.visualstudio.com/docs/agents/reference/mcp-configuration
    title: "VS Code docs — MCP configuration reference"
  - resource: https://code.visualstudio.com/docs/agents/reference/ai-settings
    title: "VS Code docs — AI settings reference"
  - resource: https://github.com/microsoft/vscode/blob/main/extensions/copilot/assets/prompts/skills/init/SKILL.md
    title: "microsoft/vscode — built-in init skill"
  - resource: https://github.com/microsoft/vscode/blob/main/extensions/copilot/package.json
    title: "microsoft/vscode — init skill registered for local sessions only"
  - resource: https://docs.devin.ai/cli/extensibility/rules
    title: "Devin docs — rules & AGENTS.md"
  - resource: https://docs.devin.ai/cli/reference/configuration/read-config-from
    title: "Devin docs — configuration import (read_config_from defaults)"
  - resource: https://docs.devin.ai/cli/reference/configuration/global-vs-local
    title: "Devin docs — configuration precedence"
  - resource: https://docs.devin.ai/desktop/changelog
    title: "Devin Desktop changelog (Windsurf renamed 2026-06-02; Cascade removed 2026-09-08)"
  - resource: https://docs.devin.ai/desktop/devin-local/customizations
    title: "Devin docs — Devin Local customizations (shares the Devin CLI harness)"
  - resource: https://docs.devin.ai/onboard-devin/agents-md
    title: "Devin docs — AGENTS.md for the cloud Devin"
generated:
  by: claude-code/claude-opus-5-6
  at: "2026-12-30T04:44:16Z"
status: stable
stale_after: "2027-01-30"
---

# Per-agent init conventions

What each of the 14 agents in the `init-project` target list actually loads
at session start, how it merges those files, whether it also loads another
agent's file, whether it can import other files, whether it can generate its
own context file, and where its configuration lives. Every section answers
the same four questions:

- **(a) Instruction/context files** — filenames, paths, precedence/merge model
- **(b) Import syntax** — yes/no, and the exact syntax
- **(c) Native init command** — a built-in command that writes the context
  file, and what it does to an `AGENTS.md` that already exists
- **(d) Config file locations** — where the agent's own settings live

The skill's copy of these facts, with a source line per fact, is
`skills/init-project/references/agent-context-matrix.md`; this document
keeps the same facts in comparison form plus what only local inspection
showed. The AGENTS.md standard itself is in
[/specs/agents-md-standard.md](/specs/agents-md-standard.md), skill
discovery paths in
[/agents/skill-discovery-matrix.md](/agents/skill-discovery-matrix.md).
Unresolved questions are in [Known gaps](#known-gaps) — none of them are
guessed.

All URL-backed facts below were re-verified **2026-12-30**; the previous
passes were 2026-09-23 and 2026-08-31, and what changed between them is
logged in [/log.md](/log.md). Facts from source code are marked *(source)*, facts
from the installed app *(local inspection)*.

## Claude Code

- **(a)** `CLAUDE.md`, and `AGENTS.md` only when no `CLAUDE.md` counts. Load
  order, broadest to most specific: managed policy
  (`/Library/Application Support/ClaudeCode/CLAUDE.md` on macOS,
  `/etc/claude-code/CLAUDE.md` on Linux/WSL,
  `C:\Program Files\ClaudeCode\CLAUDE.md` on Windows) → user
  `~/.claude/CLAUDE.md` → project `./CLAUDE.md` **or** `./.claude/CLAUDE.md` →
  local `./CLAUDE.local.md`; concatenated root-down, subdirectory files on
  demand; `.claude/rules/*.md` and `~/.claude/rules/` at launch or per
  `paths:` glob. **Native AGENTS.md since v2.1.277** (npm publish 2026-09-18):
  under the default **Project instructions** value (`claude-md-or-agents-md`)
  every `AGENTS.md` and `.claude/AGENTS.md` from the working directory up is
  read *only when* no `CLAUDE.md`, `.claude/CLAUDE.md` or `CLAUDE.local.md`
  exists there; the setting lives in user, `--settings` or managed settings
  only. Unavailable before 2.1.277, in some cases in the first session after
  upgrading from 2.1.276 or earlier, or with the built-in plugin
  (`cc-plugin-agents-md@builtin`, before 2.1.285 `agents-md@builtin`)
  disabled. The provider and telemetry limits recorded here on 2026-09-23 were
  removed in 2.1.281, published the same day. With `CLAUDE_CONFIG_DIR` set,
  `~/.claude` instructions no longer load (2.1.347 changelog). Full detail:
  [/specs/agents-md-standard.md](/specs/agents-md-standard.md).
- **(b)** **Yes** — `@path/to/import`; relative to the importing file,
  absolute allowed, four hops deep, skipped inside code, expanded at launch;
  also expanded inside an `AGENTS.md` read natively.
- **(c)** **Yes** — `/init` "Initialize project with a `CLAUDE.md` guide";
  an existing CLAUDE.md gets suggested improvements, not an overwrite. When
  it finds Codex or Gemini CLI configuration it offers `/import`, which
  appends a one-time copy of `AGENTS.md` to `CLAUDE.md` — beside an
  `@AGENTS.md` import that copy repeats the content and goes stale.
  `/import` needs feature-flag fetching; on this maintainer's machine it
  reported "/import isn't available in this environment" (2026-09-23).
- **(d)** Settings precedence, highest first: managed → `--settings` →
  `.claude/settings.local.json` → `.claude/settings.json` →
  `~/.claude/settings.json`. Auto memory at
  `~/.claude/projects/<project>/memory/` (`autoMemoryDirectory` relocates it).
- **Local check, 2026-12-30** (Claude Code 2.1.358,
  `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` still set): with only an
  `AGENTS.md`, `claude -p` now **does** read it; with a `CLAUDE.md` containing
  `@AGENTS.md` it reads it too. On 2026-09-23 (2.1.280) the first case saw no
  instructions. See
  [/decisions/2026-09-23-claude-code-keeps-import-adapter.md](/decisions/2026-09-23-claude-code-keeps-import-adapter.md).

## Codex

- **(a)** `AGENTS.md`. Global `~/.codex/AGENTS.override.md` or
  `~/.codex/AGENTS.md`, then per-directory `AGENTS.override.md`/`AGENTS.md`
  from the project root (nearest parent with a `project_root_markers` entry,
  default `.git`) down to the working directory, concatenated root-down;
  nothing below the working directory. **A project marked
  `trust_level = "untrusted"` loads no project `AGENTS.md`** *(source; PR
  #39837 — the docs do not say so)*; one with no trust decision is not blocked
  by that check. Project files share `project_doc_max_bytes` (32 KiB); empty
  files are skipped and the file crossing the limit is truncated, with a
  warning since 0.168.0. Fallback names via `project_doc_fallback_filenames`.
- **(b)** **No** import mechanism.
- **(c)** **Yes** — `/init` "create an AGENTS.md file with instructions for
  Codex"; its prompt forbids overwriting or modifying an existing `AGENTS.md`
  (a model instruction, not a code check). Issue #21932 (update an existing
  file) is still open. `/import` writes a repository `AGENTS.md` only when
  missing or empty *(source)*.
- **(d)** `config.toml`, highest first: CLI flags/`--config` (deprecated since
  0.175.0) → project `.codex/config.toml` (trusted projects only) → profile
  files → user `~/.codex/config.toml` → cloud-managed defaults for the
  signed-in workspace → system `/etc/codex/config.toml` → built-in defaults;
  managed machines may add `requirements.toml`; `CODEX_HOME` relocates
  `~/.codex`.

## Grok Build

Formerly **Cursor**: renamed 2026-11-30 after SpaceX acquired Cursor
(announced 2026-08-14). Two surfaces: the **Agents Window** (desktop app) and
the **Terminal UI** (`grok` CLI 2.x, replacing `cursor-agent`). Docs moved to
`docs.grok.com`.

- **(a)** **Agents Window:** `AGENTS.md` at the root and in subdirectories,
  combined, more specific wins; `CLAUDE.md` "the same way it reads
  `AGENTS.md`", always applied; `.cursor/rules/*.mdc` (plain `.md` ignored);
  `.cursorrules` legacy; Team → Project → User rules. **Terminal UI:**
  `~/.grok/`, then every directory from the repository root to the working
  directory, deeper wins; `AGENTS.md`, `AGENT.md`, `CLAUDE.md`,
  `CLAUDE.local.md`, `.grok/rules/`, `.claude/rules/`, `.cursor/rules/` (`.md`
  in full too); no size cap; **gitignored files are skipped**.
- **(b)** **No** in rules — a file mention's contents "are not inlined into
  the prompt". *Change:* recorded as "Yes, in `.mdc`" until 2026-12-30. Inside
  `AGENTS.md`/`CLAUDE.md` not documented.
- **(c)** **No `/init`**, no AGENTS.md generator; `/create-rule` and the Rules
  page write `.cursor/rules`.
- **(d)** Terminal UI `~/.grok/config.toml` (`GROK_HOME`), project
  `.grok/config.toml` (MCP, plugins, permission only), managed and
  requirements files above and below; Agents Window MCP `.cursor/mcp.json`
  over `~/.cursor/mcp.json`.

## opencode

Documented version: **V2**. V1 (npm `opencode-ai`) keeps the older lookup.

- **(a)** Global `~/.config/opencode/AGENTS.md`, else `~/.claude/CLAUDE.md`;
  then every `AGENTS.md` from the workspace toward the home directory (outside
  home: the project root). **`CLAUDE.md` is a per-directory fallback**: a root
  adapter beside `AGENTS.md` is never read, a nested `CLAUDE.md` without a
  sibling `AGENTS.md` is. (V1 took the first filename found anywhere on the
  path.) `CONTEXT.md` is gone. Files are combined, conflicts not resolved.
- **(b)** **No** — no syntax documented, text inserted unchanged *(source)*;
  the `instructions` array adds paths, globs, URLs.
- **(c)** **Yes** — `/init` ("guided AGENTS.md setup") edits an existing file
  "in place rather than rewriting blindly" *(source; not on the V2 docs
  pages)*.
- **(d)** Merged, lowest to highest: remote `.well-known/opencode` → global
  `opencode.json` → `OPENCODE_CONFIG` → project `opencode.json` files →
  `.opencode/` → `OPENCODE_CONFIG_CONTENT` → managed files → macOS managed
  preferences or Windows Group Policy; *(source)* `OPENCODE_CONFIG_DIR`
  replaces the global directory. Terminal settings in `cli.json` (was
  `tui.json`).

## Gemini CLI

Not retired, but its README says "Enterprise Code Assist only": individual
access moved to the Antigravity CLI on 2026-06-18.

- **(a)** `GEMINI.md` by default; `context.fileName` **adds** names in front
  of `GEMINI.md` and can include `AGENTS.md`. Not read by default: #12345 and
  #28227 both closed not planned (2026-05-08, 2026-11-06). Global
  `~/.gemini/GEMINI.md`, workspace directories and parents, plus just-in-time
  scanning up to a trusted root; all concatenated. **An untrusted folder loads
  no project `GEMINI.md`** *(source)*, so the adapter fails there too.
- **(b)** **Yes** — `@file.md` (relative or absolute; a bare `@AGENTS.md`
  passes validation); ignored inside code spans and blocks.
- **(c)** **Yes** — `/init` "Analyzes the project and creates a tailored
  GEMINI.md file"; with a `GEMINI.md` present it stops: "No changes were
  made." `/memory show|list|reload` (alias `refresh`).
- **(d)** Four `settings.json` layers: system defaults → user → workspace →
  system overrides; `GEMINI_CLI_SYSTEM_SETTINGS_PATH`,
  `GEMINI_CLI_SYSTEM_DEFAULTS_PATH`, `GEMINI_CLI_HOME`. Since v0.60.0
  (2026-09-15) the system files are skipped unless securely owned. A
  project `.gemini/settings.json` is not loaded from an untrusted folder
  while folder trust is on.

## Zed

- **(a)** First-match-wins list: `.rules`, `.cursorrules`, `.windsurfrules`,
  `.clinerules`, `.github/copilot-instructions.md`, `AGENT.md`, `AGENTS.md`,
  `CLAUDE.md`, `GEMINI.md` — a stray `.cursorrules` shadows `AGENTS.md`.
  Personal `~/.config/zed/AGENTS.md`; project overrides personal. The list
  governs the Zed Agent only; External Agents and Terminal Threads "may read
  their own native instruction files directly". A worktree in Restricted Mode
  does not apply `.zed/settings.json`; instruction files are not on its list.
- **(b)** **No** import mechanism *(source: loaded as plain text)*.
- **(c)** **None documented.**
- **(d)** `~/.config/zed/settings.json` (Linux also
  `$XDG_CONFIG_HOME/zed/`), `%APPDATA%\Zed\settings.json`; `.zed/settings.json`
  (also in subdirectories); `keymap.json`. The published
  `zed.dev/docs/configuring-zed` now redirects to the all-settings
  reference, which omits these paths — cite the docs source file.

## Kiro

- **(a)** Steering: `.kiro/steering/*.md` and `~/.kiro/steering/`; the three
  foundation files; inclusion `always` / `fileMatch` / `manual` / `auto`.
  `AGENTS.md` is supported, "always included", no inclusion modes. Steering
  scopes merge, workspace preferred on conflict; Agent > Project > Global is
  for MCP servers. **One official contradiction remains:** custom agents do
  not auto-include steering (steering page) vs. inherit steering, skills and
  `AGENTS.md` by default unless `chat.disableInheritingDefaultResources`
  (configuration reference). The other is resolved: CLI V3, the interactive
  default since 3.0 (2026-11-03), supports all four inclusion modes; V1/V2
  load only `always`. An untrusted workspace loads no steering.
- **(b)** **Yes** — `#[[file:relative/path]]`, in steering and in `AGENTS.md`;
  line ranges and `#[[folder:path]]` on the IDE and CLI V3.
- **(c)** **No `/init`**, but the CLI's `/code summary` can write `AGENTS.md`
  (effect on an existing one not documented); the IDE's **Generate Steering
  Docs** button writes the foundation files, not `AGENTS.md`.
- **(d)** `~/.kiro/` (`settings/mcp.json`, `settings/permissions.yaml`,
  `settings/cli.json`, `agents/`, `steering/`, `skills/`, `hooks/`,
  `powers/`) and `.kiro/` (plus `.kiro/settings/cli.json` overrides);
  project permissions per user at
  `~/.kiro/workspace-roots/<hash>/permissions.yaml`; deny wins at any
  scope; `KIRO_HOME`; `/config` in V3 sessions.

## Kimi CLI

Now **Kimi Code CLI** (`MoonshotAI/kimi-code`). The Python `kimi-cli`
repository is archived; its 1.52.0 (2026-09-22) makes a bare `kimi` install
Kimi Code, and its README says existing installations "will stop working".

- **(a)** `AGENTS.md`: global `$KIMI_CODE_HOME/AGENTS.md` (default
  `~/.kimi-code/AGENTS.md`), cross-tool `~/.agents/AGENTS.md`, project
  `.kimi-code/AGENTS.md` or `AGENTS.md`. *(source)* Read in that order,
  project files per directory from the git root down to the working directory
  (lowercase `agents.md` accepted), all joined, a warning above a recommended
  32 KiB total; no `CLAUDE.md`, `GEMINI.md` or `.kimi/AGENTS.md`. A managed
  organization `AGENTS.md` is appended last.
- **(b)** **No** — "Kimi does not expand imports at all" *(source: its
  built-in import skill)*. *Change:* "not documented" until 2026-12-30.
- **(c)** **Yes** — `/init` "Analyze the current codebase and generate
  `AGENTS.md`"; *(source)* its prompt writes the root file "replacing the
  file's previous content" after carrying forward what is still accurate —
  it rewrites an existing `AGENTS.md`.
- **(d)** One user-level `~/.kimi-code/config.toml` (+ `tui.toml`); "no
  project-level config file mechanism", except the narrow
  `.kimi-code/local.toml`; `KIMI_CODE_HOME` relocates it; MCP in
  `~/.kimi-code/mcp.json` or a project `.kimi-code/mcp.json` (trusted
  workspaces only). `~/.kimi/` belongs to the archived CLI and is read only to
  migrate.

## Amp

- **(a)** `AGENTS.md` in the working directory and parents up to `$HOME`,
  subtree files on access, `$HOME/.config/amp/AGENTS.md`,
  `$HOME/.config/AGENTS.md`, system-wide files, a personal Global AGENTS.md in
  the web app, and a workspace-wide Global AGENTS.md set by admins (included
  before personal and repository guidance). `AGENT.md` or `CLAUDE.md` only
  where a directory has no `AGENTS.md`; `.claude/rules/` of the workspace root
  always. `AMP_IGNORE_GUIDANCE_FILES` opts out.
- **(b)** **Yes** — `@`-mentions (relative, `@~/`, globs; absolute paths "not
  supported", a change from the 2026-09-23 record); a mentioned file with
  `globs` frontmatter loads only after a matching file is read.
- **(c)** **None documented**; Amp "offers to generate an `AGENTS.md` file for
  you if none exists".
- **(d)** `~/.config/amp/settings.json(c)`, workspace `.amp/settings.json(c)`
  (overrides user, security keys excepted), `--settings-file`, managed
  `managed-settings.json` per OS, and a server-side managed document the local
  file outranks; keys prefixed `amp.`.

## Goose

Moved from `block/goose` to `aaif-goose/goose` (Agentic AI Foundation, Linux
Foundation); docs at `goose-docs.ai`.

- **(a)** `AGENTS.md` and `.goosehints` at each level, from the working
  directory up to the repository root, nested ones on access; global
  `~/.config/goose/.goosehints`, local beats global. `CONTEXT_FILE_NAMES` sets
  the list; the default is `[".goosehints", "AGENTS.md"]` *(source; the hints
  guide states the reverse)* and both files are loaded and joined. *(source)*
  Also `~/.agents/AGENTS.md`.
- **(b)** **Yes** — `@` "Automatically includes the file content"; plain paths
  are read on demand. *(source)* Relative paths only, inside the repository,
  three levels deep.
- **(c)** **None** (`goose term init` prints a shell script).
- **(d)** `~/.config/goose/config.yaml` and siblings
  (`%APPDATA%\Block\goose\config\` on Windows); environment variables beat
  the config file, which beats defaults.

## ZCode

- **(a)** `AGENTS.md` only: `~/.zcode/AGENTS.md` then the workspace
  `AGENTS.md`, no merging across levels, no child scan, no rule selection by
  task; subagents inject both except Explore (`injectAgentsMd: false` opts
  out); open tasks need `/reload`. `CLAUDE.md` is a one-time onboarding source
  only. *(local inspection, 3.14.3 and 4.2.3)* The candidate list is exactly
  `["AGENTS.md"]`; the workspace file is the first found walking up from the
  working directory to the git root; each file is read up to 100 KiB.
- **(b)** **No** — explicitly.
- **(c)** **Yes** — `/init`, documented since the last pass ("Create or update
  the workspace's AGENTS.md"); *(local inspection, 4.2.3)* edits an existing
  root `AGENTS.md` "instead of replacing it wholesale", creates one when
  absent, never writes `~/.zcode/AGENTS.md`, and stops if `.zcode/AGENTS.md`
  or `.agents/AGENTS.md` exists.
- **(d)** `~/.zcode/v2/provider_config.json` (providers; `config.json` in
  3.14.3), `~/.zcode/cli/config.json` (MCP, hooks, plugins), workspace
  `.zcode/config.json`, `.agents/mcp.json` as a fallback only; workspace MCP
  servers need trust. Same-named MCP server: the docs say the workspace wins,
  the guide bundled in 4.2.3 says the user does.

## Antigravity

- **(a)** `AGENTS.md`, `GEMINI.md` and `.agents/rules/` in the workspace
  folder and its parents up to the repository root, **never in subfolders**;
  cumulative, no documented winner on conflict. Global `~/.gemini/` and
  `~/.gemini/config/` (`AGENTS.md`, `GEMINI.md`, `config/rules/`). **Truncated
  above 24,000 bytes per file**, 20,000 tokens for all always-on rules. Rule
  files need a `trigger`. Workspace trust does not block `AGENTS.md`. Markdown
  Workflows are deprecated but were not retired on 2026-11-01 as announced.
- **(b)** **Yes, but only `@[label](path)`**; a plain `@path` is a pointer.
  *Change:* recorded as inlining until 2026-12-30.
- **(c)** **None** (`/learn` turns feedback into rules or skills).
- **(d)** `~/.gemini/config/` (`mcp_config.json`, agents, skills), workspace
  `.agents/`, `~/.agents/skills/`, CLI
  `~/.gemini/antigravity-cli/settings.json`.

## GitHub Copilot

- **(a)** `AGENTS.md` by default on every surface. **CLI:** merges
  `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`,
  `.github/instructions/**/*.instructions.md`, `.claude/rules/` and user
  files, with no general precedence (identical duplicates removed). **VS
  Code:** the Copilot harness (default since 1.143) finds root and nested
  `AGENTS.md`, `.github/copilot-instructions.md` and `*.instructions.md`, and
  refers to the CLI for `CLAUDE.md`; the deprecated Local harness (due for
  removal in February 2027) is the only one the `chat.*` settings control. **Cloud
  agent:** `**/AGENTS.md`, nearest wins; a root `CLAUDE.md` or `GEMINI.md`
  "alternatively". Personal > repository > organization in Copilot Chat on
  GitHub.com, all provided.
- **(b)** **CLI:** `@relative/path` in `AGENTS.md`, `CLAUDE.md`,
  `copilot-instructions.md` — not in `GEMINI.md`. **VS Code:** the CLI's `@`
  by reference; Local harness: Markdown links behind a setting. Cloud agent:
  not documented.
- **(c)** **CLI:** `copilot init` / `/init` write or update
  `.github/copilot-instructions.md`. **VS Code:** `/init` left the docs; the
  skill that updates `AGENTS.md` is registered for the Local harness only
  *(source)*, the Copilot harness's `/init` is not documented. **Cloud
  agent:** an onboarding prompt opens a PR adding
  `.github/copilot-instructions.md`.
- **(d)** CLI `~/.copilot` (`COPILOT_HOME`), `.github/copilot/settings.json`
  and `.local.json`, MCP in `~/.copilot/mcp-config.json`, `.mcp.json`,
  `.github/mcp.json`; VS Code `settings.json`/`.vscode/settings.json`, new MCP
  servers in the root `.mcp.json`, not `.vscode/mcp.json`; cloud agent
  `copilot-setup-steps.yml` and repository settings.

## Devin

Formerly **Windsurf**: renamed Devin Desktop on 2026-06-02; its Cascade agent
was removed on 2026-09-08, leaving Devin Local, which shares the Devin CLI
harness.

- **(a)** `AGENTS.md` read automatically; `AGENTS.local.md`, `AGENT.md`,
  `.windsurfrules` and `CLAUDE.md` are "treated identically" as always-on
  rules; nested files on access; global `~/.config/devin/AGENTS.md` and
  `~/.claude/CLAUDE.md`; `.devin/rules/`, `.windsurf/rules/`,
  `.cursor/rules/`. No documented winner on conflict. 32 KiB cap per always-on
  file on the CLI, 64 KiB per rule in the cloud.
  `read_config_from.agents_standard` / `.claude` (default true) switch
  families off.
- **(b)** **Not documented**, except that cloud sessions on Perforce outposts
  do not expand a `CLAUDE.md`'s `@imports`.
- **(c)** **None documented** (`devin rules list|show|paths`).
- **(d)** `~/.config/devin/config.json`, `.devin/config.json`,
  `.devin/config.local.json`; precedence differs per setting
  (Organization/Team highest for permissions and MCP; user over project for
  `read_config_from`, which the CLI changelog contradicts); MCP in
  `mcp_config.json` files.

## Cross-cutting summary

| Agent | Reads AGENTS.md natively | Also loads another agent's file | Import syntax | Native init command → effect on an existing AGENTS.md |
|---|---|---|---|---|
| Claude Code | Yes, conditionally (no CLAUDE.md or CLAUDE.local.md) | — | `@path` (4 hops) | `/init` writes CLAUDE.md; offers `/import`, which copies AGENTS.md into CLAUDE.md |
| Codex | Yes (unless marked untrusted) | — | No | `/init` refuses to touch it (prompt-level) |
| Grok Build (formerly Cursor) | Yes (Terminal UI: not if gitignored) | root `CLAUDE.md` | No in rules; AGENTS.md not documented | none |
| opencode | Yes | `CLAUDE.md` per directory without AGENTS.md | No | `/init` updates it |
| Gemini CLI | Only via `context.fileName` | — | `@file.md` | `/init` writes GEMINI.md; no-op if one exists |
| Zed | Yes (first match) | only without AGENTS.md | No | none |
| Kiro | Yes (always-included steering) | — | `#[[file:…]]`, in AGENTS.md too | no `/init`; `/code summary` can write it, effect not documented |
| Kimi CLI (Kimi Code) | Yes | — | No | `/init` rewrites it |
| Amp | Yes | `CLAUDE.md` per directory without AGENTS.md; `.claude/rules/` always | `@path`, `@~/`, globs; no absolute paths | none (offers one if missing) |
| Goose | Yes (with `.goosehints`) | — | `@path` | none |
| ZCode | Yes (only AGENTS.md) | — | No (explicitly) | `/init` edits it |
| Antigravity | Yes (with GEMINI.md; no subfolders) | root `GEMINI.md` | `@[label](path)`; plain `@path` is a pointer | none |
| GitHub Copilot | Yes | `CLAUDE.md`, `GEMINI.md` | CLI `@path`; VS Code refers to the CLI | CLI writes copilot-instructions.md; VS Code: Local harness updates it, default harness not documented |
| Devin | Yes | `CLAUDE.md` | Not documented | none |

What this means for `init-project`:

- **Only Claude Code and Gemini CLI get an import adapter** — Gemini CLI
  because it does not read `AGENTS.md` by default, Claude Code because any
  `CLAUDE.md` or `CLAUDE.local.md` switches its native reading off. The other
  reason recorded on 2026-09-23, feature flags, no longer applies; the
  decision record lists that as a condition for revisiting the choice.
- **Adapters are read by other agents.** Grok Build, GitHub Copilot and Devin
  load a root `CLAUDE.md`; Antigravity and Copilot load a root `GEMINI.md`.
  Adapter notes therefore carry their agent's name (the template does it), and
  Copilot CLI, which expands `@AGENTS.md` inside `CLAUDE.md`, can load
  `AGENTS.md` twice when Claude Code is also selected.
- **The canonical file must be self-contained.** Codex, opencode, Zed, Kimi
  Code and ZCode expand no imports; Grok Build expands none in rules and
  documents none for `AGENTS.md`; Devin documents none; Antigravity and Kiro
  need a syntax of their own. No single import line works everywhere.
- **Init commands that rewrite or edit `AGENTS.md`:** opencode, Kimi Code,
  ZCode and VS Code Copilot's Local harness — so their "do not run `/init`
  here" note matters. Kiro's `/code summary` can produce an `AGENTS.md` too.
  Codex's `/init` refuses by prompt; the others write a different file.
- **Size.** Antigravity truncates above 24,000 bytes and Codex above 32 KiB;
  the skill's own 10 KB cap stays below both.

## Known gaps

Unresolved from official sources as of 2026-12-30 — not assumptions:

- **Antigravity:** which file wins when `AGENTS.md` and `GEMINI.md` conflict;
  when plain `@path` stopped inlining (the v2.11.0 changelog entry still
  describes it as inlining).
- **Gemini CLI:** whether a file both imported by `GEMINI.md` and listed in
  `context.fileName` loads once; whether folder trust is on by default (the
  trusted-folders page and the configuration reference disagree).
- **Grok Build:** whether folder trust gates `AGENTS.md` in the Terminal UI
  (only the pre-2.0 user guide says so); whether `@AGENTS.md` inside a
  `CLAUDE.md` is expanded.
- **GitHub Copilot:** what `/init` does in VS Code's default harness; the CLI
  pages disagree on discovery scope and on absolute import paths; the cloud
  agent's handling of root plus nested `AGENTS.md`, and of `AGENTS.md` next to
  `CLAUDE.md`/`GEMINI.md`, is not stated.
- **Devin:** rule order and conflict resolution; whether the CLI's 32 KiB cap
  still holds; import expansion outside Perforce outposts; whether user or
  project wins for `read_config_from` (docs and changelog disagree).
- **Goose:** which of `AGENTS.md`/`.goosehints` wins on a conflict.
- **Kiro:** custom-agent steering inheritance; what `/code summary` does to an
  existing `AGENTS.md`.
- **Kimi Code:** whether an untrusted folder withholds `AGENTS.md`.
- **ZCode:** which scope wins for a same-named MCP server (docs and bundled
  guide disagree).
- **Codex:** the untrusted-project rule exists only in source and the
  merged PR, not in the docs.
- **Zed, Amp, Grok Build, Devin, Antigravity:** absence of an `AGENTS.md`
  generator is "not documented", not confirmed.
- **How this pass was done:** changelogs were searched by keyword, not read
  line by line, and only Claude Code was tested by running it.

## Related documents

- [/specs/agents-md-standard.md](/specs/agents-md-standard.md) — the
  AGENTS.md standard, per-tool behavior, and Claude Code's conditional
  native reading
- [/decisions/2026-09-23-claude-code-keeps-import-adapter.md](/decisions/2026-09-23-claude-code-keeps-import-adapter.md)
  — why Claude Code still gets a `@AGENTS.md` adapter
- [/agents/skill-discovery-matrix.md](/agents/skill-discovery-matrix.md) —
  where the same agents discover Agent Skills
- [/specs/agent-skills-spec.md](/specs/agent-skills-spec.md) — the SKILL.md
  format
