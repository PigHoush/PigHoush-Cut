@echo off
chcp 65001 >nul
cd /d "%~dp0"
"%~dp0runtime\editor-python\Scripts\python.exe" -m app.main
pause
