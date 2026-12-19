@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === نبرة ===
where python >nul 2>nul || (echo Python غير مثبت. ثبّته من python.org ثم شغّل الملف من جديد. & pause & exit /b)
where ffmpeg >nul 2>nul || (echo ffmpeg غير مثبت. نفّذ: winget install Gyan.FFmpeg ثم شغّل الملف من جديد. & pause & exit /b)
if not exist "%LOCALAPPDATA%\Programs\VoiceStudio\VoiceStudio.exe" (echo VoiceStudio غير مثبت. ثبّته أولاً ثم شغّل الملف من جديد. & pause & exit /b)
python -c "import requests, faster_whisper" 2>nul || (echo تثبيت المكتبات لأول مرة... & python -m pip install -q requests faster-whisper)
start "" http://127.0.0.1:5630
python -X utf8 server.py
pause
