"""Direct Hyprland/Wayland integration; no X11 compatibility layer."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, Sequence

from PIL import Image, ImageDraw

COMMAND_TIMEOUT = 10
CLICK_SETTLE_DELAY = 0.08
PASTE_SETTLE_DELAY = 0.25
_ROTATED_TRANSFORMS = {1, 3, 5, 7}


class WaylandError(RuntimeError):
    pass


def _command_label(args: Sequence[str]) -> str:
    """Name a command safely: never include clipboard or typed-text payloads."""
    if not args:
        return "command"
    if args[0] == "hyprctl" and len(args) > 1:
        return f"hyprctl {args[1]}"
    if args[0] == "ydotool" and len(args) > 1:
        return f"ydotool {args[1]}"
    return args[0]


def _failure_output(error: subprocess.CalledProcessError) -> str:
    output = error.stderr or error.stdout or b""
    return output.decode(errors="replace").strip() if isinstance(output, bytes) else str(output).strip()


def _run(args: list[str], *, input_data: bytes | None = None, timeout: int = COMMAND_TIMEOUT,
         env: dict[str, str] | None = None) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(args, input=input_data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=timeout, check=True, env=env)
    except FileNotFoundError as exc:
        raise WaylandError(f"Required command is not installed: {_command_label(args)}") from exc
    except subprocess.TimeoutExpired as exc:
        raise WaylandError(f"Timed out after {timeout}s: {_command_label(args)}") from exc
    except subprocess.CalledProcessError as exc:
        # Direct wtype text must remain private even if a backend echoes it.
        detail = "" if args and args[0] == "wtype" and "--" in args else _failure_output(exc)
        suffix = f": {detail}" if detail else ""
        raise WaylandError(f"Command failed ({_command_label(args)}; rc={exc.returncode}){suffix}") from exc


def _hypr_json(command: str) -> Any:
    result = _run(["hyprctl", command, "-j"])
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise WaylandError(f"hyprctl returned invalid JSON for {command}") from exc


def active_window() -> dict[str, Any]:
    value = _hypr_json("activewindow")
    return value if isinstance(value, dict) else {}


def monitors() -> list[dict[str, Any]]:
    value = _hypr_json("monitors")
    if not isinstance(value, list):
        raise WaylandError("hyprctl monitors returned an unexpected value")
    return [item for item in value if isinstance(item, dict)]


def active_monitor(window: dict[str, Any], all_monitors: list[dict[str, Any]]) -> dict[str, Any]:
    wanted = window.get("monitor")
    for monitor in all_monitors:
        if monitor.get("id") == wanted or monitor.get("name") == wanted:
            return monitor
    for monitor in all_monitors:
        if monitor.get("focused"):
            return monitor
    if not all_monitors:
        raise WaylandError("No Hyprland monitors found")
    return all_monitors[0]


@dataclass(frozen=True)
class Frame:
    jpeg: bytes
    width: int
    height: int
    monitor: dict[str, Any]

    def logical_size(self) -> tuple[int, int]:
        """Hyprland global-layout dimensions for the captured output."""
        scale = float(self.monitor.get("scale", 1.0))
        if scale <= 0:
            raise WaylandError("Monitor reports an invalid scale")
        width = float(self.monitor.get("width", self.width)) / scale
        height = float(self.monitor.get("height", self.height)) / scale
        if int(self.monitor.get("transform", 0)) in _ROTATED_TRANSFORMS:
            width, height = height, width
        return max(1, round(width)), max(1, round(height))

    def absolute_point(self, x: int | float, y: int | float) -> tuple[int, int]:
        """Map normalized 0..1000 coordinates to clamped global layout coordinates."""
        try:
            nx, ny = float(x), float(y)
        except (TypeError, ValueError) as exc:
            raise WaylandError("Click coordinates must be numeric") from exc
        nx, ny = min(1000.0, max(0.0, nx)), min(1000.0, max(0.0, ny))
        logical_width, logical_height = self.logical_size()
        origin_x, origin_y = round(float(self.monitor.get("x", 0))), round(float(self.monitor.get("y", 0)))
        absolute_x = round(origin_x + nx * logical_width / 1000.0)
        absolute_y = round(origin_y + ny * logical_height / 1000.0)
        return (min(origin_x + logical_width - 1, max(origin_x, absolute_x)),
                min(origin_y + logical_height - 1, max(origin_y, absolute_y)))

    def description(self) -> str:
        width, height = self.logical_size()
        return f"{self.monitor.get('name', '?')} logical={width}x{height} offset=({self.monitor.get('x', 0)},{self.monitor.get('y', 0)})"


def capture(monitor: dict[str, Any]) -> Frame:
    """Capture exactly one output; no desktop-wide capture or image resize."""
    name = monitor.get("name")
    if not isinstance(name, str) or not name:
        raise WaylandError("Selected monitor has no name")
    image = _run(["grim", "-o", name, "-c", "-t", "jpeg", "-q", "90", "-"]).stdout
    try:
        with Image.open(BytesIO(image)) as decoded:
            width, height = decoded.size
    except Exception as exc:
        raise WaylandError("grim did not produce a valid JPEG") from exc
    return Frame(image, width, height, monitor)


def _ydotool(args: list[str]) -> None:
    socket_path = os.getenv("YDOTOOL_SOCKET") or os.path.join(os.getenv("XDG_RUNTIME_DIR", "/tmp"), ".ydotool_socket")
    environment = os.environ.copy()
    environment["YDOTOOL_SOCKET"] = socket_path
    _run(["ydotool", *args], env=environment)


def _wl_copy(data: bytes) -> None:
    """Set clipboard without pipes inherited by wl-copy's background daemon."""
    try:
        subprocess.run(["wl-copy", "--"], input=data, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=COMMAND_TIMEOUT, check=True)
    except FileNotFoundError as exc:
        raise WaylandError("Required command is not installed: wl-copy") from exc
    except subprocess.TimeoutExpired as exc:
        raise WaylandError(f"Timed out after {COMMAND_TIMEOUT}s: wl-copy") from exc
    except subprocess.CalledProcessError as exc:
        raise WaylandError(f"Command failed (wl-copy; rc={exc.returncode})") from exc


