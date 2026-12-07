// 회차 측정: node tests/rounds/measure.js <회차번호> [--label 이름] [--sets dev,holdout] [-v] [--compare 이전label] [--freeze] [--log 메모]
//  --compare : 이전 측정(result_<label>.json)과 비교해 '맞던 문항이 틀려진 것(퇴행)'과 새로 맞힌 것을 보여 준다
//  --freeze  : 지금 맞힌 수정용(dev) 문항을 rNN/fixed.json 에 고정 → 이후 모든 변경에서 regress_rounds.js 로 재검증
//  --log     : docs/회차_추이.md 표에 한 줄 추가(회차·시점·엔진 커밋·정답률·확정 오답)
//  rNN/round.db(make_db.py로 만듦)로 수정용·보류 문항을 채점하고 rNN/result_<label>.json 저장 + 요약 출력.
//  채점 규칙은 static/kosql/regress.js(기존 질문 재검증과 같음). 정답 SQL은 문항 파일에 들어 있다.
const fs = require('fs'), path = require('path');
const ROOT = path.join(__dirname, '..', '..');
const KoSQL = require(path.join(ROOT, 'static/kosql/kosql.js'));
const { runCaseT } = require('./grade.js');
const { openDb, addTables, hooksFor, REF_DATE } = require(path.join(ROOT, 'tests/lib_db.js'));
const args = process.argv.slice(2), opt = (k, d) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : d; };
const r = +args[0], RD = path.join(__dirname, 'r' + String(r).padStart(2, '0'));
const label = opt('--label', 'now'), sets = opt('--sets', 'dev,holdout').split(',');
const db = openDb(path.join(RD, 'round.db'));
const eng = addTables(new KoSQL({ refDate: REF_DATE, lexicon: process.env.LEX ? require(path.resolve(process.env.LEX)) : {} }), db);
const hooks = hooksFor(db);
const K = ['correct', 'refused', 'wrong_assumed', 'wrong_confirmed', 'error'];
const KO = { correct: '정답', refused: '답변불가', wrong_assumed: '추정(🟡) 오답', wrong_confirmed: '확정(✅) 오답', error: 'SQL 오류' };
(async () => {
  const out = { round: r, label, at: new Date().toISOString(), sets: {} };
  for (const s of sets) {
    const cases = JSON.parse(fs.readFileSync(path.join(RD, s + '.json'), 'utf8'));
    const rows = [], tally = {}, byType = {};
    for (const c of cases) {
      const x = await runCaseT(eng, c, hooks);
      const o = K.includes(x.outcome) ? x.outcome : (x.outcome.startsWith('wrong_') ? 'wrong_assumed' : x.outcome);
      x.o = o; rows.push(x);
      tally[o] = (tally[o] || 0) + 1;
      const tp = c[0].slice(0, 3); (byType[tp] ||= { name: c[0].slice(4), n: 0 })[o] = (byType[tp][o] || 0) + 1; byType[tp].n++;
      if (args.includes('-v') && o !== 'correct') console.log(`${KO[o]} [${c[0]}] ${c[1]} · ${c[2]}\n     ${x.sql || x.reason}`);
    }
    out.sets[s] = { total: cases.length, tally, byType, rows };
    const pct = (k) => ((tally[k] || 0) * 100 / cases.length).toFixed(1);
    console.log(`\n[${s}] ${cases.length}문항 · ` + K.map((k) => `${KO[k]} ${tally[k] || 0}(${pct(k)}%)`).join(' · '));
  }
  const all = Object.values(out.sets);
  console.log('\n유형별(수정용+보류) 정답/전체 · 확정 오답');
  const types = {};
  for (const s of all) for (const [k, v] of Object.entries(s.byType)) { const t = (types[k] ||= { name: v.name, n: 0, correct: 0, wrong_confirmed: 0, refused: 0 }); t.n += v.n; t.correct += v.correct || 0; t.wrong_confirmed += v.wrong_confirmed || 0; t.refused += v.refused || 0; }
  for (const k of Object.keys(types).sort()) { const t = types[k]; console.log(`  ${k} ${t.name.padEnd(16)} ${t.correct}/${t.n}  답변불가 ${t.refused}  확정오답 ${t.wrong_confirmed}`); }
  out.types = types;
  fs.writeFileSync(path.join(RD, `result_${label}.json`), JSON.stringify(out, null, 1));
  const prevLabel = opt('--compare', null);
  if (prevLabel) {
    const prev = JSON.parse(fs.readFileSync(path.join(RD, `result_${prevLabel}.json`), 'utf8'));
    for (const s of sets) {
      if (!prev.sets[s]) continue;
      const was = new Map(prev.sets[s].rows.map((x) => [x.table + '|' + x.q, x.o]));
      const down = out.sets[s].rows.filter((x) => was.get(x.table + '|' + x.q) === 'correct' && x.o !== 'correct');
      const up = out.sets[s].rows.filter((x) => was.has(x.table + '|' + x.q) && was.get(x.table + '|' + x.q) !== 'correct' && x.o === 'correct');
      console.log(`\n[${s}] ${prevLabel} 대비: 새로 맞힘 ${up.length} · 퇴행(맞던 것이 틀림) ${down.length}`);
      for (const x of down) console.log(`  ✗ ${x.cat} ${x.table} · ${x.q} → ${KO[x.o]}\n     ${x.sql || x.reason}`);
    }
  }
  if (args.includes('--freeze') && out.sets.dev) {
    const cases = JSON.parse(fs.readFileSync(path.join(RD, 'dev.json'), 'utf8'));
    const ok = new Set(out.sets.dev.rows.filter((x) => x.o === 'correct').map((x) => x.table + '|' + x.q));
    const fixed = cases.filter((c) => ok.has(c[1] + '|' + c[2]));
    fs.writeFileSync(path.join(RD, 'fixed.json'), JSON.stringify(fixed, null, 0).replace(/\],\[/g, '],\n['));
    console.log(`\n고정: 수정용 ${fixed.length}문항 → ${path.join(RD, 'fixed.json')} (이후 regress_rounds.js 로 재검증)`);
  }
  if (args.includes('--log')) {
    const f = path.join(ROOT, 'docs', '회차_추이.md');
    let commit = '?'; try { commit = require('child_process').execSync('git rev-parse --short HEAD', { cwd: ROOT }).toString().trim(); } catch (e) { /* git 없음 */ }
    const cell = (s) => { const t = out.sets[s]; if (!t) return '-'; const c = t.tally.correct || 0; return `${c}/${t.total} (${(c * 100 / t.total).toFixed(1)}%)`; };
    const wc = (s) => (out.sets[s] ? out.sets[s].tally.wrong_confirmed || 0 : '-');
    const rf = (s) => (out.sets[s] ? out.sets[s].tally.refused || 0 : '-');
    const line = `| r${String(r).padStart(2, '0')} | ${out.at.slice(0, 16).replace('T', ' ')} | ${commit} | ${label} | ${cell('dev')} | ${wc('dev')} | ${rf('dev')} | ${cell('holdout')} | ${wc('holdout')} | ${rf('holdout')} | ${opt('--log', '')} |`;
    fs.appendFileSync(f, line + '\n');
    console.log('추이표에 추가:', line);
  }
})();
