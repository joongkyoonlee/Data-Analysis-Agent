// 전체 회귀시험: node tests/run_all.js [--learned] [--lex 사전.json] [--cases 승인문항.json]
//  기본 세트 전부(문항 수는 README)를 돌린다. --learned 이면 이 PC의 learned_lexicon.json 과 lexicon_cases.json 까지 포함한다
//  ('사전 관리' 화면의 회귀시험과 같은 채점 규칙: static/kosql/regress.js)
const fs = require('fs'), path = require('path');
const KoSQL = require('../static/kosql/kosql.js');
const { runSets } = require('../static/kosql/regress.js');
const { openDb, addTables, hooksFor, REF_DATE } = require('./lib_db.js');
const args = process.argv.slice(2), opt = (k) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : null; };
const ROOT = path.join(__dirname, '..');
const SETS = ['original', 'public_test', 'holdout', 'blind2', 'real3', 'real4', 'real5', 'dict_check', 'guard_check', 'overview_check', 'analysis_check'];
const readJ = (f, d) => (f && fs.existsSync(f) ? JSON.parse(fs.readFileSync(f, 'utf8')) : d);
const lexFile = opt('--lex') || (args.includes('--learned') ? path.join(ROOT, 'learned_lexicon.json') : null);
const casesFile = opt('--cases') || (args.includes('--learned') ? path.join(ROOT, 'lexicon_cases.json') : null);
const db = openDb();
const eng = addTables(new KoSQL({ refDate: REF_DATE, lexicon: readJ(lexFile, {}) }), db);
const sets = SETS.map((n) => ({ name: n, cases: readJ(path.join(__dirname, n + '.json'), []) }));
const extra = readJ(casesFile, []);
if (extra.length) sets.push({ name: '승인 문항', cases: extra });
(async () => {
  const r = await runSets(eng, sets, hooksFor(db));
  for (const s of r.sets) console.log(`${s.name.padEnd(12)} ${s.correct}/${s.total}`);
  for (const f of r.failures) console.log(`  ✗ [${f.set}] ${f.q} → ${f.outcome}\n     ${f.sql || f.reason}`);
  console.log(`합계 ${r.correct}/${r.total} 정답 · SQL 오류 ${r.sqlErrors} · 확정(✅) 오답 ${r.wrongConfirmed} → ${r.passed ? '통과' : '불통과'}`);
  process.exitCode = r.passed ? 0 : 1;
})();
