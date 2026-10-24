"""상품명 괄호 표지의 뜻과 매칭 때 뗄 수 있는 범위."""
from __future__ import annotations

import re
import unicodedata

BRACKET = re.compile(r"\[[^\[\]]*\]|\([^()]*\)|【[^【】]*】|（[^（）]*）|［[^［］]*］")
GENDER = {
    "m": "men", "men": "men", "mens": "men", "man": "men", "맨": "men", "남성용": "men",
    "w": "women", "women": "women", "womens": "women", "woman": "women",
    "우먼": "women", "여성용": "women", "uni": "unisex", "unisex": "unisex",
}
# 괄호 안 전체가 안내 문구일 때만 뗀다. 라인·제작 상태·시즌·구성은 그대로 읽는다.
TOKEN_CLASSES = tuple((kind, re.compile(pattern)) for kind, pattern in [
    ("condition", r"sample(?: sale)?|샘플(?: 세일)?|fitting sale|리퍼브|리퍼비시|refurb(?: sale)?|b[ -]?grade|b\s*품"),
    ("set", r"set(?:[ -]?up)?|세트|셋업|\d+\s*(?:pack|팩)|\d+\s*\+\s*\d+"),
    ("season", r"(?:\d{2}[' ]?)?(?:ss|fw|aw|ps|wi|s/s|f/w)(?:[ ' ]?\d{2})?"),
    ("size", r"size\s*[:=]?\s*.+|기장선택|사이즈 추가|xxs|xs|s|l|xl|xxl|xxxl|free|one size"),
    ("color_count", r"\d{1,2}\s*(?:colou?rs?|컬러|색상?)"),
    ("line", r".*(?:콜라보|협업).*|.*\s[x×]\s.*|.*\b(?:edition|collection line)\b.*"),
    ("promotion", r"\d{1,2}%\s*(?:off|sale|할인|쿠폰)?|[가-힣 ,·/]{1,32}\s*(?:pick|픽|착용)[💗💕💖🤍🖤❤\ufe0f]*|director['’]s pick|"
                  r"아울렛|라스트 찬스|파이널세일|쿠폰미적용|limited price|time sale|sale"),
    ("launch", r"(?:0?[1-9]|1[0-2])[./-](?:0?[1-9]|[12][0-9]|3[01])\s+(?:am|pm)\s*(?:0?[1-9]|1[0-2]):[0-5][0-9]"),
    ("shipping", r"(?:당일|즉시|순차|예약|빠른|무료)\s*(?:발송|배송|출고)|예약|"
                 r"(?:(?:xs|s|m|l|xl)\s+)?(?:\d{1,2}\s*[/.-]\s*\d{1,2}|\d{1,2}월\s*\d{1,2}일)\s*(?:이후\s*)?"
                 r"(?:예약|순차)?\s*(?:발송|배송|출고)|영업일 기준 \d{1,2}(?:-\d{1,2})?일 이내 출고|예약\s*(?:배송|발송|출고) \d{1,2}/\d{1,2}(?:-\d{1,2})?"),
    ("status", r"(?:\d+(?:st|nd|rd|th|차)\s*)?(?:re-?stock|re-?order|리오더|재입고)|"
               r"\d+(?:st|nd|rd|th|차)|pre-?order|last\s+(?:one|stock|piece)|라스트\s*피스|품절"),
])
NOISE = frozenset({"promotion", "shipping", "status"})


def token_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def token_class(text: str) -> str:
    value = token_text(text)
    if value in GENDER:
        return "gender"
    return next((kind for kind, pattern in TOKEN_CLASSES if pattern.fullmatch(value)), "")


def strip_noise(name: str, *, launch: bool = False) -> str:
    """양끝에 이어진 괄호에서 안내 표지만 뗀다."""
    noise = NOISE | {"launch"} if launch else NOISE
    n = (name or "").strip()
    original = n
    removed = False
    prefix = []
    while m := BRACKET.match(n):
        if token_class(m[0][1:-1]) not in noise:
            prefix.append(m[0])
        else:
            removed = True
        n = n[m.end():].lstrip()
    # 이름 전체가 괄호라면 상품 이름을 그대로 둔다.
    if not n:
        return (name or "").strip()
    suffix = []
    while m := _LAST.search(n):
        if token_class(m[0][1:-1]) not in noise:
            suffix.append(m[0])
        else:
            removed = True
        n = n[:m.start()].rstrip()
    return " ".join([*prefix, n, *reversed(suffix)]) if removed else original


_LAST = re.compile(f"(?:{BRACKET.pattern})$")
