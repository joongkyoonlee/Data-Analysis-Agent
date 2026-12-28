# -*- coding: utf-8 -*-
"""
회차(round) 생성기: python tests/rounds/gen_round.py <회차번호>
  → tests/rounds/rNN/csv/*.csv        가상 데이터(도메인 8종, 회차마다 컬럼 이름·값이 다름, 시드 고정 → 재현 가능)
  → tests/rounds/rNN/dev.json         수정용 문항(실패를 보고 엔진·사전을 고쳐도 되는 세트)
  → tests/rounds/rNN/holdout.json     보류 문항(절대 보고 고치지 않음. 실제 실력 측정용)
  → tests/rounds/rNN/meta.json        회차 구성(도메인별로 고른 표·컬럼 이름)
문항 형식은 tests/*.json 과 같다: [분류, 표, 질문, 채점방식, 정답SQL]. 분류 = '유형코드 유형이름'.
같은 회차 번호로 다시 돌리면 같은 파일이 나온다(시드 = 20261206 + 회차).
"""
import json, os, re, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from catalog import DOMAINS, TYPES

HOLDOUT_RATE = 0.3
PH_PER_TYPE = 2            # 도메인×유형마다 뽑을 표현 수

def jong(w):
    c = str(w)[-1]
    if '가' <= c <= '힣': return (ord(c) - 0xAC00) % 28 != 0
    return c in '0136789LMNR'   # 영, 일, 삼, 육, 칠, 팔, 구 / 엘·엠·엔·알
def josa(w, j):
    pair = {'이': ('이', '가'), '가': ('이', '가'), '을': ('을', '를'), '를': ('을', '를'), '은': ('은', '는'), '는': ('은', '는'), '과': ('과', '와'), '와': ('과', '와')}[j]
    return f'{w}{pair[0] if jong(w) else pair[1]}'
Q = lambda s: '"' + s.replace('"', '""') + '"'

SUR = list('김이박최정강조윤장임한오서신권황안송류전홍고문양손배백허유남심노하곽성차주우구민진나지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용')
GIV = ['민준', '서연', '지훈', '하은', '도윤', '지우', '현우', '수빈', '예준', '지민', '준서', '서윤', '건우', '채원', '우진', '지아', '선우', '다은', '유준', '소율',
       '은우', '하윤', '정우', '예린', '시우', '나연', '승민', '수아', '재원', '유나', '태윤', '가은', '동현', '세아', '민재', '하린', '성민', '윤서', '영호', '미경']
ORG = ['한빛', '동해', '새솔', '푸른', '대한', '미래', '가람', '누리', '세움', '온누리', '청솔', '바른', '다온', '하늘', '태양', '보람', '새길', '한결', '든든', '우리']
ORG2 = ['건설', '엔지니어링', '산업', '기술', '정보통신', '환경', '종합건설', '컨설팅', '전기', '테크']

def pick(rng, xs): return xs[int(rng.integers(len(xs)))]

def make_ids(rng, colname, n):
    ids = set()
    while len(ids) < n:
        if colname == '주민등록번호':
            y, m, d = rng.integers(30, 99), rng.integers(1, 13), rng.integers(1, 29)
            v = f'{y:02d}{m:02d}{d:02d}-{int(rng.integers(1, 3))}{int(rng.integers(0, 10**6)):06d}'
        elif colname == '사업자등록번호':
            v = f'{int(rng.integers(100, 900))}-{int(rng.integers(10, 99))}-{int(rng.integers(10000, 99999))}'
        elif colname == '사번':
            v = int(rng.integers(2010000, 2026999))          # 숫자로만 된 사번 → 업로드 때 숫자 열로 읽힘(함정)
        else:
            pre = {'직원번호': 'E', '공무원번호': 'G', '수급자번호': 'R', '대상자ID': 'T', '민원인ID': 'C', '신청인번호': 'A', '고객ID': 'CU',
                   '직원ID': 'EM', '회원번호': 'M', '회원ID': 'U', '이용자번호': 'P', '교육생ID': 'S', '업체코드': 'V', '거래처코드': 'B',
                   '이용자ID': 'L', '대출자번호': 'D'}.get(colname, 'X')
            v = f'{pre}{int(rng.integers(1, 10**5)):05d}'
        ids.add(v)
    return sorted(ids, key=str)

def make_names(rng, n, kind):
    out = set()
    while len(out) < n:
        out.add(pick(rng, ORG) + pick(rng, ORG2) if kind == 'org' else pick(rng, SUR) + pick(rng, GIV))
    out = sorted(out); rng.shuffle(out)   # set 순서는 실행마다 달라지므로 정렬 후 시드로 섞음(재현성)
    return out   # 이름은 서로 다르게(동명이인 없음) → 이름으로 묶든 번호로 묶든 같은 답

