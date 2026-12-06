# -*- coding: utf-8 -*-
"""사람 단위 집계 시험용 가상 CSV(실존 인물·번호 아님). python tests/unseen/gen_person_csv.py → tests/unseen/csv/사람_*.csv"""
import csv, os, random
HERE = os.path.dirname(os.path.abspath(__file__)); OUT = os.path.join(HERE, 'csv')
random.seed(20261206)
NAMES = ['김민수', '이영희', '박철수', '최지훈', '정수진', '강동원', '조은비', '윤서준', '장하늘', '임도윤']
def day(): return f'2025-{random.randint(1, 12):02d}-{random.randint(1, 28):02d}'
def write(name, head, rows):
    with open(os.path.join(OUT, name), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f); w.writerow(head); w.writerows(rows)
# 1) 집행자 한 명(이름 열) — 사용자가 올린 표와 같은 모양
write('사람_집행내역.csv', ['집행일자', '부서', '집행자', '사업명', '예산금액', '실제집행금액'],
      [[day(), random.choice(['총무과', '재무과', '복지과']), random.choice(NAMES), random.choice(['청사관리', '복지지원', '홍보']), random.randint(50, 900) * 10000, random.randint(10, 800) * 10000] for _ in range(400)])
# 2) 고객ID + 등급(무리 항목) — '고객별'은 등급이 아니라 고객ID
write('사람_고객구매.csv', ['구매일자', '고객ID', '고객등급', '상품분류', '구매금액'],
      [[day(), f'C{random.randint(1, 60):04d}', random.choice(['일반', '우수', 'VIP']), random.choice(['식품', '의류', '가전']), random.randint(1, 300) * 1000] for _ in range(500)])
# 3) 주민등록번호 모양(가짜) — 결과 표에서 가려야 함
ids = [f'{random.randint(40, 99)}{random.randint(1, 12):02d}{random.randint(1, 28):02d}-{random.randint(1, 2)}{random.randint(100000, 999999)}' for _ in range(50)]
write('사람_복지수급.csv', ['지급일자', '주민번호', '읍면동', '지급액'], [[day(), random.choice(ids), random.choice(['중앙동', '남산동', '신평동']), random.randint(10, 90) * 10000] for _ in range(300)])
# 4) 사람 항목이 둘(담당자·작성자) — '사람별'은 어느 쪽인지 몰라 답변불가
write('사람_결재.csv', ['결재일자', '부서', '담당자', '작성자', '금액'], [[day(), random.choice(['총무과', '재무과']), random.choice(NAMES), random.choice(NAMES), random.randint(1, 500) * 10000] for _ in range(300)])
# 5) 직원번호+이름 한 쌍 — 번호로 묶고 이름은 함께 표시
emp = {f'E{n:03d}': random.choice(NAMES) for n in range(1, 41)}
write('사람_교육이수.csv', ['교육일자', '직원번호', '이름', '과정분류', '교육시간'], [[day(), e, emp[e], random.choice(['직무', '법정', '리더십']), random.randint(1, 16)] for e in (random.choice(list(emp)) for _ in range(350))])
print('ok')
