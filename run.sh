#!/usr/bin/env bash
# Menjalankan bot di Linux/macOS tanpa Docker.
set -e
cd "$(dirname "$0")"
if [ ! -f .env ]; then cp .env.example .env; echo "Isi TELEGRAM_BOT_TOKEN di file .env lalu jalankan lagi."; exit 1; fi
# OCR: layanan PaddleOCR di lingkungan Python terpisah, berjalan di latar belakang
[ -d .venv-ocr ] || python3 -m venv .venv-ocr
.venv-ocr/bin/pip install -q -r requirements-ocr.txt
PADDLE_PDX_EAGER_INIT=False PADDLE_PDX_CACHE_HOME="$PWD/data/paddleocr" .venv-ocr/bin/python -m bot.ocrsvc \
  > data/ocr.log 2>&1 &
OCR_PID=$!
trap 'kill $OCR_PID 2>/dev/null' EXIT
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
pip install -q -r requirements.txt
python -m bot.main
