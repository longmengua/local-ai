#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
if [[ "${1:-}" != --run ]]; then echo 'Dry run. --run performs local inference benchmarks.'; exit 0; fi
shift
.venv/bin/python benchmarks/run.py "$@"
