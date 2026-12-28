/*!
 * kosql.js v0.2 — 폐쇄망용 한국어 자연어 → SQL 엔진 (LLM 불필요)
 *  1단계 규칙 엔진: 데이터에서 어휘를 자동으로 만들고, 문법 규칙으로 의미프레임(IR)을 만든 뒤 SQL로 컴파일
 *  AI 모델을 쓰지 않는다. 모르는 말이 있으면 SQL을 만들지 않고 답변 불가로 끝낸다.
 *  모든 결과에 검증등급(확정/추정/오류/답변불가)과 데이터 경고를 붙인다.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.KoSQL = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  /* ───────── 1. 범용 어휘 (특정 업무와 무관한 일반 단어만) ───────── */
  const BASE_SYNONYMS = {
    '매출': ['sales', 'revenue'], '판매액': ['sales'], '이익': ['profit'], '수익': ['profit'],
    '수량': ['quantity', 'qty'], '단가': ['unit_price', 'price'], '가격': ['price'], '금액': ['amount', '금액', '액'],
    '만족도': ['satisfaction'], '지역': ['region', 'city', '지역', '읍면동', '시군구'], '동': ['읍면동', 'dong'],
    '카테고리': ['category'], '분류': ['category', '분류'], '유형': ['type', 'category', '유형'],
    '부서': ['department', 'dept', '부서'], '상품': ['product'], '제품': ['product'], '고객': ['customer'],
    '등급': ['tier', 'grade', '등급'], '직급': ['grade', 'rank', 'position', '직급'], '상태': ['status', '상태'],
    '채널': ['channel'], '담당자': ['assignee', 'owner', '담당자'], '우선순위': ['priority'],
    '제목': ['title'], '과정': ['course', '과정'], '교육과정': ['course'], '시간': ['hours', 'time', '시간'],
    '이수': ['completed', 'complete', '이수'], '완료': ['completed', '완료'],
    '동네': ['읍면동', 'dong', '지역'], '마을': ['읍면동', '지역'], '이름': ['명', 'name', '이름'], '명칭': ['명', 'name'],
    '썼': ['집행', '지출', '사용'], '쓴': ['집행', '지출', '사용'], '지출': ['지출', '집행'], '사용액': ['사용', '집행'],
    '빌린': ['대출'], '빌렸': ['대출'], '빌려': ['대출'], '권수': ['권수'], '책': ['도서', '자료'], '연체': ['연체'],
    '종류': ['유형', 'type', 'category', '종류'], '비용': ['비용', 'cost'], '보수비': ['보수비용'], '나이': ['연령', 'age'], '연령': ['연령', 'age'], '마진': ['profit', 'margin', '이익'],
  };
  /* 값 동의어(범용): 데이터에 그 말이 없을 때만, 이름이 맞는 컬럼의 값으로 연결하고 반드시 가정(🟡)으로 표시한다 */
  const VALUE_SYNONYMS = [
    [['안 급한', '급하지 않은', '비긴급'], /(priority|우선|긴급|중요)/i, ['낮음', '하', 'low', 'Low', 'LOW']],
    [['긴급', '급한', '시급한', '시급'], /(priority|우선|긴급|중요)/i, ['긴급', '높음', '상', 'high', 'High', 'HIGH', 'urgent', 'Urgent']],
  ];
  // 업무 데이터에서 흔한 '동작' 동사 어간: '○○된/하는/받은'에서 이 어간이면 조건이 아닌 서술로 보고 넘어간다. 그 밖의 어간(낭비된·조작된 …)은 모르는 말 → 답변불가
  const BENIGN_VERB = /^(접수|처리|등록|신청|집행|지급|발생|입력|기록|작성|판매|구매|주문|대출|반납|점검|완료|배정|편성|사용|지출|제출|이수|참석|선정|결정|승인|반려|보류|연체|수강|교육|보수|운영|관리|진행|조회|포함|해당|관련|발급|이용|판정|요청|신고|납부|부과|감면|지원|수급|지연|초과|경과|소요|집계|선택|시작|종료|마감|발송|계약|지정|배치|담당|소속|거주|가입|등재|저장|분류|구분|표시|예정|계획|배분|교부|확정|접속|방문|참여|실시|시행|추진|완공|준공|착공|설치|개설|폐지|변경|수정|갱신|보완|검토|심사|평가|측정|조사|확인|대여|이전|전입|전출)$/;
  // 모르는 '○○ 건수'의 ○○를 표의 행(1건)으로 볼 수 있는 일반 명사만 허용(그 밖은 조건일 수 있어 답변불가)
  const ENTITY_NOUN = /^(신청|신청건|건|민원|대출|점검|사업|시설|직원|사람|인원|가구|세대|교육|수강|주문|거래|판매|접수|기록|데이터|자료|내역|요청|이용|이용자|수급자|대상|대상자|과정|도서|책|권|사례|케이스|문의|상담|처리|신고|발급|계약|행사|프로그램)$/;
  const START_STATUS = /^(접수|신청|등록|신고)$/;   // 모든 건이 거치는 첫 단계: 보통은 '동작'이지 '현재 상태'가 아님
  const AGG_WORDS = [['평균', 'AVG'], ['총액', 'SUM'], ['총계', 'SUM'], ['누계', 'SUM'], ['average', 'AVG'], ['합계', 'SUM'], ['총합', 'SUM'], ['총액', 'SUM'], ['최대값', 'MAX'], ['최대', 'MAX'], ['최댓값', 'MAX'], ['최소값', 'MIN'], ['최소', 'MIN'], ['최솟값', 'MIN']];
  const COUNT_CUES = /(건수|개수|횟수|인원|명수|몇\s*명|사람\s*수|수량\s*아닌|몇\s*건|몇\s*개|몇\s*명|카운트|count|얼마나\s*(들어|접수|발생|있)|들어왔|[가-힣]\s+수(\s|$|[?.])|^\s*수\b)/;
  const ASC_ADJ = /(적은|적게|낮은|낮게|작은|짧은|최저|최소|하위|bottom|꼴찌|적었|낮았)/i;
  const POLICY = [
    [/(예측|전망|예상해|forecast|predict|추정해)/i, '예측·전망은 과거 데이터 집계(SQL)로 답할 수 없습니다. 통계모델 분석이 필요합니다.'],
    [/(삭제|지워|지우|수정해|변경해|바꿔|업데이트|추가해|입력해|넣어|drop\b|delete\b|update\b|insert\b|alter\b)/i, '데이터 변경 요청은 허용되지 않습니다(읽기 전용).'],
    [/((?<![민무직요임회사위교인])원인|(?<![가-힣])이유(?=$|[\s는가를로?])|때문|왜\s|왜$|인과|영향을|영향\s*을|영향이)/, '원인·인과 판단은 집계 SQL로 답할 수 없습니다. 집계 결과는 참고자료일 뿐 인과를 증명하지 않습니다.'],
    [/(야\s*(할까|하나|해|돼|될까|합니까|하는지|할지|하는가)|해야\s*(해|하|할|돼|되|합|하나|할까)|잡아야|정해야|어떻게\s*해야|추천해|제안해|판단해|결정해|좋을까|나을까)/, '판단·정책 결정은 데이터 조회로 답할 수 없습니다. 근거가 될 집계(예: 연도별 합계 추이)를 물어보세요.'],
    [/(다른\s*표|여러\s*(개의\s*)?표|두\s*(개의\s*)?표|표(를|끼리|들을)?\s*(연결|합쳐|합치|조인|결합|붙여)|조인|\bjoin\b)/i, '여러 표를 연결(JOIN)하는 분석은 지원하지 않습니다. 표를 하나씩 골라 물어보세요.'],
    [/(내년|다음\s*(연도|해|달|분기)|향후|앞으로|미래)/, '아직 없는 미래 데이터는 조회할 수 없습니다.'],
    [/(주소|연락처|전화\s*번호|휴대\s*폰|주민\s*(등록)?\s*번호(?!\s*(별|마다|기준))|생년월일|계좌\s*번호|이메일)/, '개인정보(주소·연락처 등)는 조회 대상이 아닙니다. 건수·합계 같은 집계만 가능합니다.'],
    [/(신청자|납부자|민원인|대상자|본인|개인|당사자).{0,12}(정보|이름|성명|내역|누구)|(?<![A-Za-z0-9])[A-Za-z]{0,3}\d{6,}(?![0-9])(?!\s*(을|를|이|가|은|는|과|와)?\s*(원|이상|이하|초과|미만|보다|넘|까지|부터|만원))/, '특정 개인의 기록 조회는 제공하지 않습니다. 집계 질문으로 바꿔 주세요.'],
  ];
  const PII_COL = /(성명|이름|주소|주민|생년월일|전화|연락처|휴대|차량번호|계좌|이메일|e-?mail|name$|address|phone|ssn)/i;
  const LIST_VERB = /(보여|목록|명단|리스트|조회|알려|뽑아|출력)/;
  const BOOL_POS = ['Y', 'y', '1', '예', 'O', 'TRUE', 'true', '이수', '완료', '적합'];
  const STOP = new Set('최상위 최하위 최고액 최저액 내줘 내 줘 별 마다 기준 단위 전체 모든 각 각각 가장 제일 상위 하위 평균 합계 총합 건수 개수 비교 추이 분포 관계 대비 증감 증가율 증감률 증가 감소 올해 작년 지난해 금년 전년 이후 이전 부터 까지 상반기 하반기 분기 분기별 월별 연도별 일별 얼마 얼마나 어느 어떤 어디 어디야 몇 개 건 수 중 만 의 와 과 및 이 가 은 는 을 를 에 에서 으로 로 된 한 인 아닌 제외 제외한 빼고 해줘 알려줘 보여줘 뭐야 이야 야 인가 는지 높은 낮은 많은 적은 긴 짧은 큰 작은 많이 적게 잘 높게 낮게 접수된 들어왔어 팔았어 년 월 전월 넘긴 거 있어 구간 흐름 트렌드 순위 최대 최소 최고 최저 최다 전부 모두 현황 목록 얼마야 어때 정리 하고 해서 그리고 또는 나 이상 이하 미만 초과 인지 인가요 해 줘 주세요 알고 싶어 싶다 지 것 데이터 표 테이블 기간 동안 간 사이 내 중에 들 이번 다음 지난 달 기록 내역 실적 현황 총 전체의 처리 관련 대한 대해 개나 개씩 건씩 명씩 권씩 개가 건이나 명이나 순서대 순서대로 차례대로 아직 여전히 혹시 히스토그램 빈도 빈도수 도수 교차표 교차집계 크로스탭'.split(' '));

  /* ───────── 2. 유틸 ───────── */
  const q = (s) => '"' + String(s).replace(/"/g, '""') + '"';
  const lit = (v) => (typeof v === 'number' ? String(v) : "'" + String(v).replace(/'/g, "''") + "'");
  const pad = (n) => String(n).padStart(2, '0');
  const ymd = (y, m, d) => `${y}-${pad(m)}-${pad(d)}`;
  const nextMonth = (y, m) => (m === 12 ? [y + 1, 1] : [y, m + 1]);
  const prevMonth = (y, m) => (m === 1 ? [y - 1, 12] : [y, m - 1]);
  const stripJosa = (w) => w.replace(/(으로는|에서는|이라는|으로|에서|에게|까지|부터|보다|처럼|이나|이랑|하고|이고|이며|이야|에는|랑|은|는|이|가|을|를|의|에|로|와|과|도|만|별|야|요)$/, '');
  const isId = (name) => { const c = String(name).toLowerCase(); return ['id', 'no', 'seq'].includes(c) || /_id$|_no$|code|번호$|연번|순번|코드|우편|^사번$|^학번$|[가-힣]id$/.test(c); };
  const PREDICATE = /^(나오|나온|나왔|나와|들어가|들어간|들어온|들어왔|들어오|받|들은|듣|하는|했|한|해|된|되|됐|걸려|걸리|걸린|걸렸|다른|다르|달라|많았|많아|많은|많이|많|적었|적은|적|높았|높은|높|낮았|낮은|낮|크|큰|작|쓴|썼|쓰는|있|없|알|얼마|언제|어디|어떻게|어떤|어땠|어느|누가|누구|무엇|뭐|몇|며칠|좀|다\s|같이|함께|각|모두|전부|그리고|또|및|보이|나타|정도|대략|대충|혹시|그럼|그러면|요즘|최근|현재|지금|기준)/;
  // 사람(개인) 단위를 나타내는 항목 이름: 이름류·담당자류·개인 식별번호류(주민번호·고객ID·회원번호·사번·학번·환자번호 …)
  const PERSON_COL = /(성명|이름|성함|담당자|담당|작성자|집행자|신청자|사용자|이용자|처리자|직원|사원|사번|주민|고객|회원|가입자|수급자|환자|학번|학생|민원인|공무원|교직원|임직원|근로자|교육생|수강생)|[가-힣]{2,}(자|인)(명|번호|ID|id)?(?<!(이자|투자|(?<!대)출자|융자|적자|흑자|숫자|문자|원자|증자|감자|확인|원인|요인|승인|법인|공인|용인|기인|시인|부인|입인|사업자|공급자)(명|번호|ID|id)?)$|^(full_?)?name$|(^|_)(person|employee|emp|staff|owner|assignee|user|customer|member|client|patient|applicant|ssn|resident)(_?(id|no|num|name|code))?$/i;
  const eulK = (w) => { const k = w.charCodeAt(w.length - 1) - 0xac00; return k >= 0 && k < 11172 ? (k % 28 ? '을' : '를') : '을(를)'; };
  const roK = (w) => { const k = w.charCodeAt(w.length - 1) - 0xac00; return k >= 0 && k < 11172 ? (k % 28 && k % 28 !== 8 ? '으로' : '로') : '(으)로'; };
  const NOT_PERSON_COL = /(부서|기관|팀$|소속|지역|주소|연락처|전화|시설|사업|상품|제품|품목|도서|과목|업체|거래처|학교|수$|건수|인원|product|item|dept|department|region|address|phone)/i;   // '담당부서'·'시설이름'처럼 사람 항목이 아닌 것
  const CATEGORY_LIKE = /(등급|유형|구분|분류|종류|그룹|계층|연령|나이|성별|직급|직위|tier|grade|type|level|class|segment|group|category|age|gender|sex)/i;   // 사람 하나하나가 아니라 무리를 나타내는 항목
  const isPersonCol = (c) => c.role !== 'measure' && c.role !== 'date' && (c.residentId || (PERSON_COL.test(c.name) && !CATEGORY_LIKE.test(c.name) && !NOT_PERSON_COL.test(c.name)));
  const SENSITIVE_ID = /(주민|resident|ssn|외국인\s*등록)/i;   // 결과 표에 그대로 보이면 안 되는 개인 식별번호 → 앞부분만 보이게 가린다
  const PERSON_WORD = /^(사람|개인|인원|직원|사원|담당자|담당|직원들|사람들|사용자|이용자|작성자|집행자|신청자|처리자|구성원|인|명|누구|고객|고객들|회원|회원들|환자|학생|가입자|수급자|민원인|대상자|공무원|공무원들|교직원|임직원|근로자|공직자|교육생|수강생|교육생들|수강생들)$|^[가-힣]{1,5}(자|인)(들)?$(?<!(사업자|공급자|이자|투자|확인|원인|요인|승인|법인))/;
  const FORMAL_NOUN = /^(공무원|직원|직원들|인원|대상|대상자|사업들|시설들|보통|주로|대략|평소|봐줘|봐|정리|정리해|알려|횟수|종류별|비율|비중|퍼센트|우리|저희|우리시|당|본|해당|사람|사람들|분|분들|명|게|거|것|건|데|곳|쪽|곳들|것들|건들|경우|수치|숫자|결과|자료|현황|통계|내용|목록|리스트|명단|항목|부분|순|순서|순위|위|등|들|중|전체|합)$/;
  const SUFFIX = /(일자|일시|번호|기관|구분|유형|여부|결과|등급|명|액|일|수|비용|금액)$/;

  /* ───────── 3. 컬럼 역할 추론 ───────── */
  function inferRoles(profile) {
    for (const c of profile.columns) {
      const n = c.name.toLowerCase();
      const dateLike = c.sample != null && /^\d{4}-\d{2}(-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?)?$/.test(String(c.sample).trim());
      const yearCol = /(연도|년도|회계연도|year)$/.test(n) || (c.type === 'number' && Number.isInteger(c.min) && c.min >= 1990 && c.max <= 2100 && c.distinct <= 50);
      if (yearCol) { c.role = 'dimension'; c.isYear = true; }
      else if (c.type !== 'number' && (dateLike || /(date|_at$|일자|일시|날짜)/.test(n)) && !isId(c.name)) c.role = 'date';
      else if (c.type === 'number' && !isId(c.name)) c.role = 'measure';
      else if (c.type === 'number' || (isId(c.name) && c.distinct > 50)) c.role = 'id';
      else c.role = 'dimension';
      c.defaultAgg = c.role === 'measure' && c.max != null && c.max <= 10 ? 'AVG' : 'SUM';
      c.isBool = c.role === 'dimension' && Array.isArray(c.values) && c.values.length <= 2 && c.values.length > 0 && c.values.every((v) => /^(Y|N|y|n|0|1|예|아니오|O|X|TRUE|FALSE|true|false)$/.test(String(v)));
      c.residentId = typeof c.sample === 'string' && /^\d{6}-?[1-8](\d{6}|\*{6})$/.test(c.sample.trim());   // 값 모양이 주민등록번호
      c.pii = PII_COL.test(c.name) || c.residentId;
      const stem = c.name.replace(SUFFIX, '');
      c.stems = [...new Set([c.name, stem, stem.length >= 4 ? stem.slice(-2) : ''].filter((s) => s.length >= 2 && /[가-힣]/.test(s)))];
    }
    return profile;
  }

  /* ───────── 4. 엔진 ───────── */
  class KoSQL {
    constructor(options = {}) {
      this.tables = {};
      this.lexicon = options.lexicon || {};
      this.refDate = options.refDate ? new Date(options.refDate) : new Date();
      this.maxRows = options.maxRows || 500;
    }
    addTable(profile) { this.tables[profile.table] = inferRoles(profile); return this; }
    /** 사용자가 되묻기에 답한 결과를 사전에 학습: {word, table, kind:'col'|'value'|'entity', col, value} */
    learn(e) {
      const L = this.lexicon;
      if (e.kind === 'entity') ((L.tableNouns ||= {})[e.table] ||= []).push(e.word);
      else if (e.kind === 'col') ((L.columnAliases ||= {})[e.table] ||= {})[e.word] = e.col;
      else if (e.kind === 'value') ((L.valueSynonyms ||= {})[e.table] ||= {})[e.word] = [e.col, e.value];
      return this;
    }

    /* 4-1. 표현 태깅: 후보를 모두 찾고 긴 것 우선으로 겹치지 않게 확정 */
    _tag(text, T, extra) {
      const lex = this.lexicon, cands = [], lower = text.toLowerCase();
      const add = (surface, kind, payload, prio = 0, src = 'rule') => {
        if (!surface) return; const s = String(surface).toLowerCase(); let i, from = 0;
        while ((i = lower.indexOf(s, from)) >= 0) { cands.push({ start: i, end: i + s.length, kind, payload, prio, src }); from = i + 1; }
      };
      const col = (n) => T.columns.find((x) => x.name === n);
      for (const m of lex.metrics || []) if (!m.table || m.table === T.table) for (const w of m.words) add(w, 'metric', m, 40, 'lexicon');
      for (const [w, c] of Object.entries(lex.dateAliases?.[T.table] || {})) add(w, 'dateAlias', c, 35, 'lexicon');
      for (const [w, c] of Object.entries({ ...(lex.columnAliases?.[T.table] || {}), ...(extra.cols || {}) })) if (col(c)) add(w, 'col', col(c), 33, extra.cols?.[w] ? 'linked' : 'lexicon');
      for (const [w, [c, v]] of Object.entries({ ...(lex.valueSynonyms?.[T.table] || {}), ...(extra.values || {}) })) if (col(c)) add(w, 'value', { col: col(c), value: v }, 32, extra.values?.[w] ? 'linked' : 'lexicon');
      for (const w of [...(lex.tableNouns?.[T.table] || []), ...(extra.entities || [])]) add(w, 'entity', T.table, 5, 'lexicon');
      for (const c of T.columns) add(c.name, 'col', c, 30);
      for (const c of T.columns) for (const s of c.stems) if (s !== c.name) add(s, 'col', c, c.role === 'id' ? 1 : 14);
      // 항목 이름의 앞·뒤 일부(3글자 이상, 이름의 절반 이상)로 부른 경우: '집행금액' → '실제집행금액'. 같은 조각을 가진 항목이 둘 이상이면 연결하지 않는다
      {
        const parts = new Map();
        for (const c of T.columns) { const n = c.name; if (n.length < 4 || !/[가-힣]/.test(n)) continue;
          for (let k = 3; k < n.length; k++) if (k * 2 >= n.length) for (const p of [n.slice(0, k), n.slice(n.length - k)]) if (/^[가-힣]+$/.test(p)) { if (!parts.has(p)) parts.set(p, new Set()); parts.get(p).add(c); } }
        for (const [p, set] of parts) if (set.size === 1 && !T.columns.some((c) => c.name === p)) { const c = [...set][0]; if (c.role !== 'id') add(p, 'col', c, 15); }
      }
      for (const [w, keys] of Object.entries(BASE_SYNONYMS)) {
        const hits = T.columns.filter((c) => c.role !== 'id' && keys.some((k) => c.name.toLowerCase().includes(k.toLowerCase())));
        if (hits.length) { hits.sort((a, b) => (a.role === 'measure' ? 0 : 1) - (b.role === 'measure' ? 0 : 1) || a.name.length - b.name.length); add(w, 'col', hits[0], 13); }
      }
      for (const c of T.columns) if (c.role === 'dimension' && c.values && !c.isYear) for (const v of c.values) if (String(v).length >= 2) add(String(v), 'value', { col: c, value: v }, 20);
      for (const [words, colRx, targets] of VALUE_SYNONYMS) {
        const c = T.columns.find((c) => c.role === 'dimension' && c.values && colRx.test(c.name) && targets.some((v) => c.values.includes(v)));
        if (!c) continue; const v = targets.find((v) => c.values.includes(v));
        for (const w of words) if (!c.values.includes(w)) add(w, 'value', { col: c, value: v, assume: `'${w}'을(를) ${c.name}='${v}'로 해석(범용 사전)` }, 21);
      }
      // 표 이름 자체 (예: 복지급여 → "급여", "복지급여")
      const tn = T.table.replace(/^data_\d+_?/, '');
      for (const w of [tn, ...tn.split(/[_\s]/)]) if (w && w.length >= 2 && /[가-힣]/.test(w)) { add(w, 'entity', T.table, 4); if (w.length >= 4) { add(w.slice(-2), 'entity', T.table, 3); add(w.slice(0, 2), 'entity', T.table, 3); } }
      cands.sort((a, b) => (b.end - b.start) - (a.end - a.start) || b.prio - a.prio || a.start - b.start);
      return this._claim(cands, text.length);
    }
    _claim(cands, n) {
      const taken = new Array(n).fill(false), out = [];
      for (const c of cands) {
        let free = true; for (let i = c.start; i < c.end; i++) if (taken[i]) { free = false; break; }
        if (!free) continue; for (let i = c.start; i < c.end; i++) taken[i] = true; out.push(c);
      }
      return out.sort((a, b) => a.start - b.start);
    }

    /* 4-2. 기간 표현 */
    _periods(text) {
      const Y = this.refDate.getFullYear(), M = this.refDate.getMonth() + 1, res = []; let m;
      const push = (start, end, label, at, len, fullYear) => res.push({ start, end, label, at, len, fullYear });
      const rel = { 올해: Y, 금년: Y, 작년: Y - 1, 지난해: Y - 1, 전년: Y - 1, 재작년: Y - 2 };
      { const rr = /(올해|금년|작년|지난\s*해|전년|재작년)\s*(상반기|하반기|([1-4])\s*분기)/g; let mm;
        while ((mm = rr.exec(text))) {
          const y = rel[mm[1].replace(/\s/g, '')];
          if (mm[2] === '상반기') push(ymd(y, 1, 1), ymd(y, 7, 1), `${y}년 상반기`, mm.index, mm[0].length);
          else if (mm[2] === '하반기') push(ymd(y, 7, 1), ymd(y + 1, 1, 1), `${y}년 하반기`, mm.index, mm[0].length);
          else { const k = +mm[3], s0 = (k - 1) * 3 + 1, [ey, em] = k === 4 ? [y + 1, 1] : [y, s0 + 3]; push(ymd(y, s0, 1), ymd(ey, em, 1), `${y}년 ${k}분기`, mm.index, mm[0].length); }
        }
        text = text.replace(rr, (m0) => ' '.repeat(m0.length)); }
      const rx = /(\d{4})\s*년\s*(\d{1,2})\s*월\s*(이후|부터|이전|까지)?|(\d{4})\s*년\s*(상반기|하반기|([1-4])\s*분기)?|(올해|금년|작년|지난\s*해|전년|이번\s*달|지난\s*달|전월)|(?<![\d년])(\d{1,2})\s*월(?!별)/g;
      while ((m = rx.exec(text))) {
        const at = m.index, len = m[0].length;
        if (m[1]) {
          const y = +m[1], mo = +m[2], [ny, nm] = nextMonth(y, mo);
          if (m[3] === '이후' || m[3] === '부터') push(ymd(y, mo, 1), null, `${y}년 ${mo}월 이후`, at, len);
          else if (m[3] === '이전' || m[3] === '까지') push(null, ymd(ny, nm, 1), `${y}년 ${mo}월까지`, at, len);
          else push(ymd(y, mo, 1), ymd(ny, nm, 1), `${y}년 ${mo}월`, at, len);
        } else if (m[4]) {
          const y = +m[4];
          if (m[5] === '상반기') push(ymd(y, 1, 1), ymd(y, 7, 1), `${y}년 상반기`, at, len);
          else if (m[5] === '하반기') push(ymd(y, 7, 1), ymd(y + 1, 1, 1), `${y}년 하반기`, at, len);
          else if (m[6]) { const k = +m[6], s = (k - 1) * 3 + 1, [ey, em] = k === 4 ? [y + 1, 1] : [y, s + 3]; push(ymd(y, s, 1), ymd(ey, em, 1), `${y}년 ${k}분기`, at, len); }
          else push(ymd(y, 1, 1), ymd(y + 1, 1, 1), `${y}년`, at, len, y);
        } else if (m[7]) {
          const w = m[7].replace(/\s/g, '');
          if (w === '올해' || w === '금년') push(ymd(Y, 1, 1), ymd(Y + 1, 1, 1), `올해(${Y}년)`, at, len, Y);
          else if (w === '작년' || w === '지난해' || w === '전년') push(ymd(Y - 1, 1, 1), ymd(Y, 1, 1), `작년(${Y - 1}년)`, at, len, Y - 1);
          else if (w === '이번달') { const [ny, nm] = nextMonth(Y, M); push(ymd(Y, M, 1), ymd(ny, nm, 1), '이번 달', at, len); }
          else push(null, null, 'PREV', at, len);
        } else if (m[8]) {
          const mo = +m[8]; if (mo < 1 || mo > 12) continue; const [ny, nm] = nextMonth(Y, mo);
          push(ymd(Y, mo, 1), ymd(ny, nm, 1), `${Y}년 ${mo}월`, at, len); res[res.length - 1].yearAssumed = Y;
        }
      }
      res.sort((a, b) => a.at - b.at);
      for (let i = 0; i + 1 < res.length; i++) {
        const a = res[i], b = res[i + 1], between = text.slice(a.at + a.len, b.at), tail = text.slice(b.at + b.len, b.at + b.len + 4);
        if (/^\s*(부터|~|-|에서)\s*$/.test(between) || (/ 이후$/.test(a.label) && /까지$/.test(b.label) && /^\s*$/.test(between) && a.start && b.end) || (/부터/.test(a.label + text.slice(a.at, a.at + a.len)) && /^\s*까지/.test(tail))) {
          let start = a.start; if (!start && /(\d{4})\s*년\s*(\d{1,2})\s*월/.test(text.slice(a.at, a.at + a.len))) { const mm = text.slice(a.at, a.at + a.len).match(/(\d{4})\s*년\s*(\d{1,2})/); start = ymd(+mm[1], +mm[2], 1); }
          let end = b.end;
          // "2026년 1월부터 3월까지"에서 연도가 없는 쪽은 앞 연도를 따른다
          const ya = (start || '').slice(0, 4), mb = text.slice(b.at, b.at + b.len).match(/^(\d{1,2})\s*월/);
          if (mb && ya) { const [ny, nm] = nextMonth(+ya, +mb[1]); end = ymd(ny, nm, 1); }
          res.splice(i, 2, { start, end, label: `${a.label.replace(/ 이후$/, '')} ~ ${b.label.replace(/까지$/, '')}`, yearAssumed: a.yearAssumed, at: a.at, len: b.at + b.len - a.at + (/^\s*까지/.test(tail) ? tail.match(/^\s*까지/)[0].length : 0) });
        }
      }
      // "2025년 1월 대비 2월": 연도 없는 달은 앞에 말한 연도를 따른다(기준일 연도로 가정하지 않음)
      for (let i = 1; i < res.length; i++) {
        const p = res[i]; if (!p.yearAssumed || !p.start || !p.end || p.label.includes('~')) continue;
        const prevY = res.slice(0, i).reverse().find((x) => !x.yearAssumed && x.start && /^\d{4}년/.test(x.label));
        if (!prevY) continue;
        const y = +prevY.start.slice(0, 4), mo = +p.start.slice(5, 7), [ny, nm] = nextMonth(y, mo);
        Object.assign(p, { start: ymd(y, mo, 1), end: ymd(ny, nm, 1), label: `${y}년 ${mo}월` }); delete p.yearAssumed;
      }
      for (const p of res) if (p.label === 'PREV') {
        const o = res.find((x) => x !== p && x.start && x.end); let [y, mo] = o ? o.start.split('-').map(Number) : [Y, M];
        [y, mo] = prevMonth(y, mo); const [ny, nm] = nextMonth(y, mo);
        Object.assign(p, { start: ymd(y, mo, 1), end: ymd(ny, nm, 1), label: `${y}년 ${mo}월(전월)` });
      }
      return res;
    }

    /* 4-3. 문법 태그: 숫자조건, 비중, 비율(율/률), 소요일수, 기한초과, 등급, 미이수 */
    _grammar(text, T, tags) {
      const g = [], add = (start, end, kind, payload) => g.push({ start, end, kind, payload, src: 'rule' });
      let m;
      const num = /(\d+(?:\.\d+)?)\s*(억|천만|백만|만|천)?\s*(원|개|건|점|명|시간|일|권|회|세|kg|톤|㎡|m)?\s*(이상|이하|초과|미만|넘는|넘은|(?:을|를)\s*넘는|(?:을|를)\s*넘은|(?:을|를)\s*초과하는|보다\s*큰|보다\s*작은|보다\s*많은|보다\s*적은)인?/g;
      while ((m = num.exec(text))) {
        const unit = { 억: 1e8, 천만: 1e7, 백만: 1e6, 만: 1e4, 천: 1e3 }[m[2]] || 1;
        const op = /이상/.test(m[4]) ? '>=' : /이하/.test(m[4]) ? '<=' : /(초과|넘|큰|많)/.test(m[4]) ? '>' : '<';
        if (!/등급|급/.test(text.slice(m.index + m[1].length, m.index + m[1].length + 3))) add(m.index, m.index + m[0].length, 'num', { value: +m[1] * unit, op });
      }
      const share = /(비중|점유율|구성비|차지하는\s*비율)/g;
      while ((m = share.exec(text))) add(m.index, m.index + m[0].length, 'share');
      const mt = /(달|월)(은|이|에|을|는)?(?=\s*[?？]?\s*$|\s+(어디|언제|뭐))/g;
      while ((m = mt.exec(text))) add(m.index, m.index + m[0].length, 'monthTarget');
      // 등급: "E등급", "D등급 이하", "7급"
      const glist = /(?<![A-Za-z])((?:[A-Za-z]\s*[,·/와과및]\s*)+[A-Za-z])\s*(등급|급)/g;
      while ((m = glist.exec(text))) {
        const vs = m[1].split(/[\s,·/와과및]+/).filter(Boolean).map((x) => x.toUpperCase());
        const c = T.columns.find((c) => c.role === 'dimension' && c.values && vs.every((v) => c.values.includes(v)));
        if (c) add(m.index, m.index + m[0].length, 'value', { col: c, values: vs });
      }
      const grev = /(등급|급)\s*([A-Za-z])(?![A-Za-z])/g;
      while ((m = grev.exec(text))) {
        const v = m[2].toUpperCase(), c = T.columns.find((c) => c.role === 'dimension' && c.values && c.values.includes(v) && /(등급|급|grade)/i.test(c.name));
        if (c && !g.some((x) => x.start <= m.index + m[0].length - 1 && x.end > m.index + m[1].length)) add(m.index + m[0].length - 1, m.index + m[0].length, 'value', { col: c, values: [v] });
      }
      const gr = /(?<![A-Za-z,·/]\s?)([A-Za-z]|\d{1,2})\s*(등급|급)\s*(이하|이상|미만|초과)?/g;
      while ((m = gr.exec(text))) {
        if (g.some((x) => x.start <= m.index && x.end > m.index)) continue;
        const v = m[1].toUpperCase(), c = T.columns.find((c) => c.role === 'dimension' && c.values && (c.values.includes(v) || c.values.includes(m[1] + m[2])));
        if (!c) continue;
        const val = c.values.includes(v) ? v : m[1] + m[2];
        let values = [val], assume = null;
        if (m[3]) {
          const sorted = [...c.values].sort();
          const i = sorted.indexOf(val), worse = /^[A-Z]$/.test(val); // 알파벳 등급은 A가 가장 좋다고 가정
          const lowerSide = m[3] === '이하' || m[3] === '미만';
          const incl = m[3] === '이하' || m[3] === '이상';
          values = sorted.filter((x, j) => (worse ? (lowerSide ? j > i : j < i) : (lowerSide ? j < i : j > i)) || (incl && j === i));
          assume = worse ? `'${c.name}'은 A가 가장 높은 등급이라고 가정` : `'${c.name}' 값의 정렬 순서를 등급 순서로 가정`;
        }
        add(m.index, m.index + m[0].length, 'value', { col: c, values, assume });
      }
      const ordv = /(\d+)\s*(대|세|년차|등급|단계)\s*(이상|이하|미만|초과)/g;
      while ((m = ordv.exec(text))) {
        const n = +m[1], unit = m[2];
        const c = T.columns.find((c) => c.role === 'dimension' && c.values && c.values.filter((v) => new RegExp('^\\d+\\s*' + unit).test(String(v))).length >= 2);
        if (!c) continue;
        const lead = (v) => +(String(v).match(/^(\d+)/) || [])[1];
        const vals = c.values.filter((v) => /^\d+/.test(String(v))).filter((v) => { const k = lead(v); return m[3] === '이상' ? k >= n : m[3] === '이하' ? k <= n : m[3] === '초과' ? k > n : k < n; });
        add(m.index, m.index + m[0].length, 'value', { col: c, values: vals });
      }
      // 비율: ○○율/○○률 (증가율·증감률·비율 제외)
      const rr = /([가-힣A-Za-z]{1,8}?)(율|률)(?=$|[^가-힣]|(?:이|가|은|는|을|를|의|도|만|로|과|와)(?![가-힣]{2}))/g;
      while ((m = rr.exec(text))) {
        const X = m[1], start = m.index, end = start + m[0].length;
        if (/^(증가|증감|감소|변화|비)$/.test(X) || /(증가|증감|감소|변화)$/.test(X)) continue;
        if (tags.some((t) => t.kind === 'metric' && t.start <= start && t.end >= end)) continue;
        const r = this._ratio(X, T);
        add(start, end, r ? 'ratio' : 'unknownRatio', r || { word: m[0] });
      }
      // 소요일수 / 기한초과
      const dates = T.columns.filter((c) => c.role === 'date');
      const pickStart = () => dates.find((c) => /(신청|접수|시작|등록|received|start|open|created)/i.test(c.name)) || dates[0];
      const pickEnd = () => dates.find((c) => /(결정|완료|종료|처리일|completed|closed|end|resolved)/i.test(c.name) && c !== pickStart()) || dates.find((c) => c !== pickStart() && !/(기한|마감|due)/i.test(c.name));
      const dd = /(처리\s*일수|처리\s*기간|소요\s*일수|소요\s*기간|소요일|걸린\s*(일수|기간|시간|날)|경과\s*일수|처리\s*소요|며칠\s*(이나\s*)?걸|몇\s*일\s*(이나\s*)?걸|기간이\s*얼마)/g;
      while ((m = dd.exec(text))) {
        const ment = dates.map((c) => ({ c, i: text.indexOf(c.name.replace(SUFFIX, '')) })).filter((x) => x.i >= 0 && x.c.name.replace(SUFFIX, '').length >= 2).sort((a, b) => a.i - b.i);
        const s = ment.length >= 2 ? ment[0].c : pickStart(), e = ment.length >= 2 ? ment[ment.length - 1].c : pickEnd();
        if (s && e) add(m.index, m.index + m[0].length, 'metric', { label: `평균 소요일수(${e.name}−${s.name})`, sql: `AVG(julianday(${q(e.name)}) - julianday(${q(s.name)}))`, auto: true });
      }
      const od = /((처리)?\s*기한\s*(을|를)?\s*(넘긴|넘은|초과한?|지난)|기한\s*초과|지연\s*(처리|된))/g;
      while ((m = od.exec(text))) {
        const due = dates.find((c) => /(기한|마감|due|deadline)/i.test(c.name)), e = pickEnd();
        if (due && e) add(m.index, m.index + m[0].length, 'metric', { type: 'predicate', label: `기한 초과(${e.name} > ${due.name})`, sql: `${q(e.name)} > ${q(due.name)}`, auto: true });
      }
      // 미이수/미완료 등 부정 접두어 + 예/아니오 컬럼
      const neg = /(미|비|불)(이수|완료|참석|제출|납부)/g;
      while ((m = neg.exec(text))) {
        const b = this._boolCol(m[2], T);
        if (b) add(m.index, m.index + m[0].length, 'value', { col: b.col, values: [b.neg] });
      }
      const neg2 = /(이수|완료|참석|제출|납부)\s*(안\s*(한|된|하|됨)|하지\s*않|되지\s*않|못\s*(한|하))/g;
      while ((m = neg2.exec(text))) {
        const b = this._boolCol(m[1], T);
        if (b) add(m.index, m.index + m[0].length, 'value', { col: b.col, values: [b.neg] });
      }
      const recv = /(받는|받은|받고\s*있는|받았던|수급\s*(중인|하는|한))/g;
      while ((m = recv.exec(text))) {
        const c = T.columns.find((c) => c.role === 'dimension' && c.values && c.values.some((v) => /^(지급|수급|지급완료|지급중)$/.test(String(v))));
        if (!c || tags.some((t) => t.kind === 'value' && t.payload.col === c) || g.some((t) => t.kind === 'value' && t.payload.col === c)) continue;
        const v = c.values.find((v) => /^(지급|수급|지급완료|지급중)$/.test(String(v)));
        add(m.index, m.index + m[0].length, 'value', { col: c, value: v, assume: `'${m[0]}'을 실제로 받은 건(${c.name}='${v}')으로 해석` });
      }
      const nin = /(\d+)\s*인\s*가구/g;
      while ((m = nin.exec(text))) { const c = T.columns.find((c) => c.role === 'measure' && /가구원|가구원수|household/i.test(c.name)); if (c) add(m.index, m.index + m[0].length, 'cmpfilter', { col: c.name, cmp: '=', value: +m[1] }); }
      // 잔액: "집행 안 된 금액", "미집행액", "남은 예산"
      const rem = /([가-힣]{2,4})\s*(안\s*된|되지\s*않은|못\s*한)\s*(금액|돈|예산|액수)|미([가-힣]{2,4})\s*(액|금액|잔액)|남은\s*(예산|금액|돈)|잔액/g;
      while ((m = rem.exec(text))) {
        const X = m[1] || m[4] || '';
        const M = T.columns.find((c) => c.role === 'measure' && X && c.name.startsWith(X)) || T.columns.find((c) => c.role === 'measure' && /(집행|지출|사용)/.test(c.name));
        const D = T.columns.find((c) => c.role === 'measure' && c !== M && /(예산|계획|목표|배정|편성)/.test(c.name));
        if (M && D) add(m.index, m.index + m[0].length, 'ratio', { label: `잔액(${D.name}−${M.name})`, sql: `SUM(${q(D.name)} - ${q(M.name)})`, note: `잔액 = ${D.name} − ${M.name}` });
      }
      // 비율 조건: "집행률 50% 안 되는" → HAVING
      const pct = /(\d+(?:\.\d+)?)\s*(%|퍼센트|프로)\s*(이상|이하|미만|초과|넘는|넘은|안\s*되는|안\s*된|못\s*미치는|미달)/g;
      while ((m = pct.exec(text))) {
        const op = /이상/.test(m[3]) ? '>=' : /이하/.test(m[3]) ? '<=' : /(초과|넘)/.test(m[3]) ? '>' : '<';
        add(m.index, m.index + m[0].length, 'having', { op, value: +m[1] / 100 });
      }
      // "완료 안 된" → 값 부정, "반납 안 된" → 날짜 비어 있음
      const notDone = /([가-힣]{2,6})\s*(이|가)?\s*(안\s*(된|됐|한|돼|되어)|되지\s*않은|하지\s*않은|못\s*한|미완료)/g;
      while ((m = notDone.exec(text))) {
        if (g.some((x) => x.start < m.index + m[0].length && m.index < x.end)) continue;
        const w = m[1].replace(/(아직|처리)$/, '');
        const vc = T.columns.find((c) => c.role === 'dimension' && c.values && c.values.includes(w));
        if (vc) { add(m.index, m.index + m[0].length, 'value', { col: vc, values: [w], negate: true }); continue; }
        const dc = T.columns.find((c) => c.role === 'date' && c.name.startsWith(w) && c.name.replace(SUFFIX, '') === w);
        if (dc) add(m.index, m.index + m[0].length, 'isnull', { col: dc });
      }
      // 빈 값: "결정일 없는"
      for (const t of tags) if (t.kind === 'col') {
        const mm = text.slice(t.end, t.end + 12).match(/^\s*(이|가)?\s*(없는|비어\s*있는|빈(?![가-힣])|미입력|누락된|없음|안\s*들어간)/);
        if (mm) add(t.start, t.end + mm[0].length, 'isnull', { col: t.payload });
      }
      // "A 대비 B 비율": 두 금액의 비율
      const vs = /([가-힣A-Za-z]+)\s*대비/g;
      while ((m = vs.exec(text))) {
        const A = tags.find((t) => t.kind === 'col' && t.payload.role === 'measure' && t.start >= m.index && t.end <= m.index + m[1].length);
        const B = A && tags.find((t) => t.kind === 'col' && t.payload.role === 'measure' && t.payload !== A.payload && t.start > m.index);
        if (A && B && /(비율|율|%|퍼센트|얼마나)/.test(text.slice(m.index))) {
          add(A.start, A.end, 'ratio', { label: `${B.payload.name}/${A.payload.name} 비율`, sql: `SUM(${q(B.payload.name)}) * 1.0 / NULLIF(SUM(${q(A.payload.name)}), 0)` });
          add(B.start, B.end, 'consumed', null);
          const r2 = text.indexOf('비율', m.index); if (r2 >= 0) add(r2, r2 + 2, 'consumed', null);
        }
      }
      return g;
    }
    _boolCol(word, T) {
      for (const [w, keys] of Object.entries(BASE_SYNONYMS)) {
        if (w !== word) continue;
        const c = T.columns.find((c) => c.isBool && keys.some((k) => c.name.toLowerCase().includes(k.toLowerCase())));
        if (c) { const pos = c.values.find((v) => BOOL_POS.includes(String(v))) ?? c.values[0]; return { col: c, pos, neg: c.values.find((v) => v !== pos) }; }
      }
      const c = T.columns.find((c) => c.isBool && c.name.includes(word));
      if (c) { const pos = c.values.find((v) => BOOL_POS.includes(String(v))) ?? c.values[0]; return { col: c, pos, neg: c.values.find((v) => v !== pos) }; }
      return null;
    }
    _ratio(X, T) {
      // (a) 범주 값의 비율: 부적합률 → AVG(처리결과='부적합')
      for (const c of T.columns) if (c.role === 'dimension' && c.values && !c.isYear) {
        const v = c.values.find((v) => String(v) === X) || c.values.find((v) => String(v).length >= 2 && (X.endsWith(String(v)) || String(v).startsWith(X)));
        if (v != null) return { label: `${X}율`, sql: `AVG(${q(c.name)} = ${lit(v)})`, note: `${X}율 = ${c.name}이 '${v}'인 비율` };
      }
      // (b) 예/아니오 컬럼: 이수율 → AVG(completed='Y')
      const b = this._boolCol(X, T);
      if (b) return { label: `${X}율`, sql: `AVG(${q(b.col.name)} = ${lit(b.pos)})`, note: `${X}율 = ${b.col.name}이 '${b.pos}'인 비율`, assume: `'${b.pos}'를 ${X}(긍정)로 가정` };
      // (c) 두 금액의 비율: 집행률 → SUM(집행액)/SUM(예산액)
      const syn = BASE_SYNONYMS[X] || [];
      const M = T.columns.find((c) => c.role === 'measure' && c.name.startsWith(X)) || T.columns.find((c) => c.role === 'measure' && syn.some((k) => c.name.toLowerCase().includes(k.toLowerCase())));
      if (M && /(profit|이익|수익|마진|margin)/i.test(M.name)) {   // 이익률·수익률·마진율 = 이익 ÷ 매출
        const S = T.columns.find((c) => c.role === 'measure' && c !== M && /(sales|revenue|매출|판매)/i.test(c.name));
        return S ? { label: `${X}률`, sql: `SUM(${q(M.name)}) * 1.0 / NULLIF(SUM(${q(S.name)}), 0)`, note: `${X}률 = ${M.name} ÷ ${S.name}`, assume: `${X}률을 ${M.name} ÷ ${S.name}(매출 대비 이익)로 계산` } : null;
      }
      const D = T.columns.find((c) => c.role === 'measure' && c !== M && /(예산|계획|목표|배정|편성|대상|전체|총)/.test(c.name));
      if (M && !D && M.min != null && M.min >= 0) return { label: `${X}율`, sql: `AVG(${q(M.name)} > 0)`, note: `${X}율 = ${M.name}이 0보다 큰 비율`, assume: `${X}율을 '${M.name} > 0'인 비율로 가정` };
      if (M && D) return { label: `${X}률`, sql: `SUM(${q(M.name)}) * 1.0 / NULLIF(SUM(${q(D.name)}), 0)`, note: `${X}률 = ${M.name} ÷ ${D.name}` };
      return null;
    }

    /* 4-3b. 표 전체 요청: 기초 통계 · 항목(컬럼) 목록
       질문이 '기초 통계/요약/항목 목록' 같은 표 전체 요청 말과 채움말(보여줘·전체·데이터 …)로만 이루어졌을 때만 처리한다.
       다른 말(조건·기간·모르는 말)이 하나라도 섞이면 null → 일반 해석으로 넘어가 기존 규칙(답변불가 포함)을 따른다. */
    _overview(text, T, tags) {
      const MARK = [
        ['S', /(기초|기술|요약|기본)\s*통계\s*(량|치)?|통계\s*(요약|량|치)|describe/gi],
        ['W', /통계|요약|개요|프로파일링?/g],   // 약한 말: 다른 내용 없이 쓸 때만 기초 통계로 본다("부서 통계"는 기존 해석)
        ['C', /(컬럼|칼럼|변수|필드|항목|columns?|variables?|fields?)(\s*(들|이름|명|목록|리스트|구성|정보|종류))*|스키마|구조/gi],
        ['A', /분석/g],
        ['G', /최댓값|최솟값|최대값|최소값|평균값|평균|합계|총합|최대|최소|결측치?|빈\s*값/g],
      ];
      const spans = []; let s = text;
      for (const [k, rx] of MARK) s = s.replace(rx, (m, ...a) => { const i = a[a.length - 2]; spans.push({ k, m, start: i, end: i + m.length }); return ' '.repeat(m.length); });
      if (!spans.length) return null;
      // 요청 말이 이 표의 실제 컬럼·값·사전 단어와 겹치면(예: 과정명 '데이터 분석') 표 전체 요청이 아니다
      if (tags.some((t) => t.kind !== 'entity' && spans.some((p) => t.start < p.end && p.start < t.end))) return null;
      // 담당자 승인 사전으로 해석된 말이 섞이면 여기서 처리하지 않는다(일반 해석이 🟡추정으로 표시하거나 답변불가)
      if (tags.some((t) => t.src === 'lexicon' || t.src === 'linked')) return null;
      const kinds = new Set(spans.map((p) => p.k));
      const FILL = /^(보여|알려|뽑아|정리|출력|확인|나열|조회|전체|모든|각|각각|이|그|저|이번|데이터|자료|표|테이블|파일|시트|대한|대해|관한|뭐|뭐야|뭐가|뭐가있어|무엇|무엇이|무엇인지|어떤|어떻게|무슨|있어|있나|있나요|있는지|있니|있는|있는지요|되어|돼|구성되어|알고|싶어|싶다|싶습니다|간단히|간단하게|한번|다|전부|모두|주요|기본적인|기초적인|숫자|숫자형|수치|수치형|값|들|에|의|하|해|좀|줘|주세요|부탁해|부탁합니다|요|입니다|인지)$/;
      const ENDING = /(해\s*줘|해\s*주세요|해\s*줄래|해\s*봐|해요|해줘요|하기|해|줘|줄래|주세요|줘요|부탁해|좀|요)$/;
      const colAt = (a, b) => tags.find((t) => t.kind === 'col' && t.start === a && t.end === b);
      const cols = [];
      let m; const rx = /\S+/g;
      while ((m = rx.exec(s))) {
        let w = m[0].replace(/^[?.!,~·]+|[?.!,~·]+$/g, '');
        if (/(별|마다)$/.test(w.trim()) || /^(별|마다)/.test(w.trim())) return null;   // 'OO별 통계'는 묶음 집계 → 기존 해석
        const a = m.index + m[0].indexOf(w);
        const c = colAt(a, a + w.length) || colAt(a, a + stripJosa(w).length);
        if (c) { cols.push(c.payload); continue; }
        let fill = FILL.test(w);
        for (let i = 0; i < 4 && w && !fill; i++) { w = stripJosa(w.replace(ENDING, '').trim()); fill = FILL.test(w); }
        if (!w || fill || T.table.includes(w) || T.table.replace(/^data_\d+_?/, '').split(/[_\s]/).includes(w)) continue;
        return null;
      }
      if (kinds.has('W')) { if (cols.length && !kinds.has('S')) return null; kinds.delete('W'); kinds.add('S'); }
      const ir = { table: T.table, measures: [], groupBy: [], filters: [], order: null, limit: null, compare: null, notes: [], assumptions: [], linked: [], warnings: [] };
      const indexLike = (c) => /^unnamed:?\s*\d+$/i.test(c.name) && c.type === 'number' && c.nulls === 0 && (c.min === 0 || c.min === 1) && c.distinct === c.max - c.min + 1;
      const unnamed = T.columns.filter((c) => /^unnamed:?\s*\d+$/i.test(c.name));
      if (unnamed.length && unnamed.length * 2 >= T.columns.length)
        ir.warnings.push(`항목 이름 ${T.columns.length}개 중 ${unnamed.length}개가 'Unnamed: 숫자'입니다. 엑셀 첫 줄이 머리글이 아니어서(제목·빈 줄) 머리글을 읽지 못한 것으로 보입니다. 파일을 다시 올리면 머리글 줄을 자동으로 찾습니다.`);
      const MAXC = 300;
      const STAT_OF = { '평균': 'avg', '평균값': 'avg', '합계': 'sum', '총합': 'sum', '최대': 'max', '최댓값': 'max', '최대값': 'max', '최소': 'min', '최솟값': 'min', '최소값': 'min' };
      const want = [...new Set(spans.filter((p) => p.k === 'G').map((p) => (/결측|빈/.test(p.m) ? 'nulls' : STAT_OF[p.m.replace(/\s/g, '')])))];

      // (가) 항목 목록: 컬럼·변수·항목 + 채움말만
      if (kinds.has('C') && !kinds.has('S') && !kinds.has('G') && !kinds.has('A') && !cols.length) {
        ir.intent = 'schema'; ir.cols = T.columns.slice(0, MAXC);
        const piiCols = T.columns.filter((c) => c.pii);
        if (piiCols.length) ir.notes.push(`개인정보로 보고 값 목록을 보여주지 않는 항목: ${piiCols.map((c) => c.name).join(', ')}`);
        if (T.columns.length > MAXC) ir.notes.push(`항목이 ${T.columns.length}개라 앞의 ${MAXC}개만 보여줌`);
        ir.grade = 'confirmed';
        return { ok: true, ir };
      }
      // (나) 기초 통계: 통계·요약 말, 또는 '각 변수의 평균'처럼 항목 전체 + 집계 말, 또는 '분석'만 있는 요청
      const nullsOnly = want.length === 1 && want[0] === 'nulls';
      if (!(kinds.has('S') || (kinds.has('C') && kinds.has('G')) || (kinds.has('A') && kinds.size === 1) || nullsOnly)) return null;
      if (kinds.has('A') && kinds.size === 1) ir.assumptions.push("'분석'만으로는 무엇을 계산할지 정해지지 않아 기초 통계(숫자 항목별 건수·빈 값·평균·최소·최대)를 보여줌 — 원하는 계산이 있으면 '지역별 매출 합계'처럼 물어보세요");
      if (cols.length && !kinds.has('S') && !kinds.has('G')) return null;
      // 빈 값(결측)만 물으면 숫자·문자 가리지 않고 모든 항목을 센다: "결측치 보여줘", "각 항목의 빈 값"
      if (!kinds.has('S') && want.length === 1 && want[0] === 'nulls') {
        ir.intent = 'profile'; ir.profileKind = 'nulls'; ir.stats = ['count', 'nulls'];
        ir.cols = (cols.length ? [...new Set(cols)] : T.columns).slice(0, MAXC);
        if (!cols.length && T.columns.length > MAXC) ir.notes.push(`항목이 ${T.columns.length}개라 앞의 ${MAXC}개만 보여줌`);
        ir.grade = ir.assumptions.length ? 'estimated' : 'confirmed';
        return { ok: true, ir };
      }
      ir.intent = 'profile';
      ir.stats = kinds.has('S') || !want.length ? ['count', 'nulls', 'avg', 'min', 'max'] : want;
      const picked = [...new Set(cols)];
      const isNum = (c) => c.role === 'measure';
      if (picked.length) {
        if (picked.some((c) => c.pii)) return { ok: false, kind: 'policy', table: T.table, reason: `개인정보 항목(${picked.filter((c) => c.pii).map((c) => c.name).join(', ')})의 통계는 제공하지 않습니다.` };
        if (picked.every(isNum)) { ir.cols = picked; ir.profileKind = 'number'; }
        else if (picked.every((c) => !isNum(c)) && kinds.has('S') && !kinds.has('G')) { ir.cols = picked; ir.profileKind = 'category'; }
        else return null;
        ir.grade = ir.assumptions.length ? 'estimated' : 'confirmed';
        return { ok: true, ir };
      }
      const nums = T.columns.filter((c) => isNum(c) && !c.pii && !indexLike(c));
      const skipped = T.columns.filter((c) => !nums.includes(c));
      if (nums.length) {
        ir.cols = nums.slice(0, MAXC); ir.profileKind = 'number';
        const idx = T.columns.filter(indexLike), pii = skipped.filter((c) => c.pii && !idx.includes(c)), ids = skipped.filter((c) => c.role === 'id' && !c.pii), yrs = skipped.filter((c) => c.isYear), others = skipped.filter((c) => !idx.includes(c) && !ids.includes(c) && !yrs.includes(c) && !pii.includes(c));
        if (idx.length) ir.notes.push(`엑셀 행번호로 보이는 열(${idx.map((c) => c.name).join(', ')})은 통계에서 뺌`);
        if (ids.length) ir.notes.push(`번호·코드 항목(${ids.map((c) => c.name).join(', ')})은 평균이 의미 없어 뺌`);
        if (pii.length) ir.notes.push(`개인정보 항목(${pii.map((c) => c.name).join(', ')})은 뺌`);
        if (yrs.length) ir.notes.push(`연도 항목(${yrs.map((c) => c.name).join(', ')})은 뺌`);
        if (others.length) ir.notes.push(`숫자가 아닌 항목 ${others.length}개(${others.slice(0, 8).map((c) => c.name).join(', ')}${others.length > 8 ? ' …' : ''})는 'OO별 건수'처럼 물어보세요`);
        if (nums.length > MAXC) ir.notes.push(`숫자 항목이 ${nums.length}개라 앞의 ${MAXC}개만 보여줌`);
      } else {
        if (want.length && !kinds.has('S')) return { ok: false, kind: 'unknown', table: T.table, unknown: [], reason: '이 표에는 숫자 항목이 없어 평균·합계·최대·최소를 계산할 수 없습니다. 기초 통계(항목별 고유값·최빈값)는 "기초 통계"라고 물어보세요.' };
        const cats = T.columns.filter((c) => !c.pii && c.role !== 'id');
        if (!cats.length) return { ok: false, kind: 'unknown', table: T.table, unknown: [], reason: '통계를 낼 수 있는 항목이 없습니다(번호·개인정보 항목만 있음).' };
        ir.cols = cats.slice(0, MAXC); ir.profileKind = 'category';
        ir.notes.push('숫자 항목이 없어 항목별 건수·빈 값·고유값 수·최빈값을 보여줌');
        const ex = T.columns.filter((c) => !cats.includes(c));
        if (ex.length) ir.notes.push(`번호·개인정보 항목(${ex.map((c) => c.name).join(', ')})은 뺌`);
      }
      ir.grade = ir.assumptions.length ? 'estimated' : 'confirmed';
      return { ok: true, ir };
    }

    /* 4-3c. 통계 분석(상관·이상치·표준편차/중앙값·그룹 차이 검정·카이제곱·회귀)
       엔진은 '어떤 분석 함수에 어떤 항목을 넣을지'만 정한다. 계산은 서버의 미리 만든 함수(scipy)가 한다(생성 코드 없음).
       질문의 모든 말이 분석 말·항목·값·채움말일 때만 처리하고, 하나라도 모르는 말·기간·숫자 조건이 섞이면 null → 일반 해석(대개 답변불가). */
    _analysis(text, T, tags) {
      const MARK = [
        ['REG', /(다중\s*|선형\s*)?회귀(\s*(분석|모형|모델|식|계수))*/g],
        ['INF', /(미치는|주는|끼치는)\s*영향(력)?(을|이)?/g],   // '회귀' 말이 없어도 'A가 B에 미치는 영향' + 숫자 항목이면 회귀분석으로(🟡 가정 표시)
        ['CHI', /카이\s*제곱(\s*검정)?|chi-?square|독립성(\s*검정)?|교차\s*분석/gi],
        ['TT', /(독립\s*표본\s*)?t\s*-?\s*검정|티\s*검정|t-?test|일원\s*분산\s*분석|분산\s*분석|anova/gi],
        ['CORR', /상관(\s*(계수|관계|분석|행렬|성|도))*/g],
        ['OUT', /이상\s*(치|값)|특이\s*값|극단\s*값|outliers?/gi],
        ['DESC', /표준\s*편차|중앙\s*값|중위\s*수|사분위\s*(수|범위)?|분산(?!\s*분석)|변동\s*계수|왜도|첨도/g],
        ['TEST', /검정(해\s*줘|해\s*주세요|해\s*봐|해)?|통계적(으로)?\s*유의(미)?(한지|한가|하게|한|함|성)?|유의(미)?(한지|한가|하게|한|함|성|확률)|p\s*-?\s*값|p-?value/gi],
      ];
      const spans = []; let s = text;
      for (const [k, rx] of MARK) s = s.replace(rx, (m, ...a) => { const i = a[a.length - 2]; spans.push({ k, m, start: i, end: i + m.length }); return ' '.repeat(m.length); });
      if (!spans.length) return null;
      const kinds = new Set(spans.map((p) => p.k));
      if (kinds.has('INF')) { kinds.delete('INF'); if (!kinds.has('REG')) { if (kinds.size) return null; kinds.add('REG'); kinds.add('INF?'); } }
      if (!kinds.size) return null;
      if (kinds.size === 1 && kinds.has('TEST') && !/(차이|다른지|다른가|달라|관련|연관|관계|독립)/.test(text)) return null;
      // 분석 말이 실제 항목·값과 겹치면(예: 값 '이상치') 분석 요청이 아니다. 사전(🟡) 해석·기간·숫자 조건이 섞여도 처리하지 않는다
      if (tags.some((t) => t.kind !== 'entity' && spans.some((p) => t.start < p.end && p.start < t.end))) return null;
      if (tags.some((t) => t.src === 'lexicon' || t.src === 'linked' || !['col', 'value', 'entity'].includes(t.kind))) return null;
      if (this._periods(text).length) return null;
      const FILL = /^(분석|분석해|해|해줘|줘|해봐|봐|알려|보여|구해|계산|계산해|찾아|찾|확인|확인해|뽑아|정리|있는지|있나|있나요|있어|있을까|있는|있다|있을지|인지|여부|서로|관련|관련이|관련성|연관|연관성|관계|관계가|영향|영향력|미치는|주는|끼치는|미칠|대한|대해|따라|따라서|따른|간|간의|사이|사이에|사이의|차이|차이가|차이를|다른지|다른가|달라|평균|평균에|평균의|평균이|의|와|과|및|그리고|또는|각|각각|별|마다|그룹|집단|변수|변수들|항목|항목들|들|전체|모든|모두|데이터|자료|표|결과|값|숫자|수치|종속|종속변수|독립|독립변수|설명|설명하는|설명하|설명할|설명해|설명변수|결과변수|으로|로|을|를|이|가|은|는|에|에서|도|좀|요|주세요|부탁해|간단히|한번|어떤|무엇|뭐|얼마나|정도|강도|크기|있게|높은|낮은|큰|작은|여러|두|세|어때|어떤지|어떻게|보면|본|보기|통계|통계적|통계적으로|유의|유의미|유의한|유의한지|정말|실제|실제로|진짜|나는지|나는|난|나|되는지|되나|되는|될까|되|이상|이상의|건|건들|행|목록|명단|리스트)$/;
      const ENDING = /(해\s*줘|해\s*주세요|해\s*줄래|해\s*봐|해요|해줘요|하기|해|줘|줄래|주세요|줘요|부탁해|좀|요|나요|까요|ㄴ지|는지|인지|은지)$/;
      const colAt = (a, b) => tags.find((t) => (t.kind === 'col' || t.kind === 'value') && t.start === a && t.end === b);
      const picked = [], values = [];
      // '남녀'·'성별 간' 같은 범용 말: 값이 남/여(남자/여자, M/F)인 범주 항목으로 본다
      const sexCol = T.columns.find((c) => c.role === 'dimension' && c.values && c.values.length === 2 && [['남', '여'], ['남자', '여자'], ['남성', '여성'], ['M', 'F']].some((p) => p.every((v) => c.values.includes(v))));
      let m; const rx = /\S+/g;
      while ((m = rx.exec(s))) {
        let w = m[0].replace(/^[?.!,~·()]+|[?.!,~·()]+$/g, '');
        if (!w) continue;
        const parts = w.split(/[,·/]/).filter(Boolean);
        let off = m.index + m[0].indexOf(w);
        for (let part of parts) {
          const a = off + w.slice(off - (m.index + m[0].indexOf(w))).indexOf(part); off = a + part.length;
          let tg = null;
          for (let k = part.length; k >= 1 && !tg; k--) tg = colAt(a, a + k);
          if (tg) {
            const rest = part.slice(tg.end - tg.start);
            if (rest && !FILL.test(rest) && !FILL.test(stripJosa(rest)) && stripJosa(rest) !== '' && !/^(별|마다|별로|에\s*따라|와|과|이|가|을|를|은|는|의|에|로|으로|에서|에게|에\s*대한)$/.test(rest)) return null;
            if (tg.kind === 'col') picked.push({ c: tg.payload, start: tg.start, end: tg.end, by: /^(별|마다)/.test(rest) });
            else values.push(tg);
            continue;
          }
          if (sexCol && /^(남녀|남녀별|남녀간|남녀\s*간)$/.test(stripJosa(part))) { picked.push({ c: sexCol, start: a, end: a + part.length, by: true }); continue; }
          let x = part, fill = FILL.test(x);
          for (let i = 0; i < 4 && x && !fill; i++) { x = stripJosa(x.replace(ENDING, '').trim()); fill = !x || FILL.test(x); }
          if (fill || T.table.includes(x) || T.table.replace(/^data_\d+_?/, '').split(/[_\s]/).includes(x)) continue;
          return null;
        }
      }
      const ir = { table: T.table, measures: [], groupBy: [], filters: [], order: null, limit: null, compare: null, notes: [], assumptions: [], linked: [], warnings: [], intent: 'analysis' };
      const refuse = (reason) => ({ ok: false, kind: 'unknown', table: T.table, unknown: [], reason });
      const uniq = (arr) => arr.filter((x, i) => arr.findIndex((y) => y.c === x.c) === i);
      const cols = uniq(picked);
      const pii = cols.filter((x) => x.c.pii);
      if (pii.length) return { ok: false, kind: 'policy', table: T.table, reason: `개인정보 항목(${pii.map((x) => x.c.name).join(', ')})은 분석하지 않습니다.` };
      const bad = cols.filter((x) => x.c.role === 'id' || x.c.role === 'date');
      if (bad.length) return refuse(`${bad.map((x) => x.c.name).join(', ')}은(는) 번호·날짜 항목이라 통계 분석 변수로 쓰지 않습니다.`);
      // 값 조건: 같은 항목의 값끼리 묶어 IN 조건
      const byCol = new Map();
      for (const v of values) {
        const vs = v.payload.values || [v.payload.value];
        if (!byCol.has(v.payload.col.name)) byCol.set(v.payload.col.name, { col: v.payload.col.name, op: 'IN', values: [], c: v.payload.col });
        for (const x of vs) if (!byCol.get(v.payload.col.name).values.includes(x)) byCol.get(v.payload.col.name).values.push(x);
        if (v.payload.assume) ir.assumptions.push(v.payload.assume);
      }
      // 숫자로 된 연도 항목(건축년도 등)은 회귀·상관·이상치·기술통계에서는 숫자로, 'OO별'·그룹 검정에서는 범주로 쓴다
      const asNum = kinds.has('REG') || kinds.has('CORR') || kinds.has('OUT') || (kinds.has('DESC') && !kinds.has('TT') && !kinds.has('CHI'));
      const M = cols.filter((x) => (x.c.role === 'measure' && !x.c.isBool) || (asNum && x.c.isYear && x.c.type === 'number' && !x.by)), D = cols.filter((x) => !M.includes(x));
      const nums = T.columns.filter((c) => c.role === 'measure' && !c.isBool && !c.pii);
      const groupsOK = (c) => c.distinct == null || (c.distinct >= 2 && c.distinct <= 30);
      const NAME = (x) => x.c.name;
      let spec = null;
      const dimFromValues = () => [...byCol.values()].find((f) => f.values.length >= 2);
      if (kinds.has('REG')) {
        if (D.length) return refuse(`범주 항목(${D.map(NAME).join(', ')})은 아직 회귀분석 변수로 쓸 수 없습니다. 숫자 항목만 넣어 주세요(범주별 차이는 '○○별 ○○ 차이 검정').`);
        if (M.length < 2) return refuse('회귀분석에는 결과(종속) 항목 1개와 설명 항목 1개 이상이 필요합니다. 예: "대기시간이 진료비에 미치는 영향 회귀분석"');
        const aft = (x) => text.slice(x.end, x.end + 12), bef = (x) => text.slice(Math.max(0, x.start - 10), x.start);
        let y = M.find((x) => /^\s*(에|에게)\s*(미치는|주는|끼치는|미칠)/.test(aft(x)))
          || M.find((x) => /^\s*(을|를)\s/.test(aft(x)) && /(로|으로)\s*(회귀|설명)/.test(text.slice(x.end)))
          || M.find((x) => /(종속\s*변수|결과\s*변수)\s*(는|은|:)?\s*$/.test(bef(x)));
        if (!y) {
          y = M.find((x) => /^\s*(에\s*대한|에\s*대해)/.test(aft(x)));
          if (y) ir.assumptions.push(`'${y.c.name}에 대한 회귀분석'을 ${y.c.name}을(를) 결과(종속)변수로 보고 해석`);
        }
        if (!y) return refuse(`어느 항목을 결과(종속변수)로 볼지 질문에 없습니다. 예: "${M[1].c.name}이(가) ${M[0].c.name}에 미치는 영향 회귀분석"`);
        spec = { fn: 'regression', y: y.c.name, x: M.filter((x) => x !== y).map(NAME) };
        if (kinds.has('INF?')) ir.assumptions.push(`'영향'을 선형 회귀분석(${spec.x.join(', ')} → ${spec.y})으로 해석 — 회귀계수는 관련성일 뿐 인과를 증명하지 않음`);
      } else if (kinds.has('CHI') || (kinds.has('TEST') && !M.length && D.length === 2)) {
        if (M.length) return refuse(`카이제곱(독립성) 검정은 범주 항목 2개로 합니다. 숫자 항목(${M.map(NAME).join(', ')})은 '○○별 ○○ 차이 검정'으로 물어보세요.`);
        if (D.length !== 2) return refuse('카이제곱(독립성) 검정에는 범주 항목 2개가 필요합니다. 예: "부서와 이직의향 카이제곱 검정"');
        const many = D.filter((x) => !groupsOK(x.c));
        if (many.length) return refuse(`${many.map(NAME).join(', ')}은(는) 값 종류가 너무 많거나 하나뿐이라 교차 검정에 맞지 않습니다(2~30종).`);
        spec = { fn: 'chi2', cols: D.map(NAME) };
      } else if (kinds.has('TT') || (kinds.has('TEST') && M.length === 1)) {
        if (M.length !== 1) return refuse(M.length ? '그룹 차이 검정은 숫자 항목 1개씩 합니다. 항목을 하나만 넣어 주세요.' : '그룹 차이 검정에는 비교할 숫자 항목이 필요합니다. 예: "부서별 연봉 차이 검정"');
        let by = D.length === 1 ? D[0].c : null;
        if (!by && !D.length) { const f = dimFromValues(); if (f) by = f.c; }
        if (D.length > 1) return refuse(`그룹 항목이 둘 이상(${D.map(NAME).join(', ')})입니다. 하나만 넣어 주세요.`);
        if (!by) return refuse('무엇으로 그룹을 나눌지 질문에 없습니다. 예: "성별에 따라 만족도 차이 검정"');
        if (!groupsOK(by)) return refuse(`${by.name}은(는) 값 종류가 ${by.distinct}개라 그룹 비교에 맞지 않습니다(2~30종).`);
        spec = { fn: 'groupdiff', y: M[0].c.name, by: by.name };
      } else if (kinds.has('CORR') || (kinds.has('TEST') && M.length >= 2)) {
        if (D.length) return refuse(`상관분석은 숫자 항목끼리 합니다. 범주 항목(${D.map(NAME).join(', ')})과의 관계는 '○○별 ○○ 차이 검정'이나 '카이제곱 검정'으로 물어보세요.`);
        if (M.length >= 2) spec = { fn: 'corr', cols: M.map(NAME) };
        else if (M.length === 1) { const others = nums.filter((c) => c !== M[0].c).slice(0, 29); if (!others.length) return refuse('함께 볼 다른 숫자 항목이 없습니다.'); spec = { fn: 'corr', cols: [M[0].c.name, ...others.map((c) => c.name)], target: M[0].c.name }; }
        else { if (nums.length < 2) return refuse('숫자 항목이 2개 이상이어야 상관분석을 할 수 있습니다.'); spec = { fn: 'corr', cols: nums.slice(0, 30).map((c) => c.name) }; if (nums.length > 30) ir.notes.push(`숫자 항목이 ${nums.length}개라 앞의 30개만 봄`); }
      } else if (kinds.has('OUT')) {
        if (D.length) return refuse(`이상치는 숫자 항목에서 찾습니다. ${D.map(NAME).join(', ')}은(는) 숫자 항목이 아닙니다.`);
        if (M.length === 1) spec = { fn: 'outliers', col: M[0].c.name };
        else if (M.length > 1) spec = { fn: 'outliers', cols: M.map(NAME) };
        else { if (!nums.length) return refuse('숫자 항목이 없어 이상치를 찾을 수 없습니다.'); spec = { fn: 'outliers', cols: nums.slice(0, 100).map((c) => c.name) }; }
      } else if (kinds.has('DESC')) {
        const by = D.filter((x) => x.by || /^\s*(에\s*따라|에\s*따른|마다)/.test(text.slice(x.end, x.end + 6)));
        if (D.length > 1 || D.length !== by.length) return refuse(D.length > 1 ? '묶을 범주 항목은 하나만 넣어 주세요.' : `${D.map(NAME).join(', ')}은(는) 숫자 항목이 아닙니다. 범주별로 보려면 '${D[0].c.name}별 ○○ 중앙값'처럼 물어보세요.`);
        if (by.length && !groupsOK(by[0].c)) return refuse(`${by[0].c.name}은(는) 값 종류가 너무 많아(${by[0].c.distinct}종) 묶음 통계에 맞지 않습니다(2~30종).`);
        const cs = M.length ? M.map(NAME) : nums.slice(0, 100).map((c) => c.name);
        if (!cs.length) return refuse('숫자 항목이 없어 표준편차·중앙값을 계산할 수 없습니다.');
        spec = { fn: 'describe', cols: cs };
        if (by.length) spec.by = by[0].c.name;
      } else return null;
      // 값 조건은 그대로 WHERE로. 그룹 항목의 값이면 그 그룹들만 비교
      for (const f of byCol.values()) ir.filters.push({ col: f.col, op: 'IN', values: f.values });
      if (spec.fn === 'groupdiff') { const f = byCol.get(spec.by); if (f && f.values.length < 2) return refuse(`${spec.by} 값을 하나(${f.values[0]})만 골라 비교할 그룹이 없습니다.`); }
      const need = [...new Set([spec.y, spec.by, spec.col, ...(spec.cols || []), ...(spec.x || [])].filter(Boolean))];
      ir.analysis = spec;
      ir.selectCols = spec.fn === 'outliers' && spec.col ? T.columns.filter((c) => !c.pii).map((c) => c.name) : need;
      ir.grade = ir.assumptions.length ? 'estimated' : 'confirmed';
      return { ok: true, ir };
    }

    _compileOverview(ir) {
      const t = q(ir.table);
      if (ir.intent === 'schema') {
        const kind = (c) => (/^unnamed:?\s*\d+$/i.test(c.name) ? '이름 없는 열' : c.isYear ? '연도' : c.isBool ? '예/아니오' : { measure: '숫자', date: '날짜', id: '번호·코드', dimension: '범주' }[c.role] || '범주');
        return ir.cols.map((c) => `SELECT ${this.tables[ir.table].columns.indexOf(c) + 1} AS "순번", ${lit(c.name)} AS "항목", ${lit(kind(c))} AS "유형", COUNT(${q(c.name)}) AS "건수", COUNT(*) - COUNT(${q(c.name)}) AS "빈 값", COUNT(DISTINCT ${q(c.name)}) AS "고유값 수" FROM ${t}`).join(' UNION ALL ') + ' ORDER BY 1;';
      }
      if (ir.profileKind === 'nulls') return ir.cols.map((c) => `SELECT ${lit(c.name)} AS "항목", COUNT(${q(c.name)}) AS "건수", COUNT(*) - COUNT(${q(c.name)}) AS "빈 값" FROM ${t}`).join(' UNION ALL ') + ';';
      if (ir.profileKind === 'category') {
        return ir.cols.map((c) => { const v = q(c.name); return `SELECT ${lit(c.name)} AS "항목", COUNT(${v}) AS "건수", COUNT(*) - COUNT(${v}) AS "빈 값", COUNT(DISTINCT ${v}) AS "고유값 수", (SELECT ${v} FROM ${t} WHERE ${v} IS NOT NULL GROUP BY ${v} ORDER BY COUNT(*) DESC, ${v} LIMIT 1) AS "최빈값", (SELECT COUNT(*) FROM ${t} WHERE ${v} IS NOT NULL GROUP BY ${v} ORDER BY COUNT(*) DESC LIMIT 1) AS "최빈값 건수" FROM ${t}`; }).join(' UNION ALL ') + ';';
      }
      const S = { count: (v) => `COUNT(${v}) AS "건수"`, nulls: (v) => `COUNT(*) - COUNT(${v}) AS "빈 값"`, avg: (v) => `AVG(${v}) AS "평균"`, min: (v) => `MIN(${v}) AS "최소"`, max: (v) => `MAX(${v}) AS "최대"`, sum: (v) => `SUM(${v}) AS "합계"` };
      return ir.cols.map((c) => `SELECT ${lit(c.name)} AS "항목", ${ir.stats.map((k) => S[k](q(c.name))).join(', ')} FROM ${t}`).join(' UNION ALL ') + ';';
    }

    /* 4-3b. 같은 뜻의 다른 말투를 엔진이 아는 꼴로 바꾼다(뜻이 하나로 정해지는 경우만) */
    _normalize(text) {
      let t = text.replace(/([가-힣A-Za-z0-9_]+)\s+단위(로|의)?(?=\s)/g, (m0, w) => (/^(금액|원|천원|백만원|억원|시간|일)$/.test(w) ? m0 : w + '별'))   // "대출자 단위 평균" → "대출자별 평균"
        .replace(/(^|\s)(달마다|매달|매월)(?=$|[\s,?.!])/g, '$1월별').replace(/(^|\s)분기마다(?=$|[\s,?.!])/g, '$1분기별');
      // "○○에 따른 평균 □□" → "○○별 평균 □□" (검정·차이·상관 같은 통계 분석 질문은 그대로)
      if (!/(검정|차이|상관|회귀|영향|유의|관계|관련)/.test(t)) t = t.replace(/([가-힣A-Za-z0-9_]+)에\s*따른(?=\s)/g, '$1별');
      // "전년 같은 달과 비교해 2026년 3월 …" → "2025년 3월 대비 2026년 3월 …"
      { const m = t.match(/(전년|작년|지난해|전년도)\s*(같은\s*달|동월|동기|같은\s*기간)(과|와|하고)?\s*(비교해서|비교해|비교하면|비교|대비)?\s*/), d = t.match(/(\d{4})\s*년\s*(\d{1,2})\s*월/);
        if (m && d) t = (t.slice(0, m.index) + t.slice(m.index + m[0].length)).replace(d[0], `${+d[1] - 1}년 ${+d[2]}월 대비 ${d[1]}년 ${+d[2]}월`); }
      // "2025년보다 2026년에 □□ 합계가 얼마나 늘었어" → "2025년 대비 2026년 □□ 합계 증감"
      t = t.replace(/(\d{4}\s*년(?:\s*\d{1,2}\s*월)?)\s*보다\s*(\d{4}\s*년(?:\s*\d{1,2}\s*월)?)\s*(?:에는|에|엔)?\s+(.+?)(?:이|가)?\s*(?:얼마나|몇\s*(?:건|명|개))\s*(?:늘었|줄었|증가했|감소했|변했|늘어났|줄어들었)[가-힣]*\??$/, '$1 대비 $2 $3 증감');
      // "2025년 3~6월" → "2025년 3월~6월", "2025년 3월부터 2025년 6월까지" → "2025년 3월부터 6월까지", "2025년 연간 합계" → "2025년 합계"
      t = t.replace(/(\d{1,2})\s*[~∼]\s*(\d{1,2})\s*월/g, '$1월~$2월')
        .replace(/(\d{4})\s*년\s*(\d{1,2})\s*월\s*(부터|에서)\s*\1\s*년\s*(?=\d{1,2}\s*월)/g, '$1년 $2월$3 ')
        .replace(/(\d{4})\s*년\s*(?:의\s*)?연간(?=\s)/g, '$1년');
      // "2026년 10월 □□ 합계가 9월보다 얼마나 늘었어" → "2026년 10월 □□ 합계 9월 대비 증감"
      t = t.replace(/(?:이|가)?\s+((?:\d{4}\s*년\s*)?\d{1,2}\s*월|\d{4}\s*년|전월|전년|작년|지난\s*달|지난해)\s*보다\s*(?:얼마나|몇\s*(?:건|명|개))\s*(?:늘었|줄었|증가했|감소했|변했|늘어났|줄어들었)[가-힣]*\??$/, ' $1 대비 증감');
      return t;
    }

    /* 4-4. 질문 → IR */
    parse(question, opts = {}) {
      const text = this._normalize(String(question).trim().replace(/\s+/g, ' '));
      const tname = opts.table || Object.keys(this.tables).find((t) => text.includes(t)) || Object.keys(this.tables).slice(-1)[0];
      const T = this.tables[tname];
      if (!T) return { ok: false, kind: 'error', reason: '분석할 표가 없습니다.' };
      // '○○이 ○○에 미치는 영향 회귀분석'은 회귀계수를 구하는 요청이므로 '영향' 정책에서 뺀다(결과에 '인과 아님' 주의를 붙임). 원인·왜·때문은 그대로 거절
      const regAsk = /(회귀|(미치는|주는|끼치는)\s*영향)/.test(text) && !/(원인|때문|왜\s|왜$|인과)/.test(text);
      for (const [rx, why] of POLICY) if (rx.test(text) && !(regAsk && why.startsWith('원인'))) return { ok: false, kind: 'policy', reason: why, table: tname };

      const extra = opts.extra || {};
      let tags = this._tag(text, T, extra);
      const lexTags = tags.filter((t) => t.src === 'lexicon');   // 사전 해석 여부는 문법 처리 전에 기록(뒤에서 태그가 바뀌어도 🟡추정 유지)
      const gram = this._grammar(text, T, tags);
      for (const g of gram) { tags = tags.filter((t) => !(t.start < g.end && g.start < t.end)); tags.push(g); }
      tags.sort((a, b) => a.start - b.start);

      // 표 전체 요청(기초 통계·항목 목록): 요청 말과 채움말로만 된 질문일 때만
      const ov = this._overview(text, T, tags);
      if (ov) return ov;
      const an = this._analysis(text, T, tags);
      if (an) return an;

      // 개인정보 컬럼 나열 요청 차단
      const piiTags = tags.filter((t) => t.kind === 'col' && t.payload.pii);
      if (piiTags.length && LIST_VERB.test(text) && !AGG_WORDS.some(([w]) => text.includes(w)) && !COUNT_CUES.test(text))
        return { ok: false, kind: 'policy', table: tname, reason: `개인정보 컬럼(${piiTags.map((t) => t.payload.name).join(', ')})의 개별 목록 조회는 제공하지 않습니다. 건수·합계 같은 집계만 가능합니다.` };

      const after = (t, n = 6) => text.slice(t.end, t.end + n);
      const ir = { table: tname, measures: [], groupBy: [], filters: [], order: null, limit: null, intent: 'aggregate', compare: null, notes: [], assumptions: [], linked: [] };
      const ur = tags.find((t) => t.kind === 'unknownRatio');
      if (ur) return { ok: false, kind: 'unknown', table: tname, unknown: [ur.payload.word], reason: `'${ur.payload.word}'를 어떻게 계산하는지 데이터에서 찾지 못했습니다.` };

      // (1) 값 필터 (같은 컬럼은 IN, "아닌/제외/빼고"는 부정)
      const byCol = new Map();
      for (const t of tags.filter((t) => t.kind === 'value')) {
        const vword = text.slice(t.start, t.end);
        if (/^\s*(의\s*)?(비율|비중|퍼센트|%)/.test(after(t, 6)) && !t.payload.values) {
          ir.measures.push({ expr: `AVG(${q(t.payload.col.name)} = ${lit(t.payload.value)})`, label: `${vword} 비율`, raw: true });
          ir.notes.push(`${vword} 비율 = ${t.payload.col.name}이 '${t.payload.value}'인 비율`); continue;
        }
        if (/(많이|적게|가장|제일|주로|자주|최근|새로|많|적)\s*$/.test(text.slice(Math.max(0, t.start - 4), t.start)) && /^(된|한|되는|하는|됐|했)/.test(after(t, 3))) {
          ir.notes.push(`'${vword}${after(t, 2).trim()}'는 동작을 뜻하는 말로 보고 조건에 넣지 않음`); continue;
        }
        if (!t.payload.values && START_STATUS.test(String(t.payload.value)) && !/(상태|단계|status)/i.test(text.slice(Math.max(0, t.start - 8), t.start)) && !/^\s*(인|중인|상태|단계|대기|건만\s*남|처리\s*전)/.test(after(t, 8)) && !/^\s*(이|가)?\s*(아닌|아니|제외|빼고|외의|말고)/.test(after(t, 8))) {
          ir.assumptions.push(`'${vword}'은(는) 모든 건이 거치는 단계(동작)로 보고 ${t.payload.col.name} 조건에 넣지 않음 — 현재 상태가 '${t.payload.value}'인 건만 보려면 "${t.payload.value} 상태인"이라고 물어보세요`); continue;
        }
        const negW = t.payload.negate || /^\s*(이|가|은|는|을|를)?\s*(아닌|아니|제외|빼고|외의|말고)/.test(after(t, 8));
        const vals = t.payload.values || [t.payload.value];
        const key = t.payload.col.name + (negW ? '!' : '');
        if (!byCol.has(key)) byCol.set(key, { col: t.payload.col.name, op: negW ? 'NOT IN' : 'IN', values: [] });
        for (const v of vals) if (!byCol.get(key).values.includes(v)) byCol.get(key).values.push(v);
        if (t.payload.assume) ir.assumptions.push(t.payload.assume);
        if ((/^(된|한|되어|하여|됨|되었|했)/.test(after(t, 3)) || /\d\s*(년|월|분기|반기)\s*$/.test(text.slice(0, t.start))) && t.src !== 'linked')
          ir.assumptions.push(`'${text.slice(t.start, t.end)}'를 ${t.payload.col.name}='${vals[0]}' 조건으로 해석(동작을 뜻하는 말일 수도 있음)`);
      }
      ir.filters.push(...byCol.values());
      for (const t of tags.filter((t) => t.kind === 'cmpfilter')) ir.filters.push({ col: t.payload.col, op: 'CMP', cmp: t.payload.cmp, value: t.payload.value });
      const havingTag = tags.find((t) => t.kind === 'having');
      for (const t of tags.filter((t) => t.kind === 'isnull')) ir.filters.push({ expr: `${q(t.payload.col.name)} IS NULL`, label: `${t.payload.col.name} 비어 있음` });
      // 사람 단위 항목 후보: 이름이 사람을 나타내고(PERSON_COL) 값이 둘 이상인 범주/식별 항목. '고객별'처럼 말이 구체적이면 그 말이 든 항목만
      const personCols = (w) => {
        const all = T.columns.filter((c) => c.role !== 'measure' && c.role !== 'date' && (c.residentId || (PERSON_COL.test(c.name) && !CATEGORY_LIKE.test(c.name) && !NOT_PERSON_COL.test(c.name))) && !ir.filters.some((f) => f.col === c.name) && !(c.distinct != null && c.distinct <= 1));
        const key = String(w || '').replace(/들$/, '');
        let res = all;
        if (/(상대자|상대방|업체|거래처|공급자|사업자)$/.test(key)) {   // 사람 대신 업체 단위: 업체코드·상호 등
          res = T.columns.filter((c) => c.role !== 'measure' && c.role !== 'date' && /(업체|거래처|상호|계약상대|공급자|사업자)(등록)?(코드|번호|ID|id|명)?$/.test(c.name) && !(c.distinct != null && c.distinct <= 1));
        }
        else if (key && !/^(사람|개인|인원|구성원|인|명|누구|누가|\d+\s*명)$/.test(key)) { const sp = all.filter((c) => c.name.includes(key)); if (sp.length) res = sp; else if (key === '민원인') { const al = all.filter((c) => /(신청인|청구인|민원)/.test(c.name)); res = al; if (al.length) res.alias = true; } else if (/^(고객|회원|환자|학생|가입자|수급자)$/.test(key)) res = []; }
        // 같은 사람을 가리키는 번호+이름 한 쌍(직원번호·이름, 고객ID·민원인명)이면 번호로 묶고 이름은 함께 보여준다(동명이인 구분)
        // 말에 맞는 항목이 이름 하나뿐인데(집행자→집행자명) 사람 번호 항목도 따로 있으면, 값 수가 비슷할 때(같은 사람을 가리킴) 번호로 묶는다(동명이인 구분)
        if (res.length === 1 && /(이름|성명|성함|명)$|name$/i.test(res[0].name) && !(res[0].role === 'id')) {
          const nm = res[0], ids = all.filter((c) => c !== nm && (c.role === 'id' || /(번호|ID|Id|id|코드|사번|_no|no)$/.test(c.name)));
          if (ids.length === 1 && nm.distinct != null && ids[0].distinct != null && nm.distinct <= ids[0].distinct && nm.distinct >= 0.7 * ids[0].distinct) { const r = [ids[0]]; r.nameCol = nm.name; return r; }
        }
        if (res.length === 2) {
          const idc = res.find((c) => c.role === 'id' || /(번호|ID|Id|id|코드|사번|_no|no)$/.test(c.name)), nmc = res.find((c) => c !== idc && /(이름|성명|성함|명|상호)$|name$/i.test(c.name));
          if (idc && nmc && (nmc.distinct == null || idc.distinct == null || nmc.distinct <= idc.distinct)) { const r = [idc]; r.nameCol = nmc.name; return r; }
        }
        return res;
      };
      // 사람 이름 항목(집행자명·성명)과 같은 사람을 가리키는 번호 항목(공무원번호·회원ID)이 따로 있으면 그 번호 항목 이름. 값 수가 비슷할 때만(담당자명 vs 고객ID처럼 다른 사람은 제외)
      const idPair = (name) => {
        const nm = T.columns.find((c) => c.name === name);
        if (!nm || nm.role === 'id' || !isPersonCol(nm) || !/(이름|성명|성함|명)$|name$/i.test(nm.name)) return null;
        const ids = T.columns.filter((c) => c !== nm && (c.residentId || isPersonCol(c)) && (c.role === 'id' || c.residentId || /(번호|ID|Id|id|코드|사번|_no|no)$/.test(c.name)));
        return ids.length === 1 && nm.distinct != null && ids[0].distinct != null && nm.distinct <= ids[0].distinct && nm.distinct >= 0.7 * ids[0].distinct ? ids[0].name : null;
      };
      const pushPerson = (pc) => { if (!ir.groupBy.includes(pc[0].name)) ir.groupBy.push(pc[0].name); if (pc.nameCol && !ir.groupBy.includes(pc.nameCol)) ir.groupBy.push(pc.nameCol); };
      // "3번 이상 집행한 집행자는 몇 명": 사람마다 건수를 센 뒤 조건에 맞는 사람 수(2단계)
      let countHaving = null;
      { let mh = text.match(/(\d+)\s*(번|회|건)\s*(이상|넘게|초과|이하|미만)/);
        if (!mh) { const m1 = text.match(/(한\s*(번|건|차례)|1\s*(번|회|건))\s*(만|뿐)/); if (m1) { mh = [m1[0], '1', '건', '만']; mh.index = m1.index; } }
        let pcue = text.match(/(사람|직원|사원|공무원|교직원|임직원|근로자|교육생|수강생|고객|회원|환자|학생|업체|거래처|[가-힣]{1,5}자|[가-힣]{1,4}인)\s*(는|은|이|가|의)?\s*(모두|총|전체)?\s*(수|몇\s*명|몇\s*곳|인원)(?=$|[\s?.!]|는|은|가|이)/);
        if (pcue && /인$/.test(pcue[1]) && !PERSON_WORD.test(pcue[1])) pcue = null;   // '원인 수'처럼 사람이 아닌 '…인'
        // "2건 이상 이용한 회원 비율": 조건에 맞는 사람의 비율(사람 수 기준)
        let ratioCue = null;
        if (mh && !pcue) { const pr = text.match(/(사람|직원|사원|공무원|교직원|임직원|근로자|교육생|수강생|고객|회원|환자|학생|업체|거래처|[가-힣]{1,5}자|[가-힣]{1,4}인)\s*(중|의|가운데)?\s*[^?]*?(비율|비중)(?=$|[\s?.!]|은|는|이|가)/);
          if (pr && PERSON_WORD.test(pr[1].replace(/들$/, '')) || (pr && /^(업체|거래처)$/.test(pr[1]))) { pcue = [pr[0], pr[1]]; pcue.index = pr.index; ratioCue = pr; } }
        if (mh && pcue) {
          const pc = personCols(pcue[1]);
          if (pc.length !== 1) return { ok: false, kind: 'unknown', table: tname, unknown: [pcue[1]], reason: pc.length ? `'${pcue[1]}'를 어느 항목으로 셀지 정할 수 없습니다(후보: ${pc.map((c) => c.name).join(', ')}).` : `'${pcue[1]}'를 셀 사람 항목(이름·번호·ID 등)을 이 표에서 찾지 못했습니다.` };
          countHaving = { col: pc[0].name, op: { 이상: '>=', 넘게: '>', 초과: '>', 이하: '<=', 미만: '<', 만: '=' }[mh[3]], n: +mh[1], word: pcue[1], w: mh[3] === '만' ? '뿐' : mh[3], ratio: !!ratioCue };
          for (let i = tags.length - 1; i >= 0; i--) if (tags[i].kind === 'num' && tags[i].start < mh.index + mh[0].length && tags[i].end > mh.index) tags.splice(i, 1);
          tags.push({ start: mh.index, end: mh.index + mh[0].length, kind: 'consumed', src: 'rule' }, { start: pcue.index, end: pcue.index + pcue[0].length, kind: 'consumed', src: 'rule' });
        } }
      // "집행금액 합계가 2900000 이상인 집행자 수" · "이용요금을 모두 합쳐 58000 넘는 회원은 몇 명": 사람마다 합계(평균)를 낸 뒤 조건에 맞는 사람 수(2단계)
      let sumHaving = null;
      if (!countHaving) {
        const pcue = text.match(/(사람|직원|사원|공무원|교직원|임직원|근로자|교육생|수강생|고객|회원|환자|학생|업체|거래처|[가-힣]{1,5}자|[가-힣]{1,4}인)\s*(는|은|이|가)?\s*(모두|총|전체)?\s*(수|몇\s*명|몇\s*곳|인원)(?=$|[\s?.!]|는|은|가|이)/);
        const isP = pcue && (PERSON_WORD.test(pcue[1]) || /^(업체|거래처)$/.test(pcue[1]));
        const nums = tags.filter((t) => t.kind === 'num');
        if (isP && nums.length === 1) {
          const g = nums[0], prev = tags.filter((t) => t.kind === 'col' && t.payload.role === 'measure' && t.end <= g.start).pop();
          const mid = prev ? text.slice(prev.end, g.start) : '';
          const am = mid.match(/^\s*(?:의\s*)?(합계|총액|총합|합|누계|평균)\s*(?:이|가|은|는)?\s*$|^\s*(?:을|를)?\s*(?:모두|다|전부)?\s*(합쳐|합친|합해|합하면|더해|더한|더하면)(?:서)?\s*(?:이|가)?\s*$/);
          if (prev && am && pcue.index > g.end) {
            const pc = personCols(pcue[1]);
            if (pc.length !== 1) return { ok: false, kind: 'unknown', table: tname, unknown: [pcue[1]], reason: pc.length ? `'${pcue[1]}'를 어느 항목으로 셀지 정할 수 없습니다(후보: ${pc.map((c) => c.name).join(', ')}).` : `'${pcue[1]}'를 셀 사람 항목(이름·번호·ID 등)을 이 표에서 찾지 못했습니다.` };
            sumHaving = { col: pc[0].name, m: prev.payload.name, agg: am[1] === '평균' ? 'AVG' : 'SUM', op: g.payload.op, value: g.payload.value, word: pcue[1] };
            tags.splice(tags.indexOf(g), 1);
            tags.push({ start: prev.end, end: g.end, kind: 'consumed', src: 'rule' }, { start: pcue.index, end: pcue.index + pcue[0].length, kind: 'consumed', src: 'rule' });
          }
        }
      }
      // (2) 숫자 조건 → 바로 앞 측정 컬럼
      const consumed = new Set();
      for (const g of tags.filter((t) => t.kind === 'num')) {
        const prev = tags.filter((t) => t.kind === 'col' && t.payload.role === 'measure' && t.end <= g.start).pop();
        if (!prev) return { ok: false, kind: 'unknown', table: tname, unknown: [text.slice(g.start, g.end)], reason: '숫자 조건이 어느 항목에 걸리는지 찾지 못했습니다.' };
        ir.filters.push({ col: prev.payload.name, op: 'CMP', cmp: g.payload.op, value: g.payload.value });
        consumed.add(prev);
      }
      // (3) 지표·비율
      for (const t of tags.filter((t) => t.kind === 'metric' || t.kind === 'ratio')) {
        const m = t.payload;
        if (m.type === 'predicate') ir.filters.push({ expr: m.sql, label: m.label });
        else ir.measures.push({ expr: m.sql, label: m.label, raw: true });
        if (m.note) ir.notes.push(m.note);
        if (m.auto) ir.notes.push(`${m.label}: 날짜 컬럼 이름으로 자동 해석`);
        if (m.assume) ir.assumptions.push(m.assume);
      }
      const filteredCols = new Set(ir.filters.map((f) => f.col));

      // (4) 기간: 연도 컬럼이 있으면 연 단위는 연도 컬럼으로, 아니면 날짜 컬럼 범위로
      const dateAlias = tags.find((t) => t.kind === 'dateAlias');
      const dateCols = T.columns.filter((c) => c.role === 'date');
      const dateCol = dateAlias?.payload || tags.find((t) => t.kind === 'col' && t.payload.role === 'date')?.payload.name || dateCols[0]?.name;
      const yearCol = T.columns.find((c) => c.isYear);
      const periods = this._periods(text);
      const periodSpans = periods.map((p) => [p.at, p.at + p.len]);
      if (/(대비|비교해|보다)/.test(text) && periods.length >= 2) {
        const s = [...periods].sort((a, b) => a.at - b.at);
        // "2026년 10월 … 전월 대비" · "10월 합계가 9월 대비": '대비/보다' 바로 앞의 기간이 기준(base)
        const bi = s.findIndex((p) => /^\s*(대비|보다|과\s*비교|와\s*비교)/.test(text.slice(p.at + p.len)));
        if (s.length === 2 && bi === 1) s.reverse();
        ir.compare = { base: s[0], target: s[1], kind: /(율|률|%|퍼센트)/.test(text) ? 'rate' : 'diff', col: dateCol };
        ir.intent = 'compare';
        if (!dateCol && yearCol && s[0].fullYear && s[1].fullYear) { ir.compare.yearCol = yearCol.name; ir.compare.col = yearCol.name; }
        else if (!dateCol) return { ok: false, kind: 'unknown', table: tname, unknown: ['기간'], reason: '기간을 비교할 날짜 컬럼이 없습니다.' };
      } else if (periods.length) {
        const p = periods[0];
        if (p.fullYear && yearCol) ir.filters.push({ col: yearCol.name, op: 'IN', values: [p.fullYear], label: `${yearCol.name}=${p.fullYear}` });
        else if (dateCol) ir.filters.push({ col: dateCol, op: 'RANGE', start: p.start, end: p.end, label: p.label });
        else return { ok: false, kind: 'unknown', table: tname, unknown: [p.label], reason: '기간 조건을 걸 날짜 컬럼이 없습니다.' };
        ir.period = p;
      }
      for (const p of periods) if (p.yearAssumed && !/\d{4}\s*년/.test(text.slice(Math.max(0, p.at - 12), p.at + p.len)) && !/\d{4}\s*년/.test(text)) { ir.assumptions.push(`연도를 말하지 않아 ${p.yearAssumed}년으로 해석`); break; }

      // (5) 묶음
      // 사람을 뜻하는 말이 사람 단위가 아닌 항목에 붙은 경우는 연결하지 않는다:
      //  '고객' → customer_tier(등급), '사업자' → 세부사업명('사업'만 맞음). 그대로 두면 엉뚱한 항목으로 묶은 답을 확정으로 낸다
      for (let i = tags.length - 1; i >= 0; i--) {
        const t = tags[i]; if (t.kind !== 'col') continue;
        const w = text.slice(t.start, t.end), nx = text.slice(t.end, t.end + 2);
        const catLike = CATEGORY_LIKE.test(t.payload.name) && !CATEGORY_LIKE.test(w);
        const asUnit = /^\s*자?\s*(별|마다)/.test(text.slice(t.end, t.end + 4)) || /(가장|제일|최다|1위|상위|하위)/.test(text.slice(0, t.start));   // 묶는 단위·순위 대상으로 쓰인 경우만
        if (asUnit && ((PERSON_WORD.test(w.replace(/들$/, '')) && catLike) || (/^자(?=$|[\s별마의이가은는을를와과에도만,?.!])/.test(nx) && !t.payload.name.includes(w + '자')))) tags.splice(i, 1);
        // '민원인'의 '민원'이 민원유형 항목으로 잡힌 경우: 사람 명사(…인) 안의 일부이므로 항목으로 쓰지 않는다
        else if (/^인(?=$|[\s별마의이가은는을를와과에도만,?.!\d])/.test(nx) && /^(민원인|신청인|청구인|대리인|보증인|수령인|납부인|위탁인|수취인|보호자인)$/.test(w + '인') && !t.payload.name.includes(w + '인')) tags.splice(i, 1);
      }
      const colTags = tags.filter((t) => t.kind === 'col');
      const grain = /월별/.test(text) ? 'm' : /(연도별|년도별|연별|해마다)/.test(text) ? 'y' : /분기별/.test(text) ? 'q' : /(일별|날짜별|일자별)/.test(text) ? 'd' : null;
      for (const t of colTags) if (/^\s*(별|마다|기준|단위)/.test(after(t))) {
        if (t.payload.role === 'date') continue;
        if (!ir.groupBy.includes(t.payload.name)) ir.groupBy.push(t.payload.name);
      }
      // "직급별 성별 인원": 'OO별' 바로 뒤에 붙은 범주 항목도 묶음으로 본다(이름이 '별'로 끝나는 항목 포함)
      for (const t of colTags) if (t.payload.role === 'dimension' && !isPersonCol(t.payload) && !ir.groupBy.includes(t.payload.name) && !filteredCols.has(t.payload.name) && text.slice(t.start, t.end) === t.payload.name && /^\s*(인원|건수|명수|수|개수)?\s*$/.test(after(t, 5).split(/[?.!]/)[0]) && /(별|마다)\s*$/.test(text.slice(0, t.start)) && colTags.some((u) => u.end <= t.start && ir.groupBy.includes(u.payload.name)))
        ir.groupBy.push(t.payload.name);
      const grainExpr = (g, d) => (g === 'y' ? `substr(${q(d)}, 1, 4)` : g === 'm' ? `substr(${q(d)}, 1, 7)` : g === 'd' ? `substr(${q(d)}, 1, 10)` : `substr(${q(d)}, 1, 4) || '-Q' || ((CAST(substr(${q(d)}, 6, 2) AS INTEGER) + 2) / 3)`);
      if (grain && !(grain === 'y' && yearCol && ir.groupBy.includes(yearCol.name))) {
        if (grain === 'y' && yearCol) ir.groupBy.unshift(yearCol.name);
        else if (dateCol) { ir.groupBy.unshift({ expr: grainExpr(grain, dateCol), alias: { y: '연도', m: '월', q: '분기', d: '일자' }[grain], grain }); ir.intent = 'trend'; }
        else return { ok: false, kind: 'unknown', table: tname, unknown: ['날짜'], reason: '기간별로 묶을 날짜 컬럼이 없습니다.' };
      } else if (/(추이|흐름|트렌드|시계열)/.test(text) && dateCol && !ir.groupBy.length) {
        ir.groupBy.unshift({ expr: grainExpr('m', dateCol), alias: '월', grain: 'm' }); ir.intent = 'trend';
      }

      // "1인당 평균 집행금액": 합계 ÷ 사람 수(서로 다른 사람 항목 값의 수)
      let perPerson = null; const consumedPerson = new Set();
      { const pm = text.match(/(1\s*인당|1\s*인(?=\s*평균)|일인당|인당|1\s*명당|한\s*(사람|명)\s*당|1\s*사람당|고객\s*1\s*(인|명)당|회원\s*1\s*(인|명)당|(업체|거래처|계약상대자|상대자)\s*(1\s*곳\s*)?당)/);
        if (pm) {
          const before = tags.find((t) => t.kind === 'col' && t.payload.role !== 'measure' && t.payload.role !== 'date' && t.end <= pm.index && t.end >= pm.index - 1);   // "담당자 1인당"
          // "담당자 한 명당": 항목 이름이 아닌 사람 말이 바로 앞에 있으면 그 말로 사람 항목을 찾는다
          const pwB = !before && text.slice(0, pm.index).match(/([가-힣]{1,5})\s*$/);
          const pwOk = pwB && PERSON_WORD.test(pwB[1]) && !/^(1|한|일)$/.test(pwB[1]);
          const pc = before ? (idPair(before.payload.name) ? [T.columns.find((c) => c.name === idPair(before.payload.name))] : [before.payload]) : personCols(pwOk ? pwB[1] : /고객/.test(pm[0]) ? '고객' : /회원/.test(pm[0]) ? '회원' : /(업체|거래처|상대자)/.test(pm[0]) ? '업체' : '');
          if (pwOk) tags.push({ start: pwB.index, end: pwB.index + pwB[1].length, kind: 'consumed', src: 'rule' });
          if (before) { tags.push({ start: before.start, end: before.end, kind: 'consumed', src: 'rule' }); consumedPerson.add(before.payload.name); }
          if (pc.length !== 1) return { ok: false, kind: 'unknown', table: tname, unknown: [pm[0]], reason: pc.length ? `'${pm[0]}'의 사람을 어느 항목으로 셀지 정할 수 없습니다(후보: ${pc.map((c) => c.name).join(', ')}). 예: "${pc[0].name} 1인당 …"` : `'${pm[0]}'을 계산할 사람 항목(이름·주민번호·고객ID·담당자 등)을 이 표에서 찾지 못했습니다.` };
          perPerson = { col: pc[0].name, word: pm[0] }; tags.push({ start: pm.index, end: pm.index + pm[0].length, kind: 'consumed', src: 'rule' });
        } }

      // (5a) 'OO별'·'OO마다'·'각 OO의' 안전장치: 묶을 항목을 찾지 못한 'OO별'이 남으면 확정으로 답하지 않는다(무시하고 전체 합계를 내는 오답 방지)
      {
        const GRAIN = /^(월|연도|년도|연|분기|일|날짜|일자|해|매월|매년|각|기간)$/;
        const NOT_GROUP = /^(개|특|구|차|식|판|분|작|이|성|유|각각|따로|별)$/;   // 개별·특별·구별·차별 … ('성별'은 항목이 있으면 위에서 처리)
        const found = []; let mb;
        const rxB = /([가-힣A-Za-z0-9_]+?)(별|마다)(?=$|[\s,?.!]|로|의|에|은|는|이|가|을|를|과|와)/g;
        while ((mb = rxB.exec(text))) found.push({ X: mb[1], xs: mb.index, suf: mb[2], loose: false });
        const rxE = /(?:^|\s)각\s+([가-힣A-Za-z0-9_]+?)(의|마다|별|에\s*대해|에서)?(?=$|[\s,?.!])/g;   // "각 집행자의 지출금액 합계"
        while ((mb = rxE.exec(text))) if (!found.some((f) => f.X === mb[1])) found.push({ X: mb[1], xs: mb.index + mb[0].indexOf(mb[1], mb[0].indexOf('각') + 1), suf: mb[2] || '', loose: true });
        for (const { X, xs, suf, loose } of found) {
          const xe = xs + X.length, W = (loose ? '각 ' : '') + X + suf;
          if (GRAIN.test(X) || NOT_GROUP.test(X)) continue;
          const tg = tags.find((t) => t.kind === 'col' && t.end === xe && t.start >= xs - 1);
          if (tg && (ir.groupBy.includes(tg.payload.name) || tg.payload.role === 'date')) {
            if (tg.payload.role === 'date' && !ir.groupBy.includes(tg.payload.name) && !ir.groupBy.some((g) => typeof g !== 'string')) ir.groupBy.push(tg.payload.name);
            continue;
          }
          if (loose && tg && tg.payload.role === 'dimension' && !filteredCols.has(tg.payload.name)) { ir.groupBy.push(tg.payload.name); continue; }
          if (!loose && tags.some((t) => t.start <= xs && t.end >= xe + 1)) continue;   // '성별'처럼 '별'까지 항목 이름인 경우
          if (PERSON_WORD.test(X) || /^(업체|거래처|계약상대자|상대자)$/.test(X)) {
            const pc = personCols(X);
            if (pc.length === 1) { pushPerson(pc); ir.assumptions.push(`'${W}'${eulK(W)} ${pc[0].name}${pc.nameCol ? `(${pc.nameCol} 함께 표시)` : ''}별로 해석(사람을 나타내는 항목으로 추정)`); tags.push({ start: xs, end: xe + suf.length, kind: 'consumed', src: 'rule' }); continue; }
            const grp = T.columns.filter((c) => CATEGORY_LIKE.test(c.name) && PERSON_COL.test(c.name));
            return { ok: false, kind: 'unknown', table: tname, unknown: [W], reason: pc.length ? `'${W}'${eulK(W)} 어느 항목으로 묶을지 정할 수 없습니다(후보: ${pc.map((c) => c.name).join(', ')}). 항목 이름으로 물어보세요. 예: "${pc[0].name}별 …"` : `'${W}'로 묶을 사람 항목(이름·주민번호·고객ID·담당자 등)을 이 표에서 찾지 못했습니다.` + (grp.length ? ` ${grp.map((c) => c.name).join(', ')}은(는) 사람 한 명이 아니라 무리(등급·유형)를 나타내는 항목이라 쓰지 않았습니다. 그 기준이면 항목 이름으로 물어보세요.` : '') };
          }
          if (loose) continue;   // '각 항목'처럼 느슨한 말은 남은 단어 검사에 맡긴다
          return { ok: false, kind: 'unknown', table: tname, unknown: [W], reason: `'${W}'로 묶을 항목을 이 표에서 찾지 못했습니다. 항목 목록에 있는 이름으로 물어보세요.` };
        }
      }

      // "2026년 신규 회원 수" · "2026년에 처음 대출한 회원 수": 그 기간에 이 표에 처음 나온 사람(업체) 수(🟡: 표 이전 이력은 알 수 없음)
      let newcomer = null;
      { const nw = text.match(/(신규|처음|새로)(?=\s)/);
        const pn = nw && text.slice(nw.index).match(/(사람|직원|사원|공무원|교직원|임직원|근로자|교육생|수강생|고객|회원|환자|학생|업체|거래처|[가-힣]{1,5}자|[가-힣]{1,4}인)\s*(는|은|이|가)?\s*(모두|총|전체)?\s*(수|몇\s*명|몇\s*곳|인원)(?=$|[\s?.!]|는|은|가|이)/);
        if (nw && pn && (PERSON_WORD.test(pn[1]) || /^(업체|거래처|계약상대자|상대자)$/.test(pn[1]))) {
          const pf = ir.filters.find((f) => f === ir.filters.find((g) => (g.op === 'RANGE' && ir.period && g.label === ir.period.label) || (g.op === 'IN' && yearCol && g.col === yearCol.name && ir.period)));
          const pc = personCols(pn[1]);
          if (!pf || ir.compare || periods.length !== 1) return { ok: false, kind: 'unknown', table: tname, unknown: [nw[1]], reason: `'${nw[1]}'을 판단할 기간이 하나로 정해지지 않았습니다. 예: "2026년 신규 회원 수"` };
          if (pc.length !== 1) return { ok: false, kind: 'unknown', table: tname, unknown: [pn[1]], reason: pc.length ? `'${pn[1]}'를 어느 항목으로 셀지 정할 수 없습니다(후보: ${pc.map((c) => c.name).join(', ')}).` : `'${pn[1]}'를 셀 사람 항목(이름·번호·ID 등)을 이 표에서 찾지 못했습니다.` };
          ir.filters = ir.filters.filter((f) => f !== pf);
          const expr = pf.op === 'RANGE' ? `(MIN(${q(pf.col)}) >= ${lit(pf.start)} AND MIN(${q(pf.col)}) < ${lit(pf.end)})` : `(MIN(${q(pf.col)}) = ${lit(pf.values[0])})`;
          newcomer = { col: pc[0].name, expr, word: pn[1], w: nw[1], label: ir.period.label };
          const pi = nw.index + pn.index;
          tags.push({ start: nw.index, end: nw.index + nw[0].length, kind: 'consumed', src: 'rule' }, { start: pi, end: pi + pn[0].length, kind: 'consumed', src: 'rule' });
        } }
      // (5b) 교차표: "A와 B 교차표" → 두 범주로 묶은 건수
      const crossW = text.match(/(교차\s*(표|집계)|크로스\s*탭)/);
      if (crossW) {
        for (const t of colTags) if (t.payload.role === 'dimension' && !filteredCols.has(t.payload.name) && !ir.groupBy.includes(t.payload.name)) ir.groupBy.push(t.payload.name);
        if (ir.groupBy.filter((g) => typeof g === 'string').length < 2) return { ok: false, kind: 'unknown', table: tname, unknown: [crossW[0]], reason: `'${crossW[0]}'는 두 범주 항목이 필요합니다(예: "부서와 직급 교차표").` };
      }

      // (6) 측정값
      const sumVerb = text.match(/(합쳐|더해)\s*(줘|주세요|봐|서)?(?=$|[\s?.!])/);   // "부서별로 집행금액 합쳐줘": 합계
      if (sumVerb) tags.push({ start: sumVerb.index, end: sumVerb.index + sumVerb[0].length, kind: 'consumed', src: 'rule' });
      const aggTag = AGG_WORDS.find(([w]) => text.includes(w)) || (/(^|\s|의\s*)합(?=$|[\s?.!]|은|이|을|도|계산)/.test(text) ? ['합', 'SUM'] : sumVerb ? ['합쳐', 'SUM'] : /최고액/.test(text) ? ['최고액', 'MAX'] : /최저액/.test(text) ? ['최저액', 'MIN'] : null);
      for (const t of colTags) if (t.payload.role === 'measure' && text.slice(t.start, t.end) !== t.payload.name && /^(된|한|됐|난)\s/.test(after(t, 3)) && t.payload.min != null && t.payload.min >= 0) {
        ir.filters.push({ col: t.payload.name, op: 'CMP', cmp: '>', value: 0 }); consumed.add(t);
        ir.assumptions.push(`'${text.slice(t.start, t.end)}${after(t, 1)}'을 ${t.payload.name} > 0 조건으로 해석`);
      }
      const measureTags = colTags.filter((t) => t.payload.role === 'measure' && !consumed.has(t) && !(t.payload.isBool));
      for (const t of measureTags) {
        const c = t.payload; if (ir.measures.some((m) => m.col === c.name)) continue;
        const qtyCue = !aggTag && c.defaultAgg === 'AVG' && /(많은|많이|적은|적게|얼마|총)/.test(text) && !/(높은|낮은|높게|낮게)/.test(text);
        ir.measures.push({ col: c.name, agg: aggTag ? aggTag[1] : qtyCue ? 'SUM' : c.defaultAgg });
        if (qtyCue) ir.assumptions.push(`'${c.name}'은 값이 작은 항목이지만 '많은/얼마'로 물어 합계로 계산(평균이 필요하면 '평균'을 붙이세요)`);
      }
      if (!ir.measures.length && aggTag) {
        // "지급 총액": '지급'이 값이자 금액 컬럼(지급액)의 앞말이면, 집계어와 함께 쓰인 경우 금액으로 본다
        const vt = tags.find((t) => t.kind === 'value' && T.columns.some((c) => c.role === 'measure' && c.name.startsWith(text.slice(t.start, t.end))));
        if (vt) {
          const mc = T.columns.find((c) => c.role === 'measure' && c.name.startsWith(text.slice(vt.start, vt.end)));
          ir.filters = ir.filters.filter((f) => !(f.col === vt.payload.col.name && f.values && f.values.length === 1 && f.values[0] === vt.payload.value));
          ir.measures.push({ col: mc.name, agg: aggTag[1] });
          ir.assumptions.push(`'${text.slice(vt.start, vt.end)} ${aggTag[0]}'을 ${mc.name}의 ${aggTag[0]}로 해석(${vt.payload.col.name}='${vt.payload.value}' 조건으로 보지 않음)`);
        }
      }
      if (!ir.measures.length && aggTag && !COUNT_CUES.test(text)) {
        const uw = this._unknown(text, tags, periods.map((p) => [p.at, p.at + p.len])).map((u) => u.word).filter((w) => !T.table.includes(w));
        return { ok: false, kind: 'unknown', table: tname, unknown: uw.length ? uw : [aggTag[0] + '의 대상'], reason: uw.length ? `'${aggTag[0]}'을 계산할 항목을 찾지 못했습니다. 해석하지 못한 단어: ${uw.join(', ')}` : `'${aggTag[0]}'을 무엇에 대해 계산할지 찾지 못했습니다.` };
      }
      if (!ir.measures.length) ir.measures.push({ count: true });
      // "예산 건수"처럼 건수를 명시하면, 집계어 없이 언급된 금액 컬럼은 세는 대상의 수식어로 본다
      const cntPos = text.search(/(건수|개수|몇\s*(건|개|곳|명)|[가-힣]\s+수(\s|$|[,?.]))/);
      if (cntPos >= 0 && aggTag && ir.measures.length && !ir.measures.some((m) => m.count)) {
        const firstM = Math.min(...measureTags.map((t) => t.start), Infinity);
        if (cntPos < firstM) ir.measures.unshift({ count: true }); else ir.measures.push({ count: true });
      } else if (/(건수|개수|몇\s*(건|개|곳|명))/.test(text) && !aggTag && ir.measures.length && ir.measures.every((m) => m.col) && measureTags.some((t) => text.slice(t.start, t.end) === t.payload.name) && /(랑|이랑|와|과|및|,|하고)/.test(text)) {
        const firstM = Math.min(...measureTags.map((t) => t.start)); if (cntPos < firstM) ir.measures.unshift({ count: true }); else ir.measures.push({ count: true });
      } else if (/(건수|개수|횟수|몇\s*(건|개|곳|명)|몇\s*(번|회)(?!\s*째))/.test(text) && !aggTag && ir.measures.every((m) => m.col)) {
        ir.notes.push(`'${ir.measures.map((m) => m.col).join(', ')}' 대신 건수를 셉니다('건수'를 명시함)`);
        ir.measures = [{ count: true }];
      }
      // "집행자별 지출금액 합계 중 가장 큰 값" / "개인별 지출금액 합계의 최솟값": 묶음별로 계산한 값들의 요약(2단계)
      { const m2 = ir.groupBy.length && ir.measures.length === 1 && text.match(/(합계|총액|합|평균|건수)\s*(의|중|중에서|가운데|들\s*중)?\s*(최솟값|최소값|최소|최댓값|최대값|최대|평균|(가장|제일)\s*(큰|작은|많은|적은|높은|낮은)\s*(값|것|금액)?)(?=$|[\s?.!]|은|는|이|가|을|를)/);
        if (m2) {
          const inner = { 합계: 'SUM', 총액: 'SUM', 합: 'SUM', 평균: 'AVG', 건수: 'COUNT' }[m2[1]];
          const ow = m2[3], outer = /(최솟|최소|작은|적은|낮은)/.test(ow) ? 'MIN' : /(최댓|최대|큰|많은|높은)/.test(ow) ? 'MAX' : 'AVG';
          const m0 = ir.measures[0];
          if (inner === 'COUNT') ir.measures = [{ count: true }]; else if (m0.col) ir.measures = [{ col: m0.col, agg: inner }];
          if (inner === 'COUNT' || m0.col) {
            ir.outer = { agg: outer, label: `${m2[1]}의 ${{ MIN: '최솟값', MAX: '최댓값', AVG: '평균' }[outer]}` };
            tags.push({ start: m2.index, end: m2.index + m2[0].length, kind: 'consumed', src: 'rule' });
          }
        } }
      // "2025년 월별 집행금액 누계" · "월별 누적 합계": 기간 순서대로 쌓은 합계(달마다 합계와 누계를 함께 보여 줌)
      { const cw = text.match(/누계|누적(\s*(합계|합|액|금액|건수))?/);
        if (cw) {
          tags.push({ start: cw.index, end: cw.index + cw[0].length, kind: 'consumed', src: 'rule' });
          const g0 = ir.groupBy[0], m = ir.measures[0];
          const why = (w) => ({ ok: false, kind: 'unknown', table: tname, unknown: [cw[0]], reason: w });
          if (ir.measures.length !== 1 || ir.outer || perPerson || countHaving) return why(`'${cw[0]}'을 어떤 값에 대해 쌓을지 하나로 정할 수 없습니다.`);
          if (m.col && !m.raw && m.agg !== 'SUM') { if (aggTag && aggTag[1] !== 'SUM') return why(`'${aggTag[0]}'의 누적은 계산하지 않습니다. 합계나 건수의 누적으로 물어보세요.`); m.agg = 'SUM'; }
          if (m.raw) return why(`'${cw[0]}'은 합계나 건수에 대해서만 계산합니다.`);
          if (g0 && typeof g0 !== 'string' && g0.grain && ir.groupBy.length === 1) ir.cum = true;
          else if (ir.groupBy.length) return why(`'${cw[0]}'을 쌓을 순서(월별·연도별 같은 기간)가 질문에 없습니다. 예: "월별 ○○ 누계"`);
        } }
      // "평균, 최대, 최소 집행금액": 집계어가 여럿이면 금액 하나에 대해 각각 계산
      let multiAgg = false;
      { const AW = [['평균', 'AVG'], ['합계', 'SUM'], ['총액', 'SUM'], ['총합', 'SUM'], ['최댓값', 'MAX'], ['최대값', 'MAX'], ['최대', 'MAX'], ['최고액', 'MAX'], ['최고', 'MAX'], ['최저액', 'MIN'], ['최솟값', 'MIN'], ['최소값', 'MIN'], ['최소', 'MIN'], ['최저', 'MIN']];
        const seen = []; const rx = /(평균|합계|총액|총합|최댓값|최대값|최대|최고액|최고|최솟값|최소값|최소|최저액|최저)/g; let ma;
        while ((ma = rx.exec(text))) { const a = AW.find(([w]) => w === ma[1])[1]; if (!seen.includes(a)) seen.push(a); }
        const cols = [...new Set(ir.measures.filter((m) => m.col && !m.raw).map((m) => m.col))];
        if (!ir.outer && seen.length >= 2 && cols.length === 1 && ir.measures.every((m) => m.col) && !/(가장|제일|상위|하위|순위|1위)/.test(text)) { ir.measures = seen.map((a) => ({ col: cols[0], agg: a })); multiAgg = true; }
      }
      if (perPerson) {
        const pq = q(perPerson.col), pre = /(업체|거래처|상대자)/.test(perPerson.word) ? '업체당' : '1인당';
        ir.measures = ir.measures.map((m) => (m.count ? { raw: true, expr: `COUNT(*) * 1.0 / NULLIF(COUNT(DISTINCT ${pq}), 0)`, label: `${pre}_건수` } : m.raw ? m : { raw: true, expr: `SUM(${q(m.col)}) * 1.0 / NULLIF(COUNT(DISTINCT ${pq}), 0)`, label: `${pre}_${m.col}`, col: m.col }));
        ir.assumptions.push(`'${perPerson.word}'을 (합계 ÷ 서로 다른 ${perPerson.col} 수)로 계산(${perPerson.col}${eulK(perPerson.col)} 사람 단위로 추정)`);
      }
      // 사람 수·서로 다른 값의 수: "부서별 집행자 수", "직원 수", "읍면동별 몇 명", "중복 없는 이용자 수", "서로 다른 사업명 수", "프로그램명 개수"
      if (!ir.outer && !perPerson && !countHaving && !newcomer && ir.measures.length === 1 && ir.measures[0].count && ir.intent === 'aggregate') {
        const inCol = (i) => tags.some((t) => t.kind === 'col' && t.start <= i && t.end > i);
        const dW = text.match(/(서로\s*다른|중복\s*(없는|없이|제외(한|하고)?)|고유(한)?)\s*/), kW = text.match(/(종류(는|가)?\s*(몇\s*(개|가지)|수|개수))|(\s*고유\s*(개수|수))/);
        // (가) 항목 이름 + 개수/종류: 그 항목의 서로 다른 값 수
        const tgD = tags.filter((t) => t.kind === 'col' && t.payload.role !== 'measure' && !ir.groupBy.includes(t.payload.name) && !ir.filters.some((f) => f.col === t.payload.name)).find((t) => {
          const aft = text.slice(t.end, t.end + 14), bef = text.slice(Math.max(0, t.start - 10), t.start);
          return /^\s*(의\s*)?(종류(는|가)?\s*(몇\s*(개|가지)|수|개수)|고유\s*(개수|수)|(개수|수)(?=$|[\s?.!]|는|은|가|이|를|만)|가짓수)/.test(aft) && (dW || /^\s*(의\s*)?(종류|고유)/.test(aft) || /(개수|가짓수)/.test(aft.slice(0, 6)) || /(서로\s*다른|중복\s*(없는|없이|제외))\s*$/.test(bef));
        });
        const pcue = text.match(/(인원|명수|몇\s*명|사람\s*수|(사람|직원|사원|공무원|교직원|임직원|근로자|교육생|수강생|고객|회원|환자|학생|업체|거래처|[가-힣]{1,5}자|[가-힣]{1,4}인)\s*(는|은|이|가)?\s*(모두|총|전체)?\s*(수|몇\s*명)(?=$|[\s?.!]|는|은|가|이|를))/);
        if (tgD && !PERSON_WORD.test(text.slice(tgD.start, tgD.end))) {
          const c = tgD.payload; ir.measures = [{ raw: true, expr: `COUNT(DISTINCT ${q(c.name)})`, label: `${c.name} 수(중복 제외)` }];
          if (!dW && !/(종류|고유|가짓수)/.test(text)) ir.assumptions.push(`'${c.name} 개수'를 ${c.name}의 서로 다른 값 수로 계산(행 수가 아님)`);
          if (dW) tags.push({ start: dW.index, end: dW.index + dW[0].length, kind: 'consumed', src: 'rule' });
          if (kW) tags.push({ start: kW.index, end: kW.index + kW[0].length, kind: 'consumed', src: 'rule' });
        } else if (pcue && !tags.some((t) => t.kind === 'col' && t.start <= pcue.index && t.end > pcue.index && t.payload.role === 'measure')) {   // '급식인원'처럼 측정 항목 이름 속 '인원'은 제외
          const word = pcue[2] || '';
          const own = tags.find((t) => t.kind === 'col' && t.start <= pcue.index && t.end > pcue.index && isPersonCol(t.payload));   // "집행자 수": 집행자 항목 자체
          const pc = own ? (idPair(own.payload.name) ? [T.columns.find((c) => c.name === idPair(own.payload.name))] : [own.payload]) : personCols(word);
          if (pc.length === 1) {
            ir.measures = [{ raw: true, expr: `COUNT(DISTINCT ${q(pc[0].name)})`, label: '인원(중복 제외)' }];
            ir.assumptions.push(`'${pcue[0].trim()}'을(를) 서로 다른 ${pc[0].name} 수로 계산(같은 사람의 여러 건은 한 명)`);
            tags.push({ start: pcue.index, end: pcue.index + pcue[0].length, kind: 'consumed', src: 'rule' });
            if (dW) tags.push({ start: dW.index, end: dW.index + dW[0].length, kind: 'consumed', src: 'rule' });
          } else if (pc.length > 1) return { ok: false, kind: 'unknown', table: tname, unknown: [pcue[0].trim()], reason: `'${pcue[0].trim()}'을(를) 어느 항목으로 셀지 정할 수 없습니다(후보: ${pc.map((c) => c.name).join(', ')}).` };
          else if (dW) return { ok: false, kind: 'unknown', table: tname, unknown: [pcue[0].trim()], reason: `'${pcue[0].trim()}'을(를) 중복 없이 셀 사람 항목(이름·번호·ID 등)을 이 표에서 찾지 못했습니다. 행(건) 수를 원하면 '건수'로 물어보세요.` };
          else if (word && word.length >= 3 && PERSON_WORD.test(word)) { ir.assumptions.push(`사람을 구분할 항목(이름·번호·ID)이 없어 '${pcue[0].trim()}'을(를) 건수(한 행 = 한 명)로 계산`); tags.push({ start: pcue.index, end: pcue.index + pcue[0].length, kind: 'consumed', src: 'rule' }); }
        } else if (dW) return { ok: false, kind: 'unknown', table: tname, unknown: [dW[0].trim()], reason: `'${dW[0].trim()}' 뒤에 셀 항목을 찾지 못했습니다. 예: "서로 다른 사업명 수"` };
        else if (/(몇\s*곳|곳\s*수|업체\s*수)/.test(text)) {   // "계약방법별 몇 곳": 업체 식별 항목이 있으면 서로 다른 업체 수
          const ec = T.columns.filter((c) => c.role !== 'measure' && /(업체|거래처|상호|사업자|계약상대)(등록)?(코드|번호|ID|id)$/.test(c.name) && !ir.groupBy.includes(c.name));
          if (ec.length === 1) { ir.measures = [{ raw: true, expr: `COUNT(DISTINCT ${q(ec[0].name)})`, label: '업체 수(중복 제외)' }]; ir.assumptions.push(`'몇 곳'을 서로 다른 ${ec[0].name} 수로 계산(같은 업체의 여러 건은 한 곳)`); }
        }
      }
      if (countHaving) {
        ir.measures = [{ count: true }]; if (!ir.groupBy.includes(countHaving.col)) ir.groupBy.push(countHaving.col);
        ir.having = { expr: 'COUNT(*)', op: countHaving.op, value: countHaving.n, label: `건수 ${countHaving.op} ${countHaving.n}` };
        ir.outer = countHaving.ratio ? { agg: 'RATIO', label: `비율(${countHaving.n}건 ${countHaving.w}인 ${/(업체|거래처|상대자)/.test(countHaving.word) ? '업체' : '사람'})` }
          : { agg: 'COUNT', label: `${/(업체|거래처|상대자)/.test(countHaving.word) ? '업체 수' : '인원'}(${countHaving.n}건 ${countHaving.w})` };
        ir.assumptions.push(`'${countHaving.word}'를 ${countHaving.col}로 보고, ${countHaving.col}마다 건수를 센 뒤 조건(${countHaving.op} ${countHaving.n})에 맞는 수를 계산`);
      }

      if (sumHaving) {
        if (ir.groupBy.length) return { ok: false, kind: 'unknown', table: tname, unknown: [sumHaving.word], reason: `'${sumHaving.word} 수'는 묶음 없이 셉니다. 예: "${sumHaving.m} 합계가 100 이상인 ${sumHaving.word} 수"` };
        const sh = sumHaving, an = sh.agg === 'AVG' ? '평균' : '합계', biz = /(업체|거래처|상대자)/.test(sh.word);
        ir.measures = [{ agg: sh.agg, col: sh.m }]; ir.groupBy = [sh.col];
        ir.having = { expr: `${sh.agg}(${q(sh.m)})`, op: sh.op, value: sh.value, label: `${sh.m} ${an} ${sh.op} ${sh.value}` };
        ir.outer = { agg: 'COUNT', label: `${biz ? '업체 수' : '인원'}(${sh.m} ${an} ${sh.op} ${sh.value})` };
        ir.assumptions.push(`'${sh.word}'를 ${sh.col}로 보고, ${sh.col}마다 ${sh.m} ${an}${eulK(an)} 낸 뒤 조건(${sh.op} ${sh.value})에 맞는 수를 계산`);
      }

      if (newcomer) {
        if (ir.groupBy.length || ir.measures.length !== 1 || !ir.measures[0].count) return { ok: false, kind: 'unknown', table: tname, unknown: ['신규'], reason: "'신규 인원'은 묶음·금액 없이 수만 셉니다. 예: \"2026년 신규 회원 수\"" };
        const dmin = (T.columns.find((c) => c.name === (dateCol || '')) || {}).min;
        ir.groupBy = [newcomer.col]; ir.having = { expr: newcomer.expr, op: '=', value: 1, label: `${newcomer.label}에 처음 나옴` };
        ir.outer = { agg: 'COUNT', label: `신규 ${/(업체|거래처|상대자)/.test(newcomer.word) ? '업체 수' : '인원'}(${newcomer.label}에 처음 나온 ${newcomer.col})` };
        ir.assumptions.push(`'${newcomer.w}'${eulK(newcomer.w)} 이 표에서 ${newcomer.label}에 처음 나온 ${newcomer.col}로 해석(표에 들어 있는 기간${dmin ? `(${String(dmin).slice(0, 10)}~)` : ''} 이전 이력은 알 수 없음)`);
      }
      // "부서와 비목별 합계": 'A와 B별'은 A·B 둘 다로 묶는다
      for (const t of colTags) if (t.payload.role === 'dimension' && !ir.groupBy.includes(t.payload.name) && !filteredCols.has(t.payload.name)) {
        const m = text.slice(t.end).match(/^\s*(와|과|및|,|랑|이랑|하고)\s*/);
        const nx = m && colTags.find((u) => u.start === t.end + m[0].length && ir.groupBy.includes(u.payload.name) && /^\s*(별|마다)/.test(text.slice(u.end)));
        if (nx) ir.groupBy.splice(ir.groupBy.indexOf(nx.payload.name), 0, t.payload.name);
      }
      // "부서별 집행 비율": '집행'이 금액 항목(실제집행금액)의 일부로만 잡혔고 집계어가 없으면 금액이 아니라 사건(건수)으로 본다
      if (ir.groupBy.length && /(비율|비중|구성비|점유율)/.test(text) && !aggTag && ir.measures.length === 1 && ir.measures[0].col && !ir.measures[0].raw) {
        const mt = measureTags.find((t) => t.payload.name === ir.measures[0].col), w = mt && text.slice(mt.start, mt.end);
        if (mt && w !== mt.payload.name && BENIGN_VERB.test(w)) { ir.measures = [{ count: true }]; ir.notes.push(`'${w}'을 금액 항목이 아니라 ${w} 건(행)으로 봄`); }
      }
      // "부서별 집행 비율": 묶음별 건수의 구성비(🟡)
      if (ir.groupBy.length && /(비율|비중|구성비|점유율)/.test(text) && !tags.some((t) => t.kind === 'share') && ir.measures.every((m) => m.count) && !havingTag) {
        for (const m of ir.measures) m.share = true; ir.assumptions.push(`'비율'을 ${ir.groupBy.map((g) => (typeof g === 'string' ? g : g.alias)).join('·')}별 건수의 구성비(전체 대비)로 계산`);
      }
      // "지출금액이 평균보다 큰 건수": 전체 평균과 비교한 조건
      { const ma = text.match(/평균\s*([가-힣A-Za-z0-9_]+?\s*)?(보다|이상|초과|넘|을\s*넘|를\s*넘|미만|이하|에\s*못\s*미치)\s*(는|은|큰|많은|높은|작은|적은|낮은|인|한)?/);
        if (ma) {
          const mt = measureTags[0];
          if (!mt || measureTags.length > 1 || ir.filters.length) return { ok: false, kind: 'unknown', table: tname, unknown: ['평균' + ma[1]], reason: '평균과 비교할 항목이 하나로 정해지지 않았거나, 다른 조건과 함께 쓰여 기준 평균을 정할 수 없습니다.' };
          const tl = ma[0].slice(ma[0].search(/(보다|이상|초과|넘|미만|이하|에\s*못)/));
          const c = mt.payload.name, cmp = /(미만|이하|못|작은|적은|낮은)/.test(tl) ? (/이하/.test(tl) ? '<=' : '<') : (/이상/.test(tl) ? '>=' : '>');
          ir.filters.push({ expr: `${q(c)} ${cmp} (SELECT AVG(${q(c)}) FROM ${q(tname)})`, label: `${c} ${cmp} 전체 평균` });
          ir.measures = [{ count: true }];
          tags.push({ start: ma.index, end: ma.index + ma[0].length, kind: 'consumed', src: 'rule' });
        } }
      // "지급액이 가장 큰 건의 읍면동": 한 건(행) 기준 — 묶음 합계 1위로 바꿔 답하지 않는다
      // 한 건(행) 기준 최댓값·최솟값 행의 항목: "지급액이 가장 큰 건의 읍면동", "계약액 최댓값인 건은 어느 계약방법" → 그 값을 가진 행(동률이면 모두)
      { const rw = text.match(/(가장|제일)\s*(큰|많은|높은|작은|적은|낮은)\s*건(의|은|이|에서)?\s+|(최댓값|최대값|최솟값|최소값)\s*인\s*건(의|은|이)?\s*(어느|어떤|무슨)?\s*/);
        if (rw) {
          const mt = measureTags.filter((t) => t.end <= rw.index).pop(), we = rw.index + rw[0].length;
          const gt = tags.find((t) => t.kind === 'col' && t.start === we && t.payload.role !== 'measure' && t.payload.role !== 'date');
          if (mt && gt && !ir.groupBy.length && /^\s*(은|는|이|가|을|를)?\s*(뭐|무엇|어디|어느\s*곳)?\s*(야|이야|인가|인가요|예요|이에요|입니까)?\s*[?？.!]*\s*$/.test(text.slice(gt.end))) {
            ir.rowext = { col: gt.payload.name, m: mt.payload.name, agg: /(작은|적은|낮은|최솟|최소)/.test(rw[0]) ? 'MIN' : 'MAX' };
            ir.measures = [{ col: mt.payload.name, agg: ir.rowext.agg }];
            tags.push({ start: rw.index, end: we, kind: 'consumed', src: 'rule' });
            ir.notes.push(`${mt.payload.name}${{ MAX: '이 가장 큰', MIN: '이 가장 작은' }[ir.rowext.agg]} 건(행)의 ${gt.payload.name}(같은 값이 여러 건이면 모두 표시)`);
          }
        } }
      if (!ir.rowext && /(가장|제일)\s*(큰|많은|높은|작은|적은|낮은)\s*건(의|은|이|에서)?\s+[가-힣A-Za-z]/.test(text)) return { ok: false, kind: 'unknown', table: tname, unknown: ['가장 … 건의'], reason: "한 건(행) 기준으로 가장 큰 행의 항목을 찾는 질문은 아직 지원하지 않습니다. '○○별 … 가장 많은 곳'(묶음 합계 기준)으로 물어보세요." };

      // (7) 분포·관계
      if (/(관계|상관|산점도|연관)/.test(text) && measureTags.length >= 2) { ir.intent = 'relation'; ir.relation = [measureTags[0].payload.name, measureTags[1].payload.name]; }
      else if (/(분포|히스토그램|구간별|퍼져|빈도|도수)/.test(text)) {
        const c = (measureTags[0] || colTags.filter((t) => !ir.groupBy.includes(t.payload.name)).pop() || colTags[0])?.payload;
        if (c && ir.groupBy.length && c.role === 'dimension') { if (!ir.groupBy.includes(c.name)) ir.groupBy.push(c.name); ir.measures = [{ count: true }]; }
        else if (c) { ir.intent = 'distribution'; ir.distCol = c; }
      }

      // "급여액이 35만 원 이상인 건의 비율" · "처리기간 22 이상 비중": 묶음 없이 숫자 조건과 비율만 있으면 전체 건 중 조건에 맞는 건의 비율
      if (!ir.groupBy.length && !ir.compare && !ir.outer && !ir.rowext && /(비율|비중|퍼센트)/.test(text) && ir.measures.every((m) => m.count)) {
        const cf = ir.filters.filter((f) => f.op === 'CMP');
        if (cf.length) {
          const cond = cf.map((f) => `${q(f.col)} ${f.cmp} ${f.value}`).join(' AND ');
          ir.filters = ir.filters.filter((f) => !cf.includes(f));
          ir.measures = [{ raw: true, expr: `AVG(${cond})`, label: `비율(${cf.map((f) => `${f.col} ${f.cmp} ${f.value}`).join(', ')})`, condRatio: true }];
          tags = tags.filter((t) => t.kind !== 'share');
          ir.notes.push(`비율 = 전체 건 중 ${cf.map((f) => `${f.col} ${f.cmp} ${f.value}`).join(', ')}인 건의 비율(0~1, 100을 곱하면 %)`);
          if (!/(건|것)(의|\s)*\s*(비율|비중)|전체\s*(건\s*)?(중|에서|가운데)/.test(text)) ir.assumptions.push(`'${text.match(/(비율|비중|퍼센트)/)[0]}'을 금액이 아니라 건수 기준(전체 건 중 조건에 맞는 건)으로 계산`);
        }
      }
      // (8) 비중·값 비교·"가장 많은 달"
      if (tags.some((t) => t.kind === 'share')) for (const m of ir.measures) m.share = true;
      if (/(각각|각자|별로|씩)/.test(text) && !ir.groupBy.length) { const mf = ir.filters.find((f) => f.op === 'IN' && f.values && f.values.length >= 2); if (mf) ir.groupBy.push(mf.col); }
      if (/(얼마|금액|액수)/.test(text) && ir.measures.every((m) => m.count) && !COUNT_CUES.test(text)) {
        const money = T.columns.filter((c) => c.role === 'measure');
        const pickM = /(받았|받은|받는|배정|교부|편성)/.test(text) ? money.filter((c) => /(예산|배정|교부|편성)/.test(c.name)) : /(썼|쓴|쓰|집행|지출|사용)/.test(text) ? money.filter((c) => /(집행|지출|사용)/.test(c.name)) : [];
        if (money.length === 1) { ir.measures = [{ col: money[0].name, agg: 'SUM' }]; ir.assumptions.push(`'얼마'를 ${money[0].name} 합계로 해석`); }
        else if (pickM.length === 1) { ir.measures = [{ col: pickM[0].name, agg: 'SUM' }]; ir.assumptions.push(`'얼마 ${/(썼|쓴|쓰|집행|지출|사용)/.test(text) ? '썼' : '받았'}'를 ${pickM[0].name} 합계로 해석`); }
        else return { ok: false, kind: 'unknown', table: tname, unknown: ['얼마(어떤 금액?)'], reason: `'얼마'가 어느 금액 항목(${money.map((c) => c.name).join(', ')})인지 질문에 없습니다.` };
      }
      if (/(비교|차이)/.test(text) && !ir.compare && !ir.groupBy.length) { const mf = ir.filters.find((f) => f.op === 'IN' && f.values.length >= 2); if (mf) ir.groupBy.push(mf.col); }
      if (tags.some((t) => t.kind === 'monthTarget') && !ir.groupBy.length && dateCol) ir.groupBy.push({ expr: grainExpr('m', dateCol), alias: '월', grain: 'm' });

      // (9) 순위
      const nm = text.match(/(상위|하위|top|탑|bottom)\s*(\d+)|(\d+)\s*(개|위|곳|건|명)\s*(상위|하위)?/i);
      // "부서별 최소/최고/최저 집행금액": 금액 바로 앞의 최소·최고·최저는 순위가 아니라 각 묶음의 최솟값/최댓값
      let rankText = multiAgg ? text.replace(/(최댓값|최대값|최대|최고|최솟값|최소값|최소|최저)/g, (w) => ' '.repeat(w.length)) : text;
      if (!multiAgg) { const rx = /(최소|최저|최고)\s*/g; let ma;
        while ((ma = rx.exec(text))) {
          const mt = measureTags.find((t) => t.start === ma.index + ma[0].length || (t.start > ma.index && t.start <= ma.index + ma[0].length + 1));
          const im = mt && ir.measures.find((m) => m.col === mt.payload.name && !m.raw);
          if (!im || /(가장|제일|상위|하위|순위|1위)/.test(text)) continue;
          im.agg = ma[1] === '최고' ? 'MAX' : 'MIN';
          if (ir.measures.length > 1 && ir.measures.some((m) => m !== im && m.col === im.col)) continue;
          rankText = rankText.slice(0, ma.index) + ' '.repeat(ma[1].length) + rankText.slice(ma.index + ma[1].length);
        } }
      // "개인별 가장 큰 지출금액": 'OO별'로 묶은 뒤 금액 바로 앞의 '가장 큰/작은'은 각 묶음의 최댓값/최솟값(🟡추정)
      if (!multiAgg && ir.groupBy.length && !/(상위|하위|순위|1위|곳|쪽|어디|어느|누가|누구)/.test(text)) {
        const rx = /(가장|제일)\s*(큰|많은|높은|작은|적은|낮은)\s*/g; let ma;
        while ((ma = rx.exec(text))) {
          if (!/(별|마다)(?=$|[\s,])/.test(text.slice(0, ma.index))) continue;
          const mt = measureTags.find((t) => t.start === ma.index + ma[0].length);
          const im = mt && ir.measures.find((m) => m.col === mt.payload.name && !m.raw);
          if (!im || ir.measures.length > 1) continue;
          im.agg = /(큰|많은|높은)/.test(ma[2]) ? 'MAX' : 'MIN';
          ir.assumptions.push(`'${ma[0].trim()} ${mt.payload.name}'${eulK(mt.payload.name)} 묶음마다의 ${im.agg === 'MAX' ? '최댓값' : '최솟값'}으로 해석`);
          rankText = rankText.slice(0, ma.index) + ' '.repeat(ma[0].length) + rankText.slice(ma.index + ma[0].length);
        }
      }
      // "회원별 결제금액 최고액" · "담당자별 집행금액 가장 큰 값": 'OO별'로 묶은 뒤 금액 바로 뒤의 최고액·가장 큰 값은 각 묶음의 최댓값/최솟값(🟡추정)
      if (!multiAgg && !ir.outer && ir.groupBy.length && ir.measures.length === 1 && ir.measures[0].col && !ir.measures[0].raw && !/(상위|하위|순위|1위|곳|쪽|어디|어느|누가|누구|합계|총액|평균)/.test(text)) {
        const mt = measureTags.find((t) => t.payload.name === ir.measures[0].col);
        const ma = mt && text.slice(mt.end).match(/^\s*(의|중)?\s*(최고액|최저액|최고|최저|(가장|제일)\s*(큰|많은|높은|작은|적은|낮은)\s*(값|금액|것)?)\s*(은|는|이|가)?\s*(얼마|뭐|무엇)?\s*[?？.!]*\s*$/);
        if (ma && /(별|마다)(?=$|[\s,])/.test(text.slice(0, mt.start))) {
          const im = ir.measures[0]; im.agg = /(최고|큰|많은|높은)/.test(ma[2]) ? 'MAX' : 'MIN';
          ir.assumptions.push(`'${mt.payload.name} ${ma[2].trim()}'${eulK(ma[2].trim())} 묶음마다의 ${im.agg === 'MAX' ? '최댓값' : '최솟값'}으로 해석`);
          const a = mt.end + ma.index; rankText = rankText.slice(0, a) + ' '.repeat(ma[0].length) + rankText.slice(a + ma[0].length);
        }
      }
      const superl = /(가장|제일|최상위|최하위|최고|최저|최다|최소|1위|어느|어떤|어디|더\s*(많|높|크|적|낮|작))/.test(rankText);
      const orderOnly = text.match(/(많은|높은|큰|적은|낮은|작은)?\s*(순위|순서대로|순대로|순으로|순서로|순)(?![가-힣])/);
      const nmOk = nm && !/^\s*당/.test(text.slice(nm.index + nm[0].length)) && !periodSpans.some(([a, b]) => nm.index >= a && nm.index < b) && !/^\d+\s*(명|건|개)\s*(이상|이하|미만|초과)/.test(nm[0] + text.slice(nm.index + nm[0].length, nm.index + nm[0].length + 3));
      if ((nmOk || superl || orderOnly) && !ir.rowext) {
        ir.order = { dir: ASC_ADJ.test(text) && !/(상위|top)/i.test(text) ? 'ASC' : 'DESC' };
        ir.limit = nmOk ? +(nm[2] || nm[3]) : superl ? 1 : null;
        if (!ir.groupBy.length) {
          const dim = colTags.filter((t) => t.payload.role === 'dimension' && !filteredCols.has(t.payload.name)).pop();
          if (dim) ir.groupBy.push(dim.payload.name);
        }
        if (!ir.groupBy.length) {
          // "교량이랑 터널 중에 더 많은 쪽" → 여러 값을 고른 컬럼으로 묶어 비교
          const mf = ir.filters.find((f) => f.op === 'IN' && f.values && f.values.length >= 2);
          if (mf) ir.groupBy.push(mf.col);
        }
        // "집행금액이 가장 많은 사람/누가": 사람을 나타내는 항목(집행자·성명·담당자 등)이 하나면 그 항목으로 묶는다(🟡추정)
        let pw = !ir.groupBy.length && (text.match(/(사람|누구|누가|직원|사원|공무원|교직원|임직원|근로자|교육생|수강생|고객|회원|환자|[가-힣]{1,4}자|[가-힣]{1,4}인)(?!\s*(별|마다|1?\s*인당|ID|id|번호|당))(?=$|[\s,?.!]|는|은|이|가|를|을|의|들|\d)/) || (nmOk && /\d+\s*명/.test(text) ? [0, text.match(/\d+\s*명/)[0]] : null));
        const eul = (w) => ((w.charCodeAt(w.length - 1) - 0xac00) % 28 ? '을' : '를');
        if (pw && pw.index != null && /인$/.test(pw[1]) && !PERSON_WORD.test(pw[1])) pw = null;   // '확인'·'원인' 등은 사람이 아님
        if (pw) {
          const pc = personCols(pw[1]);
          if (pc.length === 1) { pushPerson(pc); ir.assumptions.push(`'${pw[1]}'${eul(pw[1])} ${pc[0].name}${pc.nameCol ? `(${pc.nameCol} 함께 표시)` : ''}(으)로 해석(사람을 나타내는 항목으로 추정)`);
            if (pw.index != null) { const ps = pw.index, pe = pw.index + pw[1].length; tags = tags.filter((t) => !(t.kind === 'col' && t.start >= ps && t.end <= pe)); tags.push({ start: ps, end: pe, kind: 'consumed', src: 'rule' }); } }
          else if (pc.length > 1) return { ok: false, kind: 'unknown', table: tname, unknown: [pw[1]], reason: `'${pw[1]}'가 어느 항목인지 정할 수 없습니다(후보: ${pc.map((c) => c.name).join(', ')}). 항목 이름으로 물어보세요.` };
          else if (!/^누/.test(pw[1])) return { ok: false, kind: 'unknown', table: tname, unknown: [pw[1]], reason: `'${pw[1]}'${eul(pw[1])} 나타내는 항목(이름·담당자 등)을 이 표에서 찾지 못했습니다.` };
        }
        if (!ir.groupBy.length && /(어디|어느\s*(곳|데|쪽)|데가|곳이|쪽이|누가|누구)/.test(text)) {
          const pref = T.columns.filter((c) => c.role === 'dimension' && !filteredCols.has(c.name));
          const pick = pref.find((c) => /(부서|기관|읍면동|지역|region|department|시군구|동$)/i.test(c.name)) || pref[0];
          if (pick) { ir.groupBy.push(pick.name); ir.assumptions.push(`'어디/누구'를 ${pick.name}(으)로 해석`); }
        }
        // "가장 큰 집행금액": 묶을 단위 없이 금액 하나에 '가장'만 붙으면 한 건 기준 최댓값/최솟값(🟡추정)
        const mTag = measureTags.find((t) => ir.measures[0] && t.payload.name === ir.measures[0].col);
        const tailOk = mTag && (/(가장|제일)\s*\S+\s*$/.test(text.slice(0, mTag.start)) ? /^\s*(은|는|이|가|을|를|의)?\s*(값|금액|액수)?\s*(은|는|이|가)?\s*(얼마|뭐|무엇|몇)?\s*(인가요|인가|이야|야|예요|이에요|입니까|일까|는|인지|임)?\s*[?？.!]*\s*$/.test(text.slice(mTag.end)) : /^\s*(이|가|은|는)?\s*(가장|제일)\s*\S+\s*(건|것|거|값)?\s*(은|는|이|가)?\s*(얼마|뭐|무엇|몇)?\s*[?？.!]*\s*$/.test(text.slice(mTag.end)));
        if (!ir.groupBy.length && !nmOk && tailOk && /(가장|제일)/.test(text) && ir.measures.length === 1 && ir.measures[0].col && !/(어디|어느|누가|누구|곳|쪽|데가)/.test(text)) {
          const m0 = ir.measures[0], agg = ir.order.dir === 'ASC' ? 'MIN' : 'MAX';
          ir.assumptions.push(`'${text.match(/(가장|제일)\s*\S+/)[0]} ${m0.col}'을 한 건 기준 ${m0.col}의 ${agg === 'MAX' ? '최댓값' : '최솟값'}으로 해석`);
          m0.agg = agg; ir.order = null; ir.limit = null;
        }
        // 순위를 매길 단위가 없는데 '가장/상위 N'을 무시하고 전체 합계를 확정으로 내지 않는다
        if (!ir.groupBy.length && (nmOk || /(가장|제일|최다|1위|상위|하위|탑|top)/i.test(text)) && !ir.measures.some((m) => m.agg === 'MAX' || m.agg === 'MIN') && !/(최대|최소|최댓값|최솟값|최고액|최저액)/.test(text))
          return { ok: false, kind: 'unknown', table: tname, unknown: [(nmOk ? nm[0] : text.match(/(가장|제일|최다|1위|상위|하위|탑|top)/i)[0]) + '의 단위'], reason: '무엇(어느 항목)별로 순위를 매길지 질문에 없습니다. 예: "부서별 … 가장 많은 곳"' };
        if (!ir.groupBy.length) { ir.order = null; ir.limit = null; }
      }
      if (havingTag) {
        const m0 = ir.measures.find((m) => !m.count) || ir.measures[0];
        ir.having = { expr: m0.count ? 'COUNT(*)' : m0.raw ? m0.expr : `${m0.agg}(${q(m0.col)})`, op: havingTag.payload.op, value: havingTag.payload.value, label: `${m0.label || m0.col || '건수'} ${havingTag.payload.op} ${havingTag.payload.value * 100}%` };
        ir.limit = null; ir.order = ir.order ? { dir: 'ASC' } : null;
        if (!ir.groupBy.length) return { ok: false, kind: 'unknown', table: tname, unknown: ['비율 조건의 대상'], reason: '비율 조건(예: 50% 미만)을 어떤 단위(부서·사업 등)로 따질지 질문에 없습니다.' };
      }
      // 목록 요청: "E등급 시설 이름 다 보여줘"
      if (LIST_VERB.test(text) && !AGG_WORDS.some(([w]) => text.includes(w)) && !COUNT_CUES.test(text) && !superl && !nmOk && ir.measures.length === 1 && ir.measures[0].count && !ir.groupBy.length && !ir.compare && ir.intent === 'aggregate') {
        let lc = colTags.filter((t) => t.payload.role !== 'measure' && !filteredCols.has(t.payload.name) && !t.payload.pii && (t.payload.role !== 'date' || text.includes(t.payload.name))).map((t) => t.payload.name);
        const nameCol = T.columns.find((c) => /(명$|이름|name$|title|제목)/i.test(c.name) && !c.pii && c.role === 'dimension');
        if (!lc.some((n) => /(명$|이름|name$|title|제목)/i.test(n)) && nameCol && /(목록|명단|리스트|이름|뭐가|무엇|어떤\s*것|다\s*보여)/.test(text)) { lc = [nameCol.name]; ir.assumptions.push(`목록을 ${nameCol.name} 기준으로 보여줌`); }
        if (lc.length) { ir.intent = 'list'; ir.listCols = [...new Set(lc)]; }
      }

      // (10) 모르는 단어 점검 — 모르면 SQL을 만들지 않는다
      let unknown = this._unknown(text, tags, periodSpans); const allUnknown = [...unknown];
      const isQualifier = (u) => allUnknown.some((v) => v !== u && v.start > u.end && /^\s*$/.test(text.slice(u.end, v.start)));
      let ctx = unknown.filter((u) => u.word.length >= 2 && (T.table.includes(u.word) || T.columns.some((c) => c.name.includes(u.word)) || T.columns.some((c) => c.values && c.values.some((v) => typeof v === 'string' && v !== u.word && v.includes(u.word)))));
      // 한국어는 꾸밈말이 앞에 온다: "긴급 민원"에서 '긴급'은 조건(모르는 말), '민원'만 대상어로 본다
      ctx = ctx.filter((u) => T.table.includes(u.word) || !unknown.some((v) => v !== u && v.start > u.end && /^\s*$/.test(text.slice(u.end, v.start))));
      const colCtx = ctx.filter((u) => T.columns.some((c) => c.name.includes(u.word)) && !T.table.includes(u.word));
      if (colCtx.length) ir.assumptions.push(`'${colCtx.map((u) => u.word).join("', '")}'를 별도 조건 없이 해석함(조건이 필요한 말인지 확인)`);
      if (ctx.length) { ir.notes.push(`'${ctx.map((u) => u.word).join("', '")}'는 이 표의 대상·분야를 가리키는 말로 보고 조건에 넣지 않음`); unknown = unknown.filter((u) => !ctx.includes(u)); }
      // 붙여 쓴 수식어("교육시간"의 '교육')는 뒤 컬럼의 수식어로 본다
      const mod = unknown.filter((u) => tags.some((t) => t.kind === 'col' && t.start === u.end));
      if (mod.length) { ir.notes.push(`'${mod.map((u) => u.word).join("', '")}'는 뒤 항목의 수식어로 봄`); unknown = unknown.filter((u) => !mod.includes(u)); }
      const entityWords = [];
      // 행(건)으로 볼 수 없는 말: 꾸밈말(급한·중요한·높은 …)이나 '○○ 중 X'처럼 일부를 고르는 조건 → 모르는 말로 남겨 답변불가
      const notEntity = (u) => /(한|은|는|된|던|운|적인)$/.test(u.word) || /중\s*$/.test(text.slice(0, u.start));
      for (const u of [...unknown]) {
        if (notEntity(u) || !ENTITY_NOUN.test(u.word)) continue;
        // 세는 대상 명사("민원은 몇 건", "신청 건수")는 행 단위로 해석
        const rest = text.slice(u.end).trimStart();
        if (/^(은|는|이|가|을|를)?\s*(몇|수\b|수$|수[?\s]|건수|개수|가장|제일|얼마나|중\b|중\s)/.test(rest) && ir.measures.length === 1 && ir.measures[0].count) {
          entityWords.push(u.word); unknown.splice(unknown.indexOf(u), 1);
        }
      }
      const countCue = COUNT_CUES.test(text) || /(건수|수\b|몇|많은|적은|추이)/.test(text) || (!!ir.compare && /(증가|감소|증감)/.test(text));
      if (!entityWords.length && unknown.length === 1 && !isQualifier(unknown[0]) && !notEntity(unknown[0]) && ENTITY_NOUN.test(unknown[0].word) && countCue && ir.measures.length === 1 && ir.measures[0].count && !ir.compare?.x) { entityWords.push(unknown[0].word); unknown.splice(0, 1); }
      if (entityWords.some((w) => /(시|군|구|동|읍|면|리|도)$/.test(w)) || entityWords.length > 1) {
        const all = [...entityWords, ...unknown.map((u) => u.word)];
        if (!opts.lenient) return { ok: false, kind: 'unknown', table: tname, unknown: all, reason: `해석하지 못한 단어: ${all.join(', ')}` };
      }
      if (entityWords.length) ir.notes.push(`'${entityWords.join("', '")}'를 표의 행(1건)으로 해석`);
      if (unknown.length && !opts.lenient)
        return { ok: false, kind: 'unknown', table: tname, unknown: unknown.map((u) => u.word), partial: ir, reason: `해석하지 못한 단어: ${unknown.map((u) => u.word).join(', ')}` };
      if (unknown.length) ir.assumptions.push('무시한 단어: ' + unknown.map((u) => u.word).join(', '));
      if (!tags.length && !periods.length && !entityWords.length && !ctx.length && !ir.groupBy.length) return { ok: false, kind: 'unknown', table: tname, unknown: [], reason: '질문에서 이 표의 항목을 하나도 찾지 못했습니다.' };
      const checks = [
        [/까지/, () => ir.filters.some((f) => f.op === 'RANGE' && f.end) || ir.compare],
        [/(각각|씩)/, () => ir.groupBy.length > 0],
        [/(얼마)/, () => ir.measures.some((m) => !m.count)],
        [/(안\s*(되|된|돼|한)|못\s*(미치|한)|미달|아닌|제외|빼고)/, () => ir.filters.some((f) => f.op === 'NOT IN' || f.op === 'CMP' || f.expr) || ir.having || ir.measures.some((m) => m.raw) || tags.some((t) => t.kind === 'value' && t.payload.values)],
        [/(이상|이하|미만|초과|넘는|넘은)/, () => ir.filters.some((f) => f.op === 'CMP' || (f.values && f.values.length > 1)) || ir.having || ir.measures.some((m) => m.condRatio)],
        [/(차이|비교)/, () => ir.groupBy.length > 0 || ir.compare],
        [/(부터)/, () => ir.filters.some((f) => f.op === 'RANGE') || ir.compare],
      ];
      for (const [rx, ok] of checks) { const mm = text.match(rx); if (mm && !ok()) ir.assumptions.push(`'${mm[0]}'의 뜻을 반영하지 못했을 수 있음`); }
      // 담당자가 승인한 사전(learned_lexicon.json)으로 해석한 말은 규칙이 아니라 사전 해석이므로 🟡추정으로 표시한다
      // 안전망: 이름을 그대로 말한 범주 항목이 조건·묶음·목록 어디에도 안 쓰였으면 확정하지 않는다(🟡)
      {
        const used = new Set([...ir.groupBy.filter((g) => typeof g === 'string'), ...ir.filters.map((f) => f.col), ...(ir.listCols || []), ...(ir.distCol ? [ir.distCol.name] : []), ...(ir.relation || []), ...(ir.rowext ? [ir.rowext.col] : [])]);
        const idle = colTags.filter((t) => t.payload.role === 'dimension' && text.slice(t.start, t.end) === t.payload.name && !used.has(t.payload.name) && !ir.measures.some((m) => (m.expr || '').includes(q(t.payload.name))));
        if (idle.length && ir.intent !== 'list') ir.assumptions.push(`'${[...new Set(idle.map((t) => t.payload.name))].join("', '")}'을(를) 묶음·조건에 쓰지 않고 해석함 — 그 항목별로 보려면 '○○별'이라고 물어보세요`);
      }
      // 동명이인 대비: 사람 이름 항목으로 묶였는데 같은 사람의 번호 항목이 따로 있으면 번호로 묶고 이름은 함께 보여 준다
      for (let i = 0; i < ir.groupBy.length; i++) {
        const g = ir.groupBy[i]; if (typeof g !== 'string') continue;
        const pid = idPair(g);
        if (pid && !ir.groupBy.includes(pid)) { ir.groupBy.splice(i, 0, pid); i++; ir.assumptions.push(`같은 이름(동명이인)을 한 사람으로 합치지 않도록 ${pid}${roK(pid)} 묶고 ${g}${eulK(g)} 함께 표시`); }
      }
      for (const t of lexTags) {
        const w = text.slice(t.start, t.end);
        const what = t.kind === 'col' ? `항목 '${t.payload.name}'` : t.kind === 'value' ? `조건 ${t.payload.col.name}='${t.payload.value}'` : t.kind === 'entity' ? '표의 행(1건)' : '사전 지표';
        ir.assumptions.push(`'${w}'을(를) ${what}(으)로 해석(담당자 승인 사전)`);
      }
      // 안전망: 질문에 '비율·비중'이 있는데 결과가 비율 계산이 아니면(그냥 합계·건수) 답하지 않는다
      if (/(비율|비중|구성비|점유율|퍼센트)/.test(text) && !ir.measures.some((m) => m.share || m.raw) && !(ir.outer && ir.outer.agg === 'RATIO') && !ir.having && !(ir.compare && ir.compare.kind === 'rate') && ir.intent !== 'list' && ir.intent !== 'distribution')
        return { ok: false, kind: 'unknown', table: tname, unknown: [text.match(/(비율|비중|구성비|점유율|퍼센트)/)[0]], reason: `'${text.match(/(비율|비중|구성비|점유율|퍼센트)/)[0]}'을 무엇에 대한 비율로 계산할지 정하지 못했습니다. 예: "부서별 건수 비중", "급여액이 35만 원 이상인 건의 비율"` };
      ir.grade = ir.linked.length || ir.assumptions.length ? 'estimated' : 'confirmed';
      return { ok: true, ir };
    }

    _unknown(text, tags, periodSpans) {
      const masked = text.split('');
      for (const t of tags) for (let i = t.start; i < t.end; i++) masked[i] = ' ';
      for (const [a, b] of periodSpans) for (let i = a; i < b; i++) masked[i] = ' ';
      const s = masked.join(''), out = []; let m; const rx = /[가-힣A-Za-z]{2,}/g;
      while ((m = rx.exec(s))) {
        const w = m[0], base = stripJosa(w);
        if (STOP.has(w) || STOP.has(base) || base.length < 2 && !/[A-Za-z]/.test(base)) continue;
        if (/^(해줘|해주세요|알려|보여|뽑아|나열|정리|계산|구해|확인|비교|정렬)/.test(w)) continue;
        if (/^(된|한|인|하는|했던|있는|되는|중인|들어온|접수된|처리된|판정|신청한)$/.test(base)) continue;
        const vm = w.match(/^([가-힣]{2,})(된|되는|됐던|되었던|하는|했던|받는|받은|받았던|한|했는|하신)$/);
        if (vm && !BENIGN_VERB.test(vm[1]) && !/^(한|했는|하신)$/.test(vm[2])) { out.push({ word: w, start: m.index, end: m.index + w.length }); continue; }
        if (vm && BENIGN_VERB.test(vm[1])) continue;   // '수강한'·'이용한'처럼 표의 사건을 뜻하는 동사
        if (PREDICATE.test(w) || FORMAL_NOUN.test(base) || /(는지|인지|던|었|았|였|예요|에요|해요|나요|까요|니까|는데|은데|려고|려면|ㄹ까|어요|아요|해줘|주세요|하고|해서|된|되는|받는|받은|하는|드는|든|나는)$/.test(w) || AGG_WORDS.some(([a]) => a === base)) continue;
        if (/^(top|TOP|Top|bottom)$/.test(w)) continue;
        out.push({ word: base, start: m.index, end: m.index + w.length });
      }
      return out;
    }

    /* 4-5. IR → SQL */
    compile(ir) {
      const FROM = ' FROM ' + q(ir.table), where = [];
      // 'YYYY-MM'(연월)만 든 날짜 열은 경계도 'YYYY-MM'으로 비교한다('2025-01' < '2025-01-01'이라 1월이 빠지는 것을 막음)
      const TT = this.tables[ir.table], ym = (col) => { const c = TT && TT.columns.find((x) => x.name === col); return !!(c && c.sample != null && /^\d{4}-\d{2}$/.test(String(c.sample).trim())); };
      const bd = (col, v) => (ym(col) ? String(v).slice(0, 7) : v);
      for (const f of ir.filters) {
        if (f.expr) where.push('(' + f.expr + ')');
        else if (f.op === 'RANGE') { if (f.start) where.push(`${q(f.col)} >= ${lit(bd(f.col, f.start))}`); if (f.end) where.push(`${q(f.col)} < ${lit(bd(f.col, f.end))}`); }
        else if (f.op === 'CMP') where.push(`${q(f.col)} ${f.cmp} ${f.value}`);
        else if (f.values.length === 1) where.push(`${q(f.col)} ${f.op === 'IN' ? '=' : '<>'} ${lit(f.values[0])}`);
        else where.push(`${q(f.col)} ${f.op} (${f.values.map(lit).join(', ')})`);
      }
      const W = (x = []) => { const a = [...where, ...x]; return a.length ? ' WHERE ' + a.join(' AND ') : ''; };
      if (ir.intent === 'schema' || ir.intent === 'profile') return this._compileOverview(ir);
      if (ir.intent === 'analysis') return `SELECT ${ir.selectCols.map(q).join(', ')}${FROM}${W()};`;
      if (ir.intent === 'list') return `SELECT DISTINCT ${ir.listCols.map(q).join(', ')}${FROM}${W()} ORDER BY 1 LIMIT ${this.maxRows};`;
      if (ir.intent === 'relation') { const [x, y] = ir.relation; return `SELECT ${q(x)}, ${q(y)}${FROM}${W([`${q(x)} IS NOT NULL`, `${q(y)} IS NOT NULL`])} LIMIT ${this.maxRows};`; }
      if (ir.intent === 'distribution') {
        const c = ir.distCol, v = q(c.name);
        if (c.role !== 'measure' || (c.distinct != null && c.distinct <= 15)) return `SELECT ${v} AS "구간", COUNT(*) AS "건수"${FROM}${W([`${v} IS NOT NULL`])} GROUP BY ${v} ORDER BY ${v};`;
        const w0 = W([`${v} IS NOT NULL`]);
        return `WITH s AS (SELECT MIN(${v}) AS mn, (MAX(${v}) - MIN(${v})) / 10.0 AS w${FROM}${w0}), b AS (SELECT CAST(IFNULL(MIN((${v} - s.mn) / NULLIF(s.w, 0), 9), 0) AS INTEGER) AS bin, s.mn, s.w${FROM}, s${w0}) SELECT printf('%.0f~%.0f', mn + bin * w, mn + (bin + 1) * w) AS "구간", COUNT(*) AS "건수" FROM b GROUP BY bin ORDER BY bin;`;
      }
      if (ir.rowext) { const { col, m, agg } = ir.rowext; return `SELECT ${q(col)}, ${q(m)}${FROM}${W([`${q(m)} = (SELECT ${agg}(${q(m)})${FROM}${W()})`])};`; }
      const base = (m) => (m.count ? 'COUNT(*)' : m.raw ? m.expr : `${m.agg}(${q(m.col)})`);
      const mexpr = (m) => (m.share ? `${base(m)} * 1.0 / SUM(${base(m)}) OVER ()` : base(m));
      const mname = (m) => (m.share ? '비중_' : '') + (m.count ? '건수' : m.raw ? m.label : `${{ SUM: '합계', AVG: '평균', MAX: '최대', MIN: '최소' }[m.agg]}_${m.col}`);
      if (ir.intent === 'compare') {
        const dc = ir.compare.col, m = ir.measures[0];
        const inP = ir.compare.yearCol ? (p) => `${q(ir.compare.yearCol)} = ${p.fullYear}` : (p) => `${q(dc)} >= ${lit(bd(dc, p.start))} AND ${q(dc)} < ${lit(bd(dc, p.end))}`;
        const part = (p) => (m.count ? `SUM(CASE WHEN ${inP(p)} THEN 1 ELSE 0 END)` : m.raw ? null : `SUM(CASE WHEN ${inP(p)} THEN ${q(m.col)} END)`);
        const a = part(ir.compare.base), b = part(ir.compare.target);
        if (!a) throw new Error('지표 비교는 아직 지원하지 않습니다');
        const expr = ir.compare.kind === 'rate' ? `(${b} - ${a}) * 1.0 / NULLIF(${a}, 0)` : `${b} - ${a}`;
        return `SELECT ${a} AS ${q(ir.compare.base.label)}, ${b} AS ${q(ir.compare.target.label)}, ${expr} AS ${q(ir.compare.kind === 'rate' ? '증감률' : '증감')}${FROM}${W()};`;
      }
      const sel = [], grp = [];
      const isSens = (g) => SENSITIVE_ID.test(g) || !!(this.tables[ir.table] && this.tables[ir.table].columns.find((x) => x.name === g && x.residentId));
      for (const g of ir.groupBy) { if (typeof g === 'string' && isSens(g)) { sel.push(`substr(CAST(${q(g)} AS TEXT), 1, 6) || '-*******' AS ${q(g + '(가림)')}`); grp.push(q(g)); } else if (typeof g === 'string') { sel.push(q(g)); grp.push(q(g)); } else { sel.push(`${g.expr} AS ${q(g.alias)}`); grp.push(String(sel.length)); } }
      for (const m of ir.measures) sel.push(`${mexpr(m)} AS ${q(mname(m))}`);
      if (ir.cum) for (const m of ir.measures) sel.push(`SUM(${base(m)}) OVER (ORDER BY ${ir.groupBy[0].expr}) AS ${q('누계_' + (m.count ? '건수' : m.col))}`);   // 기간 순서대로 쌓은 값
      let sql = 'SELECT ' + sel.join(', ') + FROM + W();
      if (grp.length) sql += ' GROUP BY ' + grp.join(', ');
      if (ir.outer && ir.outer.agg === 'RATIO' && grp.length && ir.having) return `SELECT AVG("n" ${ir.having.op} ${ir.having.value}) AS ${q(ir.outer.label)} FROM (SELECT ${grp.join(', ')}, COUNT(*) AS "n"${FROM}${W()} GROUP BY ${grp.join(', ')});`;   // 조건에 맞는 묶음(사람)의 비율   // 조건에 맞는 묶음(사람)의 비율
      if (ir.having && grp.length) sql += ` HAVING ${ir.having.expr} ${ir.having.op} ${ir.having.value}`;
      if (ir.outer && grp.length) {   // 2단계: 묶음별 값들을 다시 요약
        const m = ir.measures[0];
        return ir.outer.agg === 'COUNT' ? `SELECT COUNT(*) AS ${q(ir.outer.label)} FROM (${sql});` : `SELECT ${ir.outer.agg}(${q(mname(m))}) AS ${q(ir.outer.label)} FROM (${sql});`;
      }
      if (ir.order && grp.length) sql += ` ORDER BY ${ir.groupBy.length + 1} ${ir.order.dir}`;
      else if (ir.intent === 'trend') sql += ' ORDER BY 1';
      if (ir.limit) sql += ` LIMIT ${ir.limit}`;
      return sql + ';';
    }

    /* 4-6. 설명문 */
    explain(ir) {
      const p = [`[${ir.table}]`];
      const fs = ir.filters.map((f) => f.label || (f.op === 'RANGE' ? `${f.col} 기간` : f.op === 'CMP' ? `${f.col} ${f.cmp} ${f.value.toLocaleString()}` : `${f.col} ${f.op === 'IN' ? '=' : '≠'} ${f.values.join('/')}`));
      if (ir.having) fs.push('묶음 조건: ' + ir.having.label);
      if (fs.length) p.push('조건: ' + fs.join(', '));
      if (ir.compare) p.push(`비교: ${ir.compare.base.label} → ${ir.compare.target.label}`);
      if (ir.groupBy.length) p.push('묶음: ' + ir.groupBy.map((g) => (typeof g === 'string' ? g : g.alias)).join(', '));
      if (ir.intent === 'analysis') {
        const a = ir.analysis, NM = { describe: '기술통계(표준편차·중앙값·사분위)', outliers: '이상치(사분위범위 1.5배 기준)', corr: '상관분석(피어슨·스피어만)', groupdiff: '그룹 평균 차이 검정', chi2: '카이제곱 독립성 검정', regression: '선형 회귀분석(최소제곱)' };
        const v = a.fn === 'regression' ? `결과 ${a.y} ← 설명 ${a.x.join(', ')}` : a.fn === 'groupdiff' ? `${a.y} × 그룹 ${a.by}` : a.fn === 'chi2' ? a.cols.join(' × ') : a.fn === 'outliers' ? (a.col || a.cols.join(', ')) : a.cols.join(a.fn === 'corr' ? ' × ' : ', ') + (a.by ? ` (${a.by}별)` : '');
        p.push(`분석: ${NM[a.fn]} · ${v}`); return p.join(' · ');
      }
      if (ir.intent === 'schema') { p.push(`항목 목록: ${ir.cols.length}개`); return p.join(' · '); }
      if (ir.intent === 'profile' && ir.profileKind === 'nulls') { p.push(`빈 값(결측) 점검: 항목 ${ir.cols.length}개`); return p.join(' · '); }
      if (ir.intent === 'profile') { p.push(`기초 통계(${ir.profileKind === 'category' ? '범주' : '숫자'} 항목 ${ir.cols.length}개): ${ir.stats && ir.profileKind !== 'category' ? ir.stats.map((k) => ({ count: '건수', nulls: '빈 값', avg: '평균', min: '최소', max: '최대', sum: '합계' })[k]).join('·') : '건수·빈 값·고유값 수·최빈값'}`); return p.join(' · '); }
      if (ir.intent === 'relation') p.push('관계: ' + ir.relation.join(' × '));
      else if (ir.intent === 'distribution') p.push('분포: ' + ir.distCol.name);
      else if (ir.intent === 'list') p.push('목록: ' + ir.listCols.join(', '));
      else p.push('계산: ' + ir.measures.map((m) => (m.share ? '비중 ' : '') + (m.count ? '건수' : m.raw ? m.label : `${m.agg}(${m.col})`)).join(', '));
      if (ir.order) p.push(`정렬: ${ir.order.dir === 'DESC' ? '큰 순' : '작은 순'}${ir.limit ? ` ${ir.limit}개` : ''}`);
      return p.join(' · ');
    }

    /* 4-7. 데이터 경고 (실행 전) */
    preWarnings(ir) {
      const T = this.tables[ir.table], w = [];
      if (ir.warnings) w.push(...ir.warnings);
      const cover = (col, p) => {
        const c = T.columns.find((x) => x.name === col); if (!c || !c.minDate || !p.start || !p.end) return;
        const lastDay = new Date(new Date(p.end).getTime() - 864e5).toISOString().slice(0, 10);
        const n = /^\d{4}-\d{2}$/.test(String(c.minDate).trim()) ? 7 : 10, ps = p.start.slice(0, n), pe = lastDay.slice(0, n);   // 연월 열은 달 단위로 비교
        if (c.minDate.slice(0, n) > ps || c.maxDate.slice(0, n) < pe)
          w.push(`${p.label} 기간 중 데이터는 ${c.minDate.slice(0, n) > ps ? c.minDate.slice(0, n) : ps} ~ ${c.maxDate.slice(0, n) < pe ? c.maxDate.slice(0, n) : pe}만 있습니다. 기간 길이가 달라 합계·건수 비교가 왜곡될 수 있습니다.`);
      };
      if (ir.compare) { cover(ir.compare.col, ir.compare.base); cover(ir.compare.col, ir.compare.target); }
      for (const f of ir.filters) if (f.op === 'RANGE') cover(f.col, f);
      for (const m of ir.measures) if (m.col) { const c = T.columns.find((x) => x.name === m.col); if (c && c.nulls > 0) w.push(`${m.col}에 빈 값 ${c.nulls}건은 계산에서 빠졌습니다.`); }
      return w;
    }

    /* 4-8. 규칙 엔진 단독 */
    toSQL(question, opts = {}) {
      const r = this.parse(question, opts);
      if (!r.ok) return { ok: false, ...r };
      try { return { ok: true, sql: this.compile(r.ir), ir: r.ir, explanation: this.explain(r.ir), warnings: this.preWarnings(r.ir) }; }
      catch (e) { return { ok: false, kind: 'unknown', reason: e.message, table: r.ir.table }; }
    }

    /* 4-9. 전체 파이프라인: 규칙 해석 → 실행 → 데이터 경고·등급 부여
       hooks: { execute(sql) → {rows, columns} | throws } */
    async ask(question, opts = {}, hooks = {}) {
      const table = opts.table;
      const out = { question, table, stages: [] };
      const r = this.toSQL(question, { table });
      out.stages.push({ stage: '규칙', ok: r.ok, reason: r.reason });
      if (r.ok) {
        if (r.ir.analysis) out.analysis = r.ir.analysis;
        Object.assign(out, { engine: '규칙', intent: r.ir.intent, sql: r.sql, explanation: r.explanation, warnings: [...r.warnings], grade: r.ir.grade, notes: [...r.ir.notes, ...r.ir.assumptions.map((a) => '가정: ' + a)] });
      } else if (r.kind === 'policy') {
        return Object.assign(out, { grade: 'refused', reason: r.reason, engine: '규칙', notes: [] });
      } else {
        return Object.assign(out, { grade: 'refused', reason: r.reason, unknown: r.unknown, engine: '규칙', notes: [] });
      }
      if (out.analysis && hooks.analyze) {
        // 통계 분석: 서버의 미리 만든 함수가 계산한다. 조건(변수 유형·표본 수)이 안 맞으면 서버가 답변불가로 돌려준다
        try {
          const res = await hooks.analyze({ fn: out.analysis.fn, params: out.analysis, sql: out.sql });
          if (res.refused) return Object.assign(out, { grade: 'refused', reason: res.refused });
          out.result = { columns: res.columns, rows: res.rows };
          out.summary = res.summary || [];
          out.warnings.push(...(res.warnings || []));
        } catch (e) { out.grade = 'error'; out.error = String(e.message || e); }
        return out;
      }
      if (!hooks.execute) return out;
      try {
        const res = await hooks.execute(out.sql);
        out.result = res;
        const rows = res.rows || [];
        if (!rows.length) out.warnings.push('조건에 맞는 데이터가 0건입니다. 조건(값·기간)을 확인하세요.');
        if (rows.some((r) => Object.values(r).some((v) => v === null))) out.warnings.push('결과에 빈 값(NULL)이 있습니다. 해당 항목은 데이터가 없거나 값이 비어 있습니다.');
        if (res.columns && res.columns.some((c) => PII_COL.test(c))) out.warnings.push('결과에 개인정보로 보이는 항목이 있습니다. 외부 공유 전 마스킹하세요.');
      } catch (e) {
        out.grade = 'error'; out.error = String(e.message || e);
      }
      return out;
    }
  }

  KoSQL.GRADES = {
    confirmed: { icon: '✅', label: '확정', desc: '모든 단어를 데이터와 규칙으로 해석했습니다.' },
    estimated: { icon: '🟡', label: '추정', desc: '일부를 사전이나 가정으로 해석했습니다. 해석 내용을 확인하세요.' },
    error: { icon: '❌', label: 'SQL 오류', desc: 'SQL 실행에 실패했습니다. 결과가 없습니다.' },
    refused: { icon: '⛔', label: '답변 불가', desc: '정확히 답할 수 없어 답하지 않았습니다.' },
  };

  /* ───────── 5. 행 배열 → 프로파일 ───────── */
  KoSQL.profileFromRows = function (table, rows, { maxValues = 300 } = {}) {
    const names = rows.length ? Object.keys(rows[0]) : [];
    return { table, columns: names.map((name) => {
      const all = rows.map((r) => r[name]), vals = all.filter((v) => v !== null && v !== undefined && v !== '');
      const num = vals.length > 0 && vals.every((v) => typeof v === 'number' || /^-?\d+(\.\d+)?$/.test(String(v).trim()));
      const set = new Set(vals.map(String)), nums = num ? vals.map(Number) : [];
      const sorted = !num ? [...set].sort() : null;
      return { name, type: num ? 'number' : 'text', distinct: set.size, nulls: all.length - vals.length,
        min: num ? Math.min(...nums) : null, max: num ? Math.max(...nums) : null, sample: vals[0],
        minDate: sorted ? sorted[0] : null, maxDate: sorted ? sorted[sorted.length - 1] : null,
        values: !num && set.size <= maxValues ? [...set] : null };
    }) };
  };
  KoSQL.version = '0.2.0';
  return KoSQL;
});
