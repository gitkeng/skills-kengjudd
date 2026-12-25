"""The shipped anomaly rules over the fact tables of one bundle, and the register that keeps every anomaly.

An anomaly is a question, never a finding: something stands on the host that no list explains,
or that a rule marks. It stays open until it is resolved in one of four ways, and which way a
rule accepts is fixed. Numbers of the rules follow the list of the design.
"""
from __future__ import annotations

import datetime
import re

from . import brief_in, core, winparsers

REGISTER = ("40_verdicts", "anomalies.json")
LISTED_ONLY = (1, 2, 3)             # only an outside record or an entry of the authorised list explains these
RESOLUTIONS = ("evidence", "statement", "item", "finding")
COLUMNS = ("id", "rule", "category", "object", "detail", "place", "state")
# Rules of the design that this version does not evaluate, printed as a limit.
NOT_EVALUATED = {
    "4": "configured against running, beyond a unit that runs and has no definition file",
    "9 last-login": "the last-login table against the login records: binary records are not parsed",
    "9 terminal": "a terminal in use with no session record",
    "14": "a directory whose name no path value can carry: walks in slices are not built",
}
_LOGIN_UID = 1000
_KERNEL = re.compile(r"(?:kworker|ksoftirqd|migration|rcu_|kthreadd|watchdog|khugepaged|kswapd|kdevtmpfs|jbd2|scsi_|cpuhp|irq/|kauditd|writeback)")
# A variable of a cron table that changes nothing a job runs with. Any other one, a preloaded library included, is asked about.
_PLAIN_CRON = re.compile(r"SHELL=/bin/(?:ba)?sh|MAILTO=(?:root|\"\"|)|HOME=/|RANDOM_DELAY=\d+|START_HOURS_RANGE=[\d-]+"
                         r"|PATH=(?:/usr/local/s?bin|/usr/s?bin|/s?bin|/usr/lib/sysstat)(?::(?:/usr/local/s?bin|/usr/s?bin|/s?bin|/usr/lib/sysstat))*")
# An installation or an update changes files by the hundred in one go: from LEAST changes with no pause above PAUSE seconds,
# they are one question. It keeps its members, so nothing is lost: facts.py show grouped lists them.
LEAST, PAUSE = 20, 600
_LOOSE = ("/tmp/", "/var/tmp/", "/dev/shm/", "/run/user/")


def _list(ws) -> dict:
    """{kind: {value}} of the authorised entries that count for this host."""
    out = {}
    for e in brief_in.current(ws).get("authorised", []):
        if e["host"] == ws.audit["host_label"] and e["counts"]:
            out.setdefault(e["kind"], {})[e["value"].lower() if e["kind"] == "listener" else e["value"]] = e["id"]
    return out


def window_start(ws):
    starts = [w["from"] for w in brief_in.current(ws).get("windows", []) if w.get("from")]
    return min(starts) if starts else None


