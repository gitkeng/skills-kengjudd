# Windows hosts

Loaded at steps 3, 6 and 8 when the audited host runs Windows. Contents: requirements · intake
answers · what a run leaves behind · what security products may do · what differs from Linux ·
releases · what is collected · what the steps read · what the kit never runs.

## Requirements on the host

- Windows PowerShell 4.0 or later in full language mode, 64-bit, opened with "Run as
  administrator". Nothing is installed and no module is loaded from outside the system folder.
- A local fixed disk with free space. The work folder is `C:\lha` unless the owner names
  another one: one new folder at the root of a disk, open to administrators and the system only.
- The host's own policy decides whether scripts may run. The card starts the collector with
  `-ExecutionPolicy RemoteSigned`, for that one process. If a policy still forbids it, stop:
  change no policy. Where PowerShell is restricted (AppLocker, WDAC) only the hand-typed list is left.
- A domain controller gives no list of accounts: that step ends `refused (role)`.

## Intake answers that differ

| Key | On Windows |
|---|---|
| `os-family` | `windows`; record it first, the other answers are checked by it |
| `privilege-path` | `elevated` |
| `collection-account` | a local name, or `DOMAIN\name` |
| `account-home` | `C:\Users\name` unless said otherwise |
| `work-directory` | `C:\lha`, or another new folder at the root of a disk |
| `declared-audit-halt` | whether the host stops when it cannot write its Security log |
| `channel-in`, `channel-back` | `remote-session-copy` for copy and paste in Remote Desktop; ask whether it encrypts |

## What a run leaves behind

- The staging folder, the work folder and the copy of the archive, until the visit is closed.
- Logon events of the operator, and session files of Remote Desktop.
- Events of PowerShell and WMI. Where script logging is on, the text of the collector itself
  stands in the PowerShell log and pushes out older records: the probe copies that log first.
- Prefetch and similar records of `powershell.exe`, `auditpol.exe` and `wevtutil.exe`.
- Access times of files that were read, where the volume keeps them.

`STEPS.tsv` and `RUNINFO.txt` in the bundle say what ran and when. A line `side effect:` names
a service or driver that started during the run; Windows starts some by itself.

## What security products may do

A script that reads every command line, all services and the Security log looks like an
intrusion. The monitoring team gets the declaration sheet before the run. If the product stops
the script or cuts the host off: stop, report it, switch nothing off.

## What differs from the Linux kit

- The collector packs by itself. `--withhold`, `--pack-later`, `--retrieve admin` and
  `--retrieve stream` are refused.
- A field fix changes only the inside of a step and the time limits (`packages.md`, Field fixes).
- A named file or folder is read with the template `win-path`: times, owner, rights and hash,
  never the content. Give the path by reference:
  `[{"template": "win-path", "serves": "T-004", "refs": {"path": {"entry": "CH-01"}}}]`
- Events, changed files and web requests are read from the start of the incident window on, one
  month wider. The day stands on the sheet under C8. Where the user answered `probe-c8` with no,
  the kit's default is used, and a step that looked back too short a time counts as partial.
- What Windows brings by the hundred (services, drivers and tasks that start from its own
  folders) is one question with its members: `facts.py show grouped`. A service, task or key
  that starts something else is a question of its own.
- The audit policy is read by its ids. A setting printed in a language this kit does not know
  is `unknown`, never yes.
- Processes that Windows protects show no program file. For one that holds a service the file
  comes from the service manager.

## Releases

The whole path of three visits was run on a Windows 11 virtual machine (arm64), with and without
IIS, as the system account; the probe also as an ordinary local administrator. On one Windows
Server 2022 test server (x86_64) with IIS and without Defender an administrator ran the
probe and the full round over remote desktop. No other server release and no domain member has been seen: there the first package is DRAFT (C7).

Two things that server taught: opening the work folder in File Explorer adds the account to its
access list, and the run then refuses with `FAILED: place`; make the folder again with the lines
of the card. A window closed after the run takes the `MANIFEST` line with it, and custody keeps a gap.

<!-- printed by lint_kit.py --print-lists --windows; do not edit below this line -->

### What is collected

