"""
통계 분석 함수(analysis.py) 시험: 서버 결과를 '교과서 공식으로 따로 계산한 값'과 맞춰 본다.
  python tests/analysis_test.py            (scipy·numpy·pandas 필요)
서버 함수는 scipy를 쓰고, 여기 정답은 numpy로 공식을 직접 계산한다(같은 라이브러리 호출로 정답을 만들지 않음).
"""
import math, os, sys
import numpy as np
import pandas as pd
from scipy import stats as S   # 분포의 꼬리확률(p값)만 사용

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import analysis as A

R = np.random.default_rng(7)
results = []
def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
def close(a, b, tol=1e-4):
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol * max(1.0, abs(float(b)))

# ── 가상 자료 ──
n = 240
g3 = R.choice(['가', '나', '다'], n)
g2 = R.choice(['남', '여'], n)
x1 = R.normal(50, 10, n)
x2 = R.normal(20, 5, n)
y = 2 + 3 * x1 - 1.5 * x2 + (g3 == '다') * 8 + R.normal(0, 6, n)
cat2 = np.where(R.random(n) < np.where(g3 == '가', .7, .3), 'Y', 'N')
df = pd.DataFrame({'y': y, 'x1': x1, 'x2': x2, 'g3': g3, 'g2': g2, 'c2': cat2})
df.loc[[3, 50], 'x1'] = np.nan
df.loc[[10, 11, 12], 'y'] = [400, 420, -300]   # 이상치

