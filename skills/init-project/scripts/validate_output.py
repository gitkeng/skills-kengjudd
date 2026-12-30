#!/usr/bin/env python3
"""Validate init-project output (or the skill itself) using Python 3.9 stdlib only.

Modes (see references/self-check.md):
  validate_output.py <target-root> --kb <kb-folder> [--plan <record>] [--phase kb]
                                                                         checks C1-C10
  validate_output.py --detect <target-root>                              Phase 0 state
  validate_output.py --probe-folder <target-root> <name>                 case-insensitive collision probe
  validate_output.py --self                                              maintainer gate on the skill

Prints failures only, one per line: <file>:<line>: <check>: <message>.
Exit 0 = pass, 1 = failures, 2 = usage or I/O error. Never touches the network.
"""

import argparse
import datetime as _dt
import os
import posixpath
import re
import sys
import urllib.parse
from pathlib import Path

# The OKF version this skill is written against, and where the spec lives.
# --self checks that the guide and the assets agree with both.
GUIDE_OKF = "0.3"
SPEC_URL = "https://raw.githubusercontent.com/open-knowledge-format/open-knowledge-format/main/SPEC.md"
RETIRED_SPEC = "raw.githubusercontent.com/GoogleCloudPlatform/"

SKILL_DIR = Path(__file__).resolve().parent.parent
START = "<!-- init-project:start -->"
END = "<!-- init-project:end -->"
K_START = "<!-- karpathy:start -->"
K_END = "<!-- karpathy:end -->"
FULL_COPY_HEADER = "<!-- Generated from AGENTS.md — do not edit; regenerate instead -->"
ALLOWED_COMMENTS = {START, END, K_START, K_END, FULL_COPY_HEADER}
TYPE_VOCAB = {"Spec Summary", "Reference", "Playbook", "Decision"}
STATUS_ENUM = {"draft", "stable", "deprecated"}
RESERVED = {"index.md", "log.md"}
SKIP_DIRS = {".git", "node_modules", ".init-project-backup"}
CONTEXT_FILES = ["AGENTS.md", "CLAUDE.md", "GEMINI.md"]
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DATETIME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[Tt](\d{2}:\d{2}:\d{2})(?:\.\d+)?([Zz]|[+-]\d{2}:\d{2})$")
SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
OUR_TAG_RE = re.compile(r"^\s*-\s+init-project\s*$|^tags:.*\binit-project\b", re.M)
CODE_SPAN_RE = re.compile(r"`[^`]*`")
TOKEN_RE = re.compile(r"<[^!>\n][^>\n]*>")
INDEX_BULLET_RE = re.compile(r"^\s*[*-]\s+\[[^\]]*\]\(([^)]+)\)")
LOG_SEED_RE = re.compile(r"^- (Initialized by the init-project skill:|init-project: run )")
RUN_KEYS_REQUIRED = [
    "init_project_version", "init_project_run_number", "init_project_started",
    "init_project_status", "init_project_phase", "init_project_web", "init_project_root",
    "init_project_agents", "init_project_task_types", "init_project_kb",
    "init_project_language", "init_project_karpathy", "init_project_write_plan",
    "init_project_answers",
]

LAPSED = "every verified entry is older than generated.at: readers see this concept as unverified (OKF 5.3)"

failures = []


def fail(path, line, check, msg):
    failures.append(f"{path}:{line}: {check}: {msg}")


def warn(path, line, check, msg):
    print(f"{path}:{line}: {check}: warning: {msg}", file=sys.stderr)


def read(path):
    return Path(path).read_text(encoding="utf-8").replace("\r\n", "\n")


# ---------------------------------------------------------------- frontmatter
class SubsetError(Exception):
    """Frontmatter this reader cannot read; it may still be valid YAML."""


class InvalidYaml(SubsetError):
    """Frontmatter no YAML parser would read the way it was meant."""


KEY_RE = re.compile(r"^([A-Za-z0-9_-]+(?: [A-Za-z0-9_-]+)*):(?:[ \t]+(.*))?$")


def scan(v):
    """Yield (index, char, depth) for the characters of v outside quotes."""
    quote = None
    depth = 0
    i = 0
    while i < len(v):
        c = v[i]
        if quote:
            if quote == '"' and c == "\\":
                i += 2
                continue
            if c == quote == "'" and v[i + 1:i + 2] == "'":
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "\"'" and (i == 0 or v[i - 1] in " \t,[{:"):
            quote = c
        else:
            if c in "[{":
                depth += 1
            elif c in "]}":
                depth -= 1
            yield i, c, depth
        i += 1