| Category | What | This release | Not collected |
|---|---|---|---|
| B-01 | record of the run itself | yes | - |
| B-02 | clock and time synchronisation | yes | - |
| B-03 | identity of the machine | yes | - |
| B-04 | tools the collector used | no | programs of the host the collector relied on are not compared |
| B-05 | audit policy (what the Security log records) | part | what a domain policy will set at its next refresh |
| B-06 | open ports | yes | - |
| B-07 | programs behind the open ports | yes | - |
| B-08 | current TCP connections with the program behind them | yes | - |
| B-09 | named pipes and raw sockets | no | named pipes and raw sockets are not read |
| B-10 | logon sessions | yes | - |
| B-11 | logon events: Security log and Remote Desktop | yes | - |
| B-12 | running processes | yes | - |
| B-13 | command lines of processes | yes | - |
| B-14 | program file of each process, with hash and version | part | digital signatures; the file of a protected process |
| B-15 | processes whose program file is not there | yes | - |
| B-16 | environment of processes | no | the environment of processes is not read |
| B-17 | memory maps of processes | no | memory maps are not read |
| B-18 | files that processes hold open | no | open files are not read |
| B-19 | drivers and whether they run | yes | - |
| B-20 | volumes and mapped drives | part | mapped drives of other users |
| B-21 | routes and neighbours | yes | - |
| B-22 | name-resolution cache | yes | - |
| B-23 | temporary, public and download folders | yes | - |
| B-24 | kernel messages | no | not read as such; the System log holds part of it |
| B-25 | tracing sessions | no | tracing sessions are not read |
| B-26 | exploit-protection settings | no | exploit-protection settings are not read |
| B-27 | Windows Firewall as it runs: profiles and rules | yes | - |
| B-28 | network address translation and port proxies | no | only port proxies are read |
| B-29 | firewall rules as they are stored, local and from policy | yes | - |
| B-30 | state of the firewall profiles and their services | yes | - |
| B-31 | files changed in the incident window | yes | - |
| B-32 | owner, rights, times and hash of named files | yes | - |
| B-33 | files that raise rights by themselves | no | no such search is made |
| B-34 | alternate data streams | no | alternate data streams are not read |
| B-35 | system program folders as a whole | no | only files changed in the window are listed, in a full baseline |
| B-36 | folders of earlier visits | no | not looked for; the collector refuses a folder that exists |
| B-37 | identity of the disks | part | the volume serial only |
| B-38 | local accounts and groups | yes | - |
| B-39 | age of local passwords, and accounts that are disabled | yes | - |
| B-40 | administrative rights: group members and UAC settings | part | user rights assignments of the security policy |
| B-41 | SSH keys that are accepted (where OpenSSH is installed) | yes | - |
| B-42 | private keys and credential stores | no | private keys and credential stores are not listed |
| B-43 | remote access: Remote Desktop, WinRM, SMB, SSH server | part | listeners of WinRM in detail |
| B-44 | logon security packages (LSA) and credential protection | yes | - |
| B-45 | PowerShell command histories | yes | - |
| B-46 | scheduled tasks | yes | - |
| B-47 | services | yes | - |
| B-48 | programs that start at logon (Run keys and Startup folders) | part | start-up keys of users who were not logged on |
| B-49 | WMI event subscriptions | yes | - |
| B-50 | logon shell, Winlogon and command-processor settings | yes | - |
| B-51 | libraries loaded into every program (AppInit, AppCert) | yes | - |
| B-52 | drivers that are installed | yes | - |
| B-53 | other hooks: debuggers of programs, print monitors, netsh helpers, time providers, logon-screen programs | yes | - |
| B-54 | hosts file, shared folders and trusted root certificates | part | share permissions and proxy settings |
| B-55 | Microsoft Defender and other antivirus: state, exclusions, detections | part | settings of products other than Microsoft Defender |
| B-56 | logging settings: PowerShell logging, command lines in process events, forwarding | yes | - |
| B-57 | logon policy and time settings | yes | - |
| B-58 | shadow copies | part | asked for only where the shadow-copy service runs already |
| B-59 | pending restart | yes | - |
| B-60 | Windows updates and installed programs | part | programs installed for one user only |
| B-61 | when updates were installed | part | removals and failed installations |
| B-62 | check of system files against Windows | no | system files are not compared with Windows' own copies |
| B-63 | list of event logs | yes | - |
| B-64 | oldest and newest record of each log | part | archived logs are listed and not read |
| B-65 | event logs: accounts, services, tasks, cleared logs | part | events outside the listed ids; whole logs come only with a probe |
| B-66 | PowerShell script records | part | empty where PowerShell script logging is off |
| B-67 | how far the logs reach back | yes | - |
| B-68 | running IIS worker processes and what they started | yes | - |
| B-69 | IIS settings: sites, pools, bindings, and what each web.config loads | yes | - |
| B-70 | web roots of IIS: scripts and programs with their hash | yes | - |
| B-71 | IIS logs: the files, and which pages were asked for, how often and from where | yes | - |
| B-72 | IIS modules, filters and handlers | yes | - |
| B-73 | container runtimes | no | container runtimes are not examined |
| B-74 | sockets in other network namespaces | no | sockets inside containers are not read |
| B-75 | containers in detail | no | containers are not examined |
| B-76 | virtualisation facts | yes | - |
| B-77 | cross-checks of two views | yes | - |
| B-78 | raw-disk read | no | the file is not read from the raw disk |

