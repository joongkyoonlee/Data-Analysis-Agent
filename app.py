"""
Enterprise Air-Gapped Data-Analysis-Agent (폐쇄망 전용 대화형 비즈니스 데이터 인텔리전스)
상업용 라이선스 제약 없는 100% 클린룸 엔터프라이즈 아키텍처

주요 기능:
1. 100% 오프라인 폐쇄망 구동: 외부 인터넷 없이 완벽 작동
2. 로컬 SLM(Small Language Model) 어댑터 내장:
   - Ollama (Llama-3.1-8B, Qwen-2.5-7B, Solar, Phi-3 등 로컬 모델 자동 연동)
   - vLLM / LMStudio / 로컬 서빙 엔드포인트 지원
3. 지능형 하이브리드 엔진 (Dual Engine):
   - 1차: 고속 통계/규칙 엔진 (SLM 호출 없이 0.01초 내 정밀 SQL 생성)
   - 2차: 로컬 SLM 추론 엔진 (복잡한 다중 조건 질의 시 로컬 SLM 자동 개입)
4. 멀티 소스 지원: CSV, Excel(.xlsx) 즉시 테이블 마이그레이션 & SQLite 내장
5. SSE 실시간 스트리밍: 사고 과정(Parsing -> Schema -> SQL -> Execution -> Insight) 투명 노출
6. 6대 차트 자동 추천 (비교, 시계열, 분포, 지리, 관계, 구성)
7. 오피스 보고서 자동 빌드: 서식화된 Excel, Word, PowerPoint 원클릭 내보내기
"""

import os
import re
import json
import math
import time
import uuid
import sqlite3
import datetime
import pathlib
import threading
import webbrowser
import urllib.request
import urllib.error
import pandas as pd
from flask import Flask, request, jsonify, Response, render_template_string, send_file
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from pptx import Presentation
from pptx.util import Inches as PptxInches, Pt as PptxPt
from pptx.dml.color import RGBColor as PptxRGBColor

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=os.path.join(BASE_DIR, 'static'), static_url_path='/static')
app.config['UPLOAD_FOLDER'] = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uploads')
app.config['OUTPUT_FOLDER'] = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'reports')
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
os.makedirs(app.config['OUTPUT_FOLDER'], exist_ok=True)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'business_data.db')

# 현재 선택/활성 테이블
current_active_table = "result_01" if os.path.exists(DB_PATH) else "sales_performance"

# 로컬 SLM 설정 (폐쇄망 Ollama 기본 포트)
SLM_CONFIG = {
    "enabled": True,
    "provider": "ollama", # "ollama" or "custom"
    "endpoint": os.environ.get("SLM_ENDPOINT", "http://localhost:11434/api/generate"),
    "model": os.environ.get("SLM_MODEL", "llama3.1:8b"),
    # 8B 모델을 CPU로 돌리면 수십 초가 걸릴 수 있어 기본 60초
    "timeout": float(os.environ.get("SLM_TIMEOUT", "60"))
}

# Ollama 생존 여부 캐시 (꺼져 있을 때 매 질문마다 기다리지 않도록)
_slm_health = {"ok": None, "checked_at": 0.0}

# 한글 질문 단어 -> 영문/한글 컬럼명 매칭용 동의어
COLUMN_SYNONYMS = {
    "매출": ["sales", "revenue", "매출"],
    "이익": ["profit", "이익"],
    "수익": ["profit", "수익"],
    "수량": ["quantity", "qty", "수량"],
    "단가": ["unit_price", "price", "단가"],
    "가격": ["price", "가격"],
    "금액": ["amount", "금액"],
    "만족도": ["satisfaction", "만족도"],
    "지역": ["region", "지역", "city"],
    "카테고리": ["category", "카테고리"],
    "분류": ["category", "분류"],
    "유형": ["category", "type", "유형"],
    "부서": ["department", "부서"],
    "상품": ["product", "상품"],
    "제품": ["product", "제품"],
    "고객": ["customer", "고객"],
    "등급": ["tier", "grade", "등급"],
    "상태": ["status", "상태"],
    "채널": ["channel", "채널"],
    "담당자": ["assignee", "담당자"],
    "우선순위": ["priority", "우선순위"],
    "제목": ["title", "제목"],
}

# 집계하면 의미 없는 숫자 컬럼(일련번호, 코드 등)
# 우선적으로 집계 대상이 될 만한 숫자 컬럼 힌트
VALUE_HINTS = ["sales", "매출", "amount", "금액", "수치", "profit", "이익", "합계", "total", "price", "건수", "count", "quantity"]


def q_ident(name):
    """SQLite 식별자(테이블/컬럼명)를 안전하게 큰따옴표로 감싼다."""
    return '"' + str(name).replace('"', '""') + '"'


def is_id_like(col):
    c = str(col).lower()
    if c in ("id", "no", "seq") or c.endswith("_id") or c.endswith("_no") or "code" in c:
        return True
    return any(k in c for k in ["번호", "연번", "순번", "코드", "우편"])


def open_readonly_db():
    """분석 쿼리는 읽기 전용으로 실행해 DB가 변경되지 않도록 한다."""
    uri = pathlib.Path(DB_PATH).as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def is_safe_select(sql):
    """SELECT/WITH 로 시작하는 단일 조회문만 허용한다."""
    if not sql:
        return False
    s = sql.strip().rstrip(';').strip()
    if ';' in s:
        return False
    head = s.split(None, 1)[0].upper() if s.split() else ""
    return head in ("SELECT", "WITH")

current_session = {
    "question": "",
    "sql": "",
    "engine_used": "",
    "table_name": "",
    "columns": [],
    "rows": [],
    "chart_recommendation": {},
    "business_insights": ""
}

