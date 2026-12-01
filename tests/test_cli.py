"""Tes CLI: pilihan tunnel, alias perintah, pindahan konfigurasi dari nama lama, dan installer."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from colmux import cli, config, tunnel as tn

ROOT = Path(__file__).resolve().parent.parent


class ResolveProviderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        for p in (mock.patch.object(tn, "TUNNEL_FILE", Path(self._tmp.name) / "tunnel.json"),
                  mock.patch.dict(os.environ, {}, clear=False)):
            p.start()
            self.addCleanup(p.stop)
        for k in ("COLMUX_TUNNEL", "TERMUX_MCP_TUNNEL"):
            os.environ.pop(k, None)

    def test_default_is_srvus(self):
        self.assertEqual(cli.resolve_provider(None), "srvus")

    def test_argument_beats_env_and_none_disables(self):
        os.environ["COLMUX_TUNNEL"] = "cloudflare"
        self.assertEqual(cli.resolve_provider("ngrok"), "ngrok")
        self.assertEqual(cli.resolve_provider(None), "cloudflare")
        self.assertIsNone(cli.resolve_provider("none"))

    def test_legacy_env_name_still_works(self):
        os.environ["TERMUX_MCP_TUNNEL"] = "ngrok"
        self.assertEqual(cli.resolve_provider(None), "ngrok")

    def test_unknown_provider_exits(self):
        with self.assertRaises(SystemExit):
            cli.resolve_provider("aneh")


class ParserTests(unittest.TestCase):
    def test_start_and_legacy_ui_alias_open_the_panel(self):
        p = cli.build_parser()
        self.assertIs(p.parse_args(["start"]).fn, cli.cmd_start)
        self.assertIs(p.parse_args(["ui", "--no-open"]).fn, cli.cmd_start)

    def test_serve_accepts_every_provider_and_none(self):
        p = cli.build_parser()
        for name in tn.PROVIDERS + ("none",):
            self.assertEqual(p.parse_args(["serve", "--tunnel", name]).tunnel, name)
        self.assertIsNone(p.parse_args(["serve"]).tunnel)


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name)
        self.new = self.home / ".config" / "colmux"
        self.old = self.home / ".config" / "termux-mcp"
        self.old.mkdir(parents=True)
        (self.old / "token").write_text("token-lama")
        (self.old / "tunnel.json").write_text('{"domain": "a.ngrok-free.dev"}')
        (self.old / "state.json").write_text("{}")
        (self.old / "serve.log").write_text("log")
        for p in (mock.patch.dict(os.environ, {"HOME": str(self.home)}),
                  mock.patch.object(config, "CONFIG_DIR", self.new),
                  mock.patch.object(config, "_default_home", self.new),
                  mock.patch.object(config, "TOKEN_FILE", self.new / "token")):
            p.start()
            self.addCleanup(p.stop)

    def test_copies_token_and_settings_but_not_state_or_logs(self):
        config.migrate_legacy()
        self.assertEqual((self.new / "token").read_text(), "token-lama")
        self.assertTrue((self.new / "tunnel.json").exists())
        self.assertFalse((self.new / "state.json").exists())
        self.assertFalse((self.new / "serve.log").exists())
        self.assertTrue((self.old / "token").exists(), "folder lama harus utuh (server lama mungkin masih jalan)")

    def test_load_token_migrates_first_so_connector_stays_valid(self):
        self.assertEqual(config.load_token(), "token-lama")

    def test_existing_new_dir_is_never_overwritten(self):
        self.new.mkdir(parents=True)
        (self.new / "token").write_text("token-baru")
        config.migrate_legacy()
        self.assertEqual((self.new / "token").read_text(), "token-baru")


class InstallScriptTests(unittest.TestCase):
    def test_syntax_is_valid(self):
        r = subprocess.run(["bash", "-n", str(ROOT / "install.sh")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_installs_command_into_a_folder_on_path(self):
        text = (ROOT / "install.sh").read_text()
        self.assertIn('name = "colmux"', text)
        self.assertIn("LINK_DIR", text)
        self.assertIn("# colmux", text)  # penanda baris PATH di ~/.bashrc supaya tidak dobel
        self.assertNotIn("proyek", text)


if __name__ == "__main__":
    unittest.main()