def strip_comment(v):
    v = v.strip()
    for i, c, _ in scan(v):
        if c == "#" and (i == 0 or v[i - 1] in " \t"):
            if i + 1 < len(v) and v[i + 1] not in " \t":
                raise InvalidYaml(f"' #' starts a comment, so the value is cut at {v[i:i + 20]!r}: quote it")
            return v[:i].rstrip()
    return v


def unquote(v):
    """The value of one scalar, already free of comments."""
    v = v.strip()
    if v[:1] in ('"', "'"):
        if len(v) < 2 or v[-1] != v[0]:
            raise SubsetError(f"quotes not closed at the end of the line: {v[:40]}")
        if v[0] == '"':
            return v[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        return v[1:-1].replace("''", "'")
    if v[:1] in ("@", "`", "%"):
        raise InvalidYaml(f"a plain value cannot start with {v[0]!r}: quote it")
    if v[:1] in ("&", "*", "!"):
        raise SubsetError(f"unsupported scalar form: {v[:40]}")
    if ": " in v or v.endswith(":"):
        raise InvalidYaml(f"a plain value cannot contain ': ': quote it ({v[:40]})")
    return v


def split_flow(v):
    parts, last = [], 0
    for i, c, depth in scan(v):
        if c == "," and depth == 0:
            parts.append(v[last:i])
            last = i + 1
    parts.append(v[last:])
    return [x.strip() for x in parts if x.strip()]


def parse_inline_map(v):
    if not v.endswith("}"):
        raise SubsetError("inline mapping not closed on its line")
    out = {}
    for part in split_flow(v[1:-1]):
        m = KEY_RE.match(part)
        if not m:
            raise SubsetError(f"inline mapping item outside subset: {part[:40]}")
        put(out, m.group(1), parse_value(m.group(2) or ""))
    return out


def parse_value(v):
    """A scalar, or a flow list / mapping."""
    v = strip_comment(v)
    if v.startswith("{"):
        return parse_inline_map(v)
    if v.startswith("["):
        if not v.endswith("]"):
            raise SubsetError("flow list not closed on its line")
        return [parse_value(x) for x in split_flow(v[1:-1])]
    return unquote(v)


def put(mapping, key, value):
    if key in mapping:
        raise InvalidYaml(f"duplicate key {key}")
    mapping[key] = value


def parse_frontmatter(text):
    """Return (dict, end_line) or raise SubsetError. dict is None when no frontmatter."""
    lines = text.split("\n")
    if not lines or lines[0] != "---":
        return None, 0
    try:
        end = next(i for i in range(1, len(lines)) if lines[i] == "---")
    except StopIteration:
        raise InvalidYaml("unterminated frontmatter")
    data = {}
    i = 1
    while i < end:
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        m = KEY_RE.match(line)
        if not m:
            raise SubsetError(f"unparseable line {i + 1}")
        key, rest = m.group(1), strip_comment(m.group(2) or "")
        i += 1
        if rest in (">", ">-", ">+", "|", "|-", "|+"):
            # block scalar: every following line indented deeper than the key
            parts = []
            while i < end and (lines[i].startswith(" ") or not lines[i].strip()):
                parts.append(lines[i].strip())
                i += 1
            joiner = " " if rest.startswith(">") else "\n"
            put(data, key, joiner.join(x for x in parts if x).strip())
            continue
        if rest:
            put(data, key, parse_value(rest))
            continue
        # block: list (indented or not) or one-level mapping
        items = None
        mapping = None
        while i < end and (lines[i].startswith((" ", "- ")) or not lines[i].strip()):
            l = lines[i]
            s = l.strip()
            i += 1
            if not s or s.startswith("#"):
                continue
            if s.startswith("- "):
                if mapping is not None:
                    raise SubsetError(f"list item inside mapping at line {i}")
                items = items if items is not None else []
                body = s[2:].strip()
                mm = None if body[0] in "\"'[{" else KEY_RE.match(body)
                if not mm:
                    if body[0] not in "\"'[{" and ": " in body:
                        raise SubsetError(f"list item outside subset at line {i}")
                    items.append(parse_value(body))
                    continue
                entry = {}
                put(entry, mm.group(1), parse_value(mm.group(2) or ""))
                indent = len(l) - len(l.lstrip())
                while i < end and lines[i].strip() and (len(lines[i]) - len(lines[i].lstrip())) > indent:
                    m2 = KEY_RE.match(lines[i].strip())
                    if not m2:
                        raise SubsetError(f"nested item outside subset at line {i + 1}")
                    put(entry, m2.group(1), parse_value(m2.group(2) or ""))
                    i += 1
                items.append(entry)
                continue
            mm = KEY_RE.match(s)
            if not mm:
                raise SubsetError(f"unparseable block line {i}")
            if items is not None:
                raise SubsetError(f"mapping line inside list at line {i}")
            value = parse_value(mm.group(2) or "")
            if value == "" or isinstance(value, (dict, list)):
                raise SubsetError(f"nesting deeper than one level at line {i}")
            mapping = mapping if mapping is not None else {}
            put(mapping, mm.group(1), value)
        put(data, key, items if items is not None else (mapping if mapping is not None else ""))
    return data, end + 1


# ---------------------------------------------------------------- helpers
def marker_form(text):
    """Return 'well-formed' | 'unmarked' | 'malformed: <why>'."""
    starts = ends = ks = ke = 0
    in_fence = False
    order = []
    for ln in text.split("\n"):
        if ln.strip().startswith("```"):
            in_fence = not in_fence
            continue
        s = ln.strip()
        if s in (START, END, K_START, K_END):
            if in_fence:
                return "malformed: marker inside a code fence"
            if s != ln.rstrip():
                return "malformed: marker not alone on its line"
            order.append(s)
            starts += s == START
            ends += s == END
            ks += s == K_START
            ke += s == K_END
        elif any(m in CODE_SPAN_RE.sub("", ln) for m in (START, END, K_START, K_END)):
            return "malformed: marker not alone on its line"
    if starts == ends == ks == ke == 0:
        return "unmarked"
    if starts != 1 or ends != 1:
        return f"malformed: {starts} start / {ends} end markers"
    if order.index(START) > order.index(END):
        return "malformed: end before start"
    if ks or ke:
        if ks != 1 or ke != 1:
            return f"malformed: {ks} karpathy start / {ke} end markers"
        if not (order.index(START) < order.index(K_START) < order.index(K_END) < order.index(END)):
            return "malformed: karpathy pair not nested inside the init-project pair"
    return "well-formed"


def block_of(text):
    """Lines inside the init-project pair (exclusive) and the 1-based line of START."""
    lines = [ln.rstrip() for ln in text.split("\n")]
    try:
        a = lines.index(START)
        b = lines.index(END)
    except ValueError:
        return None, 0
    return lines[a + 1:b], a + 1


VERBATIM_ASSETS = {"kb-maintenance.md", "karpathy-guidelines.md"}


def frontmatter_text(txt):
    """The frontmatter block of txt (including the fences), or '' when absent."""
    m = re.match(r"^---\n.*?\n---\n", txt, re.S)
    return m.group(0) if m else ""


def asset_tokens():
    toks = set()
    for p in sorted((SKILL_DIR / "assets").rglob("*.md")):
        txt = read(p)
        if p.name in VERBATIM_ASSETS:
            txt = frontmatter_text(txt)  # their bodies are instantiated verbatim
        # strip HTML comments so tokens inside authoring comments are not counted
        txt = re.sub(r"<!--.*?-->", "", txt, flags=re.S)
        toks.update(TOKEN_RE.findall(txt))
    return toks


def latest_standing_block():
    hist = read(SKILL_DIR / "references" / "standing-rules-history.md")
    m = re.search(r"^## (\d+\.\d+\.\d+)\n.*?```markdown\n(.*?)```", hist, re.S | re.M)
    if not m:
        return None, None
    return m.group(1), m.group(2)


def template_standing_block():
    tpl = read(SKILL_DIR / "assets" / "agents-md-template.md")
    m = re.search(r"^## Working rules\n\n(.*?)\n\n<!-- karpathy:start -->", tpl, re.S | re.M)
    return m.group(1) + "\n" if m else None


def parse_ts(v):
    """The instant of an OKF timestamp (RFC 3339 date-time or full-date), else None."""
    if not isinstance(v, str):
        return None
    m = DATETIME_RE.match(v)
    try:
        if m:
            zone = "+00:00" if m.group(3) in "Zz" else m.group(3)
            return _dt.datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}{zone}")
        if DATE_RE.match(v):
            return _dt.datetime.fromisoformat(v + "T00:00:00+00:00")
    except ValueError:
        pass
    return None


