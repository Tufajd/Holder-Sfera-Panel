#!/usr/bin/env bash
# First-time Linux setup: virtualenv, runtime dependencies, .env from example.
# Usage: bash scripts/setup-linux.sh
# Optional: WITH_CRYPTG=1 bash scripts/setup-linux.sh  (faster AES-IGE)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "setup-linux: python3 not found (Ubuntu/Debian: apt install python3 python3-venv)" >&2
  exit 1
fi

if [[ ! -x "$ROOT/.venv/bin/python" ]]; then
  "$PYTHON" -m venv "$ROOT/.venv"
fi
"$ROOT/.venv/bin/python" -m pip install --upgrade pip
"$ROOT/.venv/bin/python" -m pip install -r "$ROOT/requirements.txt"
if [[ "${WITH_CRYPTG:-0}" == "1" ]]; then
  "$ROOT/.venv/bin/python" -m pip install -r "$ROOT/requirements-optional.txt"
fi

if [[ ! -f "$ROOT/.env" && -f "$ROOT/.env.example" ]]; then
  cp "$ROOT/.env.example" "$ROOT/.env"
  chmod 600 "$ROOT/.env"
  echo "Создан .env: заполните HOLDER_PASSWORD, TG_API_ID, TG_API_HASH."
fi

echo "Готово. Запуск: bash scripts/run-panel.sh"
