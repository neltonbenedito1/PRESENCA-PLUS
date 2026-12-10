@echo off
setlocal
cd /d "%~dp0"
call .venv\Scripts\activate.bat
set ENABLE_LATE_SCHEDULER=0
python late_scheduler.py