def version_key(v):
    """Leading numbers of a version string, or None."""
    m = re.match(r"^\d+(?:\.\d+)*", v) if isinstance(v, str) else None
    return tuple(int(x) for x in m.group(0).split(".")) if m else None


def as_list(v):
    """OKF 11.2: one item stands for a list with one item."""
    if v in (None, "", [], {}):
        return []
    return v if isinstance(v, list) else [v]


def resolve(value, carrier, kb):
    """The file a link target or path field names, or None when it is a URL."""
    if SCHEME_RE.match(value) or value.startswith("//"):
        return None
    clean = urllib.parse.unquote(value.split("#", 1)[0])
    return kb / clean.lstrip("/") if clean.startswith("/") else Path(carrier).parent / clean


def prose(lines):
    """The lines with fenced blocks and code spans blanked."""
    out, fence = [], None
    for ln in lines:
        mark = ln.lstrip()[:3]
        if fence:
            fence = None if mark == fence else fence
            out.append("")
        elif mark in ("```", "~~~"):
            fence = mark
            out.append("")
        else:
            out.append(CODE_SPAN_RE.sub("", ln))
    return out


# ---------------------------------------------------------------- checks
def check_context_file(path, kind):
    text = read(path)
    form = marker_form(text)
    if form != "well-formed":
        fail(path, 1, "C1", form)
        return
    block, start_line = block_of(text)
    tokens = asset_tokens()
    lower_tokens = {t.lower() for t in tokens}
    for i, ln in enumerate(block, start=start_line + 1):
        for tok in TOKEN_RE.findall(ln):
            if tok.lower() in lower_tokens:
                fail(path, i, "C2", f"placeholder survived: {tok}")
            else:
                print(f"{path}:{i}: C2: warning: unlisted <...> text: {tok}", file=sys.stderr)
    inner = "\n".join(block)
    for m in re.finditer(r"<!--.*?-->", inner, re.S):
        if m.group(0) not in ALLOWED_COMMENTS:
            at = start_line + 1 + inner.count("\n", 0, m.start())
            fail(path, at, "C2", f"comment other than the markers: {m.group(0)[:60]!r}")
    nbytes = len("\n".join(block).encode("utf-8"))
    nlines = len(block)
    if kind == "canonical" or kind == "full-copy":
        if nlines > 150:
            fail(path, start_line, "C3", f"block is {nlines} lines (cap 150)")
        if nbytes > 10240:
            fail(path, start_line, "C3", f"block is {nbytes} bytes (cap 10240)")
    elif kind == "adapter":
        if nlines > 10:
            fail(path, start_line, "C3", f"block is {nlines} lines (cap 10)")
        if nbytes > 1024:
            fail(path, start_line, "C3", f"block is {nbytes} bytes (cap 1024)")
        imports = [ln for ln in block if ln.strip().startswith("@")]
        if not imports:
            fail(path, start_line, "C8", "no @import line inside the block")
        for ln in imports:
            target = (ln.strip()[1:].split() or [""])[0]
            if not target or not (Path(path).parent / target).exists():
                fail(path, start_line, "C8", f"import target missing: {target}")
    if kind == "canonical":
        _, blk = latest_standing_block()
        if blk and blk not in text:
            fail(path, start_line, "C6", "current standing-rules block is not a contiguous substring")


