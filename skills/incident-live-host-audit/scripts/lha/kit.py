"""The kits: their tables, sets and classes, what a spec starts on a host, and the check against the release.

A kit is one directory. load() takes the one of this skill; tests pass another
path from Python. No option, environment variable or file selects a kit.

A cell of templates.tsv holds words parted by one blank. Where a cell depends
on a parameter, exceptions stand behind the default as `key=value:cell`; the
first exception that fits wins, `key=` fits any value, `&` joins two keys. The
cell `pattern` holds whole argument patterns, parted by ` || `, written the
same way: `key=value: <words>`.
"""
from __future__ import annotations

import hashlib
import os
import re
import shlex
import stat

from . import core, grammar

RELEASE_KIT_SHA256 = "9bce57687fa9f384b8ac4af343db3984774b48e85f42042e828dab2187fc11ea"          # set by the release: the SHA-256 of assets/kit/linux/SHA256SUMS
KIT_DIR = os.path.join(core.ASSETS, "kit", "linux")
RELEASE_WIN_KIT_SHA256 = "98a0e648ba07f07818947c8da29098da886147fac1b0774e1b95920646b088de"          # the same for assets/kit/windows
WIN_KIT_DIR = os.path.join(core.ASSETS, "kit", "windows")
WIN_RUNNER_FILE = "lha-collect.ps1"
LIST_FILE = "SHA256SUMS"
RUNNER_FILE = "lha-collect.sh"
MAX_TEMPLATES = 47
MAX_KIT_FILE = 4 * 1024 * 1024
PATH_DIRS = ("/usr/sbin", "/usr/bin", "/sbin", "/bin")
KERNEL_DIRS = ("/proc", "/sys", "/dev")          # no path of a spec lies there; /dev/shm may
EFFECTS = ("loads_module", "starts_service", "talks_to_daemon", "leaves_host", "writes_outside", "writes_into_log",
           "opens_processes", "executes_audited_binary", "security_product_may_act")
COLUMNS = {
    "templates.tsv": ("order id kind program pattern output starts stats params param_if needs privilege stages runner gate daemon class locations fact_kind roots "
                      "content provenance step_class time_basis deadline kill cap_kib size_kib after_cap exit_ok exit_ok_note err_ok heavy "
                      + " ".join("%s %s_measured" % (e, e) for e in EFFECTS) + " serves source").split(),
    "sets.tsv": "set kind used_by members runner_use scope only directories copies limits note".split(),
    "never-run.tsv": "id kind pattern text reason source".split(),
}


# ------------------------------------------------------------------ cells

_EXCEPTION = re.compile(r"([a-z][a-z0-9-]*=[^ :&]*(?:&[a-z][a-z0-9-]*=[^ :&]*)*):(.*)", re.S)


def _choice(word: str) -> tuple:
    m = _EXCEPTION.fullmatch(word)
    return (dict(p.split("=", 1) for p in m.group(1).split("&")), m.group(2).strip()) if m else ({}, word)


def _choices(cell: str) -> list:
    """[(selector, cell)], the default (no selector) last; several bare words are one default."""
    words = [_choice(w) for w in cell.split(" ")]
    return [w for w in words if w[0]] + [({}, " ".join(c for want, c in words if not want))]


def pick(choices: list, values: dict) -> str:
    """The first cell whose selector fits these values."""
    for want, cell in choices:
        if all(k in values and v in ("", str(values[k])) for k, v in want.items()):
            return cell
    return ""


def _words(cell: str, sep: str = " ") -> tuple:
    return () if cell == "-" else tuple(cell.split(sep))


def _number(cell: str):
    return None if cell in ("-", "none") else int(cell)


# -------------------------------------------------------------- table rows

