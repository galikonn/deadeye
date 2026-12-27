"""Offline regression tests: no Wayland session, network, or model quota needed."""
from __future__ import annotations

import contextlib
import base64
import io
import subprocess
import sys
import types
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import Mock, patch


def _install_fallback_modules() -> None:
    try:
        import dotenv  # noqa: F401
    except ModuleNotFoundError:
        dotenv = types.ModuleType("dotenv")
        dotenv.load_dotenv = lambda: False
        sys.modules["dotenv"] = dotenv
    try:
        import openai  # noqa: F401
    except ModuleNotFoundError:
        openai = types.ModuleType("openai")
        class APIError(Exception): pass
        class APIConnectionError(APIError): pass
        class APIStatusError(APIError): pass
        class APITimeoutError(APIError): pass
        class InternalServerError(APIStatusError): pass
        class RateLimitError(APIStatusError): pass
        class OpenAI: pass
        for name in ("APIError", "APIConnectionError", "APIStatusError", "APITimeoutError", "InternalServerError", "RateLimitError", "OpenAI"):
            setattr(openai, name, locals()[name])
        sys.modules["openai"] = openai
    try:
        import PIL  # noqa: F401
    except ModuleNotFoundError:
        pil = types.ModuleType("PIL")
        pil.Image = SimpleNamespace()
        pil.ImageDraw = SimpleNamespace()
        sys.modules["PIL"] = pil


_install_fallback_modules()

import brain
import main
import wayland
from brain import Action, Brain, ModelsExhaustedError
from config import Settings


class FakeAPIError(Exception):
    def __init__(self, status_code: int, body: object | None = None) -> None:
        self.status_code, self.body = status_code, body
        self.message = None
        super().__init__(f"Error code: {status_code}")


def settings(*, model: str = "primary", fallback: tuple[str, ...] = ("fallback",)) -> Settings:
    return Settings(api_key="not-a-key", base_url=None, model=model, fallback_models=fallback,
                    terminal_classes={"kitty", "org.wezfurlong.wezterm"})