def run(ws, f, record: dict, reference=frozenset()) -> list:
    """[{rule, category, object, detail, place}] for one bundle. reference: SHA-256 values of a registered known-good reference."""
    out, known, start = [], _list(ws), window_start(ws)

    def add(rule, category, obj, detail, place, **more):
        out.append(dict({"rule": rule, "category": category, "object": obj[:300], "detail": detail[:300], "place": place}, **more))

    def rows(table):
        return [(r, "%s-%d" % (table, n)) for n, r in enumerate(f.rows[table], 1)]

    def recent(r, *names):
        return start and next((r[n] for n in names if r.get(n) and r[n] >= start[:len(r[n])]), None)

    changes = []                                        # (time, category, object, place): grouped below
    if core.OS == "windows":
        _windows(add, rows, recent, known, reference, changes)
        _windows_web(f, add, recent, changes)
        _windows_firewall(f, add)
    else:
        _linux(f, add, rows, recent, known, reference, changes)
    for r, at in rows("packages"):
        if recent(r, "installed"):
            changes.append((r["installed"], "B-60", "package %s" % r["name"], at))
    least, pause = (5, 6 * 3600) if core.OS == "windows" else (LEAST, PAUSE)      # Windows updates its parts in many small goes a day
    for burst in bursts(changes, pause):
        if len(burst) < least:
            for when, cat, obj, at in burst:
                add(2, cat, obj, "%s at %s" % ("installed" if cat == "B-60" else "changed", when), at)
        else:
            add(2, "", "changes in one go from %s" % burst[0][0], "", burst[0][3], members=[[cat, obj, when] for when, cat, obj, _at in burst])
    for r, at in rows("log-files"):
        if core.OS == "windows":
            break
        if r["type"] == "file" and r.get("bytes") == "0" and re.fullmatch(r"/var/log/(?:auth\.log|secure|messages|syslog|wtmp|audit/audit\.log)", r["path"]):
            add(5, "B-63", r["path"], "is empty; last changed %s" % r["mtime"], at)
    if core.OS == "windows":
        _windows_logs(add, rows, start)
    for s in record["steps"]:
        if s["status"].split(" ")[0] in ("failed", "timeout", "denied", "interrupted"):
            add(6, "", "step " + s["id"], s["status"], "step " + s["id"])
    for r, at in rows("marks"):
        if r["kind"] == "separator-imitation":
            add(10, "", "separator imitation in %s" % r["path"], "the content holds a line that looks like the head of another file", at)
    if (f.b.steps.get("e-earlier") or {}).get("status") == "collected":
        for place, m in f.stat_rows("marks", "e-earlier"):
            add(11, "B-36", core.escape(m.group("path").decode("utf-8", "replace")), "the folder of a package that never came back stands on the host", place)
    if any(r["kind"] == "rebuild-record" for r in ws.audit.get("offhost", {}).values()) and record["identity"]["class"] != "rebuilt":
        add(12, "", "rebuild record", "a rebuild is registered and the identity says %s" % record["identity"]["class"], "identity")
    skipped, taken = len(record["skipped_load"]), sum(1 for s in record["steps"] if s["status"] in ("collected", "empty", "absent"))
    if skipped > 3 and skipped > (skipped + taken) / 2:
        add(13, "", "load", "%d steps were skipped for load; any account of the host can raise that figure" % skipped, "steps")
    return out


