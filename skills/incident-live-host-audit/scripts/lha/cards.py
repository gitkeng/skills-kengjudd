"""The papers of one package: consent sheet with its cost preview, step card, declaration sheet.

Each is rendered from the values package.py computed for the package (p) and
from two shipped sources. A sentence comes from the message catalogue. A
command line comes from commands() below, and a line that the runner prints
from catalogues/screen.tsv, the table that is held against the runner's own
text. No caller can add text.
"""
from __future__ import annotations

import datetime
import os
import unicodedata

from . import core, kit

# Printed rows on one side of the card, and columns in a row: A4 upright, fixed-width type of 6.5 points on 7.5 points (JUDGEMENT).
ROWS, COLUMNS = 104, 122
NAME = 60                        # longest name of a person or a channel on the card
VALUE = 120                      # characters of one listed value; a longer one ends in the start of its hash

ENV = "/usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C TZ=UTC0 HOME=/ /bin/bash"
FOUR = ("kit", "spec", "ticket", "SHA256SUMS")
TOOL_WORD = "OK"                 # what the hash tool prints behind the name of a file that fits
WORKDIR_WORDS = ("WORKDIR-PRESENT", "WORKDIR-ABSENT")
FLOOR_KIB = {"probe": 204800}    # the fixed part of the free-space floor; the percentage needs a size no visit has reported
FLOOR_LATER_KIB = 2097152
PROCESS_READERS = ("s0-proc", "s0-sock", "ps-short", "ps-args", "ps-links", "netstat", "ss", "sock-listen", "p-env")
EXPIRES = 11                     # rows of the shipped list "expires and is not taken"


# ------------------------------------------------------- the runner's lines

def screen() -> dict:
    """key -> row of screen.tsv; "-" stands for an empty cell."""
    rows = core.read_tsv(os.path.join(core.ASSETS, "catalogues", "screen.tsv"))
    return {r["key"]: {k: "" if v == "-" else v for k, v in r.items()} for r in rows}


# ----------------------------------------------------------------- layout

def columns(text: str) -> int:
    """Columns a text takes: a Thai vowel or tone mark above or below a letter takes none."""
    return sum(1 for c in text if unicodedata.category(c) not in ("Mn", "Me"))


def fold(text: str, indent: str = "", width: int = COLUMNS) -> list:
    """The text on lines of at most width columns, broken at blanks; the lines after the first are indented."""
    lead = len(text) - len(text.lstrip(" "))
    lines, line = [], text[:lead]
    for word in text[lead:].split(" "):
        if line.strip() and columns(line) + 1 + columns(word) > width:
            lines.append(line)
            line = indent + word
        else:
            line = "%s %s" % (line, word) if line.strip() else line + word
    return lines + [line]


