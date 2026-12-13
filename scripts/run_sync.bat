@echo off
rem ASCII-only runner for the scheduled news sync (avoids codepage issues).
rem Registered as Windows Task "SZTU-News-Sync" every 3 hours.
setlocal
cd /d "%~dp0.."
set "PY=C:\Users\you\AppData\Local\Python\pythoncore-3.14-64\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" scripts\sync_local.py %*
exit /b %errorlevel%
