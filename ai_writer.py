# -*- coding: utf-8 -*-
"""
ai_writer.py
-------------
스크랩된 원본 뉴스 1건을 받아서, 선택된 AI 모델(Anthropic Claude 또는 Google Gemini)에게
"질문 한 번"으로 아래 내용을 모두 요청한다.
  1) 선택한 노출전략(SEO / 홈판 / GEO)에 최적화된 블로그 기사(제목/본문)
  2) 본문 내용에 맞는 해시태그 30개
  3) 홈판 클릭을 유도하는 썸네일 이미지 프롬프트(선택한 이미지 스타일 반영)

결과는 JSON으로 받아 파싱한 뒤, 뉴스는 rewritten_news 폴더에,
이미지 프롬프트는 image_prompts 폴더에 각각 저장한다.
"""

import os
import re
import json
import time
import requests
import sys

if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REWRITTEN_DIR = os.path.join(BASE_DIR, "data", "rewritten_news")
IMAGE_PROMPT_DIR = os.path.join(BASE_DIR, "data", "image_prompts")

# API URLs
ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"

# 모델명 매핑 (UI용 이름 -> 실제 API 모델 ID)
MODEL_MAPPING = {
    "Gemini 3 Flash preview": "gemini-3-flash-preview",
    "Gemini 2.5 Flash": "gemini-2.5-flash",
    "Gemini 2.5 Flash Lite": "gemini-2.5-flash-lite",
    "Gemini 3.1 Flash Lite": "gemini-3.1-flash-lite",
    "Gemini 3.5 Flash Lite": "gemini-3.5-flash-lite",
    "Gemini 3.8 Flash": "gemini-3.8-flash",
}

STYLE_GUIDE = {
    "블로그": (
        "친근한 1인칭 구어체, 짧은 문단(2~3문장), 독자와 대화하듯 공감과 의견을 섞은 블로그 말투. "
        "'숫자를 보면', '눈에 띄는 건', '이런 분들 많으시죠?' 같은 표현으로 홈판 체류를 유도"
    ),
    "정보성": (
        "객관적 사실 전달 중심, 항목별 정리, 초보자도 이해하기 쉬운 정보성 말투. "
        "첫 문단에서 핵심 결론·수치를 바로 제시하고, 단계별·FAQ형 소제목으로 스크롤 유도"
    ),
    "전문성": (
        "경제/산업 전문 기자 톤, 데이터·수치·배경 분석을 포함한 전문적이고 분석적인 말투. "
        "트렌드 분석형 홈판 콘텐츠처럼 '전문가가 본 진짜 이유', '대부분이 놓치는 포인트' 관점 제시"
    ),
}

# 네이버 홈판(홈피드) 노출 최적화 가이드 (2025~2026 AI 추천·D.I.A 품질 기준 반영)
HOMEPAN_EXPOSURE_GUIDE = """
[네이버 홈판 노출 핵심 원칙]
홈판은 검색이 아닌 AI 개인화 추천 피드입니다. 사용자가 스크롤만 해도 노출되며,
초기 1~3초 체류·클릭·완독률이 2차 확산을 결정합니다. 100% 모바일 가독성을 전제로 작성하세요.

[제목 공식 — 검색용 키워드 나열 금지, 홈판용 호기심 제목]
- ❌ "코스피 하락 원인 분석"  →  ✅ "코스피 6% 폭락, 개미들이 놓친 3가지 신호"
- ❌ "대출 규제 총량제 설명"  →  ✅ "대출에도 유통기한? 내 집 마련 실수요자만 울리는 이유"
- 아래 공식 중 1~2개를 자연스럽게 조합:
  · 숫자+베네핏: "30대가 꼭 알아야 할 ○○ 5가지"
  · 호기심 갭: "○○ 업계가 말 안 해주는 진짜 이유"
  · 대비·반전: "전문가는 A라지만, 실제 데이터는 B"
  · 시의성: "2026년 ○○, 지금부터 달라집니다"
- 25~40자 내외, 문장형 제목. 허위·과장·낚시는 금지, 사실 기반 유지.

[첫 문단 — 3초 안에 이탈 방지 (가장 중요)]
- 서론·인사·배경 설명 없이 바로 시작.
- ① 독자 고민/궁금증 한 줄 ② 핵심 결론·충격 포인트·구체 수치 ③ "이 글에서 ○○을 정리합니다" 예고.
- 예: "코스피가 하루 만에 6% 빠졌습니다. 겉으론 중동 리스크지만, 실제로는 ○○이 더 큰 변수였습니다."

[본문 구조 — 체류시간·완독률 최적화]
- 분량: 1000~1500자 (너무 짧으면 체류 부족, 너무 길면 이탈).
- 문단: 2~3문장씩 짧게. 한 문단 80자 이내 권장.
- 소제목(##): 4~6개. 3~4문단마다 배치해 스크롤 리듬 유지.
- 소제목도 호기심형으로: "## 왜 지금인가?", "## 대부분이 놓치는 ○○", "## 앞으로 어떻게 될까?"
- 콘텐츠 유형 (뉴스 주제에 맞게 1~2개 혼합):
  · 트렌드 분석형: 이슈에 대한 독자적 견해, 데이터·수치 인용
  · 실용 정보형: "지금 당장 확인할 것", "이렇게 대비하세요" actionable 조언
  · 공감형: 기사 내용이 독자의 생활에 어떤 영향을 주는지 짚기 (글쓴이의 경험담은 쓰지 않음)
- 마지막 ## 소제목: "## 정리" 또는 "## 핵심만 요약" — 3~5줄 bullet로 핵심 정리 (AI 브리핑 인용 유리).
- FAQ 1~2개를 본문에 자연스럽게 포함 (예: "## ○○, 정말 ○○일까?" 형태).

[후킹 문구 — 클릭·스크롤 유도]
- 첫 문단·소제목·중간 전환에 아래 패턴을 자연스럽게 2~3회 사용:
  · "대부분이 모르는", "아직도 ○○만 보고 있다면", "진짜 변수는 따로 있다"
  · "숫자로 보면", "현장 반응은", "업계 내부에서는"
- 과장·낚시는 금지. 사실 기반 긴장감·호기심만 사용.

[피해야 할 것]
- 키워드만 나열한 딱딱한 SEO 제목·첫 문단
- "안녕하세요", "오늘은 ~에 대해 알아보겠습니다" 같은 늘어지는 서론
- AI 티 나는 반복 문장, 추상적 설명만 나열
- 원문 그대로 재구성한 듯한 표절 느낌
"""

