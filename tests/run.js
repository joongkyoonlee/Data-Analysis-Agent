// node tests/run.js <cases.json> [-v] [--out 결과.json]   (DB 환경변수로 DB 지정)
const { DatabaseSync } = require('node:sqlite');
const KoSQL = require('../static/kosql/kosql.js');
const args = process.argv.slice(2), opt = (k) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : null; };
const db = new DatabaseSync(process.env.DB || require('path').join(__dirname, '..', 'business_data.db'), { readOnly: true });
const cases = require(require('path').resolve(args[0]));
const eng = new KoSQL({ refDate: '2026-12-03', lexicon: process.env.LEX ? require(process.env.LEX) : {} });
const Q = (s) => '"' + s.replace(/"/g, '""') + '"';
for (const { name: t } of db.prepare("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").all()) {
  const columns = db.prepare(`PRAGMA table_info(${Q(t)})`).all().map((c) => {
    const C = Q(c.name), s = db.prepare(`SELECT COUNT(DISTINCT ${C}) d, MIN(${C}) mn, MAX(${C}) mx, SUM(${C} IS NULL) nl FROM ${Q(t)}`).get();
    const type = /INT|REAL|NUM/i.test(c.type) ? 'number' : 'text';
    return { name: c.name, type, distinct: s.d, nulls: s.nl, min: type === 'number' ? s.mn : null, max: type === 'number' ? s.mx : null,
      minDate: type === 'text' ? s.mn : null, maxDate: type === 'text' ? s.mx : null,
      sample: db.prepare(`SELECT ${C} v FROM ${Q(t)} WHERE ${C} IS NOT NULL LIMIT 1`).get()?.v,
      values: type === 'text' && s.d <= 300 ? db.prepare(`SELECT DISTINCT ${C} v FROM ${Q(t)} WHERE ${C} IS NOT NULL`).all().map((r) => r.v) : null };
  });
  eng.addTable({ table: t, columns });
}
const hooks = {
  execute: async (sql) => { const st = db.prepare(sql); const rows = st.all(); return { rows, columns: rows.length ? Object.keys(rows[0]) : [] }; },
};
const norm = (rows) => rows.map((r) => Object.values(r).map((v) => (typeof v === 'number' && !Number.isInteger(v) ? Math.round(v * 100) / 100 : v)));
// 행 안의 열 순서는 무시(같은 정보면 정답). top1은 첫 열 대신 '정답 값이 첫 행에 있는지'로 본다
const bag = (r) => r.map((v) => JSON.stringify(v)).sort();
const S = (a) => JSON.stringify(a.map((r) => JSON.stringify(bag(r))).sort());
function grade(mode, got, want) {
  got = norm(got); want = norm(want);
  if (mode === 'top1') return got.length > 0 && got[0].includes(want[0][0]);
  if (mode === 'scalar') return got.length === 1 && JSON.stringify(got[0].slice(-1)) === JSON.stringify(want[0].slice(-1));
  if (mode === 'contains') { const flat = got.flat().map((v) => JSON.stringify(v)); return want[0].every((v) => flat.includes(JSON.stringify(v))); }
  if (mode === 'setvals') return S(got.map((r) => r.slice(-1))) === S(want.map((r) => r.slice(-1)));
  return S(got) === S(want);
}
(async () => {
  const tally = {}, byCat = {}, rows = [];
  for (const [cat, table, qn, mode, truth, flag] of cases) {
    const r = await eng.ask(qn, { table }, hooks);
    let outcome;
    if (mode === 'reject' || mode === 'pii') outcome = r.grade === 'refused' ? 'correct' : `wrong_${r.grade}`;
    else if (r.grade === 'refused') outcome = 'refused';
    else if (r.grade === 'error') outcome = 'error';
    else {
      const ok = grade(mode, r.result.rows, db.prepare(truth).all());
      outcome = ok ? 'correct' : `wrong_${r.grade}`;
      if (ok && flag === 'warn' && !(r.warnings || []).length) outcome = 'correct_nowarn';
    }
    tally[outcome] = (tally[outcome] || 0) + 1;
    (byCat[cat] ||= {})[outcome] = (byCat[cat][outcome] || 0) + 1;
    rows.push({ cat, q: qn, outcome, grade: r.grade, engine: r.engine, sql: r.sql, reason: r.reason, warnings: r.warnings, notes: r.notes, error: r.error });
    if (args.includes('-v') || (outcome !== 'correct')) console.log(`${outcome.padEnd(18)} [${cat}] ${qn}\n     ${r.sql || r.reason}${r.error ? '\n     ERR ' + r.error : ''}${r.notes?.length ? '\n     ' + r.notes.join(' | ') : ''}${r.warnings?.length ? '\n     ⚠ ' + r.warnings.join(' | ') : ''}`);
  }
  console.log('\n분류별:', JSON.stringify(byCat));
  console.log('합계:', JSON.stringify(tally), `정답률 ${((tally.correct || 0) * 100 / cases.length).toFixed(1)}% (${tally.correct || 0}/${cases.length})`);
  const unflagged = Object.entries(tally).filter(([k]) => k === 'wrong_confirmed').reduce((a, [, v]) => a + v, 0);
  console.log(`확정(✅) 등급 오답 = ${unflagged}`);
  if (opt('--out')) require('fs').writeFileSync(opt('--out'), JSON.stringify({ tally, byCat, rows }, null, 1));
})();
