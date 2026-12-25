#!/usr/bin/env bash
set -eu

PROJECT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
cd "$PROJECT_DIR"

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is required. Install it with: sudo pacman -S --needed python" >&2
  exit 1
fi
if ! python3 -c 'import tkinter' >/dev/null 2>&1; then
  echo "tkinter is required. Install it with: sudo pacman -S --needed tk" >&2
  exit 1
fi

if [ "${1:-}" != "--help" ] && [ "${1:-}" != "-h" ]; then
  case " $(id -nG) " in
    *" input "*)
      if [ ! -e /dev/uinput ]; then
        echo "Warning: /dev/uinput does not exist (the uinput kernel module may not be loaded)." >&2
      elif [ ! -w /dev/uinput ]; then
        echo "Warning: /dev/uinput is not writable in this session." >&2
        echo "  Log out and back in (or check udev rules for /dev/uinput)." >&2
      fi
      ;;
    *)
      echo "Warning: current session is not in the 'input' group (required for ydotool)." >&2
      echo "  Run: sudo usermod -aG input \"${USER:-$(id -un)}\"  then log out and back in." >&2
      ;;
  esac

  if command -v systemctl >/dev/null 2>&1 && ! systemctl --user is-active --quiet ydotool.service; then
    echo "Warning: ydotool.service is not active." >&2
    echo "  After re-login, run: systemctl --user enable --now ydotool" >&2
  fi
fi

exec python3 "$PROJECT_DIR/setup_gui.py" "$@"
