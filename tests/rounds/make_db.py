# -*- coding: utf-8 -*-
"""
회차 시험 DB 만들기: python tests/rounds/make_db.py <회차번호>
  rNN/csv/*.csv 를 실제 업로드 경로(app.py /upload)로 넣어 rNN/round.db 를 만든다(커밋하지 않음).
"""
import glob, io, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..', '..')
sys.path.insert(0, ROOT)
os.chdir(ROOT)
import app as A
r = int(sys.argv[1])
RD = os.path.join(HERE, f'r{r:02d}')
OUT = os.path.join(RD, 'round.db')
if os.path.exists(OUT):
    os.remove(OUT)
A.DB_PATH = OUT          # 업로드가 시험용 DB에만 쓰도록(business_data.db는 건드리지 않음)
c = A.app.test_client()
ok = True
for f in sorted(glob.glob(os.path.join(RD, 'csv', '*.csv'))):
    with open(f, 'rb') as fh:
        res = c.post('/upload', data={'file': (io.BytesIO(fh.read()), os.path.basename(f))}, content_type='multipart/form-data')
    j = res.get_json()
    ok &= bool(j.get('success'))
    print(('OK ' if j.get('success') else '실패 ') + os.path.basename(f), j.get('table_name'), j.get('row_count'), j.get('notes') or '', j.get('error') or '')
print('만든 DB:', OUT)
sys.exit(0 if ok else 1)
