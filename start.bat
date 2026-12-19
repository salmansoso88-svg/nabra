@echo off
chcp 65001 >nul
cd /d "%~dp0"
title نبرة
echo === نبرة ===
set NEED_RERUN=0

where python >nul 2>nul
if errorlevel 1 (
  echo [1/4] تثبيت Python...
  winget install -e --id Python.Python.3.11 --accept-package-agreements --accept-source-agreements
  set NEED_RERUN=1
) else echo [1/4] Python موجود.

where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo [2/4] تثبيت ffmpeg...
  winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
  set NEED_RERUN=1
) else echo [2/4] ffmpeg موجود.

if exist "%LOCALAPPDATA%\Programs\VoiceStudio\VoiceStudio.exe" (
  echo [3/4] محرك الصوت موجود.
) else (
  set "SETUP="
  for %%F in ("%~dp0VoiceStudio*.exe" "%~dp0..\VoiceStudio*.exe" "%USERPROFILE%\Downloads\VoiceStudio*.exe") do if exist "%%~F" set "SETUP=%%~F"
  setlocal enabledelayedexpansion
  if defined SETUP (
    echo [3/4] تثبيت محرك الصوت من !SETUP! ...
    start /wait "" "!SETUP!" /S
  ) else (
    echo [3/4] مثبّت محرك الصوت غير موجود. حمّل ملف VoiceStudio من نفس صفحة التحميل وحطه بجانب هذا الملف أو في التنزيلات، ثم شغّل الملف من جديد.
    pause & exit /b
  )
  endlocal
)

if "%NEED_RERUN%"=="1" (
  echo.
  echo تم تثبيت برامج جديدة. اقفل هذه النافذة وشغّل الملف مرة ثانية.
  pause & exit /b
)

python -c "import requests, faster_whisper" 2>nul
if errorlevel 1 (
  echo [4/4] تثبيت المكتبات لأول مرة...
  python -m pip install -q requests faster-whisper
) else echo [4/4] المكتبات موجودة.

echo.
echo يفتح نبرة... لا تقفل هذه النافذة وأنت تستخدمها.
start "" http://127.0.0.1:5630
python -X utf8 server.py
pause
