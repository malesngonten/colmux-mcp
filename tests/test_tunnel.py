"""Tes logika tunnel memakai ngrok palsu (stub). Tidak menyentuh ngrok asli.

Jalankan: PYTHONPATH=src python -m unittest discover -s tests -v
"""
import io
import json
import os
import shutil
import stat
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from colmux import tunnel as tn

URL_LINE = json.dumps({"msg": "started tunnel", "url": "https://abc123.ngrok-free.dev", "lvl": "info"})


def make_stub(d: Path, body: str) -> str:
    p = d / "ngrok"
    p.write_text("#!/usr/bin/env bash\n" + body)
    p.chmod(0o755)
    return str(p)


def wait_for(cond, timeout=6.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class ParsingTests(unittest.TestCase):
    def test_parse_url_json(self):
        self.assertEqual(tn.parse_url(URL_LINE), "https://abc123.ngrok-free.dev")

    def test_parse_url_ignores_other_lines(self):
        self.assertIsNone(tn.parse_url(json.dumps({"msg": "starting web service", "addr": "127.0.0.1:4040"})))
        self.assertIsNone(tn.parse_url("sampah bukan json"))
        self.assertIsNone(tn.parse_url(""))

    def test_parse_url_plain_text_fallback(self):
        self.assertEqual(tn.parse_url('lvl=info msg="started tunnel" url=https://x.ngrok.dev'), "https://x.ngrok.dev")

    def test_fatal_code(self):
        self.assertEqual(tn.fatal_code("... ERR_NGROK_108 ..."), "ERR_NGROK_108")
        self.assertIsNone(tn.fatal_code("... ERR_NGROK_9999 ..."))
        self.assertIsNone(tn.fatal_code("baris biasa"))

    def test_normalize_domain(self):
        self.assertEqual(tn.normalize_domain("https://a.ngrok-free.dev/"), "a.ngrok-free.dev")
        self.assertEqual(tn.normalize_domain("  a.ngrok-free.dev "), "a.ngrok-free.dev")
        self.assertIsNone(tn.normalize_domain(""))
        self.assertIsNone(tn.normalize_domain(None))


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_gets_url_calls_back_and_stops(self):
        stub = make_stub(self.dir, f"echo '{URL_LINE}'\nexec sleep 30\n")
        seen = []
        t = tn.NgrokTunnel(8123, on_url=seen.append, binary=stub)
        t.start()
        self.assertTrue(wait_for(lambda: t.url), "URL tidak terbaca")
        self.assertEqual(t.url, "https://abc123.ngrok-free.dev")
        self.assertEqual(seen, ["https://abc123.ngrok-free.dev"])
        t.stop()
        self.assertIsNotNone(t.proc.poll(), "proses ngrok masih hidup setelah stop()")

    def test_passes_port_log_flags_and_domain(self):
        stub = make_stub(self.dir, f"echo \"$@\" > '{self.dir}/argv.txt'\necho '{URL_LINE}'\nexec sleep 30\n")
        t = tn.NgrokTunnel(8123, domain="https://tetap.ngrok-free.dev/", binary=stub)
        t.start()
        self.assertTrue(wait_for(lambda: (self.dir / "argv.txt").exists() and t.url))
        argv = (self.dir / "argv.txt").read_text().strip()
        t.stop()
        self.assertIn("http 8123", argv)
        self.assertIn("--log stdout --log-format json", argv)
        self.assertIn("--url tetap.ngrok-free.dev", argv)

    def test_fatal_error_does_not_restart(self):
        stub = make_stub(self.dir, f"echo run >> '{self.dir}/runs.txt'\necho 'ERR_NGROK_108 batas sesi'\nexit 1\n")
        t = tn.NgrokTunnel(8123, binary=stub, backoff=lambda n: 0)
        t.start()
        t._thread.join(timeout=8)
        self.assertFalse(t._thread.is_alive())
        self.assertEqual(len((self.dir / "runs.txt").read_text().split()), 1)
        self.assertIn("ERR_NGROK_108", t.stopped_reason)

    def test_restarts_then_gives_up(self):
        stub = make_stub(self.dir, f"echo run >> '{self.dir}/runs.txt'\necho 'koneksi putus'\nexit 1\n")
        t = tn.NgrokTunnel(8123, binary=stub, max_restarts=2, backoff=lambda n: 0)
        t.start()
        t._thread.join(timeout=10)
        self.assertFalse(t._thread.is_alive())
        self.assertEqual(len((self.dir / "runs.txt").read_text().split()), 3)  # 1 awal + 2 percobaan ulang
        self.assertIn("menyerah", t.stopped_reason)

    def test_missing_binary_raises(self):
        t = tn.NgrokTunnel(8123, binary=None)
        t.binary = None
        with self.assertRaises(RuntimeError):
            t.start()


SRVUS_LINE = "1: https://abcdefghijklmnopqrstuvwxy2.srv.us/, https://tester.gh.srv.us/"


def make_ssh_stub(d: Path, body: str) -> str:
    p = d / "ssh"
    p.write_text("#!/usr/bin/env bash\n" + body)
    p.chmod(0o755)
    return str(p)


class SrvUsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        for p in (mock.patch.object(tn, "SRVUS_KEY", self.dir / "srvus_ed25519"),
                  mock.patch.object(tn, "SRVUS_KNOWN_HOSTS", self.dir / "known"),
                  mock.patch.object(tn, "ensure_srvus_key", lambda: self.dir / "srvus_ed25519")):
            p.start()
            self.addCleanup(p.stop)

    def test_parse_prefers_key_url_not_github_alias(self):
        self.assertEqual(tn.parse_srvus_url(SRVUS_LINE), "https://abcdefghijklmnopqrstuvwxy2.srv.us")
        self.assertIsNone(tn.parse_srvus_url("1: https://tester.gh.srv.us/"))
        self.assertIsNone(tn.parse_srvus_url("Warning: Permanently added 'srv.us' to the list of known hosts."))
        self.assertIsNone(tn.parse_srvus_url(""))

    def test_gets_url_and_builds_expected_command(self):
        stub = make_ssh_stub(self.dir, f"echo \"$@\" > '{self.dir}/argv.txt'\necho '{SRVUS_LINE}'\nexec sleep 30\n")
        seen = []
        t = tn.make_tunnel("srvus", 8123, on_url=seen.append)
        self.assertIsInstance(t, tn.SrvUsTunnel)
        t.binary = stub
        t.start()
        self.assertTrue(wait_for(lambda: t.url and (self.dir / "argv.txt").exists()))
        argv = (self.dir / "argv.txt").read_text()
        t.stop()
        self.assertEqual(seen, ["https://abcdefghijklmnopqrstuvwxy2.srv.us"])
        self.assertIn("srv.us -R 1:127.0.0.1:8123", argv)
        self.assertIn("-T", argv.split())
        self.assertIn("BatchMode=yes", argv)
        self.assertIn("IdentitiesOnly=yes", argv)
        self.assertIn(str(self.dir / "srvus_ed25519"), argv)

    def test_rejected_key_is_fatal_and_not_retried(self):
        stub = make_ssh_stub(self.dir, f"echo run >> '{self.dir}/runs.txt'\n"
                                       "echo 'root@srv.us: Permission denied (publickey).'\nexit 255\n")
        t = tn.SrvUsTunnel(8123, binary=stub, backoff=lambda n: 0)
        t.start()
        t._thread.join(timeout=8)
        self.assertFalse(t._thread.is_alive())
        self.assertEqual(len((self.dir / "runs.txt").read_text().split()), 1)
        self.assertIn("publickey", t.stopped_reason)

    def test_reconnects_after_drop(self):
        stub = make_ssh_stub(self.dir, f"echo run >> '{self.dir}/runs.txt'\necho '{SRVUS_LINE}'\nexit 255\n")
        t = tn.SrvUsTunnel(8123, binary=stub, max_restarts=2, backoff=lambda n: 0)
        t.start()
        t._thread.join(timeout=10)
        self.assertEqual(len((self.dir / "runs.txt").read_text().split()), 3)

    def test_missing_ssh_raises(self):
        t = tn.SrvUsTunnel(8123, binary=None)
        t.binary = None
        with self.assertRaises(RuntimeError):
            t.start()


@unittest.skipUnless(shutil.which("ssh-keygen"), "ssh-keygen tidak ada")
class SrvUsKeyTests(unittest.TestCase):
    def test_key_created_once_with_private_mode(self):
        with tempfile.TemporaryDirectory() as d:
            key = Path(d) / "srvus_ed25519"
            with mock.patch.object(tn, "SRVUS_KEY", key), mock.patch.object(tn.config, "ensure_dirs"):
                tn.ensure_srvus_key()
                first = key.read_bytes()
                self.assertTrue(key.with_name(key.name + ".pub").exists())
                self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)
                tn.ensure_srvus_key()
                self.assertEqual(key.read_bytes(), first, "kunci tidak boleh diganti, URL ikut berubah")


class InstallTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name)
        p = mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": "/nonexistent"})
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def tgz(name: str, script: str) -> bytes:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            data = script.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            tf.addfile(info, io.BytesIO(data))
        return buf.getvalue()

    def test_machine_arch(self):
        for machine, arch in (("aarch64", "arm64"), ("x86_64", "amd64"), ("armv7l", "arm"), ("i686", "386")):
            with mock.patch.object(tn.platform, "machine", return_value=machine):
                self.assertEqual(tn.machine_arch(), arch)
        with mock.patch.object(tn.platform, "machine", return_value="riscv64"):
            self.assertIsNone(tn.machine_arch())

    def test_install_ngrok_downloads_extracts_and_verifies(self):
        urls = []
        blob = self.tgz("ngrok", "#!/bin/sh\necho ngrok version 3.0.0\n")
        with mock.patch.object(tn, "_download", lambda url, timeout=180: urls.append(url) or blob), \
             mock.patch.object(tn.platform, "machine", return_value="aarch64"):
            path = tn.install_ngrok()
        self.assertEqual(path, self.home / ".local" / "bin" / "ngrok")
        self.assertTrue(os.access(path, os.X_OK))
        self.assertEqual(urls, ["https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-linux-arm64.tgz"])
        self.assertEqual(tn.find_ngrok(), str(path))  # ketemu walau ~/.local/bin belum ada di PATH

    def test_install_ngrok_rejects_broken_binary(self):
        blob = self.tgz("ngrok", "#!/bin/sh\nexit 3\n")
        with mock.patch.object(tn, "_download", lambda url, timeout=180: blob), \
             mock.patch.object(tn.platform, "machine", return_value="x86_64"):
            with self.assertRaises(tn.InstallError):
                tn.install_ngrok()
        self.assertFalse((self.home / ".local" / "bin" / "ngrok").exists())

    def test_install_ngrok_rejects_archive_without_ngrok(self):
        blob = self.tgz("lain", "x")
        with mock.patch.object(tn, "_download", lambda url, timeout=180: blob), \
             mock.patch.object(tn.platform, "machine", return_value="x86_64"):
            with self.assertRaises(tn.InstallError):
                tn.install_ngrok()

    def test_install_ngrok_unknown_arch(self):
        with mock.patch.object(tn.platform, "machine", return_value="riscv64"):
            with self.assertRaises(tn.InstallError):
                tn.install_ngrok()

    def test_download_failure_is_install_error(self):
        with mock.patch.object(tn.urllib.request, "urlopen", side_effect=OSError("offline")):
            with self.assertRaises(tn.InstallError):
                tn._download("https://example.invalid/x")


if __name__ == "__main__":
    unittest.main()
