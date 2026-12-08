@echo off
REM Membatalkan autostart (bot tidak lagi menyala otomatis saat Windows start).
set "ENTRY=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\FinanceBot.vbs"
if exist "%ENTRY%" (
  del "%ENTRY%"
  echo Autostart dihapus. Bot tidak akan menyala otomatis lagi.
) else (
  echo Autostart memang belum terpasang.
)
echo Bot yang sedang berjalan tetap aktif; matikan dengan hentikan_bot.bat bila perlu.
pause
