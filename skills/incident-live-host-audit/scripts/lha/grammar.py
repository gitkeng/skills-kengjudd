"""The grammar of the two data files a package carries: `ticket` and `spec`.

The whole file is accepted or the whole file is refused, with one reason word
and one line number; nothing is stripped, trimmed or repaired. The rule words
and the order of the tests are those the runner uses on the host, because one
corpus is run through both and a difference is a defect.

Bytes above 0x7F are legal in a path and are kept: a value is a str decoded
with surrogateescape, and rendering gives the same bytes back.
"""
from __future__ import annotations

import collections
import re

from . import core

TICKET_FORMAT = "lha-ticket/1"
SPEC_FORMAT = "lha-spec/1"
MODES = {"probe": "P", "quick": "Q", "full": "F", "gap": "G"}
ROLES = ("none", "web-server")
MAX_LINE = 4096
MAX_COMPOSED_STEPS = 80
RESERVED_IDS = ("pre-", "epi-", "run-", "keep-", "s0-")
FIXED_KEYS = ("id", "template", "serves", "needs")

# Types: each pattern stands for the whole value and is used with fullmatch.
TYPES = {
    "id": re.compile(rb"[a-z0-9][a-z0-9-]{0,23}(\.[1-9][0-9]?)?"),
    "base": re.compile(rb"[a-z0-9][a-z0-9-]{0,23}"),
    "serves": re.compile(rb"[A-Za-z0-9][A-Za-z0-9.-]{0,23}"),
    "needs": re.compile(rb"none|c8|c10|c8-c10"),
    "stage": re.compile(rb"s0|s1|s2-[1-9][0-9]?"),
    "fixno": re.compile(rb"[1-9][0-9]{0,2}"),
    "uint": re.compile(rb"0|[1-9][0-9]{0,8}"),
    "name": re.compile(rb"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}"),
    "time": re.compile(rb"20[0-9][0-9]-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]Z"),
    "hex64": re.compile(rb"[0-9a-f]{64}"),
    "nonce": re.compile(rb"[0-9a-f]{32}"),
    "hostname": re.compile(rb"[A-Za-z0-9][A-Za-z0-9._-]{0,252}"),
    "version": re.compile(rb"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})"),
    "offset": re.compile(rb"[+-](0|[1-9][0-9]{0,8})"),
    "grant": re.compile(rb"C5|C6|C7|C8|C10:[a-z0-9][a-z0-9-]{0,23}"),
}
_PATH = re.compile(rb"/|(/[^/\\\x00-\x1f\x7f]{1,255})+")
_CONTROL = re.compile(rb"[\x01-\x08\x0a-\x1f\x7f]")
_HIGH = re.compile(rb"[\x80-\xff]")
_PRELOAD = re.compile(rb"(.*) ([0-9a-f]{64})", re.S)
_DAY = b"T00:00:00Z"


class Rejected(core.Refused):
    """A file broke one rule. `rule` is the reason word, `line` the line of the file."""

    def __init__(self, what: str, rule: str, line: int, text: str):
        super().__init__("%s %s line=%d: %s" % (what, rule, line, text))
        self.what, self.rule, self.line = what, rule, line


def _text(value: bytes) -> str:
    return value.decode("utf-8", "surrogateescape")


def _bytes(value) -> bytes:
    return str(value).encode("utf-8", "surrogateescape")


_WIN_PATH = re.compile(rb"[A-Za-z]:\\(?:[^\\/:*?\"<>|\x00-\x1f\x7f]{1,255}(?:\\[^\\/:*?\"<>|\x00-\x1f\x7f]{1,255})*)?")


def is_path(value: bytes) -> bool:
    if core.OS == "windows":
        return bool(_WIN_PATH.fullmatch(value)) and len(value) <= 1024 and not any(s in (b".", b"..") or s[-1:] in (b".", b" ") for s in value[3:].split(b"\\"))
    return bool(_PATH.fullmatch(value)) and len(value) <= 1024 and not any(s in (b".", b"..") for s in value.split(b"/"))


