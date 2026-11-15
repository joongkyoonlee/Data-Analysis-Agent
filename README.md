# 🛡️ Air-Gapped Data-Analysis-Agent (폐쇄망 전용 비즈니스 데이터 인텔리전스)

외부 인터넷 연결 없이 **완전 오프라인 폐쇄망(망분리 환경)**에서 구동되는 대화형 데이터 분석 & 오피스 보고서 자동화 솔루션입니다.

---

## 🌟 주요 아키텍처 및 특징

1. **100% 온프레미스 / 폐쇄망 구동 (Air-Gapped)**:
   - 외부 클라우드 통신 차단. 데이터 외부 유출 리스크 0%.
2. **하이브리드 듀얼 엔진 (Dual Engine)**:
   - **1차 (초고속 룰 엔진)**: LLM/SLM 없이도 0.01초 내에 정밀한 집계/비교/추이/랭킹 SQL 생성
   - **2차 (로컬 SLM 어댑터)**: 로컬 PC에 설치된 Ollama (Llama-3.1-8B, Qwen-2.5-7B, Phi-3 등)와 자동 연동
3. **자연어 ➔ 정밀 SQL ➔ 6대 차트 자동 추천**:
   - 비교(Comparison), 시계열(Time-series), 구성(Composition), 지리(Geographic), 분포, 관계
4. **엔터프라이즈 오피스 3종 보고서 자동 생성**:
   - 서식 있는 **Excel (.xlsx)**, 계층형 **Word (.docx)**, 16:9 와이드스크린 **PowerPoint (.pptx)**
5. **라이선스 프리 (Clean-Room)**:
   - 비상업 제한(CC BY-NC) 없는 100% 자체 소스코드 ➔ **공공기관, 금융권, 기업 프로젝트 납품 및 상용화 가능**

---

## 🚀 빠른 시작 가이드

### 실행 방법
```powershell
python app.py
```
실행 후 브라우저에서 **`http://localhost:5001`** 에 접속합니다.

---

## ⚙️ 로컬 SLM 연동 (선택 사항)
PC에 Ollama가 설치되어 있는 경우 자동으로 연동됩니다:
```powershell
# Ollama 실행 (예: Llama 3.1 8B)
ollama run llama3.1:8b

# 환경변수 지정 (필요 시)
$env:SLM_MODEL="llama3.1:8b"
python app.py
```
*(Ollama가 없거나 꺼져 있어도 내장 룰 엔진으로 100% 정상 작동합니다.)*