class WaylandTests(unittest.TestCase):
    def frame(self, **monitor: object) -> wayland.Frame:
        values = {"name": "eDP-1", "width": 1920, "height": 1080, "scale": 1, "transform": 0, "x": 0, "y": 0}
        values.update(monitor)
        return wayland.Frame(b"jpeg", 1920, 1080, values)

    def test_subprocess_diagnostics_stderr_then_stdout_without_text(self) -> None:
        with patch.object(wayland.subprocess, "run", side_effect=subprocess.CalledProcessError(7, ["hyprctl"], output=b"stdout", stderr=b"stderr")):
            with self.assertRaisesRegex(wayland.WaylandError, r"hyprctl dispatch; rc=7.*stderr"):
                wayland._run(["hyprctl", "dispatch", "bad"])
        with patch.object(wayland.subprocess, "run", side_effect=subprocess.CalledProcessError(7, ["hyprctl"], output=b"stdout-only", stderr=b"")):
            with self.assertRaisesRegex(wayland.WaylandError, "stdout-only"):
                wayland._run(["hyprctl", "dispatch", "bad"])

    def test_coordinates_scale_offset_rotation_and_clamp(self) -> None:
        self.assertEqual(self.frame().absolute_point(750, 750), (1440, 810))
        self.assertEqual(self.frame().absolute_point(-4, 1004), (0, 1079))
        self.assertEqual(self.frame(scale=1.5, x=1920, y=-100).absolute_point(750, 750), (2880, 440))
        self.assertEqual(self.frame(width=3840, height=2160, scale=2).absolute_point(750, 750), (1440, 810))
        self.assertEqual(self.frame(transform=1).absolute_point(750, 750), (810, 1440))

    def test_click_lua_dispatch_and_ydotool_error(self) -> None:
        calls: list[list[str]] = []
        with patch.object(wayland, "_run", side_effect=lambda args, **_kwargs: calls.append(args)), \
             patch.object(wayland, "_ydotool") as ydotool, patch.object(wayland.time, "sleep"):
            wayland.click(self.frame(), 800, 400)
        self.assertEqual(calls, [["hyprctl", "dispatch", "hl.dsp.cursor.move({ x = 1536, y = 432 })"]])
        ydotool.assert_called_once_with(["click", "0xC0"])
        with patch.object(wayland, "move_cursor"), patch.object(wayland, "_ydotool", side_effect=wayland.WaylandError("ydotool click failed")):
            with self.assertRaisesRegex(wayland.WaylandError, "ydotool"):
                wayland.click(self.frame(), 1, 1)

    def test_hypr_dispatch_normalization_and_lua_escaping(self) -> None:
        calls: list[list[str]] = []
        with patch.object(wayland, "_run", side_effect=lambda args, **_kwargs: calls.append(args)):
            wayland.hypr_dispatch("exec kitty")
            wayland.hypr_dispatch("movecursor 10 20")
            wayland.hypr_dispatch("hl.dsp.cursor.move({ x = 10, y = 20 })")
        self.assertEqual(calls[0], ["hyprctl", "dispatch", 'hl.dsp.exec_cmd("kitty")'])
        self.assertEqual(calls[1], ["hyprctl", "dispatch", "hl.dsp.cursor.move({ x = 10, y = 20 })"])
        self.assertEqual(calls[2], ["hyprctl", "dispatch", "hl.dsp.cursor.move({ x = 10, y = 20 })"])
        self.assertEqual(wayland.normalize_hypr_dispatch('exec say "hi" \\ path\nline\rreturn'),
                         'hl.dsp.exec_cmd("say \\"hi\\" \\\\ path\\nline\\rreturn")')

    def test_wl_copy_uses_devnull_input_and_keeps_data_private(self) -> None:
        captured: list[tuple[tuple[object, ...], dict[str, object]]] = []
        with patch.object(wayland.subprocess, "run", side_effect=lambda *args, **kwargs: captured.append((args, kwargs)) or SimpleNamespace(returncode=0)):
            wayland._wl_copy(b"-private")
        args, kwargs = captured[0]
        self.assertEqual(args, (["wl-copy", "--"],))
        self.assertEqual(kwargs["input"], b"-private")
        self.assertIs(kwargs["stdout"], subprocess.DEVNULL)
        self.assertIs(kwargs["stderr"], subprocess.DEVNULL)
        self.assertNotIn("capture_output", kwargs)
        secret = b"-private"
        with patch.object(wayland.subprocess, "run", side_effect=subprocess.CalledProcessError(9, ["wl-copy"], stderr=secret)):
            with self.assertRaises(wayland.WaylandError) as error:
                wayland._wl_copy(secret)
        self.assertNotIn(secret.decode(), str(error.exception))
        with patch.object(wayland.subprocess, "run", side_effect=subprocess.TimeoutExpired("wl-copy", 10, output=secret)):
            with self.assertRaises(wayland.WaylandError) as error:
                wayland._wl_copy(secret)
        self.assertNotIn(secret.decode(), str(error.exception))

    def test_type_text_ascii_unicode_sanitization_and_returns(self) -> None:
        runs: list[list[str]] = []
        with patch.object(wayland, "_run", side_effect=lambda args, **_kwargs: runs.append(args)), \
             patch.object(wayland, "_wl_copy") as copy, patch.object(wayland, "hotkey") as key, \
             patch.object(wayland.time, "sleep"), patch.object(wayland, "_previous_clipboard", return_value=b"old"):
            metadata = wayland.type_text("echo ok", "kitty", {"kitty"}, True)
            self.assertEqual(runs, [["wtype", "--", "echo ok"]])
            copy.assert_not_called()
            self.assertEqual(key.call_args_list[-1].args, ("Return",))
            runs.clear(); key.reset_mock(); copy.reset_mock()
            metadata = wayland.type_text("Привет\r\x1b\x01\nмир\x85\n", "kitty", {"kitty"}, True)
        self.assertTrue(metadata.sanitized)
        copied = [call.args[0] for call in copy.call_args_list]
        self.assertEqual(copied[:2], ["Привет".encode(), "мир".encode()])
        self.assertEqual(copied[-1], b"old")
        self.assertTrue(all(b"\n" not in value and b"\r" not in value for value in copied))
        self.assertEqual([call.args[0] for call in key.call_args_list], ["ctrl+shift+v", "Return", "ctrl+shift+v", "Return"])

    def test_type_text_gui_uses_ctrl_v(self) -> None:
        with patch.object(wayland, "_wl_copy"), patch.object(wayland, "hotkey") as key, \
             patch.object(wayland.time, "sleep"), patch.object(wayland, "_previous_clipboard", return_value=None):
            wayland.type_text("кириллица", "firefox", {"kitty"})
        key.assert_called_once_with("ctrl+v")

    def test_type_text_gui_multiline_pastes_one_block(self) -> None:
        code = "int main() {\r\n    return 0;\n}"
        with patch.object(wayland, "_wl_copy") as copy, patch.object(wayland, "hotkey") as key, \
             patch.object(wayland.time, "sleep"), patch.object(wayland, "_previous_clipboard", return_value=b"old"):
            metadata = wayland.type_text(code, "firefox", {"kitty"})
        self.assertTrue(metadata.sanitized)
        self.assertEqual(metadata.lines, 3)
        self.assertEqual([call.args[0] for call in copy.call_args_list],
                         [b"int main() {\n    return 0;\n}", b"old"])
        key.assert_called_once_with("ctrl+v")

    def test_click_and_type_focuses_replaces_and_forces_clipboard(self) -> None:
        frame = self.frame()
        with patch.object(wayland, "click") as click, patch.object(wayland, "hotkey") as key, \
             patch.object(wayland, "type_text", return_value=wayland.TextMetadata(3, 1, False, "clipboard", False)) as typed:
            result = wayland.click_and_type(frame, 400, 600, "x=1", "kitty", {"kitty"}, replace=True)
        click.assert_called_once_with(frame, 400, 600)
        key.assert_called_once_with("ctrl+a")
        typed.assert_called_once_with("x=1", "kitty", {"kitty"}, False, prefer_clipboard=True)
        self.assertEqual(result.mode, "clipboard")

    def test_use_wtype_is_terminal_safe_ascii_only(self) -> None:
        self.assertTrue(wayland._use_wtype("echo ok", "kitty", {"kitty"}))
        self.assertFalse(wayland._use_wtype("echo $HOME", "kitty", {"kitty"}))
        self.assertFalse(wayland._use_wtype("hello", "firefox", {"kitty"}))
        self.assertFalse(wayland._use_wtype("привет", "kitty", {"kitty"}))

    def test_hotkey_normalization_and_unknown_key(self) -> None:
        calls: list[list[str]] = []
        with patch.object(wayland, "_run", side_effect=lambda args, **_kwargs: calls.append(args)):
            self.assertEqual(wayland.hotkey("Enter"), ("Return",))
            self.assertEqual(wayland.hotkey("esc"), ("Escape",))
            self.assertEqual(wayland.hotkey(["ctrl", "c"]), ("ctrl", "c"))
            self.assertEqual(wayland.hotkey(["ctrl", "shift", "v"]), ("ctrl", "shift", "v"))
            self.assertEqual(wayland.hotkey(["super", "Enter"]), ("logo", "Return"))
        self.assertEqual(calls[0], ["wtype", "-k", "Return"])
        self.assertEqual(calls[2], ["wtype", "-M", "ctrl", "-k", "c", "-m", "ctrl"])
        self.assertEqual(calls[4], ["wtype", "-M", "logo", "-k", "Return", "-m", "logo"])
        with self.assertRaises(wayland.WaylandError):
            wayland.hotkey("not-a-real-key")


