@echo off
cd /d "%~dp0"
python -m sztrader.app
if errorlevel 1 pause