SEO_EXPOSURE_GUIDE = """
[SEO 노출 핵심 원칙 — 네이버·구글 검색 상위 노출]
검색엔진은 '검색 의도 충족'과 '구조화된 정보'를 우선합니다.
제목·첫 문단·소제목·FAQ에 핵심 키워드를 자연스럽게 배치하고, 스니펫(검색 미리보기)에 잡히도록 작성하세요.

[키워드 전략]
- 핵심 키워드 1개(메인) + 연관 키워드 3~5개(서브)를 본문 전체에 분산.
- 메인 키워드: 제목 앞 15자 이내, 첫 문단 1~2회, H2 소제목 2회 이상.
- 롱테일 키워드: "○○ 방법", "○○ 원인", "○○ 영향", "○○ 대응" 형태를 FAQ·소제목에 활용.
- 키워드 나열·과밀 반복(스터핑) 금지. 문맥 속 자연스러운 문장으로만 사용.

[제목 공식 — 검색 클릭률(CTR) 최적화]
- 25~35자 권장. 메인 키워드를 앞쪽에 배치.
- 패턴 예시:
  · "○○ 뜻과 원인, ○○ 대응 방법 총정리"
  · "2026 ○○ 최신 동향 — ○○이 바뀌는 3가지"
  · "○○ vs ○○ 차이, ○○ 선택 기준"
- 숫자·연도·구체 명사를 포함해 검색 의도와 일치시키기.

[첫 문단 — Featured Snippet(직접 답변) 최적화]
- 첫 2~3문장 안에 검색 질문에 대한 '직접 답'을 제시 (정의·결론·핵심 수치).
- 형식: "○○(주제)은/는 ~이다. (핵심 사실 1~2문장). 이 글에서는 ○○의 원인·영향·대응을 정리합니다."
- 150자 내외로 요약 가능한 밀도 높은 서두 작성.

[본문 구조 — 검색 크롤러·사용자 모두 만족]
- 분량: 1200~1800자 (정보 깊이 + 키워드 커버리지).
- 소제목(##): 5~7개. 질문형·키워드형 혼합:
  · "## ○○이란? (정의와 배경)"
  · "## ○○의 원인과 배경"
  · "## ○○이 미치는 영향"
  · "## ○○ 대응·활용 방법"
  · "## 자주 묻는 질문(FAQ)"
  · "## 핵심 정리"
- 각 섹션 첫 문장에 해당 섹션 키워드를 포함.
- 번호 목록(1. 2. 3.)·불릿(-)을 적극 활용해 스캔 가능성 향상.
- FAQ 2~3개: "## ○○, ○○일까?" 형태로 검색어와 동일한 질문 문장 사용.

[신뢰·품질(E-E-A-T) 신호]
- 날짜·수치·기관명·인물명을 구체적으로 명시.
- "○○ 보도에 따르면", "2026년 ○월 기준" 등 출처·시점 표기.
- 추측과 사실을 구분해 서술.

[해시태그 — 검색 키워드 정렬]
- 30개 중 15개 이상을 실제 검색 가능한 키워드·연관어로 구성 (#뉴스, #이슈 같은 범용 태그만 쓰지 말 것).

[피해야 할 것]
- 홈판용 낚시·과장 제목 (검색 의도와 불일치 시 이탈·순위 하락)
- 키워드 없는 추상적 소제목 ("배경", "전망"만 단독 사용)
- 첫 문단에 결론 없이 배경 설명만 길게 나열
"""

