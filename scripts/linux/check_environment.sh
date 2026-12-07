#!/usr/bin/env bash
set -euo pipefail
cat /etc/os-release
uname -r
nproc
free -h
swapon --show
df -h .
for cmd in python3 uv git docker ollama; do
  if command -v "$cmd" >/dev/null; then "$cmd" --version; else printf 'SKIPPED %s unavailable\n' "$cmd"; fi
done
test -c /dev/dxg
/usr/lib/wsl/lib/nvidia-smi --query-gpu=name,driver_version,compute_cap,memory.total --format=csv
if [[ -x .venv-gpu/bin/python ]]; then .venv-gpu/bin/python -c 'import torch; print(torch.__version__)'; fi
