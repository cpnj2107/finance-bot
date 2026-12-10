"""Konfigurasi aplikasi dibaca dari environment / file .env."""
import os
import re
from pathlib import Path

# FINANCEBOT_ENV: file .env milik satu "instance" (bot tambahan di VPS, lihat `financebot tambah`).
# Hanya file itu yang dibaca, supaya pengaturan bot utama tidak ikut terbawa.
_ENV_FILE = os.getenv("FINANCEBOT_ENV", "").strip()
try:
    from dotenv import load_dotenv

    load_dotenv(_ENV_FILE) if _ENV_FILE else load_dotenv()
except ImportError:  # dotenv opsional
    pass

BASE_DIR = Path(__file__).resolve().parent.parent

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
ALLOWED_USER_ID_LIST: list[int] = []          # urutan dipertahankan: ID pertama = pemilik buku
for _x in os.getenv("ALLOWED_USER_IDS", "").replace(" ", "").split(","):
    if _x.isdigit() and int(_x) not in ALLOWED_USER_ID_LIST:
        ALLOWED_USER_ID_LIST.append(int(_x))
ALLOWED_USER_IDS = set(ALLOWED_USER_ID_LIST)
# Buku bersama: semua ID di ALLOWED_USER_IDS mencatat ke buku milik ID pertama (lihat bot/book.py)
# Pemilik dana: transfer/top-up ke nama atau nomor ini = PINDAH DANA (bukan pengeluaran).
# Format: OWN_PEOPLE=Nama Lengkap:08123456789,08xxx;Nama Kedua:08yyy   (isi lewat: sudo financebot pemilik)
OWN_PEOPLE: list[tuple[str, list[str]]] = []
for _entry in os.getenv("OWN_PEOPLE", "").split(";"):
    if not _entry.strip():
        continue
    _name, _, _phones = _entry.partition(":")
    _cores = []
    for _p in _phones.split(","):
        _d = re.sub(r"\D", "", _p)
        _d = _d[2:] if _d.startswith("62") else _d.lstrip("0")
        if len(_d) >= 8:
            _cores.append(_d)
    OWN_PEOPLE.append((re.sub(r"\s+", " ", _name).strip().upper(), _cores))
# Backup harian database ke Telegram admin bot (ID pertama di ALLOWED_USER_IDS)
BACKUP_TELEGRAM = os.getenv("BACKUP_TELEGRAM", "1").strip().lower() not in ("0", "false", "no", "off")
BACKUP_TELEGRAM_TIME = os.getenv("BACKUP_TELEGRAM_TIME", "03:00").strip() or "03:00"
SHARED_BOOK = os.getenv("SHARED_BOOK", "1").strip().lower() not in ("0", "false", "no", "off")
DB_PATH = Path(os.getenv("DB_PATH", BASE_DIR / "data" / "finance.db"))
RECEIPT_DIR = Path(os.getenv("RECEIPT_DIR", BASE_DIR / "data" / "receipts"))
TIMEZONE = os.getenv("TIMEZONE", "Asia/Jakarta")
DAILY_REMINDER = os.getenv("DAILY_REMINDER", "21:00")
OCR_LANG = os.getenv("OCR_LANG", "ind+eng")
# Mesin OCR foto: tesseract (bawaan) | paddle (PP-OCRv6, perlu `sudo financebot ocr-paddle`) | gabungan
# (PaddleOCR + Tesseract divoting). Bila layanan PaddleOCR mati, otomatis kembali ke Tesseract.
OCR_ENGINE = (os.getenv("OCR_ENGINE", "tesseract").strip().lower() or "tesseract")

DB_PATH.parent.mkdir(parents=True, exist_ok=True)
RECEIPT_DIR.mkdir(parents=True, exist_ok=True)

# Dashboard web
WEB_ENABLED = os.getenv("WEB_ENABLED", "1").strip().lower() not in ("0", "false", "no", "off")
WEB_HOST = os.getenv("WEB_HOST", "127.0.0.1").strip() or "127.0.0.1"
WEB_PORT = int(os.getenv("WEB_PORT", "8080") or 8080)
WEB_PIN = os.getenv("WEB_PIN", "").strip()  # usang: kini login memakai kode Telegram
# Aplikasi web publik (mis. https://keuangan.domain.id). Login selalu memakai kode dari bot Telegram.
WEB_PUBLIC_URL = os.getenv("WEB_PUBLIC_URL", "").strip().rstrip("/")
WEB_AUTH = os.getenv("WEB_AUTH", "telegram").strip().lower()   # telegram | off (off hanya untuk 127.0.0.1)
WEB_SESSION_DAYS = int(os.getenv("WEB_SESSION_DAYS", "30") or 30)
# Login dengan passcode (bila diisi, menggantikan kode Telegram). Simpan sebagai hash:
#   VPS: sudo financebot passcode    ·    WEB_PASSCODE (teks biasa) hanya untuk komputer sendiri
WEB_PASSCODE_HASH = os.getenv("WEB_PASSCODE_HASH", "").strip()
WEB_PASSCODE = os.getenv("WEB_PASSCODE", "").strip()
TELEGRAM_BASE_URL = os.getenv("TELEGRAM_BASE_URL", "").strip()
# Nama & warna aplikasi web (membedakan beberapa bot di layar utama HP)
WEB_APP_NAME = (os.getenv("WEB_APP_NAME", "").strip() or "Keuangan")[:30]
WEB_APP_COLOR = os.getenv("WEB_APP_COLOR", "").strip() or "#2370cd"
if not re.fullmatch(r"#[0-9a-fA-F]{6}", WEB_APP_COLOR):
    WEB_APP_COLOR = "#2370cd"


def app_version() -> str:
    """Versi aplikasi: isi file VERSION + info build (commit Git) bila dipasang lewat auto-update."""
    ver = (BASE_DIR / "VERSION").read_text().strip() if (BASE_DIR / "VERSION").exists() else "dev"
    build = BASE_DIR / ".build"
    if build.exists():
        ver += " · " + build.read_text().strip().splitlines()[0][:60]
    return ver
