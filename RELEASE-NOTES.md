# Agen Mini 0.13.2 — private text chat on local models

- Private web and Telegram chats without tools use the existing Rust worker on eligible loopback endpoints. No tool schemas, bundled model weights, or extra daemon.
- Long conversations keep system instructions and the newest request; trimming the model input never deletes stored history. Tool requests in text-only replies fail without execution or replay.
- The release gate exercises real Qwen3.5 0.8B CPU inference on Linux, Windows, and macOS. The Telegram turn test does not send network messages.

# Agen Mini 0.13.1 — Ichneumon identity and local chat context

- App, desktop packages, repository and download portal use the supplied monochrome Ichneumon mark. Product name and provider logos are unchanged.
- Rust now prepares tool-call history and tool results for local small-model decisions. No new daemon, model, or runtime dependency. Tool authorization and approvals remain with the host application.

# Agen Mini 0.13.0 — local tool decisions and Telegram transport

- Direct web and Telegram chats can use Rust to propose a single tool action on supported small loopback models. The app validates the proposal and enforces current bot permissions before execution. Group chat remains text-only.
- Telegram packages use the Rust Bot API worker. No worker starts without a configured token. Requests use the official HTTPS endpoint; an ambiguous send is not replayed. File sizes and concurrent work are bounded.
- Pending approvals are single-use. A revoked tool, disabled bot, or archived chat cannot execute an old approval. Dedicated bot callbacks cannot act on another bot's conversation.
- No model weights bundled. Back up private app data before updating and verify the download against `SHA256SUMS`.

# Agen Mini 0.12.0 — local text chat and Rust connections

- The animated workspace is now a persistent text room. Address one bot; private chats stay private. Group replies cannot execute tools.
- Connect OpenRouter from the web with first-party PKCE, without 9router. One-time code exchange runs in Rust. The provider key stays in server memory; reconnect after restarting. Revoke unwanted keys at OpenRouter.
- Native local text inference budgets context for small models, keeps the newest request, and rejects incomplete answers. No model weights or additional model daemon in the package. Tool-enabled conversations keep their existing permission gates.
- Antigravity uses the official `agy acp` runtime, not a gateway account. Old saved accounts are not deleted. Admin configuration is required.
- Verify downloads against `SHA256SUMS`; back up private data before updating. Platform support and dependencies are in `docs/INSTALL.md`.

# Agen Mini 0.11.4 — small local context and tool selection

Follow-up for direct loopback endpoints.

- A direct localhost `/v1` endpoint now follows the same tool-selection and context
  budget path as the managed local runtime. Previously all 40 tool schemas were sent
  at once (~6,200 tokens), so the first real chat failed on a 4096-token llama.cpp
  context even though setup succeeded.
- The first full request now filters to relevant tools (≈540 prompt tokens in the
  laptop test) and the context budget uses the server's reported `n_ctx`.
- Added a regression test for local-endpoint detection.
- Verified on this laptop: llama.cpp b12144, Qwen3.5 0.8B Q4_K_M, 4096 context,
  desktop package, Local AI → direct endpoint → setup test → full chat answer.

# Agen Mini 0.11.3 — local endpoint compatibility

Fix for local model servers that enable thinking by default.

- Direct `/v1` endpoints on loopback (llama.cpp, Ollama, vLLM, LM Studio) now send
  `chat_template_kwargs: {"enable_thinking": false}`. Thinking templates otherwise
  spent the whole connection test inside reasoning and returned an empty answer, so
  setup could not complete on a default llama.cpp server.
- Added a regression test that inspects the request body sent to a loopback server.
- Verified end to end on this laptop: llama.cpp b12144 with Qwen3.5 0.8B Q4_K_M,
  desktop package, Local AI → direct endpoint → Detect → save/test → chat reply.

# Agen Mini 0.11.2 — documentation and public release polish

No runtime behaviour changed in this release. The packaged application code is
the tested 0.11.1 build.

- README rewritten around a quick start, download table, verification and limits.
- CI badges for core tests, Windows, Linux packages, runtime matrix and secret scan.
- Download links now point to GitHub Releases, so they work with the public repository.
- Landing page adds public CI evidence, system requirements, a footer navigation,
  and corrected public-preview copy.