GEO_EXPOSURE_GUIDE = """
[GEO 노출 핵심 원칙 — ChatGPT·Perplexity·Gemini·Copilot 등 AI 인용 최적화]
생성형 AI는 '인용하기 쉬운' 콘텐츠를 선호합니다.
한 문장=한 사실, 명확한 주어·수치·출처, 구조화된 요약이 AI 답변에 그대로 인용될 확률을 높입니다.

[AI 인용 친화 작성 원칙]
- 모호한 대명사(그, 이, 해당) 최소화. 매 문장에 주어·대상을 명시.
- "~것으로 보인다"보다 "~했다", "~이다" 등 사실 진술형 우선.
- 수치·날짜·기관명·인물명을 문장마다 구체적으로 포함.
- 한 문장에 하나의 인용 가능한 팩트만 담기 (AI가 잘라 인용하기 쉬움).

[제목 — AI가 주제를 정확히 파악하도록]
- 30~45자. "주제 + 핵심 사실/수치" 형식.
- 예: "2026년 코스피 6% 급락, 중동 리스크와 외국인 매도가 겹친 배경"
- 클릭 유도형 낚시보다 사실·주제 명확성 우선.

[첫 문단 — AI 요약 블록]
- 첫 3~4문장이 소제목 없이도 독립 요약으로 작동하게 작성.
- 요약 소제목("## 핵심 요약")은 본문 맨 끝에만 두고, 3~5개 불릿으로 팩트 나열:
  · "○○은 2026년 ○월 ○일 ~했다."
  · "주요 원인은 A, B, C이다."
  · "○○ 기관/언론은 ~라고 보도했다."

[본문 구조 — 인용 밀도·구조화]
- 분량: 1000~1400자. 팩트 밀도 높게, 수식어·감탄 최소화.
- 소제목(##): 4~6개. 정의·원인·영향·전망·FAQ·요약 순서:
  · "## ○○이란?"
  · "## ○○의 핵심 사실"
  · "## ○○이/가 미치는 영향"
  · "## 전문가·언론은 어떻게 보나"
  · "## 자주 묻는 질문"
  · "## 핵심 요약"
- FAQ 2~3개: 반드시 "Q. ... / A. ..." 형식으로 명시 (AI 추출 최적).
- 비교·인과 관계는 "~ 때문에 ~했다", "A는 B보다 ~하다"처럼 명확한 논리 연결.

[인용 유도 문장 패턴]
- "○○에 따르면, ~이다."
- "2026년 ○월 ○일 기준, ~이다."
- "핵심은 세 가지다. 첫째, ~. 둘째, ~. 셋째, ~."
- "한 줄로 정리하면, ~이다."

[해시태그 — 엔티티·주제 태그]
- 인물·기관·이슈·분야 키워드를 #태그로 30개 (AI 주제 분류에 도움).

[피해야 할 것]
- 감정 과장, "충격", "경악" 등 주관적 수식만 있는 문장
- 출처·시점 없는 단정 ("업계 전망은 ~") — 가능하면 "○○ 보도/발표 기준"
- 긴 수사적 문단 (AI가 핵심 팩트 추출 어려움)
"""

EXPOSURE_STRATEGY_GUIDE = {
    "SEO": SEO_EXPOSURE_GUIDE,
    "홈판": HOMEPAN_EXPOSURE_GUIDE,
    "GEO": GEO_EXPOSURE_GUIDE,
}

EXPOSURE_STRATEGY_ROLE = {
    "SEO": "20년차 SEO 콘텐츠 전략가이자 네이버·구글 검색 노출 전문 에디터",
    "홈판": "20년차 경제 전문 기자이자 네이버 홈판(홈피드) 노출 최적화 전문 에디터",
    "GEO": "생성형 AI(GEO) 인용 최적화 전문 에디터이자 팩트 기반 콘텐츠 아키텍트",
}

EXPOSURE_STRATEGY_GOAL = {
    "SEO": "네이버·구글 검색 결과 상위 노출과 스니펫(직접 답변) 획득에 최적화된",
    "홈판": "네이버 홈판(홈피드) AI 추천·체류·완독에 최적화된",
    "GEO": "ChatGPT·Perplexity·Gemini 등 AI 답변에 인용·참조되기 쉬운",
}

EXPOSURE_STRATEGY_TITLE_RULE = {
    "SEO": "위 [제목 공식]을 따른 검색 의도·키워드 최적화 제목 (메인 키워드 앞쪽 배치)",
    "홈판": "위 [제목 공식]을 따른 홈판용 호기심 제목 (검색 키워드 나열형 금지)",
    "GEO": "위 [제목 공식]을 따른 AI가 주제·사실을 정확히 파악할 수 있는 명확한 제목",
}

EXPOSURE_STRATEGY_BODY_RULE = {
    "SEO": "위 [첫 문단]·[본문 구조]·[FAQ] 가이드를 반드시 준수. 소제목(##) 5~7개 포함.",
    "홈판": "위 [첫 문단]·[본문 구조]·[후킹 문구] 가이드를 반드시 준수. 소제목(##) 4~6개 포함.",
    "GEO": "위 [첫 문단]·[본문 구조]·[FAQ Q/A 형식] 가이드를 반드시 준수. 소제목(##) 4~6개 포함.",
}

# 글 전체에 적용: 글쓴이의 경험담을 지어내지 않는다 (AI에게는 겪은 일이 없으므로 모두 거짓이 된다)
NO_FAKE_EXPERIENCE_RULE = """
[지어낸 경험담 금지 — 제목·본문·의견 문단 모두에 적용, 다른 지침보다 우선]
글쓴이의 실제 경험은 주어지지 않았습니다. 따라서 글쓴이가 겪은 일은 하나도 쓰지 않습니다.
- 금지: 글쓴이의 생활·과거·기억·가족·지인·동료·직장·소비·투자를 끌어오는 문장, 앞으로 하겠다는 개인 다짐.
  ❌ "저도 예전에 비슷한 일을 겪었어요" ❌ "제 지인도 대출 때문에 고민하더라고요"
  ❌ "퇴근길에 이 소식을 보고 놀랐어요" ❌ "직접 써 보니 다르더라고요" ❌ "저도 오늘부터 가계부를 써 보려고요"
- 허용: 원본 뉴스의 수치·사실에 근거한 의견과, 그 내용을 읽고 느낀 점.
  ✅ "연체율 1.16%라는 수치를 보면 부담이 꽤 커 보입니다" ✅ "80%나 늘었다는 대목은 안타깝습니다"
- 의견인 척 경험을 섞지 않습니다. "~했던 기억이 나서 더 와닿습니다"도 경험담입니다.
- 원본 뉴스에 나온 인물의 경험은 누구의 말인지 밝히고 전합니다. 글쓴이의 일처럼 쓰지 않습니다.
"""

