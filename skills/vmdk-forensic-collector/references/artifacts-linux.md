# Linux artifacts: judgement behind `linux.tsv`

Read this when applying `assets/artifacts/linux.tsv` to a Linux image, from RHEL/CentOS 5 and 6
(sysvinit, ext3, syslog) to current RHEL-family and Debian-family systems (systemd, ext4,
journald). The TSV says what to match; this file says what each group is for, what the patterns
cannot see, and how to read the times. Source ids in parentheses are defined in `sources.md`.

RHEL, CentOS, Rocky and Oracle Linux 7 and later use XFS for the root filesystem by default.
The skill reads XFS (version 4 and 5) with its own reader, so the lists run on those volumes as
on ext. The XFS log is not replayed; it is collected whole by the `xfs-log` raw row, and the
listing reports whether it ended clean (`log_state`).

## Contents

1. [How the list is built](#1-how-the-list-is-built)
2. [Volumes and mount points: the first thing to get right](#2-volumes-and-mount-points-the-first-thing-to-get-right)
3. [What the patterns cannot see](#3-what-the-patterns-cannot-see)
4. [Categories: what each answers and what is commonly missed](#4-categories-what-each-answers-and-what-is-commonly-missed)
5. [Timestamps and time zones](#5-timestamps-and-time-zones)
6. [Version differences](#6-version-differences)
7. [When a default is uncertain](#7-when-a-default-is-uncertain)
8. [Recognising roles from the listing](#8-recognising-roles-from-the-listing)

## 1. How the list is built

- Matching is case-sensitive. `*` stays inside one path component, `**` crosses any depth,
  including none: `/**/.bash_history` also matches `/.bash_history`.
- Patterns are written as paths on the running system (`/var/log/**`). The scripts add each
  volume's mount prefix before matching; section 2 explains what you must record for that.
- Per-account files use `/**/` instead of `/home/*/`. Default globs in some tools look only
  under `/home/*` (`VR-LINUX`) and miss root, service accounts and homes placed elsewhere; the
  wider pattern also reaches home directories on separate volumes and inside container layers.
- Whole directories are taken where the opened collectors do the same: `/etc` and `/var/log`
  (`UAC`, `ACQUIRE`). The specific rows beside them (`/etc/shadow`, `/var/log/secure*`) exist to
  carry the question, the technique and the handling, and to survive if a catch-all is cut.
- When several rows match one entry, the highest priority wins (P0 > P1 > P2) and its
  `handling` applies; the class is `quarantine` if any matching row says so, else restricted if
  any says `secret=yes`; a `hash` row never overrides a `file` row. `/etc/**` is restricted as a whole because configuration files
  embed passwords too often to sort by hand.
- **No size caps on P0.** `UAC` caps `/var/log` at 1 GB per file and `/tmp`, `/var/tmp`,
  `/dev/shm` at 10 MB per file. For a live triage that is sensible; for an image that will be
  deleted, a cap silently discards evidence. P1 rows carry `max_size`, and every file over a cap
  is written to `SKIPPED.tsv`.
- `kind=hash` rows cover the binary and library directories. "Every file with an execute bit"
  (`UAC` `hash_executables`) is not expressible as a glob, so directories are covered instead;
  PAM and NSS modules have no execute bit and are matched by name. Further hash rows cover
  `/boot` (kernel images), hidden directories directly under `/root` and `/home/*`, and
  libraries, archives and code under the usual application and data mount points (`/u01`,
  `/data`, `/app`, `/srv`, `/home`); all three are `HEURISTIC`. Hashing reads every matched
  file, so a whole-`/home` hash was not added: on a file server it would read every user file.
  Use the listing's `mode` column to find executables outside the hashed places.
- A row marked `HEURISTIC` is a guess at a path no opened source confirms. See `sources.md`.

## 2. Volumes and mount points: the first thing to get right

Listing paths are relative to each volume; the patterns are absolute paths as on the running
system. On a real server `/var`, `/home`, `/opt`, `/tmp` or `/boot` are often separate
partitions or logical volumes. On such a volume `/var/log/secure` is listed as `/log/secure`.
The scripts bridge the two: each volume has a mount prefix recorded in `case.json`, and a
pattern is matched against `prefix + path`. **Never rewrite a pattern with the prefix stripped**;
record the mount instead. A Linux volume with no mount recorded is matched as if it were `/`
(and `extract.py plan` warns, naming it), which silently misses everything under its real
mount point.

Before trusting a run:

1. Find the root volume (it has `/etc/fstab`) and read `fstab` to learn which volume is mounted
   where. The superblock's last-mounted path, where present, confirms it.
2. Record every volume's mount point: `intake.py set --mount VOL=/var --mount VOL2=/`
   (volume ids as in `volumes.json`; LVM volume names are a further hint). The manifest keeps
   the volume-relative `src_path` and adds the `mount` beside it.
3. Check the result against expectation. A Linux image with no match for `L-LOG` or `L-AUTH`
   rows, or a warning about an unmapped volume, is a mapping mistake until proven otherwise.
4. Look at volumes with no filesystem at all. Swap is the usual one, and an earlier round missed
   a swap logical volume of several gigabytes because nobody enumerated non-filesystem volumes
   (`LOCAL-EXPERIENCE`).

A logical volume can span several disks. Which disk is safe to release is decided from the LVM
segment map, never from which files have been extracted (`LOCAL-EXPERIENCE`).

## 3. What the patterns cannot see

| Item | Why | What to do |
|---|---|---|
| ext3/ext4 journal | Internal inode (normally 8), not a path (`KERNEL-JBD2`) | `ext-journal` raw row, P0: it is at most about a gigabyte, compresses well, and must not be the thing a tight budget cuts. With the default `data=ordered` it holds metadata only: older copies of inode and directory blocks. |
| Deleted files, ext3/ext4 | ext3 zeroes the block pointers in the inode on delete; recovery depends on older inode copies still in the journal (`WOOD-EXT3`). Even the dedicated tool warns that recovery is not always possible, that reused blocks give corrupted output and that extended attributes are not recovered (`EXT4MAGIC`). | Deleted directory entries appear in the listing. Treat them as leads. A deleted entry can point at an inode since reused by another file; `inode_reused` marks the detectable cases, and a "same size as the attacker's file" coincidence in an earlier round was exactly this (`LOCAL-EXPERIENCE`). |
| XFS log | A fixed range of the volume, not a file (`KERNEL-XFS-FORMAT`) | `xfs-log` raw row, P0, like the ext journal. When the log is not clean the newest metadata may be only there; `xfs_logprint` reads the copy (`XFSPROGS`). |
| Deleted files, XFS | Size and extent count read 0 after delete while extent records remain; the original length is lost (`POMERANZ-XFS`). | The listing recovers deleted names from free space in directory blocks (not from in-inode short-form directories); such rows carry `ino_low32` (only the low 32 bits of the inode number survive) and, when the inode was freed, `inode_empty`: the name is a lead, the content is gone. |
| Swap | Not a filesystem (`NIST-800-86` §5.1.1, `SWGDE-EXAM`) | `swap-volume` raw row; a swap **file** is located through `/etc/fstab` (the `/swapfile*` row is a guess). |
| File capabilities | Stored in the `security.capability` extended attribute (`MAN-CAPS`), which the listing does not carry | Cannot be inventoried from the listing. State this as a limitation; `rpm -V` against the image's own database reports capability differences later (`MAN-RPM`), for packaged files only. |
| setuid / setgid inventory | A mode bit, not a name | Filter the listing's `mode` column over **every** volume (`VR-LINUX` looks only under `/usr`). |
| Immutable-attribute files | An inode flag | Filter the listing's `flags` column. |
| A history file moved with `HISTFILE` | Path is set in a start-up file (`UAC`) | Search the collected `.bashrc`, `.bash_profile`, `.profile`, `/etc/profile`, `/etc/bash.bashrc` for `HISTFILE=` and add the path. |
| Unallocated space, slack | Not in any listing (`NIST-800-86` §4.2.1) | Bounded keyword sweep only; record an empty result as empty. |
| Live state | Firewall rules in memory, processes, sockets | Gone when the image was taken (`RFC3227` order of volatility). Say so; do not imply completeness. |

## 4. Categories: what each answers and what is commonly missed

**Authentication (`L-AUTH`).** `wtmp`, `btmp` and `lastlog` are binary; `lastlog` is sparse and
its apparent size can be gigabytes for a few kilobytes of data (`MAN-LASTLOG`), so it is written
sparse and both sizes are recorded. Text authentication logs are `secure*` on the RHEL family
and `auth*` on the Debian family. Newer distributions replace `wtmp` with a SQLite database
under `/var/lib/wtmpdb` (`VR-LINUX`). PAM configuration shows whether authentication itself was
changed; the modules it names are hashed by the `L-HASH` rows. Distributions that moved to
`lastlog2` keep last logins in a database under `/var/lib/lastlog` (`MAN-LASTLOG2`), which the
old `lastlog` row does not match; `L-AUTH-11` takes it.

**Logs (`L-LOG`, `L-AUD`).** `/var/log/**` is taken whole with every rotation. The journal is
present only when storage is persistent (`MAN-JOURNALD`); `*.journal~` files were not closed
cleanly and are still evidence. Audit logs sit in `/var/log/audit` with rotations beside them
(`RH9-AUDIT`, `RH6-AUDIT`); the rules under `/etc/audit` say what could have been recorded at
all. Commonly missed: application logs outside `/var/log`, which three P1 rows sweep by name
(`UAC`). Log content written by a network service is attacker-supplied text: never render or
execute it. Two small items change what the logs can prove. Process accounting
(`/var/account`, `L-AUD-04`, path `HEURISTIC`; Debian keeps it under `/var/log`) records every
command run with user and time when the service is enabled, and is rarely remembered. The
logrotate state (`L-LOG-10`; `/var/lib/logrotate.status` is the documented default,
`MAN-LOGROTATE`) says when each log was last rotated, which is how a missing rotation is told
from a deleted one.

**Shell (`L-HIST`).** Histories of every shell and client (`.bash_history`, `.mysql_history`,
`.psql_history`, `.python_history` and others) contain passwords typed on command lines:
restricted. A zero-length history, or one that is a symbolic link, is itself a finding. `bash`
history carries no times unless configured to. Start-up files are both a persistence location
and the place a relocated history is declared. Vim swap files are `LOCAL-EXPERIENCE` only.
The history rows match names that contain `_history`; `L-HIST-09` adds the names that do not
(`.history` of csh and tcsh, `.zhistory`, `fish_history`, `.dbshell` and the newer mongo shell
history), and `L-HIST-10` the start-up and logout files of zsh, csh, tcsh, ksh and fish. Both
are `HEURISTIC`. A shell not named in either row leaves its history uncollected: check each
account's shell in `passwd`.

**Client credentials (`L-CRED`).** Files in a home directory that let the account reach
something else: cloud command-line credentials, cluster configuration, `.netrc`, database
password files, registry logins, stored git credentials, transfer-tool configuration. They
answer two questions: what must be rotated because the intruder could read it, and where data
could have been sent. All names are `HEURISTIC`, matched in any home directory on any volume,
and restricted. Never copy their values anywhere.

**Key material and credential stores (`L-KEY`).** Thirteen rows, all `HEURISTIC`; the ones
that also carry `LOCAL-EXPERIENCE` name classes of files that were found on real machines by
the review of evidence sets and that no row had matched. `L-SSH-05` and `L-SSH-06` already take
`.ssh` folders and `/etc/ssh`; these rows take key material everywhere else.

| Rows | What | Priority |
|---|---|---|
| `L-KEY-01` | Private keys and key stores by extension: `.pem`, `.key`, `.pfx`, `.p12`, `.p8`, `.pk8`, `.ppk`, `.jks`, `.keystore`, `.bcfks` | P1, 1 MiB |
| `L-KEY-02` | Armored OpenPGP keys and legacy PGP keyrings: `.asc`, `.skr`, `.pkr` | P1, 256 KiB |
| `L-KEY-03`, `L-KEY-04` | GnuPG home directories of any account or application (`.gnupg`, `private-keys-v1.d`) and keyrings by name (`secring.gpg`, `pubring.kbx`, ...) | P0 |
| `L-KEY-05`, `L-KEY-06` | SSH private keys outside `.ssh`: default names (P0); custom names ending in `_rsa`, `_ed25519`, ... and password-manager databases (P1, 64 MiB) | P0 / P1 |
| `L-KEY-07`, `L-KEY-08` | Small files named after a passphrase, password, credential or secret | P1, 64 KiB |
| `L-KEY-09` | Administration password files of application servers and clients by name (`.asadminpass`, `admin-keyfile`, `jmxremote.password`, `tomcat-users.xml`, wallet files, `.htpasswd`, ...) | P0 |
| `L-KEY-10`, `L-KEY-12` | Connection and session stores of database, remote-access and transfer client tools: by file name, and whole configuration folders in any home directory | P0 |
| `L-KEY-11` | Browser login stores and NSS key databases by name (`logins.json`, `key4.db`, `Login Data`, ...) | P0 |
| `L-KEY-13` | Browser profiles in any home directory: history and downloads, cookies, saved logins, session files | P1, 256 MiB |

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

Notes on single rows. `L-KEY-01` also collects the public certificate bundles under `/etc/pki`
and `/etc/ssl` that end in `.pem`; they are small and harmless in `restricted/`. `L-KEY-02`
does not take `.gpg` and `.pgp`: on a file-exchange server those are the encrypted payloads in
the mailboxes, in very large numbers, and they are business data, not key material; the
keyrings are matched by name and by folder. `L-KEY-07` matches any name that contains
`passphrase`, including the small GnuPG helper program of that name. An application that keeps
its keyring outside a `.gnupg` folder is covered only when the keyring has a default name
(`L-KEY-04`) or the key files a listed extension: read the application's configuration for the
key directory and add it with `--paths-file` when in doubt.

**Scheduled execution (`L-CRON`) and start-up (`L-INIT`).** User crontabs are under
`/var/spool/cron` (Debian: `crontabs/` below it). Temporary files left by an interrupted
`crontab -e` are caught by the recursive pattern and have mattered before (`LOCAL-EXPERIENCE`).
`at` jobs and their output are separate. On RHEL 5/6 the SysV trees (`/etc/rc.d`, `/etc/init.d`,
`rc*.d` link farms) and Upstart (`/etc/init`) are the main mechanism; on systemd hosts, units
and timers exist under `/etc/systemd`, `/usr/lib/systemd`, `/lib/systemd` and in each user's
`.config/systemd`. Preserve symbolic links as links; do not follow them.

**SSH (`L-SSH`).** `authorized_keys` for **every** account. `known_hosts` shows where this host
connected (entries may be hashed). `config`, `rc` and `environment` in a user's `.ssh` can run
code or set a preload at login (`UAC`). Host public keys identify this machine in other hosts'
`known_hosts`. Private keys are P1 and restricted; whether to keep them is the user's decision,
and they count as exposed either way.

**Accounts (`L-ACCT`).** `passwd`, `group`, `shadow`, `sudoers`, and the trailing-dash backups
(`shadow-`, `passwd-`), which show the previous state and therefore what changed (`MAN-SHADOW`).
`shadow` holds the date of the last password change as days since 1970-01-01.

**Packages (`L-PKG`).** The package database is the baseline for verifying packaged files later
(`rpm -V` compares size, mode, digest, links, owner, group, time, capabilities; `MAN-RPM`). It
must be the image's own database, and verification must be run against the image's files, never
the analysis host's. The hash rows make a later comparison with vendor packages possible when
the files themselves are not kept. On Debian and Ubuntu the counterpart is
`/var/lib/dpkg/info` (`L-PKG-06`): per-package file lists and `md5sums`, plus the maintainer
scripts, which run as root at install time and are a persistence place. SUSE and newer
Fedora-derived systems keep the RPM database under `/usr/lib/sysimage/rpm` (`L-PKG-07`). Both
paths are `HEURISTIC`.

**Library and kernel hooks (`L-KMOD`).** `/etc/ld.so.preload` is normally absent; its existence
is a finding (`MAN-LDSO`). Kernel modules are hashed by a `HEURISTIC` row because no opened
source lists the module tree.

**Configuration (`L-NET`).** `/etc/**` covers hosts, resolver, interfaces, routes, saved
firewall rules and `fstab`. `/var/lib/nfs` and `/var/lib/samba` are `LOCAL-EXPERIENCE`: they
changed inside an incident window and no standard list had them. Further state directories
under `/var` are P1, capped and `HEURISTIC`: DHCP client leases (which address the host had,
and when), BIND data under `/var/named`, systemd timer stamps, sudo first-use records, the
fail2ban database, baselines of file-integrity tools (an independent record of what files
were before), and PHP state under `/var/lib/php*` (session files: restricted).

**Mail (`L-MAIL`).** Local mailboxes receive cron output and alerts, so they can show what a
scheduled job printed; queues can show mail used to move data out. Potentially very large and
full of message content: P1, capped, restricted.

**Staging (`L-TMP`).** `/tmp` and `/var/tmp` hold dropped tools and archives. `/dev/shm` is
memory-backed, so anything found on disk under that mount point is a finding in itself. The
same holds for `/dev`: on disk it should hold no regular files, so `L-TMP-05` takes any that
exist. Device nodes are not files and do not match.

**Build leftovers and local scripts (`L-ROOT`, `L-SCR`).** The installer's kickstart file and
package log show how the machine was built; the kickstart file can hold a password hash
(`LOCAL-EXPERIENCE`). `L-ROOT-03` takes root's home at any depth, hidden working directories
included (P1, 100 MiB per file). `L-SCR-01` copies `/usr/local/bin` and `/usr/local/sbin`,
where administrators keep the scripts that cron calls: a hash alone would lose their content.
`L-SCR-02` copies shell, Perl and Ruby scripts under the usual application and data mount
points; Python files there are hashed only, because an application tree can hold tens of
thousands of them. All `HEURISTIC`.

**Memory on disk (`L-MEM`).** Swap and core dumps. systemd removes core files after a few days
while the journal entry survives (`MAN-COREDUMP`); the dump's metadata is in extended
attributes, which a plain copy does not carry. `/var/crash` is P1: a kdump `vmcore` there is
kernel memory. Swap-file names are guesses (`/swapfile*`, `/swap`, `/swap.img`); the real one
is in `/etc/fstab`.

**Filesystem metadata (`L-FS`).** The journal (section 3) and the unpartitioned gaps. The
locate database (`L-FS-03`, `HEURISTIC`) is a list of every file name as of the last
`updatedb` run: compared with the listing it names files deleted since, without any recovery.

## 5. Timestamps and time zones

1. **Inode times.** The listing gives `mtime` (content), `ctime` (inode change, not creation),
   `atime` (access), `crtime` (creation, ext4 with large inodes only) and `dtime` (deletion).
   ext3 has no creation time. The listing writes all of them as UTC.
2. **No opened source documents a Linux counterpart of the `$SI`/`$FN` comparison.**
   `ATTACK-T1070-006` describes timestomping in general. Comparing `mtime` with `ctime` and
   `crtime` (an old content time on a file whose inode changed, or was created, inside the
   incident window) is this skill's inference: use it to find leads, not to conclude.
3. **Access times depend on mount options.** Whether and how often `atime` is updated is set
   per filesystem when it is mounted. The opened sources do not describe those options, so no
   default is asserted here: read the options column of the image's `/etc/fstab`, and treat
   `atime` as "last access no earlier than this" at best. Where access times were being
   updated, files read during the incident window can be found by `atime`; an earlier round
   used exactly that to scope what an intruder read (`LOCAL-EXPERIENCE`).
4. **Times can be wrong.** Clock errors and deliberate changes both happen, and copying can
   alter times (`NIST-800-86` §4.2.3). The listing made from the image is the record; the times
   on extracted copies mean nothing. Note for each timestamp source whether it is local time or
   UTC (`RFC3227`).
5. **Never mount the image to look.** A read-only mount of ext3/ext4 still replays the journal
   and writes to the device (`KERNEL-EXT4`, `MAN-MOUNT`). That changes the image hash and
   consumes the journal copies that deleted-file analysis depends on. If a standard tool must
   mount, the options are `ro,noload` for ext3/ext4 and `ro,norecovery` for XFS (`KERNEL-XFS`,
   `MAN-XFS`), on a read-only device, with the image hashed before and after.
6. **A filesystem flagged `needs_recovery` was captured while mounted.** The view without
   replay lacks the last uncommitted changes, so very recent files can look stale. If the disks
   of one machine were exported at different times they will not agree with each other; compare
   last-mount and last-write times and the LVM metadata sequence number across disks
   (`LOCAL-EXPERIENCE`).
7. **Log time bases:**

| Log | Time base | Source |
|---|---|---|
| `wtmp`, `btmp` | Binary records with a time field (`ut_tv`); zone not stated | `MAN-UTMP` |
| Text syslog files (`messages`, `secure`, `auth.log`, `cron`, `maillog`) | Not stated by the opened sources | none; establish from the image |
| Journal | Binary; zone not stated by the opened page | `MAN-JOURNALD` |
| Audit log | Time base not recorded in the research; `proctitle` and syscall arguments are hex-encoded | `RH9-AUDIT` |
| Apache, nginx access logs | Defined by the configured log format; zone not recorded in the research | `APACHE-LOGS`, `NGINX-LOG` |
| PostgreSQL, MySQL logs | Configuration-defined | `PG-LOGS`, `MYSQL-LOGS` |

   For any log without a stated zone, read the host's zone from the image (`/etc/localtime`,
   `/etc/timezone`, `/etc/sysconfig/clock`: names from general practice, not from an opened
   source, so confirm they exist) and cross-check one event against a log that is known to be
   UTC or carries an offset. When the incident window was given in local calendar days, widen
   it to cover both readings (`LOCAL-EXPERIENCE`).

## 6. Version differences

| Area | Older (RHEL/CentOS 5, 6) | Newer | Source |
|---|---|---|---|
| Start-up | SysV scripts and `rc*.d` links; Upstart on RHEL 6 (`/etc/init`) | systemd units and timers | `FA-LINUX`, `UAC` |
| System log | Text files under `/var/log`; rsyslog replaces sysklogd on RHEL 6. RHEL 5 details were not sourced. | The same text files where rsyslog is installed, plus the journal when persistent | `RH6-LOGS`, `RH9-LOGS`, `MAN-JOURNALD` |
| Authentication log name | `secure` (RHEL family) | `secure` (RHEL family), `auth.log` (Debian family) | `FA-LINUX` |
| Login records | `wtmp` / `btmp` / `lastlog` | The same, or `/var/lib/wtmpdb` and the `lastlog2` database under `/var/lib/lastlog` on the newest distributions | `VR-LINUX`, `MAN-LASTLOG2` |
| RPM database | `/var/lib/rpm` | `/usr/lib/sysimage/rpm` on SUSE and newer Fedora-derived systems (not sourced) | `HEURISTIC` |
| Boot-time modules | `/etc/modules.conf`, `/etc/modprobe.conf` | `/etc/modules`, `/etc/modules-load.d/` | `FA-LINUX` for the first name; the others are not sourced |
| Package history | `yum` (`/var/log/yum.log`, `/var/lib/yum`: not confirmed by an opened source) | DNF logs under `/var/log`, state under `/var/lib/dnf` | `MAN-DNFCONF` |
| Filesystem | ext3: no creation time, indirect blocks, pointers zeroed on delete | ext4 with extents and `crtime`; XFS is common on newer RHEL-family systems and is read here (v5 has `crtime`, v4 does not) | `WOOD-EXT3`, `LOCAL-EXPERIENCE` |
| Core dumps | Location depends on `core_pattern` (not sourced) | `/var/lib/systemd/coredump` | `MAN-COREDUMP` |
| `/var/run`, `/dev/shm` | May be on disk | tmpfs: empty in a dead image | `UAC` |
| Audit rules | `/etc/audit/audit.rules` | Generated from `/etc/audit/rules.d/` at service start | `RH9-AUDIT` |

## 7. When a default is uncertain

Check the image; do not assume.

- **Which log daemon and where it writes.** Read `/etc/rsyslog.conf`, `/etc/rsyslog.d/*` or
  `/etc/syslog-ng/syslog-ng.conf` (`FA-LINUX`). They also show whether logs were forwarded to
  another host, which may hold a copy the attacker could not edit.
- **Whether the journal is persistent.** `/var/log/journal` exists or it does not.
- **Whether auditd was recording anything useful.** Read the rules, and `max_log_file_action`
  in `auditd.conf`, which decides between overwriting and keeping (`RH9-AUDIT`).
- **Where a service keeps data.** Read its configuration from the image. Environment variables
  and defaults on the analysis host say nothing about the image.
- **Whether a path in a plan exists and holds what the plan says.** Count live entries only; a
  listing mixes live and deleted entries, and counting both inflated an earlier plan forty-fold
  (`LOCAL-EXPERIENCE`).
- **Whether the patterns were enough.** The decisive check ignores the lists: take every live
  file created or changed in the incident window, subtract what was extracted, and explain the
  remainder. Both earlier rounds found real gaps this way (`LOCAL-EXPERIENCE`).

## 8. Recognising roles from the listing

| Evidence in the listing | Role list |
|---|---|
| `/etc/httpd`, `/etc/apache2`, `/etc/nginx`, `/var/log/httpd`, `/var/log/nginx`, a populated `/var/www` | `role-webserver-linux` |
| `/var/lib/mysql`, `/var/lib/pgsql`, `/var/lib/postgresql`, `my.cnf`, `postgresql.conf` | `role-database-linux` |
| `/var/lib/docker`, `/etc/docker`, `/var/lib/kubelet`, `/var/lib/containers` | `role-container-host` |
| `server.xml`, `webapps`, `WEB-INF`, `*.war`, `catalina.out`, a Java runtime under `/opt` or `/usr` | `role-java-appserver` |
| An FTP/SFTP/managed-transfer product directory (often under `/opt`), FTP daemon configuration in `/etc`, accounts whose shell or home marks them as transfer-only | `role-file-transfer` |
| `/u01`, an `oraInventory` directory, `/etc/oratab`, `diag/rdbms` | `role-oracle` |
| `standalone` or `domain` with `configuration` below it (JBoss, WildFly); `domains/<name>/config/config.xml` (WebLogic) | `role-java-appserver` |

These directory names are recognition hints from general practice, not sourced defaults. Confirm
with the start-up configuration collected by `L-INIT` and `L-CRON` (what actually starts), the
package database, and the top-level directories of **every** volume: software installed by hand
appears there and nowhere else. A machine usually has several roles; apply every list that fits,
then read `artifacts-roles.md` for the application data no list knows.
