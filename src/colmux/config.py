"""Konfigurasi dan lokasi file. Semua bisa diubah lewat environment variable."""
import os
import secrets
import shutil
from pathlib import Path

APP = "colmux"
LEGACY_APP = "termux-mcp"  # nama lama; konfigurasinya disalin otomatis sekali saja


def _env(name: str, default):
    """COLMUX_* dulu, lalu TERMUX_MCP_* (nama lama) supaya pengaturan lama tetap jalan."""
    return os.environ.get(f"COLMUX_{name}") or os.environ.get(f"TERMUX_MCP_{name}") or default


env = _env  # dipakai modul lain


_default_home = Path.home() / ".config" / APP
CONFIG_DIR = Path(_env("HOME", _default_home)).expanduser()
TOKEN_FILE = CONFIG_DIR / "token"
LOG_FILE = CONFIG_DIR / "audit.log"
PLUGIN_DIR = CONFIG_DIR / "plugins"

# Folder kerja: semua tool file hanya boleh menyentuh isi folder ini.
WORKSPACE = Path(_env("WORKSPACE", Path.home() / "workspace")).expanduser()
JOBDIR = WORKSPACE / ".jobs"

# Matikan tool tertentu, contoh: COLMUX_DISABLE=delete_path,http_fetch
DISABLED = {t.strip() for t in _env("DISABLE", "").split(",") if t.strip()}

SHELL = "/bin/bash" if os.path.exists("/bin/bash") else "/bin/sh"
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".jobs", "target", ".cache"}


def migrate_legacy():
    """Pindahan dari nama lama: salin ~/.config/termux-mcp ke ~/.config/colmux kalau yang baru belum ada.
    Disalin (bukan dipindah) supaya server lama yang masih jalan tidak terganggu; token ikut, jadi konektor tetap valid."""
    if CONFIG_DIR != _default_home or CONFIG_DIR.exists():
        return
    old = Path.home() / ".config" / LEGACY_APP
    if not old.is_dir():
        return
    try:
        shutil.copytree(old, CONFIG_DIR, ignore=shutil.ignore_patterns("state.json", "*.log", "*.tmp"))
        os.chmod(CONFIG_DIR, 0o700)
        print(f"[colmux] pengaturan lama disalin dari {old} ke {CONFIG_DIR}", flush=True)
    except OSError as e:
        print(f"[colmux] gagal menyalin pengaturan lama: {e}", flush=True)


def ensure_dirs():
    migrate_legacy()
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(CONFIG_DIR, 0o700)
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    JOBDIR.mkdir(parents=True, exist_ok=True)


def new_token() -> str:
    ensure_dirs()
    token = secrets.token_urlsafe(32)
    TOKEN_FILE.write_text(token)
    os.chmod(TOKEN_FILE, 0o600)
    return token


def load_token() -> str:
    """Baca token; kalau belum ada, bikin yang baru (acak, 256-bit)."""
    migrate_legacy()
    if TOKEN_FILE.exists():
        t = TOKEN_FILE.read_text().strip()
        if t:
            return t
    return new_token()
