"""착용감(두께 · 비침 · 신축성 · 무게 · 광택 · 안감)과 매장이 적은 계절감을 상품 글에서 뽑는다.

왜 따로 두나 (2026-10-06, 사람 「상세 설명에서 더 추출할거 추출하자. 최대한 뽑아 내야돼」)
  매장 상세에 「두께감 보통 / 비침 없음 / 신축성 약간 있음 / 안감 없음」 같은 표가 흔한데(상의 · 하의 · 아우터 · 원피스 85,624벌 중
  두께 9.8% · 신축성 11.6% · 안감 12.1% · 비침 7.8% · 광택 3.5% · 무게 2.2%) 지금 태그 축에는 담을 데가 없다. 값이 정도(얇음 · 보통 ·
  두꺼움)라서 낱말 태그가 아니라 칸 하나에 값 하나로 싣는다 — product_tags_full.json 의 "feel" · "season_txt".
  「신축성이 전혀 없는」이 function 신축성으로 붙던 것도 이 값으로 걷는다(tag_items).

  읽는 법: 칸 이름(두께감 · 비침 …) 바로 뒤 16자(다음 칸 이름 앞에서 끊음)의 값 낱말. 선택지를 다 늘어놓은 표(「두께감 얇음 보통
  두꺼움」)는 이 경로에서 건너뛴다. 선택지가 둘 이상인 표는 표시가 보존된 원문에서 따로 읽는다. 「있다 · 없다」는 흔한
  낱말이라 칸 이름 바로 뒤(조사 · 정도 부사만 사이에)에 올 때만 읽는다(「두께의 카라가 덧대어져 있는」 ✗). 후기 문장은 건너뛴다.

  「비슷한 옷」 점수에는 넣지 않았다 — 3 · 4 · 5차 사람 답 1,506쌍에서 착용감 +0.1%p(쓰인 쌍 97), 계절 −0.7%p, 설명 낱말 겹침
  −0.3~−1.4%p 로 사진을 보고 고른 답에 더 맞게 하지 못했다(2026-10-06).
"""
from __future__ import annotations

import re
KEYS = {
    "두께": r"두께감|두께|thickness",
    "비침": r"비침감|비침|비치는|비치지|시스루|see[- ]?through|sheerness",
    "신축성": r"신축성|신축감|신축력|stretch(?:ability|iness)?|탄성|신촉성",
    "무게": r"무게감|중량감|무게|weight",
    "광택": r"광택감|광택|윤기|sheen|gloss",
    "안감": r"안감|lining",
}
# 낱말 값(있다 · 없다 말고)
VALS = {
    "두께": [("얇음", r"얇|thin|sheer"), ("보통", r"보통|중간|적당|medium|normal|regular|moderate"), ("두꺼움", r"두꺼|두껍|두툼|도톰|heavy|thick")],
    "비침": [("없음", r"none"), ("약간", r"약간|조금|살짝|다소|미세|은은|slight|little|중간|보통"), ("있음", r"비칩|많이|심함|심한|yes")],
    "신축성": [("없음", r"none|non|거의 없"), ("약간", r"낮음|낮은|약간|조금|살짝|다소|적당|보통|중간|약함|약한|slight|little|some|moderate"),
              ("좋음", r"좋|우수|뛰어|탁월|높|많음|good|excellent|high")],
    "무게": [("가벼움", r"가벼|가볍|light"), ("보통", r"보통|적당|중간|medium|normal|moderate"), ("무거움", r"무거|무겁|묵직|heavy")],
    "광택": [("없음", r"매트|matte|무광"), ("약간", r"은은|약간|살짝|은근|보통|slight|subtle"), ("있음", r"glossy|shiny|유광|강한|높")],
    "안감": [("없음", r"없이|unlined|미사용|no lining"), ("있음", r"사용|부착|full|(?<!un)lined|전면|부분")],
}
EXIST = {"두께": ("두꺼움", "얇음"), "비침": ("있음", "없음"), "신축성": ("좋음", "없음"), "무게": ("무거움", "가벼움"),
         "광택": ("있음", "없음"), "안감": ("있음", "없음")}
EXIST_RX = re.compile(r"^\s*[:：\-)]?\s*(?:이|가|은|는|도|감이|감은|감도|성이|성은|성도|력이)?\s*"
                      r"(약간|조금|살짝|다소|좀|꽤|거의|전혀|많이|적당히|매우|아주|적당히)?\s*(있|없|no\b|yes\b)")
PRE = {   # 앞에 오는 꼴 — 「적당한 두께감」 「은은한 광택」
    "두께": [("보통", r"적당한|적당히"), ("얇음", r"얇은|얇게"), ("두꺼움", r"두툼한|도톰한|두꺼운|헤비한|(?:도톰|두툼)하고\s*탄탄한")],   # 「중간」은 앞 칸 값(「비침 중간 두께감 얇음」) · 「탄탄한」은 두께가 아니다
    "비침": [("약간", r"약간의|은은한|살짝|미세한|약한")],
    "광택": [("약간", r"은은|살짝|은근|약간|미세한"), ("있음", r"고급스러운|선명한|강한|높은|유광|글로시")],
    "무게": [("가벼움", r"가벼운|가볍게"), ("무거움", r"묵직한|무거운")],
    "신축성": [("약간", r"가벼운|약간의|적당한|은은한|살짝|조금(?:의)?|다소"), ("좋음", r"뛰어난|우수한|좋은|높은|탁월한")],
}
KEY_RX = {k: re.compile(r"(?<![가-힣a-z\-])(?:" + v + r")", re.I) for k, v in KEYS.items()}   # font-weight ✗
ANY_KEY = re.compile("|".join(f"(?:{v})" for v in KEYS.values()) + r"|촉감|핏|사이즈|소재|세탁|겉감|충전재|배색", re.I)
VAL_RX = {k: [(lab, re.compile(rx, re.I)) for lab, rx in vs] for k, vs in VALS.items()}
PRE_RX = {k: [(lab, re.compile(r"(?:" + rx + r")[가-힣]{0,2}\s*$")) for lab, rx in vs] for k, vs in PRE.items()}   # 괄호 없이 붙여 마지막 낱말만 바로 앞이어야 했다 — 「활용하기 좋은 셔츠 신축성 없음」이 좋음(2026-11-09)
# 값이 아닌 문장: 「신축성에 따라 오차」 「비침이 우려되니 …」(일반 안내)
NOT_VALUE = re.compile(r"에 따라|따라서|에 의해|차이가|측정|오차|세탁|우려|주의|생각하시|않을까|궁금", re.I)
# 선택지 표 · 체크 칸(그림 글 OCR) — 무엇을 골랐는지 글로는 모른다
CHECKBOX = re.compile(r"[ㅁ□■●○◎◉✓✔☑☐@]|\(\s*\)|\[\s*\]|\[\s*[가-힣]?\s*[\]\s]")
CHOICE_W = re.compile(r"있음|없음|보통|좋음|얇음|두꺼움|가벼움|무거움|중간|약간|조금|많음|심함|높음|낮음"
                      r"|(?<![a-z])(?:thin|medium|thick|standard|none|slightly|no stretch|light|heavy|moderate)(?![a-z])")
SOFT = {"약간", "조금", "있음"}
# 후기 문장 — 산 사람 말은 매장 값이 아니다
REVIEW = re.compile(r"리뷰|평소\s*사이즈|입었어요|샀어요|했어요|좋아요|네요|더라구요|거든요|구매했|후기|재구매|별점|\d{2}\.\d{2}\.\d{2}")
WIN = 16
PART_RX = {
    "신축성": re.compile(r"(?:신축성|신축감|신축력|stretch)\s*(?:이|이\s*좋은|이\s*있는|있는|좋은)\s*(?:소매|밑단|밴드|허리|커프스|카라|넥|끝단|시보리|립)"),
    "광택": re.compile(r"단추|자개|버튼|자수|지퍼|메탈|금속|하드웨어|스터드|비즈|큐빅|로고|프린트|장식|안감|button|zipper|hardware|lining"),
}
# 한 부분 · 다른 것 얘기(2026-11-09 코덱스 검수 300벌):
#   신축성 — 「신축성 있는 이밴드가 내장된 소매 커프스」 「신축성있는 죠거밴딩」 「소매와 밑단을 신축성이 뛰어난 커버 스티치 봉제」
#   비침   — 「덕 다운으로 비침 현상을 최소화」(충전재) · 「비침이 없지 않아」(이중 부정)
#   광택   — 「… 사용해 은은한 광택과 고급스러운 디테일」(단추 · 부자재)
#   무게   — 「겉감보다 조금 더 무게감」(비교) · 「무게감있는 블랙라인」(색 얘기)
NEAR_BAD = {
    "신축성": None,   # 아래 STRETCH_PART
    "비침": (re.compile(r"다운|충전|패딩|없지\s*않|최소"), 25, 20),   # 「비침을 최소화」는 정도를 모른다(2차 검증)
    # 「탄성」은 원단 신축 말고 가죽 · 섬유의 질(「탄성과 내구성이 뛰어납니다」 diafvine 카프스킨 · 「탄성과 내열성」 테트론)일 때가 있다
    "탄성": (re.compile(r"가죽|레더|leather|카프|내구성|내열|마모|복원"), 30, 14),
    "광택": (re.compile(r"디테일|단추|버튼|부자재|지퍼|스냅"), 0, 16),
    "두께": (re.compile(r"단추|버튼|지퍼|스냅|자개"), 0, 12),
    "안감": (re.compile(r"주머니|포켓|pocket", re.I), 12, 0),
    "무게": (re.compile(r"보다|컬러|색감|블랙|톤|라인|젖|세탁|걸어"), 14, 14),   # 「니트는 젖었을 때 무거워지는데」 세탁 안내(2차 검증 150벌)
}
STRETCH_PART = re.compile(r"(?:신축성|신축감|신축력)\s*(?:이|가)?\s*(?:있는|좋은|뛰어난|우수한|있어)?\s*[가-힣a-z]{0,5}\s*"
                          r"(?:이?밴드|밴딩|커프스|시보리|스티치|봉제|스트링|고무줄|레이스\s*테이프)")
STRETCH_BEFORE = re.compile(r"(?:소매|밑단|허리|밴드|밴딩|커프스)[가-힣]{0,2}\s*(?:을|를|에|은|는|와|과)?\s*$")
# 안감에만 신축성을 적은 문장은 겉감의 신축성 근거로 쓰지 않는다.
STRETCH_LINING = re.compile(
    r"신축성\s*(?:이\s*)?(?:있는|좋은|뛰어난|우수한)\s*"
    r"(?:(?:[가-힣]+(?:한|운)|고급|새틴|스판|혼방|메쉬|기모|니트|저지|폴리)\s+){0,4}안감")
