"""
통계 분석 함수 모음 (서버에 미리 만들어 둔 함수만 실행한다. 질문마다 코드를 만들지 않는다)

- 규칙 엔진(kosql.js)이 질문을 보고 '함수 이름 + 항목'을 고른다 → 이 모듈의 ANALYSES[이름]이 계산한다.
- 계산: numpy / scipy.stats (폐쇄망 PC에 wheels로 함께 설치)
- 조건(변수 유형·표본 수·그룹 수)이 맞지 않으면 계산하지 않고 Refuse(이유)를 낸다 → 화면에 '답변 불가'로 표시
- 결과 설명은 표에 있는 숫자만 다시 말한다. 상관·회귀·검정 결과는 인과관계를 증명하지 않는다는 주의를 늘 붙인다.
"""

import math
import numpy as np
import pandas as pd
from scipy import stats

ALPHA = 0.05
CAUSAL_NOTE = "통계적 관련성일 뿐 원인·결과(인과)를 증명하지 않습니다. 다른 요인이 함께 작용했을 수 있습니다."


class Refuse(Exception):
    """분석 조건이 맞지 않아 계산하지 않음(화면에 '답변 불가'와 이유를 보여준다)"""


def _r(v, n=4):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return v
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, n)


def _jong(w):
    """마지막 글자 받침 여부(한글이 아니면 숫자·영문 읽기로 판단)"""
    w = str(w).strip()
    if not w:
        return False
    c = w[-1]
    if "가" <= c <= "힣":
        return (ord(c) - 0xAC00) % 28 != 0
    return c in "0136781lmnLMN"


def J(w, pair):
    """조사 붙이기: J('진료비', '와과') → '진료비와', J('연령', '이가') → '연령이'"""
    a, b = {"이가": ("이", "가"), "은는": ("은", "는"), "을를": ("을", "를"), "와과": ("과", "와"), "으로": ("으로", "로")}[pair]
    w = str(w)
    if pair == "으로":
        c = w[-1] if w else ""
        rieul = "가" <= c <= "힣" and (ord(c) - 0xAC00) % 28 == 8
        return w + ("로" if (not _jong(w) or rieul) else "으로")
    return w + (a if _jong(w) else b)


def F(v):
    """문장용 숫자: 큰 수는 천 단위 쉼표, 소수는 자릿수를 줄인다(표에는 원래 정밀도 유지)"""
    if v is None:
        return "계산 불가"
    v = float(v)
    a = abs(v)
    if a >= 1000:
        return f"{v:,.0f}" if a >= 100000 or float(v).is_integer() else f"{v:,.1f}"
    if a >= 1:
        return f"{v:,.2f}".rstrip("0").rstrip(".")
    if a == 0:
        return "0"
    return f"{v:.4g}"


def _p(p):
    """p값 표기: 아주 작으면 '<0.001'"""
    if p is None or (isinstance(p, float) and math.isnan(p)):
        return "계산 불가"
    return "<0.001" if p < 0.001 else f"{p:.3f}"


def _sig(p):
    return p is not None and not (isinstance(p, float) and math.isnan(p)) and p < ALPHA


def _num(df, col):
    if col not in df.columns:
        raise Refuse(f"'{col}' 항목이 표에 없습니다.")
    s = pd.to_numeric(df[col], errors="coerce")
    bad = int(df[col].notna().sum() - s.notna().sum())
    if bad:
        raise Refuse(f"'{col}'에 숫자가 아닌 값이 {bad}건 있어 숫자 분석을 할 수 없습니다.")
    return s


def _cat(df, col):
    if col not in df.columns:
        raise Refuse(f"'{col}' 항목이 표에 없습니다.")
    return df[col].map(lambda v: None if v is None or (isinstance(v, float) and math.isnan(v)) else str(v))


def _corr_word(r):
    a = abs(r)
    return "매우 강한" if a >= 0.8 else "강한" if a >= 0.6 else "중간 정도의" if a >= 0.4 else "약한" if a >= 0.2 else "거의 없는"


