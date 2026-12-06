# 하드 테스트(사전 관리 서버): python tests/hard/lexicon_server_test.py
#  저장소를 임시 폴더에 복사해서 돌리므로 실제 사전·기록 파일은 건드리지 않는다
import sys, os, json, threading, sqlite3, shutil, tempfile
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
TMP = os.path.join(tempfile.mkdtemp(), 'app')
shutil.copytree(SRC, TMP, ignore=shutil.ignore_patterns('.git', 'wheels', 'logs', 'learned_lexicon.json', 'lexicon_cases.json', 'lexicon_history', '__pycache__'))
os.chdir(TMP); sys.path.insert(0, TMP)
os.environ['OPEN_BROWSER'] = '0'
import app as A
from lexicon_admin import TEST_SETS
BASE = sum(len(json.load(open(os.path.join('tests', n + '.json'), encoding='utf-8'))) for n in TEST_SETS)   # 기본 회귀시험 문항 수(세트가 늘어도 맞게)
c = A.app.test_client()
res = []
def chk(name, cond, extra=''):
    res.append((name, bool(cond))); print(('OK  ' if cond else 'FAIL'), name, extra)
st = lambda: c.get('/api/lexicon/state').get_json()
# 로그 심기: 답변불가 질문 2건 + 깨진 줄
os.makedirs('logs', exist_ok=True)
with open('logs/question_log.jsonl', 'w', encoding='utf-8') as f:
    f.write(json.dumps({"type":"answer","grade":"refused","table":"complaints","question":"미처리 민원 건수","unknown":["미처리"]}, ensure_ascii=False)+"\n")
    f.write("{깨진 줄\n\n")
    f.write(json.dumps({"type":"answer","grade":"refused","table":"complaints","question":"악성 민원 몇 건?","unknown":["악성"]}, ensure_ascii=False)+"\n")
s = st(); chk('깨진 로그 줄이 있어도 상태 조회', len(s['refused']) == 2)
OP = {"op":"add","table":"complaints","word":"미처리","kind":"value","col":"status","value":"처리중"}
lex = {"valueSynonyms":{"complaints":{"미처리":["status","처리중"]}}}
case = ["사전승인:미처리","complaints","미처리 민원 건수","set","SELECT COUNT(*) AS \"건수\" FROM \"complaints\" WHERE \"status\" = '처리중';",None]
good = lambda **k: {"baseVersion": s['version'], "op": OP, "lexicon": lex, "cases": [case], "report": {"passed": True, "total": BASE + 1, "correct": BASE + 1}, **k}
def post(body, remote='127.0.0.1'):
    r = c.post('/api/lexicon/commit', json=body, environ_base={'REMOTE_ADDR': remote}); return r.status_code, (r.get_json(silent=True) or {})
# 원격 차단
chk('다른 PC에서 사전 관리 화면 차단', c.get('/lexicon', environ_base={'REMOTE_ADDR':'10.0.0.5'}).status_code == 403)
chk('다른 PC에서 상태 조회 차단', c.get('/api/lexicon/state', environ_base={'REMOTE_ADDR':'10.0.0.5'}).status_code == 403)
chk('다른 PC에서 반영 차단', post(good(), '10.0.0.5')[0] == 403)
chk('다른 PC에서도 분석 화면은 열림', c.get('/', environ_base={'REMOTE_ADDR':'10.0.0.5'}).status_code == 200)
chk('/api/learn 제거됨', c.post('/api/learn', json={}).status_code in (404, 405))
# 이상한 요청들 (500이 나면 안 됨)
bad = [
 ('빈 요청', {}), ('op 없음', {"op":{}}), ('작업 종류 이상', {"op":{"op":"drop","table":"complaints","word":"미처리"}}),
 ('SQL 주입 단어', good(op={**OP, "word":"미'; DROP TABLE complaints;--"})),
 ('긴 단어', good(op={**OP, "word":"가"*50})), ('한 글자', good(op={**OP, "word":"미"})),
 ('없는 표', good(op={**OP, "table":"없는표"})), ('없는 컬럼', good(op={**OP, "col":"없음"})),
 ('없는 값', good(op={**OP, "value":"없는값'; --"})), ('컬럼 이름을 단어로', good(op={**OP, "word":"status"})),
 ('기록에 없는 단어(아는 말 덮어쓰기)', good(op={**OP, "word":"민원"})),
 ('종류 이상', good(op={**OP, "kind":"sql"})),
 ('사전 불일치', good(lexicon={})), ('사전에 다른 단어 끼워 넣기', good(lexicon={**lex, "columnAliases":{"complaints":{"악성":"region"}}})),
 ('시험 실패', good(report={"passed":False,"total":BASE + 1,"correct":BASE})), ('문항 수 축소', good(report={"passed":True,"total":BASE,"correct":BASE})),
 ('report 없음', good(report=None)), ('승인 문항 0개', good(cases=[], report={"passed":True,"total":BASE,"correct":BASE})),
 ('승인 문항에 다른 단어 질문', good(cases=[[case[0],case[1],"악성 민원 몇 건?",case[3],case[4],None]])),
 ('정답 SQL이 수정문', good(cases=[[*case[:4],"DELETE FROM complaints",None]])),
 ('정답 SQL 두 문장', good(cases=[[*case[:4],"SELECT 1; DELETE FROM complaints",None]])),
 ('cases가 문자열', good(cases="abc")), ('버전 틀림', good(baseVersion="x")),
]
for name, body in bad:
    code, j = post(body); chk('거절: '+name, code in (400, 409) and not j.get('success'), f'{code} {j.get("error","")[:60]}')
