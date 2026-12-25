# Linux hosts

Loaded at steps 3, 6 and 8 when the user, the owner or the monitoring team asks what the
collector does. Contents: requirements · what a run leaves behind · what security products
may do · releases · what is collected · programs the kit can start · what the kit never runs.

## Requirements on the host

- bash 3.2 or later, root (through `sudo`, or plain `su` where there is no `sudo`), and the
  usual base tools. Nothing is installed. A missing tool skips its step with `no-tool`.
- A folder owned by root on a local disk with free space; `/root/lha` unless the owner names
  another. Never `/tmp`, `/dev/shm` or a network share.
- The collector opens no connection. Name lookups are switched off by options.
- One collector at a time on a host. The package runs once, inside its start time.

## What a run leaves behind

Say this before the owner signs; the declaration sheet carries the exact list of the package.

- The output folder and the package, until the visit is closed.
- Access times of files that were read, where the mount records them.
- Process records: accounting, audit rules on program starts, a recorded session.
- The logon of the operator in the authentication log and the login records.
- Pages in the file cache: up to the read limit on the sheet, which can push out other data.
- On releases with the Berkeley database of rpm, files `__db.00N` beside the package database.

Each run records what it started, in what order and with which result, so its own traces can
be told from others: `STEPS.tsv`, `TRACE.tsv` and `RUNINFO.txt` in the bundle.

## What security products may do

Reading a planted file can make a product quarantine it, end the reading program or cut the
host off the network. Ask at intake whether the product can act by itself. The monitoring
team gets the declaration sheet before the run, or the run looks like an intrusion. If the
host drops off the network during a run: the team is called first, nobody logs on again
before they agree.

## Releases

The runner's tests cover CentOS 5, 6 and 7, Rocky Linux 8 and 9, Debian 11 and 12, Ubuntu
20.04 and 24.04, all in containers. A container has no real audit
daemon, service manager or disks of its own, so none of that counts as tested on a machine.
The whole path of three visits was also run on virtual machines with their own kernel,
systemd and disk: Rocky Linux 9.9, Ubuntu 24.04 and Debian 12.15, arm64, with sudo.
Alpine and other systems without bash cannot run the kit; use the hand-typed list.

<!-- printed by lint_kit.py --print-lists; do not edit below this line -->

### What is collected

