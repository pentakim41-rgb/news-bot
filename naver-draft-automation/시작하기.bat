@echo off
cd /d "%~dp0"
powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -FilePath 'python' -ArgumentList 'gui.py' -WorkingDirectory '%CD%' -WindowStyle Hidden"