# 모든 노출전략 공통: 본문 끝의 요약 소제목 바로 위에 넣는 의견 문단.
# AI는 문단을 따로 돌려주고, 프로그램(_insert_opinion)이 요약 소제목 바로 위에 넣는다.
OPINION_MIN_LINES = 4
OPINION_MAX_LINES = 7
OPINION_DEFAULT_HEADING = "이 소식을 어떻게 볼까"

# 의견 문단에 섞여 온 경험담을 찾는 표현 (_drop_fake_experience가 그 줄을 뺀다)
FAKE_EXPERIENCE_RE = re.compile(
    r"(?<![가-힣])(?:저희|제|내|우리)\s?(?:집|가족|부모님|아이|남편|아내|친구|지인|동료|회사|직장|주변|통장|월급|경험|경우)"
    r"|(?<![가-힣])주변\s?(?:지인|친구|동료|사람|분)"
    r"|(?<![가-힣])(?:저도|저는|저 역시|제가|나도|나는|내가)\s[^.!?]*"
    r"(?:적이 있|적 있|기억|예전|작년|지난|얼마 전|며칠 전|겪|[았었했]었|려고|보려|봐야겠|해야겠|다짐|퇴근|출근)"
    r"|직접 (?:겪|써|해|가|먹|사용해)\s?(?:보|봤|봐)|겪어\s?(?:보|봤|봐)|퇴근길|출근길"
)

OPINION_GUIDE = f"""
[의견 문단 — opinion_heading, opinion_lines (모든 노출전략 공통, 필수)]
위 본문의 내용을 읽고 든 의견과 느낀 점을 씁니다. 이 문단은 본문 끝의 요약 소제목 바로 위에 들어갑니다.
- opinion_lines: {OPINION_MIN_LINES}~{OPINION_MAX_LINES}줄. 배열 원소 하나가 한 줄이며, 한 줄은 1~2문장(40~90자).
- 본문의 구체적인 사실(수치·정책·사건·인물)을 2개 이상 짚고, 의견마다 근거가 된 사실이 드러나게 씁니다.
- 흐름: 가장 눈에 띄는 사실 → 그것이 뜻하는 바 → 아쉽거나 더 지켜볼 점 → 독자가 확인해 볼 점.
- 위 [지어낸 경험담 금지]를 반드시 지킵니다. 쓸 의견이 모자라면 줄 수를 줄이고, 경험담으로 채우지 않습니다.
- 본문에 없는 새로운 수치·사실을 만들지 않습니다. 기자·전문가·업계 관계자인 척하지 않습니다.
- 말투: "~해 보여요", "~인 것 같아요", "~가 눈에 띄네요" 같은 자연스러운 블로그 구어체.
  문체 설정이 정보성·전문성이거나 노출전략이 GEO여도 이 문단은 구어체로 씁니다.
- "결론적으로", "이처럼", "~하는 것이 중요합니다" 같은 AI 티 나는 상투어를 반복하지 않습니다.
- opinion_heading: 이 문단의 소제목 (## 없이 8~20자). 예: "숫자로 보면 더 무거운 이유", "눈여겨볼 대목은 따로 있다"
- body_markdown에는 이 문단을 넣지 않습니다. 대신 body_markdown의 마지막 소제목은 반드시 요약 소제목
  (홈판: "## 핵심만 요약", SEO: "## 핵심 정리", GEO: "## 핵심 요약")이어야 합니다.
"""

# 본문 끝의 요약 소제목을 찾을 때 쓰는 낱말
SUMMARY_HEADING_WORDS = ("요약", "정리")

# 하위 호환
NAVER_HOMEPAN_GUIDE = HOMEPAN_EXPOSURE_GUIDE

IMAGE_STYLE_GUIDE = {
    "실사": (
        "photorealistic editorial photography, shot on full-frame DSLR, 35mm lens, "
        "natural soft daylight, shallow depth of field, realistic skin texture, "
        "clean modern Korean urban environment"
    ),
    "차비": (
        "stylized flat illustration, clean chabi-style vector art, bold simple shapes, "
        "limited color palette (3-4 colors max), smooth gradients, modern infographic feel, "
        "no photorealism"
    ),
    "영화": (
        "cinematic wide-angle movie still, dramatic rim lighting, deep shadows, "
        "anamorphic lens flare, film grain, moody color grading, epic composition"
    ),
    "스틱맨": (
        "minimalist stick figure illustration, simple black line art on plain white background, "
        "doodle/whiteboard sketch style, no shading, no color except one small accent color, "
        "exaggerated body language, clear symbolic props (chart, coin, house icon)"
    ),
    "동양로맨스 2D": (
        "2D Korean webtoon illustration, soft pastel colors, delicate clean line art, "
        "expressive character poses, warm emotional atmosphere, not photorealistic"
    ),
}

# 글 하나에 만드는 AI 이미지 수. 본문 위쪽부터 이 수만큼의 소제목 바로 아래에 하나씩 넣는다.
IMAGE_COUNT = 3