class BrainTests(unittest.TestCase):
    def planner(self, configured: Settings) -> Brain:
        planner = object.__new__(Brain)
        planner.settings = configured
        planner._exhausted_models = set()
        planner._working_model = None
        return planner

    def test_hard_429_skips_alias_sticky_working_model_and_all_exhausted(self) -> None:
        planner = self.planner(settings(fallback=("gemini-3.8-flash", "fallback")))
        hard = FakeAPIError(429, {"error": {"message": "RESOURCE_EXHAUSTED GenerateRequestsPerDay", "details": [{"retryDelay": "56292.5s", "quotaDimensions": {"model": "gemini-3.8-flash"}}]}})
        calls: list[str] = []
        def decide(*_args: object, model: str | None = None, **_kwargs: object) -> Action:
            calls.append(model or "")
            if model == "primary":
                raise hard
            return Action(thought="ok", action="done")
        planner.decide = decide  # type: ignore[method-assign]
        with patch.object(brain, "_API_ERRORS", (FakeAPIError,)):
            self.assertEqual(planner.decide_with_retry("t", b"x", "").action, "done")
            self.assertEqual(calls, ["primary", "fallback"])
            self.assertIn("primary", planner._exhausted_models)
            self.assertIn("gemini-3.8-flash", planner._exhausted_models)
            calls.clear()
            planner.decide_with_retry("t", b"x", "")
        self.assertEqual(calls, ["fallback"])
        exhausted = self.planner(settings(fallback=()))
        exhausted.decide = Mock(side_effect=hard)  # type: ignore[method-assign]
        with patch.object(brain, "_API_ERRORS", (FakeAPIError,)):
            with self.assertRaises(ModelsExhaustedError):
                exhausted.decide_with_retry("t", b"x", "")

    def test_temporary_and_short_429_retry(self) -> None:
        for error in (FakeAPIError(503, {"error": {"message": "overloaded"}}),
                      FakeAPIError(429, {"error": {"message": "RESOURCE_EXHAUSTED", "retryDelay": "30s"}})):
            planner = self.planner(settings())
            planner.decide = Mock(side_effect=[error, Action(thought="ok", action="done")])  # type: ignore[method-assign]
            with patch.object(brain, "_API_ERRORS", (FakeAPIError,)), patch.object(brain.time, "sleep") as sleep:
                self.assertEqual(planner.decide_with_retry("t", b"x", "").action, "done")
            self.assertEqual(planner.decide.call_count, 2)
            self.assertTrue(sleep.called)

    def test_long_429_switches_to_fallback_without_sleep(self) -> None:
        planner = self.planner(settings())
        slow = FakeAPIError(429, {"error": {"message": "temporary quota", "retryDelay": "31s"}})
        calls: list[str] = []
        def decide(*_args: object, model: str | None = None, **_kwargs: object) -> Action:
            calls.append(model or "")
            if model == "primary":
                raise slow
            return Action(thought="ok", action="done")
        planner.decide = decide  # type: ignore[method-assign]
        with patch.object(brain, "_API_ERRORS", (FakeAPIError,)), patch.object(brain.time, "sleep") as sleep:
            self.assertEqual(planner.decide_with_retry("t", b"x", "").action, "done")
        self.assertEqual(calls, ["primary", "fallback"])
        sleep.assert_not_called()

    def test_permanent_errors_do_not_retry_or_fallback_and_404_does(self) -> None:
        for code in (400, 401, 403):
            planner = self.planner(settings())
            planner.decide = Mock(side_effect=FakeAPIError(code, {"error": {"message": "permanent"}}))  # type: ignore[method-assign]
            with patch.object(brain, "_API_ERRORS", (FakeAPIError,)):
                with self.assertRaises(FakeAPIError):
                    planner.decide_with_retry("t", b"x", "")
            self.assertEqual(planner.decide.call_count, 1)
        planner = self.planner(settings())
        planner.decide = Mock(side_effect=[FakeAPIError(404, {"error": {"message": "model unavailable"}}), Action(thought="ok", action="done")])  # type: ignore[method-assign]
        stderr = io.StringIO()
        with patch.object(brain, "_API_ERRORS", (FakeAPIError,)), contextlib.redirect_stderr(stderr):
            self.assertEqual(planner.decide_with_retry("t", b"x", "").action, "done")
        self.assertIn("model unavailable", stderr.getvalue())
        self.assertNotIn('{"error"', stderr.getvalue())

    def test_parse_clamps_coordinates_and_supports_key_list(self) -> None:
        action = brain.parse_action('{"thought":"x","action":"move","x":-10,"y":1004,"text":null,"replace":null,"press_enter":null,"keys":["ctrl","c"],"scroll_y":null,"command":null,"message":null}')
        self.assertEqual((action.x, action.y, action.keys), (0, 1000, ["ctrl", "c"]))

    def test_decide_encodes_shrunk_bytes_as_image(self) -> None:
        planner = self.planner(settings())
        jpeg = b"shrunk-jpeg-bytes"
        planner.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=Mock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"thought":"ok","action":"done","x":null,"y":null,"text":null,"replace":null,"press_enter":null,"keys":null,"scroll_y":null,"command":null,"message":null}'))])))))
        with patch.object(brain, "_shrink_jpeg", return_value=jpeg):
            action = planner.decide("task", b"raw", "")
        self.assertEqual(action.action, "done")
        payload = planner.client.chat.completions.create.call_args.kwargs["messages"][1]["content"][1]["image_url"]["url"]
        self.assertEqual(payload, "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii"))

    def test_decide_rejects_broken_shrink_contract(self) -> None:
        planner = self.planner(settings())
        with patch.object(brain, "_shrink_jpeg", return_value="not-bytes"):
            with self.assertRaisesRegex(TypeError, "must return bytes"):
                planner.decide("task", b"raw", "")


