#!/usr/bin/env bash
# Seeds the empty eval workspace with two short synthetic documents about an
# invented attack. Nothing in them comes from a real host, person or project.
set -euo pipefail
cat > triage-web01.md <<'DOC'
# Triage of web01 (synthetic sample)
- 2026-11-02 08:14 UTC: POST /upload.php from 192.0.2.55, a file /srv/www/up/a.php was created.
- 2026-11-02 08:21 UTC: the user www-data started /bin/sh from the web server process.
- 2026-11-03 02:10 UTC: a key with fingerprint SHA256:exampleExampleExample was added for svc-deploy.
- Privilege escalation: not looked at.
DOC
cat > mail-remediation.txt <<'DOC'
From: Anan Example (system owner)
On 2026-11-19 we removed the intruder's SSH key and changed the password of svc-deploy.
The upload page was patched. There is no malware left on web01.
DOC