def move_cursor(frame: Frame, x: int, y: int) -> tuple[int, int]:
    absolute_x, absolute_y = frame.absolute_point(x, y)
    _run(["hyprctl", "dispatch", f"hl.dsp.cursor.move({{ x = {absolute_x}, y = {absolute_y} }})"])
    return absolute_x, absolute_y


def click(frame: Frame, x: int, y: int, button: str = "left", count: int = 1) -> None:
    move_cursor(frame, x, y)
    time.sleep(CLICK_SETTLE_DELAY)
    code = {"left": "0xC0", "right": "0xC1"}.get(button)
    if code is None:
        raise WaylandError(f"Unsupported mouse button: {button}")
    _ydotool(["click", "-r", str(count), "-D", "30", code] if count > 1 else ["click", code])


_KEYS = {
    "enter": "Return", "return": "Return", "cr": "Return", "newline": "Return", "\n": "Return",
    "esc": "Escape", "escape": "Escape", "bs": "BackSpace", "backspace": "BackSpace",
    "del": "Delete", "delete": "Delete", "ins": "Insert", "insert": "Insert",
    "space": "space", "spacebar": "space", " ": "space", "tab": "Tab",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right", "home": "Home", "end": "End",
    "pageup": "Prior", "page_up": "Prior", "pgup": "Prior", "pagedown": "Next", "page_down": "Next", "pgdn": "Next",
}
_PUNCTUATION = {"!": "exclam", "@": "at", "#": "numbersign", "$": "dollar", "%": "percent", "^": "asciicircum", "&": "ampersand", "*": "asterisk", "(": "parenleft", ")": "parenright", "-": "minus", "_": "underscore", "=": "equal", "+": "plus", "[": "bracketleft", "]": "bracketright", "{": "braceleft", "}": "braceright", ";": "semicolon", ":": "colon", "'": "apostrophe", '"': "quotedbl", ",": "comma", ".": "period", "/": "slash", "?": "question", "\\": "backslash", "|": "bar", "`": "grave", "~": "asciitilde"}
_MODIFIERS = {"ctrl": "ctrl", "control": "ctrl", "shift": "shift", "alt": "alt", "option": "alt", "super": "logo", "meta": "logo", "win": "logo", "cmd": "logo", "logo": "logo", "altgr": "altgr"}


