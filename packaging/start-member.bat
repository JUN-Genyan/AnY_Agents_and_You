@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8:replace
python -X utf8 -m bridge.member_ui
if errorlevel 1 pause
