@echo off
REM Mendaftarkan bot agar otomatis berjalan di background setiap Windows menyala.
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Library belum terpasang. Jalankan run.bat sekali dulu, tutup, lalu jalankan file ini lagi.
  pause
  exit /b 1
)
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "ENTRY=%STARTUP%\FinanceBot.vbs"
> "%ENTRY%" echo ' Autostart Finance Bot - dibuat oleh pasang_autostart.bat
>> "%ENTRY%" echo CreateObject("WScript.Shell").Run "wscript.exe ""%~dp0jalankan_background.vbs""", 0, False
echo.
echo [OK] Autostart terpasang. Bot akan berjalan otomatis di background setiap komputer menyala.
echo      Lokasi: %ENTRY%
echo.
echo Pastikan jendela run.bat yang lama sudah DITUTUP sebelum lanjut.
choice /C YN /M "Jalankan bot di background sekarang"
if errorlevel 2 goto selesai
wscript.exe "%~dp0jalankan_background.vbs"
echo Menunggu bot menyala...
timeout /t 10 /nobreak >nul
start "" http://localhost:8080
echo Bot berjalan di background. Cek di Telegram atau dashboard http://localhost:8080
:selesai
echo.
echo - Matikan bot      : hentikan_bot.bat
echo - Batalkan autostart: hapus_autostart.bat
echo - Lihat log        : buka data\bot.log
pause
