// 명령창 시험용 공통: DB 열기 + 표 정보(프로파일) 만들기 + 실행 hooks
const path = require('path');
const { DatabaseSync } = require('node:sqlite');
const Q = (s) => '"' + s.replace(/"/g, '""') + '"';
function openDb(file) { return new DatabaseSync(file || process.env.DB || path.join(__dirname, '..', 'business_data.db'), { readOnly: true }); }
function addTables(eng, db) {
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
  return eng;
}
function hooksFor(db) {
  return {
    execute: async (sql) => { const rows = db.prepare(sql).all(); return { rows, columns: rows.length ? Object.keys(rows[0]) : [] }; },
    truth: async (sql) => db.prepare(sql).all(),
  };
}
module.exports = { openDb, addTables, hooksFor, REF_DATE: '2026-12-03' };
