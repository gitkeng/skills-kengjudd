"""The closed table of intake answers and of answers recorded during an audit.

One row per question: its key, the kind of value, the range or closed list, the
default where there is one, whether the agent may recommend a value, what waits
for the answer, and the part of the form it stands in. The question in words is the catalogue text ask.<key>. No answer
replaces the answer to a sheet: it is recorded as reported, with who gave it.

Read an answer with value(ws, key): the answer in force, else the default, else None.
"""
from __future__ import annotations

import datetime
import re
from collections import namedtuple

import view
from . import core, grammar

# need: what waits for the answer - the first package ("probe"), the baseline
# ("baseline"), nothing though it is asked at intake ("asked"), or "" for a value
# nobody is asked for. when: (key, values) - the question exists only then.
# words: values accepted beside the range. owner_only: a value that is not the default
# counts only when the recorded owner gave it.
Row = namedtuple("Row", "key kind allowed words default recommend need when owner_only group")
GROUPS = ("host", "people", "access", "load", "data")       # the parts of the form 'audit.py questions' prints


def _r(key, kind, allowed=None, words=(), default=None, recommend=True, need="probe", when=None, owner_only=False):
    return Row(key, kind, allowed, words, default, recommend, need, when, owner_only, "")


def _group(name, *rows):
    return tuple(r._replace(group=name) for r in rows)


YES_NO = ("yes", "no")
WINDOWS_WORK = "C:\\lha"
YES_NO_UNKNOWN = ("yes", "no", "unknown")
TEXT = 300

SNAPSHOTS = ("none", "memory-not-quiesced", "memory-quiesced", "disk-not-quiesced", "disk-quiesced",
             "disk-image", "memory-capture", "unknown")
ACCOUNT_KINDS = ("existing-dedicated", "created-for-this-audit", "shared-privileged", "domain-administrator")

# Transfer channels: what the closed list says about encryption, or None where the owner states it.
CHANNELS = {"ssh-copy": "yes", "remote-session-copy": None, "file-share": None, "removable-media": None,
            "encrypted-container": "yes", "none": "-"}
_STATED = tuple(c for c, e in CHANNELS.items() if e is None)