def verification_lapsed(fm):
    """True when every readable verified entry is older than generated.at (OKF 5.3)."""
    gen = fm.get("generated")
    written = parse_ts(gen.get("at")) if isinstance(gen, dict) else None
    seen = [parse_ts(ev.get("at")) for ev in as_list(fm.get("verified")) if isinstance(ev, dict)]
    seen = [at for at in seen if at]
    return bool(written and seen and max(seen) < written)


def check_concept(path, kb, vocab, owned=True, updated=False):
    """owned: this run wrote the file, so whatever cannot be read is a failure.
    updated: it existed before; without the init-project tag it is the user's own
    concept, and this skill's extra rules must not push anyone to rewrite it."""
    text = read(path)
    try:
        fm, _ = parse_frontmatter(text)
    except InvalidYaml as e:
        fail(path, 1, "C4", f"frontmatter is not valid YAML: {e}")
        return None
    except SubsetError as e:
        if owned:
            fail(path, 1, "C4", f"outside parser subset: {e}")
        else:
            print(f"{path}:1: C4: skipped: outside parser subset ({e})", file=sys.stderr)
        return None
    if not owned and not (fm and fm.get("type")):
        warn(path, 1, "C4", "not a concept: no frontmatter with a type (OKF 3.2)")
        return None
    if fm is None:
        fail(path, 1, "C4", "no frontmatter")
        return None
    if verification_lapsed(fm):
        warn(path, 1, "C4", LAPSED)
    ours = not updated or "init-project" in as_list(fm.get("tags"))
    t = fm.get("type")
    if not t:
        fail(path, 1, "C4", "empty or missing type")
    elif not ours:
        pass
    elif not isinstance(t, str) or t not in vocab:
        fail(path, 1, "C4", f"type {t!r} not in vocabulary {sorted(vocab)}")
    for s in as_list(fm.get("sources")):
        res = s.get("resource") if isinstance(s, dict) else None
        if not isinstance(res, str) or not res:
            fail(path, 1, "C4", "sources entry without resource")
        elif " " not in res:  # a value with a space is a scope descriptor, not a path
            target = resolve(res, path, kb)
            if target is not None and not target.exists():
                fail(path, 1, "C5", f"sources path does not resolve: {res}")
    if not ours:
        return fm
    gen = fm.get("generated")
    if not isinstance(gen, dict) or not gen.get("by") or not gen.get("at"):
        fail(path, 1, "C4", "generated.by / generated.at missing")
    elif parse_ts(gen["at"]) is None:
        fail(path, 1, "C4", f"generated.at is not an RFC 3339 timestamp: {gen['at']}")
    status = fm.get("status")
    if "status" in fm and (not isinstance(status, str) or status not in STATUS_ENUM):
        fail(path, 1, "C4", f"status {status!r} not in {sorted(STATUS_ENUM)}")
    if "stale_after" in fm and parse_ts(fm["stale_after"]) is None:
        fail(path, 1, "C4", f"stale_after is not an RFC 3339 timestamp: {fm['stale_after']}")
    newer = fm.get("superseded_by")
    if isinstance(newer, str) and newer:
        target = resolve(newer, path, kb)
        if status != "deprecated":
            fail(path, 1, "C4", "superseded_by without status: deprecated")
        if target is not None and not target.exists():
            fail(path, 1, "C5", f"superseded_by does not resolve: {newer}")
    events = as_list(fm.get("verified"))
    for ev in events:
        if not isinstance(ev, dict) or not ev.get("by") or parse_ts(ev.get("at")) is None:
            fail(path, 1, "C4", f"verified entry needs by and an RFC 3339 at: {ev!r}")
    if "technology" in as_list(fm.get("tags")):
        if not events:
            fail(path, 1, "C4", "technology concept without verified:")
        if "stale_after" not in fm:
            fail(path, 1, "C4", "technology concept without stale_after:")
    for k, v in fm.items():
        if v == "" or v == [] or v == {}:
            fail(path, 1, "C4", f"empty value for {k}")
    # C2 for tokens the assets carry; a verbatim asset is checked in its frontmatter only
    head = frontmatter_text(text)
    # the run record quotes commands and answers, where <...> is the user's text
    scanned = [] if "init_project_answers" in fm else head.split("\n")[:-1]
    if not fm.get("init_project_asset"):
        scanned += prose(text[len(head):].split("\n"))
    tokens = {t.lower() for t in asset_tokens()}
    for i, ln in enumerate(scanned, start=1):
        for tok in TOKEN_RE.findall(ln):
            if tok.lower() in tokens:
                fail(path, i, "C2", f"placeholder survived: {tok}")
    return fm


