"""
처음 보는 CSV 시험용 DB 만들기: tests/unseen/csv/*.csv 를 실제 업로드 경로(app.py /upload: 인코딩·제목 줄·쉼표 숫자 처리)로 넣는다.
  python tests/unseen/make_db.py            → tests/unseen/unseen.db (커밋하지 않음)
  DB=tests/unseen/unseen.db node tests/run.js tests/coverage_unseen.json
"""
import glob, io, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..', '..')
sys.path.insert(0, ROOT)
os.chdir(ROOT)
import app as A
OUT = os.path.join(HERE, 'unseen.db')
if os.path.exists(OUT):
    os.remove(OUT)
A.DB_PATH = OUT          # 업로드가 시험용 DB에만 쓰도록(실제 business_data.db는 건드리지 않음)
c = A.app.test_client()
ok = True
for f in sorted(glob.glob(os.path.join(HERE, 'csv', '*.csv'))):
    with open(f, 'rb') as fh:
        r = c.post('/upload', data={'file': (io.BytesIO(fh.read()), os.path.basename(f))}, content_type='multipart/form-data')
    j = r.get_json()
    ok &= bool(j.get('success'))
    print(('OK ' if j.get('success') else '실패 ') + os.path.basename(f), j.get('table_name'), j.get('row_count'), j.get('notes') or '', j.get('error') or '')
print('만든 DB:', OUT)
sys.exit(0 if ok else 1)
