# Agent context matrix

This file is consulted by `init-project` Phase 4 (generate per-agent context
files) to decide, for each agent the user selected, how a canonical
`AGENTS.md` reaches that agent: read directly (`native`), pulled in through
the agent's own import mechanism (`import-adapter`), or copied wholesale
because the agent has neither (`full-copy`). It travels with this skill
(including into a bare symlink install), so every fact below is restated with
its own external source and verification date rather than pointing at this
repository's private knowledge base.

Fourteen agents are covered: Claude Code, Codex, Grok Build (formerly Cursor),
opencode, Gemini CLI, Zed, Kiro, Kimi CLI, Amp, Goose, ZCode, Antigravity,
GitHub Copilot, Devin (formerly Windsurf). For any other agent, research it
live from its official documentation before deciding the adapter rule — mirror
this file's six fields (context file(s) & precedence, import syntax, adapter
rule, native init command, config locations, sources with verified date) and
use the `## Fallback rule` decision procedure at the end of this file.

**Adapters are read by more than their own agent.** A root `CLAUDE.md` is also
loaded, alongside `AGENTS.md`, by Grok Build, GitHub Copilot (the CLI; the
cloud agent documents it as an alternative) and Devin; a root `GEMINI.md` by
Antigravity and GitHub Copilot. So an import adapter's notes reach those
agents too — the adapter template labels each note with its agent's name — and
an agent that expands the adapter's `@AGENTS.md` (GitHub Copilot CLI does) can
load the text of `AGENTS.md` twice. opencode, Amp and Zed never read a root
adapter that sits beside `AGENTS.md`; opencode and Amp do read a `CLAUDE.md`
in a directory that has no `AGENTS.md` of its own. Each agent's section below
gives its own case.

## Contents

