# 처음 보는 CSV 6종 × 표준 분석 17가지 × 표현 2개 → tests/coverage_unseen.json
# 정답: 집계형은 손으로 쓴 정답 SQL, 통계 분석형은 고를 함수·변수 명세(spec). 해당 없는 분석은 넣지 않는다.
import json, sys
def jong(w):  # 받침 여부
    c = w[-1]
    if '가' <= c <= '힣': return (ord(c) - 0xAC00) % 28 != 0
    return c in '013678LMNR'
def wa(w): return w + ('과' if jong(w) else '와')
def ga(w): return w + ('이' if jong(w) else '가')
def eul(w): return w + ('을' if jong(w) else '를')
def eun(w): return w + ('은' if jong(w) else '는')
def ro(w): return w + ('으로' if jong(w) and not w.endswith('ㄹ') else '로')
Q = lambda s: '"' + s + '"'

D = [
  dict(t='병원진료', d1='진료과', d2='성별', b='재방문여부', m1='진료비', m2='대기시간', y='진료비', x=['연령', '대기시간'], date='진료일자',
       inc=('2025년', '2026년', "substr(\"진료일자\",1,4)='2025'", "substr(\"진료일자\",1,4)='2026'"), two='성별'),
  dict(t='학교급식', d1='학교급', d2='지역', b='지역', m1='잔반량', m2='만족도점수', y='만족도점수', x=['잔반량', '1식단가'], date='급식월',
       inc=('2025년', '2026년', "substr(\"급식월\",1,4)='2025'", "substr(\"급식월\",1,4)='2026'"), two=None),
  dict(t='대기질', d1='측정소', d2=None, b=None, m1='미세먼지', m2='초미세먼지', y='오존', x=['기온', '습도'], date='측정일자',
       inc=('2025년 1월', '2월', "substr(\"측정일자\",1,7)='2025-01'", "substr(\"측정일자\",1,7)='2025-02'"), two=None),
  dict(t='직원설문', d1='부서', d2='직급', b='이직의향', m1='연봉', m2='근속연수', y='연봉', x=['근속연수', '교육시간'], date=None, inc=None, two='성별'),
  dict(t='주택거래', d1='시군구', d2='주택유형', b='주택유형', m1='거래금액', m2='전용면적', y='거래금액', x=['전용면적', '건축년도'], date=None,
       inc=('2024년', '2025년', '"거래연도"=2024', '"거래연도"=2025'), two=None, year='거래연도'),
  dict(t='택시운행', d1='결제수단', d2='시간대', b='시간대', m1='요금', m2='운행거리', y='요금', x=['운행거리', '운행시간'], date='운행일자',
       inc=('2026년 1월', '2월', "substr(\"운행일자\",1,7)='2026-01'", "substr(\"운행일자\",1,7)='2026-02'"), two=None),
]
cases = []
def add(kind, t, q, mode, truth): cases.append([kind, t, q, mode, truth if isinstance(truth, str) else json.dumps(truth, ensure_ascii=False)])
for p in D:
    t, d1, d2, m1, m2 = p['t'], p['d1'], p['d2'], p['m1'], p['m2']
    T = Q(t)
    add('01 기초통계', t, '기초 통계 보여줘', 'contains', f'SELECT AVG({Q(m1)}) FROM {T}')
    add('01 기초통계', t, '데이터 요약 통계 알려줘', 'contains', f'SELECT AVG({Q(m2)}) FROM {T}')
    add('02 변수목록', t, '변수 목록 보여줘', 'contains', f"SELECT '{m1}', '{d1}'")
    add('02 변수목록', t, '어떤 항목들이 있어?', 'contains', f"SELECT '{m2}'")
    add('03 결측', t, '결측치 확인해줘', 'contains', f"SELECT '{m1}', COUNT(*) - COUNT({Q(m1)}) FROM {T}")
    add('03 결측', t, '빈 값이 있는 항목 알려줘', 'contains', f"SELECT '{m2}', COUNT(*) - COUNT({Q(m2)}) FROM {T}")
    add('04 빈도', t, f'{d1}별 건수', 'set', f'SELECT {Q(d1)}, COUNT(*) FROM {T} GROUP BY 1')
    add('04 빈도', t, f'{d1} 빈도', 'set', f'SELECT {Q(d1)}, COUNT(*) FROM {T} GROUP BY 1')
    add('05 분포', t, f'{m1} 분포', 'total', f'SELECT COUNT({Q(m1)}) FROM {T}')
    add('05 분포', t, f'{m1} 히스토그램 보여줘', 'total', f'SELECT COUNT({Q(m1)}) FROM {T}')
    if d2:
        add('06 교차표', t, f'{d1}별 {d2}별 건수', 'set', f'SELECT {Q(d1)}, {Q(d2)}, COUNT(*) FROM {T} GROUP BY 1, 2')
        add('06 교차표', t, f'{wa(d1)} {d2} 교차표', 'set', f'SELECT {Q(d1)}, {Q(d2)}, COUNT(*) FROM {T} GROUP BY 1, 2')
    add('07 그룹평균', t, f'{d1}별 평균 {m1}', 'set', f'SELECT {Q(d1)}, AVG({Q(m1)}) FROM {T} GROUP BY 1')
    add('07 그룹평균', t, f'{d1}별 {m1} 평균 비교', 'set', f'SELECT {Q(d1)}, AVG({Q(m1)}) FROM {T} GROUP BY 1')
    add('08 순위', t, f'평균 {ga(m1)} 가장 높은 {d1}', 'top1', f'SELECT {Q(d1)} FROM {T} GROUP BY 1 ORDER BY AVG({Q(m1)}) DESC LIMIT 1')
    add('08 순위', t, f'{d1}별 {m1} 합계 상위 3개', 'set', f'SELECT {Q(d1)}, SUM({Q(m1)}) FROM {T} GROUP BY 1 ORDER BY 2 DESC LIMIT 3')
    add('09 비중', t, f'{d1}별 건수 비중', 'set', f'SELECT {Q(d1)}, COUNT(*) * 1.0 / (SELECT COUNT(*) FROM {T}) FROM {T} GROUP BY 1')
    add('09 비중', t, f'{d1}별 구성비', 'set', f'SELECT {Q(d1)}, COUNT(*) * 1.0 / (SELECT COUNT(*) FROM {T}) FROM {T} GROUP BY 1')
    if p['date']:
        dc = Q(p['date'])
        add('10 추이', t, '월별 건수 추이', 'set', f'SELECT substr({dc},1,7), COUNT(*) FROM {T} GROUP BY 1')
        add('10 추이', t, f'월별 {m1} 합계', 'set', f'SELECT substr({dc},1,7), SUM({Q(m1)}) FROM {T} GROUP BY 1')
    elif p.get('year'):
        yc = Q(p['year'])
        add('10 추이', t, '연도별 건수 추이', 'set', f'SELECT {yc}, COUNT(*) FROM {T} GROUP BY 1')
        add('10 추이', t, f'연도별 평균 {m1}', 'set', f'SELECT {yc}, AVG({Q(m1)}) FROM {T} GROUP BY 1')
    if p['inc']:
        a, b, wa_, wb = p['inc']
        add('11 증감률', t, f'{a} 대비 {b} 건수 증감률', 'scalar', f'SELECT (SUM({wb}) - SUM({wa_})) * 1.0 / SUM({wa_}) FROM {T}')
        add('11 증감률', t, f'{a} 대비 {b} {m1} 합계 증감', 'scalar', f'SELECT SUM(CASE WHEN {wb} THEN {Q(m1)} END) - SUM(CASE WHEN {wa_} THEN {Q(m1)} END) FROM {T}')
    add('12 상관', t, f'{wa(m1)} {m2}의 상관계수', 'spec', {'fn': 'corr', 'cols': [m1, m2]})
    add('12 상관', t, f'{wa(m1)} {m2} 상관관계 분석해줘', 'spec', {'fn': 'corr', 'cols': [m1, m2]})
    add('13 이상치', t, f'{m1} 이상치', 'spec', {'fn': 'outliers', 'col': m1})
    add('13 이상치', t, f'{m1} 이상값 찾아줘', 'spec', {'fn': 'outliers', 'col': m1})
    add('14 표준편차·중앙값', t, f'{m1} 표준편차', 'spec', {'fn': 'describe', 'cols': [m1]})
    add('14 표준편차·중앙값', t, f'{d1}별 {m1} 중앙값', 'spec', {'fn': 'describe', 'cols': [m1], 'by': d1})
    add('15 그룹차이 검정', t, f'{d1}별 {m1} 차이가 유의한지 검정해줘', 'spec', {'fn': 'groupdiff', 'y': m1, 'by': d1})
    g2 = p['two'] or d1
    add('15 그룹차이 검정', t, f'{g2}에 따라 {m1} 평균에 차이가 있는지 검정', 'spec', {'fn': 'groupdiff', 'y': m1, 'by': g2})
    if p['b'] and p['b'] != d1:
        add('16 카이제곱', t, f'{wa(d1)} {p["b"]}의 카이제곱 검정', 'spec', {'fn': 'chi2', 'cols': [d1, p['b']]})
        add('16 카이제곱', t, f'{wa(d1)} {ga(p["b"])} 서로 관련 있는지 독립성 검정', 'spec', {'fn': 'chi2', 'cols': [d1, p['b']]})
    y, (x1, x2) = p['y'], p['x']
    add('17 회귀', t, f'{y}에 대한 {x1}, {x2} 회귀분석', 'spec', {'fn': 'regression', 'y': y, 'x': [x1, x2]})
    add('17 회귀', t, f'{ga(x1)} {y}에 미치는 영향 회귀분석', 'spec', {'fn': 'regression', 'y': y, 'x': [x1]})
json.dump(cases, open(sys.argv[1], 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
print(len(cases))
