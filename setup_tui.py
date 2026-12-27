"""Terminal setup wizard (stdlib curses). All file mutation is delegated to setup_core."""
from __future__ import annotations

import argparse
import curses
import grp
import locale
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import setup_core as core

PROVIDER_PRESETS: tuple[tuple[str, dict[str, str]], ...] = (
    (
        "gemini",
        {
            "label": "Google Gemini (OpenAI-compat)",
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
            "fast": "gemini-3.1-flash-lite",
            "code": "gemini-3-flash-preview",
            "fallbacks": "gemini-3-flash-preview,gemini-flash-lite-latest",
        },
    ),
    (
        "deepseek",
        {
            "label": "DeepSeek",
            "base_url": "https://api.deepseek.com/v1",
            "fast": "deepseek-chat",
            "code": "deepseek-reasoner",
            "fallbacks": "deepseek-reasoner",
        },
    ),
    (
        "openrouter",
        {
            "label": "OpenRouter",
            "base_url": "https://openrouter.ai/api/v1",
            "fast": "google/gemini-2.5-flash",
            "code": "deepseek/deepseek-chat",
            "fallbacks": "deepseek/deepseek-chat",
        },
    ),
    (
        "openai",
        {
            "label": "OpenAI",
            "base_url": "https://api.openai.com/v1",
            "fast": "gpt-4o-mini",
            "code": "gpt-4o",
            "fallbacks": "gpt-4o",
        },
    ),
    (
        "custom",
        {
            "label": "Custom (manual URL & models)",
            "base_url": "",
            "fast": "",
            "code": "",
            "fallbacks": "",
        },
    ),
)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

UI_TEXT = {
    "ru": {
        "subtitle": "Arch Linux + Hyprland",
        "dry_run": "DRY-RUN",
        "steps": ("Язык", "API", "Бинды", "Установка"),
        "lang_hint": "Язык мастера и комментариев в обёртках",
        "api_hint": "Enter — редактировать  •  Провайдер задаёт URL и модели  •  Пустой ключ оставит текущий",
        "provider": "Провайдер",
        "provider_title": "Выберите провайдера API",
        "provider_hint": "↑↓ выбор  •  Enter применить  •  Esc отмена",
        "provider_custom_ru": "Custom (ручной ввод URL и моделей)",
        "key_in_env": "(уже задан в .env)",
        "key_empty": "(не задан)",
        "key_hidden": "скрыт",
        "show_key": "Показать ключ",
        "hide_key": "Скрыть ключ",
        "base_url_empty": "(оставить текущее значение)",
        "bind_hint": "Enter — изменить (пример: SUPER+SHIFT+D)",
        "bind_ok": "Конфликтов между биндами не найдено",
        "bind_once_desc": "одно действие",
        "bind_code_desc": "код в GUI",
        "bind_stop_desc": "стоп",
        "bind_watch_desc": "автонаждение при смене экрана",
        "all_tools_ok": "Все нужные системные пакеты установлены",
        "copy_pacman": "Копировать команду pacman",
        "copied": "Команда pacman скопирована в буфер (wl-copy)",
        "copy_unavailable": "wl-copy не найден — выделите команду вручную",
        "warn_input": "Сессия не в группе input — выполните: sudo usermod -aG input $USER и перелогиньтесь.",
        "warn_uinput_missing": "/dev/uinput не найден (модуль ядра uinput не загружен).",
        "warn_uinput_perm": "Нет прав записи в /dev/uinput — перелогиньтесь или проверьте udev.",
        "warn_ydotool": "ydotool.service не активен — после перелогина: systemctl --user enable --now ydotool",
        "install_dry": "Запустить dry-run",
        "dry_done": "Проверка dry-run завершена. Файлы и конфиг Hyprland не изменялись.",
        "real_done": "Готово. Логи: $XDG_RUNTIME_DIR/deadeye-*.log",
        "edit_hint": "Enter сохранить  •  Esc отмена  •  Ctrl+U очистить  •  Ctrl+W слово",
        "edit_secret_hint": "  •  Ctrl+R показать/скрыть",
        "footer": "↑↓ выбор  Enter изменить  ←→/Tab шаги  1-4 переход  q выход",
        "footer_preview": "  [/] превью",
        "notice_done": "Enter/q — выйти   b/Esc — вернуться",
        "notice_err": "Enter/Esc — закрыть",
        "small_term": "Окно терминала слишком маленькое (нужно минимум 54x18). Увеличьте или нажмите q.",
    },
    "en": {
        "subtitle": "Arch Linux + Hyprland",
        "dry_run": "DRY-RUN",
        "steps": ("Lang", "API", "Binds", "Install"),
        "lang_hint": "Wizard language and wrapper comment language",
        "api_hint": "Enter to edit  •  Provider sets URL & models  •  Leave key empty to keep .env",
        "provider": "Provider",
        "provider_title": "Select API provider",
        "provider_hint": "↑↓ move  •  Enter apply  •  Esc cancel",
        "provider_custom_ru": "Custom (manual URL & models)",
        "key_in_env": "(already set in .env)",
        "key_empty": "(not set)",
        "key_hidden": "hidden",
        "show_key": "Show key",
        "hide_key": "Hide key",
        "base_url_empty": "(keep current value)",
        "bind_hint": "Enter to edit (e.g. SUPER+SHIFT+D)",
        "bind_ok": "No duplicate bindings detected",
        "bind_once_desc": "single action",
        "bind_code_desc": "GUI code",
        "bind_stop_desc": "stop",
        "bind_watch_desc": "watch for screen changes",
        "all_tools_ok": "All required system packages are installed",
        "copy_pacman": "Copy pacman command",
        "copied": "Copied pacman command to clipboard (wl-copy)",
        "copy_unavailable": "wl-copy not found — select the command manually",
        "warn_input": "Session not in 'input' group — run: sudo usermod -aG input $USER and re-login.",
        "warn_uinput_missing": "/dev/uinput is missing (uinput kernel module may not be loaded).",
        "warn_uinput_perm": "/dev/uinput is not writable — re-login or check udev rules.",
        "warn_ydotool": "ydotool.service is inactive — after re-login: systemctl --user enable --now ydotool",
        "install_dry": "Run dry-run",
        "dry_done": "Dry-run complete. No files or Hyprland configs were modified.",
        "real_done": "Done. Logs: $XDG_RUNTIME_DIR/deadeye-*.log",
        "edit_hint": "Enter save  •  Esc cancel  •  Ctrl+U clear  •  Ctrl+W word",
        "edit_secret_hint": "  •  Ctrl+R toggle visibility",
        "footer": "↑↓ move  Enter select  ←→/Tab steps  1-4 jump  q quit",
        "footer_preview": "  [/] preview",
        "notice_done": "Enter/q to exit   b/Esc to go back",
        "notice_err": "Enter/Esc to close",
        "small_term": "Terminal too small (minimum 54x18). Resize or press q to exit.",
    },
}

