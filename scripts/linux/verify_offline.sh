#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
.venv/bin/python -m pytest tests/security
listeners=$(ss -Hlt '( sport = :8000 or sport = :11434 )' | awk '{print $4}')
printf '%s\n' "$listeners"
for port in 8000 11434; do
  grep -qx "127.0.0.1:$port" <<<"$listeners" || { echo "BLOCKED missing local listener $port"; exit 2; }
done
if grep -qvE '^127\.0\.0\.1:(8000|11434)$' <<<"$listeners"; then echo 'FAIL unexpected listener'; exit 1; fi
.venv/bin/python -m pytest -m integration
echo 'BLOCKED: host/WSL egress isolation requires independent network evidence.'
exit 2
