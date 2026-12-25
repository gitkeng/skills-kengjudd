#!/usr/bin/env python3
"""Check the Linux kit: its tables, its shipped specs and the text of the runner.

  lint_kit.py                check the kit of this skill
  lint_kit.py --write-sums   write its SHA256SUMS and print the kit hash (release work)

package.py runs lint() inside every build. A failure refuses the build. The
linter reads the runner as bytes and as tokens and is no shell parser; it
shows that the listed forms are absent. What a tool then does on a host is
shown by the tests that run it.

Exit codes: 0 done, 1 a rule failed, 2 usage or environment error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import argparse        # noqa: E402
import collections     # noqa: E402
import re              # noqa: E402

from lha import core, grammar, kit, lint_win, shell_text   # noqa: E402

Finding = collections.namedtuple("Finding", "rule place text")
CATEGORIES = 78

# ------------------------------------------------- names the runner is held to

REGIONS = (("start", "fixed"), ("lookup", "fixed"), ("tools", "plain"), ("timer", "fixed"), ("wrapper", "fixed"), ("kitcheck", "fixed"),
           ("status", "guard"), ("budgets", "guard"), ("confine", "guard"), ("withhold", "guard"), ("loader", "guard"), ("gates", "guard"),
           ("pack", "guard"), ("steps", "plain"))
BUILTINS = frozenset(": [ [[ break cd continue exec exit export for kill local printf read return set shift shopt trap true false ulimit umask unset wait".split())
FIXED_PATHS = ("/usr/bin/env", "/bin/bash")
SLEEP = "/bin/sleep"
KILLERS = ("arm", "nap", "orphan", "disarm", "run_step")
STAT_READERS = ("self", "same", "mine", "start_of")
STAT_SPLIT = "rest=${line##*) }"
SCREEN = "say"                   # the one function that writes to the screen and to the summary file
MOUNT_HELPERS = ("under_mount",)           # the one helper that tests the mount before it touches a path
LOOKUP = "find_tool"             # its file tests are on the four fixed directories; it runs before the mount table is read
EMPTIER = "empty_copy"           # the one function that may override set -C
SAFE_ENTER = "safe_enter"        # enters the directory of a safe-form read and proves where it stands
# Functions that may read the output of a start through $( ): the starts that
# have no record, and the one place that reads the output of a built-in.
CAPTURES = ("read_start",)
MARKED = re.compile(r"# K17: marked line")     # a word split on purpose, under set -f: a for list, set --, an array
WRITE_TARGETS = ('"$B/', '"$OUT/', '"$o"', '"$e"', '"$SUM"')
REASONS = {"refused": ("validation", "data-class", "filesystem", "path-form", "identity", "link", "size", "chain"),
           "skipped": ("budget", "interrupt", "space", "mount-blocked", "proc-blocked", "daemon-not-running", "module-not-loaded", "not-in-stage",
                       "no-tool", "gate", "load")}
VERDICTS = re.compile(r"(?<![A-Za-z0-9_-])(ok|clean|safe|secure|passed|healthy|no threat)(?![A-Za-z0-9_-])", re.I)
MAX_LINES, MAX_WIDTH = 4500, 100

# Programs that take `--`, and the words of a pattern that are operands.
TAKES_DASHES = frozenset("stat sha256sum sha1sum md5sum grep head tail gzip mkdir mv touch tar mkfifo od".split())
OPERANDS = ("{T}", "{path}", "<directory>", "<directories>", "<outputs>", "<bundle>", "/proc/<pid>/exe")
LONG_WORD = 60                   # a pattern word this long is read from the table and stands in the runner as one variable


# ----------------------------------------------------------- the tables

def calls(row) -> list:
    """[(program, words)] of every form a row can start."""
    out = []
    for want, text in row.patterns:
        for program in row.programs():
            if row.id in ("fs-hash", "px-hash") and (program == "openssl") != (want.get("tool") == "openssl"):
                continue
            out.append((program, kit.split_words(text)))
    return out


def never_patterns(package_kit) -> list:
    """(id, kind, compiled pattern) of the rows that are matched; rows of kind review and rows without a pattern are printed only."""
    return [(r["id"], r["kind"], re.compile(r["pattern"])) for r in package_kit.never_run if r["kind"] != "review" and r["pattern"] != "-"]


def lint_tables(package_kit, modified: bool = False) -> list:
    out = []

    def bad(rule, place, text):
        out.append(Finding(rule, place, text))

    rows = package_kit.templates.values()
    templates = [r for r in rows if r.kind == "template"]
    builtins = sorted(r.id for r in rows if r.kind == "builtin")
    if [r.order for r in templates] != list(range(1, len(templates) + 1)) or len(templates) > kit.MAX_TEMPLATES and not modified:
        bad("K02", "templates.tsv", "%d templates, or their order numbers have a gap; at most %d" % (len(templates), kit.MAX_TEMPLATES))
    if builtins != ["p-env", "s0-proc", "s0-sock"] or len(templates) + len(builtins) != len(rows):
        bad("K02", "templates.tsv", "the rows of kind builtin are not the three")
    for r in rows:
        if not grammar.TYPES["base"].fullmatch(r.id.encode()) or any("/" in p for p in r.programs()) or r.kind == "template" and not r.programs():
            bad("K02", r.id, "the id, or the program: a name without a slash")

    never = never_patterns(package_kit)
    for r in rows:
        for program, words in calls(r) if r.kind == "template" else []:
            call = " ".join([program] + words)
            for number, _, rx in never:
                if rx.search(call):
                    bad("K04", r.id, "never-run row %s matches: %s" % (number, call[:80]))
            _numeric(r, program, words, bad)
            _operands(r, program, words, bad)
        _row(package_kit, r, bad)
        _priority(r, bad)
    _awk(package_kit.templates.get("pw-age"), bad)
    _sets(package_kit, bad)
    for r in package_kit.never_run:
        if r["kind"] not in ("program", "option", "form", "review"):
            bad("K04", "never-run.tsv row %s" % r["id"], "no such kind")
    return out


def _numeric(row, program, words, bad) -> None:
    text = " ".join(words)
    after = [words[i + 1] for i, w in enumerate(words[:-1]) if w in ("-o", "-printf", "-c")]
    wrong = (program == "ls" and "-n" not in words
             or program == "ps" and any(c in ("user", "group", "ruser", "rgroup", "euser", "egroup") for a in after for c in re.split("[,=]", a))
             or program == "find" and any(re.search(r"%[ug]", a) for a in after)
             or program == "stat" and any(re.search(r"%[UG]", a) for a in after)
             or program in ("netstat", "ss", "nft") and "-n" not in words
             or program == "ip" and re.search(r"(^| )-[nr]( |$)", text))
    if wrong:
        bad("K05", row.id, "not the numeric form of %s" % program)


def _operands(row, program, words, bad) -> None:
    at = next((i for i, w in enumerate(words) if w in OPERANDS), None)
    if program in TAKES_DASHES and at is not None and "--" not in words[:at]:
        bad("K17", row.id, "no -- before the first operand")
    if row.id == "cp-log" and "if=./<last-name>" in words and not any(w.startswith("iflag=nofollow,nonblock") for w in words):
        bad("K34", row.id, "the safe form without iflag=nofollow,nonblock")


def _row(package_kit, r, bad) -> None:
    """Rules on the cells of one row."""
    cell, runner_only = r.cell, not r.in_spec
    for p in r.params:
        if p.kind not in ("path", "name", "uint", "enum", "time") or p.kind == "enum" and not all(grammar.is_type("base", v) for v in p.values):
            bad("K22", r.id, "a parameter of no known type")
        if any(k not in [q.name for q in r.params] + list(r.targets) for k in p.only):
            bad("K22", r.id, "param_if names no parameter of the row")
    if set(r.targets) - set(grammar.TARGETS):
        bad("K22", r.id, "a target that is none of path, set, account")
    if any(not (v == "none" or v.isdigit() and 1 <= int(v) <= 300) for v in r.all_values("deadline")):
        bad("K22", r.id, "a deadline that is no number of seconds up to 300 and not none")
    if r.kill not in ("term-kill", "term-only") and not (r.kill == "-" and cell["deadline"] == "none"):
        bad("K22", r.id, "a kill policy of another name")
    if any(not (v == "none" or v.isdigit() and int(v)) for v in r.all_values("cap_kib")):
        bad("K22", r.id, "an output cap that is no number of KiB and not none")
    if r.after_cap not in ("exits", "runs-on", "untested") and r.kind == "template":
        bad("K22", r.id, "after_cap is not exits, runs-on or untested")
    if r.step_class not in ("-", "proc-mem") or r.content not in ("no", "yes", "whole", "derived"):
        bad("K22", r.id, "the step class or the content marker")
    if any(v not in ("observed", "setting", "-") for v in r.all_values("provenance")):
        bad("K22", r.id, "the provenance is not observed or setting")
    if any(v not in ("no", "yes", "host", "size") for v in r.all_values("heavy")):
        bad("K22", r.id, "the heavy mark")
    if any(v != "-" and (runner_only or not grammar.TYPES["needs"].fullmatch(v.encode())) for v in r.all_values("needs")) or r.in_spec and cell["needs"] == "-":
        bad("K22", r.id, "the lowest needs=")
    letters = "".join(r.all_values("stages")).replace(" ", "").replace("-", "")
    if set(letters) - set("PQFG"):
        bad("K22", r.id, "a stage letter of another name")
    for column in r.DEPENDS:
        for want, _ in r.choices[column]:
            for k, v in want.items():
                p = next((p for p in r.params if p.name == k), None)
                if k == "set" and v not in package_kit.sets or p is not None and p.kind == "enum" and v and v not in p.values \
                        or p is None and k not in ("form", "tool") + grammar.TARGETS:
                    bad("K22", r.id, "%s: an exception for a value the row does not have: %s=%s" % (column, k, v))
    if any(s not in package_kit.sets for s in r.locations) or r.locations and r.fact_kind not in ("log-location", "key-file", "job-definition"):
        bad("K22", r.id, "the class locations, or the kind of fact row beside them")
    if "path" in r.targets and not r.roots:
        bad("K22", r.id, "a template with a path and no allowed roots")
    if any(not (c.isdigit() and 1 <= int(c) <= CATEGORIES) for c in r.serves):
        bad("K22", r.id, "a category that is not in the list")
    if r.err_ok and _broken(r.err_ok):
        bad("K22", r.id, "the pattern of expected error text")

    gates = [g for v in r.all_values("gate") for g in v.split(",") if g != "-"]
    yes = {e for e, (expected, _) in r.effects.items() if expected != "none"}
    for e, (expected, measured) in r.effects.items():
        if expected.split(":")[0] not in ("none", "yes", "not-known") or not measured:
            bad("K22", r.id, "the side-effect cell %s" % e)
    words = {g.split(":")[0] for g in gates}
    if words - {"mod", "file-nonempty", "mounted", "proc", "file", "ver", "backend", "nft-table"}:
        bad("K22", r.id, "a gate that is not on the closed list")
    if "loads_module" in yes and not ("mod" in words or r.id == "ipt-save" and {"backend", "file-nonempty", "nft-table"} <= words):
        bad("K22", r.id, "a row that can load a module, without a gate on what is loaded")
    daemon = "" if cell["daemon"] == "-" else cell["daemon"].split(" ")[0]
    named = [g[5:] for g in gates if g.startswith("proc:")]
    if ("talks_to_daemon" in yes) != bool(named) or named and (named != [daemon] or not re.search(r" (exe|script)=/", cell["daemon"])):
        bad("K22", r.id, "a daemon row has a proc: gate on the daemon whose program path is in the row, and no other row has one")
    if any(len(n) > 15 for n in named):
        bad("K31", r.id, "a gate name longer than the 15 bytes the kernel keeps")
    if ("writes_outside" in yes) != (cell["cap_kib"] == "none"):
        bad("K22", r.id, "the output cap is none exactly where the row writes outside the folder")
    if "executes_audited_binary" in yes:
        bad("K22", r.id, "a row that runs a binary of the audited service")
    if "starts_service" in yes and set(letters) & set("PQ"):
        bad("K22", r.id, "a row that can start a service, in a probe or a quick baseline")
    if any("-czf" in w for _, w in calls(r)) and r.value("starts", {"form": "gz"}) != "2":
        bad("K22", r.id, "the archiver's compressor is not declared as a second start")
    if any(p.name == "dset" for p in r.params):
        shown = [want.get("dset") for want, _ in r.patterns]
        for value, (_, text) in zip(shown, r.patterns):
            if value is None or _broken(next((w for w in kit.split_words(text) if len(w) > 20), "")):
                bad("K22", r.id, "a directive pattern")
        if sorted(shown, key=str) != sorted(next(p for p in r.params if p.name == "dset").values):
            bad("K22", r.id, "the directive lists and their patterns differ")


def _broken(ere: str) -> bool:
    """Whether an extended regular expression has an unbalanced form; the POSIX classes are spelled out for the test."""
    try:
        re.compile(ere.replace("[:blank:]", " \\t"))
    except re.error:
        return True
    return not ere


def _priority(row, bad) -> None:
    for program, words in calls(row) if row.kind == "template" else []:
        if (program in ("renice", "ionice")) != (row.id in ("i-renice", "i-ionice")):
            bad("K36", row.id, "a priority tool outside its row")
        if row.id == "i-renice" and not (words[1:] == ["-p", "<self>"] and (words[0] == "<nice>" or words[0].isdigit() and 1 <= int(words[0]) <= 19)):
            bad("K36", row.id, "renice: a value from 1 to 19, or the value of the start, on the runner's own process")
        if row.id == "i-ionice" and not (len(words) == 6 and words[:3] == ["-c", "2", "-n"] and words[3] in "01234567" and words[4:] == ["-p", "<self>"]):
            bad("K36", row.id, "ionice: class 2, a level from 0 to 7, on the runner's own process")


def _awk(row, bad) -> None:
    if row is None:
        return
    for program, words in calls(row):
        text = next((w for w in words if "{" in w), "")
        if not text:
            bad("K32", row.id, "incomplete: the row has no program text")
        if len(words) != 3 or words[0] != "-F:" or words[2] != "/etc/shadow" or program != "awk":
            bad("K32", row.id, "the program text is one argument between -F: and the one file")
        if re.search(r"system|getline|[|<>`]", text):
            bad("K32", row.id, "the program text holds a program start, a read from a file, a pipe or a redirection")


def _sets(package_kit, bad) -> None:
    """Rules on sets.tsv: member forms, kinds, and the two sets one template alone may read."""
    for s in package_kit.sets.values():
        if s.kind not in ("K", "F", "G", "D") or not s.members or not s.used_by:
            bad("sets", s.name, "the kind, the members or the templates")
        for m in s.members:
            form = re.fullmatch(r"!?(/|~/|<tracefs>/|=)[!-~]+", m)
            kernel = any(grammar.under(m, d) for d in kit.KERNEL_DIRS) and not grammar.under(m, "/dev/shm")
            if not form or "/../" in m or kernel and s.kind not in ("K", "D") or "*" in m and s.kind == "K" and not m.startswith("/sys/") \
                    or m.startswith("=") and s.kind != "D" or m.startswith(("~", "!~")) and s.scope == "-":
                bad("sets", s.name, "a member of a form this kind has not: %s" % m)
        for t in s.used_by:
            if t not in package_kit.templates or "set" not in package_kit.templates[t].targets:
                bad("sets", s.name, "%s takes no set" % t)
            elif s.name in ("c-authz", "c-fw") and package_kit.templates[t].stats == 2 and t not in ("rd-access", "fs-hash"):
                bad("sets", s.name, "%s may not read this set" % t)
        if set(s.copies) - set("PQFG") or any(not set(v) <= set(s.members) for v in s.only.values()):
            bad("sets", s.name, "the caps on copies, or the members of a limited use")
    union = [m for n in ("p-cron", "p-systemd", "p-init", "p-shell", "p-linker", "p-modules", "p-hooks") for m in package_kit.sets[n].members]
    if list(package_kit.sets["p-all"].members) != union:
        bad("sets", "p-all", "not the union of its seven sets")


# ----------------------------------------------------- the shipped specs

def lint_specs(package_kit) -> list:
    out = []

    def bad(rule, place, text):
        out.append(Finding(rule, place, text))

    never = never_patterns(package_kit)
    if "specs/probe.spec" not in package_kit.data:
        bad("K23", "specs", "the kit has no probe spec")
    for name in package_kit.spec_names():
        short = name[len("specs/"):-len(".spec")] if name.endswith(".spec") else ""
        try:
            spec = package_kit.shipped(short)
        except core.Refused as exc:
            bad("K23", name, str(exc))
            continue
        mode = package_kit.mode_of(short)
        if short == "probe" and (spec.stage != "s0" or any(k == "path" for s in spec.steps for k in s.params)):
            bad("K23", name, "a probe spec of another stage, or with a path=")
        if spec.kit_fix is not None or any(package_kit.literals(s) for s in spec.steps) or any(s.needs != "none" for s in spec.steps):
            bad("K23", name, "a shipped spec holds no literal value, needs no consent and names no field fix")
        for s in spec.steps:
            if s.template == "rd-config" and s.params.get("set") in ("c-authz", "c-fw"):
                bad("K23", "%s %s" % (name, s.id), "rd-config on a set that rd-access alone reads")
            if package_kit.heavy(s) == "yes":
                bad("K40", "%s %s" % (name, s.id), "a row that is always heavy")
            if s.serves[:2] != "B-" or s.serves[2:] not in package_kit.templates[s.template].serves:
                bad("K23", "%s %s" % (name, s.id), "serves is no category of its template")
            row = package_kit.templates[s.template]
            text = " ".join([row.value("program", s.params)] + row.words(s.params))
            for number, _, rx in never:
                if rx.search(text) or rx.search(" ".join(str(v) for v in s.params.values())):
                    bad("K04", "%s %s" % (name, s.id), "never-run row %s" % number)
        # what the caps of the table let the steps write between two listings, and what the run starts
        quarter = grammar.STAGE_FIGURES[mode]["max-out-kib"] // 4
        for total, ids in package_kit.stretches(spec, mode, delcopy=True):
            if total > quarter:
                bad("caps", name, "the output caps between two listings of raw/ add up to %d KiB, above a quarter of the write budget (%d): %s"
                    % (total, quarter, " ".join(ids)))
        count = package_kit.starts(spec, mode, delcopy=mode == "probe", earlier=mode != "probe")
        for key, figure in (("max_starts", "max-starts"), ("max_timer_starts", "max-timer-starts")):
            if count[key] > grammar.CEILINGS[mode][figure]:
                bad("starts", name, "%s is %d, above the ceiling of %d" % (figure, count[key], grammar.CEILINGS[mode][figure]))
    return out


# ------------------------------------------------------------ the runner

class _Runner:
    """The runner's text with what the rules ask again and again."""

    def __init__(self, package_kit):
        self.data = package_kit.data[kit.RUNNER_FILE]
        self.source = self.data.decode("latin-1")
        self.lines = self.source.split("\n")
        self.text = shell_text.read(self.source)
        self.commands = self.text.commands
        self.functions = [n for n, _ in self.text.functions]
        self.code = self._code()

    def _code(self) -> list:
        """The lines without their comments."""
        out = list(self.lines)
        scan = shell_text._Scan(self.source, shell_text.Text())
        for kind, text, line, _ in scan.tokens():
            if kind == "comment":
                out[line - 1] = out[line - 1][:len(out[line - 1]) - len(text)]
        return out

    def of(self, func: str) -> list:
        return [c for c in self.commands if c.func == func]


