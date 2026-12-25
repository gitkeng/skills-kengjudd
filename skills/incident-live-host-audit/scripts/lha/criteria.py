"""The test-design library and the language of its criteria.

A design is a list of elements. Each element is decided by one of three rules:

  fact-condition    conditions over fact tables, all of which must hold:
                    TABLE.COLUMN [KEY=VALUE, ...] OPERATOR VALUE ; ...
  shipped-pattern   shipped patterns over the output of a named step, all of which must hold:
                    PATTERN [PARAMETER] a-line|no-line ; ...
  assessor-read     no script decides it: a person reads the cited lines and the sentence
                    of the element must be true

VALUE is a word, a list "(a, b)", another TABLE.COLUMN [...], a parameter "{name}" of the
design, or a value frozen with the plan ("@window-start"). What a condition means over the
rows that match its [...]: contains - some row has the value; excludes - no row has it;
present / absent - some row / no row holds a value at all; every other operator - each row
satisfies it, and where the right side is a field, against the latest value of that field.

A criterion that this module cannot decide is refused before the plan is frozen.
"""
from __future__ import annotations

import collections
import fnmatch
import functools
import os
import re

from . import core

RULES = ("fact-condition", "shipped-pattern", "assessor-read")
ORDERED = ("<", "<=", ">", ">=")
OPERATORS = ("=", "!=") + ORDERED + ("in", "not-in", "contains", "excludes", "present", "absent")
FORMS = ("fix", "sweep", "question", "hygiene")
PARTS = ("configured", "effective", "revert")
KINDS = ("vulnerability", "exposure", "credential", "account", "persistence", "malware",
         "misconfiguration", "logging", "secret-leftover", "backup", "trust")
# What a compensating control may claim, and the kind of item that claim makes it.
CONTROL_CLAIMS = {"not-reachable": "exposure", "not-running": "misconfiguration", "setting": "misconfiguration",
                  "account-restricted": "account"}
OFFHOST_KINDS = ("perimeter-ruleset", "outside-port-test", "directory-record", "identity-provider-record", "log-receiver-export",
                 "hypervisor-record", "backup-record", "rebuild-record", "known-good-reference", "cross-view-listing",
                 "deployment-source", "monitoring-telemetry", "change-log", "criterion-source")
FROZEN = {"@window-start": "time"}
TIME_WORDS = ("collection-time", "off-host-record")      # a shut or change time that no fact gives
BASELINE = "hygiene/1"

FOLDER = os.path.join(core.ASSETS, "test-designs")
# The shapes of a value taken from the brief or an answer. Every value is one visible line.
SHAPES = {
    "account": r"[^\s:,\[\]]{1,100}", "name": r"\S(?:.{0,253}\S)?", "unit": r"\S{1,255}", "program": r"\S{1,255}",
    "package": r"[A-Za-z0-9][A-Za-z0-9+._~:-]{0,127}", "path": r"/[^\s].{0,1022}|/", "fingerprint": r"(?:SHA256|MD5):\S{6,100}",
    "proto": r"tcp|udp", "port": r"[1-9]\d{0,4}", "hostname": r"[A-Za-z0-9][A-Za-z0-9._-]{0,252}", "directive": r"[A-Za-z][A-Za-z0-9]{1,60}",
    "text": r"\S(?:.{0,298}\S)?", "version": r"[A-Za-z0-9][A-Za-z0-9+._~:-]{0,127}", "number": r"0|[1-9]\d{0,8}",
}

Library = collections.namedtuple("Library", "designs fields patterns categories links sources")


def words(cell: str, sep: str = ",") -> list:
    return [] if cell == "-" else [w.strip() for w in cell.split(sep)]


def library() -> Library:
    return _library(core.OS)


