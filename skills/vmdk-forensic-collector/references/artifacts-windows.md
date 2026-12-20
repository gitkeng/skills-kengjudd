# Windows artifacts: judgement behind `windows.tsv`

Read this when applying `assets/artifacts/windows.tsv` to a Windows Server image, 2008 to 2025.
Server 2003 (`/Documents and Settings`, `*.evt` under `/Windows/System32/config`) is not covered
by any row.
The TSV says what to match; this file says what each group is for, what the patterns cannot
see, and how to read the times. Source ids in parentheses are defined in `sources.md`.

## Contents

1. [How the list is built](#1-how-the-list-is-built)
2. [What the patterns cannot see](#2-what-the-patterns-cannot-see)
3. [Categories: what each answers and what is commonly missed](#3-categories-what-each-answers-and-what-is-commonly-missed)
4. [Artifacts that live inside another artifact](#4-artifacts-that-live-inside-another-artifact)
5. [Timestamps and time zones](#5-timestamps-and-time-zones)
6. [Version differences](#6-version-differences)
7. [When a default is uncertain](#7-when-a-default-is-uncertain)
8. [Recognising roles from the listing](#8-recognising-roles-from-the-listing)
9. [Event ids worth knowing before the image is gone](#9-event-ids-worth-knowing-before-the-image-is-gone)

## 1. How the list is built

- Paths are relative to the volume: `C:\Windows\System32\config\SAM` is
  `/Windows/System32/config/SAM`. Matching is case-insensitive.
- **Patterns are drive-relative and the lists are applied to every NTFS volume as they are.**
  No mount prefix is involved: `D:\inetpub\wwwroot` is `/inetpub/wwwroot` on the data volume and
  matches the same row as on `C:`. What the lists cannot know is a path that was moved to a
  different **folder** (a relocated profile directory, a log directory set in configuration):
  for each configured path you find (section 4 and `artifacts-roles.md`) add an explicit
  pattern.
- **A few rows match by name on the whole volume** so that the commonest relocations and copies
  are caught without reading configuration first: event logs (`W-EVT-04`), user hives
  (`W-REG-18`), console history and transcripts (`W-PS-04`, `W-PS-05`), dump files
  (`W-CRED-06`, `W-CRED-07`), key material and credential stores (`W-KEY`), transfer-tool
  configuration (`W-XFIL-01`), application logs (`W-LOG`) and the executable hash
  (`W-HASH-06`). They are nets, all `HEURISTIC`; a file that
  was renamed as well as moved still needs an explicit pattern.
- Rows overlap on purpose: a specific row (`/Windows/System32/LogFiles/Sum/**`, P0) sits next to
  a catch-all (`/Windows/System32/LogFiles/**`, P1). When several rows match one entry, the
  highest priority wins (P0 > P1 > P2) and its `handling` applies; the class is `quarantine` if
  any matching row says so, else restricted if any says `secret=yes`; a `hash` row never
  overrides a `file` row.
- `/**/x` matches `x` at any depth, including directly under the volume root.
- P0 is never cut by size or budget. P1 rows carry `max_size` where one file can be huge; a file
  over the cap is listed in `SKIPPED.tsv`, never dropped silently.
- `kind=hash` rows record a SHA-256 without copying. They exist because reinstallable binaries
  were not worth the space in earlier rounds, yet once the image is gone a hash is the only way
  to compare a binary with the vendor's (`LOCAL-EXPERIENCE`).
- A row marked `HEURISTIC` is a guess at a path no opened source confirms. See `sources.md`.

## 2. What the patterns cannot see

These need the image itself and are gone for good after deletion (`NIST-800-86` §4.2.1: a
logical copy captures neither deleted files nor slack).

| Item | Why a glob cannot reach it | What to do |
|---|---|---|
| `$MFT`, `$LogFile`, `$Boot`, `$UsnJrnl:$J` | Metadata files and a named stream | `kind=raw` rows. Run them on **every** NTFS volume, not only the system volume; an earlier round nearly missed the journal of a second disk (`LOCAL-EXPERIENCE`). |
| `$I30` directory indexes and their slack | Not a file: `$INDEX_ROOT` and `$INDEX_ALLOCATION` attributes of each directory. They keep names, sizes, times and record numbers of files deleted from the directory (`VR-I30`). | Resident indexes travel inside `$MFT`. Non-resident index slack is not collected by any row; if deleted names in a specific directory matter, sweep that directory's index blocks before deletion. |
| Volume Shadow Copies | The catalog and store files hold only earlier versions of changed 16 KiB blocks; a snapshot can be rebuilt **only together with the current volume** (`LIBVSHADOW`). Copying the store files alone is useless. | **This skill does not read shadow copies.** The `vss-store` row (`W-FS-10`) copies the catalog and store files raw and does not parse them: no snapshot is enumerated, and the copies cannot be opened once the volume is gone. A manifest row for `W-FS-10` therefore means "stores copied", never "snapshots collected". To keep earlier versions of hives, logs and web roots, read each snapshot with another tool while the image exists and apply the same lists to that view; otherwise state the snapshots in the report as lost evidence. |
| Deduplicated files | On a volume with Data Deduplication (data volumes of file, transfer and backup servers; never the boot volume) an optimised file is a reparse point and its content is in the chunk store under `/System Volume Information` (`MS-DEDUP`). The file's own stream holds no data. | **This skill cannot rebuild deduplicated files.** `W-FS-15` (P0) takes the small settings and state files, whose presence is the warning sign; `W-FS-12` (P1, 2 GiB per file) copies the chunk-store containers so that a Windows host with the role, or a dedicated tool, could rebuild files later. The store can be most of the volume: when the budget or the cap cuts it, the honest outcome is to keep the image or copy the volume whole. A file extracted from such a volume with the right size and no content is not evidence of anything. Sub-folder names below `Dedup` are `HEURISTIC`. |
| Deleted records | A deleted MFT record's rebuilt path is not trustworthy when a parent's sequence number does not match (`path_ok=0`). | Pattern matches on deleted records go to `DELETED.tsv`. They are leads, not files. |
| Unallocated space, file slack | Not in any listing | Only a bounded keyword sweep can keep fragments. Record an empty sweep as empty, not as "not done" (`LOCAL-EXPERIENCE`). |
| Bytes beyond a stream's initialized size | Extraction zero-fills them | Two tools can legitimately produce different hashes for the same file; the manifest note says which reading was used. |
| Paths configured in the registry | Extra pagefiles, dump file, log directories, role data paths | Section 4. |

## 3. Categories: what each answers and what is commonly missed

**Event logs (`W-EVT`).** Logons, service installs, task creation, account changes, RDP sessions,
PowerShell script blocks, Defender detections. Take the whole folder, never a hand-picked list
(`KAPE`). The RDP, PowerShell and Sysmon channels are files in the same folder; check that the
ones in section 9 exist and note any that are missing or were cleared (event 1102). A channel
can be moved by its registry value `File`, and an operator or an intruder can export a log
before clearing it: `W-EVT-04` takes every `*.evtx` on every volume (`HEURISTIC`). Read the
channel paths from the SOFTWARE hive anyway; a relocated log with another extension is not
matched.

**Registry (`W-REG`).** The four system hives answer most persistence and configuration
questions. Always take the `.LOG1`/`.LOG2` files with a hive: changes not yet written into the
hive are only there. Commonly missed: the hives of service accounts
(`/Windows/ServiceProfiles/*/NTUSER.DAT`, `systemprofile`), which matter because application
pools and services run under them (`KAPE`); profiles of deleted accounts, whose folders remain
under `/Users`; and `UsrClass.dat`, which is not next to `NTUSER.DAT`. `SAM` is unusable without
`SYSTEM` (`LOCAL-EXPERIENCE`). `W-REG-18` matches both user-hive names anywhere, for a profile
directory moved off `/Users` (the `ProfilesDirectory` value in the SOFTWARE hive), for
`UsrClass.dat` of the service and system profiles, and for copies (`HEURISTIC`). `W-REG-05`
also takes the transaction-manager files (`{guid}.TM.blf`, `.TMContainer*.regtrans-ms`) that
sit beside the system hives.

**Execution (`W-EXE`, Amcache under `W-REG`).** Prefetch, Amcache, SRUM, scheduled tasks, the
WMI repository. SRUM and other ESE databases need the whole folder (logs and checkpoint), not
just the `.dat` (`KAPE`). Task files have no extension and sit in nested folders, so the rows
recurse. ShimCache, BAM/DAM, UserAssist and the Services key are not files: see section 4.
The .NET usage logs (`W-EXE-10`) are one small file per process that loaded the runtime, in
each profile including the system profile (`KAPE`): they show that a .NET tool ran even where
Prefetch is off.

**Persistence (`W-PER`, `W-BOOT`).** Startup folders (take contents, not names), BITS, group
policy scripts, SSH keys. OpenSSH for Windows keeps `administrators_authorized_keys` under
`/ProgramData/ssh`, away from the user profiles (`KAPE`). The BITS database is P0: it is small
and records both downloads and jobs that re-run a command. Custom application-shim databases
live under `/Windows/AppPatch/Custom` and its `Custom64` sub-folder (`KAPE`); the folder is
normally empty, so any content is a finding, and the registry keys that register a shim come
with the SOFTWARE hive. `W-BOOT-01` takes the boot configuration store from `/Boot` (`KAPE`),
which is on the system or the reserved partition; on a UEFI machine the store is on the EFI
partition, a filesystem this skill does not list.

**Filesystem metadata (`W-FS`).** The real `$MFT` is kept even when a full listing exists: the
listing has no resident data and standard tools want the file (`LOCAL-EXPERIENCE`). `$J` is
sparse; only allocated data is written. Recycle Bin `$I` files are tiny and say what was
deleted, by which SID and when; they exist on every volume. `W-FS-10` (shadow-copy stores) and
`W-FS-12`/`W-FS-15` (Data Deduplication) copy material this skill cannot interpret: read their
rows in section 2 before reporting either as collected.

**Memory on disk (`W-MEM`).** Pagefile, hibernation file, crash dumps. Large, and full of
credentials: restricted. Error reports are small and name the crashed process and its modules,
which is how an exploited worker process shows up.

**PowerShell (`W-PS`).** Console history is per user and also exists for the system profiles
(`KAPE`), which is where a service-context shell leaves it. Transcripts go wherever policy says,
so the row matches the file name anywhere on the volume.

**Remote access (`W-RDP`).** The RDP bitmap cache shows fragments of what was on screen during
**outbound** sessions from this host. The rows name a handful of third-party tools; the
catalogue has more than sixty (`KAPE`). Look in the listing and the Services key for any remote
tool you do not recognise and add its data directory. Tools keep two kinds of data: a
machine-wide folder (service logs, incoming sessions) and a per-profile folder (outbound
sessions, such as TeamViewer's `Connections.txt`). `W-RDP-11` takes the per-profile folders of
TeamViewer, AnyDesk and RustDesk in **any** profile (`ACQUIRE`, `KAPE`): a tool started by a
service or a web shell writes under the system or a service profile, not under `/Users`.
`W-RDP-12` and `W-RDP-14` add machine-wide folders (the ScreenConnect client and server paths
are sourced, the other names are guesses); `W-RDP-13` takes tunnelling-tool configuration
(`HEURISTIC`), which holds the tunnel account's token and is restricted.

**Exfiltration tools (`W-XFIL`).** Configuration of transfer clients says where data could
have gone and with which account: `rclone.conf` and `WinSCP.ini` by name anywhere, the
FileZilla client files per profile, the MEGA sync client folder (`KAPE` for all four). They
hold stored credentials: restricted. A tool run with its configuration on the command line
leaves no file; look for the command line in the event logs and console history instead.

**Download traces (`W-WEB`).** `CryptnetUrlCache` records what `certutil` and similar fetched,
including under the system profiles. Browser databases on a server usually reflect an
administrator or the attacker working interactively; SQLite files come with `-wal` and
`-journal` siblings (the trailing `*` in the pattern takes them). Newer Chromium releases keep
`Cookies` in a `Network` sub-folder of the profile; the rows match both places. `W-WEB-10`
takes the WinINet history and cache of the system and service profiles (`HEURISTIC`), which is
where a download made by a service account or a web-shell process is recorded.

Browser profiles are P1 and restricted as a whole, in any profile including service and system
profiles: `W-WEB-04` (Chrome) and `W-WEB-05` (Edge) take history and downloads (`History`),
cookies, saved logins (`Login Data`), autofill, bookmarks and preferences; `W-WEB-11` adds
`Local State` (it holds the wrapped key that protects the saved logins and cookies of that
installation) and the session files; `W-WEB-12` takes the same files of other Chromium-family
browsers (`HEURISTIC`); `W-WEB-06` takes a Firefox profile: `places.sqlite` (history and
downloads), cookies, form history, `logins.json` with `key4.db`, session files, preferences.
They answer two different questions. History and downloads: what an administrator or the
intruder fetched or opened from this server, and when. Saved logins and cookies: which web
consoles (hypervisor, firewall, hosting panel, mail) could be entered from this machine without
knowing a password, so which passwords and sessions must be reset. A saved login is encrypted
for the Windows account; the DPAPI master keys (`W-CRED-02`) and the hives are what make it
readable offline, which is also what the intruder had. A browser profile outside the default
location (portable browser, relocated profile) is matched by the login-store names in
`W-KEY-11` only: find the rest of that profile in the listing and add it with `--paths-file`.

**Network (`W-NET`).** `hosts`, the firewall log (often not enabled), HTTPERR, and User Access
Logging: per-day records of which user from which address used which role, kept for up to two
years. Take every file in the folder together (`MS-UAL`).

**Application logs (`W-LOG`).** No opened source lists the logs of software installed outside
the operating system, so two P1 nets take them by name on every NTFS volume (`HEURISTIC`):
any `*.log` file with its rotations (256 MiB per file), and the contents of any directory
named `log`, `logs` or `LogFiles` (1 GiB per file). They are the Windows counterpart of the
Linux `L-LOG-07` to `L-LOG-09` rows and are what saves the logs of a web server, database or
in-house application that stopped writing before the incident window. Two cautions. Database
engines name their transaction logs `*.log` too: on a mail server or any host with large
transaction-log sets, read the planned count and size for `W-LOG-01` in `extract.py plan`
before running, and treat those files as business data (`artifacts-roles.md` section 12).
And a net is not a substitute for reading the application's configuration: a log with another
extension in a folder with another name is still missed.

**Antivirus (`W-AV`).** Logs, detection history and the quarantine. Quarantined items are live
malware in a vendor container: their rows say `secret=quarantine`, which routes them to
`quarantine/`. Identify the installed product first; two generic rows try `Logs` and
`Quarantine` folders under `/ProgramData`, and a product that keeps its store elsewhere needs
an explicit pattern with the same class. Sourced rows exist for Trend Micro, Sophos and
SentinelOne logs (`KAPE`, `ACQUIRE`) and for the Trend Micro, Sophos and CrowdStrike
quarantine stores (`W-AV-16`, class `quarantine`). The rest of those products' data folders,
and the folders guessed for Kaspersky, CrowdStrike and Defender for Endpoint, are P1 and
capped per file, because they also hold signature and cache files of no evidential value.
What these logs answer is when the product first saw the intrusion, which is often earlier
than anyone noticed.

**Patch level (`W-UPD`).** Answers "was the exploited flaw patched at the time".

**Credential stores and credential dumps (`W-CRED`).** DPAPI master keys are useless without
the matching `SAM`/`SECURITY`/`SYSTEM` or the domain backup key. Credential Manager, Vault and
key-container rows are `HEURISTIC`; the per-profile rows (`W-CRED-02`, `W-CRED-03`,
`W-CRED-05`) cover user profiles and the service and system profiles
(`/Windows/ServiceProfiles/*`, `/Windows/System32/config/systemprofile`), because a service
that runs as a built-in account keeps its master keys and saved credentials there. A dump of the LSASS process is the usual way credentials
leave a server; `W-CRED-06` takes any file with `lsass` in its name and the extension `.dmp`
wherever it is (P0, compressed), and `W-CRED-07` any other dump file up to 2 GiB. Both are
name guesses: a dump saved under another name or extension is found only by the
incident-window check or by its size in the listing. `W-CRED-08` takes `/Windows/Panther` and
`/Windows/debug`: unattended-setup files that can hold an administrator password, and the
domain-join and Netlogon logs. Everything here is restricted.

**Key material and credential stores (`W-KEY`).** Fourteen rows, all `HEURISTIC`; the ones that
also carry `LOCAL-EXPERIENCE` name classes of files that were found on real machines by the
review of evidence sets and that no row had matched.

| Rows | What | Priority |
|---|---|---|
| `W-KEY-01` | Private keys and key stores by extension: `.pem`, `.key`, `.pfx`, `.p12`, `.p8`, `.pk8`, `.ppk`, `.jks`, `.keystore`, `.bcfks` | P1, 1 MiB |
| `W-KEY-02` | Armored OpenPGP keys and legacy PGP keyrings: `.asc`, `.skr`, `.pkr` | P1, 256 KiB |
| `W-KEY-03`, `W-KEY-04` | GnuPG home directories (`.gnupg`, `AppData/Roaming/gnupg`, `private-keys-v1.d`) and keyrings by name (`secring.gpg`, `pubring.kbx`, ...) | P0 |
| `W-KEY-05`, `W-KEY-06` | SSH private keys outside `.ssh`: default names (P0); custom names ending in `_rsa`, `_ed25519`, ... and password-manager databases (P1, 64 MiB) | P0 / P1 |
| `W-KEY-07`, `W-KEY-08` | Small files named after a passphrase, password, credential or secret | P1, 64 KiB |
| `W-KEY-09` | Administration password files of application servers and clients by name | P0 |
| `W-KEY-10` | Connection stores of database client tools by file name | P0 |
| `W-KEY-11` | Browser login stores and NSS key databases by name, outside the default profile location | P0 |
| `W-KEY-12`, `W-KEY-13` | Saved sessions of terminal, remote-desktop and transfer clients: by extension and by file name | P0 |
| `W-KEY-14` | The whole configuration folder of the common terminal and database client tools in any profile: the rest of the sessions, query history, logs | P1, 256 MiB |

Why they are collected: once an intruder could read the volume, every private key, keyring,
passphrase and stored password on it is exposed, and the response is to replace them. That work
needs an inventory: which keys (whose, for which partner or service), which passphrases were
stored next to the keys they unlock, which hosts and databases had a saved login. The evidence
set must hold that inventory after the image is gone; the listing alone gives names, not which
key is which. Everything here is `secret=yes` and lands in `restricted/`. Never copy a value
out of these files; refer to path and manifest row.

How the rows are built: they match by **name anywhere on the volume**, because key material
sits where the application was installed, not in a profile. A pattern of the form `/**/NAME`
is tested against the last path component only, so these rows stay cheap on a listing of tens
of millions of entries. Rows that name exact files are P0. Rows that match by extension or by a
word in the name are P1 with a small `max_size` (keys are small; a 300 MB file called
`backup.key` is not a key): a larger file goes to `SKIPPED.tsv` with `over-max-size` and is
still caught by the incident-window rule when it changed in the window. P1 can be cut by the
budget; read the plan, and do not run with a budget that cuts this category.

What they cannot see: a key under a neutral name or extension (`partner.dat`), a key inside an
archive, a password inside a configuration file or script (collect the application's
configuration through its role list or `--paths-file`), and credentials kept in the registry
or in a database. A row that selects nothing proves nothing: look at the listing for the
directories where the application keeps its keys.

The class does not depend on which rule selected a file. A key that the incident-window rule
or a staging row picks up is still restricted, because the key rows match its name; see
`artifacts-roles.md` section 2 for the rule and for what a re-run does to files extracted
earlier.

Notes on single rows. `W-KEY-02` does not take `.gpg` and `.pgp`: on a file-exchange server
those are the encrypted payloads, in very large numbers, and they are business data, not key
material; the keyrings are matched by name (`W-KEY-04`) and by folder (`W-KEY-03`). A session
file of a terminal client (`W-KEY-12`) can hold the saved password in a form that is trivially
reversible on the same machine; treat every host and account named in a session store as
needing a new password. PuTTY and WinSCP keep their sessions in the user's registry hive, which
`W-REG-12` collects. `W-KEY-14` is capped because the query-history log of a database client
can grow to gigabytes; when `SKIPPED.tsv` shows such a file as `over-max-size`, it records every
statement run from that client and is usually worth taking with `--paths-file`. `W-KEY-10` matches the generic names `connections.xml` and
`connections.json` wherever they are, so it also collects files of unrelated software: that is
accepted, they are small. Certificates without a private key (`.cer`, `.crt`, `.der`) have no
row: they are public.

**Staging (`W-TMP`).** `/Windows/Temp` and a volume-root `/Temp` held attacker tools, batch
files and command output in an earlier round (`LOCAL-EXPERIENCE`). The per-user rows are
guesses; the reliable net is the incident-window coverage check, which lists every live file
changed in the window that no row matched. Further guessed staging places: `/PerfLogs`, which
exists on every install (P0); the spool folders ordinary accounts can write to and `/Intel`
(P1, capped). `/Sysmon` is the default folder where Sysmon keeps copies of files it was told
to preserve on deletion; those copies can be the attacker's deleted tools, so the row routes
them to `quarantine/`. `/Recovery` has no copy row on purpose: it holds the recovery image,
and its executables are hashed like any others.

**Hashes (`W-HASH`).** Five rows hash executables and scripts in the system, program and
profile trees. `W-HASH-06` hashes a longer list of executable and script types on every
volume whatever the folder, so that a tool folder at a volume root or on a data volume is at
least recorded. A hash is not a copy: an attacker tool that must be kept is extracted with
`--paths-file ... --class quarantine`.

## 4. Artifacts that live inside another artifact

No row exists for these; they come with the hive or log that holds them. Read the configured
paths **before** deletion, because several point at files no default pattern matches.

| Artifact | Where | Source |
|---|---|---|
| ShimCache (`AppCompatCache`) | SYSTEM: `Control\Session Manager\AppCompatCache`. Written at shutdown. | `FA-WIN`, `HARRISON-EXEC` |
| BAM / DAM | SYSTEM: `Services\bam\State\UserSettings`, `Services\dam\...` | `FA-WIN` |
| Services | SYSTEM: `Services\*` (for example a remote-execution service left behind) | `FA-WIN`, `JPCERT-PSEXEC` |
| PortProxy relays | SYSTEM: `Services\PortProxy` | `FA-WIN` |
| Time zone of the host | SYSTEM: `Control\TimeZoneInformation` | `FA-WIN` |
| Last-access updates on or off | SYSTEM: `Control\FileSystem\NtfsDisableLastAccessUpdate` | `MS-FSUTIL` |
| Extra pagefiles, dump file, minidump directory | SYSTEM (`ExistingPageFiles`, `DumpFile`, `MinidumpDir`) | `KAPE` |
| HTTPERR directory | SYSTEM: `Services\HTTP\Parameters\ErrorLoggingDir` | `MS-HTTPERR` |
| Run, RunOnce, Winlogon | SOFTWARE and each `NTUSER.DAT` | `FA-WIN` |
| UserAssist, RDP client MRU, tool EULA keys | `NTUSER.DAT` | `JPCERT-RDP`, `JPCERT-PSEXEC` |
| Script block text (4104) | PowerShell operational event log | `MS-PS-LOG` |

## 5. Timestamps and time zones

1. **NTFS stores file times in UTC**, as 100 ns FILETIME values, unaffected by time zone or
   daylight saving (`MS-FILETIMES`). FAT stores local time.
2. **Two sets of times per file.** `$STANDARD_INFORMATION` is what tools normally show and can
   be changed from user mode; it is the usual timestomping target. `$FILE_NAME` is maintained
   by the kernel and normally changes only on create, move or rename. Both can be altered.
   Compare them (`ATTACK-T1070-006`). In the listing, `mtime/atime/ctime/crtime` are `$SI` and
   `fn_*` are `$FN`; `ctime` is the MFT-record change time, not creation. Using the USN journal,
   `$LogFile` and `$I30` as independent witnesses is this skill's inference, not a statement of
   the source.
3. **Last access is weak evidence.** NTFS may delay the on-disk update by up to an hour, and
   updates can be disabled (`MS-FILETIMES`, `MS-FSUTIL`). Read `NtfsDisableLastAccessUpdate`
   from the SYSTEM hive. The opened page documents only 0 (enabled) and 1 (disabled); other
   values and the per-release default are not sourced. Do not present an access time as proof of
   access unless updates were on.
4. **Times can be wrong.** Clocks drift, attackers change times, and a logical copy can alter
   creation times (`NIST-800-86` §4.2.3). The times that count are the ones in the listing and
   in `$MFT`, never those of the extracted copies.
5. **A record's MFT-change time moving does not mean its content changed.** In an earlier round
   hundreds of system binaries had `$SI` change times in the incident window with unchanged
   content times, caused by an installer and component clean-up. They were hashed, not copied
   (`LOCAL-EXPERIENCE`).
6. **Log time bases:**

| Log | Time base | Source |
|---|---|---|
| EVTX records | FILETIME, UTC | `LIBEVTX` (`MS-EVT-TIME` defines the field without naming a zone) |
| IIS, W3C Extended (default) | UTC, regardless of the roll-over setting, which only affects file naming | `MS-IIS-LOG` |
| IIS, format `IIS` | Local time | `MS-IIS-LOG` |
| IIS, format `NCSA` | Local time with UTC offset | `MS-IIS-LOG` |
| HTTPERR | Not stated by the opened page | `MS-HTTPERR` |
| Firewall log, SQL Server error log, UAL fields | Not sourced | none |

   Where the zone is not sourced, establish it from the image: find one event present in both
   that log and an EVTX channel and compare. Record the host time zone in `case.json`. When the
   incident window was given in local calendar days, widen it to cover both readings instead of
   guessing (`LOCAL-EXPERIENCE`).

## 6. Version differences

| Item | What changes | Source |
|---|---|---|
| Prefetch | Reported as disabled by default on Server | `HARRISON-EXEC` (secondary) |
| BAM / DAM | Introduced with Windows 10 1709; which Server releases populate it is not sourced | `HARRISON-EXEC` |
| PCA text files (`/Windows/appcompat/pca`) | Newest releases only (reported for Windows 11 22H2 and Server 2025) | `HARRISON-EXEC` |
| `RecentFileCache.bcf`, `Syscache.hve` | Older builds | `KAPE`, `ACQUIRE` |
| `RegBack` | May be empty on newer builds (seen only in a search result; not sourced) | none |
| User Access Logging | Enabled by default from Server 2012 | `MS-UAL` |
| BITS database | ESE database on newer builds, `qmgr*.dat` on older: take the folder | `KAPE` |
| Update log | ETL files under `/Windows/Logs/WindowsUpdate` on newer releases; a text log on older ones (path `HEURISTIC`) | `KAPE`, `LOCAL-EXPERIENCE` |
| `/Windows.old` | Present only after an in-place upgrade; holds the previous installation's logs and hives | `KAPE` |
| Chromium cookies | In the profile folder on older releases, in its `Network` sub-folder on newer ones (version boundary not sourced) | none |
| Data Deduplication | Available as a role from Server 2012, on data volumes only | `MS-DEDUP` (the release is from general knowledge, not from the page) |

## 7. When a default is uncertain

Check the image; do not assume. The listing and the hives answer most of these directly.

- **Prefetch.** Is `/Windows/Prefetch` populated, and over which dates? An empty folder on a
  server is the expected default and says nothing about execution.
- **Firewall log, transcripts, process-creation auditing, Sysmon.** All off by default or
  policy-dependent. Absence means "not configured" until shown otherwise.
- **Any configured path** (section 4, and role data paths). Read the configuration, then confirm
  the directory exists in the listing of the right volume.
- **Encrypted or compressed files.** An EFS file is extracted as raw encrypted data and flagged;
  a file compressed by the system-compression reparse mechanism is flagged, and its unnamed
  stream is not the content. Either is a `FAILED.tsv` entry until resolved, not a success.
- **A claim in a plan or ticket.** Verify it against the listing before acting on it. An earlier
  plan stated a folder was created days before the incident; the listing showed it was years
  old (`LOCAL-EXPERIENCE`).

## 8. Recognising roles from the listing

| Evidence in the listing | Role list |
|---|---|
| `/Windows/System32/inetsrv/config/applicationHost.config`, `/inetpub` | `role-iis` |
| `/Windows/NTDS/ntds.dit`, `/Windows/SYSVOL` | `role-domain-controller` |
| `/Windows/System32/CertLog` | certificate authority: rows in `role-domain-controller` |
| `/Program Files/Microsoft SQL Server/MSSQL*`, or `*.mdf` files anywhere | `role-mssql` |
| `/Program Files/Microsoft/Exchange Server`, `/ExchangeSetupLogs` | `role-exchange`, together with `role-iis` |
| `httpd.conf`, `nginx.conf`, `php.ini`, an `htdocs` folder, `/xampp`, `/wamp*`, `/Apache*`, `/nginx*` | `role-webserver-windows` (with `role-iis` when PHP runs under IIS) |
| `/ProgramData/MySQL`, `my.ini`, `/Program Files/PostgreSQL`, `postgresql.conf`, `pg_hba.conf` | `role-database-windows` |
| An `oraInventory` folder, `diag/rdbms`, `*.ora` files under `network/admin` | `role-oracle` |
| A service or install directory of an FTP/SFTP/managed-transfer product; `/ProgramData/ssh` | `role-file-transfer` |
| `server.xml`, `webapps`, `WEB-INF` directories, `*.war`, a Java runtime under `/Program Files` | `role-java-appserver` |

`role-webserver-linux` and `role-database-linux` never match an NTFS volume (their patterns are
case-sensitive Linux paths); use the `-windows` lists above. A machine usually has several
roles; apply every list that fits. The Services key in the SYSTEM
hive and the install paths in the SOFTWARE hive are the authoritative inventory; the listing is
the quick one. Anything installed outside `/Program Files` (a product directory at the volume
root is common) will not be found by name: look at the top-level directories of every volume.

## 9. Event ids worth knowing before the image is gone

Availability depends on audit policy; many settings are not configured by default (`MS-APPX-L`),
and process-creation, object-access and Sysmon events need extra settings (`JPCERT-RDP`,
`JPCERT-PSEXEC`). The ids matter here only to judge whether the collected logs can answer the
questions; analysis comes later.

| Log | Ids | Use | Source |
|---|---|---|---|
| Security | 1102, 4719 | Log cleared; audit policy changed | `MS-APPX-L` |
| Security | 4624, 4625, 4648, 4672 | Logon (type 3 network, type 10 RDP), failure, explicit credentials, privileges | `MS-APPX-L`, `JPCERT-RDP`, `JPCERT-PSEXEC` |
| Security | 4688, 4689 | Process created and exited (needs auditing) | `MS-APPX-L`, `JPCERT-PSEXEC` |
| Security | 4697, 4698, 4699, 4702 | Service install; task created, deleted, updated | `MS-APPX-L` |
| Security | 4720, 4722, 4724, 4738, 4728, 4732, 4756 | Account and group changes | `MS-APPX-L` |
| Security | 4768, 4769, 4771, 4776 | Kerberos and NTLM validation on a domain controller | `MS-APPX-L` |
| Security | 4778, 4779, 5140, 5145, 5156 | RDP reconnect and disconnect; share access; allowed connection | `MS-APPX-L`, `JPCERT-RDP`, `JPCERT-PSEXEC` |
| System | 7045, 7036 | Service installed; service state change | `JPCERT-PSEXEC` |
| TerminalServices-RemoteConnectionManager | 1149, 261 | RDP authentication succeeded; listener received a connection | `JPCERT-RDP` |
| TerminalServices-LocalSessionManager | 21, 24, 25 | Session logon, disconnect, reconnect | `JPCERT-RDP` |
| TerminalServices-RDPClient | 1024, 1025, 1026, 1029 | Outbound RDP from this host | `JPCERT-RDP` |
| PowerShell operational | 4104 | Script block text | `MS-PS-LOG` |
| Sysmon (if installed) | 1, 3, 11, 12, 13 | Process, network, file create, registry | `JPCERT-PSEXEC`, `JPCERT-RDP` |

Web-shell behaviour to keep the evidence for (`ATTACK-T1505-003`, `NSA-WEBSHELL`): new or
changed files in web directories, the web worker process spawning shells or script
interpreters, rarely requested URIs answered with success to few clients, and differences
against a known-good copy of the application.
