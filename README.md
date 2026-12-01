# colmux

Hubungkan **aplikasi Claude** ke **terminal di perangkat Anda** (Termux / Ubuntu proot / Linux) lewat MCP.
Claude yang berpikir dan mengawasi, terminal Anda yang mengeksekusi: jalankan perintah, kelola file,
proses di background (render, build), dan tambahkan kemampuan lewat plugin.

> ⚠️ **Baca [SECURITY.md](SECURITY.md) dulu.** Tool ini membuka akses shell ke perangkat Anda lewat URL publik.
> Token yang bocor berarti akses penuh. Jangan dipasang tanpa memahami risikonya.

## Cara kerja

```
Aplikasi Claude ──internet──▶ tunnel (srv.us / ngrok / Cloudflare) ──▶ colmux di perangkat Anda ──▶ shell, file, job
```

Yang memanggil server Anda adalah cloud Anthropic, bukan HP Anda, jadi server butuh alamat HTTPS publik yang stabil. Itulah fungsi tunnel.
Default-nya **srv.us**: tanpa akun, dan alamatnya tetap karena diturunkan dari kunci SSH yang dibuat otomatis.

## Instalasi

Perlu Python 3.10+, git, dan ssh (yang belum ada dipasang otomatis lewat `pkg` atau `apt`). Dari dalam folder repo:

```bash
bash install.sh
```

Skrip ini pendek dan sengaja mudah dibaca. Baca dulu sebelum menjalankan. Ia memasang paket ke lingkungan Python
tersembunyi di `~/.local/share/colmux` (Python modern menolak `pip install` global, jadi ini cara yang bersih), lalu
menaruh perintah `colmux` di folder yang sudah ada di PATH. Kalau tidak ada, PATH diatur otomatis di `~/.bashrc`.
Pengguna tidak perlu menyentuh venv sama sekali.

Cek kesiapan: `colmux doctor`

Pindahan dari nama lama (`termux-mcp`): jalankan `bash install.sh` lagi. Token dan pengaturan lama disalin otomatis ke
`~/.config/colmux` (folder lama dibiarkan utuh), jadi konektor di Claude tetap valid. Perintah `termux-mcp` tetap
jalan dan menampilkan pemberitahuan nama baru. Variabel `TERMUX_MCP_*` lama masih dibaca.

## Menjalankan

```bash
colmux start            # buka panel setup di browser (cara termudah)
colmux serve            # server + tunnel srv.us, http://127.0.0.1:8000/mcp
colmux token            # tampilkan token (dibuat otomatis, acak)
```

Folder kerja default: `~/workspace` (ubah dengan `COLMUX_WORKSPACE`).
Di Termux, jalankan `termux-wake-lock` supaya Android tidak mematikan proses di background.

## Panel setup (web UI)

Cara termudah untuk pemula: semua langkah (token, tunnel, nyalakan server, panduan konektor) dalam satu halaman.

```bash
colmux start
```

Buka link yang dicetak di terminal (berisi kode rahasia) di browser HP. Panel berbentuk onboarding lima langkah, semuanya muat dalam satu layar tanpa scroll:

1. Selamat datang.
2. **Pilih jalur**: srv.us (default, tanpa akun, alamat tetap), ngrok (domain tetap, perlu akun gratis), atau Cloudflare (tanpa akun, alamat berubah tiap start). Alat yang belum terpasang bisa dipasang dengan satu ketukan lewat tombol Pasang otomatis. Authtoken dan domain ngrok yang sudah tersimpan langsung terisi di form.
3. **Nyalakan server** dengan tombol power; status dan alamat publik tampil di situ, log ada di tombol "Lihat log server".
4. **Pasang di Claude**: alamat, nama header, dan token (disembunyikan, ikon mata untuk melihat) siap salin.
5. **Uji koneksi**: mengirim handshake MCP ke server lokal lalu ke jalur publik, dan menjelaskan di mana masalahnya kalau gagal.

Titik di bawah layar bisa diketuk untuk lompat antar langkah, atau pakai "Lanjut". Kalau sudah pernah selesai, panel langsung membuka langkah yang relevan. Notifikasi muncul dari atas layar.
Ilustrasi globe dihasilkan dari data Natural Earth 110m (domain publik) lewat `tools/gen_globe.py`.

Semua yang bisa dilakukan panel tetap bisa lewat perintah (`serve`, `token`, `tunnel setup`). Panel memanggil logika yang sama.
`colmux ui` masih berfungsi sebagai nama lain dari `colmux start`.

Keamanan panel: hanya bind ke `127.0.0.1` di port terpisah (default 8787) dari server MCP, jadi tunnel tidak pernah
menunjuk ke panel. Akses butuh link berisi kode acak dari terminal, lalu sesi dipegang cookie `HttpOnly` + `SameSite=Strict`;
header Host dan header permintaan dicek. Token hanya dikirim ke halaman saat lu menekan Tampilkan atau Salin.
Server yang dinyalakan lewat panel tetap hidup setelah panel ditutup; matikan dari panel.

## Tunnel srv.us (default, tanpa akun)