# 썸네일 이미지 프롬프트 작성 가이드 (영어 프롬pt, FLUX/SDXL 최적화)
IMAGE_PROMPT_GUIDE = """
[이미지 프롬프트 작성 규칙 — image_prompts 필드의 각 프롬프트]
프롬프트마다 영어로 80~150단어, 아래 8요소를 반드시 모두 포함해 한 장면으로 구체적으로 묘사하세요.

1. 주제(Subject): 기사 핵심을 상징하는 단 하나의 명확한 피사체 (사람·사물·장면)
2. 행동(Action): 피사체가 무엇을 하고 있는지 (looking at, holding, pointing, walking toward...)
3. 배경(Setting): 구체적 장소 (Korean apartment living room, Seoul stock exchange hall, office desk...)
4. 구도(Composition): 16:9 wide thumbnail, single focal point, rule of thirds, generous negative space
5. 조명(Lighting): soft morning light / dramatic side light / warm golden hour 등
6. 분위기(Mood): tense, hopeful, shocking, calm, urgent 등 기사 톤과 일치
7. 색감(Color): dominant colors 2~3개 명시 (deep blue and gold, red accent on white...)
8. 스타일(Style): 사용자가 선택한 이미지 스타일 키워드를 그대로 반영

[절대 금지 — 최우선]
- 이미지 안에 어떤 텍스트도 넣지 마세요. NO TEXT AT ALL.
- 금지: letters, words, numbers, captions, titles, headlines, subtitles, labels, signs, banners,
  watermarks, logos, speech bubbles with writing, chart axis labels, UI text, Korean/English/Chinese characters
- 프롬프트에 "text saying", "with title", "headline", "sign that reads" 같은 표현 사용 금지
- 실존 유명인·정치인·연예인·브랜드 로고·상표 실물 묘사 금지

[특정 인물이 중심인 기사 — 얼굴 없는 상징 장면]
- 기사가 이름이 나오는 실존 인물(연예인·가수·배우·운동선수·정치인·기업인·일반인 등)을 중심으로 다루면
  이미지 3장 모두 사람 없이, 그 사람의 직업과 해당 소제목 내용을 나타내는 장소·소품으로 묘사하세요.
- 이 규칙은 아래 [사람이 나올 때]와 이미지 스타일의 인물 표현보다 우선합니다.
- 프롬프트에 인물 이름(한글·영문)·별명·그룹명·팀명을 쓰지 말고, 얼굴·헤어스타일·체형 등 외모를 묘사하지 마세요.
  "looks like", "resembling", "lookalike" 같은 닮은꼴 표현도 금지. 등번호·팀 로고·구단 엠블럼도 금지.
- 피사체(Subject)는 사물로, 행동(Action)은 사물의 상태나 움직임(빛, 바람, 놓인 모습)으로 쓰세요.
- 멀리 흐릿하게 보이는 관중처럼 누구인지 알 수 없는 군중은 배경으로 써도 됩니다.
- 사건·사고·질병·사망·논란 기사는 사건 장면을 재현하지 말고, 차분하고 중립적인 사물·풍경으로 쓰세요.
- 장면 예시 (그대로 베끼지 말고 기사 내용에 맞게 구체화):
  · 축구 선수: a soccer ball and worn cleats on wet grass under stadium floodlights
  · 야구 선수: a wooden bat and a plain helmet resting near home plate at sunset
  · 가수: a microphone on a stand in a spotlight, blurred sea of glowing light sticks
  · 배우: an empty director's chair beside a film camera on a quiet movie set
  · 정치인·기업인: an empty podium with microphones, or an empty chair at a long conference table
- 프롬프트에 "no people, no faces"를 넣으세요 (흐릿한 군중을 배경으로 쓸 때는 "no recognizable faces").

[사람이 나올 때 — 특정 인물 기사가 아닐 때만]
- 반드시 Korean person/people, East Asian features
- 얼굴은 medium shot 이하, 표정과 몸짓으로 감정 전달 (텍스트 대신)

[좋은 예]
"A Korean man in his 30s sitting at a kitchen table, staring at a laptop screen showing only abstract green and red candlestick shapes without any labels, worried expression, hands clasped together. Minimalist stick figure style, black lines on white background, one red accent on the chart. Wide 16:9 composition, empty white space on left third. Absolutely no text, no letters, no numbers anywhere in the image."

[나쁜 예 — 금지]
"A thumbnail with the title 'Stock Market Crash' in bold Korean text" (텍스트 요청)
"A news banner showing headlines" (텍스트·배너)
"Infographic with labeled chart" (라벨·텍스트)
"""


