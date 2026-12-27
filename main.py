"""Terminal entry point for the deliberately small deadeye agent loop."""
from __future__ import annotations

import argparse
import os
import re
import signal
import subprocess
import sys
import time
from collections import deque
from dataclasses import replace

from brain import Action, Brain, ModelsExhaustedError, api_error_detail
from config import Settings, load_settings
from openai import APIError
from wayland import (Frame, WaylandError, active_monitor, active_window, capture, click,
                     click_and_type, hotkey, hypr_dispatch, monitors, move_cursor, normalize_hotkey,
                     save_debug, scroll, shell, text_metadata, type_text)
from watch import ScreenChangeDetector, frame_grid

WATCH_PID_NAME = "deadeye-watch.pid"
WATCH_LOG_NAME = "deadeye-watch.log"
WATCH_INTERVAL = 0.30
WATCH_COOLDOWN = 0.40
WATCH_API_TIMEOUT = 8.0
WATCH_REASONING_EFFORT = "medium"
WATCH_DEFAULT_TASK = (
    "A new quiz screen may have appeared after the user advanced. Read the current question and visible choices, "
    "then click the best answer once. Do not type into free-response fields. "
    "If the screen is still loading or no answer is clear, return done without clicking."
)


def _watch_paths() -> tuple[str, str]:
    runtime = os.getenv("XDG_RUNTIME_DIR", "/tmp")
    return os.path.join(runtime, WATCH_PID_NAME), os.path.join(runtime, WATCH_LOG_NAME)


def _watch_should_decide(detector: ScreenChangeDetector, grid: tuple[int, ...], initial_pending: bool) -> tuple[bool, bool]:
    """Analyze the first frame immediately, then require detector debounce for later frames."""
    if initial_pending:
        if detector.baseline is None:
            detector.baseline = grid
        return True, True
    return detector.observe(grid), False


def _watch_retryable(exc: Exception) -> bool:
    # API retries and model failover are handled inside Brain; only malformed
    # JSON gets one extra same-frame repair attempt here.
    return isinstance(exc, ValueError)


def _watch_observe(detector: ScreenChangeDetector, grid: tuple[int, ...]) -> bool:
    changed = detector.observe(grid)
    if not changed and detector.changed_fraction > 0.09:
        if 0.09 <= detector.last_fraction < detector.changed_fraction:
            # Rebase a settled answer highlight, then restore sensitivity for smaller screens.
            detector.baseline = grid
        # Also restore sensitivity when the click caused no visible highlight.
        detector.changed_fraction = 0.09
    return changed


def _watch_threshold_after_action(action: Action) -> float:
    if action.action in {"click", "double_click", "right_click"}:
        return 0.25
    return 0.09


def _watch_cooldown_after_action(action: Action) -> float:
    return 0.0 if action.action == "done" else WATCH_COOLDOWN


def _watch_toggle() -> int:
    pid_path, log_path = _watch_paths()
    try:
        with open(pid_path, encoding="ascii") as stream:
            pid = int(stream.read().strip())
        if pid > 1:
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as stream:
                    cmdline = stream.read().replace(b"\0", b" ")
                if b"--watch" in cmdline and b"main.py" in cmdline:
                    os.kill(pid, signal.SIGTERM)
                    print("Watch mode stopped.")
                    return 0
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                pass
    except (FileNotFoundError, ValueError):
        pass
    with open(log_path, "wb") as log_stream:
        process = subprocess.Popen([sys.executable, "-u", os.path.abspath(__file__), "--watch"],
                                   stdin=subprocess.DEVNULL, stdout=log_stream,
                                   stderr=subprocess.STDOUT, start_new_session=True, close_fds=True,
                                   cwd=os.path.dirname(os.path.abspath(__file__)))
    with open(pid_path, "w", encoding="ascii") as stream:
        stream.write(str(process.pid))
    print("Watch mode started.")
    return 0


