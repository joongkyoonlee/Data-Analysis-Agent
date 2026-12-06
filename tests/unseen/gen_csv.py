# 처음 보는 CSV 6종 생성(가상 데이터, 시드 고정). 결과는 tests/unseen/csv/ 에 커밋되어 있어 다시 만들 필요는 없다
import numpy as np, pandas as pd, os, datetime as dt
rng = np.random.default_rng(20261206)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'csv')
os.makedirs(OUT, exist_ok=True)
def days(n, start='2025-01-01', end='2026-11-30'):
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    return [(s + pd.Timedelta(days=int(d))).strftime('%Y-%m-%d') for d in rng.integers(0, (e - s).days + 1, n)]
def comma(x): return f"{int(round(x)):,}"

# 1 병원진료: cp949, 천 단위 쉼표 숫자
n = 420
dept = rng.choice(['내과', '외과', '소아과', '정형외과', '안과'], n, p=[.3, .15, .2, .2, .15])
age = rng.integers(1, 90, n)
wait = np.clip(rng.normal(25, 10, n) + (dept == '정형외과') * 12, 1, None).round()
fee = np.clip(15000 + age * 120 + wait * 80 + (dept == '외과') * 30000 + rng.normal(0, 6000, n), 3000, None)
fee[[5, 77, 300]] = [420000, 510000, 380000]   # 이상치
sat = np.clip(np.round(4.6 - wait / 25 + rng.normal(0, .6, n)), 1, 5).astype(int)
rev = np.where(rng.random(n) < np.where(dept == '정형외과', .6, .3), 'Y', 'N')
df = pd.DataFrame({'진료일자': days(n), '진료과': dept, '성별': rng.choice(['남', '여'], n), '연령': age,
                   '진료비': [comma(x) for x in fee], '대기시간': wait.astype(int), '재방문여부': rev, '만족도': sat})
df.to_csv(f'{OUT}/병원진료.csv', index=False, encoding='cp949')

# 2 학교급식: 제목 줄 2개 + 빈 줄 위에 머리글 (utf-8)
rows = []
schools = [('가람초', '초등학교', '동구'), ('나래초', '초등학교', '서구'), ('다온초', '초등학교', '남구'), ('라온중', '중학교', '북구'),
           ('마루중', '중학교', '동구'), ('바다중', '중학교', '중구'), ('사랑고', '고등학교', '서구'), ('아라고', '고등학교', '남구')]
for y, m in [(y, m) for y in (2025, 2026) for m in range(1, 13) if not (y == 2026 and m > 11)]:
    for nm, lv, rg in schools:
        ppl = int(rng.normal({'초등학교': 600, '중학교': 750, '고등학교': 900}[lv], 60))
        price = {'초등학교': 3900, '중학교': 4600, '고등학교': 5000}[lv] + (y - 2025) * 150
        waste = max(5, ppl * rng.normal(.06, .015))
        rows.append([nm, lv, rg, f'{y}-{m:02d}', ppl, round(waste, 1), price, round(float(np.clip(rng.normal(78 - waste / 20, 6), 40, 100)), 1)])
with open(f'{OUT}/학교급식.csv', 'w', encoding='utf-8-sig') as f:
    f.write('2025~2026 학교급식 운영 현황,,,,,,,\n(단위: 명, kg, 원),,,,,,,\n,,,,,,,\n')
    pd.DataFrame(rows, columns=['학교명', '학교급', '지역', '급식월', '급식인원', '잔반량', '1식단가', '만족도점수']).to_csv(f, index=False)

# 3 대기질: '-' 결측
n = 8 * 300
st = np.repeat(['중앙동', '신시가지', '공단', '항만', '대학로', '농업단지', '산림', '터미널'], 300)
d = pd.date_range('2025-01-01', periods=300, freq='D').strftime('%Y-%m-%d').tolist() * 8
temp = np.round(rng.normal(14, 9, n), 1)
pm10 = np.clip(rng.normal(40, 15, n) + (st == '공단') * 20 + (st == '산림') * -12, 3, None).round()
pm25 = np.clip(pm10 * .55 + rng.normal(0, 5, n), 1, None).round()
o3 = np.clip(0.02 + temp * 0.0012 + rng.normal(0, .006, n), .002, None).round(3)
hum = np.clip(rng.normal(60, 15, n), 10, 100).round()
pm10s = pm10.astype(int).astype(str).astype(object); pm10s[rng.random(n) < .05] = '-'
pm25s = pm25.astype(int).astype(str).astype(object); pm25s[rng.random(n) < .07] = '-'
pd.DataFrame({'측정일자': np.array(d), '측정소': st, '미세먼지': pm10s, '초미세먼지': pm25s, '오존': o3, '기온': temp, '습도': hum.astype(int)}).to_csv(f'{OUT}/대기질.csv', index=False, encoding='utf-8')