def _build_prompt(article: dict, blog_style: str, image_style: str,
                  exposure_strategy: str = "홈판") -> str:
    strategy = exposure_strategy if exposure_strategy in EXPOSURE_STRATEGY_GUIDE else "홈판"
    strategy_guide = EXPOSURE_STRATEGY_GUIDE[strategy]
    role = EXPOSURE_STRATEGY_ROLE[strategy]
    goal = EXPOSURE_STRATEGY_GOAL[strategy]
    title_rule = EXPOSURE_STRATEGY_TITLE_RULE[strategy]
    body_rule = EXPOSURE_STRATEGY_BODY_RULE[strategy]
    style_desc = STYLE_GUIDE.get(blog_style, STYLE_GUIDE["정보성"])
    img_style_desc = IMAGE_STYLE_GUIDE.get(image_style, IMAGE_STYLE_GUIDE["실사"])

    prompt = f"""당신은 {role}입니다.
아래 원본 뉴스를 참고하여 표절이 아닌 새로운 관점과 표현으로 재구성한
{goal} 블로그용 기사를 작성해주세요.

{strategy_guide}

[원본 뉴스]
제목: {article.get('title','')}
언론사: {article.get('press','')}
본문:
{article.get('body','')[:8000]}

[작성 조건]
1. 문체: {style_desc}
2. 제목: {title_rule}
3. 본문: {body_rule}
4. 해시태그: 본문 주제 + 트렌드·관심사 키워드를 섞어 정확히 30개 (모두 # 으로 시작, 중복 없이)
5. 이미지 프롬프트(image_prompts): 정확히 {IMAGE_COUNT}개. 이미지는 본문 위쪽부터 {IMAGE_COUNT}개 소제목 바로 아래에 하나씩 들어갑니다.
   - 1번째 프롬프트는 본문의 1번째 ## 소제목 내용, 2번째는 2번째 소제목, 3번째는 3번째 소제목 내용에 맞는 장면으로 쓰세요.
   - 각 소제목 아래 문단의 핵심을 보여 주는 서로 다른 장면이어야 합니다 (같은 장면·구도를 되풀이하지 마세요).
   - 세 이미지 모두 같은 이미지 스타일과 비슷한 색감으로 통일하세요.
{IMAGE_PROMPT_GUIDE}
   - 선택된 이미지 스타일: {img_style_desc}
   - 각 프롬프트 마지막에 반드시 포함: "Absolutely no text, no letters, no numbers, no captions, no watermarks, no logos, no signs with writing anywhere in the image."
6. 의견 문단: 아래 가이드를 반드시 준수.
{NO_FAKE_EXPERIENCE_RULE}{OPINION_GUIDE}

[출력 형식]
다른 설명 없이 아래 JSON 형식으로만 응답하세요.
{{
  "title": "새 제목",
  "body_markdown": "마크다운 형식의 본문 (마지막 소제목은 요약 소제목)",
  "opinion_heading": "의견 문단 소제목",
  "opinion_lines": ["사실에 근거한 의견 1줄", "... 총 {OPINION_MIN_LINES}~{OPINION_MAX_LINES}줄"],
  "hashtags": ["#태그1", "#태그2", "... 총 30개"],
  "image_prompts": ["1번째 소제목에 맞는 영어 프롬프트", "2번째 소제목에 맞는 영어 프롬프트", "3번째 소제목에 맞는 영어 프롬프트"]
}}
"""
    return prompt


def _extract_json(text: str) -> dict:
    """모델이 코드블록(```json ... ```)으로 감싸서 응답해도 안전하게 JSON을 추출."""
    try:
        cleaned = text.strip()
        # 코드 블록 제거
        cleaned = re.sub(r"^```(?:json)?", "", cleaned, flags=re.MULTILINE).strip()
        cleaned = re.sub(r"```$", "", cleaned, flags=re.MULTILINE).strip()
        
        # JSON 부분만 찾기 (가장 바깥쪽 { })
        match = re.search(r'\{.*\}', cleaned, re.DOTALL)
        if match:
            cleaned = match.group(0)
            
        return json.loads(cleaned)
    except Exception as e:
        # JSON 추출 실패 시 원본 응답 일부를 로그로 남겨 원인 파악에 활용
        print(f"[JSON 파싱 실패] {e} / 원본 응답 앞부분: {text[:500]}")
        return {}


def _call_anthropic(prompt: str, api_key: str, model: str, log=print) -> dict:
    headers = {
        "x-api-key": api_key,
        "anthropic-version": ANTHROPIC_VERSION,
        "content-type": "application/json",
    }
    payload = {
        "model": model,
        "max_tokens": 6000,  # 의견 문단(최대 13줄)이 늘어난 만큼 여유
        "messages": [{"role": "user", "content": prompt}],
    }
    resp = requests.post(ANTHROPIC_API_URL, headers=headers, json=payload, timeout=60)
    resp.raise_for_status()
    data = resp.json()
    text_parts = [b["text"] for b in data.get("content", []) if b.get("type") == "text"]
    return _extract_json("\n".join(text_parts))


# 서버 과부하·일시 장애로 보고 재시도/다른 모델 전환을 시도할 HTTP 상태 코드
GEMINI_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
# 선택한 모델이 과부하일 때 차례로 시도할 대체 모델
# (gemini-2.5 계열은 신규 사용자에게 제공 중단되어 404가 나므로 뺐다)
GEMINI_FALLBACK_MODELS = ["gemini-3.8-flash", "gemini-3.5-flash-lite",
                          "gemini-3-flash-preview", "gemini-3.1-flash-lite"]
# 모델이 없거나 이 계정에서 쓸 수 없을 때 → 같은 모델 재시도 없이 다음 모델로
GEMINI_UNAVAILABLE_MODEL_STATUS = {404}
# 같은 모델로 다시 시도하기 전 대기 시간(초)
GEMINI_RETRY_WAITS = [5, 15]


class GeminiAPIError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"Gemini API 오류 {status}: {message}")
        self.status = status


def _gemini_error_message(resp) -> str:
    try:
        return resp.json()["error"]["message"]
    except Exception:
        return resp.text[:200]


def _call_gemini(prompt: str, api_key: str, model_name: str, log=print,
                 model_id: str = None) -> dict:
    # 모델명 변환
    real_model_id = model_id or MODEL_MAPPING.get(model_name, "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{real_model_id}:generateContent"

    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }
    payload = {
        "contents": [{
            "parts": [{"text": prompt}]
        }],
        "generationConfig": {
            "temperature": 0.7,
            "maxOutputTokens": 16000,
            "responseMimeType": "application/json",  # JSON 응답 강제
        }
    }

    resp = requests.post(url, headers=headers, json=payload, timeout=60)
    if not resp.ok:
        raise GeminiAPIError(resp.status_code, _gemini_error_message(resp))
    data = resp.json()
    
    try:
        text = data['candidates'][0]['content']['parts'][0]['text']
        return _extract_json(text)
    except (KeyError, IndexError):
        raise ValueError("Gemini API 응답 형식이 올바르지 않습니다.")


