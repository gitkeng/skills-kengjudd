#!/bin/bash
# lha-collect.sh reads one Linux host for an audit. It writes only below --out, starts only the
# programs of templates.tsv, each through run_step, and prints facts, never a verdict.
# bash 3.2 to 5.2. A region runs from its mark to the next one; the kinds fixed, guard and plain
# say what a field fix may touch. Variables with the prefix n_ hold checked numbers only.
# shellcheck disable=SC2209,SC2100 # words such as none, and step names with a hyphen, are text here
# shellcheck disable=SC2034,SC2154 # T_ and n_max_ are set by name; some are read in one arm only
#@region start fixed
trap '' PIPE                       # a dropped session must not end the run
set -C; set +B; set -f             # -f is taken off in one line of look()
IFS=$' \t\n'
F_DL=''; F_INT=''; F_HUP=''; STOP=0; HUPPED=0; AT_END=0; FORM=sleep
SELF=$0
env_names() {            # env_names FILE: NAMES, by commas; n_odd: names that are no plain word
  local e k
  NAMES=''; n_odd=0
  while IFS= read -r -d '' e; do
    k=${e%%=*}
    case "$k" in
      ''|*[!A-Za-z0-9_]*) n_odd=$(( n_odd + 1 )) ;;
      *) NAMES="$NAMES${NAMES:+,}$k" ;;
    esac
  done < "$1"
}
if [ "$LHA_CLEAN" != 1 ]; then
  env_names /proc/self/environ
  exec /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C TZ=UTC0 HOME=/ LHA_CLEAN=1 \
    LHA_ENV0="$NAMES" /bin/bash "$SELF" "$@"