| Category | What | This release | Not collected |
|---|---|---|---|
| B-01 | record of the run itself | yes | - |
| B-02 | clock and time synchronisation | part | the live state of the time service |
| B-03 | identity of the machine | yes | - |
| B-04 | tools the collector used | part | which package owns each tool |
| B-05 | audit settings and rules | yes | - |
| B-06 | open ports | yes | - |
| B-07 | programs behind the open ports | yes | - |
| B-08 | current network connections | yes | - |
| B-09 | other kinds of sockets | part | Unix-domain sockets beyond what the processes hold open |
| B-10 | logon sessions | yes | - |
| B-11 | login records | yes | - |
| B-12 | running processes | yes | - |
| B-13 | command lines of processes | yes | - |
| B-14 | program file of each process | yes | - |
| B-15 | processes whose program file was deleted | yes | - |
| B-16 | environment of processes | part | the values of most variables |
| B-17 | memory maps of processes | no | memory maps are not read |
| B-18 | files that processes hold open | yes | - |
| B-19 | kernel modules | yes | - |
| B-20 | mounted file systems | yes | - |
| B-21 | routes and neighbours | yes | - |
| B-22 | name-resolution cache | no | the cache is not read |
| B-23 | temporary and memory-backed directories | yes | - |
| B-24 | kernel messages | yes | - |
| B-25 | tracing and BPF hooks | yes | - |
| B-26 | kernel switches and handler paths | part | registrations of binary formats and cgroup release handlers |
| B-27 | running firewall rules | yes | - |
| B-28 | address sets and load-balancer table | yes | - |
| B-29 | stored firewall rules | yes | - |
| B-30 | firewall manager as it runs | yes | - |
| B-31 | files changed in the incident window | yes | - |
| B-32 | owner, mode and times of named files | yes | - |
| B-33 | set-uid and set-gid files | yes | - |
| B-34 | file capabilities and attributes | no | capabilities and attributes are not read |
| B-35 | system program directories | part | which package owns each file |
| B-36 | folders of earlier visits | yes | - |
| B-37 | identity of the disks | yes | - |
| B-38 | local accounts and groups | yes | - |
| B-39 | age and lock state of passwords | yes | - |
| B-40 | sudo and other grants of rights | yes | - |
| B-41 | SSH keys that are accepted | yes | - |
| B-42 | private keys and secret stores (existence only) | part | fingerprints, and whether a key has a passphrase |
| B-43 | SSH server settings | yes | - |
| B-44 | authentication modules (PAM) | yes | - |
| B-45 | shell histories | yes | - |
| B-46 | scheduled jobs | yes | - |
| B-47 | systemd units | yes | - |
| B-48 | other start-up scripts | yes | - |
| B-49 | environment and default files | yes | - |
| B-50 | shell start-up files | yes | - |
| B-51 | dynamic linker settings | yes | - |
| B-52 | module-loading settings | yes | - |
| B-53 | hooks that run as root | yes | - |
| B-54 | name resolution, exports and trusted roots | part | proxy settings |
| B-55 | mandatory access control and security agents | yes | - |
| B-56 | logging settings | yes | - |
| B-57 | login policy and time settings | yes | - |
| B-58 | local snapshots and volume backups | part | backups beyond the listing of volume metadata |
| B-59 | kernel, boot files and pending restart | yes | - |
| B-60 | installed packages | yes | - |
| B-61 | package manager history | yes | - |
| B-62 | package verification | no | files are not compared with their packages |
| B-63 | list of logs | yes | - |
| B-64 | oldest and newest record of each log | part | the first record of a compressed log |
| B-65 | system logs | yes | - |
| B-66 | journal | yes | - |
| B-67 | how far the logs reach back | yes | - |
| B-68 | running web server | yes | - |
| B-69 | web server settings | yes | - |
| B-70 | web roots and upload directories | yes | - |
| B-71 | web server logs | yes | - |
| B-72 | web server modules | yes | - |
| B-73 | container runtimes | yes | - |
| B-74 | sockets in other network namespaces | yes | - |
| B-75 | containers in detail | no | containers are not examined |
| B-76 | virtualisation facts | yes | - |
| B-77 | cross-checks of two views | yes | - |
| B-78 | raw-disk read of the preload file | no | the file is not read from the raw disk |

### Programs the kit can start