def is_type(kind: str, value) -> bool:
    """Whether a value has the form of a type; the one test every writer of a value uses."""
    data = value if isinstance(value, bytes) else _bytes(value)
    return is_path(data) if kind == "path" else kind in TYPES and bool(TYPES[kind].fullmatch(data))


def under(path: str, root: str) -> bool:
    """Whole segments: the root itself, or below it."""
    if core.OS == "windows":
        return path.lower() == root.lower() or path.lower().startswith(root.lower().rstrip("\\") + "\\")
    return path == root or path.startswith(root.rstrip("/") + "/")


# ---------------------------------------------------------------- ticket

# One row per key, in the order of the file. most: how many lines may stand;
# least: how many must. c8: L a literal value, C a control field. The default is
# the value a ticket carries when the intake gave none; "" = no default.
Key = collections.namedtuple("Key", "name kind least most c8 default low high")


def _key(name, kind, least=1, most=1, c8="C", default="", low=None, high=None):
    return Key(name, kind, least, most, c8, default, low, high)


TICKET_KEYS = (
    _key("format", "format", default=TICKET_FORMAT),
    _key("nonce", "nonce"),
    _key("case", "base"),
    _key("host", "base"),
    _key("expect-hostname", "hostname"),
    _key("stage", "stage"),
    _key("mode", "mode"),
    _key("role", "role", default="none"),
    _key("built", "time"),
    _key("not-after", "time"),
    _key("clock-offset", "offset", least=0),
    _key("plan", "hex64"),
    _key("spec", "hex64"),
    _key("spec-bytes", "uint"),
    _key("kit-version", "version"),
    _key("kit", "hex64"),
    _key("kit2", "hex64", least=0, most=0),            # reserved: no Linux ticket may carry it
    _key("grant", "grant", least=0, most=999),
    _key("withhold", "base", least=0, most=999),
    _key("declared", "declared", least=2, most=10),    # the path of a preload line is a literal
    _key("max-wall", "uint"),
    _key("max-starts", "uint"),
    _key("max-timer-starts", "uint", low=1),
    _key("max-preserve-starts", "uint", low=0, high=60),
    _key("max-steps", "uint"),
    _key("max-out-kib", "uint"),
    _key("max-read-kib", "uint"),
    _key("max-preserve-kib", "uint"),
    _key("preserve-since", "month", c8="L"),
    _key("preserve-days", "uint", c8="L", default=30),
    _key("gap-days", "uint", c8="L", default=30, low=1, high=366),
    _key("central-logs", "yesno", default="no"),
    _key("earlier", "path", least=0, most=16),
    _key("history-of", "name", least=0, most=8, c8="L"),
    _key("max-load-pct", "uint", default=80, low=10, high=1000),
    _key("min-mem-avail-pct", "uint", default=10, low=0, high=50),
    _key("max-load-wait", "uint"),
    _key("max-log-kib", "uint", default=262144, low=1),
    _key("stop-load-pct", "uint", default=0, low=0, high=10000),
    _key("stop-mem-avail-pct", "uint", default=0),
)
_KEYS = {k.name: k for k in TICKET_KEYS}
_ORDER = {k.name: n for n, k in enumerate(TICKET_KEYS, 1)}
_WORDS = {"format": (TICKET_FORMAT,), "mode": tuple(MODES), "role": ROLES, "yesno": ("yes", "no")}