# 1. 기술통계
r = A.run('describe', {'cols': ['x1']}, df)
v = df['x1'].dropna().values
row = r['rows'][0]
check('기술통계 평균', close(row['평균'], v.mean()))
check('기술통계 표준편차(n-1)', close(row['표준편차'], math.sqrt(((v - v.mean()) ** 2).sum() / (len(v) - 1))))
sv = np.sort(v); med = (sv[len(sv) // 2 - 1] + sv[len(sv) // 2]) / 2 if len(sv) % 2 == 0 else sv[len(sv) // 2]
check('기술통계 중앙값', close(row['중앙값'], med))
check('기술통계 빈 값', row['빈 값'] == 2 and row['건수'] == n - 2)
r = A.run('describe', {'cols': ['y'], 'by': 'g3'}, df)
for lv in ['가', '나', '다']:
    rr = [x for x in r['rows'] if x.get('g3') == lv][0]
    check(f'그룹 기술통계 평균({lv})', close(rr['평균'], df.loc[df.g3 == lv, 'y'].mean()))

# 2. 이상치 (사분위범위 1.5배)
q1, q3 = np.percentile(df['y'], [25, 75]); lo, hi = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
k = int(((df['y'] < lo) | (df['y'] > hi)).sum())
r = A.run('outliers', {'col': 'y'}, df)
check('이상치 건수', len([x for x in r['rows'] if x['판정'] in ('높음', '낮음')]) == k, f"{k}")
check('이상치에 심은 값 포함', {400.0, 420.0, -300.0} <= {float(x['y']) for x in r['rows']})
r = A.run('outliers', {'cols': ['y', 'x1']}, df)
check('이상치 요약(여러 항목)', [x for x in r['rows'] if x['항목'] == 'y'][0]['이상치 건수'] == k)

# 3. 상관
m = df[['x1', 'y']].dropna(); a, b = m['x1'].values, m['y'].values
rr = ((a - a.mean()) * (b - b.mean())).sum() / math.sqrt(((a - a.mean()) ** 2).sum() * ((b - b.mean()) ** 2).sum())
t = rr * math.sqrt((len(a) - 2) / (1 - rr ** 2)); pr = 2 * S.t.sf(abs(t), len(a) - 2)
ra, rb = pd.Series(a).rank().values, pd.Series(b).rank().values
rho = np.corrcoef(ra, rb)[0, 1]
r = A.run('corr', {'cols': ['x1', 'y']}, df)
row = r['rows'][0]
check('피어슨 r', close(row['피어슨 r'], rr))
check('피어슨 p값', close(row['p값'], pr, 1e-3))
check('스피어만 ρ', close(row['스피어만 ρ'], rho))
check('상관 건수(쌍별 결측 제외)', row['건수'] == len(a))
r = A.run('corr', {'cols': ['x1', 'x2', 'y']}, df)
check('상관 여러 쌍 = 3쌍', len(r['rows']) == 3)
r = A.run('corr', {'cols': ['y', 'x1', 'x2'], 'target': 'y'}, df)
check('상관 기준 항목 = 2쌍', len(r['rows']) == 2 and all(x['항목1'] == 'y' for x in r['rows']))

# 4. 그룹 차이: 웰치 t (공식 직접)
d = df.dropna(subset=['y'])
a, b = d.loc[d.g2 == '남', 'y'].values, d.loc[d.g2 == '여', 'y'].values
va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
t = (a.mean() - b.mean()) / math.sqrt(va + vb); dfw = (va + vb) ** 2 / (va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1))
pw = 2 * S.t.sf(abs(t), dfw)
r = A.run('groupdiff', {'y': 'y', 'by': 'g2'}, df)
res = [x for x in r['rows'] if x['g2'] == '[검정 결과]'][0]
check('웰치 t 통계량', close(res['통계량'], t))
check('웰치 t p값', close(res['p값'], pw, 1e-3))
# ANOVA (공식 직접)
groups = [d.loc[d.g3 == lv, 'y'].values for lv in ['가', '나', '다']]
allv = np.concatenate(groups); gm = allv.mean()
ssb = sum(len(x) * (x.mean() - gm) ** 2 for x in groups); ssw = sum(((x - x.mean()) ** 2).sum() for x in groups)
F = (ssb / 2) / (ssw / (len(allv) - 3)); pf = S.f.sf(F, 2, len(allv) - 3)
r = A.run('groupdiff', {'y': 'y', 'by': 'g3'}, df)
res = [x for x in r['rows'] if x['g3'] == '[검정 결과]'][0]
check('분산분석 F', close(res['통계량'], F))
check('분산분석 p값', close(res['p값'], pf, 1e-3))
check('분산분석 요약에 에타제곱', any('에타제곱' in s for s in r['summary']))

# 5. 카이제곱 (공식 직접)
tab = pd.crosstab(df.g3, df.c2).values.astype(float)
E = tab.sum(1, keepdims=True) * tab.sum(0, keepdims=True) / tab.sum()
chi = ((tab - E) ** 2 / E).sum(); dof = (tab.shape[0] - 1) * (tab.shape[1] - 1); pc = S.chi2.sf(chi, dof)
r = A.run('chi2', {'cols': ['g3', 'c2']}, df)
check('카이제곱 통계량', any(f"카이제곱 = {round(chi, 3)}" in s for s in r['summary']), r['summary'][0])
check('카이제곱 교차표 합계', r['rows'][-1]['합계'] == n)
V = math.sqrt(chi / (tab.sum() * (min(tab.shape) - 1)))
check('크래머 V', any(f"V) = {round(V, 3)}" in s for s in r['summary']))
check('카이제곱 유의(심은 관련)', pc < 0.05 and any('관련이 있다' in s for s in r['summary']))

# 6. 회귀 (정규방정식 직접)
dd = df[['y', 'x1', 'x2']].dropna()
dd = dd[~dd.index.isin([10, 11, 12])]
X = np.column_stack([np.ones(len(dd)), dd.x1, dd.x2]); Y = dd.y.values
beta = np.linalg.solve(X.T @ X, X.T @ Y)
res_ = Y - X @ beta; s2 = res_ @ res_ / (len(Y) - 3); se = np.sqrt(np.diag(s2 * np.linalg.inv(X.T @ X)))
r2 = 1 - (res_ @ res_) / ((Y - Y.mean()) ** 2).sum()
r = A.run('regression', {'y': 'y', 'x': ['x1', 'x2']}, dd)
rows = {x['항목']: x for x in r['rows']}
check('회귀 절편', close(rows['(절편)']['계수'], beta[0]))
check('회귀 계수 x1', close(rows['x1']['계수'], beta[1]))
check('회귀 계수 x2', close(rows['x2']['계수'], beta[2]))
check('회귀 표준오차 x1', close(rows['x1']['표준오차'], se[1]))
check('회귀 R²', any(f"R² = {round(r2, 3)}" in s for s in r['summary']))
check('회귀 계수가 심은 값(3, -1.5) 근처', abs(beta[1] - 3) < 0.3 and abs(beta[2] + 1.5) < 0.3)

# 7. 조건이 안 맞으면 계산하지 않음(답변 불가)
tiny = df.head(8)
check('거절: 이상치 10건 미만', 'refused' in A.run('outliers', {'col': 'y'}, tiny))
check('거절: 회귀 표본 부족', 'refused' in A.run('regression', {'y': 'y', 'x': ['x1', 'x2']}, df.head(15)))
check('거절: 카이제곱 20건 미만', 'refused' in A.run('chi2', {'cols': ['g3', 'c2']}, df.head(15)))
check('거절: 상수 항목 상관', 'refused' in A.run('corr', {'cols': ['x1', 'k']}, df.assign(k=1.0)))
check('거절: 숫자 아닌 항목 회귀', 'refused' in A.run('regression', {'y': 'y', 'x': ['g3']}, df))
check('거절: 완전 공선성', 'refused' in A.run('regression', {'y': 'y', 'x': ['x1', 'x1b']}, df.assign(x1b=df.x1 * 2).dropna()))
check('거절: 그룹 1개', 'refused' in A.run('groupdiff', {'y': 'y', 'by': 'k'}, df.assign(k='하나')))
check('거절: 그룹 31개', 'refused' in A.run('groupdiff', {'y': 'y', 'by': 'k'}, df.assign(k=[str(i % 31) for i in range(n)])))
check('거절: 모르는 함수', 'refused' in A.run('eval', {}, df))
check('거절: 명세 모양 틀림', 'refused' in A.run('regression', {'y': 'y'}, df))
check('경고: 인과 아님 문구', all(A.CAUSAL_NOTE in A.run(f, p, df)['warnings'] for f, p in [('corr', {'cols': ['x1', 'y']}), ('groupdiff', {'y': 'y', 'by': 'g2'}), ('chi2', {'cols': ['g3', 'c2']}), ('regression', {'y': 'y', 'x': ['x1']})]))

ok = sum(1 for _, c, _ in results if c)
for name, c, det in results:
    if not c:
        print('실패', name, det)
print(f'통계 분석 함수 시험: {ok}/{len(results)} 통과')
sys.exit(0 if ok == len(results) else 1)
