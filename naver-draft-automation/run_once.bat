@echo off
chcp 65001 >nul
cd /d "%~dp0"
python naver_draft.py
if not "%~1"=="--scheduled" pause
