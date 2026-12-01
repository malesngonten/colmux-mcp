"""CLI: colmux start | serve | token | tunnel setup | doctor"""
import argparse
import getpass
import os
import shutil
import signal
import subprocess
import sys
from . import __version__, config
from . import state
from . import tunnel as tn


def _copy_clipboard(text: str) -> bool:
    exe = shutil.which("termux-clipboard-set")  # dari paket Termux:API
    if not exe:
        return False
    try:
        subprocess.run([exe], input=text, text=True, timeout=5, check=True)
        return True
    except Exception:
        return False


def _announce(url: str, show_token: bool, stable: bool, provider: str = "srvus"):
    full = url.rstrip("/") + "/mcp"
    copied = _copy_clipboard(full)
    print("\n" + "=" * 54)
    print("Tunnel aktif. Isi konektor kustom di Claude:")
    print(f"  URL    : {full}" + ("   (sudah disalin)" if copied else ""))
    print("  Header : x-api-key")
    if show_token:
        print(f"  Nilai  : {config.load_token()}")
    else:
        print("  Nilai  : token lu. Tampilkan dengan: colmux token")
    if provider == "srvus":
        print("  Catatan: URL ini tetap selama kunci di folder konfigurasi colmux tidak dihapus.")
        print(f"           Backup folder {config.CONFIG_DIR} kalau mau pindah perangkat dengan URL yang sama.")
    elif provider == "cloudflare":
        print("  Catatan: URL Cloudflare berubah tiap start; edit konektor kalau server dinyalakan ulang.")
        print("           Untuk URL tetap: pakai srv.us (default) atau ngrok.")
    elif not stable:
        print("  Catatan: URL ini acak dan berubah tiap start.")
        print("           Untuk URL tetap: colmux tunnel setup --domain <domain-ngrok-lu>")
    print("=" * 54 + "\n", flush=True)


def resolve_provider(arg: str | None) -> str | None:
    """Pilihan tunnel: argumen > COLMUX_TUNNEL > pengaturan tersimpan > srv.us. 'none' = tanpa tunnel."""
    choice = arg or config.env("TUNNEL", None) or tn.load_settings().get("provider") or tn.DEFAULT_PROVIDER
    if choice == "none":
        return None
    if choice not in tn.PROVIDERS:
        print(f"Penyedia tunnel tidak dikenal: {choice}. Pilihan: {', '.join(tn.PROVIDERS)}, none", file=sys.stderr)
        sys.exit(2)
    return choice


def _install(label: str, fn):
    """Jalankan pemasang otomatis dengan pesan yang jelas; keluar kalau gagal."""
    print(f"{label} belum terpasang. Memasang otomatis...", flush=True)
    try:
        res = fn()
    except tn.InstallError as e:
        print(f"Gagal memasang {label}: {e}", file=sys.stderr)
        sys.exit(1)
    print(f"{label} terpasang: {res}", flush=True)


def prepare_provider(provider: str | None):
    """Pastikan alat untuk tunnel ada (dipasang otomatis kalau belum) dan pengaturan wajibnya lengkap."""
    if provider == "srvus":
        if not tn.find_ssh():
            _install("OpenSSH (ssh)", tn.install_ssh)
        try:
            tn.ensure_srvus_key()
        except RuntimeError as e:
            print(str(e), file=sys.stderr)
            sys.exit(1)
    elif provider == "ngrok":
        if not tn.find_ngrok():
            _install("ngrok", tn.install_ngrok)
        if not tn.ngrok_has_authtoken():
            print("Authtoken ngrok belum diatur. Jalankan: colmux tunnel setup", file=sys.stderr)
            sys.exit(1)
    elif provider == "cloudflare":
        if not tn.find_cloudflared():
            _install("cloudflared", tn.install_cloudflared)


