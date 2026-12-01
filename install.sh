#!/usr/bin/env bash
# Installer Colmux (colok Termux). Sengaja pendek dan mudah dibaca: baca dulu sebelum dijalankan.
# Yang dilakukan: (1) pasang python/git/ssh kalau belum ada, (2) pasang paket ini ke lingkungan Python
# tersembunyi di ~/.local/share/colmux (venv; Python modern menolak pip install global, jadi ini cara
# yang bersih dan tidak perlu disentuh pengguna), (3) taruh perintah `colmux` di folder yang sudah ada
# di PATH (kalau tidak ada, PATH diatur otomatis di ~/.bashrc), (4) buat token acak.
# ngrok dan cloudflared tidak dipasang di sini; keduanya dipasang otomatis saat dibutuhkan.
set -euo pipefail

REPO_URL="${COLMUX_REPO:-https://github.com/malesngonten/termux-mcp-bridge.git}"
REF="${COLMUX_REF:-main}"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/colmux"
LOCAL_BIN="$HOME/.local/bin"

say() { printf '\n==> %s\n' "$*"; }
as_root() { if [ "$(id -u)" -eq 0 ] || ! command -v sudo >/dev/null 2>&1; then "$@"; else sudo "$@"; fi; }

say "Cek python, git, dan ssh"
need=0
command -v python3 >/dev/null 2>&1 || need=1
command -v git >/dev/null 2>&1 || need=1
command -v ssh >/dev/null 2>&1 || need=1   # dipakai tunnel srv.us (default)
python3 -c 'import venv, ensurepip' >/dev/null 2>&1 || need=1
if [ "$need" -eq 1 ]; then
  if command -v pkg >/dev/null 2>&1; then
    pkg install -y python git openssh
  elif command -v apt-get >/dev/null 2>&1; then
    as_root apt-get update -y
    as_root apt-get install -y python3 python3-venv python3-pip git openssh-client
  else
    echo "Paket manager tidak dikenali. Pasang python3 (>=3.10, dengan venv), git, dan ssh secara manual." >&2
    exit 1
  fi
fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' \
  || { echo "Butuh Python 3.10 atau lebih baru." >&2; exit 1; }

say "Ambil kode"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
if [ -n "$HERE" ] && grep -qs 'name = "colmux"' "$HERE/pyproject.toml"; then
  SRC="$HERE"
  echo "Memakai kode lokal: $SRC"
else
  SRC="$DATA/src"
  mkdir -p "$DATA"
  if [ -d "$SRC/.git" ]; then
    git -C "$SRC" fetch --depth 1 origin "$REF"
    git -C "$SRC" checkout -q FETCH_HEAD
  else
    rm -rf "$SRC"
    git clone --depth 1 --branch "$REF" "$REPO_URL" "$SRC"
  fi
fi

say "Pasang paket"
mkdir -p "$DATA"
python3 -m venv "$DATA/venv"
"$DATA/venv/bin/pip" install --quiet --upgrade pip
"$DATA/venv/bin/pip" install --quiet "$SRC"

say "Pasang perintah colmux"
# Pilih folder yang sudah ada di PATH supaya perintah langsung bisa dipakai tanpa langkah tambahan.
if [ -n "${PREFIX:-}" ] && [ -d "$PREFIX/bin" ] && [ -w "$PREFIX/bin" ]; then
  LINK_DIR="$PREFIX/bin"            # Termux
elif [ -d /usr/local/bin ] && [ -w /usr/local/bin ]; then
  LINK_DIR=/usr/local/bin           # root di Ubuntu/Debian (termasuk proot-distro)
else
  LINK_DIR="$LOCAL_BIN"
  mkdir -p "$LINK_DIR"
fi
ln -sf "$DATA/venv/bin/colmux" "$LINK_DIR/colmux"
# Nama lama (termux-mcp) tetap jalan kalau sebelumnya sudah terpasang.
for d in "$LINK_DIR" "$LOCAL_BIN"; do
  if [ -L "$d/termux-mcp" ]; then ln -sf "$DATA/venv/bin/termux-mcp" "$d/termux-mcp"; fi
done

NEED_SHELL_RELOAD=0
case ":$PATH:" in
  *":$LINK_DIR:"*) ;;
  *)
    NEED_SHELL_RELOAD=1
    line="export PATH=\"$LINK_DIR:\$PATH\"  # colmux"
    for rc in "$HOME/.bashrc" "$HOME/.profile"; do
      if [ "$rc" = "$HOME/.bashrc" ] || [ -f "$rc" ]; then
        touch "$rc"
        grep -qsF "# colmux" "$rc" || printf '\n%s\n' "$line" >> "$rc"
      fi
    done
    ;;
esac

"$DATA/venv/bin/colmux" token >/dev/null 2>&1   # buat token kalau belum ada

cat <<MSG

Selesai. Colmux terpasang.

  colmux start     # buka panel setup (token, tunnel, konektor Claude)
  colmux doctor    # cek kesiapan

Tunnel default: srv.us (tanpa akun, URL tetap). ngrok dan Cloudflare tersedia sebagai opsi
dan dipasang otomatis kalau dipilih.
MSG
if [ "$NEED_SHELL_RELOAD" -eq 1 ]; then
  echo
  echo "PATH sudah diatur di ~/.bashrc. Jalankan 'exec bash' (atau buka sesi baru) agar perintah colmux dikenali."
fi
echo
echo "Baca SECURITY.md: tool ini memberi Claude akses shell ke perangkat ini."
