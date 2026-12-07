#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
if command -v ollama >/dev/null; then ollama --version; exit 0; fi
if [[ -x .tools/ollama/bin/ollama ]]; then .tools/ollama/bin/ollama --version; exit 0; fi
if [[ "${1:-}" != --apply ]]; then
  echo 'Dry run. Pass --apply vX.Y.Z SHA256 after checking the official release.'
  exit 0
fi
[[ "${2:-}" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ && "${3:-}" =~ ^[a-fA-F0-9]{64}$ ]]
[[ "$(uname -m)" == x86_64 ]]
command -v zstd >/dev/null
archive=$(mktemp)
trap 'rm -f -- "$archive"' EXIT
url="https://github.com/ollama/ollama/releases/download/$2/ollama-linux-amd64.tar.zst"
printf 'Downloading %s\n' "$url"
curl --fail --show-error --silent --location --proto '=https' "$url" -o "$archive"
printf '%s  %s\n' "$3" "$archive" | sha256sum --check
mkdir -p .tools/ollama
tar --zstd -xf "$archive" -C .tools/ollama
.tools/ollama/bin/ollama --version