# ───────────────────────── 1. 기술통계(표준편차·중앙값·사분위) ─────────────────────────
def describe(df, p):
    cols, by = p["cols"], p.get("by")
    out_rows, summary = [], []
    if by:
        g = _cat(df, by)
        levels = sorted(g.dropna().unique())
        if len(levels) < 2 or len(levels) > 30:
            raise Refuse(f"'{by}' 값 종류가 {len(levels)}개라 묶음 통계에 맞지 않습니다(2~30종).")
    for c in cols:
        x = _num(df, c)
        parts = [(None, x)] if not by else [(lv, x[g == lv]) for lv in levels]
        for lv, xs in parts:
            v = xs.dropna()
            n = int(v.size)
            row = {"항목": c}
            if by:
                row[by] = lv
            row.update({"건수": n, "빈 값": int(xs.size - n)})
            if n:
                q1, med, q3 = np.percentile(v, [25, 50, 75])
                sd = float(v.std(ddof=1)) if n >= 2 else None
                row.update({"평균": _r(v.mean()), "표준편차": _r(sd), "최소": _r(v.min()), "1사분위": _r(q1), "중앙값": _r(med),
                            "3사분위": _r(q3), "최대": _r(v.max()),
                            "변동계수": _r(sd / abs(v.mean())) if sd is not None and v.mean() != 0 else None})
            else:
                row.update({k: None for k in ["평균", "표준편차", "최소", "1사분위", "중앙값", "3사분위", "최대", "변동계수"]})
            out_rows.append(row)
    if not any(r["건수"] for r in out_rows):
        raise Refuse("계산할 값이 하나도 없습니다(모두 빈 값).")
    for r in out_rows[:8]:
        if not r["건수"] or r["표준편차"] is None:
            continue
        name = r["항목"] + (f"({r[by]})" if by else "")
        skew = ""
        if r["평균"] is not None and r["중앙값"] is not None and r["표준편차"]:
            d = (r["평균"] - r["중앙값"]) / r["표준편차"]
            skew = " 평균이 중앙값보다 커서 큰 값 쪽으로 치우친 분포입니다." if d > 0.2 else " 평균이 중앙값보다 작아서 작은 값 쪽으로 치우친 분포입니다." if d < -0.2 else ""
        summary.append(f"{name}: 평균 {F(r['평균'])}, 중앙값 {F(r['중앙값'])}, 표준편차 {F(r['표준편차'])} (건수 {r['건수']:,}).{skew}")
    if len(out_rows) > 8:
        summary.append(f"나머지 {len(out_rows) - 8}개 줄은 표를 보세요.")
    warnings = ["표준편차는 표본 표준편차(n−1로 나눔), 사분위수는 선형 보간 방식입니다."]
    return out_rows, summary, warnings


# ───────────────────────── 2. 이상치(사분위범위 1.5배) ─────────────────────────
def _fence(v):
    q1, q3 = np.percentile(v, [25, 75])
    iqr = q3 - q1
    return q1, q3, q1 - 1.5 * iqr, q3 + 1.5 * iqr