### Programs the kit can start

| Template | Program | Data class | Consent | Heavy | Beyond a read |
|---|---|---|---|---|---|
| win-ident | inside PowerShell | general | none | no | asks a daemon |
| win-clock | inside PowerShell | config | none | no | asks a daemon |
| win-audit | auditpol.exe | config | none | no | - |
| win-net | inside PowerShell | general | none | no | asks a daemon |
| win-session | inside PowerShell | general | none | no | asks a daemon; leaves the host |
| win-proc | inside PowerShell | cmdline | none | no | asks a daemon; opens processes; a security product may act |
| win-prochash | inside PowerShell | general | none | host | asks a daemon; opens processes; a security product may act |
| win-svc | inside PowerShell | cmdline | none | no | asks a daemon |
| win-driver | inside PowerShell | general | none | no | asks a daemon |
| win-acct | inside PowerShell | access | none | no | asks a daemon; leaves the host |
| win-reg | inside PowerShell | persistence | none | no | - |
| win-task | inside PowerShell | cmdline | none | no | asks a daemon |
| win-wmi | inside PowerShell | cmdline | none | no | asks a daemon; enters a log |
| win-fw | inside PowerShell | config | none | no | asks a daemon |
| win-defender | inside PowerShell | config | none | no | asks a daemon |
| win-hotfix | inside PowerShell | general | none | no | asks a daemon |
| win-program | inside PowerShell | general | none | no | - |
| win-volume | inside PowerShell | general | none | no | asks a daemon |
| win-share | inside PowerShell | general | none | no | asks a daemon |
| win-resolve | inside PowerShell | general | none | no | asks a daemon |
| win-route | inside PowerShell | general | none | no | asks a daemon |
| win-hosts | inside PowerShell | config | none | no | - |
| win-temp | inside PowerShell | general | none | no | a security product may act |
| win-history | inside PowerShell | history | none | no | a security product may act |
| win-sshkey | inside PowerShell | general | none | no | a security product may act |
| win-log | inside PowerShell | general | none | no | asks a daemon |
| win-event | inside PowerShell | log | none | host | asks a daemon |
| win-changed | inside PowerShell | general | none | host | a security product may act |
| win-iis | inside PowerShell | log | none | host | a security product may act |
| win-path | inside PowerShell | general | none | no | a security product may act |
| win-export | wevtutil.exe | log | none | no | asks a daemon |
| win-self | inside PowerShell | general | none | no | - |

### What the kit never runs

| Id | Never | Because |
|---|---|---|
| n-win32-product | Win32_Product | reconfigures every installed product |
| n-module-list | tasklist /m, Process.Modules, netstat -b | opens every process, the security subsystem's included |
| n-hive | reg save, reg export, reg load | copies secrets or changes a hive |
| n-vss-writers | vssadmin list writers | wakes every writer |
| n-servicing | dism /online, Get-WindowsOptionalFeature | starts the servicing stack |
| n-policy | gpupdate, gpresult, nltest | asks domain controllers |
| n-log-clear | wevtutil cl, Clear-EventLog | destroys evidence |
| n-wipe | cipher /w, sdelete | destroys recoverable evidence |
| n-method | Invoke-CimMethod, Invoke-WmiMethod | a method can change state |
| n-encoded | -EncodedCommand, Invoke-Expression, Add-Type | what security products react to |
| n-iis-secret | appcmd list apppool /text:*, aspnet_regiis | prints or decrypts passwords |
| n-scan | sfc, chkdsk, Start-MpScan | repairs or loads the host |