def _linux(f, add, rows, recent, known, reference, changes) -> None:
    can_log_on = {r["account"] for r, _at in rows("accounts-keys") if r["kind"] == "account" and r["login"] == "yes"}
    system_ages = {}
    seen = set()
    for r, at in rows("listeners"):
        if r["proto"] == "packet":
            add(9, "B-06", "packet socket inode %s" % r["inode"], "a socket that reads every packet; owner: %s" % (r.get("program") or "none seen"), at)
            continue
        name = "%s/%s" % (r["proto"].rstrip("6"), r["port"])
        if name in seen:
            continue
        seen.add(name)
        if name not in known.get("listener", {}):
            add(1, "B-06", name, "listens on %s, program %s" % (r["address"], r.get("program") or "not known"), at)
        if r["owner"] == "none-seen":
            add(9, "B-07", name, "no process holds this socket; a listener of the kernel has none, and a hidden process looks the same", at)
    for r, at in rows("accounts-keys"):
        who = r.get("account") or "(no account)"
        if r["kind"] == "account":
            if r["login"] == "yes" and (int(r["uid"]) == 0 or int(r["uid"]) >= _LOGIN_UID) and who not in known.get("account", {}) and who != "root":
                add(1, "B-38", "account " + who, "can log on, user id %s" % r["uid"], at)
            if r["admin"] == "yes" and who != "root" and who not in known.get("account", {}):
                add(3, "B-38", "rights of " + who, r["admin_by"], at)
        elif r["kind"] == "password-age" and recent(r, "last_change_day") and can_log_on and who not in can_log_on:
            system_ages.setdefault(r["last_change_day"], []).append((who, at))
        elif r["kind"] == "password-age" and recent(r, "last_change_day"):
            add(2, "B-39", "password of " + who, "changed on %s" % r["last_change_day"], at)
        elif r["kind"] == "authorised-key" and r["key_fp"] not in known.get("key", {}):
            add(1, "B-41", "%s for %s" % (r["key_fp"], who), "in %s" % r["file"], at)
        elif r["kind"] == "key-file" and recent(r, "ctime", "mtime"):
            add(2, "B-41", "%s of %s" % (r["file"], who), "changed at %s" % recent(r, "ctime", "mtime"), at)
    for day, found in sorted(system_ages.items()):
        add(2, "B-39", "passwords of accounts that cannot log on, %s" % day, "", found[0][1], members=[["B-39", who, day] for who, _at in found])
    tasks, unlisted, changed = known.get("task", {}), {}, set()
    steps = getattr(f.b, "steps", None) or {}
    vendor = any(re.fullmatch(r"(?:[pqf]|g\d+)-vendor", s) and v["status"] == "collected" for s, v in steps.items())
    defined = {r["name"] for r, _at in rows("persistence") if r.get("file")}
    for r, at in rows("persistence"):
        if r.get("sha256") and r["sha256"] in reference:
            continue
        if r["name"] in tasks or r.get("file") in tasks:
            pass                                        # an entry names a task; a change of its file in the window is still asked about
        elif r["kind"] == "cron" and _PLAIN_CRON.fullmatch(r.get("runs") or ""):
            pass
        elif r.get("runs") and r["kind"] in ("cron", "at", "timer", "linker") or (r["kind"] == "unit" and r.get("runs") and "/lib/systemd/" not in (r.get("file") or "")):
            add(1, r["category"], "%s %s in %s: %s" % (r["kind"], r["name"], r.get("file"), r["runs"]), "account %s starts %s" % (r.get("account") or "-", r["runs"]), at)
        elif r.get("file"):
            unlisted.setdefault(r["category"], []).append((r["file"], at))
        elif vendor and r["active"] != "not-loaded" and re.sub(r"@.*(\.\w+)$", r"@\1", r["name"]) not in defined:
            # only where the folder of the distribution was read; a name that is merely referred to starts nothing
            add(4, "B-47", "unit " + r["name"], "is %s and none of the files read defines it" % r["active"], at)
        # What lies in /run is written anew at every start, so its time says when the host started; rule 1 asks about what it runs.
        if r.get("file") and not r["file"].startswith("/run/") and recent(r, "ctime", "mtime") and r["file"] not in changed:
            changed.add(r["file"])
            changes.append((recent(r, "ctime", "mtime"), r["category"], r["file"], at))
    for cat, files in sorted(unlisted.items()):
        # A distribution brings these by the dozen; one question for all of them, which a known-good reference answers.
        add(1, cat, "%s: files with no entry and no reference" % cat, "", files[0][1], members=sorted([cat, name, ""] for name in {n for n, _at in files}))
    seen = set()
    for r, at in rows("processes"):
        if r["pid"] in seen:
            continue
        path = r.get("path") or ""
        if path and _KERNEL.match(r.get("program") or "") and r.get("ppid") != "2":
            add(9, "B-14", "process %s" % r["program"], "is named like a kernel thread and runs %s" % path, at)
        elif path and (r.get("deleted") == "yes" or path.startswith(_LOOSE)):
            add(9, "B-14", "process %s" % path, "%s; ask the owner now, it is gone after a restart" % (
                "its program file is deleted" if r.get("deleted") == "yes" else "runs from a folder everybody can write to"), at)
        else:
            continue
        seen.add(r["pid"])
    for step in ("p-hist-meta",):
        for place, m in f.stat_rows("marks", step):
            path = m.group("path").decode("utf-8", "replace")
            if int(m.group("type"), 16) & 0xF000 == 0xA000 or m.group("size") == b"0":
                add(9, "B-45", core.escape(path), "a shell history that is a link or empty", place)

# --------------------------------------------------------------- Windows

