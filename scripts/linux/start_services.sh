#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
if [[ "${1:-}" != --apply ]]; then echo 'Dry run. --apply starts loopback services.'; exit 0; fi
mkdir -p logs .models
export PATH="$PWD/.tools/ollama/bin:/usr/lib/wsl/lib:$PATH"
command -v ollama >/dev/null
test -x .venv/bin/uvicorn
exec 9>logs/service.lock
flock -n 9
running() { [[ -f "logs/$1.pid" ]] && kill -0 "$(cat "logs/$1.pid")" 2>/dev/null; }
for service in ollama gateway; do
  if running "$service"; then echo "$service already running"; fi
done
if ! running ollama; then
  if ss -Hlt 'sport = :11434' | grep -q .; then echo 'Ollama port in use'; exit 1; fi
  if ! powershell.exe -NoProfile -Command 'if (Get-NetTCPConnection -State Listen -LocalPort 11434 -ErrorAction SilentlyContinue) { exit 1 }'; then
    echo 'Windows port 11434 is occupied or could not be verified'; exit 1
  fi
  nohup env OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NO_CLOUD=1 OLLAMA_NUM_PARALLEL=1 \
    OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_MODELS="$PWD/.models" ollama serve \
    >logs/ollama.log 2>&1 9>&- < /dev/null &
  echo $! >logs/ollama.pid
fi
curl --noproxy '*' --retry 10 --retry-connrefused --max-time 2 -fsS http://127.0.0.1:11434/api/version
if ! running gateway; then
  if ss -Hlt 'sport = :8000' | grep -q .; then echo 'Gateway port in use'; exit 1; fi
  nohup .venv/bin/uvicorn local_ai.main:app --host 127.0.0.1 --port 8000 --no-access-log \
    >logs/gateway.log 2>&1 9>&- < /dev/null &
  echo $! >logs/gateway.pid
fi
curl --noproxy '*' --retry 10 --retry-connrefused --max-time 2 -fsS http://127.0.0.1:8000/health
