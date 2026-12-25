# Where rows and rules come from

Loaded when somebody asks why a row, a rule or a limit is as it is. Contents: how to read a
`source` cell · levels of support · the test designs · pages used for the Linux kit ·
where pages disagree · known gaps.

## How to read a `source` cell

The tables of the kit carry short references of the work that made them:

| Reference | Means |
|---|---|
| `MAN-...`, `RFC3227`, `UAC` and other ids below | a page that was opened on 2026-12-22 |
| `R03 sec 4a` | the research notes on Linux live collection, section 4a; their pages are listed below |
| `LIN`, `DFIR`, `ADV`, `AUD`, `SA`, `SEC`, `OPS` with a number | a finding of an expert review of the design (Linux operations, forensics, adversary, audit, skill authoring, security, operations); `R2`, `R3`, `AM1` name the round |
| `main sec 6.5`, `L2.33` | a section of the design contract or its Linux annex |
| `T14` | a test of the design's test plan |

The research notes, the reviews and the contract are working papers of the authors and are
not shipped. What the kit needs from them is in the tables.

## Levels of support

| Word | Means |
|---|---|
| `VERIFIED` | the statement was read on the page or in the program's source |
| `LOCAL` | it was seen in a test container of this skill |
| `TO-TEST` | a plausible statement with no page and no test on a real machine yet |
| `JUDGEMENT` | a choice of the authors; no opened source prescribes it |
| `experience` | a lesson from practice, without a page |
| `not measured` | in the columns `..._measured`: nobody measured it on a real machine |

`TO-TEST` rows are on the safe side: where it is unknown whether a program loads a module or
wakes a service, the kit does not run it or runs it behind a gate.

## The test designs

`assets/test-designs/sources.tsv` lists the ids that `designs.tsv` cites, with name, address
and day. Numbers without a source (how long a result is good, how many visits, how large a
step may be) are `JUDGEMENT`. Tell a user who relies on one of them that it is a choice.

## Pages used for the Linux kit

Opened on 2026-12-22. Pages change: open one again before a decision rests on it, after the
user's yes and without anything about the case in the address.

### Evidence handling and collectors