@functools.lru_cache(maxsize=None)
def _library(system: str) -> Library:
    def table(name):
        own = os.path.join(FOLDER, system, name + ".tsv")
        return core.read_tsv(own if os.path.exists(own) else os.path.join(FOLDER, name + ".tsv"))

    designs = collections.OrderedDict()
    for r in table("designs"):
        if r["design"] in designs:
            raise core.Environment("designs.tsv holds %s twice" % r["design"])
        designs[r["design"]] = dict(r, elements=[])
    for e in table("elements"):
        if e["design"] not in designs:
            raise core.Environment("elements.tsv names the unknown design %s" % e["design"])
        designs[e["design"]]["elements"].append(e)
    links = [dict(r, select=words(r["select"])) for r in table("links")]
    return Library(designs, {(r["table"], r["column"]): r for r in table("fields")}, {r["pattern"]: r for r in table("patterns")},
                   collections.OrderedDict((r["category"], r) for r in table("categories")), links,
                   {r["source"]: r for r in table("sources")})


# ------------------------------------------------ which designs fit an item

def fits(design: dict, form: str, kind: str, match: str) -> bool:
    """match is what the item stands for: KIND:ID of an artefact, tactic:T, universal:K, pre:P-X, or H-nn."""
    if design["form"] != form or (design["kinds"] != "-" and kind not in words(design["kinds"])):
        return False
    return any(match == m or fnmatch.fnmatchcase(match, m) or (":" not in m and match.startswith(m + ":")) for m in words(design["match"]))


def designs_for(form: str, kind: str, match: str) -> list:
    return [name for name, d in library().designs.items() if fits(d, form, kind, match)]


# ------------------------------------------------------- parsing a rule

_FIELD = r"([a-z][a-z-]*)\.([a-z][a-z0-9_]*)(?: \[([^\]]*)\])?"
_CONDITION = re.compile(_FIELD + r" (not-in|in|contains|excludes|present|absent|!=|<=|>=|=|<|>)(?: (.+))?")
_PATTERN = re.compile(r"([a-z][a-z-]*) \[([^\]]*)\] (a-line|no-line)")


def _field(table: str, column: str, where: str) -> dict:
    pairs = [w.partition("=") for w in words(where or "-")]
    return {"field": "%s.%s" % (table, column), "where": {k.strip(): v.strip() for k, _eq, v in pairs}}


def _value(text: str):
    m = re.fullmatch(_FIELD, text)
    if m and (m.group(1), m.group(2)) in library().fields:
        return _field(*m.groups())
    if text.startswith("(") and text.endswith(")"):
        return [w.strip() for w in text[1:-1].split(",")]
    return text


def parse_conditions(text: str) -> list:
    out = []
    for part in text.split(";"):
        m = _CONDITION.fullmatch(part.strip())
        if not m:
            raise core.Refused("not a condition: %s" % core.escape(part.strip()[:120]))
        out.append(dict(_field(*m.group(1, 2, 3)), operator=m.group(4), value=_value(m.group(5)) if m.group(5) else None))
    return out


def parse_patterns(text: str) -> list:
    out = []
    for part in text.split(";"):
        m = _PATTERN.fullmatch(part.strip())
        if not m:
            raise core.Refused("not a pattern with its parameter: %s" % core.escape(part.strip()[:120]))
        out.append({"pattern": m.group(1), "parameter": m.group(2), "asserts": m.group(3)})
    return out


def bind(obj, values: dict):
    """obj with every {name} replaced by the value of that parameter.

    The rule was parsed before, so a value can change no part of it. A key of [...] whose
    parameter was left out falls away: the condition then speaks of every row.
    """
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "where":
                v = {a: b for a, b in v.items() if not (re.fullmatch(r"\{\w+\}", b) and values.get(b[1:-1]) is None)}
            out[k] = bind(v, values)
        return out
    if isinstance(obj, list):
        return [bind(v, values) for v in obj]
    if isinstance(obj, str):
        whole = re.fullmatch(r"\{(\w+)\}", obj)
        if whole:
            return values.get(whole.group(1))
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1), "")), obj)
    return obj


# ---------------------------------------------------------- is it decidable

_WIN_PATH = r"[A-Za-z]:\\(?:[^\\/:*?\"<>|]{1,255}\\)*(?:[^\\/:*?\"<>|]{1,255})?"


def _shape(kind: str) -> str:
    return _WIN_PATH if kind == "path" and core.OS == "windows" else SHAPES[kind]