def check_reserved(kb):
    for p in kb_files(kb):
        text = read(p)
        if p.name == "index.md" and p.parent != kb and text.startswith("---\n"):
            fail(p, 1, "C10", "an index.md below the bundle root has no frontmatter")
        if p.name != "log.md":
            continue
        if text.startswith("---\n"):
            fail(p, 1, "C10", "log.md has no frontmatter")
        previous = None
        for i, ln in enumerate(prose(text.split("\n")), start=1):
            if not ln.startswith("## "):
                continue
            day = ln[3:].strip()
            if not DATE_RE.match(day):
                warn(p, i, "C10", f"log heading is not YYYY-MM-DD: {day}")
                continue
            if previous and day > previous:
                warn(p, i, "C10", f"log is newest first, but {day} follows {previous}")
            previous = day


def kb_files(kb):
    """Every .md of the bundle: no dot-paths, no links that leave it (OKF 3.2)."""
    base = kb.resolve()
    for p in sorted(kb.rglob("*.md")):
        if any(x.startswith(".") for x in p.relative_to(kb).parts):
            continue
        if base in p.resolve().parents:
            yield p


def check_run_record(path, kb, vocab):
    fm = check_concept(path, kb, vocab)
    if fm is None:
        return
    for k in RUN_KEYS_REQUIRED:
        if k not in fm:
            fail(path, 1, "C7", f"missing key {k}")
    status = fm.get("init_project_status")
    if status == "in-progress" and "init_project_completed" in fm:
        fail(path, 1, "C7", "init_project_completed present while in-progress")
    if status == "complete" and "init_project_completed" not in fm:
        fail(path, 1, "C7", "init_project_completed missing while complete")
    try:
        n = int(fm.get("init_project_run_number", "1"))
    except (TypeError, ValueError):
        n = 1
        fail(path, 1, "C7", "init_project_run_number not an integer")
    if n > 1 and "init_project_previous_started" not in fm:
        fail(path, 1, "C7", "init_project_previous_started missing on run > 1")
    if n == 1 and "init_project_previous_started" in fm:
        fail(path, 1, "C7", "init_project_previous_started present on run 1")
    raw = read(path)
    for key in ("init_project_write_plan", "init_project_answers", "init_project_confirmed_commands",
                "init_project_free_text_checklists", "init_project_legacy_folders", "init_project_concepts"):
        m = re.search(rf"^{key}:\n((?:  - .*\n)+)", raw, re.M)
        if m:
            for ln in m.group(1).splitlines():
                if not ln.strip()[2:].startswith('"'):
                    fail(path, 1, "C7", f"{key} item not a double-quoted string: {ln.strip()[:40]}")