# A folder of the system: what runs from there came with Windows or was put there by an administrator, and both look alike.
_SYSTEM = re.compile(r'(?i)^"?(?:[a-z]:\\windows|%systemroot%|%windir%|\\systemroot)\\|^"?system32\\|^"?[a-z]:\\(?:programdata\\microsoft|program files)\\windows defender\\')
_OPEN_TO_ALL = re.compile(r"(?i)\\(?:temp|tmp|users\\public|perflogs|downloads|\$recycle\.bin|appdata\\local\\temp)\\")
_WIDE = 4096                        # more open ports than this in one rule is no rule for a service; passive FTP takes about a thousand
_DYNAMIC = 49152                    # the ports the remote-call services take anew at every start
# Values Windows itself sets under the keys that decide what starts with a logon, a program or the system.
_PLAIN = re.compile("(?i)" + "|".join((
    r"Shell=explorer\.exe", r"SecurityHealth=%windir%\\system32\\SecurityHealthSystray\.exe", r"Userinit=[a-z]:\\windows\\system32\\userinit\.exe,?", r"VmApplet=SystemPropertiesPerformance\.exe /pagefile", r"BootExecute=autocheck autochk (?:/q /v )?\*",
    r"AutoAdminLogon=0", r"Authentication Packages=msv1_0", r"Notification Packages=(?:rassfm \| )?scecli", r"SecurityProviders=credssp\.dll", r"DllName=(?:%systemroot%|[a-z]:\\windows)\\system32\\(?:w32time|vmictimeprovider)\.dll",
    r"ProviderOrder=(?:RDPNP|LanmanWorkstation|webclient|P9NP|,)+", r"ProviderPath=%systemroot%\\system32\\\w+\.dll", r"Driver=(?:localspl|tcpmon|usbmon|WSDMon|APMon|AppMon|inetpp|FXSMON|win32spl|pjlmon)\.dll",
    r"[\w().-]+=(?:%systemroot%\\system32\\)?(?:authfwcfg|nshdnsclient|dhcpcmonitor|dot3cfg|fwcfg|hnetmon|netiohlp|netprofm|nettrace|nshhttp|nshipsec|nshwfp|p2pnetsh|peerdistsh|rasmontr|rpcnsh|WcnNetsh|whhelper|wlancfg|wshelper|wwancfg|napmontr|nshnap|nettcpip|ifmon|dhcpsapi|ndisimplatcfg)\.dll")))
_HIDDEN = {"file-only": "a definition file the task service does not show", "cache-only": "an entry of the task cache the task service does not show",
           "unreadable": "its definition is no text the collector could read",
           "no-descriptor": "its security descriptor is gone, which hides a task from the task service"}


