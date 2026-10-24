"""상품 자체의 속성을 설명하지 않는 글의 범위를 찾는다."""

import re


_RELATED = re.compile(
    r"(?im)(?<![\w])(?:related[ \t]+(?:products?|items?)|recommend(?:ed)?[ \t]+(?:products?|items?)"
    r"|with[ \t]+items?|(?<!\w)styled[ \t]+with|함께[ \t]*(?:코디한|착용한|구매한)[ \t]*상품"
    r"|(?:연관|관련|추천|코디)[ \t]*상품|추가[ \t]*구성[ \t]*상품)(?![\w])"
)
_LIST_END = re.compile(
    r"(?im)\b(?:review(?:s|\s+write)?|q\s*&\s*a|store contact us|product details?|size (?:guide|chart)"
    r"|description|composition|materials?|fabric|details?|care instructions?)\s*(?=[:：\n]|write\b|list\b|see\s+all\b|$)"
    r"|\b(?:store contact us|(?:product|item)[ \t]+(?:info(?:rmation)?|name)"
    r"|description\s+fabric|fabric\s*&\s*care|size\s+and\s+measurements)\b|(?<![가-힣])(?:제품관리|상품\s*상세\s*정보|제품\s*상세\s*설명"
    r"|배송\s*(?:안내|정보)|교환\s*/\s*반품|후기작성|19세 미만|소재\s*[:：]|혼용률\s*[:：])"
    r"|(?<![가-힣])(?:상품명|상품간략설명|상품요약정보|판매가)(?=[ \t:]|$)"
    r"|(?:^|\n)[ \t]*[-•]?[ \t]*(?:겉감|안감|실측|사이즈표|상품\s*설명)\s*[:：]"
)
_LIST_ITEM_END = re.compile(
    r"(?i)(?:₩|KRW\s*|\bUSD\s*|\$)\d[\d,]*(?:\.\d{2})?|\d[\d,]*\s*원"
    r"|(?<!\d)\d{1,3},\d{3}(?!\d)|품절(?:\s*\(sold out!?\))?|\bsold out\b"
    r"|\b\d+ in stock\b"
)
# 가격과 가격 사이에 본품 설명이 나오면 뒤의 판매가까지 따라가지 않는다.
_LIST_PROSE = re.compile(
    r"(?i)[•▪⦁]|(?<![가-힣])(?:겉감|안감|혼용률|제품 소재|본품)\s*[:：]"
    r"|\b(?:cotton|wool|linen|polyester|nylon|silk|rayon|acrylic|shell|lining)\s*[:：]?\s*\d{1,3}\s*%"
    r"|(?:면|울|나일론|나이론|폴리에스터)\s*\d{1,3}\s*%"
    r"|[가-힣](?:습니다|합니다|됩니다|입니다)(?=[\s.!?]|$)"
)
_LIST_BULLETS = re.compile(r"(?:[ \t]*\n[ \t]*[-•▪][ \t]+[^\n]+){2,}")
_POLICY = re.compile(
    r"(?im)(?:교환\s*(?:[·/,]|및|또는)\s*(?:반품|환불)|반품\s*(?:및|또는)\s*교환)"
    r"[^.!?\n]{0,65}?(?:불가능|불가|제한)[^.!?\n]{0,45}?"
    r"(?:\.?[ \t]*\([^()\n]{0,130}(?:훼손|제거|세탁)[^()\n]{0,80}\)|"
    r"(?=\s*(?:[.!?]|$)))"
    r"|(?:\[\s*)?교환\s*[/·]\s*반품\s*불가한\s*경우\s*\]"
    r"[^\n]{0,650}?(?=\s*\[\s*(?:배송|교환|반품)\s*\]|\n|$)"
    r"|(?:택|라벨|tag|label)\s*(?:제거|탈착|훼손)[^.!?\n]{0,60}?"
    r"(?:교환|반품|환불)[^.!?\n]{0,30}?(?:불가|제한|불가능)"
    r"|(?:세탁|건조)\s*(?:부주의|과실)[^.!?\n]{0,80}?"
    r"(?:책임지지|책임을\s*지지|보상\s*(?:불가|제외)|교환\s*및\s*반품\s*불가)"
)
_POLICY_CLOSE = re.compile(r"^[^()（）\n]*[)）]")
_POLICY_OWN = re.compile(
    r"(?i)(?<![가-힣])(?:상품명|상품간략설명|상품요약정보|판매가|할인판매가)(?=[ \t:]|$)"
    r"|(?:겉감|안감|혼용률|제품[ \t]*소재|본품)\s*[:：]"
    r"|\b(?:product[ \t]+info(?:rmation)?|composition|material|fabric)[ \t]*[:：]"
)
_MENU_ITEM = (
    r"(?:tops?|bottoms?|outer(?:wear)?|jackets?|coats?|shirts?|knit(?:wear)?|cardigans?|"
    r"pants|denim|skirts?|dresses|sleeveless|short sleeves?|long sleeves?|accessories|"
    r"상의|하의|아우터|자켓|재킷|코트|셔츠|니트|카디건|가디건|바지|팬츠|데님|스커트|원피스|민소매|반팔|긴팔|잡화)"
)
_MENU = re.compile(
    rf"(?im)^\s*(?:[-•][ \t]*)?(?:(?:분류|카테고리|사이즈[ \t]*가이드|"
    rf"size[ \t]*guide|categories)[ \t]*[:：][ \t]*)?{_MENU_ITEM}"
    rf"(?:[ \t]*[,|/>][ \t]*{_MENU_ITEM}){{2,}}[ \t]*$"
)
_GARMENT = (
    r"(?:티셔츠|셔츠|민소매|슬리브리스|나시(?:티)?|탱크탑|반팔|긴팔|"
    r"이너(?:웨어)?|아우터|스웨트셔츠|맨투맨|니트|스웨터|가디건|카디건|"
    r"후디|후드티|베스트|조끼|블라우스|탑|드레스|원피스|"
    r"팬츠|레깅스|바지|반바지|쇼츠|청바지|데님|스커트|치마|"
    r"코트|재킷|자켓|블레이저|점퍼|블루종|트렌치코트)"
)
_PARTNER_MOD = (
    r"(?:얇은|두꺼운|기본|심플한|다양한|가벼운|오버사이즈|오버핏|슬림핏|와이드|"
    r"비침[ \t]+있는|신축성[ \t]+좋은|안감[ \t]+있는|안감[ \t]+없는|"
    r"긴팔|반팔|민소매|슬리브리스|크롭|긴|짧은|롱|숏|"
    r"화이트|블랙|컬러|흰|검은|스트라이프|체크|데님|린넨|울|코튼|가죽|레더|"
    r"플리츠|카고|버뮤다|워싱|라운드넥|브이넥|하이넥)"
)
_PARTNER = rf"(?:{_PARTNER_MOD}[ \t]*){{0,3}}{_GARMENT}"
_PARTNER_LIST = rf"{_PARTNER}(?:(?:[ \t]*[,·/][ \t]*|(?:이나|나|와|과)[ \t]+){_PARTNER}){{0,4}}"
_STYLE_KO = re.compile(
    rf"(?<!\w){_PARTNER_LIST}(?=[ \t]*(?:등[ \t]*)?(?:"
    rf"(?:의)?[ \t]*위에(?:[ \t]|[,.;]|$)"
    rf"|(?:와|과)[ \t]*(?:함께[ \t]*(?:매치|코디|착용|입|레이어|스타일|연출|(?=[,.!?]|$))|매치|코디|레이어[드딩])"
    rf"|(?:를|을)?[ \t]*레이어[드딩](?:해|하|했|[ \t]*등[ \t]*다양한[ \t]*스타일링)))"
    rf"|(?<=이너로)[ \t]+{_PARTNER_LIST}(?=[ \t]*(?:를|을)?[ \t]*(?:입|착용|매치|코디))"
)
_STYLE_ABOVE = re.compile(r"^[ \t]*(?:의)?[ \t]*위에(?=[ \t,.;]|$)")
_STYLE_WEARING = re.compile(
    r"^[ \t]*(?:의)?[ \t]*위에[ \t]+"
    r"(?:(?:가볍게|편하게|자연스럽게|간편하게|살짝|겹쳐|함께)[ \t]*){0,3}"
    r"(?:걸치|걸쳐|착용|레이어|코디|매치|입(?:기|고|는|어|었|으|을|자|지|습|니|게)|스타일링|둘러)"
)
_STYLE_IMITATION = re.compile(
    r"(?:레이어[드딩][ \t]*(?:하(?:여|고)?|한|해(?:서)?)?[ \t]*(?:입은[ \t]*)?"
    r"|겹쳐[ \t]*입은[ \t]*)"
    r"(?:듯|것[ \t]*(?:처럼|같은))"
)
_STYLE_OWN_LAYER = re.compile(
    r"^[ \t]*(?:을|를)[ \t]*레이어드(?:해(?:서)?|하여)[^,]{0,60}"
    r"(?:하나의[ \t]*아이템|한[ \t]*벌|일체형)"
)
_STYLE_EN = re.compile(
    r"(?i)\b(?:layer(?:ed|ing)?\s+(?:over|under|with)|(?:pair|styled?|wear)\s+(?:it\s+)?with)"
    r"\s+(?:an?\s+|the\s+|your\s+)?"
    r"(?P<partner>(?:(?:simple|white|black|striped|checked|cotton|wool|leather|knit|silk|floral|"
    r"wide[- ]leg|long[- ]sleeve[d]?|short[- ]sleeve[d]?|sleeveless|oversized|cropped|denim|"
    r"matching|lightweight|fitted|slim|ribbed|sheer|transparent|stretchy|thin|heavy|lined|unlined|thick|loose)\s+){0,4}"
    r"(?:t-?shirts?|tees?|tank(?:\s+tops?)?|tops?|shirts?|turtlenecks?|blouses?|sweaters?|knits?|"
    r"cardigans?|jackets?|coats?|blazers?|hoodies|hoodie|sweatshirts?|trousers|pants|jeans|"
    r"shorts|dresses|skirts?|leggings|vests?))\b"
)
_STYLE_EN_DESIGN = re.compile(
    r"(?i)\b(?:two[- ]layer(?:ed)?|layered[- ]effect)[ \t]+design[ \t]+(?:with|featuring)\b[^.!?\n]{0,70}$"
)
_MODEL = re.compile(
    r"(?im)^[ \t]*(?:모델[ \t]*(?:착용(?:[ \t]*(?:상품|아이템))?|코디(?:[ \t]*상품)?)|"
    r"model[ \t]+wears)[ \t]*[:：][ \t]*"
    r"(?P<items>[^\n]{2,150})$"
)
_MODEL_SLOT = re.compile(
    r"(?i)^(?P<kind>팬츠|바지|스커트|데님|셔츠|니트|이너|상의|아우터|원피스|재킷|자켓|"
    r"pants|trousers|skirt|shirt|knitwear|inner|top|outerwear|dress|jacket)"
    r"(?:[ \t]*[:：-][ \t]*|[ \t]+)(?P<name>\S.*)$"
)
_MODEL_CATEGORY = {
    "팬츠": {"Pants", "Denim"}, "바지": {"Pants", "Denim"},
    "pants": {"Pants", "Denim"}, "trousers": {"Pants", "Denim"}, "데님": {"Pants", "Denim"},
    "스커트": {"Skirts"}, "skirt": {"Skirts"}, "셔츠": {"Shirts", "Tops"},
    "shirt": {"Shirts", "Tops"}, "니트": {"Knitwear", "Tops"}, "knitwear": {"Knitwear", "Tops"},
    "이너": {"Tops", "Knitwear", "Shirts"}, "inner": {"Tops", "Knitwear", "Shirts"},
    "상의": {"Tops", "Knitwear", "Shirts"}, "top": {"Tops", "Knitwear", "Shirts"},
    "원피스": {"Dresses"}, "dress": {"Dresses"}, "아우터": {"Outerwear"},
    "outerwear": {"Outerwear"}, "자켓": {"Outerwear"}, "재킷": {"Outerwear"}, "jacket": {"Outerwear"},
}
_MODEL_DIVIDER = re.compile(r"[^/|;]+")