def printed_rows(lines: list, width: int = COLUMNS) -> int:
    """Rows on paper: a command or a hash is never broken in the file, the printer wraps it."""
    return sum(max(1, -(-columns(ln) // width)) for ln in lines)


def groups(digest: str) -> str:
    return " ".join(digest[i:i + 8] for i in range(0, len(digest), 8))


def day(time: str) -> str:
    return time[:10]


def clock(time: str) -> dict:
    """A time for a person: UTC, and the same in Thai time."""
    t = core.parse_time(time)
    return {"utc": t.strftime("%Y-%m-%d %H:%M"), "thai": (t + datetime.timedelta(hours=7)).strftime("%Y-%m-%d %H:%M")}


def mib(kib: int) -> str:
    return "{:,}".format(-(-kib // 1024))


def number(n) -> str:
    return "{:,}".format(n)


def quoted(value) -> str:
    """One listed value: escaped, in quotation marks, cut, and then told apart by the start of its hash."""
    raw = str(value)
    text = core.escape(raw)
    if len(text) > VALUE:
        return '"%s" <cut> %s' % (text[:VALUE], core.sha256_bytes(raw.encode("utf-8", "surrogateescape"))[:8])
    return '"%s"' % text


# --------------------------------------------------------------- commands

def commands(p: dict) -> dict:
    """Every command line of the card, in full and with absolute paths. A list where several belong together."""
    f, a, issued = p["folders"], p["access"], p["issued"]
    sudo, login = a["privilege"] == "sudo", "%s@%s" % (a["account"], p["names"]["connect"])
    root = "/usr/bin/sudo " if sudo else ""
    runner = "%s%s %s/kit/%s" % (root, ENV, f["package"], kit.RUNNER_FILE)
    into, back, name = a["home"] + "/lha-in", a["home"] + "/lha-out", issued["bundle"]
    spare = "/var/tmp/lha-in-" + name[1:9]
    archive, summary = "%s/%s.tar.gz" % (f["out"], name), "%s/%s.summary" % (f["out"], name)
    streamed = p["options"]["retrieve"] == "stream"
    later = p["options"]["pack_later"] or streamed
    listed = "MANIFEST0.sha256" if streamed else "MANIFEST.sha256"

    def copy_in(source):
        lines = [root + "/bin/mkdir -m 700 " + f["work"], root + "/bin/mkdir -m 700 " + f["package"],
                 "%s/bin/cp -R %s %s/" % (root, " ".join("%s/%s" % (source, x) for x in FOUR), f["package"]), "/bin/rm -r " + source]
        return lines

    def inside(folder):
        return "%s/bin/sh -c 'cd %s && LC_ALL=C /usr/bin/sha256sum -c SHA256SUMS'" % (root, folder)

    lists = f["package"] + "/SHA256SUMS"
    return {
        "own-check": ["sha256sum SHA256SUMS", "LC_ALL=C sha256sum -c SHA256SUMS", "( cd kit && LC_ALL=C sha256sum -c SHA256SUMS )"],
        "own-mac": "shasum -a 256", "own-windows": "Get-ChildItem -Recurse -File | Get-FileHash -Algorithm SHA256",
        "history": "unset HISTFILE", "su": ["/bin/su", "unset HISTFILE"], "exit": "exit",
        "staging": "umask 077; mkdir -m 700 " + into,
        "copy": "scp -r %s %s:%s/" % (" ".join(FOUR), login, into),
        "workdir-word": "%s/bin/sh -c '[ -d %s ] && echo %s || echo %s'" % ((root, f["work"]) + WORKDIR_WORDS),
        "copy-in": copy_in(into),
        "host-check": ["%s/usr/bin/sha256sum %s" % (root, lists), inside(f["package"]), inside(f["package"] + "/kit")],
        "host-openssl": "%s/usr/bin/openssl dgst -sha256 %s" % (root, lists),
        "host-sha1": "%s/usr/bin/sha1sum %s" % (root, lists), "host-md5": "%s/usr/bin/md5sum %s" % (root, lists),
        "start": "%s --out %s%s" % (runner, f["out"], " --no-pack" if later else ""),
        "pack": "%s pack %s" % (runner, f["out"]), "pack-withhold": "%s pack %s --withhold" % (runner, f["out"]),
        "out-folder": "umask 077; mkdir -m 700 " + back if sudo else "/usr/bin/install -d -m 700 -o %s %s" % (a["account"], back),
        "space": "%s/usr/bin/du -k %s; LC_ALL=C /bin/df -P -k %s" % (root, archive, back),
        "install": "%s/usr/bin/install -m 600 -o %s %s %s %s/" % (root, a["account"], archive, summary, back),
        "pull": "scp -r %s:%s ." % (login, back),
        "pull-admin": "scp root@%s:%s root@%s:%s ." % (p["names"]["connect"], archive, p["names"]["connect"], summary),
        "pull-stream": ["ssh %s '/usr/bin/sudo -n /bin/tar -cf - -C %s %s' > %s.tar" % (login, f["out"], name, name),
                        "ssh %s '/usr/bin/sudo -n /bin/cat %s' > %s.summary" % (login, summary, name)],
        "own-manifest": "tar -xzOf lha-out/%s.tar.gz %s/%s | sha256sum" % (name, name, listed),
        "own-manifest-admin": "tar -xzOf %s.tar.gz %s/%s | sha256sum" % (name, name, listed),
        "own-manifest-stream": "tar -xOf %s.tar %s/%s | sha256sum" % (name, name, listed),
        "summary": "%s/bin/cat %s" % (root, summary),
        "remove-out": "%s/bin/rm -r %s" % (root, f["out"]), "remove-package": "%s/bin/rm -r %s" % (root, f["package"]),
        "remove-copy": "/bin/rm -r " + back,
        "spare-staging": "umask 077; mkdir -m 700 " + spare, "spare-copy": "scp -r %s %s:%s/" % (" ".join(FOUR), login, spare),
        "spare-copy-in": copy_in(spare), "archive": archive, "summary-file": summary, "tree": "%s/%s" % (f["out"], name),
        "into": into, "back": back,
    }


# ------------------------------------------------------------ the run time

EPILOGUE_MORE = ("i-space",)                                 # one look at the free space
MANIFEST_MORE = ("fs-hash",)                                 # the hash of the first list
PACK_MORE = ("fs-hash", "fs-hash")                           # the tree again, then the hash of the last list
WITHHELD_MORE = ("fs-stat", "i-mkdir", "i-mv", "fs-hash")    # the withheld outputs out of the tree, and their list


def run_time(package_kit, order: list, wall: int, grace: int, grace_long: int, withhold: bool = False) -> dict:
    """Seconds, at most: the wall clock with the grace of the step it ends, then the deadline and the grace of every
    start after it. The runner makes the same sum for its END BY line."""
    def more(templates):
        return sum(int(package_kit.templates[t].value("deadline", {})) for t in templates)

    tail = [s for s in order if s.id.startswith(("epi-", "e-")) or s.id in ("run-manifest0", "run-pack")]
    after = {s.id: package_kit.deadline(s) or 0 for s in tail}
    pack_more = PACK_MORE + (WITHHELD_MORE if withhold else ())
    graces = grace_long + grace * (len(tail) + len(EPILOGUE_MORE + MANIFEST_MORE + pack_more))
    epilogue = sum(v for k, v in after.items() if not k.startswith("run-")) + more(EPILOGUE_MORE)
    manifest = after.get("run-manifest0", 0) + more(MANIFEST_MORE)
    packing = after.get("run-pack", 0) + more(pack_more)
    total = wall + epilogue + manifest + packing + graces
    return {"wall": wall, "epilogue": epilogue, "manifest": manifest, "pack": packing, "graces": graces, "total": total,
            "minutes": -(-total // 60)}


# ------------------------------------------------------------ cost preview

def names(items) -> str:
    return ", ".join(items)


def _load_lines(say, p: dict) -> list:
    keys, default = p["load"]["keys"], p["load"]["defaults"]

    def shown(key):
        return "%s=%d" % (key, keys[key]) + ("" if keys[key] == default[key] else " (%s)" % say("pk.default", value=default[key]))

    pct, mem, wait = keys["max-load-pct"], keys["min-mem-avail-pct"], keys["max-load-wait"]
    out = [names(shown(k) for k in ("max-load-pct", "min-mem-avail-pct", "max-load-wait"))]
    out.append(say("pk.gate.probe" if p["kind"] == "probe" else "pk.gate.later", steps=names(p["held"])))
    out.append(say("pk.gate.when", pct=pct, mem=mem) if mem else say("pk.gate.when-load", pct=pct))
    out.append(say("pk.gate.waits", one=-(-wait // 4), all=wait) if wait else say("pk.gate.never-waits"))
    out.append(say("pk.gate.again") if p["kind"] in ("full", "gap") else say("pk.gate.not-again"))
    if pct > 400:
        out.append(say("pk.gate.high"))
    if not mem:
        out.append(say("pk.gate.memory-off"))
    if keys["stop-load-pct"] or keys["stop-mem-avail-pct"]:
        out.append(say("pk.floor.set", load=keys["stop-load-pct"], mem=keys["stop-mem-avail-pct"]))
    else:
        out.append(say("pk.floor.none"))
    return out


def _heavy_lines(say, p: dict) -> list:
    out = [say("pk.heavy.step", step=h["step"], reads=h["reads"], seconds=h["deadline"], mib=mib(h["cap_kib"]), who=h["opt_in_by"]) for h in p["heavy"]]
    out = out or [say("pk.heavy.none")]
    for h in p["left_out"]:
        out.append(say("pk.heavy.left-out", step=h["step"], serves=h["serves"]))
    if p["by_host"]:
        out.append(say("pk.heavy.by-host", steps=names(p["by_host"])))
    if p["kind"] == "full":
        out.append(say("pk.heavy.full"))
    if p["kind"] == "probe":
        out.append(say("pk.heavy.logs-" + p["probe_logs"]["answer"], kib=p["ticket"]["max-log-kib"],
                       **({"who": p["probe_logs"]["by"]} if p["probe_logs"]["answer"] == "yes" else {})))
    return out


def cost(say, p: dict) -> list:
    """[(name of the row, its lines)]: what the package costs, for the consent sheet and the declaration sheet alike."""
    c, t, k, r, win = p["counts"], p["time"], p["ticket"], p["records"], core.OS == "windows"
    folder = k["max-out-kib"] + k["max-preserve-kib"]
    fixed = say("pk.set." + p["kind"])
    measured = p["measured"]
    rows = [
        ("steps", [say("pk.steps", total=r["total"], start=r["start"], prelude=r["prelude"], spec=r["spec"], preserve=r["preserve"], end=r["end"], set=fixed)]),
        ("time", [say("pk.time.measured", seconds=measured["seconds"]) if measured else say("pk.time.not-measured"),
                  say("pk.time.most", wall=t["wall"], epilogue=t["epilogue"], manifest=t["manifest"], pack=t["pack"], graces=t["graces"],
                      total=number(t["total"]), minutes=t["minutes"])]),
        ("starts", [say("pk.starts.sum", total=c["expected"], fixed=c["fixed"], steps=c["steps"], stat=c["stat"], space=c["space"]),
                    say("pk.starts.budget", budget=k["max-starts"], ceiling=number(p["ceilings"]["max-starts"])),
                    ] + ([] if win else [say("pk.starts.pack", n=c["pack_allowance"]),
                    say("pk.timers", fifo=5, sleep=k["max-timer-starts"], ceiling=number(p["ceilings"]["max-timer-starts"]))])),
    ]
    if k["max-preserve-starts"]:
        rows.append(("preserve", [say("pk.preserve", starts=k["max-preserve-starts"], parts=p["log_parts"], mib=mib(k["max-preserve-kib"]), seconds=t["wall"] // 2),
                                  say("pk.preserve.order")]))
    rows += [
        ("reads", [say("pk.reads", mib=mib(k["max-read-kib"])), say("pk.reads.cache", mib=mib(k["max-read-kib"])),
                   *([] if win else [say("pk.reads.sockets", steps=names(p["never_held"]))])]),
        ("writes", [say("pk.writes", mib=mib(folder), twice=mib(2 * folder), files=p["files"])]
         + ([say("pk.writes.copy")] if p["options"]["retrieve"] == "operator" else [])
         + ([say("pk.writes.once")] if p["options"]["retrieve"] == "stream" else [])),
        ("busy", _load_lines(say, p) + [say("pk.priority")]),
        ("heavy", _heavy_lines(say, p)),
        ("rights", [say("pk.rights." + p["access"]["privilege"], account=p["access"]["account"])]),
        ("no-deadline", [say("pk.no-deadline", steps=names(p["no_deadline"])) if p["no_deadline"] else say("pk.none")]),
        ("restricted", [say("pk.restricted", steps=names(p["restricted"]) or say("pk.none")), say("pk.consent-only", steps=names(p["consent_only"]) or say("pk.none"))]),
        ("withheld", [say("pk.withheld", steps=names(p["options"]["withhold"]) or say("pk.none"))]),
        ("services", [say("pk.services", names=names(say("pk.service." + s) for s in p["services"]) or say("pk.none"))]),
        ("channels", [say("pk.channel." + way, channel=p["channels"][way]["name"], encrypts=say("pk.encrypts." + p["channels"][way]["encrypts"]))
                      for way in ("in", "back")] + [say("pk.retrieve." + p["options"]["retrieve"])]),
        ("next-visit", [say("pk.gap", days=k["gap-days"]) + (" " + say("pk.gap.default") if p["gap_default"] else "")]),
    ]
    return rows


# ---------------------------------------------------------- consent sheet

def _c1(say, p, v):
    out = [say("pk.c1", owner=v["owner"], host=p["host"], case=p["case"]),
           say("pk.c1.form", form=say("pk.c1.form." + v["form"]), reference=v["reference"], end=v["end"])]
    if v["scope"]:
        out.append(say("pk.c1.scope", scope=v["scope"]))
    if v["word"] == "relayed":
        out.append(say("pk.c1.relayed" if v["reference"] != "none" else "pk.c1.no-record", who=v["by"]))
    return out


def _c2(say, p, v):
    out = [say("pk.c2.told", reference=v["reference"], contact=v["contact"])] if v["told"] == "yes" else [say("pk.c2.not-told", why=v["why"])]
    if v["exec_audit"] == "yes":
        out.append(say("pk.c2.records", n=p["ticket"]["max-starts"] + p["ticket"]["max-preserve-starts"] + p["ticket"]["max-timer-starts"]))
    else:
        out.append(say("pk.c2.no-records" if v["exec_audit"] == "no" else "pk.c2.records-unknown"))
    if v["audit_halt"] != "no":
        out.append(say("pk.c2.halts" if v["audit_halt"] == "yes" else "pk.c2.halts-unknown"))
    return out


def _c3(say, p, v):
    out = [say("pk.c3." + v["kind"], account=v["account"]), say("pk.c3.path-" + v["privilege"])]
    if v["home_assumed"]:
        out.append(say("pk.c3.home", home=v["home"]))
    if v["exception"]:
        out.append(say("pk.c3.exception", text=v["exception"]))
    return out


def _c4(say, p, v):
    out = [say("pk.c4", wanted=say("pk.snapshot." + v["wanted"]), have=say("pk.snapshot." + v["have"]))]
    if v["have"] not in ("none", "unknown"):
        out.append(say("pk.c4." + v["state"]))
    if "memory" not in v["have"] or v["have"] == "memory-quiesced":
        out.append(say("pk.c4.no-memory"))
    if v["items"]:
        out.append(say("pk.c4.items", items=names(v["items"])))
    out += [say("pk.c4.later"), say("pk.c4.expires")] + ["- " + say("decl.expires.%d" % n) for n in range(1, EXPIRES + 1)]
    return out + [say("pk.c4.not-known-good")]


def _c5(say, p, v):
    out, place, k = [say("pk.c5", path=p["folders"]["out"])], p["place"], p["ticket"]
    if not place:
        out += [say("pk.c5.not-read"), say("pk.c5.may-refuse")]
    else:
        out.append(say("pk.c5.place", mount=place["mount"], type=place["type"], free=number(place["free_mib"]),
                       inodes=number(place["free_inodes"]), holds=names(say("pk.holds." + h) for h in place["holds"]) or say("pk.none"), at=day(place["at"])))
        if place["audit"]:
            out.append(say("pk.c5.audit", actions=place["audit"]["actions"], left=place["audit"]["space_left"], admin=place["audit"]["admin_space_left"]))
        out.append(say("pk.c5.need", floor=number(place["floor_mib"]), need=number(place["need_mib"]), free=number(place["free_mib"])))
    out.append(say("pk.c5.writes", mib=mib(2 * (k["max-out-kib"] + k["max-preserve-kib"])), files=p["files"], so_far=number(p["written"]["mib"]), most="3,072"))
    out.append(say("pk.c5.image"))
    if p["database"] != "no":
        out.append(say("pk.c5.database-" + p["database"]))
    out.append(say("pk.c5.stream-chosen" if p["options"]["retrieve"] == "stream" else "pk.c5.stream-offered"))
    return out


def _c6(say, p, v):
    return [say("pk.c6", package=v["package"])]


def _c7(say, p, v):
    out = [say("pk.c7.kit", version=p["kit"]["version"], hash=p["kit"]["sha256"], release=v["release"] or say("pk.c7.release-unknown", stated=v["stated"]))]
    if p.get("fix"):
        x = p["fix"]
        out = [say("fx.c7", chain=x["chain"], hash=p["kit"]["sha256"], counts=x["counts"])] + ([say("fx.c7.programs", names=", ".join(x["programs"]))] if x["programs"] else []) \
            + ([say("fx.c7.notrun", rows=", ".join(x["not_run"]))] if x["not_run"] else []) \
            + [say("fx.c7.later", n=x["n"], day=x["confirmed"][:10]) if x["confirmed"] else say("fx.c7.first", file=x["file"])]
    if p["kind"] == "probe":
        return out + [say("pk.c7.probe")] + _tried(say, p)
    q = v["probe"]
    out += [say("pk.c7.relies", bundle=q["bundle"], package=q["package"]), "  " + say("pk.c7.manifest", hash=q["manifest"]),
            "  " + say("pk.c7.same", hash=p["kit"]["sha256"], release=q["release"]),
            "  steps collected %d of %d; skipped (load) %d; skipped (budget) %d" % (q["collected"], q["counted"], q["skipped_load"], q["skipped_budget"])]
    out += ["  " + say("pk.c7.state", step=s["step"], status=s["status"]) for s in q["accepted"]]
    return out + _tried(say, p)


def _tried(say, p):
    return [say("pk.c7.tried", audit=t["audit"], group=t["group"], manifest=t["manifest"], day=t["day"]) for t in p["tried"]]


def _c8(say, p, v):
    return [say("pk.c8", n=len(p["c8"]))] + ([say("pk.c8.delcopy")] if v["delcopy"] else [])


def _c10(say, p, v):
    return [say("pk.c10")] + [say("pk.c10.step", step=c["step"], cls=say("pk.class." + c["class"])) for c in p["c10"]]


def _c12(say, p, v):
    return [say("pk.c12." + v["mode"], service=v["service"], machine=v["machine"]), say("pk.c12.agreed", who=v["agreed_by"]),
            say("pk.c12.transcripts", days=v["transcripts"])]


def _c16(say, p, v):
    return [say("pk.c16." + way, channel=p["channels"][way]["name"]) for way in v["ways"]]


CONSENTS = {"C1": _c1, "C2": _c2, "C3": _c3, "C4": _c4, "C5": _c5, "C6": _c6, "C7": _c7, "C8": _c8, "C10": _c10, "C12": _c12, "C16": _c16}


def c8_section(say, p: dict) -> list:
    """What the package shows someone watching the host: every literal value, with where it came from."""
    out = [say("pk.shows.title")]
    if not p["c8"]:
        return out + ["  " + say("pk.shows.nothing")]
    for v in p["c8"]:
        where = say("pk.shows.ticket") if v["where"] == "ticket" else v["where"]
        out.append("  %s  %s  %s %s: %s" % (quoted(v["value"]), v["provenance"], where, core.escape(v["name"]), say("pk.class-of." + v["provenance"])))
    return out + ["  " + say("pk.shows.no-other")]


def sheet(say, p: dict) -> tuple:
    """(lines, line ids) of the consent sheet, with the cost preview on it."""
    out = [say("pk.title", package=p["package"], host=p["host"], stage=p["stage"], kind=p["kind"]),
           say("fx.kit", n=p["fix"]["n"], version=p["kit"]["version"], hash=p["kit"]["sha256"]) if p.get("fix") else
           say("pk.kit", version=p["kit"]["version"], hash=p["kit"]["sha256"], state=say("pk.kit.draft" if p["kit"]["draft"] else "pk.kit.tested")),
           say("pk.hours", hours=p["hours"], folder=p["folders"]["package"], hostname=p["names"]["hostname"])]
    out += [say("pk.stop-continued", stop=s["id"], at=s["at"]) for s in p["stops"]]
    out += ["", say("pk.cost.title")]
    for name, lines in cost(say, p):
        out += ["%s: %s" % (say("pk.row." + name), lines[0])] + ["    " + ln for ln in lines[1:]]
    out += ["", say("pk.effects.title")] + ["  " + ln for ln in effects(say, p)] + ["  " + say("pk.traces")]
    out += [""] + c8_section(say, p)
    for scope in ("audit", "package"):
        out += ["", say("pk.consents." + scope)]
        for c in p["consents"]:
            if c["scope"] != scope:
                continue
            lines = CONSENTS[c["id"]](say, p, c["values"])
            given = " " + say("pk.given", at=day(c["given"])) if c["given"] else ""
            out += ["%-4s %s%s" % (c["id"], lines[0], given)] + ["     " + ln for ln in lines[1:]]
    out += ["", say("pk.block")]
    return out, tuple(c["id"] for c in p["consents"])


def effects(say, p: dict) -> list:
    return ["%s: %s %s" % (e["class"], say("effect." + e["class"], templates=names(e["templates"])), say("effect.measured" if e["measured"] else "effect.not-measured"))
            for e in p["effects"]]


# -------------------------------------------------------------- step card

STEPS = ("own", "staging", "copy-in", "verify", "mux", "start", "gates", "clock", "end", "retrieve", "report", "close")


def step_numbers(p: dict) -> dict:
    order = list(STEPS)
    if p["access"]["kind"] == "created-for-this-audit":
        order.insert(0, "accounts")
    if p["access"]["privilege"] == "su":
        order.insert(order.index("copy-in"), "su")
    if p["options"]["pack_later"]:
        order.insert(order.index("retrieve"), "pack")
    return {name: n for n, name in enumerate(order, 1)}


def _step(say, n: int, do, see, send, go) -> list:
    """One numbered step. do: a sentence, then sentences and ("$", command) in the order they are done."""
    out = fold("%2d %s" % (n, do[0]), "   ")
    for item in do[1:]:
        out += ["     " + item[1]] if isinstance(item, tuple) else fold("   " + item, "   ")
    first, second = "   %s: %s" % (say("card.see"), see), "%s: %s · %s: %s" % (say("card.send"), send, say("card.next"), go)
    whole = "%s · %s" % (first, second)
    return out + ([whole] if columns(whole) <= COLUMNS else fold(first, "   ") + fold("   " + second, "   "))


def _typed(lines) -> list:
    return [("$", ln) for ln in ([lines] if isinstance(lines, str) else lines)]


def _retrieve(say, p, c, n) -> list:
    way = p["options"]["retrieve"]
    channel, floor = p["channels"]["back"]["name"], FLOOR_KIB.get(p["kind"], FLOOR_LATER_KIB)
    see = say("card.retrieve.see", step=n["end"], line="MANIFEST0" if way == "stream" else "MANIFEST")
    send, go = say("card.retrieve.send", channel=channel), say("card.retrieve.go")
    if way == "stay":
        return _step(say, n["retrieve"], [say("card.stay.do")] + _typed(c["summary"]), say("card.stay.see"), say("card.stay.send"), say("card.stay.go"))
    if way == "stream":
        do = [say("card.stream.do")] + _typed(c["pull-stream"]) + [say("card.stream.password")] + _typed(c["own-manifest-stream"])
        return _step(say, n["retrieve"], do, see, send, go)
    if way == "admin":
        do = [say("card.admin.do")] + _typed([c["pull-admin"], c["own-manifest-admin"]])
        return _step(say, n["retrieve"], do, see, send, go)
    do = [say("card.operator.do")] + _typed([c["out-folder"], c["space"]]) + [say("card.operator.space", kib=number(floor), plain=floor)] + _typed(c["install"])
    if channel == "ssh-copy":
        do += [say("card.operator.own")] + _typed([c["pull"], c["own-manifest"]])
    else:
        do += [say("card.operator.other", folder=c["back"], channel=channel)] + _typed(c["own-manifest"])
    return _step(say, n["retrieve"], do, see, send, go)


def _close_on_back(p: dict) -> bool:
    """The two longer forms fill the front, so their last step opens the back."""
    return p["options"]["pack_later"] or p["access"]["privilege"] == "su"


def _close(say, p: dict, c: dict, n: int) -> list:
    do = [say("card.close.do"), say("card.close.out", out=p["folders"]["out"])] + _typed(c["remove-out"]) + [say("card.close.kit")] + _typed(c["remove-package"])
    if p["options"]["retrieve"] == "operator":
        do += _typed(c["remove-copy"])
    do += [say("card.close.account", account=p["access"]["account"])] + ([say("card.close.exit")] + _typed(c["exit"]) if p["access"]["privilege"] == "su" else [])
    return _step(say, n, do, say("card.nothing"), say("card.close.send"), say("card.close.go"))


def card_front(say, p: dict) -> list:
    c, n, i, a = commands(p), step_numbers(p), p["issued"], p["access"]
    none, nothing, until = say("card.none"), say("card.nothing"), clock(i["not_after"])
    out = [say("card.front.title")]

    def put(text, indent="  "):
        out.extend(fold(text, indent))

    put(say("card.id", kit="modified kit: DRAFT (field fix %d), made from release %s" % (p["fix"]["n"], p["kit"]["version"]) if p.get("fix")
             else say("card.kit", version=p["kit"]["version"]) + (" (DRAFT)" if p["kit"]["draft"] else ""), host=p["host"], stage=p["stage"],
            kind=p["kind"], package=p["package"]))
    put(say("card.until", **until))
    put(say("card.route"))
    put(say("card.approver", owner=short(p["people"]["owner"]), consents=" ".join(i["given"]), first=day(min(i["given"].values())), now=day(i["taken_at"])))
    put("  " + say("card.approver.unknown", analyst=short(p["people"]["analyst"]), channel=short(p["people"]["channel"])))
    put(say("card.access." + a["privilege"], account=a["account"], kind=say("card.account." + a["kind"])))
    put("  " + say("card.access.rules"))
    put(say("card.channels", way_in=p["channels"]["in"]["name"], enc_in=say("pk.encrypts." + p["channels"]["in"]["encrypts"]),
            way_back=p["channels"]["back"]["name"], enc_back=say("pk.encrypts." + p["channels"]["back"]["encrypts"])))
    if "C16" in [x["id"] for x in p["consents"]]:
        put("  " + say("card.channels.c16", at=day(i["taken_at"])))
    put(say("card.place", work=p["folders"]["work"], folder=p["folders"]["package"]))
    put(say("card.history") + "  " + c["history"])
    put("  " + say("card.history.message"))
    put(say("card.root"))
    out += ["  " + groups(i["root"]["sha256"]), "  %s  SHA256SUMS" % i["root"]["sha256"]]
    out.append(say("card.steps"))

    if "accounts" in n:
        out.extend(_step(say, n["accounts"], [say("card.accounts.do")], say("card.accounts.see"), none, say("card.accounts.go")))
    out.extend(_step(say, n["own"], [say("card.own.do")] + _typed(c["own-check"]),
                     say("card.own.see", first=i["lists"]["package"], second=i["lists"]["kit"], word=TOOL_WORD), none, say("card.own.go")))

    ssh = p["channels"]["in"]["name"] == "ssh-copy"
    do = [say("card.staging.do", account=a["account"])] + _typed(c["staging"])
    do += [say("card.staging.own")] + _typed(c["copy"]) if ssh else [say("card.staging.other", channel=p["channels"]["in"]["name"], folder=c["into"])]
    out.extend(_step(say, n["staging"], do, say("card.no-error"), none, say("card.staging.go")))

    if "su" in n:
        out.extend(_step(say, n["su"], [say("card.su.do")] + _typed(c["su"]) + [say("card.su.price")], say("card.su.see"), say("card.su.send"), say("card.su.go")))
    do, send, make = [say("card.copy-in.do")], none, c["copy-in"]
    if p["folders"]["later"]:
        do = [say("card.copy-in.word")] + _typed(c["workdir-word"]) + [say("card.copy-in.absent", absent=WORKDIR_WORDS[1])] + _typed(make[0]) + [say("card.copy-in.both")]
        send, make = " / ".join(WORKDIR_WORDS), make[1:]
    out.extend(_step(say, n["copy-in"], do + _typed(make), nothing, send, say("card.copy-in.go")))
    out.extend(_step(say, n["verify"], [say("card.verify.do")] + _typed(c["host-check"]),
                     say("card.verify.see", step=n["own"], first=i["lists"]["package"], second=i["lists"]["kit"], word=TOOL_WORD), none, say("card.verify.go")))
    out.extend(_step(say, n["mux"], [say("card.mux.do")], none, none, say("card.mux.go")))
    do = [say("card.start.do"), say("card.start.alarm"), say("card.start.clock")] + ([say("card.start.floor")] if p["floor"] else [])
    out.extend(_step(say, n["start"], do + _typed(c["start"]), say("card.start.see"), none, say("card.start.go")))
    out.extend(_step(say, n["gates"], [say("card.gates.do"), say("card.gates.load")], say("card.gates.see"), say("card.gates.send"), say("card.gates.go")))
    out.extend(_step(say, n["clock"], [say("card.clock.do")], say("card.clock.see"), say("card.clock.send"), say("card.clock.go")))
    streamed = p["options"]["retrieve"] == "stream"
    later = p["options"]["pack_later"]
    word = "MANIFEST0" if streamed or later else "MANIFEST"
    out.extend(_step(say, n["end"], [say("card.end.do." + ("whole" if streamed else "later" if later else "packs"))], say("card.end.see", line=word),
                     say("card.end.send", line=word), say("card.end.go")))
    if later:
        out.extend(_step(say, n["pack"], [say("card.pack.do")] + _typed(c["pack"]) + [say("card.pack.more")] + _typed(c["pack-withhold"]),
                         say("card.pack.see"), say("card.pack.send"), say("card.end.go")))
    else:
        out.extend(fold("   " + say("card.pack.only", withheld=names(p["options"]["withhold"]) or say("pk.none")), "   ") + ["     " + c["pack"]])
    out.extend(_retrieve(say, p, c, n))
    out.extend(_step(say, n["report"], [say("card.report.do", channel=short(p["people"]["channel"])),
                                        say("card.report.what", tag=i["tag"], end=n["pack"] if later else n["end"], clock=n["clock"])],
                     none, say("card.report.send"), say("card.report.go")))
    if not _close_on_back(p):
        out.extend(_close(say, p, c, n["close"]))
    folder = p["ticket"]["max-out-kib"] + p["ticket"]["max-preserve-kib"]
    put(say("card.time", minutes=p["time"]["minutes"], wall=p["time"]["wall"] // 60))
    put(say("card.size." + p["options"]["retrieve"], mib=mib(folder)))
    return out


def short(name: str) -> str:
    return name if len(name) <= NAME else name[:NAME - 1] + "…"


def _gate_rows(say, p: dict) -> list:
    """(start of the line, what must stand in it, what to report, a note) for every gate line of the table."""
    declared, probe, out = p["declared"], p["kind"] == "probe", []
    for key, r in screen().items():
        if r["kind"] != "gate" or r["start"] == "GATE load":            # the load line is a line to report; the front has it
            continue
        must, report, note = r["must"], r["report"], say("card.gate." + key, **({"hostname": p["names"]["hostname"]} if key == "hostname" else {}))
        if key == "audit":
            # a host that is milder than declared goes on, so only what was declared "no" is a value to see
            wanted = [w for w, answer in (("halt=no", declared["audit-halt"]), ("exec rule: no", declared["exec-audit"])) if answer == "no"]
            must = " · ".join(wanted)
        elif key == "preload" and not declared["preload"]:
            must = "entries=0 declared=0 " + must
            report = ""
        elif key == "clock" and probe:
            must = ""
        elif key == "clock":
            report = ""
        out.append((r["start"], must, report, note))
    return out


def card_back(say, p: dict) -> list:
    c, n = commands(p), step_numbers(p)
    lines, probe = screen(), p["kind"] == "probe"
    out = fold(say("card.back.title", host=p["host"], stage=p["stage"], package=p["package"]))

    def put(key, indent="  ", **values):
        out.extend(fold(("- " if indent == "  " else indent[:-2]) + say(key, **values), indent))

    if _close_on_back(p):
        out += _close(say, p, c, n["close"])
    out.extend(fold(say("card.gate.title"), "  "))
    for start, must, report, note in _gate_rows(say, p):
        parts = ["%s: %s" % (say("card.see"), must)] if must else []
        parts += ["%s: %s" % (say("card.report"), report)] if report else []
        out.extend(fold("  %-18s %s" % (start, " · ".join(parts + ([note] if note != "-" else []))), " " * 21))
    put("card.back.stop")
    put("card.back.busy", wait=p["ticket"]["max-load-wait"], line=lines["wait-load"]["start"], skipped=lines["skipped-load"]["start"])
    put("card.back.kill", line=lines["end-by"]["start"])
    put("card.back.window", line=lines["end-by"]["start"], file=c["summary-file"], step=n["end"])
    put("card.back.left", line=lines["left-running"]["start"])
    put("card.back.dropped")
    put("card.back.dropped-ran", "    ", folder=c["tree"], step=n["end"])
    put("card.back.dropped-not", "    ", step=n["start"])
    put("card.back.incomplete", line=lines["incomplete"]["start"])
    put("card.back.failed")
    seen = set()
    for key, r in lines.items():
        if r["kind"] != "failed" or r["start"] in seen or r["start"].startswith("FAILED: pack ") or key == "f-hostname" and probe:
            continue
        seen.add(r["start"])
        text = say("card.failed." + key[2:], **({"step": n["start"], "floor": say("card.floor." + ("set" if p["floor"] else "none"))} if key == "f-host-busy" else {}))
        if key == "f-ticket" and not probe:
            text += " " + say("card.failed.ticket-late")
        out.extend(fold("  %-24s %s" % (r["start"], text), " " * 27))
    put("card.back.failed-late", "    ", folder=c["tree"])
    put("card.back.no-gate", "    ")
    put("card.back.refused")
    if p["access"]["privilege"] == "sudo":
        put("card.back.sudo-form")
    if p["channels"]["in"]["name"] == "ssh-copy":
        put("card.back.spare", first=n["staging"], second=n["copy-in"])
        copies = [c["spare-staging"], c["spare-copy"]] + ([c["workdir-word"]] if p["folders"]["later"] else [])
        out.extend("  " + ln for ln in copies + c["spare-copy-in"])
        if p["folders"]["later"]:
            put("card.back.spare-absent", "    ", line=c["spare-copy-in"][0], absent=WORKDIR_WORDS[1])
        put("card.back.spare-see", "    ")
    put("card.back.openssl", step=n["verify"])
    out.append("  " + c["host-openssl"])
    put("card.back.no-sha256", step=n["verify"])
    for tool in ("sha1", "md5"):
        out += ["  " + c["host-" + tool], "     %s   =   %s" % (groups(p["issued"]["root"][tool]), p["issued"]["root"][tool])]
    put("card.back.no-sha256-gate", "    ", line=lines["kit"]["start"])
    put("card.back.own-mac", step=n["own"], mac=c["own-mac"])
    put("card.back.own-windows", step=n["own"])
    out.append("  " + c["own-windows"])
    put("card.back.own-windows-see", "    ", count=p["issued"]["lists"]["package"] + p["issued"]["lists"]["kit"])
    if p["options"]["retrieve"] in ("operator", "admin"):
        put("card.back.tar", tar=c["archive"][:-3], step=n["retrieve"])
    if probe:
        put("card.back.hand", tag=p["issued"]["bundle"])
    return out


def step_card(say, p: dict) -> str:
    """The card as one file: each side is a block of its own, printed on one side of a sheet."""
    from . import wincards
    front, back = (wincards.card_front, wincards.card_back) if core.OS == "windows" else (card_front, card_back)
    return "```text\n%s\n```\n\n```text\n%s\n```\n" % ("\n".join(front(say, p)), "\n".join(back(say, p)))


# ------------------------------------------------------ declaration sheet

def traces(p: dict) -> list:
    """Numbers of the shipped trace list that this package can leave."""
    used, a = set(p["templates"]), p["access"]
    when = {"su": a["privilege"] == "su", "sudo": a["privilege"] == "sudo", "account": a["kind"] == "created-for-this-audit",
            "copy": p["options"]["retrieve"] == "operator", "exec": p["declared"]["exec-audit"] == "yes", "ss": "ss" in used,
            "firewall": bool(used & {"nft-list", "ipt-save", "ipset-save"}), "zones": "fwd-zones" in used, "rpm": "pkg-rpm" in used,
            "image": "px-hash" in used or "px-copy" in used}
    return [key for key, need in TRACES if not need or when[need]]


# the trace list of the kit: (catalogue key, what the trace depends on)
TRACES = (("logon", ""), ("session", ""), ("sudo", "sudo"), ("su", "su"), ("shell-history", ""), ("root-history", ""), ("account", "account"),
          ("first-use", ""), ("audit-records", "exec"), ("accounting", ""), ("telemetry", ""), ("denials", ""), ("staging", ""), ("kit-and-output", ""),
          ("parents", ""), ("backup", ""), ("archive-copy", "copy"), ("rpm", "rpm"), ("xtables", "firewall"), ("zones", "zones"), ("core", ""),
          ("beside", ""), ("working-copies", ""), ("diag-modules", "ss"), ("firewall-modules", "firewall"), ("mounts", ""), ("caches", ""),
          ("nice", ""), ("left-child", ""), ("access-times", ""), ("scanner", ""), ("blocked", ""))


def declaration(say, p: dict) -> str:
    from . import wincards
    win = core.OS == "windows"
    i, k, a, c = p["issued"], p["kit"], p["access"], wincards.commands(p) if win else commands(p)
    sep, runner = ("\\", kit.WIN_RUNNER_FILE) if win else ("/", kit.RUNNER_FILE)
    first, second = clock(i["built"]), clock(i["not_after"])
    c1 = next(x["values"] for x in p["consents"] if x["id"] == "C1")
    c2 = next(x["values"] for x in p["consents"] if x["id"] == "C2")
    out = ["# " + say("decl.title", host=p["host"], stage=p["stage"], kind=p["kind"], package=p["package"]), "",
           "**%s**" % say("decl.not-authorisation"), "",
           "- " + say("decl.c1", owner=c1["owner"], reference=c1["reference"], end=c1["end"]),
           "- " + (say("decl.c2", reference=c2["reference"]) if c2["told"] == "yes" else say("decl.c2.not-told", why=c2["why"])), "",
           "modified kit, hash: `%s`" % groups(k["sha256"]) if p.get("fix") else "kit %s, published hash: `%s`" % (k["version"], groups(k["sha256"])), "",
           say("fx.decl", counts="; ".join([p["fix"]["counts"]] + p["fix"]["programs"]), version=k["version"]) if p.get("fix") else say("decl.compare", version=k["version"]), "",
           "## 1. " + say("decl.status.title", state="DRAFT" if k["draft"] else say("decl.status.tested")), ""]
    if k["draft"]:
        out += [say("decl.status.draft"), say("decl.status.draft-probe" if p["kind"] == "probe" else "decl.status.draft-later")]
    else:
        out.append(say("decl.status.row", release=k["row"]["os"], day=k["row"]["day"]))
    out += ["- " + say("decl.status.not-tried", what=say("decl.dimension." + d)) for d in k["not_tried"]]

    out += ["", "## 2. " + say("decl.collected.title"), "", "| %s | %s | %s |" % tuple(say("decl.collected." + x) for x in ("category", "class", "steps")), "|---|---|---|"]
    out += ["| %s %s | %s | %s |" % (b["id"], say("plan.cat." + b["id"]), names(say("pk.class." + x) for x in b["classes"]), names(b["steps"])) for b in p["categories"]]
    out += ["", say("decl.never")]

    out += ["", "## 3. " + say("decl.load.title"), ""]
    for name, lines in cost(say, p):
        out.append("- **%s**" % say("pk.row." + name))
        out += ["  - " + ln for ln in lines]
    out += ["  - " + say("pk.priority.limits")]

    out += ["", "## 4. " + say("decl.effects.title"), "", say("decl.effects.intro"), ""] + ["- " + ln for ln in effects(say, p)]
    out += ["", say("decl.traces.intro"), ""] + ["%d. %s" % (n, text) for n, text in enumerate(wincards.traces(say, p, c) if win else [say("trace." + key, **_trace_values(key, p, c)) for key in traces(p)], 1)]
    if p["folders"]["earlier_left_out"]:
        out += ["", say("decl.earlier", folders=names(p["folders"]["earlier_left_out"]))]

    out += ["", "## 5. " + say("decl.expires.title"), ""] + ["%d. %s" % (n, say("decl.expires.%d" % n)) for n in range(1, EXPIRES + 1)]

    tree = "RDP or SSH → powershell (administrator) → powershell %s" % runner if win else "sshd → shell → %senv → bash %s" % ("sudo → " if a["privilege"] == "sudo" else "su → ", runner)
    out += ["", "## 6. " + say("decl.detect.title"), "",
            "- " + say("decl.detect.kit", hash=groups(k["sha256"])),
            "- " + say("decl.detect.path", runner=sep.join((p["folders"]["package"], "kit", runner)), out=p["folders"]["out"]),
            "- " + say("decl.detect.tree", account=a["account"], tree=tree),
            "- " + say("decl.detect.programs", programs=names(p["programs"])),
            "- " + say("decl.detect.account", account=a["account"], privilege=a["privilege"]),
            "- " + say("decl.detect.window", first_utc=first["utc"], first_thai=first["thai"], last_utc=second["utc"], last_thai=second["thai"]),
            "- " + say("decl.detect.alerts")]
    if p["c10"]:
        out.append("- " + say("decl.detect.image"))
    out += ["", say("decl.detect.files"), "", "| %s | SHA-256 |" % say("decl.detect.file"), "|---|---|"]
    out += ["| `%s` | `%s` |" % (name, groups(digest)) for name, digest in i["files"].items()]
    out += ["", say("decl.detect.exception"), "", "## 7. " + say("decl.owner.title"), "", "- " + say("decl.owner.no-change")]
    out.append("- " + (say("decl.owner.copy-accounts") if a["kind"] == "created-for-this-audit" else say("decl.owner.existing-account", account=a["account"])))
    return "\n".join(out) + "\n"


def _trace_values(key: str, p: dict, c: dict) -> dict:
    return {"staging": {"folder": c["into"]}, "kit-and-output": {"folder": p["folders"]["package"], "out": p["folders"]["out"]},
            "archive-copy": {"folder": c["back"]}, "working-copies": {"folder": p["folders"]["out"] + "/work"},
            "audit-records": {"n": p["ticket"]["max-starts"] + p["ticket"]["max-preserve-starts"] + p["ticket"]["max-timer-starts"]}}.get(key, {})


# -------------------------------------------------------- hand-typed list

def hand_typed(say, p: dict) -> str:
    """The probe as lines typed by hand, for a host where the runner cannot run; it takes the place of the run steps of the card."""
    if core.OS == "windows":
        from . import wincards
        return wincards.hand_typed(say, p)
    folder = p["folders"]["work"] + "/hand"
    out = [say("hand.title", host=p["host"], package=p["package"]), "", *fold(say("hand.when")), *fold(say("hand.how")), *fold(say("hand.slow")), ""]
    for n, line in enumerate(HAND, 0):
        text = line.replace("<folder>", folder).replace("<tag>", p["issued"]["bundle"])
        out += [" %2d %s" % (n, text)] + fold("    %s: %s" % (say("card.see"), say("hand.see.%d" % n, **({"tag": p["issued"]["bundle"], "folder": folder} if n == 1 else
                                              {"hostname": p["names"]["hostname"]} if n == 3 else {}))), "      ")
    return "```text\n%s\n```\n" % "\n".join(out + ["", *fold(say("hand.after"))])


# Shipped commands; "must see" is always a word or a number that the typed line itself prints.
HAND = (
    "unset HISTFILE",
    "umask 077; mkdir <folder> && cd <folder> && echo <tag> > h00-tag.txt; cat h00-tag.txt; pwd",
    "date -u '+%Y-%m-%dT%H:%M:%SZ' > h01-clock.txt; date '+%Y-%m-%d %H:%M:%S %Z' >> h01-clock.txt; cat h01-clock.txt",
    "id -u > h02-id.txt; cat /proc/sys/kernel/hostname >> h02-id.txt; cat h02-id.txt",
    "[ -e /etc/ld.so.preload ] && echo PRELOAD-FILE || echo PRELOAD-NONE; ls -ln /etc/ld.so.preload > h03-preload.txt 2>&1",
    "cat /proc/net/tcp /proc/net/tcp6 /proc/net/udp /proc/net/udp6 > h04-sockets.txt 2> h04-sockets.err; wc -l h04-sockets.txt",
    "netstat -an > h05-netstat.txt 2>&1; wc -l h05-netstat.txt",
    "who > h06-who.txt 2>&1; wc -l h06-who.txt",
    "ps -e -o pid,ppid,uid,stat,args > h07-ps.txt 2>&1 || ps -o pid,ppid,user,stat,args > h07-ps.txt 2>&1; wc -l h07-ps.txt",
    "ls -ldn /proc/[0-9]* > h08-procdirs.txt 2>&1; wc -l h08-procdirs.txt",
    "for d in 1 2 3 4 5 6 7 8 9; do ls -ln /proc/$d*/exe >> h09-exe.txt 2>> h09-exe.err; done; wc -l h09-exe.txt",
    "cat /proc/modules > h10-modules.txt; cat /proc/sys/kernel/tainted >> h10-modules.txt; cat /proc/mounts > h11-mounts.txt; "
    "wc -l h10-modules.txt h11-mounts.txt",
    "ls -lan /dev/shm /run /tmp /var/tmp > h12-voldirs.txt 2>&1; wc -l h12-voldirs.txt",
    "dmesg > h13-dmesg.txt 2>&1; wc -l h13-dmesg.txt",
    "dd if=/var/run/utmp of=h17-utmp.bin bs=65536 count=256 2> h17-utmp.err; dd if=/var/log/wtmp of=h17-wtmp.bin bs=65536 count=256 2> h17-wtmp.err; "
    "ls -ln h17-utmp.bin h17-wtmp.bin | wc -l",
    "dd if=/var/log/btmp of=h18-btmp.bin bs=65536 count=256 2> h18-btmp.err; dd if=/var/log/lastlog of=h18-lastlog.bin bs=65536 count=256 2> h18-lastlog.err; "
    "ls -ln h18-btmp.bin h18-lastlog.bin | wc -l",
    "cat /etc/passwd > h14-passwd.txt; cat /etc/group > h14-group.txt; uname -a > h15-os.txt; cat /proc/version /proc/uptime /etc/os-release >> h15-os.txt 2>&1; "
    "ls -lan /var/log /var/log/audit /etc/cron.d /var/spool/cron > h16-lists.txt 2>&1; wc -l h14-passwd.txt h15-os.txt h16-lists.txt",
    "sha256sum h* > MANIFEST.sha256 || sha1sum h* > MANIFEST.sha1 || md5sum h* > MANIFEST.md5; ls -ln MANIFEST*; "
    "sha256sum MANIFEST.sha256 || sha1sum MANIFEST.sha1 || md5sum MANIFEST.md5; date -u '+%Y-%m-%dT%H:%M:%SZ'",
)
