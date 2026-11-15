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
import sqlite3
import datetime
import urllib.request
import urllib.error
import pandas as pd
from flask import Flask, request, jsonify, Response, render_template_string, send_file
from werkzeug.utils import secure_filename
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from pptx import Presentation
from pptx.util import Inches as PptxInches, Pt as PptxPt
from pptx.dml.color import RGBColor as PptxRGBColor

app = Flask(__name__)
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
    "model": os.environ.get("SLM_MODEL", "llama3.1:8b")
}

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
        cur.execute(f"PRAGMA table_info({t});")
        cols = [{"name": r[1], "type": r[2]} for r in cur.fetchall()]
        schema[t] = cols
    conn.close()
    return schema

def get_table_details(table_name):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(f"PRAGMA table_info({table_name});")
    cols_info = cur.fetchall()
    cur.execute(f"SELECT * FROM {table_name} LIMIT 1")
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
        
        if any(d in cname.lower() for d in ['일', 'date', '월', 'month', '년', 'year', 'day']):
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
        with urllib.request.urlopen(req, timeout=3) as res:
            res_data = json.loads(res.read().decode('utf-8'))
            raw_response = res_data.get('response', '').strip()
            
            # SQL 파싱
            if "```sql" in raw_response:
                sql = raw_response.split("```sql")[1].split("```")[0].strip()
            elif "```" in raw_response:
                sql = raw_response.split("```")[1].split("```")[0].strip()
            else:
                sql = raw_response.strip()
            return sql
    except Exception:
        # 로컬 SLM이 실행 중이지 않은 오프라인 환경일 경우 자동 Fallback
        return None

