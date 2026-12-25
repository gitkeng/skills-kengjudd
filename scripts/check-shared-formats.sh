#!/usr/bin/env bash
# Files that two skills ship must stay byte for byte alike.
#
# incident-brief and incident-live-host-audit are installed separately, so
# each carries its own copy of view.py and of the golden samples of the file
# formats they share. This script fails when two copies differ. Run it before
# a release of either skill.
#
#   ./scripts/check-shared-formats.sh
#
# Exit codes: 0 every pair is alike, 1 a pair differs or a file is missing.
set -euo pipefail
cd "$(dirname "$0")/.."

A=skills/incident-brief
B=skills/incident-live-host-audit
PAIRS=(
  "scripts/view.py"
  "scripts/tests/golden/incident-brief-1.json"
)

if [ ! -d "$B" ]; then
  echo "note: $B does not exist yet; only the files of $A are looked at"
fi
rc=0
for p in "${PAIRS[@]}"; do
  if [ ! -f "$A/$p" ]; then
    echo "MISSING  $A/$p"; rc=1
  elif [ ! -d "$B" ]; then
    echo "present  $A/$p"
  elif [ ! -f "$B/$p" ]; then
    echo "MISSING  $B/$p"; rc=1
  elif cmp -s "$A/$p" "$B/$p"; then
    echo "same     $p"
  else
    echo "DIFFERS  $p"; rc=1
  fi
done
exit "$rc"
