#!/bin/bash
# A stand-in for the runner, for tests only: it writes a probe bundle in the real format from a
# handful of templates and records every other step as skipped (no-tool). It checks nothing the
# real runner checks, is no kit file, and package.py cannot package it. Containers only.
#
#   stub_runner.sh PACKAGE OUT
set -u
export LC_ALL=C TZ=UTC0
if [ ! -e /.dockerenv ] && [ ! -e /run/.containerenv ]; then
  echo "stub_runner.sh runs in a container only" >&2
  exit 2
fi
P=$1
OUT=$2
TAB=$'\t'
SEQ=0

val() {            # the first value of a ticket key
  local k v
  while IFS='=' read -r k v; do
    if [ "$k" = "$1" ]; then printf '%s' "$v"; return; fi
  done < "$P/ticket"
}
up() { read -r UP _ < /proc/uptime; }
sha() { sha256sum "$1" | cut -c1-64; }

NONCE=$(val nonce)
STAGE=$(val stage)
NAME=b${NONCE:0:8}-$STAGE
T=$OUT/$NAME
umask 077
mkdir -p "$T/raw" "$T/files" "$T/logs"
: > "$T/FILES.tsv"
: > "$T/TRACE.tsv"
: > "$T/STEPS.tsv"

begin() {          # id template serves pid start limit
  SEQ=$((SEQ + 1))
  up
  printf 'B\t%s\t%s\t0\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$SEQ" "$1" "$2" "$3" "$UP" "$SECONDS" "$4" "$5" "$6" >> "$T/STEPS.tsv"
}
end() {            # id status exit-code
  up
  printf 'E\t%s\t%s\t0\t%s\t%s\t-\t-\t-\t-\t%s\t%s\t-\tbytes\n' "$SEQ" "$1" "$2" "$3" "$UP" "$SECONDS" >> "$T/STEPS.tsv"
}
run() {            # id template serves program words...
  local id=$1 tpl=$2 srv=$3 rc st pid
  shift 3
  printf '%s\n' "$@" > "$T/raw/$id.cmd"
  "$@" > "$T/raw/$id.out" 2> "$T/raw/$id.err" < /dev/null &
  pid=$!
  begin "$id" "$tpl" "$srv" "$pid" 1 1024
  wait "$pid"
  rc=$?
  st=collected
  [ -s "$T/raw/$id.out" ] || st=empty
  end "$id" "$st" "$rc"
}
skip() {
  begin "$1" "$2" "$3" - - -
  end "$1" "skipped (no-tool)" -
}
reader() {         # id serves cap files...: head -v over the files that exist, one absent row for each other
  local id=$1 srv=$2 cap=$3 f n=0 have=()
  shift 3
  for f in "$@"; do
    if [ -r "$f" ]; then
      n=$((n + 1))
      have+=("$f")
      printf '%s\t0\t%s\t-\t-\t-\t-\t-\t%s\n' "$id" "$n" "$f" >> "$T/FILES.tsv"
    else
      printf '%s\t0\t-\tabsent\t-\t-\t-\t-\t%s\n' "$id" "$f" >> "$T/FILES.tsv"
    fi
  done
  run "$id" rd-fixed "$srv" /usr/bin/head -c "$cap" -v -- "${have[@]}"
}
clock() {          # HOSTCLOCK from one instant
  local s l o z
  read -r s l o z < <(date '+%s %Y-%m-%dT%H:%M:%S %z %Z')
  up
  printf 'HOSTCLOCK utc=%sZ local=%s zone=%s offset=%s uptime=%s\n' "$(date -u -d "@$s" '+%Y-%m-%dT%H:%M:%S')" "$l" "$z" "$o" "$UP" >> "$T/RUNINFO.txt"
}
s0_proc() {        # pid parent ruid euid state tty flags command start, parted by TAB
  local d l r c u e a b x
  for d in /proc/[0-9]*; do
    read -r l < "$d/stat" || continue
    r=${l##*) }
    c=${l#*(}
    c=${c%)*}
    u=
    e=
    while read -r a b x _; do
      if [ "$a" = Uid: ]; then u=$b; e=$x; break; fi
    done < "$d/status"
    set -- $r
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "${d#/proc/}" "$2" "$u" "$e" "$1" "$5" "$7" "$c" "${20}"
  done
}
own() {            # id serves function
  begin "$1" built-in "$2" - - -
  "$3" > "$T/raw/$1.out" 2> /dev/null
  end "$1" collected -
}
s0_sock() { cat /proc/net/tcp /proc/net/udp; }

# The gate lines: what a container can say, by short reads.
read -r HOST < /proc/sys/kernel/hostname
read -r L1 _ < /proc/loadavg
read -r ONE < /proc/1/comm
CPUS=$(grep -c '^cpu[0-9]' /proc/stat)
MT=0
MA=0
while read -r k v _; do
  case $k in
    MemTotal:) MT=$v ;;
    MemAvailable:) MA=$v ;;
  esac
