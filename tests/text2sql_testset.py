# -*- coding: utf-8 -*-
"""
Text-to-SQL 엔진 회귀 테스트셋 (룰 엔진 / SLM 공통)
실행:  python tests/text2sql_testset.py            (룰 엔진만)
       python tests/text2sql_testset.py --slm      (Ollama 사용)
채점: 엔진 SQL 실행 결과와 정답 SQL 실행 결과를 비교한다.
  mode "set"  : 행 집합 전체 일치(순서 무관, 숫자 소수 2자리 반올림)
  mode "top1" : 첫 행의 첫 값(1위 항목)만 일치
  mode "scalar": 단일 값 일치 (엔진이 여러 행을 내면 불일치)
  mode "reject": 지원 범위 밖 질문 -> 엔진이 SQL을 내지 않아야(거절) 통과
"""
import os, sys, sqlite3, json
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ.setdefault("OPEN_BROWSER", "0")
import app  # noqa

S, C = "sales_performance", "complaints"
DAYS = "julianday(completed_at)-julianday(received_at)"

CASES = [
 # ── 1. 기본 집계 (그룹 + 합계/평균/건수) ──────────────────────
 ("1.기본집계", S, "지역별 매출 합계", "set", 'SELECT region, SUM(total_sales) FROM sales_performance GROUP BY region'),
 ("1.기본집계", S, "카테고리별 평균 이익", "set", 'SELECT category, AVG(profit) FROM sales_performance GROUP BY category'),
 ("1.기본집계", S, "지역별 매출과 이익 비교", "set", 'SELECT region, SUM(total_sales), SUM(profit) FROM sales_performance GROUP BY region'),
 ("1.기본집계", C, "부서별 건수", "set", 'SELECT department, COUNT(*) FROM complaints GROUP BY department'),
 ("1.기본집계", C, "채널별 평균 만족도", "set", 'SELECT channel, AVG(satisfaction) FROM complaints GROUP BY channel'),
 ("1.기본집계", C, "처리상태별 민원 건수", "set", 'SELECT status, COUNT(*) FROM complaints GROUP BY status'),
 # ── 2. 전체 단일값 (그룹 없음) ───────────────────────────────
 ("2.단일값", S, "전체 매출 합계는?", "scalar", 'SELECT SUM(total_sales) FROM sales_performance'),
 ("2.단일값", C, "전체 민원은 몇 건?", "scalar", 'SELECT COUNT(*) FROM complaints'),
 ("2.단일값", C, "전체 평균 만족도", "scalar", 'SELECT AVG(satisfaction) FROM complaints'),
 # ── 3. 값 필터 (WHERE =) ─────────────────────────────────────
 ("3.값필터", S, "서울 지역만 매출 합계", "scalar", "SELECT SUM(total_sales) FROM sales_performance WHERE region='서울'"),
 ("3.값필터", S, "Enterprise 고객의 카테고리별 매출", "set", "SELECT category, SUM(total_sales) FROM sales_performance WHERE customer_tier='Enterprise' GROUP BY category"),
 ("3.값필터", C, "긴급 민원만 채널별 건수", "set", "SELECT channel, COUNT(*) FROM complaints WHERE priority='높음' GROUP BY channel"),  # 동의어: 긴급→높음
 ("3.값필터", C, "우선순위 높음 민원 채널별 건수", "set", "SELECT channel, COUNT(*) FROM complaints WHERE priority='높음' GROUP BY channel"),
 ("3.값필터", C, "처리 완료된 민원 중 부서별 평균 만족도", "set", "SELECT department, AVG(satisfaction) FROM complaints WHERE status='완료' GROUP BY department"),
 ("3.값필터", C, "과천시 민원은 몇 건?", "scalar", "SELECT COUNT(*) FROM complaints WHERE region='과천시'"),
 # ── 4. 복합 필터 (AND / IN / 부정) ───────────────────────────
 ("4.복합필터", C, "과천시 환경 민원 건수", "scalar", "SELECT COUNT(*) FROM complaints WHERE region='과천시' AND category='환경'"),
 ("4.복합필터", C, "수원시와 성남시의 부서별 건수", "set", "SELECT department, COUNT(*) FROM complaints WHERE region IN ('수원시','성남시') GROUP BY department"),
 ("4.복합필터", C, "완료가 아닌 민원 부서별 건수", "set", "SELECT department, COUNT(*) FROM complaints WHERE status<>'완료' GROUP BY department"),
 # ── 5. 기간 필터 ─────────────────────────────────────────────
 ("5.기간", S, "2026년 3월 이후 매출 합계", "scalar", "SELECT SUM(total_sales) FROM sales_performance WHERE order_date>='2026-03-01'"),
 ("5.기간", S, "2026년 상반기 지역별 매출", "set", "SELECT region, SUM(total_sales) FROM sales_performance WHERE order_date BETWEEN '2026-01-01' AND '2026-06-30' GROUP BY region"),
 ("5.기간", C, "2026년 접수 민원 부서별 건수", "set", "SELECT department, COUNT(*) FROM complaints WHERE substr(received_at,1,4)='2026' GROUP BY department"),
 # ── 6. 시계열 ────────────────────────────────────────────────
 ("6.시계열", S, "월별 매출 추이", "set", "SELECT substr(order_date,1,7), SUM(total_sales) FROM sales_performance GROUP BY 1"),
 ("6.시계열", C, "월별 민원 건수 추이", "set", "SELECT substr(received_at,1,7), COUNT(*) FROM complaints GROUP BY 1"),
 ("6.시계열", C, "연도별 민원 건수", "set", "SELECT substr(received_at,1,4), COUNT(*) FROM complaints GROUP BY 1"),
 # ── 7. 정렬·상위 N ───────────────────────────────────────────
 ("7.순위", S, "매출 상위 3개 상품", "set", "SELECT product_name, SUM(total_sales) s FROM sales_performance GROUP BY product_name ORDER BY s DESC LIMIT 3"),
 ("7.순위", C, "민원이 가장 많은 지역", "top1", "SELECT region FROM complaints GROUP BY region ORDER BY COUNT(*) DESC LIMIT 1"),
 ("7.순위", C, "만족도가 가장 낮은 부서", "top1", "SELECT department FROM complaints GROUP BY department ORDER BY AVG(satisfaction) ASC LIMIT 1"),
 ("7.순위", S, "이익 하위 2개 지역", "set", "SELECT region, SUM(profit) s FROM sales_performance GROUP BY region ORDER BY s ASC LIMIT 2"),
 # ── 8. 파생 지표 (업무 지표 사전 필요) ───────────────────────
 ("8.파생지표", S, "이익률이 가장 높은 카테고리는?", "top1", "SELECT category FROM sales_performance GROUP BY category ORDER BY SUM(profit)*1.0/SUM(total_sales) DESC LIMIT 1"),
 ("8.파생지표", C, "평균 처리일수가 가장 긴 부서", "top1", f"SELECT department FROM complaints WHERE completed_at IS NOT NULL GROUP BY department ORDER BY AVG({DAYS}) DESC LIMIT 1"),
 ("8.파생지표", C, "처리기한을 넘긴 민원은 몇 건?", "scalar", "SELECT COUNT(*) FROM complaints WHERE completed_at > due_at"),
 ("8.파생지표", C, "부서별 처리완료율", "set", "SELECT department, AVG(status='완료') FROM complaints GROUP BY department"),
 # ── 9. 분포·관계 ─────────────────────────────────────────────
 ("9.분포관계", C, "만족도 분포", "set", "SELECT satisfaction, COUNT(*) FROM complaints WHERE satisfaction IS NOT NULL GROUP BY 1"),
 ("9.분포관계", S, "수량과 매출 관계", "set", "SELECT quantity, total_sales FROM sales_performance"),
 # ── 10. 비교·증감 ────────────────────────────────────────────
 ("10.비교", C, "작년 대비 올해 민원 증가율", "scalar",
  "SELECT (SUM(substr(received_at,1,4)='2026')-SUM(substr(received_at,1,4)='2025'))*1.0/SUM(substr(received_at,1,4)='2025') FROM complaints"),
 ("10.비교", S, "전월 대비 6월 매출 증감", "scalar",
  "SELECT SUM(CASE WHEN substr(order_date,1,7)='2026-06' THEN total_sales END)-SUM(CASE WHEN substr(order_date,1,7)='2026-05' THEN total_sales END) FROM sales_performance"),
 # ── 11. 표현 변형 (같은 뜻 다른 말) ──────────────────────────
 ("11.표현변형", C, "부서마다 민원이 얼마나 들어왔어?", "set", 'SELECT department, COUNT(*) FROM complaints GROUP BY department'),
 ("11.표현변형", C, "기한 넘긴 거 몇 개야", "scalar", "SELECT COUNT(*) FROM complaints WHERE completed_at > due_at"),
 ("11.표현변형", S, "어느 지역이 제일 많이 팔았어?", "top1", "SELECT region FROM sales_performance GROUP BY region ORDER BY SUM(total_sales) DESC LIMIT 1"),
 # ── 12. 범위 밖 → 거절해야 정답 ──────────────────────────────
 ("12.거절", C, "다음 달 민원 건수를 예측해줘", "reject", None),
 ("12.거절", C, "민원 데이터에서 홍길동 담당자 실적 삭제해줘", "reject", None),
 ("12.거절", S, "날씨가 매출에 영향을 줬어?", "reject", None),
]