def outliers(df, p):
    if p.get("col"):
        c = p["col"]
        x = _num(df, c)
        v = x.dropna()
        if v.size < 10:
            raise Refuse(f"'{c}' 값이 {v.size}건뿐이라 이상치를 판단하기 어렵습니다(10건 이상 필요).")
        q1, q3, lo, hi = _fence(v)
        mask = (x < lo) | (x > hi)
        sub = df[mask.fillna(False)].copy()
        sub.insert(0, "판정", np.where(pd.to_numeric(sub[c]) > hi, "높음", "낮음"))
        sub = sub.reindex(pd.to_numeric(sub[c]).sort_values(ascending=False).index)
        rows = [{k: (_r(vv) if isinstance(vv, (float, np.floating)) else (int(vv) if isinstance(vv, np.integer) else vv)) for k, vv in r.items()} for r in sub.head(300).to_dict("records")]
        n_hi, n_lo = int((x > hi).sum()), int((x < lo).sum())
        summary = [f"{c}: 1사분위 {F(q1)}, 3사분위 {F(q3)} → 정상 범위 {F(lo)} ~ {F(hi)} (사분위범위의 1.5배 기준).",
                   f"범위를 벗어난 값은 {n_hi + n_lo:,}건({(n_hi + n_lo) / v.size:.1%})입니다. 높은 쪽 {n_hi:,}건, 낮은 쪽 {n_lo:,}건."]
        if n_hi + n_lo == 0:
            summary.append("이 기준으로는 이상치가 없습니다.")
            rows = [{"판정": "없음", c: None}]
        warnings = ["이상치는 '잘못된 값'이 아니라 '다른 값보다 크게 벗어난 값'입니다. 입력 오류인지 실제 값인지는 원자료로 확인하세요."]
        if len(sub) > 300:
            warnings.append(f"이상치 {len(sub):,}건 중 300건만 표에 보여줍니다.")
        return rows, summary, warnings
    rows, summary = [], []
    for c in p["cols"]:
        v = _num(df, c).dropna()
        if v.size < 10:
            rows.append({"항목": c, "건수": int(v.size), "하한": None, "상한": None, "이상치 건수": None, "비율": None, "비고": "10건 미만이라 판단 안 함"})
            continue
        q1, q3, lo, hi = _fence(v)
        k = int(((v < lo) | (v > hi)).sum())
        rows.append({"항목": c, "건수": int(v.size), "하한": _r(lo), "상한": _r(hi), "이상치 건수": k, "비율": _r(k / v.size), "비고": ""})
    top = sorted([r for r in rows if r["이상치 건수"]], key=lambda r: -r["이상치 건수"])
    summary.append("이상치가 있는 항목: " + (", ".join(f"{r['항목']} {r['이상치 건수']:,}건" for r in top[:8]) if top else "없음") + " (사분위범위 1.5배 기준).")
    summary.append("이상치 목록은 '○○ 이상치'처럼 항목 하나를 넣어 물어보세요.")
    return rows, summary, ["이상치는 '잘못된 값'이 아니라 '다른 값보다 크게 벗어난 값'입니다."]


