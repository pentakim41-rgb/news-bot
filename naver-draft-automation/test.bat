@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 테스트 모드: 가장 최근 글 1개를 [테스트] 제목으로 처리합니다.
echo 발행 방식은 config.json의 publishDelayMinutes를 따릅니다.
echo (발행 방식을 골랐으면 테스트 글은 비공개로 발행됩니다)
echo.
python naver_draft.py --test
echo.
echo 네이버 블로그에서 [테스트] 글을 확인해 주세요.
echo 확인이 끝나면 그 [테스트] 글은 삭제해 주세요.
pause
