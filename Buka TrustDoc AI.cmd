@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Lingkungan Python belum tersedia. Lihat MULAI.md.
  pause
  exit /b 1
)
title TrustDoc AI
set "TRUSTDOC_LOCAL_BACKEND=basalt"
set "TRUSTDOC_BASALT_PORT=8081"
set "TRUSTDOC_BASALT_MODEL=qwen4"
".venv\Scripts\python.exe" -B -m ask_document
if errorlevel 1 pause