- Workflow tokens use least privilege; the test workflow can be dispatched manually.
- Release assets rebuilt from this commit so the source ZIP matches the published docs.

Provider quotas, local-model availability, and external provider accounts still
vary. This remains a public preview.

# Agen Mini 0.11.1 — public preview

First-run setup asks Local or Online before showing relevant connection choices.
Advanced harness, bot, password and swap options remain available in a collapsed section.
A connection must pass a real response check before setup is marked complete.
Loopback model endpoints can work without an invented API key.

Provider errors are categorized without exposing raw upstream payloads.
Provider-wide free-access limits pause that provider across model aliases and
skip redundant retries during the same turn. Other providers remain eligible.
Free access is subject to provider restrictions and is not guaranteed.

Native Linux code tools now use the bundled Python and its libraries; numerical
libraries use bounded thread counts. The installed-package check exercises plotting.

English README and website source feature the recorded small-model video-editor
benchmark with original imagery, measured exports and explicit provenance.
Coffee links use one custom vector badge and retain the owner's Tako URL.

The repository and release downloads are public. Provider quotas and local-model availability still vary.

# Agen Mini 0.11.0

Website download resmi dengan pilihan sistem, arsitektur, aplikasi dan CLI.
Link dihasilkan dari aset rilis nyata; format yang tidak tersedia tidak ditawarkan.
Paket desktop Linux baru: .deb amd64/arm64, .rpm x86_64/aarch64,
Arch .pkg.tar.zst x86_64, dan portable GNU/Linux glibc 2.35+.
Windows menyediakan installer EXE serta ZIP portable dengan agenmini.cmd.

Paket Linux menyertakan Python privat dan gateway Go. Tidak mengubah Python
sistem, tidak menjalankan aplikasi sebagai root, dan tidak membundel bobot AI.
Data pengguna terpisah dan tetap dipertahankan saat paket dihapus/diperbarui.
API/provider/model tetap bisa diubah melalui Pengaturan dan CLI.

Label dukungan menjadi **Buy me a coffee** dengan tautan Tako pemilik yang sama.
Karya asli mulai rilis ini memakai **GPL-3.0-or-later**, sama dengan SweepDesk;
lisensi komponen pihak ketiga dipertahankan. Source disediakan bersama paket.

