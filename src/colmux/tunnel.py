"""Tunnel otomatis: jalankan srv.us (reverse SSH), ngrok, atau Cloudflare sebagai proses anak,
baca URL publiknya, dan nyalakan ulang kalau putus.

Default: srv.us, tanpa akun. URL-nya diturunkan dari kunci SSH khusus colmux (srvus_ed25519 di folder
konfigurasi), jadi tetap sama selama kunci itu tidak dihapus. Pengaturan (domain statis ngrok) disimpan di
tunnel.json. Authtoken ngrok disimpan oleh ngrok sendiri lewat `ngrok config add-authtoken`; colmux tidak
menyimpan atau mencatat authtoken.
"""
import collections
import io
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from pathlib import Path
from . import config

TUNNEL_FILE = config.CONFIG_DIR / "tunnel.json"
SRVUS_HOST = "srv.us"
SRVUS_KEY = config.CONFIG_DIR / "srvus_ed25519"
SRVUS_KNOWN_HOSTS = config.CONFIG_DIR / "srvus_known_hosts"

# Kode error ngrok yang percuma di-retry: berhenti dan tampilkan petunjuk.
FATAL_HINTS = {
    "ERR_NGROK_105": "authtoken tidak valid. Jalankan: colmux tunnel setup",
    "ERR_NGROK_107": "authtoken tidak valid. Jalankan: colmux tunnel setup",
    "ERR_NGROK_4018": "belum ada authtoken ngrok. Jalankan: colmux tunnel setup",
    "ERR_NGROK_108": "akun ngrok dibatasi jumlah sesi agent. Matikan ngrok lain yang sedang jalan.",
    "ERR_NGROK_334": "domain itu sedang dipakai tunnel lain yang masih online. Matikan yang lama dulu.",
}
_ERR_RE = re.compile(r"ERR_NGROK_\d+")
_URL_RE = re.compile(r"url=(https://\S+)")
_CF_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
# URL srv.us berbentuk https://<hash-kunci>.srv.us; URL subdomain GitHub (…gh.srv.us) sengaja tidak dipakai.
_SRVUS_URL_RE = re.compile(r"https://[a-z0-9-]+\.srv\.us(?=[/,\s]|$)")
SRVUS_HINTS = {
    "publickey": "kunci SSH ditolak srv.us. Hapus srvus_ed25519* di folder konfigurasi colmux, lalu coba lagi "
                 "(URL akan berganti).",
}

PROVIDERS = ("srvus", "ngrok", "cloudflare")
DEFAULT_PROVIDER = "srvus"
LABELS = {"srvus": "srv.us", "ngrok": "ngrok", "cloudflare": "Cloudflare"}


class InstallError(RuntimeError):
    pass


def _local_bin_dirs() -> list[Path]:
    """Folder pasang tanpa root. Dicek juga kalau belum ada di PATH (mis. shell non-login)."""
    dirs = [Path.home() / ".local" / "bin"]
    if os.environ.get("PREFIX"):
        dirs.append(Path(os.environ["PREFIX"]) / "bin")
    return dirs


