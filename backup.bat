@echo off
setlocal
cd /d "%~dp0"

where node >nul 2>nul
if errorlevel 1 (
  echo Node.js 18 or newer is required. Install it from https://nodejs.org and run backup.bat again.
  pause
  exit /b 1
)

node "scripts\github-backup.mjs" --strict %*
set "EXITCODE=%ERRORLEVEL%"
if not "%EXITCODE%"=="0" (
  echo.
  echo Backup failed. Your files are safe locally — fix the issue above and run backup.bat again.
  pause
)
endlocal & exit /b %EXITCODE%
