@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 30분마다 자동으로 실행되도록 Windows 작업 스케줄러에 등록합니다.
schtasks /Create /TN "NaverDraftAuto" /TR "\"%~dp0run_once.bat\" --scheduled" /SC MINUTE /MO 30 /F
if errorlevel 1 (
    echo [오류] 등록에 실패했습니다. 이 파일을 마우스 오른쪽 버튼으로 눌러
    echo "관리자 권한으로 실행"을 선택해 다시 시도해 보세요.
) else (
    echo.
    echo 등록 완료! PC가 켜져 있고 로그인되어 있으면 30분마다 확인합니다.
    echo 오늘 글이 없으면 아무 창도 뜨지 않고 조용히 종료합니다.
    echo 해제하려면 unregister_schedule.bat 을 실행하세요.
)
pause
