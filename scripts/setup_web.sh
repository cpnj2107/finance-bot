#!/usr/bin/env bash
# =============================================================================
#  Pasang aplikasi web di domain sendiri dengan HTTPS otomatis (Caddy + Let's Encrypt)
#
#  Pakai:  sudo financebot domain finn-ast-pnj.web.id
#
#  Syarat: record A domain (dan www) mengarah ke IP VPS, dan port 80/443 diteruskan ke VPS
#  (di VPS NAT: domain sudah ditambahkan di panel "Domain & Website").
#  Aplikasi tetap hanya mendengarkan 127.0.0.1; yang terbuka ke internet hanya Caddy (HTTPS).
#  Aman dijalankan ulang.
# =============================================================================
set -euo pipefail
APP_DIR="/opt/finance-bot"
ENV="$APP_DIR/.env"
CADDYFILE="/etc/caddy/Caddyfile"
MARK="# dikelola oleh finance-bot (scripts/setup_web.sh)"

c_ok=$'\e[32m'; c_warn=$'\e[33m'; c_err=$'\e[31m'; c_info=$'\e[36m'; c_off=$'\e[0m'
info() { echo "${c_info}==>${c_off} $*"; }
ok()   { echo "${c_ok}[OK]${c_off} $*"; }
warn() { echo "${c_warn}[!]${c_off} $*"; }
die()  { echo "${c_err}[GAGAL]${c_off} $*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "Jalankan dengan sudo: sudo financebot domain NAMA-DOMAIN"
[[ -f "$ENV" ]] || die "Bot belum dipasang di $APP_DIR. Jalankan setup_vps.sh dulu."

set_env() { if grep -qE "^$1=" "$ENV"; then sed -i "s|^$1=.*|$1=$2|" "$ENV"; else echo "$1=$2" >> "$ENV"; fi; }
get_env() { grep -E "^$1=" "$ENV" | tail -1 | cut -d= -f2- | tr -d '\r' || true; }

domain="${1:-$(get_env WEB_DOMAIN)}"
domain="$(echo "$domain" | tr '[:upper:]' '[:lower:]' | sed -E 's#^https?://##; s#/.*$##; s#^www\.##')"
[[ "$domain" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$ ]] || die "Nama domain tidak valid: '${1:-}'. Contoh: sudo financebot domain keuangan.contoh.com"
port="$(get_env WEB_PORT)"; port="${port:-8080}"


# ----------------------------------------------------------------------------- 1. cek DNS
info "Memeriksa DNS $domain…"
dns_ip="$(getent ahostsv4 "$domain" 2>/dev/null | awk 'NR==1{print $1}' || true)"
pub_ip="$(curl -4 -s --max-time 8 https://api.ipify.org || true)"
if [[ -z "$dns_ip" ]]; then
  die "Domain $domain belum mengarah ke mana pun. Tambahkan record A ke IP VPS di pengelola DNS, tunggu beberapa menit, lalu ulangi."
elif [[ -n "$pub_ip" && "$dns_ip" != "$pub_ip" ]]; then
  warn "DNS $domain mengarah ke $dns_ip, sedangkan IP publik VPS terdeteksi $pub_ip."
  warn "Pada VPS NAT hal ini bisa wajar. Bila sertifikat gagal dibuat, periksa record A domain."
else
  ok "DNS $domain → $dns_ip"
fi

# www.domain ikut diarahkan ke domain utama bila record DNS-nya menuju IP yang sama
with_www=0
www_ip="$(getent ahostsv4 "www.$domain" 2>/dev/null | awk 'NR==1{print $1}' || true)"
[[ -n "$www_ip" && "$www_ip" == "$dns_ip" ]] && with_www=1

# ----------------------------------------------------------------------------- 2. pasang Caddy
if ! command -v caddy >/dev/null; then
  info "Memasang Caddy (web server dengan HTTPS otomatis)…"
  export DEBIAN_FRONTEND=noninteractive
  apt-get install -y -qq debian-keyring debian-archive-keyring apt-transport-https curl gnupg >/dev/null
  if [[ ! -f /usr/share/keyrings/caddy-stable-archive-keyring.gpg ]]; then
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  fi
  apt-get update -qq || true
  apt-get install -y -qq caddy >/dev/null || die "Gagal memasang Caddy. Periksa koneksi internet VPS lalu ulangi."
fi
ok "Caddy $(caddy version | awk '{print $1}')"

# port 80/443 dipakai program lain (nginx/apache)?
busy="$(ss -ltnpH '( sport = :80 or sport = :443 )' 2>/dev/null | grep -v '"caddy"' || true)"
if [[ -n "$busy" ]]; then
  echo "$busy"
  die "Port 80/443 sudah dipakai program lain (lihat di atas). Hentikan dulu, mis.: systemctl disable --now nginx apache2"
fi

# ----------------------------------------------------------------------------- 3. Caddyfile
if [[ -f "$CADDYFILE" ]] && ! grep -qF "$MARK" "$CADDYFILE"; then
  cp "$CADDYFILE" "$CADDYFILE.sebelum-financebot.$(date +%Y%m%d%H%M%S)"
  warn "Caddyfile lama disimpan sebagai cadangan di /etc/caddy/"
fi
mkdir -p /var/log/caddy && chown caddy:caddy /var/log/caddy 2>/dev/null || true
www_block=""
(( with_www )) && www_block="
www.$domain {
	redir https://$domain{uri} permanent
}"
cat > "$CADDYFILE" <<EOF
$MARK
# Ubah domain dengan: sudo financebot domain NAMA-DOMAIN-BARU

$domain {
	encode zstd gzip
	request_body {
		max_size 20MB
	}
	header {
		-Server
	}
	reverse_proxy 127.0.0.1:$port {
		transport http {
			read_timeout 180s
		}
	}
	log {
		output file /var/log/caddy/financebot.log {
			roll_size 5MiB
			roll_keep 3
		}
	}
}
$www_block
EOF
caddy fmt --overwrite "$CADDYFILE" >/dev/null 2>&1 || true
caddy validate --config "$CADDYFILE" --adapter caddyfile >/dev/null 2>&1 || { caddy validate --config "$CADDYFILE" --adapter caddyfile; die "Konfigurasi Caddy tidak valid"; }

# firewall (bila ufw aktif)
if command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ok "Firewall: port 80 & 443 dibuka"
fi

# ----------------------------------------------------------------------------- 4. konfigurasi bot
set_env WEB_ENABLED 1
set_env WEB_HOST 127.0.0.1           # hanya Caddy yang boleh menghubungi aplikasi
set_env WEB_PORT "$port"
set_env WEB_DOMAIN "$domain"
set_env WEB_PUBLIC_URL "https://$domain"
systemctl restart financebot
systemctl enable -q caddy
systemctl reload caddy 2>/dev/null || systemctl restart caddy

# ----------------------------------------------------------------------------- 5. uji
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
  2. Masuk dengan passcode (atur/ganti: sudo financebot passcode),
     atau bila passcode belum diatur: tekan "Kirim kode ke Telegram".
  3. Di HP: menu browser (⋮) → "Tambahkan ke layar utama" / "Instal aplikasi".

Keluarkan semua perangkat yang pernah masuk: kirim /keluarweb ke bot.
EOF
else
  warn "HTTPS belum berhasil. 20 baris log Caddy terakhir:"
  journalctl -u caddy -n 20 --no-pager | sed 's/^/   /'
  cat <<EOF

Penyebab paling umum:
  • Domain belum ditambahkan di panel VPS (menu "Domain & Website"), atau DNS belum aktif.
    Tunggu 5–15 menit lalu jalankan lagi:  sudo financebot domain $domain
  • Port 80/443 belum diteruskan ke VPS.
Caddy terus mencoba sendiri di latar belakang; aplikasi akan aktif begitu sertifikat didapat.
EOF
  exit 1
fi