def cmd_serve(a):
    import uvicorn
    from .server import build_app

    if hasattr(os, "geteuid") and os.geteuid() == 0:
        print("PERINGATAN: berjalan sebagai root. Pemegang token punya akses penuh ke sistem ini.", file=sys.stderr)
    if a.host not in ("127.0.0.1", "localhost", "::1"):
        print("PERINGATAN: host bukan loopback. Server bisa dijangkau dari jaringan lokal tanpa tunnel.", file=sys.stderr)

    provider = resolve_provider(a.tunnel)
    prepare_provider(provider)

    app, _, plugins = build_app()
    print(f"colmux {__version__} -> http://{a.host}:{a.port}/mcp")
    print(f"workspace: {config.WORKSPACE}")
    if plugins:
        print("plugin: " + ", ".join(plugins))

    tunnel = None
    state.write(pid=os.getpid(), port=a.port, tunnel=provider, url=None)
    if provider:
        domain = None
        if provider == "ngrok":
            domain = tn.normalize_domain(a.tunnel_domain or config.env("NGROK_DOMAIN", None)
                                         or tn.load_settings().get("domain"))

        def on_url(u):
            state.update(url=u)
            _announce(u, a.show_token, bool(domain) or provider == "srvus", provider)

        tunnel = tn.make_tunnel(provider, a.port, domain, on_url=on_url)
        tunnel.start()
        print(f"menyalakan tunnel {tn.LABELS[provider]}..." + (f" (domain tetap: {domain})" if domain else ""))
    # uvicorn meneruskan SIGTERM ke penangan awal setelah selesai, dan penangan bawaan langsung mematikan proses
    # tanpa menjalankan `finally`: tunnel (ssh/ngrok) jadi yatim dan state.json basi. Ubah jadi keluar normal.
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))
    try:
        uvicorn.run(app, host=a.host, port=a.port)
    finally:
        if tunnel:
            tunnel.stop()
        state.clear()


def cmd_start(a):
    from . import webui
    webui.run(port=a.port, mcp_port=a.mcp_port, open_browser=not a.no_open)


def cmd_token(a):
    token = config.new_token() if a.new else config.load_token()
    print(token)
    print("Simpan rahasia. Pakai sebagai nilai header x-api-key di konektor Claude.", file=sys.stderr)


def cmd_tunnel_setup(a):
    binary = tn.find_ngrok()
    if not binary:
        _install("ngrok", tn.install_ngrok)
        binary = tn.find_ngrok()
    interactive = sys.stdin.isatty()

    token = a.authtoken
    if not token and not tn.ngrok_has_authtoken() and interactive:
        print("Ambil authtoken di https://dashboard.ngrok.com/get-started/your-authtoken")
        token = getpass.getpass("Authtoken ngrok (input disembunyikan): ").strip()
    if token:
        # Catatan: argumen ini sempat terlihat di daftar proses selama sepersekian detik.
        r = subprocess.run([binary, "config", "add-authtoken", token])
        if r.returncode != 0:
            print("Gagal menyimpan authtoken.", file=sys.stderr)
            sys.exit(1)
    elif tn.ngrok_has_authtoken():
        print("Authtoken ngrok sudah terpasang, dilewati.")
    else:
        print("Authtoken belum diatur (jalankan ulang di terminal interaktif atau pakai --authtoken).", file=sys.stderr)
        sys.exit(1)

    domain = tn.normalize_domain(a.domain)
    if domain is None and interactive:
        domain = tn.normalize_domain(input(
            "Domain statis ngrok (opsional, contoh nama-lu.ngrok-free.dev; kosong = acak tiap start): "))
    if domain:
        s = tn.load_settings()
        s["domain"] = domain
        tn.save_settings(s)
        print(f"Domain tetap disimpan: {domain}")
    print("Siap. Jalankan: colmux serve --tunnel ngrok")


