"""The tables of listeners, accounts and keys, persistence entries, packages and clock changes.

Each parser takes a Facts object of facts.py. A line it cannot read is counted, never guessed.
Host strings are stored escaped. What a table cannot tell is the word unknown, never no.
"""
from __future__ import annotations

import base64
import binascii
import datetime
import hashlib
import re

import view

from . import bundle as bundles

MAX_CELL = 2000


def text(value: bytes) -> str:
    """A host string as it is stored: every control, format and invalid byte visible, long ones cut."""
    shown = view._OWN_MARK.sub("<U+003C>", value.decode("utf-8", "surrogateescape"))
    return view.cut(view.escape(shown), MAX_CELL)


def stamp(epoch) -> str:
    try:
        return datetime.datetime.fromtimestamp(int(float(epoch)), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, ValueError, OSError):
        return ""


# --------------------------------------------------------------- listeners

_BIG_ENDIAN = ("s390x", "s390", "ppc64", "ppc", "sparc64", "mips")
_SOCKET = re.compile(rb"\s*\d+: ([0-9A-F]{8}|[0-9A-F]{32}):([0-9A-F]{4}) [0-9A-F]+:[0-9A-F]{4} ([0-9A-F]{2}) \S+ \S+ \S+\s+(\d+)\s+\d+ (\d+)(?: .*)?")
_PACKET = re.compile(rb"\s*[0-9a-f]+\s+\d+\s+\d+\s+([0-9a-f]{4})\s+(\d+)\s+\d+\s+\d+\s+(\d+)\s+(\d+)\s*")
_OPEN = {"tcp": b"0A", "udp": b"07", "raw": b"07"}


def address(raw: bytes, big: bool = False) -> str:
    """A kernel table prints each 32-bit word of an address in the byte order of the machine."""
    data = binascii.unhexlify(raw)
    data = data if big else b"".join(data[i:i + 4][::-1] for i in range(0, len(data), 4))
    if len(data) == 4:
        return ".".join(str(x) for x in data)
    import ipaddress
    return str(ipaddress.IPv6Address(data))


def parse_listeners(f) -> None:
    """Every socket that waits for a peer, with its owner by the socket's inode. Who owns it is joined here, not asked of a tool."""
    owners, arch = {}, (f.rows["identity"] or [{}])[0].get("arch")
    for place, (link, target) in f.records("listeners", "pre-socks"):
        m, s = re.fullmatch(rb"/proc/(\d+)/fd/\d+", link), re.fullmatch(rb"socket:\[(\d+)\]", target)
        if not m or not s:
            f.miss("listeners", place)
            continue
        owners.setdefault(s.group(1), set()).add(m.group(1).decode())
    running = {}
    for p in f.rows["processes"]:
        if p["sample"] in ("first", "second"):
            running.setdefault(p["pid"], {}).update({k: v for k, v in p.items() if v})
    seen = f.sources["listeners"].get("pre-socks") in ("collected", "empty")

    def add(place, proto, raw, port, uid, inode):
        pids = sorted(owners.get(inode, ()), key=int)
        for pid in pids or [None]:
            p = running.get(pid, {})
            f.add("listeners", place, proto=proto, address=address(raw, arch in _BIG_ENDIAN) if raw else "", port=port, uid=uid, inode=inode.decode(),
                  owner="seen" if pid else "none-seen" if seen and inode != b"0" else "unknown", pid=pid, program=p.get("program"),
                  path=p.get("path"), account=p.get("account"))

    for place, line in f.lines("listeners", "pre-sock-listen"):
        name, _colon, row = line.partition(b":")
        m = _SOCKET.fullmatch(row)
        proto = name.rsplit(b"/", 1)[-1].decode("ascii", "replace")
        if not m or proto not in ("tcp", "tcp6"):
            f.miss("listeners", place)
        elif m.group(3) == _OPEN["tcp"]:
            add(place, proto, m.group(1), int(m.group(2), 16), m.group(4).decode(), m.group(5))
    for place, m in f.members("listeners", "pre-sock-udp"):
        proto = m["path"].rsplit(b"/", 1)[-1].decode("ascii", "replace")
        for n, line in enumerate(m["data"].split(b"\n")[1:], 1):          # the first line is the heading
            if not line.strip():
                continue
            at = "%s+%d" % (place, n)
            if proto == "packet":
                k = _PACKET.fullmatch(line)
                add(at, proto, b"", None, k.group(3).decode(), k.group(4)) if k else f.miss("listeners", at)
                continue
            k = _SOCKET.fullmatch(line)
            if not k:
                f.miss("listeners", at)
            elif k.group(3) == _OPEN["raw" if proto.startswith("raw") else "udp"]:
                add(at, proto, k.group(1), int(k.group(2), 16), k.group(4).decode(), k.group(5))