def measure(rng, kind, lo, hi, n):
    if kind == 'money':    return (np.round(rng.lognormal(np.log((lo * hi) ** .5), .7, n) / 10) * 10).clip(lo, hi).astype(int)
    if kind == 'bigmoney': return (np.round(rng.lognormal(np.log((lo * hi) ** .5), 1.0, n) / 1000) * 1000).clip(lo, hi).astype(int)
    if kind == 'score5':   return rng.integers(lo, hi + 1, n)
    if kind == 'score100': return np.round(rng.normal(78, 10, n)).clip(lo, hi).astype(int)
    if kind == 'days0':    return np.where(rng.random(n) < .7, 0, rng.integers(1, hi + 1, n))
    return rng.integers(lo, hi + 1, n)           # small, days, hours, minutes, age

PERSON_FIXED = {'부서', '읍면동', '연령대', '직급'}   # 사람마다 하나로 정해진 속성

def build_domain(rng, D, r):
    t = pick(rng, D['tables'])
    cols = dict(date=pick(rng, D['date']), pid=pick(rng, D['pid']), pname=pick(rng, D['pname']), pnoun=pick(rng, D['pnoun']),
                item=pick(rng, D['item']), g1=D['g1'][0], g2=D['g2'][0], m1=pick(rng, D['m1'][1]), m2=pick(rng, D['m2'][1]))
    if cols['pnoun'] == cols['pid']: cols['pnoun'] = D['pnoun'][0]
    nP, n = D['n_person'], D['n_rows']
    ids = make_ids(rng, cols['pid'], nP)
    names = make_names(rng, nP, D['kind'])
    if r >= 2 and cols['pname'] and D['kind'] == 'person':     # 2회차부터: 동명이인 약 10% (이름으로 묶으면 두 사람이 합쳐짐 → 식별번호로 묶어야 정답)
        for i in rng.choice(nP, nP // 10, replace=False): names[i] = names[(i + 1) % nP]
    act = rng.pareto(1.5, nP) + 1; act /= act.sum()                  # 사람마다 건수가 고르지 않게
    who = rng.choice(nP, n, p=act)
    fixed = {g: rng.integers(len(D[g][1]), size=nP) for g in ('g1', 'g2') if D[g][0] in PERSON_FIXED}
    def gcol(g): return [D[g][1][fixed[g][i]] for i in who] if g in fixed else [pick(rng, D[g][1]) for _ in range(n)]
    s, e = pd.Timestamp('2025-01-01'), pd.Timestamp('2026-11-30')
    dates = sorted((s + pd.Timedelta(days=int(d))).strftime('%Y-%m-%d') for d in rng.integers(0, (e - s).days + 1, n))
    items = [f'{D["key"]} 사업{k}' if D['key'] != '도서대출' else f'{k}분관' for k in range(1, int(rng.integers(5, 13)) + 1)]
    m2v = measure(rng, D['m2'][2], D['m2'][3], D['m2'][4], nP if D['m2'][2] == 'age' else n)
    df = {cols['date']: dates, cols['pid']: [ids[i] for i in who]}
    if cols['pname']: df[cols['pname']] = [names[i] for i in who]
    df[cols['g1']] = gcol('g1'); df[cols['g2']] = gcol('g2')
    df[cols['item']] = [pick(rng, items) for _ in range(n)]
    df[cols['m1']] = measure(rng, D['m1'][2], D['m1'][3], D['m1'][4], n)
    df[cols['m2']] = [m2v[i] for i in who] if D['m2'][2] == 'age' else m2v
    frame = pd.DataFrame(df)
    if D['g1'][0] == D['g2'][0]: raise ValueError('g1==g2')
    return t, cols, frame

def fill(ph, D, cols, x, ext=None):
    rep = {'P': cols['pnoun'], 'PID': cols['pid'], 'M1': cols['m1'], 'M2': cols['m2'], 'G1': cols['g1'], 'G2': cols['g2'],
           'ITEM': cols['item'], 'EV': D['ev'], 'Y1': '2025년', 'Y2': '2026년', 'X': f'{x}', 'XM': f'{x // 10000}', 'T': cols['table'], **(ext or {})}
    def sub(m):
        k, j = m.group(1), m.group(2)
        w = rep[k]
        return josa(w, j) if j else w
    return re.sub(r'\{([A-Z0-9]+?)(이|가|을|를|은|는|과|와)?\}', sub, ph)

def truth_sql(T, ph, cols, x, ext=None):
    tr = T['truth']
    if isinstance(tr, dict):
        tr = next(v for k, v in tr.items() if k and k in ph) if any(k and k in ph for k in tr) else tr['']
    f = {'t': Q(cols['table']), 'id': Q(cols['pid']), 'm1': Q(cols['m1']), 'm2': Q(cols['m2']), 'g1': Q(cols['g1']), 'g2': Q(cols['g2']),
         'item': Q(cols['item']), 'd': Q(cols['date']), 'y1': '2025', 'y2': '2026', 'x': str(x), **(ext or {})}
    return re.sub(r'\{(\w+)\}', lambda m: f[m.group(1)], tr)

def main(r):
    rng = np.random.default_rng(20261206 + r)
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), f'r{r:02d}')
    os.makedirs(os.path.join(out, 'csv'), exist_ok=True)
    for f in os.listdir(os.path.join(out, 'csv')):          # 예전에 만든 CSV가 남지 않게(표 구성이 바뀌었을 수 있음)
        if f.endswith('.csv'): os.remove(os.path.join(out, 'csv', f))
    dev, hold, meta = [], [], []
    # 이전 회차의 수정용 질문(같은 글자)은 이미 본 것 → 이번 회차 보류 세트에 넣지 않는다(보류 = 처음 보는 질문만)
    here = os.path.dirname(os.path.abspath(__file__))
    seen = set()
    for k in range(1, r):
        f = os.path.join(here, f'r{k:02d}', 'dev.json')
        if os.path.exists(f): seen |= {c[2] for c in json.load(open(f, encoding='utf-8'))}
    for D in DOMAINS:
        t, cols, frame = build_domain(rng, D, r)
        cols['table'] = t
        frame.to_csv(os.path.join(out, 'csv', f'{t}.csv'), index=False, encoding='utf-8-sig')
        x = int(np.round(np.quantile(frame[cols['m1']], .75), -int(max(0, len(str(int(frame[cols['m1']].max()))) - 2))))
        meta.append({'domain': D['key'], 'kind': D['kind'], **cols, 'rows': len(frame), 'persons': int(frame[cols['pid']].nunique()), 'x': x})
        ext_f, ext_t = {}, {}
        if r >= 4:   # 4회차부터: 범주 값 하나(V1)와 사람별 합계 기준값(XS, 사람별 합계의 중앙값을 유효숫자 2자리로)
            ps = frame.groupby(cols['pid'])[cols['m1']].sum().median()
            xs = int(float(f'{ps:.2g}'))
            v1 = D['g1'][1][0]
            ext_f = {'V1': v1, 'XS': str(xs)}; ext_t = {'v1': v1, 'xs': str(xs)}
            meta[-1].update({'v1': v1, 'xs': xs})
        for T in TYPES:
            if T.get('since', 1) > r: continue                                            # 이 회차 이후에 추가된 유형
            if T.get('money_only') and not (D['m1'][2] == 'money' and x % 10000 == 0 and x < 10**8): continue
            if T.get('big_only') and D['m1'][2] != 'bigmoney': continue                 # 억 단위 표현은 큰 금액 표에서만
            if T['code'] == 'G12' and D['m1'][2] not in ('money', 'bigmoney'): continue   # 값 범위가 좁으면 최댓값 동률 → 정답이 하나로 안 정해짐
            phs = T.get('ph_org') if D['kind'] == 'org' and T.get('ph_org') else T['ph']
            phs = phs + [p for k, v in sorted(T.get('ph_more', {}).items()) if k <= r for p in v]   # 회차별로 늘린 표현
            if D['kind'] == 'org': phs = [p for p in phs if not re.search(r'(사람|개인|인원|몇 명|1인당|인당)' + ('|명당|1인' if r >= 3 else ''), p)]   # 3회차부터 '업체 한 명당'처럼 어색한 표현도 뺌
            if not phs: continue
            chosen = [phs[i] for i in sorted(rng.choice(len(phs), min(PH_PER_TYPE, len(phs)), replace=False))]
            for ph in chosen:
                q = fill(ph, D, cols, x, ext_f)
                case = [f"{T['code']} {T['name']}", t, q, T['mode'], truth_sql(T, ph, cols, x, ext_t)]
                to_hold = rng.random() < HOLDOUT_RATE      # 난수는 항상 뽑아 시드 흐름을 고정(재현성)
                (hold if to_hold and q not in seen else dev).append(case)
    for f, v in (('dev.json', dev), ('holdout.json', hold), ('meta.json', meta)):
        json.dump(v, open(os.path.join(out, f), 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
    print(f'r{r:02d}: 표 {len(meta)}개 · 수정용 {len(dev)}문항 · 보류 {len(hold)}문항 → {out}')

if __name__ == '__main__':
    main(int(sys.argv[1]))
