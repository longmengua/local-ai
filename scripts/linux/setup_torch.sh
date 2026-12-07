#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
if [[ "${1:-}" != --apply ]]; then echo 'Dry run. --apply installs official PyTorch CUDA wheels.'; exit 0; fi
test -c /dev/dxg
/usr/lib/wsl/lib/nvidia-smi --query-gpu=name,driver_version,compute_cap --format=csv
export PATH="$PWD/.tools/uv:$PATH"
export UV_PYTHON_INSTALL_DIR="$PWD/.tools/python"
if [[ ! -x .venv-gpu/bin/python ]]; then uv venv --python 3.12 .venv-gpu; fi
uv pip install --python .venv-gpu/bin/python --index-url https://download.pytorch.org/whl/cu130 torch==2.12.1
.venv-gpu/bin/python benchmarks/pytorch_gpu.py
