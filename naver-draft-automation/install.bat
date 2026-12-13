@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==================================================
echo  네이버 블로그 임시저장 자동화 - 설치
echo ==================================================
echo.
where python >nul 2>nul
if errorlevel 1 (
    echo [오류] Python이 설치되어 있지 않습니다.
    echo https://www.python.org/downloads/ 에서 Python을 설치해 주세요.
    echo 설치할 때 "Add python.exe to PATH" 체크박스를 꼭 켜 주세요.
    pause
    exit /b 1
)
echo 필요한 패키지를 설치합니다. 잠시 기다려 주세요...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo [오류] 패키지 설치에 실패했습니다. 인터넷 연결을 확인해 주세요.
    pause
    exit /b 1
)
echo.
echo 예비 브라우저(Chromium)를 설치합니다. 평소에는 설치된 Chrome을 사용합니다.
python -m playwright install chromium
echo.
echo ==================================================
echo  설치 완료!
echo  다음 순서: login.bat 실행해서 네이버 로그인 1회
echo             그다음 test.bat 으로 테스트해 보세요.
echo ==================================================
pause