def _tool(word: str) -> str:
    """The variable name of a word that is one tool variable in double quotes, or ""."""
    m = re.fullmatch(r'"\$(T_[A-Za-z0-9_]+)"', word)
    return m.group(1) if m else ""


def tool_variable(program: str) -> str:
    return "T_" + re.sub(r"[^a-z0-9]", "_", program)


def lint_runner(package_kit, modified: bool = False) -> list:
    r, out = _Runner(package_kit), []

    def bad(rule, line, text):
        out.append(Finding(rule, "%s:%d" % (kit.RUNNER_FILE, line), text))

    for line, text in r.text.oddities:
        bad("K08" if "process substitution" in text else "K11" if "arithmetic command" in text else "K01", line, text)
    _source_form(r, modified, bad)
    _words(r, package_kit, bad)
    _forbidden(r, package_kit, bad)
    _expansion_rules(r, bad)
    _files(r, bad)
    _signals(r, bad)
    _wrapper(r, bad)
    _dispatch(r, package_kit, bad)
    _speech(r, bad)
    return out


def _source_form(r, modified, bad) -> None:
    if any(b != 10 and not 32 <= b <= 126 for b in r.data) or not r.data.endswith(b"\n"):
        bad("K15", 1, "a byte that is no printable ASCII and no line end, or no line end at the end")
    for n, ln in enumerate(r.lines, 1):
        if len(ln) > MAX_WIDTH:
            bad("K15", n, "a line of %d bytes" % len(ln))
    if len(r.lines) - 1 > MAX_LINES and not modified:
        bad("K15", len(r.lines) - 1, "%d lines, at most %d" % (len(r.lines) - 1, MAX_LINES))
    if [(n, k) for _, n, k in r.text.regions] != list(REGIONS):
        bad("K37", r.text.regions[0][0] if r.text.regions else 1, "the region marks are not the fourteen, once each and in their order")
    first = r.text.regions[0][0] if r.text.regions else len(r.lines)
    if any(ln.strip() and not ln.startswith("#") for ln in r.lines[:first - 1]):
        bad("K37", 1, "a line that is no comment before the first region")
    for name, line in r.text.functions:
        if r.functions.count(name) > 1:
            bad("K37", line, "the function %s is defined more than once" % name)
    for c in r.commands:
        if c.name == "unset" and "-f" in c.words:
            bad("K37", c.line, "unset -f")