def _windows(add, rows, recent, known, reference, changes) -> None:
    seen = set()
    for r, at in rows("listeners"):
        proto, port = r["proto"].rstrip("6"), int(r["port"] or 0)
        name = "%s/%d" % (proto, port)
        if name in known.get("listener", {}):
            continue
        dynamic = port >= _DYNAMIC and (_SYSTEM.match(r["path"]) if r.get("path") else r.get("program") in ("services.exe", "wininit.exe", "System"))
        what = "%s/dynamic of %s" % (proto, r.get("program")) if dynamic else name
        if what not in seen:
            seen.add(what)
            add(1, "B-06", what, "listens on %s, program %s" % (r["address"], r.get("path") or r.get("program") or "not known"), at)
        if r["owner"] == "none-seen":
            add(9, "B-07", name, "the process %s that holds it is not in the list of processes" % r.get("pid"), at)
    enabled = {r["account"] for r, _at in rows("accounts-keys") if r["kind"] == "account" and r["login"] == "yes"}
    for r, at in rows("accounts-keys"):
        who = r.get("account") or "(no account)"
        listed = who in known.get("account", {})
        if r["kind"] == "account" and r["login"] == "yes" and not listed:
            add(1, "B-38", "account " + who, "is enabled, id %s" % r["uid"], at)
        if r["kind"] in ("account", "member") and r["admin"] == "yes" and r["login"] == "yes" and not listed:
            add(3, "B-38", "rights of " + who, r["admin_by"], at)
        elif r["kind"] == "password-age" and who in enabled and recent(r, "last_change_day"):
            add(2, "B-39", "password of " + who, "changed on %s" % r["last_change_day"], at)
        elif r["kind"] == "authorised-key" and r["key_fp"] not in known.get("key", {}):
            add(1, "B-41", "%s for %s" % (r["key_fp"], who), "in %s" % r["file"], at)
        elif r["kind"] == "key-file" and recent(r, "mtime", "ctime"):
            add(2, "B-41", "%s of %s" % (r["file"], who), "changed at %s" % recent(r, "mtime", "ctime"), at)
    tasks, own, changed = known.get("task", {}), {}, set()
    for r, at in rows("persistence"):
        name, runs, file, cat = r["name"], r.get("runs") or "", r.get("file") or "", r["category"]
        if r.get("sha256") and r["sha256"] in reference:
            continue
        if r.get("mode") == "cache-only" and name.lower().startswith("\\microsoft\\"):
            own.setdefault((cat, "Microsoft task that only the task cache still names, as an upgrade leaves them"), []).append((name, at))
        elif r.get("mode") in _HIDDEN:
            add(4, cat, "task " + name, _HIDDEN[r["mode"]], at)
        elif name in tasks or file in tasks:
            pass
        elif r["kind"] in ("unit", "module", "cron"):
            # What starts from a folder of the system comes by the hundred; a known-good reference or a reader answers for it as one question.
            # A task or service that hands a line to a shell or a script host is asked about by itself, wherever that program lies.
            parts = [p for p in re.split(r" ; (?:dll |on failure )?", runs) if p]
            plain = all(_SYSTEM.match(p) or p.startswith("com ") or "\\" not in p.split(" ")[0] for p in parts) and (parts or r["kind"] == "module")
            hands_on = any(_HANDS_ON.search(p) for p in parts)
            word = {"unit": "service", "module": "driver", "cron": "task"}[r["kind"]]
            if r["active"] == "not-loaded" and r["kind"] == "unit":
                add(4, cat, "service " + name, "has a key and the service manager does not show it: %s" % runs, at)
            elif plain and hands_on and name.lower().startswith("\\microsoft\\windows\\"):
                own.setdefault((cat, "task of the Windows folder that hands a line to a shell or a script host"), []).append(("%s: %s" % (name, runs), at))
            elif plain and not hands_on:
                own.setdefault((cat, word + " that starts from a folder of the system"), []).append((name, at))
            else:
                add(1, cat, "%s %s: %s" % (word, name, runs), "account %s, %s" % (r.get("account") or "-", r["active"]), at)
        elif r["category"] == "B-48" and core.last_part(file).lower() == "desktop.ini" or cat == "B-49" and name in ("SCM Event Log Filter", "SCM Event Log Consumer"):
            pass                                        # the one subscription Windows ships
        elif "_Classes\\CLSID\\" in file:
            own.setdefault((cat, "component a user registered over the one of the system, which a program loads in its place"), []).append(("%s: %s" % (file, runs), at))
        elif r["kind"] == "hook" and r.get("sha256") and _SYSTEM.match(file):
            own.setdefault((cat, "program of the logon screen, with its hash in the table persistence"), []).append((file, at))
        elif not _PLAIN.fullmatch("%s=%s" % (name, runs)):
            add(1, cat, "%s in %s: %s" % (name, file, runs), "starts or is loaded with a logon, a program or the system", at)
        if recent(r, "mtime", "ctime") and (file or name).lower() not in changed:
            changed.add((file or name).lower())
            changes.append((recent(r, "mtime", "ctime"), cat, file or name, at))
    for (cat, word), found in sorted(own.items()):
        add(1, cat, "%s: every %s" % (cat, word), "", found[0][1], members=sorted([cat, n, ""] for n in {n for n, _at in found}))
    seen = set()
    for r, at in rows("processes"):
        path = r.get("path") or ""
        if not path or path.lower() in seen:
            continue
        seen.add(path.lower())
        if r.get("deleted") == "yes" or _OPEN_TO_ALL.search(path):
            add(9, "B-14", "process %s" % path, "%s; ask the owner now, it is gone after a restart" % (
                "its program file is not there" if r.get("deleted") == "yes" else "runs from a folder many can write to"), at)
        elif core.last_part(path).lower() in _SYSTEM_NAMES and not _SYSTEM.match(path):
            add(9, "B-14", "process %s" % path, "is named like a program of the system and lies elsewhere", at)


