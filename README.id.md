[English](README.md) · Bahasa Indonesia

> Pratinjau publik. Paket dan checksum tersedia di GitHub Releases. Kuota provider dan ketersediaan model lokal tetap bervariasi.

<img src="frontend/brand/app-icon.svg" width="64" height="64" alt="Logo Agen Mini">

# Agen Mini

[![Linux tests](https://github.com/Zwart04/agenmini/actions/workflows/test.yml/badge.svg)](https://github.com/Zwart04/agenmini/actions/workflows/test.yml)
[![Windows installer](https://github.com/Zwart04/agenmini/actions/workflows/windows.yml/badge.svg)](https://github.com/Zwart04/agenmini/actions/workflows/windows.yml)
[![External runtimes](https://github.com/Zwart04/agenmini/actions/workflows/harnesses.yml/badge.svg)](https://github.com/Zwart04/agenmini/actions/workflows/harnesses.yml)

Asisten AI pribadi untuk Windows dan Linux: chat web, Telegram, berkas dan tim bot dalam satu aplikasi. Antarmuka memakai HTML/CSS/JavaScript tanpa framework, font eksternal atau editor besar.

[Unduh release](https://github.com/Zwart04/agenmini/releases/latest) · [Panduan VPS](CARA-PASANG-VPS.txt) · [Panduan Windows](CARA-PASANG-WINDOWS.txt) · [Bukti pengujian](VALIDATION.md)

[Peta folder](docs/PROJECT-MAP.md) · [Audit keamanan](docs/SECURITY-AUDIT.md) · [Buy me a coffee ☕](https://tako.id/Zwart04/gift)

**Komponen Rust:** [OAuth web, inferensi teks lokal, ACP, dan batas migrasi](docs/PROJECT-MAP.md#migrasi-rust-bertahap). Aplikasi masih menggunakan Python dan gateway kompatibilitas untuk fitur lain.

## Chat dan panel kerja

[![Panel kode desktop, PNG resolusi 2×](docs/screenshots/workbench-desktop.png)](docs/screenshots/workbench-desktop.png)

Klik gambar untuk membuka PNG ukuran penuh. [Tema terang](docs/screenshots/workbench-light.png) · [Detail editor](docs/screenshots/editor-detail.png) · [Galeri desktop & mobile](docs/screenshots/README.md). Seluruh preview memakai data demo terpisah.

Pilih model pada chat, gunakan **Dengan izin / Akses penuh**, lalu buka **Panel kerja** untuk membaca/edit berkas, melihat perubahan agen, log dan preview. Editor memeriksa hash sebelum menyimpan; bila agen mengubah berkas setelah dibuka, simpan ditolak agar perubahan tidak tertimpa. Salinan sebelum edit disimpan privat, terpisah dari repo.

Preview proyek berjalan di browser Anda dalam iframe terisolasi tanpa akses cookie aplikasi atau jaringan. HTML dengan CSS/JS lokal sederhana didukung; import module, aset luar dan backend perlu server proyek. Tab Browser menampilkan situs yang mengizinkan embedding, dengan **Buka tab** untuk situs yang menolaknya. Panel tampilan ini bukan browser otomatis agen dan tidak menggantikan mesin otomatisasi DOM.

Untuk membaca web, unduhan HTML adalah pilihan paling ringan. Lightpanda atau Chromium tetap opsional; tidak diperlukan untuk membuka panel atau grup tim.

## Harness bawaan

**Konteks seperlunya → model memilih tindakan → validasi alat/izin → jalankan berurutan → catat hasil → ulangi → verifikasi → jawab.**

Inti kontrol Agen Mini diadaptasi ke Python dari loop open-source [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness), dengan atribusi MIT dan commit sumber tetap. Ada batas langkah/waktu, log tindakan dengan identitas call/result, serta hasil belum diketahui ketika tindakan terputus. Tindakan mutasi tidak otomatis diputar ulang. Web dan Telegram menggunakan `agent.Turn` yang sama.

Harness bawaan berlaku untuk model lokal, API online dan gateway/router. Model kecil dipakai sebagai acuan uji, bukan batas dukungan. Kode hasil tugas berasal dari model yang dipilih; pemeriksaan dapat menolak hasil dan meminta model memperbaikinya. Bukti uji nyata dipisahkan dari tes respons stub, dan hasil yang gagal tidak dilabeli sukses. [Benchmark aplikasi dan batasnya](docs/LOCAL-APPS-EVAL.md)

Uji editor kelas 1B kini menghasilkan aplikasi satu klip dengan trim, teks,
suara dan ekspor WebM yang diperiksa di browser serta didekode ulang.
Hasil ini menggabungkan keluaran Qwen 0.8B dan DeepSeek Coder 1.3B dari beberapa
percobaan; belum membuktikan satu model dapat membuat semua aplikasi secara
mandiri. [Lihat hasil, gambar dan batas pengujian](docs/LOCAL-APPS-EVAL.md#23-oktober-2026--editor-gabungan-kelas-1b-berjalan-di-browser).

Percakapan panjang memakai catatan konteks otomatis yang dapat dibuka di chat.
Pesan asli tetap tersimpan; pemulihan konteks dan pengulangan alat dibatasi agar
galat tidak berputar tanpa kemajuan. [Cara kerja dan batas auto-compact](docs/CONTEXT-COMPACTION.md)

Ini adaptasi inti tertentu, bukan port penuh Cordis atau CLI DeepSeek. **DeepSeek eksternal asli tetap tersedia** dan dipasang hanya saat dipilih. Kosong, Agen Mini bawaan dan runtime eksternal tetap dibedakan. [Detail adaptasi](docs/DEEPSEEK-CORE.md) · [Runtime asli dan batas integrasi](docs/HARNESSES.md)

Skill dan ingatan dapat dilihat, diedit dan dikosongkan. Self-improve menyimpan prosedur yang dibuktikan dan ditinjau; tidak melatih bobot model. Model kecil masih dapat salah. Harness tidak menjadikannya setara model frontier.

## Satu pintu koneksi AI

Pilih **Pengaturan → Koneksi AI & model** untuk model lokal, API langsung atau gateway OAuth/API. Gateway adalah fork koneksi Go dari [9router-go](https://github.com/luqman-v1/9router-go), berdasarkan [9router](https://github.com/decolua/9router). Tidak menjalankan dashboard kedua atau fitur media/terminal/analitik router.

Katalog menyediakan API key, OAuth, refresh token, pemilih model dan fallback untuk provider yang mendukungnya. Kuota dan ketersediaan tetap mengikuti provider. Gemini CLI memerlukan client Google sesuai [panduan gateway](gateway/README.md). Antigravity (`agy`) bukan provider OAuth gateway; gunakan jalur ACP.

[![Katalog provider terintegrasi, PNG resolusi 2×](docs/screenshots/providers-desktop.png)](docs/screenshots/providers-desktop.png)

Gateway memakai binary Go dengan SHA256, tanpa Node/compiler saat instalasi VPS. Batas container gateway 256 MB; pemakaian bergantung beban. Semua bot lokal berbagi satu model aktif melalui llama.cpp. Gateway lama dipertahankan untuk migrasi, tidak menjadi pilihan setup baru.

## Download aplikasi & CLI

| Platform | Paket resmi | Penggunaan |
| --- | --- | --- |
| Windows x64 | `.exe`, ZIP portable | Aplikasi + `agenmini.cmd` |
| Debian / Ubuntu / Mint | `.deb` amd64/arm64 | Aplikasi + `agenmini` |
| Fedora | `.rpm` x86_64/aarch64 | Aplikasi + `agenmini` |
| Arch / EndeavourOS / Manjaro | `.pkg.tar.zst` x86_64 | Aplikasi + `agenmini` |
| GNU/Linux lain | `.tar.gz` amd64/arm64, glibc 2.35+ | Python privat, tanpa Docker |
| macOS Apple Silicon | Arsip portable arm64 | Lihat [panduan instalasi](docs/INSTALL.md) |
| Intel Mac / platform lain | Source ZIP atau akses browser | Setup manual; tidak ada installer native |

Pilih paket dari **[GitHub Releases](https://github.com/Zwart04/agenmini/releases/latest)**.
Panduan Linux: **[pasang, update, remove dan data pribadi](CARA-PASANG-LINUX.md)**.
Semua paket menyediakan source dan checksum pendamping. Python dan gateway Go
ikut dalam paket desktop Linux; model tidak dibundel. Node/Git adalah dependensi
distro, sedangkan runtime harness tambahan hanya dipasang saat dipilih.

Model/provider dapat diganti lewat **Pengaturan → Koneksi AI & model** atau
CLI `agenmini provider online` lalu `agenmini model ID-MODEL`. Windows memakai
`agenmini.cmd`. Koneksi akun/API key tetap dikonfigurasi sendiri. Desktop dapat
memakai endpoint lokal yang sudah berjalan; pengelolaan unduhan model otomatis
menggunakan supervisor VPS.

## Pasang di VPS Debian / Ubuntu

Login sebagai root, lalu jalankan tiga perintah berikut. Tidak perlu Docker sudah terpasang.

```bash
curl -fL https://github.com/Zwart04/agenmini/releases/latest/download/pasang-vps.sh -o pasang-vps.sh
curl -fL https://github.com/Zwart04/agenmini/releases/latest/download/pasang-vps.sha256 -o pasang-vps.sha256
sha256sum -c pasang-vps.sha256 && bash pasang-vps.sh
```

Pemasang memeriksa OS/arsitektur, menyiapkan Docker/Compose, membuat sandi dan menampilkan alamat aplikasi. Buka TCP 443 pada firewall penyedia VPS. Sertifikat awal self-signed. Pilih sandi sendiri/otomatis dan swap opsional; model lokal disarankan mulai dari RAM 4 GB dan 2 CPU. API lebih ringan, RAM 2 GB disarankan. Swap memakai disk dan tidak menggantikan RAM cepat.

Alternatif: unduh `agenmini-vps.zip`, ekstrak, unggah kedua berkas pemasang/checksum ke VPS dan jalankan perintah checksum terakhir di folder yang sama. Source ZIP dipakai untuk pengembangan, bukan pengganti pemasang.

## Update VPS yang sudah terpasang

**Jangan hapus instalasi, model, `data`, atau `.env`.** Buat backup privat di Pengaturan terlebih dahulu. Saat memperbarui dari versi lama, selesaikan pekerjaan aktif sebelum menjalankan updater lama.

```bash
agen update check    # periksa release tanpa memasang
agen update          # backup, verifikasi, lalu pasang
agen update status   # baca status updater
agen status
```

Supervisor memeriksa release dan SHA256, membuat backup, menunggu tugas sibuk selesai, lalu memasang versi baru. Untuk melewati updater lama atau memperbaiki pemasangan yang berhenti, unduh ulang pemasang/checksum dengan tiga perintah instalasi di atas. Jalankan di atas instalasi lama; sandi, bot, skill, riwayat, model dan akun dipertahankan.

Jika versi 0.9.0 gagal saat unduh gateway dengan 404 sesudah checksum pemasang OK, penyebabnya placeholder versi yang belum diganti pada URL binary. Perbaikan mengganti versi pada saat packaging dan memeriksa hash binary sebelum mengganti binary lama. Jangan menghapus model untuk memperbaiki galat ini.

```bash
agen log
agen router-log
agen lokal-log
agen supervisor-log
agen sandi
```

Di web, buka **Pengaturan → Update → Cek versi / Update sekarang**. Status permintaan diperbarui selama tab terbuka. Updater menunggu pekerjaan model, tugas tim, serta pemasangan/pengerjaan harness eksternal selesai. Windows dan instalasi manual menampilkan **Unduh update** menuju installer resmi.

Update otomatis harian tersedia di Pengaturan dan perlu diaktifkan sendiri. Lokasi instalasi `/opt/agenmini`; data privat `/opt/agenmini/data`. Backup tidak boleh diunggah ke repo publik.

## Remove di Linux

Lihat dahulu tindakan yang akan dilakukan:

```bash
agen hapus --dry-run
```

Hapus layanan, **pertahankan data dan model** untuk dipasang kembali:

```bash
agen hapus
```

Hapus seluruh layanan **beserta data/model/akun Agen Mini** setelah backup:

```bash
agen hapus --all
```

Perintah meminta konfirmasi. Tidak mencopot Docker atau menghapus project/container lain. [Detail penghapusan](UNINSTALL.md)

## Windows

Unduh installer `agenmini-setup-VERSI-windows-x64.exe` dari [release terbaru](https://github.com/Zwart04/agenmini/releases/latest). Jalankan wizard dan buka dari Start. Update dengan installer terbaru di lokasi yang sama; data berada di `%LOCALAPPDATA%\AgenMini\data` dan dipertahankan.

Hapus aplikasi melalui **Settings → Apps → Installed apps → Agen Mini → Uninstall**. Data tetap disimpan. Jika ingin menghapusnya permanen, backup dahulu lalu hapus folder data secara manual. Lihat [panduan Windows](CARA-PASANG-WINDOWS.txt).

API yang sudah berjalan dapat digunakan langsung. Pengelolaan otomatis service Linux, swap dan container tidak dijalankan di Windows native; endpoint llama.cpp/gateway lokal yang sudah tersedia dapat dikoneksikan. Tidak perlu memasang WSL hanya untuk memakai API.

## Mulai menggunakan

1. Setup awal selalu dimulai dengan Orchestrator. Pilih isi kosong atau paket bot/skill, lalu harness dan sumber model.
2. Hubungkan sumber AI dan **Uji koneksi**. Key tersimpan atau nama model belum membuktikan provider menjawab.
3. Beri tujuan dan kriteria hasil pada Chat. Pilih model tiap percakapan/bot; lihat kode dan log melalui Panel kerja.
4. Untuk proyek panjang, gunakan **Tugas & Tim** agar ada tahap, bukti, jeda, checkpoint dan ZIP hasil.
5. Hubungkan Telegram melalui Pengaturan. `/model` mengganti model; `/belajar` meninjau prosedur. Alur harness bawaan sama dengan web.
6. Tambahkan MCP/skill hanya bila diperlukan. HTTP MCP lebih mudah untuk VPS; stdio memerlukan executable pada runtime.

| Menu utama | Isi |
| --- | --- |
| Chat | Model, akses, riwayat, berkas dan panel kode/preview/log |
| Tugas & Tim | Orchestrator, spesialis, proyek, aktivitas dan jadwal |
| Pengaturan | Koneksi AI/MCP, harness, skill, ingatan, Telegram, backup dan update |

## Preview aplikasi

Di **Tugas & Tim**, grup chat menggantikan ruangan berisi karakter. Pilih satu bot penerima dan kirim teks. Percakapan grup terpisah dari chat pribadi. [Pilihan harness](docs/screenshots/harness-desktop.png)

<p>
  <a href="docs/screenshots/chat-mobile.png"><img src="docs/screenshots/chat-mobile.png" width="300" alt="Chat Agen Mini pada mobile, tangkapan 780 × 1688 piksel"></a>
  <a href="docs/screenshots/workbench-mobile.png"><img src="docs/screenshots/workbench-mobile.png" width="300" alt="Panel kode mobile, tangkapan 780 × 1688 piksel"></a>
</p>

[![Tur visual antarmuka, GIF 1440 × 960](docs/screenshots/preview.gif)](https://raw.githubusercontent.com/Zwart04/agenmini/main/docs/screenshots/preview.mp4)

[Tonton / unduh MP4 1920 × 1280](https://raw.githubusercontent.com/Zwart04/agenmini/main/docs/screenshots/preview.mp4) · [Semua gambar ukuran penuh](docs/screenshots/README.md)

PNG diambil ulang langsung dari aplikasi pada skala layar 2×, tanpa kompresi JPEG. GIF/video adalah tur visual dari tangkapan tersebut dengan data demo terpisah, bukan rekaman model menyelesaikan tugas. [Bukti kemampuan model](docs/LOCAL-APPS-EVAL.md) disajikan terpisah.

## Pengujian dan pengembangan

Linux diuji pada container GitHub Actions; Windows mencakup pemeriksaan installer nyata. Runtime eksternal diuji pemasangan/CLI secara terpisah; hal itu tidak membuktikan akun provider atau kualitas model.

```bash
python -m pytest tests -q
python scripts/evaluate_apps.py --server-exe /path/llama-server --gguf /path/model.gguf
```

Evaluasi kedua memakai model CPU nyata, data privat baru, tugas converter gambar dan editor teks, tanpa template hasil. Pemeriksaan ZIP/sintaks tidak cukup; unggah, resize, penggantian teks dan download perlu pengujian browser independen. Kanal `tg` menguji jalur agent yang sama, bukan pengiriman ke jaringan Telegram.

[Validasi dan batas pengujian](VALIDATION.md) · [Proyek besar](PROYEK-BESAR.md) · [Model lokal](MODEL-CATALOG.md) · [Lisensi adaptasi](docs/deepseek-harness.LICENSE)

## Buy me a coffee ☕

Agen Mini dapat digunakan tanpa donasi. Jika aplikasi ini membantu, Anda bisa [Buy me a coffee melalui Tako](https://tako.id/Zwart04/gift). Dukungan membantu pemeliharaan, pengujian Windows/Linux, dan perbaikan alur agen.

Tautan yang sama tersedia pada sidebar web, **Pengaturan → Update**, dan perintah `agen dukung` (atau `python -m app.cli dukung` untuk instalasi sumber). Tidak ada pembayaran atau pelacakan tambahan di dalam aplikasi.

## Lisensi

Mulai versi 0.11.0: **GPL-3.0-or-later**, copyright (C) 2026 Zwart04,
sama dengan SweepDesk. Tanpa jaminan. [Lisensi lengkap](LICENSE) ·
[Komponen pihak ketiga](THIRD_PARTY_NOTICES.md). Source dan build scripts
tersedia pada rilis yang sama dengan paket aplikasi. Lisensi/merek komponen
pihak ketiga dipertahankan; perubahan ini tidak mencabut izin yang sudah ada.
