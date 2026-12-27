# deadeye

Lightweight computer-use agent for Arch Linux + Hyprland. It captures the active monitor into memory, asks an OpenAI-compatible vision model for an action, executes it (including multiline code pasting), and includes silent keybind wrappers plus a RU/EN terminal setup wizard (TUI).

## 1. Install system packages (Arch Linux)

```sh
sudo pacman -S --needed git grim wl-clipboard wtype ydotool jq python python-pip util-linux
sudo usermod -aG input "$USER"
```

> If `pacman` fails with `404` on package downloads, sync and update first with `sudo pacman -Syu` (avoid partial upgrades).

**Log out and back in** (or reboot) before continuing so the `input` group applies to your active session.

## 2. Enable `ydotool` (after re-login)

```sh
id -nG
systemctl --user enable --now ydotool
systemctl --user status ydotool
```

`id -nG` should contain `input`, and `ydotool.service` should stay `active (running)` without `/dev/uinput: Permission denied`.

## 3. Clone the repository

```sh
git clone https://github.com/galikonn/deadeye.git ~/deadeye
cd ~/deadeye
```

## 4. Configure with the TUI wizard (recommended)

```sh
./install.sh
```

To preview all changes without writing any files:

```sh
./install.sh --dry-run
```

The wizard lets you choose a language (RU/EN), configure your API key and models (saved to `.env` with mode `0600`), customize Hyprland keybinds (supports both Lua and classic `.conf`, creates a `.bak` backup), and generate silent wrappers in `~/.local/bin/`:

* `SUPER + SHIFT + D` — `deadeye-once` (fast single-action mode)
* `SUPER + SHIFT + C` — `deadeye-code` (multiline GUI code mode)
* `SUPER + SHIFT + X` — `deadeye-stop` (emergency stop)
* `SUPER + SHIFT + W` — toggle watch mode (one API decision after a stable screen change)

The setup wizard generates a `deadeye-watch` wrapper that resolves the cloned project directory dynamically, so the bind does not depend on the original PC's home or checkout path. Watch mode checks a 96×54 grayscale grid every 300 ms and uses a 0.4-second cooldown after actions. Its log and PID file are under `${XDG_RUNTIME_DIR:-/tmp}/deadeye-watch.*`; startup errors from the toggle command are logged to `deadeye-watch-toggle.log` in the same runtime directory.

## Manual setup (optional)

Run these commands **inside** the cloned repository directory:

```sh
cd ~/deadeye
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
chmod 600 .env
```

Edit `.env` with an OpenAI-compatible endpoint, API key, and model (`OPENAI_API_KEY`, `OPENAI_BASE_URL`, `SKYDIVE_MODEL`, `FALLBACK_MODELS`).

The Arch user unit is `/usr/lib/systemd/user/ydotool.service`; it normally provides `$XDG_RUNTIME_DIR/.ydotool_socket`. Set `YDOTOOL_SOCKET` only for a nonstandard socket. The agent uses ydotool 1.0.4's `click 0xC0` (left), `click 0xC1` (right), and `click -r 2 -D 30 0xC0` (double-click); scrolling uses `mousemove -w -- 0 DY`, with Page Up/Down as fallback.

Run directly:

```sh
. .venv/bin/activate
python main.py --task "Open a terminal and show the current date" --dry-run
python main.py
```

* `main.py --dry-run` still captures the screen and contacts the model, but performs no input (unlike `./install.sh --dry-run`, which only previews setup changes).
* `main.py --debug` additionally writes click-marked JPEGs to `/tmp/agent-debug/`.

## Safety & behavior

The agent pauses before a configured password-manager class is captured, treats on-screen text as untrusted, asks before shell actions and dangerous `hyprctl dispatch` commands, and stops after `MAX_STEPS`. Avoid triggering it on windows containing passwords, tokens, or other secrets.

## Logs & tests

Wrappers run silently (no desktop notifications). If a bind does nothing, check:

* `${XDG_RUNTIME_DIR:-/tmp}/deadeye-once.log`
* `${XDG_RUNTIME_DIR:-/tmp}/deadeye-code.log`
* `${XDG_RUNTIME_DIR:-/tmp}/deadeye-watch.log` and `deadeye-watch-toggle.log`

Run the test suite:

```sh
.venv/bin/python -m unittest discover -s tests -v
```
