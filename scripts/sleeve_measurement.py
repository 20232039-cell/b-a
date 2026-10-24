"""뒤에서 채우는 소매값을 본품 실측표와 대조한다."""

import csv
import json
import re
from collections import defaultdict

from crawl_cafe24 import is_item_bundle, name_sleeve, refinement_description


_LENGTH = re.compile(r"^(?:소매(?:장|길이|기장)?|sleeve(?:length)?)$", re.I)
_OTHER_LENGTH = re.compile(r"소매|화장|팔길이|sleeve|raglan", re.I)
_WIDTH = re.compile(r"^(?:소매(?:통|단(?:면)?|밑단|끝단면|넓이|너비|부리|입구)|sleeve(?:width|opening))$", re.I)
_AMBIGUOUS_NAME = re.compile(
    r"레이어드|겹소매|이중소매|래글런|레글런|나그랑|캐미솔|나시|슬립\s*원피스|베스트|케이프|오프\s*숄더|"
    r"\b(?:layer\w*|double|raglan|camisole|vest|slip\s+dress|bolero|convertible|cape|off[- ]?shoulder)\b", re.I
)
_AMBIGUOUS_BODY = re.compile(
    r"(?:반팔|긴팔|롱\s*슬리브|하프\s*슬리브).{0,22}(?:레이어드|겹쳐|탈착)|"
    r"(?:소매|슬리브).{0,12}(?:탈착|핑거\s*홀)|"
    r"홀터넥.{0,22}착용 가능|\b(?:layered|detachable|raglan)\s+sleeves?\b", re.I
)
_ITEM = {"하프셔츠": "반팔", "캐미솔": "슬리브리스", "튜브탑": "슬리브리스",
         "브라탑": "슬리브리스", "베스트": "슬리브리스", "패딩베스트": "슬리브리스",
         "슬립원피스": "슬리브리스"}
_LIMITS = {"롱슬리브": (8, 26.5), "반팔": (56, 80)}


def sleeve_candidate(value, entry):
    if (value not in _LIMITS or entry.get("source") not in {"html", "manual"} or entry.get("size_parts")
            or (entry.get("ranges") or {}).get("소매길이") or (entry.get("ranges") or {}).get("화장")):
        return False
    sizes = entry.get("sizes") or {}
    vals = sizes.get("소매길이")
    lo, hi = _LIMITS[value]
    return bool(vals and len(vals) >= 2 and not sizes.get("화장")
                and all(isinstance(x, (int, float)) and lo <= x <= hi for x in vals)
                and (value != "롱슬리브" or min(vals) <= 26))


def sleeve_conflicts(value, entry, row, raw, *, has_parts=False, description=""):
    if not sleeve_candidate(value, entry):
        return False
    name = row.get("name") or ""
    item = row.get("item_type") or ""
    if (row.get("category") not in {"Tops", "Knitwear", "Shirts", "Outerwear"}
            or (value == "반팔" and row.get("category") == "Knitwear")
            or value in {name_sleeve(name), _ITEM.get(item, item)}
            or _AMBIGUOUS_NAME.search(name) or _AMBIGUOUS_BODY.search(description)
            or is_item_bundle(name, entry, has_parts, description)):
        return False
    # 정리된 표만으로는 겹소매가 잘렸는지 알 수 없다. 본품 표의 소매 길이 줄 하나와 모든 칸이 맞아야 한다.
    series = [values for label, values in raw.items()
              if _OTHER_LENGTH.search(label) and not _WIDTH.fullmatch(re.sub(r"\s", "", label))]
    labels = [label for label in raw if _LENGTH.fullmatch(re.sub(r"\s", "", label))]
    return len(series) == len(labels) == 1 and series[0] == entry["sizes"]["소매길이"]


def blocked_sleeves(data, sizes, candidates, rows=None):
    """실측과 먼저 부딪힌 상품만 매장별 원표에서 확인한다."""
    candidates = {(u, v) for u, v in candidates if sleeve_candidate(v, sizes.get(u) or {})}
    if not candidates:
        return set()
    wanted = defaultdict(set)
    for u, value in candidates:
        wanted[u].add(value)
    if rows is None:
        products = data / "products_full.csv"
        if not products.exists():
            return set()
        with products.open(encoding="utf-8-sig") as f:
            rows = [row for row in csv.DictReader(f) if row["source_url"] in wanted]
    by_brand = defaultdict(list)
    for row in rows:
        if row["source_url"] in wanted:
            by_brand[row["brand_slug"]].append(row)
    blocked = set()
    for brand, items in by_brand.items():
        path = data / "crawl" / f"{brand}.jsonl"
        if not path.exists():
            continue
        numbers = {str(row["product_no"]) for row in items}
        records = {}
        with path.open(encoding="utf-8") as f:
            for line in f:
                try:
                    product = json.loads(line)
                except json.JSONDecodeError:
                    continue
                number = str(product.get("product_no"))
                if number in numbers:
                    records[number] = product
        for row in items:
            url = row["source_url"]
            product = records.get(str(row["product_no"]), {})
            raw = product.get("size_table")
            if not isinstance(raw, dict):
                continue
            for value in wanted[url]:
                if sleeve_conflicts(value, sizes[url], row, raw, has_parts=bool(product.get("set_parts")),
                                    description=refinement_description(product)):
                    blocked.add((url, value))
    return blocked
