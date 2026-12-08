# Peta project Agen Mini

Folder utama di komputer ini: `C:\Users\Zwart\Downloads\Coding AI\agenmini`.
Kode, dokumentasi, alat revisi, model lokal dan hasil benchmark proyek ini
dikumpulkan di folder tersebut. Tidak perlu membuat salinan folder proyek baru.

Hasil web buatan model: `.local-tools/hasil-uji-web/`. Setiap percobaan mempunyai
folder sendiri agar sumber dan kegagalannya dapat ditelusuri. Folder percobaan
belum tentu berisi aplikasi selesai; periksa `results.json` dan laporan
`docs/LOCAL-APPS-EVAL.md` sebelum menganggapnya hasil yang sudah lulus.

| Folder/berkas | Isi |
| --- | --- |
| app/ | Backend Python: agen, harness, ingatan, skill, Telegram dan API |
| frontend/ | Tampilan ringan HTML/CSS/JS, provider dan logo aplikasi |
| gateway/ | Koneksi provider Go, OAuth dan API |
| native/ | Komponen Rust untuk OAuth, chat lokal, Telegram dan ACP |
| tests/ | Tes regresi yang tetap dipakai setiap revisi; bukan sampah |
| scripts/ | Evaluasi model nyata dan pemeriksaan rahasia |
| docs/ | Panduan, atribusi, screenshot dan hasil pengujian |
| training/ | Persiapan dataset privat opsional; bukan pelatihan otomatis |
| windows/ | Packaging dan tes installer Windows |
| .github/ | Pemeriksaan Linux/Windows, runtime dan publikasi |
| agen*, installer-*, build_*.py | Perintah layanan dan packaging; letak dipertahankan agar update kompatibel |
| .local-tools/ | Alat pengembangan/model yang diunduh; lokal, diabaikan Git, tidak ikut installer |
| frontend/brand/ | Logo Ichneumon dan ikon untuk aplikasi, desktop dan Pages |
| data/ atau DATA_DIR | Riwayat, akun, ingatan, skill, backup; privat, bukan kode |
| _rilis/ | Arsip lokal untuk rollback; privat, tidak ikut Git/Docker/installer |
| dist/ | Hasil build yang bisa dibuat ulang; diabaikan Git |

Tes dan alat evaluasi yang reusable dipertahankan. Folder .test-tmp*, .test-temp*,
cache Python, clone referensi dan paket lama yang tidak dipakai dibersihkan.
Jangan unggah data, .env atau .local-tools ke GitHub. Model 0.8B/1.2B untuk
revisi lokal disimpan di .local-tools; tidak diunduh lagi dan tidak ikut ZIP.

## Akses cepat di Windows

- Kode aplikasi: `app/`, `frontend/` dan `gateway/`.
- Hasil web buatan model: `.local-tools/hasil-uji-web/`.
- Catatan hasil uji: `docs/LOCAL-APPS-EVAL.md`.
- Arsip lokal: `_rilis/`; panduan pemasangan: `CARA-PASANG-WINDOWS.txt` dan `CARA-PASANG-VPS.txt`.

Simpan pengerjaan berikutnya di folder proyek ini. Model, hasil benchmark,
konfigurasi privat dan alat lokal tetap diabaikan Git; tidak perlu membuat
salinan proyek baru di direktori lain.

## Migrasi Rust bertahap

1. **Source saat ini — grup tim.** Grup berisi pemilik dan bot aktif. Pilih satu penerima; hanya percakapan grup yang menjadi konteks. Tidak ada alat, siaran ke semua bot, atau penyalinan chat pribadi. Pesan dan jawaban tersimpan di SQLite lama tanpa mengubah riwayat chat lama. Untuk tugas yang membutuhkan alat atau persetujuan, tetap gunakan chat langsung dan panel kerja.
2. **OpenRouter tanpa 9router.** Di **Koneksi AI & model → OpenRouter · login langsung (Rust)**, buka situs persetujuan, periksa batas belanja dan masa berlaku, lalu tempel kode sekali pakai kembali pada sesi Agen Mini yang sama. Gunakan HTTPS atau loopback. Kunci hanya ada di memori server; setelah restart, hubungkan ulang. Memutuskan koneksi di aplikasi tidak mencabut kunci di OpenRouter. [Kontrak PKCE provider](https://openrouter.ai/docs/guides/overview/auth/oauth). CLI lokal masih tersedia: `cargo run --release --locked -p agenmini-oauth -- chat --model openrouter/free`.
3. **Source saat ini — Antigravity.** Gunakan hanya CLI resmi `agy acp` dan klien Rust; tidak ada fallback OAuth/API Antigravity. Pengaturan admin dan batas izin di [panduan harness](HARNESSES.md). Jalur gateway lama untuk provider lain tetap ada; jangan hapus akun atau volume gateway saat mencoba versi source.
4. **Chat teks lokal.** `agenmini-chat` menjalankan inferensi tanpa alat pada endpoint OpenAI-compatible loopback. Anggaran konteks membuang giliran lama lebih dulu dan mempertahankan pesan terbaru; bila permintaan itu sendiri tidak muat, pemanggilan ditolak. Mode ini tidak menambah atau melatih bobot model. Bangun dari source dengan `cargo build --release --locked --workspace`.
   Chat pribadi web dan Telegram dengan daftar alat kosong juga memakai jalur teks Rust pada endpoint loopback yang sesuai. Riwayat lama dipangkas sebelum inferensi tanpa menghapus pesan dari SQLite. Jawaban yang meminta alat ditolak; kegagalan native tidak dikirim ulang lewat Python. Chat privat biasa ini tidak membutuhkan format keputusan JSON.
5. **Chat beralat dan Telegram.** Pada chat langsung web atau Telegram dengan model lokal yang sesuai, `agenmini-chat` dapat mengusulkan alat. Proses Rust tidak mengeksekusi alat. Izin per bot, persetujuan pemilik, hasil alat, dan riwayat diperiksa aplikasi. Grup tim tetap tanpa alat. `agenmini-telegram` menangani koneksi Bot API; perintah bot dan penyimpanan tetap memakai aplikasi Python. Provider non-loopback dan alur proyek khusus tetap memakai jalur kompatibilitas.
6. **Cutover terakhir — distribusi.** Bandingkan ukuran paket, RSS idle/aktif dan latensi pada mesin/model sama. Uji pemasangan bersih, upgrade, restore backup dan rollback di Windows, Linux amd64/arm64, serta VPS. Hapus runtime Python/Go dari paket hanya sesudah fitur dan pemulihan data terbukti setara. Rilis yang sudah terbit tidak berubah oleh build source ini.
