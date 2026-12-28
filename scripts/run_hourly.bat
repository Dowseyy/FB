@echo off
cd /d "%~dp0\.."
.\.venv\Scripts\python.exe scripts\fetch_hourly.py
