"""The rules the runner of the Windows kit is held against before a package is built from it.

It is one PowerShell file that reads. So the rules are lists of what may stand in it: the commands by name, the two
programs with their first word, the calls that write and where to. What no list names is a finding.
"""
from __future__ import annotations

import re

from . import kit

COMMANDS = frozenset("""Add-Member ConvertTo-Json ForEach-Object Get-ChildItem Get-CimInstance Get-Command Get-Culture Get-DnsClientCache Get-ExecutionPolicy Get-Item Get-MpComputerStatus
Get-MpPreference Get-NetConnectionProfile Get-NetFirewallProfile Get-NetNeighbor Get-NetRoute Get-NetTCPConnection Get-NetUDPEndpoint Get-WinEvent Get-WinSystemLocale New-Object
Select-Object Sort-Object Split-Path Start-Sleep Test-Path Where-Object Write-Error Write-Output""".split())
# program -> the words its call begins with
PROGRAMS = {"wevtutil.exe": "'epl'", "auditpol.exe": "'/get'"}
CLASSES = ("general", "config", "cmdline", "history", "log", "persistence", "access")
NEVER = re.compile(r"(?i)\biex\b|\bicm\b|\bsaps\b|\biwr\b|\birm\b|Net\.(?:WebClient|Http|Sockets|WebRequest)|-enc|Assembly\]|\.Reflection|DllImport|Win32_Product|Start-Process"
                   r"|SetValue|CreateSubKey|DeleteSubKey|DeleteValue|SetInfo|\.Put\(|\.(?:Move|Copy|Replace)To\(|\bStop-Service|\bClear-|\bRemove-|\bSet-|\bInvoke-(?!Step\b)|\bRestart-")
WRITES = re.compile(r"(?:WriteAll\w+|AppendAll\w+|CreateDirectory|\]::Delete|IO\.StreamWriter|'CreateNew')\(?[^;]*")
WHERE = re.compile(r'"\$(?:script:)?(?:B|Out)\\|\$d, \$sec|\$tar\b')


def lint(package_kit) -> list:
    """[(rule, place, text)]"""
    out, data = [], package_kit.data.get(kit.WIN_RUNNER_FILE, b"")
    if not data:
        return [("W01", kit.WIN_RUNNER_FILE, "the kit has no runner")]
    if any(b != 10 and not 32 <= b <= 126 for b in data) or not data.endswith(b"\n"):
        return [("W01", kit.WIN_RUNNER_FILE, "a byte that is no printable ASCII and no line end")]
    text = data.decode("ascii")
    own = set(re.findall(r"(?m)^\s*function ([\w-]+)", text))

    def bad(rule, n, what):
        out.append((rule, "%s:%d" % (kit.WIN_RUNNER_FILE, n), what))

    for n, line in enumerate(text.split("\n"), 1):
        code = re.sub(r"(?<!\S)#.*", "", line)
        for name in set(re.findall(r"(?<![\w$:.'\"/\\-])[A-Z][a-zA-Z]+-[A-Z][a-zA-Z0-9]+\b", code)) - COMMANDS - own:
            bad("W02", n, "the command %s is on no list" % name)
        for m in NEVER.finditer(code):
            if "$r.CopyTo($gz)" not in code:                    # the archive takes the bytes of a file of the bundle
                bad("W03", n, "%s is never used" % m.group(0))
        for m in WRITES.finditer(code):
            if not WHERE.search(m.group(0)) and "IO.FileStream($tar," not in code:
                bad("W04", n, "a write that does not name the output folder: %s" % m.group(0)[:80])
        for program, first in re.findall(r"Run-Tool \S+ '([^']+)' @\(([^,)]+)", code) + re.findall(r"Run-Tool @\{[^}]*\} '([^']+)' @\(([^,)]+)", code):
            if PROGRAMS.get(program) != first:
                bad("W05", n, "%s %s is no listed call" % (program, first))
    for word, most in (("[Diagnostics.Process]::Start(", 1), ("Run-Tool $s ", 1), ("Run-Tool @{", 1)):
        if text.count(word) != most:
            bad("W05", 1, "%s stands %d times, not %d" % (word, text.count(word), most))
    body = {name: part for name, part in re.findall(r"(?ms)^  function (win-[a-z]+)(.*?)(?=^  function |^\})", text)}
    for row in package_kit.templates.values():
        if row.kind == "builtin" and not row.runner and row.id not in body:
            out.append(("W06", row.id, "the runner has no function for this row"))
        for p in row.params:
            unknown = [v for v in p.values if "'%s'" % v not in body.get(row.id, "")]
            if len(unknown) > 1:                                # one value may be what the function does when it is no other
                out.append(("W06", row.id, "the runner does not know %s=%s" % (p.name, ", ".join(unknown))))
    for name in sorted(set(body) - set(package_kit.templates)):
        out.append(("W06", name, "a function with no row"))
    for r in package_kit.templates.values():
        if r.cls not in CLASSES:
            out.append(("W07", r.id, "no data class: what it reads would be open to every reader"))
        if set(r.programs()) - set(PROGRAMS):
            out.append(("W05", r.id, "a program of no list"))
    return out