ROWS = (
    # the host, as the user knows it
    _group("host",
        _r("os-family", "choice", ("linux", "windows", "other")),
        _r("host-os", "text", TEXT),
        _r("host-role", "text", TEXT, need="asked"),
        _r("role-list", "choice", grammar.ROLES),
        _r("expect-hostname", "hostname"),
        _r("platform", "choice", ("physical", "virtual-machine", "cloud-instance", "unknown")),
        _r("in-service-since", "date", words=("unknown",), need="asked"),
        _r("host-in-use", "choice", YES_NO_UNKNOWN, need="asked"),
        _r("other-nodes", "text", TEXT, need="asked"),
        _r("snapshot-kind", "choice", SNAPSHOTS),
        _r("snapshot-state", "choice", ("taken", "before-the-probe"), when=("snapshot-kind", SNAPSHOTS[1:-1])),
        _r("central-logs", "choice", YES_NO_UNKNOWN),
        _r("security-products", "text", TEXT),
        _r("product-can-act", "choice", YES_NO_UNKNOWN),
        _r("sessions-recorded", "choice", YES_NO_UNKNOWN, need="asked"),
        _r("output-volume-has-database", "choice", YES_NO_UNKNOWN),
        _r("declared-audit-halt", "choice", YES_NO_UNKNOWN, recommend=False),
        _r("declared-exec-audit", "choice", YES_NO_UNKNOWN, recommend=False),
        _r("declared-preload", "preload", 8, words=("none",), recommend=False, when=("os-family", ("linux", "other"))))
    # C1, C2: who allows the work, who knows of it
    + _group("people",
        _r("owner-word", "choice", ("typed-by-owner", "relayed"), recommend=False),
        _r("authorisation-form", "choice", ("written", "message", "spoken"), recommend=False),
        _r("authorisation-reference", "text", TEXT, words=("none",), recommend=False),
        _r("authorisation-scope", "text", TEXT, recommend=False, need="asked"),
        _r("authorisation-end", "end", recommend=False),
        _r("duty-to-preserve", "choice", YES_NO_UNKNOWN),
        _r("outside-parties", "text", TEXT, need="asked", when=("duty-to-preserve", ("yes",))),
        _r("monitoring-told", "choice", YES_NO, recommend=False),
        _r("change-reference", "text", TEXT, recommend=False, when=("monitoring-told", ("yes",))),
        _r("monitoring-contact", "text", TEXT, recommend=False, when=("monitoring-told", ("yes",))),
        _r("monitoring-not-told-because", "text", TEXT, recommend=False, when=("monitoring-told", ("no",))),
        _r("out-of-band-channel", "text", TEXT),
        _r("facts-run-by", "text", TEXT, need="asked"))
    # C3, C16: how the operator gets in, how files travel
    + _group("access",
        _r("collection-account-kind", "choice", ACCOUNT_KINDS),
        _r("collection-account", "account"),
        _r("account-files-copied", "choice", YES_NO, recommend=False,
           when=("collection-account-kind", ("created-for-this-audit",))),
        _r("account-exception", "text", TEXT, recommend=False, when=("collection-account-kind", ACCOUNT_KINDS[2:])),
        _r("account-home", "path", need="asked"),
        _r("privilege-path", "choice", ("sudo", "su", "elevated")),         # elevated: a Windows host
        _r("connect-name", "hostname", need="asked"),
        _r("work-directory", "path", default="/root/lha", need="asked", owner_only=True),
        _r("channel-in", "choice", tuple(CHANNELS)),
        _r("channel-in-encrypts", "choice", YES_NO, recommend=False, when=("channel-in", _STATED)),
        _r("channel-back", "choice", tuple(CHANNELS)),
        _r("channel-back-encrypts", "choice", YES_NO, recommend=False, when=("channel-back", _STATED)),
        _r("transfer-limit-mib", "uint", (1, 1048576), words=("none",), default="none", need="asked"),
        _r("gap-days", "uint", (1, 366), default=30, need="asked"),
        _r("next-visit", "date", words=("unknown",), need="asked"))
    # what a run may cost the host: the agent recommends nothing here
    + _group("load",
        _r("max-load-pct", "uint", (10, 1000), default=80, recommend=False, need="asked"),
        _r("min-mem-avail-pct", "uint", (0, 50), default=10, recommend=False, need="asked"),
        _r("max-load-wait", "uint", (0, 1800), recommend=False, need="asked"),
        _r("stop-load-pct", "uint", (0, 10000), default=0, recommend=False, need="asked", owner_only=True),
        _r("stop-mem-avail-pct", "uint", (0, 49), default=0, recommend=False, need="asked", owner_only=True),
        _r("heavy-probe-logs", "choice", YES_NO, default="no", recommend=False, need="asked"),
        _r("baseline-kind", "choice", ("quick", "full"), recommend=False, need="baseline"))
    # C12 and what becomes of the data; probe-c8 and probe-c10 only decide which consent lines the probe's sheet asks for
    + _group("data",
        _r("processing-mode", "choice", ("all", "masked", "scripts-only")),
        _r("processing-service", "text", TEXT),
        _r("processing-machine", "text", TEXT),
        _r("processing-agreed-by", "text", TEXT, recommend=False),
        _r("transcript-retention-days", "uint", (0, 3650), words=("unknown",)),
        _r("probe-c8", "choice", YES_NO, default="no", recommend=False, need="asked"),
        _r("probe-c10", "choice", YES_NO, default="no", recommend=False, need="asked"),
        _r("workspace-not-synced", "choice", YES_NO_UNKNOWN, recommend=False),
        _r("workspace-encrypted", "choice", YES_NO_UNKNOWN, recommend=False),
        _r("retention-until", "date", words=("unknown",), need="asked"),
        _r("workspace-disposal", "text", TEXT, need="asked"),
        _r("language", "choice", ("th", "en")),
        _r("findings-readers", "text", TEXT, need="asked"),
        _r("findings-classification", "text", TEXT, need="asked"),
        _r("max-verdict-age-days", "uint", (1, 3650), words=("none",), recommend=False, need="asked"),
        _r("sign-off-rule", "rows", (1, 8), words=("default",), default="default", recommend=False, need="asked"))
    # labels a person words in place of the drawn ones; nobody is asked, and the C8 section lists them
    + _group("",
        _r("case-label", "label", need=""),
        _r("host-label", "label", need=""))
)
KEYS = {r.key: r for r in ROWS}