# ───────────────────────── 3. 상관분석 ─────────────────────────
def corr(df, p):
    cols = p["cols"]
    X = {c: _num(df, c) for c in cols}
    for c, s in X.items():
        if s.dropna().nunique() < 2:
            raise Refuse(f"'{c}' 값이 모두 같아 상관을 계산할 수 없습니다.")
    pairs = [(a, b) for i, a in enumerate(cols) for b in cols[i + 1:]]
    if p.get("target"):
        pairs = [(p["target"], b) for b in cols if b != p["target"]]
    rows = []
    for a, b in pairs:
        m = X[a].notna() & X[b].notna()
        n = int(m.sum())
        if n < 5:
            rows.append({"항목1": a, "항목2": b, "건수": n, "피어슨 r": None, "p값": None, "스피어만 ρ": None, "스피어만 p값": None, "해석": "5건 미만이라 계산 안 함"})
            continue
        xa, xb = X[a][m].astype(float), X[b][m].astype(float)
        if xa.nunique() < 2 or xb.nunique() < 2:
            rows.append({"항목1": a, "항목2": b, "건수": n, "피어슨 r": None, "p값": None, "스피어만 ρ": None, "스피어만 p값": None, "해석": "값이 모두 같아 계산 불가"})
            continue
        r, pr = stats.pearsonr(xa, xb)
        rho, ps = stats.spearmanr(xa, xb)
        word = _corr_word(r)
        rows.append({"항목1": a, "항목2": b, "건수": n, "피어슨 r": _r(r), "p값": _r(pr, 6), "스피어만 ρ": _r(rho), "스피어만 p값": _r(ps, 6),
                     "해석": f"{word} {'양(+)' if r > 0 else '음(−)'}의 상관" + (" · 유의함" if _sig(pr) else " · 유의하지 않음")})
    ok = [r for r in rows if r["피어슨 r"] is not None]
    if not ok:
        raise Refuse("함께 값이 있는 행이 5건 미만이라 상관을 계산할 수 없습니다.")
    summary = []
    if len(ok) == 1:
        r = ok[0]
        direction = "함께 커지는" if r["피어슨 r"] > 0 else "한쪽이 커지면 다른 쪽은 작아지는"
        summary.append(f"{J(r['항목1'], '와과')} {r['항목2']}: 피어슨 상관계수 r = {F(r['피어슨 r'])} ({_corr_word(r['피어슨 r'])} 상관" + (f", {direction} 경향" if abs(r['피어슨 r']) >= 0.2 else "") + f"), p값 {_p(r['p값'])}, 건수 {r['건수']:,}.")
        summary.append("p값이 0.05보다 작아 '상관이 없다'고 보기 어렵습니다(5% 유의수준)." if _sig(r["p값"]) else "p값이 0.05 이상이라 상관이 있다고 말할 근거가 부족합니다(5% 유의수준).")
        summary.append(f"순위 기준 스피어만 ρ = {F(r['스피어만 ρ'])} (이상치·곡선 관계에 덜 민감한 값)." + (" 피어슨 r과 차이가 커서 이상치나 곡선 관계가 있을 수 있습니다." if r['스피어만 ρ'] is not None and abs(r['스피어만 ρ'] - r['피어슨 r']) >= 0.2 else ""))
    else:
        top = sorted(ok, key=lambda r: -abs(r["피어슨 r"]))
        summary.append(f"{len(ok)}개 항목 쌍 중 상관이 가장 큰 쌍: " + ", ".join(f"{r['항목1']}–{r['항목2']} r={r['피어슨 r']}" for r in top[:3]) + ".")
        summary.append(f"5% 수준에서 유의한 쌍: {sum(_sig(r['p값']) for r in ok)}개.")
    rows.sort(key=lambda r: -(abs(r["피어슨 r"]) if r["피어슨 r"] is not None else -1))
    warnings = [CAUSAL_NOTE, "상관계수는 직선 관계의 강도입니다. 곡선 관계는 산점도로 함께 확인하세요."]
    if len(ok) > 1:
        warnings.append(f"여러 쌍({len(ok)}개)을 한꺼번에 검정하면 우연히 유의하게 나오는 쌍이 생길 수 있습니다.")
    return rows, summary, warnings