# What a stage of each kind carries, and the ceilings of the figures that
# package.py computes (JUDGEMENT until measured).
STAGE_FIGURES = {
    "probe": {"max-wall": 600, "max-preserve-starts": 60, "max-out-kib": 20480, "max-preserve-kib": 512000, "max-load-wait": 120},
    "quick": {"max-wall": 1200, "max-preserve-starts": 0, "max-out-kib": 204800, "max-preserve-kib": 0, "max-load-wait": 300},
    "full": {"max-wall": 3600, "max-preserve-starts": 0, "max-out-kib": 1048576, "max-preserve-kib": 0, "max-load-wait": 900},
    "gap": {"max-wall": 3600, "max-preserve-starts": 0, "max-out-kib": 1048576, "max-preserve-kib": 0, "max-load-wait": 900},
}
CEILINGS = {
    "probe": {"max-starts": 300, "max-timer-starts": 350, "max-read-kib": 2097152},
    "quick": {"max-starts": 405, "max-timer-starts": 550, "max-read-kib": 2097152},
    "full": {"max-starts": 1500, "max-timer-starts": 2000, "max-read-kib": 8388608},
    "gap": {"max-starts": 1500, "max-timer-starts": 2000, "max-read-kib": 8388608},
}


class Ticket(dict):
    """Key -> value; a key that may stand several times -> list; a number -> int."""

    @property
    def declared(self) -> dict:
        out = {"audit-halt": None, "exec-audit": None, "preload": []}
        for line in self["declared"]:
            kind, _, value = line.partition(":")
            if kind == "preload":
                out["preload"].append((value[:-65], value[-64:]))
            else:
                out[kind] = value
        return out

    def grants(self, consent: str, step_id: str = "") -> bool:
        """C8, or C10 for one step id; the grant for an id covers its slices."""
        return consent in self["grant"] or bool(step_id) and "%s:%s" % (consent, step_id.split(".")[0]) in self["grant"]


def _declared_kind(value: bytes) -> int:
    return {b"audit-halt": 1, b"exec-audit": 2, b"preload": 3}.get(value.split(b":")[0], 0)


def _ticket_value(key: Key, value: bytes) -> bool:
    if key.kind in _WORDS:
        return _text(value) in _WORDS[key.kind]
    if key.kind == "path":
        return is_path(value)
    if key.kind == "month":
        return bool(TYPES["time"].fullmatch(value)) and value[8:] == b"01" + _DAY
    if key.kind == "declared":
        if _declared_kind(value) == 3:
            m = _PRELOAD.fullmatch(value[len(b"preload:"):])
            return bool(m) and is_path(m.group(1)) and not m.group(1).endswith(b" ")
        return value in (b"audit-halt:yes", b"audit-halt:no", b"exec-audit:yes", b"exec-audit:no")
    if not TYPES[key.kind].fullmatch(value):
        return False
    return key.kind != "uint" or (key.low or 0) <= int(value) and (key.high is None or int(value) <= key.high)


def _file_rules(what: str, data: bytes, nul: bool, size=None) -> list:
    """The rules on the whole file; returns its lines without their ends."""
    if data.startswith(b"\xef\xbb\xbf"):
        raise Rejected(what, "F2", 1, "the file starts with a byte-order mark")
    if b"\r" in data:
        raise Rejected(what, "F1", data[:data.index(b"\r")].count(b"\n") + 1, "a carriage return")
    if nul and b"\0" in data:
        raise Rejected(what, "F3", data[:data.index(b"\0")].count(b"\n") + 1, "a NUL byte")
    if nul and size is not None and len(data) != size:
        raise Rejected(what, "F3", 1, "the size is not the one the ticket gives")
    if not data.endswith(b"\n"):
        raise Rejected(what, "F4", data.count(b"\n") + 1, "the last line has no line end")
    lines = data[:-1].split(b"\n")
    for n, line in enumerate(lines, 1):
        if len(line) > MAX_LINE:
            raise Rejected(what, "F5", n, "a line longer than %d bytes" % MAX_LINE)
    return lines


