#!/usr/bin/env bash
# Quick start on Linux/macOS/Termux: first run sets up the venv, then launches the panel.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
if [[ ! -x "$ROOT/.venv/bin/python" ]]; then
  bash "$ROOT/scripts/setup-linux.sh"
fi
exec bash "$ROOT/scripts/run-panel.sh"
