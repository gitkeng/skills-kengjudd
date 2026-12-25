#!/usr/bin/env bash
# One short synthetic document; invented host, people and dates.
set -euo pipefail
cat > note.txt <<'DOC'
web01, 2026-11-19 (synthetic sample)
- the intruder's SSH key was removed from svc-deploy
- the upload page was patched
- port 8443 was closed on the firewall
DOC
