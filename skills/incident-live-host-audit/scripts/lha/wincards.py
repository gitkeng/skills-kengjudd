"""The step card, the trace list and the hand-typed list for a Windows host.

The consent sheet and the declaration sheet are those of cards.py. Every command line of the card comes from commands()
below; every sentence from the catalogue. All host lines are typed into one PowerShell window opened as administrator.
"""
from __future__ import annotations

from . import cards, kit
from .cards import _step, _typed, clock, day, fold, groups, mib, short

STEPS = ("own", "staging", "copy-in", "verify", "start", "gates", "clock", "end", "retrieve", "report", "close")
CLOSING = 420                    # seconds the runner adds to the wall clock in its END BY line
LISTED = 13                      # event logs of the shipped list
LIST_CHECK = "Get-Content SHA256SUMS | ForEach-Object { $h, $n = $_ -split '  '; if ((Get-FileHash $n).Hash -eq $h) { \"$n OK\" } else { \"$n DIFFERENT\" } }"


def run_time(wall: int) -> dict:
    total = wall + CLOSING
    return {"wall": wall, "epilogue": 0, "manifest": 0, "pack": 0, "graces": CLOSING, "total": total, "minutes": -(-total // 60)}


def commands(p: dict) -> dict:
    f, a, name = p["folders"], p["access"], p["issued"]["bundle"]
    into, back, new = a["home"] + "\\lha-in", a["home"] + "\\lha-out", "New-Item -ItemType Directory %s | Out-Null"
    user = a["account"].split("\\")[-1]
    archive = "%s\\%s.tar.gz" % (f["out"], name)
    return {
        "history": "Set-PSReadLineOption -HistorySaveStyle SaveNothing",
        "own-check": ["sha256sum SHA256SUMS", "shasum -a 256 SHA256SUMS", "(Get-FileHash SHA256SUMS).Hash"],
        "staging": new % into, "copy": "scp -r kit spec ticket SHA256SUMS %s@%s:lha-in/" % (user, p["names"]["connect"]),
        "work-there": "Test-Path %s" % f["work"],
        "work": [new % f["work"], "icacls %s /inheritance:r /grant:r '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-18:(OI)(CI)F'" % f["work"],
                 "icacls %s /setowner '*S-1-5-32-544'" % f["work"]],
        "copy-in": [new % f["package"], "Copy-Item -Recurse %s\\* %s" % (into, f["package"]), "Unblock-File %s\\kit\\%s" % (f["package"], kit.WIN_RUNNER_FILE),
                    "Remove-Item -Recurse %s" % into],
        "host-check": ["Set-Location %s; (Get-FileHash SHA256SUMS).Hash" % f["package"], LIST_CHECK, "Set-Location kit; " + LIST_CHECK, "Set-Location \\"],
        "start": "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File %s\\kit\\%s -Out %s" % (f["package"], kit.WIN_RUNNER_FILE, f["out"]),
        "copy-out": [new % back, "Copy-Item %s %s" % (archive, back)],
        "pull": "scp %s@%s:lha-out/%s.tar.gz ." % (user, p["names"]["connect"], name),
        "own-manifest": "tar -xzOf %s.tar.gz %s/MANIFEST.sha256 | sha256sum" % (name, name),
        "remove-out": "Remove-Item -Recurse %s" % f["out"], "remove-package": "Remove-Item -Recurse %s" % f["package"], "remove-copy": "Remove-Item -Recurse " + back,
        "into": into, "back": back, "archive": archive, "summary-file": "", "tree": "%s\\%s" % (f["out"], name),
    }


def numbers() -> dict:
    return {name: n for n, name in enumerate(STEPS, 1)}


def card_front(say, p: dict) -> list:
    c, n, i, a = commands(p), numbers(), p["issued"], p["access"]
    none, out, ssh = say("card.none"), [say("card.front.title")], {w: p["channels"][w]["name"] == "ssh-copy" for w in ("in", "back")}

    def put(text, indent="  "):
        out.extend(fold(text, indent))

    def step(name, do, see, send, go):
        out.extend(_step(say, n[name], do, see, send, go))

    put(say("card.id", kit="modified kit: DRAFT (field fix %d), made from release %s" % (p["fix"]["n"], p["kit"]["version"]) if p.get("fix")
            else say("card.kit", version=p["kit"]["version"]) + (" (DRAFT)" if p["kit"]["draft"] else ""), host=p["host"], stage=p["stage"],
            kind=p["kind"], package=p["package"]))
    put(say("card.until", **clock(i["not_after"])))
    put(say("card.route"))
    put(say("card.approver", owner=short(p["people"]["owner"]), consents=" ".join(i["given"]), first=day(min(i["given"].values())), now=day(i["taken_at"])))
    put("  " + say("card.approver.unknown", analyst=short(p["people"]["analyst"]), channel=short(p["people"]["channel"])))
    put(say("card.access." + a["privilege"], account=a["account"], kind=say("card.account." + a["kind"])))
    put(say("card.channels", way_in=p["channels"]["in"]["name"], enc_in=say("pk.encrypts." + p["channels"]["in"]["encrypts"]),
            way_back=p["channels"]["back"]["name"], enc_back=say("pk.encrypts." + p["channels"]["back"]["encrypts"])))
    if "C16" in [x["id"] for x in p["consents"]]:
        put("  " + say("card.channels.c16", at=day(i["taken_at"])))
    put(say("card.root"))
    out.extend(["  " + groups(i["root"]["sha256"]), "  %s  SHA256SUMS" % i["root"]["sha256"]])
    put(say("wc.window"))
    out.append("     " + c["history"])
    put("  " + say("wc.window.message"))
    out.append(say("card.steps"))

    step("own", [say("wc.own.do")] + [("$", "Linux: %s   macOS: %s   Windows: %s" % tuple(c["own-check"]))], say("wc.own.see"), none, say("wc.own.go"))
    step("staging", [say("wc.staging.do")] + _typed(c["staging"]) + ([say("wc.staging.own")] + _typed(c["copy"]) if ssh["in"] else
         [say("wc.staging.other", channel=p["channels"]["in"]["name"], folder=c["into"])]), say("card.no-error"), none, say("wc.staging.go"))
    later = p["folders"]["later"]
    step("copy-in", [say("wc.work.later" if later else "wc.work.first")] + _typed(([c["work-there"]] if later else []) + c["work"]) + [say("wc.work.copy")] + _typed(c["copy-in"]),
         say("wc.work.see"), none, say("wc.work.go", work=p["folders"]["work"]))
    step("verify", [say("wc.verify.do")] + _typed(c["host-check"]), say("wc.verify.see", step=n["own"], total=i["lists"]["package"] + i["lists"]["kit"]), none, say("wc.verify.go"))
    step("start", [say("card.start.do"), say("card.start.alarm"), say("card.start.clock")] + _typed(c["start"]), say("card.start.see"), none, say("wc.start.go"))
    step("gates", [say("wc.gates.do")], say("wc.gates.see"), say("card.gates.send"), say("card.gates.go"))
    step("clock", [say("card.clock.do")], say("card.clock.see"), say("card.clock.send"), say("card.clock.go"))
    step("end", [say("card.end.do.packs")], say("wc.end.see"), say("wc.end.send"), say("wc.end.go"))
    if p["options"]["retrieve"] == "stay":
        step("retrieve", [say("wc.back.stay")], say("card.stay.see"), say("card.stay.send"), say("card.stay.go"))
    else:
        do = [say("wc.back.do")] + _typed(c["copy-out"])
        do += [say("card.operator.own")] + _typed([c["pull"], c["own-manifest"]]) if ssh["back"] else \
            [say("wc.back.other", file=c["archive"].rsplit("\\", 1)[-1], folder=c["back"], channel=p["channels"]["back"]["name"])] + _typed(c["own-manifest"])
        step("retrieve", do, say("card.retrieve.see", step=n["end"], line="MANIFEST"), say("card.retrieve.send", channel=p["channels"]["back"]["name"]), say("card.retrieve.go"))
    step("report", [say("card.report.do", channel=short(p["people"]["channel"])), say("card.report.what", tag=i["tag"], end=n["end"], clock=n["clock"])],
         none, say("card.report.send"), say("card.report.go"))
    do = [say("card.close.do"), say("wc.close.out", out=p["folders"]["out"])] + _typed(c["remove-out"]) + [say("wc.close.kit")] + _typed(c["remove-package"])
    do += (_typed(c["remove-copy"]) if p["options"]["retrieve"] == "operator" else []) + [say("card.close.account", account=a["account"])]
    step("close", do, none, say("card.close.send"), say("card.close.go"))
    put(say("card.time", minutes=p["time"]["minutes"], wall=p["time"]["wall"] // 60))
    put(say("card.size." + p["options"]["retrieve"], mib=mib(p["ticket"]["max-out-kib"] + p["ticket"]["max-preserve-kib"])))
    return out


GATES = (("GATE hostname", "hostname"), ("GATE elevation", "elevation"), ("GATE engine", "engine"), ("GATE audit-fail", "audit"), ("GATE inject", "inject"),
         ("GATE sessions", "sessions"), ("GATE load", "load"), ("GATE place", "place"), ("GATE clock", "clock"))
FAILED = (("language-mode", "language"), ("engine-too-old", "engine"), ("bitness", "bitness"), ("not elevated", "elevated"), ("place:", "place"), ("output:", "output"),
          ("ticket, spec, kit", "ticket"), ("hostname", "hostname"), ("audit-fail:", "audit"), ("space:", "space"), ("host-busy", "busy"))


def card_back(say, p: dict) -> list:
    out = fold(say("card.back.title", host=p["host"], stage=p["stage"], package=p["package"]))

    def put(key, **values):
        out.extend(fold("- " + say(key, **values), "  "))

    def table(rows, width):
        for start, text in rows:
            out.extend(fold("  %-*s %s" % (width, start, text), " " * (width + 3)))

    out.extend(fold(say("card.gate.title"), "  "))
    table([(start, say("wc.gate." + key, **({"hostname": p["names"]["hostname"]} if key == "hostname" else {}))) for start, key in GATES], 16)
    for key in ("wc.stop", "wc.stopping", "wc.click"):
        put(key)
    put("card.back.busy", wait=p["ticket"]["max-load-wait"], skipped="skipped (load):")
    put("wc.dropped", out=p["folders"]["out"])
    for key in ("wc.incomplete", "wc.side", "wc.policy", "wc.blocked"):
        put(key)
    put("wc.failed")
    table([("FAILED: " + start, say("wc.failed." + key)) for start, key in FAILED], 26)
    if p["kind"] == "probe":
        put("card.back.hand", tag=p["issued"]["bundle"])
    return out


def traces(say, p: dict, c: dict) -> list:
    out = [say("wc.trace.staging", folder=c["into"], work=p["folders"]["work"])] + [say("wc.trace." + k) for k in ("logon", "powershell", "security", "prefetch", "times", "scanner")]
    if p["options"]["retrieve"] == "operator":
        out.append(say("wc.trace.copy", folder=c["back"]))
    return out + [say("wc.trace.space")]


# Shipped commands for a host where PowerShell is restricted or the runner cannot start. Each writes one file and prints its number of lines.
def _save(name: str, line: str) -> str:
    return "%s | Set-Content -Encoding UTF8 %s; (Get-Content %s).Count" % (line, name, name)


HAND = (
    ("wc.hand.tag", "New-Item -ItemType Directory <folder> | Out-Null; Set-Location <folder>; '<tag>' | Set-Content -Encoding ASCII h00-tag.txt; Get-Content h00-tag.txt"),
    ("wc.hand.clock", "Get-Date -Format u | Set-Content h01-clock.txt; (Get-Date).ToUniversalTime().ToString('s') | Add-Content h01-clock.txt; Get-Content h01-clock.txt -Tail 1"),
    ("wc.hand.name", "'0', (hostname) | Set-Content -Encoding ASCII h02-id.txt; Get-Content h02-id.txt -Tail 1"),
    ("wc.hand.count", _save("h04-tcp.txt", "netstat -ano")),
    ("wc.hand.count", _save("h07-ps.txt", "Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, CreationDate, ExecutablePath, CommandLine | ConvertTo-Csv -NoTypeInformation")),
    ("wc.hand.any", _save("h06-who.txt", "query user")),
    ("wc.hand.count", _save("h08-services.txt", "Get-CimInstance Win32_Service | Select-Object Name, State, StartMode, StartName, PathName | ConvertTo-Csv -NoTypeInformation")),
    ("wc.hand.count", _save("h09-tasks.txt", "schtasks /query /fo csv /v")),
    ("wc.hand.count", _save("h10-drivers.txt", "Get-CimInstance Win32_SystemDriver | Select-Object Name, State, PathName | ConvertTo-Csv -NoTypeInformation")),
    ("wc.hand.count", _save("h14-accounts.txt", "net user")),
    ("wc.hand.count", _save("h14-admins.txt", "Get-CimInstance Win32_Group -Filter \"SID='S-1-5-32-544'\" | ForEach-Object { net localgroup $_.Name }")),
    ("wc.hand.any", _save("h12-run.txt", "Get-ItemProperty HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Run, HKCU:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Run")),
    ("wc.hand.count", _save("h15-os.txt", "systeminfo")),
    ("wc.hand.any", "wevtutil epl Security <folder>\\h17-security.evtx; (Get-Item h17-security.evtx).Length"),
    ("wc.hand.any", "wevtutil epl System <folder>\\h17-system.evtx; (Get-Item h17-system.evtx).Length"),
    ("wc.hand.last", "Get-FileHash h* | ForEach-Object { $_.Hash.ToLower() + '  ' + (Split-Path -Leaf $_.Path) } | Set-Content -Encoding ASCII MANIFEST.sha256; (Get-FileHash MANIFEST.sha256).Hash"),
)


def hand_typed(say, p: dict) -> str:
    folder, tag = p["folders"]["work"] + "\\hand", p["issued"]["bundle"]
    out = [say("hand.title", host=p["host"], package=p["package"]), "", *fold(say("hand.when")), *fold(say("wc.hand.how")), *fold(say("hand.slow")), ""]
    values = {"wc.hand.tag": {"tag": tag}, "wc.hand.name": {"hostname": p["names"]["hostname"]}}
    for n, (key, line) in enumerate(HAND, 1):
        out += [" %2d %s" % (n, line.replace("<folder>", folder).replace("<tag>", tag))] + fold("    %s: %s" % (say("card.see"), say(key, **values.get(key, {}))), "      ")
    return "```text\n%s\n```\n" % "\n".join(out + ["", *fold(say("hand.after"))])