def _words(r, package_kit, bad) -> None:
    """Command words: one wrapper, no variable, nothing outside the lists."""
    execs = [c for c in r.commands if c.name == "exec"]
    if [("start" if not c.func and c.region == "start" else c.func) for c in execs] != ["start", "timer_test", "run_step"]:
        bad("K01", execs[0].line if execs else 1, "exec stands elsewhere than in the re-exec line, in timer_test and in run_step")
    for c in execs:
        if c.func == "timer_test" and len(c.words) > 1 or c.func == "run_step" and c.words[1:] != ['"$@"'] or not c.func and c.words[1:2] != [FIXED_PATHS[0]]:
            bad("K01", c.line, "an exec with other words than its place allows")
    for c in r.commands:
        name = c.name
        if not name:
            continue
        if name.startswith(("$", '"$', "'")):
            bad("K03", c.line, "a command word that is expanded or quoted")
        elif name == SLEEP:
            if c.func != "nap":
                bad("K16", c.line, "sleep outside nap")
        elif name.rsplit("/", 1)[-1] in ("eval", "source", "."):
            bad("K13", c.line, "%s" % name)
        elif name == "echo":
            bad("K10", c.line, "echo")
        elif name in ("let", "declare", "typeset"):
            bad("K11", c.line, name)
        elif name.rsplit("/", 1)[-1] == "timeout":
            bad("K16", c.line, "timeout")
        elif name.rsplit("/", 1)[-1] in ("sort", "mktemp", "tee", "less", "more"):
            bad("K18", c.line, name)
        elif name not in BUILTINS and name not in r.functions:
            bad("K01", c.line, "a command word that is no listed built-in and no function of the runner: %s" % name[:40])
    programs = {p for t in package_kit.templates.values() for p in t.programs()}
    allowed = {"%s/%s" % (d, p) for d in kit.PATH_DIRS for p in programs} | set(FIXED_PATHS)
    for n, ln in enumerate(r.code, 1):
        for path in re.findall(r"(?<![A-Za-z0-9_.$}/-])(?:/usr)?/s?bin/[A-Za-z0-9_.-]+", ln):
            if path not in allowed:
                bad("K02", n, "a program path that is no candidate of the table: %s" % path)
        if "`" in re.sub(r"'[^']*'", "", ln):
            bad("K13", n, "a backquote")
    for e in r.text.expansions:
        if e.text.startswith("$(") and not e.text.startswith("$(("):
            if e.func not in CAPTURES:
                bad("K13", e.line, "$( ) outside the functions that may read the output of a start")
            if re.search(r"(^|[\s;(])case\s", e.text):
                bad("K13", e.line, "a case inside $( )")