def attribute_blocks(text, *, category=""):
    """근거가 다른 상품·공용 안내에 속하는 부분의 위치를 돌려준다."""
    lower = text.lower()
    headings = (list(_RELATED.finditer(text)) if any(cue in lower for cue in (
        "related", "recommend", "with", "상품",
    )) else ())
    for index, heading in enumerate(headings):
        limit = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        tail = text[heading.end():min(limit, heading.end() + 1800)]
        stop = _LIST_END.search(tail)
        tail = tail[:stop.start()] if stop else tail
        end = 0
        for price in _LIST_ITEM_END.finditer(tail):
            # 품절·가격 다음의 상품명만 잇는다. 먼 곳의 실측·본문 숫자까지 따라가지 않는다.
            if price.start() - end > 180 or _LIST_PROSE.search(tail, end, price.start()):
                break
            end = price.end()
        if end:
            yield "관련 상품 목록", heading.start(), heading.end() + end
        elif bullets := _LIST_BULLETS.match(tail):
            yield "관련 상품 목록", heading.start(), heading.end() + bullets.end()
    if any(cue in text for cue in ("교환", "반품", "세탁", "건조", "생산")):
        for match in _POLICY.finditer(text):
            start, end = match.span()
            # 한 줄로 붙어 들어온 상품명·판매가·소재 표시는 안내에 딸려 있지 않다.
            own = _POLICY_OWN.search(text, start, end)
            closing = _POLICY_CLOSE.match(match.group())
            if own:
                end = own.start()
            if closing:
                end = min(end, start + closing.end())
            yield "배송·반품 안내", start, end
    if any(delimiter in text for delimiter in (",", "|", "/", ">")):
        for match in _MENU.finditer(text):
            yield "분류·사이즈 메뉴", *match.span()
    if any(cue in text for cue in ("위에", "함께", "매치", "코디", "레이어", "이너로")):
        for match in _STYLE_KO.finditer(text):
            # 본품 원단 위의 가공이나 겹쳐 입은 것 같은 한 벌의 디자인을 남긴다.
            following = re.split(r"[.!?\n•▪]", text[match.end():match.end() + 100], maxsplit=1)[0]
            if _STYLE_ABOVE.match(following) and not _STYLE_WEARING.match(following):
                continue
            if _STYLE_IMITATION.search(following) or _STYLE_OWN_LAYER.match(following):
                continue
            yield "다른 옷 코디", *match.span()
    if any(cue in lower for cue in ("layer", "with")):
        for match in _STYLE_EN.finditer(text):
            # 두 겹으로 만든 제품의 안쪽 옷도 판매 상품의 일부다.
            if not _STYLE_EN_DESIGN.search(text, max(0, match.start() - 95), match.start()):
                yield "다른 옷 코디", *match.span("partner")
    if category and category != "Suiting":
        for match in _MODEL.finditer(text):
            for segment in _MODEL_DIVIDER.finditer(match["items"]):
                part = _MODEL_SLOT.match(segment.group().lstrip())
                # 같은 품목이나 셋업의 착용 정보는 판매 상품의 구성일 수 있다.
                if part and category not in _MODEL_CATEGORY[part["kind"].lower()]:
                    start = match.start("items")
                    yield "다른 옷 코디", start + segment.start(), start + segment.end()


def without_attribute_blocks(text, blocks=None, *, category=""):
    """다른 옷 이름을 뺄 때 줄바꿈과 앞뒤 본품 설명을 지킨다."""
    if blocks is None:
        blocks = attribute_blocks(text, category=category)
    parts = []
    end = 0
    for _, start, stop in sorted(blocks, key=lambda block: block[1]):
        if stop <= end:
            continue
        start = max(start, end)
        parts.append(text[end:start])
        parts.append(re.sub(r"[^\n]", " ", text[start:stop]))
        end = stop
    return "".join(parts) + text[end:] if parts else text
