#!/usr/bin/env bash
# Idempotent launcher for the Holder Sfera backend.
# Usage: bash scripts/run-panel.sh
# Starts `main.py` with the project venv, logging to logs/panel.log.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PORT="${HOLDER_PORT:-4433}"
URL="http://127.0.0.1:${PORT}/healthz"
LOG="$ROOT/logs/panel.log"

mkdir -p "$ROOT/logs"

if curl -fsS -m 2 "$URL" >/dev/null 2>&1; then
  echo "already running on ${PORT}"
  exit 0
fi

if [[ ! -x "$ROOT/.venv/bin/python" ]]; then
  echo "run-panel: venv missing ($ROOT/.venv/bin/python)" >&2
  exit 1
fi

export HOLDER_ROOT="$ROOT"
echo "[run-panel] start $(date -Is) root=$HOLDER_ROOT" >>"$LOG"

exec "$ROOT/.venv/bin/python" main.py >>"$LOG" 2>&1
