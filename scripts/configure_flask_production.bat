@echo off
setlocal
where py >nul 2>nul
if not errorlevel 1 (
  py -3 "%~dp0configure_flask_production.py"
) else (
  python "%~dp0configure_flask_production.py"
)
if errorlevel 1 exit /b %errorlevel%
