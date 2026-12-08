@echo off
REM Menjalankan bot di Windows tanpa Docker.
cd /d %~dp0
if not exist .env (
  copy .env.example .env >nul
  echo Isi TELEGRAM_BOT_TOKEN di file .env lalu jalankan lagi.
  pause & exit /b 1
)
where tesseract >nul 2>nul
if errorlevel 1 (
  if exist "C:\Program Files\Tesseract-OCR\tesseract.exe" (
    set "PATH=%PATH%;C:\Program Files\Tesseract-OCR"
  ) else (
    echo Tesseract belum terpasang. Unduh dari https://github.com/UB-Mannheim/tesseract/wiki
    echo Saat instalasi centang bahasa "Indonesian".
    pause & exit /b 1
  )
)
if not exist .venv python -m venv .venv
call .venv\Scripts\activate
pip install -q -r requirements.txt
REM buka dashboard di browser beberapa detik setelah bot menyala
start "" /min cmd /c "timeout /t 8 >nul & start http://localhost:8080"
python -m bot.main
pause
