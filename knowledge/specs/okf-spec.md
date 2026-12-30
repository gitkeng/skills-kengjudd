---
type: Spec Summary
title: OKF (Open Knowledge Format) specification
description: >
  Summary of the OKF 0.3 spec that governs this repo's knowledge/ bundle:
  where the canonical spec lives now, structure, frontmatter fields, trust
  and lifecycle model, path resolution, conformance rules, the 0.2 -> 0.3
  changes, and the procedure for detecting spec updates and relocations.
spec_version: "0.3"
tags:
  - okf
  - knowledge-format
  - spec
  - frontmatter
  - conformance
sources:
  - id: spec
    resource: https://raw.githubusercontent.com/open-knowledge-format/open-knowledge-format/main/SPEC.md
    title: OKF SPEC.md (canonical, raw; read in full 2026-12-30 at commit 527e81aff559)
  - id: repo
    resource: https://github.com/open-knowledge-format/open-knowledge-format
    title: Canonical OKF repository
  - id: moved
    resource: https://github.com/GoogleCloudPlatform/open-knowledge-format/commit/8a8ff87bfd3847c34c9ddd4fbfd9296be2aee4a3
    title: "Google's deprecation commit of the former canonical repository (2026-11-18)"
  - id: commits
    resource: https://api.github.com/repos/open-knowledge-format/open-knowledge-format/commits?path=SPEC.md
    title: SPEC.md commit history API (update checking)
  - id: migration
    resource: https://github.com/open-knowledge-format/open-knowledge-format/blob/main/skills/okf-generate/references/migration.md
    title: "Official migration steps to v0.3 (okf-generate skill)"
  - id: okf-md
    resource: https://okf.md/about/
    title: "okf.md, About (independent reference site; defers to the official repository)"
  - id: snapshot
    resource: https://raw.githubusercontent.com/GoogleCloudPlatform/knowledge-catalog/main/okf/README.md
    title: Notice on the first frozen snapshot
generated:
  by: claude-code/claude-opus-5-6
  at: "2026-12-30T03:50:00Z"
status: stable
---

# OKF (Open Knowledge Format) specification

OKF represents knowledge as a directory of Markdown files with YAML
frontmatter: no schema registry, no central authority, no required tooling.
This repo's `knowledge/` directory is an OKF bundle and must conform to the
rules below. Section numbers refer to SPEC.md v0.3.[^spec]

## Canonical location and version

- **Canonical repo:** `github.com/open-knowledge-format/open-knowledge-format`,
  `SPEC.md` at the root of `main`.[^repo]
- **Current version: 0.3**, declared as `**Version 0.3**` near the top of
  SPEC.md. The v0.3 text landed 2026-10-23; SPEC.md last changed 2026-11-18
  (commit `527e81aff559`).[^commits] There are no git tags or releases; the
  version line is the only version source.
- **Frozen copies: never cite as current.** The spec has moved twice:
  1. `GoogleCloudPlatform/knowledge-catalog/okf/`, a snapshot whose notice
     still points at the second home;[^snapshot]
  2. `GoogleCloudPlatform/open-knowledge-format`, deprecated 2026-11-18 and
     stuck at 0.2; its notice names the current home.[^moved]
- **`okf.md` is not the spec.** It is an independent reference site which says
  that when it and the official repository disagree, the repository
  wins.[^okf-md] It is a useful news source for new versions.

## Bundle structure (§3)

- A bundle is a directory tree of `.md` files; no folder names are prescribed.
- **Reserved at any level:** `index.md` (listing) and `log.md` (history).
- **A concept** is a non-reserved `.md` file with frontmatter and a non-empty
  `type`. A `.md` file without them is *not a concept*: consumers skip it,
  validators should warn, and the bundle stays conformant. This repo is
  stricter: every non-reserved file under `knowledge/` must be a concept.
- Non-`.md` files are assets; names starting with `.` are outside the bundle.

### index.md (§8)

- Body: `# Section` headings followed by `* [Title](path) - description`.
- Below the root it has no frontmatter. The **bundle-root** index MAY carry
  `okf_version` (quoted), `title`, `description` (scope, and when to use the
  bundle), `license`, and extension keys. A producer that regenerates the
  index MUST keep that frontmatter.

### log.md (§9)

- `## YYYY-MM-DD` headings, newest first; entries are prose; **no
  frontmatter** (v0.2 was silent on this).

## Frontmatter

- YAML 1.2 mapping between two lines that are exactly `---`; no duplicate
  keys; quote values that look like numbers or booleans; do not re-serialize
  values you did not change; keep keys you do not know (§4).
- **A plain scalar must not contain `: `**: quote such a title. Six
  documents in this bundle broke this rule unnoticed until 2026-12-30.
- **Required:** `type` only. **Optional:** `title`, `description`,
  `resource`, `tags` (a list; a scalar is one tag, never split at commas).
- **Extension keys** are allowed at any level. Future OKF versions will never
  define a key that starts with `x-`, so producers SHOULD name their own keys
  `x-<producer>-<name>` (§4.1).

### Timestamps (§5)