def check_index(kb):
    idx = kb / "index.md"
    if not idx.exists():
        fail(idx, 1, "C9", "index.md missing")
        return
    text = read(idx)
    form = marker_form(text)
    if form != "well-formed":
        fail(idx, 1, "C1", form)
        return
    declared = bundle_version(text)
    if declared is None:
        fail(idx, 1, "C9", f'okf_version missing or not a quoted "<major>.<minor>" (this skill writes "{GUIDE_OKF}")')
    elif version_key(declared) < version_key(GUIDE_OKF):
        warn(idx, 1, "C9", f"bundle declares OKF {declared}, this skill is written for {GUIDE_OKF}: migration owed")
    tokens = {t.lower() for t in asset_tokens()}
    block, start_line = block_of(text)
    seen = {}
    for i, ln in enumerate(block, start=start_line + 1):
        m = INDEX_BULLET_RE.match(ln)
        if not m:
            continue
        target = m.group(1)
        if target in seen:
            fail(idx, i, "C9", f"duplicate bullet for {target} (first at line {seen[target]})")
        seen[target] = i
        found = resolve(target, idx, kb)
        if found is not None and not found.exists():
            fail(idx, i, "C9", f"bullet target missing: {target} (ask at the union, do not drop)")
        for tok in TOKEN_RE.findall(ln):
            if tok.lower() in tokens:
                fail(idx, i, "C2", f"placeholder survived: {tok}")


def bundle_version(index_text, quoted=True):
    """The okf_version of a root index, or None; quoted=False also reads a bare 0.3."""
    mark = "[\"']" if quoted else "[\"']?"
    m = re.search(rf"^okf_version:\s*({mark})(\d+\.\d+)\1\s*(?:#.*)?$", frontmatter_text(index_text), re.M)
    return m.group(2) if m else None


def plan_rows(record_path):
    """{path: action} of the confirmed write plan, or None when it cannot be read."""
    try:
        fm, _ = parse_frontmatter(read(record_path))
    except SubsetError:
        return None
    rows = {}
    for item in as_list((fm or {}).get("init_project_write_plan")):
        if isinstance(item, str):
            cells = [c.strip() for c in item.split("|")] + [""]
            rows[posixpath.normpath(cells[0])] = cells[1]
    return rows or None


def validate_target(root, kb_name, record, kb_only=False):
    root = Path(root).resolve()
    kb = root / kb_name
    for d in (root, kb):
        if not d.is_dir():
            print(f"error: {d} is not a directory", file=sys.stderr)
            return 2
    vocab = set(TYPE_VOCAB)
    rec = kb / "init-project-run.md"
    if rec.exists():
        try:
            fm, _ = parse_frontmatter(read(rec))
            extra = fm.get("init_project_type_vocabulary") if fm else None
            if isinstance(extra, dict):
                vocab |= {v for v in extra.values() if isinstance(v, str)}
        except SubsetError:
            pass
    rows = None
    if record:
        rows = plan_rows(record if Path(record).exists() else root / record)
    written = None if rows is None else {p for p, action in rows.items() if action != "skip"}
    for p in sorted(written or ()):
        under_kb = p.startswith(posixpath.normpath(kb_name) + "/")
        if (under_kb or not kb_only) and not (root / p).exists():
            fail(root / p, 1, "C7", "on the write plan but not on disk")
    # context files
    for name in () if kb_only else CONTEXT_FILES:
        p = root / name
        if not p.exists() or (written is not None and name not in written):
            continue
        kind = "canonical" if name == "AGENTS.md" else "full-copy" if FULL_COPY_HEADER in read(p) else "adapter"
        check_context_file(p, kind)
    # kb
    check_index(kb)
    check_reserved(kb)
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(hours=24)
    for p in kb_files(kb):
        if p.name in RESERVED:
            continue
        if p == rec:
            check_run_record(p, kb, vocab)
            continue
        if written is not None:
            rel = p.relative_to(root).as_posix()
            if rel in written:
                updated = rows[rel] != "new"
                ours = not updated or OUR_TAG_RE.search(frontmatter_text(read(p)))
                check_concept(p, kb, vocab, owned=bool(ours), updated=updated)
                continue
        try:
            fm = parse_frontmatter(read(p))[0] or {}
            gen = fm.get("generated")
            at = parse_ts(gen.get("at")) if isinstance(gen, dict) else None
            if written is not None or (at and at < cutoff):
                # not this run's file: only what the report has to count
                if verification_lapsed(fm):
                    warn(p, 1, "C4", LAPSED)
                continue
        except SubsetError:
            if written is not None:
                warn(p, 1, "C4", "frontmatter not readable; run without --plan for the reason")
                continue
        check_concept(p, kb, vocab, owned=False)
    if not rec.exists():
        fail(rec, 1, "C7", "run record missing while <kb>/ exists")
    return 1 if failures else 0


