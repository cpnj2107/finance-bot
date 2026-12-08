#!/usr/bin/env bash
# =============================================================================
#  Pasang aplikasi web di domain sendiri dengan HTTPS otomatis (Caddy + Let's Encrypt)
#
#  Pakai (lewat perintah financebot):
#    sudo financebot domain finn-ast-pnj.web.id                 -> bot utama
#    sudo financebot domain crabby crabby.finn-ast-pnj.web.id   -> bot tambahan "crabby"
#  Langsung:
#    setup_web.sh DOMAIN | setup_web.sh --inst NAMA DOMAIN | setup_web.sh --rebuild
#
#  Syarat: record A domain/subdomain mengarah ke IP VPS, dan port 80/443 diteruskan ke VPS
#  (di VPS NAT: domain sudah ditambahkan di panel "Domain & Website").
#  Semua aplikasi hanya mendengarkan 127.0.0.1; yang terbuka ke internet hanya Caddy (HTTPS).
#  Caddyfile selalu disusun ulang dari semua bot (utama + tambahan). Aman dijalankan ulang.
# =============================================================================
set -euo pipefail
APP_DIR="/opt/finance-bot"
INST_ROOT="/opt/finance-bot-inst"
CADDYFILE="/etc/caddy/Caddyfile"
MARK="# dikelola oleh finance-bot (scripts/setup_web.sh)"