class MainTests(unittest.TestCase):
    def test_is_ab_cycle_detects_ping_pong_but_not_identical_actions(self) -> None:
        frame = wayland.Frame(b"", 1920, 1080, {"width": 1920, "height": 1080, "scale": 1, "x": 0, "y": 0})
        first, second = Action(thought="a", action="click", x=100, y=100), Action(thought="b", action="click", x=800, y=800)
        self.assertTrue(main._is_ab_cycle(deque([first, second, first]), second, frame, 2))
        self.assertTrue(main._is_ab_cycle(deque([first, second, first, second, first]), second, frame, 3))
        self.assertFalse(main._is_ab_cycle(deque([first, first, first]), first, frame, 2))

    def test_confirmation_guard_and_dry_run_have_no_input(self) -> None:
        for command in ("exec kitty", "execr kitty", "exit", 'hl.dsp.exec_cmd("kitty")', "hl.dsp.exec_raw('x')", "hl.dsp.exit()", "hl.eval('x')"):
            self.assertTrue(main._needs_hypr_confirmation(command))
        action = Action(thought="x", action="hypr_dispatch", command='hl.dsp.exec_cmd("kitty")')
        with patch("builtins.input", side_effect=AssertionError("input must not run")), \
             patch.object(main, "hypr_dispatch", side_effect=AssertionError("dispatch must not run")):
            main._execute(action, SimpleNamespace(), "", settings(), True, False)

    def test_safe_action_log_and_repeat_stop(self) -> None:
        frame = wayland.Frame(b"", 1920, 1080, {"name": "eDP-1", "width": 1920, "height": 1080, "scale": 1, "x": 0, "y": 0})
        self.assertIn("norm=(750,750) screen=(1440,810)", main._action_log(Action(thought="x", action="click", x=750, y=750), frame))
        secret = "do-not-log-this"
        log = main._action_log(Action(thought="x", action="type", text=secret, press_enter=True), frame)
        self.assertNotIn(secret, log)
        self.assertIn("normalized=ctrl+c", main._action_log(Action(thought="x", action="hotkey", keys="ctrl+C"), frame))
        repeated = Action(thought="x", action="click", x=500, y=500)
        class RepeatingBrain:
            def __init__(self, _settings: Settings) -> None: pass
            def decide_with_retry(self, *_args: object) -> Action: return repeated
        stderr = io.StringIO()
        with patch.object(main, "load_settings", return_value=settings()), patch.object(main, "Brain", RepeatingBrain), \
             patch.object(main, "active_window", return_value={}), patch.object(main, "monitors", return_value=[frame.monitor]), \
             patch.object(main, "active_monitor", return_value=frame.monitor), patch.object(main, "capture", return_value=frame), \
             patch.object(main, "_execute"), patch.object(main.time, "sleep"), \
             patch.object(sys, "argv", ["main.py", "--task", "x"]), contextlib.redirect_stderr(stderr):
            self.assertEqual(main.main(), 1)
        self.assertIn("repeated 3 times", stderr.getvalue())
        self.assertIn("repeated 6 times", stderr.getvalue())

    def test_model_override_and_once_execute_one_action(self) -> None:
        frame = wayland.Frame(b"", 1920, 1080, {"name": "eDP-1", "width": 1920, "height": 1080, "scale": 1, "x": 0, "y": 0})
        seen_models: list[str] = []
        class OneActionBrain:
            def __init__(self, configured: Settings) -> None:
                seen_models.append(configured.model)
            def decide_with_retry(self, *_args: object) -> Action:
                return Action(thought="x", action="click", x=1, y=1)
        with patch.object(main, "load_settings", return_value=settings()), patch.object(main, "Brain", OneActionBrain), \
             patch.object(main, "active_window", return_value={}), patch.object(main, "monitors", return_value=[frame.monitor]), \
             patch.object(main, "active_monitor", return_value=frame.monitor), patch.object(main, "capture", return_value=frame), \
             patch.object(main, "_execute") as execute, patch.object(sys, "argv", ["main.py", "--once", "--model", "fast", "--task", "x"]):
            self.assertEqual(main.main(), 0)
        self.assertEqual(seen_models, ["fast"])
        execute.assert_called_once()

    def test_enter_policy_requires_explicit_task_intent(self) -> None:
        action = Action(thought="x", action="click_and_type", x=1, y=1, text="code", press_enter=True)
        self.assertFalse(main._apply_enter_policy(action, "Заполни пустое поле кода").press_enter)
        self.assertTrue(main._apply_enter_policy(action, "Запусти команду в терминале").press_enter)


if __name__ == "__main__":
    unittest.main(verbosity=2)