# role -> what waits for the name. One person may hold several roles.
ROLES = {"owner": "probe", "operator": "probe", "analyst": "probe", "ir-contact": "probe",
         "remediator": "asked", "assessor": "asked"}

# Answers recorded during the audit (audit.py record). The key in intake.json is
# "<kind>" or "<kind>:<object>"; object is what the answer is about. None of them is
# ever recommended by the agent.
Record = namedtuple("Record", "kind object answers")
RECORDS = {r.kind: r for r in (
    Record("host-changes", "bundle", YES_NO),                    # what was changed on the host since the last bundle
    Record("load-thresholds", "bundle", ("stand", "changed")),   # after a run that skipped steps for load
    Record("heavy-steps", "step", YES_NO),                       # the opt-in to one heavy step and its slices
    Record("step-state-of-host", "step", ("host", "not-host")),  # why a counted step of a probe ended as it did
    Record("failed-line", "package", None),                      # a FAILED: line as the operator reported it
    Record("gate-line", "package", None),                        # a gate line that differs from the step card
    Record("workdir", "package", ("WORKDIR-PRESENT", "WORKDIR-ABSENT")),
    Record("owner-question", None, None),                        # opens an "ask the owner now" question
    Record("owner-answer", "question", None),
    Record("outside-chain", None, None),                         # something outside the brief's chain was used
    Record("template-request", None, None),
)}
OWNER_QUESTIONS = ("deleted-program", "memory-backed-program", "shell-under-web-server", "service-account-shell", "other")

