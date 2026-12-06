// node tests/run.js <cases.json> [-v] [--out 결과.json]   (DB 환경변수로 DB 지정, LEX 환경변수로 사전 파일 지정)
const path = require('path');
const KoSQL = require('../static/kosql/kosql.js');
const { runCase } = require('../static/kosql/regress.js');
const { openDb, addTables, hooksFor, REF_DATE } = require('./lib_db.js');
const args = process.argv.slice(2), opt = (k) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : null; };
const db = openDb();
const cases = require(path.resolve(args[0]));
const eng = addTables(new KoSQL({ refDate: REF_DATE, lexicon: process.env.LEX ? require(path.resolve(process.env.LEX)) : {} }), db);
const hooks = hooksFor(db);
(async () => {
  const tally = {}, byCat = {}, rows = [];
  for (const c of cases) {
    const r = await runCase(eng, c, hooks), { outcome, cat, q: qn } = r;
    tally[outcome] = (tally[outcome] || 0) + 1;
    (byCat[cat] ||= {})[outcome] = (byCat[cat][outcome] || 0) + 1;
    rows.push(r);
    if (args.includes('-v') || (outcome !== 'correct')) console.log(`${outcome.padEnd(18)} [${cat}] ${qn}\n     ${r.sql || r.reason}${r.error ? '\n     ERR ' + r.error : ''}${r.notes?.length ? '\n     ' + r.notes.join(' | ') : ''}${r.warnings?.length ? '\n     ⚠ ' + r.warnings.join(' | ') : ''}`);
  }
  console.log('\n분류별:', JSON.stringify(byCat));
  console.log('합계:', JSON.stringify(tally), `정답률 ${((tally.correct || 0) * 100 / cases.length).toFixed(1)}% (${tally.correct || 0}/${cases.length})`);
  console.log(`확정(✅) 등급 오답 = ${tally.wrong_confirmed || 0}`);
  if (opt('--out')) require('fs').writeFileSync(opt('--out'), JSON.stringify({ tally, byCat, rows }, null, 1));
})();