# ---------------------------------------------------------------- --detect
def detect(root):
    root = Path(root).resolve()
    sig = {}
    for name in CONTEXT_FILES:
        p = root / name
        if p.exists():
            form = marker_form(read(p))
            if form != "unmarked":
                sig[f"a:{name}"] = form
    kbs = []
    for d in sorted(root.iterdir()):
        if not d.is_dir() or d.name in SKIP_DIRS:
            continue
        idx = d / "index.md"
        if idx.exists():
            txt = read(idx)
            marked = "okf_version:" in frontmatter_text(txt) and marker_form(txt) == "well-formed"
            if marked or (d / "init-project-run.md").exists():
                kbs.append(d)
    record = None
    for d in kbs:
        declared = bundle_version(read(d / "index.md"), quoted=False) if (d / "index.md").exists() else None
        sig[f"b:{d.name}"] = f"OKF {declared or 'version not declared'}"
        if (version_key(declared) or (0,)) < version_key(GUIDE_OKF):
            sig[f"b:{d.name}"] += f", older than this skill's {GUIDE_OKF}: migration owed"
        elif version_key(declared) > version_key(GUIDE_OKF):
            sig[f"b:{d.name}"] += f", newer than this skill's {GUIDE_OKF}: never downgrade"
        log = d / "log.md"
        if log.exists() and any(LOG_SEED_RE.match(ln) for ln in read(log).split("\n")):
            sig[f"c:{d.name}"] = "log bullet"
        r = d / "init-project-run.md"
        if r.exists():
            sig[f"d:{d.name}"] = "run record"
            try:
                record = parse_frontmatter(read(r))[0] or {}
            except SubsetError as e:
                # one bad line must not lock an old project out of its upgrade
                record = {}
                for key in ("init_project_status", "init_project_version"):
                    m = re.search(rf"^{key}:\s*[\"']?([^\"'\s]+)", read(r), re.M)
                    if m:
                        record[key] = m.group(1)
                sig[f"d:{d.name}"] = f"run record unreadable ({e})"
    state = "fresh"
    a = any(k.startswith("a:") for k in sig)
    malformed = [k for k, v in sig.items() if k.startswith("a:") and v.startswith("malformed")]
    if malformed:
        state = "foreign"
    elif record is not None:
        st = record.get("init_project_status")
        skill_v = None
        m = re.search(r'version:\s*"([^"]+)"', read(SKILL_DIR / "SKILL.md"))
        skill_v = m.group(1) if m else None
        rv = version_key(record.get("init_project_version"))
        if rv and skill_v and rv > version_key(skill_v):
            state = "newer output"
        elif st == "in-progress":
            state = "half-finished"
        elif st == "complete":
            state = "re-run"
        else:
            state = "foreign"
    elif a and any(k.startswith("c:") for k in sig):
        state = "re-run"
    elif a or kbs:
        state = "partial"
    print(f"state: {state}")
    for k, v in sig.items():
        print(f"signal {k}: {v}")
    return 0


def probe_folder(root, name):
    root = Path(root).resolve()
    for entry in os.listdir(root):
        if entry.lower() == name.lower():
            print(entry)
            return 1
    return 0


