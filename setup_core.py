"""Headless, testable installer logic for deadeye."""
from __future__ import annotations

import os
import json
import re
import shlex
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

ENV_KEYS = ("OPENAI_API_KEY", "OPENAI_BASE_URL", "SKYDIVE_MODEL", "FALLBACK_MODELS")
DEFAULT_FAST_MODEL = "gemini-3.1-flash-lite"
DEFAULT_CODE_MODEL = "gemini-3-flash-preview"
BLOCK_BEGIN = "deadeye setup begin"
BLOCK_END = "deadeye setup end"

TRANSLATIONS = {
    "ru": {"title": "Мастер установки deadeye", "language": "Язык", "api": "API и модели", "binds": "Бинды", "system": "Система и установка", "next": "Далее", "back": "Назад", "install": "Установить", "dry_run": "Только предпросмотр", "key": "API-ключ", "key_set": "ключ уже задан", "show": "Показать", "hide": "Скрыть", "fast": "Быстрая модель", "code": "Модель кода/форм", "base_url": "Base URL (необязательно)", "write": "Записать обёртки и обновить бинды", "reload": "Перезагрузить Hyprland", "done": "Готово", "missing": "Недостающие пакеты", "preview": "Предпросмотр", "conflict": "Конфликт бинда", "venv": "Создать .venv и установить зависимости"},
    "en": {"title": "deadeye setup wizard", "language": "Language", "api": "API and models", "binds": "Bindings", "system": "System and install", "next": "Next", "back": "Back", "install": "Install", "dry_run": "Preview only", "key": "API key", "key_set": "key already set", "show": "Show", "hide": "Hide", "fast": "Fast model", "code": "Code/forms model", "base_url": "Base URL (optional)", "write": "Write wrappers and update Hyprland bindings", "reload": "Reload Hyprland", "done": "Done", "missing": "Missing packages", "preview": "Preview", "conflict": "Binding conflict", "venv": "Create .venv and install dependencies"},
}


@dataclass(frozen=True)
class Bindings:
    once: str = "SUPER+SHIFT+D"
    code: str = "SUPER+SHIFT+C"
    stop: str = "SUPER+SHIFT+X"
    watch: str = "SUPER+SHIFT+W"


@dataclass(frozen=True)
class ConfigTarget:
    path: Path
    kind: str  # lua or conf


def translation(language: str) -> dict[str, str]:
    return TRANSLATIONS.get(language, TRANSLATIONS["en"])


def validate_translations() -> bool:
    key_sets = {frozenset(values) for values in TRANSLATIONS.values()}
    return len(key_sets) == 1


