# -*- coding: utf-8 -*-
"""
사전 보강 순환 (담당자용): 답변불가 단어 수집 → 규칙 기반 후보 제안 → 담당자 승인 → 회귀시험 통과 후 반영

원칙
- AI 모델을 쓰지 않는다. 후보는 글자 겹침(규칙)으로만 제안한다(static/kosql/lexreview.js).
- 자동 반영하지 않는다. 담당자가 고른 해석만, 회귀시험(기존 293문항 + 지금까지 승인한 문항)이 모두 정답일 때만 반영한다.
- 사전으로 해석한 답은 엔진이 🟡추정으로 표시한다(kosql.js).
- 이 화면과 반영 API는 분석기를 띄운 PC(127.0.0.1)에서만 열린다. HOST=0.0.0.0으로 다른 PC에 열어도 다른 PC에서는 질문만 할 수 있다.

파일 (모두 이 PC에만 있고 .gitignore 대상)
- learned_lexicon.json       : 승인된 사전 (엔진이 읽음)
- lexicon_cases.json         : 승인 때 확정한 문항(회귀시험에 계속 포함)
- lexicon_history/           : 반영 전 사전 백업 + history.jsonl(누가·언제·무엇을)
- logs/question_log.jsonl    : 질문 기록(답변불가 질문과 모르는 단어 포함)
"""
import os
import re
import json
import copy
import hashlib
import datetime
import threading
import sqlite3
import pathlib

from flask import Blueprint, request, jsonify, abort, Response

TEST_SETS = ["original", "public_test", "holdout", "blind2", "real3", "real4", "real5", "dict_check", "guard_check", "overview_check", "analysis_check"]
TEST_REF_DATE = "2026-12-03"   # 시험 문항의 기준일(tests/lib_db.js 와 같아야 함)
WORD_OK = re.compile(r"^[가-힣A-Za-z0-9]{2,20}$")
TAG_ADD, TAG_KEEP = "사전승인:", "답변불가유지:"
_lock = threading.Lock()