# 단추 기둥감기 실의 탄성, 수술 장식의 두께는 몸판의 착용감 근거가 아니다.
THREAD_BEFORE = re.compile(r"(?:단추|버튼)[^.!?\n]{0,24}(?:실|기둥감기)\s*(?:은|이|의)?\s*$")
TASSEL_AFTER = re.compile(r"\s*(?:(?:이|가)\s*)?있(?:는|게)\s*수술\s*장식")
# 표시가 사라진 선택표에서 「얇음 / 적당 / 두꺼움」의 양끝만 그림 글로 깨진 경우다.
BROKEN_THICKNESS_CHOICES = re.compile(r"\s+(?:ae\s+적당\s+fas|ee\s+적당\s+ene)\b")
# 「묵직한 무게감을 덜어내고」의 묵직함은 없애려는 성질이다.
WEIGHT_REDUCTION = re.compile(r"[ \t]*(?:을|를)[ \t]*(?:한층\s*)?(?:덜어|줄여|줄인|줄였|낮춰)")
# 섬유 상품 공통 안내와 제품에 대한 정도 수식어를 구분한다.
FIBER_ELASTICITY_NOTICE = re.compile(r"나일론은\s*경량\s*직물로[^.!?]{0,28}탄성이|탄성이\s*좋고\s*건조가\s*빠르")
SUBTLE_GLOSS_BEFORE = re.compile(r"은은(?:하고|하면서)\s*고급스러운\s*$")


def review_weight_context(text: str, start: int, end: int) -> bool:
    around = text[max(0, start - 180):end + 45]
    return bool(RETAIL_REVIEW.search(around) and re.search(r"구매했|샀|잘맞|잘\s*맞|잘\s*입", around))

EN_CHOICE = re.compile(r"(?<![a-z])(?:thin|mediu[mn]|thick|light|heavy|stretchy|no stretch|slight(?:ly)?|none|sheer|see-through|moderate)(?![a-z])")
# 세탁 · 관리 안내 문단 — 「건조 시에는 무게감 있는 아이템을 수건 위에」「니트는 젖었을 때 무거워지는데」(shirter · massnoun 공통 안내, 2차 검증)
CARE = re.compile(r"건조\s*시|세탁망|다림질|스팀을|물기|옷걸이|젖었을")
GENERIC = re.compile(r"특성상|사이즈의?\s*편차|참고로만|주관적")
# 보조 속옷·색상·빛을 전제로 한 문구나 공용 치수 안내는 이 상품의 단정 값이 아니다.
SHEER_QUALIFIER = re.compile(
    r"방지|않\s*도록|(?:있|발생할|비칠|않을)\s*(?:을\s*)?수(?:도)?\s*있"
    r"|있을\s*수")
SHEER_CONDITION = re.compile(
    r"(?:컬러|색상|조명)에\s*따라|(?:밝은\s*(?:컬러|색상|계열)|화이트(?:\s*컬러)?)\s*(?:의\s*경우|만)")
# 흰색에만 붙인 속옷 권장과 다른 색의 비침 표는 범위가 다르다.
_SHEER_WHITE_ADVICE = re.compile(
    r"\s*[:：]\s*없음\s*\(\s*화이트의\s*경우\s*밝은\s*컬러의\s*속옷\s*착용을\s*권합니다\s*\)")
_SHEER_LINED_PROSE = re.compile(r"밝은\s*컬러도\s*비침\s*염려\s*없이")
FEEL_CLAUSE_END = re.compile(r"[.!?\n•*]|\s+/\s+")
# 몸판과 소매를 서로 다르게 만들었거나 표가 일부 부위만 가리키면 옷 전체의 값은 모른다.
LAYERED_SHEER_SUBJECT = re.compile(r"(?:몸판|소매)(?:은|는)\s*[^.!?\n]{0,28}(?:한|두)\s*겹[^.!?\n]{0,52}$")
PARTIAL_SHEER_ROW = re.compile(r"비침\s*[:：]?\s*부분\s*있음")
# 표제 글자가 깨지면 「없음 조금있음 비침있음」의 마지막 선택지가 표제로 보일 수 있다.
SHEER_CHOICES_BEFORE = re.compile(r"없음\s+(?:조금|약간|살짝)\s*있음\s*$")
SHEER_TRIM_BEFORE = re.compile(r"(?:밑단|소맷단|트임|포켓)\s*(?:에|의|은|는)?\s*$")
SHEER_TRIM_AFTER = re.compile(r"레이스|메쉬|트리밍|디테일|배색|패널")
RETAIL_REVIEW = re.compile(r"작성자[^.!?]{0,24}평점|평점[^.!?]{0,24}작성자")
SHEER_CREAM_CELL = re.compile(r"\s*[:：]?\s*약간\s*\(\s*크림\s*\)")
# 밝은 컬러 기준으로 적힌 값은 명시된 어두운 색의 값으로 읽지 않는다.
SHEER_LIGHT_COLOR_CELL = re.compile(
    r"\s*[:：]?\s*약간\s*있음\s*\(\s*밝은\s*컬러\s*기준\s*\)")
SHEER_DARK_COLORS = {"블랙", "네이비", "차콜"}
# 지정된 색에 진한 이너를 겹쳐 입었을 때의 비침은 상품 전체의 값으로 쓰지 않는다.
SHEER_INNER_CONDITION = re.compile(
    r"(?:화이트|크림|버터)\s*(?:컬러|색상)(?:의)?\s*경우\s*,?\s*"
    r"(?:진한|어두운|짙은)\s*(?:컬러|색상|색)의?\s*(?:이너|속옷)(?:를|을)?\s*"
    r"(?:착용하|입으)면\s*(?:약간|살짝|조금)?\s*$")


def ambiguous_sheer_context(text: str, start: int, end: int) -> bool:
    before = FEEL_CLAUSE_END.split(text[max(0, start - 85):start])[-1]
    after = FEEL_CLAUSE_END.split(text[end:end + 40], maxsplit=1)[0]
    nearby = text[max(0, start - 96):end + 40]
    return bool(
        SHEER_CHOICES_BEFORE.search(before[-40:]) and re.match(r"[ \t]*있음", after)
        or SHEER_INNER_CONDITION.search(text[max(0, start - 85):start])
        or SHEER_TRIM_BEFORE.search(before[-40:]) and SHEER_TRIM_AFTER.search(after)
        or RETAIL_REVIEW.search(nearby)
        or SHEER_CREAM_CELL.match(after)
        or "겉감" in after and re.search(r"(?:하프|부분)\s*안감", text[end:end + 150]))



STRETCH_NOTICE = re.compile(
    r"(신축성|신축감|신축력)\s*(?:이\s*)?(?:있(?:는|어)|좋(?:은|아))"
    r"[^.!?\n*•·]{0,35}(?:측정|실측|오차|편차|\d\s*cm\s*차이|통건조|건조기)")
# 계절감과 붙은 요약 표의 「있음」은 신축성의 정도를 적은 값이 아니다.
STRETCH_PRESENCE_CELL = re.compile(r"\s*-\s*있음\s*[｜ㅣ]\s*계절감\s*-")
# 「적당한 신축성으로 조이지 않고」의 부정은 신축성이 아니라 조임을 가리킨다.
STRETCH_NO_PRESSURE = re.compile(r"으로\s*조이지\s*않고")
# 군살을 적당히 잡아 준다는 문구는 신축성의 정도를 적은 값이 아니다.
STRETCH_FIT_RESULT = re.compile(r"이\s*느껴져\s*군살(?:은)?\s*적당히")


def _labels(k: str, tail: str) -> list:
    hit = [lab for lab, vr in VAL_RX[k] if vr.search(tail)]
    if k == "안감" and (cell := re.search(r"[:：]\s*([a-z가-힣]+)\s*\d", tail)):
        from product_desc import _mix_exact_fiber

        if _mix_exact_fiber([{"tencell": "tencel"}.get(cell[1], cell[1])]):
            hit.append("있음")
    m = EXIST_RX.match(tail)
    if m:
        adv, verb = m.group(1), m.group(2)
        pos = verb in ("있", "yes")
        if adv == "전혀" and pos:
            pos = None
        if pos is not None:
            lab = EXIST[k][0 if pos else 1]
            if pos and adv in ("약간", "조금", "살짝", "다소", "좀"):
                lab = {"두께": "보통", "무게": "보통", "안감": "있음"}.get(k, "약간")
            if adv == "거의" and not pos and k in ("비침", "신축성", "광택"):
                lab = "없음"
            hit.append(lab)
    return list(dict.fromkeys(hit))


# 검산된 소재 후보에도 실제로 안감이라 적힌 자리만 쓴다.
_LINING_MATERIAL = re.compile(
    r"(?i)(?:^|[0-9%/,][ \t]*)(?:inner fabric[ \t]+)?(?:안감|lining)"
    r"(?:\(스웨이드\))?(?:[ \t]*[:：.-][ \t]*|[ \t]+)[a-z가-힣][^/]{0,90}\d")
_NO_LINING_ROW = re.compile(
    r"(?im)^[ \t]*(?:[-•][ \t]+)?(?:안감[ \t]*(?:이[ \t]*)?[:：]?[ \t]*"
    r"(?:없음|없습니다|없다)|(?:lining[ \t]*[:：][ \t]*)?unlined)[.!]?[ \t]*$")
# 「앞판 제외 안감 없이」나 「안감 없이도 착용」은 옷 전체가 홑겹이라는 뜻이 아니다.
_NO_LINING_FINISH = re.compile(r"안감\s*없이\s*(?:가볍게\s*)?(?:마감|제작)")
_PART_ONLY = re.compile(r"제외|부분|포켓|주머니|소매|앞판|뒷판|몸판")
# 특정 치수나 본뜬 옷의 안감 여부는 상품 전체의 값이 아니다.
_SIZE_LINING_BEFORE = re.compile(
    r"(?<![a-z0-9])(?:xx?s|[sml]|x{1,3}l|\d{2})(?:\s*\(f\))?\s*"
    r"사이즈(?:는|만)\s*(?:메[쉬시]\s*)?$")