def shape_problem(kind: str, value) -> str:
    """Why a value is not of its kind, without quoting it; '' when it is."""
    text = str(value)
    if core.escape(text) != text:
        return "holds a control or invisible character"
    if not re.fullmatch(_shape(kind), text) or (kind == "port" and int(text) > 65535):
        return "is not a %s" % kind
    return ""


def _type_of(field: dict) -> str:
    return library().fields[tuple(field["field"].split(".", 1))]["type"]


def _literal_problem(row: dict, value) -> str:
    if row["type"] == "word" and str(value) not in words(row["values"]):
        return "takes one of %s" % row["values"].replace(",", ", ")
    if row["type"] == "number" and not re.fullmatch(r"\d{1,9}", str(value)):
        return "takes a number"
    if row["type"] == "time" and not re.fullmatch(r"\d{4}-\d\d-\d\d(?:T\d\d:\d\d(?::\d\d)?Z)?", str(value)):
        return "takes a time in UTC"
    if row["type"] == "day" and not re.fullmatch(r"\d{4}-\d\d-\d\d", str(value)):
        return "takes a day"
    return ""


def condition_problem(c: dict) -> str:
    """Why a condition cannot be decided; '' when it can. An empty threshold is told apart by the caller."""
    fields, op, value = library().fields, c["operator"], c["value"]
    for f in [c] + ([value] if isinstance(value, dict) and "field" in value else []):
        key = tuple(f["field"].split(".", 1))
        if key not in fields:
            return "no fact table holds %s" % core.escape(f["field"][:80])
        for k, v in f["where"].items():
            row = fields.get((key[0], k))
            if row is None:
                return "%s has no column %s" % (key[0], core.escape(k[:40]))
            if _literal_problem(row, v):
                return "[%s=...] %s" % (k, _literal_problem(row, v))
    if op not in OPERATORS:
        return "no such operator: %s" % core.escape(str(op)[:20])
    if op in ("present", "absent"):
        return "" if value is None else "%s takes no value" % op
    if value is None or value == "" or value == []:
        return "the value is empty"
    left = _type_of(c)
    if (op in ("in", "not-in")) != isinstance(value, list):
        return "%s goes with %s" % (op, "a list" if op in ("in", "not-in") else "one value")
    if op in ORDERED and left not in ("number", "time", "day", "version"):
        return "%s does not order values of %s" % (op, c["field"])
    if isinstance(value, dict) and "lookup" in value:
        row = fields[tuple(c["field"].split(".", 1))]
        return next((p for p in (_literal_problem(row, v) for v in value["lookup"]["rows"].values()) if p), "")
    if isinstance(value, dict):
        right = _type_of(value)
    elif left in ("time", "day") and not isinstance(value, list):
        if _literal_problem({"type": "time"}, value):
            return "takes a time in UTC"
        right = "time" if "T" in str(value) else "day"
    else:
        row = fields[tuple(c["field"].split(".", 1))]
        return next((p for p in (_literal_problem(row, v) for v in (value if isinstance(value, list) else [value])) if p), "")
    if {left, right} == {"time", "day"} and op not in ("<", ">"):
        return "a day and a time are compared by day only: '%s' is not decidable, ask for later (>) or earlier (<) than the day" % op
    if left != right and {left, right} != {"time", "day"}:
        return "%s and the value are not of one type" % c["field"]
    return ""


def compile_pattern(name: str, parameter: str) -> tuple:
    """(compiled pattern, its fixture line, a line it must not match) for a shipped pattern with its parameter."""
    row = library().patterns.get(name)
    if row is None:
        raise core.Refused("no shipped pattern %s" % core.escape(name[:40]))
    first, _blank, second = parameter.partition(" ")
    if row["takes"] == "list" and parameter not in words(row["values"]):
        raise core.Refused("%s takes no such parameter; its list: %s" % (name, row["values"].replace(",", ", ")))
    if row["takes"] == "pair" and (first not in words(row["values"]) or not second or shape_problem("text", second)):
        raise core.Refused("%s takes a name of its list and a value" % name)
    if row["takes"] in ("path", "name") and shape_problem(row["takes"], parameter):
        raise core.Refused("the parameter of %s %s" % (name, shape_problem(row["takes"], parameter)))
    p, v = (first, second) if row["takes"] == "pair" else (parameter, "")
    rx = re.compile(row["regex"].replace("{p}", re.escape(p)).replace("{v}", re.escape(v)))
    lines = [row[k].replace("{p}", p).replace("{v}", v) for k in ("fixture", "other")]
    return rx, lines[0], lines[1]


