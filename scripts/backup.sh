#!/usr/bin/env bash
# Backup database Finance Bot (aman dijalankan saat bot sedang berjalan).
# Hasil: backups/finance-YYYYMMDD-HHMM.db.gz, backup lebih dari KEEP_DAYS hari dihapus.
# Pakai: backup.sh            -> bot utama
#        backup.sh FOLDER     -> bot tambahan (mis. /opt/finance-bot-inst/crabby)
set -euo pipefail
APP_DIR="$(cd "${1:-$(dirname "${BASH_SOURCE[0]}")/..}" && pwd)"
KEEP_DAYS="${KEEP_DAYS:-14}"
cd "$APP_DIR"

db="$(grep -E '^DB_PATH=' .env 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '\r' || true)"
db="${db:-data/finance.db}"
[[ "$db" = /* ]] || db="$APP_DIR/$db"
[[ -f "$db" ]] || { echo "Database tidak ditemukan: $db" >&2; exit 1; }

mkdir -p backups
out="backups/finance-$(date +%Y%m%d-%H%M).db"
sqlite3 "$db" ".backup '$out'"
sqlite3 "$out" "PRAGMA integrity_check;" | grep -qx ok || { echo "Backup rusak, dibatalkan" >&2; rm -f "$out"; exit 1; }
gzip -f "$out"
find backups -name 'finance-*.db.gz' -mtime +"$KEEP_DAYS" -delete
echo "Backup tersimpan: $APP_DIR/$out.gz ($(du -h "$out.gz" | cut -f1))"
