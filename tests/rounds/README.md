# 회차(round) 방식: 공공부문 분석 상황을 누적·점진적으로 넓히기

매 회차 **새 가상 데이터 + 새 질문**으로 분석기를 재고, 틀린 것을 규칙·범용 사전으로 고친 뒤, 고친 문항을 누적 재검증 세트에 쌓습니다.
AI 모델은 쓰지 않습니다(규칙 엔진 단독). 원칙: 확정(✅) 오답 0 최우선, 모르면 답변불가, 가정이 들어가면 🟡추정 표시.

## 파일
| 파일 | 하는 일 |
|---|---|
| `catalog.py` | 상황 카탈로그(도메인 8종 × 질문 유형). 사람용 요약: `docs/공공부문_상황_카탈로그.md` |
| `gen_round.py N` | N회차 데이터·문항 생성(시드 고정 → 같은 N이면 같은 파일) → `rNN/csv`, `rNN/dev.json`(수정용), `rNN/holdout.json`(보류), `rNN/meta.json` |
| `make_db.py N` | `rNN/csv`를 실제 업로드 경로(app.py /upload)로 넣어 `rNN/round.db` 생성(커밋 안 함) |
| `measure.js N` | 수정용·보류 채점 → `rNN/result_<label>.json`, 유형별 표. `--compare`(퇴행 확인) `--freeze`(맞힌 수정용 문항 고정) `--log`(추이표 기록) |
| `regress_rounds.js` | 모든 회차의 `fixed.json`을 다시 채점(퇴행 0이어야 통과) |
| `grade.js` | 채점(기존 regress.js + 보조 열 허용) |

## 한 회차 절차
1. **카탈로그 증분**: 직전 회차·실사용 사례(사용자 캡처, 답변불가 로그)에서 나온 새 상황을 `catalog.py`에 *추가*(표현·유형·도메인 후보). 기존 항목은 바꾸지 않음.
2. **생성·측정(고치기 전)**
   ```
   python tests/rounds/gen_round.py N
   python tests/rounds/make_db.py N
   node tests/rounds/measure.js N --label before --log "고치기 전"
   ```
3. **수정**: `rNN/dev.json`의 실패만 보고 엔진 규칙·범용 사전을 고침. **`holdout.json`은 열어 보지 않음**(처음 보는 질문에 대한 실제 실력 측정용). 이전 회차 수정용 질문과 글자까지 같은 질문은 생성기가 보류 세트에서 자동으로 뺌.
4. **재검증(전부 통과해야 반영)**
   ```
   node tests/run_all.js                       # 기존 질문 재검증(360문항)
   DB=tests/unseen/unseen.db node tests/run.js tests/coverage_unseen.json
   node tests/rounds/regress_rounds.js         # 지난 회차들에서 고친 문항
   node tests/rounds/measure.js N --label after --compare before --freeze --log "수정 후"
   ```
   확정 오답이 수정용·보류 모두 0이 될 때까지 고치거나, 못 고치는 유형은 답변불가로 막음.
5. **반영**: 변경내역 문서 → 새 브랜치 → PR → 사용자 확인 후 main 병합 → PC 폴더 동기화.

## 지표 (docs/회차_추이.md)
- 정답률(수정용 / 보류), 확정 오답 수, 답변불가 수. 보류 정답률이 '처음 보는 질문' 실력.
- 커버율 = 카탈로그 유형 중 보류 세트에서 정답이 하나라도 나온 유형의 비율(유형별 표는 measure.js 출력).