# ------------------------------------------------------- accounts and keys

ADMIN_GROUPS = (b"wheel", b"sudo", b"admin")
_NO_LOGIN = (b"/sbin/nologin", b"/usr/sbin/nologin", b"/bin/false", b"/usr/bin/false", b"/bin/sync", b"/sbin/shutdown", b"/sbin/halt")
_KEY = re.compile(rb"(?:^|[ \t])((?:ssh|ecdsa|sk-ssh|sk-ecdsa)-[A-Za-z0-9@.-]+)[ \t]+([A-Za-z0-9+/]+={0,3})(?:[ \t]+(.*))?$")
_STAT = re.compile(rb"\d+ \d+ (?P<links>\d+) (?P<type>[0-9a-f]+) (?P<size>\d+) \d+ \d+ (?P<uid>\d+) (?P<gid>\d+) "
                   rb"(?P<atime>-?\d+)(?:\.\d+)? (?P<mtime>-?\d+)(?:\.\d+)? (?P<ctime>-?\d+)(?:\.\d+)? (?P<path>/.*)", re.S)


def key_options(line: bytes):
    """(names of the options, the options as written) in front of the key; quotes may hold blanks and commas."""
    names, start, quoted, n = [], 0, False, 0
    while n < len(line):
        c = line[n:n + 1]
        if c == b"\\" and quoted:
            n += 1
        elif c == b'"':
            quoted = not quoted
        elif not quoted and c in (b",", b" ", b"\t"):
            names.append(line[start:n].split(b"=", 1)[0].lower())
            start = n + 1
            if c != b",":
                break
        n += 1
    return [text(x) for x in names if x], text(line[:n])


def fingerprint(blob: bytes) -> str:
    return "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(blob, validate=True)).digest()).decode("ascii").rstrip("=")


def _sudoers(f) -> tuple:
    """({account}, {group}, whether every rule was read) that a sudo rule gives rights to."""
    users, groups, whole, alias, step = set(), set(), False, {}, f.either("p-access", "q-access")
    lines = []
    for place, m in f.members("accounts-keys", step):
        if not m["path"].startswith(b"/etc/sudoers"):
            continue
        if m["path"] == b"/etc/sudoers":
            whole = m["status"] in ("collected", "absent")
        elif m["status"] not in ("collected", "absent"):
            whole = False
        lines += re.sub(rb"\\\n", b" ", m["data"]).split(b"\n")
    for line in lines:
        line = line.strip()
        inc = re.match(rb"[#@]include(dir)?\s+(\S+)", line)
        if inc and inc.group(2).rstrip(b"/") != b"/etc/sudoers.d":
            whole = False
        if not line or line[:1] in (b"#", b"@") and not re.match(rb"#\d", line) or re.match(rb"(Defaults|Runas_Alias|Host_Alias|Cmnd_Alias|Cmd_Alias)\b", line):
            continue
        m = re.match(rb"User_Alias\s+(\w+)\s*=\s*(.*)", line)
        if m:
            alias[m.group(1)] = [w.strip() for w in m.group(2).split(b",")]
            continue
        who = re.match(rb"((?:[^\s,=]+\s*,\s*)*[^\s,=]+)\s+\S.*=", line)
        if not who:
            whole = False
            continue
        for w in [w.strip() for w in who.group(1).split(b",")]:
            for name in alias.get(w, [w]):
                if name == b"ALL":
                    whole = False                       # a rule for everybody: nobody can be called without rights
                elif name[:1] == b"%":
                    groups.add(name[1:])
                elif name[:1] in (b"!", b"+") or re.fullmatch(rb"[A-Z][A-Z0-9_]*", name):
                    whole = False
                else:
                    users.add(name)
    return users, groups, whole


def stat_rows(f, table: str, step: str):
    for place, line in f.lines(table, step):
        m = _STAT.fullmatch(line)
        if m:
            yield place, m
        else:
            f.miss(table, place)