def _watch_loop(settings: Settings, task: str) -> int:
    try:
        brain = Brain(settings, timeout=WATCH_API_TIMEOUT)
    except Exception as exc:
        print(f"[watch] could not initialize model client ({type(exc).__name__}): {exc}", file=sys.stderr, flush=True)
        return 1
    detector = ScreenChangeDetector()
    initial_pending = True
    pending_frame: tuple[Frame, str, bool] | None = None
    pending_retries = 0
    print("Watch active: analyzing current screen, then waiting for stable changes.", flush=True)
    try:
        while True:
            try:
                window = active_window()
                window_class = str(window.get("class", ""))
                if window_class.lower() in settings.blacklist_classes:
                    time.sleep(WATCH_INTERVAL)
                    continue
                if pending_frame is None:
                    frame = capture(active_monitor(window, monitors()))
                    grid = frame_grid(frame.jpeg, detector.width, detector.height)
                    if initial_pending:
                        should_decide, initial = _watch_should_decide(detector, grid, True)
                    else:
                        should_decide, initial = _watch_observe(detector, grid), False
                    if should_decide:
                        detector.baseline = grid
                        pending_frame = (frame, window_class, initial)
                        pending_retries = 0
                        if initial:
                            print("[watch] initial screen", flush=True)
                        else:
                            print(f"[watch] stable screen change: {detector.last_fraction:.1%} of grid; "
                                  f"frame motion={detector.last_motion_fraction:.1%}", flush=True)
                if pending_frame is not None:
                    frame, window_class, initial = pending_frame
                    api_started = time.perf_counter()
                    try:
                        action = _watch_click_only(_apply_enter_policy(
                            brain.decide_with_retry(task, frame.jpeg,
                                "watch: user advanced to a stable new screen",
                                reasoning_effort=WATCH_REASONING_EFFORT, fast_failover=True), task))
                    except (APIError, ValueError) as exc:
                        api_elapsed = time.perf_counter() - api_started
                        if _watch_retryable(exc) and pending_retries < 1:
                            pending_retries += 1
                            print(f"[watch] decision failed after {api_elapsed:.2f}s ({type(exc).__name__}); "
                                  f"retrying same frame {pending_retries}/1", file=sys.stderr, flush=True)
                            time.sleep(1.0)
                            continue
                        print(f"[watch] decision failed after {api_elapsed:.2f}s; waiting for next screen: {exc}",
                              file=sys.stderr, flush=True)
                        pending_frame = None
                        initial_pending = False
                        continue
                    except ModelsExhaustedError as exc:
                        api_elapsed = time.perf_counter() - api_started
                        print(f"[watch] models unavailable after {api_elapsed:.2f}s; waiting for next screen: {exc}",
                              file=sys.stderr, flush=True)
                        pending_frame = None
                        initial_pending = False
                        continue
                    api_elapsed = time.perf_counter() - api_started
                    pending_frame = None
                    pending_retries = 0
                    initial_pending = False
                    print(f"[watch] {_action_log(action, frame, window_class, settings.terminal_classes)} "
                          f"(api={api_elapsed:.2f}s)", flush=True)
                    _execute(action, frame, window_class, settings, False, False)
                    detector.changed_fraction = _watch_threshold_after_action(action)
                    cooldown = _watch_cooldown_after_action(action)
                    if cooldown:
                        time.sleep(cooldown)
                time.sleep(WATCH_INTERVAL)
            except Exception as exc:
                print(f"[watch] step failed ({type(exc).__name__}): {exc}", file=sys.stderr, flush=True)
                # Keep a queued frame across capture/window hiccups; a failed action has
                # already cleared it before execution, so it cannot duplicate a click.
                time.sleep(1.0)
    except KeyboardInterrupt:
        return 0


def _confirm(prompt: str) -> bool:
    try:
        return input(f"{prompt} [y/N] ").strip().lower() in {"y", "yes"}
    except (EOFError, KeyboardInterrupt):
        return False


def _needs_hypr_confirmation(command: str) -> bool:
    normalized = command.strip().lower()
    return normalized.startswith(("exec ", "execr ", "exit", "hl.dsp.exec_cmd(", "hl.dsp.exec_raw(",
                                "hl.dsp.exit(", "hl.eval("))


def _task_requests_enter(task: str) -> bool:
    """Permit a final Return only for an explicit submit/send/run intent."""
    task = task.lower()
    if re.search(r"\b(?:do not|don't|never)\s+(?:press enter|submit|send|run|execute)\b", task):
        return False
    if re.search(r"\bне\s+(?:нажимай|нажимать|отправляй|отправлять|запускай|запускать|выполняй|выполнять)\b", task):
        return False
    markers = ("submit", "send", "run", "execute", "press enter", "нажми enter", "отправ", "запуст", "выполн")
    return any(marker in task for marker in markers)


def _apply_enter_policy(action: Action, task: str) -> Action:
    if action.action in {"type", "click_and_type"} and action.press_enter and not _task_requests_enter(task):
        return replace(action, press_enter=False)
    return action


def _watch_click_only(action: Action) -> Action:
    if action.action in {"type", "click_and_type"}:
        return Action(thought="watch mode is click-only", action="done")
    return action


