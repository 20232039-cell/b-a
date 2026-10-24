"""품목 다듬기 — 이름으로 못 가른 소매 길이를 실측 · 태그로 가른다.

이름 분류기(crawl_cafe24 --build-csv)는 「플레인 라운드 피티드 티셔츠」처럼 소매 말이 없는 이름을 티셔츠로 둔다.
사람 품목 확인 60벌(2026-10-05)에서 틀림 10 중 3이 「티셔츠 → 롱슬리브」였고, 사람이 「반팔 긴팔은 소매 길이로 더 확실하게
판정 필요」라고 했다. 실측이 가장 확실하고(소매 말이 있는 이름 4,429벌로 재 보니 반팔은 95%가 36cm 이하, 롱슬리브는 95%가 55.5cm
이상). 상품명이 소매를 직접 말하면 실측보다 먼저 쓰고, 이름에 없으면 실측 · 사진 · 태그 차례로 본다.

  티셔츠 · 반팔 · 롱슬리브 : 실측 ≤38 → 반팔, ≥50 → 롱슬리브, 그 사이(칠부쯤)나 실측이 없으면 사진 판정(photo_fill, 확신 ≥0.8),
                           그것도 없으면 태그가 하나로 말할 때만. 사진이 슬리브리스라 하면 티셔츠는 슬리브리스로 보낸다.
  셔츠 · 하프셔츠           : 같은 기준으로 하프셔츠 ↔ 셔츠. 블라우스는 소매와 무관하니 두지 않는다
사진이 글 태그보다 앞인 까닭: 사진 판정은 브랜드 단위 검증에서 97%(확신 ≥0.8)인데, 글 태그의 소매 말은 코디 문장(「반팔 티와 함께」)에서
온 것이 섞인다(2026-10-05).

products_full.csv 의 item_type · subtype 을 고쳐 쓴다. 워크플로에서 size_from_ocr · photo_fill 다음에 돈다(태그 · 실측 · 사진이 다 최신일 때).
  python scripts/refine_items.py            # 고쳐 쓴다
  python scripts/refine_items.py --dry-run  # 숫자만
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
from collections import Counter
from pathlib import Path

from crawl_cafe24 import (
    _HOOD_HALF, _aside_off,
    description_length, has_length_options, has_unmapped_length, is_item_bundle, load_manual_items, name_length, name_sleeve,
    refinement_description, refinement_sizes,
)
from sleeve_measurement import sleeve_conflicts
from tag_items import apply_manual_tags, load_manual_tags_by_url

DATA = Path(__file__).resolve().parent.parent / "data"
CSV = DATA / "products_full.csv"
TAGS = DATA / "product_tags_full.json"
SIZES = DATA / "product_sizes.json"
PHOTO = DATA / "photo_pred.json"     # photo_fill.py 가 만든다(확신 ≥0.8 만 들어 있다)

SHORT_CM, LONG_CM = 38.0, 50.0
TEES = {"티셔츠", "반팔", "롱슬리브"}
SHIRTS = {"셔츠", "하프셔츠"}
_QUARTER_ZIP_KO = re.compile(r"쿼터\s*집(?:업)?(?![가-힣])")
# 상품명에 탑만 서 있어도 본문 첫머리가 판매 옷을 직접 부르는 경우가 있다.
_TOP_INTRO = re.compile(r"(?i)^\s*(?:[-·•\u200b\ufeff\s]|\b(?:details?|description|close)\b|[():.])+")
_TOP_DIRECT = re.compile(r"(니트|스웨터|블라우스|가디건|카디건)\s*(?:입니다|이에요|예요)?\s*[.!]?$")
_TOP_LONG_TEE = re.compile(r"(?i)^(?:this is an? |an? )?long[- ]sleeve\s+t[- ]?shirt\b"
                           r"|(?:롱\s*슬리브|긴팔)\s*티셔츠\s*(?:입니다|이에요|예요)?\s*[.!]?$")
_TOP_OTHER = re.compile(r"(?i)함께|코디|별도|같은\s*느낌|(?:같은|처럼)\s*옷|연출한\s*듯|스타일의\s*탑|"
                        r"오픈\s*카라|버튼\s*오픈\s*클로징|일체형|"
                        r"나시|민소매|슬리브리스|뷔스티에|캐미솔|홀터|튜브\s*탑|"
                        r"\b(?:sleeveless|bustier|cami(?:sole)?|halter|tube top|hooded)\b")
# 치마 · 원피스 기장(총장 실측, 가장 작은 사이즈) — 이름에 기장이 적힌 것으로 잰 분포(2026-10-05):
#   스커트 미니 95% ≤48 · 미디 48~82 · 롱 5% ≥71 → ≤46 미니 · ≥78 롱 · 사이 미디
#   원피스 미니 95% ≤90 · 롱 5% ≥98 → ≤90 미니 · ≥105 롱 · 사이 미디
SKIRT_CUT = (46.0, 78.0)
DRESS_CUT = (90.0, 105.0)
LEN_TAG = {"미니": "미니", "미디": "미디", "맥시": "롱", "롱기장": "롱"}


def min_measure(table: dict, label: str) -> float | None:
    values = [x for x in (table.get(label) or []) if isinstance(x, (int, float))]
    return min(values) if values else None


_TOP_REVERSIBLE = re.compile(r"앞뒤를?\s*바꾸|앞뒤\s*리버시블|양면\s*착용")
_TOP_BUTTON = re.compile(r"(?i)\bbuttons?\b|버튼|단추")


def declared_top(name: str, description: str, entry: dict) -> str:
    """탑의 첫 설명과 해당 옷의 소매 표가 있을 때만 세부 품목을 읽는다."""
    sizes = entry.get("sizes") or {}
    sleeve, raglan = min_measure(sizes, "소매길이"), min_measure(sizes, "화장")
    if not (sleeve or raglan) or not (sizes.keys() & {"가슴", "어깨", "암홀"}) or entry.get("source") == "sibling":
        return ""
    if sizes.keys() & {"밑위", "허벅지", "인심"} or _TOP_OTHER.search(name):
        return ""
    if "일체형" in description[:400]:
        return ""
    openings = (_TOP_INTRO.sub("", text, count=1) for text in description.split("\n", 1))
    declared = set()
    for text in openings:
        first = re.split(r"(?<=[.!?])(?:\s+|(?=[가-힣]))|[\r\n]", text, maxsplit=1)[0].strip()
        if len(first) > 125 or _TOP_OTHER.search(first) or re.search(r"(?i)q\s*&\s*a|상품문의|리뷰작성", first):
            continue
        match = _TOP_DIRECT.search(first)
        if match:
            word = match[1]
            declared.add({"스웨터": "니트", "카디건": "가디건"}.get(word, word))
        elif _TOP_LONG_TEE.search(first) and ((sleeve or 0) >= LONG_CM or (raglan or 0) >= 65):
            declared.add("롱슬리브")
    # 앞뒤로 입는 버튼 니트는 전체 여밈이 있는 가디건일 수도 있다.
    if declared == {"니트"} and _TOP_REVERSIBLE.search(description) and _TOP_BUTTON.search(name + "\n" + description):
        return ""
    return declared.pop() if len(declared) == 1 else ""


def sleeve_tag(tags: dict, url: str) -> str | None:
    v = ((tags.get(url) or {}).get("tags") or {}).get("sleeve_length") or []
    v = [x for x in v if x in ("반팔", "롱슬리브")]
    return v[0] if len(v) == 1 else None   # 반팔 · 롱슬리브가 같이 적힌 것(코디 문장)은 안 믿는다


def photo_sleeve(photo: dict, url: str) -> str | None:
    v = (photo.get(url) or {}).get("sleeve")
    return v[0] if v else None


def photo_item(photo: dict, url: str) -> str | None:
    """품목이 빈 옷에 photo_fill 이 사진으로 고른 큰 품목(팬츠 · 데님 · 티셔츠 … base 값, 확신 ≥0.8 · 매장 갈래 일치만 들어 있다)."""
    v = (photo.get(url) or {}).get("item")
    return v[0] if v else None


def length_tag(tags: dict, url: str) -> str | None:
    v = [LEN_TAG[x] for x in (((tags.get(url) or {}).get("tags") or {}).get("length") or []) if x in LEN_TAG]
    return v[0] if len(set(v)) == 1 else None


def decide_length(item: str, cm: float | None, tag: str | None) -> str:
    """뭉뚱그린 스커트 · 원피스를 기장으로 미니 · 미디 · 롱으로 가른다(이름이 이미 말한 것은 두고)."""
    if item == "스커트":
        lo, hi, suf = *SKIRT_CUT, "스커트"
    elif item == "원피스":
        lo, hi, suf = *DRESS_CUT, "원피스"
    else:
        return item
    if cm is not None:
        return ("미니" if cm <= lo else "롱" if cm >= hi else "미디") + suf
    if tag:
        return tag + suf
    return item


def decide(item: str, cm: float | None, tag: str | None, photo: str | None = None,
           name: str = "", *, bundle: bool = False, manual_sleeve: str | None = None) -> tuple[str, str]:
    """(새 품목, 근거) — 근거는 이름 · 실측 · 사진 · 태그 · 없음."""
    if item in TEES:
        base, short, long_, none_ = "티셔츠", "반팔", "롱슬리브", "슬리브리스"
    elif item in SHIRTS:
        base, short, long_, none_ = "셔츠", "하프셔츠", "셔츠", "셔츠"
    else:
        return item, "없음"
    ns = name_sleeve(name, bundle_item=base if bundle else "")
    if ns:
        return {"반팔": short, "롱슬리브": long_, "슬리브리스": none_}.get(ns, base), "이름"
    if bundle or item != base:
        return item, "없음"
    if cm is not None:
        if cm <= SHORT_CM:
            return short, "실측"
        if cm >= LONG_CM:
            return long_, "실측"
    if manual_sleeve:
        return {"반팔": short, "롱슬리브": long_, "슬리브리스": none_}[manual_sleeve], "태그"
    if photo == "반팔":
        return short, "사진"
    if photo == "롱슬리브":
        return long_, "사진"
    if photo == "슬리브리스":
        return none_, "사진"
    if tag == "반팔":
        return short, "태그"
    if tag == "롱슬리브":
        return long_, "태그"
    return item, "없음"


def crawl_evidence(rows: list[dict]) -> dict[tuple[str, str], tuple[bool, str | None, str, dict]]:
    """관련 품목만 매장별로 읽고, 같은 상품 번호의 마지막 상세 글을 쓴다."""
    wanted: dict[str, dict[str, str]] = {}
    for r in rows:
        item, brand, no = r.get("item_type"), r.get("brand_slug"), r.get("product_no")
        if brand and no and item in TEES | SHIRTS | {"스커트", "원피스", "탑"}:
            wanted.setdefault(brand, {})[no] = item
    out = {}
    for brand, items in wanted.items():
        path = DATA / "crawl" / f"{brand}.jsonl"
        if not path.is_file():
            continue
        with path.open(encoding="utf-8") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except json.JSONDecodeError:
                    continue
                no = str(d.get("product_no"))
                item = items.get(no)
                if item:
                    bundle = bool(d.get("set_parts"))
                    length = (description_length(item, d.get("description") or "", d.get("detail_text") or "")
                              if item in ("스커트", "원피스") else None)
                    out[brand, no] = bundle, length, refinement_description(d), d.get("size_table") or {}
    return out


def refined_item(row: dict, sizes: dict, tags: dict, photo: dict,
                 evidence: tuple[bool, str | None, str, dict] = (False, None, "", {}),
                 *, manual_tags=None) -> tuple[str, str]:
    item, url, name = row.get("item_type") or "", row["source_url"], row.get("name") or ""
    has_parts, length, description, raw = evidence
    entry = sizes.get(url) or {}
    bundle = is_item_bundle(name, entry, has_parts, description)
    fixes = {key: action for key, action in (manual_tags or {}).items()
             if key[0] in {"sleeve_length", "length"}}
    if fixes:
        tag_values = {"tags": dict((tags.get(url) or {}).get("tags") or {})}
        apply_manual_tags(tag_values, fixes)
        tags = {url: tag_values}
    if item == "탑" and row.get("category_code") == "tops" and row.get("subtype") in (None, "", item) and not bundle:
        declared = declared_top(name, description, entry)
        if declared:
            return declared, "설명"
    # 「HALF ZIP UP」이나 「쿼터 집」이 적혀도 일반 집업·맨투맨으로 남을 수 있다.
    if ((item == "맨투맨" or (item == "집업" and row.get("category_code") == "tops"))
            and row.get("subtype") in (None, "", item) and not bundle):
        head = _aside_off(name).partition("(")[0]
        if _HOOD_HALF.search(head) or _QUARTER_ZIP_KO.search(head):
            return "하프집업", "이름"
    if item in ("스커트", "원피스"):
        if has_length_options(name):
            return item, "없음"
        explicit = name_length(name, item, bundle=bundle)
        if explicit:
            return explicit + item, "이름"
        if length:
            return length + item, "설명"
        code = "skirt" if item == "스커트" else "dress"
        table = refinement_sizes(entry, name, code, bundle=bundle, raw=raw, description=description)
        if table is None:
            return item, "다른 구성품"
        cm = min_measure(table, "총장")
        return decide_length(item, cm, length_tag(tags, url)), "실측" if cm is not None else "태그"
    if item in TEES | SHIRTS:
        code = "tee" if item in TEES else "shirt"
        table = refinement_sizes(entry, name, code, bundle=bundle, raw=raw, description=description)
        if table is None:
            return decide(item, None, None, None, name, bundle=bundle)
        explicit = name_sleeve(name, bundle_item="티셔츠" if code == "tee" else "셔츠") if bundle else None
        prediction = photo_sleeve(photo, url)
        added = [v for v in ("반팔", "롱슬리브", "슬리브리스")
                 if fixes.get(("sleeve_length", v)) == "더하기"]
        if added or fixes.get(("sleeve_length", prediction)) == "빼기":
            prediction = None
        if prediction and sleeve_conflicts(prediction, entry, row, raw, has_parts=has_parts, description=description):
            prediction = None
        return decide(item, min_measure(table, "소매길이"), None if added else sleeve_tag(tags, url), prediction,
                      name if not bundle or explicit else "", manual_sleeve=added[0] if len(added) == 1 else None)
    if not item and photo_item(photo, url):
        # 품번뿐인 옷에는 사진이 고른 큰 품목만 쓴다.
        return photo_item(photo, url), "사진"
    return item, "없음"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    raw = CSV.read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(raw)))
    fields = list(rows[0].keys())
    tags = json.loads(TAGS.read_text(encoding="utf-8")) if TAGS.exists() else {}
    sizes = json.loads(SIZES.read_text(encoding="utf-8")) if SIZES.exists() else {}
    photo = json.loads(PHOTO.read_text(encoding="utf-8")) if PHOTO.exists() else {}
    manual_tags = load_manual_tags_by_url(DATA, rows)
    evidence = crawl_evidence(rows)
    manual = {key for key, fix in load_manual_items(DATA / "manual_items.csv").items() if fix["품목"]}
    spread = DATA / "manual_items_spread.csv"
    if os.environ.get("MANUAL_ITEMS_SPREAD", "1") != "0" and spread.exists():
        with spread.open(encoding="utf-8-sig") as f:
            manual.update((r["브랜드"], r["상품번호"]) for r in csv.DictReader(f) if r.get("품목"))
    moved: Counter = Counter()
    by: Counter = Counter()
    for r in rows:
        it = r.get("item_type") or ""
        key = (r.get("brand_slug"), r.get("product_no"))
        # 세부품목까지 적은 수동 고침은 둔다. 기본 품목은 기존처럼 실측으로 다듬는다.
        if key in manual:
            if it not in {"티셔츠", "셔츠", "스커트", "원피스"}:
                continue
            if it in {"스커트", "원피스"} and has_unmapped_length(r.get("name") or "", it):
                continue
        new, why = refined_item(r, sizes, tags, photo, evidence.get(key, (False, None, "", {})),
                                manual_tags=manual_tags.get(r["source_url"]))
        if new != it:
            by[why] += 1
            moved[(it or "(빈칸)", new)] += 1
            r["item_type"] = new
            if r.get("subtype") in (it, ""):
                r["subtype"] = new
    print(f"소매 · 기장 · 빈 품목 다듬음 {sum(moved.values()):,}벌 (이름 {by['이름']:,} · 설명 {by['설명']:,} · 실측 {by['실측']:,} · 사진 {by['사진']:,} · 태그 {by['태그']:,})")
    for (a, b), n in moved.most_common():
        print(f"  {a} → {b} {n:,}")
    if args.dry_run or not moved:
        return 0
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=fields, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    CSV.write_text(out.getvalue(), encoding="utf-8-sig")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
