@echo off
chcp 65001 >nul
cd /d "%~dp0"
(
echo === where python ===
where python
echo === where pythonw ===
where pythonw
echo === where py ===
where py
echo === where pyw ===
where pyw
echo === python version ===
python --version
echo === gui 실행 시도 ===
python gui.py
echo 종료 코드: %errorlevel%
) > launch_log.txt 2>&1
notepad launch_log.txt
