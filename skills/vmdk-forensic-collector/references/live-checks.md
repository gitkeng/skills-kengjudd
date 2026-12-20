# Checks for live machines

Contents: [Purpose](#purpose) · [Rules](#rules) · [Deriving a check](#deriving-a-check) ·
[Commands for old and new systems](#commands-for-old-and-new-systems) ·
[Side effects to state](#side-effects-to-state) · [Package layout](#package-layout) ·
[Indicator file](#indicator-file) · [What not to do](#what-not-to-do)

## Purpose

What the image shows about one machine is the best guide to what to look for
on the others: production servers still running, and machines nobody has an
image of. This stage turns findings into commands someone can run there.

## Rules

- **Read-only on the target.** A check reads files and lists state. It does
  not kill, delete, quarantine, restart, change configuration, or install
  anything. Remediation is a separate, separately approved task.
- **Read-only is not trace-free.** Output goes to a share, removable media or
  the session's stdout, never to the target's system volume: writing there
  overwrites unallocated space a later image would want. Do not run checks on
  a machine that is going to be imaged until the image is taken. The README
  states which traces the script leaves (see Side effects).
- **Protect the account.** Never log on interactively or over RDP with a
  privileged domain account to run a check on a suspected host; that exposes
  the account. Use a local account or a network logon without delegation.
- **Every check traces to evidence.** No check from general knowledge alone
  unless it is labelled as a general hygiene check. A reader must be able to go
  from the check to the finding in the evidence set.
- **Say what a hit means.** A check without a stated hit condition produces
  output nobody can judge.
- **Say what it costs.** Recursive searches and hashing load a production
  server. State the expected load and offer a quick and a full mode. Bound
  every recursive search to local filesystems (`-xdev`, no network mounts),
  run at low priority, and give the full mode a time limit. Quick mode does
  not recurse into data directories (SYSVOL, database or mail stores).
- **Old systems.** Targets may be far older than the analyst's machine (old
  shells, no PowerShell 5, BusyBox-like tools). Use the plainest commands that
  work (table below), and say on which OS versions the check was actually
  tried. A script that was never run on a non-production copy of that OS
  version says DRAFT in its first line.
- **The intruder may be watching.** A search for their file names tells them
  what is known. Ask the user before a package is shipped to a machine the
  intruder may still control.
- **No secrets in the package.** Indicators that are themselves secrets
  (passwords the attacker used) are not shipped; check for the account or the
  file instead.

## Deriving a check

For each finding marked confirmed in the triage report, ask what would be
observable on another machine hit the same way:

| Finding in the image | Check on a live machine |
|---|---|
| attacker file at a path or with a name pattern | the path or pattern exists; hash equals a known hash |
| web shell in a web root | files in web roots newer than the last deployment; script files in upload directories |
| new account, key or group membership | account list, `authorized_keys`, admin group members against a baseline |
| scheduled task, service, cron or unit | persistence locations against a baseline |
| connection from or to an address | the address in logs, firewall state, current connections |
| listener on a port | listening sockets and their owning process |
| log gap or cleared log | first and last record times of each log |
| tool execution trace | the same trace source on the target |

Write each check as:

```
ID:        short id
Looks for: what, in one sentence
From:      evidence citation (file in the evidence set + source path)
Level:     confirmed | inferred
Command:   exact command(s), read-only
Hit when:  what output means found
Not found when: what output means not found, and what that does and does not rule out
Cost:      expected load and duration
Tried on:  OS versions actually run on, or "not run on a real target"
```

## Commands for old and new systems

Use the left column unless the target is known to be new enough. None of these
changes state; all need the stated privilege to see everything.

| Need | Works on old systems | Do not use on old systems | Note |
|---|---|---|---|
| Files newer than a date (Linux) | a reference file made with `touch -t` in the output location, then `find -newer` | `find -newermt` (RHEL 5) | always `-xdev`; name NFS, autofs and CIFS mounts to skip |
| Hash (Linux) | `sha256sum`, `openssl dgst -sha256` | | `nice -n 19`; `ionice -c3` where available |
| Sockets (Linux) | `netstat -anp` (RHEL 5/6), `ss -anp` (7+) | | root needed for process names |
| Services (Linux) | `chkconfig --list`, `ls /etc/rc*.d` (5/6); `systemctl list-unit-files` (7+) | `systemctl` on 5/6 | |
| Logs (Linux) | files under `/var/log`; `last -f`, `lastb -f` on a copy | `journalctl` on 5/6 | |
| Package verify (Linux) | `rpm -Va`, `debsums` | | minutes of heavy I/O, takes the rpm lock: full mode only |
| Hash (Windows) | `certutil -hashfile <file> SHA256` (2008 R2+) | `Get-FileHash` (needs PowerShell 4) | |
| Scheduled tasks | `schtasks /query /fo csv /v` | `Get-ScheduledTask` (2012+) | |
| Accounts | `net user`, `net localgroup administrators` | `Get-LocalUser` (PowerShell 5.1) | on a domain controller these list domain objects |
| Sockets (Windows) | `netstat -ano` | `Get-NetTCPConnection` (2012+) | |
| Inventory (Windows) | `wmic` (2008 R2 to 2019) | `wmic` on Server 2025 (removed); `Get-CimInstance` needs PowerShell 3 | detect and branch |
| Event logs | `wevtutil qe` with an XPath query | `Get-WinEvent -FilterHashtable` on PowerShell 2.0 | |

This table is a starting point from general administration practice, not from
the image: check each command against the target's own manual or help before
shipping, and record what was tried where.

## Side effects to state

Put these in the package README, because "read-only" is not "no effect":

- PowerShell script-block and module logging record the check script,
  indicators included, in the target's event log, and push older records out
  of a small log. Process-creation auditing does the same for `cmd`. Prefer few
  long commands over thousands of short ones.
- Running a script adds shell history, Prefetch and audit records.
- Hashing a tree triggers on-access antivirus scanning of every file read.
- `find` and `dir /s` update access times where the system records them.
- A live check runs on the suspect's own kernel and tools, which may lie
  (`ps`, `netstat`, `ls` under a rootkit). If the image showed a preload
  library or an unexpected kernel module, a "not found" from that host means
  nothing; check from offline media. In every case a result from the host's
  own binaries is weaker than the same result from an image.

## Package layout

If the project already has live-check packages, copy their shape. Otherwise:

```
live-checks/
  README.md          what it checks, which traces it leaves on the host, where output goes,
                     how to run, how to return results, what has and has not been tested
  indicators.json    machine-readable indicators (below)
  windows/           one script, plain PowerShell or cmd, quick and full mode
  linux/             one POSIX sh script, quick and full mode
  baseline/          facts taken from the image to compare against; these are names from the
                     imaged machine, so ship only what a check actually compares
  SHA256SUMS
```

Scripts print a result line per check (`FOUND`, `NOT FOUND`, `CHECK` for needs
a human look, `SKIP` with the reason) and collect output into one archive.
There is no result word meaning clean. They are for a person to review and
run; this skill does not run them on any host.

When the stage is finished, mark it:
`intake.py stage --evidence E --done live-checks --artifact 05_report/live-checks/README.md`.
If no finding supports a check, the README says so and the stage is still
marked.

## Indicator file

```json
{
  "generated": "2026-01-01T00:00:00Z",
  "source_evidence": "<evidence set name>",
  "indicators": [
    {"type": "ip", "value": "203.0.113.7", "level": "confirmed",
     "context": "source of web shell requests",
     "evidence": "02_extract/files/d1p2/inetpub/logs/LogFiles/W3SVC1/u_ex260101.log:1182"}
  ]
}
```

Types: `ip`, `domain`, `url`, `file_name`, `file_path`, `sha256`, `account`,
`port`, `service`, `task`, `registry_key`, `process`, `string`. Each has a
level and a citation. Where the project has its own indicator format, write
that as well.

## What not to do

- Do not present a check as proving a machine clean. State what it cannot see,
  including that the host's own tools may be lying.
- Do not include commands that upload data anywhere.
- Do not ship a hash list of ordinary system files as "malicious".
- Do not derive checks from deleted-record paths marked untrustworthy.