chk('거절 뒤 사전 파일 없음', not os.path.exists('learned_lexicon.json'))
# 정상 반영
code, j = post(good()); chk('정상 반영', code == 200 and j.get('success'), str(j)[:120])
chk('사전 파일 내용', json.load(open('learned_lexicon.json', encoding='utf-8')) == lex)
# 같은 버전으로 두 번째 반영 → 409 (동시 반영 방지)
code, j = post(good()); chk('이전 버전으로 재반영 차단', code == 409)
# 동시 반영 경쟁: 같은 base로 8개 스레드
s = st(); OP2 = {"op":"keep","table":"complaints","word":"악성"}; kc = ["답변불가유지:악성","complaints","악성 민원 몇 건?","reject",None,None]
body2 = {"baseVersion": s['version'], "op": OP2, "lexicon": lex, "cases": [case, kc], "report": {"passed":True,"total":BASE + 2,"correct":BASE + 2}}
out = []
def go():
    with A.app.test_client() as cc: out.append(cc.post('/api/lexicon/commit', json=body2, environ_base={'REMOTE_ADDR':'127.0.0.1'}).status_code)
ts = [threading.Thread(target=go) for _ in range(8)]; [t.start() for t in ts]; [t.join() for t in ts]
chk('동시 8건 중 정확히 1건만 반영', sorted(out).count(200) == 1 and sorted(out).count(409) == 7, str(sorted(out)))
cs = json.load(open('lexicon_cases.json', encoding='utf-8')); chk('승인문항 중복 없음', len(cs) == 2, str(len(cs)))
# 삭제: 관련 문항 정리
s = st(); OP3 = {"op":"remove","table":"complaints","word":"미처리"}
code, j = post({"baseVersion": s['version'], "op": OP3, "lexicon": {"valueSynonyms":{"complaints":{}}}, "cases": [kc], "report": {"passed":True,"total":BASE + 1,"correct":BASE + 1}})
chk('삭제 반영', code == 200, str(j)[:100])
s = st(); chk('삭제 후 큐에 다시 등장', any(d['word']=='미처리' for d in s['decided']) is False)
chk('이력 3건 + 백업', len(s['history']) == 3 and len([f for f in os.listdir('lexicon_history') if f.startswith('backup_')]) == 2)
# 파일 깨짐 대비: 사전 파일이 깨지면?
open('learned_lexicon.json','w').write('{broken')
r = c.get('/api/profile'); chk('사전 파일이 깨져도 분석 화면 정보는 열림', r.status_code == 200)
r = c.get('/api/lexicon/state'); chk('사전 파일이 깨지면 관리 화면은 복구 안내(500)', r.status_code == 500 and '복구' in r.get_json()['error'])
print('합계', sum(ok for _, ok in res), '/', len(res))
sys.exit(0 if all(ok for _, ok in res) else 1)
