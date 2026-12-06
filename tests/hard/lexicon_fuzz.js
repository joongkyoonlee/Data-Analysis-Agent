// 하드 테스트(사전 무작위 주입): node tests/hard/lexicon_fuzz.js [unknown]
//  전체: 시험 질문 속 아무 말(아는 말 포함)을 무작위 컬럼·값·건수대상으로 사전에 넣어 봄 → 회귀시험이 막는지, ✅확정인데 답이 바뀌는 일이 없는지
//  unknown: 실제로 답변불가였던 단어만(사전 관리 화면·서버가 허용하는 범위)
// 하드 테스트 1: 사전 1건을 무작위·악의적으로 넣었을 때 (a) ✅확정인데 답이 바뀌는 경우가 있는지 (b) 회귀시험이 답을 바꾼 사전을 모두 막는지
const KoSQL = require('../../static/kosql/kosql.js');
const R = require('../../static/kosql/lexreview.js');
const { runCase } = require('../../static/kosql/regress.js');
const { openDb, addTables, hooksFor } = require('../lib_db.js');
const db = openDb(), H = hooksFor(db);
const SETS=['original','public_test','holdout','blind2','real3','real4','real5','dict_check','guard_check','overview_check','analysis_check'];
const cases = SETS.flatMap(n=>require('../'+n+'.json'));
const base = addTables(new KoSQL({refDate:'2026-12-03'}), db);
const mk = (lex)=>addTables(new KoSQL({refDate:'2026-12-03',lexicon:lex}),db);
let seed=7; const rnd=(n)=>{seed=(seed*1103515245+12345)%2147483648; return seed%n;};
(async()=>{
  const baseOut = new Map(); for (const c of cases) { const r = base.toSQL(c[2],{table:c[1]}); baseOut.set(c, r.ok ? r.sql + JSON.stringify(r.ir.analysis||'') : 'REFUSED'); }
  // 단어 모으기: 시험 질문 속 2~4글자 조각(알려진 말 포함 = 기존 어휘를 덮어쓰는 공격)
  const combos=[];
  for (const c of cases) {
    const T = base.tables[c[1]]; const toks = c[2].match(/[가-힣]{2,6}/g)||[];
    for (const w0 of toks) for (const w of [w0, w0.slice(0,2)]) {
      if (w.length<2) continue;
      const cols = T.columns.map(x=>x.name); const tc = T.columns.filter(x=>x.values&&x.values.length);
      const pick = rnd(3);
      if (pick===0) combos.push({op:'add',table:c[1],word:w,kind:'col',col:cols[rnd(cols.length)]});
      else if (pick===1 && tc.length) { const x=tc[rnd(tc.length)]; combos.push({op:'add',table:c[1],word:w,kind:'value',col:x.name,value:x.values[rnd(x.values.length)]}); }
      else combos.push({op:'add',table:c[1],word:w,kind:'entity'});
    }
  }
  if (process.argv[2]==="unknown") { const unk=new Set(); for (const c of cases){const r=base.toSQL(c[2],{table:c[1]}); if(!r.ok) for(const w of r.unknown||[]) unk.add(c[1]+"|"+w);} for (const c of cases){const r=base.toSQL(c[2],{table:c[1]}); if(r.ok||!r.unknown) continue; const T=base.tables[c[1]]; for(const w of r.unknown){ if(!/^[가-힣A-Za-z0-9]{2,20}$/.test(w)) continue; for(const x of T.columns){combos.push({op:"add",table:c[1],word:w,kind:"col",col:x.name}); if(x.values) for(const v of x.values.slice(0,6)) combos.push({op:"add",table:c[1],word:w,kind:"value",col:x.name,value:v});} combos.push({op:"add",table:c[1],word:w,kind:"entity"});}} combos.splice(0, combos.length, ...combos.filter(o=>unk.has(o.table+"|"+o.word))); }
  const seen=new Set(); const uniq=combos.filter(o=>{const k=JSON.stringify(o); if(seen.has(k)) return false; seen.add(k); return true;});
  let confirmedChanged=0, changedButPassed=0, blocked=0, passed=0, examples=[];
  for (const op of uniq) {
    const eng = mk(R.applyOp({},op));
    const touched = cases.filter(c=>c[1]===op.table && c[2].includes(op.word));
    let changed=false, ok=true;
    for (const c of touched) {
      const r = eng.toSQL(c[2],{table:c[1]}); const sql = r.ok ? r.sql + JSON.stringify(r.ir.analysis||'') : 'REFUSED';   // 통계 분석은 고른 함수·변수까지 비교
      if (sql!==baseOut.get(c)) { changed=true; if (r.ok && r.ir.grade==='confirmed') { confirmedChanged++; examples.push(['확정인데 바뀜',op,c[2]]); } }
      const out = await runCase(eng,c,H); if (out.outcome!=='correct') ok=false;
    }
    if (ok) { passed++; if (changed) { changedButPassed++; if (examples.length<12) examples.push(['답이 바뀌었는데 시험 통과',op.word,op.kind,op.col||'',op.value||'',touched.map(c=>c[2]).slice(0,2)]); } }
    else blocked++;
  }
  console.log(JSON.stringify({시도한_사전:uniq.length, 회귀시험_차단:blocked, 통과:passed, 통과했는데_답이바뀜:changedButPassed, 확정등급인데_답이바뀜:confirmedChanged}));
  for (const e of examples) console.log(JSON.stringify(e));
})();
