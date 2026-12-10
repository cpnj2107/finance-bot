#!/usr/bin/env bash
# =============================================================================
#  Auto-update Finance Bot (dijalankan systemd sebagai root, tiap 15 menit dan saat /update)
#
#  Sumber pembaruan (dicek berurutan):
#   1. File zip yang diunggah ke /opt/finance-bot-updates/   (tanpa GitHub)
#   2. Repository Git di UPDATE_REPO (.env) cabang UPDATE_BRANCH (default main)
#
#  Alur aman: backup database -> simpan salinan versi lama -> pasang versi baru
#  (setup_vps.sh --quick) -> pastikan bot menyala -> bila gagal, kembali ke versi lama.
#  Hasilnya dikirim ke Telegram.
# =============================================================================
set -uo pipefail

APP_DIR="/opt/finance-bot"
APP_USER="financebot"
GIT_DIR="/opt/finance-bot-src"
DROP_DIR="/opt/finance-bot-updates"
PREV_DIR="/opt/finance-bot-prev"
DEPLOY_KEY="/root/.ssh/financebot_deploy"
LOG="$APP_DIR/data/update.log"
REQ="$APP_DIR/data/update.request"

exec 9>/run/financebot-update.lock
flock -n 9 || exit 0   # cegah dua update berjalan bersamaan

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" | tee -a "$LOG"; }
env_get() { grep -E "^$1=" "$APP_DIR/.env" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '\r' || true; }

manual=0
notify_chat=""
if [[ -f "$REQ" ]]; then
  manual=1
  notify_chat="$(tr -dc '0-9-' < "$REQ" || true)"
  rm -f "$REQ"
fi

notify() {
  local token chat
  token="$(env_get TELEGRAM_BOT_TOKEN)"
  chat="${notify_chat:-$(env_get ALLOWED_USER_IDS | cut -d, -f1)}"
  [[ -n "$chat" ]] || chat="$(sqlite3 "$APP_DIR/data/finance.db" 'SELECT chat_id FROM users LIMIT 1' 2>/dev/null || true)"
  [[ -n "$token" && -n "$chat" ]] || return 0
  local base; base="$(env_get TELEGRAM_BASE_URL)"; base="${base:-https://api.telegram.org}"
  curl -s --max-time 15 -o /dev/null "${base}/bot${token}/sendMessage" \
    --data-urlencode "chat_id=${chat}" --data-urlencode "text=$1" || true
}

if [[ "$(env_get AUTO_UPDATE)" == "0" && $manual -eq 0 ]]; then
  exit 0
fi

# ----------------------------------------------------------------------------- cari versi baru
NEW_DIR=""
VERSION_INFO=""
CLEANUP=""

# 1) zip yang diunggah manual
zip_file="$(ls -1t "$DROP_DIR"/*.zip 2>/dev/null | head -1 || true)"
if [[ -n "$zip_file" ]]; then
  tmp="$(mktemp -d)"
  CLEANUP="$tmp"
  if unzip -q "$zip_file" -d "$tmp" 2>/dev/null; then
    main_py="$(find "$tmp" -maxdepth 3 -path '*/bot/main.py' | head -1)"
    if [[ -n "$main_py" ]]; then
      NEW_DIR="$(dirname "$(dirname "$main_py")")"
      VERSION_INFO="zip $(basename "$zip_file") ($(cat "$NEW_DIR/VERSION" 2>/dev/null || echo '?'))"
    else
      log "Zip $(basename "$zip_file") tidak berisi aplikasi (bot/main.py tidak ada) — diabaikan"
    fi
  else
    log "Zip $(basename "$zip_file") rusak — diabaikan"
  fi
  mkdir -p "$DROP_DIR/terpasang"
  mv -f "$zip_file" "$DROP_DIR/terpasang/$(date +%Y%m%d-%H%M)-$(basename "$zip_file")"
fi

