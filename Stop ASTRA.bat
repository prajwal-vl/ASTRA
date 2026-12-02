@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\stop_astra.ps1" %*
set code=%errorlevel%
if not "%ASTRA_NO_PAUSE%"=="1" pause
exit /b %code%