def pattern_problem(p: dict) -> str:
    try:
        rx, fixture, other = compile_pattern(p["pattern"], p["parameter"] or "")
    except core.Refused as exc:
        return str(exc)
    if not rx.fullmatch(fixture) or rx.fullmatch(other):
        return "%s fails on its own fixture lines with this parameter" % p["pattern"]
    return ""


def needs_control(element: dict) -> bool:
    """An element that is met because something was not found needs a positive control."""
    if element["rule"] == "shipped-pattern":
        return any(p["asserts"] == "no-line" for p in element["patterns"])
    return any(c["operator"] in ("excludes", "absent", "not-in", "!=") or (c["operator"] == "=" and str(c["value"]) == "0")
               for c in element["conditions"])


def element_problems(e: dict) -> list:
    """Every reason why a bound element is not decidable. A threshold without a source is not one of them."""
    out = []
    if e["rule"] == "fact-condition":
        if not e["conditions"]:
            out.append("no condition")
        for c in e["conditions"]:
            if c.get("unsourced"):
                continue
            p = condition_problem(c)
            if p:
                out.append("%s: %s" % (c["field"], p))
    elif e["rule"] == "shipped-pattern":
        if not e["patterns"]:
            out.append("no pattern")
        out += [p for p in (pattern_problem(x) for x in e["patterns"]) if p]
    elif e["rule"] == "assessor-read":
        if not e["say"]:
            out.append("no sentence that the reader must find true")
    else:
        out.append("no decision rule: %s" % core.escape(str(e["rule"])[:40]))
    if e["on_host"] != "yes" and not e["offhost"]:
        out.append("no kind of off-host record is named")
    if e["on_host"] != "no" and not e["collect"]:
        out.append("no template collects it")
    return out


# ------------------------------------------------ checks of the library itself

def library_problems() -> list:
    """What is wrong in the shipped tables; the test runs it, and plan.py refuses to work with any of it."""
    lib, out = library(), []

    def bad(where, text):
        out.append("%s: %s" % (where, text))

    steps = {(r["category"], " ".join([r["template"]] + sorted(r["select"]))) for r in lib.links}
    for name, d in lib.designs.items():
        if d["form"] not in FORMS:
            bad(name, "no such form")
        if not set(words(d["kinds"])) <= set(KINDS):
            bad(name, "a kind outside the closed list")
        if not d["elements"]:
            bad(name, "no element")
        if d["form"] in ("sweep", "question") and not any(words(e["categories"]) for e in d["elements"]):
            bad(name, "no category")
        if d["form"] == "question" and d["favourable"] not in ("negative", "positive", "none"):
            bad(name, "no favourable answer")
        if d["needs_eviction"] == "yes" and d["change_time"] == "-":
            bad(name, "needs the eviction and names no time of the change")
        if not set(words(d["control_claims"])) <= set(CONTROL_CLAIMS):
            bad(name, "a control claim outside the closed list")
        if not words(d["source"]) or not set(words(d["source"])) <= set(lib.sources):
            bad(name, "no source, or one that sources.tsv does not hold")
        params = {p.split(":")[0] for p in words(d["params"], ";")}
        for time_field in (d["change_time"], d["shut_time"]):
            if time_field not in ("-",) + TIME_WORDS:
                m = re.fullmatch(_FIELD, time_field)
                if not m or lib.fields.get(m.group(1, 2), {}).get("type") not in ("time", "day"):
                    bad(name, "%s is not a time of a fact table" % time_field)
        seen = set()
        for e in d["elements"]:
            where = "%s %s" % (name, e["el"])
            if e["el"] in seen:
                bad(where, "stands twice")
            seen.add(e["el"])
            if e["part"] not in PARTS or e["claim"] not in ("state", "behaviour") or e["on_host"] not in ("yes", "no", "after-restart"):
                bad(where, "a word outside its closed list")
            if e["rule"] not in RULES:
                bad(where, "no such rule")
            if not set(words(e["offhost"])) <= set(OFFHOST_KINDS + ("none",)) or (e["on_host"] != "yes" and e["offhost"] == "-"):
                bad(where, "off-host kinds")
            if e["claim"] == "behaviour" and e["on_host"] != "no":
                bad(where, "a behaviour is never decided on the host")
            if not set(words(e["categories"])) <= set(lib.categories):
                bad(where, "an unknown category")
            if (e["on_host"] == "no") != (e["collect"] == "-"):
                bad(where, "what collects it does not fit where it is decided")
            for c in words(e["collect"], ";"):
                tokens = c.replace(",", " ").split()
                key = " ".join([tokens[0]] + sorted(tokens[1:]))
                if not any((cat, key) in steps for cat in words(e["categories"])):
                    bad(where, "%s gives none of its categories" % c)
            used = set(re.findall(r"\{(\w+)\}", e["condition"]))
            if not used <= params:
                bad(where, "names a parameter the design does not have")
            try:
                sample = _sample(d)
                bound = bind_element(e, sample, {})
            except core.Refused as exc:
                bad(where, str(exc))
                continue
            for p in element_problems(bound):
                bad(where, p)
    for name in lib.patterns:
        row = lib.patterns[name]
        for value in {"list": words(row["values"]), "pair": [v + " x" for v in words(row["values"])],
                      "path": [_sample_path()], "name": ["x-1.service"]}[row["takes"]]:
            if pattern_problem({"pattern": name, "parameter": value}):
                bad(name, pattern_problem({"pattern": name, "parameter": value}))
    return out


