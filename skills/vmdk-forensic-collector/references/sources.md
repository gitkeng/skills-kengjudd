# Source register

Every row in `assets/artifacts/*.tsv` names one or more ids from this file in its `sources`
column. An id listed under "Used" was opened and read during the research for this skill.
Nothing in the artifact lists rests on a source from the "Not used" list.

Access date for every URL: **2026-12-20**. Sources change; when a fact matters to a decision,
open the source again rather than trusting this register.

## Contents

1. [Pseudo-sources](#1-pseudo-sources)
2. [Used: collection tools and artifact catalogues](#2-used-collection-tools-and-artifact-catalogues)
3. [Used: Windows documentation](#3-used-windows-documentation)
4. [Used: Linux documentation](#4-used-linux-documentation)
5. [Used: attack technique and detection references](#5-used-attack-technique-and-detection-references)
6. [Used: application servers and databases](#6-used-application-servers-and-databases)
7. [Used: filesystems, disk formats, evidence handling](#7-used-filesystems-disk-formats-evidence-handling)
8. [Not used: could not be opened or returned no content](#8-not-used-could-not-be-opened-or-returned-no-content)
9. [Where sources disagree, and what this skill follows](#9-where-sources-disagree-and-what-this-skill-follows)
10. [Known gaps](#10-known-gaps)

## 1. Pseudo-sources

| Id | Definition |
|---|---|
| `LOCAL-EXPERIENCE` | A lesson from practice: from earlier manual extractions done before this skill existed, or from the review of evidence sets this skill produced from real machines (a class of files that was on the machine, mattered, and that no row had matched). An artifact that turned out to matter, or a handling rule learned from a mistake. There is no URL. It records that the item was needed in practice, not that a publication recommends it. |
| `HEURISTIC` | A pattern guess. No opened source gives this path or file name. The row exists because the category is important and a plausible pattern is better than nothing, but a match proves nothing about completeness and an empty result proves nothing about absence. Wherever a row carries `HEURISTIC`, find the real location from the image (configuration files, registry, the listing itself) and add an explicit pattern for it. |

A row that carries `HEURISTIC` together with a real id means: the category or the directory is
sourced, the exact name or extension is the guess.

## 2. Used: collection tools and artifact catalogues

| Id | Name | URL | Used for | Opened |
|---|---|---|---|---|
| `KAPE` | KapeFiles individual targets (`.tkape`): EventLogs, RegistryHivesSystem, RegistryHivesUser, RegistryHivesOther, EvidenceOfExecution, FileSystem, CombinedLogs, RemoteAdmin, ServerTriage, WebServers, $MFT, $J, $LogFile, $SDS, $Boot, $T, Amcache, Prefetch, SRUM, SUM, WBEM, ScheduledTasks, PowerShellConsole, PowerShellTranscripts, RDPCache, RDPLogs, RecycleBin_InfoFiles, MemoryFiles, WER, WindowsFirewall, HostsFile, WindowsDefender, WindowsUpdate, BITS, IISLogFiles, IISConfiguration, MSSQLErrorLog, ActiveDirectoryNTDS, ActiveDirectorySysvol, WindowsServerDNSAndDHCP, CertUtil, FileZillaServer, OpenSSHServer, StartupFolders, LogFiles, LNKFilesAndJumpLists, BCD, SDB, NETCLRUsageLogs, ExchangeClientAccess, ExchangeTransport, ExchangeSetupLog, ExchangeCve-2021-26855, Exchange (compound), RcloneConf, WinSCP, FileZillaClient, Megasync, RustDesk, ScreenConnect, TeamViewerLogs, TrendMicro, Sophos, SentinelOne, ApacheAccessLog, NGINXLogs | https://raw.githubusercontent.com/EricZimmerman/KapeFiles/master/Targets/ (plus `Windows/`, `Compound/`, `Logs/`, `Apps/`, `Antivirus/` and the target name) | Exact Windows paths and file masks | Yes, each target listed |
| `KAPE-SANS` | KapeFiles `!SANS_Triage.tkape` (v1.6) | https://raw.githubusercontent.com/EricZimmerman/KapeFiles/master/Targets/Compound/!SANS_Triage.tkape | Which target sets a triage includes or comments out | Yes (summarised by the fetch tool, not verbatim) |
| `KAPE-TRIAGE` | KapeFiles `KapeTriage.tkape` (v4.2) | https://raw.githubusercontent.com/EricZimmerman/KapeFiles/master/Targets/Compound/KapeTriage.tkape | Included target list | Yes |
| `KAPE-TREE` | KapeFiles repository tree | https://api.github.com/repos/EricZimmerman/KapeFiles/git/trees/master?recursive=1 | Existence and names of targets | Yes (middle part only partially listed) |
| `VR-TRIAGE` | Velociraptor triage site, `Windows.Triage.Targets` | https://triage.velocidex.com/docs/windows.triage.targets/ | Meta-targets, shadow-copy and NTFS accessor behaviour | Yes (first 100k of 103k characters) |
| `VR-BLOG` | Velociraptor blog, "Adaptive Collections with Velociraptor" (2025-09-28) | https://docs.velociraptor.app/blog/2025/2025-09-28-adaptive-collections/ | Status of the triage artifacts | Yes |
| `VR-I30` | Velociraptor `Windows.NTFS.I30` | https://docs.velociraptor.app/artifact_references/pages/windows.ntfs.i30/ | `$I30` index slack | Yes |
| `VR-LINUX` | Velociraptor Linux artifact definitions (17 YAML files) | https://github.com/Velocidex/velociraptor/tree/master/artifacts/definitions/Linux | Default Linux globs | Yes |
| `ACQUIRE` | Fox-IT Dissect `acquire`, `acquire/acquire.py` (main) | https://raw.githubusercontent.com/fox-it/acquire/main/acquire/acquire.py | Windows and Linux module paths and profiles | Yes |
| `FA-WIN` | ForensicArtifacts `artifacts/data/windows.yaml` | https://raw.githubusercontent.com/ForensicArtifacts/artifacts/main/artifacts/data/windows.yaml | Registry key paths and file paths | Yes |
| `FA-LINUX` | ForensicArtifacts `artifacts/data/linux.yaml` | https://raw.githubusercontent.com/ForensicArtifacts/artifacts/main/artifacts/data/linux.yaml | Linux paths | Yes |
| `UAC` | UAC (tclahr/uac) artifact definitions and profiles, `main` | https://github.com/tclahr/uac | Linux paths, size caps, offline profiles, hashing rules | Yes (tree, 3 profiles, 56 artifact files) |
| `DISSECT-TARGETS` | Dissect, "Supported targets" | https://docs.dissect.tools/en/latest/supported-targets.html | Containers, volumes, filesystems, container child targets | Yes |
| `DISSECT-VMDK-SRC` | Dissect source `dissect/hypervisor/disk/vmdk.py` | https://raw.githubusercontent.com/fox-it/dissect.hypervisor/main/dissect/hypervisor/disk/vmdk.py | VMDK handling | Yes |

## 3. Used: Windows documentation

| Id | Name | URL | Used for | Opened |
|---|---|---|---|---|
| `MS-FILETIMES` | Microsoft Learn, "File Times" | https://learn.microsoft.com/en-us/windows/win32/sysinfo/file-times | NTFS times are UTC; last-access delay | Yes |
| `MS-FSUTIL` | Microsoft Learn, `fsutil behavior` | https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/fsutil-behavior | `NtfsDisableLastAccessUpdate` | Yes |
| `MS-UAL` | Microsoft Learn, "Manage User Access Logging" | https://learn.microsoft.com/en-us/windows-server/administration/user-access-logging/manage-user-access-logging | UAL location, retention, sizes | Yes |
| `MS-IIS-LOG` | Microsoft Learn, IIS `<logFile>` site defaults | https://learn.microsoft.com/en-us/iis/configuration/system.applicationhost/sites/sitedefaults/logfile/ | IIS log directory, formats, time zone | Yes |
| `MS-IIS-HIST` | Microsoft Learn, IIS `<configHistory>` | https://learn.microsoft.com/en-us/iis/configuration/system.applicationHost/configHistory | `inetpub\history` | Yes |
| `MS-HTTPERR` | Microsoft Learn, "Configuring HTTP Server API Error Logging" | https://learn.microsoft.com/en-us/windows/win32/http/configuring-http-server-api-error-logging | HTTPERR location and registry value | Yes |
| `MS-APPX-L` | Microsoft Learn, "Appendix L: Events to Monitor" | https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/plan/appendix-l--events-to-monitor | Security event ids | Yes |
| `MS-PS-LOG` | Microsoft Learn, `about_Logging_Windows` | https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_logging_windows | Script block logging (4104) | Yes |
| `MS-SQL-TRACE` | Microsoft Learn, "default trace enabled" | https://learn.microsoft.com/en-us/sql/database-engine/configure-windows/default-trace-enabled-server-configuration-option | SQL Server default trace | Yes |
| `MS-SQL-LOG` | Microsoft Learn, "View Offline Log Files" | https://learn.microsoft.com/en-us/sql/relational-databases/logs/view-offline-log-files | SQL Server error-log folder | Yes |
| `MS-CERTDIR` | Microsoft Learn, "Certificate Directory" | https://learn.microsoft.com/en-us/windows/win32/seccertenroll/about-certificate-directory | AD CS database location | Yes |
| `MS-EVT-TIME` | Microsoft Learn, `TimeCreated` element | https://learn.microsoft.com/en-us/windows/win32/wes/eventschema-timecreated-systempropertiestype-element | Event time field | Yes (does not state the time zone) |
| `MS-ASPNET-TEMP` | Microsoft Tech Community, "Customizing Temporary File Paths in ASP.NET Applications" (2025-09-02) | https://techcommunity.microsoft.com/blog/iis-support-blog/customizing-temporary-file-paths-in-asp-net-applications/4411172 | Temporary ASP.NET Files | Yes |
| `MS-DEDUP` | Microsoft Learn, "Understanding Data Deduplication" | https://learn.microsoft.com/en-us/windows-server/storage/data-deduplication/understand | An optimised file's stream is replaced by a reparse point; the chunk store is a series of container files in the System Volume Information folder | Yes (the sub-folder names under that folder are not on the page) |
| `LIBEVTX` | libyal `libevtx`, EVTX format specification | https://raw.githubusercontent.com/libyal/libevtx/main/documentation/Windows%20XML%20Event%20Log%20(EVTX).asciidoc | EVTX timestamps are FILETIME UTC | Yes |
| `LIBVSHADOW` | libyal `libvshadow`, VSS format specification | https://raw.githubusercontent.com/libyal/libvshadow/main/documentation/Volume%20Shadow%20Snapshot%20(VSS)%20format.asciidoc | Shadow-copy catalog and stores; dependency on the current volume | Yes |
| `HARRISON-EXEC` | A. Harrison, "Available Artifacts - Evidence of Execution" (2018, updated 2024-12-04) | https://blog.1234n6.com/available-artifacts-evidence-of-execution/?m=1 | Prefetch default on Server, BAM, PCA (secondary source) | Yes (prose only; the per-version table is an image) |

## 4. Used: Linux documentation

| Id | Name | URL | Used for | Opened |
|---|---|---|---|---|
| `RH9-AUDIT` | Red Hat, RHEL 9 Security hardening, "Auditing the system" | https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/9/html/security_hardening/auditing-the-system_security-hardening | auditd paths, record format | Yes |
| `RH9-LOGS` | Red Hat, RHEL 9 "Troubleshooting problems using log files" | https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/9/html/configuring_basic_system_settings/assembly_troubleshooting-problems-using-log-files_configuring-basic-system-settings | Roles of files under `/var/log` | Yes |
| `RH6-LOGS` | Red Hat, RHEL 6 Deployment Guide, "Viewing and Managing Log Files" | https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/6/html/deployment_guide/ch-viewing_and_managing_log_files | rsyslog on RHEL 6 | Yes |
| `RH6-AUDIT` | Red Hat, RHEL 6 Security Guide, "Understanding Audit Log Files" | https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/6/html/security_guide/sec-understanding_audit_log_files | Audit log default path on RHEL 6 | Yes |
| `MAN-UTMP` | utmp(5) | https://man7.org/linux/man-pages/man5/utmp.5.html | wtmp and utmp format | Yes |
| `MAN-LASTLOG` | lastlog(8) | https://man7.org/linux/man-pages/man8/lastlog.8.html | lastlog is sparse | Yes |
| `MAN-LASTLOG2` | lastlog2(8) | https://man7.org/linux/man-pages/man8/lastlog2.8.html | lastlog2 database path `/var/lib/lastlog/lastlog2.db` | Yes |
| `MAN-LOGROTATE` | logrotate(8) | https://man7.org/linux/man-pages/man8/logrotate.8.html | Default state file `/var/lib/logrotate.status` | Yes (the Debian location under `/var/lib/logrotate/` is not on the page) |
| `MAN-JOURNALD` | journald.conf(5) | https://man7.org/linux/man-pages/man5/journald.conf.5.html | Journal storage locations | Yes |
| `MAN-LDSO` | ld.so(8) | https://man7.org/linux/man-pages/man8/ld.so.8.html | Preload and cache files | Yes |
| `MAN-SHADOW` | shadow(5) | https://man7.org/linux/man-pages/man5/shadow.5.html | `shadow-` backup, fields | Yes |
| `MAN-CAPS` | capabilities(7) | https://man7.org/linux/man-pages/man7/capabilities.7.html | File capabilities live in an extended attribute | Yes |
| `MAN-COREDUMP` | systemd-coredump(8) | https://man7.org/linux/man-pages/man8/systemd-coredump.8.html | Core dump location and lifetime | Yes |
| `MAN-RPM` | rpm(8) | https://man7.org/linux/man-pages/man8/rpm.8.html | Verify semantics | Yes (database path is not on the page) |
| `MAN-DNFCONF` | dnf.conf reference (served at the yum.conf(5) URL) | https://man7.org/linux/man-pages/man5/yum.conf.5.html | DNF `logdir`, `persistdir` | Yes (it is the DNF page, not yum's) |
| `MAN-SUDOERS` | sudoers(5) | https://man7.org/linux/man-pages/man5/sudoers.5.html | Policy file, default logging | Partly (FILES section not reached) |
| `MAN-MOUNT` | mount(8) | https://man7.org/linux/man-pages/man8/mount.8.html | A read-only mount can still write | Yes (first 100,000 characters) |
| `MAN-EXT4` | ext4(5) | https://man7.org/linux/man-pages/man5/ext4.5.html | ext3 and ext4 mount options (`noload`, `norecovery`) | Yes |
| `MAN-XFS` | xfs(5) | https://man7.org/linux/man-pages/man5/xfs.5.html | XFS mount options | Yes |

## 5. Used: attack technique and detection references

| Id | Name | URL | Used for | Opened |
|---|---|---|---|---|
| `ATTACK-T1505-003` | MITRE ATT&CK T1505.003 Web Shell | https://attack.mitre.org/techniques/T1505/003/ | Technique and detection | Yes |
| `ATTACK-T1070-006` | MITRE ATT&CK T1070.006 Timestomp | https://attack.mitre.org/techniques/T1070/006/ | `$SI` versus `$FN` | Yes |
| `ATTACK-LINUX` | MITRE ATT&CK Linux matrix | https://attack.mitre.org/matrices/enterprise/linux/ | Technique ids in the Linux lists | Yes (matrix page only; technique pages not opened one by one) |
| `ATTACK-T1685-006` | MITRE ATT&CK T1685.006 Clear Linux or Mac System Logs | https://attack.mitre.org/techniques/T1685/006/ | Log paths; id confirmation | Yes |
| `NSA-WEBSHELL` | NSA `nsacyber/Mitigating-Web-Shells` README | https://github.com/nsacyber/Mitigating-Web-Shells | Web-shell detection by known-good comparison; default IIS paths | Yes |
| `JPCERT-IDX` | JPCERT/CC Tool Analysis Result Sheet, index | https://jpcertcc.github.io/ToolAnalysisResultSheet/ | Tool list | Yes |
| `JPCERT-RDP` | JPCERT/CC result sheet, RDP (`mstsc`) | https://jpcertcc.github.io/ToolAnalysisResultSheet/details/mstsc.htm | RDP event ids, registry and file evidence | Yes |
| `JPCERT-PSEXEC` | JPCERT/CC result sheet, PsExec | https://jpcertcc.github.io/ToolAnalysisResultSheet/details/PsExec.htm | PsExec event ids and artifacts | Yes |
| `JPCERT-REPORT` | JPCERT/CC "Detecting Lateral Movement through Tracking Event Logs", landing page | https://www.jpcert.or.jp/english/pub/sr/ir_research.html | Report scope | Landing page only; the PDF was not opened |

## 6. Used: application servers and databases

| Id | Name | URL | Used for | Opened |
|---|---|---|---|---|
| `TOMCAT-VALVE` | Apache Tomcat 9, "The Valve Component" | https://tomcat.apache.org/tomcat-9.0-doc/config/valve.html | Access-log valve defaults | Yes (first 100k characters) |
| `APACHE-LOGS` | Apache HTTP Server 2.4, "Log Files" | https://httpd.apache.org/docs/2.4/logs.html | Web log formats and cautions | Yes |
| `NGINX-LOG` | nginx `ngx_http_log_module` | https://nginx.org/en/docs/http/ngx_http_log_module.html | Web log defaults | Yes |
| `MYSQL-LOGS` | MySQL 8.4 Reference Manual, "Server Logs" | https://dev.mysql.com/doc/refman/8.4/en/server-logs.html | Database logs and their default location | Yes |
| `PG-LOGS` | PostgreSQL, "Error Reporting and Logging" | https://www.postgresql.org/docs/current/runtime-config-logging.html | Database log directory and file name | Yes |

## 7. Used: filesystems, disk formats, evidence handling

| Id | Name | URL | Used for | Opened |
|---|---|---|---|---|
| `NIST-800-86` | NIST SP 800-86 | https://nvlpubs.nist.gov/nistpubs/Legacy/SP/nistspecialpublication800-86.pdf | Logical copy versus bit-stream, file times, non-volatile data types, digests | Yes (PDF text) |
| `NIST-800-61R3` | NIST SP 800-61 Rev. 3 | https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-61r3.pdf | Requirement to preserve integrity and provenance (not a procedure) | Yes (PDF text) |
| `RFC3227` | RFC 3227 | https://www.rfc-editor.org/rfc/rfc3227.txt | Order of volatility, notes, chain of custody | Yes |
| `SWGDE-ACQ` | SWGDE 17-F-002-2.1, Best Practices for Computer Forensic Acquisitions | https://www.swgde.org/wp-content/uploads/2025/09/2025-08-05-Best-Practices-for-Computer-Forensic-Acquisitions-17-F-002-2.1.pdf | Targeted collection, documented deviation, verification | Yes (PDF text) |
| `SWGDE-EXAM` | SWGDE 18-F-001-2.0, Best Practices for Computer Forensic Examinations | https://www.swgde.org/wp-content/uploads/2025/09/2025-07-28-Best-Practices-for-Computer-Forensic-Examinations-18-F-001-2.0.pdf | Examination practice; swap and page files | Yes (PDF text) |
| `KERNEL-EXT4` | Linux kernel, ext4 admin guide | https://www.kernel.org/doc/html/latest/admin-guide/ext4.html | `ro`, `noload`, `norecovery` | Yes |
| `KERNEL-XFS` | Linux kernel, XFS admin guide | https://www.kernel.org/doc/html/latest/admin-guide/xfs.html | `norecovery`, `nouuid` | Yes |
| `KERNEL-XFS-FORMAT` | Linux kernel source, XFS on-disk format: `fs/xfs/libxfs/xfs_format.h`, `xfs_da_format.h`, `xfs_log_format.h` | https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/fs/xfs/libxfs | Superblock, AG headers, inode and free-space B+trees, inode core, extent records, directory blocks, log record header and unmount flag; the layout `_xfs.py` reads (accessed 2026-12-21) | Yes |
| `XFSPROGS` | xfsprogs 6.8 (`mkfs.xfs`, `xfs_info`, `xfs_logprint`) | https://git.kernel.org/pub/scm/fs/xfs/xfsprogs-dev.git | Made the test images of `test_xfs.py` and gave the expected values (log head, clean/dirty) | Yes |
| `KERNEL-JBD2` | Linux kernel, ext4 journal (jbd2) | https://www.kernel.org/doc/html/latest/filesystems/ext4/journal.html | Journal structure and replay | Yes |
| `EXT4MAGIC` | ext4magic(8) | https://manpages.ubuntu.com/manpages/xenial/man8/ext4magic.8.html | Limits of deleted-file recovery | Yes |
| `WOOD-EXT3` | Carlo Wood, "HOWTO undelete on ext3" | https://carlowood.github.io/howto/undelete_ext3.html | ext3 delete behaviour | Yes |
| `POMERANZ-XFS` | Hal Pomeranz, "Recovering Deleted Files in XFS" | https://righteousit.com/2024/07/09/recovering-deleted-files-in-xfs/ | XFS delete behaviour | Yes |
| `VMDK-SPEC` | VMware Technical Note, Virtual Disk Format 1.1 (rev. 20071113) | http://www.efda.gov.et/wp-content/uploads/2019/03/vmdk_specs.pdf (third-party mirror) | VMDK layout | Yes (PDF text). No vendor-hosted copy was found. |
| `LIBVMDK` | libyal `libvmdk`, VMware Virtual Disk Format (VMDK) | https://github.com/libyal/libvmdk/blob/main/documentation/VMWare%20Virtual%20Disk%20Format%20(VMDK).asciidoc | VMDK layout and known corruptions | Yes |
| `QEMU-FORMATS` | QEMU, "Disk image file formats" | https://www.qemu.org/docs/master/system/qemu-block-drivers.html | VMDK subformats | Yes |
| `QEMU-IMG` | QEMU, `qemu-img` | https://www.qemu.org/docs/master/tools/qemu-img.html | check, info, convert, compare | Yes |
| `QEMU-VMDK-SRC` | QEMU source `block/vmdk.c` | https://raw.githubusercontent.com/qemu/qemu/master/block/vmdk.c | seSparse, truncation and footer checks | Yes |
| `DMTF-OVF` | DMTF DSP0243, OVF Specification 2.1.1 | https://www.dmtf.org/sites/default/files/standards/documents/DSP0243_2.1.1.pdf | OVA and OVF packaging, manifest digests | Yes (PDF text) |

## 8. Not used: could not be opened or returned no content

Nothing in this skill is taken from these. They are listed so nobody assumes they were checked.

| Name | URL | What happened |
|---|---|---|
| Velociraptor reference pages `windows.triage.targets` and `windows.kapefiles.targets` | https://docs.velociraptor.app/artifact_references/pages/windows.triage.targets/ | HTTP 404 |
| Velociraptor artifact reference index | https://docs.velociraptor.app/artifact_references/ | Opened; the artifact list was not in the returned text |
| Dissect acquire documentation page | https://docs.dissect.tools/en/latest/tools/acquire.html | Opened; only navigation text was returned |
| Dissect supported targets (old path) | https://docs.dissect.tools/en/latest/overview/supported-targets.html | HTTP 404 |
| NSA/ASD CSI "Detect and Prevent Web Shell Malware" (PDF) | https://media.defense.gov/2020/Jun/09/2002313081/-1/-1/0/CSI-DETECT-AND-PREVENT-WEB-SHELL-MALWARE-20200422.PDF | HTTP 403 |
| SANS poster "Windows Forensic Analysis" | https://www.sans.org/posters/windows-forensic-analysis/ | Landing page only; the PDF needs a login |
| SANS poster "Hunt Evil" | https://www.sans.org/posters/hunt-evil/ | Landing page only |
| SANS blog on `$I30` index attributes | https://www.sans.org/blog/ntfs-i30-index-attributes-evidence-of-deleted-and-overwritten-files | Returned the blog index, not the article |
| JPCERT/CC RDP sheet at `details/RDP.htm` | https://jpcertcc.github.io/ToolAnalysisResultSheet/details/RDP.htm | HTTP 404 (the working page is `JPCERT-RDP`) |
| MITRE ATT&CK T1070.002 | https://attack.mitre.org/techniques/T1070/002/ | Returned empty content |
| VMware Virtual Disk Format 5.0 technote (archive copy) | https://web.archive.org/web/20120302211605/http://www.vmware.com/support/developer/vddk/vmdk_50_technote.pdf | Archive host not reachable |
| ext3 FAQ "no undeletion" | http://linuxmafia.com/faq/Filesystems/ext3-no-undeletion.html | TLS error |

Catalogue entries known to exist but not opened (so their paths are not in the lists): KapeFiles
targets `EventTraceLogs`, `WindowsNetwork`, `GroupPolicy`, `RecentFileCache`, `Syscache`,
`AppCompatPCA`, `WebBrowsers`, `USBDevicesLogs`, `EventLogs-RDP`, `WinDefendDetectionHist`, `MOF`,
`Drivers`, `Robo-FTP`, `FTPClients`, `JavaWebCache`, the `Antivirus` compound target and its
members other than the three named under `KAPE`; UAC's
`webserver/*` and `files/logs/modsecurity.yaml` definitions; the remaining JPCERT/CC tool sheets.

## 9. Where sources disagree, and what this skill follows

| Topic | The disagreement | This skill |
|---|---|---|
| `/etc/shadow` and `gshadow` | `UAC` excludes `shadow`, `shadow-`, `gshadow`, `gshadow-` from its `/etc` collection. `FA-LINUX` lists `/etc/shadow`; `ACQUIRE` copies all of `/etc`. | Collects them as P0 with `secret=yes`. The image is about to be deleted, and which accounts had which hash at which date cannot be answered afterwards. Whether to keep secret material at all remains the user's decision, taken before deletion. |
| SSH private keys | `ACQUIRE` skips files whose first line contains `PRIVATE KEY` unless asked; `VR-LINUX` has an artifact that looks for them. | Public material is P0. The rest of `.ssh` is P1, `secret=yes`, and kept or dropped by the user's explicit decision. Either way the keys count as exposed. |
| Compressed grains in stream-optimized VMDK | `VMDK-SPEC` says "compressed with RFC 1951" (raw DEFLATE). `LIBVMDK` describes zlib (RFC 1950) data and flags the inconsistency itself; `DISSECT-VMDK-SRC` decodes with zlib. | Follows the implementations: decode as zlib. A grain that fails to decode is an unreadable range, never zeros. |
| ATT&CK id for clearing Linux logs | On the access date the matrix and technique page show T1685.006 "Clear Linux or Mac System Logs" (parent T1685). Older material uses T1070.002, whose page returned no content. | The lists use T1685.006. Treat every technique id as valid for the ATT&CK version current on the access date and re-check before citing one in a report. |
| ATT&CK tactic name | The T1070.006 page labels the tactic "Stealth (TA0005)"; older material says "Defense Evasion". | The `attack` column keeps the familiar tactic names where no technique id was verified; they are analyst mapping, not quotations. |
| utmp path | `ATTACK-T1685-006` writes `/var/log/utmp`; `MAN-UTMP` and the collectors use `/var/run/utmp`. | `/var/run/utmp*`. A stray `/var/log/utmp` is caught by the `/var/log/**` row. |
| less history file name | `.lesshst` in `UAC` and `FA-LINUX`; `.lesshist` in `ACQUIRE`. | One row matches both spellings and the newer `lesshst` under `.local`. |
| Prefetch on Windows Server | `HARRISON-EXEC` says disabled by default on Server; the JPCERT/CC sheets list Prefetch files as evidence on their test hosts. No vendor statement was found. | Collect if present; never read an empty folder as "nothing ran". Decide from the image (is the folder populated, and over which dates), not from a default. |
| What a "triage" set covers | `KAPE-SANS`, `KAPE-TRIAGE` and the default `ACQUIRE` profile all omit memory files, the directory database, SYSVOL, web-server logs and configuration, and database logs; `KAPE-SANS` comments out Recycle Bin content. | Base lists plus role lists. A triage set is not a completeness standard for an image that will be deleted. |
| Scope of default globs | `VR-LINUX` defaults look only under `/home/*` (keys) and `/usr/**` (setuid). `UAC` expands every home directory and scans from `/`. | Patterns use `/**/` so that home directories anywhere on any volume match. |
| IIS configuration-history path | Vendor documentation gives `%SystemDrive%\inetpub\history`; a third-party article seen only in search results gives another path. | Follows `MS-IIS-HIST`. |
| VMDK sparse header version and flag bit 2 | `VMDK-SPEC` says version "should be 1" and has no bit 2; `LIBVMDK` documents versions 1 to 3 and bit 2 (zeroed-grain entries). | Treats what `LIBVMDK` documents (versions 1 to 3, bit 2) as known; anything else is reported, not guessed at. |
| Hash algorithm | `NIST-800-86` (2006) names MD5 and SHA-1; `SWGDE-ACQ` (2025) says a NIST-approved algorithm; `DMTF-OVF` requires SHA256 for new manifests. | SHA-256 everywhere. |
| Keeping the original image | Every evidence-handling source assumes the original or a verified master copy is kept. | Deleting it is a documented deviation (`SWGDE-ACQ` allows deviation when documented). The deletion gates exist to make that deviation defensible; they do not make the extract equivalent to the image. |

## 10. Known gaps

Important artifacts for which no opened source gives a path. Rows for them, where present, carry
`HEURISTIC`.

- Both systems: every key-material and credential-store row (`W-KEY`, `L-KEY`): private keys
  and keyrings by extension and name, passphrase and password files, administration password
  files of application servers, session stores of terminal and remote-desktop clients,
  connection stores of database clients, browser login stores outside the default profile.
  No opened source lists them as a triage set; the names are product defaults from general
  knowledge and from files seen on real machines, not from a document opened for this skill.
  Browser profile rows beyond the Chrome, Edge and Firefox database names (`W-WEB-11`,
  `W-WEB-12`, `L-KEY-13`) are guesses from the Chrome layout.
- Windows: Credential Manager and Vault files; certificate stores and private-key containers;
  firewall rule storage on disk; the time zone of the firewall log, HTTPERR and the SQL Server
  error log; SQL Server data and log files; AD CS transaction logs; which Server releases
  populate BAM/DAM; whether `RegBack` is populated; extended values and per-release default of
  `NtfsDisableLastAccessUpdate`; the folder layout of the Data Deduplication store below
  `System Volume Information` (`MS-DEDUP` names the folder only); tunnelling tools; LSASS and
  other dump files outside the crash-dump folders; Kaspersky, CrowdStrike and Defender for
  Endpoint data folders; Apache, PHP, MySQL and PostgreSQL install paths on Windows; relocated
  event logs, profiles, directory database and SYSVOL (matched by name anywhere).
- Linux: web roots and application deployment directories; the kernel module tree; legacy
  core-dump locations; `/var/log/yum.log` and `/var/lib/yum`; RPM database backend changes;
  nftables, firewalld and saved-iptables paths (`HEURISTIC` rows inside the sourced `/etc`
  collection); RHEL 5 syslog specifics; backup-agent logs (no opened source names a path, so
  there is deliberately no row: find them from the image); container storage
  layouts beyond the few Docker files in `ACQUIRE`; process accounting, locate databases, the
  dpkg `info` directory, the newer RPM database path, DHCP leases, integrity-tool baselines,
  PHP session directories, and per-user credential files of cloud and database clients.
- Application servers: everything for Java servers beyond the access-log valve defaults and the
  console log, including every JBoss, WildFly and WebLogic path; every file-transfer product
  other than the three named in `KAPE`; every Oracle Database path (`role-oracle` is
  `HEURISTIC` throughout); Exchange log sub-folder names and web directories beyond the two
  log roots in `KAPE`; SQL Server audit, extended-event and Agent files.
- NTFS `$I30` directory-index slack is known only from one artifact description (`VR-I30`).
