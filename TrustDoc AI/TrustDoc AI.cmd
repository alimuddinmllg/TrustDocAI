@echo off
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
for %%I in ("%ROOT%\.venv\Scripts\python.exe") do set "PYTHON=%%~fI"
if not exist "%PYTHON%" (
  echo Python untuk TrustDoc AI tidak ditemukan.
  echo Periksa lingkungan .venv di folder repositori.
  exit /b 1
)
if /i "%~1"=="--check" (
  echo %ROOT%
  echo %PYTHON%
  exit /b 0
)
cd /d "%ROOT%" || exit /b 1
title TrustDoc AI
"%PYTHON%" -B -m ask_document
set "RC=%errorlevel%"
if not "%RC%"=="0" (
  echo TrustDoc AI tidak bisa berjalan atau berhenti karena masalah.
  echo Periksa pesan di atas sebelum mencoba lagi.
  pause
)
exit /b %RC%