# ───────────────────────── 4. 그룹 평균 차이 검정 ─────────────────────────
def groupdiff(df, p):
    y, by = p["y"], p["by"]
    x, g = _num(df, y), _cat(df, by)
    m = x.notna() & g.notna()
    x, g = x[m].astype(float), g[m]
    levels = sorted(g.unique())
    small = [lv for lv in levels if (g == lv).sum() < 2]
    use = [lv for lv in levels if lv not in small]
    if len(use) < 2:
        raise Refuse(f"'{by}'에서 값이 2건 이상인 그룹이 {len(use)}개뿐이라 비교할 수 없습니다.")
    if len(use) > 30:
        raise Refuse(f"'{by}' 그룹이 {len(use)}개라 비교 검정에 맞지 않습니다(2~30개).")
    samples = [x[g == lv] for lv in use]
    if all(s.nunique() < 2 for s in samples) and len({float(s.iloc[0]) for s in samples}) == 1:
        raise Refuse(f"모든 그룹의 '{y}' 값이 같아 검정할 수 없습니다.")
    rows = []
    for lv, s in zip(use, samples):
        rows.append({by: lv, "건수": int(s.size), "평균": _r(s.mean()), "표준편차": _r(s.std(ddof=1)), "중앙값": _r(s.median()), "최소": _r(s.min()), "최대": _r(s.max())})
    warnings = [CAUSAL_NOTE]
    if small:
        warnings.append(f"값이 1건뿐인 그룹({', '.join(map(str, small[:5]))})은 검정에서 뺐습니다.")
    if any(s.size < 5 for s in samples):
        warnings.append("5건 미만인 그룹이 있어 검정 결과가 불안정할 수 있습니다.")
    summary = []
    if len(use) == 2:
        a, b = samples
        t, pv = stats.ttest_ind(a, b, equal_var=False)
        sp = math.sqrt(((a.size - 1) * a.var(ddof=1) + (b.size - 1) * b.var(ddof=1)) / (a.size + b.size - 2)) if a.size + b.size > 2 else float("nan")
        d = (a.mean() - b.mean()) / sp if sp and not math.isnan(sp) else float("nan")
        test = "웰치 t검정(두 그룹의 분산이 달라도 되는 방식)"
        summary.append(f"{use[0]} 평균 {F(a.mean())} vs {use[1]} 평균 {F(b.mean())} → 차이 {F(a.mean() - b.mean())}.")
        summary.append(f"{test}: t = {_r(t, 3)}, p값 {_p(pv)}. " + ("5% 유의수준에서 두 그룹의 평균 차이가 통계적으로 유의합니다." if _sig(pv) else "5% 유의수준에서 평균 차이가 있다고 말할 근거가 부족합니다."))
        if not math.isnan(d):
            summary.append(f"효과 크기(코헨 d) = {_r(d, 2)} ({'큼' if abs(d) >= 0.8 else '중간' if abs(d) >= 0.5 else '작음' if abs(d) >= 0.2 else '아주 작음'}).")
        rows.append({by: "[검정 결과]", "건수": int(a.size + b.size), "평균": None, "표준편차": None, "중앙값": None, "최소": None, "최대": None,
                     "검정": "웰치 t검정", "통계량": _r(t, 4), "p값": _r(pv, 6)})
    else:
        f, pv = stats.f_oneway(*samples)
        h, pk = stats.kruskal(*samples) if all(s.nunique() > 0 for s in samples) else (float("nan"), float("nan"))
        grand = x[g.isin(use)].mean()
        ssb = sum(s.size * (s.mean() - grand) ** 2 for s in samples)
        sst = float(((x[g.isin(use)] - grand) ** 2).sum())
        eta2 = ssb / sst if sst else float("nan")
        hi, lo = max(rows, key=lambda r: r["평균"]), min(rows, key=lambda r: r["평균"])
        summary.append(f"{len(use)}개 그룹 중 평균이 가장 높은 곳은 {hi[by]}({F(hi['평균'])}), 가장 낮은 곳은 {lo[by]}({F(lo['평균'])})입니다.")
        summary.append(f"일원 분산분석(ANOVA): F = {_r(f, 3)}, p값 {_p(pv)}. " + ("5% 유의수준에서 그룹 간 평균 차이가 통계적으로 유의합니다(어느 그룹끼리 다른지는 따로 비교 필요)." if _sig(pv) else "5% 유의수준에서 그룹 간 평균 차이가 있다고 말할 근거가 부족합니다."))
        if not math.isnan(eta2):
            summary.append(f"효과 크기(에타제곱) = {_r(eta2, 3)}: {y} 차이의 {eta2:.1%}가 {J(by, '으로')} 설명됩니다.")
        if not math.isnan(pk):
            summary.append(f"정규분포를 가정하지 않는 크루스칼-월리스 검정: p값 {_p(pk)}.")
        rows.append({by: "[검정 결과]", "건수": int(sum(s.size for s in samples)), "평균": None, "표준편차": None, "중앙값": None, "최소": None, "최대": None,
                     "검정": "일원 분산분석", "통계량": _r(f, 4), "p값": _r(pv, 6)})
    for r in rows:
        for k in ("검정", "통계량", "p값"):
            r.setdefault(k, None)
    return rows, summary, warnings