c_ok=$'\e[32m'; c_warn=$'\e[33m'; c_err=$'\e[31m'; c_info=$'\e[36m'; c_off=$'\e[0m'
info() { echo "${c_info}==>${c_off} $*"; }
ok()   { echo "${c_ok}[OK]${c_off} $*"; }
warn() { echo "${c_warn}[!]${c_off} $*"; }
die()  { echo "${c_err}[GAGAL]${c_off} $*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "Jalankan dengan sudo: sudo financebot domain NAMA-DOMAIN"

set_env() {  # set_env FILE KUNCI NILAI
  if grep -qE "^$2=" "$1"; then sed -i "s|^$2=.*|$2=$3|" "$1"; else echo "$2=$3" >> "$1"; fi
}
get_env() { grep -E "^$2=" "$1" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '\r' || true; }
env_files() { [[ -f "$APP_DIR/.env" ]] && echo "$APP_DIR/.env"; for f in "$INST_ROOT"/*/.env; do [[ -f "$f" ]] && echo "$f"; done; return 0; }
ip_of() { getent ahostsv4 "$1" 2>/dev/null | awk 'NR==1{print $1}' || true; }

# ----------------------------------------------------------------------------- argumen
inst=""; rebuild=0; arg=""
case "${1:-}" in
  --rebuild) rebuild=1 ;;
  --inst)    inst="${2:-}"; arg="${3:-}"
             [[ -n "$inst" && -f "$INST_ROOT/$inst/.env" ]] || die "Bot tambahan '$inst' tidak ditemukan. Lihat: financebot daftar" ;;
  *)         arg="${1:-}" ;;
esac
if [[ -n "$inst" ]]; then ENV="$INST_ROOT/$inst/.env"; SVC="financebot@$inst"; else ENV="$APP_DIR/.env"; SVC="financebot"; fi
[[ -f "$ENV" ]] || die "Bot belum dipasang ($ENV tidak ada). Jalankan setup_vps.sh dulu."

# ----------------------------------------------------------------------------- Caddy
install_caddy() {
  command -v caddy >/dev/null && return 0
  info "Memasang Caddy (web server dengan HTTPS otomatis)…"
  export DEBIAN_FRONTEND=noninteractive
  apt-get install -y -qq debian-keyring debian-archive-keyring apt-transport-https curl gnupg >/dev/null
  if [[ ! -f /usr/share/keyrings/caddy-stable-archive-keyring.gpg ]]; then
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  fi
  apt-get update -qq || true
  apt-get install -y -qq caddy >/dev/null || die "Gagal memasang Caddy. Periksa koneksi internet VPS lalu ulangi."
}

site_block() {  # site_block DOMAIN PORT
  cat <<SITE

$1 {
	encode zstd gzip
	request_body {
		max_size 20MB
	}
	header {
		-Server
	}
	reverse_proxy 127.0.0.1:$2 {
		transport http {
			read_timeout 180s
		}
	}
}
SITE
}

build_caddyfile() {
  if [[ -f "$CADDYFILE" ]] && ! grep -qF "$MARK" "$CADDYFILE"; then
    cp "$CADDYFILE" "$CADDYFILE.sebelum-financebot.$(date +%Y%m%d%H%M%S)"
    warn "Caddyfile lama disimpan sebagai cadangan di /etc/caddy/"
  fi
  local tmp n=0 envf d p
  tmp="$(mktemp)"
  {
    echo "$MARK"
    echo "# Disusun otomatis dari semua bot. Ubah lewat: sudo financebot domain [NAMA-BOT] DOMAIN"
    while read -r envf; do
      d="$(get_env "$envf" WEB_DOMAIN)"; p="$(get_env "$envf" WEB_PORT)"; p="${p:-8080}"
      [[ -n "$d" ]] || continue
      site_block "$d" "$p"
      n=$((n + 1))
      # www.domain-utama -> domain utama (hanya bila DNS www mengarah ke tempat yang sama)
      if [[ "$envf" == "$APP_DIR/.env" ]]; then
        local wi; wi="$(ip_of "www.$d")"
        if [[ -n "$wi" && "$wi" == "$(ip_of "$d")" ]]; then
          printf '\nwww.%s {\n\tredir https://%s{uri} permanent\n}\n' "$d" "$d"
        fi
      fi
    done < <(env_files)
  } > "$tmp"
  caddy fmt --overwrite "$tmp" >/dev/null 2>&1 || true
  if ! caddy validate --config "$tmp" --adapter caddyfile >/dev/null 2>&1; then
    caddy validate --config "$tmp" --adapter caddyfile || true
    rm -f "$tmp"; die "Konfigurasi Caddy tidak valid"
  fi
  install -m 644 "$tmp" "$CADDYFILE"; rm -f "$tmp"
  # versi lama skrip ini pernah membuat log milik root yang membuat Caddy gagal menyala
  [[ -d /var/log/caddy ]] && chown -R caddy:caddy /var/log/caddy 2>/dev/null || true
  systemctl enable -q caddy
  systemctl reload caddy 2>/dev/null || systemctl restart caddy
  ok "Caddy melayani $n domain"
}

if (( rebuild )); then
  command -v caddy >/dev/null || exit 0
  build_caddyfile
  exit 0
fi

# ----------------------------------------------------------------------------- 1. domain & DNS
domain="${arg:-$(get_env "$ENV" WEB_DOMAIN)}"
domain="$(echo "$domain" | tr '[:upper:]' '[:lower:]' | sed -E 's#^https?://##; s#/.*$##')"
[[ -z "$inst" ]] && domain="${domain#www.}"
[[ "$domain" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$ ]] || die "Nama domain tidak valid: '$arg'. Contoh: sudo financebot domain keuangan.contoh.com"
while read -r envf; do
  [[ "$envf" == "$ENV" ]] && continue
  [[ "$(get_env "$envf" WEB_DOMAIN)" == "$domain" ]] && die "Domain $domain sudah dipakai bot lain ($envf)."
done < <(env_files)
port="$(get_env "$ENV" WEB_PORT)"; port="${port:-8080}"

info "Memeriksa DNS $domain…"
dns_ip="$(ip_of "$domain")"
pub_ip="$(curl -4 -s --max-time 8 https://api.ipify.org || true)"
if [[ -z "$dns_ip" ]]; then
  die "Domain $domain belum mengarah ke mana pun. Tambahkan record A ke IP VPS di pengelola DNS, tunggu beberapa menit, lalu ulangi."
elif [[ -n "$pub_ip" && "$dns_ip" != "$pub_ip" ]]; then
  warn "DNS $domain mengarah ke $dns_ip, sedangkan IP publik VPS terdeteksi $pub_ip."
  warn "Pada VPS NAT hal ini bisa wajar. Bila sertifikat gagal dibuat, periksa record A domain."
else
  ok "DNS $domain → $dns_ip"
fi

# ----------------------------------------------------------------------------- 2. Caddy
install_caddy
ok "Caddy $(caddy version | awk '{print $1}')"
busy="$(ss -ltnpH '( sport = :80 or sport = :443 )' 2>/dev/null | grep -v '"caddy"' || true)"
if [[ -n "$busy" ]]; then
  echo "$busy"
  die "Port 80/443 sudah dipakai program lain (lihat di atas). Hentikan dulu, mis.: systemctl disable --now nginx apache2"
fi
if command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ok "Firewall: port 80 & 443 dibuka"
fi

# ----------------------------------------------------------------------------- 3. konfigurasi bot + Caddyfile
set_env "$ENV" WEB_ENABLED 1
set_env "$ENV" WEB_HOST 127.0.0.1           # hanya Caddy yang boleh menghubungi aplikasi
set_env "$ENV" WEB_PORT "$port"
set_env "$ENV" WEB_DOMAIN "$domain"
set_env "$ENV" WEB_PUBLIC_URL "https://$domain"
build_caddyfile
systemctl restart "$SVC"

# ----------------------------------------------------------------------------- 4. uji
info "Meminta sertifikat HTTPS & menguji (bisa sampai 1–2 menit)…"
good=0
for _ in $(seq 1 30); do
  sleep 4
  if curl -s --max-time 8 --resolve "$domain:443:127.0.0.1" "https://$domain/healthz" | grep -q '"ok"'; then good=1; break; fi
done
echo
if (( good )); then
  ok "APLIKASI WEB AKTIF 🎉  https://$domain"
  cat <<EOF

Cara memakai:
  1. Buka https://$domain di HP atau laptop.
  2. Masuk dengan passcode (atur/ganti: sudo financebot passcode${inst:+ $inst}),
     atau bila passcode belum diatur: tekan "Kirim kode ke Telegram".
  3. Di HP: menu browser (⋮) → "Tambahkan ke layar utama" / "Instal aplikasi".

Keluarkan semua perangkat yang pernah masuk: kirim /keluarweb ke bot.
EOF
else
  warn "HTTPS belum berhasil. 20 baris log Caddy terakhir:"
  journalctl -u caddy -n 20 --no-pager | sed 's/^/   /'
  cat <<EOF

Penyebab paling umum:
  • Record A untuk $domain belum ada / belum aktif di DNS, atau domain belum ditambahkan di panel VPS.
    Tunggu 5–15 menit lalu jalankan lagi:  sudo financebot domain${inst:+ $inst} $domain
  • Port 80/443 belum diteruskan ke VPS.
Caddy terus mencoba sendiri di latar belakang; aplikasi akan aktif begitu sertifikat didapat.
EOF
  exit 1
fi