def _forbidden(r, package_kit, bad) -> None:
    """Never-run forms, pipes, here-documents, brace expansion, and words bash versions read apart."""
    never = never_patterns(package_kit)
    variables = {tool_variable(p): p for t in package_kit.templates.values() for p in t.programs()}
    for c in r.commands:
        words = [shell_text.literal(w) if shell_text.literal(w) is not None else "<x>" for w in c.words]
        if c.name == "run_step" and len(c.words) > 4:
            words = [variables.get(_tool(c.words[4]), "<x>")] + words[5:]
        elif words:
            words[0] = words[0].rsplit("/", 1)[-1]
        call = " ".join(words)
        for number, kind, rx in never:
            if kind != "form" and call and rx.search(call):
                bad("K04", c.line, "never-run row %s: %s" % (number, call[:60]))
        if c.before == "|" or c.after == "|":
            bad("K08", c.line, "a pipeline")
        for op, _, _ in c.redirs:
            if op.startswith("<<"):
                bad("K09", c.line, "a here-document or a here-string")
        if c.name == "set" and any(re.fullmatch(r"-[a-zA-Z]*u[a-zA-Z]*|nounset", w) for w in c.words[1:]):
            bad("K26", c.line, "set -u")
    for n, ln in enumerate(r.code, 1):
        for number, kind, rx in never:
            if kind == "form" and rx.search(ln) and not (number == "54" and "BASHPID" in ln):
                bad("K04", n, "never-run row %s" % number)
        if "<<" in ln:
            bad("K09", n, "<<")
        if "BASHPID" in ln:
            bad("K28", n, "$BASHPID")
        if "127)" in ln:
            bad("K29", n, "the exit code 127")
        if "$PWD" in ln or "${PWD" in ln:
            bad("K34", n, "a use of $PWD")
    for line, _, kind, text, c in r.text.strings:
        if kind == "literal" and re.search(r"\{[^{}]*(,|\.\.)[^{}]*\}", text):
            bad("K12", line, "a brace expansion")
    starts = [" ".join(c.words) for c in r.commands if not c.func and c.region == "start"]
    for option, rule in (("+B", "K12"), ("-C", "K18"), ("-f", "K17")):
        if "set " + option not in starts:
            bad(rule, 1, "set %s does not stand in the start block" % option)


