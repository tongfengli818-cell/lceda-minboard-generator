@echo off
rem Windows launcher. It starts the local service without installing software.
where pwsh.exe >nul 2>nul
if errorlevel 1 (
  echo PowerShell 7.2 or later is required.
  pause
  exit /b 2
)
pwsh.exe -NoLogo -NoProfile -File "%~dp0Start-MinBoard.ps1"
if errorlevel 1 (
  echo See README.md for first-time setup.
  pause
  exit /b 1
)
exit /b 0
