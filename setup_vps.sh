#!/usr/bin/env bash
# =============================================================================
#  Setup Finance Bot di VPS (Ubuntu 22.04/24.04, Debian 12)
#
#  Cara pakai (dari dalam folder finance-bot yang sudah di-upload ke VPS):
#      sudo bash setup_vps.sh
#
#  Yang dilakukan skrip ini:
#   1. Membuat swap 1 GB bila RAM < 2 GB
#   2. Memasang Python, SQLite, PaddleOCR PP-OCRv6 (OCR foto, lingkungan Python terpisah)
#   3. Mengatur zona waktu ke Asia/Jakarta
#   4. Menyalin aplikasi ke /opt/finance-bot (data lama dari Windows ikut dipindah)
#   5. Menanyakan token bot & ID Telegram bila .env belum ada, lalu mengujinya
#   6. Membuat layanan systemd: bot otomatis menyala saat VPS restart / crash
#   7. Backup database otomatis setiap hari jam 02:30 (disimpan 14 hari)
#   8. Memasang perintah `financebot` untuk status, log, restart, update, backup
#   9. Auto-update: tiap 15 menit / perintah /update (dari zip unggahan atau repo Git),
#      dengan backup + rollback otomatis bila versi baru gagal
#
#  Aman dijalankan ulang (misalnya untuk update): data & .env tidak ditimpa.
# =============================================================================
set -euo pipefail

APP_DIR="/opt/finance-bot"
APP_USER="financebot"
SWAP_MB=1024
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
QUICK=0   # --quick: dipakai auto-update (tanpa swap/apt/pertanyaan; gagal = exit 1 agar bisa rollback)
[[ "${1:-}" == "--quick" ]] && QUICK=1

c_info=$'\e[1;36m'; c_ok=$'\e[1;32m'; c_warn=$'\e[1;33m'; c_err=$'\e[1;31m'; c_off=$'\e[0m'
info() { echo "${c_info}==>${c_off} $*"; }
ok()   { echo "${c_ok}[OK]${c_off} $*"; }
warn() { echo "${c_warn}[!]${c_off} $*"; }
die()  { echo "${c_err}[GAGAL]${c_off} $*" >&2; exit 1; }

# ----------------------------------------------------------------------------- cek awal
[[ $EUID -eq 0 ]] || die "Jalankan sebagai root: sudo bash setup_vps.sh"
[[ -f "$SRC_DIR/bot/main.py" ]] || die "Jalankan skrip ini dari dalam folder finance-bot (bot/main.py tidak ditemukan)."
command -v systemctl >/dev/null && [[ -d /run/systemd/system ]] \
  || die "systemd tidak tersedia di server ini. Gunakan Docker: docker compose up -d"
# shellcheck disable=SC1091
. /etc/os-release
case "${ID:-}" in
  ubuntu|debian) ok "OS: ${PRETTY_NAME}" ;;
  *) warn "OS ${PRETTY_NAME:-tidak dikenal} belum diuji; skrip tetap dicoba (butuh apt-get)." ;;
esac
command -v apt-get >/dev/null || die "apt-get tidak ditemukan. Skrip ini untuk Ubuntu/Debian."

if (( QUICK == 0 )); then
# ----------------------------------------------------------------------------- 1. swap
mem_mb=$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)
swap_mb=$(awk '/SwapTotal/{print int($2/1024)}' /proc/meminfo)
info "RAM ${mem_mb} MB, swap ${swap_mb} MB"
make_swap() {  # tidak pernah menyentuh swap/file milik penyedia VPS; gagal = lewati dengan aman
  local sf=/swapfile
  [[ -e "$sf" ]] && sf=/swapfile-financebot
  if [[ ! -e "$sf" ]]; then
    fallocate -l "${SWAP_MB}M" "$sf" 2>/dev/null || dd if=/dev/zero of="$sf" bs=1M count="$SWAP_MB" status=none 2>/dev/null || return 1
    chmod 600 "$sf" && mkswap "$sf" >/dev/null 2>&1 || { rm -f "$sf" 2>/dev/null; return 1; }
  fi
  if swapon "$sf" 2>/dev/null; then
    grep -q "^$sf " /etc/fstab || echo "$sf none swap sw 0 0" >> /etc/fstab
    echo 'vm.swappiness=10' > /etc/sysctl.d/99-financebot.conf
    sysctl -q -p /etc/sysctl.d/99-financebot.conf 2>/dev/null || true
    return 0
  fi
  [[ "$sf" == /swapfile-financebot ]] && rm -f "$sf" 2>/dev/null
  return 1
}
if (( mem_mb < 2000 && swap_mb < 256 )); then
  info "Membuat swap ${SWAP_MB} MB (mencegah kehabisan memori saat membaca struk)…"
  if make_swap; then
    ok "Swap aktif"
  else
    warn "VPS ini tidak mengizinkan menambah swap (umum pada VPS jenis container). Bot tetap dipasang."
  fi