_SIZE_UNLINED = re.compile(r"\s*(?:이|은)?\s*없")
_ORIGINAL_UNLINED = re.compile(r"\s*이?\s*없는\s*오리지널(?:과|와)\s*다르게")
_LINING_ADDED = re.compile(r"안감을\s*배치하였습니다")


def has_unlined_finish(text: str) -> bool:
    for match in _NO_LINING_FINISH.finditer(text):
        before = re.split(r"[.!?\n]", text[max(0, match.start() - 32):match.start()])[-1]
        if not _PART_ONLY.search(before):
            return True
    return False
# 상세 설명의 독립 문장도 수기 조성이 안감 전체를 뜻하는지 가를 때 읽는다.
_NO_MANUAL_LINING = re.compile(
    r"(?im)(?:^|[,;.!?][ \t]+)[ \t]*(?:[-•][ \t]+)?"
    r"(?:un[- ]?lined|no (?:inner )?lining|without (?:an? )?lining)[.!]?[ \t]*$"
    r"|\b(?:made|designed|finished|constructed)[ \t]+(?:unlined|without (?:an? )?lining)\b"
    r"|(?:^|[/:：])[ \t]*안감[ \t]*(?:[:：][ \t]*)?없음[ \t]*/[ \t]*(?:비침|신축성|두께(?:감)?)"
    r"|(?:비침|신축성|두께(?:감)?)[^/\n]{0,20}/[ \t]*안감[ \t]*(?:[:：][ \t]*)?없음[ \t]*$"
    r"|안감\s*(?:이|은)?\s*없이\s*(?:가볍게\s*)?(?:만든|만들|완성)"
    r"|홑\s*겹(?:의 원단)?\s*(?:으로|이라)\s*(?:제작|마감|만들|완성)"
)
_PARTIAL_MANUAL_LINING = re.compile(
    r"(?im)^[ \t]*(?:[-•][ \t]+)?(?:lining(?:[ \t]+is)?[ \t]+only"
    r"(?:[ \t]+(?:in|at|on))?[ \t]+(?:the[ \t]+)?(?:sleeves?|pockets?))\.?[ \t]*$"
    r"|(?:소매|포켓|주머니)(?:에만|만)[ \t]*(?:한해[ \t]*)?안감"
    r"|(?:속바지|속치마)(?:에만|만)[ \t]*안감"
)


def blocks_manual_lining(text: str) -> bool:
    return bool(_NO_LINING_ROW.search(text) or has_unlined_finish(text)
                or _NO_MANUAL_LINING.search(text) or _PARTIAL_MANUAL_LINING.search(text))


# 몸판·소매, 「(안감)」과 「LINING 1」도 소재란의 안감 표기다.
# 「LINING /」과 OCR의 「LINNING」은 줄 전체 조성이 검산될 때만 받는다.
_LINING_ROW = re.compile(
    r"(?im)(?:^|[ \t]/[ \t])[ \t]*(?:[-•][ \t]+)?(?:inner fabric[ \t]+)?"
    r"(?:안감(?:[ \t]*\([ \t]*(?:몸판|소매)[ \t]*\))?|\(안감\)"
    r"|linn?ing(?:[ \t]+[12](?=[ \t]*[:：;])|[ \t]+\(fur side\))?)"
    r"(?:[ \t]*[:：.;—-][ \t]*|[ \t]+/[ \t]+|[ \t]+)([^\n]+)")
# 소재란의 독립된 행은 「POLYESTER QUILTING LINING」처럼 함량 없이 안감을 명시하기도 한다.
_LINING_FIBER_ROW = re.compile(
    r"(?im)^[ \t]*(?:[-•][ \t]+)?(?:안감|lining)"
    r"(?:[ \t]*[:：][ \t]*|[ \t]+)(?:polyester(?:[ \t]+quilting[ \t]+lining)?|폴리에스터)[ \t]*$")
_LINING_SPELLING = re.compile(
    r"(?im)(?:^|%[ \t]+|[ \t]/[ \t])(?:fabric [1-9] \(lining\)|안감)"
    r"[ \t]*(?:[:：/-])[ \t]*((?:(?:cotton|polyestser|viscoserayon)[ \t]+\d{1,3}%[ \t]*){1,2})"
    r"(?=$|(?:care|size guide|size free)\b)",
)
_NEOPRENE_LINING = re.compile(r"(?im)(?:^|%[ \t]+)lining[ \t]*:[ \t]*neoprene[ \t]+100[ \t]*%[ \t]*$")


def _lining_mix(value: str) -> bool:
    from product_desc import mix

    value = re.split(r"[ \t]+/[ \t]+(?=(?:배색|충전재|겉감|contrast|fill(?:ing)?)\b)", value, maxsplit=1)[0]
    value = value.strip(' \t"').rstrip(",")
    # 「100% POLYESTER」처럼 함량을 먼저 적어도 줄 전체의 조성이 검산되면 읽는다.
    if not re.search(r"\d", value):
        return False
    parts, _, span = mix(value)
    return bool(span == (0, len(value)) and len(parts) == 1 and not parts[0]["p"])


_INNER_SHORTS = re.compile(r"(?i)속\s*바지|\binner[ -](?:shorts?|pants)\b")
_BODY_LINING = re.compile(r"(?i)몸판[ \t]*(?:(?:에|과 소매)[ \t]*)?안감|안감[ \t]*\(몸판\)|\b(?:body|shell)[ \t]+lining\b"
                          r"|안감이[ \t]*있어[ \t]*비침|누빔[ \t]*안감")

_SEPARATE_BODY_LINING = re.compile(
    r"(?i)(?:몸판|몸통|(?:겉)?스커트|(?<!속)치마|하의|바텀|쇼츠)[ \t]*(?:(?:에|과 소매|/주머니)[ \t]*)?안감"
    r"|안감[ \t]*\((?:몸판|몸통|스커트|치마)\)|\b(?:body|shell|full|quilted|padded)[ \t]+lining\b"
    r"|(?:전체|누빔|퀼팅)[ \t]*안감|안감이[ \t]*있어[ \t]*비침"
    r"|속치마[ \t]*(?:형태의 안감|안감으로 마감)|연결된[ \t]*안감[ \t]*속치마"
)

_SHORTS_LINING = re.compile(
    r"(?i)(?:속[ \t]*바지|이너[ \t]*(?:쇼츠|팬츠))(?:[ \t]*(?:에만|만|의|형태의|형))?[ \t]*안감"
    r"|안감[ \t]*(?:\([ \t]*속[ \t]*바지[ \t]*\)|(?:으로[ \t]*)?속[ \t]*바지)"
    r"|\b(?:(?:inner|built[ -]in)[ -](?:shorts?|pants)[ -]+lining\b"
    r"|lining[ \t]*\([ \t]*(?:inner[ -](?:shorts?|pants)[ \t]*|속[ \t]*바지(?:[ \t]+위쪽)?)\))",
)
_TROUSER_LINING = re.compile(r"안감[ \t]*\([ \t]*바지[ \t]*\)")
_PART_LINING = re.compile(
    r"(?i)(?<!몸판/)(?<!몸판 / )(?:소매|포켓|주머니|브라[ \t]*(?:캡|패드)|가슴[ \t]*(?:캡|패드))"
    r"(?:에만|에는|에|만|의)?[ \t]*안감"
    r"|\b(?:sleeves?|pockets?|bra[ \t]+(?:pads?|cups?))[ \t]+lining"
    r"(?:[ \t]*\([ \t]*(?:소매|포켓|주머니)[ \t]*안감[ \t]*\))?"
    r"|(?:안감|\blining)[ \t]*\([ \t]*(?:소매|주머니|포켓|sleeves?|pockets?|브라[ \t]*패드)[ \t]*\)"
    r"|\blining[ \t]+(?:is[ \t]+)?only[ \t]+(?:in[ \t]+)?(?:the[ \t]+)?(?:sleeves?|pockets?)\b"
)
_SEPARATE_INNER_SKIRT = re.compile(r"따로[ \t]*속치마|(?:별도|분리형)[ \t]*(?:구성[ \t]*)?속치마")
_UNQUALIFIED_LINING = re.compile(
    r"(?i)\blinn?ing(?:_?[12])?\b(?![ \t]*only)|\b(?:fully|partially)[ \t]+lined\b|(?:전체|하프)[ \t]*라이닝"
    r"|안[ \t]*감(?:[ \t]*(?:[12]|\([12]\)))?[ \t]*(?:[:：-]|\)|O\b|있|이[ \t]*있|원단|,|으로는|사용)"
    r"|안[ \t]*감[ \t]*(?:을[ \t]*(?:더|넣|덧|사용|배치)|(?:\d+[ \t]*g[ \t]+)?[가-힣a-z]+[ \t]+\d)"
)
_UNLINED_BODY = re.compile(
    r"(?:몸판[ \t]*)?안감(?:을|은|이)?[ \t]*(?:생략|없이|없음|없습니다|없다)|\b(?:unlined|no lining)\b", re.I
)
_EXPLICIT_UNLINED_BODY = re.compile(r"(?:몸판|어깨[ \t]*패드와)[ \t]*안감(?:을|은|이)?[ \t]*(?:생략|없이|없음|없습니다|없다)")

_BOTTOM_LINING_OTHER_PART = re.compile(
    r"탑[ \t]*내부[ \t]*안감|(?:메쉬|메시)[ \t]*포켓[ \t]*안감"
)
_BOTTOM_LINING_SCOPE = re.compile(r"탑[ \t]*내부[ \t]*안감|(?:메쉬|메시)[ \t]*소재의[ \t]*안감")