def _expansion_rules(r, bad) -> None:
    """Quoting and arithmetic."""
    for e in r.text.expansions:
        if e.text.startswith("$*") or e.text.startswith("${*"):
            bad("K17", e.line, "$*")
        if e.quoted or e.place != "word" or e.text.startswith("$(("):
            continue
        marked = MARKED.search(r.lines[e.line - 1]) and e.splits
        if not marked:
            bad("K17", e.line, "an expansion outside double quotes: %s" % e.text[:40])
    for line, func, text in r.text.arith:
        text = re.sub(r"\$\{#\w+(\[@\])?\}|\[\$?n_\w+\]", " ", text)       # a count, and an index that was checked
        names = re.findall(r"(?<![A-Za-z0-9_])[A-Za-z_][A-Za-z0-9_]*", text)
        if any(not n.startswith("n_") for n in names):
            bad("K11", line, "a variable in arithmetic without the prefix n_: %s" % text.strip()[:40])
        if re.search(r"\b10+00\b", text) and re.search(r"[*/]\s*10+00\b|\b10+00\s*\*", text):
            bad("K14", line, "a decimal multiplier")
        if re.search(r"\$\(|\[", text):
            bad("K11", line, "a start or an index inside arithmetic")
    numeric = ("-eq", "-ne", "-gt", "-ge", "-lt", "-le")
    number = re.compile(r'-?\d+|"\$n_\w+"|"\$\{n_\w+\}"|"\$#"|"\$\{#\w+(\[(@|\$?n_\w+|\d+)\])?\}"|"?\$\(\(.*\)\)"?', re.S)
    for c in r.commands:
        if c.name == "[":
            for i, w in enumerate(c.words):
                if w in numeric and not (number.fullmatch(c.words[i - 1]) and i + 1 < len(c.words) and number.fullmatch(c.words[i + 1])):
                    bad("K11", c.line, "a numeric test of a value that was not checked")
        given = list(c.assigns) + (c.words[1:] if c.name in ("local", "export") else [])
        for a in given:
            m = re.match(r"(n_\w+)(\+?)=(.*)\Z", a, re.S)
            if m and not re.fullmatch(r'-?\d+|"?\$\{?n_\w+\}?"?|"?\$#"?|\$\(\(.*\)\)|', m.group(3), re.S) and not (c.func == "num" and a == "n_num=$v"):
                bad("K11", c.line, "%s is assigned from an unchecked value" % m.group(1))
            for index in re.findall(r"\A\w+\[((?:[^\[\]]|\[[^\]]*\])*)\]\+?=", a):
                if not re.fullmatch(r"\d+|\$?\{?n_\w+\}?|\$\(\(.*\)\)|\"\$n_\w+\"|\$\{#\w+\[@\]\}", index):
                    bad("K11", c.line, "an array index that was not checked")
        if c.name == "read" and any(w.startswith("n_") for w in c.words[1:]):
            bad("K11", c.line, "read into an n_ variable")
        if c.name == "ulimit" and "-f" in c.words and not re.fullmatch(r'"\$n_\w*_kib"', c.words[-1]):
            bad("K14", c.line, "ulimit -f takes a value in KiB")
        for w in c.words + c.assigns:
            m = re.search(r"\b\w*(_kb|_mb|_gb|_mib)\b", w)
            if m:
                bad("K14", c.line, "a size that is not in KiB: %s" % m.group(0))
    for line, _, name in r.text.loops:
        if name.startswith("n_"):
            bad("K11", line, "a loop over an n_ variable")
    for line, _, body in r.text.tests:
        if any(w in numeric for w in body):
            bad("K11", line, "a numeric test inside [[ ]]")
        for i, w in enumerate(body):
            if w == "=~" and (i + 1 >= len(body) or re.search(r"[\"']", body[i + 1])):
                bad("K27", line, "a quoted pattern behind =~")