# 2) repository Git
repo="$(env_get UPDATE_REPO)"
branch="$(env_get UPDATE_BRANCH)"; branch="${branch:-main}"
if [[ -z "$NEW_DIR" && -n "$repo" ]]; then
  export GIT_SSH_COMMAND="ssh -i $DEPLOY_KEY -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
  [[ -f "$DEPLOY_KEY" ]] || unset GIT_SSH_COMMAND
  if [[ ! -d "$GIT_DIR/.git" ]]; then
    rm -rf "$GIT_DIR"
    if ! git clone -q --branch "$branch" "$repo" "$GIT_DIR" 2>>"$LOG"; then
      log "Gagal clone $repo (cek URL / deploy key)"
      [[ $manual -eq 1 ]] && notify "⚠️ Auto-update: gagal mengakses repository $repo. Cek URL atau deploy key."
      exit 1
    fi
  fi
  git -C "$GIT_DIR" remote set-url origin "$repo"
  if ! git -C "$GIT_DIR" fetch -q origin "$branch" 2>>"$LOG"; then
    log "Gagal fetch dari $repo"
    [[ $manual -eq 1 ]] && notify "⚠️ Auto-update: tidak bisa menghubungi repository. Coba lagi nanti."
    exit 1
  fi
  deployed="$(awk 'NR==1{print $1}' "$APP_DIR/.build" 2>/dev/null)"
  failed="$(awk 'NR==1{print $1}' "$APP_DIR/.build.failed" 2>/dev/null)"
  remote="$(git -C "$GIT_DIR" rev-parse --short "origin/$branch")"
  if [[ "$deployed" != "$remote" && ( "$failed" != "$remote" || $manual -eq 1 ) ]]; then
    git -C "$GIT_DIR" reset -q --hard "origin/$branch"
    git -C "$GIT_DIR" clean -qfdx
    NEW_DIR="$GIT_DIR"
    VERSION_INFO="$(git -C "$GIT_DIR" log -1 --format='%h %s')"
  fi
fi

if [[ -z "$NEW_DIR" ]]; then
  [[ $manual -eq 1 ]] && notify "✅ Aplikasi sudah versi terbaru: $(head -1 "$APP_DIR/VERSION" 2>/dev/null) $(head -1 "$APP_DIR/.build" 2>/dev/null | cut -c1-50)"
  [[ -n "$CLEANUP" ]] && rm -rf "$CLEANUP"
  exit 0
fi

# ----------------------------------------------------------------------------- pasang
log "Pembaruan ditemukan: $VERSION_INFO"
notify "🔄 Memasang pembaruan: $VERSION_INFO"
sudo -u "$APP_USER" "$APP_DIR/scripts/backup.sh" >>"$LOG" 2>&1 || log "Peringatan: backup gagal"
for inst in /opt/finance-bot-inst/*/; do   # bot tambahan ikut dibackup
  [[ -f "$inst/.env" ]] || continue
  sudo -u "$APP_USER" "$APP_DIR/scripts/backup.sh" "$inst" >>"$LOG" 2>&1 || log "Peringatan: backup $inst gagal"
done

# salinan versi lama untuk rollback
rsync -a --delete --exclude 'data/' --exclude 'backups/' --exclude '.env' --exclude '.venv*/' \
  "$APP_DIR/" "$PREV_DIR/"

# tulis info build lebih dulu (agar bot langsung menampilkannya); dipulihkan bila gagal
old_build="$(cat "$APP_DIR/.build" 2>/dev/null || true)"
if [[ "$NEW_DIR" == "$GIT_DIR" ]]; then
  git -C "$GIT_DIR" log -1 --format='%h %s (%cd)' --date=format:'%d/%m %H:%M' > "$APP_DIR/.build"
else
  echo "$VERSION_INFO" > "$APP_DIR/.build"
fi
if bash "$NEW_DIR/setup_vps.sh" --quick >>"$LOG" 2>&1; then
  rm -f "$APP_DIR/.build.failed"
  log "BERHASIL: $VERSION_INFO"
  notify "✅ Bot berhasil diperbarui ke: $VERSION_INFO"
else
  log "GAGAL memasang $VERSION_INFO — kembali ke versi sebelumnya"
  if [[ -n "$old_build" ]]; then echo "$old_build" > "$APP_DIR/.build"; else rm -f "$APP_DIR/.build"; fi
  tail_log="$(tail -n 8 "$APP_DIR/data/bot.log" 2>/dev/null | cut -c1-160)"
  if bash "$PREV_DIR/setup_vps.sh" --quick >>"$LOG" 2>&1; then
    log "Rollback berhasil"
    notify "⚠️ Update ($VERSION_INFO) gagal, bot dikembalikan ke versi sebelumnya dan tetap berjalan.
Log terakhir:
$tail_log"
  else
    log "ROLLBACK GAGAL — perlu dicek manual"
    notify "🚨 Update gagal DAN rollback gagal. Login ke VPS lalu jalankan: financebot log"
  fi
  # jangan coba versi Git yang sama terus-menerus (kecuali diminta manual lewat /update)
  [[ "$NEW_DIR" == "$GIT_DIR" ]] && git -C "$GIT_DIR" log -1 --format='%h %s' > "$APP_DIR/.build.failed"
fi
[[ -n "$CLEANUP" ]] && rm -rf "$CLEANUP"
exit 0
