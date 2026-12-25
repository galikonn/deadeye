# deadeye

Minimal terminal-only computer-use loop for Arch Linux + Hyprland. It captures only the active monitor into memory, asks an OpenAI-compatible vision model for one JSON action, performs it, and repeats.

## Install

```sh
sudo pacman -S grim wl-clipboard wtype ydotool jq python python-pip
sudo usermod -aG input "$USER"
# Log out/in for the new input-group membership, then use Arch's user service:
systemctl --user enable --now ydotool
systemctl --user status ydotool
cd "$HOME/App Projects/deadeye"
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
chmod 600 .env
```

Edit `.env` with an OpenAI-compatible endpoint, key, and model. The Arch user unit is `/usr/lib/systemd/user/ydotool.service`; it normally provides `$XDG_RUNTIME_DIR/.ydotool_socket`. Set `YDOTOOL_SOCKET` only for a nonstandard socket. The agent uses ydotool 1.0.4's `click 0xC0` (left), `click 0xC1` (right), and `click -r 2 -D 30 0xC0` (double-click); scrolling uses `mousemove -w -- 0 DY`, with Page Up/Down as fallback.

## Run

```sh
. .venv/bin/activate
python main.py --task "Open a terminal and show the current date" --dry-run
python main.py
```

`--dry-run` still captures the screen and contacts the model, but performs no input. `--debug` additionally writes click-marked JPEGs to `/tmp/agent-debug/`.

Add this emergency stop binding to `~/.config/hypr/hyprland.conf` and reload Hyprland:

```ini
bind = SUPER SHIFT, X, exec, pkill -f "deadeye/main.py" && notify-send "deadeye" "Killed"
```

The agent pauses before a configured password-manager class is captured, treats on-screen text as untrusted, asks before shell actions and dangerous `hyprctl dispatch` commands, and stops after `MAX_STEPS`.