`generated.at`, `verified[].at`, `stale_after`, `sources[].last_modified` and
`usage_window` take one of two RFC 3339 forms: a date-time **with offset**, or
a date only (start of that day, UTC). Use the date-time form for
`generated.at` and `verified[].at`, because consumers compare them.

### Provenance: `sources` (§5.1)

Each entry requires `resource`: a URL, a path in the bundle, or a scope
descriptor that is not a path. Optional: `id`, `title`, `author` (an actor),
`usage_count`, `last_modified`. A footnote whose label is a `sources[].id`
attributes one claim.

### Trust: `generated` and `verified` (§5.2, §5.3)

- `generated: { by, at }`; `at` is the last **meaningful** change to the
  content, not a format or link repair.
- `verified`: a list of `{ by, at }`, both required in each event.
- An event is **current** only when its `at` >= `generated.at`. Tiers come
  from current events only: none = *unverified*, non-human only =
  *machine-confirmed*, any `human:<id>` = *human-reviewed*. Rewriting a
  concept therefore drops an earlier human review until a human confirms it
  again.

### Lifecycle (§5.4, §5.5)

- `status`: `draft | stable | deprecated`; absent means `stable`; an unknown
  value is not stable.
- `superseded_by`: path to the replacement, meaningful only with
  `status: deprecated`. Retire or move a concept by leaving a short
  deprecated file at the old path.
- `stale_after`: stale means "check again", not "false". Omit it when no
  review date is known.

### Actors (§7)

`<producer>/<version>` for agents and tools; `<scheme>:<id>` otherwise, with
`human:`, `team:` and `process:` defined. Only `human:` gives the
human-reviewed tier.

## Links and paths (§6)

One rule for links and path fields: a URI scheme means a URL; a leading `/`
resolves from the bundle root; anything else resolves from the directory of
the file that carries it. Both in-bundle forms are equally valid (v0.2
recommended `/`). A value that resolves **outside the bundle root** is
external: consumers must not read it from the local file system. Paths are
case-sensitive and percent-encoded. Broken links are allowed.

## Attested computations (§10)

`type: Attested Computation` carries `runtime` (required), `parameters`,
`computation`, `executor` and `attester`. This bundle has none.

## Conformance (§11)

1. Every frontmatter block in a `.md` file parses as a YAML mapping.
2. `index.md` and `log.md` follow §8 and §9 when present.

Consumers must not reject a bundle for missing optional fields, unknown
types or keys, broken links, or a missing index.

## v0.2 to v0.3

Breaking, both in how a consumer reads a value (§13.1):

- a path field without a leading `/` resolves from its own file, not from the
  bundle root (fallback allowed for bundles declaring 0.2 or earlier);
- only current verification events count for the trust tier.

Added: `superseded_by`, root-index `title` / `description` / `license`, the
`x-` extension prefix. Clarified: files without `type`, date-only timestamps,
no frontmatter in `log.md`.

Before 1.0 a **minor version may be breaking** (§12); under v0.2 only a major
could be. Read §13 on every bump.

Migration steps[^migration]: declare the new `okf_version`; add `title` and
`description` to the root index; put `/` on path fields that were written
from the root; strip `log.md` frontmatter; turn scalar `tags` into lists; add
`superseded_by` where a replacement exists; add offsets to date-times; then
list the concepts whose verifications are older than `generated.at`.

v0.1 documents: `timestamp` became `generated.at`, and the `# Citations` body
list became `sources` (Appendix B).

## Checking for spec updates

`scripts/check-spec-versions.sh` compares the canonical `**Version X.Y**`
line with this file's `spec_version:` key: 0 = current, 1 = drift, 2 = error.

**A version check against a frozen copy always passes.** From 2026-11-18 to
2026-12-30 the script read the deprecated repository, saw 0.2, and reported
"OK", so 0.3 went unnoticed. The script now also exits 1 when a deprecation
notice stands above the version line. A move without a notice would still be
missed; when a new version is reported elsewhere, check the URL first.

On drift, before other work on `knowledge/` (CLAUDE.md rule 5): read the new
SPEC.md, update this file (content and `spec_version`), migrate the bundle
including `okf_version` in the root index, and log it in `/log.md` and
`CHANGELOG.md`.

## How this repo applies OKF

- Bundle root `knowledge/`, history in [the log](/log.md). Every concept
  carries `type`, `title`, `description`, `tags`, `sources`, `generated` and
  `status`; types are limited to four values (CLAUDE.md).
- The keys `spec_version`, `spec_source_path` and `spec_source_commit` are
  extension keys without the `x-` prefix. They stay: the prefix is a SHOULD,
  and the freshness script greps them by name.
- Related: [Agent Skills](/specs/agent-skills-spec.md),
  [AGENTS.md](/specs/agents-md-standard.md),
  [Claude Code plugins](/specs/claude-code-plugins.md),
  [founding rationale](/decisions/2026-08-29-repo-design.md).

[^spec]: OKF SPEC.md v0.3
[^repo]: Canonical OKF repository
[^commits]: SPEC.md commit history
[^snapshot]: Notice on the first frozen snapshot
[^moved]: Google's deprecation commit
[^okf-md]: okf.md, About
[^migration]: Official migration steps