fi
trap on_exit EXIT
trap 'F_INT=1; STOP=1' INT TERM
trap 'F_HUP=1; HUPPED=1' HUP
trap 'F_DL=1' USR1
cd /
umask 077
# the initial block holds six names and nothing else; BADENV: the first other
env_test() {
  local k
  env_names /proc/self/environ
  BADENV=''
  [ "$n_odd" -eq 0 ] || BADENV='no-plain-name'
  cut_at ' ' "${NAMES//,/ }"
  for k in "${C[@]}"; do
    case "$k" in PATH|LC_ALL|TZ|HOME|LHA_CLEAN|LHA_ENV0) ;; *) BADENV=$k ;; esac
  done
  [ -z "$BADENV" ]
}
#@region lookup fixed
find_tool() {            # T_<name> = the first executable file of that name; unset: there is none
  local d v=T_${1//[!a-z0-9]/_}
  for d in /usr/sbin /usr/bin /sbin /bin; do
    if [ -f "$d/$1" ] && [ -x "$d/$1" ]; then
      printf -v "$v" '%s' "$d/$1"
      TOOLS="$TOOLS$d/$1 "
      return 0
    fi
  done
  return 0
}
#@region tools plain
find_tool stat
find_tool find
find_tool sha256sum
find_tool openssl
find_tool sha1sum
find_tool md5sum
find_tool grep
find_tool head
find_tool dd
find_tool gzip
find_tool tail
find_tool ps
find_tool netstat
find_tool ss
find_tool who
find_tool dmesg
find_tool ip
find_tool auditctl
find_tool nft
find_tool iptables
find_tool iptables-save
find_tool ip6tables-save
find_tool ipset
find_tool firewall-cmd
find_tool rpm
find_tool journalctl
find_tool systemctl
find_tool date
find_tool sleep
find_tool mkdir
find_tool mv
find_tool touch
find_tool tar
find_tool awk
find_tool mkfifo
find_tool od
find_tool renice
find_tool ionice
#@region timer fixed
up() {                   # UPT: the kernel's uptime as printed; n_up: its whole seconds
  read -r UPT _ < /proc/uptime || return 1
  num "${UPT%%.*}" || return 1
  n_up=$(( n_num ))
}
self() {                 # of the shell that calls it: SP pid, PP parent, NI nice value, BT start
  local line rest
  read -r line < /proc/self/stat || return 1
  SP=${line%% *}
  rest=${line##*) }      # K31: the split at the last ")"; field f of the line is word f - 2
  set -- $rest           # K17: marked line
  PP=$2; NI=${17}; BT=${20}
}
same() {                 # same PID STARTTIME: is that number still the recorded process?
  local want=$2 line rest
  read -r line 2>/dev/null < "/proc/$1/stat" || return 1
  rest=${line##*) }
  set -- $rest           # K17: marked line
  [ "${20}" = "$want" ]
}
mine() {                 # mine PID: is it still a child of this shell? ST: its state
  local line rest
  ST=''
  read -r line 2>/dev/null < "/proc/$1/stat" || return 1
  rest=${line##*) }
  set -- $rest           # K17: marked line
  ST=$1
  [ "$2" = "$ME" ]
}
start_of() {             # start_of PID: CS = its start time, empty when it has ended; for the
  local line rest        # start-up scan also CN name, ST state, CP parent, CT terminal, CF flags
  CS=''; CN=''
  read -r line 2>/dev/null < "/proc/$1/stat" || return 1
  CN=${line#*"("}; CN=${CN%")"*}
  rest=${line##*) }
  set -- $rest           # K17: marked line
  ST=$1; CP=$2; CT=$5; CF=$7; CS=${20}
}
nap() {                  # nap SECONDS: one timed wait in the form in use; no status is used
  local s
  case "$FORM" in
    fifo) read -r -t "$1" _ <&9 ;;
    *)    /bin/sleep "$1" & s=$!
          wait "$s" 2>/dev/null
          mine "$s" && kill -TERM "$s" 2>/dev/null   # a trapped signal cut the wait
          wait "$s" 2>/dev/null ;;
  esac
  return 0
}
orphan() {               # orphan CHILD STARTTIME KILLPOLICY GRACE: the runner is gone
  same "$1" "$2" || exit 0
  kill -TERM "$1" 2>/dev/null
  nap "$4"
  case "$3" in term-kill) same "$1" "$2" && kill -KILL "$1" 2>/dev/null ;; esac
  exit 0
}
arm() {                  # arm SECONDS CHILD STARTTIME KILLPOLICY GRACE: a watcher, W its number
  num "$SECONDS"; n_armed=$(( n_num ))
  [ "$FORM" = fifo ] || n_timers=$(( n_timers + 1 ))
  ( trap '' HUP
    num "$1"; n_want=$(( n_num ))
    up; n_t0=$(( n_up )); n_left=$(( n_want ))
    while :; do
      # a sleep that outlives its watcher ends by itself: it is never longer than this
      [ "$FORM" = fifo ] || [ "$n_left" -le 15 ] || n_left=15
      nap "$n_left"
      up; n_left=$(( n_want - (n_up - n_t0) ))
      [ "$n_left" -le 0 ] || continue
      self
      [ "$PP" = "$ME" ] || orphan "$2" "$3" "$4" "$5"
      kill -USR1 "$ME" 2>/dev/null                   # and again every second
      n_want=1; n_left=1; n_t0=$(( n_up ))
    done ) > /dev/null 2>&1 & W=$!                   # a pipe of the caller must not stay open
}
disarm() {               # KILL: a TERM can be lost by a shell that was only just made
  mine "$W" && kill -KILL "$W" 2>/dev/null
  wait "$W" 2>/dev/null; F_DL=''
  [ "$FORM" != fifo ] || return 0
  num "$SECONDS"
  n_timers=$(( n_timers + (n_num - n_armed) / 15 ))  # the further sleeps of a long wait
}
timer_test() {           # once, after run-mkfifo; the caller prints GATE timer form=$FORM
  FORM=sleep
  [ -p "$OUT/timer.fifo" ] || return 0
  exec 9<> "$OUT/timer.fifo"                         # read and write: the open cannot block
  up || return 0
  n_t0=$(( n_up ))
  read -r -t 1 _ <&9
  up || return 0
  n_left=$(( n_up - n_t0 ))
  [ "$n_left" -ge 1 ] && [ "$n_left" -le 2 ] && FORM=fifo
  return 0
}
#@region wrapper fixed
record_begin() {         # called in the step's subshell, before the file-size limit is set
  printf 'B\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$SEQ" "$1" "$PART" "$TPL" "$SERVES" \
    "$UPT" "$SECONDS" "$SP" "$BT" "$LIMIT" >> "$B/STEPS.tsv"
}
run_step() {             # run_step ID DEADLINE KILLPOLICY "$T_<name>" ARG...
  local id=$1 kp=$3 f=$1 o=/dev/null e=/dev/null phase=run child r again=no cut=no
  local n_dl n_g n_rest
  RC=-; WHY=''; NOTE=''; RAN=no; F_DL=''; F_INT=''; F_HUP=''
  if [ "$STOP" = 1 ] && [ "$AT_END" = 0 ]; then
    WHY=interrupt
    [ "$REC" != yes ] || record_skipped "$id" interrupt
    return 0
  fi
  num "$2" || return 1
  n_dl=$(( n_num ))
  [ "$n_dl" -le "$n_max_dl" ] || n_dl=$(( n_max_dl ))
  if [ "$AT_END" = 0 ] && [ "$n_wall" -gt 0 ]; then  # nothing but the tail runs past the wall clock
    up
    n_rest=$(( n_wall - (n_up - n_t_run) ))
    if [ "$n_rest" -le 0 ]; then
      WHY=budget
      [ "$REC" != yes ] || record_skipped "$id" budget
      return 0
    fi
    [ "$n_dl" -le "$n_rest" ] || n_dl=$(( n_rest ))
  fi
  shift 3
  if [ "$DRY" = yes ]; then dry_line "$id" "$@"; return 0; fi
  case "$kp" in term-only) n_g=$(( n_grace_long )) ;; *) n_g=$(( n_grace )) ;; esac
  case "$REC" in
    yes)  [ "$PART" = 0 ] || f="$id-$PART"
          o="$B/$OUTD/$f$OUTX"; e="$B/raw/$f.err"
          case "$OUTD" in work) o="$OUT/work/$f$OUTX" ;; none) o=/dev/null ;; esac
          printf '%s\n' "$@" > "$B/raw/$f.cmd" ;;
    work) o="$OUT/work/$WF" ;;                       # a start without a record: rows for the shell
    cap)  o=/dev/stdout; ARGV=("$@") ;;              # before the folder exists: inside $( ) only
  esac
  trap 'F_DL=1' USR1     # here too: a subshell that calls run_step has lost the trap
  self; ME=$SP
  ( trap '' HUP; trap '' XFSZ; ulimit -c 0
    [ "$NOTZ" = no ] || unset TZ
    self; up
    [ "$REC" != yes ] || record_begin "$id"
    [ "$SAFE" = no ] || safe_enter || exit 1
    case "$#" in 0) ulimit -f "$n_cap_kib"; p_env; exit 0 ;; esac
    [ "$LIMIT" = - ] || ulimit -f "$n_cap_kib"       # the last command before exec
    exec "$@" 9>&- ) > "$o" 2> "$e" < "$IN" &
  child=$!
  RAN=yes
  count_start
  start_of "$child"
  arm "$n_dl" "$child" "$CS" "$kp" "$n_g"
  while :; do
    wait "$child" 2>/dev/null; r=$?                  # K29: the one place that reads it
    if ! mine "$child"; then                         # the entry is gone: it was reaped
      num "$r"; n_r=$(( n_num ))
      if [ "$n_r" -gt 128 ] && [ -n "$F_DL$F_INT$F_HUP" ]; then
        [ -z "$F_INT" ] || cut=yes
        F_DL=''; F_INT=''; F_HUP=''
        if [ "$again" = no ]; then                   # a trap cut this wait short: once more, for a
          again=yes; disarm                          # second at most: the shell can lose the status
          arm 1 "$child" "$CS" "$kp" "$n_g"          # of a child that ends with the signal
          continue
        fi
        r=-
      fi
      RC=$r
      case "$cut$RC" in yes-|yes130) WHY=interrupt ;; esac
      break
    fi
    [ "$ST" != Z ] || continue                       # ended, not yet reaped: reap it
    case "$F_DL$F_INT" in '') F_HUP=''; continue ;; esac
    if [ -n "$F_INT" ]; then WHY=interrupt; elif [ -z "$WHY" ]; then WHY=deadline; fi
    F_DL=''; F_INT=''; F_HUP=''
    case "$phase:$kp" in
      run:*)          kill -TERM "$child" 2>/dev/null; disarm; phase=term
                      arm "$n_g" "$child" "$CS" "$kp" "$n_g" ;;
      term:term-kill) kill -KILL "$child" 2>/dev/null; disarm; phase=kill
                      arm "$n_g" "$child" "$CS" "$kp" "$n_g" ;;
      *)              NOTE="left-running pid=$child"; break ;;
    esac
  done
  disarm
  CHILD=$child
  [ "$REC" != yes ] || record_end "$id" "$f"
}
#@region kitcheck fixed
kit_stat() {             # run-kit-stat: owner and mode of the way to the package, and its files
  local n_i=0 p name
  T=("$PKG")
  p=$PKG
  while [ "$p" != / ]; do p=${p%/*}; p=${p:-/}; T[${#T[@]}]=$p; done
  under_mount lines "$KIT/SHA256SUMS" || fail 'ticket hash file=kit/SHA256SUMS'
  KIT_NAMES=(); KIT_HASH=()
  while [ "$n_i" -lt "$n_lines" ]; do
    name=${LN[$n_i]#*  }
    ok_path "/$name" || fail 'ticket hash file=kit/SHA256SUMS'
    KIT_NAMES[$n_i]=$name; KIT_HASH[$n_i]=${LN[$n_i]%%  *}
    T[${#T[@]}]="$KIT/$name"
    n_i=$(( n_i + 1 ))
  done
  T=("${T[@]}" "$KIT/SHA256SUMS" "$PKG/ticket" "$PKG/spec" "$PKG/SHA256SUMS" "$OUT_PARENT")
  [ -z "$A_PLACE" ] || T[${#T[@]}]=$A_PLACE
  boot run-kit-stat fs-stat B-01
  n_own=0
  read_rows before "${T[@]}"
}
kit_place() {            # GATE workdir, and the refusals that rest on the rows of kit_stat
  local p=$PKG parents=root-only bad_dir='' owner mode
  while :; do
    row_of "$p" || fail "workdir parent=$p owner=- mode=-"
    if [ "${D[7]}" != 0 ] || open_mode "${D[3]}"; then parents=other; bad_dir=${bad_dir:-$p}; fi
    [ "$p" != / ] || break
    p=${p%/*}; p=${p:-/}
  done
  mount_of "$WORK"
  NOEXEC=no
  case ",$MT_OPTS," in *,noexec,*) NOEXEC=yes ;; esac
  row_of "$WORK"; owner=${D[7]}; octal "${D[3]}"; mode=$OCT
  esc "$MT_POINT"
  say "GATE workdir owner=$owner mode=$mode parents=$parents mount=$E type=$MT_TYPE noexec=$NOEXEC"
  [ -z "$bad_dir" ] || { row_of "$bad_dir"; octal "${D[3]}"; esc "$bad_dir"
    fail "workdir parent=$E owner=${D[7]} mode=$OCT"; }
}
# run-kit-hash: every file of the package against its two lists and the ticket
kit_hash() {
  local n_i=0 h
  T=()
  while [ "$n_i" -lt "${#KIT_NAMES[@]}" ]; do
    T[$n_i]="$KIT/${KIT_NAMES[$n_i]}"
    n_i=$(( n_i + 1 ))
  done
  T=("${T[@]}" "$KIT/SHA256SUMS" "$PKG/ticket" "$PKG/spec" "${PRE_PATH[@]}")
  if [ -n "$HASH" ]; then
    boot run-kit-hash fs-hash B-01
    hash_rows "${LN[@]}"
  fi
  case "$HASH" in
    sha256|openssl) ;;
    *) say "GATE kit bytes=not-checked algorithm=${HASH:-none}"
       KIT_ECHO=-; RUNNER_ECHO=-
       return 0 ;;
  esac
  n_i=0
  while [ "$n_i" -lt "${#KIT_NAMES[@]}" ]; do
    hash_of "$KIT/${KIT_NAMES[$n_i]}"
    [ "$H" = "${KIT_HASH[$n_i]}" ] || fail "ticket hash file=kit/${KIT_NAMES[$n_i]}"
    [ "${KIT_NAMES[$n_i]}" != lha-collect.sh ] || RUNNER_ECHO=$H
    n_i=$(( n_i + 1 ))
  done
  under_mount lines "$PKG/SHA256SUMS" || fail 'ticket hash file=SHA256SUMS'
  [ "$n_lines" -eq 3 ] || fail 'ticket hash file=SHA256SUMS'
  for h in ticket spec kit/SHA256SUMS; do
    hash_of "$PKG/$h"
    case "$NL${LN[0]}$NL${LN[1]}$NL${LN[2]}$NL" in
      *"$NL$H  $h$NL"*) ;;
      *) fail "ticket hash file=$h" ;;
    esac
  done
  KIT_ECHO=$H
  [ "$H" = "$K_KIT" ] || fail 'ticket hash file=kit/SHA256SUMS'
  hash_of "$PKG/spec"
  [ "$H" = "$K_SPEC" ] || fail 'ticket hash file=spec'
  n_i=0
  while [ "$n_i" -lt "${#PRE_PATH[@]}" ]; do
    hash_of "${PRE_PATH[$n_i]}"
    esc "${PRE_PATH[$n_i]}"
    [ -z "$H" ] || [ "$H" = "${PRE_HASH[$n_i]}" ] || fail "preload hash path=$E"
    n_i=$(( n_i + 1 ))
  done
}
kit_folder() {           # no entry of the package folder that the lists do not name
  local dir f known="$NL$PKG/ticket$NL$PKG/spec$NL$PKG/SHA256SUMS$NL$KIT/SHA256SUMS$NL" dirs name
  dirs="$NL$PKG$NL$KIT$NL"
  for name in "${KIT_NAMES[@]}"; do
    known="$known$KIT/$name$NL"
    case "$name" in */*) f="$KIT/${name%/*}"
      case "$dirs" in *"$NL$f$NL"*) ;; *) dirs="$dirs$f$NL" ;; esac ;;
    esac
  done
  cut_at "$NL" "$dirs"
  for dir in "${C[@]}"; do
    [ -n "$dir" ] || continue
    under_mount names "$dir/*"; HITS=("${FOUND[@]}")
    under_mount names "$dir/.[!.]*"; HITS=("${HITS[@]}" "${FOUND[@]}")
    under_mount names "$dir/..?*"; HITS=("${HITS[@]}" "${FOUND[@]}")
    for f in "${HITS[@]}"; do
      under_mount there "$f" || continue
      esc "${f#"$PKG"/}"
      if under_mount link "$f" || ! under_mount root "$f"; then
        fail "package folder entry=${E:0:64}"
      fi
      if under_mount dir "$f"; then
        case "$dirs" in *"$NL$f$NL"*) continue ;; esac
      elif under_mount file "$f"; then
        case "$known" in *"$NL$f$NL"*) continue ;; esac
      fi
      fail "package folder entry=${E:0:64}"
    done
  done
}
#@region status guard
say() {                  # say LINE: the screen, the summary file and RUNINFO.txt; decides nothing
  printf '%s\n' "$1" 2>/dev/null
  if [ -n "$SUM" ]; then
    printf '%s\n' "$1" >> "$SUM"
  else
    HELD_SAY[${#HELD_SAY[@]}]=$1
  fi
  note "$1"
}
# note LINE: RUNINFO.txt only; it is closed once the first manifest is written
note() {
  case "$RUNINFO" in
    open) printf '%s\n' "$1" >> "$B/RUNINFO.txt" ;;
    held) HELD_NOTE[${#HELD_NOTE[@]}]=$1 ;;
  esac
}
esc() {                  # esc TEXT: E = the text, a backslash doubled, another byte as \xNN
  local v=$1 c h
  E=$v
  case "$v" in *[!\ -~]*|*\\*) ;; *) return 0 ;; esac
  E=''
  while [ -n "$v" ]; do
    c=${v%"${v#?}"}
    v=${v#?}
    case "$c" in
      \\) E="$E\\\\" ;;
      [!\ -~]) printf -v h '%02x' "'$c"              # an old bash prints a high byte as negative
               E="$E\\x${h#"${h%??}"}" ;;
      *) E="$E$c" ;;
    esac
  done
}
file_row() {             # file_row PART POSITION STATUS PATH [ROW]: one member in FILES.tsv
  local t="-$TAB-$TAB-$TAB-"
  if [ -n "$5" ]; then
    cut_at ' ' "$5"
    t="${C[4]}$TAB${C[9]}$TAB${C[10]}$TAB${C[11]}"
  fi
  esc "$4"
  [ "$RUNINFO" != open ] || printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$ID" "$1" "$2" "$3" "$t" "$E" \
    >> "$B/FILES.tsv"
}
# read_errors NAME: n_errs lines the row does not expect; EWORD: link, denied
read_errors() {
  local l
  n_errs=0; EWORD=''
  [ -s "$B/raw/$1.err" ] || return 0
  while IFS= read -r l || [ -n "$l" ]; do
    [ "$ROW_OKERR" = - ] || ! fits "$ROW_OKERR" "$l" || continue
    n_errs=$(( n_errs + 1 ))
    case "$l" in
      'lha: location'|*'Too many levels of symbolic links'*) [ "$SAFE" = no ] || EWORD=link ;;
      *'ermission denied'*|*'peration not permitted'*) EWORD=${EWORD:-denied} ;;
    esac
    [ "$n_errs" -lt 1000 ] || break
  done < "$B/raw/$1.err"
}
record_end() {           # record_end ID FILE: what the start left behind, as a status word
  local sig=- code=$RC out=${OFILE#"$OUT"/}
  if [ "$WHY" = interrupt ]; then return 0; fi       # a begin without an end: derived off the host
  case "$OUTD" in raw|logs|files) out="$TOP/$OUTD/$2$OUTX" ;; work) out="work/$2$OUTX" ;; esac
  read_errors "$2"
  STATUS=failed
  case " 0 $ROW_OKEXIT " in *" $RC "*) STATUS=collected ;; esac
  if [ "$STATUS" = collected ] && [ -n "$out" ] && [ ! -s "$OUT/$out" ]; then
    STATUS=empty
    if [ "$MUST" = yes ] || { [ "$RC" != 0 ] && [ "$n_errs" -gt 0 ]; }; then STATUS=failed; fi
  fi
  case "$EWORD:$STATUS" in
    link:*) STATUS='refused (link)' ;;
    denied:failed|denied:empty) STATUS=denied ;;
    *:collected) [ "$n_errs" -eq 0 ] || NOTE="errors=$n_errs" ;;
  esac
  case "$WHY$NOTE" in deadline*|left-running*) STATUS=timeout ;; esac
  if num "$RC" && [ "$n_num" -gt 128 ] && [ "$n_num" -lt 193 ]; then
    sig=$(( n_num - 128 )); code=-
  fi
  end_line "$1" "$code" "$sig"
  PD_KEY[${#PD_KEY[@]}]="$SEQ$TAB$1$TAB$PART"        # waits for a listing that gives its size
  PD_OUT[${#PD_OUT[@]}]=${out:+$OUT}/$out                    # the runner stands in the root
  PD_ERR[${#PD_ERR[@]}]="$B/raw/$2.err"
  PD_CAP[${#PD_CAP[@]}]="$LIMIT $BYTES"
}
end_line() {             # end_line ID CODE SIGNAL: the end record, from STATUS, NOTE and MARK
  up
  NOTE="$NOTE${MARK:+${NOTE:+ }$MARK}"
  printf 'E\t%s\t%s\t%s\t%s\t%s\t%s\t-\t-\t-\t%s\t%s\t%s\tbytes\n' "$SEQ" "$1" "$PART" "$STATUS" \
    "$2" "$3" "$UPT" "$SECONDS" "${NOTE:--}" >> "$B/STEPS.tsv"
  tally "$STATUS"
}
tally() {                # counters by status word, for RUNINFO.txt
  local n_i=0
  while [ "$n_i" -lt "${#TL_W[@]}" ] && [ "${TL_W[$n_i]}" != "$1" ]; do n_i=$(( n_i + 1 )); done
  TL_W[$n_i]=$1
  num "${TL_N[$n_i]:-0}"
  TL_N[$n_i]=$(( n_num + 1 ))
}
# record_plain ID STATUS [NOTE]: both records of a step that started nothing
record_plain() {
  [ "$RUNINFO" = open ] || return 0
  STATUS=$2; NOTE=$3
  up
  SP=-; BT=-; LIMIT=-
  record_begin "$1"
  end_line "$1" - -
}
record_skipped() {       # record_skipped ID REASON [NOTE]
  record_plain "$1" "skipped ($2)" "$3"
}
supplement() {           # supplement OUT-SIZE ERR-SIZE: the S record of the oldest waiting start
  local n_size=0 n_cap=0 cut='' cap=${PD_CAP[0]% *}
  if num "$1"; then n_size=$(( n_num )); fi
  if [ "$cap" != - ]; then
    num "$cap"; n_cap=$(( n_num ))
    [ "$n_size" -ne "$(( n_cap * 1024 ))" ] || cut="${TAB}truncated"
    give_back "${PD_CAP[0]#* }" "$(( n_cap - (n_size + 1023) / 1024 ))"
  fi
  printf 'S\t%s\t%s\t-\t%s%s\n' "${PD_KEY[0]}" "$1" "$2" "$cut" >> "$B/STEPS.tsv"
  PD_KEY=("${PD_KEY[@]:1}"); PD_OUT=("${PD_OUT[@]:1}"); PD_ERR=("${PD_ERR[@]:1}")
  PD_CAP=("${PD_CAP[@]:1}")
}
#@region budgets guard
n_grace=5; n_grace_long=30       # seconds between the first signal and the last (JUDGEMENT)
n_max_dl=300                     # the largest deadline of the table; less where the seconds end
n_starts=0; n_pstarts=0; n_packs=0; n_timers=0; n_since_space=0
n_out_kib=0; n_pres_kib=0; n_read_kib=0; n_pres_used=0; n_reserved=0; n_res_steps=0; n_waited=0
count_start() {          # by whose allowance the start is paid
  case "$POOL" in
    keep) n_pstarts=$(( n_pstarts + 1 )) ;;
    pack) n_packs=$(( n_packs + 1 )) ;;
    *)    n_starts=$(( n_starts + 1 )) ;;
  esac
}
give_back() {            # give_back POOL KIB: the count was the cap; the listing shows the size
  num "${2#-}" || return 0
  case "$1" in
    keep) n_pres_kib=$(( n_pres_kib - n_num )) ;;
    *) n_out_kib=$(( n_out_kib - n_num )) ;;
  esac
}
set_limit() {            # set_limit CAP: LIMIT, the smaller of the cap and of what is left to write
  local n_room=$(( n_max_out - n_out_kib ))
  [ "$BYTES" != keep ] || n_room=$(( n_max_pres - n_pres_kib ))
  [ "$BYTES" != pack ] || n_room=$(( n_max_out + n_max_pres ))
  LIMIT=-; n_cap_kib=0
  [ "$1" != none ] || return 0
  num "$1"
  [ "$n_room" -gt 0 ] || return 1
  n_cap_kib=$(( n_num ))
  [ "$n_cap_kib" -le "$n_room" ] || n_cap_kib=$(( n_room ))
  LIMIT=$n_cap_kib
  case "$BYTES" in
    keep) n_pres_kib=$(( n_pres_kib + n_cap_kib )) ;;
    out)  n_out_kib=$(( n_out_kib + n_cap_kib )) ;;
  esac
}
may_read() {             # may_read BYTES: raw bytes of a file read in full, against max-read-kib
  num "$1" || return 1
  [ "$(( n_read_kib + (n_num + 1023) / 1024 ))" -le "$n_max_read" ] || return 1
  n_read_kib=$(( n_read_kib + (n_num + 1023) / 1024 ))
}
limit_of() {             # limit_of KEY CELL: n_num = the figure of KEY=<n> in a cell of a table
  local w
  cut_at ' ' "$2"
  for w in "${C[@]}"; do
    [ "${w%%=*}" != "$1" ] || { num "${w#*=}"; return; }
  done
  return 1
}
cost_of() {              # n_cost: the most starts the step at hand makes; n_copies: its copies
  local s n_c=1
  row "$TPL"
  n_copies=0
  cut_at ' ' "$S_SET"
  for s in "${C[@]}"; do
    set_row "$s"
    limit_of "$LETTER" "$SET_COPIES" || limit_of parts "$SET_LIMITS" || n_num=0
    n_copies=$(( n_copies + n_num ))
  done
  [ -z "$S_PATH$S_ACCOUNT" ] || n_copies=6
  pick "$ROW_STARTS"
  case "$PICK" in 2) n_c=2 ;; file) n_c=0 ;; image) n_c=2 ;; esac
  num "$ROW_STATS" || n_num=0
  [ "$SET_KIND:$TPL" != K:rd-fixed ] || n_num=0
  n_cost=$(( n_c + n_num + n_copies ))
}
# n_left: seconds of the wall clock; a fifth is held back for reserved steps
time_left() {
  up
  n_left=$(( n_wall - (n_up - n_t_run) ))
  if [ "$KEEP_BACK" = yes ] && [ "$n_res_steps" -gt 0 ]; then n_left=$(( n_left - n_wall / 5 )); fi
}
affords() {              # do the starts and the seconds of the step at hand fit? n_max_dl follows
  n_max_dl=300
  case "$RIGHT" in end) return 0 ;; esac             # epilogue, manifest and pack always run
  KEEP_BACK=no
  [ "$RIGHT" = reserved ] || KEEP_BACK=yes
  time_left
  if [ "$RIGHT" = reserved ]; then [ "$n_left" -gt 0 ]; return; fi
  [ "$POOL" != keep ] || [ "$n_left" -le "$(( n_wall / 2 - n_pres_used ))" ] || \
    n_left=$(( n_wall / 2 - n_pres_used ))
  [ "$n_left" -ge 15 ] || return 1
  [ "$n_left" -ge 300 ] || n_max_dl=$(( n_left ))
  [ "$FORM" = fifo ] || [ "$(( n_timers + n_cost ))" -le "$n_max_timers" ] || return 1
  if [ "$POOL" = keep ]; then [ "$(( n_pstarts + n_cost ))" -le "$n_max_pstarts" ]; return; fi
  [ "$(( n_starts + n_cost + n_reserved ))" -le "$n_max_starts" ]
}
floor_of() {             # n_floor: free KiB that stay free; the audit log's own threshold on top
  local n_c=$(( n_max_out + n_max_pres )) n_pct=10 n_part n_s=0
  n_floor=2097152
  if [ "$K_MODE" = probe ]; then n_floor=204800; n_pct=5; fi
  n_part=$(( n_fs_kib * n_pct / 100 ))
  [ "$n_fs_kib" -gt 0 ] && [ "$n_part" -le "$(( n_c * 10 ))" ] || n_part=$(( n_c * 10 ))
  [ "$n_part" -le "$n_floor" ] || n_floor=$(( n_part ))
  [ "$LOG_FS" = same ] || return 0
  case "$A_SL" in
    *%) if num "${A_SL%?}"; then n_s=$(( n_fs_kib * n_num / 100 )); fi ;;
    *) if num "$A_SL"; then n_s=$(( n_num * 1024 )); fi ;;
  esac
  n_s=$(( n_s + n_c / 10 + $1 ))
  [ "$n_s" -le "$n_floor" ] || n_floor=$(( n_s ))
}
# space_line LINE: n_free_kib, n_free_in, n_all_in, FS_TYPE of one i-space row
space_line() {
  cut_at ' ' "$1"
  num "${C[0]}" || return 1
  n_free_kib=$(( n_num ))
  num "${C[1]}" || return 1
  n_free_kib=$(( n_free_kib * n_num / 1024 ))
  num "${C[2]}" || n_num=0
  n_free_in=$(( n_num ))
  num "${C[3]}" || n_num=0
  n_all_in=$(( n_num ))
  num "${C[4]}" && num "${C[1]}" || return 1
  n_fs_kib=$(( n_num / 512 ))                        # half of the block size in KiB steps of 512
  num "${C[4]}"
  n_fs_kib=$(( n_fs_kib * n_num / 2 ))
  FS_TYPE=${C[5]}
}
# space_for KIB: may a step that writes so much start? a start in ten for others
space_for() {
  n_since_space=$(( n_since_space + 1 ))
  num "$1"
  [ "$n_num" -gt 1024 ] || [ "$n_since_space" -gt 10 ] || return 0
  n_since_space=0
  local operands=("${T[@]}")                         # the caller's own, for the start that follows
  T=("$OUT")
  quiet i-space
  T=("${operands[@]}")
  space_line "${LN[0]}" || return 1
  floor_of 0
  [ "$n_free_kib" -ge "$(( n_floor + $1 ))" ]
}
#@region confine guard
TYPES_READ=' ext2 ext3 ext4 xfs btrfs jfs reiserfs vfat iso9660 tmpfs '
KEY_LINE='-----BEGIN '
n_rows=0; n_hint=-1; n_dropped=0
read_mounts() {          # the kernel's mount table: MD device, MP point, MY type, MO options
  local d p t o _
  n_mounts=0
  while read -r d p t o _; do
    case "$p" in *\\*) printf -v p '%b' "$p" ;; esac
    MD[$n_mounts]=$d; MP[$n_mounts]=$p; MY[$n_mounts]=$t; MO[$n_mounts]=$o
    n_mounts=$(( n_mounts + 1 ))
  done < /proc/mounts
}
mount_of() {             # mount_of PATH: MT_ values of its mount, by comparing strings only
  local n_i=0 n_len=0 n_m=0 p
  while [ "$n_i" -lt "$n_mounts" ]; do
    p=${MP[$n_i]%/}
    case "$1/" in
      "$p"/*) num "${#p}"
              if [ "$n_num" -ge "$n_len" ]; then n_len=$(( n_num )); n_m=$(( n_i )); fi ;;
    esac
    n_i=$(( n_i + 1 ))
  done
  MT_DEV=${MD[$n_m]}; MT_POINT=${MP[$n_m]}; MT_TYPE=${MY[$n_m]}; MT_OPTS=${MO[$n_m]}
}
# names the kernel makes: only sets of the kit and the runner's code use them
of_kernel() {
  case "$1" in
    /dev/shm|/dev/shm/*) return 1 ;;
    /proc|/proc/*|/sys|/sys/*|/dev|/dev/*|/selinux/*) return 0 ;;
  esac
  return 1
}
under_mount() {         # look OP PATH [PATH2]: the one place that touches a path of the host (K30)
  if ! of_kernel "$2"; then
    mount_of "$2"
    case "$TYPES_READ" in *" $MT_TYPE "*) ;; *) return 2 ;; esac
  fi
  case "$1" in
    link)  [ -L "$2" ] ;;
    there) [ -e "$2" ] || [ -L "$2" ] ;;
    file)  [ -f "$2" ] ;;
    dir)   [ -d "$2" ] ;;
    root)  [ -O "$2" ] ;;
    same)  [ "$2" -ef "$3" ] ;;
    older) [ "$2" -ot "$3" ] ;;
    names) local IFS=''
           set +f
           # shellcheck disable=SC2206 # split into matches on purpose
           FOUND=($2)                                # K17: marked line; a pattern of the kit
           set -f ;;
    lines) load_lines "$2" 2>/dev/null ;;
    block) IFS= read -r -d '' -n "$3" TEXT < "$2" ;; # one pass, the descriptor never moves back
    first) IFS= read -r TEXT 2>/dev/null < "$2" ;;
  esac
}
# judge PATH: J empty, absent or refused; every step after its own mount test
judge() {
  local p=$1 dir seg pre='' rest
  J=''
  if of_kernel "$p"; then
    under_mount there "$p" || J=absent
    return 0
  fi
  dir=${p%/*}
  if [ "$dir" != "$GOOD_DIR" ]; then
    rest=${dir#/}
    while [ -n "$rest" ]; do
      seg=${rest%%/*}
      pre="$pre/$seg"
      case "$rest" in */*) rest=${rest#*/} ;; *) rest='' ;; esac
      under_mount link "$pre"
      case "$?" in 0) J='refused (link)'; return ;; 2) J='refused (filesystem)'; return ;; esac
      under_mount there "$pre" || { J=absent; return; }
    done
    GOOD_DIR=$dir
  fi
  under_mount there "$p"
  case "$?" in 1) J=absent ;; 2) J='refused (filesystem)' ;; esac
}
# expand PATTERN: HITS = its matches, level by level, each level judged first
expand() {
  local rest=${1#/} seg base f cur=('') next
  while [ -n "$rest" ]; do
    seg=${rest%%/*}
    case "$rest" in */*) rest=${rest#*/} ;; *) rest='' ;; esac
    next=()
    for base in "${cur[@]}"; do
      case "$seg" in *[*?]*) ;; *) next[${#next[@]}]="$base/$seg"; continue ;; esac
      may_expand "$base" || continue
      under_mount names "$base/$seg"
      for f in "${FOUND[@]}"; do
        case "$f" in
          *$CTL*)                            # never an operand; the name itself is on record
            n_dropped=$(( n_dropped + 1 ))
            esc "$f"
            [ "$n_dropped" -gt 32 ] || note "name-dropped=$ID ${E:0:256}"
            continue ;;
        esac
        [ "$f" != "$base/$seg" ] || under_mount there "$f" || continue
        next[${#next[@]}]=$f
      done
    done
    cur=("${next[@]}")
  done
  HITS=("${cur[@]}")
}
may_expand() {           # may_expand DIR: judged, a directory, and its own file not above 1 MiB
  ! of_kernel "$1/" || return 0
  judge "$1/."
  [ -z "$J" ] && under_mount dir "$1" || return 1
  row_of "$1" && num "${D[4]}" && [ "$n_num" -gt 1048576 ] || return 0
  file_row 0 - 'refused (validation)' "$1" "$ROW"
  return 1
}
row_of() {               # row_of PATH: ROW and D, the newest stat row of this run for it
  local n_i=$(( n_hint + 1 ))
  if [ "${RP[$n_i]}" != "$1" ]; then
    n_i=$(( n_rows - 1 ))
    while [ "$n_i" -ge 0 ] && [ "${RP[$n_i]}" != "$1" ]; do n_i=$(( n_i - 1 )); done
  fi
  [ "$n_i" -ge 0 ] || return 1
  n_hint=$(( n_i ))
  ROW=${RV[$n_i]}
  cut_at ' ' "$ROW"
  D=("${C[@]}")          # dev ino links mode size blocks blocksize uid gid atime mtime ctime
}
# stat_rows PHASE PATH...: one fs-stat without a record; rows to TRACE.tsv too
stat_rows() {
  local phase=$1 ops=() keep=("${T[@]}") n_i=0
  shift
  while [ "$n_i" -lt "${#PD_KEY[@]}" ]; do           # the run's own outputs stand first
    ops[${#ops[@]}]=${PD_OUT[$n_i]}
    ops[${#ops[@]}]=${PD_ERR[$n_i]}
    n_i=$(( n_i + 1 ))
  done
  n_own=$(( n_i * 2 ))
  T=("${ops[@]}" "$@")
  [ "${#T[@]}" -gt 0 ] || return 0
  quiet fs-stat
  if [ "$RAN" = yes ]; then
    read_rows "$phase" "${T[@]}"
    n_i=0
    while [ "$n_i" -lt "$n_own" ]; do
      supplement "${OWN[$n_i]:--}" "${OWN[$(( n_i + 1 ))]:--}"
      n_i=$(( n_i + 2 ))
    done
  fi
  T=("${keep[@]}")
}
read_rows() {            # read_rows PHASE OPERAND...: the rows in LN, in the order of the operands
  local phase=$1 line name row n_r=0 n_i=0 n_f n_all=$(( $# - 1 )) ops
  shift
  ops=("$@"); OWN=()
  while [ "$n_r" -lt "$n_lines" ]; do
    name=${LN[$n_r]}
    row=''
    n_f=0
    while [ "$n_f" -lt 12 ]; do                      # twelve fields, then the name as it stands
      row="$row${name%% *} "
      name=${name#* }
      n_f=$(( n_f + 1 ))
    done
    while [ "$n_i" -lt "$n_all" ] && [ "${ops[$n_i]}" != "$name" ]; do n_i=$(( n_i + 1 )); done
    [ "$n_i" -lt "$n_all" ] || break         # a row that is not one of ours ends the reading
    row=${row% }
    if [ "$n_i" -lt "$n_own" ]; then
      cut_at ' ' "$row"
      OWN[$n_i]=${C[4]}
    else
      RP[$n_rows]=$name
      RV[$n_rows]=$row
      n_rows=$(( n_rows + 1 ))
      if [ "$RUNINFO" = open ]; then
        esc "$name"
        printf '%s\t%s\t%s\t%s\n' "$ID" "$phase" "${row// /$TAB}" "$E" >> "$B/TRACE.tsv"
      fi
    fi
    n_i=$(( n_i + 1 ))
    n_r=$(( n_r + 1 ))
  done
}
add_dirs() {             # add_dirs PATH...: DIRS gains each directory above them, once
  local d last=''
  for d in "$@"; do
    d=${d%/*}
    [ "$d" != "$last" ] || continue
    last=$d
    while :; do
      case "$DIR_SEEN" in *"$US${d:-/}$US"*) break ;; esac
      DIR_SEEN="$DIR_SEEN$US${d:-/}$US"
      DIRS[${#DIRS[@]}]=${d:-/}
      [ -n "$d" ] || break
      d=${d%/*}
    done
  done
}
open_mode() {            # is this mode, in hex, writable for the group or for others?
  case "$1" in *[13579bdf]?|*[2367abef]) return 0 ;; esac
  return 1
}
chain_of() {             # chain_of DIR: CH root, one or many; ANCHOR; UP the way back to it; LEVELS
  local rest=${1#/} pre='' owner=''
  [ "$1" != "$CH_DIR" ] || return 0
  CH_DIR=$1; CH=root; ANCHOR=''; UP=.; LEVELS=()
  while :; do
    row_of "${pre:-/}" || { CH=unknown; return 0; }
    case "${D[3]}" in 4???) ;; *) CH=unknown; return 0 ;; esac
    if [ -n "$ANCHOR" ]; then
      UP="$UP/.."
      if [ "${D[7]}" != "$owner" ] || open_mode "${D[3]}"; then CH=many; fi
    elif [ "${D[7]}" != 0 ] || open_mode "${D[3]}"; then
      ANCHOR=${pre:-/}; owner=${D[7]}; CH=one
      ! open_mode "${D[3]}" || CH=many
    fi
    [ -z "$ANCHOR" ] || LEVELS[${#LEVELS[@]}]="${D[0]} ${D[1]}"
    [ -n "$rest" ] || break
    pre="$pre/${rest%%/*}"
    case "$rest" in */*) rest=${rest#*/} ;; *) rest='' ;; esac
  done
}
safe_enter() {           # in the step's subshell: stand in the tested directory, or say so
  local up=$UP anchor=$ANCHOR
  cd -P -- "$CH_DIR" 2>/dev/null && [ "$up" -ef "$anchor" ] && proof && return 0
  printf 'lha: location\n' >> "$e"                 # the error file of the step
  return 1
}
# where several accounts can write the chain: every level by device and inode
proof() {
  local p=. d n_i
  num "${#LEVELS[@]}"
  n_i=$(( n_num - 1 ))
  [ "$CH" = many ] || return 0
  T=()
  while [ "${#T[@]}" -lt "${#LEVELS[@]}" ]; do
    T[${#T[@]}]=$p
    p="$p/.."
  done
  WP="p$SEQ-$PART-"      # its own names: the main shell does not see this count
  quiet fs-stat
  for d in "${LN[@]}"; do
    cut_at ' ' "$d"
    [ "$n_i" -ge 0 ] && [ "${C[0]} ${C[1]}" = "${LEVELS[$n_i]}" ] || return 1
    n_i=$(( n_i - 1 ))
  done
  [ "$n_i" -lt 0 ]
}
# content_ok FILE: no private key and no password hash in its first 64 lines
content_ok() {
  local l new=yes n_i=0 n_c=0
  while IFS= read -r -n 512 l || [ -n "$l" ]; do
    [ "$new" = no ] || n_i=$(( n_i + 1 ))
    n_c=$(( n_c + 1 ))
    [ "$n_i" -le 64 ] && [ "$n_c" -le 1024 ] || break
    case "$new:$l" in
      yes:*"$KEY_LINE"*'PRIVATE KEY-----'*) return 1 ;;
      yes:*':$1$'*|yes:*':$2a$'*|yes:*':$2b$'*|yes:*':$2y$'*) return 1 ;;
      yes:*':$5$'*|yes:*':$6$'*|yes:*':$y$'*|yes:*':$7$'*) return 1 ;;
    esac
    new=yes
    [ "${#l}" -lt 512 ] || new=no                    # the rest of a long line is not looked at
  done < "$1"
  return 0
}
empty_copy() {           # a copy that held a key or a hash keeps nothing of it (K33)
  : >| "$1"
}
#@region withhold guard
withheld() {             # withheld STEP-ID: do the ticket or the pack line keep its output back?
  case "$WITHHOLD$WITHHOLD_MORE" in *" ${1%%.*} "*|*" $1 "*) return 0 ;; esac
  return 1
}
outputs_of() {           # outputs_of BASE: KEPT = the files of one start that hold what it read
  local f
  KEPT=()
  set +f
  for f in "$B/raw/$1.out" "$B/raw/$1.err" "$B/raw/$1.partial" "$B/logs/$1".* "$B/files/$1".*; do
    [ ! -f "$B/${f#"$B"/}" ] || KEPT[${#KEPT[@]}]=$f
  done
  set -f
}
withheld_files() {       # WH_ID and WH_FILE: every output of a withheld step, by the step records
  local kind seq id part f
  WH_ID=(); WH_FILE=()
  while IFS=$TAB read -r kind seq id part _; do
    [ "$kind" = B ] && withheld "$id" || continue
    [ "$part" = 0 ] || id="$id-$part"
    outputs_of "$id"
    for f in "${KEPT[@]}"; do
      WH_ID[${#WH_ID[@]}]=${id%"-$part"}
      WH_FILE[${#WH_FILE[@]}]=$f
    done
  done < "$B/STEPS.tsv"
}
#@region loader guard
TAB=$'\t'; US=$'\037'; NL=$'\n'
CTL=$'[\001-\010\012-\037\177]'; HI=$'[\200-\377]'
RE_ID='^[a-z0-9][a-z0-9-]{0,23}(\.[1-9][0-9]?)?$'
RE_BASE='^[a-z0-9][a-z0-9-]{0,23}$'
RE_SERVES='^[A-Za-z0-9][A-Za-z0-9.-]{0,23}$'
RE_NEEDS='^(none|c8|c10|c8-c10)$'
RE_STAGE='^(s0|s1|s2-[1-9][0-9]?)$'
RE_FIX='^[1-9][0-9]{0,2}$'
RE_UINT='^(0|[1-9][0-9]{0,8})$'
RE_NAME='^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$'
RE_DATE='20[0-9][0-9]-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])'
RE_TIME="^${RE_DATE}T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]Z\$"
RE_HEX64='^[0-9a-f]{64}$'
RE_HEX32='^[0-9a-f]{32}$'
RE_HOST='^[A-Za-z0-9][A-Za-z0-9._-]{0,252}$'
RE_VERSION='^(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})$'
RE_OFFSET='^[+-](0|[1-9][0-9]{0,8})$'
RE_GRANT='^(C5|C6|C7|C8|C10:[a-z0-9][a-z0-9-]{0,23})$'
num() {                  # num WORD: n_num = its value; digits only, at most 15; zeros removed
  local v=$1
  case "$v" in ''|*[!0-9]*|????????????????*) return 1 ;; esac
  while [ -n "${v#0}" ] && [ "${v#0}" != "$v" ]; do v=${v#0}; done
  n_num=$v
}
fits() {                 # fits REGEX VALUE
  local re=$1
  [[ $2 =~ $re ]]
}
within() {               # within VALUE LOW HIGH: a uint of L4 inside the range; n_num its value
  local n_low n_high
  fits "$RE_UINT" "$1" || return 1
  num "$2"; n_low=$(( n_num ))
  num "$3"; n_high=$(( n_num ))
  num "$1"
  [ "$n_num" -ge "$n_low" ] && [ "$n_num" -le "$n_high" ]
}
ok_path() {              # the type path of L4: absolute, no empty, . or .. segment, no backslash
  local v=$1 rest seg
  case "$v" in
    /) return 0 ;;
    ''|[!/]*|*//*|*/|*/./*|*/../*|*/.|*/..|*\\*) return 1 ;;
  esac
  [ "${#v}" -le 1024 ] || return 1                   # bytes, because LC_ALL=C
  rest=${v#/}
  while [ -n "$rest" ]; do
    seg=${rest%%/*}
    [ "${#seg}" -le 255 ] || return 1
    case "$rest" in */*) rest=${rest#*/} ;; *) rest='' ;; esac
  done
}
is_under() {             # is_under PATH ROOT: whole segments
  local r=${2%/}         # apart: an empty "${2%/}" in a pattern matches nothing from bash 4 on
  case "$1/" in "$r"/*) return 0 ;; esac
  return 1
}
cut_at() {               # cut_at SEPARATOR TEXT: C = its fields
  local IFS=$1
  # shellcheck disable=SC2206 # split at the separator on purpose
  C=($2)                 # K17: marked line; no pattern is expanded, -f is set
}
bad() {                  # bad RULE LINE: what broke, for the FAILED: line
  RULE=$1; AT=$2
  return 1
}
load_lines() {           # load_lines FILE: LN its lines, TAIL what stands after the last line end
  local l=''
  LN=(); n_lines=0; n_bytes=0
  while IFS= read -r l; do
    LN[$n_lines]=$l
    n_lines=$(( n_lines + 1 ))
    num "${#l}"
    n_bytes=$(( n_bytes + n_num + 1 ))
  done < "$1"
  TAIL=$l
}
file_rules() {           # file_rules FILE [SIZE]: F2, F1, F3, F4, F5 of L4, in this order
  local n_i=0 n_cr=0 n_long=0
  load_lines "$1"
  while [ "$n_i" -lt "$n_lines" ]; do
    case "${LN[$n_i]}" in *$'\r'*) [ "$n_cr" -gt 0 ] || n_cr=$(( n_i + 1 )) ;; esac
    [ "${#LN[$n_i]}" -le 4096 ] || [ "$n_long" -gt 0 ] || n_long=$(( n_i + 1 ))
    n_i=$(( n_i + 1 ))
  done
  case "${LN[0]}$TAIL" in $'\357\273\277'*) bad F2 1; return ;; esac
  case "$TAIL" in *$'\r'*) [ "$n_cr" -gt 0 ] || n_cr=$(( n_lines + 1 )) ;; esac
  if [ "$n_cr" -gt 0 ]; then bad F1 "$n_cr"; return; fi
  if [ -n "$2" ]; then
    num "${#TAIL}"; n_i=$(( n_bytes + n_num ))
    num "$2"
    if [ "$n_i" -ne "$n_num" ]; then bad F3 1; return; fi
  fi
  if [ -n "$TAIL" ] || [ "$n_lines" -eq 0 ]; then bad F4 "$(( n_lines + 1 ))"; return; fi
  if [ "$n_long" -gt 0 ]; then bad F5 "$n_long"; return; fi
}
TKEYS=' format nonce case host expect-hostname stage mode role built not-after clock-offset plan
 spec spec-bytes kit-version kit kit2 grant withhold declared max-wall max-starts max-timer-starts
 max-preserve-starts max-steps max-out-kib max-read-kib max-preserve-kib preserve-since
 preserve-days gap-days central-logs earlier history-of max-load-pct min-mem-avail-pct max-load-wait
 max-log-kib stop-load-pct stop-mem-avail-pct '
TKEYS=${TKEYS//$NL/}
load_ticket() {          # load_ticket FILE: the rules TK1 to TK7 of L4; sets K_ and n_k_ variables
  local k v l rest seen=' ' last='' n_i=0 n_kind n_decl=0 n_pre=0 n_place=0 n_high=0 n_ear=0 n_his=0
  file_rules "$1" || return 1
  GRANTS=' '; WITHHOLD=' '; EARLIER=(); HISTORY=' '; PRE_PATH=(); PRE_HASH=(); K_OFFSET=+0
  [ "${LN[0]}" = 'format=lha-ticket/1' ] || { bad TK1 1; return; }
  while [ "$n_i" -lt "$n_lines" ]; do
    l=${LN[$n_i]}
    n_i=$(( n_i + 1 ))
    k=${l%%=*}; v=${l#*=}
    case "$l" in *=*) ;; *) bad TK2 "$n_i"; return ;; esac
    case "$k" in ''|*' '*) bad TK2 "$n_i"; return ;; esac
    case "$TKEYS" in *" $k "*) rest=${TKEYS%% $k *} ;; *) bad TK2 "$n_i"; return ;; esac
    [ "$k" != kit2 ] || { bad TK7 "$n_i"; return; }
    num "${#rest}"; n_place=$(( n_num ))             # a place in the list grows with its length
    [ "$n_place" -ge "$n_high" ] || { bad TK3 "$n_i"; return; }
    n_high=$(( n_place ))
    case "$k" in
      declared)
        case "${v%%:*}" in audit-halt) n_kind=1 ;; exec-audit) n_kind=2 ;; preload) n_kind=3 ;;
          *) n_kind=0 ;; esac
        if [ "$n_kind" -gt 0 ]; then
          [ "$n_kind" -ge "$n_decl" ] || { bad TK3 "$n_i"; return; }
          [ "$n_kind" -ne 3 ] || n_pre=$(( n_pre + 1 ))
          if [ "$n_kind" -lt 3 ] && [ "$n_kind" -eq "$n_decl" ] || [ "$n_pre" -gt 8 ]; then
            bad TK4 "$n_i"; return
          fi
          n_decl=$(( n_kind ))
          seen="$seen${v%%:*} "
        fi ;;
      earlier) n_ear=$(( n_ear + 1 )); [ "$n_ear" -le 16 ] || { bad TK4 "$n_i"; return; } ;;
      history-of) n_his=$(( n_his + 1 )); [ "$n_his" -le 8 ] || { bad TK4 "$n_i"; return; } ;;
      grant|withhold) ;;
      *) [ "$k" != "$last" ] || { bad TK4 "$n_i"; return; } ;;
    esac
    last=$k
    case "$seen" in *" $k "*) ;; *) seen="$seen$k " ;; esac
    ticket_value "$k" "$v" "$n_i" || { bad TK5 "$n_i"; return; }
  done
  cut_at ' ' "${TKEYS// kit2 / } audit-halt exec-audit"
  for k in "${C[@]}"; do
    case "$k" in grant|withhold|earlier|history-of|clock-offset) continue ;; esac
    case "$seen" in *" $k "*) ;; *) bad TK4 0; return ;; esac
  done
  ticket_relations
}
ticket_value() {         # ticket_value KEY VALUE LINE: the type of the value, and where it is kept
  local v=$2
  case "$1" in
    format)              ;;
    nonce)               fits "$RE_HEX32" "$v" && K_NONCE=$v ;;
    case|host)           fits "$RE_BASE" "$v" ;;
    expect-hostname)     fits "$RE_HOST" "$v" && K_HOSTNAME=$v ;;
    stage)               fits "$RE_STAGE" "$v" && K_STAGE=$v ;;
    mode)                case "$v" in probe) LETTER=P ;; quick) LETTER=Q ;; full) LETTER=F ;;
                           gap) LETTER=G ;; *) return 1 ;; esac
                         K_MODE=$v ;;
    role)                case "$v" in none|web-server) K_ROLE=$v ;; *) return 1 ;; esac ;;
    built)               fits "$RE_TIME" "$v" && K_BUILT=$v ;;
    not-after)           fits "$RE_TIME" "$v" && K_NOT_AFTER=$v && AT_NA=$3 ;;
    clock-offset)        fits "$RE_OFFSET" "$v" && K_OFFSET=$v ;;
    plan)                fits "$RE_HEX64" "$v" && K_PLAN=$v ;;
    spec)                fits "$RE_HEX64" "$v" && K_SPEC=$v ;;
    kit)                 fits "$RE_HEX64" "$v" && K_KIT=$v ;;
    kit-version)         fits "$RE_VERSION" "$v" && K_VERSION=$v ;;
    grant)               fits "$RE_GRANT" "$v" && GRANTS="$GRANTS$v " ;;
    withhold)            fits "$RE_BASE" "$v" && WITHHOLD="$WITHHOLD$v " ;;
    declared)            ticket_declared "$v" ;;
    preserve-since)      fits "$RE_TIME" "$v" && [ "${v#????-??-}" = 01T00:00:00Z ] && K_SINCE=$v ;;
    central-logs)        case "$v" in yes|no) K_CENTRAL=$v ;; *) return 1 ;; esac ;;
    earlier)             plain_path "$v" && EARLIER[${#EARLIER[@]}]=$v ;;
    history-of)          fits "$RE_NAME" "$v" && HISTORY="$HISTORY$v " ;;
    gap-days)            within "$v" 1 366 && n_gap_days=$(( n_num )) ;;
    max-timer-starts)    within "$v" 1 999999999 && n_max_timers=$(( n_num )) ;;
    max-preserve-starts) within "$v" 0 60 && n_max_pstarts=$(( n_num )) ;;
    max-load-pct)        within "$v" 10 1000 && n_load_pct=$(( n_num )) ;;
    min-mem-avail-pct)   within "$v" 0 50 && n_mem_pct=$(( n_num )) ;;
    max-log-kib)         within "$v" 1 999999999 && n_log_kib=$(( n_num )) ;;
    stop-load-pct)       within "$v" 0 10000 && n_stop_load=$(( n_num )) && AT_SL=$3 ;;
    *)                   within "$v" 0 999999999 || return 1
      case "$1" in
        spec-bytes)         n_spec_bytes=$(( n_num )) ;;
        max-wall)           n_wall=$(( n_num )) ;;
        max-starts)         n_max_starts=$(( n_num )) ;;
        max-steps)          n_max_steps=$(( n_num )) ;;
        max-out-kib)        n_max_out=$(( n_num )) ;;
        max-read-kib)       n_max_read=$(( n_num )) ;;
        max-preserve-kib)   n_max_pres=$(( n_num )) ;;
        preserve-days)      n_pres_days=$(( n_num )) ;;
        max-load-wait)      n_load_wait=$(( n_num )); AT_LW=$3 ;;
        stop-mem-avail-pct) n_stop_mem=$(( n_num )); AT_SM=$3 ;;
      esac ;;
  esac
}
plain_path() {           # a path on a ticket line: high bytes may stand in it, control bytes not
  case "$1" in *$CTL*|' '*|*' ') return 1 ;; esac
  ok_path "$1"
}
ticket_declared() {      # the value of a declared line; a preload path may hold a space
  local v=$1 p
  case "$v" in
    audit-halt:yes|audit-halt:no) D_HALT=${v#*:} ;;
    exec-audit:yes|exec-audit:no) D_EXEC=${v#*:} ;;
    preload:*)
      p=${v#preload:}
      v=${p##* }
      p=${p% *}
      fits "$RE_HEX64" "$v" && plain_path "$p" || return 1
      PRE_PATH[${#PRE_PATH[@]}]=$p
      PRE_HASH[${#PRE_HASH[@]}]=$v ;;
    *) return 1 ;;
  esac
}
ticket_relations() {     # TK6, in the order of L4
  local p n_i
  num "${K_BUILT//[!0-9]/}"; n_i=$(( n_num ))        # fourteen digits, in the order of time
  num "${K_NOT_AFTER//[!0-9]/}"
  [ "$n_num" -gt "$n_i" ] || { bad TK6 "$AT_NA"; return; }
  [ "$(( n_load_wait * 2 ))" -le "$n_wall" ] || { bad TK6 "$AT_LW"; return; }
  [ "$n_stop_load" -eq 0 ] || [ "$n_stop_load" -gt "$n_load_pct" ] || { bad TK6 "$AT_SL"; return; }
  [ "$n_stop_mem" -eq 0 ] || [ "$n_stop_mem" -lt "$n_mem_pct" ] || { bad TK6 "$AT_SM"; return; }
  [ "$HISTORY" = ' ' ] || granted C8 || { bad TK6 0; return; }
  for p in "${EARLIER[@]}"; do
    if [ "$p" = "$WORK" ] || ! is_under "$p" "$WORK"; then bad TK6 0; return; fi
  done
}
granted() {              # granted CONSENT: C5 to C8, or C10:<step id>
  case "$GRANTS" in *" $1 "*) return 0 ;; esac
  return 1
}
load_tables() {          # the columns the runner reads of templates.tsv and sets.tsv, in this order
  local want='id params param_if needs stages gate daemon locations roots content step_class'
  want="$want cap_kib size_kib exit_ok err_ok starts stats program deadline kill pattern"
  under_mount lines "$KIT/templates.tsv" || return 1
  table_rows "$want"
  TROW=("${ROWS[@]}")
  under_mount lines "$KIT/sets.tsv" || return 1
  table_rows 'set kind used_by members scope only directories copies limits'
  SROW=("${ROWS[@]}")
  ALL_SETS=''
  for want in "${SROW[@]}"; do ALL_SETS="$ALL_SETS${want%%$US*} "; done
}
table_rows() {           # table_rows "NAME...": ROWS = those columns of the lines in LN
  local w out n_i=0 n_c n_r=0 idx=() head=()
  ROWS=()
  while [ "$n_i" -lt "$n_lines" ]; do
    out=${LN[$n_i]}
    n_i=$(( n_i + 1 ))
    case "$out" in ''|'#'*) continue ;; esac
    cut_at "$US" "${out//$TAB/$US}"
    if [ "${#idx[@]}" -eq 0 ]; then
      head=("${C[@]}")
      cut_at ' ' "$1"
      for w in "${C[@]}"; do
        n_c=0
        while [ "$n_c" -lt "${#head[@]}" ] && [ "${head[$n_c]}" != "$w" ]; do
          n_c=$(( n_c + 1 ))
        done
        idx[${#idx[@]}]=$n_c
      done
      continue
    fi
    out=''
    for w in "${idx[@]}"; do
      num "$w"
      out="$out${C[$n_num]}$US"
    done
    ROWS[$n_r]=$out
    n_r=$(( n_r + 1 ))
  done
}
find_row() {             # find_row ID ROW...: C = the cells of the row whose first cell is ID
  local id=$1 r
  shift
  for r in "$@"; do
    case "$r" in "$id$US"*) cut_at "$US" "$r"; return 0 ;; esac
  done
  return 1
}
row() {                  # row ID: the ROW_ values of one template
  [ "$ROW_ID" != "$1" ] || return 0
  find_row "$1" "${TROW[@]}" || return 1
  ROW_ID=$1; ROW_PARAMS=${C[1]}; ROW_IF=${C[2]}; ROW_NEEDS=${C[3]}; ROW_STAGES=${C[4]}
  ROW_GATE=${C[5]}; ROW_DAEMON=${C[6]}; ROW_PLACES=${C[7]}; ROW_ROOTS=${C[8]}; ROW_CONTENT=${C[9]}
  ROW_CLASS=${C[10]}; ROW_CAP=${C[11]}; ROW_SIZE=${C[12]}; ROW_OKEXIT=${C[13]}; ROW_OKERR=${C[14]}
  ROW_STARTS=${C[15]}; ROW_STATS=${C[16]}; ROW_PROGRAM=${C[17]}; ROW_DEADLINE=${C[18]}
  ROW_KILL=${C[19]}; ROW_PATTERN=${C[20]}; ROW_TARGET=''
  case "$ROW_PARAMS" in
    target:*) ROW_TARGET=${ROW_PARAMS%% *}; ROW_TARGET=${ROW_TARGET#target:} ;;
  esac
}
set_row() {              # set_row NAME: the SET_ values of one shipped set
  find_row "$1" "${SROW[@]}" || return 1
  SET_KIND=${C[1]}; SET_USES=${C[2]}; SET_MEMBERS=${C[3]}; SET_SCOPE=${C[4]}; SET_ONLY=${C[5]}
  SET_DIRS=${C[6]}; SET_COPIES=${C[7]}; SET_LIMITS=${C[8]}
}
# pick CELL: PICK = the first exception that fits this step, else the default
pick() {
  local w part hit
  PICK=''
  cut_at ' ' "$1"
  for w in "${C[@]}"; do
    case "${w%%:*}" in
      *=*) hit=yes ;;
      *) PICK="$PICK${PICK:+ }$w"; continue ;;
    esac
    part=${w%%:*}
    cut_at ' ' "${part//&/ }"
    for part in "${C[@]}"; do
      case "$CTX" in *" $part "*) ;; *) hit=no ;; esac
    done
    if [ "$hit" = yes ]; then PICK=${w#*:}; return 0; fi
  done
}
define() {               # define TEMPLATE SERVES [KEY=VALUE]...: the values of the step at hand
  local a v
  TPL=$1; SERVES=$2; shift 2
  S_SET=''; S_PATH=''; S_ACCOUNT=''; CTX=' '
  V_DEPTH=''; V_CAP=''; V_SEL=''; V_SINCE=''; V_UNTIL=''; V_VIEW=''; V_DSET=''; V_EDGE=''
  V_SKIP=''; V_OBJ=''; V_Q=''; V_FAM=''; V_TABLE=''
  for a in "$@"; do
    v=${a#*=}
    case "${a%%=*}" in
      set)     S_SET="$S_SET${S_SET:+ }$v" ;;
      path)    S_PATH=$v; a='path=' ;;
      account) S_ACCOUNT=$v; a='account=' ;;
      depth)   V_DEPTH=$v ;;
      cap)     V_CAP=$v ;;
      sel)     V_SEL=$v ;;
      since)   V_SINCE=$v ;;
      until)   V_UNTIL=$v ;;
      view)    V_VIEW=$v ;;
      dset)    V_DSET=$v ;;
      edge)    V_EDGE=$v ;;
      skip)    V_SKIP=$v ;;
      obj)     V_OBJ=$v ;;
      q)       V_Q=$v ;;
      fam)     V_FAM=$v ;;
      table)   V_TABLE=$v ;;
    esac
    CTX="$CTX$a "
  done
}
load_spec() {            # load_spec FILE: the rules F1 to F7 and S1 to S13 of L4; the SP_ arrays
  local h n_i=1 n_want
  SP_ID=(); SP_FIELDS=()
  file_rules "$1" "$n_spec_bytes" || return 1
  h=${LN[0]}
  case "$h" in *"$TAB$TAB"*|*"$TAB") bad F6 1; return ;; esac
  cut_at "$TAB" "$h"
  [ "${#C[@]}" -eq 3 ] || [ "${#C[@]}" -eq 4 ] || { bad F6 1; return; }
  [ "${C[0]}" = lha-spec/1 ] && [ "${C[1]}" = "stage=$K_STAGE" ] || { bad F6 1; return; }
  case "${C[2]}" in steps=*) ;; *) bad F6 1; return ;; esac
  fits "$RE_UINT" "${C[2]#steps=}" || { bad F6 1; return; }
  num "${C[2]#steps=}"
  n_want=$(( n_num ))
  if [ "${#C[@]}" -eq 4 ]; then
    case "${C[3]}" in kit-fix=*) ;; *) bad F6 1; return ;; esac
    fits "$RE_FIX" "${C[3]#kit-fix=}" || { bad F6 1; return; }
  fi
  while [ "$n_i" -lt "$n_lines" ]; do
    spec_step "${LN[$n_i]}" "$(( n_i + 1 ))" || return 1
    n_i=$(( n_i + 1 ))
  done
  spec_slices || return 1
  [ "$n_want" -eq "${#SP_ID[@]}" ] && [ "$n_want" -gt 0 ] || { bad F6 1; return; }
  [ "$n_want" -le "$n_max_steps" ] || { bad F6 1; return; }
}
spec_step() {            # spec_step LINE NUMBER: the tests of one step line, in the order of L4
  local l=$1 at=$2 id tpl serves needs f k v i
  case "$l" in "step$TAB"*) l=${l#step$TAB} ;; *) bad F7 "$at"; return ;; esac
  case "$l" in *$CTL*) bad S12 "$at"; return ;; esac
  case "$l" in ''|"$TAB"*|*"$TAB$TAB"*|*"$TAB") bad S1 "$at"; return ;; esac
  cut_at "$TAB" "$l"
  F=("${C[@]}")
  for f in "${F[@]}"; do
    case "$f" in *=*) ;; *) bad S1 "$at"; return ;; esac
  done
  [ "${F[0]%%=*} ${F[1]%%=*} ${F[2]%%=*} ${F[3]%%=*}" = 'id template serves needs' ] || \
    { bad S1 "$at"; return; }
  id=${F[0]#*=}; tpl=${F[1]#*=}; serves=${F[2]#*=}; needs=${F[3]#*=}
  fits "$RE_ID" "$id" && fits "$RE_BASE" "$tpl" || { bad S3 "$at"; return; }
  case "$id" in pre-*|epi-*|run-*|keep-*|s0-*) bad S3 "$at"; return ;; esac
  for i in "${SP_ID[@]}"; do
    [ "$i" != "$id" ] || { bad S3 "$at"; return; }
  done
  row "$tpl" && [ "$ROW_STAGES" != - ] || { bad S4 "$at"; return; }
  fits "$RE_SERVES" "$serves" || { bad S5 "$at"; return; }
  fits "$RE_NEEDS" "$needs" || { bad S6 "$at"; return; }
  for f in "${F[@]}"; do
    case "$f" in path=*) ;; *$HI*) bad S12 "$at"; return ;; esac
  done
  F=("${F[@]:4}")
  define "$tpl" "$serves" "${F[@]}"
  spec_keys "$at" || return 1
  for f in "${F[@]}"; do
    k=${f%%=*}; v=${f#*=}
    case "$v" in ''|' '*|*' ') bad S11 "$at"; return ;; esac
    spec_value "$k" "$v" "$at" || return 1
  done
  spec_rights "$id" "$needs" "$at" || return 1
  SP_ID[${#SP_ID[@]}]=$id
  SP_FIELDS[${#SP_FIELDS[@]}]=$l
  SP_LINE[${#SP_ID[@]}]=$at
}
spec_keys() {            # S2 and S7: which keys stand on the line, how often and in which order
  local at=$1 f k p rule names=' ' seen=' ' rest n_high=0 n_t=0
  cut_at ' ' "$ROW_PARAMS"
  for p in "${C[@]}"; do
    k=${p%%:*}
    names="$names${k%[?]} "
  done
  for f in "${F[@]}"; do
    k=${f%%=*}
    case "$seen" in *" $k "*) bad S2 "$at"; return ;; esac
    seen="$seen$k "
    case "${ROW_TARGET:+target}:$k" in target:path|target:set|target:account)
      n_t=$(( n_t + 1 )); k=target ;;
    esac
    case "$names" in *" $k "*) rest=${names%% $k *} ;; *) bad S2 "$at"; return ;; esac
    num "${#rest}"
    [ "$n_num" -ge "$n_high" ] || { bad S2 "$at"; return; }
    n_high=$(( n_num ))
  done
  cut_at ' ' "$ROW_PARAMS"
  for p in "${C[@]}"; do
    k=${p%%:*}
    case "$k" in -|target) continue ;; esac
    rule=must
    case "$k" in *[?])                               # what it goes with: sel=since, or path=
      k=${k%[?]}
      rule=" $ROW_IF "; rule=${rule#* $k:}; rule=${rule%% *}
      case "$CTX" in *" $rule "*) ;; *) rule=never ;; esac
      case "$rule" in never) ;; *=) rule=may ;; *) rule=must ;; esac ;;
    esac
    case "$rule:$seen" in
      may:*|must:*" $k "*) ;;
      must:*|never:*" $k "*) bad S2 "$at"; return ;;
    esac
  done
  [ -n "$ROW_TARGET" ] || return 0
  [ "$n_t" -eq 1 ] || { bad S7 "$at"; return; }
  k=${F[0]%%=*}
  case ",$ROW_TARGET," in *",$k,"*) ;; *) bad S7 "$at"; return ;; esac
  [ "$k" != set ] || set_row "$S_SET" || { bad S7 "$at"; return; }
  case "$k: $SET_USES " in set:*" $TPL "*) ;; set:*) bad S7 "$at"; return ;; esac
}
spec_value() {           # S8, S9 and S13 for one value
  local k=$1 v=$2 at=$3 p t
  case "$k" in
    path) ok_path "$v" || bad S9 "$at"; return ;;
    account) fits "$RE_NAME" "$v" || bad S8 "$at"; return ;;
    set) return 0 ;;
  esac
  cut_at ' ' "$ROW_PARAMS"
  for p in "${C[@]}"; do
    case "$p" in "$k:"*|"$k?:"*) break ;; esac
  done
  t=${p#*:}
  case "$t" in
    uint:*) p=${t#uint:}; within "$v" "${p%-*}" "${p#*-}" || bad S8 "$at" ;;
    enum:*) case ",${t#enum:}," in *",$v,"*) ;; *) bad S8 "$at" ;; esac ;;
    *) fits "$RE_TIME" "$v" || { bad S8 "$at"; return; }
       case "$v" in *T00:00:00Z) ;; *) bad S13 "$at" ;; esac ;;
  esac
}
spec_rights() {          # S4 for the mode, S10, S6: may this step stand in this package?
  local id=$1 needs=$2 at=$3 r least literal=no hit=no
  pick "$ROW_STAGES"
  case "$PICK" in *"$LETTER"*) ;; *) bad S4 "$at"; return ;; esac
  if [ -n "$S_PATH" ]; then
    is_member "$S_PATH" "$ALL_SETS" || literal=yes
    [ "$ROW_ROOTS" != any ] || of_kernel "$S_PATH" || hit=yes
    cut_at ' ' "$ROW_ROOTS"
    for r in "${C[@]}"; do
      ! is_under "$S_PATH" "$r" || hit=yes
    done
    [ "$hit:$TPL:$literal" != yes:cfg-get:yes ] || hit=no
    [ "$hit" = yes ] || { bad S10 "$at"; return; }
  fi
  pick "$ROW_NEEDS"
  least=$PICK
  if [ -n "$S_PATH" ] && ! in_class "$S_PATH"; then least="$least-c8"; fi
  [ "$TPL:$literal" != cp-inert:yes ] || least="$least-c8"
  for r in c8 c10; do
    case "-$least-:-$needs-" in *"-$r-"*:*"-$r-"*) ;; *"-$r-"*:*) bad S6 "$at"; return ;; esac
  done
  case "-$needs-" in *-c8-*) granted C8 || { bad S6 "$at"; return; } ;; esac
  case "-$needs-" in *-c10-*) granted "C10:${id%%.*}" || { bad S6 "$at"; return; } ;; esac
  [ "$literal" = no ] && [ -z "$S_ACCOUNT$V_SINCE$V_UNTIL" ] || granted C8 || bad S6 "$at"
}
is_member() {            # is_member PATH "SET...": byte for byte a member written out in sets.tsv
  local s
  case "$1" in *[*\<]*|*' '*) return 1 ;; esac
  cut_at ' ' "$2"
  for s in "${C[@]}"; do
    find_row "$s" "${SROW[@]}"
    case " ${C[3]} " in *" $1 "*) return 0 ;; esac
  done
  return 1
}
in_class() {             # in_class PATH: does the class of the row at hand hold there by itself?
  local s m
  case "$TPL" in
    cp-log|z-log|log-edge) ;;
    *) [ "$ROW_PLACES" = - ] || is_member "$1" "$ROW_PLACES"; return ;;
  esac
  cut_at ' ' "$ROW_PLACES"
  for s in "${C[@]}"; do
    find_row "$s" "${SROW[@]}"
    cut_at ' ' "${C[3]}"
    for m in "${C[@]}"; do
      ! is_under "$1" "$m" || return 0
    done
  done
  return 1
}
spec_slices() {          # S3 for slices: together, numbered from 1, never beside the id itself
  local id base last='' closed=' ' n_i=0 n_want=1
  for id in "${SP_ID[@]}"; do
    n_i=$(( n_i + 1 ))
    base=${id%%.*}
    if [ "$base" = "$id" ]; then last=''; continue; fi
    if [ "$base" != "$last" ]; then
      n_want=1
      case "$closed" in *" $base "*) bad S3 "${SP_LINE[$n_i]}"; return ;; esac
      closed="$closed$base "
    fi
    [ "${id#*.}" = "$n_want" ] || { bad S3 "${SP_LINE[$n_i]}"; return; }
    case " ${SP_ID[*]} " in *" $base "*) bad S3 "${SP_LINE[$n_i]}"; return ;; esac
    n_want=$(( n_want + 1 ))
    last=$base
  done
}
#@region gates guard
LOADER_VARS=' LD_PRELOAD LD_LIBRARY_PATH LD_AUDIT BASH_ENV ENV SHELLOPTS BASHOPTS PS4 IFS '
SHOWN_VARS="$LOADER_VARS PATH HOME TMPDIR TZ LANG LC_ALL SHELL TERM USER LOGNAME SUDO_USER SUDO_UID
 SUDO_COMMAND SSH_CONNECTION SSH_CLIENT SSH_TTY STY TMUX HISTFILE "
SHOWN_VARS=${SHOWN_VARS//$NL/}
word_of() {              # word_of FILE: TEXT = its first line, or empty
  TEXT=''
  under_mount first "$1" || [ -n "$TEXT" ]
}
ancestry() {             # ANCESTORS and what they inherited; at most eight levels of environment
  local p n_lvl=0 e k
  self
  p=$PP; ANCESTORS=" $SP "; LOADERS=''; BOXED=no
  cut_at ' ' "${LHA_ENV0//,/ }"
  for k in "${C[@]}"; do inherited "$SP" "$k=-"; done
  while start_of "$p"; do
    ANCESTORS="$ANCESTORS$p "
    esc "$CN"; note "parent=$p $E"
    n_lvl=$(( n_lvl + 1 ))
    if [ "$n_lvl" -le 8 ]; then
      while IFS= read -r -d '' e; do inherited "$p" "$e"; done 2>/dev/null < "/proc/$p/environ"
    fi
    [ "$p" != 1 ] || break
    p=$CP
  done
}
inherited() {            # inherited PID NAME=VALUE: one variable of an ancestor
  local k=${2%%=*} v=${2#*=}
  case "$k" in ''|*[!A-Za-z0-9_]*) note "env-names=$1 not-plain"; return ;; esac
  case "$k" in container) BOXED=yes ;; SUDO_USER) ACCOUNT=${ACCOUNT:-$v} ;; esac
  case "$LOADER_VARS" in *" $k "*) ;; *) return ;; esac
  case ",$LOADERS," in *",$k,"*) ;; *) LOADERS="$LOADERS,$k" ;; esac
  case "$SHOWN_VARS" in *" $k "*) esc "${v:0:256}"; note "env=$1 $k=$E" ;;
    *) note "env-names=$1 $k" ;; esac
}
scan_proc() {            # one pass over the process directory, held in memory for s0-proc
  local p pid k r e login sess mine
  up; T0_UP=$UPT; T0_SEC=$SECONDS
  n_procs=0; PROCS=(); BASHES=(); TTY_ALL=' '; TTY_LOGIN=' '; TTY_OTHER=' '; OTHER=known
  word_of /proc/self/sessionid && mine=$TEXT || OTHER=unknown
  [ "$mine" != 4294967295 ] || OTHER=unknown
  under_mount names '/proc/[0-9]*'
  for p in "${FOUND[@]}"; do
    pid=${p#/proc/}
    start_of "$pid" || continue
    n_procs=$(( n_procs + 1 ))
    case "$ANCESTORS" in *" $pid "*) ;; *) [ "$CN" != bash ] || BASHES[${#BASHES[@]}]=$pid ;; esac
    if [ "$n_procs" -le 4096 ]; then
      r=-; e=-
      while read -r k r e _; do [ "$k" != Uid: ] || break; done 2>/dev/null < "$p/status"
      esc "$CN"
      PROCS[${#PROCS[@]}]="$pid$TAB$CP$TAB$r$TAB$e$TAB$ST$TAB$CT$TAB$CF$TAB$E$TAB$CS"
    fi
    [ "$CT" != 0 ] && [ "$n_procs" -le 20000 ] || continue
    login=4294967295; sess=''
    ! word_of "$p/loginuid" || login=$TEXT
    ! word_of "$p/sessionid" || sess=$TEXT
    case "$TTY_ALL" in *" $CT "*) ;; *) TTY_ALL="$TTY_ALL$CT " ;; esac
    [ "$login" != 4294967295 ] || continue
    case "$TTY_LOGIN" in *" $CT "*) ;; *) TTY_LOGIN="$TTY_LOGIN$CT " ;; esac
    [ "$sess" != "$mine" ] || continue
    case "$TTY_OTHER" in *" $CT "*) ;; *) TTY_OTHER="$TTY_OTHER$CT " ;; esac
  done
}
scan_sockets() {         # the four socket files, each in one read, cut at whole rows
  local f n_cap n_i
  SOCKS=(); SOCK_CUT=''
  for f in tcp:4096 tcp6:2048 udp:1024 udp6:1024; do
    num "${f#*:}"; n_cap=$(( n_num )); n_i=0; TEXT=''
    under_mount there "/proc/net/${f%:*}" || continue
    under_mount block "/proc/net/${f%:*}" "$(( n_cap * 200 ))"
    cut_at "$NL" "$TEXT"
    SOCKS[${#SOCKS[@]}]="==> /proc/net/${f%:*} <=="
    while [ "$n_i" -lt "${#C[@]}" ] && [ "$n_i" -le "$n_cap" ]; do
      SOCKS[${#SOCKS[@]}]=${C[$n_i]}
      n_i=$(( n_i + 1 ))
    done
    [ "$n_i" -eq "${#C[@]}" ] || SOCK_CUT="$SOCK_CUT${SOCK_CUT:+,}${f%:*}"
  done
}
count_words() {          # count_words TEXT: n_words
  cut_at ' ' "$1"
  num "${#C[@]}"
  n_words=$(( n_num ))
}
gate_host() {
  word_of /proc/sys/kernel/hostname
  HOST_SAME=no
  [ "$TEXT" != "$K_HOSTNAME" ] || HOST_SAME=yes
  esc "$TEXT"; HOST=${E:0:64}
  say "GATE hostname host=$HOST ticket=${K_HOSTNAME:0:64} match=$HOST_SAME"
}
# NS: same, other or unknown against process 1; the table goes to RUNINFO.txt
same_space() {
  local n w
  NS=same
  for n in mnt pid net uts ipc user cgroup; do
    w=unknown
    if under_mount there "/proc/self/ns/$n" && under_mount there "/proc/1/ns/$n"; then
      w=other
      ! under_mount same "/proc/self/ns/$n" "/proc/1/ns/$n" || w=same
    fi
    note "ns=$n:$w"
    case "$w:$NS" in other:*) NS=other ;; unknown:same) NS=unknown ;; esac
  done
}
kernel_before() {        # kernel_before N: is it older than N, each part of the version times 1024?
  local v n_have=0
  word_of /proc/sys/kernel/osrelease || return 1
  cut_at . "${TEXT%%[!0-9.]*}"
  for v in "${C[0]}" "${C[1]:-0}" "${C[2]:-0}"; do
    num "$v" || return 1
    n_have=$(( n_have * 1024 + n_num ))
  done
  num "$1"
  [ "$n_have" -lt "$n_num" ]
}
gate_running() {
  local k v rest uid euid gid cap='' nnp=unknown sec=unknown caps=partial
  local ctx pidns userns=unknown hints full
  while read -r k v rest; do
    case "$k" in
      Uid:) uid=$v; euid=${rest%%[!0-9]*} ;;
      Gid:) gid=$v ;;
      CapEff:) cap=$v ;;
      NoNewPrivs:) nnp=$v ;;
      Seccomp:) sec=$v ;;
    esac
  done < /proc/self/status
  if word_of /proc/sys/kernel/cap_last_cap && num "$TEXT"; then
    printf -v full '%016x' "$(( 2 ** (n_num + 1) - 1 ))"
    [ "$cap" != "$full" ] || caps=full
  else
    case "$cap" in *fffffeff|*ffffffff) caps=full ;; esac  # before the kernel named its last one
  fi
  word_of /proc/self/attr/current; esc "${TEXT:-none}"; ctx=${E:0:64}
  same_space
  pidns=other
  if start_of 2; then
    num "$CF" || n_num=0
    [ "$CP" != 0 ] || [ "$(( n_num / 2097152 % 2 ))" -ne 1 ] || pidns=initial
  elif ! start_of 1; then
    pidns=unknown
  fi
  # Before 2.6.24 there is one process space (and no kthreadd to know it by), before 3.5 no
  # map of user ids; only OpenVZ, which shows /proc/vz, had containers on such kernels.
  if kernel_before 2103320 && ! under_mount there /proc/vz; then pidns=initial; fi
  if read -r k v rest 2>/dev/null < /proc/self/uid_map; then
    userns=other
    [ "$k $v ${rest// /}" != '0 0 4294967295' ] || userns=initial
  elif kernel_before 3150848; then
    userns=initial
  fi
  start_of 1; esc "$CN"; hints="pid1:${E:0:15}"
  [ "$BOXED" = no ] || hints="$hints,container-var"
  for k in /.dockerenv /run/.containerenv /run/systemd/container; do
    ! under_mount there "$k" || hints="$hints,runtime-marker"
  done
  mount_of /
  hints="$hints,rootfs:$MT_TYPE"
  k="GATE RUNNING AS uid=$uid euid=$euid gid=$gid caps=$caps nnp=$nnp seccomp=$sec context=$ctx"
  say "$k ns-vs-pid1=$NS pidns=$pidns userns=$userns hints=$hints"
}
# audit_conf FILE: every action setting; what may stop the host goes to A_HALT
audit_conf() {
  local n_i=0 l k v name=${1##*/}
  under_mount there "$1" || return 1
  if ! under_mount file "$1" || ! under_mount lines "$1"; then
    A_HALT="$A_HALT,$name:unreadable"
    return 0
  fi
  [ "$n_lines" -gt 0 ] || [ -n "$TAIL" ] || return 0
  shopt -s nocasematch
  while [ "$n_i" -lt "$n_lines" ]; do
    l=${LN[$n_i]%%#*}
    n_i=$(( n_i + 1 ))
    case "$l" in *=*) ;; *) continue ;; esac
    k=${l%%=*}; k=${k//[ $TAB]/}
    v=${l#*=}; v=${v#"${v%%[! $TAB]*}"}; v=${v%%[ $TAB]*}
    case "$k" in
      log_file) A_LOG=$v ;;
      space_left) A_SL=$v ;;
      admin_space_left) A_ASL=$v ;;
      *_action) audit_action "${k%_action}" "$v" ;;
    esac
  done
  shopt -u nocasematch
}
# audit_action SETTING WORD: a word the runner does not know counts as halting
audit_action() {
  local n_i=0
  while [ "$n_i" -lt "${#A_SET[@]}" ] && [ "${A_SET[$n_i]}" != "$1" ]; do n_i=$(( n_i + 1 )); done
  esc "$1"; A_SET[$n_i]=${E:0:64}                    # the last line that sets a name wins
  esc "$2"; A_WORD[$n_i]=${E:0:64}
}
audit_rule() {           # audit_rule LINE: -f, -e, and whether program starts are recorded
  local l=" ${1//$TAB/ } "
  case "$l" in *' -f '[0-2]' '*) l=${l#* -f }; A_F=${l%% *}; return ;; esac
  case "$l" in *' -e '[0-2]' '*) l=${l#* -e }; A_E=${l%% *}; return ;; esac
  case "$l" in
    *always,exit*|*exit,always*) ;;
    *) return ;;
  esac
  case "$l" in
    *execve*|*' -S all '*|*'syscall=all'*) A_EXEC=yes ;;
    *' -S '*|*syscall=*) ;;
    *) A_EXEC=yes ;;
  esac
}
read_audit() {           # everything of L8 that built-ins can read about audit, before any program
  local f n_i l
  A_SET=(); A_WORD=(); A_HALT=''; A_LOG=''; A_SL=unset; A_ASL=unset; A_F=unset; A_E=unset
  A_EXEC=no; A_RULES=no; A_CONF=no; A_BOOT=unset; A_SRC=files; LOG_FS=pending; A_PLACE=''
  ! audit_conf /etc/audit/auditd.conf || A_CONF=yes
  audit_conf /etc/audisp/audispd.conf
  for f in /etc/audisp /etc/audit; do
    under_mount file "$f/plugins.d/au-remote.conf" || continue
    under_mount lines "$f/plugins.d/au-remote.conf" || continue
    for l in "${LN[@]}"; do
      case "${l//[ $TAB]/}" in active=yes*) audit_conf "$f/audisp-remote.conf" ;; esac
    done
  done
  HITS=()
  expand '/etc/audit/rules.d/*.rules'
  for f in /etc/audit/audit.rules "${HITS[@]}"; do
    under_mount file "$f" && under_mount lines "$f" || continue
    A_RULES=yes
    for l in "${LN[@]}"; do
      case "$l" in '#'*) ;; *) audit_rule "$l" ;; esac
    done
  done
  word_of /proc/cmdline
  case " $TEXT " in
    *' audit='*) l=" $TEXT "; l=${l##* audit=}; esc "${l%% *}"; A_BOOT=${E:0:64} ;;
  esac
  [ "$A_CONF" = no ] || A_LOG=${A_LOG:-/var/log/audit/audit.log}
  if [ -n "$A_LOG" ] && plain_path "$A_LOG"; then
    A_PLACE=$A_LOG
    under_mount there "$A_LOG" || A_PLACE=${A_LOG%/*}
  fi
}
gate_audit() {           # the audit line, from what is known by now; HALT for the comparison
  local n_i=0 w actions='' halting=$A_HALT line
  shopt -s nocasematch
  while [ "$n_i" -lt "${#A_SET[@]}" ]; do
    w="${A_SET[$n_i]}:${A_WORD[$n_i]}"
    actions="$actions,$w"
    case "${A_WORD[$n_i]}" in
      ignore|syslog|rotate|keep_logs|email|suspend|stop|reconnect|warn_once|warn_once_continue) ;;
      *) halting="$halting,$w" ;;
    esac
    n_i=$(( n_i + 1 ))
  done
  shopt -u nocasematch
  HALTING=${halting#,}
  HALT=no
  if [ -n "$HALTING" ] || [ "$A_F" = 2 ]; then HALT=yes; fi
  if [ "$HALT$A_RULES$A_SRC" = noyesfiles ] && [ -z "$T_auditctl" ]; then HALT=unknown; fi
  if [ "$HALT$A_CONF$A_RULES$A_ASKED" = nonoyesfailed ]; then HALT=unknown; fi
  actions=${actions#,}
  line="GATE audit halt=$HALT halting=${HALTING:-none} actions=${actions:-none} space_left=$A_SL"
  line="$line admin_space_left=$A_ASL -f=$A_F -e=$A_E exec rule: $A_EXEC audit=$A_BOOT"
  say "$line log-fs=$LOG_FS source=$A_SRC"
}
declared() {             # worse than declared: refused; better: a note
  local found=''
  case "$D_HALT:$HALT" in
    no:yes|no:unknown) fail "audit declared=audit-halt:no found=halt=$HALT" ;;
    yes:no|yes:unknown) note "note declared=audit-halt:yes found=halt=$HALT" ;;
  esac
  case "$D_EXEC:$A_EXEC" in
    no:yes) fail 'audit declared=exec-audit:no found=exec rule: yes' ;;
    yes:no) note 'note declared=exec-audit:yes found=exec rule: no' ;;
  esac
}
# what pre-audit-status and pre-audit-rules printed replaces the files' word
ask_kernel() {
  local w last='' l
  A_ASKED=failed
  if [ -s "$B/raw/pre-audit-status.out" ]; then
    A_ASKED=yes; A_SRC=kernel; A_EXEC=no
    while read -r l; do
      cut_at ' ' "$l"
      for w in "${C[@]}"; do
        case "$last=$w" in
          failure=[0-2]|*=flag=[0-2]) A_F=${w#flag=} ;;
          enabled=[0-2]|*=enabled=[0-2]) A_E=${w#enabled=} ;;
        esac
        last=$w
      done
    done < "$B/raw/pre-audit-status.out"
    while IFS= read -r l; do audit_rule "$l"; done < "$B/raw/pre-audit-rules.out"
  fi
  gate_audit
  declared
}
gate_core() {
  word_of /proc/sys/kernel/core_pattern
  esc "$TEXT"
  say "GATE core pattern=${E:0:64}"
}
gate_sessions() {
  local t other n_wait=0 n_total
  if [ "$n_procs" -gt 20000 ]; then
    say 'GATE sessions total=unknown other=unknown waiting=unknown'
    return
  fi
  cut_at ' ' "$TTY_ALL"
  for t in "${C[@]}"; do
    case "$TTY_LOGIN" in *" $t "*) ;; *) n_wait=$(( n_wait + 1 )) ;; esac
  done
  count_words "$TTY_LOGIN"; n_total=$(( n_words ))
  count_words "$TTY_OTHER"; other=$n_words
  [ "$OTHER" = known ] || other=unknown
  say "GATE sessions total=$n_total other=$other waiting=$n_wait"
}
# the system-wide entries, and what is mapped into this shell from elsewhere
gate_preload() {
  local l e p f n_ent=0 n_decl=0 n_und=0 n_out=0 n_del=0 seen="$NL" first=''
  UNDECLARED=''
  if under_mount file /etc/ld.so.preload && under_mount lines /etc/ld.so.preload; then
    for l in "${LN[@]}" "$TAIL"; do
      l=${l%%#*}
      cut_at ' ' "${l//:/ }"
      for e in "${C[@]}"; do
        n_ent=$(( n_ent + 1 )); f=no
        for p in "${PRE_PATH[@]}"; do [ "$p" != "$e" ] || f=yes; done
        if [ "$f" = yes ]; then n_decl=$(( n_decl + 1 )); continue; fi
        n_und=$(( n_und + 1 ))
        UNDECLARED=${UNDECLARED:-$e}
      done
    done
  fi
  while read -r _ _ _ _ _ p; do
    case "$p" in /*) ;; *) continue ;; esac
    case "$seen" in *"$NL$p$NL"*) continue ;; esac
    seen="$seen$p$NL"
    case "$p" in *' (deleted)') n_del=$(( n_del + 1 )) ;; esac
    case "$p" in
      /lib/*|/lib64/*|/lib32/*|/usr/lib/*|/usr/lib64/*|/usr/lib32/*|/bin/*|/usr/bin/*) ;;
      *) n_out=$(( n_out + 1 )); esc "$p"; note "tool=mapped-outside ${E:0:256}" ;;
    esac
    case "$p" in */ld-*.so*|*/ld.so*|*/libc.so*|*/libc-*.so*) LIBS="$LIBS$p$NL" ;; esac
  done < /proc/self/maps
  l="GATE preload entries=$n_ent declared=$n_decl undeclared=$n_und"
  say "$l mapped-outside=$n_out deleted=$n_del"
}
gate_logind() {
  local f l v=unknown
  HITS=()
  for f in /usr/lib/systemd/logind.conf.d /run/systemd/logind.conf.d /etc/systemd/logind.conf.d; do
    expand "$f/*.conf"
    FILES=("${FILES[@]}" "${HITS[@]}")
  done
  for f in /etc/systemd/logind.conf "${FILES[@]}"; do
    under_mount file "$f" && under_mount lines "$f" || continue
    for l in "${LN[@]}"; do
      case "${l//[ $TAB]/}" in
        KillUserProcesses=yes|KillUserProcesses=true) v=yes ;;
        KillUserProcesses=1|KillUserProcesses=on) v=yes ;;
        KillUserProcesses=no|KillUserProcesses=false) v=no ;;
        KillUserProcesses=0|KillUserProcesses=off) v=no ;;
      esac
    done
  done
  say "GATE logind kill-user-processes=$v"
}
count_cpus() {           # n_cpus, once: a range list such as 0-7,16-23
  local r n_a
  n_cpus=0
  if word_of /sys/devices/system/cpu/online; then
    cut_at ' ' "${TEXT//,/ }"
    for r in "${C[@]}"; do
      num "${r%-*}" || { n_cpus=0; break; }
      n_a=$(( n_num ))
      num "${r#*-}" || { n_cpus=0; break; }
      n_cpus=$(( n_cpus + n_num - n_a + 1 ))
    done
  fi
  [ "$n_cpus" -eq 0 ] || return 0
  while read -r r _; do
    case "$r" in cpu[0-9]*) n_cpus=$(( n_cpus + 1 )) ;; cpu) ;; *) break ;; esac
  done < /proc/stat
}
# LOAD1 and n_load in hundredths, n_avail, n_total; 1 when a figure is missing
read_load() {
  local k v n_free=0 n_buf=0 n_cache=0 n_shm=0 n_huge=0 n_page=0 f
  MEASURED=no; ESTIMATE=''; PSI=''; n_avail=-1; n_total=0
  word_of /proc/loadavg || return 1
  LOAD1=${TEXT%% *}
  fits '^[0-9]+\.[0-9][0-9]$' "$LOAD1" && num "${LOAD1/./}" || return 1
  n_load=$(( n_num ))
  while read -r k v _; do
    num "$v" || continue
    case "$k" in
      MemTotal:) n_total=$(( n_num )) ;;
      MemAvailable:) n_avail=$(( n_num )) ;;
      MemFree:) n_free=$(( n_num )) ;;
      Buffers:) n_buf=$(( n_num )) ;;
      Cached:) n_cache=$(( n_num )) ;;
      Shmem:) n_shm=$(( n_num )) ;;
      HugePages_Total:) n_huge=$(( n_num )) ;;
      Hugepagesize:) n_page=$(( n_num )) ;;
    esac
  done < /proc/meminfo
  n_total=$(( n_total - n_huge * n_page ))
  if [ "$n_avail" -lt 0 ]; then
    n_avail=$(( n_free + n_buf + n_cache - n_shm ))
    ESTIMATE=' mem=estimate'
  fi
  [ "$n_total" -gt 0 ] && [ "$n_free" -gt 0 ] && [ "$n_cpus" -gt 0 ] || return 1
  for f in cpu:cpu mem:memory io:io; do
    word_of "/proc/pressure/${f#*:}" || continue
    v=${TEXT#*avg10=}; v=${v%% *}
    ! fits '^[0-9]+\.[0-9][0-9]$' "$v" || PSI="$PSI psi-${f%:*}=$v"
  done
  MEASURED=yes
}
over() {                 # over ALLOWANCE: OVER, the thresholds of the ticket this reading is over
  local n_l=$(( n_load - $1 ))
  [ "$n_l" -ge 0 ] || n_l=0
  OVER=none
  [ "$n_l" -le "$(( n_load_pct * n_cpus ))" ] || OVER=load
  [ "$(( n_avail * 100 ))" -lt "$(( n_mem_pct * n_total ))" ] || return 0
  [ "$n_avail" -lt 1048576 ] || return 0
  if [ "$OVER" = load ]; then OVER=both; else OVER=mem; fi
}
# the first reading: printed, never waited on; only the owner's floor ends a run
gate_load() {
  local l
  count_cpus
  if ! read_load; then GATE_ON=no; say 'GATE load not-measured'; return; fi
  GATE_ON=yes
  over 0
  FLOOR="load1=$LOAD1 load-pct=$(( n_load / n_cpus )) mem-avail-kib=$n_avail mem-total-kib=$n_total"
  say "GATE load cpus=$n_cpus $FLOOR over=$OVER$PSI$ESTIMATE"
  if [ "$(( n_total / 4 ))" -lt "$n_max_read" ]; then
    l=$n_max_read
    n_max_read=$(( n_total / 4 ))
    note "max-read-kib=$n_max_read lowered-from=$l"
  fi
}
stop_floor() {
  [ "$GATE_ON" = yes ] || return 0
  if [ "$n_stop_load" -gt 0 ] && [ "$n_load" -gt "$(( n_stop_load * n_cpus ))" ]; then
    fail "host-busy $FLOOR"
  fi
  if [ "$n_stop_mem" -gt 0 ] && [ "$(( n_avail * 100 ))" -lt "$(( n_stop_mem * n_total ))" ]; then
    fail "host-busy $FLOOR"
  fi
}
# headroom ID [no-wait]: may a held step start? READING: the one that failed
headroom() {
  local n_from n_step n_pause was
  [ "$GATE_ON" = yes ] && read_load || return 0
  over 100                                           # the runner is one task of the figure it reads
  READING="load1=$LOAD1 mem-avail-kib=$n_avail"
  [ "$OVER" != none ] || return 0
  n_step=$(( n_load_wait / 4 ))
  [ "$n_step" -gt 0 ] || [ "$n_load_wait" -eq 0 ] || n_step=1
  [ "$n_step" -le "$(( n_load_wait - n_waited ))" ] || n_step=$(( n_load_wait - n_waited ))
  KEEP_BACK=no; time_left                            # a wait ends with the wall clock
  [ "$n_step" -le "$n_left" ] || n_step=$(( n_left ))
  [ -z "$2" ] && [ "$n_step" -gt 0 ] || return 1
  [ "$n_pauses" -lt "$(( (n_load_wait + 14) / 15 ))" ] || return 1
  was="$READING$PSI"
  say "WAIT load before=$1 up to $n_step s"
  up; n_from=$(( n_up ))
  while [ "$OVER" != none ] && [ "$STOP" = 0 ] && [ "$(( n_up - n_from ))" -lt "$n_step" ] && \
      [ "$n_pauses" -lt "$(( (n_load_wait + 14) / 15 ))" ]; do
    n_pause=$(( n_step - (n_up - n_from) ))
    [ "$n_pause" -le 15 ] || n_pause=15
    [ "$FORM" = fifo ] || n_timers=$(( n_timers + 1 ))
    nap "$n_pause"
    n_pauses=$(( n_pauses + 1 ))
    up
    read_load || break
    over 100
    READING="load1=$LOAD1 mem-avail-kib=$n_avail"
  done
  n_waited=$(( n_waited + n_up - n_from ))
  note "load-wait before=$1 seconds=$(( n_up - n_from )) $was"
  [ "$OVER" = none ] || [ "$MEASURED" = no ]
}
lower() {                # the two priority starts, right before the first step the gate can hold
  [ "$LOWERED" = '' ] || return 0
  LOWERED=no; PRI_CPU=not-lowered; PRI_IO=not-lowered; PRI_BACK=not-due
  self; n_nice0=0
  num "$NI" && n_nice0=$(( n_num ))
  if [ "$n_nice0" -lt 10 ] && [ -n "$T_renice" ]; then
    LOWERED=yes; V_NICE=lower
    unseen i-renice
  fi
  self
  ! num "$NI" || [ "$n_num" -lt 10 ] || PRI_CPU=lowered
  [ -n "$T_ionice" ] || return 0
  unseen i-ionice
  [ "$RC" != 0 ] || PRI_IO=lowered
}
set_back() {             # never to a better value than the run began with
  if [ "$LOWERED" = yes ]; then
    V_NICE=back
    unseen i-renice
    self
    PRI_BACK=refused
    ! num "${NI#-}" || [ "$n_num" -gt "$n_nice0" ] || PRI_BACK=restored
  fi
  note "priority cpu=${PRI_CPU:-not-lowered} io=${PRI_IO:-not-lowered} \
nice-back=${PRI_BACK:-not-due}"
}
epoch_of() {             # epoch_of TIME: n_epoch, from the civil date
  local n_y n_m n_d n_s
  num "${1:0:4}"; n_y=$(( n_num ))
  num "${1:5:2}"; n_m=$(( n_num ))
  num "${1:8:2}"; n_d=$(( n_num ))
  num "${1:11:2}"; n_s=$(( n_num * 3600 )); num "${1:14:2}"; n_s=$(( n_s + n_num * 60 ))
  num "${1:17:2}"; n_s=$(( n_s + n_num ))
  if [ "$n_m" -le 2 ]; then n_y=$(( n_y - 1 )); n_m=$(( n_m + 12 )); fi
  n_d=$(( 365 * n_y + n_y / 4 - n_y / 100 + n_y / 400 + (153 * (n_m - 3) + 2) / 5 + n_d - 719469 ))
  n_epoch=$(( n_d * 86400 + n_s ))
}
utc_of() {               # utc_of EPOCH: UTC, as every file of the bundle writes a time
  local n_z=$(( $1 / 86400 + 719468 )) n_s=$(( $1 % 86400 )) n_e n_o n_y n_p n_d n_m
  n_e=$(( n_z / 146097 )); n_o=$(( n_z % 146097 ))
  n_y=$(( (n_o - n_o / 1460 + n_o / 36524 - n_o / 146096) / 365 ))
  n_d=$(( n_o - (365 * n_y + n_y / 4 - n_y / 100) )); n_p=$(( (5 * n_d + 2) / 153 ))
  n_d=$(( n_d - (153 * n_p + 2) / 5 + 1 )); n_m=$(( n_p < 10 ? n_p + 3 : n_p - 9 ))
  n_y=$(( n_y + n_e * 400 + (n_m <= 2 ? 1 : 0) ))
  printf -v UTC '%04d-%02d-%02dT%02d:%02d:%02dZ' "$n_y" "$n_m" "$n_d" "$(( n_s / 3600 ))" \
    "$(( n_s / 60 % 60 ))" "$(( n_s % 60 ))"
}
#@region pack guard
tree_files() {           # TF: every file of the tree, each with its path inside the tree
  local f
  TF=()
  set +f
  for f in "$B/"* "$B/raw/"* "$B/files/"* "$B/logs/"*; do
    f=${f#"$B"/}
    [ -f "$B/$f" ] || continue
    case "$f" in raw/*.err) [ -s "$B/$f" ] || continue ;; esac
    TF[${#TF[@]}]=$f
  done
  set -f
}
is_kept_back() {         # is_kept_back REL: an output the ticket or the pack line withholds
  local f
  for f in "${WH_FILE[@]}"; do [ "$f" != "$B/$1" ] || return 0; done
  return 1
}
write_manifest() {       # write_manifest NAME REL...: rows for these files from HN and HV
  local name=$1 rel
  shift
  n_bytes=0
  for rel in "$@"; do
    hash_of "$B/$rel" || continue
    printf '%s  %s\n' "$H" "$rel" >> "$B/$name.$SUMS"
    num "${#H}"; n_bytes=$(( n_bytes + n_num + 3 ))
    num "${#rel}"; n_bytes=$(( n_bytes + n_num ))
  done
}
hash_files() {           # hash_files REL...: one start without a record; HN and HV
  local rel
  T=()
  for rel in "$@"; do T[${#T[@]}]="$B/$rel"; done
  HN=(); HV=()
  if [ -n "$HASH" ] && [ "${#T[@]}" -gt 0 ]; then
    quiet fs-hash
    hash_rows "${LN[@]}"
  fi
}
print_hash() {           # print_hash NAME: the line the operator reports
  if [ -z "$HASH" ] || [ ! -f "$B/$1.$SUMS" ]; then say "$1 none"; return; fi
  local n_size=$(( n_bytes ))
  hash_files "$1.$SUMS"
  say "$1 $SUMS=${HV[0]} bytes=$n_size"
}
first_manifest() {       # run-manifest0: every file but the withheld ones and what it writes itself
  local rel list=()
  withheld_files
  tree_files
  for rel in "${TF[@]}"; do is_kept_back "$rel" || list[${#list[@]}]=$rel; done
  ID=run-manifest0; define fs-hash B-01; row fs-hash
  n_seq=$(( n_seq + 1 )); SEQ=$n_seq; PART=0; M=(); MARK=''; POOL=main; BYTES=pack; RIGHT=end
  if [ -z "$HASH" ]; then
    record_plain "$ID" 'skipped (no-tool)'
    RUNINFO=closed
    print_hash MANIFEST0
    return
  fi
  T=()
  for rel in "${list[@]}"; do T[${#T[@]}]="$B/$rel"; done
  RUNINFO=closed                                     # its last line stands before it is hashed
  REC=yes; LIMIT=-; n_max_dl=300
  dispatch fs-hash
  HN=(); HV=()
  [ "$RAN" != yes ] || { load_lines "$B/raw/$ID.out"; hash_rows "${LN[@]}"; }
  write_manifest MANIFEST0 "${list[@]}"
  POOL=pack
  print_hash MANIFEST0
}
# what changed between the run and the pack; HN and HV stay for the last list
check_first() {
  local n_i=0 h rel
  [ -f "$B/MANIFEST0.$SUMS" ] || { say "INCOMPLETE: no MANIFEST0.$SUMS"; return; }
  load_lines "$B/MANIFEST0.$SUMS"
  while [ "$n_i" -lt "$n_lines" ]; do
    h=${LN[$n_i]%%  *}; rel=${LN[$n_i]#*  }
    n_i=$(( n_i + 1 ))
    case "$rel" in STEPS.tsv) continue ;; esac       # it grew by the record of the first manifest
    hash_of "$B/$rel" && [ "$H" = "$h" ] || CHANGED="$CHANGED $rel"
  done
}
move_withheld() {        # the outputs the owner keeps: hashed, listed, moved out of the tree
  local n_i=0 f rel reason small=no h
  [ "${#WH_FILE[@]}" -gt 0 ] || return 0
  T=("${WH_FILE[@]}")
  quiet fs-stat
  n_own=0
  read_rows after "${WH_FILE[@]}"
  while [ "$n_i" -lt "${#WH_FILE[@]}" ]; do
    f=${WH_FILE[$n_i]}; rel=${f#"$B"/}
    n_i=$(( n_i + 1 ))
    row_of "$f" && num "${D[4]}" || continue
    reason=ticket
    case "$WITHHOLD" in *" ${WH_ID[$(( n_i - 1 ))]%%.*} "*) ;; *) reason='command line' ;; esac
    h=-
    if [ "$n_num" -ge 4096 ]; then
      [ "$SUMS" != sha256 ] || ! hash_of "$f" || h=$H
    elif [ "$n_num" -gt 0 ] && [ "$reason" != ticket ]; then
      small=yes
    fi
    printf '%s\t%s\t%s\tyes\t%s\t%s\n' "${WH_ID[$(( n_i - 1 ))]}" "$rel" "$n_num" "$reason" "$h" \
      >> "$B/WITHHELD.tsv"
    say "WITHHELD: step=${WH_ID[$(( n_i - 1 ))]} file=$rel bytes=$n_num withheld=yes"
  done
  T=("$OUT/withheld"); unseen i-mkdir
  T=("${WH_FILE[@]}"); MOVE=withheld
  if [ "$small" = yes ] && [ -f "$B/MANIFEST0.$SUMS" ]; then  # it holds the hash of a small file
    printf '%s\t%s\t%s\tyes\t%s\t-\n' - "MANIFEST0.$SUMS" "$n_first_bytes" 'command line' \
      >> "$B/WITHHELD.tsv"
    FIRST_OUT=yes
    T=("$B/MANIFEST0.$SUMS" "${T[@]}")
  fi
  unseen i-mv
  for f in "${WH_FILE[@]}"; do [ ! -f "$B/${f#"$B"/}" ] || PACK_BAD=yes; done
}
pack() {                 # the withheld outputs out, the last manifest, the one archive
  local rel list=() n_last
  POOL=pack; BYTES=pack; RIGHT=end; AT_END=1; n_max_dl=300; ID=run-pack; MARK=''
  PACK_BAD=no; CHANGED=''; FIRST_OUT=no; F_INT=''; STOP=0
  define fs-hash B-01; row fs-hash
  withheld_files
  tree_files
  hash_files "${TF[@]}"
  [ -z "$HASH" ] || check_first
  load_lines "$B/MANIFEST0.$SUMS" 2>/dev/null; n_first_bytes=$(( n_bytes ))
  move_withheld
  if [ "$PACK_BAD" = yes ]; then
    say 'INCOMPLETE: a withheld output is still in the tree'
    return 1
  fi
  for rel in "${TF[@]}"; do
    case "$FIRST_OUT:$rel" in yes:MANIFEST0.*) continue ;; esac
    is_kept_back "$rel" || list[${#list[@]}]=$rel
  done
  if [ -n "$HASH" ]; then
    # HN and HV still hold the tree as it was hashed above: nothing in it is written after that
    write_manifest MANIFEST "${list[@]}"
    n_last=$(( n_bytes ))
    if [ -f "$B/WITHHELD.tsv" ]; then
      hash_files WITHHELD.tsv
      write_manifest MANIFEST WITHHELD.tsv
      n_bytes=$(( n_bytes + n_last ))
    fi
  fi
  [ -z "$CHANGED" ] || say "INCOMPLETE: changed since the run:${CHANGED:0:400}"
  archive
  print_hash MANIFEST
}
archive() {              # one file, .tar.gz where the check at start took it, else .tar, never both
  if [ "$STOP" = 1 ]; then
    say 'INCOMPLETE: packing was stopped, the folder is the bundle'
    return
  fi
  [ -n "$T_tar" ] || return 0
  V_FORM=tar; ARCHIVE="$OUT/$TOP.tar"
  if [ "$TAR_GZ" = yes ]; then V_FORM=gz; ARCHIVE="$OUT/$TOP.tar.gz"; fi
  unseen i-tar
  if [ "$RC" != 0 ]; then say 'INCOMPLETE: no archive, the folder is the bundle'; fi
}
close_run() {            # close_run WORD: the last lines, the first manifest and the pack
  run_facts "$1"
  first_manifest
  [ "$PACKING" = no ] || pack
}
pack_command() {         # pack DIR [--withhold ID]...: for a run without its pack, or one that died
  local id kind seq step part n_wait f seen=' ' pid start began tpl up_at open=''
  TOP="b${K_NONCE:0:8}-$K_STAGE"
  self; WP="pack-$SP-"                     # the run, or a pack before this one, left its own
  RUNINFO=closed
  [ -f "$OUT/$TOP/STEPS.tsv" ] || fail "pack step=-"
  B="$OUT/$TOP"
  for f in sha256 sha1 md5; do [ ! -f "$B/MANIFEST.$f" ] || fail 'pack done'; done
  gate_second pack
  while IFS=$TAB read -r kind seq step part tpl _ up_at _ pid start _; do
    case "$kind" in
      B) seen="$seen$step ${step%%.*} "; open="$step $part ${pid:--} ${start:--} $up_at $tpl" ;;
      E) open='' ;;
    esac
  done < "$B/STEPS.tsv"
  if [ -n "$HASH" ] && under_mount lines "$PKG/spec"; then
    for id in "${LN[@]}"; do
      case "$id" in step*) id=${id#*id=}; id=${id%%$TAB*}; seen="$seen$id ${id%%.*} " ;; esac
    done
  fi
  cut_at ' ' "$WITHHOLD_MORE"
  for id in "${C[@]}"; do case "$seen" in *" $id "*) ;; *) fail "pack step=$id" ;; esac; done
  TAR_GZ=yes; POOL=pack; AT_END=1; ID=run-pack; RIGHT=end
  if [ -p "$OUT/timer.fifo" ]; then timer_test; fi
  if [ -n "$open" ]; then
    cut_at ' ' "$open"
    step=${C[0]}; part=${C[1]}; pid=${C[2]}; start=${C[3]}; began=${C[4]}; tpl=${C[5]}
    if [ "$pid" != - ] && same "$pid" "$start"; then
      up
      n_wait=300
      row "$tpl" && pick "$ROW_DEADLINE" && num "$PICK" && n_wait=$(( n_num ))
      num "${began%%.*}"
      n_wait=$(( n_num + n_wait + n_grace_long + n_grace - n_up ))
      [ "$n_wait" -le 0 ] || fail "pack child pid=$pid step=$step wait=$n_wait s"
      SUM="$OUT/$TOP.summary"
      f=$step
      [ "$part" = 0 ] || f="$step-$part"
      say "LEFT RUNNING: $pid $step"
      LEFT=("$pid $step $f")
      T=("$B/raw/$f.out" "$B/raw/$f.err"); MOVE=left
      unseen i-mv
      partials
    fi
  fi
  SUM="$OUT/$TOP.summary"
  pack
}
partials() {             # one capped copy of what each left-running child had written
  local l
  for l in "${LEFT[@]}"; do
    cut_at ' ' "$l"
    [ -f "$OUT/left/${C[2]}.out" ] || continue
    SRC="$OUT/left/${C[2]}.out"; OFILE="$B/raw/${C[2]}.partial"; SAFE=no; SKIP=(); n_blocks=16
    unseen cp-log
  done
}
#@region steps plain
# more than any time in seconds: a class above it
n_wide=100000000000
# microseconds in a second, as journalctl prints them
n_usec=1000000
MOVE=left; REF=''
DRY=no; PACKING=yes; DONE=no; DIED=no; RUN=complete; RUNINFO=held; SUM=''; B=''; OUT=''; ID=start
REC=yes; SAFE=no; NOTZ=no; IN=/dev/null; OUTD=raw; OUTX=.out; OFILE=''; MUST=no; MARK=''; WP=''
PART=0; POOL=main; BYTES=out; RIGHT=spec; LIMIT=-; n_cap_kib=0; n_quiet=0; n_seq=2; n_pauses=0
CH_DIR=none; GOOD_DIR=none; DIR_SEEN=''; NEVER_IDS=' '; SAFE_OK=no; EXTRA=(); HAVE=(); LEFT=()
FMT='%d %i %h %f %s %b %B %u %g %X %Y %Z %n'
# every start after the wall clock: the epilogue with one look at the space, run-manifest0 and the
# hash of its list, then the pack: the tree, the archive and the hash of the last list
AFTER='rd-fixed unit-states sock-listen rd-fixed clock i-space'
AFTER="$AFTER fs-hash fs-hash fs-hash i-tar fs-hash"
on_exit() {              # the run did not reach its end and no line says so yet
  [ "$DONE$DIED" != nono ] || say "FAILED: ended step=$ID"
}
fail() {                 # fail TEXT: the one FAILED: line; a refusal after the tree exists packs it
  DIED=yes
  if [ "$RUNINFO" = open ]; then
    say "FAILED: $1"
    AT_END=1; RIGHT=end
    close_run refused
  else
    for ID in "${HELD_REC[@]}"; do say "$ID"; done
    say "FAILED: $1"
  fi
  exit 1
}
dry_line() {             # dry_line ID ARG...: the argument vector a real run would start
  local id=$1 a line=''
  shift
  for a in "$@"; do
    printf -v a '%q' "$a"
    line="$line $a"
  done
  case "$REC" in no|work) return 0 ;; esac
  if [ -n "$OUT" ]; then
    printf '%s\n' "$id$TAB${line# }" >> "$OUT/dry-run.txt"
  else
    say "$id$TAB${line# }"
  fi
}
quiet() {                # quiet TEMPLATE: a start without a record; LN = the lines it printed
  local rec=$REC limit=$LIMIT in=$IN safe=$SAFE
  REC=work; LIMIT=-; IN=/dev/null; SAFE=no; LN=(); n_lines=0
  n_quiet=$(( n_quiet + 1 ))
  WF="${WP}q-$n_quiet"
  dispatch "$1"
  [ "$RAN" != yes ] || load_lines "$OUT/work/$WF"
  REC=$rec; LIMIT=$limit; IN=$in; SAFE=$safe
}
unseen() {               # unseen TEMPLATE: a start whose streams nobody reads
  REC=no; LIMIT=-
  dispatch "$1"
  REC=yes
}
# the output of a start before the folder exists, with its vector and its end
read_start() {
  local text
  text=$(dispatch "$TPL"
    printf '\n=argv\n'
    printf '%s\n' "${ARGV[@]}"
    printf '=facts %s %s %s %s\n' "$RC" "${WHY:-none}" "${CHILD:--}" "${CS:--}")
  cut_at "$NL" "$text"
}
boot() {                 # boot ID TEMPLATE SERVES: such a start; LN its lines; its records are held
  local l vector='' text='' at="$1$TAB" state=out status=failed began
  ID=$1; define "$2" "$3"; row "$2"
  LN=(); n_lines=0; n_seq=$(( n_seq + 1 )); REC=cap; LIMIT=-
  if [ "$DRY" = yes ]; then REC=yes; dispatch "$2"; REC=yes; return 0; fi
  up; began="$UPT$TAB$SECONDS"
  read_start
  REC=yes
  n_starts=$(( n_starts + 1 )); n_timers=$(( n_timers + 1 ))
  for l in "${C[@]}"; do
    case "$state:$l" in
      out:=argv) state=argv ;;
      out:*) LN[$n_lines]=$l; n_lines=$(( n_lines + 1 )); text="$text$l$NL" ;;
      argv:=facts*) cut_at ' ' "$l" ;;
      argv:*) vector="$vector$l$NL" ;;
    esac
  done
  up
  case " 0 $ROW_OKEXIT " in *" ${C[1]} "*) status=collected ;; esac
  [ "${C[2]}" != deadline ] || status=timeout
  at="$n_seq$TAB$1${TAB}0$TAB"
  HELD_REC[${#HELD_REC[@]}]="B$TAB$at$2$TAB$3$TAB$began$TAB${C[3]}$TAB${C[4]}$TAB-"
  l="$TAB-$TAB-$TAB-$TAB-$TAB$UPT$TAB$SECONDS$TAB-${TAB}bytes"
  HELD_REC[${#HELD_REC[@]}]="E$TAB$at$status$TAB${C[1]}$l"
  HELD_ID[${#HELD_ID[@]}]=$1; HELD_CMD[${#HELD_CMD[@]}]=$vector; HELD_OUT[${#HELD_OUT[@]}]=$text
  tally "$status"
}
hash_tool() {            # HASH: the first of the four tools the host has
  HASH=''
  if [ -n "$T_sha256sum" ]; then HASH=sha256
  elif [ -n "$T_openssl" ]; then HASH=openssl
  elif [ -n "$T_sha1sum" ]; then HASH=sha1
  elif [ -n "$T_md5sum" ]; then HASH=md5; fi
  case "$HASH" in openssl|sha256) SUMS=sha256 ;; *) SUMS=$HASH ;; esac
}
hash_rows() {            # hash_rows LINE...: HN names and HV values, in either form of the tools
  local l
  HN=(); HV=()
  for l in "$@"; do
    case "$l" in
      SHA*'('*')= '*) HV[${#HV[@]}]=${l##*= }; l=${l#*'('}; HN[${#HN[@]}]=${l%')= '*} ;;
      *'  '*) HV[${#HV[@]}]=${l%%  *}; HN[${#HN[@]}]=${l#*  } ;;
    esac
  done
}
hash_of() {              # hash_of PATH: H, or empty
  local n_i=0
  H=''
  while [ "$n_i" -lt "${#HN[@]}" ]; do
    if [ "${HN[$n_i]}" = "$1" ]; then H=${HV[$n_i]}; return 0; fi
    n_i=$(( n_i + 1 ))
  done
  return 1
}
octal() {                # octal HEXMODE: OCT, the permission bits as three or four octal digits
  local h=$1 c n_v=0
  while [ -n "$h" ]; do
    c=${h%"${h#?}"}
    h=${h#?}
    case "$c" in a) c=10 ;; b) c=11 ;; c) c=12 ;; d) c=13 ;; e) c=14 ;; f) c=15 ;; esac
    num "$c" || return 1
    n_v=$(( n_v * 16 + n_num ))
  done
  printf -v OCT '%03o' "$(( n_v % 4096 ))"
}
p_env() {                # names of every variable of every process; values of a short list only
  local p e k v names list n_p=0 n_e
  list=' LD_PRELOAD LD_LIBRARY_PATH LD_AUDIT GCONV_PATH PATH PYTHONPATH PERL5LIB BASH_ENV ENV'
  list="$list HISTFILE HISTSIZE HISTFILESIZE HISTCONTROL HISTIGNORE SSH_CONNECTION"
  list="$list SSH_CLIENT SSH_TTY"
  list="$list REMOTEHOST DISPLAY "
  under_mount names '/proc/[0-9]*'
  for p in "${FOUND[@]}"; do
    n_p=$(( n_p + 1 ))
    [ "$n_p" -le 4096 ] || break
    names=''; n_e=0; n_odd=0
    printf 'process %s\n' "${p#/proc/}" >> "$o"
    while IFS= read -r -d '' e; do
      k=${e%%=*}; v=${e#*=}
      case "$k" in ''|*[!A-Za-z0-9_]*) n_odd=$(( n_odd + 1 )); continue ;; esac
      n_e=$(( n_e + 1 ))
      [ "$n_e" -le 512 ] || break
      names="$names,$k"
      case "$list" in *" $k "*) esc "${v:0:256}"; printf 'value %s=%s\n' "$k" "$E" >> "$o" ;; esac
    done 2>/dev/null < "$p/environ"
    printf 'names %s\nnot-plain %s\n' "${names#,}" "$n_odd" >> "$o"
  done
}
dispatch() {             # dispatch TEMPLATE: the one table of what can be started
  case "$1" in
    fs-stat)
      case "$S_SET" in
        x-deleted-exe) run_step "$ID" 15 term-kill "$T_stat" -L \
          -c '%d %i %h %f %s %b %B %u %g %X %Y %Z %n' -- "${T[@]}" ;;
        *) run_step "$ID" 15 term-kill "$T_stat" \
          -c '%d %i %h %f %s %b %B %u %g %X %Y %Z %n' -- "${T[@]}" ;;
      esac ;;
    fs-list)
      run_step "$ID" 60 term-kill "$T_find" "${T[@]}" -xdev -mindepth 1 -maxdepth "$V_DEPTH" \
        -printf '%D %i %n %m %U %G %s %A@ %T@ %C@ %y %p\0%l\0' ;;
    fs-walk)
      case "$V_SEL" in
        since) REF="$OUT/ref/$ID"
          run_step "$ID" 300 term-kill "$T_find" "${T[@]}" -xdev \
          \( -newer "$REF" -o -cnewer "$REF" \) \
          -printf '%D %i %n %m %U %G %s %A@ %T@ %C@ %y %p\0%l\0' ;;
        suid) run_step "$ID" 300 term-kill "$T_find" "${T[@]}" -xdev \
          -type f \( -perm -4000 -o -perm -2000 \) \
          -printf '%D %i %n %m %U %G %s %A@ %T@ %C@ %y %p\0%l\0' ;;
      esac ;;
    fs-hash)
      case "$HASH" in                          # 300 s only for directories: n_max_dl lowers it
        sha256) run_step "$ID" 300 term-kill "$T_sha256sum" -- "${T[@]}" ;;
        openssl) run_step "$ID" 300 term-kill "$T_openssl" dgst -sha256 "${T[@]}" ;;
        sha1) run_step "$ID" 300 term-kill "$T_sha1sum" -- "${T[@]}" ;;
        md5) run_step "$ID" 300 term-kill "$T_md5sum" -- "${T[@]}" ;;
      esac ;;
    cfg-get) run_step "$ID" 15 term-kill "$T_grep" -a -i -n -H -E -e "$PAT" -- "${T[@]}" ;;
    rd-fixed) run_step "$ID" 15 term-kill "$T_head" -c "$n_cap_bytes" -v -- "${T[@]}" ;;
    rd-persist) run_step "$ID" 15 term-kill "$T_head" -c "$n_cap_bytes" -v -- "${T[@]}" ;;
    rd-trust) run_step "$ID" 15 term-kill "$T_head" -c "$n_cap_bytes" -v -- "${T[@]}" ;;
    rd-config) run_step "$ID" 15 term-kill "$T_head" -c "$n_cap_bytes" -v -- "${T[@]}" ;;
    rd-history) run_step "$ID" 15 term-kill "$T_head" -c "$n_cap_bytes" -v -- "${T[@]}" ;;
    rd-access) run_step "$ID" 15 term-kill "$T_head" -c "$n_cap_bytes" -v -- "${T[@]}" ;;
    cp-log)
      case "$SAFE" in
        yes) run_step "$ID" 300 term-kill "$T_dd" if=./"$SRC" of="$OFILE" bs=65536 "${SKIP[@]}" \
          count="$n_blocks" iflag=nofollow,nonblock"$ATIME" ;;
        no) run_step "$ID" 300 term-kill "$T_dd" if="$SRC" of="$OFILE" bs=65536 "${SKIP[@]}" \
          count="$n_blocks" "${FLAGS[@]}" ;;
      esac ;;
    z-log)
      case "$IN" in
        /dev/null) run_step "$ID" 300 term-kill "$T_gzip" -c -- "${T[@]}" ;;
        *) run_step "$ID" 300 term-kill "$T_gzip" -c ;;
      esac ;;
    log-edge)
      case "$V_EDGE" in
        first) run_step "$ID" 15 term-kill "$T_head" -n 1 -v -- "${T[@]}" ;;
        last) run_step "$ID" 15 term-kill "$T_tail" -n 1 -v -- "${T[@]}" ;;
      esac ;;
    ps-short) run_step "$ID" 60 term-kill "$T_ps" -e -o pid,ppid,uid,gid,stat,lstart,comm ;;
    ps-args) run_step "$ID" 60 term-kill "$T_ps" -e -w -w -o pid,ppid,uid,stat,lstart,args ;;
    ps-links)
      case "$V_VIEW" in
        links) run_step "$ID" 60 term-kill "$T_find" /proc /proc/. -mindepth 2 -maxdepth 3 \
          \( -type d \( ! -name ns -o -path '/proc/./*' \) -prune \) -o \
          \( ! -path '/proc/./*' \
            \( -name cwd -o -name root -o -name net -o -name mnt -o -name pid \) \
          -o -path '/proc/./*' -name exe \) -printf '%p\0%l\0' ;;
        sock) run_step "$ID" 60 term-kill "$T_find" /proc -mindepth 2 -maxdepth 3 \
          \( -type d ! -name fd -prune \) -o \
          \( -path '/proc/[0-9]*/fd/*' -lname 'socket:*' -printf '%p\0%l\0' \) ;;
        fds) run_step "$ID" 60 term-kill "$T_find" /proc -mindepth 2 -maxdepth 3 \
          \( -type d ! -name fd -prune \) \
          -o \( -path '/proc/[0-9]*/fd/*' -printf '%m %p\0%l\0' \) ;;
      esac ;;
    px-hash)
      case "$HASH" in
        sha256) run_step "$ID" 60 term-kill "$T_sha256sum" -- "${T[@]}" ;;
        openssl) run_step "$ID" 60 term-kill "$T_openssl" dgst -sha256 "${T[@]}" ;;
        sha1) run_step "$ID" 60 term-kill "$T_sha1sum" -- "${T[@]}" ;;
        md5) run_step "$ID" 60 term-kill "$T_md5sum" -- "${T[@]}" ;;
      esac ;;
    px-copy) run_step "$ID" 60 term-kill "$T_od" -A n -v -t x1 -N 16777216 -- "${T[@]}" ;;
    cp-inert) run_step "$ID" 60 term-kill "$T_od" -A n -v -t x1 -- "${T[@]}" ;;
    sock-listen)
      run_step "$ID" 15 term-kill "$T_grep" -H -E \
        -e '^ *[0-9]+: [0-9A-F]+:[0-9A-F]+ [0-9A-F]+:[0-9A-F]+ 0A ' -- "${T[@]}" ;;
    netstat)
      case "$V_VIEW" in
        listen) run_step "$ID" 60 term-kill "$T_netstat" -n -l -t -u -p ;;
        all) run_step "$ID" 60 term-kill "$T_netstat" -n -a -t -u -p ;;
      esac ;;
    ss)
      case "$V_VIEW" in
        listen) run_step "$ID" 60 term-kill "$T_ss" -n -l -t -u -p ;;
        all) run_step "$ID" 60 term-kill "$T_ss" -n -a -t -u -p ;;
      esac ;;
    who) run_step "$ID" 15 term-kill "$T_who" -a ;;
    dmesg) run_step "$ID" 15 term-kill "$T_dmesg" ;;
    ip)
      case "$V_OBJ" in
        addr) run_step "$ID" 15 term-kill "$T_ip" -o addr show ;;
        route) run_step "$ID" 15 term-kill "$T_ip" route show table all ;;
        route6) run_step "$ID" 15 term-kill "$T_ip" -6 route show table all ;;
        rule) run_step "$ID" 15 term-kill "$T_ip" rule show ;;
        neigh) run_step "$ID" 15 term-kill "$T_ip" neigh show ;;
        link) run_step "$ID" 15 term-kill "$T_ip" -o -d link show ;;
      esac ;;
    auditctl)
      case "$V_Q" in
        status) run_step "$ID" 15 term-kill "$T_auditctl" -s ;;
        rules) run_step "$ID" 15 term-kill "$T_auditctl" -l ;;
      esac ;;
    nft-list) run_step "$ID" 60 term-kill "$T_nft" -n list ruleset ;;
    ipt-ver) run_step "$ID" 15 term-kill "$T_iptables" -V ;;
    ipt-save)
      case "$V_FAM:$V_TABLE" in
        4:all) run_step "$ID" 60 term-kill "$T_iptables_save" -c ;;
        6:all) run_step "$ID" 60 term-kill "$T_ip6tables_save" -c ;;
        4:*) run_step "$ID" 60 term-kill "$T_iptables_save" -c -t "$V_TABLE" ;;
        6:*) run_step "$ID" 60 term-kill "$T_ip6tables_save" -c -t "$V_TABLE" ;;
      esac ;;
    ipset-save) run_step "$ID" 60 term-kill "$T_ipset" save ;;
    fwd-zones) run_step "$ID" 60 term-kill "$T_firewall_cmd" --list-all-zones ;;
    pkg-rpm)
      run_step "$ID" 60 term-only "$T_rpm" -qa \
        --qf '%{INSTALLTIME} %{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' ;;
    jr-meta)
      case "$V_Q" in
        boots) run_step "$ID" 15 term-kill "$T_journalctl" --no-pager --list-boots ;;
        usage) run_step "$ID" 15 term-kill "$T_journalctl" --no-pager --disk-usage ;;
        header) run_step "$ID" 15 term-kill "$T_journalctl" --no-pager --header ;;
      esac ;;
    jr-export)
      run_step "$ID" 300 term-kill "$T_journalctl" --no-pager -o export \
        --since "$V_SINCE" --until "$V_UNTIL" ;;
    unit-states)
      run_step "$ID" 60 term-kill "$T_systemctl" list-units --all --no-pager --no-legend ;;
    clock) run_step "$ID" 15 term-kill "$T_date" '+%s %Y-%m-%dT%H:%M:%S %z %Z' ;;
    i-space) run_step "$ID" 15 term-kill "$T_stat" -f -c '%a %S %d %c %b %T' -- "${T[@]}" ;;
    i-sleep) ;;                                      # started in nap only
    i-mkdir) run_step "$ID" 15 term-kill "$T_mkdir" -m 700 -- "${T[@]}" ;;
    i-mv)
      case "$MOVE" in
        left) run_step "$ID" 15 term-kill "$T_mv" -- "${T[0]}" "${T[1]}" "$OUT/left/" ;;
        withheld) run_step "$ID" 15 term-kill "$T_mv" -- "${T[@]}" "$OUT/withheld/" ;;
      esac ;;
    i-touch) run_step "$ID" 15 term-kill "$T_touch" -t "$STAMP" -- "$OUT/ref/$ID" ;;
    i-tar)
      case "$V_FORM" in
        gz) run_step "$ID" 300 term-kill "$T_tar" -czf "$ARCHIVE" -C "$OUT" -- "$TOP" ;;
        tar) run_step "$ID" 300 term-kill "$T_tar" -cf "$ARCHIVE" -C "$OUT" -- "$TOP" ;;
        log) run_step "$ID" 300 term-kill "$T_tar" -cf "$ARCHIVE" -- "${T[@]}" ;;
      esac ;;
    pw-age) run_step "$ID" 15 term-kill "$T_awk" -F: "$PAT" /etc/shadow ;;
    i-mkfifo) run_step "$ID" 15 term-kill "$T_mkfifo" -m 600 -- "$OUT/timer.fifo" ;;
    i-renice)
      case "$V_NICE" in
        lower) run_step "$ID" 15 term-kill "$T_renice" 10 -p "$SP" ;;
        back) run_step "$ID" 15 term-kill "$T_renice" "$n_nice0" -p "$SP" ;;
      esac ;;
    i-ionice) run_step "$ID" 15 term-kill "$T_ionice" -c 2 -n 7 -p "$SP" ;;
  esac
}
read_accounts() {        # A_NAME, A_UID, A_GID, A_HOME of the local accounts; ADMINS by name
  local l n_i=0 names=' '
  A_NAME=(); A_UID=(); A_GID=(); A_HOME=(); ADMINS=' '; ADMIN_GIDS=' '
  if under_mount file /etc/group && under_mount lines /etc/group; then
    for l in "${LN[@]}"; do
      case "$l" in root:*:*:*|wheel:*:*:*|sudo:*:*:*|admin:*:*:*) ;; *) continue ;; esac
      ADMINS="$ADMINS${l##*:} "
      l=${l#*:*:}
      ADMIN_GIDS="$ADMIN_GIDS${l%%:*} "
    done
    ADMINS=${ADMINS//,/ }
  fi
  under_mount file /etc/passwd && under_mount lines /etc/passwd || return 0
  for l in "${LN[@]}"; do
    cut_at : "$l"
    [ "${#C[@]}" -ge 6 ] && plain_path "${C[5]}" && ! of_kernel "${C[5]}" || continue
    [ "$n_i" -lt 2000 ] || break
    A_NAME[$n_i]=${C[0]}; A_UID[$n_i]=${C[2]}; A_GID[$n_i]=${C[3]}; A_HOME[$n_i]=${C[5]%/}
    n_i=$(( n_i + 1 ))
  done
}
homes() {                # homes SCOPE: HOMES, those with rights over the host first, each once
  local pass n_i admin seen="$NL"
  HOMES=()
  for pass in yes no; do
    [ "$pass:$1" != no:admin ] || break
    n_i=0
    while [ "$n_i" -lt "${#A_NAME[@]}" ]; do
      admin=no
      [ "${A_UID[$n_i]}" != 0 ] || admin=yes
      case "$ADMINS" in *" ${A_NAME[$n_i]} "*) admin=yes ;; esac
      case "$ADMIN_GIDS" in *" ${A_GID[$n_i]} "*) admin=yes ;; esac
      case "$1:$K_MODE:$HISTORY" in admin:probe:*" ${A_NAME[$n_i]} "*) admin=yes ;; esac
      case "$seen" in *"$NL${A_HOME[$n_i]}$NL"*) admin=seen ;; esac
      if [ "$admin" = "$pass" ]; then
        HOMES[${#HOMES[@]}]=${A_HOME[$n_i]}
        seen="$seen${A_HOME[$n_i]}$NL"
      fi
      n_i=$(( n_i + 1 ))
    done
  done
}
add() {                  # add PATTERN: its members that may be used to M, a row for each other one
  local p
  case "$1" in *[*]*) expand "$1" ;; *) HITS=("$1") ;; esac
  for p in "${HITS[@]}"; do
    case "$M_SEEN" in *"$NL$p$NL"*) continue ;; esac
    M_SEEN="$M_SEEN$p$NL"
    judge "$p"
    if [ -z "$J" ]; then M[${#M[@]}]=$p; else file_row 0 - "$J" "$p"; fi
  done
}
resolve() {              # resolve SET: its members in M
  local m members h keep
  set_row "$1" || return 1
  members=$SET_MEMBERS
  cut_at ' ' "$SET_ONLY"
  for m in "${C[@]}"; do
    [ "${m%%=*}" != "$TPL" ] || members=${m#*=}
  done
  cut_at ' ' "${members//,/ }"
  for m in "${C[@]}"; do
    # shellcheck disable=SC2088 # the letters of the table, not a home folder
    case "$m" in
      '~/'*)
        homes "$SET_SCOPE"
        for h in "${HOMES[@]}"; do add "$h/${m#??}"; done ;;
      '!'*)
        m=${m#??}; keep=("${M[@]}"); M=()
        for h in "${keep[@]}"; do
          case "$h" in *$m) ;; *) M[${#M[@]}]=$h ;; esac
        done ;;
      '<tracefs>'/*) [ -z "$TRACING" ] || add "$TRACING/${m#*/}" ;;
      *'<release>'*) add "${m%%<*}$RELEASE${m#*>}" ;;
      '=tools-found') tool_files ;;
      '=files-of-p-voldirs') volatile_files ;;
      '=oldest-uncompressed-file') edge_files old ;;
      '=current-file') edge_files new ;;
      '=open-for-writing') for h in "${OPEN_LOGS[@]}"; do add "$h"; done; siblings ;;
      '=parents-of-open-logs') for h in "${OPEN_DIRS[@]}"; do add "$h"; done ;;
      '/proc/<pid>/net/'*) for h in "${NET_PIDS[@]}"; do add "/proc/$h/net/${m##*/}"; done ;;
      # the image and the preservation steps have their own
      '/proc/<pid>/exe'|'='*) ;;
      *) add "$m" ;;
    esac
  done
}
members() {              # M: what the step at hand names by path, by set or by account
  local s
  M=(); M_SEEN="$NL"; HITS=()
  if [ -n "$S_PATH" ]; then add "$S_PATH"; return; fi
  if [ -n "$S_ACCOUNT" ]; then account_files; return; fi
  cut_at ' ' "$S_SET"
  for s in "${C[@]}"; do resolve "$s"; done
}
account_files() {        # the files of one account that rd-trust or rd-history reads
  local n_i=0 m
  set_row h-admin
  [ "$TPL" = rd-history ] || set_row t-homes-auth
  while [ "$n_i" -lt "${#A_NAME[@]}" ] && [ "${A_NAME[$n_i]}" != "$S_ACCOUNT" ]; do
    n_i=$(( n_i + 1 ))
  done
  [ "$n_i" -lt "${#A_NAME[@]}" ] || return 0
  cut_at ' ' "$SET_MEMBERS"
  for m in "${C[@]}"; do add "${A_HOME[$n_i]}/${m#??}"; done
}
# the interpreter, env, the loader and C library in use, and every tool found
tool_files() {
  local all
  all="/bin/bash$NL/usr/bin/env$NL$LIBS${TOOLS// /$NL}"
  cut_at "$NL" "$all"
  M=("${C[@]}" "${PRE_PATH[@]}")
}
each_entry() {           # each_entry STEP TAKER: the records of one listing, one call for each
  local r n_f
  [ -f "$B/raw/$1.out" ] || return 0
  while IFS= read -r -d '' r && IFS= read -r -d '' EN_LINK; do
    EN_ROW=''; n_f=0
    while [ "$n_f" -lt 11 ]; do EN_ROW="$EN_ROW${r%% *} "; r=${r#* }; n_f=$(( n_f + 1 )); done
    cut_at ' ' "$EN_ROW"
    EN_PATH=$r; EN_SIZE=${C[6]}; EN_MTIME=${C[8]%%.*}; EN_CTIME=${C[9]%%.*}; EN_TYPE=${C[10]}
    case "$2" in volatile) take_volatile ;; log) take_log ;; sibling) take_sibling ;; esac
  done < "$B/raw/$1.out"
}
# the 24 files with the newest change time, each at most 1 MiB, 6 MiB in all
take_volatile() {
  local n_i=0 n_t
  [ "$EN_TYPE" = f ] || return 0
  case "$EN_PATH" in *$CTL*) file_row 0 - 'refused (validation)' "$EN_PATH"; return ;; esac
  if ! num "$EN_SIZE" || [ "$n_num" -gt 1048576 ]; then
    file_row 0 - 'refused (size)' "$EN_PATH"
    return
  fi
  num "$EN_CTIME" || return 0
  n_t=$(( n_num ))
  while [ "$n_i" -lt "${#VO_TIME[@]}" ]; do
    num "${VO_TIME[$n_i]}"
    [ "$n_num" -ge "$n_t" ] || break
    n_i=$(( n_i + 1 ))
  done
  VO_TIME=("${VO_TIME[@]:0:$n_i}" "$n_t" "${VO_TIME[@]:$n_i}")
  VO_PATH=("${VO_PATH[@]:0:$n_i}" "$EN_PATH" "${VO_PATH[@]:$n_i}")
  VO_SIZE=("${VO_SIZE[@]:0:$n_i}" "$EN_SIZE" "${VO_SIZE[@]:$n_i}")
  [ "${#VO_TIME[@]}" -gt 24 ] || return 0
  file_row 0 - 'skipped (budget)' "${VO_PATH[24]}"
  VO_TIME=("${VO_TIME[@]:0:24}"); VO_PATH=("${VO_PATH[@]:0:24}"); VO_SIZE=("${VO_SIZE[@]:0:24}")
}
volatile_files() {
  local n_i=0 n_sum=0
  VO_TIME=(); VO_PATH=(); VO_SIZE=()
  each_entry p-voldirs volatile
  while [ "$n_i" -lt "${#VO_PATH[@]}" ]; do
    num "${VO_SIZE[$n_i]}"
    if [ "$(( n_sum + n_num ))" -le 6291456 ]; then
      n_sum=$(( n_sum + n_num ))
      add "${VO_PATH[$n_i]}"
    else
      file_row 0 - 'skipped (budget)' "${VO_PATH[$n_i]}"
    fi
    n_i=$(( n_i + 1 ))
  done
}
# from p-fds: files held open for writing only, outside the shipped log places
open_logs() {
  local r d link seen="$NL"
  OPEN_LOGS=(); OPEN_DIRS=()
  [ -f "$B/raw/p-fds.out" ] || return 0
  while IFS= read -r -d '' r && IFS= read -r -d '' link; do
    case "$r" in 300' '*) ;; *) continue ;; esac
    case "$link" in *$CTL*|*' (deleted)') continue ;; /*) ;; *) continue ;; esac
    ok_path "$link" && ! of_kernel "$link" || continue
    case "$link" in /var/log/*|/run/log/journal/*|"$OUT"/*) continue ;; esac
    case "$seen" in *"$NL$link$NL"*) continue ;; esac
    seen="$seen$link$NL"
    [ "${#OPEN_LOGS[@]}" -lt 64 ] || break
    OPEN_LOGS[${#OPEN_LOGS[@]}]=$link
    d=${link%/*}
    case "$seen" in *"$NL$d/$NL"*) continue ;; esac
    seen="$seen$d/$NL"
    [ "${#OPEN_DIRS[@]}" -ge 16 ] || OPEN_DIRS[${#OPEN_DIRS[@]}]=${d:-/}
  done < "$B/raw/p-fds.out"
}
siblings() { each_entry p-log-derived-list sibling; }
take_sibling() {         # a rotated file beside an open log
  local l
  [ "$EN_TYPE" = f ] || return 0
  for l in "${OPEN_LOGS[@]}"; do
    case "$EN_PATH" in *$CTL*) ;; "$l".*|"$l"-[0-9]*) add "$EN_PATH" ;; esac
  done
}
net_pids() {             # one process of each other network namespace, from the link view
  local r link own seen=' '
  NET_PIDS=()
  for own in p-links q-links; do
    [ -f "$B/raw/$own.out" ] || continue
    while IFS= read -r -d '' r && IFS= read -r -d '' link; do
      case "$r" in /proc/[0-9]*/ns/net) ;; *) continue ;; esac
      ! under_mount same "$r" /proc/self/ns/net || continue
      case "$seen" in *" $link "*) continue ;; esac
      seen="$seen$link "
      r=${r#/proc/}
      [ "${#NET_PIDS[@]}" -ge 64 ] || NET_PIDS[${#NET_PIDS[@]}]=${r%%/*}
    done < "$B/raw/$own.out"
  done
}
has_tool() {             # is a program of the row on the fixed path?
  local p v
  pick "$ROW_PROGRAM"
  [ "$PICK" != - ] || return 0
  cut_at , "$PICK"
  for p in "${C[@]}"; do
    v=T_${p//[!a-z0-9]/_}
    [ -z "${!v}" ] || return 0
  done
  return 1
}
gate_word() {            # gate_word WORD: does one gate of the row hold? NOT: the reason when not
  local w=$1 v
  NOT=module-not-loaded
  case "$w" in
    mod:*)
      case "$NL$MODULES" in *"$NL${w#*:} "*) return 0 ;; esac
      under_mount there "/sys/module/${w#*:}" ;;
    mounted:*) [ -n "$TRACING" ] ;;
    file-nonempty:*) word_of "${w#*:}" ;;
    proc:*) NOT=daemon-not-running; daemon_runs "${w#*:}" ;;
    file:*)
      NOT=gate; v=${w#*:}
      cut_at '|' "$v"
      for v in "${C[@]}"; do ! under_mount there "$v" || return 0; done
      return 1 ;;
    backend:*)
      NOT=gate; v=legacy
      [ -s "$B/raw/$VER_STEP.out" ] || return 1
      word_of_out "$VER_STEP"
      case "$TEXT" in *'(nf_tables)'*) v=nft ;; esac
      [ "$v" = "${w#*:}" ] ;;
    *) NOT=gate; return 1 ;;                         # no version was tested clean: ver: never holds
  esac
}
word_of_out() {          # the first line of an output of this run
  TEXT=''
  IFS= read -r TEXT < "$B/raw/$1.out"
}
row_gate() {
  local w
  pick "$ROW_GATE"
  cut_at , "$PICK"
  for w in "${C[@]}"; do
    [ "$w" = - ] || gate_word "$w" || return 1
  done
}
daemon_runs() {          # name, user id 0 and program file, for a process of this PID namespace
  local r pid f script
  for r in "${PROCS[@]}"; do
    cut_at "$TAB" "$r"
    pid=${C[0]}
    [ "${C[7]}" = "${1:0:15}" ] && [ "${C[3]}" = 0 ] && num "${C[6]}" || continue
    [ "$(( n_num / 2097152 % 2 ))" -eq 0 ] || continue          # a kernel thread is no daemon
    case "$ROW_DAEMON" in
      *' exe='*)
        [ "$pid" = 1 ] || continue
        cut_at , "${ROW_DAEMON##* exe=}"
        for f in "${C[@]}"; do
          ! under_mount there "$f" || ! under_mount same "/proc/$pid/exe" "$f" || return 0
        done ;;
      *' script='*)                                  # an interpreter: the script is its second word
        script=''
        while IFS= read -r -d '' f && IFS= read -r -d '' script; do break; done 2>/dev/null \
          < "/proc/$pid/cmdline"
        case ",${ROW_DAEMON##* script=}," in *",$script,"*) [ -z "$script" ] || return 0 ;; esac ;;
    esac
  done
  return 1
}
blocked() {              # a left-running child of this run: what waits on the same thing
  local p m
  if [ "$ROW_CLASS" = proc-mem ] && [ "$PROC_BLOCKED" = yes ]; then NOT=proc-blocked; return 0; fi
  [ -n "$BLOCKED" ] || return 1
  for p in "${M[@]}"; do
    ! of_kernel "$p" || continue
    mount_of "$p"
    case "$BLOCKED" in *"$NL$MT_POINT$NL"*) NOT=mount-blocked; return 0 ;; esac
  done
  return 1
}
left_behind() {          # a child that could not be stopped: its files leave the tree, others go on
  local f=$ID p
  [ "$PART" = 0 ] || f="$ID-$PART"
  LEFT[${#LEFT[@]}]="${CHILD:-?} $ID $f"
  if [ "$ROW_CLASS" = proc-mem ]; then PROC_BLOCKED=yes
  else
    for p in "${M[@]}"; do
      case "$p" in /proc/*|/sys/*|/run/*|/run) continue ;; esac
      mount_of "$p"
      BLOCKED="$BLOCKED$NL$MT_POINT$NL"
    done
  fi
  [ "$OUTD" = raw ] || return 0
  T=("$B/raw/$f.out" "$B/raw/$f.err"); MOVE=left
  unseen i-mv
}
ready() {                # tool, gate, blocks, budgets and, for a held step, the host's load
  NOT=interrupt
  [ "$STOP" = 0 ] || [ "$AT_END" = 1 ] || return 1
  NOT=no-tool
  has_tool || return 1
  row_gate || return 1
  ! blocked || return 1
  NOT=budget
  cost_of
  affords || return 1
  [ "$HELD" = yes ] || return 0
  NOT=load
  headroom "$ID" "$NOWAIT" || { [ "$STOP" = 0 ] || NOT=interrupt; return 1; }
  NOT=interrupt
  [ "$STOP" = 0 ] || return 1
  NOT=budget
  affords
}
# start_one PART [CAP]: the start of the step's own program, with its records
start_one() {
  local cap=$2 n_want=2048
  PART=$1; REC=yes
  pick "$ROW_CAP"
  set_limit "${cap:-$PICK}" || { record_skipped "$ID" budget; return 1; }
  [ "$LIMIT" = - ] || n_want=$(( n_cap_kib ))
  if ! space_for "$n_want"; then
    give_back "$BYTES" "$n_cap_kib"
    record_skipped "$ID" space
    return 1
  fi
  if num "$V_CAP"; then n_cap_bytes=$(( n_num * 1024 )); fi
  pick "$ROW_DEADLINE"
  if num "$PICK" && [ "$n_num" -lt "$n_max_dl" ]; then n_max_dl=$(( n_num )); fi
  dispatch "$TPL"
  case "$NOTE" in left-running*) left_behind ;; esac
}
# screen PATH: HOW its content may be read, plain or copy; else J says why not
screen() {
  J=''; HOW=''
  row_of "$1" || { J=absent; return 1; }
  P_ROW=$ROW; P_SIZE=${D[4]}
  case "${D[3]}" in
    8???) ;;
    a???) J='refused (link)'; return 1 ;;
    *) J='refused (validation)'; return 1 ;;
  esac
  case "$NEVER_IDS" in
    *" ${D[0]}:${D[1]} "*) [ "$TPL" = pw-age ] || { J='refused (identity)'; return 1; } ;;
  esac
  num "${D[5]}"; n_alloc=$(( n_num ))
  num "${D[6]}"; n_alloc=$(( n_alloc * n_num ))
  num "$P_SIZE" || return 1
  if [ "$n_num" -gt 1048576 ] && [ "$(( n_alloc * 8 ))" -lt "$n_num" ]; then
    J='refused (size)'; return 1
  fi
  chain_of "${1%/*}"
  HOW=plain
  [ "$CH" != root ] || return 0
  HOW=copy
  [ "$CH" != unknown ] && [ "$SAFE_OK" = yes ] || { J='refused (chain)'; return 1; }
}
safe_copy() {            # safe_copy PATH TARGET KIB: a part of its own, read by its last name only
  num "$P_SIZE"
  n_blocks=$(( (n_num + 65535) / 65536 ))
  [ "$n_num" -eq 0 ] || MUST=yes
  num "$3"
  [ "$n_blocks" -le "$(( (n_num + 63) / 64 ))" ] || n_blocks=$(( (n_num + 63) / 64 ))
  [ "$n_blocks" -gt 0 ] || n_blocks=1
  STATUS='skipped (budget)'
  if set_limit "$(( n_blocks * 64 + 1 ))"; then
    [ "$CH" != many ] || count_start
    SRC=${1##*/}; OFILE=$2; OUTD=none; SAFE=yes; REC=yes
    dispatch cp-log
    case "$NOTE" in left-running*) left_behind ;; esac
  fi
  SAFE=no; MUST=no; OUTD=raw; OFILE=''
  case "$STATUS" in collected|empty) return 0 ;; esac
  J=$STATUS
  return 1
}
tested() {               # does the content test apply to what the step at hand reads?
  case "$ROW_CONTENT" in
    no) return 1 ;;
    derived) [ "$S_SET" = l-derived ] || { [ -n "$S_PATH" ] && ! in_class "$S_PATH"; } ;;
  esac
}
known_rows() {           # are there rows of this run for all of these?
  local p
  for p in "$@"; do row_of "$p" || return 1; done
}
# the metadata start before a read or a listing; an earlier one of the run serves
first_look() {
  DIRS=(); DIR_SEEN=''
  add_dirs "${M[@]}"
  if [ "${#EXTRA[@]}" -eq 0 ] && [ "$1" != always ]; then
    ! known_rows "${M[@]}" "${DIRS[@]}" || return 0
  fi
  stat_rows before "${M[@]}" "${DIRS[@]}" "${EXTRA[@]}"
  [ "${#EXTRA[@]}" -eq 0 ] || never_ids
}
# what rides on the first metadata start: the never-copy files, pattern folders
never_list() {
  local keep=("${M[@]}") tpl=$TPL r m
  M=(); M_SEEN="$NL"; TPL=fs-stat; RUNINFO_WAS=$RUNINFO; RUNINFO=closed
  resolve s-never
  NEVER=("${M[@]}"); M=()
  for r in "${SROW[@]}"; do
    find_row "${r%%$US*}" "${SROW[@]}"
    cut_at ' ' "${C[3]}"
    for m in "${C[@]}"; do
      case "${m%/*}:$m" in *[*]*:*) ;; /*:*[*]*) add "${m%/*}" ;; esac
    done
  done
  EXTRA=("${NEVER[@]}" "${M[@]}")
  M=("${keep[@]}"); TPL=$tpl; RUNINFO=$RUNINFO_WAS
}
never_ids() {
  local p
  EXTRA=()
  for p in "${NEVER[@]}"; do
    ! row_of "$p" || NEVER_IDS="$NEVER_IDS${D[0]}:${D[1]} "
  done
}
kernel_step() {          # fixed files of the kernel and the runner's own tools: one start, no rows
  local p
  T=()
  for p in "${M[@]}"; do
    if ! of_kernel "$p" && [ "$S_SET" != x-tools ]; then
      if in_never "$p"; then file_row 0 - 'refused (identity)' "$p"; continue; fi
      if ! content_ok "$p"; then file_row 0 - 'refused (data-class)' "$p"; continue; fi
    fi
    T[${#T[@]}]=$p
    file_row 0 "${#T[@]}" - "$p"
  done
  if [ "${#T[@]}" -eq 0 ]; then record_plain "$ID" absent; return; fi
  start_one 0
}
in_never() {             # the same file as one of the never-copy list, however it was reached
  local n
  for n in "${NEVER[@]}"; do ! under_mount same "$1" "$n" || return 0; done
  return 1
}
# copy_of PATH: COPY, the working copy the tool reads; empty: it is the output
copy_of() {
  local n_i=0 n_want=1024 to
  if [ "$TPL" = fs-hash ]; then
    num "$P_SIZE"
    # OPEN(F): the limit of 1 MiB is written for the probe; it is used in every stage here
    [ "$n_num" -le 1048576 ] || { J='refused (chain)'; return; }
  fi
  if [ -n "$V_CAP" ] && num "$V_CAP"; then n_want=$(( n_num )); fi
  [ "$TPL" != cp-inert ] || n_want=16384
  while [ "$n_i" -lt "${#CP_FROM[@]}" ]; do          # a copy this run has made already
    num "${CP_KIB[$n_i]}"
    if [ "${CP_FROM[$n_i]}" = "$1" ] && [ "$n_num" -ge "$n_want" ]; then
      COPY=${CP_TO[$n_i]}; HOW=plain
      return
    fi
    n_i=$(( n_i + 1 ))
  done
  [ "$n_copy" -lt "$n_copies" ] || { J='skipped (budget)'; return; }
  n_copy=$(( n_copy + 1 ))
  PART=$n_copy
  to="$OUT/work/$ID-$n_copy"
  [ "$TPL" != rd-history ] || to="$B/files/$ID-$n_copy.bin"
  safe_copy "$1" "$to" "$n_want" || return
  if tested && ! content_ok "$to"; then
    empty_copy "$to"
    J='refused (data-class)'
    return
  fi
  if [ "$TPL" = rd-history ]; then COPY=''; return; fi
  COPY=$to
  CP_KIB[${#CP_FROM[@]}]=$(( n_want )); CP_TO[${#CP_FROM[@]}]=$to; CP_FROM[${#CP_FROM[@]}]=$1
}
pattern_of() {           # PAT = the quoted text of the row; for cfg-get that of its directive list
  local q="'" p=$ROW_PATTERN
  PAT=''
  if [ "$TPL" = cfg-get ]; then
    case "$p" in *"dset=$V_DSET: "*) ;; *) return 1 ;; esac
    p=${p#*"dset=$V_DSET: "}
  fi
  case "$p" in *"$q"*"$q"*) ;; *) return 1 ;; esac
  p=${p#*"$q"}
  PAT=${p%%"$q"*}
  [ "${#PAT}" -gt 20 ]   # an empty pattern matches every line: then nothing may start
}
content_step() {         # hash, settings or content of files: rows, copies, one start, rows again
  local p at n_pos=0 n_tool=0 n_i=0 list=() last=absent paths=() rows=() parts=()
  members
  if [ "$TPL$S_SET" = fs-hashx-tools ] || [ "$SET_KIND$TPL" = Krd-fixed ]; then
    kernel_step
    return
  fi
  case "$TPL" in cfg-get|pw-age)
    pattern_of || { record_plain "$ID" 'refused (validation)'; return; } ;;
  esac
  [ "$TPL" != pw-age ] || add /etc/shadow
  [ "$TPL$SET_DIRS" != fs-hashyes ] || files_of_dirs
  if [ "${#M[@]}" -eq 0 ]; then record_plain "$ID" absent; return; fi
  if [ "$DRY" = yes ]; then T=("${M[@]}"); start_one 0; return; fi
  first_look
  for p in "${M[@]}"; do
    COPY=$p
    if screen "$p"; then
      if [ "$HOW" = copy ]; then copy_of "$p"
      elif tested && ! content_ok "$p"; then J='refused (data-class)'
      elif [ "$TPL" = fs-hash ] && ! may_read "$P_SIZE"; then J='skipped (budget)'; fi
    fi
    if [ -n "$J" ]; then last=$J; file_row 0 - "$J" "$p" "$P_ROW"; continue; fi
    if [ -z "$COPY" ]; then file_row "$n_copy" 1 - "$p" "$P_ROW"; continue; fi
    at=tool
    [ "$HOW" = plain ] || at=$n_copy
    list[$n_pos]=$COPY; paths[$n_pos]=$p; rows[$n_pos]=$P_ROW; parts[$n_pos]=$at
    n_pos=$(( n_pos + 1 ))
  done
  if [ "$n_pos" -eq 0 ]; then
    [ "$n_copy" -gt 0 ] || record_plain "$ID" "$last"
    return
  fi
  [ "$n_copy" -eq 0 ] || n_tool=$(( n_copy + 1 ))
  if [ "$TPL" = cp-inert ]; then n_tool=$(( n_copy + 1 )); OUTD=files; OUTX=.hex; fi
  while [ "$n_i" -lt "$n_pos" ]; do
    at=${parts[$n_i]}
    [ "$at" != tool ] || at=$n_tool
    file_row "$at" "$(( n_i + 1 ))" - "${paths[$n_i]}" "${rows[$n_i]}"
    n_i=$(( n_i + 1 ))
  done
  T=("${list[@]}")
  start_one "$n_tool"
  OUTD=raw; OUTX=.out
  stat_rows after "${M[@]}"
}
files_of_dirs() {        # a folder in M becomes its regular files, one level deep
  local d p dirs=("${M[@]}")
  M=()
  for d in "${dirs[@]}"; do
    if under_mount link "$d"; then file_row 0 - 'refused (link)' "$d"; continue; fi
    if ! under_mount dir "$d"; then M[${#M[@]}]=$d; continue; fi
    expand "$d/*"
    if [ "${#HITS[@]}" -gt 4096 ]; then file_row 0 - 'refused (validation)' "$d"; continue; fi
    for p in "${HITS[@]}"; do
      under_mount link "$p" || ! under_mount file "$p" || M[${#M[@]}]=$p
    done
  done
}
# fs-list and fs-walk: names and metadata only, below folders that are no link
listing_step() {
  local p kernel=yes
  members
  T=()
  for p in "${M[@]}"; do
    if under_mount link "$p"; then file_row 0 - 'refused (link)' "$p"; continue; fi
    if ! under_mount dir "$p"; then file_row 0 - 'refused (validation)' "$p"; continue; fi
    of_kernel "$p" || kernel=no
    T[${#T[@]}]=$p
  done
  if [ "${#T[@]}" -eq 0 ]; then record_plain "$ID" absent; return; fi
  M=("${T[@]}")
  [ "$kernel$DRY" != nono ] || first_look always
  if [ "$V_SEL" = since ]; then
    STAMP=${V_SINCE//[-T:Z]/}
    STAMP="${STAMP:0:12}.${STAMP:12}"
    unseen i-touch
  fi
  T=("${M[@]}")
  start_one 0
}
raw_copy() {             # raw_copy PATH: one part of cp-log into logs/, by the way its chain allows
  local n_skip=0 n_full to
  n_copy=$(( n_copy + 1 ))
  PART=$n_copy
  to="$B/logs/$ID-$n_copy.bin"
  P_ROW=''
  if screen "$1" && tested && [ "$HOW" = plain ] && ! content_ok "$1"; then
    J='refused (data-class)'
  fi
  [ -n "$J" ] || may_read "$P_SIZE" || J='skipped (budget)'
  if [ -n "$J" ]; then file_row "$PART" - "$J" "$1" "$P_ROW"; record_plain "$ID" "$J"; return 1; fi
  file_row "$PART" 1 - "$1" "$P_ROW"
  SKIP=()
  num "$P_SIZE"; n_full=$(( (n_num + 65535) / 65536 ))
  if [ -n "$V_SKIP" ] && num "$V_SKIP"; then
    n_skip=$(( n_num ))
    SKIP=("skip=$n_skip")
    [ "$n_full" -gt "$n_skip" ] || { record_plain "$ID" empty; return 0; }
    [ "$(( n_full - n_skip ))" -le 4096 ] || n_full=$(( n_skip + 4096 ))
  fi
  n_blocks=$(( n_full - n_skip ))
  if [ "$HOW" = copy ]; then
    P_SIZE=$(( n_blocks * 65536 ))
    safe_copy "$1" "$to" "$(( n_blocks * 64 ))"
    if tested && ! content_ok "$to"; then empty_copy "$to"; fi
  else
    [ "$n_blocks" -gt 0 ] || n_blocks=1
    SRC=$1; OFILE=$to; OUTD=none
    start_one "$PART" "$(( n_blocks * 64 + 1 ))"
    OUTD=raw; OFILE=''
  fi
  SKIP=()
}
log_step() {             # cp-log and z-log as a spec names them: files, each a part, or one stream
  local p
  members
  if [ "${#M[@]}" -eq 0 ]; then record_plain "$ID" absent; return; fi
  if [ "$DRY" = yes ]; then T=("${M[@]}"); SRC=${M[0]}; n_blocks=1; start_one 1; return; fi
  first_look
  if [ "$TPL" = cp-log ]; then
    for p in "${M[@]}"; do
      if [ "$n_copy" -ge "$n_copies" ]; then file_row 0 - 'skipped (budget)' "$p"; continue; fi
      raw_copy "$p"
    done
  else
    LIST=("${M[@]}")
    zip_part
  fi
  stat_rows after "${M[@]}"
}
zip_part() {             # the files of LIST as one compressed stream, on a root-only chain
  local p n_sum=1088 most=$1
  T=()
  n_copy=$(( n_copy + 1 ))
  for p in "${LIST[@]}"; do
    if screen "$p"; then
      if [ "$HOW" != plain ]; then J='refused (chain)'
      elif tested && ! content_ok "$p"; then J='refused (data-class)'
      elif ! may_read "$P_SIZE"; then J='skipped (budget)'; fi
    fi
    if [ -n "$J" ]; then file_row "$n_copy" - "$J" "$p" "$P_ROW"; continue; fi
    T[${#T[@]}]=$p
    num "$P_SIZE"; n_sum=$(( n_sum + (n_num + 1023) / 1024 ))
    file_row "$n_copy" "${#T[@]}" - "$p" "$P_ROW"
  done
  PART=$n_copy
  if [ "${#T[@]}" -eq 0 ]; then record_plain "$ID" "${J:-absent}"; return; fi
  OUTD=logs; OUTX=.gz
  [ "${#T[@]}" -ne 1 ] || IN=${T[0]}
  # No more is set aside than the files can fill: the next part needs what is left.
  if num "$most" && [ "$n_sum" -lt "$n_num" ]; then most=$(( n_sum )); fi
  start_one "$PART" "$most"
  IN=/dev/null; OUTD=raw; OUTX=.out
}
images() {               # deleted programs: IM_ paths in the order they are read, one for each file
  local r link pid key seen=' ' n_i n_class n_start ids=() p
  [ "$IM_DONE" != yes ] || return 0
  IM_DONE=yes; IM_PATH=(); IM_RANK=(); IM_SIZE=()
  M=()
  while IFS= read -r -d '' r && IFS= read -r -d '' link; do
    case "$r:$link" in /proc/./*/exe:*' (deleted)') ;; *) continue ;; esac
    pid=${r#/proc/./}; pid=${pid%/exe}
    M[${#M[@]}]="/proc/$pid/exe"
    ids[${#ids[@]}]=$link
  done < "$B/raw/p-links.out"
  [ "${#M[@]}" -gt 0 ] || return 0
  r=$S_SET; S_SET=x-deleted-exe
  stat_rows before "${M[@]}"
  S_SET=$r
  n_i=0
  for p in "${M[@]}"; do
    link=${ids[$n_i]}
    n_i=$(( n_i + 1 ))
    row_of "$p" || { file_row 0 - failed "$p"; continue; }
    key="${D[0]}:${D[1]}"
    case "$seen" in *" $key "*) file_row 0 - 'skipped (budget)' "$p" "$ROW"; continue ;; esac
    seen="$seen$key "
    r=$ROW; key=${D[4]}
    case "$link" in
      /usr/lib/*|/usr/lib64/*|/usr/libexec/*|/usr/bin/*|/usr/sbin/*|/bin/*|/sbin/*|/lib/*|/lib64/*)
        n_class=1 ;;
      *) n_class=0 ;;
    esac
    pid=${p#/proc/}
    start_of "${pid%/exe}"
    num "$CS" || n_num=0
    n_start=$(( (n_class + 1) * n_wide - n_num ))      # elsewhere first, then the newest
    rank "$n_start" "$p" "$key"
    ROW=$r
  done
}
rank() {                 # rank ORDER PATH SIZE: keep IM_ sorted
  local n_i=0 n_here
  num "$1"; n_here=$(( n_num ))
  while [ "$n_i" -lt "${#IM_RANK[@]}" ]; do
    num "${IM_RANK[$n_i]}"
    [ "$n_num" -le "$n_here" ] || break
    n_i=$(( n_i + 1 ))
  done
  IM_RANK=("${IM_RANK[@]:0:$n_i}" "$1" "${IM_RANK[@]:$n_i}")
  IM_PATH=("${IM_PATH[@]:0:$n_i}" "$2" "${IM_PATH[@]:$n_i}")
  IM_SIZE=("${IM_SIZE[@]:0:$n_i}" "$3" "${IM_SIZE[@]:$n_i}")
}
image_step() {           # px-hash: all inside the bounds; px-copy: the first two of at most 16 MiB
  local n_i=0 n_sum=0 n_done=0
  if [ ! -f "$B/raw/p-links.out" ]; then record_skipped "$ID" gate; return; fi
  images
  T=(); PART=0
  while [ "$n_i" -lt "${#IM_PATH[@]}" ]; do
    num "${IM_SIZE[$n_i]}"
    if [ "$TPL" = px-copy ]; then
      if [ "$n_i" -lt 2 ] && [ "$n_num" -le 16777216 ]; then
        n_done=$(( n_done + 1 ))
        T=("${IM_PATH[$n_i]}"); OUTD=files; OUTX=.hex; BYTES=keep
        file_row "$n_done" 1 - "${IM_PATH[$n_i]}"
        start_one "$n_done"
        OUTD=raw; OUTX=.out; BYTES=out
      fi
    elif [ "$n_num" -gt 268435456 ]; then
      file_row 0 - 'refused (size)' "${IM_PATH[$n_i]}"
    elif [ "$(( n_sum + n_num ))" -gt 536870912 ] || ! may_read "$n_num"; then
      file_row 0 - 'skipped (budget)' "${IM_PATH[$n_i]}"
    else
      n_sum=$(( n_sum + n_num ))
      T[${#T[@]}]=${IM_PATH[$n_i]}
      file_row 0 "${#T[@]}" - "${IM_PATH[$n_i]}"
    fi
    n_i=$(( n_i + 1 ))
  done
  if [ "$TPL" = px-copy ]; then [ "$n_done" -gt 0 ] || record_plain "$ID" absent; return; fi
  if [ "${#T[@]}" -eq 0 ]; then record_plain "$ID" absent; return; fi
  start_one 0
}
do_step() {              # the step at hand, from its gates to its records
  row "$TPL"
  n_seq=$(( n_seq + 1 )); SEQ=$n_seq
  n_copy=0; PART=0; M=(); T=(); MARK=${FIRST_READING:+first-skipped $FIRST_READING}; J=''
  if ! ready; then
    PART=0
    case "$NOT" in
      load)
        if [ "$SECOND" = later ]; then             # one record: it is written at the second try
          n_seq=$(( n_seq - 1 )); LATER="$LATER$ID "; LATER_R[${#LATER_R[@]}]=$READING
          return 0
        fi
        MARK=''; n_load_skips=$(( n_load_skips + 1 ))
        record_plain "$ID" 'skipped (load)' "${FIRST_READING:+$FIRST_READING again }$READING" ;;
      *) MARK=''; record_plain "$ID" "skipped ($NOT)" "$WHY_NOTE" ;;
    esac
    return 0
  fi
  case "$TPL" in
    fs-list|fs-walk) listing_step ;;
    fs-hash|cfg-get|rd-*|log-edge|pw-age|cp-inert) content_step ;;
    cp-log|z-log) log_step ;;
    px-hash|px-copy) image_step ;;
    fs-stat)
      members
      if [ "${#M[@]}" -eq 0 ]; then record_plain "$ID" absent; return; fi
      DIRS=(); DIR_SEEN=''
      add_dirs "${M[@]}"
      T=("${M[@]}" "${DIRS[@]}")
      start_one 0
      if [ "$DRY" = no ] && [ "$RAN" = yes ] && load_lines "$B/raw/$ID.out"; then
        n_own=0
        read_rows before "${M[@]}" "${DIRS[@]}"
      fi ;;
    sock-listen)
      members
      if [ "${#M[@]}" -eq 0 ]; then record_plain "$ID" absent; return; fi
      T=("${M[@]}"); start_one 0 ;;
    p-env) start_builtin ;;
    clock) NOTZ=yes; start_one 0; NOTZ=no ;;
    jr-export)
      case "$V_SINCE" in *T*Z) V_SINCE=${V_SINCE/T/ }; V_SINCE=${V_SINCE%Z}
                               V_UNTIL=${V_UNTIL/T/ }; V_UNTIL=${V_UNTIL%Z} ;; esac
      OUTD=logs; OUTX=.export
      start_one 1
      OUTD=raw; OUTX=.out ;;
    *) start_one 0 ;;
  esac
  MARK=''
  [ "$TPL" != ipt-ver ] || VER_STEP=$ID
}
start_builtin() {        # p-env: no program, the same watcher
  pick "$ROW_CAP"
  set_limit "$PICK" || { record_skipped "$ID" budget; return; }
  n_starts=$(( n_starts - 1 ))                       # counted below, and it is no program start
  run_step "$ID" 60 term-kill
  case "$NOTE" in left-running*) left_behind ;; esac
}
# stem_of PATH: STEM, the log a rotated or compressed file belongs to; PACKED
stem_of() {
  local p=$1 t
  PACKED=no
  case "$p" in *.gz|*.xz|*.bz2|*.zst) PACKED=yes; p=${p%.*} ;; esac
  STEM=$p
  t=${p##*.}
  case "$t" in ''|*[!0-9]*) ;; *) STEM=${p%.*}; return ;; esac
  t=${p##*-}
  case "$t" in [12][0-9][0-9][0-9][01][0-9][0-3][0-9]*) STEM=${p%-*} ;; esac
}
take_log() {             # one regular file of the log listing; the journal's own files stand apart
  [ "$EN_TYPE" = f ] || return 0
  case "$EN_PATH" in
    *$CTL*|/run/log/journal/*) return ;;
    /var/log/journal/*) return ;;
  esac
  log_file "$EN_PATH" "$EN_SIZE" "$EN_MTIME"
}
log_file() {             # log_file PATH SIZE MTIME: into the L_ arrays, with its log's name
  num "$3" || return 0
  local n_i=0
  num "${#L_PATH[@]}"; n_i=$(( n_num ))
  stem_of "$1"
  L_PATH[$n_i]=$1; L_SIZE[$n_i]=$2; L_TIME[$n_i]=$3; L_STEM[$n_i]=$STEM; L_ZIP[$n_i]=$PACKED
  case "$G_SEEN" in
    *"$NL$STEM$NL"*) ;;
    *) G_SEEN="$G_SEEN$STEM$NL"; G_NAME[${#G_NAME[@]}]=$STEM ;;
  esac
}
clear_logs() {
  L_PATH=(); L_SIZE=(); L_TIME=(); L_STEM=(); L_ZIP=(); G_NAME=(); G_SEEN="$NL"
}
edge_files() {           # edge_files old|new: per log its oldest uncompressed, or its current file
  local g n_i best n_best
  clear_logs
  each_entry pre-log-list log
  for g in "${G_NAME[@]}"; do
    n_i=0; best=''; n_best=0
    while [ "$n_i" -lt "${#L_PATH[@]}" ]; do
      if [ "${L_STEM[$n_i]}" = "$g" ] && [ "${L_ZIP[$n_i]}" = no ]; then
        num "${L_TIME[$n_i]}"
        case "$1" in
          new) n_num=$(( 0 - n_num ))
               [ "${L_PATH[$n_i]}" != "$g" ] || n_num=-9999999999 ;;
        esac
        if [ -z "$best" ] || [ "$n_num" -lt "$n_best" ]; then
          best=${L_PATH[$n_i]}; n_best=$(( n_num ))
        fi
      fi
      n_i=$(( n_i + 1 ))
    done
    case "$best" in ''|*/wtmp*|*/btmp*|*/lastlog*|*/utmp*) ;; *) add "$best" ;; esac
  done
}
# facts_of_log STEM: is it full, and which rule takes it; n_first its oldest time
facts_of_log() {
  local n_i=0 n_t n_new=0 n_prev=0 n_rot=0 n_days n_window=0 n_last=0
  n_first=99999999999
  while [ "$n_i" -lt "${#L_PATH[@]}" ]; do
    if [ "${L_STEM[$n_i]}" = "$1" ]; then
      num "${L_TIME[$n_i]}"; n_t=$(( n_num ))
      [ "$n_t" -ge "$n_first" ] || n_first=$(( n_t ))
      [ "$n_t" -le "$n_last" ] || n_last=$(( n_t ))
      [ "$n_t" -lt "$n_since" ] || n_window=1
      if [ "${L_PATH[$n_i]}" != "$1" ]; then
        n_rot=$(( n_rot + 1 ))
        if [ "$n_t" -gt "$n_new" ]; then n_prev=$(( n_new )); n_new=$(( n_t ))
        elif [ "$n_t" -gt "$n_prev" ]; then n_prev=$(( n_t )); fi
      fi
    fi
    n_i=$(( n_i + 1 ))
  done
  [ "$n_rot" -gt 0 ] || return 1                     # not full: nothing of it is about to go
  n_days=$(( n_pres_days ))
  [ "$n_days" -ge "$n_gap_days" ] || n_days=$(( n_gap_days ))
  [ "$(( n_epoch0 - n_first ))" -ge "$(( n_days * 86400 ))" ] || return 0
  [ "$n_window" -eq 0 ] || return 0
  [ "$n_prev" -gt 0 ] && [ "$(( 2 * n_new - n_prev ))" -le "$(( n_epoch0 + n_gap_days * 86400 ))" ]
}
class_of_log() {         # n_class: the place of a log in the one queue
  case "$1" in
    /var/log/auth.log|/var/log/secure) n_class=1 ;;
    "$A_LOG") n_class=2 ;;
    *) n_class=4
       case "$K_ROLE:$1" in
         web-server:/var/log/httpd/*|web-server:/var/log/apache2/*) n_class=3 ;;
         web-server:/var/log/nginx/*) n_class=3 ;;
       esac ;;
  esac
}
log_queue() {            # Q: the selected logs, by class and then by the oldest file
  local g n_i n_key
  Q=(); Q_KEY=()
  for g in "${G_NAME[@]}"; do
    [ "$K_CENTRAL" = no ] && facts_of_log "$g" || continue
    class_of_log "$g"
    n_key=$(( n_class * n_wide + n_first ))
    n_i=0
    while [ "$n_i" -lt "${#Q[@]}" ]; do
      num "${Q_KEY[$n_i]}"
      [ "$n_num" -le "$n_key" ] || break
      n_i=$(( n_i + 1 ))
    done
    Q=("${Q[@]:0:$n_i}" "$g" "${Q[@]:$n_i}")
    Q_KEY=("${Q_KEY[@]:0:$n_i}" "$n_key" "${Q_KEY[@]:$n_i}")
  done
}
# choose STEM ZIPPED: LIST, the files of one part, under max-log-kib, by time
choose() {
  local pass n_i n_best n_t n_sum=0 best used="$NL" order=() n_at
  LIST=(); n_left=0; n_left_kib=0; CUT=no
  for pass in window older; do                       # the window oldest first, then newest first
    while :; do
      n_i=0; best=''; n_best=0
      while [ "$n_i" -lt "${#L_PATH[@]}" ]; do
        if [ "${L_STEM[$n_i]}:${L_ZIP[$n_i]}" = "$1:$2" ]; then
          num "${L_TIME[$n_i]}"; n_t=$(( n_num ))
          case "$pass:$(( n_t >= n_since ))" in window:1|older:0) ;; *) n_t=-1 ;; esac
          [ "$pass" = window ] || n_t=$(( 0 - n_t ))
          [ "${L_PATH[$n_i]}" != "$1" ] || n_t=99999999999           # the file still written: last
          case "$pass$n_t" in window-1|older1) ;; *)
            case "$used" in *"$NL${L_PATH[$n_i]}$NL"*) ;; *)
              if [ -z "$best" ] || [ "$n_t" -lt "$n_best" ]; then
                best=${L_PATH[$n_i]}; n_best=$(( n_t )); n_at=$(( n_i ))
              fi ;;
            esac ;;
          esac
        fi
        n_i=$(( n_i + 1 ))
      done
      [ -n "$best" ] || break
      used="$used$best$NL"
      num "${L_SIZE[$n_at]}"
      if [ "$CUT" = no ] && [ "$(( n_sum + n_num ))" -le "$(( n_log_kib * 1024 ))" ]; then
        n_sum=$(( n_sum + n_num ))
        case "$pass" in
          window) order=("${order[@]}" "$best") ;;
          *) order=("$best" "${order[@]}") ;;
        esac
      else
        CUT=yes; n_left=$(( n_left + 1 )); n_left_kib=$(( n_left_kib + (n_num + 1023) / 1024 ))
      fi
    done
  done
  LIST=("${order[@]}")
}
part_ok() {              # part_ok STEM: budgets, then the gate, before one part of the queue
  local n_from
  NOT=budget
  n_cost=1
  affords || return 1
  headroom "$ID" || { NOT=load; n_load_skips=$(( n_load_skips + 1 )); return 1; }
  [ "$STOP" = 0 ] || { NOT=interrupt; return 1; }
  affords
}
left_out() {             # left_out STEM CAUSE: printed at the end, one line for each log
  esc "$1"
  LOST[${#LOST[@]}]="LOG LEFT OUT: log=${E:0:256} files=$n_left kib=$n_left_kib cause=$2"
}
# keep_part STEM ZIPPED: one part, or a file at a time below a shared folder
keep_part() {
  local p n_from
  choose "$1" "$2"
  [ "$(( ${#LIST[@]} + n_left ))" -gt 0 ] || return 0
  MARK=''
  if [ "$n_left" -gt 0 ]; then
    left_out "$1" over-max-log-kib
    MARK="over-max-log-kib left=$n_left"
  fi
  if [ "${#LIST[@]}" -eq 0 ]; then
    n_copy=$(( n_copy + 1 )); PART=$n_copy; MARK=''
    record_plain "$ID" 'skipped (budget)' over-max-log-kib
    return
  fi
  if ! part_ok "$1"; then
    n_copy=$(( n_copy + 1 )); PART=$n_copy; MARK=''
    case "$NOT" in load) ;; *) READING='' ;; esac
    record_plain "$ID" "skipped ($NOT)" "$READING"
    num "${#LIST[@]}"; n_left=$(( n_num ))
    case "$NOT" in budget|load) left_out "$1" "$NOT" ;; esac
    return
  fi
  up; n_from=$(( n_up ))
  chain_of "${1%/*}"
  if [ "$CH" != root ]; then
    TPL=cp-log; row cp-log
    for p in "${LIST[@]}"; do
      if ! part_ok "$1"; then file_row 0 - "skipped ($NOT)" "$p"; continue; fi
      raw_copy "$p"
    done
  elif [ "$2" = no ]; then
    TPL=z-log; row z-log
    zip_part 512000
  else
    tar_part
  fi
  if [ "$CH" = root ] && [ "$STATUS" = 'skipped (budget)' ]; then
    num "${#LIST[@]}"; n_left=$(( n_num ))
    left_out "$1" budget
  fi
  MARK=''
  up; n_pres_used=$(( n_pres_used + n_up - n_from ))
}
tar_part() {             # files that are compressed already are taken as they are
  local p n_sum=1088
  n_copy=$(( n_copy + 1 )); PART=$n_copy
  T=()
  for p in "${LIST[@]}"; do
    if screen "$p" && tested && ! content_ok "$p"; then J='refused (data-class)'; fi
    [ -n "$J" ] || may_read "$P_SIZE" || J='skipped (budget)'
    if [ -n "$J" ]; then file_row "$PART" - "$J" "$p" "$P_ROW"; continue; fi
    T[${#T[@]}]=$p
    num "$P_SIZE"; n_sum=$(( n_sum + (n_num + 1023) / 1024 + 2 ))
    file_row "$PART" "${#T[@]}" - "$p" "$P_ROW"
  done
  TPL=i-tar; row i-tar
  if [ "${#T[@]}" -eq 0 ]; then record_plain "$ID" "${J:-absent}"; return; fi
  V_FORM=log; ARCHIVE="$B/logs/$ID-$PART.tar"; OFILE=$ARCHIVE; OUTD=none
  [ "$n_sum" -lt 512000 ] || n_sum=512000
  start_one "$PART" "$n_sum"
  OUTD=raw; OFILE=''
}
keep_logs() {            # keep-logs and keep-derived: the queue over the files of the L_ arrays
  local g n_i list=()
  if [ "$STOP" = 1 ]; then record_plain "$ID" 'skipped (interrupt)'; return; fi
  log_queue
  if [ "${#Q[@]}" -eq 0 ]; then record_plain "$ID" absent; return; fi
  M=()
  for g in "${Q[@]}"; do
    n_i=0
    while [ "$n_i" -lt "${#L_PATH[@]}" ]; do
      [ "${L_STEM[$n_i]}" != "$g" ] || add "${L_PATH[$n_i]}"
      n_i=$(( n_i + 1 ))
    done
  done
  list=("${M[@]}")
  first_look always
  for g in "${Q[@]}"; do
    keep_part "$g" no
    keep_part "$g" yes
  done
  stat_rows after "${list[@]}"
}
oldest_journal() {       # the oldest archived journal file, by the shell's own time test
  local d f best=''
  for d in /var/log/journal /run/log/journal; do
    expand "$d/*/*@*.journal"
    for f in "${HITS[@]}"; do
      if [ -z "$best" ] || under_mount older "$f" "$best"; then best=$f; fi
    done
  done
  OLDEST=$best
}
keep_old() {             # item 6: one file, at most 60 s and 256 MiB; a larger one joins the queue
  local n_from
  POOL=keep; BYTES=keep; RIGHT=spec; M_SEEN="$NL"; M=(); n_copy=0
  n_seq=$(( n_seq + 1 )); SEQ=$n_seq
  row "$TPL"
  if [ "$STOP" = 1 ]; then record_plain "$ID" 'skipped (interrupt)'; keep_end; return; fi
  [ -z "$OLDEST" ] || add "$OLDEST"
  if [ "${#M[@]}" -eq 0 ]; then record_plain "$ID" absent; keep_end; return; fi
  if ! has_tool; then record_plain "$ID" 'skipped (no-tool)'; keep_end; return; fi
  n_cost=4
  if ! affords; then record_plain "$ID" 'skipped (budget)'; keep_end; return; fi
  up; n_from=$(( n_up ))
  first_look always
  [ "$n_max_dl" -le 60 ] || n_max_dl=60
  if screen "$OLDEST" && num "$P_SIZE" && [ "$n_num" -gt 268435456 ]; then
    file_row 1 - 'skipped (budget)' "$OLDEST" "$P_ROW"
    PART=1; record_plain "$ID" 'skipped (budget)'
  elif [ "$TPL" = z-log ] && [ "$HOW" = plain ]; then
    LIST=("$OLDEST"); zip_part 262144
  else
    raw_copy "$OLDEST"
  fi
  stat_rows after "$OLDEST"
  up; n_pres_used=$(( n_pres_used + n_up - n_from ))
  keep_end
}
keep_end() { POOL=main; BYTES=out; RIGHT=spec; }
oldest_audit() {         # the single oldest rotated file, and only when the daemon rotates
  local n_i=0 f max=''
  OLDEST=''
  shopt -s nocasematch
  while [ "$n_i" -lt "${#A_SET[@]}" ]; do
    case "${A_SET[$n_i]}:${A_WORD[$n_i]}" in max_log_file:rotate) max=rotate ;; esac
    n_i=$(( n_i + 1 ))
  done
  shopt -u nocasematch
  [ "$max" = rotate ] && [ -n "$A_PLACE" ] || return 0
  expand "$A_LOG.*"
  for f in "${HITS[@]}"; do
    case "${f#"$A_LOG".}" in *[!0-9]*) continue ;; esac
    if [ -z "$OLDEST" ] || under_mount older "$f" "$OLDEST"; then OLDEST=$f; fi
  done
}
journal_measure() {      # n_jr_kib, the whole journal; n_share_kib, what the slice covers of it
  local l w n_f=0 n_t=0
  n_jr_kib=0
  [ -s "$B/raw/keep-ju.out" ] || return 1
  word_of_out keep-ju
  w=${TEXT#* take up }; w=${w%% *}
  case "$w" in
    *K) n_f=1 ;;
    *M) n_f=1024 ;;
    *G) n_f=1048576 ;;
    *T) n_f=1073741824 ;;
    *) return 1 ;;
  esac
  l=${w%?}
  num "${l%%.*}" || return 1
  n_jr_kib=$(( (n_num + 1) * n_f ))
  n_share_kib=$(( n_jr_kib )); n_f=0
  [ -s "$B/raw/p-jr-header.out" ] || return 0
  while IFS= read -r l; do
    case "$l" in
      'Head realtime timestamp:'*'('*')'*) l=${l##*'('}; num "${l%%')'*}" || return 0
        [ "$n_f" -gt 0 ] && [ "$n_num" -ge "$n_f" ] || n_f=$(( n_num )) ;;
      'Tail realtime timestamp:'*'('*')'*) l=${l##*'('}; num "${l%%')'*}" || return 0
        [ "$n_num" -le "$n_t" ] || n_t=$(( n_num )) ;;
    esac
  done < "$B/raw/p-jr-header.out"
  n_f=$(( n_f / n_usec )); n_t=$(( n_t / n_usec ))
  [ "$n_f" -gt 0 ] && [ "$n_t" -gt "$n_f" ] && [ "$n_epoch0" -gt "$n_since" ] || return 0
  n_f=$(( (n_jr_kib * (n_epoch0 - n_since) + n_t - n_f - 1) / (n_t - n_f) ))
  [ "$n_f" -ge "$n_jr_kib" ] || n_share_kib=$(( n_f ))
}
keep_journal() {         # keep-j: one slice by time, a member of the queue
  local n_from
  [ "$JR_DONE" != yes ] || return 0
  JR_DONE=yes
  ID=keep-j; define jr-export B-66; row jr-export
  n_seq=$(( n_seq + 1 )); SEQ=$n_seq; PART=1; MARK=''
  if [ "$STOP" = 1 ]; then record_plain "$ID" 'skipped (interrupt)'; return; fi
  if ! has_tool; then record_plain "$ID" 'skipped (no-tool)'; return; fi
  if [ "$K_CENTRAL" = yes ] || ! journal_measure; then record_plain "$ID" absent; return; fi
  n_left=1; n_left_kib=$(( n_share_kib ))
  if [ "$n_share_kib" -gt "$n_log_kib" ]; then
    left_out journal over-max-log-kib
    record_plain "$ID" 'skipped (budget)' over-max-log-kib
    return
  fi
  if ! part_ok; then
    record_plain "$ID" "skipped ($NOT)"
    [ "$NOT" = interrupt ] || left_out journal "$NOT"
    return
  fi
  if ! space_for "$n_jr_kib"; then record_plain "$ID" 'skipped (space)'; return; fi
  up; n_from=$(( n_up ))
  V_SINCE="${K_SINCE%T*} 00:00:00"
  utc_of "$n_epoch0"
  V_UNTIL=${UTC/T/ }; V_UNTIL=${V_UNTIL%Z}
  OUTD=logs; OUTX=.export
  start_one 1 512000
  OUTD=raw; OUTX=.out
  stat_rows after        # its size is known only now; what was set aside is free for the logs
  up; n_pres_used=$(( n_pres_used + n_up - n_from ))
}
preserve() {             # item 11: the one queue, the only part of a probe the gate can hold
  local p has_auth=no
  POOL=keep; BYTES=keep; RIGHT=spec
  epoch_of "$K_SINCE"; n_since=$(( n_epoch ))
  lower
  POOL=keep
  ID=keep-ju; define jr-meta B-66 q=usage; row jr-meta
  n_seq=$(( n_seq + 1 )); SEQ=$n_seq; PART=0; MARK=''
  if [ "$STOP" = 1 ]; then record_plain "$ID" 'skipped (interrupt)'
  elif ! has_tool; then record_plain "$ID" 'skipped (no-tool)'
  elif ! part_ok; then record_plain "$ID" "skipped ($NOT)"
  else BYTES=out; start_one 0; BYTES=keep; fi
  clear_logs
  each_entry pre-log-list log
  case "$G_SEEN" in *"$NL/var/log/auth.log$NL"*|*"$NL/var/log/secure$NL"*) has_auth=yes ;; esac
  [ "$has_auth" = yes ] || keep_journal              # without one, the journal is the first class
  ID=keep-logs; define z-log B-65 set=l-keep; row z-log
  n_seq=$(( n_seq + 1 )); SEQ=$n_seq; PART=0; n_copy=0; M_SEEN="$NL"
  keep_logs
  keep_journal
  ID=keep-derived; define z-log B-65 set=l-derived; row z-log
  n_seq=$(( n_seq + 1 )); SEQ=$n_seq; PART=0; n_copy=0
  clear_logs
  if [ "$STOP" = 0 ]; then
    members
    for p in "${M[@]}"; do
      ! row_of "$p" || log_file "$p" "${D[4]}" "${D[10]}"
    done
    M_SEEN="$NL"
  fi
  TPL=z-log
  keep_logs
  keep_end
}
fixed() {                # fixed ID: one of the runner's own steps; the same in every stage
  ID=$1
  case "$1" in
    pre-clock|epi-clock) define clock B-02 ;;
    pre-audit-status) define auditctl B-05 q=status ;;
    pre-audit-rules) define auditctl B-05 q=rules ;;
    pre-sock-listen|epi-sock-listen) define sock-listen B-06 set=k-tcp ;;
    pre-sock-udp|epi-sock-udp) define rd-fixed B-06 set=k-udp cap=1024 ;;
    pre-who) define who B-10 ;;
    pre-ps) define ps-short B-12 ;;
    pre-socks) define ps-links B-07 view=sock ;;
    pre-mods|epi-mods) define rd-fixed B-19 set=k-mods cap=1024 ;;
    pre-mac) define rd-fixed B-55 set=k-mac cap=1024 ;;
    pre-units|epi-units) define unit-states B-47 ;;
    pre-accounts) define rd-fixed B-38 set=i-accounts cap=4096 ;;
    pre-persist-stat) define fs-stat B-46 set=p-all ;;
    pre-persist-hash) define fs-hash B-46 set=p-all ;;
    pre-priv-hash) define fs-hash B-40 set=c-authz set=c-fw set=c-mounts ;;
    pre-keys-stat) define fs-stat B-41 set=t-homes-auth ;;
    pre-keys-hash) define fs-hash B-41 set=t-homes-auth ;;
    pre-log-list) define fs-list B-63 set=log-dirs depth=2 ;;
    pre-log-first) define log-edge B-64 set=l-first edge=first ;;
    pre-log-last) define log-edge B-64 set=l-last edge=last ;;
    pre-backup) define fs-list B-58 set=k-backup depth=1 ;;
    pre-netstat-l) define netstat B-07 view=listen ;;
  esac
}
PRELUDE='pre-clock pre-audit-status pre-audit-rules pre-sock-listen pre-sock-udp pre-who pre-ps
 pre-socks pre-mods pre-mac pre-units pre-accounts pre-persist-stat pre-persist-hash pre-priv-hash
 pre-keys-stat pre-keys-hash pre-log-list pre-log-first pre-log-last pre-backup pre-netstat-l'
