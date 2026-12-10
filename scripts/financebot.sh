#!/usr/bin/env bash
# Alat kelola Finance Bot di VPS.  Contoh: financebot status   ·   financebot status crabby
set -uo pipefail
APP_DIR="/opt/finance-bot"
INST_ROOT="/opt/finance-bot-inst"
APP_USER="financebot"
SVC="financebot"
COLORS=("#0f9d58" "#e8710a" "#8e44ad" "#d93025" "#00897b" "#5f6368")   # warna ikon bot tambahan

need_root() { [[ $EUID -eq 0 ]] || { echo "Perintah ini butuh sudo: sudo financebot $*"; exit 1; }; }
get_env() { grep -E "^$2=" "$1" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '\r' || true; }
set_env() { if grep -qE "^$2=" "$1"; then sed -i "s|^$2=.*|$2=$3|" "$1"; else echo "$2=$3" >> "$1"; fi; }
is_inst() { [[ -n "${1:-}" && "$1" =~ ^[a-z0-9-]+$ && -f "$INST_ROOT/$1/.env" ]]; }
instances() { for d in "$INST_ROOT"/*/; do [[ -f "$d/.env" ]] && basename "$d"; done; return 0; }

# target: bot utama, atau bot tambahan bila argumen ke-2 adalah namanya
pick() {
  if is_inst "${1:-}"; then
    T="$1"; T_ENV="$INST_ROOT/$1/.env"; T_DIR="$INST_ROOT/$1"; T_SVC="financebot@$1"; T_LABEL="bot '$1'"
  else
    T=""; T_ENV="$APP_DIR/.env"; T_DIR="$APP_DIR"; T_SVC="$SVC"; T_LABEL="bot utama"
  fi
}

set_passcode() {  # set_passcode FILE_ENV SERVICE
  local env="$1" svc="$2" p1 p2 hash
  echo "Passcode untuk masuk ke aplikasi web (minimal 6 karakter). Ketikan tidak terlihat di layar."
  read -rsp "Passcode baru  : " p1; echo
  read -rsp "Ulangi passcode: " p2; echo
  [[ "$p1" == "$p2" ]] || { echo "Passcode tidak sama. Ulangi perintahnya."; return 1; }
  (( ${#p1} >= 6 )) || { echo "Terlalu pendek, minimal 6 karakter."; return 1; }
  hash="$(cd "$APP_DIR" && printf '%s\n' "$p1" | "$APP_DIR/.venv/bin/python" -m bot.webauth)" || { echo "Gagal membuat hash."; return 1; }
  [[ "$hash" == pbkdf2_sha256\$* ]] || { echo "Gagal membuat hash."; return 1; }
  unset p1 p2
  sed -i '/^WEB_PASSCODE=/d' "$env"
  set_env "$env" WEB_PASSCODE_HASH "$hash"
  systemctl restart "$svc"
  echo "Passcode disimpan (dalam bentuk hash) dan bot dijalankan ulang. Login web kini memakai passcode."
}

wait_ready() {  # wait_ready LOG_FILE UKURAN_AWAL SERVICE
  for _ in $(seq 1 40); do
    sleep 2
    tail -c +$(( $2 + 1 )) "$1" 2>/dev/null | grep -q "Bot siap" && return 0
    systemctl is-failed -q "$3" && return 1
  done
  return 1
}

case "${1:-}" in
  status)
    pick "${2:-}"
    systemctl --no-pager status "$T_SVC" | head -n 5
    echo
    echo "Bot            : $T_LABEL  ($(get_env "$T_ENV" WEB_PUBLIC_URL | grep . || echo 'tanpa domain'))"
    echo "Versi          : $(cat "$APP_DIR/VERSION" 2>/dev/null) $(head -1 "$APP_DIR/.build" 2>/dev/null)"
    echo "Update terakhir : $(tail -1 "$APP_DIR/data/update.log" 2>/dev/null || echo belum ada)"
    echo "Backup terakhir : $(ls -1t "$T_DIR"/backups/*.gz 2>/dev/null | head -1 || echo belum ada)"
    echo "Pemakaian RAM   : $(ps -o rss= -C python 2>/dev/null | awk '{s+=$1} END {printf "%.0f MB", s/1024}') (semua bot)"
    echo "Disk data       : $(du -sh "$T_DIR/data" 2>/dev/null | cut -f1)"
    (( $(instances | wc -l) )) && echo "Bot tambahan    : $(instances | tr '\n' ' ')  (lihat: financebot daftar)"
    ;;
  daftar|list)
    printf "%-10s %-9s %-6s %s\n" "BOT" "STATUS" "PORT" "ALAMAT"
    printf "%-10s %-9s %-6s %s\n" "(utama)" "$(systemctl is-active "$SVC")" "$(get_env "$APP_DIR/.env" WEB_PORT | grep . || echo 8080)" \
      "$(get_env "$APP_DIR/.env" WEB_PUBLIC_URL | grep . || echo -)"
    for n in $(instances); do
      e="$INST_ROOT/$n/.env"
      printf "%-10s %-9s %-6s %s\n" "$n" "$(systemctl is-active "financebot@$n")" "$(get_env "$e" WEB_PORT)" "$(get_env "$e" WEB_PUBLIC_URL | grep . || echo -)"
    done
    echo; echo "RAM terpakai VPS: $(free -m | awk '/^Mem/{print $3" / "$2" MB"}')"
    ;;
  log|logs)
    pick "${2:-}"
    echo "(Ctrl+C untuk keluar) — $T_LABEL"
    tail -n 40 -F "$T_DIR/data/bot.log"
    ;;
  restart|start|stop)
    need_root "$1"
    if [[ "${2:-}" == "semua" || "${2:-}" == "all" ]]; then
      systemctl "$1" "$SVC" && echo "Bot utama: $1 OK"
      for n in $(instances); do systemctl "$1" "financebot@$n" && echo "Bot $n: $1 OK"; done
    else
      pick "${2:-}"
      systemctl "$1" "$T_SVC" && echo "$T_LABEL: $1 OK"
    fi
    ;;
  backup)
    need_root backup
    pick "${2:-}"
    if [[ -n "$T" ]]; then sudo -u "$APP_USER" "$APP_DIR/scripts/backup.sh" "$T_DIR"; else sudo -u "$APP_USER" "$APP_DIR/scripts/backup.sh"; fi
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
    pick "${2:-}"
    "${EDITOR:-nano}" "$T_ENV" && systemctl restart "$T_SVC" && echo "Konfigurasi $T_LABEL disimpan, bot dijalankan ulang."
    ;;
  domain|web)
    need_root domain
    if is_inst "${2:-}"; then
      bash "$APP_DIR/scripts/setup_web.sh" --inst "$2" "${3:-}"
    else
      [[ -n "${2:-}" ]] || grep -qE '^WEB_DOMAIN=.' "$APP_DIR/.env" || { echo "Pakai: sudo financebot domain [NAMA-BOT] nama-domain.com"; exit 1; }
      bash "$APP_DIR/scripts/setup_web.sh" "${2:-}"
    fi
    ;;
  passcode|pin)
    need_root passcode
    pick "${2:-}"
    echo "== $T_LABEL =="
    set_passcode "$T_ENV" "$T_SVC" || exit 1
    echo "Kembali ke login kode Telegram: sudo financebot passcode-off${T:+ $T}"
    ;;
  passcode-off)
    need_root passcode-off
    pick "${2:-}"
    sed -i '/^WEB_PASSCODE_HASH=/d; /^WEB_PASSCODE=/d' "$T_ENV"
    systemctl restart "$T_SVC" && echo "Passcode $T_LABEL dihapus. Login web kembali memakai kode dari bot Telegram."
    ;;
  pemilik|owner)
    need_root pemilik
    echo "Nama & nomor HP/e-wallet pemilik dana. Transfer/top-up ke nama atau nomor ini dicatat sebagai"
    echo "PINDAH DANA (bukan pengeluaran). Berlaku untuk semua bot. Kosongkan nama untuk selesai."
    entries=()
    for i in 1 2 3 4 5; do
      read -rp "Nama lengkap #$i (sesuai rekening): " pname
      pname="$(echo "$pname" | tr -cd '[:alpha:] .'"'"'-' | sed 's/  */ /g; s/^ //; s/ $//')"
      [[ -z "$pname" ]] && break
      read -rp "Nomor HP/e-wallet $pname (pisahkan koma, boleh kosong): " pph
      pph="$(echo "$pph" | tr -cd '0-9,+')"
      entries+=("$pname:$pph")
    done
    (( ${#entries[@]} )) || { echo "Tidak ada yang diisi. Tidak ada perubahan."; exit 0; }
    val="$(IFS=';'; echo "${entries[*]}")"
    for e in "$APP_DIR/.env" "$INST_ROOT"/*/.env; do
      [[ -f "$e" ]] || continue
      if grep -qE '^OWN_PEOPLE=' "$e"; then
        tmp="$(mktemp)"; awk -v v="OWN_PEOPLE=$val" '/^OWN_PEOPLE=/{print v; next} {print}' "$e" > "$tmp" && cat "$tmp" > "$e"; rm -f "$tmp"
      else
        echo "OWN_PEOPLE=$val" >> "$e"
      fi
    done
    systemctl restart "$SVC"; for n in $(instances); do systemctl restart "financebot@$n"; done
    echo "Tersimpan untuk semua bot (${#entries[@]} orang) dan bot dijalankan ulang."
    ;;
  tambah|add)
    need_root tambah
    name="$(echo "${2:-}" | tr '[:upper:]' '[:lower:]')"
    [[ "$name" =~ ^[a-z][a-z0-9-]{1,19}$ ]] || { echo "Pakai: sudo financebot tambah NAMA   (huruf kecil/angka, 2–20 karakter, mis. crabby)"; exit 1; }
    [[ "$name" =~ ^(semua|all|utama|main)$ ]] && { echo "Nama '$name' tidak boleh dipakai."; exit 1; }
    [[ -e "$INST_ROOT/$name" ]] && { echo "Bot '$name' sudah ada. Lihat: financebot daftar"; exit 1; }
    [[ -f /etc/systemd/system/financebot@.service ]] || { echo "Versi aplikasi di VPS belum mendukung bot tambahan. Jalankan dulu: sudo financebot cek-update"; exit 1; }
    main="$APP_DIR/.env"
    echo "== Menambah bot keuangan baru: $name =="
    echo "Buat bot baru di @BotFather (/newbot) bila belum, lalu salin tokennya."
    read -rp "Token bot Telegram untuk '$name': " token
    token="$(echo "$token" | tr -d '[:space:]')"
    [[ "$token" =~ ^[0-9]+:[A-Za-z0-9_-]+$ ]] || { echo "Format token tidak valid."; exit 1; }
    for e in "$main" "$INST_ROOT"/*/.env; do
      [[ -f "$e" && "$(get_env "$e" TELEGRAM_BOT_TOKEN)" == "$token" ]] && { echo "Token ini sudah dipakai bot lain. Satu token hanya untuk satu bot."; exit 1; }
    done
    resp="$(curl -s --max-time 15 "https://api.telegram.org/bot${token}/getMe" || true)"
    echo "$resp" | grep -Eq '"ok": ?true' || { echo "Token ditolak Telegram. Periksa lagi tokennya."; exit 1; }
    uname="$(echo "$resp" | sed -n 's/.*"username": *"\([^"]*\)".*/\1/p')"
    echo "Token valid: @$uname"
    main_ids="$(get_env "$main" ALLOWED_USER_IDS)"
    read -rp "ID Telegram yang boleh memakai bot ini [Enter = sama dengan bot utama: ${main_ids:-semua}]: " ids
    ids="$(echo "${ids:-$main_ids}" | tr -d '[:space:]')"
    [[ -z "$ids" || "$ids" =~ ^[0-9,]+$ ]] || { echo "ID harus berupa angka, pisahkan dengan koma."; exit 1; }
    if (( ${#name} <= 3 )); then def_label="${name^^}"; else def_label="${name^}"; fi
    read -rp "Nama aplikasi (tampil di HP) [Enter = $def_label]: " label
    label="$(echo "${label:-$def_label}" | tr -cd '[:alnum:] ._-' | cut -c1-30)"
    port=8081
    used="$(for e in "$main" "$INST_ROOT"/*/.env; do get_env "$e" WEB_PORT; done; ss -ltnH 2>/dev/null | awk '{print $4}' | sed 's/.*://')"
    while echo "$used" | grep -qx "$port"; do port=$((port + 1)); done
    color="${COLORS[$(( $(instances | wc -l) % ${#COLORS[@]} ))]}"
    dir="$INST_ROOT/$name"
    mkdir -p "$dir/data/receipts" "$dir/backups"
    umask 027
    cat > "$dir/.env" <<ENV
# Bot tambahan "$name" (@$uname) — data terpisah dari bot utama
TELEGRAM_BOT_TOKEN=$token
ALLOWED_USER_IDS=$ids
DB_PATH=$dir/data/finance.db
RECEIPT_DIR=$dir/data/receipts
TIMEZONE=$(get_env "$main" TIMEZONE | grep . || echo Asia/Jakarta)
DAILY_REMINDER=$(get_env "$main" DAILY_REMINDER | grep . || echo 21:00)
OCR_LANG=$(get_env "$main" OCR_LANG | grep . || echo ind+eng)
WEB_ENABLED=1
WEB_HOST=127.0.0.1
WEB_PORT=$port
WEB_APP_NAME=$label
WEB_APP_COLOR=$color
ENV
    umask 022
    chown -R "$APP_USER:$APP_USER" "$dir/data" "$dir/backups"
    chown root:"$APP_USER" "$dir/.env"; chmod 640 "$dir/.env"; chmod 750 "$dir/data" "$dir/backups"; chmod 755 "$dir"
    systemctl daemon-reload
    systemctl enable -q "financebot@$name" "financebot-backup@$name.timer"
    systemctl start "financebot-backup@$name.timer"
    systemctl restart "financebot@$name"
    echo "Menunggu bot menyala…"
    if wait_ready "$dir/data/bot.log" 0 "financebot@$name"; then
      echo "[OK] Bot @$uname berjalan. Kirim /start ke @$uname di Telegram."
    else
      echo "[!] Bot belum terkonfirmasi menyala. Cek: financebot log $name"
      tail -n 15 "$dir/data/bot.log" 2>/dev/null
    fi
    echo
    main_dom="$(get_env "$main" WEB_DOMAIN)"
    def_dom="${main_dom:+$name.$main_dom}"
    read -rp "Domain aplikasi web [Enter = ${def_dom:-lewati}]: " dom
    dom="${dom:-$def_dom}"
    if [[ -n "$dom" ]]; then
      bash "$APP_DIR/scripts/setup_web.sh" --inst "$name" "$dom" || echo "Ulangi nanti: sudo financebot domain $name $dom"
    fi
    echo
    read -rp "Atur passcode login web untuk '$name' sekarang? (y/n) [y]: " yn
    if [[ "${yn:-y}" =~ ^[yY] ]]; then set_passcode "$dir/.env" "financebot@$name" || echo "Ulangi nanti: sudo financebot passcode $name"; fi
    cat <<EOF

Selesai. Bot "$name" (@$uname):
  • Data        : $dir/data   (backup harian: $dir/backups)
  • Web         : $(get_env "$dir/.env" WEB_PUBLIC_URL | grep . || echo "belum ada → sudo financebot domain $name DOMAIN")
  • Perintah    : financebot status $name · financebot log $name · sudo financebot passcode $name
  • Update      : otomatis bersama bot utama
EOF
    ;;
  hapus|remove)
    need_root hapus
    name="${2:-}"
    is_inst "$name" || { echo "Pakai: sudo financebot hapus NAMA   (lihat: financebot daftar)"; exit 1; }
    echo "Bot '$name' akan dimatikan. Datanya TIDAK dihapus, tapi dipindah ke $INST_ROOT/.arsip/"
    read -rp "Ketik nama bot untuk konfirmasi: " confirm
    [[ "$confirm" == "$name" ]] || { echo "Dibatalkan."; exit 1; }
    systemctl disable --now -q "financebot@$name" "financebot-backup@$name.timer" 2>/dev/null || true
    mkdir -p "$INST_ROOT/.arsip"
    mv "$INST_ROOT/$name" "$INST_ROOT/.arsip/$name-$(date +%Y%m%d-%H%M%S)"
    bash "$APP_DIR/scripts/setup_web.sh" --rebuild || true
    echo "Bot '$name' dimatikan; data tersimpan di $INST_ROOT/.arsip/"
    ;;
  pindah-ekspor|pindah-impor|pindah-batal)
    need_root "$1"
    sub="${1#pindah-}"; shift
    bash "$APP_DIR/scripts/pindah.sh" "$sub" "$@"
    ;;
  ocr-paddle)
    need_root ocr-paddle
    main="$APP_DIR/.env"
    ocr_url="http://127.0.0.1:$(get_env "$main" OCR_PORT | grep . || echo 8097)"
    case "${2:-on}" in
      on|pasang|aktif)
        [[ -f /etc/systemd/system/financebot-ocr.service && -f "$APP_DIR/requirements-ocr.txt" ]] \
          || { echo "Versi aplikasi di VPS belum mendukung PaddleOCR. Jalankan dulu: sudo financebot cek-update (tunggu 2 menit)"; exit 1; }
        echo "== Pasang OCR PaddleOCR (PP-OCRv6, gratis, berjalan di VPS ini) untuk semua bot =="
        echo "1/3 Menyiapkan lingkungan Python terpisah + library (±550 MB, 2–4 menit)…"
        # OpenCV yang dibawa PaddleOCR butuh libGL & glib (tidak ada di Ubuntu server minimal)
        DEBIAN_FRONTEND=noninteractive apt-get install -y -qq libgl1 libglib2.0-0 >/dev/null 2>&1 \
          || { apt-get update -qq >/dev/null 2>&1; DEBIAN_FRONTEND=noninteractive apt-get install -y -qq libgl1 libglib2.0-0 >/dev/null 2>&1; } \
          || echo "    [!] libgl1/libglib2.0-0 gagal dipasang (apt). Lanjut, tapi impor OpenCV mungkin gagal."
        [[ -x "$APP_DIR/.venv-ocr/bin/python" ]] || python3 -m venv "$APP_DIR/.venv-ocr" || { echo "[GAGAL] python3 -m venv"; exit 1; }
        "$APP_DIR/.venv-ocr/bin/pip" install -q --upgrade pip >/dev/null 2>&1 || true
        echo "    (daftar paket yang diunduh tampil di bawah; ini wajar dan bisa 5–10 menit)"
        "$APP_DIR/.venv-ocr/bin/pip" install --progress-bar off -r "$APP_DIR/requirements-ocr.txt" 2>&1 \
          | grep --line-buffered -E "^(Collecting|Downloading|Installing|Successfully|ERROR)" | sed -u 's/^/    /'
        [[ ${PIPESTATUS[0]} -eq 0 ]] || { echo "[GAGAL] pip install. Periksa koneksi/disk lalu ulangi."; exit 1; }
        echo "    Menguji impor PaddleOCR…"
        if ! imp_err="$(cd "$APP_DIR" && PADDLE_PDX_EAGER_INIT=False HOME=/tmp "$APP_DIR/.venv-ocr/bin/python" -c "import cv2, onnxruntime, paddleocr" 2>&1)"; then
          echo "[GAGAL] Impor PaddleOCR gagal. Penyebab:"; echo "$imp_err" | tail -5; exit 1
        fi
        set_env "$main" OCR_PADDLE 1
        grep -qE '^OCR_PADDLE_MODEL=' "$main" || set_env "$main" OCR_PADDLE_MODEL medium
        mkdir -p "$APP_DIR/data/paddleocr" && chown -R "$APP_USER:$APP_USER" "$APP_DIR/data/paddleocr"
        rm -f "$APP_DIR/data/paddleocr/last_error.txt"
        systemctl daemon-reload
        systemctl enable -q financebot-ocr && systemctl restart financebot-ocr
        for _ in $(seq 1 30); do curl -sf --max-time 2 "$ocr_url/healthz" >/dev/null && break; sleep 1; done
        curl -sf --max-time 2 "$ocr_url/healthz" >/dev/null || { echo "[GAGAL] Layanan OCR tidak menyala:"; journalctl -u financebot-ocr -n 25 --no-pager; exit 1; }
        echo "2/3 Mengunduh & memuat model PP-OCRv6 $(get_env "$main" OCR_PADDLE_MODEL) (sekali saja)…"
        out="$(curl -s --max-time 900 "$ocr_url/warmup")"
        echo "$out" | grep -q '"ok"' || { echo "[GAGAL] $out"; journalctl -u financebot-ocr -n 25 --no-pager; exit 1; }
        echo "3/3 Mengaktifkan PaddleOCR untuk semua bot…"
        for envf in "$main" "$INST_ROOT"/*/.env; do [[ -f "$envf" ]] && set_env "$envf" OCR_ENGINE paddle; done
        systemctl restart "$SVC"; for n in $(instances); do systemctl restart "financebot@$n"; done
        sleep 3
        probe="$(cd "$APP_DIR" && "$APP_DIR/.venv/bin/python" - <<'PYEOF' 2>&1
import io, time
from PIL import Image, ImageDraw
from bot import ocrsvc
im = Image.new("RGB", (900, 300), "white"); d = ImageDraw.Draw(im)
d.text((40, 60), "TOTAL BELANJA        27,000", fill="black"); d.text((40, 140), "TUNAI 100,000", fill="black")
b = io.BytesIO(); im.save(b, "PNG"); t = time.time()
r = ocrsvc.recognize(b.getvalue())
print(f"{len(r['items'])} potongan teks dalam {time.time() - t:.1f} dtk ({r['model']})")
PYEOF
)"
        echo "    Uji baca: $probe"
        echo "    RAM terpakai VPS: $(free -m | awk '/^Mem/{print $3" / "$2" MB"}')"
        echo
        echo "[OK] Semua bot sekarang membaca foto dengan PaddleOCR (Tesseract hanya membantu bila PaddleOCR ragu)."
        echo "     Cek akurasi pada struk tersimpan : sudo financebot ocr-banding"
        echo "     Lebih cepat (sedikit kurang akurat): sudo financebot ocr-paddle model small"
        echo "     Kembali ke Tesseract             : sudo financebot ocr-mesin tesseract"
        ;;
      off|mati)
        systemctl disable --now -q financebot-ocr 2>/dev/null || true
        set_env "$main" OCR_PADDLE 0
        for envf in "$main" "$INST_ROOT"/*/.env; do [[ -f "$envf" ]] && set_env "$envf" OCR_ENGINE tesseract; done
        systemctl restart "$SVC"; for n in $(instances); do systemctl restart "financebot@$n"; done
        echo "PaddleOCR dimatikan; semua bot kembali memakai Tesseract."
        ;;
      model)
        m="${3:-}"
        [[ "$m" =~ ^(tiny|small|medium)$ ]] || { echo "Pakai: sudo financebot ocr-paddle model tiny|small|medium   (sekarang: $(get_env "$main" OCR_PADDLE_MODEL | grep . || echo medium))"; exit 1; }
        set_env "$main" OCR_PADDLE_MODEL "$m"
        systemctl restart financebot-ocr; sleep 3
        echo "Mengunduh & memuat PP-OCRv6 $m…"; curl -s --max-time 900 "$ocr_url/warmup"; echo
        ;;
      status)
        systemctl --no-pager status financebot-ocr | head -n 5
        curl -s --max-time 3 "$ocr_url/healthz" || echo "(layanan tidak menjawab)"; echo
        echo "Mesin OCR bot: $(get_env "$main" OCR_ENGINE | grep . || echo tesseract)"
        [[ -f "$APP_DIR/data/paddleocr/last_error.txt" ]] && echo "Error terakhir: $(cat "$APP_DIR/data/paddleocr/last_error.txt")"
        journalctl -u financebot-ocr -n 15 --no-pager
        ;;
      *) echo "Pakai: sudo financebot ocr-paddle [on|off|status|model tiny|small|medium]"; exit 1 ;;
    esac
    ;;
  ocr-mesin)
    need_root ocr-mesin
    m="${2:-}"
    [[ "$m" =~ ^(tesseract|paddle|gabungan)$ ]] || { echo "Pakai: sudo financebot ocr-mesin tesseract|paddle|gabungan   (sekarang: $(get_env "$APP_DIR/.env" OCR_ENGINE | grep . || echo tesseract))"; exit 1; }
    if [[ "$m" != tesseract ]] && ! systemctl is-active -q financebot-ocr; then
      echo "Layanan PaddleOCR belum aktif. Jalankan dulu: sudo financebot ocr-paddle"; exit 1
    fi
    for envf in "$APP_DIR/.env" "$INST_ROOT"/*/.env; do [[ -f "$envf" ]] && set_env "$envf" OCR_ENGINE "$m"; done
    systemctl restart "$SVC"; for n in $(instances); do systemctl restart "financebot@$n"; done
    echo "Mesin OCR semua bot: $m (bila layanan PaddleOCR mati, otomatis kembali ke Tesseract)."
    ;;
  ocr-banding)
    need_root ocr-banding
    target="${2:-}"; maks="${3:-30}"
    if [[ -n "$target" && -d "$target" ]]; then
      envf="$APP_DIR/.env"; src=("$target")
    elif [[ -n "$target" && -f "$INST_ROOT/$target/.env" ]]; then
      envf="$INST_ROOT/$target/.env"; src=()
    else
      envf="$APP_DIR/.env"; src=(); [[ "$target" =~ ^[0-9]+$ ]] && maks="$target"
    fi
    cd "$APP_DIR" && FINANCEBOT_ENV="$envf" "$APP_DIR/.venv/bin/python" -m bot.ocr_bench "${src[@]}" --maks "$maks"
    ;;
  suara|voice)
    need_root suara
    main="$APP_DIR/.env"
    stt_url="http://127.0.0.1:$(get_env "$main" STT_PORT | grep . || echo 8099)"
    case "${2:-on}" in
      on|pasang|aktif)
        [[ -f /etc/systemd/system/financebot-stt.service && -f "$APP_DIR/requirements-voice.txt" ]] \
          || { echo "Versi aplikasi di VPS belum mendukung pesan suara. Jalankan dulu: sudo financebot cek-update (tunggu 2 menit)"; exit 1; }
        mem=$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)
        echo "== Pesan suara: pengenal suara Whisper (gratis, berjalan di VPS ini, tanpa API luar) =="
        echo "RAM VPS ${mem} MB. Model 'small' memakai ±700 MB saat dipakai dan dilepas otomatis setelah 20 menit diam."
        (( mem >= 1800 )) || { read -rp "RAM kurang dari 2 GB; tetap pasang? (y/n) [n]: " yn; [[ "$yn" =~ ^[yY] ]] || exit 1; }
        echo "1/3 Memasang library (±400 MB, 1–3 menit)…"
        "$APP_DIR/.venv/bin/pip" install --progress-bar off -r "$APP_DIR/requirements-voice.txt" 2>&1 \
          | grep --line-buffered -E "^(Collecting|Downloading|Installing|Successfully|ERROR)" | sed -u 's/^/    /'
        [[ ${PIPESTATUS[0]} -eq 0 ]] || { echo "[GAGAL] pip install. Periksa koneksi/disk lalu ulangi."; exit 1; }
        set_env "$main" VOICE_ENABLED 1
        grep -qE '^VOICE_MODEL=' "$main" || set_env "$main" VOICE_MODEL small
        mkdir -p "$APP_DIR/data/whisper" && chown -R "$APP_USER:$APP_USER" "$APP_DIR/data/whisper"
        systemctl daemon-reload
        systemctl enable -q financebot-stt && systemctl restart financebot-stt
        for _ in $(seq 1 30); do curl -sf --max-time 2 "$stt_url/healthz" >/dev/null && break; sleep 1; done
        curl -sf --max-time 2 "$stt_url/healthz" >/dev/null || { echo "[GAGAL] Layanan suara tidak menyala:"; journalctl -u financebot-stt -n 20 --no-pager; exit 1; }
        echo "2/3 Mengunduh & memuat model '$(get_env "$main" VOICE_MODEL)' (sekali saja, ±480 MB, 1–5 menit)…"
        out="$(curl -s --max-time 1200 "$stt_url/warmup")"
        echo "$out" | grep -q '"ok"' || { echo "[GAGAL] $out"; journalctl -u financebot-stt -n 20 --no-pager; exit 1; }
        echo "3/3 Siap. RAM terpakai VPS: $(free -m | awk '/^Mem/{print $3" / "$2" MB"}')"
        echo
        echo "[OK] Pesan suara AKTIF untuk semua bot. Kirim voice note ke bot, mis. \"makan siang dua puluh lima ribu\"."
        echo "     Ganti model: sudo financebot suara model base|small|medium · Matikan: sudo financebot suara off"
        ;;
      off|mati)
        systemctl disable --now -q financebot-stt 2>/dev/null || true
        set_env "$main" VOICE_ENABLED 0
        echo "Pesan suara dimatikan. (Model tetap tersimpan; aktifkan lagi: sudo financebot suara)"
        ;;
      model)
        m="${3:-}"
        [[ "$m" =~ ^(tiny|base|small|medium|large-v3|turbo)$ ]] || { echo "Pakai: sudo financebot suara model base|small|medium|turbo   (sekarang: $(get_env "$main" VOICE_MODEL | grep . || echo small))"; exit 1; }
        set_env "$main" VOICE_MODEL "$m"
        systemctl restart financebot-stt
        sleep 3
        echo "Mengunduh & memuat model '$m'…"
        curl -s --max-time 1800 "$stt_url/warmup"; echo
        ;;
      status)
        systemctl --no-pager status financebot-stt | head -n 5
        curl -s --max-time 3 "$stt_url/healthz" || echo "(layanan tidak menjawab)"; echo
        journalctl -u financebot-stt -n 15 --no-pager
        ;;
      *) echo "Pakai: sudo financebot suara [on|off|status|model NAMA]"; exit 1 ;;
    esac
    ;;
  dashboard|app)
    pick "${2:-}"
    url="$(get_env "$T_ENV" WEB_PUBLIC_URL)"
    if [[ -n "$url" ]]; then
      echo "Aplikasi web $T_LABEL: $url"
    else
      port="$(get_env "$T_ENV" WEB_PORT)"; port="${port:-8080}"
      ip="$(hostname -I | awk '{print $1}')"
      echo "Belum ada domain. Pasang dengan: sudo financebot domain ${T:+$T }nama-domain-anda.com"
      echo "Sementara, dari komputer Anda:  ssh -L ${port}:localhost:${port} root@${ip}  lalu buka http://localhost:${port}"
    fi
    ;;
  *)
    cat <<EOF
Finance Bot — perintah   ([NAMA] = bot tambahan; tanpa NAMA = bot utama)
  financebot status [NAMA]          cek bot, backup, RAM, disk
  financebot daftar                 semua bot & alamat webnya
  financebot log [NAMA]             lihat log berjalan
  sudo financebot restart [NAMA|semua]   jalankan ulang (stop/start juga bisa)
  sudo financebot backup [NAMA]     backup database sekarang
  sudo financebot env [NAMA]        ubah konfigurasi .env lalu restart
  sudo financebot tambah NAMA       buat bot keuangan baru (token & data terpisah)
  sudo financebot hapus NAMA        matikan bot tambahan (data diarsipkan, tidak dihapus)
  sudo financebot domain [NAMA] D   pasang aplikasi web di domain D dengan HTTPS otomatis
  sudo financebot passcode [NAMA]   atur/ganti passcode login aplikasi web
  sudo financebot pemilik           nama & nomor e-wallet sendiri (transfer ke sini = pindah dana)
  sudo financebot suara [off|status] aktifkan pesan suara (Whisper lokal) untuk semua bot
  sudo financebot ocr-paddle [off|status|model X]  pasang & aktifkan OCR PaddleOCR PP-OCRv6 untuk semua bot
  sudo financebot ocr-banding [NAMA|FOLDER] [N]   bandingkan Tesseract vs PaddleOCR pada struk tersimpan
  sudo financebot ocr-mesin tesseract|paddle|gabungan  pilih mesin OCR semua bot
  financebot app [NAMA]             alamat aplikasi web
  sudo financebot cek-update        cek pembaruan sekarang (semua bot ikut terupdate)
  sudo financebot rollback          kembali ke versi sebelum update terakhir
  sudo financebot repo URL          aktifkan auto-update dari repository Git (GitHub)
  sudo financebot update DIR        pasang versi baru dari folder DIR
  sudo financebot pindah-ekspor IP PORT   pindah VPS: kirim pengaturan (tanpa transaksi) ke VPS baru
  sudo financebot pindah-batal      batalkan pindah: nyalakan lagi bot di VPS ini
EOF
    ;;
esac