def _files(r, bad) -> None:
    """What the runner reads, writes and enters with built-ins."""
    known = ('"$OUT', '"$B/', '"$B"', '"/proc/', '"/sys/', "/proc/", "/sys/", "/dev/null")
    tests = {"-" + c for c in "abcdefghkprstuwxGLNOS"}
    for c in r.commands:
        free = c.func in MOUNT_HELPERS or c.func == LOOKUP
        words = c.words
        if c.name in ("[", "[["):
            operands = [words[i + 1] for i, w in enumerate(words[:-1]) if w in tests and (i == 1 or words[i - 1] in ("!", "&&", "||", "-a", "-o", "("))]
            operands += [x for i, w in enumerate(words[1:-1], 1) if w in ("-ef", "-nt", "-ot") for x in (words[i - 1], words[i + 1])]
            if words == ["[", '"$up"', "-ef", '"$anchor"', "]"]:
                operands = []
            for o in operands:
                if not free and not o.startswith(known):
                    bad("K30", c.line, "a file test outside the helper that tests the mount: %s" % o[:40])
        for op, number, target in c.redirs:
            if op == "<" and c.name == "read" and not free and not target.startswith(known):
                bad("K30", c.line, "a read from a path outside the helper: %s" % target[:40])
            if op in (">", ">>", "<>", ">|", "&>") and target != "/dev/null" and not target.startswith(WRITE_TARGETS) and c.func != EMPTIER:
                bad("K18", c.line, "a write to a place that is not the output folder: %s" % target[:40])
            if op == ">|" and c.func != EMPTIER:
                bad("K33", c.line, ">| outside the one function that empties a copy")
        if c.name == "set" and "+f" in words and not free:
            globs = [w for x in r.of(c.func) for w in x.words[1:] + x.assigns if any(k == "literal" and "*" in t for k, t, _ in shell_text.pieces(w))]
            if not globs or any(not g.startswith(('"$B/', '"$OUT/')) for g in globs):
                bad("K30", c.line, "pattern expansion outside the helper, and not below the output folder")
        if c.name == "cd":
            here = [x for x in r.of(c.func) if x.line >= c.line] if c.func else []
            proof = any(x.words == ["[", '"$up"', "-ef", '"$anchor"', "]"] for x in here)
            if words[1:] != ["/"] or c.func or c.region != "start":
                if words[1:3] != ["-P", "--"] or c.func != SAFE_ENTER or not proof:
                    bad("K34", c.line, "cd in another form, or without the proof of the place behind it")
    if sum(1 for c in r.commands for op, _, _ in c.redirs if op == ">|") > 1:
        bad("K33", 1, ">| more than once")
    splits = [(n, ln.split("#")[0].strip() if "##" not in ln else ln.strip()) for n, ln in enumerate(r.lines, 1) if "##*) }" in ln]
    for n, ln in splits:
        func = next((name for name, line in reversed(r.text.functions) if line <= n), "")
        if func not in STAT_READERS or not ln.startswith(STAT_SPLIT):
            bad("K31", n, "a stat line is split elsewhere than in the four readers, or in another form")


def _signals(r, bad) -> None:
    """Traps, waits and kills."""
    seen = set()
    for c in r.commands:
        if c.name == "trap":
            body, names = shell_text.literal(c.words[1]) if len(c.words) > 1 else None, c.words[2:]
            plain = body is not None and re.fullmatch(r"(\w+=\w*(; ?|\Z))*", body) is not None
            if names == ["EXIT"]:
                handler = [x for x in r.of(body or "")]
                if not any("FAILED:" in w for x in handler for w in x.words):
                    bad("K07", c.line, "the EXIT handler does not print FAILED:")
            elif not plain:
                bad("K07", c.line, "a trap that does more than assign variables")
            if c.func not in ("arm", "run_step", "") or not c.func and c.region != "start":
                bad("K07", c.line, "a trap outside the start block, arm and run_step")
            if not c.func:
                seen.update(names)
                if names == ["PIPE"] and (body or c.line > 10):
                    bad("K25", c.line, "trap '' PIPE is not among the first ten lines")
    for name in ("EXIT", "INT", "TERM", "HUP"):
        if name not in seen:
            bad("K07", 1, "no trap for %s in the start block" % name)
    if "PIPE" not in seen:
        bad("K25", 1, "no trap '' PIPE")

    reads = 0
    for i, c in enumerate(r.commands):
        if c.name == "wait" and len(c.words) < 2:
            bad("K19", c.line, "wait without a process")
        behind = i and r.commands[i - 1].name == "wait" and r.commands[i - 1].line == c.line
        if any("$?" in w for w in c.words + c.assigns) and behind:
            reads += 1
            if c.func != "run_step":
                bad("K29", c.line, "the status of wait is read outside run_step")
        if c.name != "kill":
            continue
        target = c.words[-1]
        if c.func not in KILLERS:
            bad("K20", c.line, "kill in a function that may not signal")
        elif target not in ('"$child"', '"$W"', '"$s"', '"$1"', '"$ME"') or len(c.words) > 3 or len(c.words) == 3 and not re.fullmatch("-(TERM|KILL|USR1)", c.words[1]):
            bad("K20", c.line, "kill of something that is no child, no watcher and not the runner")
        before = [x for x in r.commands[:i] if x.func == c.func and x.group >= c.group]
        if target == '"$ME"' and not any(x.words == ["[", '"$PP"', "=", '"$ME"', "]"] for x in before[-2:]):
            bad("K20", c.line, "a signal to the runner without the parent test before it")
        if target in ('"$child"', '"$W"', '"$1"') or target == '"$s"' and c.func == "nap":
            test = next((n for n in range(len(before) - 1, -1, -1) if before[n].name in ("mine", "same") and target in before[n].words), None)
            if test is None or any(x.name in ("wait", "nap") or x.name == "read" and "-t" in x.words for x in before[test + 1:]) \
                    or c.func == "disarm" and before[test].line != c.line:
                bad("K35" if c.func != "orphan" else "K20", c.line, "a signal to a stored number without a fresh test that it is still ours")
    if reads != 1:
        bad("K19", 1, "the status of wait is read on %d lines, not on one" % reads)
    for c in r.commands:
        if c.name == "read" and "-t" in c.words and ("<&", "", "9") in c.redirs and c.func not in ("nap", "timer_test"):
            bad("K16", c.line, "a timed read outside nap and timer_test")


def _wrapper(r, bad) -> None:
    """The step's subshell: what stands before exec, and where its streams go."""
    body = [c for c in r.of("run_step")]
    inner = [c for c in body if c.group]
    at = next((i for i, c in enumerate(inner) if c.name == "exec"), None)
    if at is None:
        bad("K06", 1, "run_step has no exec in a subshell")
        return
    line, words = inner[at].line, [" ".join(c.words) for c in inner[:at]]
    stream = next((c for c in body if not c.group and not c.words and len(c.redirs) == 3 and c.line >= line), None)
    if stream is None or stream.before != "&" or [(op, n, t) for op, n, t in stream.redirs] != [(">", "", '"$o"'), (">", "2", '"$e"'), ("<", "", '"$IN"')]:
        bad("K06", line, "the subshell is not started in the background with its three streams")
    begin = next((i for i, w in enumerate(words) if w.startswith("record_begin")), None)
    limit = [i for i, w in enumerate(words) if w.startswith("ulimit -f")]
    if begin is None or not limit or begin > limit[0]:
        bad("K06", line, "the begin record is not written before the file-size limit is set")
    if "trap '' XFSZ" not in words or "ulimit -c 0" not in words:
        bad("K24", line, "trap '' XFSZ and ulimit -c 0 do not both stand before exec")
    if not limit or limit[-1] != at - 1 or inner[at].redirs != [(">&", "9", "-")]:
        bad("K24", line, "ulimit -f is not the last command before exec")
    for i in limit[:-1]:
        if [c.name for c in inner[i + 1:i + 3]] != ["p_env", "exit"]:
            bad("K24", inner[i].line, "something follows ulimit -f")
    for c in body:
        given = c.assigns + (c.words[1:] if c.name == "local" else [])
        for a in given:
            m = re.match(r"([oe])=(.*)\Z", a)
            # /dev/stdout is for the starts before the folder exists, whose caller reads them through $( )
            if m and not m.group(2).startswith(("/dev/null", "/dev/stdout", '"$B/', '"$OUT/work/')):
                bad("K06", c.line, "a stream that does not go into the bundle tree")