Reverse SSH port forwarding ke [srv.us](https://srv.us): colmux menjalankan `ssh -R` sebagai proses anak, membaca URL
HTTPS yang dicetak srv.us, dan menyalakan ulang otomatis kalau putus.

```bash
colmux serve                  # sama dengan: colmux serve --tunnel srvus
```

- **Alamat tetap**: diturunkan dari kunci SSH khusus colmux (`~/.config/colmux/srvus_ed25519`, dibuat otomatis saat
  pertama kali). Selama kunci itu ada, alamatnya sama setelah restart. Kalau kunci hilang (mis. Termux diinstal
  ulang) alamat berganti dan konektor di Claude harus diisi ulang, jadi backup folder `~/.config/colmux`.
- **Dua instance, satu kunci**: jangan jalankan dua server colmux dengan kunci yang sama bersamaan; trafik bisa
  nyasar ke yang salah.
- **Pihak ketiga**: srv.us bukan milik kita. Menurut dokumentasinya trafik tidak direkam, tapi metadata koneksi
  (IP, nama pengguna SSH, kunci, jumlah byte) dicatat sampai sekitar satu hari. Tetap andalkan token `x-api-key`,
  jangan menganggap URL-nya rahasia. Ketentuan layanan bisa berubah; cek dokumentasi mereka.

## Tunnel ngrok (opsional, domain tetap)

Perlu akun ngrok (gratis). Binary `ngrok` dipasang otomatis (diunduh dari situs resmi ngrok sesuai arsitektur perangkat).

```bash
colmux tunnel setup           # sekali saja: pasang ngrok, authtoken, dan domain tetap (opsional)
colmux serve --tunnel ngrok   # server dan tunnel sekaligus
```

Server mencetak URL dan nama header untuk konektor Claude. Token tidak dicetak secara default:
pakai `colmux token`, atau `--show-token`. Kalau `termux-clipboard-set` (Termux:API) tersedia, URL ikut disalin.

- **Domain tetap**: akun ngrok gratis mendapat satu dev domain (lihat dashboard ngrok). Isi saat `tunnel setup`
  supaya URL konektor tidak berubah. Tanpa domain, URL acak tiap start dan konektor harus diedit ulang.
- **Authtoken** disimpan oleh ngrok sendiri (`ngrok config add-authtoken`), bukan oleh colmux.
- **Putus sambung**: tunnel dinyalakan ulang otomatis (maks. 5 kali berturut-turut). Error fatal
  (authtoken salah, batas sesi akun, domain sedang dipakai) menghentikan percobaan dan menampilkan petunjuk.
- Batas dan harga ngrok bisa berubah. Cek dashboard mereka. Akun gratis biasanya dibatasi jumlah sesi agent.

## Tunnel Cloudflare (opsional, tanpa akun)

Cloudflare Quick Tunnel. Binary `cloudflared` dipasang otomatis saat dipilih (Termux: lewat `pkg`).

```bash
colmux serve --tunnel cloudflare
```

Alamatnya `*.trycloudflare.com` dan **berubah setiap server dinyalakan ulang**, jadi konektor di Claude harus
diperbarui tiap kali. Untuk alamat tetap, pakai srv.us atau ngrok. Ketentuan Quick Tunnel dari Cloudflare bisa berubah; cek dokumentasi mereka.

Tanpa tunnel sama sekali: `colmux serve --tunnel none`, lalu jalankan tunnel sendiri ke port 8000.

## Menambah konektor di Claude

Di pengaturan Claude, tambahkan **konektor kustom** (nama menu bisa berbeda antar versi aplikasi):

- **URL**: `https://<alamat-tunnel-anda>/mcp`
- **Header**: `x-api-key` dengan nilai dari `colmux token`

Catatan: saat project ini dibuat, form konektor menolak nama header `Authorization` (dicadangkan untuk OAuth),
makanya server membaca `x-api-key`. Buka chat baru setelah konektor ditambahkan agar daftar tool ter-refresh.

## Tool bawaan

| Kelompok | Tool |
|---|---|
| Shell | `run` |
| Job background | `start_job`, `job_status`, `list_jobs`, `kill_job` |
| File | `read_file`, `read_lines`, `write_file`, `append_file`, `edit_file`, `move_path`, `delete_path` |
| Eksplorasi | `list_dir`, `find_files`, `search_text` |
| Web | `http_fetch` |

## Konfigurasi (environment variable)

| Variabel | Fungsi | Default |
|---|---|---|
| `COLMUX_WORKSPACE` | Folder kerja untuk tool file | `~/workspace` |
| `COLMUX_HOME` | Lokasi token, audit log, plugin | `~/.config/colmux` |
| `COLMUX_DISABLE` | Tool yang dimatikan (pisah koma) | kosong |
| `COLMUX_TUNNEL` | Pilihan tunnel: `srvus`, `ngrok`, `cloudflare`, atau `none`; setara `--tunnel` | `srvus` |
| `COLMUX_NGROK_DOMAIN` | Domain tetap ngrok (menimpa `tunnel setup`) | kosong |

## Plugin

Lihat [plugins/README.md](plugins/README.md) dan `examples/plugins/hello.py`.

## Status

Versi 0.2.0. Sudah ada: server, auth token, audit log, tool dasar, plugin, `doctor`, tunnel srv.us (default),
ngrok dan Cloudflare otomatis dengan pemasangan alat otomatis, panel setup web (`colmux start`).
Tunnel srv.us sudah diuji dengan layanan aslinya (URL tetap antar restart, handshake MCP lewat URL publik).
Tes otomatis (`PYTHONPATH=src python -m unittest discover -s tests -v`) memakai ssh, ngrok, dan cloudflared tiruan;
pemasangan ngrok/cloudflared otomatis diuji dengan unduhan tiruan, dan tampilan panel belum diuji lintas browser.
Belum ada: mode non-root, konfirmasi tool berbahaya, tool khusus video/audio.

## Lisensi

MIT. Isi nama pemegang hak cipta di [LICENSE](LICENSE).
