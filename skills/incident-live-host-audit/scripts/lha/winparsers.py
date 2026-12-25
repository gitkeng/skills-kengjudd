"""The same fact tables from the output of the Windows kit: every line of a step is one JSON object.

The names of the tables and columns are those of the Linux side, so the criteria, the judge and the
readers stay one. What Windows calls otherwise is mapped here: a user id is the last part of the SID,
a service or driver is an entry of the service manager, a registry value is an entry with its key as file.
"""
from __future__ import annotations

import csv
import io
import json
import re

from .parsers import stamp, text

_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z")
_LIMITS = ("cut", "too-deep", "link", "not-local", "hive-not-loaded")
_ADMINS, _LOGON = "S-1-5-32-544", {2: "console", 3: "network", 4: "batch", 5: "service", 7: "unlock", 8: "network-cleartext",
                                   9: "new-credentials", 10: "remote-desktop", 11: "cached"}


def rows(f, table: str, step: str):
    """(place, object) of every line; a line that is no JSON object is counted as unread."""
    for place, line in f.lines(table, step):
        try:
            got = json.loads(line.decode("utf-8", "surrogateescape"))
        except (ValueError, RecursionError):
            got = None
        if isinstance(got, dict):
            if got.get("state") not in _LIMITS and not (got.get("state") == "unread" and "group" not in got):
                yield place, got                            # what a listing did not reach is told by the note of its step
        else:
            f.miss(table, place)


