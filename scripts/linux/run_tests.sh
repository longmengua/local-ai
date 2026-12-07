#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
if [[ "${1:-}" == --integration ]]; then
  .venv/bin/python -m pytest -m integration
else
  .venv/bin/ruff check src tests
  .venv/bin/mypy src
  .venv/bin/python -m pytest -m 'not integration'
fi
