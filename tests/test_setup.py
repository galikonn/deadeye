from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import setup_core as core


class SetupCoreTests(unittest.TestCase):
    def test_translation_keys_match(self) -> None:
        self.assertTrue(core.validate_translations())
        self.assertEqual(set(core.TRANSLATIONS["ru"]), set(core.TRANSLATIONS["en"]))

    def test_env_merge_preserves_key_unknown_values_and_permissions(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / ".env"
            path.write_text("OPENAI_API_KEY=old-secret\nOTHER=keep\nSKYDIVE_MODEL=old\n", encoding="utf-8")
            core.write_env(path, {"OPENAI_API_KEY": "", "OPENAI_BASE_URL": "https://gateway", "SKYDIVE_MODEL": "fast", "FALLBACK_MODELS": "code"})
            text = path.read_text(encoding="utf-8")
            self.assertIn("OPENAI_API_KEY=old-secret", text)
            self.assertIn("OTHER=keep", text)
            self.assertIn("SKYDIVE_MODEL=fast", text)
            self.assertIn("OPENAI_BASE_URL=https://gateway", text)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            self.assertNotIn("old-secret", core.write_env(path, {"OPENAI_API_KEY": ""}, dry_run=True))

    def test_wrappers_are_dynamic_private_and_shell_valid(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            paths = core.write_wrappers(root / "bin", root / "project", "en", "fast", "code")
            self.assertEqual(len(paths), 4)
            for path in paths:
                text = path.read_text(encoding="utf-8")
                self.assertNotIn("/home/arch", text)
                self.assertNotIn("notify-send", text)
                self.assertTrue(os.stat(path).st_mode & 0o100)
                subprocess.run(["bash", "-n", str(path)], check=True)
            self.assertIn("--once --model fast", paths[0].read_text(encoding="utf-8"))
            self.assertIn("kill -TERM", paths[2].read_text(encoding="utf-8"))
            self.assertIn("--watch-toggle", paths[3].read_text(encoding="utf-8"))

    def test_lua_config_update_idempotent_and_conflicts(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = root / "keybinds.lua"
            config.write_text('hl.bind("SUPER + Q", hl.dsp.window.close())\n', encoding="utf-8")
            target = core.ConfigTarget(config, "lua")
            bindings = core.Bindings()
            first = core.update_hypr_config(target, bindings, root / "bin")
            second = core.update_hypr_config(target, bindings, root / "bin")
            self.assertEqual(first, second)
            self.assertEqual(second.count(core.BLOCK_BEGIN), 1)
            self.assertIn('SUPER + SHIFT + W', second)
            self.assertIn('deadeye-watch', second)
            self.assertTrue(config.with_suffix(".lua.bak").exists())
            config.write_text('hl.bind("SUPER + SHIFT + D", hl.dsp.exec_cmd("other"))\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"SUPER\+SHIFT\+D"):
                core.update_hypr_config(target, bindings, root / "bin")

    def test_classic_config_and_dry_run_do_not_write(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = root / "hyprland.conf"
            target = core.ConfigTarget(config, "conf")
            preview = core.update_hypr_config(target, core.Bindings(), root / "bin", dry_run=True)
            self.assertIn("bind = SUPER SHIFT D, exec", preview)
            self.assertIn("bind = SUPER SHIFT W, exec", preview)
            self.assertFalse(config.exists())
            paths = core.write_wrappers(root / "bin", root / "project", "ru", "fast", "code", dry_run=True)
            self.assertFalse(any(path.exists() for path in paths))
            env = root / ".env"
            core.write_env(env, {"OPENAI_API_KEY": "private", "SKYDIVE_MODEL": "fast"}, dry_run=True)
            self.assertFalse(env.exists())

    def test_duplicate_hotkeys_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "unique"):
            core.validate_bindings(core.Bindings("SUPER+SHIFT+D", "SUPER+SHIFT+C", "SUPER+SHIFT+X", "SUPER+SHIFT+D"))

    def test_binding_paths_with_spaces_are_shell_quoted(self) -> None:
        target = core.ConfigTarget(Path("/tmp/keybinds.lua"), "lua")
        lua = core.binding_block(target, core.Bindings(), Path("/home/test user/.local/bin"))
        self.assertIn('exec_cmd("\'/home/test user/.local/bin/deadeye-watch\'")', lua)
        conf = core.binding_block(core.ConfigTarget(Path("/tmp/hyprland.conf"), "conf"),
                                  core.Bindings(), Path("/home/test user/.local/bin"))
        self.assertIn("exec, '/home/test user/.local/bin/deadeye-watch'", conf)


if __name__ == "__main__":
    unittest.main(verbosity=2)