def homes(accounts: list, path: bytes) -> list:
    """The accounts whose home directory holds the path; the longest home wins, and accounts can share one."""
    best = max((len(a["home"]) for a in accounts if a["home"].strip(b"/") and path.startswith(a["home"].rstrip(b"/") + b"/")), default=0)
    return [a["name"] for a in accounts if len(a["home"]) == best and best and path.startswith(a["home"].rstrip(b"/") + b"/")] or [b""]


def parse_accounts(f) -> None:
    t, accounts, members, gids = "accounts-keys", [], {}, {}
    f.accounts = accounts
    for place, m in f.members(t, "pre-accounts"):
        for n, line in enumerate(m["data"].split(b"\n"), m["line"] or 1):
            cells, at = line.split(b":"), place.rsplit(":", 1)[0] + ":%d" % n
            if not line or m["path"] not in (b"/etc/passwd", b"/etc/group"):
                continue
            if m["path"] == b"/etc/passwd" and len(cells) == 7 and cells[2].isdigit() and cells[3].isdigit():
                accounts.append({"name": cells[0], "uid": cells[2], "gid": cells[3], "home": cells[5], "shell": cells[6], "at": at})
            elif m["path"] == b"/etc/group" and len(cells) == 4 and cells[2].isdigit():
                gids[cells[2]] = cells[0]
                members.setdefault(cells[0], set()).update(x for x in cells[3].split(b",") if x)
            elif line[:1] in (b"+", b"-"):
                f.miss(t, at)                           # an entry that pulls accounts from a directory service
            else:
                f.miss(t, at)
    users, groups, whole = _sudoers(f)
    admins = {a: {g for g in set(ADMIN_GROUPS) | groups if a in members.get(g, ())} for a in {x["name"] for x in accounts}}
    for a in accounts:
        if gids.get(a["gid"]) in set(ADMIN_GROUPS) | groups:
            admins[a["name"]].add(gids[a["gid"]])
        why = (["uid 0"] if int(a["uid"]) == 0 else []) + ["group " + text(g) for g in sorted(admins[a["name"]])] \
            + (["sudo rule"] if a["name"] in users or b"#" + a["uid"] in users else [])
        f.add(t, a["at"], kind="account", account=text(a["name"]), uid=a["uid"].decode(), admin="yes" if why else "no" if whole else "unknown",
              admin_by=", ".join(why), login="no" if a["shell"] in _NO_LOGIN else "yes", file=text(a["home"]))
    for place, line in f.lines(t, "q-pw-age"):
        c = line.split(b"\t")
        if len(c) != 9 or c[1] not in (b"set", b"locked", b"empty"):
            f.miss(t, place)
            continue
        day = datetime.date(1970, 1, 1) + datetime.timedelta(days=int(c[3])) if re.fullmatch(rb"[1-9]\d{0,5}", c[3]) else None
        f.add(t, place, kind="password-age", account=text(c[0]), hash_field_class=c[1].decode(), last_change_day=day.isoformat() if day else "")
    for place, m in f.members(t, f.either("p-keys", "q-keys")):
        if m["status"] not in ("collected", "truncated") or not re.search(rb"/authorized_keys2?$", m["path"]):
            continue
        for n, line in enumerate(m["data"].split(b"\n"), m["line"] or 1):
            line, at = line.strip(), place.rsplit(":", 1)[0] + ":%d" % n
            if not line or line[:1] == b"#":
                continue
            k = _KEY.search(line)
            try:
                fp = fingerprint(k.group(2)) if k else None
            except (binascii.Error, ValueError):
                fp = None
            if not fp:
                f.miss(t, at)
                continue
            names, written = key_options(line) if k.start(1) else ([], "")
            for who in homes(accounts, m["path"]):
                f.add(t, at, kind="authorised-key", account=text(who), key_fp=fp, key_type=text(k.group(1)), options=",".join(names),
                      options_text=written, comment=text(k.group(3) or b""), file=text(m["path"]))
    for place, m in stat_rows(f, t, "pre-keys-stat"):
        if int(m.group("type"), 16) & 0xF000 == 0x4000:     # the folders above a file are listed to show who can write there
            continue
        for who in homes(accounts, m.group("path")):
            f.add(t, place, kind="key-file", account=text(who), file=text(m.group("path")), mtime=stamp(m.group("mtime")), ctime=stamp(m.group("ctime")))
    folders = {}
    for place, (listed, _target) in f.records(t, "q-sshdirs"):
        m = f.LISTED.fullmatch(listed)
        if not m:
            f.miss(t, place)
            continue
        folders.setdefault(m.group("path").rsplit(b"/", 1)[0], [place, 0])[1] += 1
    for folder, (place, count) in folders.items():
        for who in homes(accounts, folder + b"/x"):
            f.add(t, place, kind="ssh-dir", account=text(who), file=text(folder), entries=count)