def _action_log(action: Action, frame: Frame, window_class: str | None = None, terminal_classes: set[str] | None = None) -> str:
    if action.action in {"click", "double_click", "right_click", "move"}:
        assert action.x is not None and action.y is not None
        absolute_x, absolute_y = frame.absolute_point(action.x, action.y)
        return f"{action.action} norm=({action.x},{action.y}) screen=({absolute_x},{absolute_y}) monitor={frame.description()}"
    if action.action == "scroll":
        if action.x is not None and action.y is not None:
            absolute_x, absolute_y = frame.absolute_point(action.x, action.y)
            return f"scroll dy={action.scroll_y or 0} norm=({action.x},{action.y}) screen=({absolute_x},{absolute_y}) monitor={frame.description()}"
        return f"scroll dy={action.scroll_y or 0}"
    if action.action == "type":
        metadata = text_metadata(action.text or "", bool(action.press_enter), window_class, terminal_classes)
        return f"type len={metadata.length} lines={metadata.lines} enter={metadata.press_enter} mode={metadata.mode} sanitized={metadata.sanitized}"
    if action.action == "click_and_type":
        assert action.x is not None and action.y is not None
        absolute_x, absolute_y = frame.absolute_point(action.x, action.y)
        metadata = text_metadata(action.text or "", bool(action.press_enter), window_class, terminal_classes, True)
        return (f"click_and_type norm=({action.x},{action.y}) screen=({absolute_x},{absolute_y}) "
                f"monitor={frame.description()} replace={bool(action.replace)} len={metadata.length} "
                f"lines={metadata.lines} enter={metadata.press_enter} mode={metadata.mode} sanitized={metadata.sanitized}")
    if action.action == "hotkey":
        normalized = normalize_hotkey(action.keys or "")
        return f"hotkey raw={action.keys!r} normalized={'+'.join(normalized)}"
    if action.action == "hypr_dispatch":
        return f"hypr_dispatch command={action.command!r}"
    if action.action == "shell":
        return "shell command requires confirmation"
    return action.action


def _same_action(previous: Action | None, current: Action, frame: Frame) -> bool:
    if previous is None or previous.action != current.action:
        return False
    if current.action in {"click", "double_click", "right_click", "move", "click_and_type"}:
        if None in (previous.x, previous.y, current.x, current.y):
            return False
        old_x, old_y = frame.absolute_point(previous.x, previous.y)
        new_x, new_y = frame.absolute_point(current.x, current.y)
        return abs(old_x - new_x) <= 6 and abs(old_y - new_y) <= 6
    if current.action == "hotkey":
        return normalize_hotkey(previous.keys or "") == normalize_hotkey(current.keys or "")
    if current.action == "scroll":
        return previous.scroll_y == current.scroll_y and previous.x == current.x and previous.y == current.y
    if current.action in {"type", "click_and_type"}:
        return previous.text == current.text and previous.press_enter == current.press_enter
    return previous.command == current.command and previous.message == current.message


def _is_ab_cycle(recent: deque[Action], current: Action, frame: Frame, pairs: int) -> bool:
    need = pairs * 2 - 1
    if len(recent) < need:
        return False
    seq = [*list(recent)[-need:], current]
    first, second = seq[0], seq[1]
    if _same_action(first, second, frame):
        return False
    return all(_same_action(item, first if i % 2 == 0 else second, frame) for i, item in enumerate(seq))


def _execute(action: Action, frame: Frame, window_class: str, settings: Settings, dry_run: bool, debug: bool) -> None:
    if dry_run:
        if action.action == "hypr_dispatch" and _needs_hypr_confirmation(action.command or ""):
            print(f"[dry-run] Skipped hyprctl dispatch {action.command!r}; it would require confirmation.")
        elif action.action == "shell":
            print("[dry-run] Skipped shell command; it would require confirmation.")
        else:
            print(f"[dry-run] Skipped planned {action.action}.")
        return
    if action.action in {"click", "double_click", "right_click"}:
        assert action.x is not None and action.y is not None
        if debug:
            print(f"debug frame: {save_debug(frame, action.x, action.y)}")
        button = {"click": "left", "double_click": "left", "right_click": "right"}[action.action]
        click(frame, action.x, action.y, button, 2 if action.action == "double_click" else 1)
    elif action.action == "move":
        assert action.x is not None and action.y is not None
        move_cursor(frame, action.x, action.y)
    elif action.action == "type":
        type_text(action.text or "", window_class, settings.terminal_classes, bool(action.press_enter))
    elif action.action == "click_and_type":
        assert action.x is not None and action.y is not None
        if debug:
            print(f"debug frame: {save_debug(frame, action.x, action.y)}")
        click_and_type(frame, action.x, action.y, action.text or "", window_class,
                       settings.terminal_classes, bool(action.replace), bool(action.press_enter))
    elif action.action == "hotkey":
        hotkey(action.keys or "")
    elif action.action == "scroll":
        if action.x is not None and action.y is not None:
            move_cursor(frame, action.x, action.y)
        scroll(action.scroll_y or 0)
    elif action.action == "hypr_dispatch":
        command = action.command or ""
        if _needs_hypr_confirmation(command) and not _confirm(f"Allow hyprctl dispatch {command!r}?"):
            print("Denied.")
        else:
            hypr_dispatch(command)
    elif action.action == "shell":
        command = action.command or ""
        if _confirm("Allow shell command?"):
            shell(command)


