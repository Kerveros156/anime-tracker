@echo off
setlocal
cd /d "%~dp0"

where node >nul 2>nul
if errorlevel 1 (
  echo.
  echo Node.js 18 or newer is required. Install it from https://nodejs.org and run start.bat again.
  echo.
  pause
  exit /b 1
)

node "scripts\start.mjs" %*
set "EXITCODE=%ERRORLEVEL%"
if not "%EXITCODE%"=="0" (
  echo.
  echo Anime Tracker exited with code %EXITCODE%.
  pause
)
endlocal & exit /b %EXITCODE%
