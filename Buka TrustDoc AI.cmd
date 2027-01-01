@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Lingkungan Python belum tersedia. Lihat MULAI.md.
  pause
  exit /b 1
)
title TrustDoc AI
".venv\Scripts\python.exe" -B -m ask_document
if errorlevel 1 pause
