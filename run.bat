@echo off
title 공공 데이터 분석기
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo [오류] 파이썬이 설치되어 있지 않습니다. 전산 담당자에게 Python 설치를 요청하세요.
  pause
  exit /b 1
)
python tools\start.py
pause