elif (( mem_mb >= 2000 )); then
  ok "Swap tidak diperlukan (RAM ${mem_mb} MB)"
else
  ok "Swap sudah ada (${swap_mb} MB), tidak perlu ditambah"
fi

# ----------------------------------------------------------------------------- 2. paket
info "Memasang paket sistem (Python, SQLite, pustaka OCR)… ini bisa 1–3 menit"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  python3 python3-venv python3-pip libgl1 \
  libglib2.0-0 tzdata sqlite3 rsync ca-certificates curl git unzip openssh-client >/dev/null
py_ok=$(python3 -c 'import sys; print(int(sys.version_info >= (3, 10)))')
[[ "$py_ok" == "1" ]] || die "Butuh Python 3.10 atau lebih baru (terpasang: $(python3 -V))."
ok "$(python3 -V)"

# ----------------------------------------------------------------------------- 3. zona waktu
if command -v timedatectl >/dev/null; then
  timedatectl set-timezone Asia/Jakarta 2>/dev/null || ln -sf /usr/share/zoneinfo/Asia/Jakarta /etc/localtime
else
  ln -sf /usr/share/zoneinfo/Asia/Jakarta /etc/localtime
fi
ok "Zona waktu server: Asia/Jakarta (WIB)"
fi  # akhir bagian non-quick

# ----------------------------------------------------------------------------- 4. user & salin aplikasi
id -u "$APP_USER" >/dev/null 2>&1 || useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"
mkdir -p "$APP_DIR"
if [[ "$SRC_DIR" != "$APP_DIR" ]]; then
  info "Menyalin aplikasi ke $APP_DIR…"
  rsync -a --delete \
    --exclude '.venv*/' --exclude 'data/' --exclude 'backups/' --exclude '.env' --exclude '.git/' \
    --exclude '.build*' --exclude '__pycache__/' --exclude '.pytest_cache/' \
    --exclude 'bot/static/chart.umd.min.js' \
    "$SRC_DIR/" "$APP_DIR/"
  [[ -f "$SRC_DIR/bot/static/chart.umd.min.js" ]] && cp "$SRC_DIR/bot/static/chart.umd.min.js" "$APP_DIR/bot/static/"
  # data lama (misalnya dari komputer Windows) — hanya disalin bila di server belum ada database
  if [[ -f "$SRC_DIR/data/finance.db" ]]; then
    if [[ -f "$APP_DIR/data/finance.db" ]]; then
      warn "Database sudah ada di $APP_DIR/data — data dari folder upload TIDAK menimpanya."
    else
      info "Memindahkan data lama (database, foto struk) ke server…"
      mkdir -p "$APP_DIR/data"
      rsync -a --exclude 'bot.lock' --exclude 'bot.pid' --exclude '*.log*' "$SRC_DIR/data/" "$APP_DIR/data/"
      ok "Data lama dipindahkan: $(sqlite3 "$APP_DIR/data/finance.db" 'SELECT COUNT(*) FROM transactions' 2>/dev/null || echo '?') transaksi"
    fi
  fi
  [[ -f "$APP_DIR/.env" || ! -f "$SRC_DIR/.env" ]] || cp "$SRC_DIR/.env" "$APP_DIR/.env"
