#!/usr/bin/env bash
set -eu

PROJECT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is required. Install it with: sudo pacman -S --needed python" >&2
  exit 1
fi
if ! python3 -c 'import tkinter' >/dev/null 2>&1; then
  echo "tkinter is required. Install it with: sudo pacman -S --needed tk" >&2
  exit 1
fi
exec python3 "$PROJECT_DIR/setup_gui.py" "$@"
