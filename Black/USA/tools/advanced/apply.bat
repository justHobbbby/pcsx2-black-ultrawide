@echo off
setlocal
cd /d "%~dp0.."
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\windows\fov-win.ps1" -NoLive -ApplyFromConfig
set "RC=%ERRORLEVEL%"
echo.
pause
endlocal & exit /b %RC%
