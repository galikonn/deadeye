"""Small, explicit configuration surface for deadeye."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv


def _csv(name: str, default: str) -> set[str]:
    return {item.strip().lower() for item in os.getenv(name, default).split(",") if item.strip()}


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str | None
    model: str
    fallback_models: tuple[str, ...] = ()
    max_steps: int = 30
    step_delay: float = 1.0
    ydotool_socket: str = ""
    blacklist_classes: set[str] = field(default_factory=set)
    terminal_classes: set[str] = field(default_factory=set)


def load_settings() -> Settings:
    load_dotenv()
    api_key = os.getenv("OPENAI_API_KEY", "")
    model = os.getenv("SKYDIVE_MODEL", "")
    if not api_key or not model:
        raise RuntimeError("Set OPENAI_API_KEY and SKYDIVE_MODEL in .env")
    try:
        max_steps = int(os.getenv("MAX_STEPS", "30"))
        step_delay = float(os.getenv("STEP_DELAY", "1.0"))
    except ValueError as exc:
        raise RuntimeError("MAX_STEPS must be an integer and STEP_DELAY a number") from exc
    if max_steps < 1 or step_delay < 0:
        raise RuntimeError("MAX_STEPS must be positive and STEP_DELAY cannot be negative")
    runtime_dir = os.getenv("XDG_RUNTIME_DIR", "")
    default_socket = os.path.join(runtime_dir, ".ydotool_socket") if runtime_dir else "/tmp/.ydotool_socket"
    return Settings(
        api_key=api_key,
        base_url=os.getenv("OPENAI_BASE_URL") or None,
        model=model,
        fallback_models=tuple(item.strip() for item in os.getenv("FALLBACK_MODELS", "").split(",") if item.strip()),
        max_steps=max_steps,
        step_delay=step_delay,
        ydotool_socket=os.getenv("YDOTOOL_SOCKET") or default_socket,
        blacklist_classes=_csv("BLACKLIST_CLASSES", "keepassxc,bitwarden,1password"),
        terminal_classes=_csv("TERMINAL_CLASSES", "kitty,alacritty,foot,wezterm,org.wezfurlong.wezterm,ghostty,com.mitchellh.ghostty,konsole,terminator,urxvt,xterm"),
    )