_SAMPLES = {"account": "svc-app", "name": "x.service", "unit": "x.service", "program": "xd", "package": "xd", "path": "/srv/x", "text": "x",
            "fingerprint": "SHA256:abcdef", "proto": "tcp", "port": "8443", "hostname": "db-01", "directive": "PermitRootLogin",
            "version": "1.2-3", "number": "30"}


def _sample(design: dict) -> dict:
    return {p.split(":")[0]: _sample_path() if p.split(":")[1] == "path" else _SAMPLES[p.split(":")[1]] for p in words(design["params"], ";")}


def _sample_path() -> str:
    return "C:\\srv\\x.php" if core.OS == "windows" else "/srv/app/x.php"


def bind_element(e: dict, values: dict, frozen: dict) -> dict:
    """One element as a plan row holds it. frozen: the values behind @names, {name: {value, level}}."""
    rule = e["rule"]
    conditions = parse_conditions(e["condition"]) if rule == "fact-condition" else []
    patterns = parse_patterns(e["condition"]) if rule == "shipped-pattern" else []
    out = {"el": e["el"], "part": e["part"], "claim": e["claim"], "on_host": e["on_host"], "guard": e["guard"] == "yes", "rule": rule,
           "conditions": [], "patterns": bind(patterns, values), "say": e["say"], "categories": words(e["categories"]),
           "collect": words(e["collect"], ";"), "privilege": e["privilege"], "offhost": words(e["offhost"]), "paths": words(e["paths"]),
           "period": e["period"], "role": e["role"]}
    for c in conditions:
        origin = c["value"]
        b = bind(c, values)
        b["value_level"], b["source"] = None, "the design"
        if origin == "{threshold}":
            # {"value", "source"} of a registered source, or nothing yet: then only the document is missing.
            t = values.get("threshold") or {}
            b["value"], b["source"] = (t.get("value"), t.get("source")) if isinstance(t, dict) else (t, "a source")
            b["threshold"], b["unsourced"] = True, not t
        elif isinstance(origin, str) and origin in FROZEN:
            got = frozen.get(origin) if frozen else {"value": "2026-11-02", "level": "inferred"}
            b["value"], b["value_level"], b["source"] = (got or {}).get("value"), (got or {}).get("level"), origin
        out["conditions"].append(b)
    out["needs_control"] = needs_control(out)
    return out