# Color pair IDs
C_MUTED = 1
C_ACCENT = 2
C_OK = 3
C_WARN = 4
C_ERR = 5
C_BORDER = 6
C_SEL = 7
C_BADGE = 8
C_PILL = 9
C_INPUT = 10


def safe_add(win: curses.window, y: int, x: int, text: str, attr: int = 0) -> None:
    h, w = win.getmaxyx()
    if y < 0 or y >= h or x >= w:
        return
    if x < 0:
        text = text[-x:]
        x = 0
    limit = w - x - (1 if y == h - 1 else 0)
    if limit <= 0 or not text:
        return
    try:
        win.addstr(y, x, text[:limit], attr)
    except curses.error:
        pass


def draw_box(win: curses.window, y: int, x: int, h: int, w: int, attr: int = 0, title: str = "") -> None:
    if h < 2 or w < 4:
        return
    safe_add(win, y, x, "╭" + "─" * (w - 2) + "╮", attr)
    if title and len(title) + 4 <= w:
        safe_add(win, y, x + 2, f" {title} ", attr | curses.A_BOLD)
    for row in range(y + 1, y + h - 1):
        safe_add(win, row, x, "│", attr)
        safe_add(win, row, x + w - 1, "│", attr)
    safe_add(win, y + h - 1, x, "╰" + "─" * (w - 2) + "╯", attr)