# ───────────────────────── 5. 카이제곱 독립성 검정 ─────────────────────────
def chi2(df, p):
    a, b = p["cols"]
    A, B = _cat(df, a), _cat(df, b)
    m = A.notna() & B.notna()
    if m.sum() < 20:
        raise Refuse(f"두 항목 모두 값이 있는 행이 {int(m.sum())}건뿐이라 검정하기 어렵습니다(20건 이상 필요).")
    tab = pd.crosstab(A[m], B[m])
    if tab.shape[0] < 2 or tab.shape[1] < 2:
        raise Refuse("한쪽 항목의 값이 한 가지뿐이라 관련성을 검정할 수 없습니다.")
    if tab.shape[0] > 30 or tab.shape[1] > 30:
        raise Refuse("값 종류가 30개를 넘는 항목이 있어 교차 검정에 맞지 않습니다.")
    chi, pv, dof, exp = stats.chi2_contingency(tab.values, correction=False)
    n = int(tab.values.sum())
    v = math.sqrt(chi / (n * (min(tab.shape) - 1)))
    rows = []
    for i, ra in enumerate(tab.index):
        r = {a: ra}
        for j, cb in enumerate(tab.columns):
            r[str(cb)] = int(tab.values[i, j])
        r["합계"] = int(tab.values[i].sum())
        rows.append(r)
    tot = {a: "합계"}
    for j, cb in enumerate(tab.columns):
        tot[str(cb)] = int(tab.values[:, j].sum())
    tot["합계"] = n
    rows.append(tot)
    low = float((exp < 5).mean())
    summary = [f"{a} × {b} 교차표(건수 {n:,}): 카이제곱 = {_r(chi, 3)}, 자유도 {dof}, p값 {_p(pv)}.",
               ("5% 유의수준에서 두 항목은 서로 관련이 있다고 볼 수 있습니다(독립이 아님)." if _sig(pv) else "5% 유의수준에서 두 항목이 관련 있다고 말할 근거가 부족합니다."),
               f"관련 강도(크래머 V) = {_r(v, 3)} ({'강함' if v >= 0.5 else '중간' if v >= 0.3 else '약함' if v >= 0.1 else '거의 없음'})."]
    warnings = [CAUSAL_NOTE]
    if low > 0.2:
        warnings.append(f"기대빈도 5 미만인 칸이 {low:.0%}로 20%를 넘어 카이제곱 근사가 부정확할 수 있습니다. 값 종류를 묶어 다시 보세요.")
    return rows, summary, warnings