def create_blueprint(base_dir, db_path, log_path, learned_path):
    bp = Blueprint("lexicon_admin", __name__)
    cases_path = os.path.join(base_dir, "lexicon_cases.json")
    hist_dir = os.path.join(base_dir, "lexicon_history")
    hist_log = os.path.join(hist_dir, "history.jsonl")
    tests_dir = os.path.join(base_dir, "tests")

    # ───────── 읽기 ─────────
    def read_json(path, default):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return default

    def read_jsonl(path):
        out = []
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            out.append(json.loads(line))
                        except ValueError:
                            pass
        except FileNotFoundError:
            pass
        return out

    def file_bytes(path):
        try:
            with open(path, "rb") as f:
                return f.read()
        except FileNotFoundError:
            return b""

    def version():
        """사전·승인문항 파일 상태. 시험 후 반영 사이에 다른 반영이 끼어들면 거절한다."""
        return hashlib.sha256(file_bytes(learned_path) + b"\0" + file_bytes(cases_path)).hexdigest()[:16]

    def base_sets():
        return [{"name": n, "cases": read_json(os.path.join(tests_dir, n + ".json"), [])} for n in TEST_SETS]

    def decided_words(history):
        last = {}
        for h in history:
            if h.get("op") in ("add", "keep", "remove"):
                last[(h.get("table"), h.get("word"))] = h["op"]
        return [{"table": t, "word": w, "decision": op} for (t, w), op in last.items() if op in ("add", "keep")]

    def tables_and_columns():
        uri = pathlib.Path(db_path).as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        try:
            tabs = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            return conn, tabs
        except Exception:
            conn.close()
            raise

    def q_ident(name):
        return '"' + str(name).replace('"', '""') + '"'

    # ───────── 사전 변경 (lexreview.js applyOp 와 같은 규칙) ─────────
    def apply_op(lex, op):
        L = copy.deepcopy(lex or {})
        t, w = op["table"], op["word"]

        def drop():
            if t in L.get("columnAliases", {}):
                L["columnAliases"][t].pop(w, None)
            if t in L.get("valueSynonyms", {}):
                L["valueSynonyms"][t].pop(w, None)
            if t in L.get("tableNouns", {}):
                L["tableNouns"][t] = [x for x in L["tableNouns"][t] if x != w]

        if op["op"] == "add":
            drop()
            k = op.get("kind")
            if k == "col":
                L.setdefault("columnAliases", {}).setdefault(t, {})[w] = op["col"]
            elif k == "value":
                L.setdefault("valueSynonyms", {}).setdefault(t, {})[w] = [op["col"], op["value"]]
            elif k == "entity":
                L.setdefault("tableNouns", {}).setdefault(t, []).append(w)
            else:
                raise ValueError("알 수 없는 종류: %s" % k)
        elif op["op"] == "remove":
            drop()
        elif op["op"] != "keep":
            raise ValueError("알 수 없는 작업: %s" % op["op"])
        return L

    def validate_op(op):
        if op.get("op") not in ("add", "keep", "remove"):
            return "작업 종류가 올바르지 않습니다."
        w, t = op.get("word", ""), op.get("table", "")
        if not WORD_OK.match(str(w)):
            return "단어는 한글·영문·숫자 2~20자만 등록할 수 있습니다."
        if op["op"] in ("add", "keep"):
            # 사전 보강은 실제로 '해석하지 못한 단어'로 기록된 말만 대상으로 한다(이미 아는 말을 덮어쓰지 못하게)
            logged = any(e.get("type") == "answer" and e.get("grade") == "refused" and e.get("table") == t and w in (e.get("unknown") or [])
                         for e in read_jsonl(log_path))
            if not logged:
                return "'%s'는 이 표에서 '해석하지 못한 단어'로 기록된 적이 없어 사전에 넣을 수 없습니다." % w
        conn, tabs = tables_and_columns()
        try:
            if t not in tabs:
                return "표 '%s'가 없습니다." % t
            if op["op"] != "add":
                return None
            cols = [r[1] for r in conn.execute("PRAGMA table_info(%s)" % q_ident(t))]
            if w in cols:
                return "'%s'는 이미 컬럼 이름입니다." % w
            if op.get("kind") in ("col", "value") and op.get("col") not in cols:
                return "컬럼 '%s'가 표에 없습니다." % op.get("col")
            if op.get("kind") == "value":
                hit = conn.execute("SELECT 1 FROM %s WHERE %s = ? LIMIT 1" % (q_ident(t), q_ident(op["col"])), (op.get("value"),)).fetchone()
                if not hit:
                    return "값 '%s'가 컬럼 '%s'에 없습니다." % (op.get("value"), op.get("col"))
            if op.get("kind") not in ("col", "value", "entity"):
                return "해석 종류가 올바르지 않습니다."
        finally:
            conn.close()
        return None

    def expected_cases(cur, op, sent):
        """반영 후 승인문항 목록이 규칙대로인지 확인하고, 맞으면 그 목록을 돌려준다."""
        t, w = op["table"], op["word"]
        mine = lambda c: c[1] == t and c[0] in (TAG_ADD + w, TAG_KEEP + w)
        if op["op"] == "remove":
            exp = [c for c in cur if not mine(c)]
            return (exp, None) if sent == exp else (None, "승인문항 목록이 예상과 다릅니다.")
        kept = [c for c in cur if not mine(c)]      # 같은 단어의 예전 결정 문항은 새 결정으로 바뀐다
        if sent[:len(kept)] != kept:
            return None, "기존 승인문항이 바뀌었습니다."
        new = sent[len(kept):]
        if not new:
            return None, "승인한 질문이 1개 이상 있어야 합니다."
        tag = (TAG_ADD if op["op"] == "add" else TAG_KEEP) + w
        for c in new:
            if not (isinstance(c, list) and len(c) == 6 and c[0] == tag and c[1] == t and isinstance(c[2], str) and w in c[2]):
                return None, "새 승인문항 형식이 올바르지 않습니다."
            if op["op"] == "add" and not (c[3] == "set" and isinstance(c[4], str) and re.match(r"^\s*(SELECT|WITH)\b", c[4], re.I) and ";" not in c[4].strip().rstrip(";")):
                return None, "승인문항의 정답 SQL이 올바르지 않습니다."
            if op["op"] == "keep" and not (c[3] == "reject" and c[4] is None):
                return None, "답변불가 유지 문항 형식이 올바르지 않습니다."
        return sent, None

    def write_json_atomic(path, obj):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)

    def local_only():
        if request.remote_addr not in ("127.0.0.1", "::1", "localhost"):
            abort(403, "사전 관리는 분석기를 실행한 PC에서만 할 수 있습니다.")

    # ───────── 화면·API ─────────
    @bp.route("/lexicon")
    def page():
        local_only()
        with open(os.path.join(base_dir, "static", "kosql", "lexicon.html"), encoding="utf-8") as f:
            return Response(f.read(), mimetype="text/html")

    @bp.errorhandler(ValueError)
    def broken_file(e):
        return jsonify({"success": False, "error": "사전 파일(learned_lexicon.json 또는 lexicon_cases.json)이 손상되어 읽을 수 없습니다. "
                        "lexicon_history 폴더의 가장 최근 backup_*.json 내용으로 복구하세요. (%s)" % e}), 500

    @bp.route("/api/lexicon/state")
    def state():
        local_only()
        hist = read_jsonl(hist_log)
        refused = [e for e in read_jsonl(log_path) if e.get("type") == "answer" and e.get("grade") == "refused" and e.get("unknown")]
        sets = base_sets()
        return jsonify({
            "version": version(), "refDate": TEST_REF_DATE,
            "lexicon": read_json(learned_path, {}), "cases": read_json(cases_path, []),
            "refused": refused[-5000:], "decided": decided_words(hist), "history": hist[-200:][::-1],
            "sets": sets, "baseTotal": sum(len(s["cases"]) for s in sets),
        })

    @bp.route("/api/lexicon/commit", methods=["POST"])
    def commit():
        local_only()
        j = request.get_json(force=True) or {}
        op = j.get("op") or {}
        err = validate_op(op)
        if err:
            return jsonify({"success": False, "error": err}), 400
        with _lock:
            if j.get("baseVersion") != version():
                return jsonify({"success": False, "error": "시험하는 동안 사전이 바뀌었습니다. 화면을 새로 고치고 다시 시험하세요."}), 409
            cur_lex, cur_cases = read_json(learned_path, {}), read_json(cases_path, [])
            if j.get("lexicon") != apply_op(cur_lex, op):
                return jsonify({"success": False, "error": "시험한 사전이 승인한 내용과 다릅니다."}), 400
            new_cases, err = expected_cases(cur_cases, op, j.get("cases") or [])
            if err:
                return jsonify({"success": False, "error": err}), 400
            rep = j.get("report") or {}
            need = sum(len(s["cases"]) for s in base_sets()) + len(new_cases)
            if not (rep.get("passed") is True and rep.get("total") == need and rep.get("correct") == need):
                return jsonify({"success": False, "error": "기존 질문 재검증이 모두 정답이 아니면 반영하지 않습니다 (필요 %d문항, 정답 %s/%s)." % (need, rep.get("correct"), rep.get("total"))}), 400
            os.makedirs(hist_dir, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            backup = None
            if os.path.exists(learned_path) or os.path.exists(cases_path):
                backup = os.path.join(hist_dir, "backup_" + stamp + ".json")
                write_json_atomic(backup, {"lexicon": cur_lex, "cases": cur_cases})
            write_json_atomic(learned_path, j["lexicon"])
            write_json_atomic(cases_path, new_cases)
            entry = {"time": datetime.datetime.now().isoformat(timespec="seconds"), "op": op["op"], "table": op["table"], "word": op["word"],
                     "kind": op.get("kind"), "col": op.get("col"), "value": op.get("value"),
                     "reviewer": str(j.get("reviewer") or "")[:40], "note": str(j.get("note") or "")[:200],
                     "questions": [c[2] for c in new_cases if c[1] == op["table"] and c[0].endswith(":" + op["word"])][:50],
                     "test": {"total": rep.get("total"), "correct": rep.get("correct")},
                     "backup": os.path.basename(backup) if backup else None}
            with open(hist_log, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            return jsonify({"success": True, "version": version(), "entry": entry})

    # ───────── 새 단어 직접 등록 · 표로 한꺼번에 등록 ─────────
    @bp.route("/api/lexicon/probe", methods=["POST"])
    def probe():
        """직접 등록: 화면이 지금 엔진으로 예시 질문을 풀어 '이 단어 때문에 답변불가'인 질문만 보낸다.
        그 질문을 답변불가 기록에 남겨, 이후 절차(후보 → 미리 보기 → 회귀시험 → 반영)를 기존과 똑같이 밟게 한다.
        이미 아는 말(규칙으로 해석되는 말)은 화면에서 막히고, 서버의 반영 단계 검사도 그대로다."""
        local_only()
        j = request.get_json(force=True) or {}
        t, w, qs = j.get("table"), str(j.get("word") or ""), j.get("questions") or []
        if not WORD_OK.match(w):
            return jsonify({"success": False, "error": "단어는 한글·영문·숫자 2~20자만 등록할 수 있습니다."}), 400
        if not isinstance(qs, list) or not qs or len(qs) > 20 or not all(isinstance(q, str) and w in q and 0 < len(q) <= 200 for q in qs):
            return jsonify({"success": False, "error": "예시 질문은 1~20개, 각 질문에 그 단어가 들어 있어야 합니다."}), 400
        conn, tabs = tables_and_columns()
        try:
            if t not in tabs:
                return jsonify({"success": False, "error": "표 '%s'가 없습니다." % t}), 400
            cols = [r[1] for r in conn.execute("PRAGMA table_info(%s)" % q_ident(t))]
        finally:
            conn.close()
        if w in cols:
            return jsonify({"success": False, "error": "'%s'는 이미 컬럼 이름입니다." % w}), 400
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        now = datetime.datetime.now().isoformat(timespec="seconds")
        with open(log_path, "a", encoding="utf-8") as f:
            for q in qs:
                f.write(json.dumps({"type": "answer", "question": q, "table": t, "grade": "refused", "engine": "규칙", "unknown": [w],
                                    "source": "사전 직접 등록", "time": now}, ensure_ascii=False) + "\n")
        return jsonify({"success": True})

    BATCH_COLS = ["표", "단어", "뜻", "컬럼", "값", "예시 질문"]

    @bp.route("/api/lexicon/template.csv")
    def batch_template():
        local_only()
        rows = [BATCH_COLS,
                ["complaints", "미처리", "조건", "status", "처리중", "미처리 민원 건수 | 부서별 미처리 민원"],
                ["complaints", "민원창구", "항목", "channel", "", "민원창구별 건수"],
                ["complaints", "악성", "답변불가", "", "", "악성 민원 몇 건?"]]
        import io, csv
        buf = io.StringIO()
        csv.writer(buf).writerows(rows)
        return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename*=UTF-8''%EC%82%AC%EC%A0%84_%EC%9D%BC%EA%B4%84%EB%93%B1%EB%A1%9D_%EC%96%91%EC%8B%9D.csv"})

    @bp.route("/api/lexicon/parse-batch", methods=["POST"])
    def parse_batch():
        """표로 한꺼번에 등록: 엑셀·CSV를 읽어 행 목록으로 돌려준다(반영은 화면이 행마다 기존 절차로 한다)."""
        local_only()
        f = request.files.get("file")
        if not f or not f.filename:
            return jsonify({"success": False, "error": "파일을 고르세요."}), 400
        import io
        import pandas as pd
        data = f.read()
        name = f.filename.lower()
        try:
            if name.endswith(".xlsx"):
                df = pd.read_excel(io.BytesIO(data), dtype=str)
            elif name.endswith(".csv"):
                df = None
                for enc in ("utf-8-sig", "cp949"):
                    try:
                        df = pd.read_csv(io.BytesIO(data), dtype=str, encoding=enc)
                        break
                    except UnicodeDecodeError:
                        continue
                if df is None:
                    return jsonify({"success": False, "error": "CSV 인코딩을 읽지 못했습니다(UTF-8 또는 CP949)."}), 400
            else:
                return jsonify({"success": False, "error": ".xlsx 또는 .csv 파일만 됩니다."}), 400
        except Exception as e:
            return jsonify({"success": False, "error": "파일을 읽지 못했습니다: %s" % e}), 400
        df.columns = [str(c).strip() for c in df.columns]
        miss = [c for c in BATCH_COLS if c not in df.columns]
        if miss:
            return jsonify({"success": False, "error": "열이 없습니다: %s (양식 파일의 열 이름을 그대로 쓰세요)" % ", ".join(miss)}), 400
        rows = []
        for _, r in df.head(200).iterrows():
            v = {c: ("" if pd.isna(r[c]) else str(r[c]).strip()) for c in BATCH_COLS}
            if not v["단어"] and not v["표"]:
                continue
            v["예시 질문"] = [q.strip() for q in re.split(r"[|\n]", v["예시 질문"]) if q.strip()]
            rows.append(v)
        return jsonify({"success": True, "rows": rows, "truncated": len(df) > 200})

    return bp
