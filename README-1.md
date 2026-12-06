# kosql.js — LLM 없는 한국어 Text-to-SQL 라이브러리 (v0.1 프로토타입)

질문을 **의미프레임(IR)** 으로 바꾼 뒤 SQL로 **컴파일**합니다. SQL을 미리 만들어 두고 고르는 방식이 아닙니다.
외부 의존성·LLM·인터넷이 필요 없고, 같은 질문에는 항상 같은 SQL을 냅니다.

```
질문 → ① 스키마 링킹(컬럼명·동의어·실제 데이터 값·업무 지표)
     → ② 문법 규칙(X별=묶음, A와 B=IN, ~가 아닌=부정, 상위 N=정렬·제한, 2026년 상반기=기간, A 대비 B=비교, 400만원 이상=수치조건, 비중=구성비)
     → ③ 의미프레임 IR {table, measures, groupBy, filters, order, limit, intent}
     → ④ SQL 컴파일(SQLite)  +  ⑤ 사람이 읽는 설명문
     → 해석 못 한 단어가 있으면 SQL을 내지 않고 "모른다"고 답함
```

## 사용법
```js
const KoSQL = require('./kosql.js');               // 브라우저: <script src="kosql.js"> → window.KoSQL
const eng = new KoSQL({ lexicon: require('./lexicon.sample.js') });
eng.addTable(KoSQL.profileFromRows('sales', rows)); // 행 배열 → 컬럼 역할·값 사전 자동 생성
const r = eng.toSQL('서울과 부산 매출 비교', { table: 'sales' });
// r.sql, r.explanation, r.ir, r.confidence  /  실패 시 r.ok=false, r.reason
```
- `lexicon.sample.js`: 업무 지식(테이블 명사, 지표 계산식, 값 동의어, 날짜 별칭). 코드가 아닌 **설정**으로 확장합니다.
- `{ lenient: true }`: 모르는 단어가 있어도 해석 가능한 부분만으로 SQL 생성(경고 포함).
- `demo.html`: CSV를 올려 브라우저에서 바로 시험(인터넷 불필요).

## 검증 (node test/run.js <셋> [--no-lexicon])
| 테스트셋 | 기존 룰 엔진(app.py) | kosql 사전 ON | kosql 사전 OFF |
|---|---|---|---|
| 기존 회귀셋 42문항 | 14/42 (33.3%) | 42/42, 오답 0 | 23/42, 오답 0, 거절 19 |
| 사전 작성 전 고정한 보류셋 22문항 (한글 컬럼 표 5문항 포함) | — | 22/22, 오답 0 | 16/22, 오답 0, 거절 6 |

채점은 기존 `tests/text2sql_testset.py`와 같은 방식(정답 SQL 실행 결과와 비교)입니다.

## 한계 (v0.1)
- 단일 테이블만 지원(JOIN 없음), SQLite 방언만 지원.
- 보류셋도 엔진 작성자가 만든 것이라 독립 평가가 아닙니다. 다른 사람이 쓴 질문으로 다시 재야 합니다.
- 사전이 없으면 업무 용어("민원", "처리완료율")를 모르고 거절합니다. 이것은 의도된 동작입니다(틀린 SQL보다 거절).
