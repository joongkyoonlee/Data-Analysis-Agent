# -*- coding: utf-8 -*-
"""인터넷 PC에서 1회 실행: 폐쇄망 반입용 파이썬 설치파일(wheels)을 내려받는다. (AI 모델은 쓰지 않음)"""
import os, sys, subprocess

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

def main():
    print('[1/1] 실행용 파이썬 설치파일(wheels) 내려받기...')
    r = subprocess.run([sys.executable, '-m', 'pip', 'download', '-r', 'requirements.txt', '-d', 'wheels', '-q'])
    if r.returncode != 0:
        print('\n[오류] 설치파일 내려받기 실패. 이 화면을 캡처해 주세요.'); sys.exit(1)
    print('\n완료. 이제 run.bat 을 더블클릭하면 분석기가 열립니다.')
    print('폐쇄망 PC로 옮길 때는 이 폴더 전체(wheels 포함)를 복사하세요.')

if __name__ == '__main__':
    main()
