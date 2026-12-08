#!/usr/bin/env bash
# =============================================================================
#  Pindah VPS — hanya PENGATURAN yang dibawa (token bot, ID Telegram, passcode,
#  pemilik dana, domain, repo update). Transaksi TIDAK ikut: VPS baru mulai kosong.
#
#  VPS LAMA :  sudo financebot pindah-ekspor [IP-VPS-BARU] [PORT-SSH]
#              -> membuat /root/financebot-pengaturan.tar.gz, mengirimnya ke VPS baru
#                 (bila IP diberikan), lalu mematikan semua bot di VPS lama.
#  VPS BARU :  apt-get update && apt-get install -y git
#              git clone https://github.com/cpnj2107/finance-bot /root/finance-bot
#              bash /root/finance-bot/scripts/pindah.sh impor
#  Batal    :  sudo financebot pindah-batal   (di VPS lama: nyalakan lagi semua bot)
# =============================================================================
set -uo pipefail
APP_DIR="${FB_APP_DIR:-/opt/finance-bot}"
INST_ROOT="${FB_INST_ROOT:-/opt/finance-bot-inst}"
APP_USER="financebot"
PKG_DEFAULT="/root/financebot-pengaturan.tar.gz"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

c_ok=$'\e[1;32m'; c_warn=$'\e[1;33m'; c_err=$'\e[1;31m'; c_info=$'\e[1;36m'; c_off=$'\e[0m'
info() { echo "${c_info}==>${c_off} $*"; }
ok()   { echo "${c_ok}[OK]${c_off} $*"; }
warn() { echo "${c_warn}[!]${c_off} $*"; }
die()  { echo "${c_err}[GAGAL]${c_off} $*" >&2; exit 1; }
get_env() { grep -E "^$2=" "$1" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '\r' || true; }
set_env() { if grep -qE "^$2=" "$1"; then sed -i "s|^$2=.*|$2=$3|" "$1"; else echo "$2=$3" >> "$1"; fi; }
instances() { for d in "$INST_ROOT"/*/; do [[ -f "$d/.env" ]] && basename "$d"; done; return 0; }
[[ -n "${FB_TEST:-}" || $EUID -eq 0 ]] || die "Jalankan sebagai root (pakai sudo)."

# ----------------------------------------------------------------------------- ekspor (VPS lama)
ekspor() {
  local ip="${1:-}" port="${2:-22}" out="${FB_PKG:-$PKG_DEFAULT}" tmp n
  [[ -f "$APP_DIR/.env" ]] || die "Bot belum terpasang di VPS ini ($APP_DIR/.env tidak ada)."
  tmp="$(mktemp -d)"; chmod 700 "$tmp"
  mkdir -p "$tmp/financebot-pengaturan/inst"
  cp "$APP_DIR/.env" "$tmp/financebot-pengaturan/utama.env"
  n=0
  for name in $(instances); do
    cp "$INST_ROOT/$name/.env" "$tmp/financebot-pengaturan/inst/$name.env"; n=$((n + 1))
  done
  date '+%Y-%m-%d %H:%M' > "$tmp/financebot-pengaturan/DIBUAT"
  (umask 077; tar -czf "$out" -C "$tmp" financebot-pengaturan) || { rm -rf "$tmp"; die "Gagal membuat paket."; }
  rm -rf "$tmp"; chmod 600 "$out"
  ok "Paket pengaturan dibuat: $out  (bot utama + $n bot tambahan: $(instances | tr '\n' ' '))"
  warn "File ini berisi TOKEN bot. Jangan dibagikan; hapus setelah pindahan selesai."

  if [[ -n "$ip" ]]; then
    info "Mengirim ke VPS baru $ip (port $port). Masukkan password root VPS BARU bila diminta…"
    if scp -P "$port" -o StrictHostKeyChecking=accept-new "$out" "root@$ip:$PKG_DEFAULT"; then
      ok "Terkirim ke VPS baru: $PKG_DEFAULT"
    else
      warn "Gagal mengirim. Kirim manual nanti:  scp -P $port $out root@$ip:$PKG_DEFAULT"
    fi
  else
    echo "Kirim ke VPS baru:  scp -P PORT-SSH $out root@IP-VPS-BARU:$PKG_DEFAULT"
  fi

  [[ -n "${FB_TEST:-}" ]] && return 0
  echo
  echo "Satu token bot tidak boleh berjalan di dua VPS sekaligus, jadi bot di VPS lama harus dimatikan"
  echo "sebelum bot di VPS baru dinyalakan. Data lama TIDAK dihapus (tetap ada di VPS ini)."
  read -rp "Matikan semua bot di VPS lama sekarang? (y/n) [y]: " yn
  if [[ "${yn:-y}" =~ ^[yY] ]]; then
    systemctl disable --now -q financebot-update.timer financebot-update.path financebot-backup.timer 2>/dev/null || true
    systemctl disable --now -q financebot.service 2>/dev/null || true
    for name in $(instances); do
      systemctl disable --now -q "financebot@$name" "financebot-backup@$name.timer" 2>/dev/null || true
    done
    touch "$APP_DIR/.dipindah"
    ok "Semua bot di VPS lama dimatikan (auto-update & backup juga). Batalkan: sudo financebot pindah-batal"
  else
    warn "Bot lama masih menyala. Matikan sebelum impor:  sudo financebot stop semua"
  fi
}

# ----------------------------------------------------------------------------- batal (VPS lama)
batal() {
  systemctl enable -q financebot.service financebot-backup.timer financebot-update.timer financebot-update.path
  systemctl start financebot.service financebot-backup.timer financebot-update.timer financebot-update.path
  for name in $(instances); do
    systemctl enable -q "financebot@$name" "financebot-backup@$name.timer"
    systemctl start "financebot@$name" "financebot-backup@$name.timer"
  done
  rm -f "$APP_DIR/.dipindah"
  ok "Semua bot di VPS ini dinyalakan lagi. (Pastikan bot di VPS baru dimatikan: sudo financebot stop semua)"
}

# ----------------------------------------------------------------------------- impor (VPS baru)
pasang_inst() {  # pasang_inst NAMA FILE_ENV
  local name="$1" src="$2" dir="$INST_ROOT/$1"
  [[ "$name" =~ ^[a-z][a-z0-9-]{1,19}$ ]] || { warn "Nama bot '$name' tidak valid, dilewati."; return 0; }
  if [[ -f "$dir/.env" ]]; then
    cp "$dir/.env" "$dir/.env.sebelum-impor.$(date +%Y%m%d%H%M%S)"
  fi
  mkdir -p "$dir/data/receipts" "$dir/backups"
  install -m 640 "$src" "$dir/.env"
  set_env "$dir/.env" DB_PATH "$dir/data/finance.db"
  set_env "$dir/.env" RECEIPT_DIR "$dir/data/receipts"
  set_env "$dir/.env" WEB_HOST 127.0.0.1
  [[ -n "${FB_TEST:-}" ]] && return 0
  chown -R "$APP_USER:$APP_USER" "$dir/data" "$dir/backups"
  chown root:"$APP_USER" "$dir/.env"; chmod 750 "$dir/data" "$dir/backups"; chmod 755 "$dir"
  systemctl enable -q "financebot@$name" "financebot-backup@$name.timer"
  systemctl start "financebot-backup@$name.timer"
  systemctl restart "financebot@$name"
}

impor() {
  local pkg="${1:-$PKG_DEFAULT}" tmp p name
  [[ -f "$pkg" ]] || die "Paket $pkg tidak ditemukan. Jalankan dulu di VPS lama: sudo financebot pindah-ekspor IP-VPS-INI PORT-SSH"
  [[ -f "$SRC_DIR/bot/main.py" && -f "$SRC_DIR/setup_vps.sh" ]] || die "Jalankan dari folder hasil git clone finance-bot."
  tmp="$(mktemp -d)"; chmod 700 "$tmp"
  tar -xzf "$pkg" -C "$tmp" || die "Paket rusak / bukan paket pengaturan finance-bot."
  p="$tmp/financebot-pengaturan"
  [[ -f "$p/utama.env" ]] || die "Paket tidak berisi pengaturan bot utama."
  grep -qE '^TELEGRAM_BOT_TOKEN=[0-9]+:' "$p/utama.env" || die "Token bot utama tidak ada di paket."
  info "Paket dari $(cat "$p/DIBUAT" 2>/dev/null || echo '?'): bot utama + $(ls "$p/inst" 2>/dev/null | wc -l) bot tambahan"

  # 1. bot utama: .env dulu, lalu setup biasa (tidak bertanya apa pun karena .env sudah lengkap)
  mkdir -p "$APP_DIR"
  if [[ -f "$APP_DIR/.env" ]]; then cp "$APP_DIR/.env" "$APP_DIR/.env.sebelum-impor.$(date +%Y%m%d%H%M%S)"; fi
  install -m 640 "$p/utama.env" "$APP_DIR/.env"
  for k in DB_PATH RECEIPT_DIR; do  # path lama yang absolut di luar APP_DIR -> default
    v="$(get_env "$APP_DIR/.env" "$k")"
    [[ "$v" == /* && "$v" != "$APP_DIR"/* ]] && sed -i "/^$k=/d" "$APP_DIR/.env"
  done
  if [[ -n "${FB_TEST:-}" ]]; then
    for f in "$p"/inst/*.env; do [[ -f "$f" ]] && pasang_inst "$(basename "$f" .env)" "$f"; done
    rm -rf "$tmp"; ok "(uji) impor selesai"; return 0
  fi
  info "Memasang bot utama (Python, OCR, layanan)… 3–6 menit"
  bash "$SRC_DIR/setup_vps.sh" </dev/null || { rm -rf "$tmp"; die "Pemasangan bot utama gagal. Lihat pesan di atas."; }

  # 2. bot tambahan
  for f in "$p"/inst/*.env; do
    [[ -f "$f" ]] || continue
    name="$(basename "$f" .env)"
    info "Memasang bot tambahan '$name'…"
    pasang_inst "$name" "$f"
  done
  rm -rf "$tmp"

  # 3. domain + HTTPS (Caddy), dari WEB_DOMAIN di semua .env
  if [[ -n "$(get_env "$APP_DIR/.env" WEB_DOMAIN)" ]]; then
    info "Memasang aplikasi web + HTTPS untuk semua domain…"
    bash "$APP_DIR/scripts/setup_web.sh" \
      || warn "HTTPS belum aktif (biasanya karena DNS belum mengarah ke VPS ini). Caddy terus mencoba sendiri."
  fi

  echo
  bash "$APP_DIR/scripts/financebot.sh" daftar
  cat <<EOF

${c_ok}Pindahan selesai.${c_off} Buku keuangan di VPS ini mulai KOSONG; pengaturan sama seperti sebelumnya.
  • Kirim /start ke setiap bot di Telegram.
  • Gmail: kirim /gmail lagi ke bot, lalu ganti isi skrip di Google Apps Script dengan skrip baru
    (kunci lama tidak berlaku di VPS baru).
  • Hapus paket berisi token setelah semua berjalan:  rm $pkg
EOF
}

case "${1:-}" in
  ekspor|export) shift; ekspor "$@" ;;
  impor|import)  shift; impor "$@" ;;
  batal)         batal ;;
  *) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//' ;;
esac
