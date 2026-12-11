#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
test -d logs || exit 0
exec 9>logs/service.lock
flock -n 9
for service in gateway ollama; do
  file="logs/$service.pid"
  [[ -f "$file" ]] || continue
  pid=$(cat "$file")
  [[ "$pid" =~ ^[1-9][0-9]*$ ]]
  if [[ -r "/proc/$pid/cmdline" ]]; then
    command=$(tr '\0' ' ' <"/proc/$pid/cmdline")
    case "$service:$command" in
      gateway:*uvicorn*local_ai.main:app*|ollama:*ollama\ serve*) kill "$pid"; echo "Stopped $service ($pid)" ;;
      *) echo "Refusing to stop unrecognized process $pid" >&2; exit 1 ;;
    esac
  fi
  rm -- "$file"
done
