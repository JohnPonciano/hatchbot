@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0atualizar.ps1" %*
set "DOT_UPDATE_EXIT=%ERRORLEVEL%"
echo.
pause
exit /b %DOT_UPDATE_EXIT%
