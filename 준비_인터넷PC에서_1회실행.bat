@echo off
title 공공 데이터 분석기 - 최초 준비
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo [오류] 파이썬이 설치되어 있지 않습니다.
  pause
  exit /b 1
)
python tools\prepare.py
pause
