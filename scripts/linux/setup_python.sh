#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
if [[ "${1:-}" != --apply ]]; then echo 'Dry run. --apply installs project-local uv and Python if needed.'; exit 0; fi
if ! command -v uv >/dev/null && [[ ! -x .tools/uv/uv ]]; then
  mkdir -p .tools/uv
  archive=$(mktemp)
  trap 'rm -f -- "$archive"' EXIT
  curl --fail --show-error --silent --location --proto '=https' \
    https://github.com/astral-sh/uv/releases/download/0.13.13/uv-x86_64-unknown-linux-gnu.tar.gz -o "$archive"
  tar -xzf "$archive" -C .tools/uv --strip-components=1 uv-x86_64-unknown-linux-gnu/uv
fi
export PATH="$PWD/.tools/uv:$PATH"
export UV_PYTHON_INSTALL_DIR="$PWD/.tools/python"
if ! command -v python3.12 >/dev/null; then uv python install 3.12.16; fi