_LINING_PART_NAME = (
    r"소매|포켓|주머니|후드|칼라|카라|깃|요크|허리[ \t]*(?:단|밴드)|오비|무릎|안단"
    r"|(?:브라|가슴|볼륨)[ \t]*(?:캡|패드)|sleeves?|pockets?|hood|collar|yoke|waistband|knee|hem facing|facing"
    r"|bra[ \t]+(?:cups?|pads?)"
)
_NAMED_PART_LINING = re.compile(
    rf"(?i)(?:(?<![a-z])(?:{_LINING_PART_NAME})(?![a-z])[ \t]*(?:부분[ \t]*)?"
    rf"(?:에만|에는|에|만|의)?[ \t]*(?:안감|라이닝|\blining\b)"
    rf"|(?:안감|라이닝|\blining\b)[ \t]*(?:\([ \t]*(?:{_LINING_PART_NAME})[ \t]*\)"
    rf"|(?:은|이|을)[ \t]*(?:{_LINING_PART_NAME})[ \t]*(?:에만|만))"
    rf"|안감[ \t]*\([ \t]*(?:캡|패드)[ \t]*\)"
    r"|소매(?:만|는)[ \t]+[^\n.,;]{0,30}안감으로[ \t]*(?:따로|별도)"
    r"|밑단(?:에만|만)[ \t]*안감|밑단[ \t]*안감(?=[ \t]*[:：])"
    rf"|\blining[ \t]+(?:is[ \t]+)?only[ \t]+(?:in[ \t]+)?(?:the[ \t]+)?(?:{_LINING_PART_NAME})\b"
    r"|(?:포켓|주머니)[ \t]*감(?=[ \t]*[:：])|\bpocket[ \t]+bags?\b"
    r")"
)
_DETACHED_SLIP_LINING = re.compile(
    r"(?i)(?:별도[ \t]*(?:구성[ \t]*)?|분리형[ \t]*|탈부착[ \t]*|따로[ \t]*)"
    r"(?:속치마|이너[ \t]*슬립)|(?:속치마|이너[ \t]*슬립)[ \t]*(?:별도[ \t]*구성|별도[ \t]*제공|탈부착)"
    r"|\b(?:detachable|separate|removable)[ \t]+(?:slip|underskirt|inner skirt)\b"
)
_ADDITIONAL_BODY_LINING = re.compile(
    r"(?i)(?:반|부분|하프)[ \t]*(?:안감|라이닝)|\bhalf[ -](?:lined|lining)\b"
    r"|(?:안감|라이닝)(?:이|을|으로)?[ \t]*(?:있어|있으며|덧대|적용|추가|더해|넣어|배치)"
    r"|(?:내부|안쪽)(?:에|을)?[ \t]*(?:전체[ \t]*)?(?:누빔|퀼팅)|\bquilted[ \t]+(?:interior|inside)\b"
    r"|(?:안감|라이닝|\blining)[ \t]*\([ \t]*(?:몸판|몸통|몸체|body|shell)\b"
    r"|(?:몸판|몸통)[ \t]*(?:누빔|퀼팅|충전재)"
    r"|안[ \t]*감[ \t]*(?:[:：][ \t]*)?[○◯●✔✓■]"
)
_JOINED_BODY_PART = re.compile(
    rf"(?i)(?:몸판|몸통|몸체|body|shell)[ \t]*(?:[/·&+,]|과|와|and)[ \t]*(?:{_LINING_PART_NAME})"
    r"[ \t]*(?:안감|라이닝|\blining\b)|안감[ \t]*[,·와과][ \t]*(?:주머니감|포켓감)"
    r"|허리[ \t]*(?:단|밴드)에[ \t]*안감이[ \t]*(?:고정|연결|부착)되어[ \t]*있어[ \t]*비침"
)
_MESH_BRIEF_LINING = re.compile(
    r"(?i)\bmesh[ \t]+briefs?[ \t]+(?:liner|lining)\b"
    r"|(?:메쉬|메시)[ \t]*(?:속[ \t]*바지|브리프)[ \t]*(?:안감|라이닝|적용)"
)
_SEWN_IN_SHORTS = re.compile(r"속[ \t]*바지(?:가|를)?[ \t]*내장되어[ \t]*있어[ \t]*비[침짐][ \t]*없이")
_CUP_COVER = re.compile(r"내부에[ \t]*덧대어[ \t]*캡[ \t]*비침[ \t]*보완")
_PARTIAL_LINING_INFO = re.compile(
    r"안[ \t]*감[ \t]*[:：][ \t]*부분[ \t]*있음(?=[ \t]*(?:[/|]|$))", re.M
)


def _additional_part_only_lining(texts, *, skirt=False, pants=False) -> bool:
    # 부위와 바로 붙은 안감만 뺀 뒤, 남은 원문에서 몸판 조성과 착용감 표를 다시 확인한다.
    has_scoped_partial_info = any(_PARTIAL_LINING_INFO.search(text) for text in texts) and any(
        _CUP_COVER.search(text) or ((skirt or pants) and _SEWN_IN_SHORTS.search(text)) for text in texts
    )
    if not has_scoped_partial_info and not any(
        _NAMED_PART_LINING.search(text) or (skirt and _DETACHED_SLIP_LINING.search(text))
        or (pants and _MESH_BRIEF_LINING.search(text)) for text in texts
    ):
        return False
    for text in texts:
        if _JOINED_BODY_PART.search(text):
            return False
        local = _NAMED_PART_LINING.sub(" ", text)
        if skirt:
            local = _DETACHED_SLIP_LINING.sub(" ", local)
        if pants:
            local = _MESH_BRIEF_LINING.sub(" ", local)
        # 표의 ‘부분 있음’은 본문에서 비침을 막는 속바지나 캡 덧댐으로 범위를 밝힌 경우만 뺀다.
        if has_scoped_partial_info:
            local = _PARTIAL_LINING_INFO.sub(" ", local)
        local = _UNLINED_BODY.sub(" ", local)
        if (_SEPARATE_BODY_LINING.search(local) or _ADDITIONAL_BODY_LINING.search(local)
                or _UNQUALIFIED_LINING.search(local) or _LINING_ROW.search(local)):
            return False
    return True


def inner_shorts_only_lining(texts, *, skirt=False) -> bool:
    # 속바지라고 밝힌 안감과 겉옷 몸판의 안감을 같은 칸으로 합치지 않는다.
    partial = False
    for text in texts:
        local = _SHORTS_LINING.sub("", text)
        if skirt:
            local = _TROUSER_LINING.sub("", local)
        partial |= local != text
        if _SEPARATE_BODY_LINING.search(_PART_LINING.sub("", local)):
            return False
    return partial


def partial_only_lining(texts, *, skirt=False, pants=False) -> bool:
    # 주머니·소매·패드 조성은 몸판 조성과 구분한다. 연결된 속치마는 치마 안감이다.
    texts = tuple(texts)
    if inner_shorts_only_lining(texts, skirt=skirt):
        return True
    partial = body = unqualified = unlined = other_part = False
    for text in texts:
        # 하의와 함께 소개된 탑, 또는 메쉬 포켓으로 다시 설명된 안감은 하의 몸판에 붙이지 않는다.
        if pants and _BOTTOM_LINING_OTHER_PART.search(text) and _BOTTOM_LINING_SCOPE.search(text):
            other_part = True
            text = _BOTTOM_LINING_SCOPE.sub("", text)
        local = _PART_LINING.sub("", _SHORTS_LINING.sub("", text))
        separate_skirt = skirt and _SEPARATE_INNER_SKIRT.search(local)
        partial |= _PART_LINING.search(text) is not None or bool(separate_skirt)
        unlined |= _EXPLICIT_UNLINED_BODY.search(local) is not None
        local = _UNLINED_BODY.sub("", local)
        body |= _SEPARATE_BODY_LINING.search(local) is not None
        unqualified |= not separate_skirt and _UNQUALIFIED_LINING.search(local) is not None
    return not body and (
        other_part or (partial and (unlined or not unqualified))
        or _additional_part_only_lining(texts, skirt=skirt, pants=pants)
    )


def manual_lining_conflict(texts) -> bool:
    if any(blocks_manual_lining(text) for text in texts):
        return True
    if not any(_INNER_SHORTS.search(text) for text in texts):
        return False
    # 속바지가 붙은 경우 겉옷에도 안감이 있는지는 별도로 확인한다.
    return not any(_BODY_LINING.search(text) or any(
        not _INNER_SHORTS.search(m[0]) and not re.match(r"\s*안감\s*\(소매\)", m[0])
        and _lining_mix(m[1])
        for m in _LINING_ROW.finditer(text)) for text in texts)


def explicit_lining_composition(text: str) -> bool:
    # 검산되는 오기 조성과 원단 이름이 명시된 안감 행만 읽는다.
    text = text.lower()
    if ("polyestser" not in text and "neoprene" not in text
            or _NO_LINING_ROW.search(text) or has_unlined_finish(text)):
        return False
    return bool(_NEOPRENE_LINING.search(text) or any(
        "polyestser" in m[1]
        and _lining_mix(m[1].replace("polyestser", "polyester").replace("viscoserayon", "viscose rayon"))
        for m in _LINING_SPELLING.finditer(text)))