def flat(line: bytes) -> bytes:
    """A line of a step as a person or a pattern reads it: name=value parted by two blanks, no escapes. Any other line stays."""
    try:
        got = json.loads(line.decode("utf-8", "surrogateescape"))
    except (ValueError, RecursionError):
        return line
    def pairs(o):
        for k, v in o.items():
            if isinstance(v, dict):
                yield from pairs(v)
            elif v not in (None, ""):
                yield "%s=%s" % (k, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
    return "  ".join(pairs(got)).encode("utf-8", "surrogatepass") if isinstance(got, dict) else line


def word(value) -> str:
    """A value of the host as it is stored; true, false and numbers in one form."""
    if value is None or value == "":
        return ""
    shown = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text(shown.encode("utf-8", "surrogatepass"))


def when(value) -> str:
    return value[:19] + "Z" if isinstance(value, str) and _TIME.fullmatch(value) else ""


def number(value) -> str:
    return str(value) if isinstance(value, int) and not isinstance(value, bool) else value if isinstance(value, str) and re.fullmatch(r"\d{1,20}", value) else ""


def rid(sid) -> str:
    return number(str(sid or "").rsplit("-", 1)[-1])


def last(path) -> str:
    return str(path or "").rsplit("\\", 1)[-1]


# ------------------------------------------------- identity, tools, sessions

def parse_identity(f) -> None:
    zone = next((word(r.get("zone")) for _p, r in rows(f, "identity", "pre-clock") if r.get("kind") == "clock"), "")
    for place, r in rows(f, "identity", "p-ident"):
        if r.get("kind") == "adapter":
            mac = str(r.get("mac") or "").lower()
            if re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
                f.add("identifiers", place, kind="mac", value=mac, of=word(r.get("addresses")))
        elif r.get("kind") == "os":
            build, kind = number(r.get("build")), str(r.get("type") or "")
            host, guid, uuid = word(r.get("dns") or r.get("hostname")), word(r.get("machine_guid")).lower(), word(r.get("uuid")).lower()
            f.add("identity", place, hostname=host, os_id="windows-server" if kind.startswith("Server") else "windows-client" if kind else "windows",
                  release="10.0.%s" % build if build and int(build) >= 10240 else build, kernel="%s.%s" % (build, number(r.get("ubr"))),
                  arch=word(r.get("arch")), machine_id=guid, boot_id="", boot_time=when(r.get("boot")), zone=zone, vendor=word(r.get("vendor")),
                  product=word(r.get("caption")), product_uuid=uuid, os_installed=when(r.get("installed")) or "not-collected",
                  filesystem_created="not-collected", boundaries="verified")
            for name, value in (("hostname", host), ("machine-id", guid), ("product-uuid", uuid)):
                if value:
                    f.add("identifiers", place, kind=name, value=value)
        else:
            f.miss("identity", place)
    for place, r in rows(f, "identifiers", "p-volumes"):
        if r.get("kind") == "volume" and r.get("serial"):
            f.add("identifiers", place, kind="volume-uuid", value=word(r["serial"]).lower(), of=word(r.get("name")))


def parse_tools(f) -> None:
    """The program file of each process, so that a known-good list can be held against them."""
    for step in ["q-prochash"] + [s for s, rec in f.b.steps.items() if rec["template"] == "win-path"]:
        for place, r in rows(f, "tools", step):
            if r.get("state") == "present" and re.fullmatch(r"[0-9a-f]{64}", str(r.get("sha256"))):
                f.add("tools", place, path=word(r.get("path")), sha256=r["sha256"], algorithm="sha256", bytes=number(r.get("bytes")))


def parse_sessions(f) -> None:
    for place, r in rows(f, "sessions", "pre-sessions"):
        kind = r.get("type")
        f.add("sessions", place, kind="user" if kind in (2, 3, 7, 8, 9, 10, 11) else "service", account=word(last(r.get("account"))),
              line=_LOGON.get(kind, "system" if kind == 0 else "type %s" % number(kind)), start=when(r.get("start")), time_basis="utc",
              printed=word(r.get("start")), **{"from": ""})
    for r in f.rows["identity"][:1]:
        if r["boot_time"]:
            f.add("sessions", r["src"], kind="boot", start=r["boot_time"], time_basis="utc")


# ----------------------------------------------------- processes, listeners

def parse_processes(f) -> None:
    # Windows shows no file for a process it protects. Where the process holds a service, the service manager says what it started.
    held = {number(r.get("pid")): r for _p, r in rows(f, "processes", "pre-svc") if r.get("pid")}
    for place, r in rows(f, "processes", "pre-ps"):
        s = held.get(number(r.get("pid")))
        if s and not r.get("path") and last(s.get("image")).lower() == str(r.get("name")).lower():
            r.update(path=s["image"], file="present" if s.get("modified") else "unknown")
        f.add("processes", place, sample="first", pid=number(r.get("pid")), ppid=number(r.get("ppid")), state=word(r.get("services")), start=when(r.get("start")),
              start_after_reading="no", program=word(r.get("name")), path=word(r.get("path")), deleted={"absent": "yes", "present": "no"}.get(r.get("file"), ""))
    before = {(r["pid"], r["start"]): r for r in f.rows["processes"]}
    for place, r in rows(f, "processes", "p-args"):
        pid, start = number(r.get("pid")), when(r.get("start"))
        same = before.get((pid, start), {})
        f.add("processes", place, sample="second", pid=pid, ppid=number(r.get("ppid")), state=word(r.get("services")), start=start, start_after_reading="no",
              program=word(r.get("name")), path=same.get("path", ""), deleted=same.get("deleted", ""))


def parse_listeners(f) -> None:
    for place, r in rows(f, "listeners", "pre-net"):
        address = str(r.get("address") or "")
        f.add("listeners", place, proto=("tcp" if r.get("proto") == "tcp" else "udp") + ("6" if ":" in address else ""), address=word(address),
              port=number(r.get("port")), owner="seen" if r.get("program") else "none-seen" if r.get("pid") else "unknown", pid=number(r.get("pid")),
              program=word(r.get("program")), path=word(r.get("path")))


# ------------------------------------------------------- accounts and keys

def parse_accounts(f) -> None:
    t, users, unread, admins = "accounts-keys", [], False, {}
    now = f.b.run["hostclock"][0]["utc"] if f.b.run["hostclock"] else ""
    for place, r in rows(f, t, "pre-accounts"):
        if r.get("kind") == "account":
            users.append((place, r))
        elif r.get("kind") == "member" and r.get("group_sid") == _ADMINS:
            admins[str(r.get("sid") or r.get("member"))] = (place, r)
        elif r.get("kind") == "group" and r.get("group_sid") == _ADMINS and r.get("state") != "read":
            unread = True
        elif r.get("kind") not in ("member", "group"):
            f.miss(t, place)
    for place, r in users:
        sid, name, since = str(r.get("sid")), word(r.get("name")), when(r.get("password_set"))
        f.add(t, place, kind="account", account=name, uid=rid(sid), admin="yes" if sid in admins else "unknown" if unread else "no",
              admin_by="group " + word(admins[sid][1].get("group")) if sid in admins else "", login="no" if r.get("disabled") else "yes")
        # An account whose password was never set reports an age of nothing: the time is then that of the question itself.
        never = r.get("disabled") and since[:15] == now[:15]
        f.add(t, place, kind="password-age", account=name, hash_field_class="locked" if r.get("disabled") else "set", last_change_day="" if never else since[:10])
    local = {str(r.get("sid")) for _p, r in users}
    for sid, (place, r) in sorted(admins.items()):
        if sid not in local:                                    # a group or an account of the domain
            f.add(t, place, kind="member", account=word(r.get("member")), admin="yes", admin_by="group " + word(r.get("group")), login="yes")
    for place, r in rows(f, t, "p-sshkeys"):
        path = str(r.get("path") or "")
        m = re.search(r"\\([^\\]+)\\\.ssh\\[^\\]+\Z", path)
        who = word(m.group(1)) if m else "Administrators"
        if r.get("kind") == "key":
            f.add(t, place, kind="authorised-key", account=who, key_fp=word(r.get("fingerprint")), key_type=word(r.get("type")), file=word(path))
        elif r.get("kind") == "file":
            f.add(t, place, kind="key-file", account=who, file=word(path), mtime=when(r.get("modified")), ctime=when(r.get("created")))
        else:
            f.miss(t, place)


# ------------------------------------------------------------- persistence

_KEYS = (                                                       # part of a registry key or value -> kind, category; the first that fits
    (r"_Classes\\CLSID\\|\\NetworkProvider$", "hook", "B-53"),
    (r"\\AppCertDLLs$|:AppInit_DLLs$|:LoadAppInit_DLLs$", "linker", "B-51"),
    (r"\\Image File Execution Options\\|\\SilentProcessExit\\|\\Print\\Monitors\\|\\TimeProviders\\|\\Netsh$|\\Session Manager$", "hook", "B-53"),
    (r"\\Winlogon$|\\Command Processor$|\\Environment$", "shell", "B-50"),
    (r"\\Control\\Lsa|\\SecurityProviders|\\NetworkProvider\\|\\Policies\\System$|\\UserList$", "pam", "B-44"),
    (r"\\Run(?:Once|OnceEx|Services|ServicesOnce)?$", "init", "B-48"))
_ACTIVE = {"running": "active", "stopped": "inactive", "registry-only": "not-loaded"}
# Settings of the security subsystem that name nothing to load: they are read by a person, not kept as entries.
_SWITCH = re.compile(r"(?i):(?:RunAsPPL|LsaCfgFlags|LimitBlankPasswordUse|LmCompatibilityLevel|NoLMHash|Restrict\w+|DisableRestrictedAdmin|CrashOnAuditFail|SCENo\w+"
                     r"|UseLogonCredential|EnableLUA|ConsentPrompt\w+|LocalAccountToken\w+|FilterAdministratorToken|LoadAppInit_DLLs|Enabled|ReportingMode|GlobalFlag"
                     r"|DefaultPassword|DefaultUserName)$")


def _registry(f, step: str) -> None:
    t = "persistence"
    for place, r in rows(f, t, step):
        if r.get("kind") in ("startup-folder", "logon-screen-program"):
            if r.get("state") == "present":
                logon = r["kind"] == "logon-screen-program"
                f.add(t, place, kind="hook" if logon else "init", category="B-53" if logon else "B-48", name=word(last(r.get("path"))), file=word(r.get("path")),
                      runs="" if logon else word(r.get("path")), mtime=when(r.get("modified")), ctime=when(r.get("created")), sha256=word(r.get("sha256")))
            continue
        key = "%s\\%s" % (r.get("hive"), r.get("key"))
        if r.get("state") != "present" or not r.get("value") or r["value"] == '""' or _SWITCH.search("%s:%s" % (key, r.get("name"))):
            continue
        kind, cat = next(((k, c) for rx, k, c in _KEYS if re.search(rx, key) or re.search(rx, "%s:%s" % (key, r.get("name")))), ("hook", "B-53"))
        user = re.match(r"Users\\(S-1-[\d-]+)\\", key)
        f.add(t, place, kind=kind, category=cat, name=word(r.get("name")) or "(default)", file=word(key + (" (32-bit)" if r.get("view") == "32" else "")),
              account=word(user.group(1)) if user else "", runs=word(r["value"]))


def parse_persistence(f) -> None:
    t = "persistence"
    for place, r in rows(f, t, "pre-svc"):
        runs = str(r.get("line") or "") + (" ; dll " + str(r["dll"]) if r.get("dll") else "") + (" ; on failure " + str(r["failure"]) if r.get("failure") else "")
        f.add(t, place, kind="unit", category="B-47", name=word(r.get("name")), file=word(r.get("dll") or r.get("image")), account=word(r.get("account")), runs=word(runs),
              active=_ACTIVE.get(str(r.get("state")).lower(), "inactive"), mtime=when(r.get("modified")), ctime=when(r.get("created")))
    for place, r in rows(f, t, "pre-drivers"):
        f.add(t, place, kind="module", category="B-52", name=word(r.get("name")), file=word(r.get("path")), runs=word(r.get("path")),
              active=_ACTIVE.get(str(r.get("state")).lower(), "inactive"), mtime=when(r.get("modified")))
    for place, r in rows(f, t, "p-tasks"):
        shown = r.get("state") not in ("file-only", "cache-only", "no-descriptor", "unreadable")
        f.add(t, place, kind="cron", category="B-46", name=word(r.get("path")), file=word(r.get("path")), account=word(r.get("account")), runs=word(r.get("actions")),
              active=("active" if r.get("enabled") else "inactive") if shown else "not-loaded", mtime=when(r.get("file_modified")), ctime=when(r.get("file_created")),
              mode="" if shown else word(r.get("state")), sha256=word(r.get("sha256")))
    for place, r in rows(f, t, "p-wmi"):
        runs = " ; ".join(str(r[k]) for k in ("query", "command", "script", "filter", "consumer") if r.get(k))
        f.add(t, place, kind="hook", category="B-49", name=word(r.get("name") or r.get("consumer")), file=word("%s %s" % (r.get("namespace"), r.get("class"))), runs=word(runs))
    for step in ("pre-autorun", "p-hijack", "p-lsa"):
        _registry(f, step)


# ------------------------------------------------- packages, clock and logs

def parse_packages(f) -> None:
    for place, r in rows(f, "packages", "q-hotfix"):
        f.add("packages", place, name=word(r.get("id")), version=word(r.get("version")), arch="", installed=when(r.get("installed")))
    for place, r in rows(f, "packages", "q-programs"):
        day = re.fullmatch(r"(20\d\d)(\d\d)(\d\d)", str(r.get("installed") or ""))
        f.add("packages", place, name=word(r.get("name")), version=word(r.get("version")), arch="32-bit" if r.get("view") == "32" else "64-bit",
              installed="%s-%s-%sT00:00:00Z" % day.groups() if day else "")


LEAST_STEP_MS = 1000                                            # a time service moves the clock by less many times a day


def parse_clock_changes(f) -> None:
    for place, r in rows(f, "clock-changes", "p-ev-clock"):
        data = r.get("data") if isinstance(r.get("data"), dict) else {}
        moved = str(data.get("TimeDeltaInMs") or "")
        if when(r.get("time")) and not (re.fullmatch(r"-?\d+", moved) and abs(int(moved)) < LEAST_STEP_MS):
            f.add("clock-changes", place, when=when(r["time"]), source="event-log")


# subcategory of the audit policy, by its id: the names are in the language of the host -> event class
_AUDIT = {"0CCE9215": "logon", "0CCE921B": "privilege", "0CCE9235": "privilege", "0CCE922B": "program-start"}
_CHANNELS = {"Security": ("logon", "privilege", "program-start"), "System": ("system",), "Application": ("other",), "Setup": ("system",),
             "Microsoft-Windows-Sysmon/Operational": ("program-start",)}


def _audit(f) -> dict:
    """{class: yes|no|unknown} from the audit policy. A setting in a language nobody mapped is unknown, never yes."""
    out = {}
    for place, line in f.lines("log-settings", "pre-audit"):
        try:
            c = next(csv.reader(io.StringIO(line.decode("utf-8", "replace").strip("\r\ufeff"))), [])
        except csv.Error:
            c = []
        m = re.fullmatch(r"\{([0-9A-F]{8})-[0-9A-F-]{27}\}", c[3]) if len(c) >= 5 else None
        if not m:
            if c and c[0] != "Machine Name" and len(c) < 5:
                f.miss("log-settings", place)
            continue
        f.add("log-settings", place, file="audit policy", line="", setting=word("%s = %s" % (c[2], c[4])))
        kind = _AUDIT.get(m.group(1))
        if kind:
            got = {"Success and Failure": "yes", "Success": "yes", "Failure": "yes", "No Auditing": "no"}.get(c[4], "unknown")
            out[kind] = got if kind not in out or got == out[kind] else "yes" if "yes" in (got, out[kind]) else "unknown"
    return out


def parse_logs(f) -> None:
    policy = _audit(f)
    for place, r in rows(f, "log-settings", "p-logset"):
        if r.get("kind") == "service":
            f.add("log-settings", place, file="service", setting=word("%s = %s, %s" % (r.get("name"), r.get("state"), r.get("start"))))
        else:
            f.add("log-settings", place, file=word("%s\\%s" % (r.get("hive"), r.get("key"))), setting=word("%s = %s" % (r.get("name", "(key)"), r.get("value", r.get("state")))))
    for place, r in rows(f, "log-files", "pre-logs"):
        if r.get("kind") == "archived":
            f.add("log-files", place, path=word(r.get("path")), type="file", bytes=number(r.get("bytes")), mtime=when(r.get("modified")), ctime=when(r.get("created")))
        elif r.get("state") == "present":
            name = str(r.get("log"))
            f.add("log-files", place, path=word(r.get("path")), type="file", bytes=number(r.get("bytes")), mtime=when(r.get("newest")))
            for kind in _CHANNELS.get(name, ("other",)):
                recorded = "no" if not r.get("enabled") else policy.get(kind, "unknown") if name == "Security" else "yes" if number(r.get("records")) not in ("", "0") else "unknown"
                f.add("log-coverage", place, log=word(name), recorded=recorded, keep_days=None, oldest=when(r.get("oldest")), oldest_basis="event" if when(r.get("oldest")) else "none",
                      newest=when(r.get("newest")), newest_basis="event" if when(r.get("newest")) else "none", files=1, bytes=number(r.get("bytes")), **{"class": kind})
        elif r.get("state") != "absent":
            f.miss("log-files", place)
    sites = {}
    for place, r in rows(f, "log-files", "q-iislogs"):
        if r.get("state") != "present":
            f.miss("log-files", place)
            continue
        f.add("log-files", place, path=word(r.get("path")), type="file", bytes=number(r.get("bytes")), mtime=when(r.get("modified")), ctime=when(r.get("created")))
        sites.setdefault(word(r.get("site")), []).append((place, r))
    for site, found in sorted(sites.items()):
        f.add("log-coverage", found[0][0], log="IIS " + site, recorded="yes", oldest=min(when(r.get("created")) for _p, r in found), oldest_basis="file-time",
              newest=max(when(r.get("modified")) for _p, r in found), newest_basis="file-time", files=len(found),
              bytes=sum(int(number(r.get("bytes")) or 0) for _p, r in found), **{"class": "web"})
    f.sources["log-coverage"] = dict(f.sources["log-files"])


PARSERS = (parse_identity, parse_tools, parse_sessions, parse_processes, parse_logs, parse_listeners, parse_accounts, parse_persistence,
           parse_packages, parse_clock_changes)