| Id | Name | Opened | Page |
|---|---|---|---|
| `RFC3227` | RFC 3227 | Yes | https://www.rfc-editor.org/rfc/rfc3227.txt |
| `NIST-800-86` | NIST SP 800-86 | Partly | https://nvlpubs.nist.gov/nistpubs/Legacy/SP/nistspecialpublication800-86.pdf |
| `UAC` | UAC repository, `main`: tree, README, `uac`, `config/uac.conf`, `profiles/ir_triage.yaml`, `lib/usage.sh`, ... | Yes | https://github.com/tclahr/uac |
| `UAC-DOCS` | UAC documentation site (index, profiles, artifacts, config file) | Yes | https://tclahr.github.io/uac-docs/ |
| `VR-LINUX` | Velociraptor Linux artifact definitions: tree and 10 files (`Sys/Pslist`, `Network/Netstat`, `Sys/SUID`, ... | Yes | https://github.com/Velocidex/velociraptor/tree/master/artifacts/definitions/Linux |
| `FA-LINUX` | ForensicArtifacts `linux.yaml` | Yes | https://raw.githubusercontent.com/ForensicArtifacts/artifacts/main/artifacts/data/linux.yaml |
| `CHKROOTKIT-README` | chkrootkit README | Yes | https://www.chkrootkit.org/README |
| `MAN-UNHIDE` | unhide(8), unhide-tcp(8) | Yes | https://manpages.debian.org/bookworm/unhide/unhide.8.en.html |
| `NSA-WEBSHELL` | NSA `Mitigating-Web-Shells` README | Yes | https://github.com/nsacyber/Mitigating-Web-Shells |
| `CWE-526` | CWE-526 | Yes | https://cwe.mitre.org/data/definitions/526.html |

### Releases and tool histories

| Id | Name | Opened | Page |
|---|---|---|---|
| `CENTOS-VAULT` | CentOS vault package directories 5.11, 6.10, 7.9.2009, 8.5.2111 (BaseOS, AppStream) | Yes | https://vault.centos.org/ |
| `EL9-REPO` | AlmaLinux 9 BaseOS and AppStream package directories | Yes | https://repo.almalinux.org/almalinux/9/ |
| `MADISON-UBUNTU` | Ubuntu archive query, package bash | Yes | https://people.canonical.com/~ubuntu-archive/madison.cgi?package=bash&text=on |
| `MADISON-DEBIAN` | Debian archive query, package bash | Yes | https://qa.debian.org/madison.php?package=bash&text=on |
| `COREUTILS-NEWS` | GNU coreutils `NEWS` | Yes | https://raw.githubusercontent.com/coreutils/coreutils/master/NEWS |
| `TAR-NEWS` | GNU tar `NEWS` (savannah cgit mirror host and a GitHub mirror) | Yes | https://cgit.git.savannah.gnu.org/cgit/tar.git/plain/NEWS |
| `TAR-MANUAL` | GNU tar manual, "Handling File Attributes" | Yes | https://www.gnu.org/software/tar/manual/html_node/Attributes.html |
| `BUSYBOX-DOC` | BusyBox command help (old, undated snapshot) | Yes | https://busybox.net/downloads/BusyBox.html |
| `BUSYBOX-SRC` | BusyBox source usage text: `archival/tar.c`, `findutils/find.c`, `procps/ps.c`, `coreutils/timeout.c` (GitHub ... | Yes | https://github.com/mirror/busybox |
| `OPENSSL-CHANGES` | OpenSSL 1.0.2 `CHANGES` | Yes | https://raw.githubusercontent.com/openssl/openssl/OpenSSL_1_0_2-stable/CHANGES |
| `OPENSSH-REL` | OpenSSH release notes 5.1, 6.2, 6.8 | Yes | https://www.openssh.com/txt/release-5.1 (and `-6.2`, `-6.8`) |
| `UTIL-LINUX-REL` | util-linux release notes 2.18, 2.19, 2.28 | Yes | https://www.kernel.org/pub/linux/utils/util-linux/v2.19/v2.19-ReleaseNotes |
| `IPROUTE2-GIT` | iproute2 git, tag list and `misc/ss.c` at v2.6.19-061214 | Yes | https://git.kernel.org/pub/scm/network/iproute2/iproute2.git |
| `RHBZ-493315` | Red Hat Bugzilla 493315 | Yes | https://bugzilla.redhat.com/show_bug.cgi?id=493315 |
| `RH-BACKPORT` | Red Hat, "Backporting Security Fixes" | Yes | https://access.redhat.com/security/updates/backporting |
| `DNF-NEEDS-RESTARTING` | dnf-plugins-core, needs-restarting | Yes | https://dnf-plugins-core.readthedocs.io/en/latest/needs_restarting.html |
| `POSIX-DF` | POSIX.1-2017 `df` | Yes | https://pubs.opengroup.org/onlinepubs/9699919799/utilities/df.html |
| `DEBIAN-POLICY` | Debian Policy, chapter 10 "Files", scripts | Yes | https://www.debian.org/doc/debian-policy/ch-files.html |
| `DEBIAN-RN12` | Debian 12 release notes, issues | Yes | https://www.debian.org/releases/bookworm/amd64/release-notes/ch-information.en.html |
| `DEBIAN-RN13` | Debian 13 release notes, issues | Yes | https://www.debian.org/releases/trixie/release-notes/issues.en.html |
| `LOGROTATE-EX` | logrotate example configuration, `btmp`, `wtmp` | Yes | https://github.com/logrotate/logrotate/tree/main/examples |

### Manual pages (man7.org unless stated)

Pages: `https://man7.org/linux/man-pages/man<S>/<name>.<S>.html`; Debian, Ubuntu, netfilter.org and firewalld.org pages where named.

`MAN-FIND` find(1) · `MAN-STAT` stat(1) · `MAN-BASH` bash(1) · `MAN-MOUNT` mount(8) · `MAN-INODE` inode(7) ·
`MAN-OPEN` open(2) · `MAN-EXECVE` execve(2) · `MAN-IONICE` ionice(1) · `MAN-IOPRIO-SET` ioprio_set(2) ·
`MAN-ACCT` acct(5) · `MAN-PROC` proc(5), proc_pid_exe(5), proc_pid_environ(5), proc_pid_cmdline(5),
proc_pid_cwd(5), proc_pid_stat(5), proc_pid_mountinfo(5), proc_net(5), proc_modules(5) · `MAN-PS` ps(1) ·
`MAN-NETSTAT` netstat(8) · `MAN-SS` ss(8) · `MAN-LSOF` lsof(8) · `MAN-IPTABLES` iptables(8) ·
`MAN-IPTABLES-SAVE` iptables-save(8) · `MAN-XTABLES-NFT` xtables-nft(8) · `NFT-MAN` nft(8) at netfilter.org ·
`FIREWALLD-CMD` firewall-cmd(1) at firewalld.org · `FIREWALLD-CONF` firewalld.conf(5) at firewalld.org ·
`MAN-UFW` ufw(8), Ubuntu · `MAN-UFW-FRAMEWORK` ufw-framework(8), Ubuntu · `MAN-HOSTS-ACCESS` hosts_access(5),
Debian · `MAN-SSHD` sshd(8) · `MAN-SSHD-CONFIG` sshd_config(5) · `MAN-SHADOW` shadow(5) · `MAN-PASSWD`
passwd(1) (shadow-utils) · `MAN-CHAGE` chage(1) · `MAN-LOGIN-DEFS` login.defs(5) · `MAN-PAM-CONF` pam.conf(5)
· `MAN-FAILLOCK` faillock(8) · `MAN-SUDOERS` sudoers(5) · `MAN-SUDO` sudo(8) · `MAN-CRON` cron(8) (cronie) ·
`MAN-CRONTAB` crontab(1) · `DEB-CRON` cron(8), Debian · `DEB-AT` at(1), Debian · `MAN-SYSTEMD-UNIT`
systemd.unit(5) · `MAN-SYSTEMD-GENERATOR` systemd.generator(7) · `MAN-SYSTEMCTL` systemctl(1) ·
`MAN-MODULES-LOAD` modules-load.d(5) · `MAN-MODPROBE-D` modprobe.d(5) · `MAN-UDEV` udev(7) · `MAN-LDSO`
ld.so(8) · `MAN-UPDATE-MOTD` update-motd(5), Ubuntu · `MAN-APT-CONF` apt.conf(5), Debian · `MAN-CAPS`
capabilities(7) · `MAN-GETCAP` getcap(8) · `MAN-CHATTR` chattr(1) · `MAN-RPM` rpm(8) · `RPM-MACROS` rpm
macros.in, rpm-config(5) source · `MAN-DPKG` dpkg(1), man7 and Debian · `MAN-DEBSUMS` debsums(1), Debian ·
`MAN-SELINUX` selinux(8) · `MAN-SESTATUS` sestatus(8) · `MAN-APPARMOR` apparmor(7), Ubuntu · `MAN-AUDITCTL`
auditctl(8) · `MAN-AUDITD-CONF` auditd.conf(5) · `MAN-AUDIT-RULES` audit.rules(7) · `MAN-JOURNALD`
journald.conf(5) · `MAN-JOURNALCTL` journalctl(1) · `MAN-LOGROTATE` logrotate(8) · `MAN-UTMP` utmp(5) ·
`MAN-LAST` last(1) · `MAN-LASTLOG` lastlog(8) · `MAN-CORE` core(5) · `MAN-TIMEDATECTL` timedatectl(1) ·
`MAN-HWCLOCK` hwclock(8) · `CHRONYC-DOC` chronyc documentation 4.5 · `MAN-NAMESPACES` network_namespaces(7),
mount_namespaces(7), pid_namespaces(7) · `MAN-LSNS` lsns(8) · `MAN-IP-NETNS` ip-netns(8) · `MAN-DETECT-VIRT`
systemd-detect-virt(1) · `PODMAN-MAN` podman(1) · `DOCKER-PS` Docker CLI reference, container ls ·
`RSYSLOG-OMFWD` rsyslog omfwd module · `RFC3164` RFC 3164

### Kernel documentation

Pages: `https://raw.githubusercontent.com/torvalds/linux/master/Documentation/<path>`

`KERNEL-IOPRIO` block/ioprio.rst · `KERNEL-CHECK-EXEC` userspace-api/check_exec.rst · `KERNEL-YAMA`
admin-guide/LSM/Yama.rst · `KERNEL-TAINT` admin-guide/tainted-kernels.rst · `KERNEL-SYSCTL`
admin-guide/sysctl/kernel.rst · `KERNEL-LIVEPATCH` livepatch/livepatch.rst · `KERNEL-SYSFS-MODULE`
ABI/stable/sysfs-module

### ATT&CK

Pages: `https://attack.mitre.org/techniques/<id>/`

`ATTACK-T1505-003` T1505.003 · `ATTACK-T1070-006` T1070.006 · `ATTACK-T1685-006` T1685.006 · `ATTACK-T1014`
T1014 · `ATTACK-T1546-004` T1546.004 · `ATTACK-T1546-017` T1546.017 · `ATTACK-T1548-001` T1548.001 ·
`ATTACK-PAGES` T1053.003, T1053.002, T1053.006, T1543.002, T1543, T1543.005, T1037.004, T1037, T1037.005,
T1546, T1546.016, T1574.006, T1547.006, T1547.013, T1098.004, T1556, T1556.003, T1548.003, T1136.001,
T1078.003, T1554, T1070.003, T1685, T1685.001, T1685.004, T1686, T1552.001, T1552.004, T1552.007, T1003.008,
T1059.004, T1036.005, T1564.001, T1569.002, T1611, T1620

### Application servers

| Id | Name | Opened | Page |
|---|---|---|---|
| `APACHE-CORE` | Apache HTTP Server 2.4, core directives | Yes | https://httpd.apache.org/docs/2.4/mod/core.html |
| `APACHE-LOGS` | Apache HTTP Server 2.4, "Log Files" | Yes | https://httpd.apache.org/docs/2.4/logs.html |
| `NGINX-CORE` | nginx `ngx_http_core_module` | Yes | https://nginx.org/en/docs/http/ngx_http_core_module.html |
| `NGINX-LOG` | nginx `ngx_http_log_module` | Yes | https://nginx.org/en/docs/http/ngx_http_log_module.html |
| `TOMCAT-HOST` | Apache Tomcat 9, "The Host Container" | Yes | https://tomcat.apache.org/tomcat-9.0-doc/config/host.html |

### Secondary source

| Id | Name | Opened | Page |
|---|---|---|---|
| `SOUNDCLOUD-IPT` | Engineering blog post on iptables and module auto-loading (2012) | Yes | https://developers.soundcloud.com/blog/shoot-yourself-in-the-foot-with-iptables-and-kmod-auto-loading/ |

### Sibling register ids not re-opened

| Id | Name | Opened | Page |
|---|---|---|---|

### Not used: could not be opened

| Id | Name | Opened | Page |
|---|---|---|---|

## Where pages disagree, and what the kit does

- **Order of collection.** Guides put memory first; this kit takes none. It takes sockets,
  processes, sessions and mounts first and slow reads last.
- **Netlink tools and `/proc/net`.** Tools name the process, the kernel's tables cannot be
  answered falsely by a replaced program. The kit takes both and compares.
- **Verifying packages.** Many guides run `rpm -Va` on the host. It runs scripts of the
  packages and reads the whole disk, so the kit does not; a known-good reference from outside
  replaces it.
- **Asking the service.** `sshd -T` and `apachectl -S` are common advice. They run the audited
  program as root and show the file, not the running service. The kit reads the files.

## Known gaps

- Side effects were read about and seen in containers. They were not measured on a machine
  with its own kernel, service manager and security product.
- Files that a vendor changes in a later release can move a setting the kit looks for.
- No page gives a safe load threshold for a production host. The defaults are choices.