def _skeleton(raw: str) -> str:
    """A word of a call with every expansion as one mark."""
    return re.sub("\0+", "\0", "".join("\0" if k in ("var", "sub", "arith") else t[1:] if k == "escaped" else t for k, t, _ in shell_text.pieces(raw)))


def _pattern_skeleton(word: str) -> str:
    return re.sub("\0+", "\0", re.sub(r"<[^<>]+>|(?<!%)\{(T|[a-z]+)\}", "\0", word))


def _fits(call: list, words: list) -> bool:
    """Whether the words of a call are the words of a pattern, in order, with a quoted expansion for each placeholder."""
    if not words:
        return not call
    word = words[0]
    if word.startswith("[") and word.endswith("]"):               # a word that may be left out
        return _fits(call, words[1:]) or bool(call) and _skeleton(call[0]) in ("\0", _pattern_skeleton(word[1:-1])) and _fits(call[1:], words[1:])
    if not call:
        return False
    plain, tail = re.sub(r"\[[^\]]*\]$", "", word), re.search(r"\[[^\]]*\]$", word)
    got, form = _skeleton(call[0]), _pattern_skeleton(word)
    # A path below the output folder, or one operand of the program, may stand in one variable.
    whole = "\0" if word in OPERANDS else re.sub(r"(\A|=)\0/.*", "\\1\0", form)
    same = got == whole or got == form or len(word) > LONG_WORD and got == "\0" or bool(tail) and not re.search(r"\[:|\[\^", word) \
        and got in (_pattern_skeleton(plain), _pattern_skeleton(plain) + "\0")
    return same and _fits(call[1:], words[1:])


def _dispatch(r, package_kit, bad) -> None:
    """Tool variables, and the arms against the rows of the table."""
    templates = {i: t for i, t in package_kit.templates.items() if t.kind == "template"}
    programs = {p for t in templates.values() for p in t.programs()}
    found = [c for c in r.commands if c.name == "find_tool"]
    for c in found:
        if c.region != "tools" or c.func or len(c.words) != 2 or shell_text.literal(c.words[1]) != c.words[1]:
            bad("K38", c.line, "find_tool outside the region tools, or not with one literal name")
    if sorted(c.words[1] for c in found if len(c.words) == 2) != sorted(programs):
        bad("K38", found[0].line if found else 1, "find_tool is not called once for each program name of the table")
    for c in r.commands:
        if c.func == "find_tool":
            continue
        given = [a.split("=")[0] for a in c.assigns]
        if c.name in ("read", "local", "export", "unset") or c.name == "printf" and "-v" in c.words:
            given += [w.split("=")[0].strip('"') for w in c.words[1:]]
        if any(g.startswith("T_") for g in given):
            bad("K38", c.line, "a tool variable is set outside the program lookup")
    if any(name.startswith("T_") for _, _, name in r.text.loops):
        bad("K38", 1, "a tool variable is a loop variable")

    runs = [c for c in r.commands if c.name == "run_step" and c.words[1:] != ['"$ID"', "60", "term-kill"]]
    where = {c.func for c in runs}
    if len(where) != 1:
        bad("K39", runs[0].line if runs else 1, "run_step is called in %d functions, not in the one dispatch" % len(where))
        return
    func = where.pop()
    labels = [(line, x) for line, f, names, depth in r.text.labels if f == func and depth == 1 for x in names]
    if any(re.search(r"[*?\[\"'$]", x) for _, x in labels):
        bad("K03", labels[0][0], "a label of the dispatch that is no literal")
    if sorted(x for _, x in labels) != sorted(templates):
        bad("K02", labels[0][0] if labels else 1, "the labels of the dispatch are not the ids of the table: %s"
            % " ".join(sorted(set(x for _, x in labels) ^ set(templates)))[:200])
    priority = collections.Counter()
    for c in runs:
        row = templates.get(c.arms[0][0]) if c.arms and len(c.arms[0]) == 1 else None
        if row is None or len(c.words) < 5:
            bad("K39", c.line, "a call of run_step outside an arm of the dispatch")
            continue
        variable = _tool(c.words[4])
        forms = [(p, w) for p, w in calls(row) if tool_variable(p) == variable]
        if not variable or c.group or c.sub:
            bad("K38", c.line, "the program word of run_step is not one tool variable")
        elif not forms:
            bad("K39", c.line, "%s: the tool variable is not that of the row's program" % row.id)
        elif not any(_fits(c.words[5:], w) for _, w in forms):
            bad("K39", c.line, "%s: the words of the arm are not those of the row" % row.id)
        if c.words[2] not in row.all_values("deadline") or c.words[3] != row.kill:
            bad("K39", c.line, "%s: the deadline or the kill policy is not the row's" % row.id)
        priority[variable] += variable in ("T_renice", "T_ionice")
        if row.id == "i-renice" and not re.fullmatch(r'[1-9]|1[0-9]|"\$n_\w+"', c.words[5] if len(c.words) > 5 else ""):
            bad("K36", c.line, "the nice value is no literal from 1 to 19 and no checked value of the start")
    if priority["T_renice"] != 2 or priority["T_ionice"] != 1:
        bad("K36", 1, "renice is dispatched from two lines and ionice from one")


