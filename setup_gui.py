"""Tk/ttk setup wizard.  All file mutation is delegated to setup_core."""
from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import setup_core as core


class SetupWizard:
    def __init__(self, root: object, dry_run: bool = False) -> None:
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk, self.root = tk, ttk, root
        self.dry_run = dry_run
        self.project = Path(__file__).resolve().parent
        self.home = Path.home()
        self.lang = tk.StringVar(value="ru")
        self.key = tk.StringVar()
        self.base_url = tk.StringVar()
        self.fast = tk.StringVar(value=core.DEFAULT_FAST_MODEL)
        self.code = tk.StringVar(value=core.DEFAULT_CODE_MODEL)
        self.once = tk.StringVar(value="SUPER+SHIFT+D")
        self.code_bind = tk.StringVar(value="SUPER+SHIFT+C")
        self.stop = tk.StringVar(value="SUPER+SHIFT+X")
        self.write_files = tk.BooleanVar(value=True)
        self.reload = tk.BooleanVar(value=False)
        self.make_venv = tk.BooleanVar(value=False)
        self.page = 0
        self.container = ttk.Frame(root, padding=18)
        self.container.grid(sticky="nsew")
        root.columnconfigure(0, weight=1); root.rowconfigure(0, weight=1)
        self.render()

    def t(self, key: str) -> str:
        return core.translation(self.lang.get())[key]

    def clear(self) -> None:
        for child in self.container.winfo_children():
            child.destroy()

    def render(self) -> None:
        self.clear()
        self.root.title(self.t("title"))
        pages = (self.language_page, self.api_page, self.bind_page, self.install_page)
        pages[self.page]()

    def navigation(self, final: bool = False) -> None:
        row = self.ttk.Frame(self.container); row.grid(sticky="ew", pady=(18, 0)); row.columnconfigure(1, weight=1)
        if self.page:
            self.ttk.Button(row, text=self.t("back"), command=lambda: self.move(-1)).grid(row=0, column=0)
        self.ttk.Button(row, text=self.t("install") if final else self.t("next"), command=self.install if final else lambda: self.move(1)).grid(row=0, column=2)

    def move(self, delta: int) -> None:
        self.page += delta
        self.render()

    def language_page(self) -> None:
        self.ttk.Label(self.container, text=self.t("language"), font=("Sans", 16, "bold")).grid(sticky="w")
        for value, label in (("ru", "Русский"), ("en", "English")):
            self.ttk.Radiobutton(self.container, text=label, variable=self.lang, value=value, command=self.render).grid(sticky="w", pady=4)
        self.navigation()

    def api_page(self) -> None:
        self.ttk.Label(self.container, text=self.t("api"), font=("Sans", 16, "bold")).grid(sticky="w")
        existing = core.read_env_values(self.project / ".env")
        self.ttk.Label(self.container, text=self.t("key_set") if existing.get("OPENAI_API_KEY") else self.t("key")).grid(sticky="w", pady=(12, 2))
        entry = self.ttk.Entry(self.container, textvariable=self.key, show="•", width=48); entry.grid(sticky="ew")
        self.ttk.Button(self.container, text=self.t("show"), command=lambda: entry.configure(show="" if entry.cget("show") else "•")).grid(sticky="w", pady=4)
        for label, variable in ((self.t("base_url"), self.base_url), (self.t("fast"), self.fast), (self.t("code"), self.code)):
            self.ttk.Label(self.container, text=label).grid(sticky="w", pady=(7, 1)); self.ttk.Entry(self.container, textvariable=variable, width=48).grid(sticky="ew")
        self.navigation()

    def bind_page(self) -> None:
        self.ttk.Label(self.container, text=self.t("binds"), font=("Sans", 16, "bold")).grid(sticky="w")
        for label, variable in (("deadeye-once", self.once), ("deadeye-code", self.code_bind), ("deadeye-stop", self.stop)):
            self.ttk.Label(self.container, text=label).grid(sticky="w", pady=(8, 1)); self.ttk.Entry(self.container, textvariable=variable, width=30).grid(sticky="w")
        self.ttk.Label(self.container, text="Use e.g. SUPER+SHIFT+D").grid(sticky="w", pady=8)
        self.navigation()

    def install_page(self) -> None:
        self.ttk.Label(self.container, text=self.t("system"), font=("Sans", 16, "bold")).grid(sticky="w")
        missing = core.missing_system_tools()
        self.ttk.Label(self.container, text=f"{self.t('missing')}: {', '.join(missing) or '—'}").grid(sticky="w", pady=(8, 2))
        self.ttk.Label(self.container, text=core.pacman_command(missing), wraplength=620).grid(sticky="w")
        self.ttk.Checkbutton(self.container, text=self.t("write"), variable=self.write_files).grid(sticky="w", pady=(14, 2))
        self.ttk.Checkbutton(self.container, text=self.t("reload"), variable=self.reload).grid(sticky="w")
        if not (self.project / ".venv").exists():
            self.ttk.Checkbutton(self.container, text=self.t("venv"), variable=self.make_venv).grid(sticky="w")
        preview = self.preview()
        self.ttk.Label(self.container, text=self.t("preview")).grid(sticky="w", pady=(14, 2))
        box = self.tk.Text(self.container, width=78, height=9); box.insert("1.0", preview); box.configure(state="disabled"); box.grid(sticky="nsew")
        self.navigation(final=True)

    def preview(self) -> str:
        target = core.detect_hypr_config(self.home)
        paths = [self.project / ".env", self.home / ".local/bin/deadeye-once", self.home / ".local/bin/deadeye-code", self.home / ".local/bin/deadeye-stop", target.path]
        try:
            bindings = core.validate_bindings(core.Bindings(self.once.get(), self.code_bind.get(), self.stop.get()))
            block = core.binding_block(target, bindings, self.home / ".local" / "bin")
        except ValueError as exc:
            block = f"{self.t('conflict')}: {exc}"
        return "\n".join([".env: API key redacted", *(str(path) for path in paths[1:]), "", block])

    def install(self) -> None:
        from tkinter import messagebox
        try:
            bindings = core.validate_bindings(core.Bindings(self.once.get(), self.code_bind.get(), self.stop.get()))
            target = core.detect_hypr_config(self.home)
            updates = {"OPENAI_API_KEY": self.key.get() or None, "OPENAI_BASE_URL": self.base_url.get() or None, "SKYDIVE_MODEL": self.fast.get(), "FALLBACK_MODELS": ",".join((self.code.get(), "gemini-flash-lite-latest"))}
            core.write_env(self.project / ".env", updates, self.dry_run)
            if self.write_files.get():
                bin_dir = self.home / ".local" / "bin"
                core.write_wrappers(bin_dir, self.project, self.lang.get(), self.fast.get(), self.code.get(), self.dry_run)
                core.update_hypr_config(target, bindings, bin_dir, self.dry_run)
            if self.make_venv.get() and not self.dry_run:
                subprocess.run([sys.executable, "-m", "venv", ".venv"], cwd=self.project, check=True)
                subprocess.run([str(self.project / ".venv/bin/python"), "-m", "pip", "install", "-r", "requirements.txt"], cwd=self.project, check=True)
            if self.reload.get() and not self.dry_run:
                subprocess.run(["hyprctl", "reload"], check=False)
            messagebox.showinfo(self.t("done"), "Dry-run complete." if self.dry_run else f"Done. Logs: $XDG_RUNTIME_DIR/deadeye-*.log")
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            messagebox.showerror("deadeye", str(exc).replace(self.key.get(), "***") if self.key.get() else str(exc))


def main() -> int:
    parser = argparse.ArgumentParser(description="deadeye graphical setup wizard")
    parser.add_argument("--dry-run", action="store_true", help="preview only; do not write files or reload Hyprland")
    args = parser.parse_args()
    try:
        import tkinter as tk
    except ModuleNotFoundError:
        print("tkinter is missing. Install it with: sudo pacman -S --needed tk", file=sys.stderr)
        return 1
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"Cannot open setup GUI: {exc}", file=sys.stderr)
        return 1
    SetupWizard(root, args.dry_run)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
