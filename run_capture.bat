@echo off
chcp 65001 >nul
cd /d %~dp0
echo 검증 캡처 자동 실행 중입니다. 창을 닫지 마세요.
.venv\Scripts\python.exe -m evaluate.capture_steps --auto
echo.
echo 끝났습니다. 이 창은 닫아도 됩니다.
pause
