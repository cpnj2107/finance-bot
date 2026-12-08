"""Konfigurasi aplikasi dibaca dari environment / file .env."""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # dotenv opsional
    pass

BASE_DIR = Path(__file__).resolve().parent.parent

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
ALLOWED_USER_IDS = {
    int(x) for x in os.getenv("ALLOWED_USER_IDS", "").replace(" ", "").split(",") if x
}
DB_PATH = Path(os.getenv("DB_PATH", BASE_DIR / "data" / "finance.db"))
RECEIPT_DIR = Path(os.getenv("RECEIPT_DIR", BASE_DIR / "data" / "receipts"))
TIMEZONE = os.getenv("TIMEZONE", "Asia/Jakarta")
DAILY_REMINDER = os.getenv("DAILY_REMINDER", "21:00")
OCR_LANG = os.getenv("OCR_LANG", "ind+eng")

DB_PATH.parent.mkdir(parents=True, exist_ok=True)
RECEIPT_DIR.mkdir(parents=True, exist_ok=True)

# Dashboard web
WEB_ENABLED = os.getenv("WEB_ENABLED", "1").strip().lower() not in ("0", "false", "no", "off")
WEB_HOST = os.getenv("WEB_HOST", "127.0.0.1").strip() or "127.0.0.1"
WEB_PORT = int(os.getenv("WEB_PORT", "8080") or 8080)
WEB_PIN = os.getenv("WEB_PIN", "").strip()


def app_version() -> str:
    """Versi aplikasi: isi file VERSION + info build (commit Git) bila dipasang lewat auto-update."""
    ver = (BASE_DIR / "VERSION").read_text().strip() if (BASE_DIR / "VERSION").exists() else "dev"
    build = BASE_DIR / ".build"
    if build.exists():
        ver += " · " + build.read_text().strip().splitlines()[0][:60]
    return ver