# ---------------------------------------------------------------- --self
def self_check():
    skill = read(SKILL_DIR / "SKILL.md")
    refs = {p.name: read(p) for p in sorted((SKILL_DIR / "references").glob("*.md"))}
    headings = {n: {ln[3:].strip() for ln in t.split("\n") if ln.startswith("## ")} for n, t in refs.items()}
    all_texts = {"SKILL.md": skill}
    all_texts.update({f"references/{n}": t for n, t in refs.items()})
    # anchors: [x](references/f.md) `## S`  and  `f.md` `## S`
    link_re = re.compile(r"\[[^\]]*\]\(references/([a-z0-9-]+\.md)\)\s*`## ([^`]+)`")
    plain_re = re.compile(r"`([a-z0-9-]+\.md)`(?:'s)?\s+`## ([^`]+)`")
    for fname, text in all_texts.items():
        for i, ln in enumerate(text.split("\n"), start=1):
            for m in list(link_re.finditer(ln)) + list(plain_re.finditer(ln)):
                f, sec = m.group(1), m.group(2)
                if f not in headings:
                    if f in ("SKILL.md",):
                        continue
                    fail(SKILL_DIR / fname, i, "self", f"unknown reference file {f}")
                elif sec not in headings[f]:
                    fail(SKILL_DIR / fname, i, "self", f"anchor `## {sec}` not in {f}")
    # phase labels
    labels = {}
    phase = None
    for ln in skill.split("\n"):
        m = re.match(r"^### Phase (\d) ", ln)
        if m:
            phase = m.group(1)
        m = re.match(r"^\d+\. \*\*([^*]+?)\.?\*\*", ln)
        if m and phase is not None:
            labels.setdefault(phase, set()).add(m.group(1).rstrip("."))
    for fname, text in all_texts.items():
        for i, ln in enumerate(text.split("\n"), start=1):
            for m in re.finditer(r"Phase (\d) \*\*([^*]+?)\*\*", ln):
                ph, lab = m.group(1), m.group(2).rstrip(".")
                if lab not in labels.get(ph, set()):
                    fail(SKILL_DIR / fname, i, "self", f"Phase {ph} **{lab}** is not a labelled step")
    # size
    n_lines = skill.count("\n") + (0 if skill.endswith("\n") else 1)
    n_bytes = len(skill.encode("utf-8"))
    if n_lines > 440:
        fail(SKILL_DIR / "SKILL.md", 1, "self", f"{n_lines} lines (cap 440)")
    if n_bytes > 25600:
        fail(SKILL_DIR / "SKILL.md", 1, "self", f"{n_bytes} bytes (cap 25600)")
    # contents
    for n, t in refs.items():
        if t.count("\n") > 100 and "## Contents" not in t:
            fail(SKILL_DIR / "references" / n, 1, "self", "reference over 100 lines without ## Contents")
    # standing block
    ver, blk = latest_standing_block()
    tpl = template_standing_block()
    if blk is None or tpl is None:
        fail(SKILL_DIR / "references" / "standing-rules-history.md", 1, "self", "cannot locate the standing block")
    elif blk != tpl:
        fail(SKILL_DIR / "references" / "standing-rules-history.md", 1, "self",
             f"latest section ({ver}) differs from the template's ## Working rules block")
    # asset versions
    m = re.search(r'^  version:\s*"([^"]+)"', skill, re.M)
    skill_v = m.group(1) if m else None
    for p in sorted((SKILL_DIR / "assets").rglob("*.md")):
        mm = re.search(r'^init_project_asset:\s*"[^@"]+@([^"]+)"', read(p), re.M)
        if mm and mm.group(1) != skill_v:
            fail(p, 1, "self", f"init_project_asset version {mm.group(1)} != SKILL.md {skill_v}")
    # one OKF version and one spec URL everywhere
    guide = refs["okf-kb-guide.md"]
    index = read(SKILL_DIR / "assets" / "kb-skeleton" / "index.md")
    maintenance = read(SKILL_DIR / "assets" / "kb-skeleton" / "kb-maintenance.md")
    if bundle_version(index) != GUIDE_OKF:
        fail(SKILL_DIR / "assets" / "kb-skeleton" / "index.md", 1, "self", f"okf_version is not GUIDE_OKF {GUIDE_OKF}")
    if f"**OKF {GUIDE_OKF}**" not in guide:
        fail(SKILL_DIR / "references" / "okf-kb-guide.md", 1, "self", f"does not state **OKF {GUIDE_OKF}**")
    for name, t in (("references/okf-kb-guide.md", guide), ("assets/kb-skeleton/kb-maintenance.md", maintenance)):
        if SPEC_URL not in t:
            fail(SKILL_DIR / name, 1, "self", "does not carry SPEC_URL")
    all_texts["assets/kb-skeleton/kb-maintenance.md"] = maintenance
    for name, t in all_texts.items():
        if RETIRED_SPEC in t and not name.endswith("standing-rules-history.md"):
            fail(SKILL_DIR / name, 1, "self", "cites the frozen spec repository")
    print("asset token list: " + ", ".join(sorted(asset_tokens())))
    return 1 if failures else 0


# ---------------------------------------------------------------- main
def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", nargs="?")
    ap.add_argument("--kb")
    ap.add_argument("--plan")
    ap.add_argument("--phase", choices=["kb"], help="kb: skip the context files, not written yet in Phase 3")
    ap.add_argument("--detect", metavar="ROOT")
    ap.add_argument("--probe-folder", nargs=2, metavar=("ROOT", "NAME"))
    ap.add_argument("--self", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.self:
            code = self_check()
        elif a.detect:
            code = detect(a.detect)
        elif a.probe_folder:
            code = probe_folder(*a.probe_folder)
        elif a.root and a.kb:
            code = validate_target(a.root, a.kb, a.plan, a.phase == "kb")
        else:
            ap.print_usage()
            return 2
    except (OSError, UnicodeDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for f in failures:
        print(f)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
