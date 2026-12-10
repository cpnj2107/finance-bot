@echo off
REM Menjalankan bot di Windows tanpa Docker.
cd /d %~dp0
if not exist .env (
  copy .env.example .env >nul
  echo Isi TELEGRAM_BOT_TOKEN di file .env lalu jalankan lagi.
  pause & exit /b 1
)
REM OCR: layanan PaddleOCR di lingkungan Python terpisah, berjalan di jendela latar belakang
if not exist .venv-ocr python -m venv .venv-ocr
.venv-ocr\Scripts\pip install -q -r requirements-ocr.txt
set PADDLE_PDX_EAGER_INIT=False
start "PaddleOCR" /min .venv-ocr\Scripts\python -m bot.ocrsvc
if not exist .venv python -m venv .venv
call .venv\Scripts\activate
pip install -q -r requirements.txt
REM buka dashboard di browser beberapa detik setelah bot menyala
start "" /min cmd /c "timeout /t 8 >nul & start http://localhost:8080"
python -m bot.main
pause