# ------------------------------------------------------------- persistence

# path -> (kind, category); the first that fits. A path of the shipped sets that fits none is kind hook of B-53.
_WHERE = [(re.compile(rx), kind, cat) for rx, kind, cat in (
    (rb"/etc/(?:cron|at)\.(?:allow|deny)", None, None), (rb"/var/spool/(?:at|cron/atjobs)/.+", "at", "B-46"),
    (rb"/etc/(?:crontab|anacrontab|cron\..+|crontabs/.+|periodic/.+)|/var/spool/cron/.+", "cron", "B-46"),
    (rb"/(?:etc|run)/(?:systemd|tmpfiles\.d)/.+|/var/lib/systemd/.+|.*/\.config/systemd/user/.+", "unit", "B-47"),
    (rb"/(?:usr/)?lib/systemd/.+", "unit", "B-47"), (rb"/(?:usr/)?lib/udev/.+", "hook", "B-53"),
    (rb"/etc/(?:inittab|rc\.local|rc\.d/.+|init/.+|init\.d/.+|local\.d/.+|runlevels/.+)|/var/lib/cloud/.+", "init", "B-48"),
    (rb"/etc/ld\.so\..+", "linker", "B-51"), (rb"/etc/(?:modules|modules-load\.d/.+|modprobe\..+|sysconfig/modules/.+|rc\.modules)", "module", "B-52"),
    (rb"/etc/(?:pam\.d/.+|pam\.conf|security/.+)", "pam", "B-44"),
    (rb"/etc/(?:profile|profile\.d/.+|bashrc|bash\..+|environment|bash_completion\.d/.+|z(?:sh|log|prof).*|csh.*|ksh.*)|(?:/root|/home/[^/]+)/\.[a-z_]+", "shell", "B-50"))]
_CRON = re.compile(rb"((?:@[a-z]+)|(?:\S+[ \t]+){4}\S+)[ \t]+(.+)")
_VARIABLE = re.compile(rb"[A-Za-z_][A-Za-z0-9_]*[ \t]*=.*")
_RUNS = re.compile(rb"(?m)^[ \t]*(Exec(?:Start|StartPre|StartPost|Reload|Stop|StopPost|Condition))[ \t]*=[ \t]*(.+?)[ \t]*$")


def place_of(path: bytes) -> tuple:
    return next(((kind, cat) for rx, kind, cat in _WHERE if rx.fullmatch(path)), ("hook", "B-53"))


def _entries(path: bytes, kind: str, data: bytes) -> list:
    """[(line offset, name, account, what it starts)] of one file; a file with no list of its own is one entry."""
    base = path.rsplit(b"/", 1)[-1]
    if kind == "cron" and (path in (b"/etc/crontab", b"/etc/anacrontab") or path.startswith((b"/etc/cron.d/", b"/var/spool/cron/", b"/etc/crontabs/"))):
        out, spool = [], path.startswith((b"/var/spool/", b"/etc/crontabs/"))
        for n, line in enumerate(data.split(b"\n")):
            line = line.strip()
            if not line or line[:1] == b"#":
                continue
            if _VARIABLE.fullmatch(line):
                out.append((n, line.split(b"=")[0].strip(), None, line))        # a job inherits it, a preloaded library included
                continue
            if path == b"/etc/anacrontab":
                c = line.split(None, 3)
                out.append((n, c[2], b"root", c[3]) if len(c) == 4 else (n, None, None, None))
                continue
            m = _CRON.fullmatch(line)
            rest = m.group(2) if m else b""
            if spool:
                out.append((n, base, base, rest) if m else (n, None, None, None))
            else:
                who, runs = (rest.split(None, 1) + [b"", b""])[:2]
                out.append((n, base, who, runs) if m and runs else (n, None, None, None))
        return out
    if kind == "unit":
        user = re.search(rb"(?m)^[ \t]*User[ \t]*=[ \t]*(\S+)", data)
        runs = b" ; ".join(r for _w, r in _RUNS.findall(data))
        dropin = re.search(rb"/([^/]+)\.d/[^/]+\.conf$", path)
        return [(0, dropin.group(1) if dropin else base, user.group(1) if user else None, runs)]
    if kind == "at":
        user = re.search(rb"(?m)^# atrun uid=(\d+)", data)
        return [(0, base, b"uid " + user.group(1) if user else None, data.strip().split(b"\n")[-1])]    # the name is filled in below
    if kind == "linker" and path == b"/etc/ld.so.preload":
        return [(n, w, None, w) for n, line in enumerate(data.split(b"\n")) for w in line.split(b"#")[0].replace(b":", b" ").split()]
    return [(0, base, None, b"")]


