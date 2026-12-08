@echo off
REM Menghentikan bot yang berjalan di background.
cd /d "%~dp0"
if not exist "data\bot.pid" (
  echo Bot tidak sedang berjalan.
  pause
  exit /b 0
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$id = [int](Get-Content 'data\bot.pid' -TotalCount 1); $p = Get-Process -Id $id -ErrorAction SilentlyContinue; if ($p -and $p.ProcessName -like 'python*') { Stop-Process -Id $id -Force; Write-Host 'Bot dihentikan.' } else { Write-Host 'Bot tidak sedang berjalan.' }"
del "data\bot.pid" >nul 2>&1
pause
