#!/usr/bin/env bash
# Alat kelola Finance Bot di VPS.  Contoh: financebot status
set -uo pipefail
APP_DIR="/opt/finance-bot"
APP_USER="financebot"
SVC="financebot"

need_root() { [[ $EUID -eq 0 ]] || { echo "Perintah ini butuh sudo: sudo financebot $*"; exit 1; }; }

case "${1:-}" in
  status)
    systemctl --no-pager status "$SVC" | head -n 5
    echo
    echo "Versi          : $(cat "$APP_DIR/VERSION" 2>/dev/null) $(head -1 "$APP_DIR/.build" 2>/dev/null)"
    echo "Update terakhir : $(tail -1 "$APP_DIR/data/update.log" 2>/dev/null || echo belum ada)"
    echo "Backup terakhir : $(ls -1t "$APP_DIR"/backups/*.gz 2>/dev/null | head -1 || echo belum ada)"
    echo "Backup berikut  : $(systemctl list-timers financebot-backup.timer --no-pager 2>/dev/null | awk 'NR==2{print $1, $2, $3}')"
    echo "Pemakaian RAM   : $(ps -o rss= -C python 2>/dev/null | awk '{s+=$1} END {printf "%.0f MB", s/1024}')"
    echo "Disk data       : $(du -sh "$APP_DIR/data" 2>/dev/null | cut -f1)"
    ;;
  log|logs)
    echo "(Ctrl+C untuk keluar)"
    tail -n 40 -F "$APP_DIR/data/bot.log"
    ;;
  restart|start|stop)
    need_root "$1"
    systemctl "$1" "$SVC" && echo "Bot: $1 OK"
    ;;
  backup)
    need_root backup
    sudo -u "$APP_USER" "$APP_DIR/scripts/backup.sh"
    ;;
  update)
    need_root update
    src="${2:-}"
    [[ -n "$src" && -f "$src/bot/main.py" ]] || { echo "Pakai: sudo financebot update /path/folder-finance-bot-baru"; exit 1; }
    echo "Backup dulu sebelum update…"
    sudo -u "$APP_USER" "$APP_DIR/scripts/backup.sh" || true
    bash "$src/setup_vps.sh"
    ;;
  cek-update|autoupdate)
    need_root cek-update
    touch "$APP_DIR/data/update.request" && chown "$APP_USER:$APP_USER" "$APP_DIR/data/update.request"
    echo "Memeriksa pembaruan… hasilnya: tail -f $APP_DIR/data/update.log (dan pesan Telegram)"
    ;;
  rollback)
    need_root rollback
    [[ -f /opt/finance-bot-prev/setup_vps.sh ]] || { echo "Belum ada versi sebelumnya."; exit 1; }
    bash /opt/finance-bot-prev/setup_vps.sh --quick && echo "Kembali ke versi sebelumnya: OK"
    ;;
  repo)
    need_root repo
    url="${2:-}"
    [[ -n "$url" ]] || { echo "Pakai: sudo financebot repo git@github.com:NAMA/finance-bot.git   (atau URL https untuk repo publik)"; exit 1; }
    env="$APP_DIR/.env"
    for kv in "UPDATE_REPO=$url" "UPDATE_BRANCH=${3:-main}" "AUTO_UPDATE=1"; do
      k="${kv%%=*}"
      if grep -qE "^$k=" "$env"; then sed -i "s|^$k=.*|$kv|" "$env"; else echo "$kv" >> "$env"; fi
    done
    key=/root/.ssh/financebot_deploy
    if [[ "$url" == git@* ]]; then
      mkdir -p /root/.ssh && chmod 700 /root/.ssh
      [[ -f "$key" ]] || ssh-keygen -q -t ed25519 -N "" -C "financebot-vps" -f "$key"
      echo "Tambahkan DEPLOY KEY ini di GitHub: Repo -> Settings -> Deploy keys -> Add deploy key"
      echo "(JANGAN centang 'Allow write access')"
      echo; cat "$key.pub"; echo
      read -rp "Tekan Enter setelah ditambahkan… " _
      export GIT_SSH_COMMAND="ssh -i $key -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
    fi
    if git ls-remote "$url" >/dev/null 2>&1; then
      rm -rf /opt/finance-bot-src
      echo "Akses repository OK. Auto-update dari Git aktif (cek tiap 15 menit)."
      touch "$APP_DIR/data/update.request" && chown "$APP_USER:$APP_USER" "$APP_DIR/data/update.request"
      echo "Pemeriksaan pertama dimulai sekarang; hasilnya dikirim ke Telegram."
    else
      echo "Repository belum bisa diakses. Periksa URL / deploy key lalu jalankan perintah ini lagi."
      exit 1
    fi
    ;;
  env|config)
    need_root env
    "${EDITOR:-nano}" "$APP_DIR/.env" && systemctl restart "$SVC" && echo "Konfigurasi disimpan, bot dijalankan ulang."
    ;;
  dashboard)
    port="$(grep -E '^WEB_PORT=' "$APP_DIR/.env" 2>/dev/null | cut -d= -f2)"; port="${port:-8080}"
    ip="$(hostname -I | awk '{print $1}')"
    echo "Dari komputer Anda jalankan:  ssh -L ${port}:localhost:${port} root@${ip}"
    echo "(tambah -p PORT bila SSH memakai port selain 22), lalu buka http://localhost:${port}"
    ;;
  *)
    cat <<EOF
Finance Bot — perintah:
  financebot status          cek bot, backup, RAM, disk
  financebot log             lihat log berjalan
  sudo financebot restart    jalankan ulang bot
  sudo financebot stop       matikan bot     (start untuk menyalakan)
  sudo financebot backup     backup database sekarang
  sudo financebot env        ubah konfigurasi .env lalu restart
  sudo financebot update DIR pasang versi baru dari folder DIR (otomatis backup dulu)
  sudo financebot cek-update cek pembaruan otomatis sekarang (zip / Git)
  sudo financebot rollback   kembali ke versi sebelum update terakhir
  sudo financebot repo URL   aktifkan auto-update dari repository Git (GitHub)
  financebot dashboard       cara membuka dashboard web dari komputer Anda
EOF
    ;;
esac
