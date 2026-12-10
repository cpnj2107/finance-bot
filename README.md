# 💰 Asisten Keuangan Pribadi — Bot Telegram

Bot pencatat dan analis keuangan yang **100% gratis, offline, dan tanpa LLM/AI berbayar**.
Pembacaan dokumen memakai **Tesseract OCR** + **OpenCV**, sedangkan kategorisasi dan analisis
memakai aturan, kamus kata kunci, statistik, serta *pembelajaran dari koreksi Anda*.

---

## ✨ Fitur

| Area | Fitur |
|---|---|
| **Input manual** | Bahasa sehari-hari: `makan siang 25rb`, `+5jt gaji @bca`, `kopi 18.000 kemarin #kantor`, `tf 1jt bca ke dana`. Bisa banyak baris sekaligus. Satuan `rb/k/jt/juta`, tanggal `kemarin`, `3/12`, `5 des`. |
| **Input otomatis (OCR)** | Kirim **foto struk**, **screenshot bukti transfer** (BCA, Mandiri/Livin', BRImo, BNI, BSI, Jago, SeaBank, DANA, OVO, GoPay, ShopeePay, dll.), atau **PDF invoice** (digital maupun hasil scan). Bot membaca **total, tanggal, merchant/penerima/pengirim, bank, no. referensi, biaya admin, berita transfer, dan daftar item**. |
| **Dompet otomatis** | Bukti m-BCA/myBCA, Livin', BRImo, wondr, BSI, Jago, SeaBank, DANA, GoPay, OVO, dll. langsung masuk ke dompet bank/e-wallet yang sesuai. Dompet dibuat otomatis bila belum ada; bukti transfer/QRIS/invoice tidak pernah jatuh ke Tunai; struk dikenali cara bayarnya (TUNAI → Tunai, DEBIT BCA/QRIS → dompet terkait); pilihan dompet Anda per bank diingat. |
| **Validasi cerdas** | Total dicek silang terhadap *tunai − kembalian*, *subtotal/harga jual*, dan *jumlah item*. Jika OCR salah baca (mis. 90.900 terbaca 99.900), nominal **dikoreksi otomatis** dan alasannya ditampilkan. Ada indikator keyakinan 🟢🟡🔴. |
| **Anti-duplikat** | Hash gambar perseptual + no. referensi + nominal/tanggal, sehingga struk yang dikirim dua kali langsung terdeteksi. |
| **Import mutasi** | Kirim file **CSV/XLSX mutasi rekening/e-wallet**. Kolom terdeteksi otomatis (termasuk format BCA DB/CR), keterangan bank dibersihkan, lalu dikategorikan. Baris duplikat dilewati. |
| **Kategori pintar** | 350+ kata kunci Indonesia (Indomaret, Gojek, PLN, BPJS, Shopee, …). Saat Anda mengoreksi kategori, bot **mengingat polanya** untuk transaksi berikutnya. |
| **Multi dompet** | Tunai, rekening bank, e-wallet, kartu kredit; transfer antar dompet; koreksi saldo agar sama dengan aplikasi bank. |
| **Budget** | Per kategori dan total bulanan, dengan progress bar, batas aman per hari, proyeksi akhir bulan, serta **peringatan otomatis** di 80% dan 100%. |
| **Laporan & grafik** | Ringkasan harian/mingguan/bulanan/tahunan, donut kategori, grafik harian + kumulatif vs budget, tren 6 bulan. |
| **Insight otomatis** | Perbandingan dengan bulan lalu (periode setara), kategori yang naik, hari paling boros, kebocoran transaksi kecil, proyeksi, dan cek aturan **50/30/20**. |
| **Target tabungan** | Progress dan kebutuhan setoran per bulan menuju tenggat. |
| **Hutang & piutang** | Jatuh tempo, pelunasan sebagian, pengingat H-3. |
| **Transaksi rutin** | Gaji, sewa, cicilan, langganan dicatat otomatis (harian/mingguan/bulanan/tahunan), termasuk yang tertunda saat bot mati. |
| **Pengingat & laporan otomatis** | Rekap harian (default 21:00) dan laporan bulanan tiap tanggal 1. |
| **Dashboard web** | Buka `http://localhost:8080` di browser: kartu saldo & ringkasan, grafik kategori, **perbandingan per kategori vs periode sebelumnya**, **tren per kategori (pilih hingga 3)**, harian, akumulasi vs budget, tren 12 bulan, progress budget, dompet, insight, target, hutang, transaksi rutin, serta tabel transaksi yang bisa dicari/difilter dengan tombol 🧾 untuk melihat foto struk. Mendukung mode gelap dan HP. |
| **Export & backup** | Excel dengan sheet **Dashboard** modern (kartu ringkasan, grafik Excel asli, budget, dompet, target, insight; siap cetak landscape) + sheet Transaksi/Ringkasan dengan rumus hidup, CSV, PDF dari dashboard web, dan backup file database. |
| **Keamanan** | Whitelist ID Telegram; semua data tersimpan di komputer/server Anda sendiri (SQLite). |

---

## 🚀 Cara Memasang

### 1. Buat bot Telegram
1. Buka **@BotFather** di Telegram, kirim `/newbot`, lalu ikuti langkahnya. Salin **token** yang diberikan.
2. Buka **@userinfobot** untuk mengetahui **ID Telegram** Anda (angka).
3. Salin `.env.example` menjadi `.env`, lalu isi:
   ```
   TELEGRAM_BOT_TOKEN=token_dari_botfather
   ALLOWED_USER_IDS=123456789          # ID Anda; pisahkan dengan koma bila lebih dari satu (mis. pasangan)
   ```

### 2a. Jalankan dengan Docker (paling mudah, disarankan untuk server)
```bash
docker compose up -d --build
docker compose logs -f        # lihat log
```

### 2b. Windows (tanpa Docker)
1. Pasang **Python 3.10+** dari python.org dan centang *Add to PATH*.
2. Pasang **Tesseract**: https://github.com/UB-Mannheim/tesseract/wiki. Saat instalasi, centang bahasa **Indonesian**.
3. Klik dua kali `run.bat`.

### 2c. Linux / macOS / VPS
```bash
sudo apt install tesseract-ocr tesseract-ocr-ind   # Ubuntu/Debian
# macOS: brew install tesseract tesseract-lang
chmod +x run.sh && ./run.sh
```

### 2c-VPS. VPS (Ubuntu/Debian) — satu perintah, lengkap dengan auto-update
Lihat **[PANDUAN_VPS.md](PANDUAN_VPS.md)**. Ringkasnya, di dalam folder aplikasi di VPS:
```bash
sudo bash setup_vps.sh
```
Skrip memasang semuanya (swap, Tesseract, Python, layanan systemd, backup harian 02:30) dan
**auto-update** tiap 15 menit / perintah `/update` — dari zip yang diunggah ke `/opt/finance-bot-updates/`
atau dari repository GitHub — dengan backup dan **rollback otomatis** bila versi baru gagal.
Kelola dengan perintah `financebot` (`status`, `log`, `restart`, `backup`, `cek-update`, `rollback`, `repo`).

### 2d. Windows: otomatis menyala saat komputer start & berjalan di background
1. Jalankan `run.bat` sekali sampai bot berjalan normal (agar library terpasang), lalu **tutup jendelanya**.
2. Klik dua kali **`pasang_autostart.bat`** dan pilih **Y** untuk langsung menjalankan bot di background.
3. Selesai. Mulai sekarang bot menyala otomatis tanpa jendela setiap Windows dinyalakan.

| File | Fungsi |
|---|---|
| `pasang_autostart.bat` | Mendaftarkan autostart (sekali saja) |
| `jalankan_background.vbs` | Menjalankan bot di background secara manual |
| `hentikan_bot.bat` | Mematikan bot yang berjalan di background (mis. sebelum update) |
| `hapus_autostart.bat` | Membatalkan autostart |
| `data\bot.log` | Catatan aktivitas/error bot (karena tidak ada jendela) |

Bot otomatis mencoba menyambung ulang bila internet belum siap saat komputer baru menyala, dan menolak berjalan dua kali sekaligus.
Jika ingin memakai `run.bat` (dengan jendela) lagi, matikan dulu bot background dengan `hentikan_bot.bat`.

> Bot hanya aktif selama programnya berjalan. Agar menyala 24 jam, jalankan di PC yang selalu hidup, Raspberry Pi, atau VPS (termasuk paket VPS gratis dari beberapa penyedia cloud).

---

## 📖 Cara Pakai Singkat

```
makan siang 25rb
kopi 18rb @gopay kemarin #kantor
+7,5jt gaji @bca
tf 500rb bca ke dana
whiskas 60rb /hewan               ← paksa kategori
```
📸 Kirim foto struk → periksa hasil bacaan → **✅ Simpan** (atau koreksi nominal, tanggal, kategori, dan dompet lewat tombol).
💡 Tambahkan caption `@bca` pada foto untuk langsung memilih dompet.

| Perintah | Fungsi |
|---|---|
| `/laporan [hari\|minggu\|bulan\|bulanlalu\|tahun\|12/2026]` | Ringkasan |
| `/grafik`, `/insight` | Grafik & analisis |
| `/saldo`, `/dompet tambah BCA bank 2jt`, `/dompet koreksi BCA 1.750.000` | Dompet |
| `/budget makan 1,5jt`, `/budget total 6jt` | Budget bulanan |
| `/target tambah Laptop 12jt 31/12/2027`, `/target isi 1 500rb` | Target tabungan |
| `/hutang Budi 500rb tgl 30/12`, `/piutang Andi 200rb`, `/bayar 1 100rb` | Hutang/piutang |
| `/rutin tambah bulanan 25 1,5jt sewa kos @bca` | Transaksi rutin |
| `/riwayat`, `/cari kopi`, `/hapus 12`, `/undo` | Kelola transaksi |
| `/kategori tambah Hewan pengeluaran 🐱`, `/kategori kata Hewan whiskas,pasir` | Kategori |
| `/export bulan`, `/csv`, `/backup` | Export & backup |
| `/pengingat off` | Matikan rekap harian |
| Tombol menu: ✍️ Catat · 📷 Scan · 👛 Saldo · 📊 Laporan · 📜 Riwayat · ☰ Menu | Selalu tampil di bawah kolom chat |
| `/dashboard` · `/keluarweb` | Alamat aplikasi web · keluarkan semua perangkat |
| `/versi` · `/update` | Versi aplikasi · cek pembaruan (VPS) |

---

## 📱 Aplikasi Web (bisa dipasang di HP)

Aplikasi web ikut menyala otomatis bersama bot dan memakai database yang sama, jadi semua yang dicatat
lewat Telegram langsung muncul di web, dan sebaliknya.

| Menu | Isi |
|---|---|
| 🏠 Beranda | Ringkasan, grafik, budget, dompet, insight. Ganti periode dengan **‹ ›** atau **geser layar** (Minggu / Bulan / Tahun / Rentang). Unduh Excel / PDF |
| ＋ Catat | Ketik cepat seperti di Telegram (`makan 25rb`, `+5jt gaji @bca`, `tf 1jt bca ke dana`) atau isi formulir |
| 📸 Scan | Foto struk / invoice / bukti transfer (atau PDF), lalu periksa dan simpan. Dompet bank terdeteksi otomatis |
| 📋 Transaksi | Cari & saring, ketuk untuk **ubah** atau **hapus**, lihat foto bukti |
| ☰ Lainnya | Tambah dompet, koreksi saldo, dompet default, atur budget, unduh data & laporan PDF, sambungkan Gmail, tema terang/gelap, keluar |

**Masuk**, pilih salah satu:
- **Passcode:** di VPS jalankan `sudo financebot passcode`. Passcode disimpan di `.env` dalam bentuk hash, jadi **jangan pernah ditulis di kode/repository**. Setiap kali ada yang masuk, bot memberi tahu di Telegram. Setelah 5 kali salah, login dikunci 15 menit. Untuk kembali memakai kode Telegram: `sudo financebot passcode-off`.
- **Kode Telegram** (bawaan bila passcode belum diatur): tekan *Kirim kode ke Telegram*, lalu bot mengirim kode 6 digit (berlaku 5 menit, sekali pakai).

Sesi berlaku 30 hari (`WEB_SESSION_DAYS`). Kirim `/keluarweb` ke bot untuk mengeluarkan semua perangkat.

**Di VPS dengan domain sendiri (HTTPS otomatis):**
1. Arahkan record A domain (dan `www`) ke IP VPS. Di VPS NAT, tambahkan juga domainnya di panel *Domain & Website*.
2. Jalankan `sudo financebot domain nama-domain-anda.com`. Caddy dipasang dan sertifikat HTTPS diurus otomatis (termasuk perpanjangannya).
3. Buka `https://nama-domain-anda.com` di HP, lalu pilih menu browser → **Tambahkan ke layar utama**.

**Di komputer sendiri:** buka **http://localhost:8080**. Untuk membuka dari HP di WiFi yang sama, isi `WEB_HOST=0.0.0.0` di `.env`,
jalankan ulang bot, lalu ketik `/dashboard` di Telegram untuk mendapatkan alamatnya.

Keamanan: kode login hanya dikirim ke ID Telegram di `ALLOWED_USER_IDS`, passcode & sesi disimpan sebagai hash,
cookie `HttpOnly`/`Secure`/`SameSite=Strict`, perlindungan CSRF, CSP ketat, batas percobaan kode, dan aplikasinya
sendiri hanya mendengarkan `127.0.0.1` (yang terbuka ke internet hanya Caddy/HTTPS).

### 📷 Beberapa foto sekaligus (album)

Pilih sampai 10 foto struk atau screenshot bukti transfer, lalu kirim sekaligus. Bot membacanya berurutan, lalu mengirim **satu ringkasan**
(nominal, kategori, dompet per foto) dengan tombol **✅ Simpan semua**, **❌ Batal semua**, atau **🔎 Periksa satu per satu**.
Foto yang ditandai ⚠️ (kemungkinan duplikat) atau yang masih perlu dipilih dompetnya tidak ikut "Simpan semua", dan tampil sebagai kartu sendiri.

### 📄 Laporan bulanan PDF

Setiap tanggal 1 pukul 08:00, bot mengirim laporan bulan lalu dalam bentuk PDF 2 halaman. Isinya: ringkasan, grafik per kategori dan harian,
budget, saldo dompet, 10 pengeluaran terbesar, pindah dana, dan catatan otomatis.
Untuk meminta kapan saja: `/laporanpdf` (bulan ini), `/laporanpdf lalu`, atau `/laporanpdf 2026-11`. Laporan juga bisa diunduh di web: **Lainnya → Laporan bulanan PDF**.

### 📧 Email transaksi dari Gmail (otomatis, dengan konfirmasi)

Kirim `/gmail` ke bot (atau di web: **Lainnya → Sambungkan Gmail**) untuk mendapat skrip Google Apps Script.
Tempel skripnya di **script.google.com**, lalu jalankan fungsi `pasang`. Setiap 5 menit, email dari bank, e-wallet, Grab/Gojek,
Tokopedia, dan lainnya diteruskan ke bot dan muncul sebagai kartu **✅ Simpan / ❌ Abaikan**. Tidak ada yang tersimpan tanpa persetujuan Anda.
Hanya email dari daftar pengirim itu yang keluar dari Gmail, dan kunci skrip bisa diganti kapan saja dengan `/gmail`.

**Pindah dana** (top-up e-wallet milik sendiri, transfer ke rekening atas nama sendiri atau pasangan, tarik tunai, bayar kartu kredit)
dicatat sebagai 🔁 transfer antar dompet, bukan pengeluaran. Ini berlaku untuk email maupun foto bukti yang dikirim ke bot.
Daftarkan nama & nomor e-wallet sendiri dengan `sudo financebot pemilik`. Data ini disimpan di `.env` VPS, tidak di repository.
Nomor HP hanya dicocokkan bila penerimanya e-wallet, karena nomor VA toko bisa memuat nomor HP.

### 💾 Backup harian ke Telegram

Setiap hari pukul 03:00 (`BACKUP_TELEGRAM_TIME`), bot mengirim file `backup-….db.gz` ke admin (ID pertama di `ALLOWED_USER_IDS`).
Dengan begitu data tetap aman walaupun VPS bermasalah. `/backup` mengirim backup saat itu juga.
**Memulihkan:** kirim file backup itu kembali ke bot, tekan **♻️ Ya, pulihkan**, dan bot menyala ulang dengan data tersebut.
Data sebelum pemulihan tetap disimpan sebagai `data/sebelum-pulih-*.db`.

### 👨‍👩‍👧 Buku bersama (suami/istri/keluarga)

Semua ID di `ALLOWED_USER_IDS` otomatis mencatat ke **satu buku** milik **ID pertama** di daftar itu.
Saldo, budget, laporan, dan aplikasi web jadi sama untuk semua anggota, dan setiap transaksi menyimpan siapa yang mencatat (✍️).
Data yang terlanjur dicatat anggota di bukunya sendiri digabung otomatis saat bot menyala. Untuk buku terpisah per orang, isi `SHARED_BOOK=0` di `.env`.

### 👥 Beberapa bot keuangan sekaligus (VPS)

Satu VPS bisa menjalankan beberapa bot dengan token Telegram, database, backup, passcode, dan subdomain masing-masing.
Datanya terpisah total, sementara kodenya dipakai bersama, jadi satu kali update langsung memperbarui semua bot.

```
sudo financebot tambah crabby      # minta token bot baru, ID pemakai, nama app, domain, passcode
financebot daftar                  # semua bot & alamat webnya
financebot status crabby           # perintah lain menerima NAMA bot: log, restart, backup, env, passcode, domain
sudo financebot hapus crabby       # matikan (data diarsipkan, tidak dihapus)
```
Sebelum `tambah`, buat record DNS A untuk subdomainnya (mis. `crabby` → IP VPS). Tiap bot butuh ±100–150 MB RAM.

Ingin mencoba dengan data contoh? Jalankan `python -m tests.demo_data data/demo.db`, lalu set `DB_PATH=data/demo.db`.

## 🗂 Struktur Proyek
```
bot/
  main.py            titik masuk, registrasi handler & jadwal
  handlers.py        semua interaksi Telegram (perintah, tombol, OCR flow, import)
  ocr.py             preprocessing gambar (deskew, denoise, dark-mode) + Tesseract + PDF
  receipt_parser.py  ekstraksi total/tanggal/merchant/bank/ref + validasi silang
  text_parser.py     parser input bahasa sehari-hari
  categorizer.py     kategori berbasis kata kunci + pola hasil belajar
  reports.py         laporan, insight, grafik
  exporter.py        Excel/CSV, import mutasi
  xlsx_dashboard.py  sheet Dashboard modern di file Excel
  db.py              skema & query SQLite
  web.py             server aplikasi web + API (tanpa library tambahan)
  webapi.py          operasi tulis web: catat/edit/hapus, scan, dompet, budget
  webauth.py         login kode Telegram & sesi
  wallets.py         deteksi dompet otomatis (dipakai bot & web)
  static/            aplikasi web (PWA): app.html, app.js, dashboard.js, ikon, Chart.js
tests/
  test_parsers.py    unit test parser
  test_ocr.py        test OCR dengan contoh dokumen nyata
  test_web.py        test aplikasi web (login, CSRF, CRUD, scan, dompet, budget)
  demo_data.py       pengisi database contoh untuk mencoba dashboard
  simulate.py        simulasi end-to-end dengan server Telegram palsu (tanpa internet)
  samples/           contoh struk, bukti transfer, invoice, mutasi
```

## 🧪 Pengujian
```bash
pip install pytest
python -m pytest -q          # unit test + OCR
python -m tests.simulate     # simulasi lengkap seluruh alur bot
```

## 💡 Tips Akurasi OCR
- Foto lurus dari atas, terang, dan tanpa bayangan; struk mengisi sebagian besar frame.
- Untuk bukti transfer, kirim **screenshot** (bukan foto layar) karena hasilnya hampir selalu akurat.
- Jika ada yang salah baca, koreksi lewat tombol. Koreksi kategori akan diingat.
- Tombol **📃 Lihat teks OCR** menampilkan apa yang dibaca mesin.

## 🔒 Privasi
Seluruh data (database `data/finance.db` dan foto bukti di `data/receipts/`) hanya tersimpan di perangkat atau server tempat bot dijalankan. Tidak ada layanan pihak ketiga selain API Telegram. Backup folder `data/` secara berkala.

## Pindah VPS (mulai dengan buku kosong)

Yang dibawa hanya pengaturan: token semua bot, ID Telegram, passcode, pemilik dana, domain, dan repo update.
Transaksi tidak ikut; data lama tetap tersimpan di VPS lama.

1. Arahkan record A domain (dan subdomain bot tambahan) ke IP VPS baru. Bila VPS-nya NAT, tambahkan juga domain di panel VPS baru.
2. Di **VPS lama**: `sudo financebot cek-update`, tunggu 2 menit, lalu
   `sudo financebot pindah-ekspor IP-VPS-BARU PORT-SSH` (masukkan password VPS baru, jawab `y` untuk mematikan bot lama).
3. Di **VPS baru**:
   ```
   apt-get update && apt-get install -y git
   git clone https://github.com/cpnj2107/finance-bot /root/finance-bot
   bash /root/finance-bot/scripts/pindah.sh impor
   ```
4. Kirim `/start` ke setiap bot, dan `/gmail` lagi bila memakai integrasi Gmail.

Ada masalah? Kembalikan bot di VPS lama dengan `sudo financebot pindah-batal`, setelah bot di VPS baru dimatikan.

## Pesan suara (voice note)

Kirim voice note ke bot, misalnya *"makan siang dua puluh lima ribu, parkir lima ribu pakai GoPay"*.
Bot menampilkan teks yang terdengar beserta transaksinya, lalu Anda tekan **Simpan** (atau ✏️ Ketik ulang / ❌ Batal).

- Pengenal suara: Whisper (faster-whisper) berjalan **lokal di VPS**. Gratis, tanpa API luar, tanpa LLM.
- Satu layanan (`financebot-stt`) dipakai bersama oleh semua bot. Model dimuat saat ada pesan suara dan
  selalu siaga di memori supaya pesan suara langsung diproses.
- Angka lisan diubah otomatis: "satu setengah juta" → 1.500.000, "dua juta lima ratus ribu" → 2.500.000.
- Beberapa transaksi dalam satu pesan dipisah dengan koma / "dan" / "terus". Dompet bisa disebut dengan
  "pakai/via/dari &lt;nama dompet&gt;".

Aktifkan sekali di VPS (RAM ≥ 2 GB disarankan):
```
sudo financebot suara            # pasang library + unduh model 'small' (±900 MB total, 3–8 menit)
sudo financebot suara status     # cek layanan
sudo financebot suara model base # ganti model (base lebih ringan, medium lebih akurat)
sudo financebot suara off        # matikan
```

## Struk belanja berisi banyak barang

- **Rincian barang disimpan** per transaksi. Buka lewat tombol 🧾 Rincian di kartu transaksi, atau dari aplikasi web
  (ketuk transaksi → "barang di struk").
- **✂️ Pecah per kategori**: satu struk supermarket bisa dicatat sebagai beberapa transaksi (Makan & Minum,
  Perawatan Diri, Belanja Harian, …). Jumlahnya selalu sama dengan total struk: barang yang tidak terbaca masuk ke
  kategori utama, dan bila jumlah barang melebihi total (diskon) dibagi proporsional.
- **Cek silang total**: bila Sub Total dan baris Pembayaran (mis. "Pembayaran-BCA (DEBIT)") berbeda, bot tidak
  menebak; muncul tombol untuk memilih angka yang benar.
- **Foto kecil/buram** (sisi terpendek < 600 px) dibaca dengan beberapa cara sekaligus, lalu total & tanggal
  ditentukan lewat voting.
- Kategori baru **🧴 Perawatan Diri** (sabun mandi, sampo, odol, Pepsodent, Lux, Gillette, …) otomatis ditambahkan
  ke database lama.

## Tanya pakai bahasa biasa

Ketik (atau ucapkan lewat pesan suara) pertanyaan seperti:
`berapa habis buat kopi bulan ini?` · `pengeluaran istri minggu ini?` · `transaksi terbesar november` ·
`kategori paling boros bulan lalu?` · `rata-rata belanja per hari bulan ini` · `berapa kali beli bensin bulan ini?` ·
`berapa hemat tahun ini?` · `saldo gopay?` · `sisa budget makan?` · `transaksi di atas 500 ribu minggu ini`.
Berbasis aturan (tanpa LLM). Kata yang dicari juga dicocokkan dengan rincian barang di struk belanja.
Lihat contoh lain dengan /tanya.

## OCR PaddleOCR (PP-OCRv6)

`sudo financebot ocr-paddle` memasang dan langsung mengaktifkan PaddleOCR (model medium, selalu siaga di memori)
untuk semua bot; Tesseract hanya ikut membaca bila PaddleOCR ragu (total tidak ketemu / keyakinan rendah). PaddleOCR berjalan sebagai satu layanan bersama
(`financebot-ocr`) di lingkungan Python terpisah (`.venv-ocr`) dengan onnxruntime: tanpa framework PaddlePaddle,
tanpa GPU, gratis, dan foto tidak keluar dari VPS. Hasil PaddleOCR berupa kotak teks berkoordinat, lalu disusun
ulang menjadi baris yang toleran terhadap foto miring sebelum masuk parser yang sama.

```
sudo financebot ocr-paddle             # pasang + unduh model PP-OCRv6 small (sekali)
sudo financebot ocr-banding            # bandingkan pada 30 struk tersimpan (kunci = nominal/tanggal yang Anda simpan)
sudo financebot ocr-banding crabby 50  # bot tambahan, 50 struk
sudo financebot ocr-banding /folder    # folder bebas; kunci opsional dari nama file: toko_27000_2026-12-10.jpg
sudo financebot ocr-mesin gabungan     # pakai PaddleOCR + Tesseract (voting) untuk semua bot
sudo financebot ocr-mesin tesseract    # kembali ke bawaan
sudo financebot ocr-paddle model medium|small|tiny   # ganti ukuran model
sudo financebot ocr-paddle off         # matikan & kembali ke Tesseract
```
Bila layanan PaddleOCR mati atau model belum siap, bot otomatis memakai Tesseract.