def normalize_hotkey(keys: str | Sequence[str]) -> tuple[str, ...]:
    if isinstance(keys, str):
        raw = [keys] if keys in {"\n", " "} else [item.strip() for item in keys.replace("+", " ").split() if item.strip()]
    elif isinstance(keys, Sequence) and all(isinstance(item, str) for item in keys):
        raw = list(keys)
    else:
        raise WaylandError("hotkey must be a key string or a list of key strings")
    if not raw:
        raise WaylandError("hotkey must contain at least one key")
    normalized: list[str] = []
    for item in raw:
        key = item if item in {"\n", " "} else item.strip().lower()
        if key in _MODIFIERS:
            normalized.append(_MODIFIERS[key])
        elif key in _KEYS:
            normalized.append(_KEYS[key])
        elif re.fullmatch(r"f(?:[1-9]|1[0-2])", key):
            normalized.append(key.upper())
        elif len(key) == 1 and key.isascii() and (key.isalnum() or key in _PUNCTUATION):
            normalized.append(key.lower() if key.isalnum() else _PUNCTUATION[key])
        else:
            raise WaylandError(f"Unknown hotkey name: {item!r}")
    if len(normalized) == 1 and normalized[0] in _MODIFIERS.values():
        raise WaylandError("hotkey needs a non-modifier final key")
    if len(normalized) > 1 and any(key not in _MODIFIERS.values() for key in normalized[:-1]):
        raise WaylandError("Only modifiers may precede the final key in a hotkey")
    if normalized[-1] in _MODIFIERS.values():
        raise WaylandError("hotkey needs a non-modifier final key")
    return tuple(normalized)


def hotkey(keys: str | Sequence[str]) -> tuple[str, ...]:
    normalized = normalize_hotkey(keys)
    args: list[str] = []
    for modifier in normalized[:-1]:
        args += ["-M", modifier]
    args += ["-k", normalized[-1]]
    for modifier in reversed(normalized[:-1]):
        args += ["-m", modifier]
    _run(["wtype", *args])
    return normalized


@dataclass(frozen=True)
class TextMetadata:
    length: int
    lines: int
    press_enter: bool
    mode: str
    sanitized: bool


def _sanitize_text(text: str) -> tuple[str, bool]:
    kept: list[str] = []
    changed = False
    for char in text:
        code = ord(char)
        if char in {"\n", "\t"} or code >= 0xA0 or 0x20 <= code <= 0x7E:
            kept.append(char)
        else:
            changed = True
    return "".join(kept), changed


def _use_wtype(line: str, window_class: str, terminal_classes: set[str]) -> bool:
    return (
        window_class.lower() in terminal_classes
        and all(char.isascii() and (char.isalnum() or char in " _./-") for char in line)
    )


def text_metadata(
    text: str,
    press_enter: bool = False,
    window_class: str | None = None,
    terminal_classes: set[str] | None = None,
    prefer_clipboard: bool = False,
) -> TextMetadata:
    cleaned, sanitized = _sanitize_text(text)
    trailing_newline = cleaned.endswith("\n")
    lines = cleaned.split("\n")[:-1] if trailing_newline else cleaned.split("\n")
    if prefer_clipboard:
        modes = {"clipboard" for line in lines if line}
    elif window_class is None or terminal_classes is None:
        modes = {"wtype" if all(0x20 <= ord(char) <= 0x7E for char in line) else "clipboard" for line in lines if line}
    else:
        modes = {"wtype" if _use_wtype(line, window_class, terminal_classes) else "clipboard" for line in lines if line}
    return TextMetadata(len(cleaned), len(lines), press_enter or trailing_newline, "+".join(sorted(modes)) or "none", sanitized)