def main() -> int:
    parser = argparse.ArgumentParser(description="Minimal Hyprland visual computer-use agent")
    parser.add_argument("--task", help="task to perform; omit for an interactive prompt")
    parser.add_argument("--dry-run", action="store_true", help="plan and print actions without input")
    parser.add_argument("--debug", action="store_true", help="write click-marked frames to /tmp/agent-debug")
    parser.add_argument("--once", action="store_true", help="Exit right after the first executed action")
    parser.add_argument("--model", help="override SKYDIVE_MODEL for this invocation; configured fallbacks still apply")
    parser.add_argument("--watch-toggle", action="store_true", help="toggle the background screen observer")
    parser.add_argument("--watch", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.watch_toggle:
        return _watch_toggle()
    task = args.task or (WATCH_DEFAULT_TASK if args.watch else input("Task: ").strip())
    if not task:
        print("No task supplied.", file=sys.stderr)
        return 2
    try:
        settings = load_settings()
    except RuntimeError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    if args.model:
        settings = replace(settings, model=args.model)
    os.environ.setdefault("YDOTOOL_SOCKET", settings.ydotool_socket)
    if args.watch:
        return _watch_loop(settings, task or WATCH_DEFAULT_TASK)
    brain, history = Brain(settings), deque(maxlen=10)
    previous_action: Action | None = None
    repeat_count = 0
    recent_actions: deque[Action] = deque(maxlen=6)
    cycle_warned = False
    try:
        for step in range(1, settings.max_steps + 1):
            window = active_window()
            window_class = str(window.get("class", ""))
            if window_class.lower() in settings.blacklist_classes:
                if args.dry_run:
                    print(f"[dry-run] Password-manager window ({window_class}) is active; capture skipped.")
                    return 0
                input(f"Password-manager window ({window_class}) is active. Switch away, then press Enter to continue.")
                continue
            _t0 = time.perf_counter()
            frame = capture(active_monitor(window, monitors()))
            _t1 = time.perf_counter()
            action = _apply_enter_policy(brain.decide_with_retry(task, frame.jpeg, "\n".join(history)), task)
            _t2 = time.perf_counter()
            plan = _action_log(action, frame, window_class, settings.terminal_classes)
            print(f"[{step}/{settings.max_steps}] {plan}  (cap={_t1-_t0:.2f}s api={_t2-_t1:.2f}s)")
            if action.action == "done":
                print(action.message or "Task completed.")
                return 0
            if action.action == "ask_user":
                msg = action.message or "User input required."
                if args.dry_run:
                    print(f"[dry-run] User input would be requested: {msg}")
                    return 0
                if not sys.stdin.isatty():
                    print(f"Stopped: user input required without TTY: {msg}", file=sys.stderr)
                    return 1
                try:
                    input(msg + " Press Enter to continue, or Ctrl+C to stop. ")
                except EOFError:
                    print(f"Stopped: EOF while waiting for user input: {msg}", file=sys.stderr)
                    return 1
                history.append("ask_user")
                continue
            repeat_count = repeat_count + 1 if _same_action(previous_action, action, frame) else 1
            if repeat_count >= 6:
                print("Stopped: essentially identical action repeated 6 times; check focus, coordinates, or strategy.", file=sys.stderr)
                return 1
            warning = ""
            if repeat_count == 3:
                warning = "WARNING: action repeated 3 times; verify coordinates/focus or change strategy instead of repeating it."
                print(warning, file=sys.stderr)
            if _is_ab_cycle(recent_actions, action, frame, 3):
                print("Stopped: alternating A/B actions repeated 3 times; check focus, text delivery, or strategy.", file=sys.stderr)
                return 1
            if _is_ab_cycle(recent_actions, action, frame, 2):
                if not cycle_warned and not warning:
                    warning = "WARNING: alternating A/B action cycle detected; inspect the screen and change strategy instead of looping."
                    print(warning, file=sys.stderr)
                cycle_warned = True
            else:
                cycle_warned = False
            _execute(action, frame, window_class, settings, args.dry_run, args.debug)
            if getattr(args, "once", False):
                return 0
            history.append(plan)
            if warning:
                history.append(warning)
            previous_action = action
            recent_actions.append(action)
            time.sleep(settings.step_delay)
    except KeyboardInterrupt:
        print("\nStopped by user.")
        return 130
    except APIError as exc:
        detail = api_error_detail(exc)
        if is_permanent_api_error(exc):
            print(f"API request failed ({getattr(exc, 'status_code', 'permanent')}): {detail}", file=sys.stderr)
        else:
            print(f"API request failed after retries: {detail}", file=sys.stderr)
        return 1
    except (WaylandError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Stopped after MAX_STEPS={settings.max_steps}.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