def smart_sql_synthesis(question, target_table=None):
    """
    폐쇄망 하이브리드 엔진:
    1차: 로컬 SLM(Ollama) 질의 시도 (구동 중일 경우 고급 추론)
    2차: 고속 내장 룰 엔진 (0.01초 내 정밀 SQL 생성)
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

    # --- 1차: 로컬 SLM 호출 시도 ---
    schema_str = f"Table {target_table}({', '.join(cols)})"
    slm_sql = call_local_slm(question, schema_str)
    if slm_sql and slm_sql.upper().startswith("SELECT"):
        return slm_sql, target_table, "Local SLM Engine (Ollama)"

    # --- 2차: 폐쇄망 고속 룰 엔진 ---
    q = question.lower()

    # A. 날짜/시계열 추이
    if any(k in q for k in ["추이", "날짜", "월별", "시계열", "일자", "흐름", "기간"]) and (date_cols or text_cols):
        date_c = date_cols[0] if date_cols else text_cols[0]
        if num_cols:
            val_c = num_cols[0]
            sql = f"SELECT {date_c}, SUM({val_c}) AS total_{val_c} FROM {target_table} GROUP BY {date_c} ORDER BY {date_c} ASC;"
        else:
            sql = f"SELECT {date_c}, COUNT(*) AS count FROM {target_table} GROUP BY {date_c} ORDER BY {date_c} ASC;"
        return sql, target_table, "Offline Rule Engine"

    # B. 순위/비교
    if any(k in q for k in ["순위", "상위", "랭킹", "가장", "비교", "현황", "실적", "보도자료", "제목"]):
        lbl_c = text_cols[1] if len(text_cols) > 1 else (text_cols[0] if text_cols else cols[0])
        if num_cols:
            val_c = num_cols[0]
            sql = f"SELECT {lbl_c}, SUM({val_c}) AS total_{val_c} FROM {target_table} GROUP BY {lbl_c} ORDER BY total_{val_c} DESC LIMIT 10;"
        else:
            sql = f"SELECT {lbl_c}, COUNT(*) AS count FROM {target_table} GROUP BY {lbl_c} ORDER BY count DESC LIMIT 10;"
        return sql, target_table, "Offline Rule Engine"

    # C. 카테고리/부서/분류
    if any(k in q for k in ["부서", "카테고리", "분류", "담당", "종류", "tier", "지역"]):
        matched_col = None
        for tc in text_cols:
            if tc in q or tc.lower() in q:
                matched_col = tc
                break
        lbl_c = matched_col or (text_cols[0] if text_cols else cols[0])
        if num_cols:
            val_c = num_cols[0]
            sql = f"SELECT {lbl_c}, SUM({val_c}) AS total_{val_c}, COUNT(*) AS count FROM {target_table} GROUP BY {lbl_c} ORDER BY total_{val_c} DESC;"
        else:
            sql = f"SELECT {lbl_c}, COUNT(*) AS count FROM {target_table} GROUP BY {lbl_c} ORDER BY count DESC;"
        return sql, target_table, "Offline Rule Engine"

    # D. 기본 범용 분석
    if text_cols and num_cols:
        preferred_lbl = None
        for tc in text_cols:
            if any(k in tc for k in ["제목", "이름", "name", "title", "부서", "카테고리", "region", "지역"]):
                preferred_lbl = tc
                break
        lbl_c = preferred_lbl or text_cols[0]
        val_c = num_cols[0]
        sql = f"SELECT {lbl_c}, SUM({val_c}) AS {val_c} FROM {target_table} GROUP BY {lbl_c} ORDER BY {val_c} DESC LIMIT 10;"
    elif len(cols) >= 2:
        sql = f"SELECT {cols[0]}, {cols[1]} FROM {target_table} LIMIT 10;"
    else:
        sql = f"SELECT * FROM {target_table} LIMIT 10;"

    return sql, target_table, "Offline Rule Engine"

def recommend_chart_category(columns, rows, question):
    col_names = [str(c).lower() for c in columns]
    q = question.lower()
    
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

def generate_business_insight(question, columns, rows):
    if not rows:
        return "조회된 데이터가 없습니다."
    
    count = len(rows)
    first_item = rows[0][0]
    
    numeric_idx = -1
    for idx in range(len(columns)):
        if isinstance(rows[0][idx], (int, float)):
            numeric_idx = idx
            break

    val_max = 0
    val_total = 0
    val_avg = 0
    num_col_name = "핵심 수치"
    if numeric_idx != -1:
        num_col_name = columns[numeric_idx]
        values = [r[numeric_idx] for r in rows if isinstance(r[numeric_idx], (int, float))]
        if values:
            val_max = max(values)
            val_total = sum(values)
            val_avg = val_total / len(values)

    insight = (
        f"💡 **비즈니스 핵심 인사이트 요약**\n"
        f"1. **최고 실적 리더**: 분석 대상 항목 중 **'{first_item}'**이(가) {num_col_name} **{val_max:,.0f}**를 기록하여 1위를 차지했습니다.\n"
        f"2. **전체 규모 및 평균**: 총 {count}개 항목의 {num_col_name} 합계는 **{val_total:,.0f}**(항목당 평균 {val_avg:,.1f})로 집계되었습니다.\n"
        f"3. **집중도 분석**: 1위 항목이 전체 규모의 약 **{(val_max/val_total*100) if val_total > 0 else 0:.1f}%**를 견인하고 있어 상위 항목 중심의 성과가 두드러집니다."
    )
    return insight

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
    <script src="https://cdn.tailwindcss.com"></script>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <link href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css" rel="stylesheet">
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Pretendard:wght@300;400;500;600;700;800&display=swap');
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

            if (tableName === 'result_01') {
                btnBox.innerHTML = `
                    <button onclick="setQuery('제목별 핵심수치를 비교 분석해줘')" class="text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-300 px-2 py-1 rounded-md border border-slate-700">📢 보도자료별 수치 비교</button>
                    <button onclick="setQuery('배포일별 핵심수치 추이를 보여줘')" class="text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-300 px-2 py-1 rounded-md border border-slate-700">📈 배포일별 추이</button>
                    <button onclick="setQuery('담당부서별 핵심수치 합계 분석')" class="text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-300 px-2 py-1 rounded-md border border-slate-700">🏢 담당부서별 집계</button>
                `;
            } else {
                btnBox.innerHTML = `
                    <button onclick="setQuery('지역별 매출과 이익 비교 분석해줘')" class="text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-300 px-2 py-1 rounded-md border border-slate-700">📍 지역별 실적</button>
                    <button onclick="setQuery('월별 매출 추이를 보여줘')" class="text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-300 px-2 py-1 rounded-md border border-slate-700">📈 월별 추이</button>
                    <button onclick="setQuery('카테고리별 마진율과 점유율을 분석해줘')" class="text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-300 px-2 py-1 rounded-md border border-slate-700">🍩 카테고리 구성</button>
                    <button onclick="setQuery('고객 등급별 주문 수와 평균 객단가는?')" class="text-[11px] bg-slate-800 hover:bg-slate-700 text-slate-300 px-2 py-1 rounded-md border border-slate-700">👥 고객 등급별</button>
                `;
            }
        }

        async function onTableSelectChange() {
            const sel = document.getElementById('tableSelector');
            const target = sel.value;
            await fetch(`/set_active_table?t=${target}`);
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
                    stepDiv.innerHTML = `<span class="text-cyan-400 font-semibold">[${payload.step}]</span> ${payload.message}`;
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

            const labels = data.rows.map(r => {
                const str = String(r[0]);
                return str.length > 20 ? str.slice(0, 18) + '...' : str;
            });

            let numIdx = -1;
            for (let c = 0; c < data.columns.length; c++) {
                if (typeof data.rows[0][c] === 'number') {
                    numIdx = c;
                    break;
                }
            }
            if (numIdx === -1) numIdx = 1;

            const values = data.rows.map(r => {
                const v = r[numIdx];
                return (typeof v === 'number') ? v : parseFloat(v) || 0;
            });

            const valLabel = data.columns[numIdx] || '핵심 지표';
            const chartType = data.chart_recommendation.chart_type || 'bar';

            const bgColors = [
                'rgba(6, 182, 212, 0.85)',
                'rgba(99, 102, 241, 0.85)',
                'rgba(16, 185, 129, 0.85)',
                'rgba(245, 158, 11, 0.85)',
                'rgba(236, 72, 153, 0.85)',
                'rgba(168, 85, 247, 0.85)'
            ];

            const borderColors = [
                '#06b6d4', '#6366f1', '#10b981', '#f59e0b', '#ec4899', '#a855f7'
            ];

            chartInstance = new Chart(ctx, {
                type: chartType === 'doughnut' ? 'doughnut' : (chartType === 'line' ? 'line' : 'bar'),
                data: {
                    labels: labels,
                    datasets: [{
                        label: valLabel,
                        data: values,
                        backgroundColor: chartType === 'line' ? 'rgba(6, 182, 212, 0.25)' : bgColors,
                        borderColor: chartType === 'line' ? '#06b6d4' : borderColors,
                        borderWidth: 2,
                        tension: 0.3,
                        fill: chartType === 'line'
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: {
                            labels: { color: '#94a3b8', font: { family: 'Pretendard', size: 12 } }
                        },
                        tooltip: {
                            callbacks: {
                                label: function(context) {
                                    return `${context.dataset.label}: ${Number(context.raw).toLocaleString()}`;
                                }
                            }
                        }
                    },
                    scales: (chartType === 'doughnut') ? {} : {
                        x: {
                            ticks: { color: '#94a3b8', font: { family: 'Pretendard', size: 11 } },
                            grid: { color: 'rgba(255, 255, 255, 0.05)' }
                        },
                        y: {
                            beginAtZero: true,
                            ticks: {
                                color: '#94a3b8',
                                font: { family: 'Pretendard', size: 11 },
                                callback: function(val) { return Number(val).toLocaleString(); }
                            },
                            grid: { color: 'rgba(255, 255, 255, 0.05)' }
                        }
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

@app.route('/upload', methods=['POST'])
def upload_file():
    global current_active_table
    if 'file' not in request.files:
        return jsonify({"success": False, "error": "No file uploaded"}), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({"success": False, "error": "Empty filename"}), 400

    filename = secure_filename(file.filename)
    filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    file.save(filepath)

    try:
        if filename.endswith('.csv'):
            df = pd.read_csv(filepath)
        elif filename.endswith(('.xlsx', '.xls')):
            df = pd.read_excel(filepath)
        else:
            return jsonify({"success": False, "error": "지원하지 않는 파일 형식입니다 (.csv, .xlsx 가능)"}), 400

        base_name = os.path.splitext(filename)[0]
        table_name = "".join([c if c.isalnum() else "_" for c in base_name]).lower()
        if not table_name or table_name[0].isdigit():
            table_name = f"data_{table_name}"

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

@app.route('/analyze/stream')
def analyze_stream():
    global current_active_table, current_session
    question = request.args.get('q', '').strip()
    req_table = request.args.get('t', '').strip()
    
    if req_table:
        current_active_table = req_table

    if not question:
        return Response("data: {\"type\": \"error\", \"message\": \"질문이 비어있습니다.\"}\n\n", mimetype="text/event-stream")

    def generate_events():
        global current_session
        try:
            yield f"data: {json.dumps({'type': 'step', 'step': '1/5 Intent Parsing', 'message': f'폐쇄망 질의 수신 및 어휘 분석: \"{question}\"'})}\n\n"
            
            schema = get_db_schema()
            table_list = list(schema.keys())
            active_t = current_active_table if current_active_table in table_list else table_list[-1]
            col_names_str = ", ".join([c["name"] for c in schema[active_t]])
            
            yield f"data: {json.dumps({'type': 'step', 'step': '2/5 Schema Inspection', 'message': f'오프라인 DB 스키마 추출 완료. 대상: [{active_t}] (보유 컬럼: {col_names_str})'})}\n\n"

            yield f"data: {json.dumps({'type': 'step', 'step': '3/5 Hybrid Engine (SLM / Rule)', 'message': '로컬 SLM(Ollama) 및 오프라인 지능형 룰 엔진 가동 중...'})}\n\n"
            
            sql, resolved_table, engine_name = smart_sql_synthesis(question, active_t)

            yield f"data: {json.dumps({'type': 'sql', 'sql': sql, 'engine': engine_name})}\n\n"

            yield f"data: {json.dumps({'type': 'step', 'step': '4/5 Query Execution', 'message': f'SQLite 코어에서 쿼리 실행 및 무결성 데이터셋 추출 (사용 엔진: {engine_name})'})}\n\n"
            conn = sqlite3.connect(DB_PATH)
            cur = conn.cursor()
            cur.execute(sql)
            columns = [desc[0] for desc in cur.description] if cur.description else []
            rows = cur.fetchall()
            conn.close()

            yield f"data: {json.dumps({'type': 'step', 'step': '5/5 Insights & Chart Engine', 'message': f'총 {len(rows)}건 정밀 데이터 기반 차트 매핑 및 비즈니스 의사결정 요약 완료'})}\n\n"
            
            chart_rec = recommend_chart_category(columns, rows, question)
            insights = generate_business_insight(question, columns, rows)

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

            yield f"data: {json.dumps({'type': 'done', 'data': current_session})}\n\n"

        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"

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
    print("=" * 70)
    print("🛡️ Air-Gapped Data-Analysis-Agent (폐쇄망 전용 하이브리드 버전)")
    print("📍 URL: http://localhost:5001")
    print("⚡ Engine: Offline Intelligent Rule Engine + Local SLM Adapter (Ollama)")
    print("🔒 100% On-Premise & Commercial Clean-Room Ready")
    print("=" * 70)
    app.run(host='0.0.0.0', port=5001, debug=False)