def parse_persistence(f) -> None:
    t, meta, hashes, known = "persistence", {}, {}, set()
    for step in ("pre-persist-stat",):
        for place, m in stat_rows(f, t, step):
            meta[m.group("path")] = (place, m)
    for step in ("pre-persist-hash", "q-vendor-hash"):
        for place, line in f.lines(t, step):
            m = re.fullmatch(rb"\\?([0-9a-f]{64}) [ *](/.*)", line) or re.fullmatch(rb"(?:SHA2?-?256\()(/.*)\)= ([0-9a-f]{64})", line)
            if m:
                a, b = m.groups()
                hashes.update({a: b} if a[:1] == b"/" else {b: a})
            elif re.fullmatch(rb"\\?(?:[0-9a-f]{40}|[0-9a-f]{32}) [ *]/.*", line) is None:
                f.miss(t, place)
    states = {}
    for place, line in f.lines(t, "pre-units"):
        c = line.replace(b"\xe2\x97\x8f", b" ").replace(b"*", b" ", 1).split(None, 4)
        if len(c) < 4 or not re.fullmatch(rb"[a-z-]+", c[1]) or not re.fullmatch(rb"[a-z-]+", c[2]):
            f.miss(t, place)
            continue
        word = {b"active": "active", b"reloading": "active", b"activating": "active", b"deactivating": "active", b"failed": "failed"}.get(c[2], "inactive")
        states[c[0]] = (place, "not-loaded" if c[1] in (b"not-found", b"masked") and word != "active" else word)

    names = {b"uid " + a["uid"]: a["name"] for a in getattr(f, "accounts", [])}

    def add(place, path, kind, cat, name, account, runs):
        known.add(name)
        account = names.get(account, account)
        m = meta.get(path, (None, None))[1]
        f.add(t, place, kind=kind, category=cat, name=text(name), file=text(path), account=text(account) if account else "", runs=text(runs),
              active=states.get(name, ("", ""))[1] if kind in ("unit", "timer") else "", mtime=stamp(m.group("mtime")) if m else "",
              ctime=stamp(m.group("ctime")) if m else "", uid=m.group("uid").decode() if m else "",
              mode="%04o" % (int(m.group("type"), 16) & 0o7777) if m else "", sha256=hashes.get(path, b"").decode())

    read = set()
    for step in (f.either("p-persist", "q-persist"), f.either("p-persist-user", "q-persist-user")):
        for place, m in f.members(t, step):
            if m["status"] not in ("collected", "truncated"):
                continue
            kind, cat = place_of(m["path"])
            if not kind:
                continue
            read.add(m["path"])
            for n, name, who, runs in _entries(m["path"], kind, m["data"]):
                at = "%s:%d" % (place.rsplit(":", 1)[0], (m["line"] or 1) + n)
                if name is None:
                    f.miss(t, at)
                    continue
                if b"/.config/systemd/user/" in m["path"]:
                    who = homes(getattr(f, "accounts", []), m["path"])[0]
                add(at, m["path"], "timer" if kind == "unit" and name.endswith(b".timer") else kind, cat, name, who, runs)
    for path, (place, m) in meta.items():               # links and files whose content was not read
        kind, cat = place_of(path)
        if path not in read and kind and int(m.group("type"), 16) & 0xF000 != 0x4000:
            base = path.rsplit(b"/", 1)[-1]
            add(place, path, "timer" if kind == "unit" and base.endswith(b".timer") else kind, cat, base, base if re.match(rb"/var/spool/cron/|/etc/crontabs/", path) else None, b"")
    for place, (listed, target) in f.records(t, "q-vendor"):
        m = f.LISTED.fullmatch(listed)
        if not m:
            f.miss(t, place)
        elif m.group("type") != b"d":
            path = m.group("path")
            kind, cat = place_of(path)
            name = path.rsplit(b"/", 1)[-1]
            known.add(name)
            f.add(t, place, kind="timer" if name.endswith(b".timer") else kind, category=cat, name=text(name), file=text(path), runs="",
                  active=states.get(name, ("", ""))[1], mtime=stamp(m.group("mtime")), ctime=stamp(m.group("ctime")), uid=m.group("uid").decode(),
                  mode="%04o" % int(m.group("mode"), 8), sha256=hashes.get(path, b"").decode())
    for name, (place, word) in states.items():          # what the service manager holds and no file read here defines
        if name not in known and name.endswith((b".service", b".timer", b".socket", b".path")):
            f.add(t, place, kind="timer" if name.endswith(b".timer") else "unit", category="B-47", name=text(name), active=word)


