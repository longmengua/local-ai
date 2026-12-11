#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
if [[ "${1:-}" != --run ]]; then echo 'Dry run. --run creates a temporary loopback-only namespace.'; exit 0; fi
if ! unshare --user --map-root-user --net true; then
  echo 'BLOCKED: unprivileged network namespaces are unavailable'; exit 2
fi
export PATH="$PWD/.tools/ollama/bin:/usr/lib/wsl/lib:$PATH"
command -v ollama >/dev/null
test -d .models
unshare --user --map-root-user --net bash -euo pipefail -c '
  ip link set lo up
  test "$(ip -o link show | wc -l)" -eq 1
  test -z "$(ip route show default)"
  test -z "$(ip -6 route show default)"
  .venv/bin/python -c "
import errno, socket
try:
    socket.create_connection(("192.0.2.1", 80), timeout=2)
except OSError as error:
    assert error.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH), error
    print("PASS: isolated network has no route to external HTTP endpoint")
else:
    raise SystemExit("FAIL: external connection succeeded")
"
  OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NO_CLOUD=1 OLLAMA_MODELS="$PWD/.models" \
    OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 ollama serve >logs/isolated-ollama.log 2>&1 &
  ollama_pid=$!
  .venv/bin/uvicorn local_ai.main:app --host 127.0.0.1 --port 8000 --no-access-log >logs/isolated-gateway.log 2>&1 &
  gateway_pid=$!
  trap "kill $gateway_pid $ollama_pid 2>/dev/null || true" EXIT
  curl --noproxy "*" --retry 10 --retry-connrefused --max-time 2 -fsS http://127.0.0.1:11434/api/version
  curl --noproxy "*" --retry 10 --retry-connrefused --max-time 2 -fsS http://127.0.0.1:8000/health
  .venv/bin/python -m pytest -m integration
'
