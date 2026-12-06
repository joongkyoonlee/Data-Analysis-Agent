// 회차 시험 채점: regress.js 의 runCase + 관대한 재채점(보조 열 허용). measure.js·regress_rounds.js 가 같이 쓴다.
const path = require('path');
const { runCase, norm } = require(path.join(__dirname, '..', '..', 'static/kosql/regress.js'));
// 관대한 재채점: 엔진이 정답 열 외에 보조 열(건수 등)을 더 붙인 경우만 정답으로 인정한다.
//  set     : 엔진 결과에서 정답과 같은 개수의 열을 골라(모든 조합) 행 묶음이 정답과 같으면 정답
//  setvals : 행 수가 같고, 엔진 결과의 어느 한 열의 값 묶음이 정답 마지막 열의 값 묶음과 같으면 정답
//  scalar  : 결과가 1행이고 그 행에 정답 값이 있으면 정답
function tolerant(mode, got, want) {
  got = norm(got); want = norm(want);
  const J = (v) => JSON.stringify(v), bagOf = (rows) => J(rows.map((r) => J(r.map(J).sort())).sort());
  if (!got.length || !want.length) return false;
  if (mode === 'scalar') return got.length === 1 && got[0].map(J).includes(J(want[0][want[0].length - 1]));
  if (got.length !== want.length) return false;
  const nG = got[0].length, k = want[0].length;
  if (mode === 'setvals') { const w = J(want.map((r) => J(r[k - 1])).sort()); for (let c = 0; c < nG; c++) if (J(got.map((r) => J(r[c])).sort()) === w) return true; return false; }
  if (mode === 'set') {
    const target = bagOf(want);
    const pick = (start, acc) => { if (acc.length === k) return bagOf(got.map((r) => acc.map((c) => r[c]))) === target; for (let c = start; c < nG; c++) if (pick(c + 1, [...acc, c])) return true; return false; };
    return pick(0, []);
  }
  return false;
}
async function runCaseT(eng, c, hooks) {
  const x = await runCase(eng, c, hooks);
  if (/^wrong_/.test(x.outcome) && x.sql && ['set', 'setvals', 'scalar'].includes(c[3])) {
    try { if (tolerant(c[3], (await hooks.execute(x.sql)).rows, await hooks.truth(c[4]))) { x.outcome = 'correct'; x.tolerant = true; } } catch (e) { /* 그대로 오답 */ }
  }
  return x;
}
module.exports = { runCaseT, tolerant };