def init_colors() -> None:
    if not curses.has_colors():
        return
    curses.start_color()
    try:
        curses.use_default_colors()
        bg = -1
    except curses.error:
        bg = curses.COLOR_BLACK

    if curses.COLORS >= 256:
        curses.init_pair(C_MUTED, 245, bg)
        curses.init_pair(C_ACCENT, 111, bg)
        curses.init_pair(C_OK, 114, bg)
        curses.init_pair(C_WARN, 222, bg)
        curses.init_pair(C_ERR, 211, bg)
        curses.init_pair(C_BORDER, 240, bg)
        curses.init_pair(C_SEL, 255, 237)
        curses.init_pair(C_BADGE, 222, 236)
        curses.init_pair(C_PILL, 16, 111)
        curses.init_pair(C_INPUT, 255, 235)
    else:
        curses.init_pair(C_MUTED, curses.COLOR_WHITE, bg)
        curses.init_pair(C_ACCENT, curses.COLOR_CYAN, bg)
        curses.init_pair(C_OK, curses.COLOR_GREEN, bg)
        curses.init_pair(C_WARN, curses.COLOR_YELLOW, bg)
        curses.init_pair(C_ERR, curses.COLOR_RED, bg)
        curses.init_pair(C_BORDER, curses.COLOR_WHITE, bg)
        curses.init_pair(C_SEL, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(C_BADGE, curses.COLOR_BLACK, curses.COLOR_YELLOW)
        curses.init_pair(C_PILL, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(C_INPUT, curses.COLOR_WHITE, curses.COLOR_BLACK)


def _detect_provider(base_url: str, model: str) -> str:
    low_url = base_url.strip().lower()
    low_model = model.strip().lower()
    for pid, preset in PROVIDER_PRESETS:
        if pid == "custom":
            continue
        p_url = preset["base_url"].lower()
        if p_url and low_url.startswith(p_url.rstrip("/")):
            return pid
    if "generativelanguage.googleapis.com" in low_url or low_model.startswith("gemini-"):
        return "gemini"
    if "deepseek.com" in low_url or low_model.startswith("deepseek-"):
        return "deepseek"
    if "openrouter.ai" in low_url:
        return "openrouter"
    if "api.openai.com" in low_url:
        return "openai"
    return "gemini" if not low_url else "custom"


class SetupTUI:
    def __init__(self, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self.project = Path(__file__).resolve().parent
        self.home = Path.home()
        existing = core.read_env_values(self.project / ".env")
        self.has_env_key = bool(existing.get("OPENAI_API_KEY"))

        self.lang = "ru"
        self.key = ""
        self.show_key = False
        self.base_url = existing.get("OPENAI_BASE_URL", "")
        self.fast = existing.get("SKYDIVE_MODEL") or core.DEFAULT_FAST_MODEL
        self.code = core.DEFAULT_CODE_MODEL
        self.provider = _detect_provider(self.base_url, self.fast)
        if not self.base_url:
            preset = dict(PROVIDER_PRESETS).get(self.provider)
            if preset and preset["base_url"]:
                self.base_url = preset["base_url"]

        self.once = "SUPER+SHIFT+D"
        self.code_bind = "SUPER+SHIFT+C"
        self.stop = "SUPER+SHIFT+X"
        self.watch_bind = "SUPER+SHIFT+W"
        self.write_files = True
        self.reload = False
        self.make_venv = False
        self.has_venv = (self.project / ".venv").exists()

        self.page = 0
        self.cursor = 0
        self.preview_scroll = 0
        self.flash = ""
        self.notice: tuple[str, str, bool, bool] | None = None  # (title, body, is_error, is_done)
        self.run_outside = False
        self.exit_code = 0
        self.final_summary = ""

    def t(self, key: str) -> str:
        return core.translation(self.lang)[key]

    def _ui(self, key: str):
        return UI_TEXT[self.lang][key]

    def _pair(self, pair_id: int, extra: int = 0) -> int:
        if curses.has_colors():
            return curses.color_pair(pair_id) | extra
        return extra

    def _provider_label(self, pid: str) -> str:
        if pid == "custom" and self.lang == "ru":
            return self._ui("provider_custom_ru")
        for key, data in PROVIDER_PRESETS:
            if key == pid:
                return data["label"]
        return pid

    def _session_warnings(self) -> list[str]:
        warnings: list[str] = []
        try:
            input_gid = grp.getgrnam("input").gr_gid
            active_gids = set(os.getgroups()) | {os.getgid()}
            if input_gid not in active_gids:
                warnings.append(self._ui("warn_input"))
            elif not os.path.exists("/dev/uinput"):
                warnings.append(self._ui("warn_uinput_missing"))
            elif not os.access("/dev/uinput", os.W_OK):
                warnings.append(self._ui("warn_uinput_perm"))
        except KeyError:
            warnings.append(self._ui("warn_input"))

        if shutil.which("systemctl"):
            try:
                res = subprocess.run(
                    ["systemctl", "--user", "is-active", "--quiet", "ydotool.service"],
                    check=False,
                    timeout=2,
                )
                if res.returncode != 0:
                    warnings.append(self._ui("warn_ydotool"))
            except (OSError, subprocess.SubprocessError):
                pass
        return warnings

    def _preview_lines(self) -> list[str]:
        target = core.detect_hypr_config(self.home)
        paths = [
            self.home / ".local/bin/deadeye-once",
            self.home / ".local/bin/deadeye-code",
            self.home / ".local/bin/deadeye-stop",
            self.home / ".local/bin/deadeye-watch",
            target.path,
        ]
        try:
            bindings = core.validate_bindings(core.Bindings(self.once, self.code_bind, self.stop, self.watch_bind))
            block = core.binding_block(target, bindings, self.home / ".local" / "bin")
        except ValueError as exc:
            block = f"{self.t('conflict')}: {exc}"
        text = "\n".join([
            f"provider={self.provider} base_url={self.base_url or '(auto)'}",
            ".env: API key redacted",
            *(str(p) for p in paths),
            "",
            block,
        ])
        return text.splitlines()

    def _items(self, missing: list[str]) -> list[str]:
        if self.page == 0:
            return ["lang_ru", "lang_en", "nav_next"]
        if self.page == 1:
            return ["provider", "api_key", "api_toggle", "base_url", "fast", "code", "nav_back", "nav_next"]
        if self.page == 2:
            return ["once", "code_bind", "stop", "watch_bind", "nav_back", "nav_next"]
        items: list[str] = []
        if missing and shutil.which("wl-copy"):
            items.append("copy_pacman")
        items.extend(["write_files", "reload"])
        if not self.has_venv:
            items.append("make_venv")
        items.extend(["nav_back", "nav_install"])
        return items

    def _layout(self, stdscr: curses.window) -> tuple[int, int, int, int]:
        h, w = stdscr.getmaxyx()
        box_w = min(max(w - 4, 50), 86)
        box_h = min(max(h - 4, 16), 30)
        x0 = max(0, (w - box_w) // 2)
        y0 = max(2, (h - box_h) // 2)
        return y0, x0, box_h, box_w

    def _draw_header(self, stdscr: curses.window, y0: int, x0: int, box_w: int) -> None:
        hy = max(0, y0 - 2)
        safe_add(stdscr, hy, x0 + 1, "deadeye", self._pair(C_ACCENT, curses.A_BOLD))
        cx = x0 + 1 + len("deadeye") + 2
        if self.dry_run:
            badge = f" {self._ui('dry_run')} "
            safe_add(stdscr, hy, cx, badge, self._pair(C_BADGE, curses.A_BOLD))
            cx += len(badge) + 2
        if cx + len(self._ui("subtitle")) < x0 + box_w // 2:
            safe_add(stdscr, hy, cx, self._ui("subtitle"), self._pair(C_MUTED))

        steps = self._ui("steps")
        parts: list[tuple[str, int]] = []
        for idx, label in enumerate(steps):
            text = f"{idx + 1} {label}" if box_w >= 68 else str(idx + 1)
            if idx == self.page:
                parts.append((f" {text} ", self._pair(C_PILL, curses.A_BOLD)))
            elif idx < self.page:
                parts.append((text, self._pair(C_OK)))
            else:
                parts.append((text, self._pair(C_MUTED)))
            if idx < len(steps) - 1:
                parts.append((" · ", self._pair(C_BORDER)))
        total_len = sum(len(t) for t, _ in parts)
        sx = x0 + box_w - total_len - 1
        if sx > x0 + 10:
            for text, attr in parts:
                safe_add(stdscr, hy, sx, text, attr)
                sx += len(text)

    def _draw_row(
        self,
        stdscr: curses.window,
        y: int,
        x: int,
        width: int,
        label: str,
        value: str = "",
        selected: bool = False,
        value_attr: int = 0,
    ) -> None:
        bg_attr = self._pair(C_SEL, curses.A_BOLD if not curses.has_colors() else 0) if selected else 0
        if selected and not curses.has_colors():
            bg_attr = curses.A_REVERSE
        prefix = "▸ " if selected else "  "
        if selected:
            safe_add(stdscr, y, x, " " * width, bg_attr)
        safe_add(stdscr, y, x, prefix + label, bg_attr | (curses.A_BOLD if selected else 0))
        if value:
            max_val = width - len(prefix) - len(label) - 3
            if max_val > 4:
                shown = value if len(value) <= max_val else value[: max_val - 1] + "…"
                attr = bg_attr if selected else (value_attr or self._pair(C_MUTED))
                safe_add(stdscr, y, x + width - len(shown) - 1, shown, attr)

    def _draw_nav(
        self, stdscr: curses.window, y: int, x: int, width: int, current: str, final: bool = False
    ) -> None:
        if self.page > 0:
            b_sel = current == "nav_back"
            b_txt = f" ← {self.t('back')} "
            b_attr = self._pair(C_PILL, curses.A_BOLD) if b_sel else self._pair(C_MUTED)
            if b_sel and not curses.has_colors():
                b_attr = curses.A_REVERSE
            safe_add(stdscr, y, x, b_txt, b_attr)

        r_key = "nav_install" if final else "nav_next"
        r_label = (self._ui("install_dry") if self.dry_run else self.t("install")) if final else f"{self.t('next')} →"
        r_txt = f" {r_label} "
        r_sel = current == r_key
        r_attr = self._pair(C_PILL, curses.A_BOLD) if r_sel else self._pair(C_ACCENT, curses.A_BOLD)
        if r_sel and not curses.has_colors():
            r_attr = curses.A_REVERSE
        safe_add(stdscr, y, x + width - len(r_txt), r_txt, r_attr)

    def _draw_page(
        self, stdscr: curses.window, y0: int, x0: int, box_h: int, box_w: int, missing: list[str]
    ) -> None:
        items = self._items(missing)
        self.cursor = max(0, min(self.cursor, len(items) - 1))
        current = items[self.cursor]

        inner_x = x0 + 3
        inner_w = box_w - 6
        cy = y0 + 2
        nav_y = y0 + box_h - 2

        safe_add(stdscr, y0 + box_h - 3, x0 + 1, "─" * (box_w - 2), self._pair(C_BORDER))

        if self.page == 0:
            safe_add(stdscr, cy, inner_x, self.t("language"), curses.A_BOLD)
            safe_add(stdscr, cy + 1, inner_x, self._ui("lang_hint"), self._pair(C_MUTED))
            cy += 3
            for item_id, code, label, sub in (
                ("lang_ru", "ru", "Русский", "Интерфейс и комментарии в обёртках"),
                ("lang_en", "en", "English", "English interface and wrapper comments"),
            ):
                dot = "●" if self.lang == code else "○"
                val_attr = self._pair(C_OK) if self.lang == code else self._pair(C_MUTED)
                self._draw_row(stdscr, cy, inner_x, inner_w, f"{dot}  {label}", sub, current == item_id, val_attr)
                cy += 2
            self._draw_nav(stdscr, nav_y, inner_x, inner_w, current)
            return

        if self.page == 1:
            safe_add(stdscr, cy, inner_x, self.t("api"), curses.A_BOLD)
            safe_add(stdscr, cy + 1, inner_x, self._ui("api_hint"), self._pair(C_MUTED))
            cy += 3

            self._draw_row(
                stdscr,
                cy,
                inner_x,
                inner_w,
                self._ui("provider"),
                self._provider_label(self.provider),
                current == "provider",
                self._pair(C_OK),
            )
            cy += 2

            if self.key:
                key_disp = self.key if self.show_key else "•" * min(len(self.key), 24)
                key_attr = self._pair(C_OK)
            elif self.has_env_key:
                key_disp = self._ui("key_in_env")
                key_attr = self._pair(C_OK)
            else:
                key_disp = self._ui("key_empty")
                key_attr = self._pair(C_WARN)

            self._draw_row(stdscr, cy, inner_x, inner_w, self.t("key"), key_disp, current == "api_key", key_attr)
            cy += 1
            toggle_lbl = self._ui("hide_key") if self.show_key else self._ui("show_key")
            self._draw_row(stdscr, cy, inner_x, inner_w, f"  [{toggle_lbl}]", self._ui("key_hidden") if not self.show_key else "", current == "api_toggle")
            cy += 2

            base_disp = self.base_url if self.base_url else self._ui("base_url_empty")
            for item_id, label, val in (
                ("base_url", self.t("base_url"), base_disp),
                ("fast", self.t("fast"), self.fast),
                ("code", self.t("code"), self.code),
            ):
                self._draw_row(stdscr, cy, inner_x, inner_w, label, val, current == item_id, self._pair(C_ACCENT))
                cy += 1
            self._draw_nav(stdscr, nav_y, inner_x, inner_w, current)
            return

        if self.page == 2:
            safe_add(stdscr, cy, inner_x, self.t("binds"), curses.A_BOLD)
            safe_add(stdscr, cy + 1, inner_x, self._ui("bind_hint"), self._pair(C_MUTED))
            cy += 3
            for item_id, name, desc, val in (
                ("once", "deadeye-once", self._ui("bind_once_desc"), self.once),
                ("code_bind", "deadeye-code", self._ui("bind_code_desc"), self.code_bind),
                ("stop", "deadeye-stop", self._ui("bind_stop_desc"), self.stop),
                ("watch_bind", "deadeye-watch", self._ui("bind_watch_desc"), self.watch_bind),
            ):
                self._draw_row(stdscr, cy, inner_x, inner_w, f"{name}  ({desc})", val, current == item_id, self._pair(C_ACCENT))
                cy += 2
            try:
                core.validate_bindings(core.Bindings(self.once, self.code_bind, self.stop, self.watch_bind))
                safe_add(stdscr, cy + 1, inner_x, f"●  {self._ui('bind_ok')}", self._pair(C_OK))
            except ValueError as exc:
                safe_add(stdscr, cy + 1, inner_x, f"●  {self.t('conflict')}: {exc}", self._pair(C_ERR))
            self._draw_nav(stdscr, nav_y, inner_x, inner_w, current)
            return

        # Page 3: System & Install
        safe_add(stdscr, cy, inner_x, self.t("system"), curses.A_BOLD)
        cy += 1
        if not missing:
            safe_add(stdscr, cy, inner_x, f"●  {self._ui('all_tools_ok')}", self._pair(C_OK))
            cy += 1
        else:
            safe_add(stdscr, cy, inner_x, f"!  {self.t('missing')}: {', '.join(missing)}", self._pair(C_WARN))
            cy += 1
            for line in textwrap.wrap(core.pacman_command(missing), width=max(20, inner_w - 3))[:2]:
                safe_add(stdscr, cy, inner_x + 3, line, self._pair(C_MUTED))
                cy += 1

        for warn in self._session_warnings()[:2]:
            for line in textwrap.wrap(f"!  {warn}", width=max(20, inner_w))[:2]:
                if cy < nav_y - 6:
                    safe_add(stdscr, cy, inner_x, line, self._pair(C_WARN))
                    cy += 1

        cy += 1
        if "copy_pacman" in items:
            self._draw_row(stdscr, cy, inner_x, inner_w, self._ui("copy_pacman"), "[c]", current == "copy_pacman", self._pair(C_ACCENT))
            cy += 1

        checks = [
            ("write_files", self.write_files, self.t("write")),
            ("reload", self.reload, self.t("reload")),
        ]
        if not self.has_venv:
            checks.append(("make_venv", self.make_venv, self.t("venv")))
        for item_id, val, label in checks:
            mark = "[x]" if val else "[ ]"
            self._draw_row(stdscr, cy, inner_x, inner_w, f"{mark} {label}", "", current == item_id)
            cy += 1

        cy += 1
        avail = (y0 + box_h - 3) - cy
        if avail >= 4:
            lines = self._preview_lines()
            draw_box(stdscr, cy, inner_x, avail, inner_w, self._pair(C_BORDER), self.t("preview"))
            inner_h = avail - 2
            max_scroll = max(0, len(lines) - inner_h)
            self.preview_scroll = max(0, min(self.preview_scroll, max_scroll))
            for i in range(inner_h):
                li = self.preview_scroll + i
                if li >= len(lines):
                    break
                safe_add(stdscr, cy + 1 + i, inner_x + 2, lines[li][: inner_w - 4], self._pair(C_MUTED))

        self._draw_nav(stdscr, nav_y, inner_x, inner_w, current, final=True)

    def _draw_notice(self, stdscr: curses.window) -> None:
        assert self.notice is not None
        title, body, is_error, is_done = self.notice
        h, w = stdscr.getmaxyx()
        nw = min(max(w - 8, 44), 66)
        wrapped: list[str] = []
        for raw in body.splitlines():
            wrapped.extend(textwrap.wrap(raw, width=nw - 6) or [""])
        wrapped = wrapped[: max(2, h - 10)]
        nh = len(wrapped) + 6
        ny = max(1, (h - nh) // 2)
        nx = max(1, (w - nw) // 2)
        for row in range(ny, ny + nh):
            safe_add(stdscr, row, nx, " " * nw, self._pair(C_INPUT))
        border_attr = self._pair(C_ERR if is_error else C_OK, curses.A_BOLD)
        draw_box(stdscr, ny, nx, nh, nw, border_attr, title)
        for idx, line in enumerate(wrapped):
            safe_add(stdscr, ny + 2 + idx, nx + 3, line, self._pair(C_INPUT))
        hint = self._ui("notice_done") if is_done else self._ui("notice_err")
        safe_add(stdscr, ny + nh - 2, nx + 3, hint, self._pair(C_MUTED))

    def _render(self, stdscr: curses.window, missing: list[str]) -> None:
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        if h < 18 or w < 54:
            safe_add(stdscr, h // 2, max(0, (w - len(self._ui("small_term"))) // 2), self._ui("small_term"), self._pair(C_WARN))
            stdscr.refresh()
            return

        y0, x0, box_h, box_w = self._layout(stdscr)
        self._draw_header(stdscr, y0, x0, box_w)
        draw_box(stdscr, y0, x0, box_h, box_w, self._pair(C_BORDER))
        self._draw_page(stdscr, y0, x0, box_h, box_w, missing)

        fy = min(h - 1, y0 + box_h)
        if self.flash:
            safe_add(stdscr, fy, x0 + 1, self.flash, self._pair(C_OK))
        else:
            footer = self._ui("footer") + (self._ui("footer_preview") if self.page == 3 else "")
            safe_add(stdscr, fy, x0 + 1, footer, self._pair(C_MUTED))

        if self.notice is not None:
            self._draw_notice(stdscr)
        stdscr.refresh()

    def _select_provider(self, stdscr: curses.window) -> str | None:
        pids = [pid for pid, _ in PROVIDER_PRESETS]
        idx = pids.index(self.provider) if self.provider in pids else 0
        while True:
            h, w = stdscr.getmaxyx()
            bw = min(max(w - 6, 48), 76)
            bh = len(PROVIDER_PRESETS) + 5
            bx = max(1, (w - bw) // 2)
            by = max(1, (h - bh) // 2)

            for row in range(by, by + bh):
                safe_add(stdscr, row, bx, " " * bw, self._pair(C_INPUT))
            draw_box(stdscr, by, bx, bh, bw, self._pair(C_ACCENT), self._ui("provider_title"))

            for i, (pid, data) in enumerate(PROVIDER_PRESETS):
                selected = i == idx
                mark = "●" if pid == self.provider else "○"
                label = f"{mark} {self._provider_label(pid)}"
                url_hint = data["base_url"] or "manual"
                self._draw_row(
                    stdscr,
                    by + 2 + i,
                    bx + 2,
                    bw - 4,
                    label,
                    url_hint,
                    selected,
                    self._pair(C_MUTED),
                )
            safe_add(stdscr, by + bh - 2, bx + 3, self._ui("provider_hint")[: bw - 6], self._pair(C_MUTED))
            stdscr.refresh()

            try:
                ch = stdscr.get_wch()
            except curses.error:
                continue
            if ch == curses.KEY_RESIZE:
                continue
            if ch in ("\x1b", "\x03", "q", "Q", "й", "Й"):
                return None
            if ch in (curses.KEY_UP, "k", "K", "л", "Л"):
                idx = (idx - 1) % len(PROVIDER_PRESETS)
            elif ch in (curses.KEY_DOWN, "j", "J", "о", "О"):
                idx = (idx + 1) % len(PROVIDER_PRESETS)
            elif ch in ("\n", "\r", curses.KEY_ENTER, " "):
                return pids[idx]

    def _edit_field(
        self, stdscr: curses.window, label: str, initial: str, secret: bool = False
    ) -> str | None:
        buf = initial
        pos = len(buf)
        scroll = 0
        masked = secret
        in_paste = False
        try:
            curses.curs_set(1)
        except curses.error:
            pass
        try:
            while True:
                h, w = stdscr.getmaxyx()
                bw = min(max(w - 6, 44), 76)
                bh = 5
                bx = max(1, (w - bw) // 2)
                by = max(1, (h - bh) // 2)
                inner_w = max(8, bw - 6)

                for row in range(by, by + bh):
                    safe_add(stdscr, row, bx, " " * bw, self._pair(C_INPUT))
                draw_box(stdscr, by, bx, bh, bw, self._pair(C_ACCENT), label)

                disp = "•" * len(buf) if masked else buf
                if pos < scroll:
                    scroll = pos
                elif pos >= scroll + inner_w:
                    scroll = pos - inner_w + 1
                visible = disp[scroll : scroll + inner_w]
                safe_add(stdscr, by + 2, bx + 3, " " * inner_w, self._pair(C_INPUT))
                safe_add(stdscr, by + 2, bx + 3, visible, self._pair(C_INPUT))

                hint = self._ui("edit_hint") + (self._ui("edit_secret_hint") if secret else "")
                safe_add(stdscr, by + 3, bx + 3, hint[: bw - 6], self._pair(C_MUTED))

                try:
                    stdscr.move(by + 2, bx + 3 + (pos - scroll))
                except curses.error:
                    pass
                stdscr.refresh()

                try:
                    ch = stdscr.get_wch()
                except curses.error:
                    continue

                if ch == curses.KEY_RESIZE:
                    continue
                if ch == "\x1b":
                    seq = ""
                    stdscr.nodelay(True)
                    try:
                        while True:
                            try:
                                nxt = stdscr.get_wch()
                            except curses.error:
                                break
                            if isinstance(nxt, str):
                                seq += nxt
                                if nxt.isalpha() or nxt == "~":
                                    break
                            else:
                                break
                    finally:
                        stdscr.nodelay(False)
                    if not seq:
                        return None
                    if seq == "[200~":
                        in_paste = True
                    elif seq == "[201~":
                        in_paste = False
                    continue

                if ch == "\x03":
                    return None
                if ch in ("\n", "\r", curses.KEY_ENTER):
                    if in_paste:
                        continue
                    return buf
                if ch in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                    if pos > 0:
                        buf = buf[: pos - 1] + buf[pos:]
                        pos -= 1
                elif ch == curses.KEY_DC:
                    if pos < len(buf):
                        buf = buf[:pos] + buf[pos + 1 :]
                elif ch == curses.KEY_LEFT:
                    pos = max(0, pos - 1)
                elif ch == curses.KEY_RIGHT:
                    pos = min(len(buf), pos + 1)
                elif ch in (curses.KEY_HOME, "\x01"):
                    pos = 0
                elif ch in (curses.KEY_END, "\x05"):
                    pos = len(buf)
                elif ch == "\x15":
                    buf = buf[pos:]
                    pos = 0
                elif ch == "\x17":
                    left = buf[:pos].rstrip()
                    cut = left.rfind(" ")
                    new_pos = 0 if cut < 0 else cut + 1
                    buf = buf[:new_pos] + buf[pos:]
                    pos = new_pos
                elif ch == "\x12" and secret:
                    masked = not masked
                elif isinstance(ch, str) and ch.isprintable():
                    buf = buf[:pos] + ch + buf[pos:]
                    pos += len(ch)
        finally:
            try:
                curses.curs_set(0)
            except curses.error:
                pass

    def _copy_pacman(self, missing: list[str]) -> None:
        if not missing:
            return
        if not shutil.which("wl-copy"):
            self.flash = self._ui("copy_unavailable")
            return
        cmd = core.pacman_command(missing)
        subprocess.run(["wl-copy", "--"], input=cmd, text=True, check=False, stderr=subprocess.DEVNULL)
        self.flash = self._ui("copied")

    def _resolved_base_url(self, clean_key: str, fast_model: str) -> str | None:
        explicit = self.base_url.strip()
        if explicit:
            return explicit
        preset = dict(PROVIDER_PRESETS).get(self.provider)
        if preset and preset["base_url"]:
            return preset["base_url"]
        if clean_key.startswith(("AQ.", "AIza")) or fast_model.lower().startswith("gemini-"):
            return GEMINI_BASE_URL
        return None

    def execute_install(self, print_progress: bool = False) -> tuple[bool, str]:
        raw_key = self.key
        clean_key = raw_key.strip()
        fast_model = self.fast.strip()
        code_model = self.code.strip()
        preset = dict(PROVIDER_PRESETS).get(self.provider, {})
        fallbacks = preset.get("fallbacks") or ",".join((code_model, "gemini-flash-lite-latest"))

        try:
            bindings = core.validate_bindings(core.Bindings(self.once, self.code_bind, self.stop, self.watch_bind))
            target = core.detect_hypr_config(self.home)
            updates = {
                "OPENAI_API_KEY": clean_key or None,
                "OPENAI_BASE_URL": self._resolved_base_url(clean_key, fast_model),
                "SKYDIVE_MODEL": fast_model,
                "FALLBACK_MODELS": fallbacks,
            }
            if print_progress:
                print(f"• Updating {self.project / '.env'} (dry_run={self.dry_run})...")
            core.write_env(self.project / ".env", updates, self.dry_run)
            if self.write_files:
                bin_dir = self.home / ".local" / "bin"
                if print_progress:
                    print(f"• Writing wrappers in {bin_dir} and updating {target.path}...")
                core.write_wrappers(
                    bin_dir, self.project, self.lang, fast_model, code_model, self.dry_run
                )
                core.update_hypr_config(target, bindings, bin_dir, self.dry_run)
            if self.make_venv and not self.dry_run:
                if print_progress:
                    print("• Creating .venv and installing requirements.txt...")
                subprocess.run([sys.executable, "-m", "venv", ".venv"], cwd=self.project, check=True)
                subprocess.run(
                    [str(self.project / ".venv/bin/python"), "-m", "pip", "install", "-r", "requirements.txt"],
                    cwd=self.project,
                    check=True,
                )
            if self.reload and not self.dry_run:
                if print_progress:
                    print("• Reloading Hyprland...")
                subprocess.run(["hyprctl", "reload"], check=False)
            msg = self._ui("dry_done") if self.dry_run else self._ui("real_done")
            return True, msg
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            msg = str(exc)
            for secret in (raw_key, clean_key):
                if secret:
                    msg = msg.replace(secret, "***")
            return False, msg

    def _activate(self, stdscr: curses.window, item: str, missing: list[str]) -> bool:
        if item == "lang_ru":
            self.lang = "ru"
        elif item == "lang_en":
            self.lang = "en"
        elif item == "provider":
            chosen = self._select_provider(stdscr)
            if chosen is not None:
                self.provider = chosen
                preset = dict(PROVIDER_PRESETS).get(chosen)
                if chosen != "custom" and preset:
                    self.base_url = preset["base_url"]
                    if preset["fast"]:
                        self.fast = preset["fast"]
                    if preset["code"]:
                        self.code = preset["code"]
        elif item == "api_key":
            val = self._edit_field(stdscr, self.t("key"), self.key, secret=not self.show_key)
            if val is not None:
                self.key = val
                if val.strip().startswith(("AQ.", "AIza")) and self.provider == "openai":
                    self.provider = "gemini"
                    self.base_url = GEMINI_BASE_URL
        elif item == "api_toggle":
            self.show_key = not self.show_key
        elif item == "base_url":
            val = self._edit_field(stdscr, self.t("base_url"), self.base_url)
            if val is not None:
                self.base_url = val.strip()
                self.provider = _detect_provider(self.base_url, self.fast)
        elif item == "fast":
            val = self._edit_field(stdscr, self.t("fast"), self.fast)
            if val is not None and val.strip():
                self.fast = val.strip()
        elif item == "code":
            val = self._edit_field(stdscr, self.t("code"), self.code)
            if val is not None and val.strip():
                self.code = val.strip()
        elif item in ("once", "code_bind", "stop", "watch_bind"):
            label = {"once": "deadeye-once", "code_bind": "deadeye-code", "stop": "deadeye-stop",
                     "watch_bind": "deadeye-watch"}[item]
            val = self._edit_field(stdscr, label, getattr(self, item))
            if val is not None:
                setattr(self, item, val.strip())
        elif item == "copy_pacman":
            self._copy_pacman(missing)
        elif item == "write_files":
            self.write_files = not self.write_files
        elif item == "reload":
            self.reload = not self.reload
        elif item == "make_venv":
            self.make_venv = not self.make_venv
        elif item == "nav_back":
            self.page = max(0, self.page - 1)
            self.cursor = 0
        elif item == "nav_next":
            self.page = min(3, self.page + 1)
            self.cursor = 0
        elif item == "nav_install":
            try:
                core.validate_bindings(core.Bindings(self.once, self.code_bind, self.stop, self.watch_bind))
            except ValueError as exc:
                self.notice = ("deadeye", f"{self.t('conflict')}: {exc}", True, False)
                return False
            if self.make_venv and not self.dry_run:
                self.run_outside = True
                return True
            ok, msg = self.execute_install(print_progress=False)
            if ok:
                self.final_summary = msg
                self.notice = (self.t("done"), msg, False, True)
            else:
                self.notice = ("deadeye", msg, True, False)
        return False

    def run(self, stdscr: curses.window) -> None:
        init_colors()
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        stdscr.keypad(True)
        missing = core.missing_system_tools()

        while True:
            self._render(stdscr, missing)
            try:
                ch = stdscr.get_wch()
            except curses.error:
                continue

            if ch == curses.KEY_RESIZE:
                continue

            if self.notice is not None:
                _, _, is_error, is_done = self.notice
                if is_done and ch in ("\n", "\r", curses.KEY_ENTER, " ", "q", "Q", "й", "Й"):
                    return
                if ch in ("\n", "\r", curses.KEY_ENTER, " ", "\x1b", "b", "B", "и", "И", "q", "Q", "й", "Й"):
                    self.notice = None
                continue

            self.flash = ""
            items = self._items(missing)

            if ch in ("q", "Q", "й", "Й"):
                return
            if ch in (curses.KEY_UP, "k", "K", "л", "Л"):
                self.cursor = (self.cursor - 1) % len(items)
            elif ch in (curses.KEY_DOWN, "j", "J", "о", "О"):
                self.cursor = (self.cursor + 1) % len(items)
            elif ch in (curses.KEY_RIGHT, "\t"):
                if self.page < 3:
                    self.page += 1
                    self.cursor = 0
            elif ch in (curses.KEY_LEFT, curses.KEY_BTAB):
                if self.page > 0:
                    self.page -= 1
                    self.cursor = 0
            elif ch in ("1", "2", "3", "4"):
                self.page = int(ch) - 1
                self.cursor = 0
            elif ch in (curses.KEY_PPAGE, "[") and self.page == 3:
                self.preview_scroll = max(0, self.preview_scroll - 3)
            elif ch in (curses.KEY_NPAGE, "]") and self.page == 3:
                self.preview_scroll += 3
            elif ch in ("c", "C", "с", "С") and self.page == 3 and missing:
                self._copy_pacman(missing)
            elif ch in ("\n", "\r", curses.KEY_ENTER, " "):
                should_exit = self._activate(stdscr, items[self.cursor], missing)
                if should_exit:
                    return


def main() -> int:
    parser = argparse.ArgumentParser(description="deadeye terminal setup wizard (TUI)")
    parser.add_argument("--dry-run", action="store_true", help="preview only; do not write files or reload Hyprland")
    args = parser.parse_args()

    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("setup_tui.py requires an interactive terminal (TTY).", file=sys.stderr)
        return 1

    locale.setlocale(locale.LC_ALL, "")
    os.environ.setdefault("ESCDELAY", "25")

    app = SetupTUI(dry_run=args.dry_run)
    curses.wrapper(app.run)

    if app.run_outside:
        ok, msg = app.execute_install(print_progress=True)
        print(msg, file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1

    if app.final_summary:
        print(app.final_summary)
    return app.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
