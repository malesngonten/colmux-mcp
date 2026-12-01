# Keamanan

colmux memberi Claude **akses shell** ke perangkat Anda lewat URL publik.
Anggap ini setara membuka SSH. Pahami risikonya sebelum dipakai.

## Model ancaman singkat
- **Token bocor = akses penuh.** Siapa pun yang punya token bisa menjalankan perintah apa saja sebagai user yang menjalankan server.
- **Prompt injection.** Isi halaman web, file, atau pesan yang dibaca Claude bisa berisi instruksi jahat. Tool `run` tetap bisa dipakai di luar workspace, karena itu pertimbangkan apa yang Anda minta Claude baca.
- **Tunnel pihak ketiga.** srv.us, ngrok, dan Cloudflare meneruskan trafik ke server Anda dan bisa melihat metadata koneksi. URL tunnel bukan rahasia; yang melindungi hanya token.
- **Pemasangan otomatis.** colmux mengunduh binary ngrok (bin.equinox.io) dan cloudflared (GitHub resmi) lewat HTTPS saat dipilih, tanpa verifikasi checksum, lalu menjalankan `<alat> version` untuk memastikan berfungsi. Pasang manual kalau Anda ingin memeriksanya sendiri.
- **Kunci srv.us.** `~/.config/colmux/srvus_ed25519` menentukan alamat publik Anda. Jaga seperti rahasia: siapa pun yang memegangnya bisa memakai alamat yang sama.
- **Root.** Di Ubuntu proot biasanya Anda root. Lebih baik buat user biasa.

## Yang sudah ada
- Token acak 256-bit, disimpan dengan izin `600`, dibandingkan dengan `hmac.compare_digest`.
- Pembatas percobaan gagal per IP (HTTP 429).
- Tool file dikunci ke satu folder workspace.
- Audit log semua panggilan tool: `~/.config/colmux/audit.log`.
- Tool bisa dimatikan: `COLMUX_DISABLE=delete_path,http_fetch`.
- Server hanya mendengarkan `127.0.0.1` secara default.

## Yang belum ada (roadmap)
- Pembatasan perintah/allowlist untuk `run`.
- Konfirmasi manusia untuk tool berbahaya.
- Mode user non-root otomatis.
- Pembatasan IP ke rentang Anthropic.

## Praktik yang disarankan
- Putar token berkala: `colmux token --new` (lalu perbarui konektor).
- Matikan server dan tunnel kalau tidak dipakai.
- Jangan jalankan di perangkat dengan data sensitif tanpa isolasi.

## Melaporkan celah
Buka security advisory privat di GitHub repo ini, jangan lewat issue publik.