class Param:
    """One parameter: name:type[:range or list], the name with ? where it is optional.

    only: what it goes with. With `since:sel=since` it stands exactly where sel
    is since; with `skip:path=` it may stand where there is a path, and nowhere else.
    """

    def __init__(self, text: str, only: dict):
        name, self.kind, *rest = text.split(":")
        self.name, self.only = name.rstrip("?"), only
        self.may_miss = name.endswith("?") and set(only.values()) <= {""}
        self.values = tuple(rest[0].split(",")) if self.kind == "enum" else ()
        self.low, self.high = (int(x) for x in rest[0].split("-")) if self.kind == "uint" else (None, None)

    def applies(self, texts: dict) -> bool:
        return all(k in texts and v in ("", texts[k]) for k, v in self.only.items())

    def accepts(self, value: bytes) -> bool:
        if self.kind == "enum":
            return value.decode("utf-8", "surrogateescape") in self.values
        return grammar.is_type(self.kind, value) and (self.kind != "uint" or self.low <= int(value) <= self.high)


class Template:
    """One row of templates.tsv with typed fields; `cell` holds the text of every column."""

    DEPENDS = ("program", "output", "starts", "needs", "stages", "gate", "provenance", "deadline", "cap_kib", "heavy")

    def __init__(self, cell: dict):
        self.cell = cell
        self.id, self.kind = cell["id"], cell["kind"]
        self.order = _number(cell["order"])
        words = _words(cell["params"])
        only = {k: dict([v.split("=", 1)]) for k, v in (w.split(":", 1) for w in _words(cell["param_if"]))}
        self.targets = tuple(words[0][7:].split(",")) if words and words[0].startswith("target:") else ()
        self.params = tuple(Param(w, only.get(re.split("[?:]", w)[0], {})) for w in words[1 if self.targets else 0:])
        self.runner = cell["runner"] == "yes"
        self.in_spec = cell["stages"] != "-"
        self.cls, self.fact_kind = cell["class"], cell["fact_kind"]
        self.locations, self.roots = _words(cell["locations"]), _words(cell["roots"])
        self.content, self.step_class = cell["content"], cell["step_class"]
        self.kill, self.after_cap = cell["kill"], cell["after_cap"]
        self.stats = int(cell["stats"])
        self.size_kib = _number(cell["size_kib"])
        self.exit_ok = frozenset(int(x) for x in _words(cell["exit_ok"]))
        self.err_ok = "" if cell["err_ok"] == "-" else cell["err_ok"]
        self.effects = {e: (cell[e], cell[e + "_measured"]) for e in EFFECTS}
        self.serves = _words(cell["serves"], ",")
        self.choices = {c: _choices(cell[c]) for c in self.DEPENDS}
        self.patterns = [_pattern(p) for p in cell["pattern"].split(" || ")]

    def value(self, column: str, values: dict) -> str:
        return pick(self.choices[column], values)

    def all_values(self, column: str) -> list:
        return [v for _, v in self.choices[column] if v]

    def programs(self) -> list:
        """Every program name the row can start, a fallback after the one it stands in for."""
        return [] if self.cell["program"] == "-" else [p for v in self.all_values("program") for p in v.split(",")]

    def words(self, values: dict) -> list:
        """The argument pattern for these values, one element per word; placeholders stay as written."""
        return split_words(pick(self.patterns, values))


def _pattern(text: str) -> tuple:
    m = re.match(r"([a-z]+=[^ :&]+(?:&[a-z]+=[^ :&]+)*): (.*)\Z", text, re.S)
    return (dict(p.split("=", 1) for p in m.group(1).split("&")), m.group(2)) if m else ({}, text)


def split_words(pattern: str) -> list:
    return [] if pattern in ("-", "") else shlex.split(pattern)