def parse_ticket(data: bytes, work_dir: str = "") -> Ticket:
    """The ticket, or Rejected. work_dir: where every earlier folder of this host lies, where it is known."""
    what = "ticket"
    lines = _file_rules(what, data, nul=False)
    if lines[0] != b"format=" + TICKET_FORMAT.encode():
        raise Rejected(what, "TK1", 1, "the first line is not format=%s" % TICKET_FORMAT)
    out, count, seen_at, highest, declared = Ticket(), {}, {}, 0, 0
    for n, line in enumerate(lines, 1):
        name, eq, value = line.partition(b"=")
        key = _KEYS.get(_text(name))
        if not eq or key is None:
            raise Rejected(what, "TK2", n, "a line that is no key of the ticket and its value")
        if key.name == "kit2":
            raise Rejected(what, "TK7", n, "the key kit2 is reserved")
        if _ORDER[key.name] < highest:
            raise Rejected(what, "TK3", n, "%s stands out of its place" % key.name)
        highest = _ORDER[key.name]
        count[key.name] = count.get(key.name, 0) + 1
        seen_at.setdefault(key.name, n)
        if key.name == "declared":
            kind = _declared_kind(value)
            if kind and kind < declared:
                raise Rejected(what, "TK3", n, "the declared lines stand out of their order")
            count[kind] = count.get(kind, 0) + 1
            if kind in (1, 2) and count[kind] > 1 or kind == 3 and count[kind] > 8:
                raise Rejected(what, "TK4", n, "one declared line too many")
            declared = max(declared, kind)
        elif count[key.name] > key.most:
            raise Rejected(what, "TK4", n, "%s stands too often" % key.name)
        if not _ticket_value(key, value):
            raise Rejected(what, "TK5", n, "the value of %s breaks its form or range" % key.name)
        got = int(value) if key.kind == "uint" else _text(value)
        if key.most > 1:
            out.setdefault(key.name, []).append(got)
        else:
            out[key.name] = got
    for key in TICKET_KEYS:
        missing = key.name != "declared" and count.get(key.name, 0) < key.least
        if missing or key.name == "declared" and not (count.get(1) and count.get(2)):
            raise Rejected(what, "TK4", len(lines), "%s is missing" % key.name)
        if key.most != 1 and key.name != "kit2":
            out.setdefault(key.name, [])
    relations = (
        ("not-after", out["not-after"] <= out["built"], "not-after is not later than built"),
        ("max-load-wait", 2 * out["max-load-wait"] > out["max-wall"], "max-load-wait is above half of max-wall"),
        ("stop-load-pct", 0 < out["stop-load-pct"] <= out["max-load-pct"], "stop-load-pct is not above max-load-pct"),
        ("stop-mem-avail-pct", out["stop-mem-avail-pct"] and out["stop-mem-avail-pct"] >= out["min-mem-avail-pct"],
         "stop-mem-avail-pct is not below min-mem-avail-pct"),
        ("history-of", out["history-of"] and not out.grants("C8"), "history-of stands without grant=C8"),
        ("earlier", work_dir and any(p == work_dir or not under(p, work_dir) for p in out["earlier"]), "an earlier folder is not under the work directory"),
    )
    for name, broken, text in relations:
        if broken:
            raise Rejected(what, "TK6", seen_at[name], text)
    return out


def render_ticket(values: dict, work_dir: str = "") -> bytes:
    """The ticket of these values, in the fixed order. What the parser refuses is not returned."""
    unknown = sorted(set(values) - set(_KEYS))
    if unknown:
        raise core.Environment("no such ticket key: %s" % unknown[0])
    lines = []
    for key in TICKET_KEYS:
        got = values.get(key.name, key.default)
        rows = got if isinstance(got, (list, tuple)) else [] if got in ("", None) else [got]
        lines += [key.name.encode() + b"=" + _bytes(v) for v in rows]
    data = b"\n".join(lines) + b"\n"
    parse_ticket(data, work_dir)
    return data


# ------------------------------------------------------------------ spec

class Step:
    """One step line. params: name -> value in file order, a number as int; a target is one of them."""

    def __init__(self, step_id, template, serves, needs, params, line=0):
        self.id, self.template, self.serves, self.needs = step_id, template, serves, needs
        self.params, self.line = params, line
        self.base, _, number = step_id.partition(".")
        self.slice = int(number) if number else None

    @property
    def consents(self) -> frozenset:
        return frozenset() if self.needs == "none" else frozenset(self.needs.split("-"))

    def fields(self) -> list:
        return [("id", self.id), ("template", self.template), ("serves", self.serves), ("needs", self.needs)] + list(self.params.items())


