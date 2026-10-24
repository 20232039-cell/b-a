"""상품 실측을 읽기 전에 모델 몸 치수 구간을 가린다."""
import re
from functools import lru_cache

BODY_LABEL = {
    "chest": "가슴", "bust": "가슴", "가슴": "가슴",
    "waist": "허리", "허리": "허리",
    "hip": "엉덩이", "hips": "엉덩이", "힙": "엉덩이", "엉덩이": "엉덩이",
}
_NUMBER = r"\d{2,3}(?:[.,]\d{1,2})?(?![\d.,]\d)"
_UNIT = r'(?:(?:c|¢)m(?![a-z])|㎝|inches\b|inch\b|in\b|인치|["“”″])'
_SEP = r"[\s/,|·;–—\-\ufeff\u200b]*"
HEIGHT = re.compile(rf"(?i)(?:(?<![\w])|(?<=fitting)|(?<=모델))(?:h[ \t]*eigh[ \t]*t?|hegith?|heigth|키|신장)\s*[:：_\-]?\s*(1[4-9]\d(?:[.,]\d{{1,2}})?)(?:\s*{_UNIT})?(?![\d.])")
# 「MODEL FEMAIL 172CM … M SIZE MALE 182CM …」처럼 두 모델을 나란히 적기도 한다.
_SEX = r"(?:female|femail|male|women|men)"
_HEAD = re.compile(rf"(?i)(?<![\w])(?:(?:model|모델)\s*(?:size|info(?:rmation)?|spec|사이즈|정보|착용)?"
                   rf"(?:\s+(?:{_SEX}|eight))?|{_SEX})"
                   rf"\s*(?:\([^()\n]{{1,12}}\)|\])?\s*[:：\-]?\s*(1[4-9]\d(?:[.,]\d{{1,2}})?)(?:\s*{_UNIT})?(?![\d.])")

PAIR = re.compile(rf"(?i){_SEP}({'|'.join(BODY_LABEL)})(?:[ \t]*(?:둘레|circumference))?\s*[:：_\-]?\s*({_NUMBER})(?:[ \t]*{_UNIT})?(?:[ \t]*\(\d{{2}}(?:\.\d{{1,2}})?[ \t]*(?:inch|in|[\"“”″])\))?")
_WEIGHT = re.compile(rf"(?i){_SEP}(?:weight|몸무게|체중)?\s*[:：]?\s*\d{{2,3}}(?:\.\d{{1,2}})?\s*kg\b")


_SHOE = re.compile(rf"(?i){_SEP}(?:신발|발\s*사이즈|shoes?(?:\s*size)?|foot)\s*[:：]?\s*\d{{2,3}}")
_DRESS = re.compile(rf"(?i){_SEP}dress[ \t]*[:：][ \t]*\d{{2,3}}(?!\d)")


def model_runs(text: str):
    """키 바로 뒤의 몸 치수만 잡는다. 이어지는 옷 표의 라벨과 값은 남긴다."""
    for height in sorted([*HEIGHT.finditer(text), *_HEAD.finditer(text)], key=lambda m: m.start()):
        weight = _WEIGHT.match(text, height.end())
        start = weight.end() if weight else height.end()
        dress = _DRESS.match(text, start)
        pos = dress.end() if dress else start
        pairs = []
        labels = set()
        while pair := PAIR.match(text, pos):
            label = BODY_LABEL[pair[1].lower()]
            if label in labels:
                break
            labels.add(label)
            pairs.append((label, float(pair[2].replace(",", "."))))
            pos = pair.end()
        # 몸 치수가 하나뿐이어도 바로 뒤가 신발 치수면 사람 소개다 — 「키: 187CM / Waist : 28IN / 신발 : 275MM」
        # (ordinary-people 2475 · 2480, 2027-01-02: 상의에 「허리 28.1」이 옷 치수로 들어갔다).
        if len(labels) >= 2 or (labels and _SHOE.match(text, pos)):
            yield height, start, pos, pairs


def blank_model_runs(text: str) -> str:
    # 반복되는 매장 안내는 다시 읽지 않는다. 긴 원문은 캐시에 넣지 않는다.
    return _blank_model_runs_cached(text) if len(text) <= 4096 else _blank_model_runs(text)


def _blank_model_runs(text: str) -> str:
    for height, _, end, _ in reversed(list(model_runs(text))):
        # 줄바꿈을 남겨 표의 행 경계를 지킨다.
        text = text[:height.start()] + re.sub(r"[^\r\n]", " ", text[height.start():end]) + text[end:]
    return text


_blank_model_runs_cached = lru_cache(maxsize=2048)(_blank_model_runs)


_MODEL_TITLE = re.compile(r"(?i)(?:model|모델)(?:[ \t]*(?:name|size|info|spec|이름|사이즈|정보|착용))?")
_HEIGHT_TITLE = re.compile(r"(?i)(?:height|키|신장)(?:\s*\(?cm\)?)?")


def model_grid_header(cells: list[str]) -> bool:
    """모델 이름과 키가 있는 몸 치수표의 머리인지 확인한다."""
    titles = {cell.lower().strip(" []()") for cell in cells}
    return (any(_MODEL_TITLE.fullmatch(t) for t in titles)
            and any(_HEIGHT_TITLE.fullmatch(t) for t in titles)
            and len({BODY_LABEL[t] for t in titles if t in BODY_LABEL}) >= 2)