class Set:
    """One row of sets.tsv: a fixed, named list of paths or path patterns that fixed runner code expands.

    Members: /path; a pattern with *; ~/name in the home of each account of the
    scope; !name left out again; <word> filled in by the runner; =rule derived
    by the runner.
    """

    def __init__(self, cell: dict):
        self.cell = cell
        self.name, self.kind, self.scope = cell["set"], cell["kind"], cell["scope"]
        self.members, self.used_by = _words(cell["members"]), _words(cell["used_by"])
        self.literal = tuple(m for m in self.members if m.startswith("/") and not re.search(r"[*<]", m))
        self.only = {k: tuple(v.split(",")) for k, v in (w.split("=", 1) for w in _words(cell["only"]))}
        self.directories = cell["directories"] == "yes"
        self.copies = {k: int(v) for k, v in (w.split("=") for w in _words(cell["copies"]))}
        self.limits = {k: int(v) for k, v in (w.split("=") for w in _words(cell["limits"]))}


# ------------------------------------------------------- fixed runner steps

# The runner's own steps, which no spec can name: group, id, template, category
# of the annex's list, parameters. They are the same in every stage. The two
# capability checks belong to the start-up and run inside the prelude, behind
# the second comparison of the audit settings.
_FIXED = """
start run-kit-stat fs-stat B-01
start run-kit-hash fs-hash B-01
start run-space0 i-space B-01
start run-mkdir i-mkdir B-01
start s0-proc s0-proc B-12
start s0-sock s0-sock B-07
start run-mkfifo i-mkfifo B-01
start run-cap-dd cp-log B-01
start run-cap-tar i-tar B-01 form=gz
prelude pre-clock clock B-02
prelude pre-audit-status auditctl B-05 q=status
prelude pre-audit-rules auditctl B-05 q=rules
prelude pre-sock-listen sock-listen B-06 set=k-tcp
prelude pre-sock-udp rd-fixed B-06 set=k-udp cap=1024
prelude pre-who who B-10
prelude pre-ps ps-short B-12
prelude pre-socks ps-links B-07 view=sock
prelude pre-mods rd-fixed B-19 set=k-mods cap=1024
prelude pre-mac rd-fixed B-55 set=k-mac cap=1024
prelude pre-units unit-states B-47
prelude pre-accounts rd-fixed B-38 set=i-accounts cap=4096
prelude pre-persist-stat fs-stat B-46 set=p-all
prelude pre-persist-hash fs-hash B-46 set=p-all
prelude pre-priv-hash fs-hash B-40 set=c-authz,c-fw,c-mounts
prelude pre-keys-stat fs-stat B-41 set=t-homes-auth
prelude pre-keys-hash fs-hash B-41 set=t-homes-auth
prelude pre-log-list fs-list B-63 set=log-dirs depth=2
prelude pre-log-first log-edge B-64 set=l-first edge=first
prelude pre-log-last log-edge B-64 set=l-last edge=last
prelude pre-backup fs-list B-58 set=k-backup depth=1
prelude pre-netstat-l netstat B-07 view=listen
preserve keep-audit-old z-log B-65 set=l-audit
preserve keep-jr-old cp-log B-66
preserve keep-ju jr-meta B-66 q=usage
preserve keep-j jr-export B-66
preserve keep-logs z-log B-65 set=l-keep
preserve keep-derived z-log B-65 set=l-derived
epilogue epi-mods rd-fixed B-19 set=k-mods cap=1024
epilogue epi-units unit-states B-47
epilogue epi-sock-listen sock-listen B-06 set=k-tcp
epilogue epi-sock-udp rd-fixed B-06 set=k-udp cap=1024
epilogue epi-clock clock B-02
earlier e-earlier fs-stat B-36
end run-manifest0 fs-hash B-01
end run-pack i-tar B-01 form=gz
granted p-delcopy px-copy B-15 set=x-deleted-exe
"""


def _fixed(text: str = _FIXED) -> dict:
    out = {}
    for line in text.strip().split("\n"):
        group, step_id, template, serves, *params = line.split()
        out[step_id] = (group, grammar.Step(step_id, template, serves, "none", dict(p.split("=") for p in params)))
    return out


FIXED_STEPS = _fixed()