def feel_of(text: str, *, lining_material: str = "", without_options: str | None = None,
            color: str = "") -> dict:
    """{칸: 값} — 칸마다 문단 안에서 분명한 값 하나만. 상충하면 그 칸은 비운다."""
    text = (text or "").lower()
    votes: dict = {}
    for k, rx in KEY_RX.items():
        for m in rx.finditer(text):
            around = text[max(0, m.start() - 40):m.end() + 40]
            if REVIEW.search(around) or REVIEW_HARD.search(around) or CARE.search(around):
                continue
            # 옷 전체가 아니라 한 부분 얘기 — 「신축성 있는 밑단 밴드」 「은은한 광택의 자개 단추」 「사틴 자수가 은은한 광택으로」
            if k in PART_RX and PART_RX[k].search(text[max(0, m.start() - 20):m.end() + (40 if k == "광택" else 14)]):
                continue
            if GENERIC.search(around):
                continue
            if k == "비침":
                before = FEEL_CLAUSE_END.split(text[max(0, m.start() - 40):m.start()])[-1]
                after = FEEL_CLAUSE_END.split(text[m.end():m.end() + 40], maxsplit=1)[0]
                clause = FEEL_CLAUSE_END.split(text[max(0, m.start() - 85):m.start()])[-1]
                advice = (color and color not in {"화이트", "아이보리", "크림", "멀티"}
                          and _SHEER_WHITE_ADVICE.match(text, m.end()) and _SHEER_LINED_PROSE.search(text))
                if (SHEER_QUALIFIER.search(after) or (not advice and SHEER_CONDITION.search(before + after))
                        or ambiguous_sheer_context(text, m.start(), m.end())
                        or (color in SHEER_DARK_COLORS and SHEER_LIGHT_COLOR_CELL.match(text, m.end()))
                        or LAYERED_SHEER_SUBJECT.search(clause) or PARTIAL_SHEER_ROW.search(clause + m.group() + after)):
                    continue
            if k == "신축성" and (STRETCH_NOTICE.match(text, m.start())
                                 or STRETCH_PRESENCE_CELL.match(text, m.end())
                                 or STRETCH_FIT_RESULT.match(text, m.end())):
                continue
            if k == "신축성" and (STRETCH_PART.match(text, m.start()) or STRETCH_LINING.match(text, m.start())
                                or STRETCH_BEFORE.search(text[max(0, m.start() - 14):m.start()])):
                continue
            if m.group(0).startswith("탄성"):
                rx, back, fwd = NEAR_BAD["탄성"]
                if THREAD_BEFORE.search(text[max(0, m.start() - 32):m.start()]) or FIBER_ELASTICITY_NOTICE.search(around):
                    continue
                if rx.search(text[max(0, m.start() - back):m.start()] + " " + text[m.end():m.end() + fwd]):
                    continue
            if k == "두께" and (TASSEL_AFTER.match(text, m.end())
                               or BROKEN_THICKNESS_CHOICES.match(text, m.end())):
                continue
            if k == "안감":
                if (_SIZE_UNLINED.match(text, m.end())
                        and _SIZE_LINING_BEFORE.search(text[max(0, m.start() - 38):m.start()])):
                    continue
                if original := _ORIGINAL_UNLINED.match(text, m.end()):
                    clause = FEEL_CLAUSE_END.split(text[original.end():original.end() + 120], maxsplit=1)[0]
                    if (added := _LINING_ADDED.search(clause)) and not _PART_ONLY.search(clause[:added.start()]):
                        votes.setdefault(k, []).append("있음")
                    continue
            if k == "무게" and (WEIGHT_REDUCTION.match(text, m.end()) or review_weight_context(text, m.start(), m.end())):
                continue
            if NEAR_BAD.get(k):
                rx, back, fwd = NEAR_BAD[k]
                if rx.search(text[max(0, m.start() - back):m.start()] + " " + text[m.end():m.end() + fwd]):
                    continue
            # 영문 선택지 줄(「stretchy · slight stretch · no stretch」 「thickness thin medium」 — 고른 칸을 글로는 모른다)
            if re.match(r"[a-z]", m.group(0)) and len(set(EN_CHOICE.findall(text[max(0, m.start() - 25):m.end() + 25]))) >= 2:
                continue
            tail = text[m.end():m.end() + WIN]
            nk = ANY_KEY.search(tail)               # 다음 칸 이름 앞에서 끊는다(「비침 없음 신축성 좋음」)
            if nk and nk.start() > 0:
                tail = tail[:nk.start()]
            if NOT_VALUE.search(tail) or CHECKBOX.search(text[m.end():m.end() + 30]):
                continue
            hit = _labels(k, tail)
            if k == "비침" and m.group() == "비치지" and re.match(r"\s*않(?:는|습|음|아|고|다)", tail):
                hit.append("없음")
            # 넓게 봐서 같은 칸 값이 또 있으면 선택지 표(「두께감 얇음 보통 두꺼움」) — 버린다
            wide = text[m.end():m.end() + 36]
            nk = ANY_KEY.search(wide)
            if nk and nk.start() > 0:
                wide = wide[:nk.start()]
            if len(set(_labels(k, wide)) - {"약간"}) >= 2 or len(set(_labels(k, wide))) >= 3:
                continue
            ws = set(CHOICE_W.findall(wide))
            if len(ws) >= 3 or (len(ws) == 2 and not ws <= SOFT):
                continue
            no_pressure = (k == "신축성" and STRETCH_NO_PRESSURE.match(text, m.end())
                           and re.search(r"적당한\s*$", text[max(0, m.start() - 10):m.start()]))
            if k != "비침" and not no_pressure and re.search(r"않|안\s", tail):
                # 「두께감이 두껍지 않은」 — 부정은 값이 흐리다.
                continue
            if k in PRE_RX:                       # 「적당한 두께감 있는」 — 앞말이 있으면 앞말을 따른다
                pre = text[max(0, m.start() - 10):m.start()]
                ph = [lab for lab, pr in PRE_RX[k] if pr.search(pre)][:1]
                if k == "광택" and SUBTLE_GLOSS_BEFORE.search(text[max(0, m.start() - 24):m.start()]):
                    hit = ["약간"]
                elif ph:
                    hit = ph
            if len(hit) == 2 and "약간" in hit:      # 「약간 있음」은 약간
                hit = ["약간"]
            if len(hit) == 1:
                votes.setdefault(k, []).append(hit[0])
    out = {}
    for k, vs in votes.items():
        c = {v: vs.count(v) for v in set(vs)}
        best = max(c.values())
        tops = [v for v, n in c.items() if n == best]
        if len(tops) == 1:
            out[k] = tops[0]
    # 착용감 선택지와 소재란을 따로 읽는다. 겉감·주머니감은 안감 근거가 아니다.
    if "안감" not in out and not _NO_LINING_ROW.search(text) and (
            _LINING_MATERIAL.search(lining_material)
            or _LINING_FIBER_ROW.search(text)
            or explicit_lining_composition(text)
            or any(_lining_mix(m[1]) for m in _LINING_ROW.finditer(text))):
        out["안감"] = "있음"
    if out and without_options is not None:
        # 표를 걷고 나서 다른 깨진 선택지가 단일값처럼 보여도 새 근거로 쓰지 않는다.
        prose = feel_of(without_options, lining_material=lining_material, color=color)
        out = {axis: value for axis, value in out.items() if prose.get(axis) == value}
    return out


# 위치가 확인되는 선택지만 읽는다. 일반 문장에 쓰는 느슨한 값 정규식은 쓰지 않는다.
_OPTION_LABELS = {
    "두께": {"얇음": r"얇음|얇은 ?편|thin", "보통": r"보통|중간|적당한 ?편|standard|medium|normal",
           "두꺼움": r"두꺼움|두꺼운 ?편|두툼함|도톰함|thick"},
    "비침": {"없음": r"없음|비침 ?없음|none|opaque|no", "약간": r"(?:약간|조금) ?있음|약간|조금|slight(?:ly)?(?: sheer)?",
           "있음": r"있음|비침 ?있음|see[- ]through|sheer|yes"},
    "신축성": {"없음": r"없음|신축성 ?없음|none|no stretch|non[- ]stretch|no",
            "약간": r"(?:약간|조금) ?있음|약간|조금|보통|slight(?:ly)?(?: stretchy)?|moderate",
            "좋음": r"있음|신축성 ?있음|좋음|좋은 ?편|많음|stretchy|high|yes"},
    "무게": {"가벼움": r"가벼움|가벼운 ?편|light", "보통": r"보통|적당한 ?편|standard|medium|normal",
           "무거움": r"무거움|무게감 ?있음|무거운 ?편|heavy"},
    "광택": {"없음": r"광택 ?없음|없음|무광|matte|none|no", "약간": r"약간 ?있음|약간|은은함|slight",
           "있음": r"광택 ?있음|있음|유광|glossy|yes"},
    "안감": {"없음": r"안감 ?없음|없음|unlined|none|no",
           "있음": r"안감 ?있음|있음|부분[ -]?안감|전면 ?안감|lined|(?:partially|fully) lined|partial lining|yes"},
}
_OPTION_KEYS = {
    axis: re.compile(pattern, re.I)
    for axis, pattern in {
        **KEYS, "비침": r"비침감|비침|see[- ]?through|sheerness|transparency",
        "신축성": KEYS["신축성"] + r"|elasticity",
    }.items()
}
_OPTION_HEAD = re.compile(
    r"^[ \t|]*(?P<key>" + "|".join(f"(?:{v.pattern})" for v in _OPTION_KEYS.values()) +
    r")(?=[ \t:：|]|[●■✔✓☑◉✅])\s*[:：|]?[ \t]*", re.I)
_OPTION_VALUE = {
    axis: re.compile("|".join(f"(?P<v{i}>{words})" for i, words in enumerate(labels.values())), re.I)
    for axis, labels in _OPTION_LABELS.items()
}
_OPTION_SEP = re.compile(r"[ \t|/·,;]+")
_OPTION_MARK = re.compile(r"\[(?:[ \t]*(?:x|v|선택|selected)[ \t]*)\]|[●■✔✓☑◉✅][\ufe0e\ufe0f]?", re.I)
_OPTION_EMPTY = re.compile(r"[○□☐◯]|\[\s*\]")
# 상품 원문과 대조해 8개 이상의 독립 비교에서 95% 이상 맞은 매장·축·기호 배열만 적는다.
# 2026-12-10 저장본에서 통과한 배열은 0개다. 세 기호가 남은 배열 중 비교가 가장 많은
# 틸아이다이 안감 (@, (>, (>)은 6/6벌·5/5스타일이다. 같은 매장 무게 ((>, @, (>)는 0/1벌이다.
_OCR_MARK_ALLOWLIST: dict[tuple[str, str, tuple[str, ...]], tuple[int, int]] = {}


def _ocr_mark_allowed(brand: str, axis: str, marks: tuple[str, ...]) -> bool:
    if len(marks) < 2 or not all(marks):
        return False
    agreed, compared = _OCR_MARK_ALLOWLIST.get((brand, axis, marks), (0, 0))
    return compared >= 8 and agreed * 100 >= compared * 95


# 두 매장의 그림 표에서 확인한 기호 후보와 값의 순서다.
_OCR_MARK_BRANDS = {"known-better", "till-i-die"}
_OCR_EMPTY = r"\(>|\([023~)]|<>|0>|<\)|\(|<|>|[O0ㅇ○□ㅁ]"
# 두 매장의 옛 그림 표는 순서가 고정돼 있다. 일부 빈 칸은 글자나 빈 원만 깨진다.
# 고른 칸에는 정확한 값 낱말이 있어야 하고, 깨진 글자는 다른 칸에서만 허용한다.
_OCR_OPTIONS = {
    "두께": [("두꺼움", r"두꺼운 ?편", r"두꺼문 ?편|opal"),
           ("보통", r"적당한 ?편", r"적당한 [a펀]|적딩한 ?편"),
           ("얇음", r"얇은 ?편", r"(?:얄은|앉은|잃은|않은) ?편|o[vwgy]?e(?:[nmu]| [a편®])?")],
    "비침": [("없음", r"없음", r"없[은을]|o[uw]s"),
           ("약간", r"조금 ?있음", r"조금 ?있[을은]"), ("있음", r"비침 ?있음", r"비침 ?있[을은]")],
    "신축성": [("좋음", r"신축성 ?있음", r"신축성 us"),
            ("약간", r"약간 ?있음", r"약간 ?있[은을]|o(?:[ert]e|ts|ns|us|t us|f[sz] ues)"),
            ("없음", r"신축성 ?없음", r"신축성 bes")],
    "무게": [("무거움", r"무게감 ?있음", r"of[ap]z? us|opazus"),
           ("보통", r"적당한 ?편", r"적당한 [a펀]"),
           ("가벼움", r"가벼운 ?편", r"가녀운 ?편|o[vwgy]?e(?:[nmu]| [a편®])?")],
    "안감": [("있음", r"안감 ?있음", r"인감 ?있음|o(?:s us|g us|s ws|ss|va us|e ws)"),
           ("있음", r"부분 ?안감", r"o(?:se otet|f[ez])"), ("없음", r"안감 ?없음", r"(?:인감|인강|안강) ?없음")],
}
_OCR_ROW = {
    axis: re.compile(r"[ \t]+".join(
        rf"(?:(?P<p{i}>@)[ \t]*(?:{exact})|(?P<e{i}>{_OCR_EMPTY})[ \t]*(?:{exact}|{damaged}))"
        for i, (_, exact, damaged) in enumerate(options)
    ), re.I)
    for axis, options in _OCR_OPTIONS.items()
}


