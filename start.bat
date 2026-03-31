@echo off
title Auto-Podcast Server
echo.
echo   ==========================================
echo    The Daily Byte - Auto-Podcast Server
echo   ==========================================
echo.

:: Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo  ERROR: Python is not installed or not on PATH.
    echo  Download from https://python.org
    pause
    exit /b 1
)

:: Install dependencies if needed
echo  Checking dependencies...
pip install -q feedparser requests beautifulsoup4 gTTS PyYAML flask >nul 2>&1

echo  Starting server...
echo  Open your browser to: http://localhost:5000
echo.
echo  Press Ctrl+C to stop.
echo.

python server.py

pause
