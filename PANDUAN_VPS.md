# 🚀 Panduan Memindahkan Bot ke VPS

Untuk VPS **Ubuntu 24.04** (juga Ubuntu 22.04 / Debian 12), minimal **1 vCPU, 1 GB RAM, 20 GB disk**.
Pilih **Tidak ada** di Install Aplikasi dan Control Panel saat memesan VPS.

---

## Langkah 1 — Siapkan file di komputer Windows

1. **Matikan bot di Windows** agar tidak ada transaksi baru selama pindah:
   jalankan `hentikan_bot.bat` lalu `hapus_autostart.bat` (bila pernah dipasang).
2. Ekstrak `finance-bot.zip` versi terbaru ke folder baru, misalnya `D:\upload\finance-bot`.
3. Dari folder lama `D:\finance-bot`, **salin folder `data` dan file `.env`** ke `D:\upload\finance-bot`
   (timpa bila ditanya). Folder `data` berisi database & foto struk Anda.
   *Jangan* ikut menyalin folder `.venv` (khusus Windows, tidak terpakai di VPS).
4. Klik kanan folder `D:\upload\finance-bot` → **Compress to ZIP file** → hasilnya `finance-bot.zip`.

## Langkah 2 — Unggah ke VPS

Buka **PowerShell** di Windows, lalu (ganti `IP-VPS` dan `PORT` sesuai data dari penyedia VPS):

```powershell
scp -P PORT D:\upload\finance-bot.zip root@IP-VPS:/root/
```

> Bila SSH memakai port standar 22, `-P PORT` boleh dihapus.
> Alternatif tanpa perintah: aplikasi **WinSCP** (drag & drop file ke `/root/`).

## Langkah 3 — Jalankan setup

Masih di PowerShell, masuk ke VPS:

```powershell
ssh -p PORT root@IP-VPS
```

Lalu di VPS, salin-tempel perintah ini:

```bash
apt-get update && apt-get install -y unzip
unzip -o finance-bot.zip && cd finance-bot
sed -i 's/\r$//' setup_vps.sh
bash setup_vps.sh
```

Setup berjalan ±3–6 menit. Bila `.env` belum berisi token, Anda akan ditanya:
- **TELEGRAM_BOT_TOKEN** — dari @BotFather
- **ID Telegram** — dari @userinfobot
- **URL repository** untuk auto-update — boleh dikosongkan dulu (lihat Langkah 6)

Selesai bila muncul **`BOT BERJALAN 🎉`**. Coba kirim `/versi` ke bot di Telegram.

## Langkah 4 — Buka dashboard

Dari PowerShell **di komputer Anda** (bukan di dalam VPS):

```powershell
ssh -p PORT -L 8080:localhost:8080 root@IP-VPS
```

Biarkan jendela itu terbuka, lalu buka **http://localhost:8080** di browser.
Cara ini aman: dashboard tidak terbuka ke internet, hanya lewat koneksi SSH terenkripsi.

## Langkah 5 — Samakan saldo (bila perlu)

Bila ada dompet yang saldonya belum sesuai aplikasi bank:
`/dompet koreksi BCA 4.750.000`

---

## Langkah 6 — Auto-update

Bot memeriksa pembaruan **tiap 15 menit**, atau langsung saat Anda kirim **`/update`** di Telegram.
Setiap update: backup database → simpan versi lama → pasang versi baru → uji bot menyala →
**bila gagal otomatis kembali ke versi lama**. Hasilnya dikirim ke Telegram.

### Cara A — Tanpa GitHub (langsung bisa)
Unggah zip versi baru ke folder update:
```powershell
scp -P PORT D:\Downloads\finance-bot.zip root@IP-VPS:/opt/finance-bot-updates/
```
Lalu kirim `/update` di Telegram (atau tunggu ≤15 menit).

### Cara B — Dengan GitHub (sepenuhnya otomatis)
1. Buat repository **privat** di GitHub, misalnya `finance-bot`.
2. Hubungkan GitHub di **claude.ai → Settings → Connectors**, agar Claude bisa mengirim
   perubahan aplikasi langsung ke repository tersebut.
3. Di VPS jalankan (ganti NAMA dengan username GitHub Anda):
   ```bash
   sudo financebot repo git@github.com:NAMA/finance-bot.git
   ```
   Perintah ini menampilkan **deploy key**. Tambahkan di GitHub:
   repo → **Settings → Deploy keys → Add deploy key** (jangan centang *Allow write access*),
   lalu tekan Enter di VPS.
4. Mulai sekarang, setiap perubahan yang masuk ke repo terpasang otomatis di VPS.

---

## Perintah sehari-hari (di VPS)

| Perintah | Fungsi |
|---|---|
| `financebot status` | Status bot, versi, update & backup terakhir, RAM, disk |
| `financebot log` | Lihat log berjalan (Ctrl+C keluar) |
| `sudo financebot restart` | Jalankan ulang bot |
| `sudo financebot env` | Ubah `.env` (token, PIN dashboard, dll.) lalu restart |
| `sudo financebot backup` | Backup database sekarang |
| `sudo financebot cek-update` | Cek pembaruan sekarang |
| `sudo financebot rollback` | Kembali ke versi sebelum update terakhir |
| `sudo financebot repo URL` | Hubungkan auto-update ke repository Git |
| `financebot dashboard` | Cara membuka dashboard |

Di Telegram: **`/versi`** (versi & riwayat update) dan **`/update`** (cek pembaruan sekarang).

**Lokasi penting:** aplikasi `/opt/finance-bot` · data `/opt/finance-bot/data` ·
backup harian `/opt/finance-bot/backups` (jam 02:30, disimpan 14 hari) ·
log update `/opt/finance-bot/data/update.log`.

Untuk menyimpan backup di komputer Anda:
```powershell
scp -P PORT root@IP-VPS:/opt/finance-bot/backups/*.gz D:\backup-keuangan\
```

## Bila ada masalah

| Gejala | Solusi |
|---|---|
| `BOT BERJALAN` tidak muncul | `financebot log` → lihat pesan error terakhir |
| "Token ditolak Telegram" | `sudo financebot env` → periksa `TELEGRAM_BOT_TOKEN` |
| Bot dobel / pesan "Conflict" di log | Pastikan bot di Windows sudah dimatikan |
| Struk lama tidak tampil di dashboard | Pastikan folder `data/receipts` ikut terunggah |
| Update gagal terus | Lihat `/opt/finance-bot/data/update.log`; bot tetap berjalan di versi lama |
