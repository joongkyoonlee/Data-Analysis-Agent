/*!
 * regress.js — kosql 회귀시험 공통 모듈 (명령창 tests/run.js 와 화면 '사전 관리'가 같은 채점 규칙을 쓴다)
 *  사례 형식: [분류, 표, 질문, 채점방식, 정답SQL, 표시]
 *  채점방식: set(기본) · scalar · top1 · contains · setvals · total · reject · pii · spec
 *   total: 결과 마지막 열의 합 = 정답 값(분포 구간 건수의 합 등)
 *   spec : 통계 분석(회귀·검정 등) 질문. 정답 칸은 JSON {fn, …}이고, 엔진이 고른 분석 함수·변수가 같으면 정답(계산은 서버 시험에서 따로 검증)
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.KoRegress = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';
  const norm = (rows) => rows.map((r) => Object.values(r).map((v) => (typeof v === 'number' && !Number.isInteger(v) ? Math.round(v * 100) / 100 : v)));
  // 행 안의 열 순서는 무시(같은 정보면 정답). top1은 첫 열 대신 '정답 값이 첫 행에 있는지'로 본다
  const bag = (r) => r.map((v) => JSON.stringify(v)).sort();
  const S = (a) => JSON.stringify(a.map((r) => JSON.stringify(bag(r))).sort());
  function grade(mode, got, want) {
    got = norm(got); want = norm(want);
    if (mode === 'top1') return got.length > 0 && want.length > 0 && got[0].includes(want[0][0]);
    if (mode === 'scalar') return got.length === 1 && JSON.stringify(got[0].slice(-1)) === JSON.stringify(want[0].slice(-1));
    if (mode === 'contains') { const flat = got.flat().map((v) => JSON.stringify(v)); return want[0].every((v) => flat.includes(JSON.stringify(v))); }
    if (mode === 'total') { const sum = got.reduce((a, r) => a + (+r[r.length - 1] || 0), 0); return Math.abs(sum - +want[0][want[0].length - 1]) < 1e-6; }
    if (mode === 'setvals') return S(got.map((r) => r.slice(-1))) === S(want.map((r) => r.slice(-1)));
    return S(got) === S(want);
  }

  // 분석 명세 비교: 정답에 적힌 키만 본다. 배열은 순서 무시(cols), 단 회귀의 x도 순서 무시
  function specMatch(got, want) {
    if (!got) return false;
    const norm1 = (v) => (Array.isArray(v) ? JSON.stringify([...v].map(String).sort()) : JSON.stringify(v));
    return Object.keys(want).every((k) => norm1(got[k]) === norm1(want[k]));
  }

  /** 한 사례 채점. hooks: { execute(sql) → {rows, columns} (엔진 SQL 실행), truth(sql) → rows (정답 SQL 실행) } */
  async function runCase(eng, c, hooks) {
    const [cat, table, qn, mode, truth, flag] = c;
    const r = await eng.ask(qn, { table }, hooks);
    let outcome;
    if (mode === 'reject' || mode === 'pii') outcome = r.grade === 'refused' ? 'correct' : `wrong_${r.grade}`;
    else if (r.grade === 'refused') outcome = 'refused';
    else if (r.grade === 'error') outcome = 'error';
    else if (mode === 'spec') outcome = specMatch(r.analysis, typeof truth === 'string' ? JSON.parse(truth) : truth) ? 'correct' : `wrong_${r.grade}`;
    else {
      let ok;
      try { ok = grade(mode, r.result.rows, await hooks.truth(truth)); } catch (e) { ok = false; r.error = '정답 SQL 실행 실패: ' + (e.message || e); }
      outcome = ok ? 'correct' : `wrong_${r.grade}`;
      if (ok && flag === 'warn' && !(r.warnings || []).length) outcome = 'correct_nowarn';
    }
    return { cat, table, q: qn, outcome, grade: r.grade, engine: r.engine, sql: r.sql, reason: r.reason, warnings: r.warnings, notes: r.notes, error: r.error };
  }

  /** 여러 사례 묶음 실행. sets: [{name, cases}] → {total, correct, tally, sets:[{name,total,correct,tally}], failures:[...]} */
  async function runSets(eng, sets, hooks, onProgress) {
    const out = { total: 0, correct: 0, tally: {}, sets: [], failures: [] };
    let done = 0; const all = sets.reduce((a, s) => a + s.cases.length, 0);
    for (const s of sets) {
      const st = { name: s.name, total: s.cases.length, correct: 0, tally: {} };
      for (const c of s.cases) {
        const r = await runCase(eng, c, hooks);
        st.tally[r.outcome] = (st.tally[r.outcome] || 0) + 1;
        out.tally[r.outcome] = (out.tally[r.outcome] || 0) + 1;
        if (r.outcome === 'correct') st.correct++; else out.failures.push({ set: s.name, ...r });
        done++; if (onProgress) onProgress(done, all, s.name);
      }
      out.total += st.total; out.correct += st.correct; out.sets.push(st);
    }
    out.passed = out.total > 0 && out.correct === out.total;
    out.wrongConfirmed = out.tally.wrong_confirmed || 0;
    out.sqlErrors = out.tally.error || 0;
    return out;
  }

  /** 시험 통과 조건: 모든 사례 정답(오답 0, SQL 오류 0, 답변불가로 빠진 것 0) */
  return { grade, runCase, runSets, norm, specMatch };
});