def _windows_web(f, add, recent, changes) -> None:
    """Who asked the web server for what looks like an attack, and the web files that changed."""
    who = {}
    for place, r in winparsers.rows(f, "log-files", "q-iisreq"):
        if r.get("kind") != "request" or not r.get("odd"):
            continue
        named = [p.rpartition("=") for p in str(r.get("odd_clients") or "").split()]
        clients = str(r.get("clients") or "").split()
        if not named:                                   # a bundle of an older kit counts them and does not say whose they were
            named = [(clients[0] if len(clients) == 1 else "one of " + " ".join(clients) if clients else "an address the log does not keep", "=", r["odd"])]
        for ip, _is, n in named:
            w = who.setdefault(winparsers.word(ip), {"n": 0, "sites": set(), "status": {}, "first": "9", "last": "", "place": place})
            w["n"] += int(n)
            w["sites"].add(winparsers.word(r.get("site")))
            word = winparsers.word(r.get("status")) or "-"
            w["status"][word] = w["status"].get(word, 0) + int(n)
            w["first"] = min(w["first"], winparsers.when(r.get("odd_first") or r.get("first")) or "9")
            w["last"] = max(w["last"], winparsers.when(r.get("odd_last") or r.get("last")))
    refused = []
    for ip, w in sorted(who.items()):
        served = sum(n for s, n in w["status"].items() if not s.startswith("4"))
        said = "%d request(s) to %s from %s to %s, answered %s; %s" % (
            w["n"], ", ".join(sorted(w["sites"])[:3]), w["first"], w["last"], ", ".join("%s %d" % x for x in sorted(w["status"].items())[:6]),
            "%d were not refused: read them first" % served if served else "none was answered with a page, which does not prove that nothing ran")
        (add if served else lambda *a: refused.append(a))(15, "B-71", "web requests that look like an attack from " + ip, said, w["place"])
    if len(refused) < LEAST:
        for a in refused:
            add(*a)
    else:
        add(15, "B-71", "B-71: every address that sent web requests that look like an attack and were all refused", "", refused[0][4],
            members=[["B-71", a[2].rpartition(" from ")[2], a[3]] for a in refused])
    seen = set()
    for place, r in winparsers.rows(f, "log-files", "q-iiscontent"):
        path, at = winparsers.word(r.get("path")), recent({k: winparsers.when(r.get(k)) for k in ("modified", "created")}, "modified", "created")
        if at and not r.get("kind") and path.lower() not in seen:
            seen.add(path.lower())
            changes.append((at, "B-70", path, place))


def _windows_firewall(f, add) -> None:
    """An inbound rule bound to no program, service or address that opens thousands of ports makes every narrower rule idle."""
    for place, r in winparsers.rows(f, "listeners", "q-fwrules"):
        g = {}
        for cell in winparsers.word(r.get("value")).split("|"):
            k, is_, v = cell.partition("=")
            if is_:
                g.setdefault(k, []).append(v)
        if [g.get(k) for k in ("Action", "Active", "Dir")] != [["Allow"], ["TRUE"], ["In"]] or g.get("Protocol", ["6"])[0] not in ("6", "17"):
            continue
        if any(k in g for k in ("App", "Svc", "AppPkgId")) or any(k.startswith(("RA4", "RA6")) for k in g):
            continue
        ports = [v for k, vs in g.items() if k.startswith("LPort") for v in vs]
        opened = sum(int(b or a) - int(a) + 1 for a, b in re.findall(r"\b(\d{1,5})(?:-(\d{1,5}))?\b", " ".join(ports))) if ports else 65536
        if opened > _WIDE:
            add(16, "B-29", "firewall rule %s" % g.get("Name", [r.get("name")])[0], "lets every address in to %s, for any program" % (
                "%s port %s" % ({"6": "TCP", "17": "UDP"}[g["Protocol"][0]], ", ".join(ports)) if ports and "Protocol" in g else "every port"), place)


def _windows_logs(add, rows, start) -> None:
    """A log that is off, or whose oldest record is younger than the window, and the event that says a log was cleared."""
    seen = set()
    for r, at in rows("log-coverage"):
        if r["log"] in ("Security", "System") and r["log"] not in seen:
            seen.add(r["log"])
            if not r.get("oldest"):
                add(5, "B-63", "log " + r["log"], "holds no record", at)
            elif start and r["oldest"] > start:
                add(5, "B-63", "log " + r["log"], "begins on %s, after the start of the window: it was cleared or it was too small" % r["oldest"][:10], at)