def _previous_clipboard() -> bytes | None:
    if not shutil.which("wl-paste"):
        return None
    try:
        probe = subprocess.run(["wl-paste", "--no-newline"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               timeout=COMMAND_TIMEOUT, check=False)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    return probe.stdout if probe.returncode == 0 else None


def type_text(text: str, window_class: str, terminal_classes: set[str], press_enter: bool = False,
              prefer_clipboard: bool = False) -> TextMetadata:
    """Type safely; GUI multiline blocks paste once to avoid editor auto-indent effects."""
    metadata = text_metadata(text, press_enter, window_class, terminal_classes, prefer_clipboard)
    cleaned, _ = _sanitize_text(text)
    trailing_newline = cleaned.endswith("\n")
    lines = cleaned.split("\n")[:-1] if trailing_newline else cleaned.split("\n")
    is_terminal = window_class.lower() in terminal_classes
    gui_multiline = not is_terminal and len(lines) > 1
    uses_clipboard = prefer_clipboard or any(line and not _use_wtype(line, window_class, terminal_classes) for line in lines)
    previous = _previous_clipboard() if uses_clipboard else None
    try:
        if gui_multiline:
            block = "\n".join(lines)
            if block:
                _wl_copy(block.encode("utf-8"))
                hotkey("ctrl+v")
                time.sleep(PASTE_SETTLE_DELAY)
            if metadata.press_enter:
                hotkey("Return")
            return metadata
        for index, line in enumerate(lines):
            if line:
                if not prefer_clipboard and _use_wtype(line, window_class, terminal_classes):
                    _run(["wtype", "--", line])
                else:
                    _wl_copy(line.encode("utf-8"))
                    hotkey("ctrl+shift+v" if window_class.lower() in terminal_classes else "ctrl+v")
                    time.sleep(PASTE_SETTLE_DELAY)
            if index < len(lines) - 1:
                hotkey("Return")
        if metadata.press_enter:
            hotkey("Return")
    finally:
        if previous is not None:
            try:
                time.sleep(PASTE_SETTLE_DELAY)
                _wl_copy(previous)
            except WaylandError:
                # Input was already delivered; restoration is best effort.
                pass
    return metadata


def click_and_type(frame: Frame, x: int, y: int, text: str, window_class: str,
                   terminal_classes: set[str], replace: bool = False,
                   press_enter: bool = False) -> TextMetadata:
    """Focus a field and paste its text in one agent action, without an implicit Return."""
    click(frame, x, y)
    if replace:
        hotkey("ctrl+a")
    return type_text(text, window_class, terminal_classes, press_enter, prefer_clipboard=True)


def scroll(scroll_y: int) -> None:
    if not scroll_y:
        return
    try:
        _ydotool(["mousemove", "-w", "--", "0", str(scroll_y)])
    except WaylandError:
        hotkey("pagedown" if scroll_y > 0 else "pageup")


def _lua_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")


def normalize_hypr_dispatch(command: str) -> str:
    """Translate common pre-0.56 dispatcher strings to the Lua dispatcher API."""
    import shlex
    raw = command.strip()
    if not raw:
        raise WaylandError("hypr_dispatch command is empty")
    if raw.startswith("hl.dsp."):
        return raw
    if raw.startswith("exec ") or raw.startswith("execr "):
        _, payload = raw.split(maxsplit=1)
        return f'hl.dsp.exec_cmd("{_lua_string(payload)}")'
    parts = shlex.split(raw)
    if parts[0] == "movecursor" and len(parts) == 3:
        try:
            x, y = int(parts[1]), int(parts[2])
        except ValueError as exc:
            raise WaylandError("movecursor coordinates must be integers") from exc
        return f"hl.dsp.cursor.move({{ x = {x}, y = {y} }})"
    return raw


def hypr_dispatch(command: str) -> None:
    _run(["hyprctl", "dispatch", normalize_hypr_dispatch(command)])


def shell(command: str) -> None:
    _run(["/bin/sh", "-c", command])


def save_debug(frame: Frame, x: int, y: int) -> Path:
    target = Path("/tmp/agent-debug")
    target.mkdir(mode=0o700, exist_ok=True)
    with Image.open(BytesIO(frame.jpeg)) as image:
        px, py = round(x * frame.width / 1000), round(y * frame.height / 1000)
        draw = ImageDraw.Draw(image)
        draw.line((px - 16, py, px + 16, py), fill="red", width=3)
        draw.line((px, py - 16, px, py + 16), fill="red", width=3)
        output = target / f"click-{int(time.time() * 1000)}.jpg"
        image.save(output, "JPEG", quality=90)
    return output