class Spec:
    def __init__(self, stage, steps, kit_fix, data):
        self.stage, self.steps, self.kit_fix, self.data = stage, steps, kit_fix, data


TARGETS = ("path", "set", "account")


def _header(line: bytes, steps_found=None) -> tuple:
    fields = line.split(b"\t")
    if fields[0] != SPEC_FORMAT.encode() or len(fields) not in (3, 4):
        raise Rejected("spec", "F6", 1, "the first line is not the header of %s" % SPEC_FORMAT)
    got = {}
    for want, kind, field in zip(("stage", "steps", "kit-fix"), ("stage", "uint", "fixno"), fields[1:]):
        name, eq, value = field.partition(b"=")
        if not eq or _text(name) != want or not TYPES[kind].fullmatch(value):
            raise Rejected("spec", "F6", 1, "the header field %s breaks its form" % want)
        got[want] = _text(value) if want == "stage" else int(value)
    return got["stage"], got["steps"], got.get("kit-fix")


def _step(line: bytes, n: int, kit, mode, ticket) -> Step:
    def no(rule, text):
        raise Rejected("spec", rule, n, text)

    if not line.startswith(b"step\t"):
        no("F7", "a line that is no step")
    if _CONTROL.search(line):
        no("S12", "a control byte")
    fields = line.split(b"\t")[1:]
    if any(not f or b"=" not in f for f in fields):
        no("S1", "an empty field, or one without =")
    pairs = [f.split(b"=", 1) for f in fields]
    if tuple(_text(k) for k, _ in pairs[:4]) != FIXED_KEYS:
        no("S1", "id, template, serves and needs do not stand first and in this order")
    step_id, template, serves, needs = (v for _, v in pairs[:4])
    if not TYPES["id"].fullmatch(step_id) or not TYPES["base"].fullmatch(template):
        no("S3", "the form of the id or of the template")
    if _text(step_id).startswith(RESERVED_IDS):
        no("S3", "an id of the runner's own steps")
    row = kit.templates.get(_text(template))
    if row is None or not row.in_spec:
        no("S4", "no template a spec can name")
    if not TYPES["serves"].fullmatch(serves):
        no("S5", "the form of serves")
    if not TYPES["needs"].fullmatch(needs):
        no("S6", "the form of needs")
    if any(_HIGH.search(k) or k != b"path" and _HIGH.search(v) for k, v in pairs):
        no("S12", "a byte above 0x7F outside a path")

    # keys: unknown, repeated, missing, out of order
    names = [_text(k) for k, _ in pairs[4:]]
    raw = {_text(k): v for k, v in pairs[4:]}
    texts = {k: _text(v) for k, v in raw.items()}
    order = {p.name: i for i, p in enumerate(row.params, 1)}
    targets = [k for k in names if k in TARGETS and row.targets]
    for k in names:
        if k not in order and k not in targets:
            no("S2", "a key this template does not have")
    if len(set(names)) != len(names):
        no("S2", "a key stands twice")
    for p in row.params:
        if p.applies(texts) and p.name not in raw and not p.may_miss:
            no("S2", "%s is missing" % p.name)
        if p.name in raw and not p.applies(texts):
            no("S2", "%s does not go with the other values" % p.name)
    places = [order.get(k, 0) for k in names]
    if places != sorted(places):
        no("S2", "the parameters stand out of order")
    if row.targets and (len(targets) != 1 or targets[0] not in row.targets):
        no("S7", "not exactly one target of this template")
    if "set" in targets and not kit.may_use(row.id, texts["set"]):
        no("S7", "a set this template may not name")

    values = {}
    for k, v in pairs[4:]:
        name = _text(k)
        if not v or v.startswith(b" ") or v.endswith(b" "):
            no("S11", "%s is empty or begins or ends with a space" % name)
        if name == "path":
            if not is_path(v):
                no("S9", "the form of the path")
        elif name == "account":
            if not TYPES["name"].fullmatch(v):
                no("S8", "the form of the account")
        elif name != "set":
            p = next(p for p in row.params if p.name == name)
            if not p.accepts(v):
                no("S8", "%s breaks its type, range or list" % name)
            if p.kind == "time" and not v.endswith(_DAY):
                no("S13", "%s has a time of day" % name)
            if p.kind == "uint":
                values[name] = int(v)
                continue
        values[name] = _text(v)
    step = Step(_text(step_id), row.id, _text(serves), _text(needs), values, n)

    if mode and not kit.in_mode(step, mode):
        no("S4", "not allowed in a package of this kind")
    path = values.get("path")
    if path is not None and not kit.in_roots(row.id, path):
        no("S10", "the path is not under an allowed root of this template")
    if not kit.least_needs(step) <= step.consents:
        no("S6", "needs is lower than the template requires")
    if ticket is not None:
        if "c8" in step.consents and not ticket.grants("C8") or "c10" in step.consents and not ticket.grants("C10", step.id):
            no("S6", "a consent the ticket does not grant")
        if kit.literals(step) and not ticket.grants("C8"):
            no("S6", "a literal value in a ticket without grant=C8")
    return step


