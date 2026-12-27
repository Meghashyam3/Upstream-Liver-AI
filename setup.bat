@echo off
setlocal
cd /d "%~dp0" || exit /b 1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\bootstrap.ps1" %*
if errorlevel 1 (
  echo Setup failed. Check the messages above and run setup.bat again.
  if not defined UPSTREAM_NO_PAUSE pause
  exit /b 1
)
