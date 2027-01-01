@echo off
title Tanya Dokumen
cd /d "%~dp0"
".venv\Scripts\python.exe" -B -m ask_document
if "%errorlevel%"=="0" exit /b 0
echo.
echo Tanya Dokumen tidak bisa berjalan atau berhenti karena masalah.
echo Tutup jendela ini, lalu coba buka lagi Tanya Dokumen.
echo.
pause