def cmd_doctor(a):
    ok = True

    def check(label, passed, hint=""):
        nonlocal ok
        ok = ok and passed
        print(f"[{'OK' if passed else '!!'}] {label}" + (f"  -> {hint}" if hint and not passed else ""))

    check("Python >= 3.10", sys.version_info >= (3, 10), f"versi sekarang {sys.version.split()[0]}")
    try:
        import mcp  # noqa: F401
        check("paket mcp terpasang", True)
    except ImportError:
        check("paket mcp terpasang", False, "pip install 'mcp>=1.30,<2'")
    print(f"[{'OK' if config.WORKSPACE.is_dir() else '--'}] workspace: {config.WORKSPACE}"
          + ("" if config.WORKSPACE.is_dir() else " (dibuat otomatis saat serve)"))
    if config.TOKEN_FILE.exists():
        mode = config.TOKEN_FILE.stat().st_mode & 0o777
        check("token ada & izin file 600", mode == 0o600, f"chmod 600 {config.TOKEN_FILE}")
    else:
        check("token ada", False, "jalankan: colmux token")
    root = hasattr(os, "geteuid") and os.geteuid() == 0
    print(f"[{'..' if root else 'OK'}] {'berjalan sebagai root (risiko lebih tinggi)' if root else 'bukan root'}")
    for tool, why in (("ffmpeg", "video/audio"), ("node", "Remotion/HyperFrames"), ("git", "git")):
        found = shutil.which(tool)
        print(f"[{'OK' if found else '--'}] {tool} ({why})" + ("" if found else " tidak ditemukan (opsional)"))

    has_ssh = bool(tn.find_ssh())
    print(f"[{'OK' if has_ssh else '--'}] ssh " + ("terpasang (tunnel srv.us, default, tanpa akun)" if has_ssh
          else "tidak ditemukan (dipasang otomatis saat serve; atau jalankan install ulang)"))
    print(f"[{'OK' if tn.SRVUS_KEY.exists() else '--'}] kunci srv.us "
          + ("ada (URL srv.us tetap)" if tn.SRVUS_KEY.exists() else "dibuat otomatis saat serve pertama"))
    if tn.find_ngrok():
        has = tn.ngrok_has_authtoken()
        print(f"[{'OK' if has else '--'}] ngrok terpasang, authtoken {'ada' if has else 'belum diatur -> colmux tunnel setup'}")
        dom = tn.load_settings().get("domain")
        print(f"[{'OK' if dom else '--'}] domain tetap ngrok: {dom or 'belum diatur (URL acak tiap start)'}")
    else:
        print("[--] ngrok tidak ditemukan (opsional; dipasang otomatis oleh: colmux tunnel setup)")
    print(f"[{'OK' if tn.find_cloudflared() else '--'}] cloudflared "
          + ("terpasang (serve --tunnel cloudflare, tanpa akun)" if tn.find_cloudflared()
             else "tidak ditemukan (opsional; dipasang otomatis saat serve --tunnel cloudflare)"))
    sys.exit(0 if ok else 1)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="colmux", description="Colmux (colok Termux): jembatan MCP Claude <-> terminal di perangkat lu")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="jalankan server (tunnel srv.us ikut menyala secara default)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--tunnel", nargs="?", const=tn.DEFAULT_PROVIDER, choices=list(tn.PROVIDERS) + ["none"], default=None,
                   help="srvus (default: tanpa akun, URL tetap), ngrok (domain tetap, perlu akun), "
                        "cloudflare (tanpa akun, URL berubah), atau none (tanpa tunnel)")
    s.add_argument("--tunnel-domain", help="domain statis ngrok (menimpa pengaturan tersimpan)")
    s.add_argument("--show-token", action="store_true", help="cetak token bersama info konektor (default: disembunyikan)")
    s.set_defaults(fn=cmd_serve)

    u = sub.add_parser("start", aliases=["ui"], help="buka panel setup di browser (hanya bisa diakses dari perangkat ini)")
    u.add_argument("--port", type=int, default=8787, help="port panel (default 8787; harus beda dari port server MCP)")
    u.add_argument("--mcp-port", type=int, default=8000, help="port server MCP yang dikelola panel")
    u.add_argument("--no-open", action="store_true", help="jangan coba membuka browser otomatis")
    u.set_defaults(fn=cmd_start)

    t = sub.add_parser("token", help="tampilkan token (dibuat otomatis kalau belum ada)")
    t.add_argument("--new", action="store_true", help="buat token baru (yang lama tidak berlaku)")
    t.set_defaults(fn=cmd_token)

    tu = sub.add_parser("tunnel", help="pengaturan tunnel")
    tsub = tu.add_subparsers(dest="tcmd", required=True)
    ts = tsub.add_parser("setup", help="pasang ngrok otomatis, atur authtoken dan domain tetap (opsional)")
    ts.add_argument("--authtoken", help="authtoken ngrok (kalau kosong akan ditanya, input disembunyikan)")
    ts.add_argument("--domain", help="domain statis ngrok, contoh nama-lu.ngrok-free.dev")
    ts.set_defaults(fn=cmd_tunnel_setup)

    d = sub.add_parser("doctor", help="cek kesiapan lingkungan")
    d.set_defaults(fn=cmd_doctor)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    a.fn(a)


def legacy():
    """Perintah lama `termux-mcp`: tetap jalan, dengan pemberitahuan nama baru."""
    print("Catatan: 'termux-mcp' sekarang bernama 'colmux' (panel setup: colmux start).", file=sys.stderr)
    main()


if __name__ == "__main__":
    main()