# The Windows runner's own steps. It writes the list of its kit first and has no records for what it does after the last step.
_WIN_FIXED = """
start run-kit-hash win-self B-01
prelude pre-clock win-clock B-02
prelude pre-net win-net B-06 q=listen
prelude pre-sessions win-session B-10
prelude pre-ps win-proc B-12 q=list
prelude pre-logs win-log B-63
prelude pre-svc win-svc B-47
prelude pre-drivers win-driver B-19
prelude pre-accounts win-acct B-38
prelude pre-autorun win-reg B-48 q=autorun
prelude pre-agent win-defender B-55 q=state
prelude pre-audit win-audit B-05
preserve keep-logs win-export B-65
epilogue epi-svc win-svc B-47
epilogue epi-drivers win-driver B-19
epilogue epi-net win-net B-06 q=listen
epilogue epi-clock win-clock B-02
"""
WIN_FIXED_STEPS = _fixed(_WIN_FIXED)


def fixed_steps() -> dict:
    return WIN_FIXED_STEPS if core.OS == "windows" else FIXED_STEPS

# Where the prelude's and the preservation's steps stand in the probe: each
# goes before the spec step named here, p-delcopy right behind p-delexe, the
# rest of the preservation behind the last spec step. In every later stage the
# prelude is one block in front.
_PROBE_BEFORE = {
    "p-dmesg": "pre-clock pre-audit-status pre-audit-rules",
    "p-sock-all": "keep-audit-old keep-jr-old pre-sock-listen pre-sock-udp",
    "p-sessions": "pre-who", "p-links": "pre-ps", "p-fds": "pre-socks", "p-netstat-a": "pre-netstat-l", "p-moddir": "pre-mods",
    "p-nss": "pre-accounts", "p-persist": "pre-persist-stat pre-persist-hash pre-priv-hash pre-keys-stat pre-keys-hash",
    "p-log-jrn": "pre-mac pre-backup pre-units pre-log-list", "p-jr-boots": "pre-log-first pre-log-last",
}
# An fs-stat start on raw/ alone, before these steps, so that the output caps
# between two listings of raw/ stay inside a quarter of the write budget;
# stretches() shows whether the caps of the table need it.
LIST_RAW_BEFORE = {"probe": ("pre-sock-listen", "p-ps-args")}
PRIORITY_STARTS = 3
PACK_ALLOWANCE = 8               # starts of the pack beside the archiver, outside the ceiling of the stage


# ------------------------------------------------------------------- kit

