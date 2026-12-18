@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
    echo The CineAgent virtual environment is missing. See README.md for setup.
    pause
    exit /b 1
)
title CineAgent - ChatGPT
".venv\Scripts\python.exe" -m cineagent.channels.cli --chatgpt --session film-club
if errorlevel 1 pause