# --------------------------------------------------- packages, clock changes

def parse_packages(f) -> None:
    for place, line in f.lines("packages", "q-rpm"):
        m = re.fullmatch(rb"(\d+|\(none\)) (.+)-([^-]+-[^-]+)\.([^.]+)", line)
        if m:
            f.add("packages", place, name=text(m.group(2)), version=text(m.group(3)), arch=text(m.group(4)), installed=stamp(m.group(1)))
        else:
            f.miss("packages", place)
    for place, m in f.members("packages", "q-dpkg"):
        if m["status"] not in ("collected", "truncated") or not m["path"].startswith(b"/var/lib/dpkg/status"):
            continue
        n = m["line"] or 1
        for block in m["data"].split(b"\n\n"):
            at = "%s:%d" % (place.rsplit(":", 1)[0], n)
            n += block.count(b"\n") + 2
            got = dict(re.findall(rb"(?m)^(Package|Status|Version|Architecture): (.*)$", block))
            if not block.strip():
                continue
            if not {b"Package", b"Status"} <= set(got):
                f.miss("packages", at)
            elif got[b"Status"].endswith(b" installed") and b"Version" in got:
                f.add("packages", at, name=text(got[b"Package"]), version=text(got[b"Version"]), arch=text(got.get(b"Architecture", b"")), installed="")


def parse_clock_changes(f) -> None:
    """Changes that the login records show. No row says nothing about changes: the time service's own log is read by a person."""
    for step in ("pre-who",):
        f.source("clock-changes", step)
    for r in f.rows["sessions"]:
        if r["kind"] == "clock-change" and r["start"]:
            f.add("clock-changes", r["src"], when=r["start"], source="login-records")


PARSERS = (parse_listeners, parse_accounts, parse_persistence, parse_packages, parse_clock_changes)
G = "general"
TABLES = {
    "listeners": (("proto", "word", "-"), ("address", "address", G), ("port", "port", G), ("uid", "number", G), ("inode", "number", G),
                  ("owner", "word", "-"), ("pid", "number", G), ("program", "name", G), ("path", "path", G), ("account", "account", G)),
    "accounts-keys": (("kind", "word", "-"), ("account", "account", G), ("uid", "number", G), ("admin", "word", "-"), ("admin_by", "text", G),
                      ("login", "word", "-"), ("hash_field_class", "word", "-"), ("last_change_day", "day", G), ("key_fp", "hash", G),
                      ("key_type", "text", G), ("options", "text", G), ("options_text", "text", "config"), ("comment", "text", G),
                      ("file", "path", G), ("mtime", "time", G), ("ctime", "time", G), ("entries", "number", G)),
    "persistence": (("kind", "word", "-"), ("category", "word", "-"), ("name", "name", G), ("file", "path", G), ("account", "account", G),
                    ("runs", "text", "config"), ("active", "word", "-"), ("mtime", "time", G), ("ctime", "time", G), ("uid", "number", G),
                    ("mode", "text", G), ("sha256", "hash", G)),
    "packages": (("name", "name", G), ("version", "text", G), ("arch", "text", G), ("installed", "time", G)),
    "clock-changes": (("when", "time", G), ("source", "word", "-")),
}