# Most seconds a run of each kind waits for headroom: (default, at most half of the wall clock).
LOAD_WAIT = {k: (v["max-load-wait"], v["max-wall"] // 2) for k, v in grammar.STAGE_FIGURES.items()}
CEILINGS = {"packages": 6, "fixes": 3}


# ------------------------------------------------------------- one value

def clean_text(value, what: str, limit: int = TEXT) -> str:
    """One short line that hides nothing and holds nothing shaped like a credential."""
    value = str(value).strip()
    if not value:
        raise core.Refused("%s is empty" % what)
    if len(value) > limit:
        raise core.Refused("%s is longer than %d characters" % (what, limit))
    if core.escape(value) != value:
        raise core.Refused("%s holds a line end, a control character or an invisible character" % what)
    if view.find_credentials(value, prose=True):
        raise core.Refused("%s holds text shaped like a credential; name the account or the file, never the value" % what)
    return value


def clean_day(value: str, what: str) -> str:
    try:
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", value):
            raise ValueError
        datetime.date(int(value[:4]), int(value[5:7]), int(value[8:]))
    except ValueError:
        raise core.Refused("%s is a day such as 2026-12-31" % what)
    return value


def clean_path(value: str, what: str) -> str:
    # Narrower than the path type of the ticket: the step card prints these paths inside commands.
    if core.OS == "windows":
        if not grammar.is_type("path", value) or not re.fullmatch(r"[A-Za-z]:(?:\\[A-Za-z0-9._-]+)+", value):
            raise core.Refused("%s is a path such as C:\\Users\\name, of letters, digits, dot, dash and underscore" % what)
        return value
    if len(value) > 255 or not re.fullmatch(r"(?:/[A-Za-z0-9._-]+)+", value) or {".", ".."} & set(value.split("/")):
        raise core.Refused("%s is an absolute path of letters, digits, dot, dash and underscore, with no '.' or '..' part" % what)
    return value


def _uint(value: str, row: Row) -> int:
    low, high = row.allowed
    if not re.fullmatch(r"0|[1-9]\d{0,8}", value) or not low <= int(value) <= high:
        raise core.Refused("%s is a whole number from %d to %d%s" % (row.key, low, high, _or_words(row)))
    return int(value)


def _or_words(row: Row) -> str:
    return "".join(", or %s" % w for w in row.words)


def _end(value: str, what: str) -> str:
    """The end date of an authorisation as a time: a day counts to its end in UTC."""
    if re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        value = clean_day(value, what) + "T23:59:59Z"
    if core.parse_time(value) <= core.utcnow():
        raise core.Refused("%s has passed already" % what)
    return value


def _preload(values: list, row: Row) -> list:
    if len(values) > row.allowed:
        raise core.Refused("%s takes at most %d entries" % (row.key, row.allowed))
    out = []
    for v in values:
        path, _, digest = v.partition(" ")
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise core.Refused("%s: each entry is \"<path> <64 lower-case hex digits>\", or the one word none" % row.key)
        out.append("%s %s" % (clean_path(path, row.key), digest))
    if len(set(out)) != len(out):
        raise core.Refused("%s names an entry twice" % row.key)
    return out


def check(key: str, values: list):
    """The typed value of an answer; refuses what the row does not allow."""
    row = KEYS.get(key)
    if row is None:
        raise core.Refused("no such intake question: %s; 'audit.py questions' lists them" % core.escape(str(key)[:60]))
    if not values or (len(values) > 1 and row.kind != "preload"):
        raise core.Refused("%s takes one value" % key)
    v = values[0]
    if v in row.words:
        if len(values) > 1:
            raise core.Refused("%s: the word %s stands alone" % (key, v))
        return [] if row.kind == "preload" else v
    if row.kind == "choice":
        if v not in row.allowed:
            raise core.Refused("%s is one of: %s" % (key, ", ".join(row.allowed)))
        return v
    if row.kind == "uint":
        return _uint(v, row)
    if row.kind == "text":
        return clean_text(v, key, row.allowed)
    if row.kind == "date":
        return clean_day(v, key)
    if row.kind == "end":
        return _end(v, key)
    if row.kind == "path":
        if key == "work-directory" and core.OS == "windows" and not re.fullmatch(r"[A-Za-z]:\\[A-Za-z0-9]{1,32}", v):
            raise core.Refused("work-directory on Windows is one new folder at the root of a local disk, of letters and digits, such as %s" % WINDOWS_WORK)
        return clean_path(v, key)
    if row.kind == "account" and core.OS == "windows" and re.fullmatch(r"(?:[A-Za-z0-9._-]{1,64}\\)?[A-Za-z0-9._-]{1,64}", v):
        return v                                               # with or without its domain
    if row.kind == "preload":
        return _preload(values, row)
    if row.kind == "rows":
        low, high = row.allowed
        parts = v.split(",")
        if any(not re.fullmatch(r"\d", p) or not low <= int(p) <= high for p in parts) or len(set(parts)) != len(parts):
            raise core.Refused("%s is the word default, or rows %d to %d of the totals, such as 1,2" % (key, low, high))
        return sorted(int(p) for p in parts)
    ticket_type, words = {
        "hostname": ("hostname", "a host name: letters, digits, dot, dash, underscore"),
        "account": ("name", "an account name: letters, digits, dot, dash, underscore"),
        "label": ("base", "a label of at most 24 characters of a-z, 0-9 and dash"),
    }[row.kind]
    if not grammar.is_type(ticket_type, v):
        raise core.Refused("%s is %s" % (key, words))
    return v


def check_relations(ws) -> None:
    """What the answers in force must hold against each other."""
    get = lambda k: value(ws, k)                             # noqa: E731
    if get("stop-load-pct") and get("stop-load-pct") <= get("max-load-pct"):
        raise core.Refused("stop-load-pct (%d) must be above max-load-pct (%d), or 0 for no floor"
                           % (get("stop-load-pct"), get("max-load-pct")))
    if get("stop-mem-avail-pct") and get("stop-mem-avail-pct") >= get("min-mem-avail-pct"):
        raise core.Refused("stop-mem-avail-pct (%d) must be below min-mem-avail-pct (%d), or 0 for no floor"
                           % (get("stop-mem-avail-pct"), get("min-mem-avail-pct")))


# ---------------------------------------------------- answers in force

def value(ws, key: str):
    """The answer in force, else the default of the table, else None."""
    got = ws.answer(key)
    if got is None and key == "work-directory" and core.OS == "windows":
        return WINDOWS_WORK
    return KEYS[key].default if got is None else got


def entry(ws, key: str) -> dict:
    """The whole record of the answer in force (value, by, at, level, ...), or {}."""
    rows = ws.intake.get("answers", {}).get(key)
    return rows[-1] if rows else {}


def person(ws, role: str) -> dict:
    return ws.audit.get("people", {}).get(role) or {}


def channel_encrypts(ws, way: str) -> str:
    """yes, no, or - when nothing travels. way is in or back. Empty while it is not known."""
    channel = value(ws, "channel-" + way)
    if channel is None:
        return ""
    return CHANNELS[channel] or value(ws, "channel-%s-encrypts" % way) or ""


def heavy_opt_in(ws, step_id: str):
    """yes, no, or None when nobody was asked. An opt-in for a step covers its slices <id>.<k>."""
    return ws.answer("heavy-steps:" + step_id.split(".")[0])


def ticket_labels(ws) -> dict:
    """{"case": (label, typed), "host": (label, typed)}; typed labels belong in the C8 section."""
    drawn = ws.audit.get("labels", {})
    return {k: (ws.answer(k + "-label") or drawn.get(k), ws.answer(k + "-label") is not None) for k in ("case", "host")}


def load_keys(ws, kind: str) -> dict:
    """The five load keys of a ticket of this stage kind, by the audit's answers."""
    default, most = LOAD_WAIT[kind]
    wait = value(ws, "max-load-wait")
    wait = default if wait is None else wait
    if wait > most:
        raise core.Refused("max-load-wait is %d; a %s run may wait at most %d seconds. Ask for another value and record it"
                           % (wait, kind, most))
    out = {k: value(ws, k) for k in ("max-load-pct", "min-mem-avail-pct", "stop-load-pct", "stop-mem-avail-pct")}
    return dict(out, **{"max-load-wait": wait})


def load_defaults(kind: str) -> dict:
    out = {k: KEYS[k].default for k in ("max-load-pct", "min-mem-avail-pct", "stop-load-pct", "stop-mem-avail-pct")}
    return dict(out, **{"max-load-wait": LOAD_WAIT[kind][0]})


# ------------------------------------------------ what is still to ask

def applies(ws, row: Row) -> bool:
    return row.when is None or value(ws, row.when[0]) in row.when[1]


def open_questions(ws) -> list:
    """[(group, ident, catalogue key)] of every intake question not answered yet, in the order of the form."""
    rows = [("people" if ident not in KEYS else KEYS[ident].group, ident, text)
            for ident, text in _waiting(ws, ("probe", "baseline", "asked"))]
    return sorted(rows, key=lambda q: GROUPS.index(q[0]))


def value_text(key: str, code: str) -> str:
    """The catalogue key that says what a value of a closed list means; '' for yes, no and unknown."""
    if set(KEYS[key].allowed) <= set(YES_NO_UNKNOWN):
        return ""
    return "value.%s.%s" % ("channel" if key.startswith("channel-") else key, code)


def _waiting(ws, needs) -> list:
    out = [("person " + role, "ask.person." + role) for role, need in ROLES.items() if need in needs and not person(ws, role)]
    return out + [(r.key, "ask." + r.key) for r in ROWS if r.need in needs and applies(ws, r) and ws.answer(r.key) is None]


def newest_bundle(ws) -> str:
    """The id of the newest received bundle, or ''. Bundle ids stand in the package records."""
    got = [p for p in ws.audit.get("packages", {}).values() if p.get("state") == "received" and p.get("returned")]
    if not got:
        return ""
    back = max(got, key=lambda p: str(p.get("built_at")))["returned"]
    return str(back.get("bundle") or back.get("id") or "") if isinstance(back, dict) else str(back)


def owner_questions_waiting(ws) -> list:
    n = len(ws.intake.get("answers", {}).get("owner-question", []))
    return ["Q-%d" % i for i in range(1, n + 1) if ws.answer("owner-answer:Q-%d" % i) is None]


def outside_chain_open(ws) -> dict:
    """The report that something outside the brief's chain was used, until a later revision is imported."""
    rows = ws.intake.get("answers", {}).get("outside-chain", [])
    return rows[-1] if rows and rows[-1].get("brief") == len(ws.audit.get("briefs", [])) else {}


def missing_for(ws, stage: str) -> list:
    """[(ident, catalogue key of the reason)]: what stands between the answers and a package of this stage.

    stage is a stage id (s0, s1, s2-n) or a stage kind (probe, quick, full, gap).
    An empty list says that no answer is missing; plan, kit and stop records are not looked at here.
    """
    probe = stage in ("s0", "probe")
    if stage not in grammar.MODES and not grammar.is_type("stage", stage):
        raise core.Refused("no such stage: %s" % core.escape(str(stage)[:20]))
    baseline = stage in ("s1", "quick", "full")
    out = _waiting(ws, ("probe", "baseline") if baseline else ("probe",))
    briefs = ws.audit.get("briefs") or []
    if briefs and not briefs[-1].get("approval"):
        out.append(("brief-approval", "need.brief-approval"))
    # A product that can end the run or cut the host off leaves no room for "why not".
    # OPEN(A): "unknown" is read as "it can", the narrower reading.
    if value(ws, "monitoring-told") == "no" and value(ws, "product-can-act") in ("yes", "unknown"):
        out.append(("monitoring-told", "need.monitoring-must-know"))
    if value(ws, "collection-account-kind") == "created-for-this-audit" and value(ws, "account-files-copied") == "no":
        out.append(("account-files-copied", "need.account-files-copied"))
    if value(ws, "authorisation-end") and core.parse_time(value(ws, "authorisation-end")) <= core.utcnow():
        out.append(("authorisation-end", "need.authorisation-ended"))
    if not probe:                                           # what the last bundle raised comes first
        bundle = newest_bundle(ws)
        raised = [("owner-answer:" + q, "need.owner-answer") for q in owner_questions_waiting(ws)]
        if bundle and ws.answer("host-changes:" + bundle) is None:
            raised.append(("host-changes:" + bundle, "ask.record.host-changes"))
        out = raised + out
    return out


def packages_counted(ws) -> int:
    """Packages that count toward the ceiling: one probe for each field fix is left out."""
    n, fixes = 0, set()
    for p in ws.audit.get("packages", {}).values():
        if p.get("kit_fix") and p.get("kind") == "probe" and p["kit_fix"] not in fixes:
            fixes.add(p["kit_fix"])
        else:
            n += 1
    return n
