@echo off
chcp 1251 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup-new-pc.ps1"
pause
