# -*- coding: utf-8 -*-
"""run.bat 에서 호출: 필요한 라이브러리를 확인·설치한 뒤 분석기를 실행한다."""
import os, sys, subprocess, runpy

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE); sys.path.insert(0, BASE)

print('[1/2] 필요한 라이브러리 확인 중...')
try:
    import flask, pandas, openpyxl, docx, pptx, numpy  # noqa
except ImportError:
    cmd = [sys.executable, '-m', 'pip', 'install', '-q', '-r', 'requirements.txt']
    if os.path.isdir('wheels'): cmd[4:4] = ['--no-index', '--find-links', 'wheels']
    if subprocess.run(cmd).returncode != 0:
        print('[오류] 라이브러리 설치 실패. 전산 담당자에게 문의하세요.'); sys.exit(1)
print('[2/2] 분석기 실행 - 잠시 후 브라우저가 열립니다. 종료하려면 이 창을 닫으세요.')
runpy.run_path(os.path.join(BASE, 'app.py'), run_name='__main__')