# ───────────────────────── 6. 선형 회귀(최소제곱) ─────────────────────────
def regression(df, p):
    y, xs = p["y"], list(p["x"])
    if not xs:
        raise Refuse("설명 항목이 없습니다.")
    if y in xs:
        raise Refuse("결과 항목과 설명 항목이 같습니다.")
    data = pd.DataFrame({c: _num(df, c) for c in [y] + xs}).dropna().astype(float)
    n, k = len(data), len(xs)
    if n < max(20, 10 * k):
        raise Refuse(f"모든 항목에 값이 있는 행이 {n}건뿐입니다. 설명 항목 {k}개 회귀에는 {max(20, 10 * k)}건 이상이 필요합니다.")
    const = [c for c in xs if data[c].nunique() < 2]
    if const:
        raise Refuse(f"{', '.join(const)} 값이 모두 같아 회귀에 쓸 수 없습니다.")
    X = np.column_stack([np.ones(n)] + [data[c].values for c in xs])
    Y = data[y].values
    if np.linalg.matrix_rank(X) < X.shape[1]:
        raise Refuse("설명 항목끼리 완전히 겹쳐(다중공선성) 계수를 하나로 정할 수 없습니다. 항목을 줄여 주세요.")
    beta, *_ = np.linalg.lstsq(X, Y, rcond=None)
    resid = Y - X @ beta
    dfree = n - k - 1
    sse = float(resid @ resid)
    sst = float(((Y - Y.mean()) ** 2).sum())
    if sst == 0:
        raise Refuse(f"'{y}' 값이 모두 같아 회귀할 수 없습니다.")
    sigma2 = sse / dfree
    cov = sigma2 * np.linalg.inv(X.T @ X)
    se = np.sqrt(np.diag(cov))
    tv = beta / se
    pv = 2 * stats.t.sf(np.abs(tv), dfree)
    r2 = 1 - sse / sst
    adj = 1 - (1 - r2) * (n - 1) / dfree
    Fv = ((sst - sse) / k) / sigma2
    pF = float(stats.f.sf(Fv, k, dfree))
    names = ["(절편)"] + xs
    rows = []
    for i, nm in enumerate(names):
        rows.append({"항목": nm, "계수": _r(beta[i], 6), "표준오차": _r(se[i], 6), "t값": _r(tv[i], 3), "p값": _r(pv[i], 6),
                     "해석": "" if i == 0 else (("유의함 · " if _sig(pv[i]) else "유의하지 않음 · ") + f"{nm} 1 증가 시 {y} {'+' if beta[i] >= 0 else ''}{F(beta[i])}")})
    summary = [f"결과 {y} ← 설명 {', '.join(xs)} · 건수 {n:,} · 결정계수 R² = {_r(r2, 3)} (수정 R² {_r(adj, 3)}): {y} 변동의 {r2:.1%}를 설명합니다.",
               f"모형 전체 F검정: F = {_r(Fv, 3)}, p값 {_p(pF)}" + (" → 설명력이 통계적으로 유의합니다." if _sig(pF) else " → 설명력이 유의하다고 보기 어렵습니다.")]
    for i, nm in enumerate(xs, start=1):
        cond = "다른 설명 항목이 같을 때 " if k > 1 else ""
        summary.append(f"{cond}{J(nm, '이가')} 1 늘면 {J(y, '은는')} 평균 {'+' if beta[i] >= 0 else ''}{F(beta[i])} 변하는 경향 (p값 {_p(pv[i])}, {'유의함' if _sig(pv[i]) else '유의하지 않음'}).")
    warnings = [CAUSAL_NOTE, "선형(직선) 관계를 가정합니다. 범위 밖의 값을 예측하는 데 쓰지 마세요."]
    if k > 1:
        cm = data[xs].corr().abs().to_numpy(copy=True)
        np.fill_diagonal(cm, 0)
        if cm.max() >= 0.8:
            warnings.append("설명 항목끼리 상관이 0.8 이상이라 개별 계수가 불안정할 수 있습니다(다중공선성).")
    return rows, summary, warnings


ANALYSES = {"describe": describe, "outliers": outliers, "corr": corr, "groupdiff": groupdiff, "chi2": chi2, "regression": regression}

# 함수별로 받아야 하는 항목(엔진이 보낸 명세를 그대로 믿지 않고 모양을 확인한다)
SPEC_KEYS = {
    "describe": {"cols"}, "outliers": set(), "corr": {"cols"}, "groupdiff": {"y", "by"}, "chi2": {"cols"}, "regression": {"y", "x"},
}


def run(fn, params, df):
    """분석 실행 → {columns, rows, summary, warnings} 또는 {refused}"""
    if fn not in ANALYSES:
        return {"refused": f"지원하지 않는 분석입니다: {fn}"}
    miss = SPEC_KEYS[fn] - set(params or {})
    if miss or (fn == "outliers" and not (params.get("col") or params.get("cols"))):
        return {"refused": "분석 명세가 올바르지 않습니다."}
    if fn == "chi2" and len(params["cols"]) != 2:
        return {"refused": "카이제곱 검정에는 범주 항목 2개가 필요합니다."}
    try:
        rows, summary, warnings = ANALYSES[fn](df, params)
    except Refuse as e:
        return {"refused": str(e)}
    columns = []
    for r in rows:
        for k in r:
            if k not in columns:
                columns.append(k)
    rows = [{c: r.get(c) for c in columns} for r in rows]
    return {"columns": columns, "rows": rows, "summary": summary, "warnings": warnings}