# 4 직원설문
n = 360
dept = rng.choice(['기획팀', '영업팀', '개발팀', '인사팀', '고객지원팀'], n)
grade = rng.choice(['사원', '대리', '과장', '차장', '부장'], n, p=[.35, .25, .2, .12, .08])
yrs = np.clip(np.array([{'사원': 2, '대리': 5, '과장': 9, '차장': 14, '부장': 19}[g] for g in grade]) + rng.normal(0, 2, n), 0, 35).round().astype(int)
sal = (3200 + yrs * 190 + rng.normal(0, 300, n)).round().astype(int)
js = np.clip(np.round(3.4 + (dept == '개발팀') * .4 - (dept == '고객지원팀') * .6 + rng.normal(0, .8, n)), 1, 5).astype(int)
com = np.clip(np.round(js * .6 + 1.2 + rng.normal(0, .7, n)), 1, 5).astype(int)
quit_ = np.where(rng.random(n) < np.clip(.65 - js * .12, .05, .9), '예', '아니오')
edu = np.clip(rng.normal(30, 12, n), 0, None).round().astype(int)
pd.DataFrame({'응답번호': np.arange(1, n + 1), '부서': dept, '직급': grade, '성별': rng.choice(['남', '여'], n), '근속연수': yrs, '연봉': sal,
              '업무만족도': js, '조직몰입': com, '이직의향': quit_, '교육시간': edu}).to_csv(f'{OUT}/직원설문.csv', index=False, encoding='cp949')

# 5 주택거래: 쉼표 금액(만원), 연도 컬럼
n = 500
yr = rng.integers(2021, 2026, n)
gu = rng.choice(['중구', '동구', '서구', '남구', '북구', '수성구'], n)
ty = rng.choice(['아파트', '연립다세대', '단독다가구'], n, p=[.6, .25, .15])
area = np.round(np.clip(rng.normal(84, 25, n), 20, 200), 2)
built = rng.integers(1985, 2024, n)
floor = np.where(ty == '아파트', rng.integers(1, 30, n), rng.integers(1, 5, n))
price = np.clip(area * (380 + (gu == '수성구') * 200) + (built - 1985) * 40 + (yr - 2021) * 900 + floor * 30 + rng.normal(0, 3500, n), 3000, None)
pd.DataFrame({'거래연도': yr, '시군구': gu, '주택유형': ty, '전용면적': area, '거래금액': [comma(x) for x in price], '건축년도': built, '층': floor}).to_csv(f'{OUT}/주택거래.csv', index=False, encoding='utf-8-sig')

# 6 택시운행
n = 600
pay = rng.choice(['카드', '현금', '앱결제'], n, p=[.55, .15, .3])
dist = np.round(np.clip(rng.gamma(2.2, 3.2, n), .5, None), 1)
mins = np.round(dist * 2.6 + rng.normal(4, 3, n)).clip(2).astype(int)
fare = (4800 + dist * 900 + mins * 60 + rng.normal(0, 600, n)).round(-1).astype(int)
hours = rng.choice(['새벽', '오전', '오후', '저녁', '심야'], n)
dd = days(n, '2026-01-01', '2026-11-30')
wd = [['월', '화', '수', '목', '금', '토', '일'][pd.Timestamp(x).dayofweek] for x in dd]
pd.DataFrame({'운행일자': dd, '요일': wd, '시간대': hours, '운행거리': dist, '운행시간': mins, '요금': fare, '결제수단': pay, '승객수': rng.integers(1, 5, n)}).to_csv(f'{OUT}/택시운행.csv', index=False, encoding='utf-8')
print(sorted(os.listdir(OUT)))