def _option_axis(key: str) -> str | None:
    return next((axis for axis, rx in _OPTION_KEYS.items() if rx.fullmatch(key)), None)


def _option_cells(axis: str, row: str, *, suffix: bool = False):
    """한 줄을 표 칸으로 나눠요. 다른 말이 끼면 칸 위치를 확정할 수 없어요."""
    cells = []
    pos = 0
    while pos < len(row):
        marker = ""
        if not suffix and (m := _OPTION_MARK.match(row, pos) or _OPTION_EMPTY.match(row, pos)):
            marker, pos = m[0], m.end()
            pos += len(row[pos:]) - len(row[pos:].lstrip(" \t"))
        m = _OPTION_VALUE[axis].match(row, pos)
        if not m:
            return []
        value = tuple(_OPTION_LABELS[axis])[int(m.lastgroup[1:])]
        pos = m.end()
        if suffix:
            mark_pos = pos + len(row[pos:]) - len(row[pos:].lstrip(" \t"))
            if m := _OPTION_MARK.match(row, mark_pos) or _OPTION_EMPTY.match(row, mark_pos):
                marker, pos = m[0], m.end()
        cells.append((value, marker))
        if pos == len(row):
            break
        if not (sep := _OPTION_SEP.match(row, pos)):
            return []
        pos = sep.end()
    return cells


_OCR_EMPTY_GLYPH = re.compile(
    r"(?<!\S)(?:O(?:C|Q)?|QO|[©○□ㅁ]|\([ \t]*[>〉_]?[ \t]*\)|\([>〉0-9~])(?=[ \t가-힣]|$)"
)


def without_ocr_option_rows(text: str, *, at: bool = True) -> str:
    """선택표의 다른 칸이 상품 설명의 단일값으로 읽히지 않게 가린다."""
    if not (at and ("@" in text or _OCR_EMPTY_GLYPH.search(text))) and not _OPTION_MARK.search(text):
        return text
    lines = []
    for row in text.splitlines(keepends=True):
        head = _OPTION_HEAD.match(row)
        if head:
            tail = row[head.end():].strip()
            axis = _option_axis(head["key"])
            # 고른 표시 없이 빈 원만 남아도 열에 적힌 낱말을 독립값으로 읽지 않는다.
            circle_row = at and _OCR_EMPTY_GLYPH.match(tail) and len(_OCR_EMPTY_GLYPH.findall(tail)) >= 2
            if (at and "@" in tail) or circle_row or (_OPTION_MARK.search(tail) and any(
                    any(_OPTION_MARK.fullmatch(mark) for _, mark in _option_cells(axis, tail, suffix=suffix))
                    for suffix in (False, True))):
                row = "\n" if row.endswith("\n") else ""
        lines.append(row)
    return "".join(lines)


def marked_option_rows(text: str, *, ocr_brand: str = ""):
    """표의 축·값·원문을 돌려준다. 표시가 여럿이거나 위치가 갈리면 값은 None이다."""
    if (ocr_brand and not _OCR_MARK_ALLOWLIST) or (
            not _OPTION_MARK.search(text) and not (ocr_brand in _OCR_MARK_BRANDS and "@" in text)):
        return
    for row in text.splitlines():
        if len(row) > 180 or not (head := _OPTION_HEAD.match(row)):
            continue
        axis = _option_axis(head["key"])
        tail = row[head.end():].strip()
        if "@" in tail:
            # 서로 다른 기호나 두 표가 합쳐진 행도 건너뛴다.
            rx = _OCR_ROW.get(axis)
            if ocr_brand in _OCR_MARK_BRANDS and rx and (match := rx.fullmatch(tail)):
                marks = tuple(match[f"p{i}"] or match[f"e{i}"] for i in range(len(_OCR_OPTIONS[axis])))
                if marks.count("@") == 1 and _ocr_mark_allowed(ocr_brand, axis, marks):
                    yield axis, _OCR_OPTIONS[axis][marks.index("@")][0], row.strip(), "문자"
            continue
        picks = set()
        ambiguous = False
        for suffix in (False, True):
            cells = _option_cells(axis, tail, suffix=suffix)
            if len({value for value, _ in cells}) < 2:
                continue
            marks = [(value, mark) for value, mark in cells if _OPTION_MARK.fullmatch(mark)]
            if len(marks) > 1:
                ambiguous = True
            elif len(marks) == 1:
                if ocr_brand:
                    shape = tuple(f"{mark} >" if mark and suffix else mark for _, mark in cells)
                    if not _ocr_mark_allowed(ocr_brand, axis, shape):
                        continue
                picks.add(marks[0])
        if not ambiguous and len(picks) == 1:
            value, mark = picks.pop()
            yield axis, value, row.strip(), "문자" if mark.startswith("[") else "기호"
        elif ambiguous or len(picks) > 1:
            yield axis, None, row.strip(), "기호"


# 세 칸이 차례대로 나오는 저장 그림 표. 채운 원은 @, 빈 원은 O·©·괄호 등으로 남는다.
_CIRCLE_LABELS = {
    "두께": (("얇음", "얇음"), ("보통", "적당함"), ("두꺼움", "두꺼움")),
    "비침": (("없음", "없음"), ("약간", r"조금\s*비침"), ("있음", "비침")),
    "신축성": (("없음", "없음"), ("약간", "적당함"), ("좋음", "좋음")),
    "무게": (("가벼움", "가벼움"), ("보통", "적당함"), ("무거움", "무거움")),
}
_CIRCLE_CELL = r"(?P<mark{0}>@|O|OQ|QO|©|\([ \t]*\)|\(〉\)?|\(>\)?)[ \t]+(?P<label{0}>[^@]{{1,14}}?)"
_CIRCLE_ROW = re.compile(r"[ \t]+".join(_CIRCLE_CELL.format(i) for i in range(3)))
_CIRCLE_OTHER = re.compile(r"[※:：]|있음|없음|적당함|약간|좋음|가벼움|무거움|두꺼움|얇음|비침")


# 괄호나 O는 빈 칸에만 허용하고, 고른 칸의 낱말은 온전히 읽혀야 해요.
_STORED_CIRCLE_EMPTY = r"O(?:C|Q)?|QO|©|\([ \t]*(?:[>〉_])?\)?|_\)"
_STORED_CIRCLE_LABELS = {
    "and-you": {
        **_OCR_OPTIONS,
        "무게": [("무거움", r"무거운 ?편", r"무게감 ?있음"),
               ("보통", r"적당한 ?편", r"적당한 ?펀"),
               ("가벼움", r"가벼운 ?편", r"가녀운 ?편")],
    },
    "etmon": {
        "두께": [("얇음", "얇음", r"않음|잊은|잃은|얄음"),
               ("보통", "보통", "보동"), ("두꺼움", "두꺼움", "두꺼문")],
        "비침": [("없음", "없음", r"어음|이음|xs|us"),
               ("약간", "약간", r"악간|이긴"), ("있음", "있음", "이음")],
        "신축성": [("없음", "없음", r"어음|이음|xs|us"),
                ("약간", r"약간|보통", r"악간|브등"), ("좋음", r"많음|있음", r"마음|맞음|us")],
        "안감": [("없음", "없음", r"어음|이음|xs|us"), ("있음", "있음", "이음"), (None, "기모", "기므")],
    },
}


_STORED_CIRCLE_ROWS = {
    brand: {
        axis: re.compile(r"[ \t]+".join(
            rf"(?:(?P<p{i}>@)[ \t]*(?:{exact})|(?P<e{i}>{_STORED_CIRCLE_EMPTY})[ \t]*(?:{exact}|{damaged}))"
            for i, (_, exact, damaged) in enumerate(options)
        ))
        for axis, options in axes.items()
    }
    for brand, axes in _STORED_CIRCLE_LABELS.items()
}
NEW_OCR_CIRCLE_BRANDS = frozenset(_STORED_CIRCLE_ROWS)

# 같은 상품의 설명에 안감을 덧댔다고 직접 적은 문장이다.
OCR_LINING_PROSE = re.compile(
    r"(?m)^(?:[^\n]{1,80},[ \t]*)?안감을 적용해 완성도를 높였습니다\.[ \t]*$"
    r"|^비침을 고려해 안감을 덧대 디자인하였습니다\.[ \t]*$"
    r"|^[ \t]*(?:[-•][ \t]*)?(?:부드러운 (?:반바지 )?|체크 패턴 )"
    r"안감을 사용(?:하여|한)[^\n]{0,80}$"
)


def raw_lining_composition(text: str) -> bool:
    for match in _LINING_ROW.finditer(text):
        body = match[1].strip()
        if _lining_mix(body):
            return True
        # 쉼표 뒤 다음 줄까지 이어진 혼용률은 합이 100일 때만 읽는다.
        if body.endswith(",") and match.end() < len(text):
            start = match.end() + 1
            continuation = text[start:start + 90].partition("\n")[0].strip()
            if _lining_mix(f"{body} {continuation}"):
                return True
    return False