def read_env_values(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    result: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if match:
            result[match.group(1)] = match.group(2)
    return result


def merge_env(existing: str, updates: dict[str, str | None]) -> str:
    """Replace only explicitly nonempty managed values; preserve every other line."""
    lines = existing.splitlines()
    seen: set[str] = set()
    output: list[str] = []
    for line in lines:
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=", line)
        key = match.group(1) if match else ""
        value = updates.get(key)
        if key in ENV_KEYS and value:
            output.append(f"{key}={value}")
            seen.add(key)
        else:
            output.append(line)
    for key in ENV_KEYS:
        value = updates.get(key)
        if value and key not in seen and key not in {line.split("=", 1)[0] for line in lines if "=" in line}:
            output.append(f"{key}={value}")
    return "\n".join(output).rstrip("\n") + "\n"


def write_env(path: Path, updates: dict[str, str | None], dry_run: bool = False) -> str:
    merged = merge_env(path.read_text(encoding="utf-8") if path.exists() else "", updates)
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(merged, encoding="utf-8")
        os.chmod(path, 0o600)
    return "Updated .env (API key redacted)"


def normalize_hotkey(value: str) -> str:
    parts = [part.strip().upper() for part in value.replace(" ", "").split("+") if part.strip()]
    if len(parts) < 2 or not parts[-1]:
        raise ValueError("Hotkey must include modifiers and a key")
    return "+".join(parts)


def validate_bindings(bindings: Bindings) -> Bindings:
    normalized = Bindings(*(normalize_hotkey(value) for value in
                            (bindings.once, bindings.code, bindings.stop, bindings.watch)))
    if len({normalized.once, normalized.code, normalized.stop, normalized.watch}) != 4:
        raise ValueError("Deadeye hotkeys must be unique")
    return normalized


def _lua_key(hotkey: str) -> str:
    return " + ".join(hotkey.split("+"))


def detect_hypr_config(home: Path) -> ConfigTarget:
    root = home / ".config" / "hypr"
    candidates = (root / "config" / "keybinds.lua", root / "hyprland.lua", root / "hyprland.conf")
    for path in candidates:
        if path.exists():
            text = path.read_text(encoding="utf-8")
            return ConfigTarget(path, "lua" if path.suffix == ".lua" or "hl.bind" in text else "conf")
    return ConfigTarget(root / "hyprland.conf", "conf")


def wrapper_contents(project_dir: Path, language: str, fast_model: str, code_model: str) -> dict[str, str]:
    project = shlex.quote(str(project_dir))
    tasks = {
        "ru": ("Прочитай вопрос на экране и кликни по правильному варианту ответа", "Проанализируй видимое поле кода или форму и заполни его корректно через click_and_type. Не отправляй форму и не нажимай Enter без явного требования."),
        "en": ("Read the question on screen and click the correct answer", "Analyze the visible code field or form and fill it correctly with click_and_type. Do not submit or press Enter unless explicitly requested."),
    }
    once_task, code_task = tasks.get(language, tasks["en"])
    common = """#!/usr/bin/env bash
set -u
umask 077

PROJECT_DIR={project}
RUNTIME_DIR="${{XDG_RUNTIME_DIR:-/tmp}}"
LOG_FILE="$RUNTIME_DIR/{log}"
LOCK_FILE="$RUNTIME_DIR/deadeye-once.lock"
PID_FILE="$RUNTIME_DIR/deadeye-once.pid"
TASK="${{1:-{task}}}"

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  exit 0
fi
cd "$PROJECT_DIR" || exit 1
"$PROJECT_DIR/.venv/bin/python" -u "$PROJECT_DIR/main.py" --once --model {model} --task "$TASK" </dev/null >"$LOG_FILE" 2>&1 9>&- &
child_pid=$!
echo "$child_pid" >"$PID_FILE"
trap 'rm -f "$PID_FILE"' EXIT
wait "$child_pid"
rc=$?
if [ "$rc" -eq 143 ] || [ "$rc" -eq 137 ]; then
  exit "$rc"
fi
exit "$rc"
"""
    stop = """#!/usr/bin/env bash
set -u

RUNTIME_DIR="${XDG_RUNTIME_DIR:-/tmp}"
PID_FILE="$RUNTIME_DIR/deadeye-once.pid"
if [ -f "$PID_FILE" ]; then
  pid="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && grep -qa 'deadeye/main\\.py' "/proc/$pid/cmdline" 2>/dev/null; then
    kill -TERM "$pid" 2>/dev/null || true
    sleep 0.2
    kill -KILL "$pid" 2>/dev/null || true
  fi
  rm -f "$PID_FILE"
fi
if pkill -TERM -f '[d]eadeye/main\\.py' 2>/dev/null; then
  sleep 0.2
  pkill -KILL -f '[d]eadeye/main\\.py' 2>/dev/null || true
fi
"""
    watch = f"""#!/usr/bin/env bash
set -u
umask 077

PROJECT_DIR={project}
RUNTIME_DIR="${{XDG_RUNTIME_DIR:-/tmp}}"
LOG_FILE="$RUNTIME_DIR/deadeye-watch-toggle.log"
cd "$PROJECT_DIR" || exit 1
"$PROJECT_DIR/.venv/bin/python" -u "$PROJECT_DIR/main.py" --watch-toggle >>"$LOG_FILE" 2>&1
"""
    return {
        "deadeye-once": common.format(project=project, log="deadeye-once.log", task=once_task, model=shlex.quote(fast_model)),
        "deadeye-code": common.format(project=project, log="deadeye-code.log", task=code_task, model=shlex.quote(code_model)),
        "deadeye-stop": stop,
        "deadeye-watch": watch,
    }


def binding_block(target: ConfigTarget, bindings: Bindings, bin_dir: Path) -> str:
    bindings = validate_bindings(bindings)
    paths = {"once": bin_dir / "deadeye-once", "code": bin_dir / "deadeye-code",
             "stop": bin_dir / "deadeye-stop", "watch": bin_dir / "deadeye-watch"}
    values = ((bindings.once, paths["once"]), (bindings.code, paths["code"]),
              (bindings.stop, paths["stop"]), (bindings.watch, paths["watch"]))
    if target.kind == "lua":
        rows = [f'hl.bind("{_lua_key(key)}", hl.dsp.exec_cmd({json.dumps(shlex.quote(str(path)))}))'
                for key, path in values]
        return "\n".join([f"-- {BLOCK_BEGIN}", *rows, f"-- {BLOCK_END}", ""])
    rows = [f"bind = {key.replace('+', ' ')}, exec, {shlex.quote(str(path))}" for key, path in values]
    return "\n".join([f"# {BLOCK_BEGIN}", *rows, f"# {BLOCK_END}", ""])


def _without_deadeye_block(text: str) -> str:
    lines: list[str] = []
    in_block = False
    for line in text.splitlines():
        if BLOCK_BEGIN in line:
            in_block = True
            continue
        if in_block:
            if BLOCK_END in line:
                in_block = False
            continue
        if not re.search(r"deadeye-(once|code|stop|watch)", line):
            lines.append(line)
    return "\n".join(lines).rstrip() + ("\n" if lines else "")


def find_binding_conflicts(text: str, target: ConfigTarget, bindings: Bindings) -> list[str]:
    cleaned = _without_deadeye_block(text)
    conflicts: list[str] = []
    for hotkey in validate_bindings(bindings).__dict__.values():
        if target.kind == "lua":
            pattern = re.escape(f'hl.bind("{_lua_key(hotkey)}"')
        else:
            pattern = rf"(?m)^\s*bind\s*=\s*{re.escape(hotkey.replace('+', ' '))}\s*,"
        if re.search(pattern, cleaned):
            conflicts.append(hotkey)
    return conflicts


def update_hypr_config(target: ConfigTarget, bindings: Bindings, bin_dir: Path, dry_run: bool = False) -> str:
    original = target.path.read_text(encoding="utf-8") if target.path.exists() else ""
    conflicts = find_binding_conflicts(original, target, bindings)
    if conflicts:
        raise ValueError("Binding conflicts: " + ", ".join(conflicts))
    updated = _without_deadeye_block(original)
    if updated and not updated.endswith("\n"):
        updated += "\n"
    updated += binding_block(target, bindings, bin_dir)
    if not dry_run:
        target.path.parent.mkdir(parents=True, exist_ok=True)
        if target.path.exists():
            target.path.with_suffix(target.path.suffix + ".bak").write_text(original, encoding="utf-8")
        target.path.write_text(updated, encoding="utf-8")
    return updated


def write_wrappers(bin_dir: Path, project_dir: Path, language: str, fast_model: str, code_model: str,
                   dry_run: bool = False) -> list[Path]:
    contents = wrapper_contents(project_dir, language, fast_model, code_model)
    paths = [bin_dir / name for name in contents]
    if not dry_run:
        bin_dir.mkdir(parents=True, exist_ok=True)
        for name, content in contents.items():
            path = bin_dir / name
            path.write_text(content, encoding="utf-8")
            os.chmod(path, stat.S_IRWXU)
    return paths


PACKAGE_COMMANDS = {"python3": "python", "grim": "grim", "wl-copy": "wl-clipboard", "wl-paste": "wl-clipboard", "wtype": "wtype", "ydotool": "ydotool", "flock": "util-linux", "hyprctl": "hyprland", "luac": "lua"}


def missing_system_tools() -> list[str]:
    return [name for name in PACKAGE_COMMANDS if shutil.which(name) is None]


def pacman_command(missing: Iterable[str]) -> str:
    packages = list(dict.fromkeys(PACKAGE_COMMANDS[item] for item in missing if item in PACKAGE_COMMANDS))
    return "sudo pacman -S --needed " + " ".join(packages) if packages else "All required packages are present"
