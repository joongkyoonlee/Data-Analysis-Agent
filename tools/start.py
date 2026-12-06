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
# 심층 분석(회귀·검정)용 scipy: 없으면 설치를 시도하고, 실패해도 분석기는 켠다(그 기능만 '답변 불가'로 안내)
try:
    import scipy  # noqa
except ImportError:
    cmd = [sys.executable, '-m', 'pip', 'install', '-q', 'scipy']
    if os.path.isdir('wheels'): cmd[4:4] = ['--no-index', '--find-links', 'wheels']
    if subprocess.run(cmd).returncode != 0:
        print('[안내] scipy를 설치하지 못했습니다. 회귀·검정 같은 통계 분석만 쓸 수 없고 나머지는 정상입니다.')
        print('       인터넷 PC에서 준비_인터넷PC에서_1회실행.bat 를 다시 실행해 wheels 폴더를 가져오세요.')
print('[2/2] 분석기 실행 - 잠시 후 브라우저가 열립니다. 종료하려면 이 창을 닫으세요.')
runpy.run_path(os.path.join(BASE, 'app.py'), run_name='__main__')
