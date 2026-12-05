/*!
 * lexreview.js — 답변불가 단어 → 사전 보강 순환(수집 → 후보 제안 → 승인 → 회귀시험)의 규칙 부분
 *  AI 모델을 쓰지 않는다. 후보는 '글자 겹침'만으로 고르고, 반영은 담당자 승인 + 회귀시험 통과 후에만 한다.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.KoLexReview = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';
  const WORD_OK = /^[가-힣A-Za-z0-9]{2,20}$/;          // 실제 단어만 (엔진이 만든 '얼마(어떤 금액?)' 같은 설명은 제외)
  const ID_LIKE = /(번호|연번|순번|코드|우편|^id$|_id$|^no$|_no$|code)/i;
  const WEAK_CHAR = /[한된는은을를이가의에로과와도만하되]/; // 조사·어미 글자 (이것만 겹치면 후보로 보지 않음)

  /** 1단계 수집: 질문 기록(question_log.jsonl 줄들) → 표·단어별 묶음 (빈도순) */
  function collect(entries, { lexicon = {}, decided = [] } = {}) {
    const done = new Set(decided.map((d) => d.table + '\u0001' + d.word));
    const has = (t, w) => (lexicon.columnAliases?.[t] && w in lexicon.columnAliases[t]) || (lexicon.valueSynonyms?.[t] && w in lexicon.valueSynonyms[t]) || (lexicon.tableNouns?.[t] || []).includes(w);
    const map = new Map();
    for (const e of entries) {
      if (!e || e.type !== 'answer' || e.grade !== 'refused' || !Array.isArray(e.unknown) || !e.table || !e.question) continue;
      for (const w of new Set(e.unknown)) {
        if (!WORD_OK.test(w) || !String(e.question).includes(w)) continue;
        const k = e.table + '\u0001' + w;
        if (done.has(k) || has(e.table, w)) continue;
        if (!map.has(k)) map.set(k, { table: e.table, word: w, count: 0, questions: [], last: '' });
        const it = map.get(k); it.count++;
        if (!it.questions.includes(e.question)) it.questions.push(e.question);
        if ((e.time || '') > it.last) it.last = e.time || '';
      }
    }
    return [...map.values()].sort((a, b) => b.count - a.count || (b.last > a.last ? 1 : b.last < a.last ? -1 : 0) || a.word.localeCompare(b.word));
  }

  /** 가장 긴 공통 연속 글자 */
  function lcs(a, b) {
    a = String(a).toLowerCase(); b = String(b).toLowerCase(); let best = '';
    for (let i = 0; i < a.length; i++) for (let j = i + best.length + 1; j <= a.length; j++) { const s = a.slice(i, j); if (b.includes(s)) best = s; else break; }
    return best;
  }
  const bigrams = (s) => { s = String(s).toLowerCase().replace(/\s+/g, ''); const o = []; for (let i = 0; i < s.length - 1; i++) o.push(s.slice(i, i + 2)); return o; };
  function dice(a, b) {
    const A = bigrams(a), B = bigrams(b); if (!A.length || !B.length) return 0;
    const pool = [...B]; let hit = 0; for (const x of A) { const i = pool.indexOf(x); if (i >= 0) { hit++; pool.splice(i, 1); } }
    return (2 * hit) / (A.length + B.length);
  }
  function score(word, target) {
    const common = lcs(word, target);
    if (common.length < 2 || [...common].every((ch) => WEAK_CHAR.test(ch))) return null;   // 두 글자 이상 겹칠 때만 (한 글자 겹침은 잡음)
    const s = 0.6 * (common.length / Math.max(String(word).length, 1)) + 0.4 * dice(word, target);
    return { common, score: Math.round(s * 100) / 100 };
  }

  /** 2단계 후보 제안: 단어와 글자가 겹치는 컬럼 이름·DB 값 (모델 없음, 규칙만). profile: {table, columns:[{name,type,values}]} */
  function suggest(word, profile, { max = 8 } = {}) {
    const out = [];
    for (const c of profile?.columns || []) {
      if (ID_LIKE.test(c.name)) continue;
      const s = score(word, c.name);
      if (s && s.common.length >= 2)
        out.push({ kind: 'col', col: c.name, score: s.score, why: `컬럼 이름 '${c.name}'과 글자 '${s.common}' 겹침` });
      if (c.type === 'text' && Array.isArray(c.values)) for (const v of c.values) {
        if (typeof v !== 'string' || v === word) continue;
        const sv = score(word, v);
        if (sv && sv.common.length >= 2) out.push({ kind: 'value', col: c.name, value: v, score: sv.score, why: `${c.name}의 값 '${v}'과 글자 '${sv.common}' 겹침` });
      }
    }
    out.sort((a, b) => b.score - a.score || (a.kind === 'col' ? -1 : 1));
    return out.slice(0, max);
  }

  const clone = (o) => JSON.parse(JSON.stringify(o || {}));
  /** 사전 변경 적용(원본은 바꾸지 않음). op: {op:'add'|'remove'|'keep', table, word, kind, col, value} */
  function applyOp(lexicon, op) {
    const L = clone(lexicon), t = op.table, w = op.word;
    const drop = () => {
      if (L.columnAliases?.[t]) delete L.columnAliases[t][w];
      if (L.valueSynonyms?.[t]) delete L.valueSynonyms[t][w];
      if (L.tableNouns?.[t]) L.tableNouns[t] = L.tableNouns[t].filter((x) => x !== w);
    };
    if (op.op === 'add') {
      drop();
      if (op.kind === 'col') ((L.columnAliases ||= {})[t] ||= {})[w] = op.col;
      else if (op.kind === 'value') ((L.valueSynonyms ||= {})[t] ||= {})[w] = [op.col, op.value];
      else if (op.kind === 'entity') ((L.tableNouns ||= {})[t] ||= []).push(w);
      else throw new Error('알 수 없는 종류: ' + op.kind);
    } else if (op.op === 'remove') drop();
    else if (op.op !== 'keep') throw new Error('알 수 없는 작업: ' + op.op);
    return L;
  }
  /** 사전에 등록된 항목 목록 */
  function entries(lexicon) {
    const o = [];
    for (const [t, m] of Object.entries(lexicon.columnAliases || {})) for (const [w, c] of Object.entries(m)) o.push({ table: t, word: w, kind: 'col', col: c });
    for (const [t, m] of Object.entries(lexicon.valueSynonyms || {})) for (const [w, [c, v]] of Object.entries(m)) o.push({ table: t, word: w, kind: 'value', col: c, value: v });
    for (const [t, a] of Object.entries(lexicon.tableNouns || {})) for (const w of a) o.push({ table: t, word: w, kind: 'entity' });
    return o;
  }
  const describe = (e) => (e.kind === 'col' ? `항목 '${e.col}'` : e.kind === 'value' ? `조건 ${e.col}='${e.value}'` : e.kind === 'entity' ? "'건수'를 세는 대상(표의 행 1건)" : '답변불가 유지');
  const caseTag = (op) => (op.op === 'keep' ? '답변불가유지:' : '사전승인:') + op.word;

  return { collect, suggest, lcs, dice, applyOp, entries, describe, caseTag };
});