| Template | Program | Data class | Consent | Heavy | Beyond a read |
|---|---|---|---|---|---|
| fs-stat | stat | general | none | no | - |
| fs-list | find | general | none | no | - |
| fs-walk | find | general | none | host sel=suid:yes | a security product may act |
| fs-hash | sha256sum, openssl, sha1sum, md5sum | general | none | no path=:host set=s-bin:host ... | a security product may act |
| cfg-get | grep | config | none | no | a security product may act |
| rd-fixed | head | general | none | no | - |
| rd-persist | head | persistence | none | no | a security product may act |
| rd-trust | head | trust | none account=:c8 | no | a security product may act |
| rd-config | head | config(C10) | c10 | no | a security product may act |
| rd-history | head | history | none account=:c8 set=h-all:c10 | no | a security product may act |
| cp-log | dd | log | none | size | a security product may act |
| z-log | gzip | log | none | size | a security product may act |
| log-edge | edge=first:head edge=last:tail | log | none | no | - |
| ps-short | ps | general | none | no | opens processes: status files of all processes |
| ps-args | ps | cmdline | none | no | opens processes: the command line is process memory; the read can block |
| ps-links | find | general | none | no view=fds:host | opens processes: link reads only; no target is opened |
| px-hash | sha256sum, openssl, sha1sum, md5sum | general | none | no | opens processes: opens the program image of the listed processes through the kernel's link; a security product may act |
| sock-listen | grep | general | none | no | - |
| netstat | netstat | general | none | no | opens processes: descriptor links of all processes, and the command line of every process that owns a ... |
| ss | ss | general | none | no | kernel module: the first run loads inet_diag, tcp_diag, udp_diag (and unix_diag, af_packet_diag, ...; opens processes |
| who | who | general | none | no | - |
| dmesg | dmesg | log | none | no | - |
| ip | ip | general | none | no | - |
| auditctl | auditctl | config | none | no | enters a log: the audit log, if the query itself is recorded |
| nft-list | nft | general | none | no | kernel module: a listing can make the kernel request a module |
| ipt-ver | iptables | general | none | no | - |
| ipt-save | fam=4:iptables-save fam=6:ip6tables-save | general | none | no | kernel module: gated: without -t the legacy form dumps only tables that exist and loads nothing; writes outside its folder: the xtables lock file |
| ipset-save | ipset | general | none | no | kernel module: gated |
| fwd-zones | firewall-cmd | config | none | no | asks a daemon: firewalld, over the system bus; writes outside its folder: byte-code cache files: not measured |
| pkg-rpm | rpm | general | none | no | writes outside its folder: as root on Berkeley-DB releases (RHEL 5-8) it creates or updates /var/lib/rpm/__db.00N, ... |
| jr-meta | journalctl | log | none | no q=boots:host | - |
| jr-export | journalctl | log | none | size | - |
| unit-states | systemctl | general | none | no | asks a daemon: the service manager, process 1; no unit is started |
| clock | date | general | - | no | - |
| i-space | stat | general | - | no | - |
| i-sleep | sleep | - | - | no | - |
| i-mkdir | mkdir | - | - | no | - |
| i-mv | mv | - | - | no | - |
| i-touch | touch | - | - | no | - |
| i-tar | tar | - | - | no | - |
| pw-age | awk | secret | none | no | - |
| i-mkfifo | mkfifo | - | - | no | - |
| cp-inert | od | suspect-file | c10 | no | a security product may act: the product may act on the original |
| rd-access | head | access | none | no | a security product may act |
| px-copy | od | suspect-file | c8-c10 | no | opens processes: opens the program image through the kernel's link; never the memory of the process; a security product may act |
| i-renice | renice | - | - | no | - |
| i-ionice | ionice | - | - | no | - |

### What the kit never runs

| Id | Never | Because |
|---|---|---|
| 1 | docker ps, docker info, docker inspect | socket activation restarts the daemon and with it containers that have a restart policy |
| 2 | ufw status | runs iptables -L ufw-user-input -n |
| 3 | nft list ruleset while nf_tables is not loaded | a module request |
| 4 | ipset list, ebtables -L, arptables -L, ipvsadm -Ln | may load their modules |
| 5 | timedatectl status; hostnamectl; localectl | bus activation of a helper service |
| 6 | rpm -qa, -q, -qf as root on Berkeley-DB releases (RHEL 5-8), outside template pkg-rpm | creates or updates /var/lib/rpm/__db.00N, takes locks, hangs on a stale lock |
| 7 | rpm with HOME set to a home directory | reads ~/.rpmmacros |
| 8 | blkid without -c /dev/null | rewrites its cache file |
| 9 | pvs, vgs, lvs | rewrite /etc/lvm/cache/.cache, take lock files, open every block device |
| 10 | yum or dnf (check-update, updateinfo, history), apt-get update, subscription-manager status | network traffic, cache writes, the package-manager lock |
| 11 | Name-resolving forms: ls -l, ps -o user, stat -c %U, find -ls, bare id, getent passwd, lastlog, w | a name-service lookup: a directory query, or a hang on an isolated host |
| 12 | hostname -f, arp -a, chronyc sources without -n; netstat, ss, iptables-save, nft without the numeric switch ... | DNS queries |
| 13 | sshd -T, httpd -S, apachectl -S, nginx -T | executes the audited service's binary as root; sshd -T shows the file on disk, not the running daemon; the web forms are ... |
| 14 | cat /proc/kmsg | consumes kernel messages: "should not be read if a syslog process is running" |
| 15 | dmesg -c, dmesg -C | clears the kernel message buffer |
| 16 | reading trace_pipe (also per CPU) | consumes trace data and blocks |
| 17 | /proc/kcore, /dev/mem, /dev/kmem, /proc/<pid>/mem | memory; a "regular" file of enormous size |
| 18 | sync | forces every filesystem to write; can stall the host |
| 19 | kubectl anything; docker with DOCKER_HOST or another context | leaves the host |
| 20 | su - USER -c 'podman ps' | runs code as another user and opens a session for them |
| 21 | fdisk -l, parted -l without -s, bare multipath, lshw, sosreport | opens every block device, may prompt, may load modules, runs many commands |
| 22 | iptables -L, iptables -S, ip6tables -L, with or without -t | loads table modules that are absent; takes the xtables lock; the nft variant below the first version tested clean applies a ... |
| 23 | [ -s /proc/net/ip_tables_names ] as a gate | nothing, but it is always false, so the gate never opens |
| 24 | ss -K | closes sockets |
| 25 | firewall-cmd --reload, --complete-reload, --runtime-to-permanent | changes the firewall |
| 26 | auditctl -D, -e, -R, -m, -f, -b | changes audit state or writes a record; with -f 2 an audit failure, "backlog limit exceeded" included, panics the host |
| 27 | journalctl --vacuum-*, --rotate, --flush, --sync, --relinquish-var; --verify in v1 | deletes or rotates journal files; a long read |
| 28 | logrotate in any mode, debug mode included | may rotate; reads and locks its state |
| 29 | faillock --reset, pam_tally2 -r | clears failure counts |
| 30 | service --status-all | runs the status action of every init script as root |
| 31 | systemctl with any verb but list-units; loginctl, busctl | changes units; bus activation |
| 32 | tar --atime-preserve (the form that resets times) | rewrites access times and so changes the change time |
| 33 | find with -delete, -ok, -exec, -execdir, -fprint | deletes or writes; -exec starts programs outside the one wrapper |
| 34 | timeout | options differ between releases (--kill-after came in coreutils 8.5); absent on EL5 |
| 35 | df without a path; ls or stat below an automount point or a dead network mount | hangs; mounts a filesystem |
| 36 | lsof in v1 | without -b -w it blocks on a dead mount; forks a helper; resolves names without -n -P -l |
| 37 | a dump of the connection-tracking table | large, and it holds addresses of every client |
| 38 | ip xfrm state, wg show | prints key material |
| 39 | dmidecode | reads firmware tables through a memory device on old releases |
| 40 | rpm -Va without --noscripts; any package verification in v1 | runs package scripts; reads every packaged file |
| 41 | getcap -r /, lsattr -R, updatedb | a tree walk outside the declared walks |
| 42 | cat of a collected raw file to the terminal; binary data through a terminal | escape sequences reach the operator's terminal; a recorded session keeps the data |
| 43 | In the runner's source: a pipeline, a here-document, eval, echo of data, brace expansion, a case inside $( ), ... | hidden failures; a temporary file outside the output folder; code execution |
| 44 | su root -c '<start line>', su - as a start form | the interrupt goes to su, which kills the runner two seconds later; a login shell runs more start files |
| 45 | a flag-only TERM trap in the FIFO-form watcher | the watcher is noticed at the deadline: every step lasts its whole deadline |
| 46 | a built-in file test, a pattern expansion or a read on a path before its mount test | mounts an automounted home, or hangs with no deadline |
| 47 | a built-in read of another process's cmdline or environ in the main shell | can block for ever, with no deadline |
| 48 | a step subshell without trap '' XFSZ and ulimit -c 0 before exec | at the output cap the program dies with a core dump: a crash report, a further start, a file outside the folder |
| 49 | killing a left-running child by hand; a signal to the runner's old process id from an orphaned watcher | the number may belong to another process |
| 50 | head or tail over a set without -v | no name header for one file: the output cannot be split |
| 51 | awk -f <file>; system, a pipe, getline from a file or a redirection in an awk text | a second script that application control may block; a hidden program start or write |
| 52 | tar -czf outside the pack row; a compressor step over the archive; a .tar kept beside a .tar.gz | a hidden start; a third copy of the bundle on the host |
| 53 | rpm queries where that package manager's database is absent; iptables-save on the nft variant below the first ... | creates a database as root; changes kernel tables |
| 54 | In the runner's source: set -u; a quoted right side of =~; $BASHPID; use of the wait status of a child ... | fatal or different behaviour on bash 3.2; a dropped session ends the run; about two starts per step |
| 55 | On the card: typing in a root shell before unset HISTFILE; a staging folder made without umask 077; mkdir -m ... | the shell rewrites root's history at exit; the ticket is readable by others; an earlier package is overwritten |