fi
mkdir -p "$APP_DIR/data" "$APP_DIR/backups"
# Chart.js untuk dashboard (tidak disimpan di repository Git): unduh bila belum ada, cek checksum
CHARTJS="$APP_DIR/bot/static/chart.umd.min.js"
CHARTJS_SHA="74401d738dd3e03ee5dfb3b6841210fe2c4ead8a960c4011ca4ba0b78a9fd8f3"
if [[ ! -f "$CHARTJS" ]] || ! echo "$CHARTJS_SHA  $CHARTJS" | sha256sum -c --status; then
  if curl -fsSL --max-time 60 -o "$CHARTJS.tmp" "https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.js" \
     && echo "$CHARTJS_SHA  $CHARTJS.tmp" | sha256sum -c --status; then
    mv "$CHARTJS.tmp" "$CHARTJS"
  else
    rm -f "$CHARTJS.tmp"
    warn "Chart.js gagal diunduh; grafik dashboard tidak tampil (angka & tabel tetap). Akan dicoba lagi saat update."
  fi
fi
# file dari Windows: buang akhir baris CRLF
find "$APP_DIR" -maxdepth 2 \( -name '*.sh' -o -name '.env' -o -name '.env.example' \) -type f -exec sed -i 's/\r$//' {} +

# ----------------------------------------------------------------------------- 5. konfigurasi .env
ENV="$APP_DIR/.env"
[[ -f "$ENV" ]] || cp "$APP_DIR/.env.example" "$ENV"
set_env() {  # set_env KUNCI NILAI
  if grep -qE "^$1=" "$ENV"; then sed -i "s|^$1=.*|$1=$2|" "$ENV"; else echo "$1=$2" >> "$ENV"; fi
}
get_env() { grep -E "^$1=" "$ENV" | tail -1 | cut -d= -f2- | tr -d '\r' || true; }
# path Windows (D:\...) tidak berlaku di Linux
for k in DB_PATH RECEIPT_DIR; do
  if get_env "$k" | grep -qE '^[A-Za-z]:[\\/]'; then
    set_env "$k" "$( [[ $k == DB_PATH ]] && echo data/finance.db || echo data/receipts )"
    warn "$k berisi path Windows; diganti ke folder data/ di server"
  fi
done
set_env TIMEZONE "$(get_env TIMEZONE | grep . || echo Asia/Jakarta)"

token="$(get_env TELEGRAM_BOT_TOKEN)"
if [[ -z "$token" || "$token" == 123456789:* ]]; then
  [[ -t 0 && $QUICK -eq 0 ]] || die "Token bot belum diisi di $ENV dan skrip tidak berjalan interaktif."
  echo
  read -rp "Masukkan TELEGRAM_BOT_TOKEN (dari @BotFather): " token
  token="$(echo "$token" | tr -d '[:space:]')"
  [[ "$token" =~ ^[0-9]+:[A-Za-z0-9_-]+$ ]] || die "Format token tidak valid."
  set_env TELEGRAM_BOT_TOKEN "$token"
fi
if [[ -z "$(get_env ALLOWED_USER_IDS)" && $QUICK -eq 0 ]]; then
  if [[ -t 0 ]]; then
    read -rp "ID Telegram yang boleh memakai bot (cek di @userinfobot; pisahkan koma): " ids
    ids="$(echo "$ids" | tr -d '[:space:]')"
    [[ -z "$ids" || "$ids" =~ ^[0-9,]+$ ]] || die "ID harus berupa angka."
    set_env ALLOWED_USER_IDS "$ids"
    [[ -n "$ids" ]] || warn "ALLOWED_USER_IDS kosong: SIAPA PUN bisa memakai bot Anda. Isi nanti di $ENV"
  fi