done < /proc/meminfo
PCT=$((10#${L1/./} / CPUS))
M=no
[ "$HOST" = "$(val expect-hostname)" ] && M=yes
RUNNER=-
[ -e "$P/kit/lha-collect.sh" ] && RUNNER=$(sha "$P/kit/lha-collect.sh")
up
{
  echo "format=lha-bundle/1"
  echo "kit-version=$(val kit-version)"
  echo "runner-sha256=$RUNNER"
  echo "kit-sha256=$(sha "$P/kit/SHA256SUMS")"
  echo "spec-sha256=$(sha "$P/spec")"
  echo "nonce=$NONCE"
  echo "stage=$STAGE"
  echo "mode=$(val mode)"
  echo "plan=$(val plan)"
  echo "pid=$$"
  echo "account=-"
  echo "bash=$BASH_VERSION"
  echo "GATE hostname host=$HOST ticket=$(val expect-hostname) match=$M"
  echo "GATE RUNNING AS uid=$UID euid=$EUID gid=0 caps=partial nnp=0 seccomp=2 context=unconfined ns-vs-pid1=same pidns=other userns=unknown hints=pid1:$ONE,runtime-marker,rootfs:overlay"
  echo "GATE audit halt=no halting=none actions=none space_left=unset admin_space_left=unset -f=unset -e=unset exec rule: no audit=unset log-fs=none source=files"
  echo "GATE core pattern=core"
  echo "GATE sessions total=unknown other=unknown waiting=unknown"
  echo "GATE preload entries=0 declared=0 undeclared=0 mapped-outside=0 deleted=0"
  echo "GATE loader-vars none"
  echo "GATE logind kill-user-processes=unknown"
  echo "GATE load cpus=$CPUS load1=$L1 load-pct=$PCT mem-avail-kib=$MA mem-total-kib=$MT over=none"
  echo "GATE workdir owner=0 mode=700 parents=root-only mount=/ type=overlay noexec=no"
  echo "GATE timer form=sleep"
  echo "GATE clock bracket=inside host=$(date -u '+%Y-%m-%dT%H:%M:%SZ') uptime=${UP%.*}"
} > "$T/RUNINFO.txt"
clock

STEPS="s0-proc s0-sock run-kit-stat run-kit-hash run-space0 run-mkdir run-mkfifo pre-clock pre-audit-status pre-audit-rules
run-cap-dd run-cap-tar p-dmesg keep-audit-old keep-jr-old pre-sock-listen pre-sock-udp p-sock-all p-netcfg pre-who p-sessions pre-ps
p-links pre-socks p-fds p-ps-args p-env pre-netstat-l p-netstat-a p-ss-l p-delexe p-mounts pre-mods p-moddir p-harden p-voldirs
p-volhash p-logins p-hist-meta p-hist-admin p-ident p-clockfiles p-ids p-hostkeys p-tools pre-accounts p-nss p-audit-conf p-never
pre-persist-stat pre-persist-hash pre-priv-hash pre-keys-stat pre-keys-hash p-persist p-persist-user p-keys p-access p-access-fw
pre-mac pre-backup pre-units pre-log-list p-log-jrn p-log-fwd p-log-rot p-logrot-state p-log-derived-list p-log-derived pre-log-first
pre-log-last p-jr-boots p-jr-header x-sock-listen x-sock-udp x-netstat-l x-ps x-links x-mods x-moddir x-trace x-bpf keep-ju keep-j
keep-logs keep-derived epi-mods epi-units epi-sock-listen epi-sock-udp epi-clock"
FMT='%D %i %n %m %U %G %s %A@ %T@ %C@ %y %p\0%l\0'
for s in $STEPS; do
  case $s in
    s0-proc) own "$s" B-12 s0_proc ;;
    s0-sock) own "$s" B-07 s0_sock ;;
    pre-clock | epi-clock) run "$s" clock B-02 /usr/bin/date '+%s %Y-%m-%dT%H:%M:%S %z %Z' ;;
    pre-who) if [ -x /usr/bin/who ]; then run "$s" who B-10 /usr/bin/who -a; else skip "$s" who B-10; fi ;;
    pre-ps | x-ps) if [ -x /usr/bin/ps ]; then run "$s" ps-short B-12 /usr/bin/ps -e -o pid,ppid,uid,gid,stat,lstart,comm; else skip "$s" ps-short B-12; fi ;;
    pre-accounts) reader "$s" B-38 4194304 /etc/passwd /etc/group /etc/passwd- ;;
    p-ident) reader "$s" B-03 65536 /proc/sys/kernel/hostname /proc/sys/kernel/osrelease /proc/version /etc/os-release /etc/redhat-release \
      /etc/debian_version /etc/machine-id /sys/class/dmi/id/product_uuid /sys/class/net/*/address ;;
    p-clockfiles) reader "$s" B-02 65536 /proc/uptime /proc/sys/kernel/random/boot_id /etc/timezone ;;
    p-tools) run "$s" fs-hash B-04 /usr/bin/sha256sum -- /bin/bash /usr/bin/head /usr/bin/find /usr/bin/sha256sum ;;
    pre-log-list) run "$s" fs-list B-63 /usr/bin/find /var/log -xdev -mindepth 1 -maxdepth 2 -printf "$FMT" ;;
    *)
      # template and category of a step this stub does not run: from the spec, else from the list the harness passes
      line=$(grep -h "id=$s${TAB}" "$P/spec" fixed-steps.txt | head -n 1)
      tpl=${line#*template=}
      srv=${line#*serves=}
      skip "$s" "${tpl%%"$TAB"*}" "${srv%%"$TAB"*}"
      ;;
  esac
done
clock
echo "skipped (load): 0" >> "$T/RUNINFO.txt"
echo "run=complete" >> "$T/RUNINFO.txt"

# The first manifest, then its own end record, then the final manifest and the one archive.
sums() {
  local f
  for f in "$@"; do
    case $f in *.err) [ -s "$f" ] || continue ;; esac
    sha256sum "$f"
  done
}
begin run-manifest0 fs-hash B-01 "$$" 1 1024
FIRST=$(cd "$T" && sums RUNINFO.txt STEPS.tsv FILES.tsv TRACE.tsv raw/*)
printf '%s\n' "$FIRST" > "$T/MANIFEST0.sha256"
: > "$T/raw/run-manifest0.out"
end run-manifest0 empty 0
FINAL=$(cd "$T" && sums RUNINFO.txt STEPS.tsv FILES.tsv TRACE.tsv MANIFEST0.sha256 raw/*)
printf '%s\n' "$FINAL" > "$T/MANIFEST.sha256"
tar -czf "$OUT/$NAME.tar.gz" -C "$OUT" -- "$NAME"
echo "MANIFEST sha256=$(sha "$T/MANIFEST.sha256") bytes=$(wc -c < "$T/MANIFEST.sha256")"
