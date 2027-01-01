# TrustDoc AI Workbench

Buka `Buka TrustDoc AI.cmd` dari folder proyek. Gunakan menu kiri untuk
Document review, Document library, Compliance checks, Experiment lab,
Model evaluation dan Settings. Evidence Q&A mencari potongan teks lintas
dokumen sebelum meminta jawaban model lokal. Pencarian memakai kecocokan kata.

Document review menampilkan teks sumber dan kutipan, dengan keputusan reviewer
selama sesi. Checklist compliance diisi manusia. Library dapat mencari dokumen
sesi dan mengekspor teks ke JSON secara eksplisit. Evidence Q&A menyediakan
whole-document baseline, BM25, semantic MiniLM lokal, dan hybrid dengan top-k
1–10. Hasil menampilkan passage, kutipan, offset, halaman PDF jika ada, dan
status dukungan. Penilaian model dapat keliru; cocokkan hasil dengan sumber.

Experiment lab tetap mengekspor rencana JSON dan dapat menampilkan pilot Day 1.
Skrip LoRA lama tidak dijalankan. Model evaluation dapat mengimpor JSON hasil
retrieval sintetis dari `ask_document.retrieval_eval` dan JSON generasi lokal
dari `ask_document.live_eval`. Lihat `docs/evaluation-protocol.md` untuk
definisi metrik dan `docs/portfolio-technical-report.md` untuk hasil aktual
serta keterbatasan.

# TrustDoc AI — Dashboard lokal

## Membuka aplikasi

Klik dua kali `Buka TrustDoc AI.cmd`. Browser membuka dashboard lokal.
Strata dengan model lokal yang dikonfigurasi diperlukan untuk menjawab.
Tunggu status model siap. Secara default aplikasi memakai adapter Strata.
Basalt yang sudah berjalan dapat dipilih dengan variabel lingkungan yang
dijelaskan di `README.md`; aplikasi tidak memulai atau menghentikan Basalt.

Pilih hingga lima file PDF berbasis teks, DOCX, atau TXT, atau tempel teks.
Tulis pertanyaan dan klik Tanyakan. Periksa kutipan dan halaman sumber.
Gunakan pemeriksaan dukungan kutipan pada hasil jika diperlukan.
Simpan jawaban untuk mengunduh hasil. Klik Selesai untuk menutup sesi.

Ringkasan dashboard menunjukkan dokumen siap, jawaban tersedia, dan kutipan
yang telah dinilai pada sesi ini. Data sesi tidak disimpan otomatis.
Penilaian model dapat keliru dan tidak membuktikan kebenaran eksternal.
PDF hasil pindai memerlukan teks yang dapat dibaca. Periksa batas yang
ditampilkan aplikasi dan cocokkan kutipan dengan dokumen asli.

## Menyiapkan ulang lingkungan

Dari PowerShell di folder proyek, dengan Python 3.12 tersedia

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --no-deps -r requirements/run.lock
```

Aplikasi mengakses model pada loopback lokal. Jangan gunakan dokumen rahasia
di lingkungan yang belum mendapat izin. Lihat README dan laporan teknis untuk
quality gates, hasil aktual dan batasan evaluasi. Gunakan hanya dokumen
sintetis atau dokumen yang diizinkan.