def init_sample_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute('''
    CREATE TABLE IF NOT EXISTS sales_performance (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_date TEXT,
        region TEXT,
        category TEXT,
        product_name TEXT,
        unit_price INTEGER,
        quantity INTEGER,
        total_sales INTEGER,
        profit INTEGER,
        customer_tier TEXT
    )
    ''')
    cur.execute('SELECT COUNT(*) FROM sales_performance')
    if cur.fetchone()[0] == 0:
        sample_records = [
            ("2026-01-10", "서울", "클라우드 서비스", "Agent Hub Pro", 1200000, 3, 3600000, 1800000, "Enterprise"),
            ("2026-01-15", "경기", "데이터 분석", "DataFlow Starter", 450000, 10, 4500000, 2000000, "Corporate"),
            ("2026-02-01", "부산", "클라우드 서비스", "Agent Hub Enterprise", 3500000, 2, 7000000, 4200000, "Enterprise"),
            ("2026-02-18", "서울", "AI 모델", "LLM Inference API", 800000, 5, 4000000, 1600000, "Startup"),
            ("2026-03-05", "대전", "데이터 분석", "BI Dashboard Builder", 600000, 8, 4800000, 2400000, "Corporate"),
            ("2026-03-20", "경기", "보안 솔루션", "API Guard 2026", 950000, 4, 3800000, 1900000, "Enterprise"),
            ("2026-04-12", "서울", "클라우드 서비스", "Agent Hub Pro", 1200000, 7, 8400000, 4200000, "Corporate"),
            ("2026-04-28", "대구", "AI 모델", "LLM Fine-tuner", 2500000, 2, 5000000, 2800000, "Startup"),
            ("2026-05-11", "인천", "데이터 분석", "DataFlow Starter", 450000, 15, 6750000, 3100000, "Corporate"),
            ("2026-05-25", "서울", "보안 솔루션", "API Guard 2026", 950000, 6, 5700000, 2850000, "Enterprise"),
            ("2026-06-03", "광주", "클라우드 서비스", "Agent Hub Starter", 300000, 20, 6000000, 2700000, "Startup"),
            ("2026-06-22", "경기", "데이터 분석", "BI Dashboard Builder", 600000, 12, 7200000, 3600000, "Enterprise")
        ]
        cur.executemany('''
            INSERT INTO sales_performance 
            (order_date, region, category, product_name, unit_price, quantity, total_sales, profit, customer_tier)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', sample_records)
        conn.commit()
    conn.close()

init_sample_db()

def get_db_schema():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
    tables = [r[0] for r in cur.fetchall()]
    schema = {}
    for t in tables:
        cur.execute(f"PRAGMA table_info({q_ident(t)});")
        cols = [{"name": r[1], "type": r[2]} for r in cur.fetchall()]
        schema[t] = cols
    conn.close()
    return schema

def get_table_details(table_name):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(f"PRAGMA table_info({q_ident(table_name)});")
    cols_info = cur.fetchall()
    cur.execute(f"SELECT * FROM {q_ident(table_name)} LIMIT 1")
    sample_row = cur.fetchone()
    conn.close()

    col_names = [c[1] for c in cols_info]
    num_cols = []
    text_cols = []
    date_cols = []

    for idx, c in enumerate(cols_info):
        cname = c[1]
        ctype = c[2].upper()
        sample_val = sample_row[idx] if sample_row else None
        
        if any(d in cname.lower() for d in ['일', 'date', '월', 'month', '년', '연도', 'year', 'day']):
            date_cols.append(cname)
        elif ctype in ['INTEGER', 'REAL', 'FLOAT', 'NUMERIC', 'DOUBLE'] or isinstance(sample_val, (int, float)):
            num_cols.append(cname)
        else:
            text_cols.append(cname)

    return {
        "columns": col_names,
        "numeric": num_cols,
        "text": text_cols,
        "date": date_cols
    }

def call_local_slm(prompt, schema_context):
    """
    폐쇄망 로컬 SLM (Ollama / Local Endpoints) 호출 인터페이스
    로컬에 Ollama가 없거나 서비스가 꺼져있을 경우 안전하게 None 반환하여 룰 엔진으로 Fallback
    """
    if not SLM_CONFIG["enabled"]:
        return None
    if not slm_available():
        return None

    try:
        sys_prompt = (
            "You are an offline Text-to-SQL expert. "
            f"Given SQLite table schema: {schema_context}. "
            "Write ONLY a single valid SQLite query answering the user prompt. Do not output explanations."
        )
        payload = {
            "model": SLM_CONFIG["model"],
            "prompt": f"{sys_prompt}\nUser Question: {prompt}\nSQL Query:",
            "stream": False,
            "options": {"temperature": 0.1, "num_predict": 128}
        }
        req = urllib.request.Request(
            SLM_CONFIG["endpoint"], 
            data=json.dumps(payload).encode('utf-8'),
            headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=SLM_CONFIG["timeout"]) as res:
            res_data = json.loads(res.read().decode('utf-8'))
            raw_response = res_data.get('response', '').strip()
            
            # SQL 파싱
            if "```sql" in raw_response:
                sql = raw_response.split("```sql")[1].split("```")[0].strip()
            elif "```" in raw_response:
                sql = raw_response.split("```")[1].split("```")[0].strip()
            else:
                sql = raw_response.strip()
            sql = sql.strip().rstrip(';').strip()
            return sql if is_safe_select(sql) else None
    except Exception:
        # 로컬 SLM이 실행 중이지 않은 오프라인 환경일 경우 자동 Fallback
        return None


def slm_available():
    """Ollama 서버가 켜져 있는지 1초 안에 확인하고 30초간 결과를 캐시한다."""
    now = time.time()
    if _slm_health["ok"] is not None and now - _slm_health["checked_at"] < 30:
        return _slm_health["ok"]
    ok = False
    try:
        base = SLM_CONFIG["endpoint"].split("/api/")[0]
        with urllib.request.urlopen(base + "/api/tags", timeout=1) as res:
            ok = res.status == 200
    except Exception:
        ok = False
    _slm_health.update({"ok": ok, "checked_at": now})
    return ok


def find_mentioned_columns(q, candidates):
    """질문에 언급된 컬럼을 언급 순서대로 찾는다 (컬럼명 직접 언급 + 한글 동의어)."""
    found = []
    for c in candidates:
        pos = q.find(str(c).lower())
        if pos >= 0:
            found.append((pos, c))
    for kw, keys in COLUMN_SYNONYMS.items():
        pos = q.find(kw)
        if pos < 0:
            continue
        for c in candidates:
            if any(k in str(c).lower() for k in keys) and c not in [f[1] for f in found]:
                found.append((pos, c))
                break
    found.sort(key=lambda x: x[0])
    return [c for _, c in found]

def smart_sql_synthesis(question, target_table=None, use_slm=True):
    """
    어떤 테이블과 어떤 컬럼명이 들어와도 매칭하는 동적 스키마 추론 엔진
    1차: 로컬 SLM(Ollama), 2차: 오프라인 룰 엔진
    """
    global current_active_table
    schema = get_db_schema()
    tables = list(schema.keys())

    if not target_table or target_table not in tables:
        found = False
        for t in tables:
            if t.lower() in question.lower():
                target_table = t
                found = True
                break
        if not found:
            target_table = current_active_table if current_active_table in tables else tables[-1]

    current_active_table = target_table
    meta = get_table_details(target_table)
    cols = meta["columns"]
    num_cols = meta["numeric"]
    text_cols = meta["text"]
    date_cols = meta["date"]

    # 1차: 로컬 SLM 호출 시도
    if use_slm:
        schema_str = f"Table {q_ident(target_table)}({', '.join(q_ident(c) for c in cols)})"
        slm_sql = call_local_slm(question, schema_str)
        if slm_sql:
            return slm_sql, target_table, "Local SLM Engine (Ollama)"

    # 2차: 오프라인 룰 엔진
    q = question.lower()
    T = q_ident(target_table)
    value_cols = [c for c in num_cols if not is_id_like(c)] or num_cols

    mentioned_vals = find_mentioned_columns(q, value_cols)
    mentioned_lbls = find_mentioned_columns(q, text_cols + date_cols)

    def pick_default_val():
        if mentioned_vals:
            return mentioned_vals[0]
        for hint in VALUE_HINTS:
            for c in value_cols:
                if hint in str(c).lower():
                    return c
        return value_cols[0] if value_cols else None

    default_val = pick_default_val()
    default_lbl = (mentioned_lbls[0] if mentioned_lbls else None) or (text_cols[0] if text_cols else cols[0])
    engine = "Offline Rule Engine"

    # A. 관계(상관) 분석: 숫자 컬럼 2개 산점도
    if any(k in q for k in ["관계", "상관", "산점도", "연관"]) and len(value_cols) >= 2:
        x = mentioned_vals[0] if mentioned_vals else value_cols[0]
        rest = [c for c in (mentioned_vals[1:] + value_cols) if c != x]
        y = rest[0]
        sql = (f'SELECT {q_ident(x)}, {q_ident(y)} FROM {T} '
               f'WHERE {q_ident(x)} IS NOT NULL AND {q_ident(y)} IS NOT NULL LIMIT 500;')
        return sql, target_table, engine

    # B. 분포 분석: 값 종류가 적으면 값별 건수, 많으면 10개 구간으로 나눠 건수 집계
    if any(k in q for k in ["분포", "히스토그램", "구간", "편차", "퍼져"]):
        if default_val:
            v = q_ident(default_val)
            conn = open_readonly_db()
            n_distinct, v_min, v_max = conn.execute(
                f"SELECT COUNT(DISTINCT {v}), MIN({v}), MAX({v}) FROM {T} WHERE {v} IS NOT NULL").fetchone()
            conn.close()
            span = (v_max - v_min) if isinstance(v_min, (int, float)) and isinstance(v_max, (int, float)) else 10
            # 1~5점 만족도처럼 값 종류가 적은 척도는 값별로, 금액처럼 넓게 퍼진 값은 구간으로 집계
            if n_distinct and n_distinct <= 15 and (span <= 20 or n_distinct <= 6):
                sql = (f'SELECT {v} AS "구간", COUNT(*) AS "건수" FROM {T} WHERE {v} IS NOT NULL '
                       f'GROUP BY {v} ORDER BY {v};')
                return sql, target_table, engine
            pfmt = "%.0f~%.0f" if span >= 100 else "%.2f~%.2f"
            sql = (
                f"WITH s AS (SELECT MIN({v}) AS mn, (MAX({v}) - MIN({v})) / 10.0 AS w FROM {T} WHERE {v} IS NOT NULL), "
                f"b AS (SELECT CAST(IFNULL(MIN(({v} - s.mn) / NULLIF(s.w, 0), 9), 0) AS INTEGER) AS bin, s.mn AS mn, s.w AS w "
                f"FROM {T}, s WHERE {v} IS NOT NULL) "
                f"SELECT printf('{pfmt}', mn + bin * w, mn + (bin + 1) * w) AS \"구간\", COUNT(*) AS \"건수\" "
                f"FROM b GROUP BY bin ORDER BY bin;"
            )
        else:
            sql = f'SELECT {q_ident(default_lbl)}, COUNT(*) AS "건수" FROM {T} GROUP BY {q_ident(default_lbl)} ORDER BY "건수" DESC LIMIT 15;'
        return sql, target_table, engine

    # C. 날짜/시계열 추이
    if any(k in q for k in ["추이", "날짜", "월별", "시계열", "일자", "흐름", "기간", "트렌드"]) and (date_cols or text_cols):
        date_c = (mentioned_lbls[0] if mentioned_lbls and mentioned_lbls[0] in date_cols else None) or (date_cols[0] if date_cols else text_cols[0])
        d = q_ident(date_c)
        if "월별" in q:
            d_expr = f"substr({d}, 1, 7)"
        elif "연도별" in q or "년도별" in q or "연별" in q:
            d_expr = f"substr({d}, 1, 4)"
        else:
            d_expr = d
        if default_val:
            dv = str(default_val)
            d_alias = dv if dv.lower().startswith("total") else (("합계_" if any('\uac00' <= ch <= '\ud7a3' for ch in dv) else "total_") + dv)
            sql = f'SELECT {d_expr} AS {q_ident(date_c)}, SUM({q_ident(default_val)}) AS {q_ident(d_alias)} FROM {T} GROUP BY 1 ORDER BY 1 ASC;'
        else:
            sql = f'SELECT {d_expr} AS {q_ident(date_c)}, COUNT(*) AS "건수" FROM {T} GROUP BY 1 ORDER BY 1 ASC;'
        return sql, target_table, engine

    # D. 건수 집계 (몇 건, 개수, 건수)
    if any(k in q for k in ["건수", "개수", "몇 건", "몇건", "몇 개", "카운트", "count"]) or not default_val:
        if len(cols) >= 1:
            sql = f'SELECT {q_ident(default_lbl)}, COUNT(*) AS "건수" FROM {T} GROUP BY {q_ident(default_lbl)} ORDER BY "건수" DESC LIMIT 15;'
            return sql, target_table, engine

    # E. 기본 집계 및 비교 (여러 지표를 언급하면 함께 집계)
    vals = mentioned_vals[:3] if mentioned_vals else [default_val]
    agg = "AVG" if any(k in q for k in ["평균", "average", "avg"]) else "SUM"

    def alias(v):
        v = str(v)
        korean = any('\uac00' <= ch <= '\ud7a3' for ch in v)
        if agg == "AVG":
            return ("평균_" if korean else "avg_") + v
        if v.lower().startswith("total") or v.startswith("합계"):
            return v
        return ("합계_" if korean else "total_") + v

    select_vals = ", ".join(f'{agg}({q_ident(v)}) AS {q_ident(alias(v))}' for v in vals)
    order = "ASC" if any(k in q for k in ["하위", "낮은", "적은", "최저"]) else "DESC"
    sql = f'SELECT {q_ident(default_lbl)}, {select_vals} FROM {T} GROUP BY {q_ident(default_lbl)} ORDER BY 2 {order} LIMIT 10;'
    return sql, target_table, engine


def recommend_chart_category(columns, rows, question):
    col_names = [str(c).lower() for c in columns]
    q = question.lower()

    if col_names and col_names[0] == "구간":
        return {
            "category": "Distribution (분포)",
            "chart_type": "histogram",
            "recommended_icon": "📶",
            "reason": "값이 어느 구간에 몰려 있는지 한눈에 보여주는 히스토그램입니다.",
            "x_axis": columns[0],
            "y_axis": columns[1] if len(columns) > 1 else columns[0]
        }

    if (len(columns) == 2 and rows and all(isinstance(r[0], (int, float)) and isinstance(r[1], (int, float)) for r in rows[:20])
            and any(k in q for k in ["관계", "상관", "산점도", "연관"])):
        return {
            "category": "Relationship (관계)",
            "chart_type": "scatter",
            "recommended_icon": "🔗",
            "reason": "두 지표가 함께 움직이는지(상관관계) 확인하는 산점도입니다.",
            "x_axis": columns[0],
            "y_axis": columns[1]
        }

    time_keywords = ["date", "month", "year", "day", "order_date", "order_month", "날짜", "월", "일자", "추이", "시간", "배포일"]
    if any(k in col_names[0] for k in time_keywords) or any(k in q for k in ["추이", "월별", "일별", "트렌드", "시계열", "흐름"]):
        return {
            "category": "Time-series (시계열)",
            "chart_type": "line",
            "recommended_icon": "📈",
            "reason": "시간의 경과에 따른 지표 변화와 성장 흐름을 추적하기에 가장 적합한 선 그래프입니다.",
            "x_axis": columns[0],
            "y_axis": columns[1] if len(columns) > 1 else columns[0]
        }

    geo_keywords = ["region", "지역", "city", "도시", "서울", "경기", "부산", "대구", "광주", "대전", "location"]
    if any(k in col_names[0] for k in geo_keywords) or any(k in q for k in ["지역", "지리", "지역별"]):
        return {
            "category": "Geographic (지리)",
            "chart_type": "bar",
            "recommended_icon": "🗺️",
            "reason": "지역/지리적 거점별 실적 편차를 파악할 수 있는 지역 비교 차트입니다.",
            "x_axis": columns[0],
            "y_axis": columns[1] if len(columns) > 1 else columns[0]
        }
        
    comp_keywords = ["비중", "점유율", "비율", "구성", "share", "ratio", "percentage", "pct", "tier", "부서"]
    if (any(k in col_names[0] for k in comp_keywords) or any(k in q for k in ["비중", "구성", "점유율", "도넛", "파이"])) and len(rows) <= 7:
        return {
            "category": "Composition (구성)",
            "chart_type": "doughnut",
            "recommended_icon": "🍩",
            "reason": "전체 합계 대비 각 항목이 차지하는 상대적 비중과 기여도를 명확히 표현합니다.",
            "x_axis": columns[0],
            "y_axis": columns[1] if len(columns) > 1 else columns[0]
        }

    return {
        "category": "Comparison (비교)",
        "chart_type": "bar",
        "recommended_icon": "📊",
        "reason": "항목별 핵심 수치의 크기를 직관적으로 대조하는 정밀 비교 막대 차트입니다.",
        "x_axis": columns[0],
        "y_axis": columns[1] if len(columns) > 1 else columns[0]
    }

def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and not (isinstance(v, float) and math.isnan(v))


def _f(v):
    """정수는 천 단위 구분, 소수(평균·만족도 등)는 소수점 둘째 자리까지 표시"""
    if isinstance(v, float) and not v.is_integer() and abs(v) < 1000:
        return f"{v:,.2f}"
    return f"{v:,.0f}"


def generate_business_insight(question, columns, rows, chart_rec=None):
    if not rows:
        return "조회된 데이터가 없습니다."

    category = (chart_rec or {}).get("category", "")
    count = len(rows)
    head = "💡 **비즈니스 핵심 인사이트 요약**\n"

    # 관계(산점도): 피어슨 상관계수
    if category.startswith("Relationship"):
        pts = [(r[0], r[1]) for r in rows if _num(r[0]) and _num(r[1])]
        n = len(pts)
        corr = 0.0
        if n >= 3:
            mx = sum(p[0] for p in pts) / n
            my = sum(p[1] for p in pts) / n
            sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
            sxx = sum((p[0] - mx) ** 2 for p in pts)
            syy = sum((p[1] - my) ** 2 for p in pts)
            corr = sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else 0.0
        strength = "강한" if abs(corr) >= 0.7 else ("보통 수준의" if abs(corr) >= 0.4 else "약한")
        direction = "양(+)의" if corr >= 0 else "음(-)의"
        return (
            head
            + f"1. **상관계수**: {columns[0]}와(과) {columns[1]}의 상관계수는 **{corr:.2f}**입니다.\n"
            + f"2. **해석**: 두 지표 사이에 {strength} {direction} 상관관계가 있습니다.\n"
            + f"3. **표본 수**: 총 **{n:,}건**의 데이터로 계산했습니다. 상관관계가 곧 인과관계를 뜻하지는 않습니다."
        )

    # 분포(히스토그램): 가장 많이 몰린 구간
    if category.startswith("Distribution"):
        counts = [r[1] for r in rows if len(r) > 1 and _num(r[1])]
        total = sum(counts) or 1
        top = list(max(rows, key=lambda r: r[1] if len(r) > 1 and _num(r[1]) else -1))
        if isinstance(top[0], float) and top[0].is_integer():
            top[0] = int(top[0])
        return (
            head
            + f"1. **최빈 구간**: **{top[0]}** 구간에 가장 많은 **{top[1]:,}건**({top[1] / total * 100:.1f}%)이 몰려 있습니다.\n"
            + f"2. **전체 규모**: 총 **{total:,}건**을 {count}개 구간으로 나눠 집계했습니다.\n"
            + f"3. **활용**: 양 끝 구간의 건수가 적다면 이상값(극단값) 여부를 따로 점검해 보세요."
        )

    # 첫 컬럼은 라벨, 그 뒤 첫 숫자 컬럼을 지표로 사용
    start = 1 if len(columns) > 1 else 0
    numeric_idx = next((i for i in range(start, len(columns)) if _num(rows[0][i])), -1)
    if numeric_idx == -1:
        return head + f"1. 총 **{count}건**의 결과가 조회되었습니다. 숫자 지표가 없어 수치 요약은 생략합니다."

    num_col_name = columns[numeric_idx]
    pairs = [(r[0], r[numeric_idx]) for r in rows if _num(r[numeric_idx])]
    values = [v for _, v in pairs]
    val_total = sum(values)
    val_avg = val_total / len(values) if values else 0

    if category.startswith("Time-series"):
        first, last = pairs[0], pairs[-1]
        change = ((last[1] - first[1]) / first[1] * 100) if first[1] else 0
        peak = max(pairs, key=lambda p: p[1])
        return (
            head
            + f"1. **기간 변화**: {first[0]} **{_f(first[1])}** → {last[0]} **{_f(last[1])}** (변화율 {change:+.1f}%)\n"
            + f"2. **최고 시점**: **{peak[0]}**에 {num_col_name} **{_f(peak[1])}**로 가장 높았습니다.\n"
            + f"3. **전체 규모 및 평균**: {count}개 시점 합계 **{_f(val_total)}**, 시점당 평균 {_f(val_avg)}입니다."
        )

    leader = max(pairs, key=lambda p: p[1])
    share = (leader[1] / val_total * 100) if val_total > 0 else 0
    return (
        head
        + f"1. **최고 실적 리더**: **'{leader[0]}'**이(가) {num_col_name} **{_f(leader[1])}**로 1위입니다.\n"
        + f"2. **전체 규모 및 평균**: 총 {count}개 항목의 {num_col_name} 합계는 **{_f(val_total)}**(항목당 평균 {_f(val_avg)})입니다.\n"
        + f"3. **집중도 분석**: 1위 항목이 전체의 약 **{share:.1f}%**를 차지합니다."
        + (" 상위 항목 쏠림이 큰 편입니다." if share >= 40 else " 항목 간 편차가 비교적 고른 편입니다.")
    )


# ==========================================
# 보고서 생성 엔진 (Excel, Word, PowerPoint)
# ==========================================
def export_excel_report(data):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Executive Summary"
    
    header_fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
    header_font = Font(name="맑은 고딕", size=11, bold=True, color="FFFFFF")
    title_font = Font(name="맑은 고딕", size=16, bold=True, color="1F4E79")
    meta_font = Font(name="맑은 고딕", size=9, color="595959", italic=True)
    body_font = Font(name="맑은 고딕", size=10)
    
    border_thin = Side(border_style="thin", color="D9D9D9")
    cell_border = Border(top=border_thin, left=border_thin, right=border_thin, bottom=border_thin)

    ws['B2'] = "EXECUTIVE BUSINESS DATA REPORT (Air-Gapped Edition)"
    ws['B2'].font = title_font
    
    ws['B3'] = f"발행일시: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')} | 분석 엔진: {data.get('engine_used', 'Offline Engine')}"
    ws['B3'].font = meta_font
    
    ws['B5'] = f"실행 SQL: {data['sql']}"
    ws['B5'].font = Font(name="Consolas", size=9, color="333333")
    
    start_row = 7
    start_col = 2
    for c_idx, col_name in enumerate(data['columns']):
        cell = ws.cell(row=start_row, column=start_col + c_idx, value=col_name)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = cell_border
        
    curr_row = start_row + 1
    for row_data in data['rows']:
        for c_idx, val in enumerate(row_data):
            cell = ws.cell(row=curr_row, column=start_col + c_idx, value=val)
            cell.font = body_font
            cell.border = cell_border
            if isinstance(val, (int, float)):
                cell.number_format = '#,##0'
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")
        curr_row += 1
        
    curr_row += 2
    ws.cell(row=curr_row, column=start_col, value="[Executive Insights]").font = Font(name="맑은 고딕", size=12, bold=True, color="1F4E79")
    curr_row += 1
    
    for line in data['business_insights'].split('\n'):
        if line.strip():
            ws.cell(row=curr_row, column=start_col, value=line.replace('**', '')).font = body_font
            curr_row += 1

    for col in ws.columns:
        max_len = max(len(str(cell.value or '')) for cell in col)
        col_letter = get_column_letter(col[0].column)
        ws.column_dimensions[col_letter].width = max(max_len + 4, 12)
        
    out_path = os.path.join(app.config['OUTPUT_FOLDER'], 'Business_Report.xlsx')
    wb.save(out_path)
    return out_path

def export_docx_report(data):
    doc = Document()
    
    title_p = doc.add_paragraph()
    title_run = title_p.add_run("폐쇄망 비즈니스 데이터 인텔리전스 보고서")
    title_run.font.name = "맑은 고딕"
    title_run.font.size = Pt(22)
    title_run.font.bold = True
    title_run.font.color.rgb = RGBColor(31, 78, 121)
    
    meta_p = doc.add_paragraph()
    meta_p.add_run(f"분석 일시: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
    meta_p.add_run(f"분석 엔진: {data.get('engine_used', 'Offline Engine')} | 질의: {data['question']}\n")
    meta_p.add_run(f"추천 시각화 범주: {data['chart_recommendation'].get('category', 'Comparison')}")
    meta_p.runs[0].font.size = Pt(9)
    meta_p.runs[0].font.color.rgb = RGBColor(128, 128, 128)
    
    doc.add_heading("1. 비즈니스 전략 인사이트", level=1)
    for line in data['business_insights'].split('\n'):
        if line.strip():
            doc.add_paragraph(line.replace('**', ''), style='List Bullet' if line.strip().startswith(('1.', '2.', '3.')) else 'Normal')
            
    doc.add_heading("2. 실행 SQL 쿼리 및 분석 엔진 데이터", level=1)
    sql_p = doc.add_paragraph()
    sql_run = sql_p.add_run(data['sql'])
    sql_run.font.name = "Consolas"
    sql_run.font.size = Pt(9.5)
    sql_run.font.color.rgb = RGBColor(50, 50, 50)
    
    if data['columns'] and data['rows']:
        table = doc.add_table(rows=1, cols=len(data['columns']))
        table.style = 'Light Shading Accent 1'
        hdr_cells = table.rows[0].cells
        for i, col_name in enumerate(data['columns']):
            hdr_cells[i].text = str(col_name)
            
        for row_data in data['rows'][:15]:
            row_cells = table.add_row().cells
            for i, val in enumerate(row_data):
                row_cells[i].text = f"{val:,.0f}" if isinstance(val, (int, float)) else str(val)
                
    out_path = os.path.join(app.config['OUTPUT_FOLDER'], 'Business_Report.docx')
    doc.save(out_path)
    return out_path

def export_pptx_report(data):
    prs = Presentation()
    prs.slide_width = PptxInches(13.333)
    prs.slide_height = PptxInches(7.5)
    
    blank_layout = prs.slide_layouts[6]
    slide = prs.slides.add_slide(blank_layout)
    
    header_box = slide.shapes.add_textbox(PptxInches(0.8), PptxInches(0.6), PptxInches(11.7), PptxInches(1.2))
    tf = header_box.text_frame
    tf.word_wrap = True
    
    p = tf.paragraphs[0]
    p.text = "EXECUTIVE BUSINESS INSIGHT REPORT (Air-Gapped)"
    p.font.name = "Malgun Gothic"
    p.font.size = PptxPt(24)
    p.font.bold = True
    p.font.color.rgb = PptxRGBColor(31, 78, 121)
    
    p2 = tf.add_paragraph()
    p2.text = f"Q: \"{data['question']}\"  |  Engine: {data.get('engine_used', 'Offline Engine')}"
    p2.font.size = PptxPt(12)
    p2.font.color.rgb = PptxRGBColor(100, 100, 100)

    left_box = slide.shapes.add_textbox(PptxInches(0.8), PptxInches(2.0), PptxInches(5.6), PptxInches(4.8))
    tf_left = left_box.text_frame
    tf_left.word_wrap = True
    
    p_ins_title = tf_left.paragraphs[0]
    p_ins_title.text = "핵심 분석 결과 및 시사점"
    p_ins_title.font.bold = True
    p_ins_title.font.size = PptxPt(16)
    p_ins_title.font.color.rgb = PptxRGBColor(31, 78, 121)
    
    for line in data['business_insights'].split('\n'):
        if line.strip():
            p_line = tf_left.add_paragraph()
            p_line.text = line.replace('**', '')
            p_line.font.size = PptxPt(12)
            p_line.space_before = PptxPt(8)
            
    if data['columns'] and data['rows']:
        cols = data['columns'][:4]
        rows = data['rows'][:6]
        
        table_shape = slide.shapes.add_table(len(rows) + 1, len(cols), PptxInches(6.8), PptxInches(2.0), PptxInches(5.7), PptxInches(4.5))
        tbl = table_shape.table
        
        for c_idx, c_name in enumerate(cols):
            cell = tbl.cell(0, c_idx)
            cell.text = str(c_name)
            cell.fill.solid()
            cell.fill.fore_color.rgb = PptxRGBColor(31, 78, 121)
            for p in cell.text_frame.paragraphs:
                p.font.size = PptxPt(11)
                p.font.bold = True
                p.font.color.rgb = PptxRGBColor(255, 255, 255)
                
        for r_idx, row_vals in enumerate(rows):
            for c_idx in range(len(cols)):
                val = row_vals[c_idx]
                cell = tbl.cell(r_idx + 1, c_idx)
                cell.text = f"{val:,.0f}" if isinstance(val, (int, float)) else str(val)
                for p in cell.text_frame.paragraphs:
                    p.font.size = PptxPt(10)

    out_path = os.path.join(app.config['OUTPUT_FOLDER'], 'Business_Report.pptx')
    prs.save(out_path)
    return out_path

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="ko">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Air-Gapped Data-Analysis-Agent | 폐쇄망 비즈니스 데이터 인텔리전스</title>
    <!-- 폐쇄망 대응: 외부 CDN 대신 static/vendor 의 로컬 파일 사용 -->
    <script src="/static/vendor/tailwind.js"></script>
    <script src="/static/vendor/chart.umd.min.js"></script>
    <link href="/static/vendor/fontawesome/css/all.min.css" rel="stylesheet">
    <link href="/static/vendor/pretendard/pretendard.css" rel="stylesheet">
    <style>
        body { font-family: 'Pretendard', sans-serif; background-color: #0F172A; }
        .glass-panel {
            background: rgba(30, 41, 59, 0.75);
            backdrop-filter: blur(12px);
            border: 1px solid rgba(255, 255, 255, 0.08);
        }
        .step-pulse {
            animation: pulse 1.5s cubic-bezier(0.4, 0, 0.6, 1) infinite;
        }
        @keyframes pulse {
            0%, 100% { opacity: 1; }
            50% { opacity: .4; }
        }
    </style>
</head>
<body class="text-slate-100 min-h-screen flex flex-col">

    <!-- Navbar -->
    <header class="border-b border-slate-800 bg-slate-900/90 sticky top-0 z-50 px-6 py-4 flex items-center justify-between">
        <div class="flex items-center space-x-3">
            <div class="h-10 w-10 rounded-xl bg-gradient-to-tr from-cyan-500 to-indigo-500 flex items-center justify-center text-white shadow-lg shadow-cyan-500/20">
                <i class="fa-solid fa-shield-halved text-lg"></i>
            </div>
            <div>
                <h1 class="text-lg font-bold bg-gradient-to-r from-white via-slate-200 to-slate-400 bg-clip-text text-transparent">Air-Gapped Data-Analysis-Agent</h1>
                <p class="text-xs text-slate-400">폐쇄망 로컬 SLM + 지능형 룰 엔진 기반 데이터 인텔리전스</p>
            </div>
        </div>
        <div class="flex items-center space-x-3">
            <span class="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                <span class="w-1.5 h-1.5 rounded-full bg-emerald-400 mr-1.5"></span>
                100% 오프라인 폐쇄망 모드
            </span>
            <span class="text-xs text-slate-400 border border-slate-700 bg-slate-800/80 px-2.5 py-1 rounded-md">
                <i class="fa-solid fa-server mr-1 text-cyan-400"></i> SLM Ready: Ollama / Rule
            </span>
        </div>
    </header>

    <!-- Main Container -->
    <main class="flex-1 max-w-7xl w-full mx-auto p-6 grid grid-cols-1 lg:grid-cols-12 gap-6">

        <!-- Left Column: Controls & Input (4 cols) -->
        <div class="lg:col-span-4 space-y-6">
            
            <!-- Data Source Upload Card -->
            <div class="glass-panel p-5 rounded-2xl shadow-xl">
                <h2 class="text-sm font-semibold text-slate-300 mb-3 flex items-center">
                    <i class="fa-solid fa-database mr-2 text-indigo-400"></i> 데이터 소스 연동
                </h2>
                
                <form id="uploadForm" class="space-y-3">
                    <div class="border-2 border-dashed border-slate-700 hover:border-cyan-500/50 rounded-xl p-4 text-center cursor-pointer transition" onclick="document.getElementById('fileInput').click()">
                        <i class="fa-solid fa-cloud-arrow-up text-2xl text-slate-500 mb-1"></i>
                        <p class="text-xs text-slate-300 font-medium">Excel(.xlsx) 또는 CSV 파일 업로드</p>
                        <p class="text-[11px] text-slate-500 mt-1">파일 선택 시 SQLite 테이블로 즉시 자동 변환</p>
                        <input type="file" id="fileInput" name="file" accept=".csv, .xlsx" class="hidden" onchange="handleFileUpload()">
                    </div>
                </form>

                <div class="mt-4 pt-3 border-t border-slate-800 text-xs text-slate-400 flex items-center justify-between">
                    <span>분석 대상 테이블:</span>
                    <select id="tableSelector" onchange="onTableSelectChange()" class="bg-slate-800 text-cyan-300 font-mono font-medium rounded px-2 py-1 border border-slate-700">
                    </select>
                </div>
            </div>

            <!-- Natural Language Query Card -->
            <div class="glass-panel p-5 rounded-2xl shadow-xl">
                <h2 class="text-sm font-semibold text-slate-300 mb-3 flex items-center">
                    <i class="fa-solid fa-wand-magic-sparkles mr-2 text-amber-400"></i> 자연어 질문하기
                </h2>

                <div class="space-y-3">
                    <textarea id="questionInput" rows="3" class="w-full bg-slate-900 border border-slate-700 rounded-xl p-3 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:border-cyan-500 transition" placeholder="예: '보도자료 제목별 핵심수치 비교해줘', '지역별 실적'"></textarea>

                    <div id="quickButtons" class="flex flex-wrap gap-1.5">
                    </div>

                    <button onclick="startAnalysis()" id="analyzeBtn" class="w-full bg-gradient-to-r from-cyan-600 via-indigo-600 to-indigo-500 hover:from-cyan-500 hover:to-indigo-400 text-white font-medium py-2.5 px-4 rounded-xl shadow-lg shadow-indigo-600/30 flex items-center justify-center space-x-2 transition">
                        <span>폐쇄망 심층 분석 시작</span>
                        <i class="fa-solid fa-arrow-right text-xs"></i>
                    </button>
                </div>
            </div>

            <!-- Report Export Card -->
            <div class="glass-panel p-5 rounded-2xl shadow-xl">
                <h2 class="text-sm font-semibold text-slate-300 mb-3 flex items-center">
                    <i class="fa-solid fa-file-export mr-2 text-emerald-400"></i> 보고서 다중 내보내기
                </h2>
                <p class="text-xs text-slate-400 mb-3">분석 결과, 시각화, 비즈니스 인사이트를 서식화된 파일로 즉시 다운로드합니다.</p>
                
                <div class="grid grid-cols-3 gap-2">
                    <a href="/export/excel" class="flex flex-col items-center justify-center p-3 rounded-xl bg-slate-800/80 hover:bg-emerald-950/40 border border-slate-700 hover:border-emerald-500/50 transition group">
                        <i class="fa-regular fa-file-excel text-emerald-400 text-xl mb-1 group-hover:scale-110 transition"></i>
                        <span class="text-xs font-semibold text-slate-300">Excel</span>
                        <span class="text-[10px] text-slate-500">.xlsx 서식</span>
                    </a>
                    <a href="/export/docx" class="flex flex-col items-center justify-center p-3 rounded-xl bg-slate-800/80 hover:bg-sky-950/40 border border-slate-700 hover:border-sky-500/50 transition group">
                        <i class="fa-regular fa-file-word text-sky-400 text-xl mb-1 group-hover:scale-110 transition"></i>
                        <span class="text-xs font-semibold text-slate-300">Word</span>
                        <span class="text-[10px] text-slate-500">.docx 문서</span>
                    </a>
                    <a href="/export/pptx" class="flex flex-col items-center justify-center p-3 rounded-xl bg-slate-800/80 hover:bg-amber-950/40 border border-slate-700 hover:border-amber-500/50 transition group">
                        <i class="fa-regular fa-file-powerpoint text-amber-400 text-xl mb-1 group-hover:scale-110 transition"></i>
                        <span class="text-xs font-semibold text-slate-300">PowerPoint</span>
                        <span class="text-[10px] text-slate-500">.pptx 슬라이드</span>
                    </a>
                </div>
            </div>

        </div>

        <!-- Right Column: Live Thinking Stream & Visuals (8 cols) -->
        <div class="lg:col-span-8 space-y-6">

            <!-- SSE Thinking Stream Container -->
            <div class="glass-panel p-5 rounded-2xl shadow-xl">
                <div class="flex items-center justify-between mb-3">
                    <h2 class="text-sm font-semibold text-slate-300 flex items-center">
                        <i class="fa-solid fa-microchip mr-2 text-cyan-400"></i> AI 에이전트 분석 단계 (SSE 투명 스트리밍)
                    </h2>
                    <span id="streamStatus" class="text-xs text-slate-500">대기 중</span>
                </div>
                
                <div id="thinkingBox" class="space-y-2 max-h-48 overflow-y-auto p-3 bg-slate-900/90 rounded-xl border border-slate-800 font-mono text-xs text-slate-300">
                    <div class="text-slate-500 italic">자연어 질문을 입력하고 [분석 시작]을 누르면 실시간 분석 과정이 스트리밍됩니다.</div>
                </div>

                <div id="sqlContainer" class="mt-3 hidden">
                    <div class="text-[11px] font-semibold text-slate-400 mb-1 flex items-center justify-between">
                        <span><i class="fa-solid fa-terminal mr-1 text-emerald-400"></i> 실행된 SQL 쿼리:</span>
                        <span id="engineBadge" class="text-[10px] bg-slate-800 text-cyan-300 border border-slate-700 px-2 py-0.5 rounded"></span>
                    </div>
                    <pre id="sqlOutput" class="bg-black/60 p-2.5 rounded-lg border border-emerald-500/30 text-emerald-300 text-xs overflow-x-auto"></pre>
                </div>
            </div>

            <!-- Visualization & Chart Recommendation -->
            <div class="glass-panel p-5 rounded-2xl shadow-xl">
                <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-4">
                    <div class="flex items-center space-x-2">
                        <span id="chartIcon" class="text-2xl">📊</span>
                        <div>
                            <h2 id="chartCategoryTitle" class="text-base font-bold text-slate-100">차트 시각화</h2>
                            <p id="chartCategoryDesc" class="text-xs text-slate-400">데이터 구조에 따라 최적의 비즈니스 차트가 자동 추천됩니다.</p>
                        </div>
                    </div>
                    <span id="chartBadge" class="self-start sm:self-auto text-xs font-semibold px-2.5 py-1 rounded-full bg-cyan-500/20 text-cyan-300 border border-cyan-500/30">
                        Recommendation Ready
                    </span>
                </div>

                <div class="relative w-full h-80 flex items-center justify-center bg-slate-900/60 rounded-xl border border-slate-800/80 p-3">
                    <canvas id="businessChart"></canvas>
                </div>
            </div>

            <!-- Business Insight Summary Card -->
            <div class="glass-panel p-5 rounded-2xl shadow-xl border-l-4 border-l-amber-500">
                <h2 class="text-sm font-semibold text-amber-400 mb-2 flex items-center">
                    <i class="fa-solid fa-lightbulb mr-2"></i> 비즈니스 인사이트 요약
                </h2>
                <div id="insightContent" class="text-sm text-slate-300 leading-relaxed space-y-1">
                    질문을 분석하면 여기에 핵심 실행 시사점과 수치 기반 인사이트가 요약됩니다.
                </div>
            </div>

            <!-- Raw Data Table -->
            <div class="glass-panel p-5 rounded-2xl shadow-xl overflow-hidden">
                <h2 class="text-sm font-semibold text-slate-300 mb-3 flex items-center">
                    <i class="fa-solid fa-table mr-2 text-slate-400"></i> 쿼리 결과 테이블 미리보기
                </h2>
                <div class="overflow-x-auto max-h-56">
                    <table id="dataTable" class="w-full text-left text-xs text-slate-300 border-collapse">
                        <thead class="bg-slate-800/80 text-slate-400 sticky top-0">
                            <tr id="tableHead"></tr>
                        </thead>
                        <tbody id="tableBody" class="divide-y divide-slate-800"></tbody>
                    </table>
                </div>
            </div>

        </div>

    </main>

    <footer class="border-t border-slate-800/80 py-4 text-center text-xs text-slate-500">
        Enterprise Air-Gapped Data-Analysis-Agent Architecture &copy; 2026. Non-Infringing & Commercial-Ready.
    </footer>

    <script>
        let chartInstance = null;

        function setQuery(q) {
            document.getElementById('questionInput').value = q;
        }

        async function loadTables() {
            const res = await fetch('/tables');
            const data = await res.json();
            const sel = document.getElementById('tableSelector');
            sel.innerHTML = '';
            
            data.tables.forEach(t => {
                const opt = document.createElement('option');
                opt.value = t;
                opt.innerText = t;
                if (t === data.active) opt.selected = true;
                sel.appendChild(opt);
            });

            updateQuickButtons(data.active);
        }

        function updateQuickButtons(tableName) {
            const btnBox = document.getElementById('quickButtons');
            btnBox.innerHTML = '';

            fetch('/tables')
                .then(r => r.json())
                .then(d => {
                    const cols = d.schema[tableName] || [];
                    if (cols.length >= 2) {
                        const col1 = cols[0].name;
                        const col2 = cols[1].name;
                        const col3 = cols.length > 2 ? cols[2].name : col1;

                        btnBox.innerHTML = `
                            <button onclick="setQuery('${col1}별 ${col2} 비교 분석해줘')" class="text-[11px] bg-slate-800 hover:bg-slate-700 text-cyan-300 px-2.5 py-1 rounded-md border border-slate-700">📊 ${col1}별 ${col2} 비교</button>
                            <button onclick="setQuery('${col1}별 ${col2} 상위 순위 보여줘')" class="text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-300 px-2.5 py-1 rounded-md border border-slate-700">🏆 상위 순위 랭킹</button>
                            <button onclick="setQuery('${col3} 기준 요약 분석해줘')" class="text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-300 px-2.5 py-1 rounded-md border border-slate-700">📈 ${col3} 요약</button>
                        `;
                    }
                });
        }

        async function onTableSelectChange() {
            const sel = document.getElementById('tableSelector');
            const target = sel.value;
            await fetch(`/set_active_table?t=${encodeURIComponent(target)}`);
            loadTables();
            if (target === 'result_01') {
                setQuery('제목별 핵심수치를 비교 분석해줘');
            } else {
                setQuery('지역별 매출과 이익 비교 분석해줘');
            }
            startAnalysis();
        }

        async function handleFileUpload() {
            const fileInput = document.getElementById('fileInput');
            if (!fileInput.files.length) return;
            
            const formData = new FormData();
            formData.append('file', fileInput.files[0]);

            const box = document.getElementById('thinkingBox');
            box.innerHTML = `<div class="text-cyan-400">📁 파일 업로드 및 SQLite 테이블 변환 중...</div>`;

            try {
                const res = await fetch('/upload', { method: 'POST', body: formData });
                const json = await res.json();
                if (json.success) {
                    box.innerHTML += `<div class="text-emerald-400">✅ 업로드 성공! 새 테이블 생성됨: <b>${json.table_name}</b> (총 ${json.row_count}건)</div>`;
                    await loadTables();
                    document.getElementById('tableSelector').value = json.table_name;
                    setQuery(`${json.table_name} 테이블의 주요 요약 실적을 비교 분석해줘`);
                    startAnalysis();
                } else {
                    box.innerHTML += `<div class="text-rose-400">❌ 업로드 실패: ${json.error}</div>`;
                }
            } catch (err) {
                box.innerHTML += `<div class="text-rose-400">❌ 서버 오류: ${err}</div>`;
            }
        }

        function startAnalysis() {
            const question = document.getElementById('questionInput').value.trim();
            if (!question) {
                alert('자연어 질문을 입력해주세요.');
                return;
            }

            const activeTable = document.getElementById('tableSelector').value || '';
            const box = document.getElementById('thinkingBox');
            const statusEl = document.getElementById('streamStatus');
            const sqlCont = document.getElementById('sqlContainer');
            const sqlOut = document.getElementById('sqlOutput');

            box.innerHTML = '';
            sqlCont.classList.add('hidden');
            statusEl.innerHTML = '<span class="text-cyan-400 step-pulse">폐쇄망 하이브리드 엔진 분석 중...</span>';

            const evtSource = new EventSource(`/analyze/stream?q=${encodeURIComponent(question)}&t=${encodeURIComponent(activeTable)}`);

            evtSource.onmessage = function(e) {
                const payload = JSON.parse(e.data);

                if (payload.type === 'step') {
                    const stepDiv = document.createElement('div');
                    stepDiv.className = 'text-slate-300';
                    const stepTag = document.createElement('span');
                    stepTag.className = 'text-cyan-400 font-semibold';
                    stepTag.textContent = `[${payload.step}] `;
                    stepDiv.appendChild(stepTag);
                    stepDiv.appendChild(document.createTextNode(payload.message));
                    box.appendChild(stepDiv);
                    box.scrollTop = box.scrollHeight;
                } else if (payload.type === 'sql') {
                    sqlCont.classList.remove('hidden');
                    sqlOut.innerText = payload.sql;
                    document.getElementById('engineBadge').innerText = payload.engine || 'Offline Engine';
                } else if (payload.type === 'done') {
                    statusEl.innerHTML = '<span class="text-emerald-400 font-medium">분석 완료</span>';
                    evtSource.close();
                    renderFullResults(payload.data);
                } else if (payload.type === 'error') {
                    statusEl.innerHTML = '<span class="text-rose-400">오류 발생</span>';
                    box.innerHTML += `<div class="text-rose-400 font-semibold mt-1">❌ ${payload.message}</div>`;
                    evtSource.close();
                }
            };

            evtSource.onerror = function() {
                statusEl.innerHTML = '<span class="text-slate-500">연결 종료</span>';
                evtSource.close();
            };
        }

        function renderFullResults(data) {
            const rec = data.chart_recommendation;
            document.getElementById('chartIcon').innerText = rec.recommended_icon || '📊';
            document.getElementById('chartCategoryTitle').innerText = `${rec.category} 차트`;
            document.getElementById('chartCategoryDesc').innerText = rec.reason;
            document.getElementById('chartBadge').innerText = `${rec.category} Category`;

            const insightBox = document.getElementById('insightContent');
            insightBox.innerHTML = data.business_insights
                .replace(/\\*\\*(.*?)\\*\\*/g, '<b class="text-white">$1</b>')
                .replace(/\\n/g, '<br>');

            const headTr = document.getElementById('tableHead');
            const tbody = document.getElementById('tableBody');
            headTr.innerHTML = '';
            tbody.innerHTML = '';

            data.columns.forEach(col => {
                const th = document.createElement('th');
                th.className = 'py-2 px-3 border-b border-slate-700 font-semibold';
                th.innerText = col;
                headTr.appendChild(th);
            });

            data.rows.slice(0, 15).forEach(row => {
                const tr = document.createElement('tr');
                tr.className = 'hover:bg-slate-800/40 transition';
                row.forEach(val => {
                    const td = document.createElement('td');
                    td.className = 'py-2 px-3 border-b border-slate-800/80';
                    td.innerText = (typeof val === 'number') ? Number(val).toLocaleString() : val;
                    tr.appendChild(td);
                });
                tbody.appendChild(tr);
            });

            renderChart(data);
        }

        function renderChart(data) {
            const ctx = document.getElementById('businessChart').getContext('2d');
            if (chartInstance) chartInstance.destroy();
            if (!data.rows || !data.rows.length) return;

            const chartType = data.chart_recommendation.chart_type || 'bar';
            const tickStyle = { color: '#94a3b8', font: { family: 'Pretendard', size: 11 } };
            const gridStyle = { color: 'rgba(255, 255, 255, 0.05)' };
            const fmt = v => Number(v).toLocaleString();

            const bgColors = [
                'rgba(6, 182, 212, 0.85)',
                'rgba(99, 102, 241, 0.85)',
                'rgba(16, 185, 129, 0.85)',
                'rgba(245, 158, 11, 0.85)',
                'rgba(236, 72, 153, 0.85)',
                'rgba(168, 85, 247, 0.85)'
            ];
            const borderColors = ['#06b6d4', '#6366f1', '#10b981', '#f59e0b', '#ec4899', '#a855f7'];

            // 관계(산점도): x, y 모두 숫자
            if (chartType === 'scatter') {
                const pts = data.rows.map(r => ({ x: Number(r[0]), y: Number(r[1]) }));
                chartInstance = new Chart(ctx, {
                    type: 'scatter',
                    data: { datasets: [{ label: `${data.columns[0]} vs ${data.columns[1]}`, data: pts,
                        backgroundColor: 'rgba(6, 182, 212, 0.7)', borderColor: '#06b6d4', pointRadius: 5 }] },
                    options: {
                        responsive: true, maintainAspectRatio: false,
                        plugins: { legend: { labels: tickStyle } },
                        scales: {
                            x: { title: { display: true, text: data.columns[0], color: '#94a3b8' }, ticks: { ...tickStyle, callback: fmt }, grid: gridStyle },
                            y: { title: { display: true, text: data.columns[1], color: '#94a3b8' }, ticks: { ...tickStyle, callback: fmt }, grid: gridStyle }
                        }
                    }
                });
                return;
            }

            const labels = data.rows.map(r => {
                const str = String(r[0]);
                return str.length > 20 ? str.slice(0, 18) + '...' : str;
            });

            // 첫 컬럼(라벨)을 제외한 숫자 컬럼을 모두 데이터셋으로 사용
            const numIdxs = [];
            for (let c = 1; c < data.columns.length; c++) {
                if (data.rows.some(r => typeof r[c] === 'number')) numIdxs.push(c);
            }
            if (!numIdxs.length) numIdxs.push(data.columns.length > 1 ? 1 : 0);
            const useIdxs = (chartType === 'doughnut') ? numIdxs.slice(0, 1) : numIdxs.slice(0, 3);
            const multi = useIdxs.length > 1;

            const datasets = useIdxs.map((idx, k) => {
                const values = data.rows.map(r => (typeof r[idx] === 'number') ? r[idx] : (parseFloat(r[idx]) || 0));
                const color = borderColors[k % borderColors.length];
                return {
                    label: data.columns[idx] || '핵심 지표',
                    data: values,
                    backgroundColor: chartType === 'line' ? (multi ? color : 'rgba(6, 182, 212, 0.25)') : (multi ? bgColors[k % bgColors.length] : bgColors),
                    borderColor: chartType === 'line' ? color : (multi ? color : borderColors),
                    borderWidth: 2,
                    tension: 0.3,
                    fill: chartType === 'line' && !multi,
                    barPercentage: chartType === 'histogram' ? 1.0 : 0.9,
                    categoryPercentage: chartType === 'histogram' ? 1.0 : 0.8
                };
            });

            chartInstance = new Chart(ctx, {
                type: chartType === 'doughnut' ? 'doughnut' : (chartType === 'line' ? 'line' : 'bar'),
                data: { labels: labels, datasets: datasets },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: { labels: { color: '#94a3b8', font: { family: 'Pretendard', size: 12 } } },
                        tooltip: { callbacks: { label: context => `${context.dataset.label}: ${fmt(context.raw)}` } }
                    },
                    scales: (chartType === 'doughnut') ? {} : {
                        x: { ticks: tickStyle, grid: gridStyle },
                        y: { beginAtZero: true, ticks: { ...tickStyle, callback: fmt }, grid: gridStyle }
                    }
                }
            });
        }

        window.onload = async function() {
            await loadTables();
            const activeTable = document.getElementById('tableSelector').value;
            if (activeTable === 'result_01') {
                setQuery('제목별 핵심수치를 비교 분석해줘');
            } else {
                setQuery('지역별 매출과 이익 비교 분석해줘');
            }
            startAnalysis();
        };
    </script>
</body>
</html>
"""

@app.route('/')
def index():
    return render_template_string(HTML_TEMPLATE)

@app.route('/tables')
def list_tables():
    global current_active_table
    schema = get_db_schema()
    tables = list(schema.keys())
    if current_active_table not in tables and tables:
        current_active_table = tables[-1]
    return jsonify({
        "tables": tables,
        "active": current_active_table,
        "schema": schema
    })

@app.route('/set_active_table')
def set_active_table():
    global current_active_table
    t = request.args.get('t', '').strip()
    schema = get_db_schema()
    if t in schema:
        current_active_table = t
        return jsonify({"success": True, "active": t})
    return jsonify({"success": False, "error": "Table not found"}), 404

def read_csv_any_encoding(filepath):
    """한국 공공데이터 CSV는 CP949(EUC-KR)인 경우가 많아 인코딩을 순서대로 시도한다."""
    last_err = None
    for enc in ("utf-8-sig", "cp949", "euc-kr", "utf-16"):
        try:
            return pd.read_csv(filepath, encoding=enc)
        except (UnicodeDecodeError, UnicodeError) as e:
            last_err = e
    raise ValueError(f"CSV 인코딩을 인식하지 못했습니다: {last_err}")


@app.route('/upload', methods=['POST'])
def upload_file():
    global current_active_table
    if 'file' not in request.files:
        return jsonify({"success": False, "error": "No file uploaded"}), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({"success": False, "error": "Empty filename"}), 400

    # secure_filename 은 한글을 전부 지워버려서(예: '민원.xlsx' -> 'xlsx') 원본 이름은 테이블명에만 쓰고,
    # 저장 파일명은 무작위 이름 + 확장자로 만든다.
    original_name = os.path.basename(file.filename.replace("\\", "/"))
    base_name, ext = os.path.splitext(original_name)
    ext = ext.lower()
    if ext not in ('.csv', '.xlsx'):
        return jsonify({"success": False, "error": "지원하지 않는 파일 형식입니다 (.csv, .xlsx 가능)"}), 400

    filepath = os.path.join(app.config['UPLOAD_FOLDER'], f"{uuid.uuid4().hex}{ext}")
    file.save(filepath)

    try:
        df = read_csv_any_encoding(filepath) if ext == '.csv' else pd.read_excel(filepath)
        df.columns = [str(c).strip() or f"col_{i + 1}" for i, c in enumerate(df.columns)]

        table_name = re.sub(r"_+", "_", "".join(c if c.isalnum() else "_" for c in base_name)).strip("_").lower()
        if not table_name or table_name[0].isdigit():
            table_name = f"data_{table_name}".rstrip("_")
        if table_name.startswith("sqlite_"):
            table_name = "data_" + table_name

        conn = sqlite3.connect(DB_PATH)
        df.to_sql(table_name, conn, if_exists='replace', index=False)
        conn.close()

        current_active_table = table_name

        return jsonify({
            "success": True,
            "table_name": table_name,
            "row_count": len(df),
            "columns": list(df.columns)
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


def sse(obj):
    return f"data: {json.dumps(obj, ensure_ascii=False, default=str)}\n\n"


def run_readonly_query(sql):
    conn = open_readonly_db()
    try:
        cur = conn.cursor()
        cur.execute(sql)
        columns = [desc[0] for desc in cur.description] if cur.description else []
        rows = [list(r) for r in cur.fetchall()]
        return columns, rows
    finally:
        conn.close()


@app.route('/analyze/stream')
def analyze_stream():
    global current_active_table, current_session
    question = request.args.get('q', '').strip()
    req_table = request.args.get('t', '').strip()

    if req_table:
        current_active_table = req_table

    if not question:
        return Response(sse({"type": "error", "message": "질문이 비어있습니다."}), mimetype="text/event-stream")

    def generate_events():
        global current_session
        try:
            yield sse({'type': 'step', 'step': '1/5 Intent Parsing', 'message': f'폐쇄망 질의 수신 및 어휘 분석: "{question}"'})

            schema = get_db_schema()
            table_list = list(schema.keys())
            active_t = current_active_table if current_active_table in table_list else table_list[-1]
            col_names_str = ", ".join([c["name"] for c in schema[active_t]])

            yield sse({'type': 'step', 'step': '2/5 Schema Inspection', 'message': f'오프라인 DB 스키마 추출 완료. 대상: [{active_t}] (보유 컬럼: {col_names_str})'})

            slm_on = SLM_CONFIG["enabled"] and slm_available()
            engine_msg = (f'로컬 SLM({SLM_CONFIG["model"]}) 에 SQL 생성 요청 중... (최대 {SLM_CONFIG["timeout"]:.0f}초)'
                          if slm_on else 'Ollama 미실행 상태 → 오프라인 룰 엔진으로 SQL 생성')
            yield sse({'type': 'step', 'step': '3/5 Hybrid Engine (SLM / Rule)', 'message': engine_msg})

            sql, resolved_table, engine_name = smart_sql_synthesis(question, active_t)

            try:
                columns, rows = run_readonly_query(sql)
            except Exception as slm_err:
                if engine_name.startswith("Local SLM"):
                    # SLM 이 만든 SQL 이 틀렸으면 룰 엔진으로 다시 생성
                    yield sse({'type': 'step', 'step': '3/5 Fallback', 'message': f'SLM SQL 실행 실패({slm_err}) → 룰 엔진으로 재시도'})
                    sql, resolved_table, engine_name = smart_sql_synthesis(question, active_t, use_slm=False)
                    columns, rows = run_readonly_query(sql)
                else:
                    raise

            yield sse({'type': 'sql', 'sql': sql, 'engine': engine_name})
            yield sse({'type': 'step', 'step': '4/5 Query Execution', 'message': f'SQLite 읽기 전용 모드로 쿼리 실행 완료 (사용 엔진: {engine_name})'})

            chart_rec = recommend_chart_category(columns, rows, question)
            insights = generate_business_insight(question, columns, rows, chart_rec)

            yield sse({'type': 'step', 'step': '5/5 Insights & Chart Engine', 'message': f'총 {len(rows)}건 데이터로 {chart_rec["category"]} 차트 매핑 및 인사이트 요약 완료'})

            current_session = {
                "question": question,
                "sql": sql,
                "engine_used": engine_name,
                "table_name": resolved_table,
                "columns": columns,
                "rows": rows,
                "chart_recommendation": chart_rec,
                "business_insights": insights
            }

            yield sse({'type': 'done', 'data': current_session})

        except Exception as e:
            yield sse({'type': 'error', 'message': str(e)})

    return Response(generate_events(), mimetype='text/event-stream')

@app.route('/export/excel')
def export_excel():
    if not current_session['columns']:
        return "먼저 분석을 실행해주세요.", 400
    path = export_excel_report(current_session)
    return send_file(path, as_attachment=True, download_name="AirGapped_Business_Report.xlsx")

@app.route('/export/docx')
def export_docx():
    if not current_session['columns']:
        return "먼저 분석을 실행해주세요.", 400
    path = export_docx_report(current_session)
    return send_file(path, as_attachment=True, download_name="AirGapped_Business_Report.docx")

@app.route('/export/pptx')
def export_pptx():
    if not current_session['columns']:
        return "먼저 분석을 실행해주세요.", 400
    path = export_pptx_report(current_session)
    return send_file(path, as_attachment=True, download_name="AirGapped_Business_Report.pptx")

if __name__ == '__main__':
    host = os.environ.get("HOST", "127.0.0.1")   # 다른 PC 접속이 필요하면 HOST=0.0.0.0
    port = int(os.environ.get("PORT", "5001"))
    url = f"http://localhost:{port}"
    print("=" * 70)
    print("🛡️ Air-Gapped Data-Analysis-Agent (폐쇄망 전용 하이브리드 버전)")
    print(f"📍 URL: {url}   (종료: Ctrl + C)")
    print(f"⚡ Engine: Offline Rule Engine + Local SLM Adapter (Ollama: {'연결됨' if slm_available() else '미실행 → 룰 엔진 사용'})")
    print(f"🤖 SLM Model: {SLM_CONFIG['model']}  |  Timeout: {SLM_CONFIG['timeout']:.0f}s")
    print("🔒 100% On-Premise & Commercial Clean-Room Ready")
    print("=" * 70)
    if os.environ.get("OPEN_BROWSER", "1") != "0":
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    app.run(host=host, port=port, debug=False, threaded=True)