def ocr_circle_rows(text: str, brand: str):
    """선택 칸의 글자가 온전히 읽히는 매장별 서식만 받는다."""
    if not _OCR_MARK_ALLOWLIST or "@" not in text:
        return
    stored = []
    for index, row in enumerate(text.splitlines()):
        if row.count("@") != 1 or not (head := _OPTION_HEAD.match(row)):
            continue
        axis = _option_axis(head["key"])
        tail = row[head.end():].strip()
        rx = _STORED_CIRCLE_ROWS.get(brand, {}).get(axis)
        if rx and (match := rx.fullmatch(tail)):
            marks = tuple(match[f"p{i}"] or match[f"e{i}"] for i in range(3))
            picked = marks.index("@")
            # 이웃한 다른 축의 행을 먼저 기록해 에트몽의 표 문맥을 확인한다.
            stored.append((index, axis, _STORED_CIRCLE_LABELS[brand][axis][picked][0], marks, row.strip()))
        options = _CIRCLE_LABELS.get(axis) if brand == "bmuette" else None
        if not options or not (match := _CIRCLE_ROW.fullmatch(tail)):
            continue
        cells = [match[f"label{i}"] for i in range(3)]
        exact = [bool(re.fullmatch(label, cell)) for (_, label), cell in zip(options, cells)]
        picked = next(i for i in range(3) if match[f"mark{i}"] == "@")
        if not exact[picked] or sum(exact) < 2:
            continue
        # 다른 값 낱말이나 설명이 끼면 깨진 빈 칸으로 보지 않는다.
        if any(not ok and (len(cell.split()) > 2 or _CIRCLE_OTHER.search(cell))
               for ok, cell in zip(exact, cells)):
            continue
        marks = tuple(match[f"mark{i}"] for i in range(3))
        if _ocr_mark_allowed(brand, axis, marks):
            yield axis, options[picked][0], row.strip()
    for index, axis, value, marks, row in stored:
        if (_ocr_mark_allowed(brand, axis, marks)
                and (brand == "and-you" or any(axis != other and abs(index - j) <= 6
                                               for j, other, _, _, _ in stored))):
            yield axis, value, row


_SELECTED_CLASS = {"active", "checked", "is-active", "is-checked", "is-selected", "selected"}
_OPTION_CSS = re.compile(r"(?:^|(?<=\}))\s*\.([\w-]+)\s*\{([^{}]+)\}")


def _option_style(text):
    return dict((key.strip(), value.strip()) for part in text.lower().split(";")
                for key, separator, value in [part.partition(":")] if separator)