def generate_new_article(article: dict, api_key: str, model: str,
                          blog_style: str, image_style: str,
                          exposure_strategy: str = "홈판",
                          log=print, max_retries: int = 2) -> dict:
    """
    선택된 모델에 따라 적절한 API를 호출해 새 기사 + 이미지 프롬프트를 동시에 생성한다.
    반환: {"title","body_markdown","hashtags":[...30개],"image_prompts":[소제목별 최대 3개],"image_prompt"(1번째)}
    """
    if not api_key:
        log("[AI작성] 텍스트 AI API 키가 설정되어 있지 않습니다.")
        return {}

    prompt = _build_prompt(article, blog_style, image_style, exposure_strategy)

    if "Gemini" in model:
        return _generate_with_gemini(prompt, api_key, model, log, max_retries)

    last_err = None
    for attempt in range(1, max_retries + 1):
        try:
            if "Gemini" in model:
                result = _call_gemini(prompt, api_key, model, log)
            else:
                # 기본값은 Anthropic (또는 모델명에 따라 분기 가능)
                result = _call_anthropic(prompt, api_key, model, log)

            if not result:
                raise ValueError("AI 응답에서 유효한 JSON을 추출하지 못했습니다.")

            # 해시태그 개수 보정 + 의견 문단 넣기
            return _finalize_result(result, log)
        except Exception as e:
            last_err = e
            log(f"[AI작성] 시도 {attempt}/{max_retries} 실패: {e}")
            time.sleep(3)

    log(f"[AI작성] 최종 실패: {last_err}")
    return {}


def _fix_hashtags(result: dict) -> dict:
    tags = result.get("hashtags", [])
    if len(tags) > 30:
        result["hashtags"] = tags[:30]
    elif len(tags) < 1:
        result["hashtags"] = ["#뉴스", "#블로그"]
    return result


def _clean_opinion_lines(raw) -> list:
    """AI가 준 의견 문단을 한 줄씩 정리한다. 문자열로 왔으면 줄바꿈으로 나눈다."""
    if isinstance(raw, str):
        raw = raw.split("\n")
    if not isinstance(raw, list):
        return []
    lines = []
    for item in raw:
        text = str(item).strip()
        # 줄 앞에 붙은 목록 기호·번호·소제목 표시는 떼고 일반 문단으로 쓴다.
        text = re.sub(r"^(#+\s*|[-*•·]\s+|\d+[.)]\s+)", "", text).strip()
        if text:
            lines.append(text)
    return lines


def _drop_fake_experience(lines: list, log=print) -> list:
    """의견 문단에서 글쓴이의 경험담으로 보이는 줄을 뺀다 (지시문을 어기고 섞여 온 경우)."""
    kept = [line for line in lines if not FAKE_EXPERIENCE_RE.search(line)]
    if len(kept) < len(lines):
        log(f"[AI작성] 의견 문단에서 경험담으로 보이는 {len(lines) - len(kept)}줄을 뺐습니다.")
    return kept


def _insert_opinion(result: dict, log=print) -> dict:
    """의견 문단을 본문 끝의 요약 소제목 바로 위에 넣는다.
    요약 소제목을 못 찾으면 본문 맨 끝에 붙인다."""
    lines = _drop_fake_experience(_clean_opinion_lines(result.pop("opinion_lines", None)), log)
    heading = str(result.pop("opinion_heading", "") or "").strip().lstrip("#").strip()
    if not lines:
        log("[AI작성] 의견 문단을 받지 못해 넣지 않았습니다.")
        return result
    if len(lines) > OPINION_MAX_LINES:
        lines = lines[:OPINION_MAX_LINES]
    elif len(lines) < OPINION_MIN_LINES:
        log(f"[AI작성] 의견 문단이 {len(lines)}줄로 짧습니다 "
            f"(목표 {OPINION_MIN_LINES}~{OPINION_MAX_LINES}줄). 받은 만큼 넣습니다.")
    if not heading or FAKE_EXPERIENCE_RE.search(heading):
        heading = OPINION_DEFAULT_HEADING
    block = [f"## {heading}", ""]
    for line in lines:
        block += [line, ""]

    body_lines = str(result.get("body_markdown", "") or "").rstrip().split("\n")
    heading_idx = [i for i, l in enumerate(body_lines) if l.strip().startswith("## ")]
    summary_idx = [i for i in heading_idx
                   if any(w in body_lines[i] for w in SUMMARY_HEADING_WORDS)]
    if summary_idx:
        at = summary_idx[-1]
        where = f"'{body_lines[at].strip()[3:].strip()}' 바로 위"
        body_lines[at:at] = block
    else:
        where = "본문 맨 끝 (요약 소제목을 찾지 못함)"
        body_lines += [""] + block
    result["body_markdown"] = "\n".join(body_lines).rstrip() + "\n"
    log(f"[AI작성] 의견 문단 {len(lines)}줄을 {where}에 넣었습니다.")
    return result


