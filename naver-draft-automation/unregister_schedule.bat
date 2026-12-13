@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 자동 실행 등록을 해제합니다.
schtasks /Delete /TN "NaverDraftAuto" /F
if errorlevel 1 (
    echo 등록된 작업이 없거나 해제에 실패했습니다.
) else (
    echo 해제 완료! 더 이상 자동으로 실행되지 않습니다.
)
pause