fi
info "Menguji koneksi ke Telegram & token bot…"
tg_base="$(get_env TELEGRAM_BASE_URL)"; tg_base="${tg_base:-https://api.telegram.org}"
resp="$(curl -s --max-time 15 "${tg_base}/bot${token}/getMe" || true)"
if echo "$resp" | grep -Eq '"ok": ?true'; then
  ok "Token valid: @$(echo "$resp" | sed -n 's/.*"username": *"\([^"]*\)".*/\1/p')"
elif [[ -z "$resp" || $QUICK -eq 1 ]]; then
  warn "Server tidak bisa menghubungi api.telegram.org. Periksa koneksi internet VPS. Bot akan mencoba ulang otomatis."
else
  die "Token ditolak Telegram. Periksa TELEGRAM_BOT_TOKEN di $ENV lalu jalankan skrip ini lagi."
fi

# ----------------------------------------------------------------------------- 5b. auto-update
DROP_DIR="/opt/finance-bot-updates"
mkdir -p "$DROP_DIR"
cat > "$DROP_DIR/BACA-SAYA.txt" <<'TXT'
Unggah file finance-bot.zip versi baru ke folder ini.
Dalam 15 menit (atau segera dengan perintah /update di Telegram) bot otomatis:
backup database -> memasang versi baru -> menguji -> kembali ke versi lama bila gagal.
Zip yang sudah diproses dipindah ke subfolder "terpasang".
TXT
if (( QUICK == 0 )) && [[ -t 0 ]] && ! grep -qE '^UPDATE_REPO=' "$ENV"; then
  echo
  info "Auto-update dari repository Git (opsional)."
  echo "   Contoh: https://github.com/NAMA/finance-bot.git (publik) atau git@github.com:NAMA/finance-bot.git (privat)"
  read -rp "URL repository (kosongkan bila belum punya; update via zip tetap aktif): " repo_url
  repo_url="$(echo "$repo_url" | tr -d '[:space:]')"
  set_env UPDATE_REPO "$repo_url"
  set_env UPDATE_BRANCH main
  if [[ "$repo_url" == git@* ]]; then
    key=/root/.ssh/financebot_deploy
    mkdir -p /root/.ssh && chmod 700 /root/.ssh
    [[ -f "$key" ]] || ssh-keygen -q -t ed25519 -N "" -C "financebot-vps" -f "$key"
    echo
    echo "${c_warn}Repository privat: tambahkan DEPLOY KEY berikut di GitHub${c_off}"
    echo "  Repo -> Settings -> Deploy keys -> Add deploy key (JANGAN centang 'Allow write access')"
    echo
    cat "$key.pub"
    echo
    read -rp "Tekan Enter setelah deploy key ditambahkan... " _
    if GIT_SSH_COMMAND="ssh -i $key -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new" \
         git ls-remote "$repo_url" >/dev/null 2>&1; then
      ok "Akses repository berhasil"
    else
      warn "Repository belum bisa diakses. Periksa deploy key; auto-update akan mencoba lagi tiap 15 menit."
    fi
  fi
fi
grep -qE '^AUTO_UPDATE=' "$ENV" || set_env AUTO_UPDATE 1

# ----------------------------------------------------------------------------- 6. Python venv
info "Memasang library Python (pertama kali bisa 2–5 menit)…"
[[ -x "$APP_DIR/.venv/bin/python" ]] || python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install -q --upgrade pip >/dev/null
"$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt" || die "Gagal memasang library Python"
# OCR (PaddleOCR PP-OCRv6) di lingkungan Python TERPISAH — satu-satunya mesin OCR bot
OCR_STAMP="$APP_DIR/data/paddleocr/.terpasang"
ocr_sum="$(cat "$APP_DIR/requirements-ocr.txt" "$APP_DIR/bot/ocrsvc.py" 2>/dev/null | sha1sum | cut -c1-12)"
# pustaka sistem OpenCV (juga di mode --quick: VPS lama yang belum pernah menjalankan ocr-paddle)
if ! ldconfig -p | grep -q 'libGL.so.1' || ! ldconfig -p | grep -q 'libgthread-2.0.so.0'; then
  apt-get install -y -qq libgl1 libglib2.0-0 >/dev/null 2>&1 \
    || apt-get install -y -qq libgl1 libglib2.0-0t64 >/dev/null 2>&1 \
    || warn "Pustaka sistem libgl1/libglib2.0 gagal dipasang; PaddleOCR mungkin tidak bisa dimuat"
fi
ocr_ok=1
if [[ ! -x "$APP_DIR/.venv-ocr/bin/python" ]]; then
  info "Memasang PaddleOCR (sekali saja, ±550 MB, 3–6 menit)…"
  python3 -m venv "$APP_DIR/.venv-ocr" && "$APP_DIR/.venv-ocr/bin/pip" install -q --upgrade pip >/dev/null 2>&1 || true
fi
if [[ "$(cat "$OCR_STAMP" 2>/dev/null)" != "$ocr_sum" ]]; then
  # tanda "terpasang" hanya ditulis bila pip berhasil DAN pustaka bisa diimpor -> pembaruan berikutnya mencoba lagi
  if ! "$APP_DIR/.venv-ocr/bin/pip" install -q -r "$APP_DIR/requirements-ocr.txt" \
     || ! "$APP_DIR/.venv-ocr/bin/python" -c "import cv2, onnxruntime, paddleocr" >/dev/null 2>&1; then
    ocr_ok=0
    warn "Library PaddleOCR gagal dipasang/diperbarui; dicoba lagi pada pembaruan berikutnya (atau: sudo financebot ocr-paddle)"
  fi
fi
if [[ "$(get_env VOICE_ENABLED)" == "1" && -f "$APP_DIR/requirements-voice.txt" ]]; then
  "$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements-voice.txt" \
    || warn "Library pesan suara gagal diperbarui; bot tetap berjalan (coba: sudo financebot suara)"
fi
"$APP_DIR/.venv/bin/python" -m py_compile "$APP_DIR"/bot/*.py || die "Kode aplikasi berisi kesalahan sintaks"
find "$APP_DIR/bot" -name '__pycache__' -type d -prune -exec rm -rf {} +
ok "Library Python terpasang"

# izin: kode milik root (hanya-baca untuk bot), data & backup milik user bot, .env rahasia
chown -R root:root "$APP_DIR"
chown -R "$APP_USER:$APP_USER" "$APP_DIR/data" "$APP_DIR/backups"
chown root:"$APP_USER" "$ENV"
chmod 640 "$ENV"
chmod 750 "$APP_DIR/data" "$APP_DIR/backups"
chmod +x "$APP_DIR/scripts/"*.sh

# ----------------------------------------------------------------------------- 7. systemd
info "Membuat layanan systemd…"
cat > /etc/systemd/system/financebot.service <<EOF
[Unit]
Description=Finance Bot (Telegram) + dashboard web
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$APP_USER
Group=$APP_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv/bin/python -m bot.main
Restart=always
RestartSec=10
# 3 = token salah, 4 = sudah berjalan: tidak perlu dicoba ulang terus-menerus
RestartPreventExitStatus=3 4
Environment=PYTHONUNBUFFERED=1
Environment=MPLCONFIGDIR=$APP_DIR/data/.cache/matplotlib
Environment=XDG_CACHE_HOME=$APP_DIR/data/.cache
# pengamanan
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$APP_DIR/data $APP_DIR/backups

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/financebot-backup.service <<EOF
[Unit]
Description=Backup database Finance Bot

[Service]
Type=oneshot
User=$APP_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/scripts/backup.sh
EOF

cat > /etc/systemd/system/financebot-backup.timer <<EOF
[Unit]
Description=Backup harian database Finance Bot

[Timer]
OnCalendar=*-*-* 02:30:00
Persistent=true

[Install]
WantedBy=timers.target
EOF

cat > /etc/systemd/system/financebot-update.service <<UNIT
[Unit]
Description=Auto-update Finance Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=$APP_DIR/scripts/autoupdate.sh
TimeoutStartSec=20min
UNIT

cat > /etc/systemd/system/financebot-update.timer <<UNIT
[Unit]
Description=Cek pembaruan Finance Bot tiap 15 menit

[Timer]
OnBootSec=5min
OnUnitActiveSec=15min
RandomizedDelaySec=60

[Install]
WantedBy=timers.target
UNIT

# perintah /update di Telegram menulis data/update.request -> langsung memicu updater
cat > /etc/systemd/system/financebot-update.path <<UNIT
[Unit]
Description=Pemicu update Finance Bot dari perintah /update

[Path]
PathExists=$APP_DIR/data/update.request
Unit=financebot-update.service

[Install]
WantedBy=multi-user.target
UNIT

# bot tambahan (instance): kode sama, data & .env di /opt/finance-bot-inst/NAMA  (financebot tambah NAMA)
INST_ROOT="/opt/finance-bot-inst"
cat > /etc/systemd/system/financebot@.service <<UNIT
[Unit]
Description=Finance Bot tambahan: %i
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$APP_USER
Group=$APP_USER
WorkingDirectory=$INST_ROOT/%i
ExecStart=$APP_DIR/.venv/bin/python -m bot.main
Restart=always
RestartSec=10
RestartPreventExitStatus=3 4
Environment=PYTHONUNBUFFERED=1
Environment=PYTHONPATH=$APP_DIR
Environment=FINANCEBOT_ENV=$INST_ROOT/%i/.env
Environment=MPLCONFIGDIR=$INST_ROOT/%i/data/.cache/matplotlib
Environment=XDG_CACHE_HOME=$INST_ROOT/%i/data/.cache
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$INST_ROOT/%i/data $INST_ROOT/%i/backups

[Install]
WantedBy=multi-user.target
UNIT
cat > /etc/systemd/system/financebot-backup@.service <<UNIT
[Unit]
Description=Backup database Finance Bot tambahan: %i

[Service]
Type=oneshot
User=$APP_USER
ExecStart=$APP_DIR/scripts/backup.sh $INST_ROOT/%i
UNIT
cat > /etc/systemd/system/financebot-backup@.timer <<UNIT
[Unit]
Description=Backup harian Finance Bot tambahan: %i

[Timer]
OnCalendar=*-*-* 02:40:00
RandomizedDelaySec=600
Persistent=true

[Install]
WantedBy=timers.target
UNIT

# pengenal suara bersama (Whisper) untuk semua bot — aktif bila VOICE_ENABLED=1 (sudo financebot suara)
cat > /etc/systemd/system/financebot-stt.service <<UNIT
[Unit]
Description=Finance Bot: pengenal pesan suara (Whisper lokal, dipakai semua bot)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$APP_USER
Group=$APP_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv/bin/python -m bot.stt
Restart=on-failure
RestartSec=15
Environment=PYTHONUNBUFFERED=1
Environment=HF_HOME=$APP_DIR/data/whisper/hf
Environment=XDG_CACHE_HOME=$APP_DIR/data/.cache
MemoryMax=2G
Nice=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$APP_DIR/data

[Install]
WantedBy=multi-user.target
UNIT

# OCR PaddleOCR bersama untuk semua bot (lingkungan Python terpisah) — satu-satunya mesin OCR
cat > /etc/systemd/system/financebot-ocr.service <<UNIT
[Unit]
Description=Finance Bot: OCR PaddleOCR PP-OCRv6 (dipakai semua bot)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$APP_USER
Group=$APP_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv-ocr/bin/python -m bot.ocrsvc
Restart=always
RestartSec=10
Environment=PYTHONUNBUFFERED=1
Environment=PADDLE_PDX_CACHE_HOME=$APP_DIR/data/paddleocr
Environment=HF_HOME=$APP_DIR/data/paddleocr/hf
Environment=HOME=$APP_DIR/data/paddleocr
Environment=PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
Environment=PADDLE_PDX_EAGER_INIT=False
Environment=MPLCONFIGDIR=$APP_DIR/data/paddleocr/mpl
Environment=OMP_NUM_THREADS=2
MemoryMax=1500M
Nice=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$APP_DIR/data

[Install]
WantedBy=multi-user.target
UNIT

ln -sf "$APP_DIR/scripts/financebot.sh" /usr/local/bin/financebot
systemctl daemon-reload
systemctl enable -q financebot.service financebot-backup.timer financebot-update.timer financebot-update.path
log_size=$(stat -c %s "$APP_DIR/data/bot.log" 2>/dev/null || echo 0)
systemctl restart financebot.service
systemctl start financebot-backup.timer financebot-update.timer financebot-update.path
if [[ "$(get_env VOICE_ENABLED)" == "1" ]]; then
  systemctl enable -q financebot-stt.service && systemctl restart financebot-stt.service || true
fi
if [[ -x "$APP_DIR/.venv-ocr/bin/python" ]]; then
  mkdir -p "$APP_DIR/data/paddleocr" && chown -R "$APP_USER:$APP_USER" "$APP_DIR/data/paddleocr"
  systemctl enable -q financebot-ocr.service || true
  # restart hanya bila kode/pustaka OCR berubah (memuat model butuh waktu & tidak ada mesin cadangan)
  if [[ "$(cat "$OCR_STAMP" 2>/dev/null)" != "$ocr_sum" ]] || ! systemctl is-active -q financebot-ocr.service; then
    if systemctl restart financebot-ocr.service && [[ "$ocr_ok" == 1 ]]; then echo "$ocr_sum" > "$OCR_STAMP"; fi
  fi
fi
# bot tambahan ikut dijalankan ulang dengan kode baru
for inst in "$INST_ROOT"/*/; do
  iname="$(basename "$inst")"
  if [[ -f "$inst/.env" ]] && systemctl is-enabled -q "financebot@$iname" 2>/dev/null; then
    systemctl restart "financebot@$iname" || true
  fi
done

# ----------------------------------------------------------------------------- 8. cek hasil
info "Menunggu bot menyala…"
new_log() { tail -c +$((log_size + 1)) "$APP_DIR/data/bot.log" 2>/dev/null; }
started=0
for _ in $(seq 1 45); do
  sleep 2
  if systemctl is-active -q financebot && new_log | grep -q "Bot siap"; then started=1; break; fi
  systemctl is-failed -q financebot && break   # gagal permanen (mis. token salah): tak perlu menunggu
done
echo
if (( started )); then
  ok "BOT BERJALAN 🎉  ($(new_log | grep -o 'Versi .*' | tail -1))"
else
  warn "Bot belum terkonfirmasi menyala. Cek log dengan:  financebot log"
  new_log | tail -n 15 || journalctl -u financebot -n 15 --no-pager
  (( QUICK == 0 )) || exit 1   # untuk auto-update: memicu rollback
fi
(( QUICK == 0 )) || exit 0

ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
port="$(get_env WEB_PORT)"; port="${port:-8080}"
cat <<EOF

${c_ok}Selesai.${c_off} Ringkasan:
  • Aplikasi      : $APP_DIR
  • Konfigurasi   : $ENV
  • Data & log    : $APP_DIR/data   (log: $APP_DIR/data/bot.log)
  • Backup harian : $APP_DIR/backups (jam 02:30, disimpan 14 hari)

Perintah penting:
  financebot status     → cek bot berjalan atau tidak
  financebot log        → lihat log (Ctrl+C untuk keluar)
  financebot restart    → jalankan ulang (setelah mengubah .env)
  financebot backup     → backup database sekarang
  financebot update DIR → pasang versi baru dari folder DIR
  sudo financebot cek-update → cek pembaruan sekarang

Auto-update AKTIF: tiap 15 menit, atau kirim /update di Telegram.
  • Tanpa GitHub : unggah finance-bot.zip baru ke /opt/finance-bot-updates/
  • Dengan GitHub: push perubahan ke repo $(get_env UPDATE_REPO | grep . || echo '(belum diatur: sudo financebot env -> UPDATE_REPO)')
  Gagal pasang -> otomatis kembali ke versi sebelumnya. Hasilnya dikirim ke Telegram.

Dashboard web (dari komputer Anda, jalankan di PowerShell/Terminal):
  ssh -L ${port}:localhost:${port} root@${ip:-IP-VPS}      (tambah -p PORT bila SSH bukan port 22)
  lalu buka http://localhost:${port} di browser.

PENTING: matikan bot di komputer Windows (hentikan_bot.bat + hapus_autostart.bat),
karena satu token bot tidak boleh berjalan di dua tempat sekaligus.
EOF