def html_option_rows(rows, css: str = ""):
    """같은 행의 선택지 셀에 직접 지정된 표시를 읽는다."""
    classes = {}
    for name, declarations in _OPTION_CSS.findall(re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
        classes.setdefault(name, {}).update(_option_style(declarations))
    for row in rows:
        cells = row.find_all(["th", "td"], recursive=False)
        if len(cells) < 3 or not (axis := _option_axis(cells[0].get_text(" ", strip=True))):
            continue
        labels, marks, bold, colours = [], [], [], []
        for cell in cells[1:]:
            label = cell.get_text(" ", strip=True)
            mark = cell.select_one("input[type=checkbox][checked], input[type=radio][checked]")
            if cell.select_one("img, svg, canvas") or cell.has_attr("hidden"):
                break
            tags = [cell, *cell.find_all(["span", "strong", "b", "font"])]
            style = {}
            for tag in tags:
                for name in tag.get("class", []):
                    style.update(classes.get(name, {}))
                style.update(_option_style(tag.get("style", "")))
            if style.get("display") == "none" or style.get("visibility") == "hidden":
                break
            checked = mark is not None or any(
                _SELECTED_CLASS.intersection(tag.get("class", []))
                or tag.get("aria-checked") == "true" or tag.get("aria-selected") == "true" for tag in tags)
            if m := _OPTION_MARK.match(label):
                checked, label = True, label[m.end():].strip()
            elif m := _OPTION_EMPTY.match(label):
                label = label[m.end():].strip()
            value = _OPTION_VALUE[axis].fullmatch(label)
            if not value:
                break
            labels.append(label)
            if checked:
                marks.append(len(labels) - 1)
            if (style.get("font-weight") in {"bold", "700", "800", "900"}
                    or any(tag.name in {"b", "strong"} for tag in tags)):
                bold.append(len(labels) - 1)
            colours.append((style.get("color", ""), style.get("background-color", "")))
        else:
            # 색으로만 다른 칸은 나머지 두 칸 이상에 색 지정이 없을 때만 받는다.
            colour = [i for i, c in enumerate(colours) if any(c)] if len(labels) >= 3 else []
            signals = [marks, bold if len(bold) < len(labels) else [], colour if len(colour) == 1 else []]
            picked = set().union(*signals)
            if len(picked) == 1:
                selected = picked.pop()
                serialized = axis + ": " + " / ".join(
                    ("✔ " if i == selected else "□ ") + label for i, label in enumerate(labels))
                if any(value is not None for _, value, _, _ in marked_option_rows(serialized)):
                    yield serialized


def fill_marked_options(inputs) -> dict:
    """출처끼리 맞는 표의 값만 모은다."""
    values = {}
    for text, ocr_brand in inputs:
        for axis, value, _, _ in marked_option_rows(text, ocr_brand=ocr_brand):
            values.setdefault(axis, set()).add(value)
    return {axis: next(iter(choices)) for axis, choices in values.items() if len(choices) == 1 and None not in choices}


# 계절감
SEAS = {"봄": r"봄|spring", "여름": r"여름|한여름|하계|summer|썸머|서머", "가을": r"가을|fall|autumn", "겨울": r"겨울|한겨울|winter|윈터"}
KEY = re.compile(r"계절감|계절|season|시즌|착용\s*시기|추천\s*계절", re.I)
TRANS = re.compile(r"간절기|환절기")
ALL = re.compile(r"사계절|올\s*시즌|all\s*season|4\s*계절|어느 계절", re.I)
SRX = {k: re.compile(v, re.I) for k, v in SEAS.items()}
NOT = re.compile(r"배송|세일|sale|이벤트|신상|오픈|입고|예약|발송|후기|리뷰|지난|시즌오프|off|특가|쿠폰|연휴|혜택|할인", re.I)
ORDER = ("봄", "여름", "가을", "겨울")
# 계절은 매장 글도 「~좋아요」「~네요」로 끝나는 일이 흔해서(etce 「사계절 편안하게 레이어링하기 좋아요」) REVIEW 보다 좁게 —
# 후기에만 있는 표시(리뷰 · 후기 · 별점 · 가린 이름 · 작성일 · 게시판 조회수 · 키/몸무게 · 평소 사이즈 · 스펙 칸에 담긴 후기 목록 '7': '…')만 본다.
REVIEW_HARD = re.compile(r"리뷰|후기|별점|★|평소\s*사이즈|구매했|재구매|몸무게|키\s*[:：]?\s*\d{3}|[가-힣a-z]\*{3,}|\d{2}\.\d{2}\.\d{2}|\d{4}-\d{2}-\d{2}"
                         r"|조회\s*\d|'\d{1,3}'\s*:\s*'[가-힣a-z][^']{10,}")   # 「'105': '55'」 같은 치수 칸은 후기가 아니다(legacy)
SEASON_RANGE = re.compile(r"(봄|여름|가을|겨울)\s*(?:부터|에서|~|-|–)\s*(봄|여름|가을|겨울)")
# 발매 컬렉션·룩북 이름에서만 계절을 지운다. 뒤에 별도로 적은 착용 계절은 남긴다.
RELEASE_SEASON = re.compile(
    r"(?:봄|여름|가을|겨울)(?:\s*(?:[-–~/·&,]|과|와)\s*(?:봄|여름|가을|겨울))*"
    r"\s*(?:시즌\s*)?(?:컬렉션|콜렉션|룩북|런웨이)")


def season_of(text: str) -> list:
    """매장이 글에 적은 계절(「계절감 겨울」 「간절기」 「여름 시즌」). 시즌 코드(26SS)는 쓰지 않는다 — 그건 products 칸에 이미 있다."""
    t = RELEASE_SEASON.sub(lambda m: " " * len(m[0]), (text or "").lower())
    got = set()
    # 후기 문장은 건너뛴다 — 산 사람 말은 매장 값이 아니다(feel_of 와 같은 REVIEW). 상세 글에 후기가 섞여 드는 매장에서
    # 「간절기에 아주 잘어울리고」(steady-everywear-1557 후기)가 봄 · 가을로 붙었다(2026-11-09 검수 표본).
    rev = lambda a, b: bool(REVIEW_HARD.search(t[max(0, a - 40):b + 40]))
    for m in KEY.finditer(t):
        w = t[m.end():m.end() + 24]
        if NOT.search(t[max(0, m.start() - 15):m.end() + 24]) or rev(m.start(), m.end()): continue
        if re.search(r"[ㅁ□■●○◎@]|\[\s*\]", w): continue
        hit = {k for k, r in SRX.items() if r.search(w)}
        if 0 < len(hit) < 4: got |= hit
    for m in TRANS.finditer(t):
        if not NOT.search(t[max(0, m.start() - 15):m.end() + 15]) and not rev(m.start(), m.end()): got |= {"봄", "가을"}
    # 「봄부터 여름까지」 「가을~겨울」 — 범위는 사이 계절까지 다 (아래 「…까지」 줄은 끝 계절만 잡았다, 2026-11-09)
    for m in SEASON_RANGE.finditer(t):
        if NOT.search(t[max(0, m.start() - 15):m.end() + 10]) or rev(m.start(), m.end()): continue
        a, b = ORDER.index(m.group(1)), ORDER.index(m.group(2))
        got |= {ORDER[(a + i) % 4] for i in range((b - a) % 4 + 1)}
    # 「겨울철」 「여름 시즌」 「봄, 가을에 입기」 — 간절기와 함께 적힌 것도 더한다(「간절기 아우터 및 겨울철 레이어드」)
    for m in re.finditer(r"(봄|여름|가을|겨울)(?:\s*[,·/&]\s*(봄|여름|가을|겨울))*\s*(?:철|시즌|에\s*(?:입기|착용|활용)|용|까지)", t):
        if not NOT.search(t[max(0, m.start() - 15):m.end() + 10]) and not rev(m.start(), m.end()):
            got |= set(re.findall(r"봄|여름|가을|겨울", m.group(0)))
    if not got and any(not rev(m.start(), m.end()) for m in ALL.finditer(t)): got = {"봄", "여름", "가을", "겨울"}
    return [s for s in ("봄", "여름", "가을", "겨울") if s in got]


# 표의 값 하나 또는 문장 전체가 맞을 때만 다른 저장 원문에서 빈 칸을 채운다.
_EXPLICIT_SPLIT = re.compile(
    r"(?<=[.!?。])\s+|[•*]|\s+[-/]\s+(?=(?:" +
    "|".join(rx.pattern for rx in _OPTION_KEYS.values()) + r")(?=[ \t:：|]))", re.I)
_OTHER_SECTION = re.compile(
    r"(?i)^[ \t#*\[<(]*(?:세탁(?:\s*및\s*주의사항|\s*방법|\s*안내)?|취급\s*시\s*주의사항|"
    r"모델(?:\s*정보|\s*사이즈|\s*착용\s*정보)?|상품\s*(?:후기|리뷰)|관련\s*상품|"
    r"코디\s*상품|care(?: instructions)?|washing instructions|model(?: info)?|reviews?|related products)"
    r"[ \t\]>)：:]*$")
_PRODUCT_SECTION = re.compile(
    r"(?i)^[ \t#*\[<(]*(?:상품\s*(?:설명|상세정보|정보제공고시)|제품\s*(?:설명|정보)|"
    r"혼용률|소재|product (?:description|details)|composition|materials?|fabric)[ \t\]>)：:]*$")
_EXPLICIT_SKIP = re.compile(
    r"(?:^|[\s/])(?:세탁(?:방법|안내)|취급\s*시\s*주의|착용\s*모델|모델\s*(?:착용|사이즈)|"
    r"코디\s*상품|함께\s*코디|관련\s*상품|추천\s*상품|상품\s*(?:후기|리뷰)|"
    r"wash(?:ing)? instructions|care instructions|model (?:wears|size)|related products)\b", re.I)
_PART_COMPOSITION = re.compile(
    r"(?i)^(?:제품\s*소재|소재|혼용률|fabric|material|composition)\s*[:：]\s*"
    r"\[(?:main|shell(?: [1-9])?|겉감)\].*?\[(?:lining|안감)\]\s*([^\[\]]+)(?=\[|$)")
_PARENTHETICAL_LINING = re.compile(r"(?i)\((?:lining|안감)\s*[:：]\s*([^\n()]{1,115})\)")


# 실측 행의 O/X는 매장이 글로 적은 안감 표기다. 그림에서 옮긴 선택 기호는 받지 않는다.
_LINING_SIZE_CELL = re.compile(
    r"(?i)(?:밑단(?:단면)?|허벅지(?:단면)?|엉덩이(?:단면)?)\s*\d+(?:\.\d+)?(?:\s*cm)?"
    r"\s*/\s*안감(?:\(바지\))?[ \t]+([OX])(?=\s*(?:$|(?:XS|S|M|L|XL|MODEL)\b|/))")
_LINING_SIZE_ABSENT = re.compile(r"(?i)안감(?:\(바지\))?[ \t]*[:：]?[ \t]*(?:X\b|없(?:음|습니다|다))")


def has_lined_size_rows(text: str) -> bool:
    marks = {m[1].upper() for m in _LINING_SIZE_CELL.finditer(text)}
    return marks == {"O"} and not _LINING_SIZE_ABSENT.search(text)


def parenthetical_lining(text: str) -> bool:
    # 다른 문장 속의 안감 조성은 「안감 없음」과 맞지 않는 근거로만 쓴다.
    return any(_lining_mix(match[1]) for match in _PARENTHETICAL_LINING.finditer(text))


_DOUBLE_NEGATION = re.compile(r"없지\s*않|않지\s*않|있지\s*않|않을\s*수|지\s*않은\s*편")
_NOTICE_EXTRA = {
    "두께": {"두꺼움": r"도톰|도톰한\s*편|두툼(?:한\s*편)?", "얇음": r"얇은\s*편"},
    "신축성": {"좋음": r"좋은|좋은\s*편|매우\s*좋음"},
    "비침": {"없음": r"전혀\s*없음", "약간": r"미세함"},
    "안감": {"있음": r"(?:전체|몸판|소매|부분)\s*있음"},
}
_EXPLICIT_PROSE = (
    ("두께", "두꺼움", r"(?:두께감(?:이|은)\s*(?:도톰|두툼)한|(?:도톰|두툼)한\s*두께감(?:을\s*가진)?)\s*(?:원단|소재|제품)입니다"),
    ("두께", "두꺼움", r"(?:도톰|두툼)한\s*두께감(?:의\s*(?:[가-힣]+\s+){0,2}(?:원단|소재))?"),
    ("두께", "두꺼움", r"두께감(?:이|은)\s*(?:도톰|두툼|두꺼운 편)(?:합니다|입니다)"),
    ("두께", "얇음", r"두께감(?:이|은)\s*얇(?:습니다|은\s*편입니다)"),
    ("두께", "보통", r"두께감(?:이|은)\s*(?:적당합니다|보통입니다)"),
    ("비침", "없음", r"비침(?:이|은)\s*(?:전혀\s*)?없(?:습니다|어요|는\s*편입니다)|비치지\s*않습니다"),
    ("비침", "약간", r"비침(?:이|은)\s*(?:약간|살짝|조금)\s*있(?:습니다|어요)|(?:약간|살짝|조금)\s*비칩니다"),
    ("비침", "있음", r"비침(?:이|은)\s*있(?:습니다|어요)"),
    ("신축성", "좋음", r"신축성(?:이|은)\s*(?:(?:매우\s*)?좋습니다|뛰어납니다|우수합니다)"
     r"|신축성(?:이)?\s*(?:좋은|뛰어난|우수한)\s*(?:원단|소재)(?:입니다|\s*사용)?"),
    ("신축성", "없음", r"신축성(?:이|은)\s*(?:전혀\s*)?없(?:습니다|어요)"),
    ("신축성", "약간", r"신축성(?:이|은)\s*(?:약간|살짝|조금)\s*있(?:습니다|어요)"),
    ("안감", "있음", r"안감(?:이|은)\s*있(?:습니다|어요)|(?:전체|전면|부분)\s*안감(?:을\s*(?:덧댔습니다|사용했습니다)|\s*사용)?"
     r"|안감을\s*(?:덧댔습니다|더했습니다|사용했습니다)"
     r"|(?:안쪽 전체|몸판 전체)에\s*(?:[가-힣]+\s+){0,3}안감을\s*(?:덧대어|더해|사용해),?"
     r"\s*(?:[가-힣]+\s+){0,12}(?:착용감|마찰|보온성)[가-힣 ,]+(?:습니다|집니다)"),
    ("안감", "없음", r"안감(?:이|은)\s*없(?:습니다|어요)"),
    ("무게", "가벼움", r"무게감(?:이|은)\s*가볍습니다"),
    ("무게", "무거움", r"무게감(?:이|은)\s*(?:무겁습니다|묵직합니다)"),
    ("광택", "약간", r"광택(?:감)?(?:이|은)\s*(?:약간\s*있습니다|은은합니다)"),
    ("광택", "없음", r"광택(?:감)?(?:이|은)\s*없습니다"),
)
_EXPLICIT_PROSE = tuple((axis, value, re.compile(pattern)) for axis, value, pattern in _EXPLICIT_PROSE)
_SEASON_NAMES = r"봄|여름|가을|겨울|사계절"
_SEASON_LIST = rf"(?:{_SEASON_NAMES})(?:\s*(?:과|와|[/,·&])\s*(?:{_SEASON_NAMES}))*"
_EXPLICIT_SEASON = re.compile(
    rf"(?:(?:착용\s*(?:계절|시기)|추천\s*계절|계절감)\s*[:：]\s*"
    rf"({_SEASON_LIST})"
    rf"|({_SEASON_LIST})\s*(?:에\s*)?(?:입기|착용하기)\s*좋(?:습니다|아요|은\s*(?:제품|아이템)입니다)"
    rf"|((?:{_SEASON_NAMES}))\s*착용(?:이)?\s*가능합니다)")
_FEEL_POSSIBLE = re.compile(
    "|".join(KEYS.values()) + r"|elasticity|transparency|비치|계절|착용|간절기|환절기|\bunlined\b", re.I)


def explicit_rows(text: str, *, spec: bool = False):
    """상품별 저장 글의 독립된 단일 값과 근거를 돌려준다."""
    if not _FEEL_POSSIBLE.search(text):
        return
    excluded_section = False
    for line in text.splitlines():
        if _OTHER_SECTION.fullmatch(line):
            excluded_section = True
        elif _PRODUCT_SECTION.fullmatch(line):
            excluded_section = False
        if excluded_section:
            continue
        # 관리·모델·다른 상품 안내가 붙은 줄의 짧은 조각은 상품 설명으로 쓰지 않는다.
        if len(line) > 1200 or _EXPLICIT_SKIP.search(line) or REVIEW_HARD.search(line) or CARE.search(line):
            continue
        if spec and (label := _PART_COMPOSITION.match(line)) and _lining_mix(label[1]):
            yield "안감", "있음", line.strip(), "조성"
        for raw in _EXPLICIT_SPLIT.split(line):
            excerpt = raw.strip(" \t-•*")
            if not excerpt or len(excerpt) > 140 or _DOUBLE_NEGATION.search(excerpt):
                continue
            cell = excerpt.rstrip(".。")
            if head := _OPTION_HEAD.match(cell):
                axis = _option_axis(head["key"])
                body = cell[head.end():].strip()
                # 신축성 유무와 정도, 무게 유무와 무거움은 같은 뜻이 아니다.
                if axis == "신축성" and re.fullmatch(r"(?:신축성\s*)?있음|보통|moderate|yes", body, re.I):
                    continue
                if axis == "무게" and re.fullmatch(r"무게감\s*있음", body):
                    continue
                value = _OPTION_VALUE[axis].fullmatch(body)
                if value:
                    yield axis, tuple(_OPTION_LABELS[axis])[int(value.lastgroup[1:])], excerpt, "표"
                    continue
                for label, pattern in _NOTICE_EXTRA.get(axis, {}).items():
                    if re.fullmatch(pattern, body):
                        yield axis, label, excerpt, "표"
                        break
                if axis == "안감" and _lining_mix(body):
                    yield axis, "있음", excerpt, "조성"
            elif _NO_LINING_ROW.fullmatch(cell):
                yield "안감", "없음", excerpt, "명시"
            for axis, value, pattern in _EXPLICIT_PROSE:
                if pattern.fullmatch(cell):
                    yield axis, value, excerpt, "명시"
                    break
            if match := _EXPLICIT_SEASON.fullmatch(cell):
                seasons = set(re.findall(_SEASON_NAMES, next(v for v in match.groups() if v)))
                if "사계절" in seasons:
                    seasons.update(ORDER)
                kind = "표" if match[1] else "명시"
                yield "계절", tuple(s for s in ORDER if s in seasons), excerpt, kind
