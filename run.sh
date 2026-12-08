#!/usr/bin/env bash
# Menjalankan bot di Linux/macOS tanpa Docker.
set -e
cd "$(dirname "$0")"
if [ ! -f .env ]; then cp .env.example .env; echo "Isi TELEGRAM_BOT_TOKEN di file .env lalu jalankan lagi."; exit 1; fi
if ! command -v tesseract >/dev/null; then
  echo "Tesseract belum terpasang. Ubuntu/Debian: sudo apt install tesseract-ocr tesseract-ocr-ind"
  echo "macOS: brew install tesseract tesseract-lang"; exit 1
fi
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
pip install -q -r requirements.txt
python -m bot.main
