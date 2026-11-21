# 🛡️ Air-Gapped Data-Analysis-Agent (폐쇄망 전용 비즈니스 데이터 인텔리전스)

외부 인터넷 연결 없이 **완전 오프라인 폐쇄망(망분리 환경)**에서 구동되는 대화형 데이터 분석 & 오피스 보고서 자동화 솔루션입니다.
화면에 쓰는 Tailwind, Chart.js, Font Awesome, Pretendard 폰트까지 `static/vendor`에 포함되어 있어 CDN 접속이 필요 없습니다.

---

## 🌟 주요 기능

1. **100% 온프레미스 / 폐쇄망 구동**: 외부 통신 없음. 서버는 기본적으로 내 PC(127.0.0.1)에서만 접속 가능합니다.
2. **하이브리드 듀얼 엔진**
   - **로컬 SLM (선택)**: 로컬 Ollama(Llama-3.1-8B, Qwen-2.5-7B, Phi-3 등)가 자연어를 SQL로 변환
   - **오프라인 룰 엔진 (기본)**: Ollama가 없거나, SLM이 만든 SQL이 실패하면 자동으로 룰 엔진이 처리
   - 한글 질문 동의어 인식(매출→sales, 이익→profit, 지역→region 등), 일련번호/코드 컬럼은 집계에서 제외
3. **자연어 → SQL → 6대 차트 자동 추천**
   | 질문 예시 | 차트 |
   |---|---|
   | "지역별 매출과 이익 비교" | 비교 / 지리 (막대, 여러 지표 동시 표시) |
   | "월별 매출 추이" | 시계열 (선) |
   | "고객 등급별 매출 비중" | 구성 (도넛) |
   | "만족도 분포", "매출 분포" | 분포 (히스토그램) |
   | "수량과 매출 관계" | 관계 (산점도 + 상관계수) |
   | "부서별 건수", "채널별 평균 만족도" | 건수 / 평균 집계 |
4. **안전장치**: 분석 쿼리는 SQLite **읽기 전용**으로 실행되고, SELECT/WITH 단일 조회문만 허용됩니다.
5. **업로드**: CSV(UTF-8, CP949/EUC-KR 자동 인식), Excel(.xlsx). 한글 파일명이 그대로 테이블명이 됩니다.
6. **오피스 보고서 3종 자동 생성**: Excel(.xlsx), Word(.docx), PowerPoint(.pptx, 16:9)

---

## 🚀 빠른 시작

### 방법 1. 더블클릭 (권장)
폴더 안의 **`run.bat`** 을 더블클릭하면 라이브러리 확인/설치 → 서버 실행 → 브라우저 열기까지 자동으로 진행됩니다.

### 방법 2. 명령 프롬프트
```cmd
cd "C:\Users\joong\Downloads\data analyse"
pip install -r requirements.txt
python app.py
```
브라우저에서 **http://localhost:5001** 접속. 종료는 실행 창에서 `Ctrl + C`.

---

## 📦 폐쇄망 PC에 설치하기

인터넷이 되는 PC에서 라이브러리 설치 파일을 미리 받아 함께 옮깁니다. (두 PC의 Python 버전을 맞추세요)
```cmd
:: 인터넷 PC
pip download -r requirements.txt -d wheels

:: 폐쇄망 PC (프로젝트 폴더 + wheels 폴더를 옮긴 뒤)
pip install --no-index --find-links wheels -r requirements.txt
python app.py
```

---

## ⚙️ 설정 (환경변수, 모두 선택)

| 변수 | 기본값 | 설명 |
|---|---|---|
| `SLM_MODEL` | `llama3.1:8b` | 사용할 Ollama 모델 |
| `SLM_ENDPOINT` | `http://localhost:11434/api/generate` | Ollama 주소 |
| `SLM_TIMEOUT` | `60` | SLM 응답 대기 시간(초) |
| `HOST` | `127.0.0.1` | 다른 PC에서도 접속하게 하려면 `0.0.0.0` |
| `PORT` | `5001` | 서버 포트 |
| `OPEN_BROWSER` | `1` | `0`이면 실행 시 브라우저 자동 열기 끔 |

```cmd
:: 예: Qwen 모델 사용
ollama run qwen2.5:7b
set SLM_MODEL=qwen2.5:7b
python app.py
```
*(Ollama가 없거나 꺼져 있어도 내장 룰 엔진으로 정상 작동합니다.)*

---

## 📁 폴더 구조
```
app.py              # 서버 + 분석 엔진 + 웹 화면 + 보고서 생성
requirements.txt    # 필요한 Python 라이브러리
run.bat             # 더블클릭 실행
static/vendor/      # 오프라인 화면 리소스 (Tailwind, Chart.js, Font Awesome, Pretendard)
business_data.db    # 분석용 SQLite DB (첫 실행 시 샘플 테이블 자동 생성, Git 제외)
uploads/, reports/  # 업로드 원본, 생성된 보고서
```

## 📜 서드파티 라이선스
`static/vendor`의 리소스는 각각 MIT(Tailwind CSS, Chart.js), Font Awesome Free(아이콘 CC BY 4.0, 폰트 SIL OFL 1.1, 코드 MIT), SIL OFL 1.1(Pretendard) 라이선스를 따릅니다. 모두 상업적 이용이 가능합니다.