// 회차 누적 재검증: node tests/rounds/regress_rounds.js
//  모든 회차의 fixed.json(그 회차에서 고친 뒤 맞힌 수정용 문항)을 그 회차 DB로 다시 채점한다.
//  전부 정답이어야 통과(퇴행 0). 각 회차 DB가 없으면 먼저 python tests/rounds/make_db.py <회차> 로 만든다.
//  기존 질문 재검증(node tests/run_all.js)과 함께 돌려, 둘 다 통과할 때만 엔진·사전 변경을 반영한다.
const fs = require('fs'), path = require('path');
const ROOT = path.join(__dirname, '..', '..');
const KoSQL = require(path.join(ROOT, 'static/kosql/kosql.js'));
const { runCaseT } = require('./grade.js');
const { openDb, addTables, hooksFor, REF_DATE } = require(path.join(ROOT, 'tests/lib_db.js'));
(async () => {
  let total = 0, bad = 0, wc = 0;
  for (const d of fs.readdirSync(__dirname).filter((x) => /^r\d\d$/.test(x)).sort()) {
    const RD = path.join(__dirname, d), ff = path.join(RD, 'fixed.json');
    if (!fs.existsSync(ff)) continue;
    if (!fs.existsSync(path.join(RD, 'round.db'))) { console.log(`${d}: round.db 없음 → python tests/rounds/make_db.py ${+d.slice(1)}`); process.exitCode = 1; continue; }
    const db = openDb(path.join(RD, 'round.db')), hooks = hooksFor(db);
    const eng = addTables(new KoSQL({ refDate: REF_DATE, lexicon: {} }), db);
    const cases = JSON.parse(fs.readFileSync(ff, 'utf8'));
    let ok = 0;
    for (const c of cases) {
      const x = await runCaseT(eng, c, hooks);
      if (x.outcome === 'correct') ok++; else { bad++; if (x.outcome === 'wrong_confirmed') wc++; console.log(`  ✗ [${d}] ${c[0]} ${c[1]} · ${c[2]} → ${x.outcome}\n     ${x.sql || x.reason}`); }
    }
    total += cases.length;
    console.log(`${d} ${ok}/${cases.length}`);
  }
  console.log(`회차 누적 재검증 ${total - bad}/${total} · 확정(✅) 오답 ${wc} → ${bad ? '불통과' : '통과'}`);
  if (bad) process.exitCode = 1;
})();
