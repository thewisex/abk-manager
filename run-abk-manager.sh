#!/usr/bin/env bash
set -euo pipefail

APP_DIR="/home/test/Documents/Program/personal/apps/abk-manager"
APP_MAIN="$APP_DIR/abk_manager.py"
HOME_PYTHON="$HOME/venv/bin/python3"
PROJECT_PYTHON="/home/test/Documents/Program/.venv/bin/python3"
SYSTEM_PYTHON="/usr/bin/python3"

if [ ! -f "$APP_MAIN" ]; then
  echo "ABK Manager main file not found: $APP_MAIN" >&2
  exit 1
fi

choose_python() {
  for candidate in "$HOME_PYTHON" "$PROJECT_PYTHON" "$SYSTEM_PYTHON"; do
    if [ -x "$candidate" ] && "$candidate" -c "import PyQt6" >/dev/null 2>&1; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

PYTHON_BIN="$(choose_python || true)"
if [ -z "$PYTHON_BIN" ]; then
  echo "No Python interpreter with PyQt6 was found for ABK Manager." >&2
  exit 1
fi

exec "$PYTHON_BIN" "$APP_MAIN"