def _fix_image_prompts(result: dict, log=print) -> dict:
    """소제목별 이미지 프롬프트(image_prompts)를 최대 IMAGE_COUNT개의 문자열 목록으로 정리한다.
    예전 형식(image_prompt 하나)으로 왔으면 그것 하나만 쓴다. image_prompt에는 1번째 프롬프트를 넣어
    예전처럼 image_prompt를 쓰는 곳도 그대로 동작하게 한다."""
    raw = result.get("image_prompts")
    if isinstance(raw, str):
        raw = [raw]
    prompts = [str(p).strip() for p in (raw if isinstance(raw, list) else []) if str(p).strip()]
    if not prompts and str(result.get("image_prompt", "")).strip():
        prompts = [str(result["image_prompt"]).strip()]
    prompts = prompts[:IMAGE_COUNT]
    if 0 < len(prompts) < IMAGE_COUNT:
        log(f"[AI작성] 이미지 프롬프트를 {len(prompts)}개만 받았습니다 (목표 {IMAGE_COUNT}개). 받은 만큼 만듭니다.")
    result["image_prompts"] = prompts
    result["image_prompt"] = prompts[0] if prompts else ""
    return result


def _finalize_result(result: dict, log=print) -> dict:
    """AI 응답을 저장·HTML 변환 전에 다듬는다."""
    _fix_hashtags(result)
    _fix_image_prompts(result, log)
    _insert_opinion(result, log)
    return result


def _generate_with_gemini(prompt: str, api_key: str, model: str, log=print,
                          max_retries: int = 2) -> dict:
    """
    선택한 Gemini 모델로 생성한다. 서버 과부하(503 등)면 간격을 늘려 다시 시도하고,
    그래도 안 되면 다른 Gemini 모델로 바꿔 시도한다.
    """
    primary = MODEL_MAPPING.get(model, "gemini-2.5-flash")
    model_ids = [primary] + [m for m in GEMINI_FALLBACK_MODELS if m != primary]

    last_err = None
    for idx, model_id in enumerate(model_ids):
        if idx > 0:
            log(f"[AI작성] {model_ids[idx - 1]} 모델을 쓸 수 없어 {model_id} 모델로 바꿔 시도합니다.")
        tries = max(1, max_retries) if idx == 0 else 1
        for attempt in range(1, tries + 1):
            try:
                result = _call_gemini(prompt, api_key, model, log, model_id=model_id)
                if not result:
                    raise ValueError("AI 응답에서 유효한 JSON을 추출하지 못했습니다.")
                if idx > 0:
                    log(f"[AI작성] 대체 모델 {model_id}로 생성했습니다.")
                return _finalize_result(result, log)
            except GeminiAPIError as e:
                last_err = e
                if e.status in GEMINI_UNAVAILABLE_MODEL_STATUS:
                    # 모델이 없어졌거나 이 계정에 제공되지 않음 → 다음 모델로
                    log(f"[AI작성] {model_id} 모델은 사용할 수 없습니다 ({e.status}).")
                    break
                if e.status not in GEMINI_RETRYABLE_STATUS:
                    # 키 오류·잘못된 요청 등은 다시 시도해도 같다
                    log(f"[AI작성] {model_id} 실패: {e}")
                    log(f"[AI작성] 최종 실패: {last_err}")
                    return {}
                log(f"[AI작성] {model_id} 시도 {attempt}/{tries} 실패 "
                    f"(서버 혼잡 {e.status}).")
            except Exception as e:
                last_err = e
                log(f"[AI작성] {model_id} 시도 {attempt}/{tries} 실패: {e}")
            if attempt < tries:
                wait = GEMINI_RETRY_WAITS[min(attempt - 1, len(GEMINI_RETRY_WAITS) - 1)]
                log(f"[AI작성] {wait}초 후 다시 시도합니다.")
                time.sleep(wait)
        time.sleep(3)

    log(f"[AI작성] 최종 실패 (시도한 모든 Gemini 모델 사용 불가): {last_err}")
    return {}


def save_rewritten_news(article_source: dict, generated: dict, log=print) -> str:
    """재편집된 뉴스를 txt 파일로 저장하고 파일 경로를 반환."""
    os.makedirs(REWRITTEN_DIR, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    safe_title = re.sub(r"[^0-9A-Za-z가-힣]+", "_", generated.get("title", "untitled")).strip("_")[:40]
    filepath = os.path.join(REWRITTEN_DIR, f"{ts}_{safe_title}.txt")

    hashtags_line = " ".join(generated.get("hashtags", []))

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(f"제목: {generated.get('title','')}\n")
        f.write(f"원문URL: {article_source.get('url','')}\n")
        f.write("-" * 40 + "\n")
        f.write(generated.get("body_markdown", ""))
        f.write("\n\n")
        f.write(hashtags_line)

    log(f"[AI작성] 재편집 뉴스 저장 완료: {filepath}")
    return filepath


def save_image_prompt(generated: dict, log=print) -> str:
    """이미지 프롬프트를 txt 파일로 저장하고 파일 경로를 반환."""
    os.makedirs(IMAGE_PROMPT_DIR, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    safe_title = re.sub(r"[^0-9A-Za-z가-힣]+", "_", generated.get("title", "untitled")).strip("_")[:40]
    filepath = os.path.join(IMAGE_PROMPT_DIR, f"{ts}_{safe_title}_prompt.txt")

    prompts = generated.get("image_prompts") or [generated.get("image_prompt", "")]
    with open(filepath, "w", encoding="utf-8") as f:
        f.write("\n\n".join(f"[{i}번째 소제목 이미지]\n{p}" if len(prompts) > 1 else p
                            for i, p in enumerate(prompts, start=1)))

    log(f"[AI작성] 이미지 프롬프트 저장 완료: {filepath}")
    return filepath