def _speech(r, bad) -> None:
    """What the runner prints, and by which function."""
    def elsewhere(func):
        """Whether every call of a function sends its output into a file or into $( )."""
        found = [x for x in r.commands if x.name == func]
        return bool(found) and all(x.sub or any(op in (">", ">>") and n in ("", "1") for op, n, _ in x.redirs) for x in found)

    for c in r.commands:
        if c.name == "printf":
            form = c.words[3] if c.words[1:2] == ["-v"] and len(c.words) > 3 else c.words[1] if len(c.words) > 1 else ""
            if not re.fullmatch(r"'[^']*'", form):
                bad("K10", c.line, "the format of printf is no single-quoted literal")
            if c.func != SCREEN and c.words[1:2] != ["-v"] and not c.sub and not any(op in (">", ">>", ">|") and n in ("", "1") for op, n, _ in c.redirs) \
                    and not (c.func == SAFE_ENTER and (">&", "", "2") in c.redirs) and not elsewhere(c.func):
                bad("K25", c.line, "a write to the screen outside the one function for it")
        if c.name == SCREEN and c.condition:
            bad("K25", c.line, "a write to the screen decides what runs next")
        if c.name in ("record_skipped", "record_refused") and len(c.words) > 2:
            word = shell_text.literal(c.words[2])
            if word is not None and word not in REASONS[c.name[7:]]:
                bad("K21", c.line, "a reason that is not on the closed list: %s" % word[:30])
    for line, _, kind, text, _ in r.text.strings:
        if kind in ("single", "double") and VERDICTS.search(text):
            bad("K21", line, "a word that reads as a verdict: %s" % VERDICTS.search(text).group(0))
        for word, reason in re.findall(r"\b(skipped|refused) \(([a-z-]+)\)", text):
            if reason not in REASONS[word]:
                bad("K21", line, "a reason that is not on the closed list: %s" % reason[:30])


# ----------------------------------------------------------------- all

def lint(package_kit, modified: bool = False) -> list:
    """Every finding of the kit. modified: for the kit of a field fix the two size counts are reported and fail on nothing."""
    if isinstance(package_kit, kit.WindowsKit):
        return [Finding(*f) for f in lint_win.lint(package_kit)] + lint_specs(package_kit)
    out = lint_tables(package_kit, modified) + lint_specs(package_kit)
    if kit.RUNNER_FILE in package_kit.data:
        out += lint_runner(package_kit, modified)
    return out


def sizes(package_kit) -> tuple:
    """(rows of the template table, lines of the runner or None)."""
    runner = package_kit.data.get(package_kit.runner_file)
    return sum(1 for r in package_kit.templates.values() if r.kind == "template"), runner.count(b"\n") if runner is not None else None


def require(package_kit, modified: bool = False) -> None:
    """Refuse a kit that fails a rule: the call of package.py build."""
    found = lint(package_kit, modified)
    if found:
        f = found[0]
        raise core.Refused("the kit fails %d rule check(s) of lint_kit.py, first %s at %s: %s" % (len(found), f.rule, f.place, f.text))


def write_sums(path: str = None) -> str:
    """Write SHA256SUMS over the kit files; returns the kit hash, which the release records in lha/kit.py."""
    k = kit.load(path)
    core.write_file(os.path.join(k.path, kit.LIST_FILE), k.sums())
    os.chmod(os.path.join(k.path, kit.LIST_FILE), 0o644)
    return kit.load(path).hash


EFFECTS = (("loads_module", "kernel module"), ("starts_service", "starts a service"), ("talks_to_daemon", "asks a daemon"), ("leaves_host", "leaves the host"),
           ("writes_outside", "writes outside its folder"), ("writes_into_log", "enters a log"), ("opens_processes", "opens processes"),
           ("executes_audited_binary", "runs an audited program"), ("security_product_may_act", "a security product may act"))


def lists(package_kit) -> str:
    """The lists of references/host-linux.md or host-windows.md, printed from the kit's own tables. A test compares the two; nobody types them."""
    from lha import criteria
    from lha.catalogue import Catalogue
    text, windows = Catalogue("en").text, isinstance(package_kit, kit.WindowsKit)
    say = {k: (text.get(k + ".win", v) if windows else v) for k, v in dict({k[:-4]: v for k, v in text.items() if windows and k.endswith(".win")}, **text).items()}

    def cut(text, n):
        text = re.sub(r"\s*\((?=[^()]*(?:LIN|R0\d|TO-TEST|VERIFIED|MAN-|T\d))[^()]*\)", "", text)
        text = re.sub(r"\s+- (?:LIN|R0\d)[^;]*$|\s+- gated\b", "", text).replace("|", "\\|").strip()
        return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + " ..."
    out = ["### What is collected", "", "| Category | What | This release | Not collected |", "|---|---|---|---|"]
    for r in criteria.library().categories.values():
        out.append("| %s | %s | %s | %s |" % (r["category"], say["plan.cat." + r["category"]], r["v1"], say.get("plan.gap." + r["category"], "-") if r["v1"] != "yes" else "-"))
    out += ["", "### Programs the kit can start", "", "| Template | Program | Data class | Consent | Heavy | Beyond a read |", "|---|---|---|---|---|---|"]
    for r in package_kit.templates.values():
        if r.kind != "template" and not windows:
            continue
        extra = [word + cut(r.cell[c][3:], 90) for c, word in EFFECTS if r.cell[c].startswith("yes")]
        program = cut(r.cell["program"].replace(",", ", "), 60) if r.kind == "template" else "inside PowerShell"
        out.append("| %s | %s | %s | %s | %s | %s |" % (r.id, program, cut(r.cell["class"], 40), cut(r.cell["needs"], 30), cut(r.cell["heavy"], 30), "; ".join(extra) or "-"))
    out += ["", "### What the kit never runs", "", "| Id | Never | Because |", "|---|---|---|"]
    for r in package_kit.never_run:
        out.append("| %s | %s | %s |" % (r["id"], cut(r["text"], 110), cut(r["reason"].split("; instead:")[0], 130)))
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="lint_kit.py", description="Check the kit's tables, specs and runner.")
    ap.add_argument("--write-sums", action="store_true", help="release work: write SHA256SUMS and print the kit hash")
    ap.add_argument("--print-lists", action="store_true", help="release work: the lists of references/host-linux.md")
    ap.add_argument("--windows", action="store_true", help="with --print-lists: those of references/host-windows.md")
    args = ap.parse_args(argv)
    if args.windows:
        core.OS = "windows"
    if args.print_lists:
        print(lists(kit.load()), end="")
        return 0
    if args.write_sums:
        print("kit hash: %s" % write_sums())
        return 0
    k = kit.load()
    windows = lint(kit.load(kit.WIN_KIT_DIR))
    found = lint(k) + windows
    for f in found:
        print("%s  %s  %s" % (f.rule, core.escape(f.place), core.escape(f.text)))
    for r in k.never_run:
        if r["kind"] == "review" or r["pattern"] == "-":
            print("not matched by a pattern: never-run row %s, %s" % (r["id"], r["text"]))
    rows, lines = sizes(k)
    print("%d templates; runner: %s" % (rows, "%d lines" % lines if lines is not None else "not in the kit yet, its rules were not applied"))
    print("%d finding(s)" % len(found))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(core.run_main(main))