- [Claude Code](#claude-code)
- [Codex](#codex)
- [Grok Build](#grok-build) (formerly Cursor)
- [opencode](#opencode)
- [Gemini CLI](#gemini-cli)
- [Zed](#zed)
- [Kiro](#kiro)
- [Kimi CLI](#kimi-cli)
- [Amp](#amp)
- [Goose](#goose)
- [ZCode](#zcode)
- [Antigravity](#antigravity)
- [GitHub Copilot](#github-copilot)
- [Devin](#devin) (formerly Windsurf)
- [Fallback rule](#fallback-rule)

## Claude Code

- **Context file(s) & precedence:** `CLAUDE.md`; `AGENTS.md` only when no
  `CLAUDE.md` counts (below). Broadest to most specific: managed policy
  (`/Library/Application Support/ClaudeCode/CLAUDE.md` macOS,
  `/etc/claude-code/CLAUDE.md` Linux/WSL,
  `C:\Program Files\ClaudeCode\CLAUDE.md` Windows) → user
  `~/.claude/CLAUDE.md` → project `./CLAUDE.md` **or** `./.claude/CLAUDE.md` →
  local `./CLAUDE.local.md`. All discovered files are **concatenated** (not
  overridden), broad to specific; within a directory `CLAUDE.local.md` is
  appended after `CLAUDE.md`. Subdirectory files load on demand when Claude
  reads, writes or edits a file there. When `CLAUDE_CONFIG_DIR` is set, the
  user file is the one in that directory and `~/.claude` instructions stop
  loading (changelog, v2.1.347; the docs say "can stop loading").
  `.claude/rules/*.md` (project, recursive) and `~/.claude/rules/` (user) load
  at launch, or only for matching files when they carry `paths:` frontmatter
  globs. **Native `AGENTS.md`** (v2.1.277, published 2026-09-18): under the
  default **Project instructions** value `claude-md-or-agents-md`, Claude
  reads every `AGENTS.md` and `.claude/AGENTS.md` in the working directory and
  above it **only when no `CLAUDE.md`, `.claude/CLAUDE.md` or
  `CLAUDE.local.md` exists there** — `~/.claude/CLAUDE.md`, the managed
  `CLAUDE.md` and `.claude/rules/` do not count, so a `CLAUDE.local.md` alone
  switches `AGENTS.md` off. A subdirectory's `AGENTS.md` loads when Claude
  opens a file there with the Read tool and that subdirectory has no
  `CLAUDE.md` file of its own; `AGENTS.local.md`, `AGENTS.override.md` and
  anything under `.agents/` are never read. Other values:
  `claude-md-and-agents-md` (both, each directory's `CLAUDE.md` first; an
  `AGENTS.md` already loaded through an import or symlink is not read twice),
  `claude-md`, `managed-only` — set in `/config`, or under `pluginConfigs` →
  `cc-plugin-agents-md@builtin` (`agents-md@builtin` before v2.1.285; both are
  read since) in user, `--settings` or managed settings (ignored in project
  and local settings). **Unavailable** — `CLAUDE.md` only, and no **Project
  instructions** in `/config` — before v2.1.277; in some cases in the first
  session after an upgrade from v2.1.276 or earlier; or with the built-in
  plugin that reads `AGENTS.md` disabled. Before v2.1.281 (2026-09-23) also in
  "some sessions, such as those on Amazon Bedrock or with telemetry disabled";
  that limit is gone.
- **Import syntax:** Yes — `@path/to/import`. Relative paths resolve against
  the file containing the import; absolute paths work; recursive to a maximum
  depth of 4 hops; parsing skips code spans and fenced blocks; imported files
  expand at launch. Also expanded inside an `AGENTS.md` Claude reads natively.
- **Adapter rule:** `import-adapter` — a `CLAUDE.md` containing `@AGENTS.md`,
  the documented pattern for sessions where Claude "isn't reading your
  `AGENTS.md` directly" (Claude-specific additions follow below the import).
  Kept although native reading exists, because native reading is still
  conditional: any project `CLAUDE.md` or a personal `CLAUDE.local.md`
  switches it off, as does an older version, and an agent's own note needs a
  `CLAUDE.md` to live in. The import never doubles the text: under the default
  value a `CLAUDE.md` means `AGENTS.md` is not read directly at all, and under
  `claude-md-and-agents-md` Claude Code "skips an `AGENTS.md` it has already
  loaded". The case is weaker than it was on 2026-09-23: the docs now say to
  remove a `CLAUDE.md` that holds only the import, "or keep it if some of your
  sessions can't load `AGENTS.md` directly". The documented symlink
  alternative (`ln -s AGENTS.md CLAUDE.md`) is not used: on Windows it needs
  Administrator privileges or Developer Mode, and a clone without
  `core.symlinks` checks it out as a one-line `CLAUDE.md`. Grok Build, GitHub
  Copilot and Devin also load a root `CLAUDE.md`, so this adapter's notes
  reach them (each note carries the agent's name), and GitHub Copilot CLI,
  which expands the import, can load `AGENTS.md` a second time.
- **Native init command:** Yes — `/init`, verbatim: "Initialize project with
  a `CLAUDE.md` guide." It generates a starting CLAUDE.md from codebase
  analysis; if one already exists it "suggests improvements rather than
  overwriting it". It reads Cursor rules (`.cursor/rules/`, `.cursorrules`)
  and `.github/copilot-instructions.md`; with `CLAUDE_CODE_NEW_INIT=1` it
  becomes an interactive flow (CLAUDE.md files, skills, hooks) that also
  reads `AGENTS.md`, `.devin/rules/`, `.windsurf/rules/` or `.windsurfrules`,
  and `.clinerules`. "If `/init` finds OpenAI Codex or Google Gemini CLI
  configuration, it offers to carry it over with `/import`" — and
  `/import [codex|gemini|cursor]` (v2.1.213+, Cursor v2.1.265+; unavailable
  without feature-flag fetching) "appends a one-time copy of instruction
  files such as `AGENTS.md` to the matching `CLAUDE.md`": beside an
  `@AGENTS.md` import, that copy repeats the imported content and goes
  stale.
- **Config locations:** Settings precedence, highest first: managed
  (`managed-settings.json`, MDM, or the claude.ai console) →
  `claude --settings` → `.claude/settings.local.json` →
  `.claude/settings.json` → `~/.claude/settings.json`. Auto memory lives at
  `~/.claude/projects/<project>/memory/` (relocatable via
  `autoMemoryDirectory`).

Sources:
- Claude Code docs — Memory (CLAUDE.md locations, imports, the `AGENTS.md` section: when it loads, **Project instructions** values, when support is unavailable, earlier workarounds, sharing one file): https://code.claude.com/docs/en/memory (verified 2026-12-30)
- Claude Code docs — CLI reference (`/import` since v2.1.213): https://code.claude.com/docs/en/cli-reference (verified 2026-12-30)
- Claude Code docs — Commands (`/init`, `/import`): https://code.claude.com/docs/en/commands (verified 2026-12-30)
- Claude Code docs — Environment variables (features that need feature-flag fetching: `/import`, no longer `AGENTS.md`): https://code.claude.com/docs/en/env-vars (verified 2026-12-30)
- Claude Code docs — Settings: https://code.claude.com/docs/en/settings (verified 2026-12-30)
- Claude Code changelog, 2.1.277 ("Added AGENTS.md support: in a project with no CLAUDE.md, Claude Code reads AGENTS.md instead"), 2.1.281 (all providers, telemetry off) and 2.1.347 (`CLAUDE_CONFIG_DIR`): https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md (verified 2026-12-30); publish date from the npm registry: https://registry.npmjs.org/@anthropic-ai/claude-code (verified 2026-12-30)

## Codex

- **Context file(s) & precedence:** `AGENTS.md`. Global scope:
  `~/.codex/AGENTS.override.md` or `~/.codex/AGENTS.md`; then per-directory
  `AGENTS.override.md`/`AGENTS.md` from the project root (the nearest parent
  holding a `project_root_markers` entry, default `.git`) down to the current
  directory, **concatenated root-down with closer files later (overriding)**.
  Discovery **stops at the current directory** — subdirectories below it are
  never scanned. **A project marked `trust_level = "untrusted"` loads no
  project `AGENTS.md`** — only the global file (source; the docs do not say
  so). A project with no trust decision yet is not blocked by that check.
  Capped at `project_doc_max_bytes` (32 KiB default); Codex **skips empty
  files and truncates at the limit**, with a warning since 0.168.0
  (2026-11-13). Fallback filenames are configurable via
  `project_doc_fallback_filenames` in `~/.codex/config.toml`.
- **Import syntax:** No — no `@import`/include mechanism is documented for
  Codex instruction files.
- **Adapter rule:** `native` — Codex reads `AGENTS.md` directly; no adapter
  file is needed. A project marked untrusted gets none.
- **Native init command:** Yes — `/init`, described verbatim in the CLI source
  as "create an AGENTS.md file with instructions for Codex." Its prompt says:
  "Before writing, check whether AGENTS.md already exists in the current
  working directory. If it does, do not overwrite or modify it." — a model
  instruction, not a code check. Feature request `openai/codex#21932` (let
  `/init` update an existing AGENTS.md) is still open. `/import` brings in
  Claude Code or Cursor instruction files and writes a repository `AGENTS.md`
  only when it is missing or empty (source).
- **Config locations:** `config.toml`, precedence highest first: CLI flags and
  `--config` overrides (since 0.175.0 deprecated and limited to legacy keys) →
  project `.codex/config.toml` (git root down to cwd, trusted projects only) →
  profile files `~/.codex/<profile>.config.toml` → user `~/.codex/config.toml`
  → cloud-managed `config.toml` defaults for the signed-in workspace → system
  `/etc/codex/config.toml` (Unix) → built-in defaults. Managed machines may
  add an organization `requirements.toml`. `CODEX_HOME` relocates the
  `~/.codex` directory.

Sources:
- OpenAI Codex docs — AGENTS.md: https://learn.chatgpt.com/docs/agent-configuration/agents-md (verified 2026-12-30)
- OpenAI Codex docs — Config file basics: https://learn.chatgpt.com/docs/config-file/config-basic (verified 2026-12-30)
- OpenAI Codex docs — Developer commands: https://learn.chatgpt.com/docs/developer-commands (verified 2026-12-30)
- openai/codex — agents_md.rs (project root markers; untrusted projects skip project files): https://github.com/openai/codex/blob/main/codex-rs/core/src/agents_md.rs (verified 2026-12-30)
- openai/codex PR #39837 ("Ignore project instructions for untrusted projects", merged 2026-08-21): https://github.com/openai/codex/pull/39837 (verified 2026-12-30)
- openai/codex — config_toml.rs (what counts as untrusted): https://github.com/openai/codex/blob/main/codex-rs/config/src/config_toml.rs (verified 2026-12-30)
- openai/codex releases — 0.168.0 (truncation warning) and 0.175.0 (`--config` deprecated): https://github.com/openai/codex/releases/tag/rust-v0.168.0 and https://github.com/openai/codex/releases/tag/rust-v0.175.0 (verified 2026-12-30)
- OpenAI Codex docs — Import, and the source check for an existing `AGENTS.md`: https://learn.chatgpt.com/docs/import and https://github.com/openai/codex/blob/main/codex-rs/external-agent-migration/src/service.rs (verified 2026-12-30)
- openai/codex — slash_command.rs (verbatim `/init` description): https://github.com/openai/codex/blob/main/codex-rs/tui/src/slash_command.rs (verified 2026-12-30)
- openai/codex — `/init` prompt: https://github.com/openai/codex/blob/main/codex-rs/tui/assets/prompt_for_init_command.md (verified 2026-12-30)
- openai/codex issue #21932 (open): https://github.com/openai/codex/issues/21932 (verified 2026-12-30)

## Grok Build

Formerly **Cursor**: "Cursor becomes the Grok Build desktop app" (renamed
2026-11-30; Cursor "has officially been acquired by SpaceX", blog,
2026-08-14). A user or an earlier run record that says "Cursor" means this
section. Two surfaces follow different rules: the **Agents Window** (the
desktop app) and the **Terminal UI** (the `grok` CLI 2.x, which "combines the
best of the two CLIs, the Grok CLI and the `agent` CLI"). `cursor.com/docs`
redirects to `docs.grok.com`; there the legacy `cursor-agent` CLI appears only
in update and rollback commands. Project files keep their `.cursor/` paths in
the Agents Window.

- **Context file(s) & precedence:** Both surfaces read `AGENTS.md`. **Agents
  Window:** at the project root and in subdirectories; nested files are
  "combined with parent directories, with more specific instructions taking
  precedence". It also "reads `CLAUDE.md` files the same way it reads
  `AGENTS.md`", always applied, whatever its `alwaysApply`. Project rules are
  `.cursor/rules/*.mdc` with frontmatter keys `alwaysApply`, `description`,
  `globs` (a plain `.md` there is ignored); `.cursorrules` "is legacy and will
  be deprecated". **User Rules** are set in the UI (synced) or as files in
  `~/.cursor/rules` (local); **Team Rules** in the dashboard — an init flow
  writes neither. Order: **Team Rules → Project Rules → User Rules**.
  **Terminal UI:** global rules in `~/.grok/`, then every directory from the
  repository root down to the working directory, "with deeper files taking
  precedence on conflicts"; in each it reads `AGENTS.md`, `Agents.md`,
  `AGENT.md`, `CLAUDE.md`, `Claude.md` and `CLAUDE.local.md`, plus
  `.grok/rules/*.md`, `.claude/rules/*.md` and `.cursor/rules/` (`.md` in
  full, frontmatter stripped; `.mdc` in full or as a pointer). "A nested
  `AGENTS.md` scopes to its subtree." No size cap. **Files ignored by
  `.gitignore` are skipped**, so a gitignored `AGENTS.md` never loads there.
- **Import syntax:** No, in rules — "A file mention like
  `@migration-template.sql` tells Agent where to look ... The file's contents
  are not inlined into the prompt, and this is the same in the editor, the
  Grok Build TUI, and Cloud Agents." (Recorded as "Yes, inside `.mdc`" until
  2026-12-30; that sentence is gone from the docs.) Whether the statement also
  covers `AGENTS.md` and `CLAUDE.md` is **not documented**.
- **Adapter rule:** `native` — both surfaces read `AGENTS.md` directly; no
  adapter file is needed. When Claude Code is also selected, both load its
  `CLAUDE.md` adapter too.
- **Native init command:** **No `/init`** and no `AGENTS.md` generator on
  either surface. The two documented ways to create a rule write into
  `.cursor/rules`: `/create-rule` in chat, and **New** on the Rules page
  ("Open Rules" in the command palette). This is "not documented," not
  confirmed absent.
- **Config locations:** **Terminal UI:** user `~/.grok/config.toml`
  (`GROK_HOME` relocates the directory); project `.grok/config.toml` "only
  contributes `[mcp_servers]`, `[plugins]`, and `[permission]`". Lowest to
  highest: `/etc/grok/managed_config.toml` → `~/.grok/managed_config.toml` →
  `~/.grok/config.toml` → `~/.grok/requirements.toml` →
  `/etc/grok/requirements.toml`. A project MCP server replaces a user one of
  the same name; `~/.claude.json`, `.cursor/mcp.json` and `.mcp.json` are also
  read, below `config.toml`. Project hooks, MCP and LSP servers need folder
  trust. **Agents Window:** MCP servers in `.cursor/mcp.json` (project) and
  `~/.cursor/mcp.json` (global), "the project-level config takes priority".
- **Recorded gap:** whether folder trust also gates `AGENTS.md` in the
  Terminal UI. The current docs page does not mention trust; the user guide in
  the vendor's repository, last pushed before 2.0, says "Startup loading
  requires folder trust".

Sources:
- Grok news — Cursor is now Grok Build (2026-11-30): https://grok.com/news/cursor-is-now-grok-build (verified 2026-12-30)
- Cursor blog (listing: acquired by SpaceX, 2026-08-14): https://cursor.com/blog (verified 2026-12-30)
- Grok Build docs — What's new (the `grok` CLI replaces `cursor-agent`): https://docs.grok.com/build/whats-new (verified 2026-12-30)
- Grok Build docs — Rules in the Agents Window (`AGENTS.md`, `.mdc`, file mentions not inlined): https://docs.grok.com/build/agents-window/rules (verified 2026-12-30)
- Grok Build help — Rules (`CLAUDE.md` read like `AGENTS.md`; `~/.cursor/rules`; order; `.cursorrules` legacy): https://docs.grok.com/build/agents-window/help/customization/rules (verified 2026-12-30)
- Grok Build docs — AGENTS.md in the Terminal UI: https://docs.grok.com/build/features/project-rules (verified 2026-12-30)
- Grok Build docs — Modes and commands (no `/init`): https://docs.grok.com/build/modes-and-commands (verified 2026-12-30)
- Grok Build docs — Settings and Settings reference (`config.toml`, `GROK_HOME`): https://docs.grok.com/build/settings and https://docs.grok.com/build/settings/reference (verified 2026-12-30)
- Grok Build docs — Enterprise (configuration layers): https://docs.grok.com/build/enterprise (verified 2026-12-30)
- Grok Build docs — MCP servers in the Terminal UI: https://docs.grok.com/build/features/mcp-servers (verified 2026-12-30)
- Grok Build help — MCP in the Agents Window: https://docs.grok.com/build/agents-window/help/customization/mcp (verified 2026-12-30)
- Grok Build docs — Hooks (what folder trust covers): https://docs.grok.com/build/features/hooks (verified 2026-12-30)
- xai-org/grok-build — user guide, project rules (pre-2.0; the trust gap): https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/12-project-rules.md (verified 2026-12-30)

## opencode

The documented version is now **OpenCode v2**; the fields below describe it.
Users still on V1 (npm `opencode-ai`) keep the older `CLAUDE.md` lookup,
noted where it differs.

- **Context file(s) & precedence:** Loads the global
  `~/.config/opencode/AGENTS.md` (without one, `~/.claude/CLAUDE.md`), then
  every `AGENTS.md` from the workspace directory "toward the home directory",
  so for a workspace inside it, files in folders above the repository load
  too; for a workspace outside the home directory it stops at the project
  root. "In any directory without an `AGENTS.md`, OpenCode reads `CLAUDE.md`
  instead", and "A directory's `AGENTS.md` always wins over its `CLAUDE.md`":
  a root adapter beside `AGENTS.md` is never read, but a nested `CLAUDE.md`
  with no `AGENTS.md` beside it is (V1 stopped at the first filename found
  anywhere up the tree, and also knew a deprecated `CONTEXT.md`, now gone from
  the source). OpenCode "combines the files and does not resolve conflicts
  between them". Instruction files in subdirectories are attached when the
  agent reads files there. `OPENCODE_DISABLE_CLAUDE_CODE_PROMPT=1` skips
  `CLAUDE.md`; `OPENCODE_DISABLE_PROJECT_CONFIG=1` skips the project's
  `AGENTS.md`.
- **Import syntax:** No — the V2 docs describe no import syntax and the source
  inserts the file text unchanged. Additional files are pulled in through the
  `instructions` array in `opencode.json`, which accepts local and `~/` paths,
  glob patterns, and remote URLs (five-second timeout).
- **Adapter rule:** `native` — opencode reads `AGENTS.md` directly; no
  adapter file is needed.
- **Native init command:** Yes — `/init` ("guided AGENTS.md setup"; V2 source,
  not on the V2 docs pages). Its template begins "Create or update `AGENTS.md`
  for this repository." and tells the model to "improve it in place rather
  than rewriting blindly" — so it edits this run's `AGENTS.md`.
- **Config locations:** Config files are **merged**, lowest to highest: remote
  `.well-known/opencode` → global `~/.config/opencode/opencode.json` →
  `OPENCODE_CONFIG` → project `opencode.json` files, found "from the current
  directory to the filesystem root" → `.opencode/` directories ("every
  discovered `.opencode` config overrides every direct config") → inline
  `OPENCODE_CONFIG_CONTENT` → managed files
  (`/Library/Application Support/opencode/` macOS, `/etc/opencode/` Linux,
  `%ProgramData%\opencode` Windows) → macOS managed preferences or Windows
  Group Policy (highest). The `OPENCODE_CONFIG*` variables are in the V2
  source only; there `OPENCODE_CONFIG_DIR` replaces the global directory.
  `.jsonc` is accepted everywhere `.json` is. Terminal settings live in
  `~/.config/opencode/cli.json`: "Once `cli.json` exists, `tui.json` is
  ignored."

Sources:
- opencode docs — Instructions (replaces `/docs/rules/`): https://opencode.ai/docs/instructions/ (verified 2026-12-30)
- opencode docs — Migrate from V1 (per-directory `CLAUDE.md` fallback): https://opencode.ai/docs/migrate-v1/ (verified 2026-12-30)
- opencode docs — Config: https://opencode.ai/docs/config/ (verified 2026-12-30)
- opencode docs — CLI config (`cli.json`): https://opencode.ai/docs/cli/config/ (verified 2026-12-30)
- opencode docs index ("The current version is OpenCode v2"): https://opencode.ai/llms.txt (verified 2026-12-30)
- anomalyco/opencode — instruction-discovery.ts (lookup) and session/instructions.ts (text inserted as is): https://github.com/anomalyco/opencode/blob/dev/packages/core/src/instruction-discovery.ts and https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/instructions.ts (verified 2026-12-30)
- anomalyco/opencode — config.ts (merge order) and global.ts (`OPENCODE_CONFIG_DIR`): https://github.com/anomalyco/opencode/blob/dev/packages/core/src/config.ts and https://github.com/anomalyco/opencode/blob/dev/packages/util/src/global.ts (verified 2026-12-30)
- anomalyco/opencode — command.ts and the `/init` template: https://github.com/anomalyco/opencode/blob/dev/packages/core/src/plugin/command.ts and https://github.com/anomalyco/opencode/blob/dev/packages/core/src/plugin/command/initialize.txt (verified 2026-12-30)

## Gemini CLI

Not retired, but its README now says "Enterprise Code Assist only": free
individual access and Google AI Pro/Ultra "moved to" the Antigravity CLI on
2026-06-18. A user on a personal Google account probably means Antigravity.

- **Context file(s) & precedence:** Default context filename is `GEMINI.md`;
  the `context.fileName` setting takes a list and **can include `AGENTS.md`**
  (documented example: `["AGENTS.md", "CONTEXT.md", "GEMINI.md"]`). The
  setting **adds** names in front of `GEMINI.md` rather than replacing it
  ("Adds one or more filenames to the current context filenames"). Gemini CLI
  does **not** read `AGENTS.md` by default: the request to make that the
  default was closed as not planned (#12345, 2026-05-08), a later bug report
  asking the same (#28227) was closed the same way by the stale bot
  (2026-11-06), and the source default is still `GEMINI.md` — so treat the
  `GEMINI.md` adapter, not a default-`AGENTS.md` change, as the supported
  path. Hierarchy: global `~/.gemini/GEMINI.md`, then configured workspace
  directories and their parents, plus just-in-time scanning — when a tool
  touches a file or directory, the CLI scans that directory and its ancestors
  up to a trusted root. All found files are **concatenated** and sent with
  every prompt. **An untrusted folder loads no project `GEMINI.md`** (source),
  so the adapter does not reach the agent there either. Whether folder trust
  is on by default is contradictory: the trusted-folders page says disabled,
  the configuration reference and settings page say `true`.
- **Import syntax:** Yes — `@file.md`, supporting relative
  (`@./components/x.md`) and absolute paths; a bare `@AGENTS.md` passes the
  import validation. `@` imports inside code spans and fenced blocks are
  ignored, so the adapter's import line must not sit in backticks.
- **Adapter rule:** `import-adapter` — the canonical `AGENTS.md` reaches
  Gemini CLI through a `GEMINI.md` containing `@AGENTS.md`. This is the
  zero-configuration path. The alternative, adding `AGENTS.md` to
  `context.fileName`, needs per-project configuration in
  `.gemini/settings.json` — a file that is skipped, like the adapter itself,
  in an untrusted folder. Do not use both: whether a file that is imported and
  also listed is loaded once is not documented. Antigravity and GitHub Copilot
  also load a root `GEMINI.md`, so this adapter's notes reach them (each note
  carries the agent's name); neither inlines its `@AGENTS.md` line (Copilot
  CLI does not expand `@` in `GEMINI.md`, Antigravity treats it as a pointer).
- **Native init command:** Yes — `/init`, described verbatim in the source
  as "Analyzes the project and creates a tailored GEMINI.md file"; it
  writes an empty `GEMINI.md` in the target directory and then populates it
  from project analysis (writes `GEMINI.md`, not `AGENTS.md`). When a
  `GEMINI.md` already exists it stops: "A GEMINI.md file already exists in
  this directory. No changes were made." `/memory show`, `/memory list` and
  `/memory reload` (alias `refresh`) inspect and re-scan context files.
- **Config locations:** Four `settings.json` files, precedence lowest to
  highest: system defaults (`system-defaults.json`) → user
  `~/.gemini/settings.json` → workspace `<project>/.gemini/settings.json` →
  system overrides (`/etc/gemini-cli/settings.json` Linux,
  `C:\ProgramData\gemini-cli\settings.json` Windows,
  `/Library/Application Support/GeminiCli/settings.json` macOS) — the
  system overrides file has the final say. `GEMINI_CLI_SYSTEM_SETTINGS_PATH`
  and `GEMINI_CLI_SYSTEM_DEFAULTS_PATH` override the two system paths;
  `GEMINI_CLI_HOME` relocates `.gemini`. Arrays and objects merge rather
  than replace. Since v0.60.0 (2026-09-15) the two system-wide files are
  skipped, with a warning, unless their ownership and permissions pass a
  strict check.

Sources:
- gemini-cli docs — Context files: https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/gemini-md.md (verified 2026-12-30)
- gemini-cli source — memoryTool.ts (`DEFAULT_CONTEXT_FILENAME`, `context.fileName` adds names): https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/tools/memoryTool.ts (verified 2026-12-30)
- gemini-cli docs — Memory import processor (`@` imports, code regions ignored): https://github.com/google-gemini/gemini-cli/blob/main/docs/reference/memport.md (verified 2026-12-30)
- gemini-cli source — memoryImportProcessor.ts (import path validation): https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/utils/memoryImportProcessor.ts (verified 2026-12-30)
- gemini-cli source — initCommand.ts: https://github.com/google-gemini/gemini-cli/blob/main/packages/cli/src/ui/commands/initCommand.ts (verified 2026-12-30)
- gemini-cli source — init.ts (existing `GEMINI.md` left unchanged): https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/commands/init.ts (verified 2026-12-30)
- gemini-cli README (audience): https://github.com/google-gemini/gemini-cli/blob/main/README.md (verified 2026-12-30)
- gemini-cli source — memoryContextManager.ts (no project context in an untrusted folder): https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/context/memoryContextManager.ts (verified 2026-12-30)
- gemini-cli source — memoryCommand.ts (`/memory` subcommands; the docs pages each list only some): https://github.com/google-gemini/gemini-cli/blob/main/packages/cli/src/ui/commands/memoryCommand.ts (verified 2026-12-30)
- gemini-cli docs — Settings: https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/settings.md (verified 2026-12-30)
- gemini-cli docs — Configuration reference (system-defaults paths, `GEMINI_CLI_SYSTEM_DEFAULTS_PATH`, `GEMINI_CLI_HOME`): https://github.com/google-gemini/gemini-cli/blob/main/docs/reference/configuration.md (verified 2026-12-30)
- gemini-cli docs — Enterprise: https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/enterprise.md (verified 2026-12-30)
- gemini-cli docs — Trusted folders (project `.gemini/settings.json` not loaded when untrusted): https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/trusted-folders.md (verified 2026-12-30)
- gemini-cli release v0.60.0 (strict system-config ownership checks, #29115): https://github.com/google-gemini/gemini-cli/releases/tag/v0.60.0 (verified 2026-12-30)
- google-gemini/gemini-cli issue #12345 ("AGENTS.md by default", closed not planned 2026-05-08): https://github.com/google-gemini/gemini-cli/issues/12345 (verified 2026-12-30)
- google-gemini/gemini-cli issue #28227 (AGENTS.md not in the default `context.fileName` list, closed not planned 2026-11-06): https://github.com/google-gemini/gemini-cli/issues/28227 (verified 2026-12-30)

## Zed

- **Context file(s) & precedence:** Project instructions use a
  **first-match-wins** list: `.rules`, `.cursorrules`, `.windsurfrules`,
  `.clinerules`, `.github/copilot-instructions.md`, `AGENT.md`, `AGENTS.md`,
  `CLAUDE.md`, `GEMINI.md` — a stray `.cursorrules` silently shadows
  `AGENTS.md`. Zed also has a **personal** instruction file at
  `~/.config/zed/AGENTS.md` (`%APPDATA%\Zed\AGENTS.md` on Windows) applying
  across all projects; **project instructions override personal instructions
  when they conflict**. The list applies to the Zed Agent only: External
  Agents and Terminal Threads inside Zed "may read their own native
  instruction files directly". A worktree in Restricted Mode does not apply
  `.zed/settings.json`; instruction files are not on its list.
- **Import syntax:** No — no file-reference or import mechanism is
  documented for instruction files.
- **Adapter rule:** `native` — Zed reads `AGENTS.md` directly (as one entry
  in its first-match-wins list); no adapter file is needed. Caution: if a
  higher-priority file such as `.cursorrules` exists, it shadows
  `AGENTS.md` entirely rather than merging with it.
- **Native init command:** **None documented.** The instructions docs tell
  the user to create or edit the file manually; no generator command
  appears in them. This is "not documented," not confirmed absent.
- **Config locations:** User settings `~/.config/zed/settings.json` (macOS
  and Linux; Linux also honors `$XDG_CONFIG_HOME/zed/settings.json`),
  `%APPDATA%\Zed\settings.json` (Windows); project settings
  `.zed/settings.json` (also allowed in subdirectories), layered default →
  user → project; key bindings in `keymap.json`.

Sources:
- Zed docs — Instructions: https://zed.dev/docs/ai/instructions (verified 2026-12-30)
- Zed docs source — Configuring Zed (the published `zed.dev/docs/configuring-zed` now redirects to the all-settings reference, which omits these paths): https://github.com/zed-industries/zed/blob/main/docs/src/configuring-zed.md (verified 2026-12-30)
- Zed docs — Worktree trust (Restricted Mode): https://zed.dev/docs/worktree-trust (verified 2026-12-30)
- Zed docs — Key bindings (`keymap.json`): https://zed.dev/docs/key-bindings (verified 2026-12-30)

## Kiro

- **Context file(s) & precedence:** Kiro's native mechanism is **steering
  files**: workspace `.kiro/steering/*.md` and global `~/.kiro/steering/`.
  Three foundation files (`product.md`, `tech.md`, `structure.md`) are
  included in every interaction by default. Inclusion is controlled by YAML
  frontmatter — `inclusion: always`, `inclusion: fileMatch` with
  `fileMatchPattern`, `inclusion: manual` (invoked as `#steering-file-name`),
  or `inclusion: auto` with `name`/`description`. **`AGENTS.md` is supported**
  as a steering source: same markdown, no inclusion modes, **always
  included**; place it in `~/.kiro/steering/` or the workspace root, and it is
  "also discovered in subdirectories". All steering scopes are "merged (not
  overridden)"; on a conflict "Kiro will prioritize the workspace steering
  instructions". **Kiro CLI V3 is the default for interactive chat** since 3.0
  (2026-11-03) and supports all four inclusion modes; a local headless run
  stays on V2 unless told otherwise, and V1/V2 load only `always` files
  automatically. **Workspace trust:** until a workspace is trusted Kiro loads
  none of its steering files, agents, MCP configuration or skills; V1, V2 and
  non-interactive runs are not gated unless `--workspace-trust=untrusted` is
  passed. **Two official pages still contradict each other** on custom agents,
  so neither claim is safe alone: the steering page says steering files are
  **not** automatically included (list `file://.kiro/steering/**/*.md` in
  `resources`), the configuration reference says custom agents "inherit
  default resources (steering files, skills, and `AGENTS.md`)" unless
  `chat.disableInheritingDefaultResources` is set.
- **Import syntax:** Yes — `#[[file:relative/path/to/file.ext]]` embeds a live
  workspace file; the IDE and CLI V3 also take a line, a line range and
  `#[[folder:path]]`. It works inside `AGENTS.md` too, relative to the folder
  that holds the file.
- **Adapter rule:** `native` — Kiro reads `AGENTS.md` directly as a
  steering source; no adapter file is needed.
- **Native init command:** **No `/init`**, but the CLI's `/code summary`
  ("Interactive documentation generation") can write an `AGENTS.md`: "Choose
  output format: AGENTS.md, README.md, or CONTRIBUTING.md." What it does to an
  existing `AGENTS.md` is **not documented**. The IDE's **Generate Steering
  Docs** button creates the three foundation files in `.kiro/steering/`, not
  `AGENTS.md`.
- **Config locations:** Global scope under `~/.kiro/`: `settings/mcp.json`,
  `settings/permissions.yaml`, `settings/cli.json`, `agents/`, `steering/`,
  `skills/`, `hooks/`, `powers/`. Project scope under `.kiro/`:
  `settings/mcp.json`, `agents/`, `steering/`, `skills/`, `hooks/`, `specs/`;
  workspace CLI overrides in `.kiro/settings/cli.json`; project-scope
  permissions live per user outside the repo, at
  `~/.kiro/workspace-roots/<hash>/permissions.yaml`. **Agent > Project >
  Global** applies to MCP servers; for permissions a **deny wins at any
  scope**. `KIRO_HOME` redirects the global `~/.kiro` directory. In a V3
  session `/config` shows the configuration in use.

Sources:
- Kiro docs — Steering (inclusion modes per CLI version, `AGENTS.md`, file references): https://kiro.dev/docs/steering/ (verified 2026-12-30)
- Kiro docs — Custom agent configuration reference (default resources inherited): https://kiro.dev/docs/custom-agents/configuration-reference/ (verified 2026-12-30)
- Kiro changelog — CLI 3.0 (V3 default): https://kiro.dev/changelog/cli/3-0/ (verified 2026-12-30)
- Kiro docs — Agent harness (which runs use V3 or V2): https://kiro.dev/docs/cli/agent-harness/ (verified 2026-12-30)
- Kiro docs — Permissions (workspace trust): https://kiro.dev/docs/permissions/ (verified 2026-12-30)
- Kiro docs — Code intelligence (`/code summary`): https://kiro.dev/docs/tools/code-intelligence/ (verified 2026-12-30)
- Kiro docs — Configuration scopes (merge table, workspace-roots permissions, `/config`): https://kiro.dev/docs/configuration/ (verified 2026-12-30)
- Kiro docs — Settings reference (workspace `.kiro/settings/cli.json`): https://kiro.dev/docs/reference/settings/ (verified 2026-12-30)
- Kiro docs — Slash commands (no `/init`): https://kiro.dev/docs/reference/slash-commands/ (verified 2026-12-30)
- Kiro docs — MCP configuration: https://kiro.dev/docs/mcp/configuration/ (verified 2026-12-30)

## Kimi CLI

Moonshot AI's terminal agent is now **Kimi Code CLI**
(`MoonshotAI/kimi-code`). The Python `MoonshotAI/kimi-cli` repository is
archived ("no longer maintained"; existing installations "will stop
working"), and its release 1.52.0 (2026-09-22) turns a bare `kimi` into the
Kimi Code installer; `~/.kimi/` is read only to migrate from it. The fields
below describe Kimi Code.

- **Context file(s) & precedence:** Reads `AGENTS.md`. Global Kimi-specific
  instructions at `$KIMI_CODE_HOME/AGENTS.md` (default
  `~/.kimi-code/AGENTS.md`); generic cross-tool instructions at
  `~/.agents/AGENTS.md`; project instructions in `.kimi-code/AGENTS.md` or
  `AGENTS.md` under the project tree. The source reads them in that order —
  project files in each directory from the git root down to the working
  directory, lowercase `agents.md` also accepted — and joins them all, warning
  above a recommended 32 KiB total. It does not read `CLAUDE.md`, `GEMINI.md`
  or the old `.kimi/AGENTS.md`. A managed organization `AGENTS.md`
  (`/etc/kimi/code/` and the macOS and Windows equivalents) is appended after
  all of them. **Recorded gap:** whether an untrusted folder withholds the
  project `AGENTS.md`; the docs name only the project `mcp.json` and the
  permission rules in `local.toml` as gated by trust.
- **Import syntax:** No — "Kimi does not expand imports at all" (Kimi Code's
  own built-in `import-from-cc-codex` skill; the user docs do not mention
  imports).
- **Adapter rule:** `native` — Kimi Code reads `AGENTS.md` directly; no
  adapter file is needed.
- **Native init command:** Yes — `/init`, verbatim: "Analyze the current
  codebase and generate `AGENTS.md`". Its prompt writes the root
  `AGENTS.md` "replacing the file's previous content", after reading an
  existing one and carrying forward whatever is still accurate — so it
  rewrites this run's `AGENTS.md`.
- **Config locations:** One user-level `~/.kimi-code/config.toml` (terminal UI
  preferences in a companion `tui.toml`); "The CLI currently reads a single
  user-level config file and has no project-level config file mechanism." One
  narrow exception: the config-files page documents
  `<project>/.kimi-code/local.toml`, whose permission rules are read only in a
  trusted workspace. `KIMI_CODE_HOME` relocates the whole data directory,
  including the global `AGENTS.md`; generic `~/.agents/` files stay in the
  real home. MCP servers are declared in `~/.kimi-code/mcp.json` or a
  project-local `.kimi-code/mcp.json` (trusted workspaces only), not in
  `config.toml`.

Sources:
- kimi-code docs — Agents (instruction files, `~/.agents/AGENTS.md`): https://github.com/MoonshotAI/kimi-code/blob/main/docs/en/customization/agents.md (verified 2026-12-30)
- kimi-code source — context.ts (load order, 32 KiB recommendation): https://github.com/MoonshotAI/kimi-code/blob/main/packages/agent-core-v2/src/agent/profile/context.ts (verified 2026-12-30)
- kimi-code docs — Slash commands (`/init`): https://github.com/MoonshotAI/kimi-code/blob/main/docs/en/reference/slash-commands.md (verified 2026-12-30)
- kimi-code source — `/init` prompt: https://github.com/MoonshotAI/kimi-code/blob/main/packages/agent-core-v2/src/features/sessionInit/profile/init.md (verified 2026-12-30)
- kimi-code source — built-in `import-from-cc-codex` skill (no import expansion): https://github.com/MoonshotAI/kimi-code/blob/main/packages/agent-core-v2/src/features/skill/catalog/builtin/import-from-cc-codex.md (verified 2026-12-30)
- kimi-code docs — Managed policy (organization `AGENTS.md`): https://github.com/MoonshotAI/kimi-code/blob/main/docs/en/configuration/managed-policy.md (verified 2026-12-30)
- kimi-code docs — MCP (workspace trust): https://github.com/MoonshotAI/kimi-code/blob/main/docs/en/customization/mcp.md (verified 2026-12-30)
- kimi-code docs — Config files (incl. project `local.toml`): https://github.com/MoonshotAI/kimi-code/blob/main/docs/en/configuration/config-files.md (verified 2026-12-30)
- kimi-code docs — Overrides (no project-level config): https://github.com/MoonshotAI/kimi-code/blob/main/docs/en/configuration/overrides.md (verified 2026-12-30)
- MoonshotAI/kimi-cli README and CHANGELOG (archived; 1.52.0 installs Kimi Code): https://github.com/MoonshotAI/kimi-cli (verified 2026-12-30)

## Amp

- **Context file(s) & precedence:** Reads `AGENTS.md` from the widest set of
  locations recorded here: the current working directory (or editor workspace
  roots) **and parent directories up to `$HOME`**; subtree `AGENTS.md` files,
  included when the agent accesses files in those directories; user config
  `$HOME/.config/amp/AGENTS.md` and `$HOME/.config/AGENTS.md`; and system-wide
  `/etc/ampcode/AGENTS.md`, `/Library/Application Support/ampcode/AGENTS.md`,
  `%ProgramData%\ampcode\AGENTS.md`. A personal **Global AGENTS.md** can also
  be edited in the web app (Settings → Instructions), and workspace admins can
  set a workspace-wide one that Amp includes before personal and repository
  guidance. Fallback, verbatim: "If no `AGENTS.md` exists in a directory, but
  a file named `AGENT.md` (without an `S`) or `CLAUDE.md` does exist, that
  file will be included." Independently of `AGENTS.md`, Amp "also includes
  Claude Code rules in `.claude/rules/` of the workspace root".
  `AMP_IGNORE_GUIDANCE_FILES` switches guidance files off by glob.
- **Import syntax:** Yes — `@`-mentions inside `AGENTS.md` support relative
  paths, `@~/some/path`, and globs such as `@doc/*.md`; "Absolute paths are
  not supported" (recorded as supported until 2026-12-30); `@`-mentions inside
  code blocks are ignored. An @-mentioned file with `globs` frontmatter is
  included only once Amp reads, edits or creates a matching file.
- **Adapter rule:** `native` — Amp reads `AGENTS.md` directly; no adapter
  file is needed.
- **Native init command:** **None documented.** "Amp offers to generate an
  `AGENTS.md` file for you if none exists" — an offer, not a command, and only
  where the file is missing. This is "not documented," not confirmed absent.
- **Config locations:** User settings `~/.config/amp/settings.json` or
  `.jsonc` (`%USERPROFILE%\.config\amp\...` on Windows); workspace
  `.amp/settings.json`/`.jsonc`, resolved to the nearest match searching
  upward to the repository root; `--settings-file <path>` for a custom file;
  enterprise managed settings at
  `/Library/Application Support/ampcode/managed-settings.json` (macOS),
  `/etc/ampcode/managed-settings.json` (Linux),
  `%ProgramData%\ampcode\managed-settings.json` (Windows), plus a server-side
  managed-settings document for workspaces that restrict members to a single
  workspace, which the local managed file takes precedence over. **Workspace
  settings override user settings**, except for a list of security keys (such
  as `amp.dangerouslyAllowAll`) that are ignored there; all keys use the
  `amp.` prefix.

Sources:
- Amp docs — AGENTS.md: https://ampcode.com/docs/customize/agents-md (verified 2026-12-30)
- Amp docs — CLI configuration: https://ampcode.com/docs/cli/settings (verified 2026-12-30)

## Goose

Goose moved from `block/goose` to `aaif-goose/goose` ("goose is part of the
Agentic AI Foundation (AAIF) at the Linux Foundation"); its docs are at
`goose-docs.ai`.

- **Context file(s) & precedence:** Default context filenames are **both**
  `AGENTS.md` and `.goosehints`: "By default, goose looks for both `AGENTS.md`
  and `.goosehints` at each level." Files load from the working directory **up
  to the repository root**, and goose additionally discovers hint files in
  nested subdirectories when it works there. Global hints live at
  `~/.config/goose/.goosehints` and apply to every session; when global and
  local conflict, **local wins**. The filename list is configurable with the
  `CONTEXT_FILE_NAMES` environment variable (a JSON array); its default is
  `[".goosehints", "AGENTS.md"]` in the source and the environment-variables
  reference (the hints guide states the reverse order). Both files at a level
  are loaded and joined in that order; which wins when they contradict is
  **not documented**. The source also reads a global `~/.agents/AGENTS.md`,
  which the docs omit.
- **Import syntax:** Yes — an `@` reference "Automatically includes the file
  content in goose's immediate context"; a plain path without `@` only points
  goose at a file to read when needed. In the source: relative paths only,
  inside the repository, three levels deep.
- **Adapter rule:** `native` — Goose reads `AGENTS.md` directly; no adapter
  file is needed.
- **Native init command:** **None.** The CLI command list contains no
  context-file generator; the similarly named `goose term init <SHELL>`
  only prints a shell integration script.
- **Config locations:** macOS/Linux: `~/.config/goose/config.yaml`
  (provider, model, extensions, general settings), `permission.yaml`,
  `secrets.yaml`, `permissions/tool_permissions.json`, `prompts/`. Windows:
  the same tree under `%APPDATA%\Block\goose\config\`. Precedence:
  environment variables, then config file settings, then defaults.

Sources:
- goose docs — Using goosehints: https://goose-docs.ai/docs/guides/context-engineering/using-goosehints/ (verified 2026-12-30)
- goose docs — Environment variables (`CONTEXT_FILE_NAMES` default): https://goose-docs.ai/docs/guides/environment-variables/ (verified 2026-12-30)
- aaif-goose/goose v1.64.0 — load_hints.rs (default list, `~/.agents/AGENTS.md`) and import_files.rs (`@` limits): https://github.com/aaif-goose/goose/blob/v1.64.0/crates/goose/src/hints/load_hints.rs and https://github.com/aaif-goose/goose/blob/v1.64.0/crates/goose/src/hints/import_files.rs (verified 2026-12-30)
- goose docs — Config files: https://goose-docs.ai/docs/guides/config-files/ (verified 2026-12-30)
- goose docs — CLI commands: https://goose-docs.ai/docs/guides/goose-cli-commands/ (verified 2026-12-30)
- aaif-goose/goose repository (AAIF membership; the docs sources above live under `documentation/docs/guides/`): https://github.com/aaif-goose/goose (verified 2026-12-30)

## ZCode

- **Context file(s) & precedence:** `AGENTS.md` and only `AGENTS.md`, from
  exactly two sources: the user global `~/.zcode/AGENTS.md` and the current
  workspace `AGENTS.md`. Verbatim: "When both exist, global instructions are
  concatenated first, then workspace instructions." The installed app (4.2.3)
  takes the first `AGENTS.md` found walking up from the workspace to the
  project root and cuts each file at 100 KiB. It does **not** merge multiple
  `AGENTS.md` files across directory levels, does **not** scan child
  directories, and does **not** choose rule files automatically by task type.
  Subagents inject both files too, except the built-in Explore
  (`injectAgentsMd: false` in a subagent's frontmatter opts out). Open tasks
  pick up an edited `AGENTS.md` only after `/reload`. `CLAUDE.md` is a
  **one-time onboarding migration source only**, never read at runtime.
- **Import syntax:** No — `@import`/`@include` expansion is explicitly not
  performed. ZCode is the load-bearing case for a canonical `AGENTS.md`
  that carries its own content rather than delegating to imports, since it
  expands none.
- **Adapter rule:** `native` — ZCode reads `AGENTS.md` directly (the only
  file it reads by itself); no adapter file is needed, and none is possible
  since ZCode has no import mechanism to adapt through.
- **Native init command:** Yes — `/init`, now on the commands page: "Create or
  update the workspace's AGENTS.md". Local inspection of ZCode 4.2.3
  (2026-12-30) shows its prompt edits an existing workspace-root `AGENTS.md`
  "instead of replacing it wholesale", creates one when absent, never writes
  `~/.zcode/AGENTS.md`, and stops if `.zcode/AGENTS.md` or `.agents/AGENTS.md`
  exists — so it edits this run's `AGENTS.md`.
- **Config locations:** Two user-scope files:
  `~/.zcode/v2/provider_config.json` holds what the settings page writes
  (providers and models; it was `config.json` in 3.14.3), and
  `~/.zcode/cli/config.json` holds MCP servers, hooks and plugin state (from
  the guide bundled with the app). Workspace equivalent:
  `<project root>/.zcode/config.json`. Custom commands are `.md` files under
  `~/.zcode/commands` (user) or the project directory (workspace).
  `.agents/mcp.json` (standard `mcpServers` shape) is a fallback only, used
  solely when no MCP server is configured in a `.zcode` config file at the
  same scope. A workspace MCP server connects only after the user trusts it.
  When a project and the user define a server of the same name, the vendor
  contradicts itself: the docs say "Workspace wins for duplicate names", the
  guide bundled in 4.2.3 says "user overrides workspace".

Sources:
- ZCode docs — AGENTS.md: https://zcode.z.ai/en/docs/agents (verified 2026-12-30)
- ZCode docs — Subagents (`injectAgentsMd`; Explore does not inject): https://zcode.z.ai/en/docs/subagents (verified 2026-12-30)
- ZCode docs — Commands (`/init`, `/reload`): https://zcode.z.ai/en/docs/commands (verified 2026-12-30)
- ZCode docs — Configuration: https://zcode.z.ai/en/docs/configuration (verified 2026-12-30)
- ZCode docs — MCP servers: https://zcode.z.ai/en/docs/mcp-services (verified 2026-12-30)
- Local inspection — ZCode 4.2.3 app bundle,
  `Contents/Resources/glm/zcode.cjs` (`/init` prompt, `AGENTS.md` lookup) and
  the bundled `zcode-configuration-guide` skill (config files, MCP
  precedence); not a public URL (verified 2026-12-30)

## Antigravity

Google's agentic development platform, documented per product: the
Antigravity App (the former "2.0" desktop app), the Antigravity CLI, and the
Antigravity IDE. Its changelog has one tab per product — cite the tab with
the version.

- **Context file(s) & precedence:** Reads **both** `AGENTS.md` and
  `GEMINI.md`, plus rule files in `.agents/rules/`, "in your workspace folder
  and in any parent folder up to the repository root". It "doesn't load rules
  from subfolders below the workspace folder, even when the agent reads or
  edits files there" — a nested `AGENTS.md` is invisible when the repository
  root is opened. "Rules are cumulative, not replacement-based: Antigravity
  combines every rule it finds"; which file wins when two conflict is **not
  documented**. Global: `~/.gemini/AGENTS.md`, `~/.gemini/GEMINI.md`,
  `~/.gemini/config/AGENTS.md`, `~/.gemini/config/GEMINI.md` and
  `~/.gemini/config/rules/*.md` (the IDE does not read the two `config/*.md`
  files). A single rule file, `AGENTS.md` included, is **truncated above
  24,000 bytes**, and all always-on rules share a 20,000-token budget beyond
  which the largest become pointers. Files in `.agents/rules` (legacy
  `.agent/rules`) must declare a `trigger` (`always_on`, `model_decision`,
  `glob`, `manual`), otherwise Antigravity "silently discards the rule";
  `AGENTS.md` and `GEMINI.md` need none. Workspace trust in the App does not
  block `AGENTS.md`; the CLI has its own startup trust prompt. Markdown
  Workflows are deprecated but "keep working for now" (the 2026-11-01
  retirement recorded here earlier is gone from the docs).
- **Import syntax:** Yes, but **not** a plain `@path`: `@[label](path)`
  "Splices the target file's contents directly into the rule", while
  `@filename` "Doesn't inline file contents" and only gives the agent a path.
  Both work in `AGENTS.md`, `GEMINI.md` and rule files, relative to the file
  that holds them. (Recorded as inlining `@path` until 2026-12-30, from the
  v2.11.0 changelog; when it changed is not recorded there.)
- **Adapter rule:** `native` — Antigravity reads `AGENTS.md` directly; no
  adapter file is needed. When Gemini CLI is also selected, Antigravity loads
  its `GEMINI.md` adapter too, where the `@AGENTS.md` line is only a pointer.
- **Native init command:** **None.** No `/init` or context-file generator
  appears among the documented slash commands or in the CLI reference. The
  closest mechanism is `/learn`, which turns session feedback into rules or
  skills. This is "not documented," not confirmed absent.
- **Config locations:** Global MCP servers at
  `~/.gemini/config/mcp_config.json`; workspace MCP at
  `.agents/mcp_config.json`. Custom agents in `~/.gemini/config/agents/` and
  `.agents/agents/`. Skills in `.agents/skills/` (legacy `.agent/skills/`),
  `~/.gemini/config/skills/` and `~/.agents/skills/`; the CLI also reads
  `~/.gemini/antigravity-cli/skills/` and `~/.gemini/skills/`. CLI settings at
  `~/.gemini/antigravity-cli/settings.json`. `skills.json`, `rules.json`,
  `agents.json` and `plugins.json` manifests are read from `.agents/` folders
  and `~/.gemini/config/`.

Sources:
- Antigravity docs — Rules (locations, `@[label](path)`, limits; replaces `/docs/rules-workflows/`): https://antigravity.google/docs/rules/ (verified 2026-12-30)
- Antigravity docs — Customization discovery (cumulative rules, skills paths, manifests): https://antigravity.google/docs/customization-discovery/ (verified 2026-12-30)
- Antigravity docs — Workspace trust: https://antigravity.google/docs/workspace-trust/ (verified 2026-12-30)
- Antigravity docs — Migration from Gemini CLI: https://antigravity.google/docs/cli/gcli-migration/ (verified 2026-12-30)
- Antigravity docs — CLI best practices (`GEMINI.md` or `AGENTS.md` at the workspace root): https://antigravity.google/docs/cli/best-practices/ (verified 2026-12-30)
- Antigravity docs — Workflows (deprecated, still working): https://antigravity.google/docs/ide/workflows/ (verified 2026-12-30)
- Antigravity docs — Workflows to Skills migration: https://antigravity.google/docs/migration/workflows-to-skills/ (verified 2026-12-30)
- Antigravity changelog (App tab v2.11.0 `@path` entry): https://antigravity.google/docs/changelog/ (verified 2026-12-30)
- Antigravity docs — Slash commands: https://antigravity.google/docs/slash-commands/ (verified 2026-12-30)
- Antigravity docs — Settings (CLI `settings.json`): https://antigravity.google/docs/settings/ (verified 2026-12-30)

## GitHub Copilot

Three surfaces read instructions differently: **Copilot CLI**, **Copilot in
VS Code**, and the **Copilot cloud agent** on github.com (formerly "coding
agent"; the old URLs redirect).

- **Context file(s) & precedence:** `AGENTS.md` is read by default on all
  three. **CLI:** loads "simultaneously (all are merged)" `AGENTS.md`,
  `CLAUDE.md` (also `.claude/CLAUDE.md`), `GEMINI.md`,
  `.github/copilot-instructions.md`,
  `.github/instructions/**/*.instructions.md` and `.claude/rules/**/*.md`
  (applied where `applyTo` or `paths` matches), plus
  `$HOME/.copilot/copilot-instructions.md`, `$HOME/.copilot/instructions/` and
  `COPILOT_CUSTOM_INSTRUCTIONS_DIRS`. The how-to page finds repository files
  at the repository root, the working directory, the directories between, and
  those in the path of a file being worked on; the reference table says "In
  Git root and cwd". It removes duplicate copies of identical files but "does
  not define a general precedence order". **VS Code:** the **Copilot harness**
  is the default since 1.143. It "Discovers `AGENTS.md` at the repository
  root, working directory, intermediate directories, and along paths to files
  it works with", together with `.github/copilot-instructions.md` and
  `.github/instructions/**/*.instructions.md`, "without a general precedence
  order"; for other formats such as `CLAUDE.md` its page points to the Copilot
  CLI locations above. The older **Local harness** is deprecated and "will be
  removed in February 2027"; only there do the `chat.*` settings apply: root
  `AGENTS.md` (`chat.useAgentsMdFile`, default `true`), nested ones with
  `chat.useNestedAgentsMdFiles` (default `false`), `CLAUDE.md`
  (`chat.useClaudeMdFile`, default `true`). **Cloud agent:** `**/AGENTS.md`
  ("the nearest `AGENTS.md` file in the directory tree will take precedence"),
  `.github/copilot-instructions.md`,
  `.github/instructions/**/*.instructions.md`, and "Alternatively ... a single
  `CLAUDE.md` or `GEMINI.md` file stored in the root". In Copilot Chat on
  GitHub.com personal instructions rank above repository ones and those above
  organization ones, but "all relevant instructions are provided".
- **Import syntax:** **CLI:** yes — "In `.github/copilot-instructions.md`,
  `AGENTS.md`, or `CLAUDE.md`, use `@` followed by a relative path to include
  another file" (recursive; referenced files stay inside the repository);
  "File references are not expanded in `GEMINI.md` or `*.instructions.md`
  files". **VS Code:** "Other harnesses use their native inclusion
  mechanisms", with a link to the CLI's `@` section; the Local harness follows
  Markdown links only with `chat.includeReferencedInstructions` (default
  `false`). **Cloud agent:** not documented.
- **Adapter rule:** `native` — a root `AGENTS.md` reaches all three surfaces;
  no adapter file is needed. Do not also write
  `.github/copilot-instructions.md`: every surface loads both. When Claude
  Code or Gemini CLI is also selected, their adapters reach Copilot too — the
  CLI loads `CLAUDE.md` and `GEMINI.md`, and VS Code's page refers to the
  CLI's locations — and the CLI expands the `@AGENTS.md` inside `CLAUDE.md`,
  so it can load `AGENTS.md` twice (its documented de-duplication covers
  identical files only).
- **Native init command:** **CLI:** `copilot init` ("Initialize Copilot custom
  instructions for this repository.") and `/init` write or update
  `.github/copilot-instructions.md`, not `AGENTS.md`; "If the file already
  exists, Copilot suggests improvements which you can choose to apply or
  reject." **VS Code:** the docs no longer list `/init`. The built-in `init`
  skill, which prefers `AGENTS.md` and says "If the user already has one of
  these files, update it instead of creating a new one", is registered for
  Local-harness sessions only (source); what `/init` does in the default
  Copilot harness is **not documented**. **Cloud agent:** no command; an
  onboarding prompt has Copilot open a draft pull request that writes
  `.github/copilot-instructions.md`.
- **Config locations:** **CLI:** `~/.copilot` (`COPILOT_HOME` replaces the
  whole path) holds `settings.json` and `mcp-config.json`; repository settings
  in `.github/copilot/settings.json`, personal overrides in
  `.github/copilot/settings.local.json`; project MCP servers in `.mcp.json` or
  `.github/mcp.json` take precedence over user-level ones of the same name and
  need a trusted folder. **VS Code:** user `settings.json` and workspace
  `.vscode/settings.json`; new MCP configuration goes in the workspace-root
  `.mcp.json` or the user `mcp-config.json`, "not `.vscode/mcp.json`" (the
  Local format). **Cloud agent:** `.github/workflows/copilot-setup-steps.yml`
  (a single `copilot-setup-steps` job; it runs only from the default branch)
  and repository **Settings → Copilot** (MCP servers, cloud agent settings).

Sources:
- GitHub Docs — Adding custom instructions for Copilot CLI (locations, merging, `@` imports): https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-custom-instructions (verified 2026-12-30)
- GitHub Docs — Copilot CLI command reference (merged locations, `copilot init` and `/init`, settings files): https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference (verified 2026-12-30)
- GitHub Docs — Copilot CLI configuration directory (`~/.copilot`, `COPILOT_HOME`, `mcp-config.json`): https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-config-dir-reference (verified 2026-12-30)
- GitHub Docs — Adding repository custom instructions (cloud agent: nearest `AGENTS.md`, root `CLAUDE.md`/`GEMINI.md`, generation PR): https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/add-custom-instructions/add-repository-instructions (verified 2026-12-30)
- GitHub Docs — Custom instructions for GitHub Copilot (personal > repository > organization in Copilot Chat): https://docs.github.com/en/copilot/concepts/prompting-and-context/custom-instructions (verified 2026-12-30)
- GitHub Docs — Customize the cloud agent environment (`copilot-setup-steps.yml`): https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/customize-the-agent-environment (verified 2026-12-30)
- VS Code docs — Custom instructions reference (what each harness discovers): https://code.visualstudio.com/docs/agents/reference/custom-instructions-reference (verified 2026-12-30)
- VS Code docs — Agent harnesses (Local deprecated) and release notes 1.143 (Copilot harness default): https://code.visualstudio.com/docs/agents/run/agent-harnesses and https://code.visualstudio.com/updates/v1_143 (verified 2026-12-30)
- VS Code docs — MCP configuration reference: https://code.visualstudio.com/docs/agents/reference/mcp-configuration (verified 2026-12-30)
- VS Code docs — AI settings reference (`chat.*` instruction settings, Local harness only): https://code.visualstudio.com/docs/agents/reference/ai-settings (verified 2026-12-30)
- VS Code docs — Custom instructions: https://code.visualstudio.com/docs/agent-customization/custom-instructions (verified 2026-12-30)
- VS Code docs — AI features cheat sheet (no longer lists `/init`): https://code.visualstudio.com/docs/agents/reference/ai-features-cheat-sheet (verified 2026-12-30)
- microsoft/vscode — built-in `init` skill and its registration for `local` sessions: https://github.com/microsoft/vscode/blob/main/extensions/copilot/assets/prompts/skills/init/SKILL.md and https://github.com/microsoft/vscode/blob/main/extensions/copilot/package.json (verified 2026-12-30)

## Devin

Cognition's agent, formerly **Windsurf**: "Windsurf is now Devin Desktop"
(Devin Desktop changelog v3.0.12, 2026-06-02), and v3.9.19 (2026-09-08):
"Cascade has been removed. Devin Local is now the only agent available in
Devin Desktop." Devin Local "shares its agent harness with Devin CLI", and
"every customization uses the Devin CLI format and discovery", so one entry
covers **Devin CLI** and **Devin Desktop**; the cloud Devin also reads
`AGENTS.md`. Official docs moved to `docs.devin.ai` (`docs.windsurf.com`
redirects there).

- **Context file(s) & precedence:** "Devin CLI reads this file automatically"
  — `AGENTS.md` at the project root. It also reads `AGENTS.local.md`
  (personal, gitignored), `AGENT.md`, `.windsurfrules` and `CLAUDE.md`: "All
  of these are treated identically — their contents are loaded as always-on
  rules." Root files load at session start; subdirectory ones load when the
  agent accesses files there (nested and lowercase `agents.md` files since CLI
  v3000.4.16). Global rules: `~/.config/devin/AGENTS.md`
  (`%APPDATA%\devin\AGENTS.md` on Windows, `AGENT.md` also accepted) and
  `~/.claude/CLAUDE.md`, loaded together with project rules. Rule directories
  are read too: `.devin/rules/*.md`, `.windsurf/rules/` and `.cursor/rules/`,
  and `.devin/global_rules.md` (instead of `.windsurf/global_rules.md` when
  both exist). Which file wins when rules conflict — same directory, root vs
  nested, global vs project — is not documented. A project's
  `.claude/CLAUDE.md` loads too since CLI v3000.18.2. Each always-on rule file
  is capped at 32 KiB and truncated with a hint (CLI changelog); the cloud
  Devin reads up to 64 KiB of each rule. Setting
  `read_config_from.agents_standard` or `read_config_from.claude` (both
  default `true`) to `false` stops the `AGENTS.md` family or `CLAUDE.md`
  loading — the `claude` key also drops Claude Code skills, MCP servers and
  hooks.
- **Import syntax:** **Not documented** — no `@path` or include syntax for
  rule files appears in the docs; "Controlling Imports" there means which
  other tools' formats are read. Whether an `@AGENTS.md` inside a `CLAUDE.md`
  is expanded is documented for one case only: in cloud sessions on Perforce
  outposts Devin "doesn't expand its `@imports`".
- **Adapter rule:** `native` — Devin reads `AGENTS.md` directly; no adapter
  file is needed. When Claude Code is also selected, Devin loads its
  `CLAUDE.md` adapter too, as another always-on rule.
- **Native init command:** **None documented.** The CLI command reference
  lists no `/init`; `devin rules` only lists, shows and locates rules
  (`list`, `show <name>`, `paths`). This is "not documented," not
  confirmed absent.
- **Config locations:** User `~/.config/devin/config.json`
  (`%APPDATA%\devin\config.json`); project `.devin/config.json` and a
  git-excluded `.devin/config.local.json` accept only `permissions`,
  `read_config_from`, `hooks` and `devin.org_id`. "The precedence order
  depends on the setting", highest first: `permissions` Organization/Team →
  session and user → project-local → project; MCP servers Organization/Team →
  project-local → project → user; `read_config_from` user → project →
  project-local (the CLI changelog, v3000.11.92, says instead that the project
  file holds even against the user's); hooks from every level all run. MCP
  servers in `~/.config/devin/mcp_config.json`, `.devin/mcp_config.json` and
  `.devin/mcp_config.local.json` (moved out of `config.json` in CLI
  v3000.3.22). Devin Desktop keeps editor settings in its own `User/` folder
  under `~/Library/Application Support/Devin/`, `%APPDATA%\Devin\` or
  `~/.config/Devin/`.

Sources:
- Devin docs — Rules & AGENTS.md (file list, "treated identically", global rules, `.devin/` rules, other tools' rules): https://docs.devin.ai/cli/extensibility/rules (verified 2026-12-30)
- Devin docs — Configuration import (`read_config_from` keys and defaults): https://docs.devin.ai/cli/reference/configuration/read-config-from (verified 2026-12-30)
- Devin docs — Configuration precedence: https://docs.devin.ai/cli/reference/configuration/global-vs-local (verified 2026-12-30)
- Devin docs — Commands & flags (no `/init`; `devin rules`): https://docs.devin.ai/cli/reference/commands (verified 2026-12-30)
- Devin CLI changelog (stable) — v3000.4.16 nested `AGENTS.md`; 32 KiB rule cap; v3000.3.22 MCP files: https://docs.devin.ai/cli/changelog/stable (verified 2026-12-30)
- Devin docs — Devin Local customizations (harness and discovery shared with Devin CLI): https://docs.devin.ai/desktop/devin-local/customizations (verified 2026-12-30)
- Devin Desktop changelog (v3.0.12 rename; v3.9.19 Cascade removed): https://docs.devin.ai/desktop/changelog (verified 2026-12-30)
- Devin Desktop FAQ (editor settings paths): https://docs.devin.ai/desktop/devin-desktop-faq (verified 2026-12-30)
- Devin docs — AGENTS.md for the cloud Devin (64 KiB per rule; imports on outposts): https://docs.devin.ai/onboard-devin/agents-md (verified 2026-12-30)

## Fallback rule

Use this decision procedure for any agent not covered by the 14 sections
above, after researching it live from its official documentation — at most
**four fetches per agent** (the docs entry point, the context-file page,
the configuration page, one more for whatever is still missing); a field
still unresolved after that is recorded as "not documented" in the format
above, and if the adapter rule itself is still undecidable the run asks the
user (SKILL.md `## Edge cases`, "An agent research cannot resolve"):

1. If the agent reads `AGENTS.md` directly at session start in its default
   configuration → **`native`**. No adapter file is needed. Two limits: a
   configurable context-file list counts only when its default already
   includes `AGENTS.md` (Gemini CLI's does not); and when that direct reading
   is switched off by conditions the agent's own native file is not subject to
   — the mere presence of that native file (Claude Code), a feature flag, a
   provider — use step 2 whenever the agent's own file can import, because an
   import reaches the agent where direct reading does not. A condition that
   blocks every project file alike (Codex ignores all project instructions in
   a project marked untrusted) does not count.
2. Else, if the agent's own native context file supports importing or
   including another file (an `@path` mention or similar include mechanism) →
   **`import-adapter`**. Instantiate `assets/adapter-template.md` as the
   agent's native file: the import line uses that agent's documented syntax
   verbatim, with any agent-specific additions below the import, each labeled
   with the agent's name.
3. Else — the agent has neither native `AGENTS.md` reading nor an import
   mechanism — → **`full-copy`**. Generate the agent's native context file
   as a full copy of `AGENTS.md`'s content, with this provenance header at
   the top of the generated file:

   ```
   <!-- Generated from AGENTS.md — do not edit; regenerate instead -->
   ```

   Note in the skill's final report to the user that this agent received a
   generated full copy rather than a live adapter, so edits to `AGENTS.md`
   will not propagate automatically and the file must be regenerated by
   re-running this skill (or manually) after any change.

None of the 14 agents in this matrix need the `full-copy` rule as of
2026-12-30 — Kiro and Antigravity, the two agents that looked like candidates
for it, both turned out to read `AGENTS.md` natively (see their sections
above). Keep this rule for agents outside the current target list.