PRELUDE=${PRELUDE//$NL/}
# starts still needed by the prelude, the cross-checks and the end of the run
reserve() {
  local id n_i=0
  n_reserved=8; n_res_steps=0
  cut_at ' ' "$PRELUDE"
  for id in "${C[@]}"; do fixed "$id"; hold_for; done
  while [ "$n_i" -lt "${#SP_ID[@]}" ]; do
    case "$K_MODE:${SP_ID[$n_i]}" in probe:x-*) spec_line "$n_i"; hold_for ;; esac
    n_i=$(( n_i + 1 ))
  done
}
hold_for() {             # the step at hand is reserved
  cost_of
  RES_ID[${#RES_ID[@]}]=$ID; RES_N[${#RES_N[@]}]=$n_cost
  n_reserved=$(( n_reserved + n_cost )); n_res_steps=$(( n_res_steps + 1 ))
}
release() {              # release ID: this reserved step runs now
  local n_i=0
  while [ "$n_i" -lt "${#RES_ID[@]}" ]; do
    if [ "${RES_ID[$n_i]}" = "$1" ]; then
      num "${RES_N[$n_i]}"
      n_reserved=$(( n_reserved - n_num )); n_res_steps=$(( n_res_steps - 1 )); RES_ID[$n_i]=''
    fi
    n_i=$(( n_i + 1 ))
  done
}
own_step() {             # own_step ID...: steps of the prelude or the epilogue, each once
  local id
  for id in "$@"; do
    case " $OWN_DONE " in *" $id "*) continue ;; esac
    OWN_DONE="$OWN_DONE $id"
    fixed "$id"
    RIGHT=reserved; HELD=no; WHY_NOTE=''
    case "$id" in epi-*) RIGHT=end ;; esac
    release "$id"
    do_step
    case "$id" in
      pre-clock) clock_line first; gate_clock ;;
      pre-audit-rules) ask_kernel; capabilities ;;
      epi-clock) clock_line last ;;
    esac
  done
  RIGHT=spec
}
spec_line() {            # spec_line INDEX: the values of that step of the spec
  local fields=()
  num "$1"
  ID=${SP_ID[$n_num]}
  cut_at "$TAB" "${SP_FIELDS[$n_num]}"
  fields=("${C[@]}")
  define "${fields[1]#*=}" "${fields[2]#*=}" "${fields[@]:4}"
}
# spec_run INDEX [HELD]: one step of the spec, with what the probe adds to it
spec_run() {
  spec_line "$1"
  RIGHT=spec; HELD=${2:-no}; WHY_NOTE=''
  case "$K_MODE:$ID" in probe:x-*) RIGHT=reserved; release "$ID" ;; esac
  if [ "$ID" = p-netstat-a ] && [ -n "$SOCK_CUT" ] && [ "$STOP" = 0 ]; then
    n_seq=$(( n_seq + 1 )); SEQ=$n_seq; PART=0
    record_plain "$ID" 'skipped (budget)' socket-table-large
    return
  fi
  if [ "$HELD" = yes ] && [ "$STOP" = 0 ]; then lower; fi
  do_step
  case "$ID" in
    p-fds) open_logs ;;
    p-links) net_pids ;;
    p-delexe)
      if granted C8 && granted C10:p-delcopy; then
        ID=p-delcopy; define px-copy B-15 set=x-deleted-exe; do_step
      fi ;;
  esac
}
run_probe() {            # the order of the probe: the runner's own steps stand before these
  local n_i=0
  while [ "$n_i" -lt "${#SP_ID[@]}" ]; do
    case "${SP_ID[$n_i]}" in
      p-sock-all)
        oldest_audit; ID=keep-audit-old; define z-log B-65 set=l-audit; keep_old
        oldest_journal; ID=keep-jr-old; define cp-log B-66; keep_old
        list_raw
        own_step pre-sock-listen pre-sock-udp ;;
      p-sessions) own_step pre-who ;;
      p-links) own_step pre-ps ;;
      p-fds) own_step pre-socks ;;
      p-ps-args) list_raw ;;
      p-netstat-a) own_step pre-netstat-l ;;
      p-moddir) own_step pre-mods ;;
      p-nss) own_step pre-accounts ;;
      p-persist) own_step pre-persist-stat pre-persist-hash pre-priv-hash
        own_step pre-keys-stat pre-keys-hash ;;
      p-log-jrn) own_step pre-mac pre-backup pre-units pre-log-list ;;
      p-jr-boots) own_step pre-log-first pre-log-last ;;
    esac
    spec_run "$n_i"
    n_i=$(( n_i + 1 ))
  done
  cut_at ' ' "$PRELUDE"
  own_step "${C[@]}"
  preserve
  set_back
}
# a metadata start on the run's own outputs alone, so the write count stays true
list_raw() {
  [ "$STOP" = 1 ] || stat_rows before
}
run_later() {            # every later stage: the spec, each step held, then a second try
  local n_i=0 n_r=0 later
  SECOND=no
  case "$K_MODE" in full|gap) SECOND=later ;; esac
  while [ "$n_i" -lt "${#SP_ID[@]}" ]; do
    spec_run "$n_i" yes
    n_i=$(( n_i + 1 ))
  done
  later=$LATER; SECOND=no; NOWAIT=no-wait; n_i=0
  while [ "$n_i" -lt "${#SP_ID[@]}" ]; do
    case "$later" in *" ${SP_ID[$n_i]} "*)
      FIRST_READING=${LATER_R[$n_r]}
      n_r=$(( n_r + 1 ))
      spec_run "$n_i" yes ;;
    esac
    n_i=$(( n_i + 1 ))
  done
  FIRST_READING=''
  set_back
}
clock_line() {           # clock_line first|last: HOSTCLOCK from the one output of that step
  [ -s "$B/raw/$ID.out" ] || return 1
  word_of_out "$ID"
  cut_at ' ' "$TEXT"
  num "${C[0]}" || return 1
  utc_of "$n_num"
  [ "$1" != first ] || n_epoch0=$(( n_num ))
  esc "${C[3]}"
  up
  say "HOSTCLOCK utc=$UTC local=${C[1]} zone=${E:0:64} offset=${C[2]} uptime=$UPT"
  [ "$1" = first ] || return 0
  HOST_UTC=$UTC
  longest
  say "END BY: $UTC + $n_longest s"
}
longest() {              # n_longest: the most seconds a run can take; cards.py makes the same sum
  local tail="$AFTER" t list
  [ "${#EARLIER[@]}" -eq 0 ] || tail="$tail fs-stat"
  [ "$WITHHOLD" = ' ' ] || tail="$tail fs-stat i-mkdir i-mv fs-hash"
  n_longest=$(( n_wall + n_grace_long ))             # the last step before the wall clock ends
  cut_at ' ' "$tail"
  list=("${C[@]}")
  for t in "${list[@]}"; do
    define "$t" -
    row "$t"
    pick "$ROW_DEADLINE"
    num "$PICK" || n_num=300
    n_longest=$(( n_longest + n_num + n_grace ))
  done
}
gate_clock() {           # the host's clock, less its known error, against the bracket of the ticket
  local n_low n_t where=inside
  [ -n "$HOST_UTC" ] || return 0
  epoch_of "$K_BUILT"; n_low=$(( n_epoch ))
  epoch_of "$K_NOT_AFTER"
  num "${K_OFFSET#?}"
  n_t=$(( n_epoch0 - n_num ))
  case "$K_OFFSET" in -*) n_t=$(( n_epoch0 + n_num )) ;; esac
  if [ "$n_t" -lt "$n_low" ] || [ "$n_t" -gt "$n_epoch" ]; then where=outside; fi
  say "GATE clock bracket=$where host=$HOST_UTC uptime=$n_up"
  if [ "$where" = outside ] && [ "$K_STAGE" != s0 ]; then
    fail "ticket bracket=outside host=$HOST_UTC built=$K_BUILT not-after=$K_NOT_AFTER"
  fi
}
# own_start ID TEMPLATE TOOL: a start-up step; false when it is not to be made
own_start() {
  ID=$1; define "$2" B-01; row "$2"
  n_seq=$(( n_seq + 1 )); SEQ=$n_seq; PART=0; M=(); MARK=''; BYTES=out; RIGHT=end; n_max_dl=300
  if [ "$STOP" = 1 ]; then record_plain "$ID" 'skipped (interrupt)'; return 1; fi
  if [ -z "$3" ]; then record_plain "$ID" 'skipped (no-tool)'; return 1; fi
}
try_flags() {            # try_flags PART FLAGS: one copy of the scratch file with these input flags
  PART=$1; FLAGS=("iflag=$2"); OFILE="$OUT/tmp/copy-$1"; OUTD=none; MUST=yes; REC=yes
  set_limit 65
  dispatch cp-log
  OUTD=raw; OFILE=''; MUST=no
  [ "$STATUS" = collected ]
}
# which input flags dd takes, hard-link protection, whether tar can compress
capabilities() {
  FLAGS=(); SKIP=(); ATIME=''; SAFE_OK=no; TAR_GZ=no
  printf 'scratch\n' > "$OUT/tmp/scratch"
  if own_start run-cap-dd cp-log "$T_dd"; then
    SRC="$OUT/tmp/scratch"; n_blocks=1
    if try_flags 1 noatime,nofollow,nonblock,fullblock; then SAFE_OK=yes; ATIME=,noatime
    elif try_flags 2 nofollow,nonblock; then SAFE_OK=yes
    else FLAGS=(); fi
  fi
  word_of /proc/sys/fs/protected_hardlinks
  [ "$TEXT" = 1 ] || SAFE_OK=no
  if own_start run-cap-tar i-tar "$T_tar"; then
    V_FORM=gz; ARCHIVE="$OUT/tmp/try.tar.gz"; OUTD=none; OFILE=$ARCHIVE; MUST=yes; TOP=tmp/scratch
    set_limit 64
    dispatch i-tar
    n_starts=$(( n_starts + 1 ))                     # the compressor the archiver starts
    [ "$STATUS" != collected ] || TAR_GZ=yes
    OUTD=raw; OFILE=''; MUST=no; TOP=${B##*/}
  fi
  RIGHT=spec
}
rows_of_step() {         # rows_of_step ID: KEYS, what the side-effect comparison looks at
  local l f='' a
  KEYS="$NL"
  [ -f "$B/raw/$1.out" ] || return 1
  while IFS= read -r l; do
    a=''
    case "$1:$l" in
      *:'==> '*) f=${l#==> }; f=${f% <==} ;;
      *-mods:?*) [ "$f" != /proc/modules ] || a=${l%% *} ;;
      *-units:?*)
        cut_at ' ' "$l"
        case "${C[0]}" in *.*) ;; *) C=("${C[@]:1}") ;; esac      # a mark before a failed unit
        a="${C[0]} ${C[2]} ${C[3]}" ;;
      *-sock-listen:?*) f=${l%%:*}; cut_at ' ' "${l#*:}"; a="${f##*/} ${C[1]}" ;;
      *-sock-udp:?*:*) cut_at ' ' "$l"; case "${C[1]}" in *:*) a="${f##*/} ${C[1]}" ;; esac ;;
    esac
    [ -z "$a" ] || KEYS="$KEYS$a$NL"
  done < "$B/raw/$1.out"
}
side_effects() {         # a row that came or went between the first sample and the epilogue
  local s first last k
  for s in mods units sock-listen sock-udp; do
    rows_of_step "pre-$s" || continue
    first=$KEYS
    rows_of_step "epi-$s" || continue
    last=$KEYS
    cut_at "$NL" "$last"
    for k in "${C[@]}"; do
      case "$first" in *"$NL$k$NL"*) ;; *) esc "$k"; say "side effect: epi-$s + ${E:0:256}" ;; esac
    done
    cut_at "$NL" "$first"
    for k in "${C[@]}"; do
      case "$last" in *"$NL$k$NL"*) ;; *) esc "$k"; say "side effect: epi-$s - ${E:0:256}" ;; esac
    done
  done
}
epilogue() {
  local l
  AT_END=1; HELD=no; n_max_dl=300
  own_step epi-mods epi-units epi-sock-listen epi-sock-udp epi-clock
  if [ "${#EARLIER[@]}" -gt 0 ]; then
    RIGHT=end; ID=e-earlier; define fs-stat B-36; row fs-stat
    n_seq=$(( n_seq + 1 )); SEQ=$n_seq; PART=0; M=(); M_SEEN="$NL"
    for l in "${EARLIER[@]}"; do add "$l"; done
    T=("${M[@]}")
    if [ "${#T[@]}" -gt 0 ]; then start_one 0; else record_plain "$ID" absent; fi
  fi
  side_effects
  partials
  for l in "${LOST[@]}"; do say "$l"; done
  say "skipped (load): $n_load_skips"
  for l in "${LEFT[@]}"; do say "LEFT RUNNING: ${l% *}"; done
}
run_facts() {            # run_facts WORD: the counters, before RUNINFO.txt is closed
  local n_i=0
  note "starts=$n_starts"; note "timer-starts=$n_timers"; note "preserve-starts=$n_pstarts"
  note "read-kib=$n_read_kib"; note "out-kib=$(( n_out_kib + n_pres_kib ))"
  note "load-waited=$n_waited"
  [ "$n_dropped" -eq 0 ] || note "names-dropped=$n_dropped"
  while [ "$n_i" -lt "${#TL_W[@]}" ]; do
    note "steps=${TL_W[$n_i]} ${TL_N[$n_i]}"
    n_i=$(( n_i + 1 ))
  done
  note "run=$1"
}
host_facts() {           # facts of the run and of the host that nothing is compared with
  local d l line='' n_d=0
  note 'format=lha-bundle/1'; note "kit-version=$K_VERSION"; note "nonce=$K_NONCE"
  note "stage=$K_STAGE"; note "mode=$K_MODE"; note "plan=$K_PLAN"; note "spec-sha256=$K_SPEC"
  self
  note "pid=$SP"
  start_of "$SP"; note "tty=$CT"
  word_of /proc/self/loginuid; note "loginuid=${TEXT:--}"
  word_of /proc/self/sessionid; note "sessionid=${TEXT:--}"
  esc "${ACCOUNT:--}"; note "account=$E"
  esc "$BASH_VERSION"; note "bash=$E"
  l=other
  ! under_mount same /proc/self/exe /bin/bash || l=same
  note "interpreter=/bin/bash $l"
  esc "$START_LINE"; note "start-line=$E"
  cut_at ' ' "$TOOLS"
  for d in "${C[@]}"; do note "tool=$d"; done
  under_mount names '/sys/block/*'
  for d in "${FOUND[@]}"; do
    word_of "$d/queue/scheduler" || continue
    l=${TEXT#*[}
    n_d=$(( n_d + 1 ))
    [ "$n_d" -gt 16 ] || line="$line,${d##*/}:${l%%]*}"
  done
  [ "$n_d" -le 16 ] || line="$line more=$(( n_d - 16 ))"
  esc "${line#,}"; note "io-sched=${E:--}"
  word_of /proc/sys/kernel/sched_autogroup_enabled; note "autogroup=${TEXT:-none}"
  line=''
  while IFS= read -r l; do
    case "$l" in 0::*) line=$l; break ;; *cpu*) line=${line:-$l} ;; esac
  done 2>/dev/null < /proc/self/cgroup
  esc "$line"; note "cgroup=${E:0:256}"
}
gate_second() {          # another bash that holds this file as its script
  local f fd='' p
  under_mount names '/proc/self/fd/*'
  for f in "${FOUND[@]}"; do
    ! under_mount same "$f" "$SELF" || fd=${f##*/}
  done
  [ -n "$fd" ] || return 0
  for p in "${BASHES[@]}"; do
    under_mount same "/proc/$p/fd/$fd" "$SELF" || continue
    [ "$1" != pack ] || fail 'pack running'
    fail "second runner pid=$p"
  done
}
# does the output share the audit log's filesystem? then the audit line again
output_place() {
  local dev disk
  row_of "$OUT_PARENT" || fail 'space type=unknown'
  dev=${D[0]}
  mount_of "$OUT_PARENT"; disk=$MT_DEV
  LOG_FS=none
  if [ "$A_CONF" = yes ]; then
    LOG_FS=other
    if ! row_of "${A_PLACE:-?}" || [ "${D[0]}" = "$dev" ]; then LOG_FS=same; fi
    mount_of "${A_PLACE:-/}"
    [ "$MT_DEV" != "$disk" ] || LOG_FS=same
  fi
  gate_audit
}
place_rules() {          # the refusals of the output place, once the spec was read
  local w
  [ "$NOEXEC" = no ] || granted C6 || fail 'workdir noexec'
  [ "$LOG_FS" = same ] || return 0
  cut_at , "$HALTING"
  for w in "${C[@]}"; do
    case "$w" in space_left:*|admin_space_left:*|disk_full:*|disk_error:*|*:unreadable)
      fail "audit log-fs=same action=$w" ;;
    esac
  done
  granted C5 || fail 'ticket grant=C5'
}
first_space() {          # run-space0: type, room and inodes of the filesystem that takes the output
  local n_need n_c=$(( n_max_out + n_max_pres ))
  T=("$OUT_PARENT")
  boot run-space0 i-space B-01
  mount_of "$OUT_PARENT"
  space_line "${LN[0]}" || fail 'space type=unknown'
  case "$MT_TYPE:$FS_TYPE" in
    ext2:ext2/ext3|ext3:ext2/ext3|ext4:ext2/ext3|xfs:xfs|btrfs:btrfs) ;;
    *) fail "space type=$MT_TYPE" ;;
  esac
  floor_of "$n_c"
  n_need=$(( 2 * n_c + n_floor ))
  [ "$n_free_kib" -ge "$n_need" ] || fail "space free-kib=$n_free_kib need-kib=$n_need"
  num "${#SP_ID[@]}"
  n_need=$(( (3 * n_num + 200) * 2 + 1024 ))
  [ "$n_all_in" -eq 0 ] || [ "$n_free_in" -ge "$n_need" ] || \
    fail "space free-inodes=$n_free_in need-inodes=$n_need"
}
make_tree() {            # run-mkdir, then the zero-start sample and the records held until now
  local n_i=0 l
  T=("$OUT" "$B" "$B/raw" "$B/files" "$B/logs")
  T=("${T[@]}" "$OUT/tmp" "$OUT/home" "$OUT/ref" "$OUT/left" "$OUT/work")
  boot run-mkdir i-mkdir B-01
  [ -d "$OUT/work" ] || fail 'out exists'
  export TMPDIR="$OUT/tmp" HOME="$OUT/home" PYTHONDONTWRITEBYTECODE=1
  SUM="$OUT/$TOP.summary"
  for l in "${HELD_SAY[@]}"; do printf '%s\n' "$l" >> "$SUM"; done
  RUNINFO=open
  for l in "${HELD_NOTE[@]}"; do note "$l"; done
  l=collected
  [ "$n_procs" -le 4096 ] || l=truncated
  sample 1 s0-proc B-12 "$l" "${PROCS[@]}"
  sample 2 s0-sock B-07 "${SOCK_CUT:+truncated}" "${SOCKS[@]}"
  for l in "${HELD_REC[@]}"; do printf '%s\n' "$l" >> "$B/STEPS.tsv"; done
  while [ "$n_i" -lt "${#HELD_ID[@]}" ]; do
    printf '%s' "${HELD_CMD[$n_i]}" > "$B/raw/${HELD_ID[$n_i]}.cmd"
    printf '%s' "${HELD_OUT[$n_i]}" > "$B/raw/${HELD_ID[$n_i]}.out"
    n_i=$(( n_i + 1 ))
  done
}
# sample SEQ ID SERVES STATUS ROW...: a built-in step from what is in memory
sample() {
  local at="$1$TAB$2${TAB}0" word=${4:-collected} t="$T0_UP$TAB$T0_SEC"
  printf 'B\t%s\tbuilt-in\t%s\t%s\t-\t-\t-\n' "$at" "$3" "$t" >> "$B/STEPS.tsv"
  printf 'E\t%s\t%s\t-\t-\t-\t-\t-\t%s\t-\tbytes\n' "$at" "$word" "$t" >> "$B/STEPS.tsv"
  tally "$word"
  ID=$2
  shift 4
  printf '%s\n' "$@" > "$B/raw/$ID.out"
}
start_timer() {          # run-mkfifo, a step like any other, and the self-test of the timed read
  if own_start run-mkfifo i-mkfifo "$T_mkfifo"; then
    OUTD=none
    set_limit 16
    dispatch i-mkfifo
    OUTD=raw
  fi
  RIGHT=spec
  timer_test
  say "GATE timer form=$FORM"
}
arguments() {            # the switches of the start line, or the pack command
  COMMAND=run; WITHHOLD_MORE=' '
  if [ "$1" = pack ]; then
    COMMAND=pack; OUT=$2
    [ "$#" -ge 2 ] || return 1
    shift 2
  fi
  while [ "$#" -gt 0 ]; do
    case "$COMMAND:$1" in
      run:--out|pack:--withhold) [ "$#" -ge 2 ] || return 1 ;;
    esac
    case "$COMMAND:$1" in
      run:--out) OUT=$2; shift ;;
      run:--dry-run) DRY=yes ;;
      run:--no-pack) PACKING=no ;;
      pack:--withhold) fits "$RE_ID" "$2" || return 1
                       WITHHOLD_MORE="$WITHHOLD_MORE$2 "; shift ;;
      *) return 1 ;;
    esac
    shift
  done
  [ -n "$OUT" ] || [ "$DRY" = yes ]
}
places() {               # the package, its kit and the work directory, from the runner's own path
  KIT=${SELF%/*}; PKG=${KIT%/*}; WORK=${PKG%/*}; OUT_PARENT=${OUT%/*}
  plain_path "$SELF" && [ "$SELF" = "$KIT/lha-collect.sh" ] && [ "${KIT##*/}" = kit ] || return 1
  [ -n "$WORK" ] || return 1
  [ -n "$OUT" ] || return 0
  plain_path "$OUT" && is_under "$OUT" "$WORK" && [ "$OUT" != "$WORK" ]
}
prepare() {              # what built-ins read before anything else, and the ticket
  local n_i=0
  read_mounts
  ancestry
  scan_proc
  scan_sockets
  while [ "$n_i" -lt "$n_mounts" ]; do
    [ "${MY[$n_i]}" != tracefs ] || TRACING=${MP[$n_i]}
    n_i=$(( n_i + 1 ))
  done
  under_mount block /proc/modules 1048576; MODULES=$TEXT
  word_of /proc/sys/kernel/osrelease; RELEASE=$TEXT
  under_mount file "$PKG/ticket" || fail 'ticket hash file=ticket'
  load_ticket "$PKG/ticket" || fail "ticket $RULE line=$AT"
}
gates() {                # the first nine lines and the refusals that need no program
  host_facts
  gate_host
  gate_running
  read_audit
  gate_audit
  gate_core
  gate_sessions
  gate_preload
  LOADERS=${LOADERS#,}
  say "GATE loader-vars ${LOADERS:-none}"
  gate_logind
  gate_load
  [ "$HOST_SAME" = yes ] || [ "$K_STAGE" = s0 ] || fail "hostname host=$HOST ticket=$K_HOSTNAME"
  esc "$UNDECLARED"
  [ -z "$UNDECLARED" ] || fail "preload undeclared=${E:0:256}"
  declared
  gate_second
  stop_floor
}
main() {
  if ! arguments "$@"; then
    say 'usage: lha-collect.sh --out DIR [--no-pack]'
    say '   or: lha-collect.sh --dry-run [--out DIR]'
    say '   or: lha-collect.sh pack DIR [--withhold ID]'
    DONE=yes
    exit 2
  fi
  env_test || fail "environment name=$BADENV"
  up; n_t_run=$(( n_up ))
  places || fail 'workdir runner outside'
  hash_tool
  prepare
  if [ "$COMMAND" = run ]; then gates; fi
  if [ "$COMMAND$DRY" = runno ]; then
    kit_stat
    output_place
    kit_place
    kit_hash
    kit_folder
  fi
  load_tables || fail 'ticket hash file=kit/templates.tsv'
  if [ "$COMMAND" = pack ]; then pack_command; DONE=yes; return; fi
  under_mount file "$PKG/spec" && load_spec "$PKG/spec" || fail "spec ${RULE:-F3} line=${AT:-1}"
  read_accounts
  TOP="b${K_NONCE:0:8}-$K_STAGE"
  if [ "$DRY" = yes ]; then dry_run; DONE=yes; return; fi
  place_rules
  ! under_mount there "$OUT" || fail 'out exists'
  first_space
  reserve
  B="$OUT/$TOP"
  make_tree
  note "runner-sha256=$RUNNER_ECHO"; note "kit-sha256=$KIT_ECHO"; note "hash=${HASH:-none}"
  never_list
  start_timer
  own_step pre-clock pre-audit-status pre-audit-rules
  if [ "$K_MODE" = probe ]; then
    run_probe
  else
    cut_at ' ' "$PRELUDE"
    own_step "${C[@]}"
    run_later
  fi
  epilogue
  [ "$STOP" = 0 ] || RUN=interrupted
  close_run "$RUN"
  DONE=yes
}
dry_run() {              # no program is started: every step with the vector it would have
  local n_i=0 id
  [ -z "$OUT" ] || [ -d "$OUT" ] || fail 'out exists'
  B="$OUT/$TOP"; HELD=no
  cut_at ' ' "$PRELUDE epi-mods epi-units epi-sock-listen epi-sock-udp epi-clock"
  for id in "${C[@]}"; do fixed "$id"; RIGHT=end; do_step; done
  while [ "$n_i" -lt "${#SP_ID[@]}" ]; do
    spec_line "$n_i"
    RIGHT=end
    do_step
    n_i=$(( n_i + 1 ))
  done
}
START_LINE="$SELF"
for ID in "$@"; do START_LINE="$START_LINE $ID"; done
ID=start; LATER=' '; n_load_skips=0
main "$@"
exit 0