def _which(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for d in _local_bin_dirs():
        p = d / name
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None


def find_ngrok():
    return _which("ngrok")


def find_cloudflared():
    return _which("cloudflared")


def find_ssh():
    return _which("ssh")


def machine_arch() -> str | None:
    return {"aarch64": "arm64", "arm64": "arm64", "x86_64": "amd64", "amd64": "amd64",
            "armv7l": "arm", "armv8l": "arm", "i686": "386", "i386": "386"}.get(platform.machine().lower())


NGROK_URL = "https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-linux-{arch}.tgz"
CLOUDFLARED_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-{arch}"
MAX_DOWNLOAD = 150 * 1024 * 1024


def _download(url: str, timeout: int = 180) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "colmux"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(MAX_DOWNLOAD + 1)
    except OSError as e:
        raise InstallError(f"gagal mengunduh ({e}). Cek koneksi internet.") from e
    if len(data) > MAX_DOWNLOAD:
        raise InstallError("unduhan terlalu besar, dibatalkan")
    return data


def _put_binary(name: str, data: bytes) -> Path:
    """Tulis binary ke ~/.local/bin dan pastikan benar-benar bisa dijalankan."""
    dest = Path.home() / ".local" / "bin"
    dest.mkdir(parents=True, exist_ok=True)
    tmp = dest / f".{name}.part"
    tmp.write_bytes(data)
    os.chmod(tmp, 0o755)
    final = dest / name
    os.replace(tmp, final)
    try:
        r = subprocess.run([str(final), "version" if name == "ngrok" else "--version"], capture_output=True,
                           timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        final.unlink(missing_ok=True)
        raise InstallError(f"{name} terunduh tapi tidak bisa dijalankan di perangkat ini: {e}") from e
    if r.returncode != 0:
        final.unlink(missing_ok=True)
        raise InstallError(f"{name} terunduh tapi gagal dijalankan (kode {r.returncode})")
    return final


def install_ngrok() -> Path:
    """Unduh ngrok resmi (bin.equinox.io, milik ngrok) untuk arsitektur perangkat ini ke ~/.local/bin."""
    arch = machine_arch()
    if not arch:
        raise InstallError(f"arsitektur {platform.machine()} tidak dikenali. Pasang manual: https://ngrok.com/download")
    data = _download(NGROK_URL.format(arch=arch))
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
            member = next((m for m in tf.getmembers() if m.isfile() and Path(m.name).name == "ngrok"), None)
            if member is None:
                raise InstallError("arsip ngrok tidak berisi file ngrok")
            blob = tf.extractfile(member).read()
    except (tarfile.TarError, OSError, EOFError) as e:
        raise InstallError(f"arsip ngrok rusak: {e}") from e
    return _put_binary("ngrok", blob)


def install_cloudflared() -> Path:
    """Termux asli: pkg install cloudflared. Selain itu unduh binary resmi dari GitHub ke ~/.local/bin."""
    if shutil.which("pkg"):
        r = subprocess.run(["pkg", "install", "-y", "cloudflared"], stdin=subprocess.DEVNULL)
        found = find_cloudflared()
        if r.returncode == 0 and found:
            return Path(found)
    arch = machine_arch()
    if not arch:
        raise InstallError(f"arsitektur {platform.machine()} tidak dikenali. Lihat https://github.com/cloudflare/cloudflared/releases")
    return _put_binary("cloudflared", _download(CLOUDFLARED_URL.format(arch=arch)))


def install_ssh() -> str:
    """Pasang klien OpenSSH lewat pkg (Termux) atau apt-get (Ubuntu/Debian; perlu root atau sudo)."""
    if find_ssh():
        return find_ssh()
    is_root = hasattr(os, "geteuid") and os.geteuid() == 0
    if shutil.which("pkg"):
        cmds = [["pkg", "install", "-y", "openssh"]]
    elif shutil.which("apt-get"):
        pre = [] if is_root else (["sudo"] if shutil.which("sudo") else None)
        if pre is None:
            raise InstallError("butuh root atau sudo untuk memasang OpenSSH. Jalankan: apt-get install openssh-client")
        cmds = [pre + ["apt-get", "update", "-y"], pre + ["apt-get", "install", "-y", "openssh-client"]]
    else:
        raise InstallError("pasang klien OpenSSH (perintah ssh) secara manual")
    for c in cmds:
        subprocess.run(c, stdin=subprocess.DEVNULL)
    found = find_ssh()
    if not found:
        raise InstallError("gagal memasang OpenSSH. Pasang manual lalu coba lagi.")
    return found


def parse_srvus_url(line: str) -> str | None:
    """Ambil URL publik berbasis kunci dari output srv.us, mis. '1: https://abc….srv.us/, https://nama.gh.srv.us/'."""
    m = _SRVUS_URL_RE.search(line or "")
    return m.group(0) if m else None


def ensure_srvus_key() -> Path:
    """Buat kunci SSH khusus colmux kalau belum ada. Kunci inilah yang menentukan URL srv.us (jangan dihapus)."""
    config.ensure_dirs()
    if not SRVUS_KEY.exists():
        keygen = _which("ssh-keygen")
        if not keygen:
            raise RuntimeError("ssh-keygen tidak ditemukan. Pasang OpenSSH client.")
        r = subprocess.run([keygen, "-q", "-t", "ed25519", "-N", "", "-C", "colmux", "-f", str(SRVUS_KEY)],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("gagal membuat kunci SSH: " + (r.stderr or r.stdout).strip())
    os.chmod(SRVUS_KEY, 0o600)
    return SRVUS_KEY


def parse_cloudflare_url(line: str) -> str | None:
    """Ambil URL trycloudflare.com dari satu baris log cloudflared."""
    m = _CF_URL_RE.search(line or "")
    return m.group(0) if m else None


def ngrok_add_authtoken(token: str) -> tuple[bool, str]:
    """Simpan authtoken lewat `ngrok config add-authtoken`. Mengembalikan (berhasil, pesan)."""
    binary = find_ngrok()
    if not binary:
        return False, "ngrok belum terpasang"
    try:
        r = subprocess.run([binary, "config", "add-authtoken", token], capture_output=True, text=True, timeout=20,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"gagal menjalankan ngrok: {e}"
    if r.returncode != 0:
        return False, "authtoken ditolak atau gagal disimpan"
    return True, "ok"


def load_settings() -> dict:
    try:
        return json.loads(TUNNEL_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_settings(data: dict):
    config.ensure_dirs()
    TUNNEL_FILE.write_text(json.dumps(data, indent=2))
    os.chmod(TUNNEL_FILE, 0o600)


def normalize_domain(domain: str | None) -> str | None:
    if not domain:
        return None
    d = domain.strip().removeprefix("https://").removeprefix("http://").strip("/")
    return d or None


def _ngrok_config_paths() -> list[Path]:
    paths = []
    binary = find_ngrok()
    if binary:
        try:
            out = subprocess.run([binary, "config", "check"], capture_output=True, text=True, timeout=10,
                                 stdin=subprocess.DEVNULL).stdout
            m = re.search(r"at (\S+)", out)
            if m:
                paths.append(Path(m.group(1)))
        except (OSError, subprocess.TimeoutExpired):
            pass
    paths += [Path.home() / ".config" / "ngrok" / "ngrok.yml", Path.home() / ".ngrok2" / "ngrok.yml"]
    return paths


def ngrok_saved_authtoken() -> str:
    """Authtoken yang tersimpan di config ngrok, atau string kosong. Hanya untuk ditampilkan ke pemilik perangkat."""
    for p in _ngrok_config_paths():
        try:
            m = re.search(r"^\s*authtoken\s*:\s*['\"]?([^\s'\"#]+)", p.read_text(), re.M)
        except OSError:
            continue
        if m:
            return m.group(1)
    return ""


def ngrok_has_authtoken() -> bool:
    """Cek apakah ada authtoken di config ngrok."""
    return bool(ngrok_saved_authtoken())


def parse_url(line: str) -> str | None:
    """Ambil URL publik dari satu baris log ngrok (format json, dengan cadangan teks biasa)."""
    line = line.strip()
    if not line:
        return None
    try:
        obj = json.loads(line)
        if isinstance(obj, dict) and obj.get("msg") == "started tunnel" and str(obj.get("url", "")).startswith("https://"):
            return obj["url"]
        return None
    except ValueError:
        pass
    m = _URL_RE.search(line)
    return m.group(1) if m and "started tunnel" in line else None


def fatal_code(line: str) -> str | None:
    for code in _ERR_RE.findall(line):
        if code in FATAL_HINTS:
            return code
    return None


class NgrokTunnel:
    NAME = "ngrok"
    HINTS = FATAL_HINTS

    def __init__(self, port: int, domain: str | None = None, on_url=None, binary: str | None = None,
                 max_restarts: int = 5, backoff=lambda n: min(2 ** n, 30)):
        self.port = port
        self.domain = normalize_domain(domain)
        self.on_url = on_url
        self.binary = binary or find_ngrok()
        self.max_restarts = max_restarts
        self.backoff = backoff
        self.url = None
        self.proc = None
        self.stopped_reason = None
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if not self.binary:
            raise RuntimeError(f"{self.NAME} tidak ditemukan. Pasang dulu.")
        self._thread = threading.Thread(target=self._run, name="ngrok-tunnel", daemon=True)
        self._thread.start()

    def _parse(self, line):
        return parse_url(line)

    def _fatal(self, line):
        return fatal_code(line)

    def _cmd(self):
        cmd = [self.binary, "http", str(self.port), "--log", "stdout", "--log-format", "json"]
        if self.domain:
            cmd += ["--url", self.domain]
        return cmd

    def _run(self):
        fails = 0
        while not self._stop.is_set():
            started = time.time()
            recent = collections.deque(maxlen=5)
            try:
                self.proc = subprocess.Popen(self._cmd(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL, text=True, errors="replace", start_new_session=True)
            except OSError as e:
                self.stopped_reason = f"gagal menjalankan {self.NAME}: {e}"
                print(f"[tunnel] {self.stopped_reason}", file=sys.stderr)
                return
            fatal = None
            for line in self.proc.stdout:
                recent.append(line.strip())
                url = self._parse(line)
                if url and url != self.url:
                    self.url = url
                    if self.on_url:
                        self.on_url(url)
                fatal = fatal or self._fatal(line)
            self.proc.wait()
            self.proc.stdout.close()
            self.url = None
            if self._stop.is_set():
                return
            if fatal:
                self.stopped_reason = f"{fatal}: {self.HINTS[fatal]}"
                print(f"[tunnel] berhenti. {self.stopped_reason}", file=sys.stderr)
                return
            if time.time() - started > 60:
                fails = 0
            fails += 1
            if fails > self.max_restarts:
                self.stopped_reason = f"{self.NAME} terus berhenti; menyerah. Log terakhir: " + (recent[-1] if recent else "-")
                print(f"[tunnel] {self.stopped_reason}", file=sys.stderr)
                return
            wait = self.backoff(fails)
            print(f"[tunnel] {self.NAME} berhenti (kode {self.proc.returncode}), mencoba lagi dalam {wait}s ({fails}/{self.max_restarts})",
                  file=sys.stderr)
            if self._stop.wait(wait):
                return

    def stop(self):
        self._stop.set()
        p = self.proc
        if p and p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
                p.wait(timeout=5)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        if self._thread:
            self._thread.join(timeout=3)


class CloudflareTunnel(NgrokTunnel):
    """Cloudflare Quick Tunnel: tanpa akun, URL *.trycloudflare.com acak dan berubah tiap start."""
    NAME = "cloudflared"

    def __init__(self, port: int, domain: str | None = None, on_url=None, binary: str | None = None, **kw):
        super().__init__(port, None, on_url=on_url, binary=binary or find_cloudflared(), **kw)

    def _parse(self, line):
        return parse_cloudflare_url(line)

    def _fatal(self, line):
        return None

    def _cmd(self):
        return [self.binary, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{self.port}"]


class SrvUsTunnel(NgrokTunnel):
    """Reverse SSH port forwarding ke srv.us: tanpa akun, URL https tetap selama kunci SSH sama.
    ssh jalan sebagai proses anak; srv.us mencetak URL publiknya di output ssh."""
    NAME = "srv.us"
    HINTS = SRVUS_HINTS

    def __init__(self, port: int, domain: str | None = None, on_url=None, binary: str | None = None, **kw):
        super().__init__(port, None, on_url=on_url, binary=binary or find_ssh(), **kw)

    def start(self):
        if not self.binary:
            raise RuntimeError("ssh tidak ditemukan. Pasang OpenSSH client.")
        ensure_srvus_key()
        super().start()

    def _parse(self, line):
        return parse_srvus_url(line)

    def _fatal(self, line):
        return "publickey" if "Permission denied (publickey" in line else None

    def _cmd(self):
        return [self.binary, "-T", "-i", str(SRVUS_KEY),
                "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
                "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={SRVUS_KNOWN_HOSTS}",
                "-o", "ServerAliveInterval=20", "-o", "ServerAliveCountMax=3",
                "-o", "ExitOnForwardFailure=yes",
                SRVUS_HOST, "-R", f"1:127.0.0.1:{self.port}"]


def make_tunnel(provider: str, port: int, domain: str | None = None, on_url=None):
    if provider == "srvus":
        return SrvUsTunnel(port, on_url=on_url)
    if provider == "ngrok":
        return NgrokTunnel(port, domain, on_url=on_url)
    if provider == "cloudflare":
        return CloudflareTunnel(port, on_url=on_url)
    raise ValueError(f"penyedia tunnel tidak dikenal: {provider}")
