#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
bash scripts/linux/setup_python.sh "${1:-}"
if [[ "${1:-}" != --apply ]]; then exit 0; fi
export PATH="$PWD/.tools/uv:$PATH"
export UV_PYTHON_INSTALL_DIR="$PWD/.tools/python"
uv sync --locked --python 3.12 --default-index https://pypi.org/simple
.venv/bin/python --version