class Kit:
    """templates, sets, never_run; hash (of SHA256SUMS); data (relative name -> the bytes that were read)."""

    def __init__(self, path: str, data: dict):
        self.path, self.data = path, data
        self.hash = hashlib.sha256(data[LIST_FILE]).hexdigest() if LIST_FILE in data else ""
        self.templates = {r["id"]: Template(r) for r in _table(data, "templates.tsv", "id")}
        self.sets = {r["set"]: Set(r) for r in _table(data, "sets.tsv", "set")}
        self.never_run = _table(data, "never-run.tsv", "id")
        self._literal = {m for s in self.sets.values() for m in s.literal}

    release_hash = property(lambda self: RELEASE_KIT_SHA256)
    runner_file = RUNNER_FILE

    # ---- files

    def sums(self) -> bytes:
        """The list as the hash tool writes it: one line per kit file, by name."""
        return "".join("%s  %s\n" % (hashlib.sha256(d).hexdigest(), n) for n, d in sorted(self.data.items()) if n != LIST_FILE).encode()

    def check_files(self, want: str = "") -> str:
        """Every kit file against the list, both ways, and the list against the release; returns the kit hash.

        want: the hash of a modified kit, from the fix record; the release's otherwise.
        """
        if LIST_FILE not in self.data:
            raise core.Refused("the kit has no %s" % LIST_FILE)
        rows = {}
        for line in self.data[LIST_FILE].decode("ascii", "replace").split("\n")[:-1]:
            m = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9./-]*)", line)
            if not m or m.group(2) in rows:
                raise core.Refused("%s of the kit holds a line of another form" % LIST_FILE)
            rows[m.group(2)] = m.group(1)
        for name in sorted(set(rows) | set(self.data) - {LIST_FILE}):
            if name not in self.data:
                raise core.Refused("the kit differs from the release: %s is missing" % core.escape(name))
            if rows.get(name) != hashlib.sha256(self.data[name]).hexdigest():
                raise core.Refused("the kit differs from the release: %s" % core.escape(name))
        if self.hash != (want or self.release_hash):
            raise core.Refused("the kit differs from the release: %s" % LIST_FILE)
        return self.hash

    def spec_names(self) -> list:
        return sorted(n for n in self.data if n.startswith("specs/"))

    @staticmethod
    def mode_of(name: str) -> str:
        """The package kind of a shipped spec: quick and quick-web-server are both quick."""
        return name.split("-")[0] if name.split("-")[0] in grammar.MODES else "full"

    def shipped(self, name: str) -> grammar.Spec:
        """A shipped spec by its name, for example probe."""
        file = "specs/%s.spec" % name
        if file not in self.data:
            raise core.Refused("the kit has no spec %s" % core.escape(name))
        return grammar.parse_spec(self.data[file], self, mode=self.mode_of(name))

    # ---- sets and paths

    def may_use(self, template_id: str, set_name: str) -> bool:
        return set_name in self.sets and template_id in self.sets[set_name].used_by

    def is_member(self, path: str) -> bool:
        """Whether a path is a literal member of a shipped set, byte for byte; matching a pattern is not enough."""
        return path in self._literal

    def in_roots(self, template_id: str, path: str) -> bool:
        row = self.templates[template_id]
        if row.roots == ("any",):
            return grammar.under(path, "/dev/shm") or not any(grammar.under(path, d) for d in KERNEL_DIRS)
        # the settings of a file are read by path only where the file is one the kit names
        return any(grammar.under(path, r) for r in row.roots) and (row.cls != "config" or self.is_member(path))

    def in_class(self, template_id: str, path: str) -> bool:
        """Whether the path lies where the class of the row holds by itself."""
        row = self.templates[template_id]
        if row.fact_kind == "-":
            return True
        members = [m for s in row.locations for m in self.sets[s].literal]
        return path in members or row.fact_kind == "log-location" and any(grammar.under(path, m) for m in members)

    def data_class(self, template_id: str, path: str = None, facts=()) -> str:
        """The data class of a read: a function of the template and the path.

        facts: (kind, path) of registered fact rows. A path that a row of the
        template's kind names has the class of the row, and for a log so has
        what lies under a named directory. "" = this template may not read this
        path; it is taken with rd-config or cp-inert, and with C10.
        """
        row = self.templates[template_id]
        if path is None or self.in_class(template_id, path) and self.in_roots(template_id, path):
            return row.cls
        named = any(k == row.fact_kind and (path == p or k == "log-location" and grammar.under(path, p)) for k, p in facts)
        return row.cls if named and self.in_roots(template_id, path) else ""

    # ---- what the grammar and spec.py ask about a step

    def value(self, step, column: str) -> str:
        return self.templates[step.template].value(column, step.params)

    def in_mode(self, step, mode: str) -> bool:
        return grammar.MODES[mode] in self.value(step, "stages")

    def least_needs(self, step) -> frozenset:
        """The consents without which the loader takes no such step."""
        need = set(self.value(step, "needs").split("-")) - {"none"}
        row, path = self.templates[step.template], step.params.get("path")
        if path is not None and (not self.in_class(row.id, path) or row.cls == "suspect-file" and not self.is_member(path)):
            need.add("c8")
        return frozenset(need)

    def literals(self, step) -> list:
        """(name, value) of the literal values of the step that no shipped set holds."""
        kinds = {p.name: p.kind for p in self.templates[step.template].params}
        kinds.update({"path": "path", "account": "name", "set": "enum"})
        return [(k, v) for k, v in step.params.items()
                if kinds[k] in ("path", "name", "time") and not (k == "path" and self.is_member(v))]

    def content_tested(self, step) -> bool:
        """Whether the private-key and hash-format test applies to what the step reads."""
        test, path = self.templates[step.template].content, step.params.get("path")
        if test != "derived":
            return test != "no"
        return step.params.get("set") == "l-derived" or path is not None and not self.in_class(step.template, path)

    def heavy(self, step) -> str:
        """no; yes: always; host: on some hosts; size: by the size of its input."""
        return self.value(step, "heavy")

    def deadline(self, step):
        """Seconds, or None."""
        return _number(self.value(step, "deadline"))

    def cap_kib(self, step):
        """The output cap in KiB, or None where the row has none."""
        return _number(self.value(step, "cap_kib"))

    # ---- the order of a run, and what it starts

    def order(self, spec, mode: str, delcopy: bool = False, earlier: bool = False) -> list:
        """Every step of a run in the order it runs, the runner's own included."""
        def group(name):
            return [s for g, s in FIXED_STEPS.values() if g == name]

        if mode == "probe":
            body = []
            for s in spec.steps:
                body += [FIXED_STEPS[i][1] for i in _PROBE_BEFORE.get(s.id, "").split()] + [s]
                if s.id == "p-delexe" and delcopy:
                    body.append(FIXED_STEPS["p-delcopy"][1])
            # a probe spec of the tests need not hold every step the runner's own go before
            body = [s for s in group("prelude") if s not in body] + body + [s for s in group("preserve") if s not in body]
        else:
            body = group("prelude") + spec.steps
        late = [FIXED_STEPS[i][1] for i in ("run-cap-dd", "run-cap-tar")]
        at = body.index(FIXED_STEPS["pre-audit-rules"][1]) + 1
        return ([s for s in group("start") if s not in late] + body[:at] + late + body[at:]
                + group("epilogue") + (group("earlier") if earlier else []) + group("end"))

    def _walk(self, spec, mode, delcopy, earlier):
        """(step, programs, copies, metadata starts) of every step of the run, with every step at its caps."""
        taken, copied, first = set(), set(), spec.steps[0].id
        for step in self.order(spec, mode, delcopy, earlier):
            row = self.templates[step.template]
            target = next((step.params[t] for t in grammar.TARGETS if t in step.params), None)
            sets = [self.sets[s] for s in target.split(",")] if "set" in step.params else []
            if mode != "probe" and step.id == first:
                taken = set()                          # the prelude is a block of its own

            word, copies = self.value(step, "starts"), 0
            if step.id == "run-cap-dd":
                programs = 2                           # the flags may be tried twice
            elif word == "image":
                programs = sets[0].limits["copy-images"]
            elif word in ("file", "log"):
                programs = sets[0].limits.get("parts", 1) if sets else 1
            else:
                programs = int(word.split("+")[0])
                if word.endswith("+copies") and not step.id.startswith("run-"):
                    if sets and target not in copied:
                        copies = sum(s.copies.get(grammar.MODES[mode], 0) for s in sets)
                    elif not sets:
                        copies = 1 if "path" in step.params else self.sets["h-admin"].copies.get(grammar.MODES[mode], 0)
                    copied.add(target)                 # a later read of the set uses the copies

            stats = 0 if step.id.startswith("run-") else row.stats
            if row.step_class == "proc-mem":           # one start on the candidates serves both rows
                stats = 0 if ("candidates", target) in taken else stats
                taken.add(("candidates", target))
            elif stats == 2:
                if sets and all(s.kind == "K" for s in sets):
                    stats = 0
                elif ("fs-stat", target) in taken:
                    stats = 1
            elif stats == 1:                           # a listing of kernel directories only has none
                paths = [m for s in sets for m in s.members] or [target]
                stats = int(any(grammar.under(p, "/dev/shm") or not any(grammar.under(p, d) for d in KERNEL_DIRS) for p in paths))
            if row.id == "fs-stat":
                taken.add(("fs-stat", target))
            yield step, programs, copies, stats

    def starts(self, spec, mode: str, delcopy: bool = False, earlier: bool = False, max_load_wait: int = None) -> dict:
        """Program starts of a run with every step at its caps, counted from the tables.

        Four parts and their sum: fixed (the runner's own steps, the priority
        starts, a listing of raw/ where the caps need one), steps (the spec's),
        stat (metadata starts around reads and before listings), space
        (free-space checks: before a step that can write more than 1 MiB, after
        every tenth other step, before and after packing). max_starts is the
        sum plus one quarter; max_timer_starts is computed for the timer form
        that starts programs. Ceilings are not applied: a figure above one is
        a refusal of the build.
        """
        out = {"fixed": PRIORITY_STARTS + len(LIST_RAW_BEFORE.get(mode, ())), "steps": 0, "stat": 0, "space": 2, "copies": 0, "by_step": {}}
        named, others = {id(s) for s in spec.steps}, 0
        for step, programs, copies, stats in self._walk(spec, mode, delcopy, earlier):
            group = FIXED_STEPS.get(step.id, ("",))[0]
            if group == "preserve":
                continue                               # a budget of its own: max-preserve-starts
            out["steps" if id(step) in named else "fixed"] += programs + copies
            out["stat"] += stats
            out["copies"] += copies
            out["by_step"][step.id] = programs + copies + stats
            if group not in ("start", "end") and not step.id.startswith("run-"):
                cap = self.cap_kib(step)
                if cap is None or cap > 1024:
                    out["space"] += programs if step.template == "px-copy" else 1
                else:
                    others += 1
        out["space"] += others // 10
        out["expected"] = out["fixed"] + out["steps"] + out["stat"] + out["space"]
        out["max_starts"] = -(-out["expected"] * 5 // 4)
        figures = grammar.STAGE_FIGURES[mode]
        # every start has a timer but the two compressor children of the archiver; p-env has one and is no start
        watched = out["expected"] + figures["max-preserve-starts"] - 2 + sum(s.template == "p-env" for s in spec.steps)
        wait = figures["max-load-wait"] if max_load_wait is None else max_load_wait
        out["max_timer_starts"] = -(-watched * 11 // 10) + -(-wait // 15)
        out["max_preserve_starts"] = figures["max-preserve-starts"]
        out["pack_allowance"] = PACK_ALLOWANCE
        return out

    def stretches(self, spec, mode: str, delcopy: bool = False) -> list:
        """[(KiB, [step ids])]: the output caps of the steps between two listings of raw/.

        Every metadata start of the run lists raw/ too. What is written into
        logs/, and the image copies, count against the preservation budget and
        not here; what stands behind the last listing is no stretch.
        """
        out, total, ids = [], 0, []
        for step, _, _, stats in self._walk(spec, mode, delcopy, False):
            row = self.templates[step.template]
            kept = FIXED_STEPS.get(step.id, ("",))[0] == "preserve"
            if step.id.startswith("run-") or kept and step.id not in ("keep-ju", "keep-logs"):
                continue
            # the start on the images of deleted programs is made only where there are some
            sure = stats and row.step_class != "proc-mem"
            if ids and (sure and (stats == 2 or row.stats == 1) or row.id == "fs-stat" or step.id in LIST_RAW_BEFORE.get(mode, ())):
                out.append((total, ids))
                total, ids = 0, []
            cap = self.cap_kib(step)
            if cap is not None and self.value(step, "output").startswith("raw/"):
                total += cap
                ids.append(step.id)
            if ids and sure and row.stats == 2:
                out.append((total, ids))
                total, ids = 0, []
        return out

    def read_kib(self, spec, mode: str) -> int:
        """max-read-kib: the sum of the read caps of the package's steps; the ceiling of the stage where a step
        reads files whose size only the host knows, and in a stage with the preservation queue."""
        ceiling, total = grammar.CEILINGS[mode]["max-read-kib"], 0
        if mode == "probe":
            return ceiling
        for step in self.order(spec, mode):
            row = self.templates[step.template]
            if row.size_kib is not None:
                total += self.sets["x-deleted-exe"].limits["sum-kib"] if row.id == "px-hash" else row.size_kib
            elif row.content == "whole" or row.cls == "history":
                total += self.cap_kib(step)
            elif row.stats == 2 and step in spec.steps:
                return ceiling
        return min(total, ceiling)


class WindowsKit(Kit):
    """The kit for Windows: every step is a function of the runner, so there are no sets, no paths and hardly a program start."""

    release_hash = property(lambda self: RELEASE_WIN_KIT_SHA256)
    runner_file = WIN_RUNNER_FILE

    def order(self, spec, mode: str, delcopy: bool = False, earlier: bool = False) -> list:
        def group(name):
            return [s for g, s in WIN_FIXED_STEPS.values() if g == name]
        return group("start") + group("prelude") + (group("preserve") if mode == "probe" else []) + spec.steps + group("epilogue")

    def starts(self, spec, mode: str, delcopy: bool = False, earlier: bool = False, max_load_wait: int = None) -> dict:
        """auditpol once; wevtutil once for each log of the shipped list, in the probe only."""
        logs = int(self.templates["win-export"].cell["starts"])
        return {"fixed": 1, "steps": 0, "stat": 0, "space": 0, "copies": 0, "by_step": {"pre-audit": 1}, "expected": 1, "max_starts": 2,
                "max_timer_starts": 1, "max_preserve_starts": logs if mode == "probe" else 0, "pack_allowance": 0}

    def in_roots(self, template_id: str, path: str) -> bool:
        return self.templates[template_id].roots == ("any",)

    def stretches(self, spec, mode: str, delcopy: bool = False) -> list:
        return []                                          # the runner counts what it writes after every step

    def read_kib(self, spec, mode: str) -> int:
        return grammar.CEILINGS[mode]["max-read-kib"]


# ---------------------------------------------------------------- loading

def _table(data: dict, name: str, key: str) -> list:
    if name not in data:
        raise core.Refused("the kit has no %s" % name)
    try:
        rows = [ln.split("\t") for ln in data[name].decode("ascii").split("\n")]
    except UnicodeDecodeError:
        raise core.Refused("%s holds a byte that is not ASCII" % name)
    if rows[-1] != [""] or rows[0] != COLUMNS[name]:
        raise core.Refused("%s has not the columns this release reads" % name)
    out, seen = [], set()
    for n, r in enumerate(rows[1:-1], 1):
        if len(r) != len(rows[0]) or not all(r) or r[COLUMNS[name].index(key)] in seen:
            raise core.Refused("%s, data row %d: an empty cell, another number of cells, or an id that stands twice" % (name, n))
        out.append(dict(zip(rows[0], r)))
        seen.add(out[-1][key])
    return out


def read_dir(path: str) -> dict:
    """relative name -> bytes of every file of a kit directory. A link, or anything but a file or a folder, is refused."""
    out = {}
    for folder, dirs, files in os.walk(path):
        for name in dirs + files:
            full = os.path.join(folder, name)
            rel = os.path.relpath(full, path).replace(os.sep, "/")
            kind = os.lstat(full).st_mode
            if stat.S_ISDIR(kind):
                continue
            if not stat.S_ISREG(kind):
                raise core.Refused("the kit holds something that is no regular file: %s" % core.escape(rel))
            out[rel] = core.read_bytes(full, MAX_KIT_FILE)
    return out


def load(path: str = None) -> Kit:
    """The kit of this skill. `path` is for tests, which call this from Python."""
    path = path or (WIN_KIT_DIR if core.OS == "windows" else KIT_DIR)
    data = read_dir(path)
    return (WindowsKit if WIN_RUNNER_FILE in data else Kit)(path, data)