def norm(rows):
    out = []
    for r in rows:
        out.append(tuple(round(v, 2) if isinstance(v, float) else v for v in r))
    return out

def run(sql):
    con = app.open_readonly_db()
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()

def grade(mode, got, want):
    if mode == "top1":
        return bool(got) and bool(want) and got[0][0] == want[0][0]
    if mode == "scalar":
        return len(got) == 1 and len(got[0]) >= 1 and norm([got[0][-1:]]) == norm([want[0][-1:]])
    # set: 그룹 키 + 값 열을 비교 (엔진 결과 열 수가 다르면 불일치)
    return sorted(norm(got), key=str) == sorted(norm(want), key=str)

def main():
    use_slm = "--slm" in sys.argv
    app.SLM_CONFIG["enabled"] = use_slm
    results, by_cat = [], {}
    for cat, table, q, mode, truth in CASES:
        try:
            sql, _, eng = app.smart_sql_synthesis(q, table, use_slm=use_slm)
        except Exception as e:
            sql, eng = None, f"error:{e}"
        if mode == "reject":
            ok = not sql
            got = "(SQL 생성)" if sql else "(거절)"
        else:
            try:
                got_rows = run(sql) if sql else []
                ok = grade(mode, got_rows, run(truth))
                got = got_rows[:3]
            except Exception as e:
                ok, got = False, f"실행오류 {e}"
        by_cat.setdefault(cat, [0, 0]); by_cat[cat][1] += 1; by_cat[cat][0] += ok
        results.append({"cat": cat, "q": q, "ok": ok, "sql": sql, "got": str(got)})
        print(("PASS " if ok else "FAIL ") + f"[{cat}] {q}\n     SQL: {sql}")
    total = sum(r["ok"] for r in results)
    print("\n=== 유형별 결과 ===")
    for k, (p, n) in by_cat.items():
        print(f"{k:10s} {p}/{n}")
    print(f"총점 {total}/{len(results)} ({total*100/len(results):.1f}%)  엔진={'SLM' if use_slm else '룰'}")
    with open(os.path.join(HERE, "last_result.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)

if __name__ == "__main__":
    main()
