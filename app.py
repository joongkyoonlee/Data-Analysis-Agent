"""
공공 데이터 분석기 (폐쇄망 전용 한국어 자연어 데이터 분석)

- 질문 해석: 브라우저의 규칙 엔진(static/kosql/kosql.js). AI 모델을 쓰지 않는다.
- 이 서버: 읽기 전용 SQL 실행, CSV·엑셀 업로드, 차트 추천·요약, 엑셀·워드·파워포인트 보고서 생성
- 모든 결과에 신뢰도 등급(✅확정 / 🟡추정 / ❌SQL 오류 / ⛔답변 불가) 표시
"""

import os
import re
import json
import math
import uuid
import sqlite3
import datetime
import pathlib
import threading
import webbrowser
import pandas as pd
from flask import Flask, request, jsonify, render_template_string, send_file
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from docx import Document
from docx.shared import Pt, RGBColor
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

NON_ADDITIVE = re.compile(r"(평균|avg|비율|비중|ratio|율$|률$|률\)|율\)|증감|소요일수|share)", re.I)

def is_non_additive(col):
    """비율·평균은 항목끼리 더하면 의미가 없다(합계·점유율 계산 금지)."""
    return bool(NON_ADDITIVE.search(str(col)))

def recommend_chart_category(columns, rows, question):
    col_names = [str(c).lower() for c in columns]
    q = question.lower()
    non_add = any(is_non_additive(c) for c in columns[1:])

    if col_names and col_names[0] == "구간":
        return {
            "category": "분포",
            "chart_type": "histogram",
            "recommended_icon": "📶",
            "reason": "값이 어느 구간에 몰려 있는지 한눈에 보여주는 히스토그램입니다.",
            "x_axis": columns[0],
            "y_axis": columns[1] if len(columns) > 1 else columns[0]
        }

    if (len(columns) == 2 and rows and all(isinstance(r[0], (int, float)) and isinstance(r[1], (int, float)) for r in rows[:20])
            and any(k in q for k in ["관계", "상관", "산점도", "연관"])):
        return {
            "category": "관계",
            "chart_type": "scatter",
            "recommended_icon": "🔗",
            "reason": "두 지표가 함께 움직이는지(상관관계) 확인하는 산점도입니다.",
            "x_axis": columns[0],
            "y_axis": columns[1]
        }

    time_keywords = ["date", "month", "year", "day", "order_date", "order_month", "날짜", "월", "일자", "추이", "시간", "배포일"]
    if any(k in col_names[0] for k in time_keywords) or any(k in q for k in ["추이", "월별", "일별", "트렌드", "시계열", "흐름"]):
        return {
            "category": "시계열",
            "chart_type": "line",
            "recommended_icon": "📈",
            "reason": "시간의 경과에 따른 지표 변화와 성장 흐름을 추적하기에 가장 적합한 선 그래프입니다.",
            "x_axis": columns[0],
            "y_axis": columns[1] if len(columns) > 1 else columns[0]
        }

    geo_keywords = ["region", "지역", "city", "도시", "서울", "경기", "부산", "대구", "광주", "대전", "location"]
    if any(k in col_names[0] for k in geo_keywords) or any(k in q for k in ["지역", "지리", "지역별"]):
        return {
            "category": "지역 비교",
            "chart_type": "bar",
            "recommended_icon": "🗺️",
            "reason": "지역/지리적 거점별 실적 편차를 파악할 수 있는 지역 비교 차트입니다.",
            "x_axis": columns[0],
            "y_axis": columns[1] if len(columns) > 1 else columns[0]
        }
        
    comp_keywords = ["비중", "점유율", "구성", "share", "percentage", "pct"]
    if not non_add and (any(k in col_names[0] for k in comp_keywords) or any(k in q for k in ["비중", "구성", "점유율", "도넛", "파이"])) and len(rows) <= 7:
        return {
            "category": "구성비",
            "chart_type": "doughnut",
            "recommended_icon": "🍩",
            "reason": "전체 합계 대비 각 항목이 차지하는 상대적 비중과 기여도를 명확히 표현합니다.",
            "x_axis": columns[0],
            "y_axis": columns[1] if len(columns) > 1 else columns[0]
        }

    return {
        "category": "비교",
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
    if category.startswith("관계"):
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
    if category.startswith("분포"):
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
    if len(columns) == 1 or (count == 1 and numeric_idx == 0):
        return head + f"1. **결과**: {columns[numeric_idx]} = **{_f(rows[0][numeric_idx])}**"
    if is_non_additive(num_col_name):
        hi, lo = max(pairs, key=lambda p: p[1]), min(pairs, key=lambda p: p[1])
        return (
            head
            + f"1. **가장 높음**: **'{hi[0]}'** {num_col_name} **{_f(hi[1])}**\n"
            + f"2. **가장 낮음**: **'{lo[0]}'** {num_col_name} **{_f(lo[1])}** (차이 {_f(hi[1] - lo[1])})\n"
            + f"3. **참고**: {num_col_name}은 비율·평균값이라 항목끼리 더하지 않았습니다. 항목별 단순 평균은 {_f(val_avg)}입니다."
        )

    if category.startswith("시계열"):
        first, last = pairs[0], pairs[-1]
        change = ((last[1] - first[1]) / first[1] * 100) if first[1] else 0
        peak = max(pairs, key=lambda p: p[1])
        return (
            head
            + f"1. **기간 변화**: {first[0]} **{_f(first[1])}** → {last[0]} **{_f(last[1])}** (변화율 {change:+.1f}%)\n"
            + f"2. **최고 시점**: **{peak[0]}**에 {num_col_name} **{_f(peak[1])}**로 가장 높았습니다.\n"
            + (f"3. **기간 평균**: {count}개 시점의 단순 평균은 {_f(val_avg)}입니다(비율·평균값이라 합계는 내지 않음)." if is_non_additive(num_col_name)
               else f"3. **전체 규모 및 평균**: {count}개 시점 합계 **{_f(val_total)}**, 시점당 평균 {_f(val_avg)}입니다.")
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
    ws.title = "분석 결과"
    
    header_fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
    header_font = Font(name="맑은 고딕", size=11, bold=True, color="FFFFFF")
    title_font = Font(name="맑은 고딕", size=16, bold=True, color="1F4E79")
    meta_font = Font(name="맑은 고딕", size=9, color="595959", italic=True)
    body_font = Font(name="맑은 고딕", size=10)
    
    border_thin = Side(border_style="thin", color="D9D9D9")
    cell_border = Border(top=border_thin, left=border_thin, right=border_thin, bottom=border_thin)

    ws['B2'] = "데이터 분석 보고서 (폐쇄망)"
    ws['B2'].font = title_font
    
    ws['B3'] = f"발행일시: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')} | 분석 엔진: {data.get('engine_used', '규칙 엔진')}"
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
    ws.cell(row=curr_row, column=start_col, value="[핵심 분석 결과]").font = Font(name="맑은 고딕", size=12, bold=True, color="1F4E79")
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
    title_run = title_p.add_run("데이터 분석 보고서 (폐쇄망)")
    title_run.font.name = "맑은 고딕"
    title_run.font.size = Pt(22)
    title_run.font.bold = True
    title_run.font.color.rgb = RGBColor(31, 78, 121)
    
    meta_p = doc.add_paragraph()
    meta_p.add_run(f"분석 일시: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
    meta_p.add_run(f"분석 엔진: {data.get('engine_used', '규칙 엔진')} | 질의: {data['question']}\n")
    meta_p.add_run(f"추천 시각화 범주: {data['chart_recommendation'].get('category', '비교')}")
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
    p.text = "데이터 분석 결과 보고 (폐쇄망)"
    p.font.name = "Malgun Gothic"
    p.font.size = PptxPt(24)
    p.font.bold = True
    p.font.color.rgb = PptxRGBColor(31, 78, 121)
    
    p2 = tf.add_paragraph()
    p2.text = f"질문: \"{data['question']}\"  |  분석 엔진: {data.get('engine_used', '규칙 엔진')}"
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
    <title>공공 데이터 분석기 | 폐쇄망 자연어 데이터 분석</title>
    <!-- 폐쇄망 대응: 외부 CDN 대신 static/vendor 의 로컬 파일 사용 -->
    <script src="/static/vendor/tailwind.js"></script>
    <script src="/static/vendor/chart.umd.min.js"></script>
    <script src="/static/kosql/kosql.js"></script>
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
                <h1 class="text-lg font-bold bg-gradient-to-r from-white via-slate-200 to-slate-400 bg-clip-text text-transparent">공공 데이터 분석기</h1>
                <p class="text-xs text-slate-400">폐쇄망 전용 · 한국어 규칙 엔진 · 모든 결과에 신뢰도 표시</p>
            </div>
        </div>
        <div class="flex items-center space-x-3">
            <span class="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                <span class="w-1.5 h-1.5 rounded-full bg-emerald-400 mr-1.5"></span>
                100% 오프라인 폐쇄망 모드
            </span>
            <span class="text-xs text-slate-400 border border-slate-700 bg-slate-800/80 px-2.5 py-1 rounded-md">
                <i class="fa-solid fa-server mr-1 text-cyan-400"></i> 한국어 규칙 엔진 (AI 모델 없음)
            </span>
            <a href="/lexicon" target="_blank" class="text-xs text-amber-200 border border-amber-500/40 bg-amber-900/30 hover:bg-amber-800/40 px-2.5 py-1 rounded-md" title="답변불가 단어의 뜻을 승인하고 재검증 후 사전에 반영(담당자용)">
                <i class="fa-solid fa-book mr-1"></i> 사전 관리
            </a>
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
                        <i class="fa-solid fa-microchip mr-2 text-cyan-400"></i> 분석 과정
                    </h2>
                    <span id="streamStatus" class="text-xs text-slate-500">대기 중</span>
                </div>
                <div id="engineStatus" class="text-[11px] text-slate-400 mb-2">엔진 상태 확인 중…
                </div>
                
                <div id="thinkingBox" class="space-y-2 max-h-48 overflow-y-auto p-3 bg-slate-900/90 rounded-xl border border-slate-800 font-mono text-xs text-slate-300">
                    <div class="text-slate-500 italic">질문을 입력하고 [분석 시작]을 누르면 분석 과정이 여기에 표시됩니다.</div>
                </div>

                <div id="sqlContainer" class="mt-3 hidden">
                    <div class="text-[11px] font-semibold text-slate-400 mb-1 flex items-center justify-between">
                        <span><i class="fa-solid fa-terminal mr-1 text-emerald-400"></i> 실행된 SQL 쿼리:</span>
                        <span id="engineBadge" class="text-[10px] bg-slate-800 text-cyan-300 border border-slate-700 px-2 py-0.5 rounded"></span>
                    </div>
                    <pre id="sqlOutput" class="bg-black/60 p-2.5 rounded-lg border border-emerald-500/30 text-emerald-300 text-xs overflow-x-auto"></pre>
                </div>
            </div>

            <!-- 분석 신뢰도 (검증등급·오류·데이터 경고) -->
            <div id="gradeBanner" class="hidden"></div>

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
                        차트 추천 대기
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
                <div id="nextBox" class="hidden mt-3 pt-3 border-t border-slate-700">
                    <div class="text-xs text-slate-400 mb-1.5">🔎 이어서 해볼 분석 (누르면 바로 실행)</div>
                    <div id="nextButtons" class="flex flex-wrap gap-1.5"></div>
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
        공공 데이터 분석기 · 폐쇄망 전용 · 모든 데이터는 이 PC 안에서만 처리됩니다.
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

        function suggestQuestions(tableName) {
            const T = KO && KO.tables[tableName]; if (!T) return [];
            const strip = n => n.replace(/(명|_name)$/,'');
            const josa = (w, a, b) => { const c = w.charCodeAt(w.length - 1); return (c >= 0xAC00 && c <= 0xD7A3 && (c - 0xAC00) % 28) ? w + a : w + b; };
            const dims = T.columns.filter(c => c.role === 'dimension' && !c.isBool && c.values && c.values.length >= 2 && c.values.length <= 60 && !c.pii);
            const meas = T.columns.filter(c => c.role === 'measure').sort((a, b) => (/(액|금액|비용|매출|sales|amount|price|수량|건수)/i.test(b.name) ? 1 : 0) - (/(액|금액|비용|매출|sales|amount|price|수량|건수)/i.test(a.name) ? 1 : 0));
            const dt = T.columns.find(c => c.role === 'date');
            const d = dims[0], d2 = dims[1] || dims[0], m = meas[0], out = [];
            const agg = m && m.defaultAgg === 'AVG' ? '평균' : '합계';
            if (d && m) out.push(`${strip(d.name)}별 ${m.name} ${agg}`);
            if (d2) out.push(`${strip(d2.name)}별 건수`);
            if (d && m) out.push(`${josa(m.name, '이', '가')} 가장 ${m.defaultAgg === 'AVG' ? '높은' : '많은'} ${strip(d.name)}`);
            if (dt) out.push(m ? `월별 ${m.name} 추이` : '월별 건수 추이');
            if (d && d.values[0] && m) out.push(`${d.values[0]} ${m.name} ${agg}`);
            out.push('항목 목록 보여줘');
            if (m) out.push('기초 통계');
            const deep = nextAnalyses(tableName).find(q => /(검정|상관계수)/.test(q));
            if (deep) out.push(deep);
            return out;
        }

        // 기초 통계·항목 목록·분석 결과 다음에 보여줄 심층 분석 제안. 엔진이 실제로 해석하는 질문만 보여준다(해석 못 하면 버튼을 만들지 않음)
        function nextAnalyses(tableName, done) {
            const T = KO && KO.tables[tableName]; if (!T) return [];
            const josa = (w, a, b) => { const c = w.charCodeAt(w.length - 1); return (c >= 0xAC00 && c <= 0xD7A3 && (c - 0xAC00) % 28) ? w + a : w + b; };
            const dims = T.columns.filter(c => c.role === 'dimension' && c.values && c.values.length >= 2 && c.values.length <= 30 && !c.pii);
            const KEY = /(액|금액|비용|비$|료$|매출|요금|가격|단가|연봉|급여|소득|sales|amount|price|수량|건수|점수|만족도)/i;   // 결과로 보기 쉬운 항목을 앞에
            const meas = T.columns.filter(c => c.role === 'measure' && !c.pii && !c.isBool).sort((a, b) => (KEY.test(b.name) ? 1 : 0) - (KEY.test(a.name) ? 1 : 0));
            const m = meas[0], m2 = meas[1], d = dims.find(c => !c.isBool) || dims[0], d2 = dims.find(c => c !== d);
            const cand = [];
            if (m && m2) cand.push(`${josa(m.name, '과', '와')} ${m2.name}의 상관계수`);
            if (d && m) cand.push(`${d.name}별 ${m.name} 차이 검정`);
            if (m && m2) cand.push(`${josa(m2.name, '이', '가')} ${m.name}에 미치는 영향 회귀분석`);
            if (d && d2) cand.push(`${josa(d.name, '과', '와')} ${d2.name}의 카이제곱 검정`);
            if (m) cand.push(`${m.name} 이상치`);
            if (d && m) cand.push(`${d.name}별 ${m.name} 중앙값`);
            if (m) cand.push(`${m.name} 표준편차`);
            if (d && d2) cand.push(`${josa(d.name, '과', '와')} ${d2.name} 교차표`);
            if (meas.length >= 3) cand.push('숫자 항목 상관분석');
            // 방금 한 분석과 같은 분석(항목 순서만 다른 것 포함)은 빼고, 엔진이 실제로 해석하는 질문만 남긴다
            const key = (a) => a ? JSON.stringify([a.fn, [a.y, a.by, a.col, ...(a.cols || []), ...(a.x || [])].filter(Boolean).sort()]) : null;
            const doneKey = done && done.analysis ? key(done.analysis) : null;
            return cand.filter(q => { if (done && q === done.question) return false; const r = KO.toSQL(q, {table: tableName}); return r.ok && (!doneKey || key(r.ir.analysis) !== doneKey); }).slice(0, 8);
        }

        function showNextAnalyses(tableName, question, intent, analysis) {
            const box = document.getElementById('nextBox'), btns = document.getElementById('nextButtons');
            const qs = ['profile', 'schema', 'analysis'].includes(intent) ? nextAnalyses(tableName, {question, analysis}) : [];
            if (!qs.length) { box.classList.add('hidden'); return; }
            btns.innerHTML = qs.map(q => `<button class="nextQ text-[11px] bg-indigo-900/60 hover:bg-indigo-800 text-indigo-200 px-2.5 py-1 rounded-md border border-indigo-700">${esc(q)}</button>`).join('');
            btns.querySelectorAll('.nextQ').forEach(b => b.onclick = () => { setQuery(b.innerText); startAnalysis(); });
            box.classList.remove('hidden');
        }

        async function updateQuickButtons(tableName) {
            const btnBox = document.getElementById('quickButtons');
            await initEngine();
            const qs = suggestQuestions(tableName);
            btnBox.innerHTML = qs.map(q => `<button class="quickQ text-[11px] bg-slate-800 hover:bg-slate-700 text-cyan-300 px-2.5 py-1 rounded-md border border-slate-700 mr-1 mb-1">${esc(q)}</button>`).join('');
            btnBox.querySelectorAll('.quickQ').forEach(b => b.onclick = () => { setQuery(b.innerText); startAnalysis(); });
            if (qs.length && !document.getElementById('questionInput').value) setQuery(qs[0]);
        }

        async function onTableSelectChange() {
            const target = document.getElementById('tableSelector').value;
            await fetch(`/set_active_table?t=${encodeURIComponent(target)}`);
            document.getElementById('questionInput').value = '';
            await updateQuickButtons(target);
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
                    box.innerHTML += `<div class="text-emerald-400">✅ 업로드 성공! 새 테이블 생성됨: <b>${esc(json.table_name)}</b> (총 ${json.row_count}건)</div>`;
                    for (const n of (json.notes || [])) box.innerHTML += `<div class="text-amber-300">• ${esc(n)}</div>`;
                    await initEngine(true);
                    await loadTables();
                    document.getElementById('tableSelector').value = json.table_name;
                    document.getElementById('questionInput').value = '';
                    await updateQuickButtons(json.table_name);
                    box.innerHTML += `<div class="text-slate-300">아래 추천 질문을 누르거나 직접 질문을 입력하세요.</div>`;
                } else {
                    box.innerHTML += `<div class="text-rose-400">❌ 업로드 실패: ${json.error}</div>`;
                }
            } catch (err) {
                box.innerHTML += `<div class="text-rose-400">❌ 서버 오류: ${err}</div>`;
            }
        }

        // ───────── kosql 규칙 엔진 (브라우저에서 해석, 서버는 읽기 전용 실행만 담당) ─────────
        let KO = null, KO_PROFILE = null, ENGINES = null;
        const GRADE_STYLE = {
            confirmed: 'border-emerald-500 bg-emerald-950/40 text-emerald-200',
            estimated: 'border-amber-400 bg-amber-950/40 text-amber-100',
            error: 'border-rose-600 bg-rose-950/70 text-rose-100',
            refused: 'border-slate-500 bg-slate-800/70 text-slate-200'
        };
        const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
        const postJSON = async (url, body) => (await fetch(url, {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)})).json();

        async function initEngine(force) {
            if (KO && !force) return;
            const p = await (await fetch('/api/profile')).json();
            KO = new KoSQL({ lexicon: p.lexicon || {} });
            for (const t of Object.values(p.tables)) KO.addTable(t);
            KO_PROFILE = p;
            if (!ENGINES) {
                ENGINES = await (await fetch('/api/engines')).json();
                const el = document.getElementById('engineStatus');
                if (el) el.innerHTML = `규칙 엔진 ✅`;
            }
        }

        function logStep(tag, msg, cls) {
            const box = document.getElementById('thinkingBox');
            const d = document.createElement('div'); d.className = cls || 'text-slate-300';
            d.innerHTML = `<span class="text-cyan-400 font-semibold">[${esc(tag)}]</span> ${esc(msg)}`;
            box.appendChild(d); box.scrollTop = box.scrollHeight;
        }

        function renderGrade(r) {
            const G = KoSQL.GRADES[r.grade] || KoSQL.GRADES.refused;
            const el = document.getElementById('gradeBanner');
            el.className = 'p-4 rounded-2xl border-l-4 shadow-xl ' + (GRADE_STYLE[r.grade] || GRADE_STYLE.refused);
            let h = `<div class="text-base font-bold">${G.icon} 분석 신뢰도: ${G.label}</div><div class="text-xs opacity-90 mt-0.5">${esc(G.desc)}</div>`;
            if (r.explanation) h += `<div class="text-xs mt-2"><b>해석</b> · ${esc(r.explanation)}</div>`;
            if (r.engine) h += `<div class="text-xs"><b>사용 엔진</b> · ${esc(r.engine)}</div>`;
            for (const n of (r.notes || [])) h += `<div class="text-xs">• ${esc(n)}</div>`;
            for (const w of (r.warnings || [])) h += `<div class="text-xs text-amber-300 font-semibold">⚠ 데이터 주의: ${esc(w)}</div>`;
            if (r.error) h += `<div class="text-xs text-rose-300 font-semibold">❌ 오류 내용: ${esc(r.error)}</div>`;
            if (r.reason) h += `<div class="text-xs mt-1"><b>답하지 않은 이유</b> · ${esc(r.reason)}</div>`;
            if (r.grade === 'refused' && r.unknown && r.unknown.length) {
                // 모르는 단어는 바로 사전에 넣지 않는다: 질문 기록에 쌓이고, 담당자가 '사전 관리'에서 승인 + 회귀시험 통과 후에만 반영된다
                h += `<div class="text-xs mt-2"><b>해석하지 못한 단어</b> · ${r.unknown.map(w => `'${esc(w)}'`).join(', ')}</div>`;
                h += `<div class="text-xs opacity-90">이 질문은 <b>사전 보강 후보</b>로 기록되었습니다. 담당자가 <a href="/lexicon" target="_blank" class="underline text-amber-200">사전 관리</a>에서 뜻을 승인하고 기존 질문 재검증을 통과하면 다음부터 🟡추정으로 답합니다.</div>`;
            }
            if (r.sql) h += `<div class="text-xs mt-2">이 결과가 맞나요? <button id="fbOk" class="bg-slate-700 hover:bg-slate-600 px-2 py-0.5 rounded">맞아요</button> <button id="fbBad" class="bg-rose-800 hover:bg-rose-700 px-2 py-0.5 rounded">틀렸어요</button> <span id="fbMsg"></span></div>`;
            el.innerHTML = h; el.classList.remove('hidden');
            const fb = async (verdict) => { const comment = verdict === 'wrong' ? (prompt('무엇이 틀렸는지 적어 주시면 개선에 씁니다 (선택)') || '') : ''; await postJSON('/api/feedback', {verdict, question: r.question, table: r.table, sql: r.sql, comment}); document.getElementById('fbMsg').innerText = '기록했습니다. 감사합니다.'; };
            const bo = document.getElementById('fbOk'), bb = document.getElementById('fbBad'); if (bo) bo.onclick = () => fb('ok'); if (bb) bb.onclick = () => fb('wrong');
        }

        async function startAnalysis() {
            const question = document.getElementById('questionInput').value.trim();
            if (!question) { alert('자연어 질문을 입력해주세요.'); return; }
            const table = document.getElementById('tableSelector').value || '';
            const statusEl = document.getElementById('streamStatus');
            document.getElementById('thinkingBox').innerHTML = '';
            document.getElementById('sqlContainer').classList.add('hidden');
            statusEl.innerHTML = '<span class="text-cyan-400 step-pulse">분석 중...</span>';
            try {
                await initEngine();
                logStep('1 규칙 엔진', `질문 해석: "${question}" (표: ${table})`);
                const hooks = {
                    execute: async (sql) => { const j = await postJSON('/api/exec', {sql}); if (j.error) throw new Error(j.error); return j; },
                    analyze: async (spec) => { const j = await postJSON('/api/analyze', spec); if (j.error) throw new Error(j.error); return j; }
                };
                const r = await KO.ask(question, {table}, hooks);
                r.table = r.table || table;
                if (r.sql) { document.getElementById('sqlContainer').classList.remove('hidden'); document.getElementById('sqlOutput').innerText = r.sql; document.getElementById('engineBadge').innerText = r.engine || ''; }
                logStep('결과', `${(KoSQL.GRADES[r.grade]||{}).icon || ''} ${(KoSQL.GRADES[r.grade]||{}).label || r.grade}${r.result ? ` · ${r.result.rows.length}행` : ''}`, r.grade === 'confirmed' ? 'text-emerald-400' : 'text-amber-300');
                renderGrade(r);
                const fin = await postJSON('/api/finalize', {question, table: r.table, sql: r.sql, engine: r.engine, intent: r.intent || '', grade: r.grade, explanation: r.explanation,
                    notes: r.notes, warnings: r.warnings, error: r.error, reason: r.reason, unknown: r.unknown || [], analysis: r.analysis || null, summary: r.summary || [], columns: r.result ? r.result.columns : [], rows: r.result ? r.result.rows : []});
                statusEl.innerHTML = '<span class="text-emerald-400 font-medium">분석 완료</span>';
                renderFullResults(fin);
                showNextAnalyses(r.table, question, r.grade === 'refused' ? '' : (r.intent || ''), r.analysis);
            } catch (err) {
                statusEl.innerHTML = '<span class="text-rose-400">오류 발생</span>';
                logStep('오류', String(err.message || err), 'text-rose-400 font-semibold');
                renderGrade({grade: 'error', error: String(err.message || err), notes: []});
            }
        }

        function renderFullResults(data) {
            const rec = data.chart_recommendation;
            document.getElementById('chartIcon').innerText = rec.recommended_icon || '📊';
            document.getElementById('chartCategoryTitle').innerText = rec.chart_type === 'none' ? `${rec.category} (표로 보기)` : `${rec.category} 차트`;
            document.getElementById('chartCategoryDesc').innerText = rec.reason;
            document.getElementById('chartBadge').innerText = `${rec.category} 유형`;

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

            const showN = data.overview ? 300 : 15;   // 기초 통계·항목 목록은 항목 전체를 보여준다
            data.rows.slice(0, showN).forEach(row => {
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
            ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.textBaseline = 'alphabetic';
            if (!data.rows || !data.rows.length || data.chart_recommendation.chart_type === 'none') {
                chartInstance = null; ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
                if (data.rows && data.rows.length) {   // 표로 보는 결과: 빈 차트 칸 대신 안내 문구
                    ctx.font = '15px sans-serif'; ctx.fillStyle = '#94a3b8'; ctx.textAlign = 'center';
                    ctx.fillText('이 결과는 차트 대신 아래 표와 요약으로 보여줍니다.', ctx.canvas.width / 2, ctx.canvas.height / 2);
                }
                return;
            }
            if (data.columns.length === 1 && data.rows.length === 1) {   // 단일 값은 차트 대신 큰 숫자로
                chartInstance = null; document.getElementById("chartCategoryTitle").innerText = "단일 값 결과";
                document.getElementById('chartCategoryDesc').innerText = '하나의 숫자이므로 차트를 그리지 않습니다.';
                const v = data.rows[0][0];
                const txt = typeof v === 'number' ? (Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, {maximumFractionDigits: 4})) : String(v);
                // 캔버스를 화면 크기에 맞춘 뒤, 숫자가 폭을 넘으면 글자 크기를 줄인다(큰 금액이 잘리지 않게)
                const cv = ctx.canvas, dpr = window.devicePixelRatio || 1;
                const cw = cv.clientWidth || cv.width, ch = cv.clientHeight || cv.height;
                cv.width = Math.round(cw * dpr); cv.height = Math.round(ch * dpr);
                ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, cw, ch);
                let size = 48; ctx.font = `bold ${size}px sans-serif`;
                while (size > 12 && ctx.measureText(txt).width > cw * 0.92) { size -= 2; ctx.font = `bold ${size}px sans-serif`; }
                ctx.fillStyle = '#e2e8f0'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
                ctx.fillText(txt, cw / 2, ch / 2);
                cv.title = txt;
                return;
            }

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
            await initEngine();
            await loadTables();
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

def read_csv_any_encoding(filepath, **kw):
    """한국 공공데이터 CSV는 CP949(EUC-KR)인 경우가 많아 인코딩을 순서대로 시도한다."""
    last_err = None
    for enc in ("utf-8-sig", "cp949", "euc-kr", "utf-16"):
        try:
            return pd.read_csv(filepath, encoding=enc, **kw)
        except (UnicodeDecodeError, UnicodeError) as e:
            last_err = e
    raise ValueError(f"CSV 인코딩을 인식하지 못했습니다: {last_err}")


def read_csv_raw(filepath):
    """줄마다 칸 수가 달라도 읽는다(제목 줄·단위 줄이 위에 있는 CSV). 모든 칸은 글자, 빈 칸은 None."""
    import csv
    data = open(filepath, "rb").read()
    for enc in ("utf-8-sig", "cp949", "euc-kr", "utf-16"):
        try:
            text = data.decode(enc)
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
    else:
        raise ValueError("CSV 인코딩을 인식하지 못했습니다.")
    rows = list(csv.reader(text.splitlines()))
    width = max((len(r) for r in rows), default=0)
    return pd.DataFrame([[(v if v.strip() else None) for v in r] + [None] * (width - len(r)) for r in rows])


_NUM_TEXT = re.compile(r"^-?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?$")

def _is_blank(v):
    return v is None or (isinstance(v, float) and math.isnan(v)) or (isinstance(v, str) and not v.strip())

def _is_label(v):
    """머리글 칸으로 볼 수 있는 값: 숫자가 아닌 글자"""
    return isinstance(v, str) and v.strip() != "" and not _NUM_TEXT.match(v.strip())

def find_header_row(raw, scan=30):
    """엑셀 위쪽의 제목·빈 줄·합계 줄을 건너뛰고 머리글 줄을 찾는다. 글자 칸이 가장 많고(2칸 이상),
    채워진 칸의 60% 이상이 글자이며, 글자가 서로 겹치지 않는 첫 줄. 못 찾으면 None."""
    best, best_n = None, 1
    for i in range(min(scan, len(raw))):
        vals = [v for v in raw.iloc[i].tolist() if not _is_blank(v)]
        labels = [str(v).strip() for v in vals if _is_label(v)]
        if len(labels) > best_n and len(labels) >= 0.6 * len(vals) and len(set(labels)) >= 0.9 * len(labels):
            best, best_n = i, len(labels)
    return best

def tidy_frame(df, raw_reader, force_header=False):
    """업로드 표 정리: (1) 머리글이 대부분 'Unnamed: n'이면 머리글 줄을 다시 찾는다
    (2) 완전히 빈 줄·빈 열 제거 (3) 숫자만 든 글자 열을 숫자로 (4) 같은 이름 열은 _2, _3 … 붙임. 바꾼 내용은 notes로 알린다."""
    notes = []
    cols = [str(c) for c in df.columns]
    if force_header or (cols and sum(c.startswith("Unnamed:") for c in cols) * 2 >= len(cols)):
        raw = raw_reader()
        h = find_header_row(raw)
        if h is None and force_header:
            h = 0
        if h is not None:
            head = raw.iloc[h].tolist()
            df = raw.iloc[h + 1:].reset_index(drop=True)
            df.columns = [("" if _is_blank(v) else str(v).strip()) for v in head]
            notes.append(f"파일 {h + 1}번째 줄을 머리글로 읽었습니다(위의 {h}줄은 제목·빈 줄·합계로 보고 건너뜀). 머리글이 맞는지 '항목 목록 보여줘'로 확인하세요.")
    n_rows, n_cols = df.shape
    df = df.dropna(how="all")
    keep = [not (str(c).startswith("Unnamed:") or str(c) == "") or df.iloc[:, j].notna().any() for j, c in enumerate(df.columns)]
    df = df.iloc[:, [j for j, k in enumerate(keep) if k]]
    if n_rows - len(df):
        notes.append(f"완전히 빈 줄 {n_rows - len(df)}개를 뺐습니다.")
    if n_cols - df.shape[1]:
        notes.append(f"이름도 값도 없는 빈 열 {n_cols - df.shape[1]}개를 뺐습니다.")
    names, seen = [], {}
    for i, c in enumerate(df.columns):
        c = str(c).strip() or f"col_{i + 1}"
        seen[c] = seen.get(c, 0) + 1
        names.append(c if seen[c] == 1 else f"{c}_{seen[c]}")
    df.columns = names
    df = df.copy()
    for c in df.columns:
        col = df[c]
        if pd.api.types.is_numeric_dtype(col):
            continue
        vals = [v for v in col.tolist() if not _is_blank(v)]
        if not vals:
            continue
        dash = sum(1 for v in vals if isinstance(v, str) and v.strip() == "-")
        ok = all((isinstance(v, (int, float)) and not isinstance(v, bool)) or (isinstance(v, str) and _NUM_TEXT.match(v.strip())) for v in vals if not (isinstance(v, str) and v.strip() == "-"))
        if ok and len(vals) > dash:
            df[c] = [None if _is_blank(v) or (isinstance(v, str) and v.strip() == "-") else (float(str(v).replace(",", "")) if isinstance(v, str) else v) for v in col.tolist()]
            df[c] = pd.to_numeric(df[c])
            if dash:
                notes.append(f"'{c}'의 '-' {dash}칸은 빈 값으로 보고 숫자 열로 읽었습니다.")
    return df, notes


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
        ragged = False
        if ext == '.csv':
            try:
                df = read_csv_any_encoding(filepath)
            except pd.errors.ParserError:
                # 위쪽 제목·단위 줄의 칸 수가 본문과 달라 표준 방식으로 못 읽는 CSV → 줄 단위로 읽어 머리글 줄을 찾는다
                df, ragged = pd.DataFrame(), True
        else:
            df = pd.read_excel(filepath)
        raw_reader = (lambda: read_csv_raw(filepath)) if ext == '.csv' else (lambda: pd.read_excel(filepath, header=None))
        df, notes = tidy_frame(df, raw_reader, force_header=ragged)
        if ext == '.xlsx':
            try:
                sheets = pd.ExcelFile(filepath).sheet_names
                if len(sheets) > 1:
                    notes.append(f"시트 {len(sheets)}개 중 첫 시트('{sheets[0]}')만 읽었습니다.")
            except Exception:
                pass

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
            "columns": list(df.columns),
            "notes": notes
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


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


@app.route('/export/excel')
def export_excel():
    if not current_session['columns']:
        return "먼저 분석을 실행해주세요.", 400
    path = export_excel_report(current_session)
    return send_file(path, as_attachment=True, download_name="데이터분석_보고서.xlsx")

@app.route('/export/docx')
def export_docx():
    if not current_session['columns']:
        return "먼저 분석을 실행해주세요.", 400
    path = export_docx_report(current_session)
    return send_file(path, as_attachment=True, download_name="데이터분석_보고서.docx")

@app.route('/export/pptx')
def export_pptx():
    if not current_session['columns']:
        return "먼저 분석을 실행해주세요.", 400
    path = export_pptx_report(current_session)
    return send_file(path, as_attachment=True, download_name="데이터분석_보고서.pptx")

# ═════════════════════════════════════════════════════════════════════
#  kosql 규칙 엔진 연동 (표 정보 제공·읽기 전용 실행·학습 사전) + 검증등급
# ═════════════════════════════════════════════════════════════════════
LEARNED_PATH = os.path.join(BASE_DIR, 'learned_lexicon.json')

def table_profile(t):
    conn = open_readonly_db()
    try:
        cols = []
        for _, n, ty, *_ in conn.execute(f"PRAGMA table_info({q_ident(t)})"):
            C = q_ident(n)
            d, mn, mx, nl = conn.execute(f"SELECT COUNT(DISTINCT {C}), MIN({C}), MAX({C}), SUM({C} IS NULL) FROM {q_ident(t)}").fetchone()
            sample = conn.execute(f"SELECT {C} FROM {q_ident(t)} WHERE {C} IS NOT NULL LIMIT 1").fetchone()
            sample = sample[0] if sample else None
            is_num = any(k in (ty or '').upper() for k in ("INT", "REAL", "NUM", "FLOA", "DOUB")) or (not ty and isinstance(sample, (int, float)))
            vals = None
            if not is_num and d is not None and d <= 300:
                vals = [r[0] for r in conn.execute(f"SELECT DISTINCT {C} FROM {q_ident(t)} WHERE {C} IS NOT NULL")]
            cols.append({"name": n, "type": "number" if is_num else "text", "distinct": d, "nulls": nl or 0,
                         "min": mn if is_num else None, "max": mx if is_num else None,
                         "minDate": None if is_num else mn, "maxDate": None if is_num else mx,
                         "sample": sample, "values": vals})
        return {"table": t, "columns": cols}
    finally:
        conn.close()

def load_learned():
    try:
        with open(LEARNED_PATH, encoding='utf-8') as f: return json.load(f)
    except Exception:
        return {}

@app.route('/api/engines')
def api_engines():
    return jsonify({"rule": True})

@app.route('/api/profile')
def api_profile():
    schema = get_db_schema()
    return jsonify({"tables": {t: table_profile(t) for t in schema}, "lexicon": load_learned()})

@app.route('/api/exec', methods=['POST'])
def api_exec():
    sql = request.get_json(force=True).get("sql", "")
    if not is_safe_select(sql):
        return jsonify({"error": "조회(SELECT/WITH) 단일 문장만 실행할 수 있습니다."})
    try:
        columns, rows = run_readonly_query(sql)
        return jsonify({"columns": columns, "rows": [dict(zip(columns, r)) for r in rows[:5000]]})
    except Exception as e:
        return jsonify({"error": f"SQL 실행 오류: {e}"})

ANALYSIS_MAX_ROWS = 500000

@app.route('/api/analyze', methods=['POST'])
def api_analyze():
    """통계 분석: 규칙 엔진이 고른 '미리 만든 분석 함수'를 읽기 전용 조회 결과에 적용한다(생성 코드 실행 없음)."""
    try:
        import analysis
    except ImportError:
        return jsonify({"refused": "통계 분석 라이브러리(scipy)가 이 PC에 설치되어 있지 않습니다. 인터넷 PC에서 '준비_인터넷PC에서_1회실행.bat'로 wheels를 다시 받아 오세요."})
    j = request.get_json(force=True)
    sql, fn, params = j.get("sql", ""), j.get("fn", ""), j.get("params") or {}
    if not is_safe_select(sql):
        return jsonify({"error": "조회(SELECT/WITH) 단일 문장만 실행할 수 있습니다."})
    if fn not in analysis.ANALYSES:
        return jsonify({"refused": f"지원하지 않는 분석입니다: {fn}"})
    try:
        columns, rows = run_readonly_query(sql)
    except Exception as e:
        return jsonify({"error": f"SQL 실행 오류: {e}"})
    if len(rows) > ANALYSIS_MAX_ROWS:
        return jsonify({"refused": f"행이 {len(rows):,}건으로 너무 많습니다({ANALYSIS_MAX_ROWS:,}건까지). 조건을 넣어 줄여 주세요."})
    df = pd.DataFrame(rows, columns=columns)
    try:
        return jsonify(analysis.run(fn, params, df))
    except Exception as e:
        return jsonify({"error": f"분석 계산 오류: {e}"})

ANALYSIS_TITLE = {"describe": "기술통계", "outliers": "이상치", "corr": "상관분석", "groupdiff": "그룹 차이 검정", "chi2": "카이제곱 검정", "regression": "회귀분석"}

GRADE_TEXT = {
    "confirmed": "✅ 확정 — 모든 단어를 데이터와 규칙으로 해석했습니다.",
    "estimated": "🟡 추정 — 일부를 사전·가정으로 해석했습니다. 해석 내용을 확인하세요.",
    "error": "❌ SQL 오류 — SQL 실행에 실패해 결과가 없습니다.",
    "refused": "⛔ 답변 불가 — 정확히 답할 수 없어 답하지 않았습니다.",
}

def overview_insight(intent, columns, rows):
    """기초 통계·항목 목록 결과 요약. 결과 표에 있는 숫자만 다시 말한다(새 계산·추정 없음)."""
    head = "💡 **요약**\n"
    ix = {c: i for i, c in enumerate(columns)}
    out = []
    if intent == "schema":
        kinds = {}
        for r in rows:
            kinds[r[ix["유형"]]] = kinds.get(r[ix["유형"]], 0) + 1
        out.append(f"1. **항목 수**: 총 **{len(rows)}개** ({', '.join(f'{k} {v}개' for k, v in kinds.items())})")
    else:
        out.append(f"1. **대상 항목**: **{len(rows)}개**")
    if "빈 값" in ix:
        miss = [(r[0] if intent != "schema" else r[ix["항목"]], r[ix["빈 값"]]) for r in rows if _num(r[ix["빈 값"]]) and r[ix["빈 값"]] > 0]
        miss.sort(key=lambda x: -x[1])
        out.append(f"{len(out) + 1}. **빈 값 있는 항목**: " + (", ".join(f"{n} {v:,}건" for n, v in miss[:8]) + (f" 외 {len(miss) - 8}개" if len(miss) > 8 else "") if miss else "없음"))
    if intent == "schema" and "고유값 수" in ix and "건수" in ix:
        single = [r[ix["항목"]] for r in rows if r[ix["고유값 수"]] == 1]
        if single:
            out.append(f"{len(out) + 1}. **값이 하나뿐인 항목**: {', '.join(map(str, single[:8]))}{' …' if len(single) > 8 else ''} (분석에 쓸 정보가 없음)")
    return head + "\n".join(out)

@app.route('/api/finalize', methods=['POST'])
def api_finalize():
    """kosql 결과를 차트·인사이트·보고서용 세션으로 정리한다. 검증등급·경고는 보고서에도 그대로 들어간다."""
    global current_session
    j = request.get_json(force=True)
    columns = j.get("columns") or []
    rows = [[r.get(c) for c in columns] for r in (j.get("rows") or [])]
    grade = j.get("grade", "refused")
    head = [f"**[분석 신뢰도] {GRADE_TEXT.get(grade, grade)}**"]
    if j.get("explanation"): head.append(f"• 해석: {j['explanation']}")
    for n in j.get("notes") or []: head.append(f"• {n}")
    for w in j.get("warnings") or []: head.append(f"• ⚠ 데이터 주의: {w}")
    if j.get("error"): head.append(f"• ❌ 오류 내용: {j['error']}")
    if j.get("reason"): head.append(f"• 답변하지 않은 이유: {j['reason']}")
    intent = j.get("intent") or ""
    if rows and intent == "analysis":
        fn = (j.get("analysis") or {}).get("fn", "")
        chart_rec = {"category": ANALYSIS_TITLE.get(fn, "통계 분석"), "chart_type": "none", "recommended_icon": "🧮",
                     "reason": "서버의 통계 함수(scipy)로 계산한 결과입니다. 표와 요약을 함께 보세요.", "x_axis": columns[0], "y_axis": columns[0]}
        body = "💡 **분석 결과**\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(j.get("summary") or [], start=1))
    elif rows and intent in ("profile", "schema"):
        chart_rec = {"category": "기초 통계" if intent == "profile" else "항목 목록", "chart_type": "none", "recommended_icon": "🧾",
                     "reason": "항목마다 단위가 달라 한 차트에 그리지 않고 표로 보여줍니다.", "x_axis": columns[0], "y_axis": columns[0]}
        body = overview_insight(intent, columns, rows)
    else:
        chart_rec = recommend_chart_category(columns, rows, j.get("question", "")) if rows else {"category": "결과 없음", "reason": "표시할 결과가 없습니다.", "recommended_icon": "⛔"}
        body = generate_business_insight(j.get("question", ""), columns, rows, chart_rec) if rows else ""
    current_session = {
        "question": j.get("question", ""), "sql": j.get("sql") or "", "engine_used": f"{j.get('engine', '')} / {GRADE_TEXT.get(grade, grade).split(' — ')[0]}",
        "table_name": j.get("table", ""), "columns": columns, "rows": rows,
        "chart_recommendation": chart_rec, "business_insights": "\n".join(head) + ("\n\n" + body if body else ""),
        "grade": grade, "overview": intent in ("profile", "schema", "analysis"),
    }
    log_question({"type": "answer", "question": j.get("question"), "table": j.get("table"), "grade": grade, "engine": j.get("engine"),
                  "sql": j.get("sql"), "reason": j.get("reason"), "error": j.get("error"), "rows": len(rows),
                  "unknown": [str(w) for w in (j.get("unknown") or [])][:20]})
    return jsonify(current_session)

LOG_PATH = os.path.join(BASE_DIR, 'logs', 'question_log.jsonl')

def log_question(obj):
    """질문·결과 기록: 거절·추정·오류 질문을 모아 사전과 규칙을 개선하는 데 쓴다(개인 PC에만 저장)."""
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        obj["time"] = datetime.datetime.now().isoformat(timespec="seconds")
        with open(LOG_PATH, "a", encoding="utf-8") as f: f.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
    except Exception:
        pass

@app.route('/api/feedback', methods=['POST'])
def api_feedback():
    j = request.get_json(force=True)
    log_question({"type": "feedback", "verdict": j.get("verdict"), "question": j.get("question"), "table": j.get("table"), "sql": j.get("sql"), "comment": j.get("comment")})
    return jsonify({"success": True})


# 사전 보강 순환(담당자용 '사전 관리' 화면): 답변불가 단어 → 후보 제안 → 승인 → 회귀시험 통과 후 반영
from lexicon_admin import create_blueprint as _lexicon_bp
app.register_blueprint(_lexicon_bp(BASE_DIR, DB_PATH, LOG_PATH, LEARNED_PATH))


if __name__ == '__main__':
    host = os.environ.get("HOST", "127.0.0.1")   # 다른 PC 접속이 필요하면 HOST=0.0.0.0
    port = int(os.environ.get("PORT", "5001"))
    url = f"http://localhost:{port}"
    print("=" * 70)
    print("공공 데이터 분석기 (폐쇄망 전용)")
    print(f"주소: {url}   (종료: 이 창을 닫거나 Ctrl + C)")
    print("분석 엔진: 한국어 규칙 엔진 (AI 모델 없음, 모든 결과에 신뢰도 표시)")
    print("모든 데이터는 이 PC 안에서만 처리됩니다.")
    print("=" * 70)
    if os.environ.get("OPEN_BROWSER", "1") != "0":
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    app.run(host=host, port=port, debug=False, threaded=True)