_SYSTEM_NAMES = frozenset("svchost.exe lsass.exe services.exe csrss.exe smss.exe wininit.exe winlogon.exe explorer.exe spoolsv.exe taskhostw.exe dllhost.exe conhost.exe rundll32.exe".split())
_HANDS_ON = re.compile(r"(?i)\b(?:cmd|powershell|pwsh|wscript|cscript|mshta|rundll32|regsvr32|certutil|bitsadmin|msbuild|installutil|schtasks|curl)(?:\.exe)?\b[\"']?\s+\S")


def _seconds(when: str) -> float:
    return datetime.datetime.strptime(when[:19], "%Y-%m-%dT%H:%M:%S").timestamp()


def bursts(changes: list, pause: int = PAUSE) -> list:
    """The changes in the order of time, cut wherever there was a pause."""
    out = []
    for c in sorted(changes):
        if out and _seconds(c[0]) - _seconds(out[-1][-1][0]) <= pause:
            out[-1].append(c)
        else:
            out.append([c])
    return out


def describe(a: dict) -> str:
    """The detail of an anomaly that stands for many."""
    m = a["members"]
    if a["rule"] == 2 and not a["category"]:
        kinds = {}
        for cat, _o, _w in m:
            kinds[cat] = kinds.get(cat, 0) + 1
        first, last = min(x[2] for x in m), max(x[2] for x in m)
        return "%d change(s) until %s: %s; an update or an installation looks like this, and so does a change hidden in one" % (
            len(m), last if last != first else "the same second", ", ".join("%s %d" % k for k in sorted(kinds.items())))
    return "%d in all; the first: %s" % (len(m), m[0][1])


# -------------------------------------------------------------- register

def register(ws) -> dict:
    path = ws.at(*REGISTER)
    import os
    return core.read_json(path) if os.path.lexists(path) else {"format": "lha-anomalies/1", "rows": {}}


def save(ws, d: dict) -> None:
    core.write_file(ws.at(*REGISTER), core.dump_json(d))


def key(a: dict) -> tuple:
    return a["rule"], a["category"], a["object"]


def merge(d: dict, bundle: str, found: list) -> list:
    """Give each anomaly of a bundle its id: the one it had, or the next. Returns the ids that are new."""
    have, new = {key(a): i for i, a in d["rows"].items()}, []
    inside = {tuple(m): i for i, a in d["rows"].items() if a["rule"] == 2 for m in a.get("members", ())}
    for a in found:
        if a["rule"] == 2 and "members" not in a and (a["category"], a["object"], a["detail"].rpartition(" at ")[2]) in inside:
            d["rows"][inside[a["category"], a["object"], a["detail"].rpartition(" at ")[2]]]["last"] = bundle
            continue                                    # a visit that reads less sees a part of the group; it is the same question
        ident = have.get(key(a))
        if a.get("members"):
            if not ident and a["rule"] == 2:            # the first change of the group may be one an earlier visit did not read
                ident = next((inside[tuple(m)] for m in a["members"] if tuple(m) in inside), None)
            old = d["rows"][ident]["members"] if ident else []
            a = dict(a, members=sorted({tuple(m) for m in old} | {tuple(m) for m in a["members"]}))
            a["members"] = [list(m) for m in a["members"]]
            a["detail"] = describe(a)
            if ident:
                d["rows"][ident]["members"] = a["members"]
        if not ident:
            ident = "AN-%03d" % (len(d["rows"]) + 1)
            d["rows"][ident] = dict(a, first=bundle, resolution=None, by="rule")
            have[key(a)] = ident
            new.append(ident)
        row = d["rows"][ident]
        if row["resolution"] and row["detail"] != a["detail"]:
            # What was explained is not what stands there now: a file changed once more is a new question under the old id.
            row.setdefault("earlier", []).append({"detail": row["detail"], "resolution": row["resolution"]})
            row["resolution"] = None
        row.update(last=bundle, place=a["place"], detail=a["detail"])
    return new


def is_open(a: dict) -> bool:
    """Not explained: nobody resolved it, or it turned out to be something to act on."""
    return not a.get("resolution") or a["resolution"]["category"] in ("item", "finding")