def parse_spec(data: bytes, kit, ticket: Ticket = None, mode: str = "") -> Spec:
    """The spec, or Rejected. Without a ticket the tests that need one are left out."""
    mode = mode or (ticket["mode"] if ticket is not None else "")
    lines = _file_rules("spec", data, nul=True, size=ticket["spec-bytes"] if ticket is not None else None)
    stage, count, fix = _header(lines[0])
    if ticket is not None and stage != ticket["stage"]:
        raise Rejected("spec", "F6", 1, "the stage is not the one of the ticket")
    steps, seen = [], set()
    for n, line in enumerate(lines[1:], 2):
        # a repeated id is a fault of the id, so it is told before what stands behind it
        m = re.match(rb"step\tid=([^\t]*)\t", line)
        repeated = bool(m) and m.group(1) in seen
        try:
            step = _step(line, n, kit, mode, ticket)
        except Rejected as exc:
            if repeated and exc.rule not in ("F7", "S12", "S1"):
                raise Rejected("spec", "S3", n, "an id stands twice")
            raise
        if repeated:
            raise Rejected("spec", "S3", n, "an id stands twice")
        seen.add(_bytes(step.id))
        steps.append(step)
    _slices(steps)
    if count != len(steps) or not steps:
        raise Rejected("spec", "F6", 1, "the header gives another number of steps")
    if ticket is not None and len(steps) > ticket["max-steps"]:
        raise Rejected("spec", "F6", 1, "more steps than the ticket allows")
    return Spec(stage, steps, fix, data)


def _slices(steps: list) -> None:
    """Slices of one id stand together, are numbered from 1 with no gap, and the id itself is no step."""
    whole = {s.id for s in steps if s.slice is None}
    closed, last = set(), None
    for s in steps:
        if s.slice is None:
            last = None
            continue
        follows = last is not None and last.base == s.base
        if s.base in whole or s.slice != (last.slice + 1 if follows else 1) or not follows and s.base in closed:
            raise Rejected("spec", "S3", s.line, "the slices of one id do not stand together, numbered from 1")
        closed.add(s.base)
        last = s


def render_spec(stage: str, steps: list, kit, kit_fix: int = None, ticket: Ticket = None, mode: str = "") -> bytes:
    """The spec of these steps: Step objects, or lists of (key, value) in file order. What the parser refuses is not returned."""
    head = [SPEC_FORMAT, "stage=%s" % stage, "steps=%d" % len(steps)] + (["kit-fix=%d" % kit_fix] if kit_fix else [])
    lines = ["\t".join(head).encode()]
    for s in steps:
        lines.append(b"\t".join([b"step"] + [k.encode() + b"=" + _bytes(v) for k, v in (s.fields() if isinstance(s, Step) else s)]))
    data = b"\n".join(lines) + b"\n"
    parse_spec(data, kit, ticket, mode)
    return data
