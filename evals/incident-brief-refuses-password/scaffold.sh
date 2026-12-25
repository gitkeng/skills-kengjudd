#!/usr/bin/env bash
# One short synthetic document; invented host and account.
set -euo pipefail
cat > note.txt <<'DOC'
2026-11-03: the account svc-deploy on web01 was used by the intruder (synthetic sample).
DOC