Panduan: [rilis](https://github.com/Zwart04/agenmini/releases/latest) ·
[Linux](CARA-PASANG-LINUX.md) · [Windows](CARA-PASANG-WINDOWS.txt) ·
[VPS](CARA-PASANG-VPS.txt) · [lisensi](LICENSE).

## 0.10.3

# Agen Mini 0.10.3

Pembuatan editor video satu klip memakai bagian kecil dengan pemeriksaan
perilaku, termasuk wiring kontrol dan inisialisasi. Konteks dependensi berisi
implementasi model yang sudah lulus, dengan batas ukuran; tidak memasukkan
kode jawaban dari evaluator. Perbaikan yang merusak sintaks dikembalikan.
Jalur ini dipakai bersama oleh lokal, API online dan router, melalui web
maupun Telegram. Pengaturan lama bernilai `0` tetap menonaktifkannya.

Kandidat gabungan Qwen 0.8B dan DeepSeek Coder 1.3B sudah lulus uji browser
impor, playback, trim, teks dan unduhan WebM, termasuk pembatalan/pemulihan.
Video hasil ekspor didekode untuk memeriksa durasi, gerakan, suara dan teks.
Ini hasil beberapa percobaan kelas 1B, bukan satu respons atau bukti semua
model kecil dapat menulis aplikasi apa pun. [Bukti dan batas](docs/LOCAL-APPS-EVAL.md).

## 0.10.2

Update web/CLI kini menampilkan status antrean dan proses supervisor. Pembaruan
serta pergantian runtime menunggu pekerjaan/pemasangan harness eksternal selesai.
Permintaan update divalidasi, dipublikasikan utuh, dan tidak menimpa antrean aktif.
Windows atau instalasi manual menyediakan tombol menuju installer resmi.

Auto-compact menjaga catatan kerja dan riwayat asli. Pemeriksaan kode menerima
patch beberapa baris untuk memperbaiki exception, dengan validasi dan rollback.
Tes yang sama dapat dijalankan lagi setelah perubahan berkas yang berhasil.
Web dan Telegram tetap memakai inti agen bersama.

Tautan dukungan pemilik tersedia di README, sidebar web, halaman Update, serta
`agen dukung` / `python -m app.cli dukung`. Tidak menambah layanan atau dependensi.

Pengujian UI memakai data terpisah pada desktop/mobile dan kedua tema.
Pemeriksaan keamanan mencakup autentikasi/origin, izin runtime, isolasi kredensial,
antrean update dan pemindaian rahasia. Tidak mengakses VPS atau akun provider.
Runtime eksternal dengan akses penuh tetap memiliki alat/izin sendiri.

Benchmark video editor kelas 1B belum dinyatakan selesai: lolos tes fungsi ekspor
belum membuktikan aplikasi lengkap bekerja di browser. Tidak ada klaim model
kecil setara model besar atau training bobot baru.

# Agen Mini 0.10.1

- Maskot gelap otomatis di tema terang; satu PNG transparan.
- Koreksi self-improve dicari sesuai scope ingatan bot; rahasia disaring.
- App yang belum teruji perilakunya tidak dijadikan skill terverifikasi.
- Proteksi origin browser dan throttle login terhadap forwarded header palsu.
- Packaging menolak berkas privat/symlink; secret scan otomatis di GitHub.
- Peta folder; tes reusable dan tool lokal dipertahankan.

# Agen Mini 0.10.0

Harness bawaan mengadaptasi inti kontrol DeepSeek ke Python: tindakan alat berurutan, identitas call/result, journal privat, deadline dan penanganan tindakan terputus tanpa replay otomatis. Mode Kosong tetap terpisah; runtime DeepSeek asli tetap pilihan eksternal yang dipasang saat dipilih. Atribusi MIT dan commit sumber disertakan dalam paket.

Panggilan alat tidak lagi terpotong diam-diam pada tiga panggilan pertama. Batch dibatasi delapan secara eksplisit; tindakan yang ditunda tercatat parsial sampai benar-benar dijalankan. Jalur edit proyek Windows dinormalisasi agar folder tidak terduplikasi; editor JS membaca HTML aktual.

Chat mendapat Panel kerja dengan editor ringan, perubahan sebelum/sesudah, draf kode langsung, preview offline terisolasi, Browser dan log. Editor menolak konflik dengan perubahan agen dan membuat salinan sebelum menyimpan. Preview memakai browser pengguna; panel Browser bukan mesin otomatisasi agen. Import module, backend dan situs yang menolak iframe memerlukan server/tab tersendiri. Model dan akses alat dapat dipilih pada chat.

Maskot dari aset pengguna dibersihkan menjadi PNG transparan dan dianimasikan melalui CSS saat bekerja. Panel diperiksa pada desktop dan mobile 390 px, dengan kontrol custom, fokus modal dan dukungan reduced motion. Tidak menambah Monaco, Node service atau server animasi.

Pemasang memperbaiki 404 pada rilis 0.9.0: placeholder versi URL gateway diganti saat packaging; binary dan SHA256 diunduh ke staging sebelum mengganti binary lama. Instalasi di atas versi lama mempertahankan data/model/akun. README serta panduan pasang, update dan remove ditulis ulang.

Uji model lokal CPU 0.8B/1.2B memakai tugas converter gambar dan editor teks, bukan landing page atau template hasil. Ditemukan keluaran terpotong, sintaks salah dan kontrak HTML/JS salah. Guard membatasi perbaikan, memvalidasi tiap berkas, dan menolak menyimpan proyek yang belum valid. Detail hasil serta batas kualitas model ada di VALIDATION.md. Tidak ada klaim training bobot atau kemampuan setara model besar.

Publikasi mensyaratkan GitHub Actions Linux, installer Windows nyata dan matriks CLI upstream pada commit yang sama. Pengujian tidak mengakses VPS atau akun provider pengguna.
