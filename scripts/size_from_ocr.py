"""OCR 글에서 사이즈 표를 뽑아 정식 라벨로 정리한다 → data/product_sizes.json

왜: 사이즈 표가 이미지로만 있는 매장(9999archive·rssc·dnsr·frizmworks·easy-no-easy·blayer 등)은 crawl 의
size_table 이 비어 있다(전체 54%). OCR 글 1,039건에 「총장 66 어깨 64」가 이미 읽혀 있어 표만 뽑으면 채워진다.

표는 두 모양이다(2026-09-03 표본):
  A. 라벨 한 줄씩:  「Shoulder (어깨) 39cm 42cm 50cm」 → crawl 의 SIZE_RX 와 같은 방식
  B. 행렬:          「(00) 총장 허리 엉덩이 앞밑위 허벅지 밑단」 다음 줄부터 「001 101 355 52 31 31 255」
     — 헤더 줄에 정식 라벨이 둘 이상이면 헤더로 보고, 다음 줄들에서 사이즈 이름 + 숫자 N개(N=라벨 수)를 읽는다.
OCR 이 소수점을 떨어뜨린다(35.5 → 355, 77.5 → 775). 세 자리가 라벨 범위(size_labels.json _ranges_cm)를 넘으면 /10.

결과는 crawl 의 {라벨: [값…]}(HTML 표) 와 OCR 표를 한 모양으로 합친 것:
  product_sizes.json: source_url → {"brand_slug", "source": "html"|"ocr", "size_names": [...]|null,
                                    "sizes": {정식라벨: [값…]}}  (값 순서 = size_names 순서)
  size_stats.json: 전체 · 사이즈 있는 상품 수와 비율 · size_keys 매칭 상태별 상품 수(UTC 날짜).
사용: py scripts/size_from_ocr.py [--report]
"""
from __future__ import annotations

import argparse
import csv
import glob
import collections
from copy import deepcopy
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from model_measurements import HEIGHT as MODEL_HEIGHT, blank_model_runs, model_runs

from name_tokens import BRACKET, NOISE, token_class, token_text

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CRAWL = DATA / "crawl"
OCR = CRAWL / "ocr"
BROWSER = CRAWL / "browser"
OUT = DATA / "product_sizes.json"
STATS = DATA / "size_stats.json"
MANUAL = DATA / "manual_sizes.csv"   # 사람이 그림을 보고 옮겨 적은 값 — 무엇보다 앞선다
# 세트 상품의 부위 이름. **이 두 말만 쓴다** — 앱이 이 이름으로 옷장 카테고리와 짝을 맞춰
# 핏 비교할 표를 고른다. 「바지」·「팬츠」가 섞이면 짝을 못 찾는다(앱 세션 2026-09-24).
# size_parts 가 있는 상품의 기본 size 는 상의로 읽힌다 — size_parts 에는 하의만 담는다.
SIZE_PARTS = ("상의", "하의")

NON_APPAREL_CODES = {"shoes", "bags", "accessories", "headwear", "jewelry", "lifestyle", "pet"}
# 옷에만 있는 실측 항목 — 잡화 행에 이게 있으면 표를 잘못 물어 온 것이다
GARMENT_ONLY = {"어깨", "가슴", "밑위", "뒤밑위", "허벅지", "암홀", "화장", "소매길이"}
# 우리 치수 축(총장·허리 …)이 뜻을 갖지 않는 갈래 — 이 갈래는 표를 통째로 안 붙인다
NO_SIZE_AXIS_CODES = {"bags", "headwear", "shoes"}
GARMENT_LABELS = {"Tops", "Pants", "Outerwear", "Knitwear", "Shirts", "Denim", "Skirts", "Dresses"}
LABELS = json.loads((DATA / "size_labels.json").read_text(encoding="utf-8"))
RANGES = LABELS["_ranges_cm"]
ALIAS: dict[str, str] = {}
for canon, als in LABELS.items():
    if canon.startswith("_"):
        continue
    for a in [canon] + als:
        ALIAS[re.sub(r"\s+", "", a).lower()] = canon
# 원문에서 확인한 별칭. data 사전 변경 없이 HTML·OCR 읽기에 함께 쓴다.
for canon, aliases in {
    "화장": ["래글런", "레글런", "옆목~소매단"],
    "소매단": ["소매끝", "소매끝단면", "소맷단"],
    # 영문 「<부위> width」는 그 부위의 단면이다(lingseoul 「waist width(허리 단면) 35cm」 · salty-pebble 「Hip Width: 50.5」).
    # 별칭이 없어서 「라벨 뒤 값」 갈래(parse_rows)가 width 에 막혀 허리 · 엉덩이 · 허벅지 줄을 놓쳤다(2026-12-08).
    "허리": ["waistwidth", "허리밴딩폭"],
    "엉덩이": ["hipwidth"],
    "허벅지": ["thighwidth"],
    "가슴": ["bustwidth"],
    "소매통": ["armwidth"],
    # 두 표기 모두 어깨로 읽는다. rssc 에서처럼 「shoulder wide 58」 뒤에 「shoulder length 79.5」가 나오면 앞의 어깨 값을 지킨다.
    "어깨": ["shoulderlength", "shoulderwide"],
    "밑단": ["hemwide", "밑단넓이"],
    "소매길이": ["sleevelenght"],
}.items():
    for alias in aliases:
        ALIAS[alias] = canon
ALIAS_SORTED = sorted(ALIAS, key=len, reverse=True)
# 라벨 사이에 낀 공백을 넘어가며 찾는다 — OCR 이 「총기장」을 「총 기장」으로, 「밑위」를
# 「밑 위」로 띄어 쓴다. 별칭 키는 공백을 지운 꼴이라 원문과 안 맞았고, 그 한 칸 때문에
# 머리줄이 라벨 둘을 못 채워 표가 통째로 버려졌다(frizmworks, 2026-09-05).
LABEL_RX = re.compile("|".join(r"\s*".join(re.escape(c) for c in a) for a in ALIAS_SORTED), re.I)
# 두 낱말 별칭을 뺀 판. ALIAS 의 키는 이미 공백을 지운 꼴이라(「sleeve length」→
# 「sleevelength」) 키만 봐서는 두 낱말인지 알 수 없어, 원본 별칭에서 골라 만든다.
_ONE_WORD = {re.sub(r"\s+", "", a).lower()
             for canon, als in LABELS.items() if not canon.startswith("_")
             for a in [canon] + als if " " not in a.strip()}
LABEL_RX_1W = re.compile("|".join(r"\s*".join(re.escape(c) for c in a)
                                  for a in ALIAS_SORTED if a in _ONE_WORD), re.I)
NUM = r"\d{1,3}(?:[.,]\d{1,2})?"
# 행렬 표의 칸에는 다섯 자리까지 받는다 — OCR 이 「104.0cm」를 「10400」으로 흘려 쓴다(easy-no-easy).
# 머리에 정식 라벨이 둘 이상 있고 칸 수가 정확히 맞을 때만 쓰이는 자리라, 값 대신 가격이 끼어들 여지가 없다.
# 소수점 아래 두 자리까지 받는다. 한 자리만 받던 시절 kirsh 의 「33.75 28.25」 같은
# 1/4cm 표기가 칸 검사에서 통째로 떨어져 나가, 표가 멀쩡한데도 상품이 미수집으로 남았다
# (2026-09-05 실측: 이 한 줄 때문에 23건이 걸려 있었다).
NUM_CELL = r"\d{1,5}(?:[.,]\d{1,2})?"
# 사이즈 이름은 느슨하게 — OCR 이 「002」를 「OOM」으로 읽는다(kirsh). 헤더(정식 라벨 ≥2)와 숫자 개수 일치가 지킨다
# 「M/40」처럼 글자와 숫자를 빗금으로 잇는 사이즈 이름이 흔한데 네 글자 제한에 걸려
# 값 줄이 통째로 안 잡혔다 — 머리줄은 멀쩡히 읽히는데 아래 행을 하나도 못 받아
# 표가 버려진다(2026-09-15, 창고에서 197벌). 숫자끼리의 빗금(「35/19」= 겉/안)은
# 값 줄을 다듬는 자리에서 이미 앞쪽만 남기고 접히므로 여기 걸릴 일이 없다.
# OCR 이 사이즈 이름의 첫 글자를 기호로 흘리기도 한다 — 「S/38」이 「$/38」로 온다.
# 빗금 뒤에 숫자가 오는 자리는 사이즈 이름 말고 올 것이 없어 받아도 안전하다.
# 「size 뒤에 숫자」와 「밑줄로 이은 이름」도 사이즈 이름이다. 네 글자 제한에 걸려 값 줄을
# 통째로 못 받아 머리줄이 멀쩡한데 표째 버려졌다(창고에서 40벌: Size1 28 · OO_FREE·01_S 12).
#     - 가슴단면 소매 종장 어깨  /  Size1 58 55 54 62.5
#     총장 어깨 가슴 소매장 소매단 밑단  /  OO_FREE 60 36 36 61 12 39
# 둘 다 치수 이름과 겹칠 여지가 없다 — 「size+숫자」는 사이즈 말고 올 것이 없고, 밑줄로
# 이은 꼴은 매장이 제 호수 체계를 앞에 붙인 것이다. 이 자리는 머리줄에 정식 라벨이 둘
# 이상이고 칸 수가 맞을 때만 쓰이므로 잡음이 들어올 여지도 없다.
SIZE_NAME = (r"(?:[A-Za-z$§₩]{1,3}/\d{1,3}|size\s*\d{1,2}|[A-Za-z0-9]{1,4}_[A-Za-z0-9]{1,5}"
             r"|xxs|xs|s|m|l|xl|xxl|2xl|3xl|free|f|one\s*size|os|[A-Za-z0-9]{1,4})")
# 세트 상품은 사이즈 자리에 옷 이름이 들어간다 — kirsh 「볼레로 튜브탑 세트」는 표가 둘이고
# 줄 머리가 「Tube Top」·「Bolero」다(사람이 화면으로 보여 줌, 2026-09-05). 네 글자 제한에
# 걸려 통째로 버려지고 있었다. 머리줄에 정식 라벨이 둘 이상이고 칸 수가 정확히 맞을 때만
# 쓰이는 자리라, 이름을 낱말 두 개까지 늘려도 잡음이 들어올 여지가 없다.
SET_NAME = r"(?:[A-Za-z가-힣][A-Za-z가-힣.\-]{0,11}(?:\s+[A-Za-z가-힣][A-Za-z가-힣.\-]{0,11})?)"


# 앞에 붙으면 「다른 옷의 치수」라는 뜻인 말. 「나시총장」은 한 상품에 든 나시의 총장이라
# 겉옷의 총장이 아니다 — 그냥 총장으로 받으면 같은 이름이 두 번 나와 표가 밀린다
# (2026-09-05 kirsh 「총장 어째 가슴 화장 나시총장 나시어깨 나시가슴」).
OTHER_GARMENT = re.compile(r"(?:나시|이너|아우터|inner|outer|반팔|긴팔|상의|하의)\s*$", re.I)


_BAD_LINES: Counter = Counter()
# (원본 칸 이름, 정식 라벨) → [범위에 든 값, 범위 밖이라 버린 값]. 끝에 한 번 찍는다.
_COL_DROP: dict[tuple[str, str], list[int]] = {}


# ── 매장 틀(template)로 읽기 — 머리줄만 깨진 OCR 표 ──────────────────────────────────────────────
# beyond-closet 은 표를 늘 같은 꼴로 싣는다:
#     사이즈 A어깨 B가슴 C소매 D총장      ← OCR 이 「사이즈 AO BAS CAM DSS」로 깬다
#     MEDIUM
#     (95-100) 52 61 61.5 67               ← 값 줄은 멀쩡하다
# 머리줄이 깨지면 from_ocr 은 라벨을 하나도 못 찾는다. 같은 매장에서 머리줄이 멀쩡히 읽힌 표들이 칸 차례를
# 알려 주니 그것을 빌린다(조사 2026-09-29 · inv_G P1). **매장마다 켤지 스스로 정한다**: 이미 OCR 로 실측이 선
# 상품에서 틀로 다시 읽어 90% 이상 맞는 매장만(맞춰 본 것 10벌 이상). 창고 전체에 켜면 1,700벌 중 192벌이 어긋났다.
_TPL_NAME = re.compile(r"(?i)^(?:XX-?LARGE|X-?LARGE|LARGE|MEDIUM|SMALL|XXS|XS|XXL|XL|S|M|L|FREE|ONE ?SIZE)\b")
_TPL_ORDER = {"XXS": 0, "XS": 1, "SMALL": 2, "S": 2, "MEDIUM": 3, "M": 3, "LARGE": 4, "L": 4, "X-LARGE": 5, "XLARGE": 5,
              "XL": 5, "XX-LARGE": 6, "XXLARGE": 6, "XXL": 6, "FREE": 9, "ONESIZE": 9}
_TPL_NUM = re.compile(r"(?<![\d.])\d{1,3}(?:[.:]\d)?(?![\d.])")
_TPL_BOTTOM = {"Pants", "Skirts", "Denim"}
_TPL_MIN_SEEN, _TPL_MIN_SHARE, _TPL_MIN_CHECK, _TPL_MIN_AGREE = 5, 0.7, 10, 0.9


def _tpl_labels(line: str) -> list[str]:
    toks = join_multiword(line).split()
    out: list[str] = []
    i = 0
    while i < len(toks):
        tok = re.sub(r"^[A-Eㅅㄷㅁ0-9@©&«^.·:\-]+", "", toks[i])
        lab = canon_label(tok) if tok else None
        if i + 1 < len(toks):                     # 「어깨 넓이」 「소매 길이」처럼 띄어 쓴 두 낱말
            lab2 = canon_label(tok + toks[i + 1])
            if lab2 and (lab is None or lab2 != lab):
                lab, i = lab2, i + 1
        if lab and lab not in out:
            out.append(lab)
        i += 1
    return out


def _tpl_blocks(text: str):
    lines = [ln.strip() for ln in text.splitlines()]
    for i, ln in enumerate(lines):
        if "사이즈" in ln and len(ln) < 80 and not ln.startswith("*") and "착용" not in ln and "오차" not in ln:
            body = []
            for l2 in lines[i + 1:i + 14]:
                if l2.startswith(("*", "“", "세탁")) or "오차" in l2 or "세탁" in l2:
                    break
                body.append(l2)
            yield ln, body


def _tpl_rows(body: list[str]) -> list[tuple[str, list[str]]]:
    out, pend = [], None
    for ln in body:
        ln = re.sub(r"\(\s*\d{2,3}\s*[-~]\s*\d{2,3}\s*\)", " ", ln)      # 「(95-100)」 국내 호칭
        ln = re.sub(r"^[^A-Za-z0-9(]+", "", ln).strip()
        m = _TPL_NAME.match(ln)
        nm = m.group(0).upper() if m else None
        nums = _TPL_NUM.findall(ln[m.end():] if m else ln)
        if nm and len(nums) < 2:
            pend = nm                              # 이름이 제 줄에 따로 선다
            continue
        if len(nums) >= 3 and (nm or pend):
            out.append((nm or pend, [x.replace(":", ".") for x in nums]))
            pend = None
    return out


def _tpl_learn(texts_by_group: dict[str, list[str]]) -> dict:
    cnt: dict = defaultdict(Counter)
    for g, texts in texts_by_group.items():
        for t in texts:
            for head, body in _tpl_blocks(t):
                labs = _tpl_labels(head)
                rs = _tpl_rows(body)
                if len(labs) >= 3 and rs and all(len(v) == len(labs) for _, v in rs):
                    cnt[(g, len(labs))][tuple(labs)] += 1
    out = {}
    for key, c in cnt.items():
        tpl, seen = c.most_common(1)[0]
        out[key] = (list(tpl), seen, seen / sum(c.values()))
    return out


def _tpl_read(text: str, group: str, templates: dict):
    for head, body in _tpl_blocks(text):
        rs = _tpl_rows(body)
        if not rs:
            continue
        # 칸 수는 **틀이 있는 것** 가운데 가장 흔한 것 — 깨진 줄(「| ei 0 55 56 585 69」 다섯 수)이 가장 흔하면
        # 멀쩡한 네 칸 줄을 버렸다(beyond-closet 11120, 코덱스 013).
        widths = [w for w, _ in Counter(len(v) for _, v in rs).most_common() if templates.get((group, w))]
        if not widths:
            continue
        n = widths[0]
        rs = [(nm, v) for nm, v in rs if len(v) == n]
        tpl = templates.get((group, n))
        if not tpl or tpl[1] < _TPL_MIN_SEEN or tpl[2] < _TPL_MIN_SHARE:
            continue
        labs = tpl[0]
        it = iter(labs)
        if not all(any(x == y for y in it) for x in _tpl_labels(head)):   # 읽히는 라벨은 틀과 차례가 맞아야
            continue
        names: list[str] = []
        cols: dict[str, list] = {lab: [] for lab in labs}
        for nm, v in rs:
            vals = [fix_value(lab, raw) for lab, raw in zip(labs, v)]
            # 범위를 벗어난 칸이 하나라도 있으면 OCR 이 수를 흘리거나 지어낸 줄이다 — 칸을 밀지 않고 줄을 버린다
            if nm in names or any(x is None for x in vals):
                continue
            names.append(nm)
            for lab, x in zip(labs, vals):
                cols[lab].append(x)
        if not names:
            continue
        rk = [_TPL_ORDER.get(nm.replace(" ", "")) for nm in names]
        if None in rk or rk != sorted(rk) or len(set(rk)) != len(rk):
            continue
        if any(any(b < a - 0.5 for a, b in zip(v, v[1:])) for v in cols.values()):
            continue
        cols = clean_ocr(cols)
        if len(cols) >= 2:
            return names, cols
    return None


_TPL_ALIAS = {"SMALL": "S", "MEDIUM": "M", "LARGE": "L", "X-LARGE": "XL", "XLARGE": "XL", "XX-LARGE": "XXL", "XXLARGE": "XXL"}


def _tpl_agree(got: tuple, ent: dict) -> bool | None:
    """틀로 읽은 값이 이미 선 실측과 맞나 — 사이즈 이름으로 짝지어 겹치는 라벨이 1cm 안이면 맞다.
    틀 읽기는 어긋난 줄을 버리므로 자리로 짝지으면 안 된다. 이름이 없으면 사이즈 수가 같을 때만 자리로.
    겹치는 라벨이 둘 미만이면 None(맞춰 볼 거리가 없다) — 이미 선 값이 「총장 [49, 56, 63, 70]」처럼 한 줄을
    눕혀 읽은 쓰레기인 경우가 이것이라 어긋남으로 세면 틀을 못 켠다(beyond-closet 4벌)."""
    names, cols = got
    cur, cn = ent.get("sizes") or {}, [str(x).upper() for x in (ent.get("size_names") or [])]
    same = set(cols) & set(cur)
    if len(same) < 2:
        return None
    for c in same:
        for i, nm in enumerate(names):
            nm = _TPL_ALIAS.get(nm, nm)
            if cn:
                j = cn.index(nm) if nm in cn else None
            else:
                j = i if len(cur[c]) == len(names) else None
            if j is None or j >= len(cur[c]):
                continue
            a, b = cols[c][i], cur[c][j]
            if isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) > 1:
                return False
    return True


def template_pass(rows: dict, ocr: dict, out: dict) -> Counter:
    """실측이 안 선 옷을 매장 틀로 읽어 채운다. 매장별로 켤지는 이미 선 OCR 실측과 맞춰 보고 정한다."""
    group = lambda r: "bottom" if r.get("category") in _TPL_BOTTOM else "top"
    by_brand: dict = defaultdict(list)
    for k, r in rows.items():
        if ocr.get(k) and r.get("category") in GARMENT_LABELS:
            by_brand[k[0]].append((k, r))
    added: Counter = Counter()
    for brand, items in by_brand.items():
        tg: dict = defaultdict(list)
        for k, r in items:
            tg[group(r)].append(ocr[k])
        tpls = _tpl_learn(tg)
        if not tpls:
            continue
        agree = checked = 0
        todo = []
        for k, r in items:
            got = _tpl_read(ocr[k], group(r), tpls)
            if not got:
                continue
            ent = out.get(r["source_url"])
            if ent is None:
                todo.append((r, got))
            elif ent.get("source") == "ocr":
                ok = _tpl_agree(got, ent)
                if ok is not None:
                    checked += 1
                    agree += ok
                # OCR 이 라벨 하나만 건진 것(대개 한 줄을 눕혀 읽은 것)은 틀로 읽은 표가 더 낫다
                elif len(ent.get("sizes") or {}) <= 1 < len(got[1]):
                    todo.append((r, got))
        if checked < _TPL_MIN_CHECK or agree / checked < _TPL_MIN_AGREE:
            continue
        for r, (names, cols) in todo:
            # 「MEDIUM」 「LARGE」는 뒤의 이름 다듬기가 사이즈로 안 읽어 지운다 — 여기서 S · M · L 로 적는다
            out[r["source_url"]] = {"brand_slug": brand, "source": "ocr", "template": True,
                                    "size_names": [_TPL_ALIAS.get(nm, nm) for nm in names],
                                    "sizes": blank_lone_jump(sleeve_to_hwajang(cols))}
            added[brand] += 1
    return added



# ── 느슨한 값 줄 읽기 — 매장 틀 갈래의 둘째 판(2026-10-01) ──────────────────────────────────────────
# template_pass 는 이름이 줄 맨 앞에 서고 값이 깨끗한 줄만 읽는다. 창고에 남은 것은 그보다 한 겹 더 깨진 줄이다:
#   beyond-closet 8799   「| 시 MEDUM 54596377」 · 「lake 056 61 64 79」  — 이름이 깨지고 수가 붙었다
#   beyond-closet 10453  「israel 61.5 66.5 55.25 69.5」 — 이름(MEDIUM)이 「MED」 「IUM」 두 줄로 갈렸다
#   till-i-die 7000      「FREE 61 = 51 86(래글런) 13.5」 — 「=」·「-」가 빈칸, 칸 뒤에 덧말
#   till-i-die 7146      「66」 / 「FREE (뒷목점 기준) 56 63.5 55 14.5」 — 첫 칸이 두 줄로 나뉘었다
#   ronron 2328          「free xX 53cm 48cm …」 — X 칸이 빈칸, 머리줄의 「OFF」(팔통)가 깨져 칸 하나를 못 읽는다
# 줄은 더 너그럽게 읽되 **표 하나가 받아들여지는 문은 더 좁힌다**(틀린 값이 빈칸보다 나쁘다):
#   · 칸 수가 머리줄(또는 매장 틀)과 정확히 같아야 하고, 값이 시작된 뒤에 모르는 낱말이 끼면 그 줄을 버린다.
#   · 범위를 벗어난 칸이 하나라도 있으면 그 줄을 버린다(칸을 밀어 맞추지 않는다).
#   · 사이즈가 커지면 값이 줄지 않아야 하고, 부위끼리 말이 돼야 한다(_lz_sane).
#   · 깨진 이름은 **상품 옵션의 차례**로만 메운다(앞줄 이름의 다음 옵션 · 뒷줄 이름의 앞 옵션). 옵션이 없으면 버린다.
#   · 붙은 수(「54596377」)는 두 자리씩 끊어 칸 수와 맞고, 같은 표의 멀쩡한 이웃 줄과 칸마다 차례가 맞고 8cm 안일 때만.
#   · 머리줄을 그대로 쓰는 것은 머리줄의 모든 토막이 라벨이거나 표식일 때뿐 — 모르는 토막(깨진 라벨)이 하나라도 있으면
#     값 줄 하나가 칸을 잃었을 때 칸 수가 우연히 맞아 한 칸씩 밀린다. 그때는 매장 틀(_lz_learn)을 빌린다.
#   · 매장마다 켤지는 template_pass 와 같은 잣대로 스스로 정한다 — 이미 선 OCR 실측과 10벌 넘게 맞춰 90% 넘게 맞아야.
_LZ_NAMES = {"XXS": "XXS", "XS": "XS", "S": "S", "SMALL": "S", "M": "M", "MEDIUM": "M", "MEDUM": "M",
             "L": "L", "LARGE": "L", "XL": "XL", "XLARGE": "XL", "X-LARGE": "XL", "XXL": "XXL", "XX-LARGE": "XXL",
             "FREE": "FREE", "F": "F", "OS": "OS"}
_LZ_RANK = {"XXS": 0, "XS": 1, "S": 2, "M": 3, "L": 4, "XL": 5, "XXL": 6}
_LZ_NUM = re.compile(r"^\d{1,3}(?:\.\d{1,2})?$")
_LZ_BLANK = re.compile(r"^(?:[-=–—_^]{1,2}|[xX×]{1,2})$")
_LZ_GLUED = re.compile(r"^\d{4,8}$")
_LZ_NOTE = "⟨⟩"
_LZ_SUFFIX = {"넓이", "너비", "단면", "길이", "기장", "둘레", "통", "부리"}
_LZ_VARIANT = re.compile(r"(?i)겉면|속면|겉감|안감|숏|롱|short|long|regular|상의|하의|세트|\bset\b|\btype|ver\b")
_LZ_STRIP = ",«»“”'\"‘’|;!"
_LZ_HEAD_BAD = re.compile(r"착용|오차|조절|추천|권장|기준이며|모델|model|height|키\s*\d", re.I)
_LZ_STOP = re.compile(r"(?i)^\s*[*※]|^\s*-\s*\S|오차|세탁|^\s*model|모델|착용|사이즈는|fabric|notice|품질")
_LZ_MARK = re.compile(r"^(?:[^0-9A-Za-z가-힣]+|.|[(\[]?[0-9①-⑳@©®O]{1,2}[)\]]?|0[1-9]|(?:사이즈|sizes?|size\s*info)\W*\w{0,5}\W*"
                      r"|\(?\s*(?:cm|em|단면|단위\W*\w*|오비포함)\s*\)?)$", re.I)


def _lz_label(tok: str) -> str | None:
    # 칸 표식(「A어깨」 「ㅅ어깨」 「0ㅁ총장」)은 **한글 라벨 앞에서만** 뗀다. 영문 낱말에서 떼면 「CHEST」가 「HEST」가 되어
    # 라벨을 잃고, 그 자리를 다음 낱말과 붙여 읽어 머리줄이 「깨끗한」 세 칸이 됐다(dnsr 2177 「LENGTH SHOULDER CHEST
    # SLEEVES」 → 가슴 48 이 소매길이 48 로 섰다, 2026-10-01 창고 대조). _tpl_labels 는 아직 옛 꼴이다.
    tok = re.sub(r"^[A-Eㅅㄷㅁ0-9@©&«^.·:\-]+(?=[가-힣])", "", tok)
    if not tok:
        return None
    lab = canon_label(tok)
    # 「허리너비」 「힙너비」 「밑단너비」(raive) — 너비는 단면이다. 한 글자 「힙」은 뒤에 한글이 붙으면 canon_label 이 안 받는다.
    if lab is None and tok.endswith("너비") and len(tok) > 2:
        lab = canon_label(tok[:-2])
    return lab


def _lz_head(line: str, slots: bool = False):
    """머리줄의 라벨과, 토막이 전부 라벨이거나 표식인지(깨끗한지). slots=True 면 칸으로 보이는 토막 수(라벨 + 모르는 토막)도."""
    s = re.sub(r"\([^()]{0,20}\)", " ", line)            # 「허리(단면)」 「사이즈(cm)」의 괄호 덧말
    toks = join_multiword(s).split()
    labs: list[str] = []
    clean = True
    n_slot = 0
    i = 0
    while i < len(toks):
        t = toks[i].strip(_LZ_STRIP)
        lab = _lz_label(t) if t else None
        # 「어깨 넓이」 「총 기장」 「소매 통」 — 둘째 토막이 홀로 라벨이 아닐 때만 붙인다(「SHOULDER CHEST」는 두 칸이다)
        if i + 1 < len(toks) and not _lz_label(toks[i + 1].strip(_LZ_STRIP)):
            lab2 = _lz_label(t + toks[i + 1].strip(_LZ_STRIP))
            # 같은 라벨로 읽히면 둘째 토막이 아는 꼬리말일 때만 삼킨다 — 「밑단 Ss」의 Ss 는 깨진 다음 칸(총장)이다
            if lab2 and (lab is None or lab2 != lab or toks[i + 1].strip(_LZ_STRIP) in _LZ_SUFFIX):
                lab, i = lab2, i + 1
        if lab:
            n_slot += 1
            if lab in labs:
                clean = False
            else:
                labs.append(lab)
        elif t and re.match(r"(?i)^(?:사이즈|size)", t):
            if not labs:
                n_slot = 0                # 「사이즈」 앞의 부스러기(「Shs” rc) 사이즈 Ao BAS CAH DSB」)는 칸이 아니다
        elif t and not _LZ_MARK.match(t):
            clean = False
            n_slot += 1
        i += 1
    return (labs, clean, n_slot) if slots else (labs, clean)


def _lz_cell(t: str):
    """토막 하나 → 칸(수 글자 · None 빈칸 · ("G", 붙은 수)) · 덧말 표식 · False(칸이 아니다)."""
    if t == _LZ_NOTE:
        return _LZ_NOTE
    m0 = re.match(r"^0(\d{2}(?:\.\d{1,2})?)$", t)         # 「056」 「059」 — 앞에 붙은 0 은 칸 금
    if m0:
        t = m0.group(1)
    if _LZ_NUM.match(t):
        return t
    if _LZ_BLANK.match(t):
        return None
    if _LZ_GLUED.match(t):
        return ("G", t)
    return False


def _lz_row(line: str):
    """값 줄 하나 → (이름 | None, 칸 목록) | None. 칸: 수 글자 · None(빈칸) · ("G", 붙은 수) · "SLOT"(위 줄에 올라간 값 자리).

    이름이 있으면 이름 **뒤의 토막이 전부** 칸이어야 한다. 이름이 없으면 줄 **끝에서부터 이어진** 칸만 받는다 —
    줄 머리의 부스러기에 수가 섞여 있다(beyond-closet 8799 「° 4 | | lake 056 61 64 79」의 4). 그 경우에도 칸 수가
    머리줄과 맞아야 쓰이므로 부스러기가 칸을 먹었으면 줄째 떨어진다. 이름 없는 줄은 「-」로 시작하지 못한다 —
    쓰레기인지 빈칸인지 모른다(11415 「(eM - 59 60 63」은 어깨 53 이 「-」로 깨진 것이다). 이름 뒤의 「-」만 빈칸으로
    받는다(8932 「MEDIUM - 65 78.5 76」 래글런)."""
    s = re.sub(r"\(\s*\d{2,3}\s*[-~]\s*\d{2,3}\s*\)", " ", line)    # 「(95-100)」 국내 호칭
    s = re.sub(r"\([^()]{0,30}\)", f" {_LZ_NOTE} ", s)
    s = re.sub(r"(?<=\d):(?=\d)", ".", s)
    s = re.sub(r"(?i)(?<=\d)\s*cm\b", " ", s)
    toks = [t.strip(_LZ_STRIP) for t in s.split()]
    toks = [t for t in toks if t]
    name, start = None, None
    for i, t in enumerate(toks):
        if t.upper() in _LZ_NAMES:
            name, start = _LZ_NAMES[t.upper()], i + 1
            break
    if name is None:
        start = len(toks)
        while start > 0 and _lz_cell(toks[start - 1]) is not False:
            start -= 1
        while start < len(toks) and _lz_cell(toks[start]) in (None, _LZ_NOTE):
            start += 1
        if start >= len(toks):
            return None
        # 줄 머리가 사이즈가 아니라 옷 조각 · 면 이름이면 그 줄은 사이즈 줄이 아니다 — 옵션 차례로 메우면 틀린다
        # (noirer 1948 리버시블 스커트 「겉면 (짧은) 44.5 33.0 …」 / 「속면 (긴) …」, till-i-die 7064 「가디건 …」 「티셔츠 …」).
        pre = " ".join(toks[:start])
        if _SET_PIECE.search(pre) or _LZ_VARIANT.search(pre):
            return None
    cells: list = []
    for t in toks[start:]:
        c = _lz_cell(t)
        if c is False:
            return None                   # 값 사이에 모르는 낱말 — 칸이 어떻게 끊겼는지 알 수 없다
        if c == _LZ_NOTE:
            if not cells and name:
                cells.append("SLOT")      # 이름 바로 뒤의 덧말 = 값이 윗줄로 올라간 칸(till-i-die 7146)
            continue                      # 그 밖의 덧말은 앞 칸에 붙은 말(「86(래글런)」)
        cells.append(c)
    return name, cells


def _lz_blocks(text: str):
    """(머리줄, [몸 줄…]) — 머리줄은 「사이즈/size」가 든 짧은 줄이거나 라벨이 셋 넘게 깨끗이 읽히는 줄."""
    lines = [ln.strip() for ln in text.splitlines()]
    for i, ln in enumerate(lines):
        if not ln or len(ln) > 160 or _LZ_HEAD_BAD.search(ln):
            continue
        labs, clean = _lz_head(ln)
        if not (re.search(r"(?i)사이즈|size", ln) or (clean and len(labs) >= 3)):
            continue
        body = []
        for l2 in lines[i + 1:i + 13]:
            if _LZ_STOP.search(l2):
                break
            h2, c2 = _lz_head(l2)
            if len(h2) >= 2 and not re.search(r"\d", l2):
                if body:
                    break
                continue                  # 영문 둘째 머리줄(「(cm) Total Length Shoulder Width …」)
            body.append(l2)
        yield ln, labs, clean, body


def _lz_rows(body: list[str]) -> list[tuple]:
    """몸 줄 → [(이름|None, 칸)]. 이름만 선 줄은 다음 값 줄의 이름이 되고, 수 하나만 선 줄은 다음 줄 SLOT 의 값이 된다."""
    out, pend, lone = [], None, None
    for ln in body:
        r = _lz_row(ln)
        if r is None:
            continue
        nm, cells = r
        if not cells:
            pend = nm
            continue
        if nm is None and len(cells) == 1 and isinstance(cells[0], str) and cells[0] != "SLOT":
            lone = cells[0]                # 「66」 — 두 줄로 나뉜 칸의 윗줄
            continue
        if "SLOT" in cells:
            if lone is None:
                continue
            cells = [lone if c == "SLOT" else c for c in cells]
        out.append((nm or pend, cells))
        pend, lone = None, None
    return out


def _lz_opt_names(opts: str) -> list[str]:
    """옵션 「MEDIUM(95-100) | LARGE(100-105)」 → [M, L]. 옵션이 **전부** 사이즈 이름일 때만 — 사이즈 말고 다른 갈래가
    섞이면(drawfit 4348 「S | M | L | XS_short P1 | S_short P2 | M_short P3」) 표의 줄이 어느 옵션인지 알 수 없다.
    그 표는 P1(XS 숏) · P2 · P3 줄이었는데 S · M · L 로 메워졌다(2026-10-01 창고 대조에서 잡음)."""
    out = []
    for o in (opts or "").split("|"):
        u = re.sub(r"[\[(（].*$", "", o).strip().upper().replace(" ", "")
        if not u:
            continue
        nm = _LZ_NAMES.get(u)
        if not nm:
            return []
        out.append(nm)
    return out


def _lz_sane(cols: dict, n: int) -> bool:
    """부위끼리 말이 되는가 — 칸이 밀리면 이게 먼저 깨진다(밑단 > 허벅지, 총장 < 밑위 …)."""
    def at(c, i):
        v = cols.get(c)
        return v[i] if v and isinstance(v[i], (int, float)) else None
    for i in range(n):
        pairs = (("밑단", "허벅지", 3), ("허벅지", "엉덩이", 0), ("허리", "엉덩이", 2), ("소매단", "소매통", 0),
                 ("암홀", "가슴", 0), ("소매통", "가슴", 0), ("어깨", "가슴", 8))
        for a, b, tol in pairs:
            x, y = at(a, i), at(b, i)
            if x is not None and y is not None and x > y + tol:
                return False
        # 어깨가 가슴의 6할도 안 되면 수 하나가 잘못 읽힌 것이다(beyond-closet 10750 「fee: 28 63 64 72」 — 68 이 28 로)
        x, y = at("어깨", i), at("가슴", i)
        if x is not None and y is not None and x < 0.6 * y:
            return False
        x, y = at("밑위", i), at("총장", i)
        if x is not None and y is not None and y < x + 10:
            return False
    return True


def _lz_read(text: str, group: str, templates: dict, opts: list[str]):
    """글 안의 표를 모두 읽어 **라벨이 가장 많은 표**를 고른다. ronron 은 상세 맨 위에 칸 몇 개만 추린 요약 줄
    (「- 어깨 가슴 소매 / Free 44 52 27」)을 싣는데, 그 머리줄의 「소매」 자리 값이 실은 암홀이다 — 아래의 일곱 칸
    본 표(「어깨 가슴 밑단 팔길이 팔통 암홀 총기장」)와 대 보면 드러난다. 사람이 옮긴 값(manual_sizes)과 대조해
    요약 줄을 먼저 집은 13벌이 전부 틀렸다(2026-10-01). 라벨 수가 같은 표 둘이 값으로 어긋나면 고르지 않는다."""
    found = []
    for got in _lz_read_all(text, group, templates, opts):
        found.append(got)
    if not found:
        return None
    found.sort(key=lambda g: (len(g[1]), len(g[0])), reverse=True)
    best = found[0]
    # 글 어딘가에 이름 붙은 값 줄이 고른 표보다 칸이 많으면, 못 읽은 더 큰 본 표가 있다는 뜻이다 — 고른 것은 요약 줄일
    # 수 있고 요약 줄의 머리말은 믿을 수 없다(ronron 7290: 본 표 「밑단 64」가 범위 밖이라 떨어지자 요약 줄 「가슴 팔길이
    # 밑단 / 68 60 24」가 남았는데 그 24 는 팔통이다). 그럴 때는 고르지 않는다.
    wide = max((len(c) for _, _, _, body in _lz_blocks(text) for nm, c in _lz_rows(body)
                if nm and not any(isinstance(x, tuple) for x in c)), default=0)
    if wide > _lz_width(best):
        return None
    for other in found[1:]:
        if len(other[1]) < len(best[1]):
            break
        if _tpl_agree(other[:2], {"size_names": best[0], "sizes": best[1]}) is False:
            return None
    return best[0], best[1]


def _lz_width(got: tuple) -> int:
    return got[2] if len(got) > 2 else len(got[1])


def _lz_read_all(text: str, group: str, templates: dict, opts: list[str]):
    for head, hlabs, clean, body in _lz_blocks(text):
        rs = _lz_rows(body)
        if not rs:
            continue
        width = lambda c: len(c)
        if clean and len(hlabs) >= 2:
            cand = [len(hlabs)]
        else:
            cand = [w for w, _ in Counter(width(c) for _, c in rs if not any(isinstance(x, tuple) for x in c)).most_common()
                    if templates.get((group, w))]
            cand += [w for w in sorted({t[1] for t in templates if t[0] == group}) if w not in cand]
        for n in cand:
            if clean and len(hlabs) == n:
                labs = hlabs
            else:
                tpl = templates.get((group, n))
                if not tpl or tpl[1] < _TPL_MIN_SEEN or tpl[2] < _TPL_MIN_SHARE:
                    continue
                # 머리줄에서 라벨을 하나도 못 읽었으면(머리줄이 잘렸거나 통째로 깨짐) 매장 틀이 거의 늘 같을 때만 —
                # till-i-die 다섯 칸 표는 81% 가 「… 소매단」 이고 나머지가 「… 소매통」이라 끝 칸을 가를 수 없다(5916).
                # 또 머리줄 자리에 깨진 토막이 칸 수만큼 서 있어야 한다 — 「SIZE」 한 낱말뿐인 줄은 머리줄이 아예 없는
                # 것이라 이 표가 그 틀인지 알 길이 없다(mardi-mercredi 8177 반바지: 매장 틀은 「… 밑단」인데 형제 표는 「… 밑위」).
                if not hlabs and (tpl[2] < 0.9 or _lz_head(head, slots=True)[2] != n):
                    continue
                labs = tpl[0]
                it = iter(labs)
                if not all(any(x == y for y in it) for x in hlabs):
                    continue
            got = _lz_table(rs, labs, opts)
            if got:
                yield (got[0], got[1], len(labs))
                break


def _lz_table(rs: list, labs: list[str], opts: list[str]):
    n = len(labs)
    rows = []                                   # (이름|None, 값 목록, 붙은 수였나)
    for nm, cells in rs:
        g = [i for i, c in enumerate(cells) if isinstance(c, tuple)]
        glued = False
        if g:
            if len(g) != 1:
                continue
            k = n - (len(cells) - 1)            # 붙은 수가 메워야 할 칸 수
            digits = cells[g[0]][1]
            if k < 2 or len(digits) != 2 * k:
                continue
            cells = cells[:g[0]] + [digits[j:j + 2] for j in range(0, 2 * k, 2)] + cells[g[0] + 1:]
            glued = True
        if len(cells) != n:
            continue
        vals = [None if c is None else fix_value(lab, c) for lab, c in zip(labs, cells)]
        # 소수점이 빠진 세 자리(「585」 → 58.5)는 끝자리가 5 일 때만 믿는다 — 이 매장들에서 빠지는 것은 「.5」다.
        # ronron 플레어 스커트의 「밑단 132」(둘레)가 13.2 로 접혔다(사람 값과 대조, 6915 · 7301 등 7벌).
        # 밑단은 아예 안 접는다 — 세 자리 밑단은 대개 둘레다(8435 「115」).
        if any(c is not None and re.fullmatch(r"\d{3}", c) and (c[-1] != "5" or lab == "밑단") and v is not None
               and v != float(c) for lab, c, v in zip(labs, cells, vals)):
            continue
        if any(v is None and c is not None for v, c in zip(vals, cells)):
            continue                            # 범위 밖 칸 — 줄을 버린다
        # 빈칸이 절반을 넘으면 빈칸이 아니라 OCR 이 수를 흘린 자리다(beyond-closet 11426 셔츠 「MEDIUM 54 = - 76」 —
        # 셔츠에 가슴 · 소매가 없을 리 없다). 그런 줄은 다른 칸의 자리도 믿을 수 없다.
        if sum(v is None for v in vals) * 2 >= n:
            continue
        rows.append([nm, vals, glued])
    if not rows:
        return None
    # 깨진 이름 메우기 — 옵션 차례로만
    if any(r[0] is None for r in rows):
        if not opts:
            rows = [r for r in rows if r[0] is not None]
        else:
            # 옵션에 없는 이름을 단 줄은 이름을 잘못 읽은 줄이다 — 그 줄만 뺀다(10651 「fF S (95-100) - 65 28 68」, 옵션은 M · L)
            rows = [r for r in rows if r[0] is None or r[0] in opts]
            if not rows:
                return None
            idx = [opts.index(r[0]) if r[0] is not None else None for r in rows]
            if all(i is None for i in idx):
                if len(rows) != len(opts):
                    return None
                idx = list(range(len(rows)))
            for _ in range(len(rows)):
                for j in range(len(rows)):
                    if idx[j] is None:
                        if j > 0 and idx[j - 1] is not None:
                            idx[j] = idx[j - 1] + 1
                        elif j + 1 < len(rows) and idx[j + 1] is not None:
                            idx[j] = idx[j + 1] - 1
            if any(i is None or not 0 <= i < len(opts) for i in idx):
                return None
            for r, i in zip(rows, idx):
                r[0] = opts[i]
    elif opts:
        rows = [r for r in rows if r[0] in opts]
    if not rows:
        return None
    names = [r[0] for r in rows]
    if len(set(names)) != len(names):
        return None
    if len(names) > 1:
        rk = [_LZ_RANK.get(nm) for nm in names]
        if None in rk or rk != sorted(rk):
            return None
    # 붙은 수를 끊은 줄은 멀쩡한 이웃 줄과 칸마다 차례가 맞고 8cm 안이어야
    for j, r in enumerate(rows):
        if not r[2]:
            continue
        nb = [(k, o) for k, o in enumerate(rows) if not o[2]]
        if not nb:
            return None
        for k, o in nb:
            for a, b in zip(r[1], o[1]):
                if a is None or b is None:
                    continue
                if abs(a - b) > 8 or (k > j and a > b + 0.5) or (k < j and a < b - 0.5):
                    return None
    cols = {lab: [r[1][i] for r in rows] for i, lab in enumerate(labs)}
    cols = {c: v for c, v in cols.items() if any(x is not None for x in v)}
    if any(any(b < a - 0.5 for a, b in zip(*(lambda xs: (xs, xs[1:]))([x for x in v if x is not None]))) for v in cols.values()):
        return None
    if not _lz_sane(cols, len(names)):
        return None
    # 한 라벨만 사이즈 사이 폭이 유난히 크면(다른 라벨 폭의 세 배 넘고 5cm 넘게) 그 라벨의 어느 칸이 잘못 읽힌 것이다 —
    # 어느 칸인지 모르니 라벨째 뺀다(beyond-closet 11392 가슴 61 → 68, 사람 값은 61 → 63 · 다른 라벨은 1~2cm 폭).
    if len(names) >= 2:
        step = {c: max((b - a for a, b in zip(v, v[1:]) if a is not None and b is not None), default=None)
                for c, v in cols.items()}
        for c, st in list(step.items()):
            others = [x for k, x in step.items() if k != c and x is not None]
            if st is not None and others and st > 5 and st > 3 * max(statistics.median(others), 0.5):
                cols.pop(c)
    cols = clean_ocr(cols)
    if len(cols) < 2:
        return None
    return names, cols


def _lz_learn(texts_by_group: dict[str, list[str]]) -> dict:
    """매장 틀 — 머리줄이 깨끗이 읽히고 값 줄이 전부 그 칸 수인 표에서 라벨 차례를 센다."""
    cnt: dict = defaultdict(Counter)
    for g, texts in texts_by_group.items():
        for t in texts:
            for head, labs, clean, body in _lz_blocks(t):
                if not clean or len(labs) < 3:
                    continue
                rs = [(nm, c) for nm, c in _lz_rows(body) if nm]
                if rs and all(len(c) == len(labs) and not any(isinstance(x, tuple) for x in c) for _, c in rs):
                    cnt[(g, len(labs))][tuple(labs)] += 1
                    break
    out = {}
    for key, c in cnt.items():
        tpl, seen = c.most_common(1)[0]
        out[key] = (list(tpl), seen, seen / sum(c.values()))
    return out


def _lz_agree(got: tuple, ent: dict) -> bool | None:
    """_tpl_agree 와 같되, 이미 선 표에 사이즈 이름이 없고 느슨한 읽기가 줄을 하나만 건졌으면 맞춰 보지 않는다 —
    어느 사이즈 줄끼리 대야 할지 모른다. 그대로 대면 M 줄과 L 줄을 견줘 「어긋남」으로 셌다(beyond-closet 11309 ·
    11458 등 9벌, 그 탓에 맞음 89% 로 문턱 밑이었다)."""
    if not ent.get("size_names") and len(got[0]) < 2:
        return None
    return _tpl_agree(got, ent)


def loose_pass(rows: dict, ocr: dict, out: dict) -> Counter:
    """template_pass 가 못 읽은 옷을 느슨한 줄 읽기로 한 번 더 — 매장별로 켤지는 이미 선 OCR 실측과 맞춰 보고 정한다."""
    group = lambda r: "bottom" if r.get("category") in _TPL_BOTTOM else "top"
    by_brand: dict = defaultdict(list)
    for k, r in rows.items():
        if ocr.get(k) and r.get("category") in GARMENT_LABELS:
            by_brand[k[0]].append((k, r))
    # 같은 매장의 정리한 이름으로 라벨 둘 이상인 표를 찾으면 느슨한 읽기로 빈 표를 채우지 않는다.
    # 뒤에서 표를 물려줄 때는 가격과 옵션 이름도 견준다(diafvine 1255: 느슨한 표가 형제 표 L · XL · 2XL 을 L 한 줄로 밀어냈다, 2026-10-01 창고 대조).
    sib_ok: set = set()
    for k, r in rows.items():
        e = out.get(r["source_url"])
        if e and len(e.get("sizes") or {}) >= 2:
            sib_ok.add((k[0], color_base(r["name"])))
    added: Counter = Counter()
    for brand, items in by_brand.items():
        tg: dict = defaultdict(list)
        for k, r in items:
            tg[group(r)].append(ocr[k])
        tpls = _lz_learn(tg)
        agree = checked = 0
        todo = []
        for k, r in items:
            ent = out.get(r["source_url"])
            if ent is not None and ent.get("source") != "ocr":
                continue
            got = _lz_read(ocr[k], group(r), tpls, _lz_opt_names(r.get("options") or ""))
            if not got:
                continue
            if ent is None:
                cb = color_base(r["name"])
                if not (cb and (brand, cb) in sib_ok):
                    todo.append((r, got))
            else:
                ok = _lz_agree(got, ent)
                if ok is not None:
                    checked += 1
                    agree += ok
                elif len(ent.get("sizes") or {}) <= 1 < len(got[1]):
                    todo.append((r, got))
        if checked < _TPL_MIN_CHECK or agree / checked < _TPL_MIN_AGREE:
            continue
        for r, (names, cols) in todo:
            out[r["source_url"]] = {"brand_slug": brand, "source": "ocr", "template": True,
                                    "size_names": names, "sizes": blank_lone_jump(sleeve_to_hwajang(cols))}
            added[brand] += 1
    return added




# ── rolarola 「SIZE CHART」 표 — 매장 틀 셋째 판(2026-10-02, 코덱스 검증 026) ─────────────────────────────
# rolarola(위사몰)는 실측을 상세 그림 맨 아래 「SIZE CHART」 칸에만 싣는다. 꼴은 늘 같다:
#     US      총장   어깨   가슴    밑단    소매    소매     소매부리       ← 한글 머리(OCR 이 잘 깬다)
#     사이즈          단면   둘레    둘레    길이    통둘레   둘레           ← 칸마다 잰 방식
#     US SIZE TOTAL  SHOULDER CHEST HEM-   SLEEVE  ARMHOLE  SLEEVE         ← 영문 머리(한글보다 덜 깨진다)
#             LENGTH WIDTH  GIRTH  AROUND  LENGTH  AROUND   OPENING
#     FREE    515    455    1065   745     61      33.5     18             ← 소수점이 자주 빠진다(51.5 · 106.5)
# (그림 2967 을 열어 확인 — 「ARMHOLE AROUND」 칸의 한글은 「소매 통둘레」다. 소매통 둘레다, 진동 둘레가 아니다.)
# 하의는 「TOTAL WAIST WAIST HIP THIGH HEM FRONT BACK / LENGTH BAND GIRTH GIRTH GIRTH AROUND RISE RISE」(오비 높이 ·
# 허리둘레 · 힙둘레 · 허벅지둘레 · 밑단둘레 · 앞밑위 · 뒷밑위). 값 줄 머리에는 사이즈 이름과 US 호수(「S 2」 「M4」)가 선다.
# 기존 갈래는 둘레를 그대로 받거나(가슴 90 · 허리 72) 「120」을 소수점 빠진 수로 보고 12 로 줄였다(밑단 12) —
# 코덱스 026 이 짚은 값: 스커트 허리 66 → 33 · 밑단 120 → 60 · 상의 가슴 90 → 45 · 밑단 124 → 62 · 소매단 25 → 12.5.
# 그래서 이 매장은 이 갈래가 **유일한 OCR 출처**다(rolarola_pass — 못 읽으면 기존 OCR 값도 지운다. 틀린 값보다 빈칸).
#   · 칸은 영문 첫 줄의 부위 낱말로 세운다. 낱말 수가 값 줄의 칸 수와 정확히 같아야 한다 — 칸 낱말 하나가 「1」 「대69」로
#     깨지면(「WAST 1 THIGH」) 부위가 하나 모자라 표가 걸린다. 모르는 영어 낱말(세 글자 이상)이 끼어도 버린다.
#   · 잰 방식(단면 / 둘레 / 길이 / 높이)은 영문 둘째 줄이 칸 수와 맞을 때 그것으로, 아니면 이 매장의 기본(가슴 · 허리 · 힙 ·
#     허벅지 · 밑단 · 소매통 · 소매부리 = 둘레)으로. 한글 둘째 줄에 「너비」나 둘째 「단면」이 보이면 기본을 쓰지 않는다.
#   · 둘레 칸은 반으로 접는다. 소수점은 끝자리가 5 인 맨수만, 라벨 범위(접은 뒤 · 품목별)에 드는 쪽 하나로 되살린다 —
#     둘 다 들거나 둘 다 안 들면 그 줄을 버린다. 한 칸이라도 못 믿으면 칸을 밀어 맞추지 않고 줄을 버린다.
#   · 표 하나가 받아들여지는 문은 좁다: 사이즈가 커지는데 값이 줄거나 크게 뛰면, 부위끼리 말이 안 되면(_lz_sane), 상의의 총장이
#     가슴 단면보다 한참 짧으면 버린다. 머리가 다른 표가 둘이면(세트) 어느 것이 이 옷인지 몰라 버린다.
#   · 사이즈 이름은 깨끗이 읽힌 것만(「9 2」 「5 2」 「S$」는 버린다), 그리고 줄 이름이 **매장 옵션과 차례까지 같을 때만** 표를 받는다.
#   · 「MODEL SIZE height 178cm / bust 30"」은 SIZE CHART 머리 앞이라 이 갈래가 보지 않는다.
_RR_BRANDS = {"rolarola"}
_RR_PART = {
    "TOTAL": "TOTAL", "SHOULDER": "SHOULDER", "SHOLILDER": "SHOULDER", "SHOULDFR": "SHOULDER", "SOULDER": "SHOULDER",
    "CHEST": "CHEST", "BUST": "CHEST",
    "WAIST": "WAIST", "WAST": "WAIST", "WEIST": "WAIST", "WATST": "WAIST", "WAISTBAND": "WAISTBAND",
    "HIP": "HIP", "THIGH": "THIGH", "HEM": "HEM", "HENM": "HEM",
    "SLEEVE": "SLEEVE", "SELLVE": "SLEEVE", "ARMHOLE": "ARMHOLE",
    "FRONT": "FRONT", "BACK": "BACK", "BAK": "BACK", "LENGTH": "LENGTH", "LENGT": "LENGTH",
    # 우리 라벨이 없는 칸 — 칸 수에는 세고 값은 버린다(스커트 기장 · 무릎 둘레 · 벨트 너비 · 끈 · 클러치 · 목 · 속바지 · 레이스)
    "SKIRT": "", "KNEE": "", "BELT": "", "STRING": "", "TOP": "", "CLUTCH": "", "CLUCH": "", "RAGLAN": "",
    "NECK": "", "TURTLE": "", "UNDERPANTS": "", "LACE": "",
}
_RR_QUAL = {"LENGTH": "LENGTH", "WIDTH": "WIDTH", "GIRTH": "GIRTH", "GRTH": "GIRTH", "GRITH": "GIRTH", "AROUND": "AROUND",
            "OPENING": "OPENING", "RISE": "RISE", "RSE": "RISE", "BAND": "BAND", "HEIGHT": "HEIGHT", "FROM": "FROM"}
# 영문 둘째 줄이 칸 수와 맞을 때 부위와 잰 방식이 서로 말이 되나 — 안 되면 두 줄이 서로 다른 칸을 읽은 것이다
_RR_FIT = {"TOTAL": {"LENGTH"}, "SHOULDER": {"WIDTH"}, "CHEST": {"GIRTH", "AROUND"}, "HIP": {"GIRTH", "AROUND"},
           "THIGH": {"GIRTH", "AROUND"}, "HEM": {"AROUND", "GIRTH", "WIDTH"},
           "WAIST": {"GIRTH", "AROUND", "BAND", "HEIGHT", "WIDTH"}, "WAISTBAND": {"BAND", "HEIGHT"},
           "SLEEVE": {"LENGTH", "AROUND", "OPENING", "GIRTH"}, "ARMHOLE": {"AROUND", "LENGTH", "GIRTH"},
           "FRONT": {"RISE"}, "BACK": {"RISE"}, "LENGTH": {"FROM"}}
# 영문 머리줄 앞에 붙는 「US SIZE」 칸의 깨진 꼴 — 영문 둘째 줄의 첫 낱말 앞에서만 버린다
_RR_PRE = re.compile(r"(?i)^(?:us|se|size|sz|sze|ussize|ussze|ussue|ussjze|vssize|wee|wan|iron|cere|sre|\W*)$")
_RR_NAME = re.compile(r"^(FREE|PREE|FRFE|FREF|XS|S|M|L|XL)(\d)?$")
_RR_NUM = re.compile(r"^\d{1,4}(?:\.\d{1,2})?\.?$")
_RR_SPAN = re.compile(r"^\d{1,4}(?:\.\d)?[-~/]\d{1,4}(?:\.\d)?$")   # 「615-100」 「37/47」 — 칸 하나, 값은 비운다
_RR_DASH = {"-", "–"}                    # 그 사이즈에 없는 칸
_RR_AMBIG = {"=", "—", "_", "——", "=="}   # 빈칸(「-」를 OCR 이 이렇게도 읽는다). 「|」 「~~」 「.」은 괘선 찌꺼기라 그 줄을 버린다
# 범위는 품목에 맞춰 좁힌다 — 소수점을 되살릴지 정하는 잣대라서다. 접은 뒤 밑단은 원피스 · 치마 · 코트에서 60 을 넘고
# (코덱스 026 「밑단 124 → 62」, 롱 원피스 260 → 130, 티어드 스커트 6243 「320」 → 160) 바지가 아니면 25 아래일 수 없다 —
# 전 범위(8~60)로 보면 「320」이 32.0 → 16 으로 섰다. 총장도 하의가 아니면 30 아래가 없다(5189 「앞 53 / 뒤 55」가
# 「253」으로 붙어 25.3 이 됐다).
def _rr_ranges(cat: str) -> dict:
    if cat in ("Pants", "Denim"):
        return {**RANGES, "밑단": (8, 60)}
    if cat == "Skirts":
        return {**RANGES, "밑단": (25, 200)}
    return {**RANGES, "밑단": (25, 200), "총장": (30, 160)}


def _rr_parts(line: str) -> list[str] | None:
    """영문 첫 줄 → 부위 목록. TOTAL 앞(「US SIZE」 칸)은 무엇이든 버린다. TOTAL 뒤에 모르는 낱말(세 글자 이상)이
    끼면 None — 칸 하나가 깨졌다. 숫자 · 한글 · 두 글자 이하 토막(「—s」 「0」 「대69」)은 버리되, 그것이 깨진 칸
    낱말이었다면 부위 수가 값 줄의 칸 수보다 하나 모자라 뒤에서 표가 통째로 걸린다(_rr_table)."""
    out: list[str] = []
    started = False
    for t in line.split():
        w = re.sub(r"[^A-Za-z]", "", t).upper()
        if not started:
            if w == "TOTAL":
                started = True
                out.append("TOTAL")
            continue
        if w == "BAND" and out and out[-1] == "WAIST":
            out[-1] = "WAISTBAND"                 # 「WAIST BAND」 — 오비 높이
            continue
        p = _RR_PART.get(w)
        if p is None:
            if len(w) <= 2:
                continue
            return None
        out.append(p)
    return out if started else None


def _rr_quals(line: str) -> list[str] | None:
    out = []
    for t in line.split():
        w = re.sub(r"[^A-Za-z]", "", t).upper()
        if not w:
            continue
        q = _RR_QUAL.get(w) or next((v for k, v in _RR_QUAL.items() if len(k) >= 5 and k in w), None)
        if q is None:
            if not out and _RR_PRE.match(w):
                continue
            return None
        out.append(q)
    return out or None


def _rr_spec(parts: list[str], quals: list[str] | None, center_back: bool):
    """(부위, 잰 방식) → [(정식 라벨 | None, 둘레인가) …]. 못 정하는 칸이 있으면 None."""
    aligned = bool(quals) and len(quals) == len(parts)
    q = quals if aligned else [None] * len(parts)
    if aligned and any(qq not in _RR_FIT[p] for p, qq in zip(parts, q) if p in _RR_FIT):
        return None
    # 소매통이 따로 있는 표(「SLEEVE AROUND」)의 「ARMHOLE AROUND」는 소매통이 아니다(4320 — 한글 머리 「소매 · 소매부리 · 암홀」)
    sleeve_around = any(p == "SLEEVE" and qq in ("AROUND", "GIRTH") for p, qq in zip(parts, q))
    spec: list = []
    for i, (p, qq) in enumerate(zip(parts, q)):
        if p == "WAISTBAND":
            spec.append((None, False))
        elif p == "TOTAL":
            spec.append(("총장", False))
        elif p == "SHOULDER":
            spec.append(("어깨", qq in ("GIRTH", "AROUND")))
        elif p in ("CHEST", "HIP", "THIGH", "HEM"):
            lab = {"CHEST": "가슴", "HIP": "엉덩이", "THIGH": "허벅지", "HEM": "밑단"}[p]
            spec.append((lab, qq != "WIDTH"))
        elif p == "WAIST":
            if qq in ("BAND", "HEIGHT"):
                spec.append((None, False))
            elif qq == "WIDTH":
                spec.append(("허리", False))
            elif qq in ("GIRTH", "AROUND"):
                spec.append(("허리", True))
            else:
                spec.append(("허리?", True))     # 오비 높이인지 허리둘레인지 값으로 정한다(_rr_table)
        elif p in ("SLEEVE", "ARMHOLE"):
            if qq == "LENGTH":
                spec.append(("소매길이" if p == "SLEEVE" else "암홀", False))
            elif qq in ("AROUND", "GIRTH"):
                # 소매통이 따로 있는 표의 「ARMHOLE AROUND」 값은 둘레로 보기엔 작다(4201 「24」 · 4219 「25」 — 재킷) —
                # 단면인지 둘레인지 모르니 칸만 세고 값은 버린다
                spec.append((None, False) if p == "ARMHOLE" and sleeve_around else ("소매통", True))
            elif qq == "OPENING":
                spec.append(("소매단", True))
            else:
                spec.append(("소매?", True))
        elif p == "LENGTH":
            # 래글런 옷의 「LENGTH FROM CENTER BACK」 = 화장
            if qq == "FROM" or (qq is None and center_back):
                spec.append(("화장", False))
            else:
                return None
        elif p == "FRONT":
            spec.append(("밑위", False))
        elif p == "BACK":
            spec.append(("뒤밑위", False))
        else:
            spec.append((None, False))
    # 잰 방식을 못 읽은 소매 칸 — 이 매장의 소매 칸 차례는 「길이 · 통둘레 · 부리둘레」다
    i = 0
    while i < len(spec):
        if spec[i][0] != "소매?":
            i += 1
            continue
        j = i
        while j < len(spec) and spec[j][0] == "소매?":
            j += 1
        run = j - i
        after_hw = i > 0 and spec[i - 1][0] == "화장"
        if run == 3 and not after_hw:
            fill = [("소매길이", False), ("소매통", True), ("소매단", True)]
        elif run == 2 and (after_hw or parts[i] == "ARMHOLE"):
            fill = [("소매통", True), ("소매단", True)]
        elif run == 1 and parts[i] == "SLEEVE" and not after_hw and "SLEEVE" not in parts[i + 1:] \
                and "ARMHOLE" not in parts[:i] + parts[i + 1:]:
            fill = [("소매길이", False)]
        else:
            return None
        spec[i:j] = fill
        i = j
    labs = [s[0] for s in spec if s[0] and s[0] != "허리?"]
    if len(labs) != len(set(labs)):
        return None                               # 「HEM- HEM-」 — 그림 머리가 틀렸다(3587: 첫 HEM 의 한글은 허리)
    return spec


def _rr_value(lab: str, raw: str, girth: bool, rng: dict) -> float | None | bool:
    """한 칸 → 값. None = 빈칸, False = 못 믿을 값(줄을 버린다)."""
    if raw in _RR_DASH or raw in _RR_AMBIG or _RR_SPAN.match(raw):
        return None
    raw = raw.rstrip(".")
    # 소수가 .5 · .0 이 아니면 OCR 이 끝자리를 잘못 읽은 것이다(6861 소매 「56.9」 — 그림 56.5)
    if "." in raw and raw[-1] not in "05":
        return False
    v = float(raw)
    cand = [v]
    # 소수점을 되살리는 것은 끝자리가 5 일 때만 — 이 매장은 0.5cm 단위로 적는다(OCR 이 소수점까지 읽은 칸 310 중 .5 가 295).
    # 「1022」(그림 102 — 4981) · 「358」 같은 것은 OCR 이 수를 하나 더 지어낸 것일 수 있어 줄을 버린다.
    if raw.isdigit() and len(raw) >= 3 and raw.endswith("5"):
        cand.append(v / 10)
    if girth:
        cand = [x / 2 for x in cand]
    lo, hi = rng.get(lab, (3, 200))
    ok = [x for x in cand if lo <= x <= hi]
    return ok[0] if len(ok) == 1 else False


def _rr_row(line: str, n: int):
    """값 줄 → (이름, [토막 n개]) | None."""
    toks = line.split()
    if len(toks) < 2:
        return None
    m = _RR_NAME.match(toks[0])
    if not m:
        return None
    nm = m.group(1)
    nm = "FREE" if nm in ("PREE", "FRFE", "FREF") else nm
    # 「6l」 「I9」 — 숫자 사이의 l · I 는 1 이다(OCR 의 흔한 혼동, 창고 85칸). 첫 자리가 깨진 「Jl」 「él」은 고치지 않는다.
    rest = [re.sub(r"[lI]", "1", t) if re.fullmatch(r"\d+[lI]\d*|[lI]\d+", t) else t for t in toks[1:]]
    for t in rest:
        if not (_RR_NUM.match(t) or _RR_SPAN.match(t) or t in _RR_DASH or t in _RR_AMBIG):
            return None                           # 「Jl」 「él」 「기」 「£77」 — 깨진 칸이 있다
    # 「=」 「—」는 빈칸으로만 센다. 찌꺼기로 보고 빼야 칸 수가 맞는 줄은 버린다 — 6076 「FREE = 32 38 …」은 그림이
    # 「FREE 52 38 …」이다(「5」가 「= 3」으로 깨졌다). 찌꺼기 옆 수는 믿을 수 없다.
    cells = rest
    # US 호수(「S 2」)는 첫 칸 앞의 한 자리 수 — 이름에 붙어 읽히면(「M4」) 이미 떨어졌다
    if len(cells) == n + 1 and m.group(2) is None and nm != "FREE" and re.fullmatch(r"\d", cells[0]):
        cells = cells[1:]
    return (nm, cells) if len(cells) == n else None


_RR_STOP = re.compile(r"(?i)washing|세탁|made in|product of")
_RR_HEAD_EN = re.compile(r"(?i)GIRTH|AROUND|OPENING|WIDTH")


def _rr_blocks(text: str):
    """「SIZE CHART」 칸마다 줄 묶음. 제목을 OCR 이 흘린 그림(창고 177벌 — 영문 머리만 남았다)은 영문 머리(TOTAL …)
    위로 다섯 줄까지(한글 머리)를 시작으로 본다."""
    lines = [ln.strip() for ln in text.splitlines()]
    starts = [i for i, ln in enumerate(lines) if "SIZE CHART" in ln.upper()]
    covered = {j for i in starts for j in range(i, i + 16)}
    for i, ln in enumerate(lines):
        if i in covered or "TOTAL" not in ln.upper() or _RR_HEAD_EN.search(ln):
            continue
        p = _rr_parts(ln)
        if not p or len(p) < 2:
            continue
        st = i
        for j in range(i - 1, max(-1, i - 6), -1):
            if j in covered or _RR_STOP.search(lines[j]):
                break
            st = j
        starts.append(st)
        covered.update(range(st, i + 16))
    starts.sort()
    for a, i in enumerate(starts):
        end = starts[a + 1] if a + 1 < len(starts) else len(lines)
        body = []
        for ln in lines[i:min(end, i + 16)]:
            if _RR_STOP.search(ln):
                break
            if ln:
                body.append(ln)
        yield body


def _rr_table(body: list[str], cat: str):
    """SIZE CHART 한 칸 → (부위 목록, [(이름, {라벨: 값})…]) | None."""
    # 영문 머리가 두 번 찍힌 그림이 있다(3947 — 첫 쌍은 「IENGTH WINTH」로 깨졌다). 둘째 줄까지 칸 수가 맞는 쌍을 먼저 쓴다.
    heads = []
    for i, ln in enumerate(body):
        if "TOTAL" in ln.upper() and not _RR_HEAD_EN.search(ln):
            p = _rr_parts(ln)
            if p and len(p) >= 2:
                q = _rr_quals(body[i + 1]) if i + 1 < len(body) else None
                heads.append((len(q or []) != len(p), i, p, q))
    if not heads:
        # 옛 하의 그림은 영문 첫 줄이 흐린 글씨라 OCR 이 통째로 흘린다(2907 · 3795 …). 한글 둘째 줄 「높이 둘레 둘레 둘레 둘레
        # 밑위 밑위」로 틀을 세워 봤으나(11벌) 그 그림들은 S 줄 이름도 늘 「5 2」 「9 2」로 깨져 옵션과 맞는 표가 하나도 없었다 — 두지 않는다.
        return None
    _, pi, parts, quals = min(heads)
    if len({tuple(h[2]) for h in heads}) > 1:
        return None                               # 두 영문 머리가 칸을 달리 읽었다
    center_back = any("CENTER" in ln.upper() for ln in body[pi + 1:pi + 4])
    # 한글 둘째 줄에 「너비」나 둘째 「단면」(어깨 말고)이 보이면 이 매장 기본(둘레)을 믿지 않는다 — 영문 둘째 줄이 맞아야
    ko2 = [ln for ln in body[:pi] if re.search(r"둘레|단면|길이|높이|너비", ln) and not ln.startswith("-")]
    odd = any("너비" in ln or ln.count("단면") >= 2 for ln in ko2)
    if odd and not (quals and len(quals) == len(parts)):
        return None
    spec = _rr_spec(parts, quals, center_back)
    if not spec:
        return None
    # 영문은 「SLEEVE LENGTH」인데 한글 머리가 「화장 (길이)」인 그림이 있다(6384 오프숄더 블라우스 · 창고 60여 벌) — 한글을 따른다.
    # 어깨 칸이 없는 표(래글런 · 오프숄더)에서 한글 머리의 그 자리가 깨져 소매인지 화장인지 안 보이면 그 칸은 버린다.
    ko1 = [ln for ln in body[:pi] if not ln.startswith("-")
           and len(re.findall(r"총장|종장|어깨|가슴|밑단|소매|허리|화장|힙|허벅지", ln)) >= 2]
    if "소매길이" in [x[0] for x in spec]:
        k = [x[0] for x in spec].index("소매길이")
        if any("화장" in ln for ln in ko1):
            spec[k] = ("화장", False)
        elif "SHOULDER" not in parts and not any(re.search(r"(?:^|\s)소매(?:길이)?(?=\s|$)", ln) for ln in ko1):
            spec[k] = (None, False)
    n = len(spec)
    rows = []
    for ln in body[pi + 1:]:
        r = _rr_row(ln, n)
        if r:
            rows.append(r)
    if not rows:
        return None
    # 오비 높이인지 허리둘레인지 못 읽은 WAIST 칸 — 오비 높이는 한 자리 수(4 · 7)다
    for i, (lab, g) in enumerate(spec):
        if lab != "허리?":
            continue
        vals = [float(c[i].rstrip(".")) for _, c in rows if _RR_NUM.match(c[i])]
        if vals and max(vals) <= 12:
            spec[i] = (None, False)
        elif vals and min(vals) >= 40:
            spec[i] = ("허리", True)
        else:
            return None
    labs = [s[0] for s in spec if s[0]]
    if len(labs) != len(set(labs)) or len(labs) < 2:
        return None
    rng = _rr_ranges(cat)
    got: list = []
    for nm, cells in rows:
        vals = {}
        for (lab, g), raw in zip(spec, cells):
            if not lab:
                continue
            v = _rr_value(lab, raw, g, rng)
            if v is False:
                vals = None
                break
            vals[lab] = v
        if vals is None:
            continue
        old = next((v for x, v in got if x == nm), None)
        if old is not None:
            if old != vals:
                return None                       # 같은 이름 줄이 둘인데 값이 다르다 — 어느 쪽인지 모른다
            continue
        got.append((nm, vals))
    return (tuple(p for p in parts), got) if got else None


def parse_rolarola(text: str, opts: list[str], cat: str = ""):
    """rolarola 의 SIZE CHART → (사이즈 이름, {라벨: [값…]}) | None. 줄 이름이 매장 옵션과 차례까지 같아야 한다."""
    tables = []
    for body in _rr_blocks(text):
        t = _rr_table(body, cat)
        heads = any("TOTAL" in ln.upper() for ln in body)
        if t:
            tables.append(t)
        elif heads:
            tables.append(None)                   # 머리는 있는데 못 읽은 표
    good = [t for t in tables if t]
    if not good:
        return None
    # 같은 그림이 두 번 읽힌 것은 하나로 — 머리가 다른 표가 둘이면(세트의 둘째 벌) 어느 것이 이 옷인지 모른다
    if any(t is None for t in tables) or len({t[0] for t in good}) > 1:
        return None
    rows: list = []
    for _, got in good:
        for nm, vals in got:
            old = next((v for x, v in rows if x == nm), None)
            if old is None:
                rows.append((nm, vals))
            elif old != vals:
                return None
    names = [nm for nm, _ in rows]
    want = [str(o).strip().upper() for o in opts]
    if names != want:
        return None
    labs = [lab for lab in rows[0][1]]
    cols = {lab: [vals.get(lab) for _, vals in rows] for lab in labs}
    cols = {lab: v for lab, v in cols.items() if any(isinstance(x, (int, float)) for x in v)}
    # 사이즈가 커지는데 값이 줄거나(5341 M 총장 「33」 — 53 을 잘못 읽었다) 한 칸에 크게 뛰면 숫자 하나가 잘못 읽힌 것이다 —
    # 범위 안의 값이라 칸 검사로는 못 잡는다. 표를 버린다(이 매장 표는 한 치수에 1~3cm 씩 는다).
    for v in cols.values():
        xs = [x for x in v if isinstance(x, (int, float))]
        if any(b < a - 0.5 or b - a > max(4.0, a * 0.2) for a, b in zip(xs, xs[1:])):
            return None
    if len(cols) < 2 or not _lz_sane(cols, len(names)):
        return None
    # 새 그림(「Size Chart 사이즈 …」)의 가는 글씨에서 OCR 이 「5」를 「3」으로 읽는다 — 5061 총장 53 → 33 · 5611 52 → 32 ·
    # 6076 52 → 「= 32」. 범위 안이라 칸 검사로는 안 걸린다. 상의의 총장이 가슴 단면의 4분의 3도 안 되거나 긴소매의
    # 0.55 배도 안 되면 버린다(다른 매장 HTML 표에서 총장/가슴 0.5 백분위가 0.76 · 총장/소매 0.6, 2026-10-02).
    if cat not in _TPL_BOTTOM:
        for i in range(len(names)):
            at = lambda c: cols[c][i] if c in cols and isinstance(cols[c][i], (int, float)) else None
            ln, ch, sl = at("총장"), at("가슴"), at("소매길이")
            if ln is not None and ((ch and ln < 0.75 * ch) or (sl and sl >= 50 and ln < 0.55 * sl)):
                return None
    return names, cols


def rolarola_pass(rows: dict, ocr: dict, out: dict) -> Counter:
    """_RR_BRANDS 매장의 옷은 SIZE CHART 해석이 유일한 OCR 출처 — 읽히면 넣고, 못 읽으면 기존 OCR 값을 지운다."""
    n: Counter = Counter()
    for k, r in rows.items():
        if k[0] not in _RR_BRANDS:
            continue
        u = r["source_url"]
        ent = out.get(u)
        if ent is not None and ent.get("source") != "ocr":
            continue
        got = None
        if ocr.get(k) and r.get("category") in GARMENT_LABELS:
            opts = [o.strip() for o in (r.get("options") or "").split("|") if o.strip()]
            got = parse_rolarola(ocr[k], opts, r.get("category") or "")
        if got:
            names, cols = got
            out[u] = {"brand_slug": k[0], "source": "ocr", "template": True,
                      "size_names": names, "sizes": sleeve_to_hwajang(cols)}
            n["읽음"] += 1
        elif ent is not None:
            del out[u]
            n["못 읽어 지움"] += 1
    return n


# ── 소수점이 빠진 둘레 표 — 이름 줄 「(cm) 28 29 30 …」 + 라벨 줄(2026-10-01) ───────────────────────────────
# concepts1one(지오다노)의 DETAIL SIZE 그림은 글씨가 가늘어 OCR 이 소수점을 통째로 흘린다:
#     <= (cm) 28 29 30 31 _ 32 _ 33 34 _ 36
#     fw | peel og 허리둘레 - 712 797 822 84.8 87.3 89.9 949        ← 그림은 - 77.2 79.7 82.2 84.8 87.3 89.9 94.9
#     | | 기 엉덩이둘레 - 984 101.0 1035 1060 1086 111 1162
# 세 · 네 자리 맨수는 끝자리 앞에 소수점을 되살린다(712 → 71.2, 1010 → 101.0). 그런데 **숫자 자체를 잘못 읽기도 한다**
# (77.2 → 「712」). 그래서 칸마다 믿을지를 표 스스로에게 묻는다 — 이 매장 표는 사이즈마다 같은 폭으로 늘어난다(허리
# 둘레 인치당 2.54). 사이즈 번호에 대한 직선(테일-센 기울기)에서 벗어난 칸은 버리고(712 → 71.2 는 직선에서 6cm 떨어진다),
# 남은 칸이 셋 미만이거나 3분의 2 미만이면 그 라벨을 통째로 버린다. 「-」는 그 사이즈가 없다는 빈칸이다.
# 둘레(라벨에 「둘레」)는 단면으로 접는다. 라벨이 깨진 줄(「리둘2」 「10빼」)은 읽지 않는다.
_GD_NAMES = re.compile(r"\(\s*cm\s*\)\s*\|?\s*((?:(?:\d{2}|_)\s+)+\d{2})\s*$", re.I)
# 두 칸이 붙은 토막 「95.3978」(= 95.3 · 97.8, 15701)
_GD_PAIR = re.compile(r"^(\d{2,3}\.\d)(\d{2,3}\.?\d)$")
# 이 표에서만 보이는 라벨 오독 — 「열덜이둘레」 「얼덜이둘레」(30505 · 30561). 별칭 표에 넣기엔 너무 낯선 꼴이라 여기서만 고친다.
_GD_TYPO = (("열덜이", "엉덩이"), ("얼덜이", "엉덩이"))


def _gd_val(t: str) -> float | None:
    if re.fullmatch(r"\d{2,3}\.\d{1,2}", t):
        return float(t)
    if re.fullmatch(r"\d{3,4}", t):
        return int(t) / 10
    if re.fullmatch(r"\d{2}", t):
        return float(t)
    return None


def _gd_fit(xs: list[int], ys: list) -> list:
    pts = [(x, y) for x, y in zip(xs, ys) if y is not None]
    if len(pts) < 3:
        return [None] * len(ys)
    sl = sorted((b[1] - a[1]) / (b[0] - a[0]) for i, a in enumerate(pts) for b in pts[i + 1:] if b[0] != a[0])
    slope = statistics.median(sl)
    icpt = statistics.median(y - slope * x for x, y in pts)
    tol = max(0.6, 0.25 * abs(slope))
    keep = [y if y is not None and abs(y - (icpt + slope * x)) <= tol else None for x, y in zip(xs, ys)]
    n_keep = sum(v is not None for v in keep)
    if slope < -0.05 or n_keep < 3 or n_keep * 3 < len(pts) * 2:
        return [None] * len(ys)
    return keep


def parse_girth_decimal(text: str) -> tuple[list[str], dict[str, list]] | None:
    lines = [ln.strip() for ln in (text or "").splitlines()]
    for i, ln in enumerate(lines):
        m = _GD_NAMES.search(ln)
        if not m:
            continue
        names = [x for x in m.group(1).split() if x != "_"]
        # 이름 하나의 앞자리만 깨진 것(「… 33 84 36」의 84 = 34)은 이웃 사이에 끝자리가 같은 수가 하나뿐일 때만 고친다
        for k in range(1, len(names) - 1):
            a, b, c = int(names[k - 1]), int(names[k]), int(names[k + 1])
            if not a < b < c:
                fit = [x for x in range(a + 1, c) if x % 10 == b % 10]
                if len(fit) == 1:
                    names[k] = str(fit[0])
        xs = [int(x) for x in names]
        if len(xs) < 3 or xs != sorted(set(xs)) or not all(20 <= x <= 52 for x in xs):
            continue
        cols: dict[str, list] = {}
        pend = None                                # 값 없이 라벨만 선 줄(「,허벅지둘레」) — 다음 줄의 값이 그 라벨 것이다
        for l2 in lines[i + 1:i + 16]:
            for a, b in _GD_TYPO:
                l2 = l2.replace(a, b)
            toks = [t.strip("|«»()[]'\"“”,;") for t in l2.split()]
            toks = [t for t in toks if t]
            j = next((k for k, t in enumerate(toks) if canon_label(t)), None)
            if j is not None and j == len(toks) - 1:
                pend = toks[j]
                continue
            if j is None:
                # 라벨이 앞 줄에 따로 섰고 이 줄은 머리에 잡음 + 값만(코덱스 017 · concepts1one 30561 「ow 110% iia] =~ 629 B41 654 …」).
                # 끝에서부터 값 칸을 사이즈 수만큼만 모은다. 사이에 깨진 토막 하나(「B41」)는 빈칸으로 — 그 칸은 짐작하지 않는다.
                if not pend:
                    continue
                run: list = []
                bad = 0
                for t in reversed(toks):
                    if len(run) == len(names):
                        break
                    if t in ("-", "–", "—", "_", "=", "=~", "==", "~"):
                        run.append("-")
                    elif re.fullmatch(r"\d{2,4}(?:\.\d{1,2})?", t):
                        run.append(t)
                    elif re.fullmatch(r"[A-Za-z]\d{2,3}|\d{2,3}[A-Za-z]", t) and bad == 0:
                        run.append("-")
                        bad += 1
                    else:
                        break
                raw, pend = pend, None
                if len(run) != len(names):
                    continue
                toks, j = [raw] + run[::-1], 0
            raw = toks[j]
            lab = canon_label(raw)
            pend = None
            cells: list = []
            for t in toks[j + 1:]:
                pm = _GD_PAIR.match(t)
                if t in ("-", "–", "—", "_", "=", "=~", "==", "~"):
                    cells.append("-")
                elif pm:
                    cells += [pm.group(1), pm.group(2)]
                elif re.fullmatch(r"\d{2,4}(?:\.\d{1,2})?", t):
                    cells.append(t)
                else:
                    cells = None                  # 값 사이에 모르는 토막 — 칸을 믿을 수 없다
                    break
            if not cells or len(cells) != len(names) or lab in cols:
                continue
            girth = "둘레" in raw
            lo, hi = RANGES.get(lab, (3, 200))
            ys = []
            for c in cells:
                v = None if c == "-" else _gd_val(c)
                if v is not None and girth:
                    v = round(v / 2, 2)
                ys.append(v if v is not None and lo <= v <= hi else None)
            keep = _gd_fit(xs, ys)
            if any(v is not None for v in keep):
                cols[lab] = [round(v, 1) if v is not None else None for v in keep]
        # 어느 라벨에도 값이 없는 사이즈는 그 상품에 없는 사이즈다(「-」 칸, 30507 의 28) — 이름째 뺀다.
        # 그대로 두면 앱에 고를 수 없는 사이즈 칩이 선다.
        live = [k for k in range(len(names)) if any(v[k] is not None for v in cols.values())]
        if len(cols) >= 2 and live:
            return [names[k] for k in live], {c: [v[k] for k in live] for c, v in cols.items()}
    return None



def iter_jsonl(p):
    """줄 하나가 깨졌다고 판 전체를 버리지 않는다 — 그 줄만 건너뛰고 몇 줄인지 남긴다.

    2026-09-13: 새 매장 13판이 전부 생성물 재생성에서 죽었다. 창고 어딘가에 중간에 끊긴
    줄 하나가 있었고(JSONDecodeError: Unterminated string), 그 한 줄 때문에 CSV·사이즈·
    태그가 통째로 안 만들어졌다 — 매장 221곳치 수집이 앱까지 못 갔다. 크롤러는 같은 자리를
    이미 try 로 감싸고 있었는데 여기만 맨몸이었다.
    조용히 삼키지는 않는다. 끝에 몇 줄을 건너뛰었는지 찍어서, 진짜 깨진 창고면 눈에 띄게 한다.
    """
    for l in p.read_text(encoding="utf-8").splitlines():
        if not l.strip():
            continue
        try:
            yield json.loads(l)
        except json.JSONDecodeError:
            _BAD_LINES[p.name] += 1


# 같은 낱말을 수백만 번 다시 본다 — 치수표의 낱말은 「총장」·「가슴」·숫자 몇 가지가
# 끝없이 되풀이되는데, 그때마다 정규식을 네댓 번씩 다시 돌렸다. py-spy 로 40번 찍어
# 보니 이 함수 안에 있던 것이 **17/40** 이었다(2026-09-20). 값은 글자에만 달렸고
# 돌려주는 것이 문자열이나 None 이라 담아 둬도 남이 못 고친다.
@lru_cache(maxsize=1 << 18)
def canon_label(s: str) -> str | None:
    key = re.sub(r"[\s()（）:：]", "", s).lower()
    if key in {"어깨-소매길이raglansleeve", "어깨–소매길이raglansleeve"}:
        return "화장"
    # 「화장」이 든 라벨은 무조건 화장이다. 뒷목 중심에서 소매끝까지를 가리키는 한 낱말이고,
    # 다른 치수 이름에는 이 말이 안 들어간다. 그런데 라벨을 찾는 자리는 왼쪽부터 보므로
    # 「소매화장」에서 앞의 「소매」가 먼저 걸려 소매길이가 됐다 — 20cm 넘게 다른 치수다.
    # 전수로 재니 소매화장 81 · 소매길이화장 11 · 어깨화장 1 (2026-09-15, rough-side
    # 「소매화장 86/88/90」이 소매길이로 서 있었다). 화장품·화장실은 뺀다.
    if "화장" in key:
        return None if re.search(r"화장[품실대]", key) else "화장"
    if key in ALIAS:
        return ALIAS[key]
    m = LABEL_RX.search(s)
    if not m:
        return None
    if OTHER_GARMENT.search(s[:m.start()]):
        return None
    g = re.sub(r"\s+", "", m.group(0))
    # 한 글자 별칭(「품」=가슴, 「힙」=엉덩이)은 홀로 설 때만 받는다 — 그냥 두면
    # 「제품색상은」·「상품」·「품목」이 전부 가슴이 된다(2026-09-05: 그 탓에 diafvine
    # 두 벌이 안내 문장을 값 줄로 오해해 표를 통째로 잃었다).
    if len(g) <= 1:
        near = (s[max(0, m.start() - 1):m.start()] + s[m.end():m.end() + 1])
        if re.search(r"[가-힣A-Za-z]", near):
            return None
    label = ALIAS.get(g.lower())
    # 「앞옆목~밑단」은 두 지점 사이의 길이다. 밑단 너비로 읽으면 121 이 12.1 로 접힌다.
    if label == "밑단" and re.fullmatch(
            r"(?:[가-힣]{1,14}(?:부터|에서|[~∼～〜→–—-])(?:앞|뒤)?밑단(?:까지)?|"
            r"(?:from)?(?:shoulder(?:point)?|(?:front|back)?neck(?:line)?|waist(?:line)?|hps|snp|strap)"
            r"(?:to|[~–—-])(?:the)?hem)(?:cm)?", key):
        return None
    return label


RANGE_RX = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*[~\-–—]\s*(\d+(?:[.,]\d+)?)\s*$")


# 표의 머리말이지 사이즈 이름이 아닌 말. 「52 SIZE 61 36.2」에서 앞의 52 를 놓치면
# 「SIZE」가 사이즈 이름이 되어 앱 화면에 「SIZE」라는 사이즈가 섰다(2026-09-06).
# SIZE_NAME 이 네 글자 영숫자를 받아 그냥 통과한다. 읽기 단계에서 줄을 버리면 멀쩡한
# 치수까지 함께 날아가므로(frizmworks 총장 73·어깨 58…), 이름만 비운다.
NOT_A_SIZE = re.compile(r"(?i)^(?:sizes?|사이즈|cm|inch|in|item|model|note)$")


def _row_name_ok(nm: str) -> bool:
    """값 줄 머리의 사이즈 이름인가. 「M」·「00F」 같은 짧은 표기와, 세트 상품의 옷 이름
    (「Tube Top」·「Bolero」)을 함께 받는다."""
    return bool(nm) and (re.fullmatch(SIZE_NAME, nm, re.I) or re.fullmatch(SET_NAME, nm, re.I))


def fix_value(label: str, raw: str, girth: bool = False) -> float | None:
    raw = str(raw).strip()
    # 「33~40」 — 밴딩 허리처럼 늘어나는 칸. 브라우저가 받아온 표에 있고, 그대로 float()
    # 하면 병합이 통째로 죽는다(2026-09-04). 한 칸에 한 수만 담는 구조라 가운뎃값을 쓴다 —
    # 작은 쪽만 쓰면 「허리 33」이 되어 실제보다 훨씬 작게 보이고, 큰 쪽만 쓰면 그 반대다.
    m = RANGE_RX.match(raw)
    if m:
        a, b = (float(x.replace(",", ".")) for x in m.groups())
        raw = f"{(a + b) / 2:.1f}"
    try:
        v = float(raw.replace(",", "."))
    except ValueError:
        return None
    if girth:
        v = v / 2   # 「가슴둘레 111」은 둘레 — 국내 표기 기준(단면)으로 맞춘다(rough-side, 2026-09-04)
    lo, hi = RANGES.get(label, (3, 200))
    # 소수점이 떨어진 숫자(355 → 35.5, 3500 → 35.0, 10400 → 104.0) — 범위에 들어올 때까지 10 으로 나눈다.
    # 「3225」처럼 어느 자리로도 안 맞는 것은 범위 밖으로 버려진다.
    # 세 자리 이상일 때만 되살린다. 두 자리 수에는 떨어질 소수점이 없는데도 이 규칙이
    # 돌아서, 상한을 아슬아슬하게 넘긴 값이 그럴듯한 쓰레기로 바뀌었다 —
    # 소매길이 상한이 80 이라 「M 67 62 80 / L 68.5 63.5 81 / XL 70 65 82」가
    # [80, 8.1, 8.2] 가 됐다(frizmworks, 2026-09-05). 범위를 넘으면 버리는 게 맞다.
    # 둘레는 반으로 접은 뒤에 되살리므로 조금 넘친 값까지 10 으로 나누면 쓰레기가 된다 — 「밑단 둘레 204」가
    # 102 → 10.2 로 섰다(조사 2026-09-29). 소수점이 떨어진 둘레(995 → 497.5)는 상한의 세 배를 훌쩍 넘으니 그때만.
    if raw.isdigit() and len(raw) >= 3 and (not girth or v > 3 * hi):
        for _ in range(3):
            if v <= hi:
                break
            v = v / 10
    return v if lo <= v <= hi else None


# 머리를 괄호 안에 몰아 적고 값은 슬래시로 나열하는 표 — 표가 아니라 문장이다.
#     SIZE ( LENGTH / WAIST / CROTCH / HIP / THIGH / HEM)
#     S l 108cm / 29cm / 22cm / 40cm / 22cm / 15cm
# badblood 가 이 꼴이라 「원본에 실측이 없다」로 세고 있었다(사람이 화면으로 짚어 줌,
# 2026-09-05). 사이즈 이름과 값 사이의 「l」은 세로선을 OCR·폰트가 흘려 쓴 것이다.
_PAREN_HEAD = re.compile(r"(?:size|사이즈)\s*[\(（]\s*([^)）]{6,140})[\)）]", re.I)


# 라벨을 빗금으로 나란히 적고 그 아래 값도 빗금으로 잇는 꼴. 표가 아니라 **글**이라
# 머리줄을 찾는 갈래가 전부 헛돈다:
#
#     ∥ Size Guide ∥ 총장 / 어깨 / 가슴 / 밑단 / 소매길이 / 소매통 / 소매단
#     S 61 / 55.9 / 64.8 /53.3 / 52.7/20.3/13.3   M 61.6 /57.2 / 67.3 / 54 / 53.3/ 20.6 /13.7
#
# 이 글은 **이미 창고에 있다** — 매장이 상세 설명에 적어 둔 것을 그대로 받아 왔는데
# 읽는 갈래가 없었을 뿐이다(2026-09-17 전수 287벌). 사람이 상품 페이지에서 짚어 줬다.
_SLASH_ROW = re.compile(r"(\d{1,3}(?:[.,]\d)?)\s*/\s*(?=\d)")
_SLASH_CUT = re.compile(r"/\s*[^\s/,]{1,16}\s+$")


def preserve_measurement_ranges(entry: dict, text: str = "", raw_ranges: dict | None = None) -> dict:
    """같은 표의 양 끝값을 따로 읽어 범위를 복원한다. 보통 치수 둘 이상이 일치해야 받는다."""
    sizes = entry.get("sizes") or {}
    n = max((len(v) for v in sizes.values()), default=0)
    dual_rx = re.compile(r"앞\s*[/~–-]\s*뒤|뒤\s*[/~–-]\s*앞|좌\s*[/~–-]\s*우|front\s*[/~–-]\s*back", re.I)
    dual = {canon_label(c) for c in (raw_ranges or {}) if dual_rx.search(c)}
    for m in dual_rx.finditer(text or ""):
        before = list(LABEL_RX.finditer(text[max(0, m.start() - 70):m.start()]))
        if before:
            dual.add(canon_label(before[-1].group(0)))
    found = {}
    for c, vals in (raw_ranges or {}).items():
        if canon_label(c) in dual:
            continue
        if not isinstance(vals, list) or len(vals) != n:
            continue
        girth = "단면" not in c and ("둘레" in c or "circum" in c.lower())
        if girth:
            vals = [[x / 2 for x in v] if isinstance(v, list) and len(v) == 2
                    and all(isinstance(x, (int, float)) for x in v) else v for v in vals]
        found[canon_label(c) or c] = vals
    # 오차 안내문의 「1~3cm」도 있어서, 범위가 든 글이라는 이유만으로 표를 바꾸지 않는다.
    span = re.compile(r"(?<!\d{4}-)(?<![\d.])(\d{1,3}(?:\.\d{1,2})?)\s*[~–—-]\s*"
                      r"(\d{1,3}(?:\.\d{1,2})?)(?![\d.])(?:\s*\(밴딩\))?")
    matches = [m for m in span.finditer(text or "") if 3 <= float(m.group(1)) < float(m.group(2)) <= 200]
    if matches and len(text) > 4000:
        # 리뷰까지 붙은 긴 글은 범위 주변 표만 본다. 전체 문장을 반복 파싱하면 수집이 멎는다.
        out = preserve_measurement_ranges(entry, raw_ranges=raw_ranges)
        windows = dict.fromkeys(text[max(0, m.start() - 1500):m.end() + 1500] for m in matches)
        for window in windows:
            out = preserve_measurement_ranges(out, window)
        return out
    if matches:
        ends = [span.sub(lambda m: m.group(i), text) for i in (1, 2)]
        import crawl_cafe24 as crawl
        def labeled(t):
            t = crawl.strip_model_measurements(t)
            raw, seq = {}, []
            for m in crawl.SIZE_RX.finditer(t):
                key = re.sub(r"\s+", "", m.group(1)).lower()
                nums = [float(x) for x in re.findall(r"\d{1,4}(?:\.\d{1,2})?", m.group(2))]
                nums = [x for x in nums if 3 <= x <= 200]
                if nums:
                    raw.setdefault(key, nums)
                    seq.append((key, nums, m.start()))
            repeated = crawl.repeated_block_table(seq, t)
            if repeated:
                raw.update(crawl.collapse_repeated_columns(repeated))
            raw = clean_html_table(raw, t)
            return raw.get("_names"), normalize_html(raw)
        parsers = (parse_paren_slash, labeled,
                   lambda t: parse_matrix([l.strip() for l in t.splitlines() if l.strip()]))
        for parse in parsers:
            a, b = parse(ends[0]), parse(ends[1])
            if not a or not b or a[0] != b[0] or set(a[1]) != set(b[1]):
                continue
            if a[0] and len(a[0]) != n:
                continue
            names = entry.get("size_names")
            if names and a[0] and [size_key(x) for x in names] != [size_key(x) for x in a[0]]:
                continue
            ordinary = {c for c in a[1] if a[1][c] == b[1][c] and a[1][c] == sizes.get(c)
                        and len(a[1][c]) == n}
            if len(ordinary) < 2:
                continue
            for c in a[1]:
                av, bv = a[1][c], b[1][c]
                if len(av) != n or len(bv) != n or av == bv or c not in sizes or c in dual:
                    continue
                # 이미 단면으로 바뀐 둘레 표를 원문의 두 배 범위로 되돌리지 않는다.
                if len(sizes[c]) != n or any(isinstance(x, (int, float)) and
                        isinstance(a, (int, float)) and isinstance(b, (int, float)) and not a <= x <= b
                        for x, a, b in zip(sizes[c], av, bv)):
                    continue
                if all(isinstance(x, (int, float)) and isinstance(y, (int, float)) and x <= y
                       for x, y in zip(av, bv)):
                    found[c] = [[x, y] if x < y else None for x, y in zip(av, bv)]
    if not found:
        return entry
    out = {**entry, "sizes": {c: list(v) for c, v in sizes.items()}, "ranges": {canon_label(c) or c: v for c, v in (entry.get("ranges") or {}).items()}}
    for c, spans in found.items():
        lo, hi = RANGES.get(c, (3, 200))
        if not any(spans) or any(v is not None and (not isinstance(v, list) or len(v) != 2
                or not all(isinstance(x, (int, float)) for x in v) or not lo <= v[0] < v[1] <= hi) for v in spans):
            continue
        out["ranges"][c] = spans
        if c in out["sizes"]:
            vals = [None if r else x for x, r in zip(out["sizes"][c], spans)]
            if any(x is not None for x in vals):
                out["sizes"][c] = vals
            else:
                out["sizes"].pop(c)
    if not out["ranges"]:
        out.pop("ranges")
    return out


def parse_slash_table(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    """빗금으로 이은 라벨 줄 + 빗금으로 이은 값 줄."""
    best = None
    for m in re.finditer(r"(?:[^\s/,]{1,16}\s*/\s*){2,}[^\s/,]{1,16}", text or ""):
        # 라벨 줄의 **뒤토막**만 잡혔으면 칸 수를 못 믿는다. 라벨에 빈칸이 있으면
        # (「Front rise」) 빈칸 없는 토막만 이어지는 이 눈이 앞을 잘라 먹는다:
        #     Size (Length / Waist / Front rise / Back rise / Thigh / Hem)
        #     M: 111 / 30inch / 36 / 40 / 34 / 28
        # 「rise / Thigh / Hem)」 세 칸으로 보면 36·40·34 가 밑위·허벅지·밑단이 되는데
        # 실제로는 밑위·뒤밑위·허벅지다(2026-09-17 실측: 이 꼴 2벌이 그렇게 틀렸다).
        # 바로 앞이 「/ 낱말 」이면 잘린 것이므로 통째로 버린다.
        if _SLASH_CUT.search(text[max(0, m.start() - 24):m.start()]):
            continue
        toks = [x.strip() for x in m.group(0).split("/")]
        labels = [canon_label(x) for x in toks]
        if sum(1 for c in labels if c) < 3:
            continue
        if len({c for c in labels if c}) != sum(1 for c in labels if c):
            continue                      # 같은 라벨이 두 번이면 자리를 못 믿는다
        n = len(labels)
        names, cols, seen_rows = [], {c: [] for c in labels if c}, set()
        tail = text[m.end():m.end() + 60 * n + 260]
        # 「이름 값/값/값…」이 이어지는 만큼 받는다
        # 이름 뒤에 「S- 59 / …」처럼 잇는 글자가 온다(tibaeg). 이름 칸을 느슨하게
        # 두면 눈이 「F-59」를 이름 5 + 값 9 로 쪼개 첫 값을 망가뜨리므로, 값 줄은
        # **숫자 한가운데서 시작할 수 없게** 막는다(2026-09-17 실측: tibaeg 1664).
        for rm in re.finditer(rf"(?:([A-Za-z0-9가-힣]{{1,6}})\s*[-:.)]?\s*)?(?<![\d.,])"
                              rf"((?:\d{{1,3}}(?:[.,]\d)?\s*/\s*){{{n-1}}}\d{{1,3}}(?:[.,]\d)?)", tail):
            vals = [x.strip() for x in re.split(r"\s*/\s*", rm.group(2))]
            if len(vals) != n:
                continue
            nm = (rm.group(1) or "").strip()
            if nm and not re.fullmatch(SIZE_NAME, nm, re.I):
                nm = ""
            # 같은 값 줄이 두 번 오면 접는다 — 크롤러가 description 과 detail_text 를
            # 따로 담는데 매장에 따라 둘이 같은 글이라, 이어 붙이면 표가 두 벌이 된다.
            if tuple(vals) in seen_rows:
                continue
            seen_rows.add(tuple(vals))
            names.append(nm.upper() or str(len(names) + 1))
            for c, v in zip(labels, vals):
                if c:
                    cols[c].append(fix_value(c, v))
        cols = {c: v for c, v in cols.items()
                if v and any(isinstance(x, (int, float)) for x in v)}
        if len(cols) < 3:
            continue
        sc = (len(names), len(cols))
        if best is None or sc > best[0]:
            best = (sc, (names, cols))
    return best[1] if best else None


_M_TYPO = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,2})?)\s*m(?![a-zA-Z])")


def _fix_m_typo(text: str) -> str:
    """괄호 머리 뒤 400자 안의 「53m」(cm 의 c 가 빠진 오타)를 「53cm」로 — 칸 하나가 안 맞아
    badblood 17벌이 줄째 버려졌다(조사 2026-09-29). 머리 밖의 글(「1m 거리」 따위)은 건드리지 않는다."""
    out, last = [], 0
    for m in _PAREN_HEAD.finditer(text):
        a = max(m.end(), last)
        b = min(len(text), m.end() + 400)
        if a >= b:
            continue
        out.append(text[last:a])
        out.append(_M_TYPO.sub(r"\1cm", text[a:b]))
        last = b
    out.append(text[last:])
    return "".join(out)


def parse_paren_slash(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    best = None
    text = _fix_m_typo(text or "")
    for m in _PAREN_HEAD.finditer(text):
        labels = [canon_label(w) for w in re.split(r"[/,·|]", m.group(1))]
        # 같은 라벨이 두 번 나오면(「Front rise / Back rise」는 둘 다 밑위) 뒤엣것을
        # 「모르는 칸」으로 둔다 — 통째로 거부하면 자리가 멀쩡한 표를 버리게 된다.
        seen_lab: set[str] = set()
        for i, c in enumerate(labels):
            if c and c in seen_lab:
                labels[i] = None
            elif c:
                seen_lab.add(c)
        known = [c for c in labels if c]
        if len(known) < 2:
            continue
        n = len(labels)
        # 밴딩 허리는 「34~44」처럼 범위로 적는다(9999archive) — 칸 하나로 받아
        # fix_value 가 가운뎃값을 쓰게 한다. 숫자만 긁으면 34 와 44 가 두 칸이 된다.
        num = r"\d{1,4}(?:[.,]\d{1,2})?"
        # 범위는 「34~44」 · 「34-44」(붙여 쓴 줄표)만 — 띄운 「 - 」는 줄 머리 글머리표다(egnarts 「- S(95) : …」).
        # 「30.5cm, 33cm, 35.5cm」처럼 쉼표로 늘어놓은 칸(조절 허리)은 받되 값은 비운다 — 가운뎃값은 틀린 값이다.
        one = rf"{num}\s*(?:cm)?(?:\s*[~–]\s*{num}|-{num})?\s*(?:cm)?"
        cell = rf"{one}(?:\s*,\s*{one})*"
        # 보이지 않는 글자(\ufeff·\u200b)가 여러 개 붙기도 한다 — 하나만 허용했더니
        # badblood 「… 밑단) \ufeff\ufeff S | 61 cm / …」를 놓쳤다(2026-09-05).
        # 줄 머리의 글머리표(「- 」)와 이름 뒤 괄호(「S(95)」 · 「1 (24"~34")」)도 받는다 — egnarts 는 이 꼴이라 첫 줄만
        # 읽히거나 칸이 밀렸다(조사 2026-09-29). 괄호 안은 한국 사이즈라 이름으로 쓰지 않는다.
        row_rx = re.compile(rf"[\ufeff\u200b\s]*(?:[-–•·]\s*)?({SIZE_NAME})(?:\s*\([^)]{{1,30}}\))?\s*[l|Iㅣ:\-–]?\s*"
                            rf"((?:{cell}\s*/\s*){{{n - 1}}}{cell})(?![\d.,])", re.I)
        names, cols = [], {c: [] for c in known}
        pos = m.end()
        while len(names) < 8:
            r = row_rx.match(text, pos)
            if not r:
                # 행 사이 설명은 건너뛰되 다음 표·모델 구역은 넘지 않는다.
                stop = re.search(r"(?i)\bmodel\b|모델|(?:size|사이즈)\s*[（(]", text[pos:])
                end = pos + stop.start() if stop else len(text)
                r = row_rx.search(text, pos, end)
                if not r or not re.fullmatch(r"XXS|XS|S|M|L|XL|XXL|\d{1,2}", r.group(1), re.I):
                    break
            if r.group(1).upper() in names:
                break
            nums = [re.sub(r"\s*cm\s*$", "", x.strip(), flags=re.I)
                    for x in re.split(r"\s*/\s*", r.group(2))][:n]
            if len(nums) < n:
                break
            names.append(r.group(1).upper())
            for c, raw in zip(labels, nums):
                if c:
                    v = None if re.search(r"\d\s*(?:cm)?\s*,\s*\d", raw) else fix_value(c, raw)
                    cols[c].append(v)
            pos = r.end()
            trailing = re.match(r"\s*/(?!\s*\d)", text[pos:])
            if trailing:
                pos += trailing.end()
        cols = {c: v for c, v in cols.items() if any(x is not None for x in v)}
        if names and len(cols) >= 2 and (best is None or len(cols) > len(best[1])):
            best = (names, cols)
    return best


_PAIR = re.compile(r"([가-힣A-Za-z][가-힣A-Za-z0-9]{0,9})\s*[:\-]?\s*"
                   r"(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:cm|CM|센티)?(?![\d.])")


_NO_VALUE_WORD = re.compile(r"\s*[:=]?\s*(?:레글런|래글런|라글란|raglan)(?![가-힣A-Za-z0-9])", re.I)


def _label_value_pairs(s: str, prefix: bool = False) -> list[tuple[str, str, int]]:
    """「라벨 값」 짝을 뽑는다. prefix면 뒤의 안내문 앞까지 읽은 칸을 남긴다."""
    out: list[tuple[str, str, int]] = []
    end = 0
    for m in LABEL_RX.finditer(s):
        if m.start() < end:
            continue                    # 값 대신 쓴 '레글런'은 앞 칸에서 이미 소비했다
        if prefix and re.search(r"[가-힣A-Za-z0-9]", re.sub(r"\([^)]*\)", " ", s[end:m.start()])):
            break
        lab = canon_label(m.group(0))
        if not lab:
            continue
        mv = re.match(r"\s*[:=]?\s*(\d{1,3}(?:[.,]\d{1,2})?)(?![\d.,])\s*(?:cm|CM)?", s[m.end():])
        if not mv:
            # 「어깨 레글런 가슴 58 …」 — 잴 수 없는 칸이라 값 대신 낱말을 적었다. 그 라벨만 건너뛴다
            # (saintpain 4벌이 줄째 버려졌다. 창고 창 글 3,882개 전수에서 얻음 4 · 잃음 0, 조사 2026-09-29).
            missing = _NO_VALUE_WORD.match(s[m.end():])
            if missing:
                end = m.end() + missing.end()
                continue
            return out if prefix else []
        out.append((lab, mv.group(1), m.start()))
        end = m.end() + mv.end()
    return out


# 사이즈가이드 창의 「구역 · 이름 줄 · 라벨 줄」 표 — 프레클 창이 이 꼴이다(조사 2026-09-29):
#     SIZE            ← 구역 낱말(SIZE · TOP · PANTS · SKIRT …)
#     F               ← 사이즈 이름 줄(F · FREE · S M · 1 2)
#     가슴 67         ← 라벨 한 줄에 값(값이 다음 줄로 내려가기도 한다 — 「가슴\n54」)
#     어깨 71.5
#     INFO …          ← 여기서 멈춘다. 뒤의 「MODEL SIZE top 55 …」는 모델 몸 치수다.
# 창고에 받아 둔 383줄 가운데 한 줄도 안 읽혔다(parse_pair_rows · grid · stack 이 다 거절).
# 「허리(최소)」 「총장(앞)」 「(속치마)」처럼 단서가 붙은 줄은 짐작하지 않고 뺀다. 첫 구역만 쓴다.
_SS_SECTION = re.compile(r"^(?:SIZE|TOP|TEE|BOTTOM|PANTS|SKIRT|JACKET|DRESS|VEST|CARDIGAN|OUTER|SET)$", re.I)
_SS_NAMES = re.compile(r"^((?:XXS|XS|S|M|L|XL|XXL|F|FREE|OS|\d{1,3})(?:\s+(?:XXS|XS|S|M|L|XL|XXL|F|FREE|OS|\d{1,3}))*)$", re.I)
_SS_NUM = r"\d{1,3}(?:\.\d)?"
_SS_STOP = re.compile(r"^(?:INFO|소재|MODEL|사이즈\s|두께감|top\s|bottom\s|height)", re.I)


# ── 모자 실측 (사람 결정 2026-09-29 「모자 칸도 받는다」) ──────────────────────────────
# 옷 칸(총장·가슴 …)만 있어서 모자는 매장이 치수를 적어도 버렸다(NO_SIZE_AXIS_CODES). 모자 4,945벌 가운데
# 1,397벌(54곳)은 받아 둔 글에 이미 「머리둘레 57 · 깊이 9 · 챙길이 6」이 있었다 — 다시 걷지 않고 글에서 읽는다.
# 머리둘레는 **둘레 그대로** 둔다(머리에 맞는지를 보는 값이라 단면으로 접지 않는다). 모자 칸은 모자에만 쓴다.
# 조절형 「47-61」 · 「54~62」은 가운뎃값을 만들지 않고 ranges 칸에 [작은값, 큰값]으로 둔다(사람 결정 「다 받아」).
HEAD_LABELS = {
    "머리둘레": r"머리\s?둘레|헤드\s?둘레|head\s*circumference|circumference|head\s*size|head|둘레",
    "깊이": r"깊이|depth|crown|높이|height",
    "챙길이": r"챙\s?길이|챙|visor|brim|bill",
}
HEAD_RANGES = {"머리둘레": (44, 70), "깊이": (4, 40), "챙길이": (2, 15)}
_HEAD_NUM = r"\d{1,2}(?:\.\d)?"
_HEAD_RX = re.compile(
    r"(?<![가-힣A-Za-z])(" + "|".join(f"(?:{v})" for v in HEAD_LABELS.values()) + r")"
    r"\s*(?:\((?:cm|CM)\))?\s*[:：\-]?\s*"
    rf"({_HEAD_NUM}(?:\s*(?:cm|CM))?(?:\s*[~\-–]\s*{_HEAD_NUM})?(?:\s*(?:cm|CM))?(?:\s*/\s*{_HEAD_NUM}(?:\s*(?:cm|CM))?){{0,3}})"
    r"(?![\d.])", re.I)


def _head_canon(lab: str) -> str | None:
    for c, rx in HEAD_LABELS.items():
        if re.fullmatch(rf"(?:{rx})", lab.strip(), re.I):
            return c
    return None


def parse_head(text: str) -> tuple[dict[str, list[float]], dict[str, list[list[float]]]] | None:
    """모자 글에서 (칸 → 사이즈별 값, 칸 → 사이즈별 [작은값, 큰값]). 칸 둘 이상일 때만 — 글 속 「둘레」 한 마디를 표로 읽지 않게."""
    from accessory_sizes import parse_dimensions
    table = parse_dimensions(text, "head")
    if table and all(HEAD_RANGES[k][0] <= v <= HEAD_RANGES[k][1] for k, vs in table["sizes"].items() for v in vs):
        return table["sizes"], {}
    sizes: dict[str, list[float]] = {}
    ranges: dict[str, list[list[float]]] = {}
    for m in _HEAD_RX.finditer(text or ""):
        c = _head_canon(m.group(1))
        if not c or c in sizes or c in ranges:
            continue                      # 글이 두 번 실리는 매장이 많다 — 첫 번만
        lo, hi = HEAD_RANGES[c]
        vals, rngs = [], []
        for cell in re.split(r"\s*/\s*", re.sub(r"(?i)\s*cm", "", m.group(2))):
            mr = re.fullmatch(rf"({_HEAD_NUM})\s*[~\-–]\s*({_HEAD_NUM})", cell.strip())
            if mr:
                a, b = float(mr.group(1)), float(mr.group(2))
                if lo <= a < b <= hi:
                    rngs.append([a, b])
            else:
                try:
                    v = float(cell)
                except ValueError:
                    continue
                if lo <= v <= hi:
                    vals.append(v)
        if vals and not rngs:
            sizes[c] = vals
        elif rngs and not vals:
            ranges[c] = rngs
    if len(sizes) + len(ranges) < 2:
        return None
    n = {len(v) for v in list(sizes.values()) + list(ranges.values())}
    if len(n) != 1:
        return None                       # 칸마다 사이즈 수가 다르면 어느 값이 어느 사이즈인지 모른다
    return sizes, ranges


def add_dimensions(out: dict, records: dict) -> int:
    """잡화 축은 옷 표 정리가 끝난 뒤 싣는다. 기존 수기 결과가 우선이다."""
    from accessory_sizes import parse_bag_axes, parse_dimensions, parse_head_mm, parse_shoe_reference
    count = 0
    for url, (row, record) in records.items():
        if (out.get(url) or {}).get("source") == "manual":
            continue
        code = row.get("category_code")
        axis = {"bags": "bag", "accessories": "accessory", "headwear": "head", "shoes": "shoe"}.get(code)
        if not axis:
            continue
        if axis == "shoe":
            if url in out:
                continue
            text = "\n".join(record.get(k) or "" for k in ("description", "detail_text"))
            table = parse_shoe_reference(text)
            if table:
                out[url] = {**table, "brand_slug": row["brand_slug"], "source": "html"}
                count += 1
            continue
        table = record.get("dimension_table")
        if not isinstance(table, dict) or not table.get("sizes") or (axis == "head") != (table.get("axis") == "head"):
            text = "\n".join(record.get(k) or "" for k in ("description", "detail_text"))
            table = parse_dimensions(text, axis) if axis != "head" else None
            if not table and axis == "bag" and url not in out:
                table = parse_bag_axes(text)
            if axis == "head" and url not in out:
                table = parse_head_mm(text)
        if not table:
            continue
        out[url] = {**deepcopy(table), "axis": axis, "brand_slug": row["brand_slug"], "source": "html"}
        count += 1
    return count


# 「가슴둘레 106 / 111」처럼 라벨에 둘레가 붙은 줄의 값을 **읽기 전에** 반으로 접는다.
# canon_label 이 「둘레」를 떼어 버려 해석기 뒤에서는 둘레인지 알 길이 없다 — normalize_html(크롤러 표)만
# 접고 있어서 글 · 창 · 사진으로 읽은 둘레는 범위를 넘어 버려지거나 두 배로 섰다(bourie · ostkaka 조사 2026-09-29).
# 라벨 바로 뒤에 이어지는 수만 접는다(같은 줄 뒤의 「총장 70」은 그대로). 값이 둘레 문턱(GIRTH_MIN) 아래면
# 단면을 둘레라 적은 것이라 두고, 모델 몸 치수 줄은 건드리지 않는다. 접은 값은 소수로 적어 fix_value 의
# 「소수점 떨어진 수」 되살리기가 다시 돌지 않게 한다.
_GIRTH_LINE = re.compile(r"(?<![가-힣A-Za-z])(?:[A-Z]\s*[.)]\s*)?(?:바지\s*|치마\s*)?(가슴|밑단|허리|엉덩이|힙|허벅지)\s*둘레\s*(?:\(\s*cm\s*\))?\s*[:：|]?\s*"
                         r"((?:\d{2,3}(?:\.\d{1,2})?\s*(?:cm|CM)?(?:\s*[/|,]\s*|\s+|$))+)")
_INCH_WORD = re.compile(r"(?i)\binch|\d\s*(?:in\b|\")|인치")
_GIRTH_BODY = re.compile(r"(?i)모델|model|착용|키\s*\d|height|신장")


def halve_girth_lines(text: str) -> str:
    if not text or "둘레" not in text:
        return text
    lines = text.split("\n")
    # 「[모델 사이즈]」 같은 짧은 머리줄 아래 몇 줄은 모델 몸 치수다(「가슴둘레 75cm」 — 그 줄엔 모델이라는 낱말이 없다).
    # 긴 줄에 「모델」 「착용시」가 섞인 것은 머리줄이 아니다 — ostkaka 는 표 · 모델 안내 · 주의사항을 **한 줄**에
    # 적어서 줄째 건너뛰면 둘레를 하나도 못 접는다(전후 대조 2026-09-29). 그런 줄은 둘레 바로 앞(60자)만 본다.
    body_rows: set[int] = set()
    for i, ln in enumerate(lines):
        if len(ln.strip()) <= 30 and _GIRTH_BODY.search(ln):
            body_rows.update(range(i, i + 6))
    # 인치로 적은 줄(「가슴둘레 131 inch」 — loeuvre)은 둘레든 아니든 cm 가 아니다. 접지 않는다.
    todo = [i for i, ln in enumerate(lines) if "둘레" in ln and i not in body_rows and not _INCH_WORD.search(ln)]
    near_body = lambda ln, m: bool(_GIRTH_BODY.search(ln[max(0, m.start() - 60):m.start()]))
    canon = lambda w: "엉덩이" if w == "힙" else w

    def val(c: str, k: str) -> float:
        # OCR 이 소수점을 흘린 세 자리(「허리둘레 77.5 826 87.6」의 826 = 82.6). 접은 뒤엔 소수라 fix_value 가
        # 되살리지 못하므로 여기서 먼저 — 반으로 접어도 상한의 세 배를 넘는 세 자리 정수만. 상한을 조금 넘는 정도로
        # 되살리면 플레어 치마의 「밑단둘레 124」가 12.4 → 6.2 가 됐다(코덱스 012 · ostkaka 1953 · 2386).
        v = float(k)
        return v / 10 if "." not in k and len(k) == 3 and v / 2 > 3 * RANGES.get(c, (3, 200))[1] else v
    # 한 글의 다른 둘레 줄이 문턱을 넘었으면 그 글의 「둘레」 글자는 믿는다 — 바지 「밑단둘레 40」은 윗옷 기준
    # 문턱(60) 아래지만 같은 표의 「허리둘레 65 · 힙둘레 104」가 둘레임을 보여 준다.
    proven = any(val(canon(m.group(1)), k) >= GIRTH_MIN[canon(m.group(1))]
                 for i in todo for m in _GIRTH_LINE.finditer(lines[i]) if not near_body(lines[i], m)
                 for k in re.findall(r"\d{2,3}(?:\.\d{1,2})?", m.group(2)))

    def _half(m: re.Match) -> str:
        if near_body(m.string, m):
            return m.group(0)
        c = canon(m.group(1))
        nums = re.sub(r"\d{2,3}(?:\.\d{1,2})?",
                      lambda k: str(val(c, k.group(0)) / 2) if proven or val(c, k.group(0)) >= GIRTH_MIN[c] else k.group(0),
                      m.group(2))
        return m.group(0)[: m.start(2) - m.start(0)] + nums
    for i in todo:
        lines[i] = _GIRTH_LINE.sub(_half, lines[i])
    return "\n".join(lines)


# 사이즈 이름 줄을 먼저 적고 라벨마다 값을 빗금으로 잇는 글 — ostkaka 가 이 꼴이다(조사 2026-09-29):
#     SIZE(CM) S / M
#     총기장 49 / 50
#     가슴둘레 106 / 111
#     사이즈는 단면 기준 …        ← 매장이 적은 기준. 「단면」이면 둘레 글자보다 앞선다.
# 크롤러는 매장 공용 인치 표를 잡았고(그래서 버려진다) 이 글을 읽는 갈래가 없었다.
# 「<S> 총기장 : 74.5 어깨 : 46 … <M> …」처럼 사이즈마다 덩어리로 적은 꼴도 같은 매장에 있어 함께 읽는다.
_NS_NM = r"(?:XXS|XS|S|M|L|XL|XXL|2XL|3XL|FREE|F|OS|ONE\s?SIZE|\d{1,3})"
_NS_HEAD = re.compile(rf"(?:SIZE|사이즈)\s*[\(（]\s*CM\s*[\)）]\s*[\ufeff\u200b\s]*({_NS_NM}(?:\s*/\s*{_NS_NM})*)(?=[\s\ufeff])", re.I)
_NS_V = r"\d{1,3}(?:\.\d{1,2})?"
_NS_NOTE = re.compile(r"사이즈는\s*(둘레|단면)\s*기준")
_NS_SLEEVE_GIRTH = {"소매통": 28, "소매단": 22}


def _ns_cols(cols: dict[str, tuple[str, list[str]]], basis: str | None) -> dict[str, list[float]]:
    # 「둘레 기준」은 상용구라 혼자서는 믿지 않는다 — 가슴 53 인 재킷에도 붙어 있다. 둘레 문턱을 넘는 값이 한 칸이라도
    # 있을 때만(proven) 그 말을 믿고 문턱 아래 칸도 접는다(「허리 69 / 73 · 엉덩이 98 / 102 · 밑단 44 / 46 … 사이즈는
    # 둘레 기준」 — 코덱스 012 · ostkaka 2059). 「단면 기준」이면 아무것도 접지 않는다.
    # 라벨에 「둘레」가 붙은 칸은 부르는 쪽(halve_girth_lines)이 이미 접었으니 건드리지 않는다.
    girthy = lambda c: c in GIRTH_MIN and c != "어깨"
    proven = basis == "둘레" and any(girthy(c) and "둘레" not in lab and float(x) >= GIRTH_MIN[c]
                                    for c, (lab, vals) in cols.items() for x in vals)
    # 매장이 라벨에 「가슴둘레 · 밑단둘레」라고 **스스로** 적었으면 그것이 증거다 — 그 칸은 부르는 쪽이 이미 접어 문턱 아래로
    # 내려가 위 검사에 안 걸렸고, 그래서 같은 표의 소매부리 18 이 그대로 남았다(코덱스 017 · ostkaka 1981, 2026-10-01).
    # 다만 **소매단에만** 쓴다 — 같은 매장이 「둘레 기준」이라 적고도 소매통은 단면으로 잰다(2395 소매통 19 · 20: 둘레면 팔통
    # 단면 9.5 라 사람 팔이 안 들어간다). 소매통이 함께 있으면 그 소매통도 둘레(_NS_SLEEVE_GIRTH 이상)일 때만 접는다.
    cuff_proven = basis == "둘레" and any(girthy(c) and "둘레" in lab for c, (lab, _) in cols.items()) and (
        "소매통" not in cols or any(float(x) >= _NS_SLEEVE_GIRTH["소매통"] for x in cols["소매통"][1]))
    out: dict[str, list[float]] = {}
    for c, (lab, vals) in cols.items():
        fv: list[float | None] = []
        for x in vals:
            v = float(x)
            # 소매통 · 소매부리도 이 매장은 둘레로 잰다(「소매통 35 / 36.4」 — 단면이면 재킷 팔통이 35 일 수 없다).
            # 단면으로는 나오기 어려운 값(_NS_SLEEVE_GIRTH 이상)만 접는다.
            if basis != "단면" and "둘레" not in lab and (
                    (girthy(c) and (v >= GIRTH_MIN[c] or proven))
                    or (c in _NS_SLEEVE_GIRTH and (v >= _NS_SLEEVE_GIRTH[c] or proven))
                    or (c == "소매단" and cuff_proven)):
                lo, hi = RANGES.get(c, (3, 200))
                y = v / 2
                fv.append(y if lo <= y <= hi else None)
            else:
                fv.append(fix_value(c, x))
        if any(y is not None for y in fv):
            out[c] = fv
    return out


def parse_names_slash_rows(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    text = text or ""
    best: tuple[list[str], dict[str, list[float]]] | None = None
    for m in _NS_HEAD.finditer(text):
        names = [re.sub(r"\s+", "", x).upper() for x in re.split(r"\s*/\s*", m.group(1))]
        n = len(names)
        if n < 2:
            continue
        row = re.compile(rf"[\ufeff\u200b\s]*([가-힣A-Za-z][가-힣A-Za-z.]{{0,7}})\s*[:：]?\s*({_NS_V}(?:\s*/\s*{_NS_V}){{{n - 1}}})(?![\d.]|\s*/\s*\d)")
        pos, cols = m.end(), {}
        while True:
            r = row.match(text, pos)
            if not r:
                break
            c = canon_label(r.group(1))
            if c and c not in cols:
                cols[c] = (r.group(1), [x.strip() for x in re.split(r"\s*/\s*", r.group(2))])
            pos = r.end()
        if len(cols) < 2:
            continue
        note = _NS_NOTE.search(text[pos:pos + 200])
        got = _ns_cols(cols, note.group(1) if note else None)
        if len(got) >= 2 and (best is None or len(got) > len(best[1])):
            best = (names, got)
    if best:
        return best
    m = re.search(r"(?:SIZE|사이즈)\s*[\(（]\s*CM\s*[\)）]\s*((?:<\s*" + _NS_NM + r"\s*>\s*(?:[가-힣A-Za-z]{1,8}\s*[:：]\s*"
                  + _NS_V + r"\s*)+)+)", text, re.I)
    if not m:
        return None
    blocks = re.findall(r"<\s*(" + _NS_NM + r")\s*>\s*((?:[가-힣A-Za-z]{1,8}\s*[:：]\s*" + _NS_V + r"\s*)+)", m.group(1), re.I)
    names = [b[0].upper() for b in blocks]
    per = [{canon_label(lab): (lab, v) for lab, v in re.findall(r"([가-힣A-Za-z]{1,8})\s*[:：]\s*(" + _NS_V + ")", b[1])}
           for b in blocks]
    common = [c for c in per[0] if c and all(c in p for p in per)] if per else []
    if len(names) < 2 or len(common) < 2:
        return None
    note = _NS_NOTE.search(text[m.end():m.end() + 200])
    got = _ns_cols({c: (per[0][c][0], [p[c][1] for p in per]) for c in common}, note.group(1) if note else None)
    return (names, got) if len(got) >= 2 else None


def parse_section_stack(lines: list[str]) -> tuple[list[str], dict[str, list[float]]] | None:
    text = "\n".join(lines)
    if "의류\n신발" in text:
        text = text.split("의류\n신발")[-1]
    ls = [x.replace("\ufeff", "").strip() for x in text.splitlines()]
    ls = [x for x in ls if x]
    j: list[str] = []
    for x in ls:
        if j and re.fullmatch(rf"{_SS_NUM}(?:\s+{_SS_NUM})*", x) and re.fullmatch(r"[가-힣]{1,6}", j[-1]):
            j[-1] += " " + x
        else:
            j.append(x)
    k: list[str] = []
    for x in j:
        m = re.fullmatch(r"(SIZE|TOP|PANTS|SKIRT|JACKET|TEE|BOTTOM)\s+(.+)", x, re.I)
        if m and _SS_NAMES.fullmatch(m.group(2)):
            k += [m.group(1), m.group(2)]
        else:
            k.append(x)
    names: list[str] | None = None
    cols: dict[str, list[float]] = {}
    i = 0
    while i < len(k):
        x = k[i]
        if _SS_STOP.match(x):
            break
        if _SS_SECTION.fullmatch(x) and i + 1 < len(k) and _SS_NAMES.fullmatch(k[i + 1]):
            if names is not None:
                break                      # 둘째 구역(TOP 뒤 PANTS)은 쓰지 않는다
            names = k[i + 1].upper().split()
            i += 2
            continue
        if names is not None:
            m = re.fullmatch(rf"([가-힣]{{1,6}})\s*((?:{_SS_NUM}\s*){{1,6}})", x)
            if m:
                lab = canon_label(m.group(1))
                vals = [float(v) for v in m.group(2).split()]
                if lab and len(vals) == len(names) and lab not in cols:
                    cols[lab] = vals
        i += 1
    return (names, cols) if names and len(cols) >= 2 else None


_LONG_HEAD = re.compile(r"(?i)^size\s*\|\s*measurement\s*\|\s*value_cm$")
_LONG_ROW = re.compile(r"^([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*(\d+(?:\.\d+)?)$")


def parse_long_rows(lines: list[str]) -> tuple[list[str], dict[str, list]] | None:
    """「size | measurement | value_cm」로 한 줄에 한 값씩 세운 표 — 상품 페이지에 숨은 Virtusize 표(ader-error).

        size | measurement | value_cm
        M | 총장 | 67
        M | 소매장 | 89.5

    값 0 은 「안 잼」이다(어깨 없는 래글런은 어깨너비 0). 소매입구는 소매단이다(canon_label 은 소매로 본다).
    어깨가 없거나 0 인데 소매장이 75 넘으면 목에서 잰 화장이다 — 209 「소매장 89.5」, 어깨 있는 265 는 60.5.
    """
    if not lines or not _LONG_HEAD.match(lines[0].strip()):
        return None
    names: list[str] = []
    vals: dict[str, dict[str, float]] = defaultdict(dict)
    for ln in lines[1:]:
        m = _LONG_ROW.match(ln.strip())
        if not m:
            continue
        sz, lab, v = m.group(1).strip(), m.group(2).strip(), float(m.group(3))
        c = "소매단" if "입구" in lab else canon_label(lab)
        if not c or v <= 0:
            if sz not in names and c:
                names.append(sz)
            continue
        if sz not in names:
            names.append(sz)
        vals[c].setdefault(sz, v)
    if not vals or len(names) < 1:
        return None
    sl = vals.get("소매길이")
    if sl and not vals.get("어깨") and min(sl.values()) >= 75:
        vals["화장"] = vals.pop("소매길이")
    out = {c: [d.get(n) for n in names] for c, d in vals.items()}
    out = {c: v for c, v in out.items() if sum(isinstance(x, float) for x in v) * 2 >= len(v)}
    return (names, out) if out else None


def parse_pair_rows(lines: list[str]) -> tuple[list[str] | None, dict[str, list[float]]] | None:
    """**줄 하나가 사이즈 하나**이고, 그 줄 안에 「라벨 값」이 되풀이되는 표.

        M
        총장 74.5 어깨 55.5 가슴 64 소매 22.5
        L
        총장 76.5 어깨 57.5 가슴 66 소매 23.5

    사람이 상품 페이지의 「INFORMATION」을 눌러 보고 알려 준 꼴이다(2026-09-18). 그 창은
    `/product/sizeguide.html?product_no=N` 로 그냥 받아지는데, 여태 우리는 그 창에서
    **그림만** 찾고 있었다 — 글로 적힌 매장은 통째로 「없음」으로 세었다. 못 채운 옷이
    20벌 넘는 매장 47곳을 찔러 보니 네 곳이 이 꼴이다(합 500벌 남짓).

    parse_named_pairs 와는 **눕는 방향이 반대**다. 거기서는 한 줄이 한 라벨이고 짝의 이름이
    사이즈였는데, 여기서는 한 줄이 한 사이즈고 짝의 이름이 라벨이다.

    잘못 걸리지 않도록: 줄마다 짝이 둘 이상 · 한 줄 안에 같은 라벨이 두 번 나오지 않을 것 ·
    **라벨 차례가 줄마다 똑같을 것** · 라벨 바로 뒤에 수가 붙을 것. 마지막 조건이 같은 창에
    함께 실린 매장 공용 환산표(「가슴 (inches) 22 23 24 …」)를 자동으로 걸러 낸다 —
    거기서는 라벨 뒤에 수가 아니라 괄호가 온다.
    """
    rows: list[tuple[tuple[str, ...], list[str], str | None]] = []
    prev = ""
    for ln in lines:
        # 모델 몸 치수 줄은 받지 않는다 — 꼴이 옷 표와 똑같아서 그냥 두면 그대로 들어온다:
        #     * Model size
        #     - INGA  Height 175cm Bust 78cm Waist 62cm Hip 90cm
        #     - LISA  Height 171cm Bust 75cm Waist 60cm Hip 90cm
        # 이 두 줄이 「라벨 차례가 같은 두 줄」이라 표로 보이고, 정작 그 위의 진짜 표
        # (Total length 66 / Shoulder 68 / …)는 열로 서 있어 이 갈래가 못 읽는다. 그래서
        # 가슴 78·75(줄어든다)가 들어왔다(2026-09-18 실측 crank 4벌). **키가 적힌 줄**은
        # 옷 표일 수 없다 — drop_model_body 가 쓰는 잣대와 같다.
        if _MODEL_H.search(ln or ""):
            prev = ""
            continue
        ps = _label_value_pairs(ln or "")
        if len(ps) < 2:
            if (ln or "").strip():
                prev = ln.strip()
            continue
        labs = tuple(l for l, _, _ in ps)
        if len(set(labs)) != len(labs):
            prev = ln.strip()
            continue
        # 사이즈 이름은 라벨 앞에 붙기도 하고(「M 총장 74.5 …」) 윗줄에 혼자 서기도 한다.
        head = (ln[:ps[0][2]] or "").strip() or prev
        mh = re.fullmatch(r"[\[(]?\s*([A-Za-z0-9가-힣]{1,6})\s*[\])]?", head)
        rows.append((labs, [v for _, v, _ in ps], mh.group(1) if mh else None))
        prev = ""
    # 한 줄뿐이어도 짝이 셋 이상이면 표로 본다 — 사이즈가 하나인 옷(FREE)이 그 꼴이다
    # (2026-09-18: 「총장 49 어깨 35 가슴 39 소매 12」 한 줄짜리가 실제로 있다).
    if len(rows) < 2 and not (len(rows) == 1 and len(rows[0][0]) >= 3):
        return None
    key = Counter(r[0] for r in rows).most_common(1)[0][0]
    rows = [r for r in rows if r[0] == key]
    if len(rows) < 2 and not (len(rows) == 1 and len(key) >= 3):
        return None
    cols: dict[str, list[float]] = {}
    for i, lab in enumerate(key):
        if lab in cols:
            continue
        cols[lab] = [fix_value(lab, r[1][i]) for r in rows]
    cols = {c: v for c, v in cols.items() if any(x is not None for x in v)}
    if len(cols) < 2:
        return None
    names = [r[2] for r in rows]
    return (names if all(names) and len(set(names)) == len(names) else None), cols


_GRID_NUM = re.compile(r"^\s*\d{1,3}(?:[.,]\d+)?(?:\s*[~\-]\s*\d{1,3}(?:[.,]\d+)?)?\s*(?:c?m|CM)?\s*$")
_GRID_NAME = re.compile(r"^\s*(?:\(?\s*(?:cm|CM|inch|in)\s*\)?|[A-Za-z0-9가-힣]{1,8}|\d{2,3}/[A-Za-z]{1,3})\s*$")
# 그 사이즈에 값이 없는 칸(「-」) — 줄째 버리지 않고 칸만 비운다(bourie 창, 조사 2026-09-29)
_GRID_DASH = re.compile(r"^\s*[-–—]\s*$")
# 라벨 앞 기호(「A.허리둘레」 — 도식의 A 자리)
_GRID_MARK = re.compile(r"^\s*[A-Z]\s*[.)]\s*")


def parse_grid_rows(lines: list[str]) -> tuple[list[str] | None, dict[str, list[float]]] | None:
    """「라벨 | 값 | 값 | 값」 꼴로 한 줄에 모아 둔 표.

    fetch_sizeguide.text_in 이 `<table>` 을 줄마다 모아 주면 사이즈가이드 창의 표가 이 꼴로
    온다(2026-09-21):

        S | M | L | XL
        A 기장 / 앞-뒤 | 65.5~70 | 67.5~72 | 69.5~74 | 71.5~76
        B 어깨단면 | 49 | 51 | 53 | 55
        C 팔기장 | 63.5 | 64 | 65 | 66

    parse_pair_rows 와 **눕는 방향이 반대**다 — 거기서는 한 줄이 한 사이즈인데 여기서는
    한 줄이 한 라벨이고 열이 사이즈다. 크롤러가 상품 페이지에서 읽어 오는 size_table 과
    같은 모양이라, 값만 뽑아 주면 뒤는 기존 길을 그대로 탄다.

    **인치 환산표를 안 먹는 것이 이 갈래의 목숨줄이다.** 같은 창에 카페24 공용 표가 함께
    실리는데 그것도 생김새가 똑같다(「가슴 | 22 | 23 | 24 …」 — 인치다). 막는 것은 둘이다:
    ① 부르는 쪽(fetch_sizeguide)이 매장 안에서 열 벌 넘게 똑같은 줄을 미리 지운다 —
       공용표는 글자까지 같아서 거기서 걸린다. ② 여기서는 canon_label 을 통과하는 줄만
       받는다 — 공용표의 KR·US·JP·UK 행은 치수 라벨이 아니라 그대로 떨어진다.
    그래도 남는 것이 있을 수 있으니 값의 개수가 줄마다 같기를 요구한다.

    사이즈 이름은 **바로 위의 숫자 아닌 줄**에서 빌린다(위 보기의 「S | M | L | XL」).
    개수가 안 맞으면 이름 없이 값만 돌려준다 — 없는 이름을 지어내지 않는다.
    """
    rows: list[tuple[str, str, list[str]]] = []
    head: list[str] | None = None
    for ln in lines:
        cells = [c.strip() for c in ln.split("|")]
        if len(cells) < 3:
            continue
        lab = _GRID_MARK.sub("", cells[0])
        if (all(_GRID_NUM.match(c) or _GRID_DASH.match(c) for c in cells[1:])
                and any(_GRID_NUM.match(c) for c in cells[1:]) and canon_label(lab)):
            rows.append((canon_label(lab), lab, cells[1:]))
            continue
        # 값이 하나도 없는 줄은 사이즈 이름 줄 후보다 — 마지막 것을 쓴다.
        if (not rows and cells[0].lower() in {"size", "사이즈"}
                and all(re.fullmatch(r"\d{1,2}\((?:XXS|XS|S|M|L|XL|XXL)\)", c, re.I) for c in cells[1:])):
            head = cells[1:]
        elif not rows and all(_GRID_NAME.match(c) and not _GRID_NUM.match(c) for c in cells):
            head = cells
        # 「BOURIE | 36/S | 38/M | 40/L」 — 첫 칸이 브랜드 이름인 이름 줄. 첫 칸을 뗀다.
        elif not rows and all(_GRID_NAME.match(c) and not _GRID_NUM.match(c) for c in cells[1:]):
            head = cells[1:]
    if len(rows) < 2:
        return None
    width = Counter(len(v) for _, _, v in rows).most_common(1)[0][0]
    rows = [r for r in rows if len(r[2]) == width]
    if len(rows) < 2 or width < 2:
        return None
    # 둘레(「A.허리둘레 | 65cm」)는 부르는 쪽이 halve_girth_lines 로 이미 접어서 넘긴다 — 여기서 또 접으면
    # 두 번 접힌다(bourie 힙둘레 120 → 60 → 30, 전후 대조 2026-09-29).
    cols: dict[str, list[float]] = {}
    for c, lab, vals in rows:
        if c in cols:
            continue
        cols[c] = [None if _GRID_DASH.match(v) else fix_value(c, re.sub(r"\s*c?m\s*$", "", v, flags=re.I)) for v in vals]
    cols = {c: v for c, v in cols.items() if any(x is not None for x in v)}
    if len(cols) < 2:
        return None
    if head and len(head) == width + 1:
        head = head[1:]   # 「BOURIE | 36/S | 38/M …」 — 첫 칸은 브랜드 이름
    names = head if head and len(head) == width and len(set(head)) == width else None
    return names, cols


def _stack_label(s: str) -> str | None:
    """세로로 쌓인 표의 라벨 줄 — 앞의 번호(「1.어깨」·「A 기장」)는 떼고 본다."""
    if _GRID_NUM.match(s):
        return None
    return canon_label(re.sub(r"^\s*(?:\d{1,2}|[A-Za-z])\s*[.)]\s*", "", s))


def parse_stack_rows(lines: list[str]) -> tuple[list[str], dict[str, list[float]]] | None:
    """표의 칸이 한 줄에 하나씩 흩어져 온 사이즈가이드 글.

    브라우저가 `<table>` 을 칸마다 줄을 바꿔 읽어 오는 매장이 있다. 눕는 방향이 둘이다
    (2026-09-24 창고 전수 — 결손 옷 가운데 실측이 글로 있는데 못 읽은 것):

      ㉠ 이름 먼저, 라벨마다 값 (lmood 31벌)       ㉡ 라벨 먼저, 사이즈마다 값 (legacy 20벌)
         44 / 46 / 48                                 사이즈 / 1.어깨 / 2.가슴 / 3.소매 / 4.총길이
         총장 / 59.5 / 61 / 62.5                      95 / 52 / 60 / 61 / 111.5
         어깨너비 / 52.5 / 54.5 / 56.5                100 / 53.5 / 62.5 / 62 / 113

    **칸 수가 딱 맞을 때만 받는다.** 이름 줄 수 = 라벨마다의 값 수(㉠), 라벨 수 = 사이즈마다의
    값 수(㉡)가 끝까지 맞아야 하고, 표가 끝난 다음 줄이 또 숫자면(= 칸을 잘못 셌다) 버린다.
    라벨은 canon_label 을 통과하는 줄만 — 카페24 공용 환산표(KR·US·JP)는 여기서 떨어진다.
    """
    # 「라벨 | 값 | 값」 줄은 parse_grid_rows 몫이다 — 여기서 라벨 줄로 잘못 잡으면 옆 칸의
    # 값이 사이즈 이름이 된다(2026-09-24 haiq·amomento). 칸마다 줄이 바뀐 글만 본다.
    L = [x.strip() for x in lines if x.strip() and "|" not in x]
    n = len(L)
    num = lambda s: bool(_GRID_NUM.match(s))
    for j in range(n):
        if not _stack_label(L[j]):
            continue
        # ㉠ 라벨 뒤 숫자 줄 수 = 사이즈 수. 바로 앞의 같은 수만큼이 사이즈 이름이다.
        w = 0
        while j + 1 + w < n and num(L[j + 1 + w]):
            w += 1
        if 2 <= w <= 8 and j >= w:
            names = L[j - w:j]
            before = L[j - w - 1] if j - w - 1 >= 0 else ""
            # 이름 자리 바로 앞이 라벨이면 그 「이름」은 앞 라벨의 값이다 — slowacid 가
            # Length 값 103·105·107… 을 사이즈 이름으로 받았다(2026-09-24).
            if (all(_row_name_ok(x) and not _stack_label(x) for x in names) and len(set(names)) == w
                    and not num(before) and not _stack_label(before)):
                cols: dict[str, list[float]] = {}
                p = j
                while p + w < n and _stack_label(L[p]) and all(num(x) for x in L[p + 1:p + 1 + w]):
                    lab = _stack_label(L[p])
                    cols.setdefault(lab, [fix_value(lab, x) for x in L[p + 1:p + 1 + w]])
                    p += 1 + w
                cols = {c: v for c, v in cols.items() if any(x is not None for x in v)}
                if len(cols) >= 2 and not (p < n and num(L[p])):
                    return names, cols
        # ㉡ 라벨이 k 줄 잇달아 서고, 그 뒤로 「이름 + 값 k 개」가 되풀이된다.
        k = 0
        while j + k < n and _stack_label(L[j + k]):
            k += 1
        if k >= 2:
            labs = [_stack_label(x) for x in L[j:j + k]]
            if len(set(labs)) == k:
                rows: list[tuple[str, list[str]]] = []
                p = j + k
                while (p + k < n and _row_name_ok(L[p]) and not _stack_label(L[p])
                       and all(num(x) for x in L[p + 1:p + 1 + k])):
                    rows.append((L[p], L[p + 1:p + 1 + k]))
                    p += 1 + k
                if (len(rows) >= 2 and len({r[0] for r in rows}) == len(rows)
                        and not (p < n and num(L[p]))):
                    cols = {lab: [fix_value(lab, r[1][c]) for r in rows] for c, lab in enumerate(labs)}
                    cols = {c: v for c, v in cols.items() if any(x is not None for x in v)}
                    if len(cols) >= 2:
                        return [r[0] for r in rows], cols
    return None


def parse_named_pairs(lines: list[str]) -> tuple[list[str], dict[str, list[float]]] | None:
    """한 줄 안에서 「이름 값 이름 값」이 되풀이되는 표.

    레이어드 옷은 한 상품에 옷이 둘이라 표가 이렇게 눕는다(2026-09-05 the-coldest-moment,
    사람이 화면으로 짚어 줌):

        Shoulder (어깨) 반팔 39cm 긴팔 39cm
        Chest (가슴)   반팔 49cm 긴팔 43cm

    「반팔·긴팔」이 사이즈 이름 자리다. 잘못 걸리지 않도록 이름 묶음이 여러 줄에서
    똑같아야 하고(「가슴 단면 52 밑단 50」 같은 줄은 이름이 줄마다 달라 걸리지 않는다),
    이름이 그 자체로 치수 라벨이면 버린다.
    """
    rows: list[tuple[str, tuple[str, ...], list[str]]] = []
    for ln in lines:
        m = LABEL_RX.search(ln)
        if not m:
            continue
        lab = canon_label(m.group(0))
        if not lab:
            continue
        rest = ln[m.end():]
        rest = re.sub(r"^\s*\([^)]*\)", "", rest)          # 「(뒷면 중심선 기준)」
        pairs = _PAIR.findall(rest)
        if len(pairs) < 2:
            continue
        names = tuple(n.upper() for n, _ in pairs)
        if len(set(names)) != len(names):
            continue
        if any(canon_label(n) for n, _ in pairs):
            continue
        rows.append((lab, names, [v for _, v in pairs]))
    if len(rows) < 2:
        return None
    key = Counter(r[1] for r in rows).most_common(1)[0][0]
    rows = [r for r in rows if r[1] == key]
    if len(rows) < 2:
        return None
    cols: dict[str, list[float]] = {}
    for lab, _, vals in rows:
        if lab in cols:
            continue
        cols[lab] = [fix_value(lab, v) for v in vals]
    cols = {c: v for c, v in cols.items() if any(x is not None for x in v)}
    return (list(key), cols) if len(cols) >= 2 else None


def _row_cells(row: str) -> list[str]:
    """값 줄을 칸으로 나눈다(맨 앞 사이즈 이름은 뺀다)."""
    # 숫자 사이에 낀 콜론은 소수점이다 — siyazu 「One 58 64.5 72:3 25:5」의 72:3 은 72.3 이지
    # 두 칸이 아니다. 칸 구분으로 보면 네 칸짜리 표가 여섯 칸이 되어 통째로 버려지고,
    # 「36:5」는 36 으로 읽혀 값이 조용히 틀어졌다(2026-09-05). 뒤에 빈칸이 오면 구분이다.
    row = re.sub(r"(?<=\d):(?=\d)", ".", row)
    r = re.sub(r"[|ㅣ:;=]", " ", row).strip()
    r = re.sub(r"(?<!\S)_+(?!\S)", "-", r)
    r = re.sub(r"(?<=\d)\s*(?:cm|cem|c[^\w\s]m|em|om|¢m|crn)\b", " ", r, flags=re.I)
    # 한 칸에 두 수를 붙여 적는 표 — dnsr 의 레이어드 소매는 「35/19」(겉/안)다. 앞엣것이 값이다.
    # 붙여 쓴 것만 접는다 — 「66 / 34~44」처럼 띄어 쓴 슬래시는 칸 구분이라 접으면 표가 무너진다.
    r = re.sub(r"(?<!\S)(\d[\d.,]*)/(\d[\d.,]*)(?!\S)", r"\1", r)
    tok = re.sub(r"\s+", " ", r).split()
    return tok[1:] if len(tok) >= 2 else []


def pick_labels(head_line: str, greedy: list[str], next_lines: list[str]) -> list[str]:
    """머리줄을 어떻게 끊을지 값 줄의 칸 수로 고른다.

    「SIZE GUIDE (CM) SHOULDER CHEST SLEEVE LENGTH」에서 SLEEVE LENGTH 가 한 별칭으로
    붙어 별개 열인 LENGTH(총장)를 삼킨다(dnsr). 쪼갠 안을 늘 쓰면 「소매 기장」이
    소매+기장으로 갈려 다른 매장이 무너지므로(2026-09-05 실측 440 라벨 손실),
    값 줄의 칸 수와 맞아떨어지는 쪽만 쓴다 — 칸 수는 표가 스스로 말해 주는 답이다."""
    alt: list[str] = []
    for m in LABEL_RX_1W.finditer(re.sub(r"[|ㅣ]", " ", head_line)):
        c = ALIAS.get(re.sub(r"\s+", "", m.group(0)).lower())
        if c and c not in alt:
            alt.append(c)
    if len(alt) <= len(greedy):
        return greedy
    for row in next_lines:
        cells = _row_cells(row)
        if len(cells) < 2 or not all(re.fullmatch(rf"{NUM_CELL}|[-–—]", c) for c in cells):
            continue
        if len(cells) == len(alt) != len(greedy):
            return alt
        return greedy
    return greedy


# 두 낱말짜리 라벨은 머리줄을 「자리」로 셀 때 두 칸으로 세어진다. siyazu 는 영문 머리줄을
# 쓴다 — 「(cm) Length Neck Chest Sleeve Length Sleeve Width」는 값이 다섯인데 토막은
# 일곱이고, 게다가 Sleeve 와 Length 가 홀로 서서 소매길이·총장으로 두 번 잡혀 자리 세기가
# 통째로 깨졌다(2026-09-06). 자리를 세기 전에 아는 두 낱말 별칭을 한 토막으로 붙인다.
_MULTIWORD = sorted({a for canon, als in LABELS.items() if not canon.startswith("_")
                     for a in [canon] + als if " " in a.strip()}, key=len, reverse=True)
_MULTIWORD_RX = re.compile("|".join(r"\s+".join(re.escape(w) for w in a.split())
                                    for a in _MULTIWORD), re.I) if _MULTIWORD else None


def join_multiword(line: str) -> str:
    if not _MULTIWORD_RX:
        return line
    return _MULTIWORD_RX.sub(lambda m: re.sub(r"\s+", "", m.group(0)), line)


# 표 머리줄의 칸 번호 표식. 매장이 도식에 ①②③ 을 달고 머리줄에도 같은 번호를 붙이는데,
# OCR 은 그 동그라미를 「0)」·「@」·「(3)」·「6)」·「©」 따위로 흘려 쓴다. 자리를 세는
# 갈래(parse_slots)는 토막 수로 값과 짝을 짓는 터라, 이 부스러기 하나하나가 가짜 칸이
# 되어 머리줄 15칸 대 값 8칸이 된다 — 표가 멀쩡한데 통째로 버려진다
# (ronron 「Size 0) 머깨 @ 가슴 (3) 밑단 _ @) 팔길이 6) 팔통 @ 암홀」, 창고에서 661벌).
#
# 그런데 이것을 읽기 첫 판에 넣으면 **이미 잘 읽던 표가 움직인다**. 머리줄에서 칸 하나가
# 사라지면 값 줄과의 칸 수 관계가 바뀌어, 사이즈 이름 칸을 기준으로 한 칸씩 밀린 자리에
# 값이 적힌다(2026-09-16 실측: acover 「(cm) 총장 어깨너비 가슴단면 소매길이 / FREE 51 24 34」
# 이 총장 51·어깨 24 대신 어깨 51·소매길이 34 가 됐다 — 없는 치수보다 틀린 치수가 나쁘다).
# 그래서 **아무 갈래도 표를 못 얻었을 때만** 표식을 떼고 한 번 더 읽는다. 이미 읽히는
# 표는 손도 대지 않으므로 이 고침이 무엇을 망가뜨릴 여지가 없다.
#
# 맨숫자(「3」)는 떼지 않는다. 아동복 표의 연령·신장 칸이 그 꼴이라 함께 떼면 자리가 밀린다.
_MARK_TOK = re.compile(r"^(?![0-9]+$)(?:[_.·•*=]|[(\[（]?[0-9①-⑳⓪@©®]{1,2}[)\]）]?)$")
# 같은 되물음에서 단위 칸의 오독도 함께 뗀다 — OCR 이 「cm」을 em·cem·crn 으로 흘려 쓰고
# (「(em)」), 「사이즈」와 붙여 쓴 것(「Sizecm」·「SIZE(CM)」)도 정식 단위 칸으로 안 잡힌다.
# 창고 머리줄 916개에 (em) 44 · Sizecm 40 · SIZE(CM) 24. 이것도 첫 판에 넣으면 잘 읽던
# 표가 밀리므로(위 주석) 되물음 안에서만 뗀다.
_FAKE_UNIT = re.compile(r"^(?:[(\[]?(?:em|cem|crn)[)\]]?|(?:size|사이즈|단위)\s*[(\[]?(?:cm|em|cem|crn)[)\]]?)$", re.I)


def strip_header_markers(text: str) -> str:
    """머리줄처럼 보이는 줄에서만 칸 번호 표식을 뺀다.

    값 줄은 건드리지 않는다 — 값 줄의 「-」는 「이 칸은 비었다」는 뜻이라 빼면 자리가 밀린다.
    """
    out, hit = [], False
    for ln in text.splitlines():
        labs = {ALIAS.get(re.sub(r"\s+", "", m.group(0)).lower()) for m in LABEL_RX.finditer(ln)}
        labs.discard(None)
        if len(labs) >= 2:
            toks = [t for t in ln.split()
                    if t and not _MARK_TOK.match(t) and not _FAKE_UNIT.match(t)]
            if len(toks) != len(ln.split()):
                hit = True
            ln = " ".join(toks)
        out.append(ln)
    return "\n".join(out) if hit else text


# 표 몸통 사이에 낀 부스러기 줄을 몇 줄까지 건너뛰나(parse_matrix · parse_slots 의 gap 인자).
# 기본은 0 — 값 줄이 아닌 줄을 만나면 표가 끝난 것으로 본다. 그런데 그림 속 표는 옆 칸의 글이
# 줄 사이에 끼거나(saintpain 2865 「M 68 59 66 59 Color / Black, Navy / L 70 61 68 60」 — 옆
# FABRIC · COLOR 칸) 한 줄이 통째로 뭉개져(saintpain 2896 「Medium 74 58 24 55 / Larae 76 BO 95 EF /
# LalQe /0 640 ZO oy / X-Large 78 62 26 59」) 첫 줄만 읽고 멈췄다. 사이즈가 둘 넘는 옷이 한 칸짜리 표로
# 앱에 섰다(판매중 OCR 표 2,647벌이 그 꼴 · 2026-10-07 조사). 건너뛰기는 _from_ocr_one 이 **한 칸짜리
# 결과에만** 다시 읽을 때 켠다 — 이미 두 칸 넘게 읽던 표는 그대로 둔다.
ROW_GAP = 2


def _resume_ok(cols: dict, labels: list, vals: list, nm: str, names: list[str]) -> bool:
    """부스러기 줄을 건너뛴 뒤 만난 값 줄이 **같은 표의 다음 사이즈**인가.

    · 이름이 이미 나온 이름이면 아니다 — 같은 표가 한 번 더 찍혔거나(OCR 겹침) 다른 벌의 표다.
    · 이름 차례가 거꾸로면 아니다(S·M·L · 1·2·3 은 오름차순으로 적는다).
    · 값이 바로 윗줄과 칸마다 30% 안(가운뎃값)이어야 한다 — 이웃한 사이즈는 몇 %밖에 안 다르고,
      다른 옷의 표(하의 표 · 모델 정보)는 대개 대번에 어긋난다. 견줄 칸이 둘은 있어야 하고, 값이 윗줄과
      똑같으면 같은 줄을 두 번 읽은 것이라 안 받는다.
    ROW_GAP 을 4 로 늘려 보니 얻는 상품 8 · 잃는 상품 32 로 나빠져 2 에 둔다(2026-10-07, 한 칸 OCR 표 2,690벌 대조).
    """
    if nm in names:
        return False
    # 이름은 아는 사이즈(S · MEDIUM · X-LARGE …)거나 수가 든 것(2 · 48 · 02_M)만 — 부스러기 줄의 「EE」 「SEE」가
    # 이름 자리에 서는 일이 있다(siyazu 3604 · 3637 — 한 사이즈 옷에 둘째 줄이 붙었다).
    if _opt_rank(nm) is None and not re.search(r"\d", nm):
        return False
    r0, r1 = _opt_rank(names[-1]), _opt_rank(nm)
    # 이름 갈래(글자 S·M·L / 숫자 1·2·48 / 그 밖 01_S·00F)가 바뀌면 다른 표다 — loeuvre 1894 는 STANDARD ·
    # LONG 두 표가 이어져 「02_M」 뒤에 LONG 의 「024」(02_M 을 잘못 읽음)가 붙었다. 다만 S 를 5 · 8 로 읽은
    # 첫 줄(cayl 「5 44 98 … / M 455 …」)은 흔해서 그 뒤의 글자 이름은 받는다. 갈래가 같을 때만 차례를 견준다.
    kind = lambda x: "alpha" if _opt_rank(x) is not None and not x.isdigit() else ("digit" if x.isdigit() else "other")
    if kind(nm) != kind(names[-1]) and not (names[-1] in _OCR_SIZE and kind(nm) == "alpha"):
        return False
    if kind(nm) == kind(names[-1]) and r0 is not None and r1 is not None and r1 <= r0:
        return False
    devs = []
    for c, v in zip(labels, vals):
        pv = next((x for x in reversed(cols.get(c) or []) if x is not None), None)
        if v is None or not pv:
            continue
        devs.append(abs(v - pv) / abs(pv))
    if len(devs) < min(2, len(labels)) or max(devs) < 1e-9:
        return False                    # 견줄 칸이 하나뿐이면 못 믿는다 · 윗줄과 값이 똑같으면 같은 줄을 한 번 더 읽은 것이다
    devs.sort()
    return devs[len(devs) // 2] <= 0.3


def parse_slots(lines: list[str], gap: int = 0) -> tuple[list[str], dict[str, list[float]]] | None:
    """머리줄의 칸 「자리」로 값을 맞춘다 — 라벨 하나가 깨져도 나머지가 산다.

    parse_matrix 는 알아본 라벨 수만큼만 값을 가져간다. 그런데 OCR 이 라벨 하나를
    통째로 흘려 쓰면(kirsh 「(cm) Be 허리 엉덩이 앞밑위 허벅지 밑단」 — Be 는 총장)
    라벨 5 · 값 6 이 되어 값이 한 칸씩 밀리고, 밀린 값이 범위를 벗어나 표 전체가 버려진다.

    그래서 머리줄을 「아는 라벨 + 모르는 칸」의 자리 목록으로 읽고, 값 개수가 자리
    개수와 같을 때만 자리대로 짝지어 아는 라벨만 취한다. 모르는 칸의 값은 버린다 —
    무엇인지 모르는 수를 아무 라벨에나 붙이는 것보다 비우는 편이 낫다.
    """
    UNIT = _UNIT_CELL
    best = None
    for i, ln in enumerate(lines):
        head = join_multiword(re.sub(r"[|ㅣ]", " ", ln)).strip()
        toks = [t for t in head.split() if t]
        while toks and UNIT.match(toks[0]):
            toks.pop(0)
        if len(toks) < 3:
            continue
        # 라벨 뒤에 붙은 기호를 떼고 본다 — 「총장(4) 어깨(8) 가슴(6)」처럼 그림의 번호를
        # 달아 두는 표가 있다(mardi-mercredi 아동복). 별칭 표를 그대로 찾으면 다 놓친다.
        slots = [canon_label(t) for t in toks]
        known = [c for c in slots if c]
        if len(known) < 2 or len(set(known)) != len(known):
            continue
        last_known = max(x for x, c in enumerate(slots) if c)
        # 꼬리 토막을 떼는 갈래(아래 o-oi 3152)는 머리줄이 깨끗할 때만 — 꼬리는 글자 낱말뿐이고, 아는 라벨 사이의
        # 못 읽은 칸도 글자 낱말이어야 한다. 「종기장 ： 가슴단면 Bis」(cayl 2506)의 「：」 같은 기호 토막이 칸으로 세어지면
        # 값 하나가 거기 빠져 가슴에 팔기장 79.5 가 붙었다(전수 대조 2026-10-01).
        tail_words = (last_known + 1 < len(toks)
                      and all(re.fullmatch(r"[A-Za-z가-힣]{2,}", t) for t in toks[last_known + 1:])
                      and all(re.search(r"[A-Za-z가-힣]{2,}", toks[x]) for x in range(last_known) if not slots[x]))
        names, cols = [], {c: [] for c in known}
        skipped = 0                     # 표 몸통에서 건너뛴 부스러기 줄 수(ROW_GAP 주석)
        for row in lines[i + 1:i + 12]:
            if names and skipped and len({canon_label(t) for t in row.split()} - {None}) >= 2:
                break                   # 건너뛰는 사이 새 머리줄이 나왔다 — 그 아래는 다른 표다
            # 숫자 사이에 낀 콜론은 소수점이다 — siyazu 「One 58 64.5 72:3 25:5」의 72:3 은 72.3 이지
            # 두 칸이 아니다. 칸 구분으로 보면 네 칸짜리 표가 여섯 칸이 되어 통째로 버려지고,
            # 「36:5」는 36 으로 읽혀 값이 조용히 틀어졌다(2026-09-05). 뒤에 빈칸이 오면 구분이다.
            row = re.sub(r"(?<=\d):(?=\d)", ".", row)
            # 「_」는 지우지 않는다 — **빈 칸 표시**다. 9999archive 는 래글런이라 어깨 칸을
            # 비우고 「2 63 60 _ 83」으로 적는데, 구분자로 보고 지우면 값이 셋만 남아
            # 라벨 넷에 한 칸씩 밀려 붙었다(총장 63 이 가슴이 되고 가슴 60 이 어깨가 됐다,
            # 2026-09-21 그림 대조). 「-」와 같은 자리에 두면 자리가 그대로 산다.
            r = re.sub(r"[|ㅣ:;=]", " ", row).strip()
            r = re.sub(r"(?<!\S)_+(?!\S)", "-", r)
            r = re.sub(r"(?<=\d)\s*(?:cm|cem|em|om|crn)\b", " ", r, flags=re.I)
            tok = re.sub(r"\s+", " ", r).split()
            # 머리줄 첫 칸이 사이즈 이름 칸의 제목일 때가 있다(「Unit(cm) 연령 신장 총장 …」)
            # — 그때는 값 줄의 칸 수가 머리줄과 같다.
            if len(tok) == len(slots) + 1:
                nm, cells = tok[0], tok[1:]
                cslots = slots
            elif (len(tok) == len(slots[:last_known + 1]) + 1 and slots[0] is not None and tail_words
                  and not canon_label(tok[0])):
                # 마지막 아는 라벨 **뒤**의 못 읽은 토막은 값이 없을 수 있다 — 옆에 붙은 다른 표의 제목이
                # 머리줄에 얹힌 것이다. o-oi 3152 「cm 종장. orl 힙 허벅지 밑단 겉감 / XS 101.5 33.5 46.5 30.5 25」의
                # 「겉감」은 옆 FABRIC 표 제목이라 값이 다섯뿐이다. 그 토막을 떼면 자리가 맞는다(orl=허리 자리는 버린다).
                # 첫 칸이 아는 라벨일 때만 — 첫 칸이 이름 칸 제목일 수 있는 꼴은 아래 갈래가 본다(2026-10-01).
                # 떼는 토막은 글자 낱말뿐이어야 하고(수가 든 「Thigh 31.5 32.5」는 머리줄이 아니라 값 줄이다 —
                # siyazu 2018 이 「Hip 48.5 50.5」를 사이즈 HIP 로 읽었다), 줄 머리가 치수 이름이면 안 된다.
                nm, cells = tok[0], tok[1:]
                cslots = slots[:last_known + 1]
            elif len(tok) == len(slots) and slots[0] is None:
                # **머리줄 첫 칸이 아는 라벨이면 이름 칸 제목일 리 없다.** 그 갈래는 첫
                # 자리를 버리고 한 칸씩 당겨 짝짓는데, 머리줄이 깨져 토막만 하나 늘어난
                # 표에서 수가 우연히 맞아떨어지면 값이 통째로 한 칸 밀린다 — ronron 은
                # 동그라미 번호 ①②③이 「@O378S · OFS OFF 62」 같은 부스러기로 읽혀
                # 「어깨 ? 밑단 ? ? ? ? 총기장」 8토막이 되고, 값 줄도 「free × 56 47 71
                # 20 X 60」 8토막이라 수가 맞는다. 그 바람에 어깨가 버려지고 밑단이
                # 가슴 값 56 을 먹었다(진짜 밑단은 47, 2026-09-21 그림 대조).
                # 첫 칸이 못 알아본 칸일 때만 제목으로 본다.
                nm, cells = tok[0], tok[1:]
                cslots = slots[1:]
            else:
                if names:
                    skipped += 1
                    if skipped > gap:
                        break
                continue
            # 숫자인지는 「아는 라벨」 자리만 본다 — 모르는 칸의 값은 어차피 버리는데
            # 거기에 「5-6Y」·「100-110」(연령·신장)이 들어 있어 표 전체가 떨어졌다.
            pairs = list(zip(cslots, cells))
            named = [c for sl, c in pairs if sl]
            # 사이즈 이름에 괄호가 붙는 표가 있다 — 「M(110)」·「J2(140)」(아동복 호칭)
            nm_core = re.sub(r"\([^)]*\)$", "", nm) or nm
            if not re.fullmatch(SIZE_NAME, nm_core, re.I) or not named or not all(
                    re.fullmatch(rf"{NUM_CELL}|[-–—]", c) for c in named) or not any(
                    re.fullmatch(NUM_CELL, c) for c in named):
                if names:
                    skipped += 1
                    if skipped > gap:
                        break
                continue
            if skipped:
                labs_r = [c for c, _ in pairs if c]
                vals_r = [None if raw in ("-", "–", "—") else fix_value(c, raw) for c, raw in pairs if c]
                if not _resume_ok(cols, labs_r, vals_r, nm.upper(), names):
                    break
                skipped = 0
            names.append(nm.upper())
            for c, raw in pairs:
                if c:
                    cols[c].append(None if raw in ("-", "–", "—") else fix_value(c, raw))
        if names and (best is None or len(names) > len(best[0])):
            best = (names, cols)
    if not best:
        return None
    names, cols = best
    # OCR 이 같은 줄을 두 번 읽으면 「FREE FREE」·「ONE ONE」이 된다(235벌, 2026-09-05).
    # 이름과 값이 통째로 같은 줄만 접는다 — 값이 다르면 접지 않는다(그건 다른 문제다).
    # 이름이 같고 값이 어긋나지 않는 줄은 하나로 합친다. 한쪽이 칸 하나를 놓쳤을 뿐이라
    # 통째로 같지 않아 예전엔 못 접었다 — 「XS XS S M」의 허벅지가 [27, null, 28, 29] 였다
    # (2026-09-05). 값이 정말 다르면 접지 않는다. 그건 다른 문제라 감사기가 잡는다.
    def _val(i):
        return [v[i] if i < len(v) else None for v in cols.values()]

    keep: list[int] = []
    for i, nm in enumerate(names):
        for j in keep:
            if names[j] != nm:
                continue
            a, b = _val(j), _val(i)
            if all(x is None or y is None or x == y for x, y in zip(a, b)):
                for k, v in enumerate(cols.values()):
                    if j < len(v) and i < len(v) and v[j] is None:
                        v[j] = v[i]
                break
        else:
            keep.append(i)
    if len(keep) < len(names):
        names = [names[i] for i in keep]
        cols = {c: [v[i] for i in keep if i < len(v)] for c, v in cols.items()}
    sizes = {c: v for c, v in cols.items() if any(x is not None for x in v)}
    return (names, sizes) if sizes else None


_UNIT_CELL = re.compile(r"^[(\[]?\s*(?:cm|size|사이즈|단위|inch|in)\s*[)\]]?$", re.I)


# 머리줄에 흔히 붙는 제목 낱말 — 라벨이 깨진 것이 아니다.
_HEAD_TITLE = re.compile(r"(?i)^(?:size|sizes|사이즈|guide|chart|info|information|단위|unit|cm|inch|실측|측정|부위|구분|호수|"
                         r"item|option|옵션|color|컬러|색상|spec|measurements?|표|단면|기준)$")


def _missing_side(head_line: str) -> str | None:
    """값 줄이 라벨보다 한 칸 많을 때, 머리줄의 맨 앞 라벨이 깨졌다는 표지가 있으면 "front".

    표지는 **칸 번호 표식**이다. ronron 은 도식에 ①②③을 달고 머리줄에도 칸마다 붙인다 —
    「Size 0) ad @ 엉덩이 @ 밑단 @ 총기장」. 아는 라벨 둘 이상이 표식 뒤에 서 있고, 첫 아는 라벨 앞에도
    「표식 + 못 읽은 낱말」이 있으면 그 낱말은 깨진 라벨 칸이다(여기서는 허리).
    표식 없이 앞에 낱말만 있는 것은 표지로 치지 않는다 — 「사이즈(00) 어깨넓이 …」 「SIZE Se 어깨너비 …」
    「SIZE SAS 어깨넓이 …」(beyond-closet 10823 · easy-no-easy 313 · crump 4699)처럼 사이즈 이름 칸의
    제목이 깨진 것이라, 이것까지 「앞이 빠졌다」로 보면 맞게 읽던 표가 한 칸씩 밀렸다(함수 대조 2026-10-01).
    """
    toks = [t for t in join_multiword(re.sub(r"[|ㅣ]", " ", head_line)).split() if t]
    slots = [canon_label(t) for t in toks]
    known = [i for i, c in enumerate(slots) if c]
    if len(known) < 2:
        return None
    mark = lambda j: j >= 0 and bool(_MARK_TOK.match(toks[j]))
    if sum(1 for i in known if mark(i - 1)) < 2:
        return None

    def junk(t):
        t2 = re.sub(r"[^\w가-힣]", "", t)
        return (len(t2) >= 2 and not t2.isdigit() and not _MARK_TOK.match(t) and not _FAKE_UNIT.match(t)
                and not _UNIT_CELL.match(t) and not _HEAD_TITLE.match(t2))

    front = [j for j in range(known[0]) if junk(toks[j]) and mark(j - 1)]
    after = any(junk(t) for t in toks[known[-1] + 1:])
    inner = any(junk(toks[i]) for i in range(known[0], known[-1] + 1) if not slots[i])
    return "front" if front and not after and not inner else None


def parse_matrix(lines: list[str], gap: int = 0) -> tuple[list[str], dict[str, list[float]]] | None:
    """헤더 줄(정식 라벨 ≥2) + 사이즈 행들. 가장 많은 행을 얻는 헤더를 고른다.

    gap > 0 이면 표 몸통 사이의 부스러기 줄을 그만큼 건너뛰고 다시 받는다(ROW_GAP 주석)."""
    best = None
    best_score = (0, 0)
    for i, ln in enumerate(lines):
        low = ln.lower()
        if not re.search(r"size|사이즈|\(00\)|\(07\)|cm", low) and len(LABEL_RX.findall(ln)) < 2:
            continue
        # 헤더에서 라벨을 순서대로. 같은 정식 라벨로 떨어지는 머리말이 둘이면 뒤엣것을
        # 버리는데, 그게 무엇이었는지는 남겨 둔다 — 아래 「충돌」 검사가 쓴다.
        labels = []
        _raw_of: dict[str, set] = {}
        for m in LABEL_RX.finditer(re.sub(r"[|ㅣ]", " ", ln)):
            c = ALIAS.get(re.sub(r"\s+", "", m.group(0)).lower())
            if not c:
                continue
            _raw_of.setdefault(c, set()).add(re.sub(r"\s+", "", m.group(0)).lower())
            if c not in labels:
                labels.append(c)
        if len(labels) < 2:
            continue
        # 값 줄이 라벨로 시작하면 이 표는 「눕힌 표」다 — 머리줄로 잡으면 안 된다.
        # 도식의 화살표 라벨(「ARMHOLE CHEST」)을 머리줄로 삼고 진짜 값 줄
        # (「SHOULDER 53 56」)을 사이즈 이름으로 읽어 암홀 하나만 남았다
        # (2026-09-05 andersson-bell). 그런 표는 parse_rows 가 바로 읽는다.
        nxt = [x for x in lines[i + 1:i + 6] if x.strip()]
        if gap:
            # 바로 아래가 사이즈 값 줄이면 그 아래 라벨 줄은 **다음 표의 머리줄**이다 — noirer 2317 은
            # 「- 종장 어깨너비 소매길이 / 48SIZE 78.1 50.8 64.0 / 50SIZE … / 52SIZE … / 종장 어깨너비 가즘던면 소매길이 /
            # (Length) (Shoulder) …」에서 뒤 두 줄을 세어 눕힌 표로 보고 멀쩡한 세 줄을 버렸다(2026-10-07).
            # 값 줄을 만나면 거기서 센다. 건너뛰기를 켤 때만(한 칸짜리 결과를 다시 읽을 때만) 쓴다.
            _vr = re.compile(rf"^\(?{SIZE_NAME}\)?(?:\s*size)?\s+{NUM_CELL}(?:\s+{NUM_CELL}){{{max(1, len(labels) - 1)},}}", re.I)
            cut = next((j for j, x in enumerate(nxt) if _vr.match(x.strip())), len(nxt))
            nxt = nxt[:cut]
        lab_first = sum(1 for x in nxt if canon_label(x.split()[0]) if x.split())
        if lab_first >= 2:
            continue
        # 아는 라벨 사이에 모르는 칸이 끼어 있으면 이 갈래로 읽으면 안 된다. parse_matrix 는
        # 아는 라벨 수만큼만 값을 가져가므로 그 자리가 통째로 밀린다. siyazu 영문 머리줄
        # 「Length Neck Chest SleeveLength SleeveWidth」에서 Neck 을 빼고 세어 총장이 26
        # (진짜 53)이 됐다(2026-09-06). 자리로 맞추는 parse_slots 에 넘긴다.
        htok = [t for t in join_multiword(re.sub(r"[|ㅣ]", " ", ln)).split() if t]
        while htok and _UNIT_CELL.match(htok[0]):
            htok.pop(0)
        hslots = [canon_label(t) for t in htok]
        last = max((x for x, c in enumerate(hslots) if c), default=-1)
        # 서로 다른 머리말이 같은 정식 라벨로 접히면서 값 줄의 숫자 칸이 고유 라벨보다
        # 많으면, 열 하나가 조용히 사라진 것이다. 「가슴둘레 어깨 팔기장 총 기장 /
        # M 51 43 62 81」에서 팔기장이 안에 든 「기장」에 걸려 총장이 되고 진짜 총 기장이
        # 중복으로 버려져, 코트 총장이 62cm(실제 81)로 앱에 섰다(2026-09-13, 16벌).
        # 별칭을 고쳐 그 16벌은 막았지만, 같은 구조는 어휘를 아무리 고쳐도 또 생긴다.
        # 그래서 이 꼴이면 라벨을 세어 맞추지 말고 자리로 맞추는 갈래에도 물어본다 —
        # 아래 판정은 사이즈를 더 많이 얻는 쪽을 쓰므로, 잘 읽던 표가 죽지는 않는다.
        _clash = any(len(v) >= 2 for v in _raw_of.values()) and \
            max((len(re.findall(NUM_CELL, re.sub(r"[|ㅣ:;=_]", " ", x)))
                 for x in lines[i + 1:i + 6] if x.strip()), default=0) > len(labels)
        _slots_ok = False
        if _clash or any(c is None for c in hslots[:last]):
            # 자리로 맞추는 갈래에도 물어보고, 사이즈를 더 많이 얻는 쪽을 쓴다(비기면 자리 쪽).
            # 무조건 넘기면 mardi-mercredi 289벌·blayer 199벌처럼 잘 읽던 표가 죽고,
            # 안 물어보면 siyazu 처럼 값이 한 칸씩 밀린다.
            alt = parse_slots(lines[i:], gap)
            if alt and len(alt[1]) >= 2:
                _slots_ok = True
                # 아래 판정은 `score = (라벨 수, 사이즈 수)` 로 잰다. 자리 후보를
                # (사이즈 수, 라벨 수)로 넣어 두면 **앞뒤가 뒤집혀** 견줄 수가 없다.
                # 사이즈가 하나뿐인 표에서 자리 후보 (1,5) 대 행렬 후보 (5,1) 이 되어
                # 행렬이 늘 이겼다 — 자리 갈래에 물어보나 마나였다.
                #   siyazu 2652  머리줄 「size(cm) sa 어깨 가슴 소매기장 소매통 암홀」
                #                값줄  「One 60.5 48 55 575 26.5 30」
                #                sa 를 못 알아봐 라벨 5·값 6 이 되어 어깨가 sa 의 값 60.5 를
                #                먹고 소매통이 57.5(가슴 48 보다 넓다)가 됐다.
                # 전수 118,844벌로 재니 표를 잃는 상품 0 · 얻는 상품 9 · 값이 바뀌는 상품 936,
                # 그 936벌에서 「소매통>가슴·암홀>가슴」 같은 말 안 되는 관계가 51벌 → 4벌로
                # 줄었다(2026-09-22).
                sc = (len(alt[1]), len(alt[0]))
                if sc >= best_score:
                    best, best_score = alt, sc
        if _clash and not _slots_ok:
            # 자리로도 못 맞추는 충돌 — 이 머리줄은 쓰지 않는다. 라벨 수만큼만 값을
            # 가져가면 사라진 열 뒤의 값이 앞 라벨에 붙는다(팔기장 62 가 총장이 된 그 꼴).
            # 값을 못 얻더라도 남의 이름으로 적지는 않는다.
            continue
        labels = pick_labels(ln, labels, lines[i + 1:i + 6])
        names, cols = [], {c: [] for c in labels}
        skipped = 0                     # 표 몸통에서 건너뛴 부스러기 줄 수(ROW_GAP 주석)
        pending: list[tuple[int, list, list]] = []
        plus1: list[tuple[int, list, list]] = []   # 칸이 라벨보다 하나 많았던 줄(_missing_side 주석)
        for row in lines[i + 1:i + 12]:
            # 값 줄을 하나도 못 받았는데 라벨이 더 많은 머리줄이 또 나오면 그 아래 값은 그 머리줄의 것이다.
            # till-i-die 8498 은 도식의 화살표 글자 「(Chest Width) 총기장」(라벨 둘)을 머리줄로 잡고,
            # 세 줄 아래 진짜 머리줄 「사이즈 총기장 어깨단면 가슴단면 소매길이 소매단면」을 건너뛰어
            # 「FREE 53 = 44.5 - =」를 가슴 53 · 총장 44.5 로 읽었다(진짜 총장 53 · 가슴 44.5, 2026-10-01).
            if not names:
                _more = {ALIAS.get(re.sub(r"\s+", "", m2.group(0)).lower()) for m2 in LABEL_RX.finditer(row)}
                _more.discard(None)
                if len(_more) > len(labels):
                    break
            elif skipped:
                _more = {ALIAS.get(re.sub(r"\s+", "", m2.group(0)).lower()) for m2 in LABEL_RX.finditer(row)}
                _more.discard(None)
                if len(_more) >= 2:
                    break               # 건너뛰는 사이 새 머리줄이 나왔다 — 그 아래는 다른 표다
            # 세로선(|)은 칸 구분(frizmworks). 콜론·세미콜론은 OCR 이 세로선이나 점을 잘못 읽은 것이다
            # — 「M 49 55 58: 60」(dnsr, 2026-09-04) 처럼 한 글자 때문에 표 한 장을 통째로 버리고 있었다.
            # 숫자 사이에 낀 콜론은 소수점이다 — siyazu 「One 58 64.5 72:3 25:5」의 72:3 은 72.3 이지
            # 두 칸이 아니다. 칸 구분으로 보면 네 칸짜리 표가 여섯 칸이 되어 통째로 버려지고,
            # 「36:5」는 36 으로 읽혀 값이 조용히 틀어졌다(2026-09-05). 뒤에 빈칸이 오면 구분이다.
            row = re.sub(r"(?<=\d):(?=\d)", ".", row)
            # 홀로 선 「=」는 빈 칸 표시 「—」를 OCR 이 잘못 읽은 것일 수 있다(till-i-die 8498 「FREE 53 = 44.5 - =」 ·
            # kirsh 10827 「OOF 58 = 56 84」 — 민소매 · 래글런이라 어깨가 빈칸). 아래에서 구분자로 지우면 칸이 모자라
            # 줄을 버린다. 지우면 칸 수가 안 맞고 빈칸으로 보면 **꼭 맞을 때만** 빈칸으로 바꾼다(2026-10-01).
            if re.search(r"(?<!\S)=(?!\S)", row):
                _cnt = lambda x: len(re.sub(r"[|ㅣ:;=]", " ", x).split())
                _eq = re.sub(r"(?<!\S)=(?!\S)", "-", row)
                # 빈칸으로 본 자리에 맞춰 놓은 수가 제 라벨의 범위를 **둘 이상** 벗어나면 자리가 틀린 것이다 — loeuvre 1902
                # 「01 58 108 = 40.8 = 50.6 = 99.5」는 앞의 부스러기 58 때문에 칸 수만 우연히 맞아 어깨 108 · 밑단 99.5 가 범위 밖,
                # 허리 40.8 · 소매장 50.6 은 남의 값이 됐다. 하나는 봐준다 — loeuvre 1614 「OO_FREE 04.5 = 57.9 84 25:5 42」의
                # 04.5(64.5 를 잘못 읽음)는 그 칸만 비고 나머지는 제자리다.
                _cells = re.sub(r"[|ㅣ:;]", " ", _eq).split()[1:]
                _off = sum(1 for lab, c in zip(labels, _cells)
                           if re.fullmatch(NUM_CELL, re.sub(r"(?i)c?m$", "", c))
                           and fix_value(lab, re.sub(r"(?i)c?m$", "", c)) is None)
                if _cnt(row) != len(labels) + 1 and _cnt(_eq) == len(labels) + 1 and _off <= 1:
                    row = _eq
            # 「_」는 빈 칸 표시다 — 지우면 칸이 밀린다(parse_slots 의 같은 자리 주석 참고).
            r = re.sub(r"[|ㅣ:;=]", " ", row).strip()
            r = re.sub(r"(?<!\S)_+(?!\S)", "-", r)
            # OCR 이 cm 을 em·cem·c¢m·om 으로 흘려 쓴다(easy-no-easy) — 숫자 뒤에 붙은 것만 지운다
            r = re.sub(r"(?<=\d)\s*(?:cm|cem|c[^\w\s]m|em|om|¢m|crn)\b", " ", r, flags=re.I)
            r = re.sub(r"(?<!\S)(\d[\d.,]*)/(\d[\d.,]*)(?!\S)", r"\1", r)   # 「35/19」= 겉/안
            # 숫자 뒤에 한 글자만 붙은 것은 OCR 이 흘려 쓴 단위다 — diafvine 은 표가 그림이라
            # 「39.5cm」이 「3950n」으로 온다(소수점은 떨어지고 cm 은 0n·07·0 이 된다).
            # 글자만 떼면 기존 소수점 복원이 3950 → 395 → 39.5 로 되살린다(2026-09-05).
            r = re.sub(r"(?<=\d)[A-Za-z가-힣](?=\s|$)", "", r)
            r = re.sub(r"\s+", " ", r)
            # 사이즈 이름: 「1」「M」뿐 아니라 「1 SIZE」「1 SIZE [9]」(easy-no-easy) 도 한 칸이다.
            # 숫자 뒤에 남는 부스러기(「Th (cm)」 — kirsh)는 버린다.
            # SET_NAME 을 여기 넣었다가 되돌렸다(2026-09-05) — 줄 머리를 느슨하게 받으면
            # 엉뚱한 머리줄이 점수에서 이겨 값이 세로로 긁힌다(the-coldest-moment
            # 「어깨[37,39] 가슴[40,42]」가 「소매길이[37,40,42,58]」로 뭉갰다, 892 라벨 손실).
            # 세트 상품 한 건을 얻자고 치를 값이 아니다. 아래 「-」 칸 갈래에서만 받는다.
            m = re.match(rf"^\(?({SIZE_NAME})\)?(?:\s*size)?(?:\s*[\[(][^\])]{{0,8}}[\])])?\s+"
                         rf"((?:{NUM_CELL}\s*){{{len(labels)},{len(labels)+1}}})\s*(?:\D{{0,10}})?$", r, re.I)
            if m:
                cells = re.findall(NUM_CELL, m.group(2))
                # 칸이 라벨보다 하나 많으면 남는 것이 앞일 수도 뒤일 수도 있다. 늘 앞에서부터
                # 세다가 noirer 「50 5126 105.4 41.9 …」(OCR 이 SIZE 를 5126 으로 읽었다)가
                # 통째로 한 칸씩 밀려 종장 51.3cm·엉덩이 41.9cm 가 되었다 — 같은 표의 위아래
                # 줄은 「48 SIZE 103.5 …」로 멀쩡했다(2026-09-05). 앞뒤 두 벌을 만들어 보고
                # 값이 제 라벨의 상식 범위에 더 많이 들어맞는 쪽을 쓴다.
                if len(cells) == len(labels) + 1:
                    head, tail = cells[:len(labels)], cells[1:]
                    plus1.append((len(names), head, tail))

                    def _fit(cs):
                        return sum(1 for c, v in zip(labels, cs) if fix_value(c, v) is not None)

                    def _near(cs):
                        """같은 표의 바로 윗줄과 얼마나 닮았나. 한 표 안의 이웃한 두 사이즈는
                        칸마다 몇 %밖에 안 다르다 — 한 칸 밀리면 그 닮음이 대번에 깨진다.
                        상식 범위만으로는 앞뒤를 못 가렸다(범위가 넓어 둘 다 통과한다)."""
                        prev = [cols[c][-1] if cols[c] else None for c in labels]
                        if not any(x is not None for x in prev):
                            return None
                        tot = n = 0.0
                        for c, v, pv in zip(labels, cs, prev):
                            fv = fix_value(c, v)
                            if fv is None or pv in (None, 0):
                                continue
                            tot += abs(fv - pv) / abs(pv)
                            n += 1
                        return tot / n if n else None

                    nh, nt = _near(head), _near(tail)
                    if nh is not None and nt is not None and abs(nh - nt) > 1e-9:
                        nums = head if nh < nt else tail
                    else:
                        nums = head if _fit(head) >= _fit(tail) else tail
                        # 윗줄이 없어 못 가린 줄(대개 표의 첫 줄)은 표를 다 만든 뒤 다시 본다
                        pending.append((len(names), head, tail))
                else:
                    nums = cells[:len(labels)]
                nm = m.group(1)
            else:
                # 빈 칸을 「-」로 두는 표(민소매의 SLEEVE — dnsr) 는 칸 수가 맞을 때만 받는다.
                # 칸 하나가 글자로 뭉개졌다고 줄을 통째로 버리지 않는다 — 그림 속 표를 읽으면
                # 한 칸쯤은 늘 뭉개진다(siyazu 「One 09.5 43 AQ 61 15 24」의 AQ, 「One 65
                # 56.5 a 22」의 a). 그 칸만 빈칸으로 두고 나머지 다섯 치수는 살린다.
                # 늘어나는 허리를 「34~36」으로 적은 칸도 받는다(siyazu 슬랙스) — fix_value 가
                # 가운뎃값으로 바꾼다. 안전장치는 셋이다: 칸 수가 라벨 수와 정확히 같을 것,
                # 뭉개진 칸이 넷에 하나 이하일 것, 줄 머리가 사이즈 이름일 것.
                tok = r.split()
                nm, cells = (tok[0], tok[1:]) if tok else ("", [])
                # 「S(1)」「M(2)」처럼 호수를 괄호로 덧붙인 이름(siyazu). 괄호를 떼고 본다.
                nm = re.sub(r"[\[(]\w{1,4}[\])]$", "", nm) or nm
                # 칸이 라벨보다 하나 많아도 받는다 — 머리줄의 라벨 하나가 OCR 로 깨지면
                # (siyazu 「소매기장 소매통 ors」의 ors 는 암홀이다) 라벨만 하나 모자란다.
                # 어느 쪽이 남는 칸인지는 위 갈래와 같은 잣대(윗줄과 닮은 쪽)로 고른다.
                def _try(cs):
                    if len(cs) != len(labels):
                        return None
                    ok = [bool(re.fullmatch(NUM_CELL, c) or RANGE_RX.match(c)) for c in cs]
                    blank = [bool(re.fullmatch(r"[-–—]", c)) for c in cs]
                    junk = sum(1 for g, b in zip(ok, blank) if not g and not b)
                    if not any(ok) or junk > max(1, len(cs) // 4):
                        return None
                    return [c if g or b else "-" for c, g, b in zip(cs, ok, blank)]

                def _dev(pc):
                    tot = k = 0.0
                    for c, v in zip(labels, pc):
                        fv = fix_value(c, v)
                        pv = cols[c][-1] if cols[c] else None
                        if fv is None or pv in (None, 0):
                            continue
                        tot += abs(fv - pv) / abs(pv); k += 1
                    return tot / k if k else 9e9

                # +1 칸은 **이미 한 줄을 읽은 뒤에만** 받는다. 첫 줄부터 허용했더니 진짜 표
                # 앞에 붙은 쓰레기 줄이 행으로 통과해 noirer 46벌에 가짜 행이 생겼다
                # (2026-09-05: 「51.3 · null · null · 48.9 …」가 108.0 짜리 표 앞에 붙었다).
                # 윗줄이 있으면 닮은 쪽을 고를 수 있으니 안전하다.
                if len(cells) == len(labels):
                    cand = [_try(cells)]
                elif names:
                    cand = [_try(cells[:len(labels)]), _try(cells[1:])]
                else:
                    cand = []
                picks = [x for x in cand if x]
                if not picks or not _row_name_ok(nm):
                    if names:      # 표가 끝났다 — 건너뛰기를 켰으면 몇 줄 더 본다(ROW_GAP 주석)
                        skipped += 1
                        if skipped > gap:
                            break
                    continue
                nums = picks[0] if len(picks) == 1 else min(picks, key=_dev)
            if len(nums) < len(labels):
                continue
            # 줄 머리가 치수 이름이면 이건 「눕힌 표」의 줄이다 — 사이즈 이름이 아니다.
            # 뭉개진 칸을 봐주기 시작하자 the-coldest-moment 의 「LENGTH 65.5 70」이 값 줄로
            # 통과해, 어깨·가슴까지 갖춘 두 사이즈 표가 총장 한 줄로 뭉개졌다(40벌, 2026-09-05).
            # 사이즈 이름과 치수 이름은 겹치지 않는다(S·M·L·1·2·FREE 대 HEM·RISE·LENGTH).
            if canon_label(nm):
                if names:
                    break
                continue
            nm = nm.upper()
            if re.fullmatch(r"[0O]{2}[0-9OMSFL]", nm):
                # 「OOM」= 00M, 「OOF」= 00F — 앞의 00 만 되돌린다. 이 매장은 001·002·003 과 00S·00M·00L·00F
                # 두 체계를 함께 쓴다(값줄 머리 OOF 251 · OOM 213 · 005 228 · 001 254 · OOL 11). 예전엔 M 을
                # 2 로 바꿔 00M 옷 200여 벌이 002 라는 딴 체계 이름을 달았다(2026-09-08).
                nm = nm[:2].replace("O", "0") + nm[2:]
            if skipped:
                if not _resume_ok(cols, labels, [None if raw in ("-", "–", "—") else fix_value(c, raw)
                                                 for c, raw in zip(labels, nums)], nm, names):
                    # 이 줄은 안 받는다 — 위에서 이 줄 몫으로 적어 둔 앞/뒤 후보도 지운다
                    pending = [x for x in pending if x[0] < len(names)]
                    plus1 = [x for x in plus1 if x[0] < len(names)]
                    break
                skipped = 0
            names.append(nm)
            for c, raw in zip(labels, nums):
                cols[c].append(None if raw in ("-", "–", "—") else fix_value(c, raw))
        # 두 번째 훑기 — 첫 줄은 견줄 윗줄이 없어 앞뒤를 못 가렸다. 표가 다 만들어진 뒤
        # 열의 가운뎃값과 견주면 가릴 수 있다(noirer 「럭스 울 와이드 슬랙스」의 첫 줄이
        # 밀려 총장 51.3cm 가 되어 있었다, 2026-09-05).
        for row_i, head, tail in pending:
            if len(names) < 2:
                break
            pick, pick_d = None, None
            for cand in (head, tail):
                tot = n = 0.0
                for c, v in zip(labels, cand):
                    others = [x for j, x in enumerate(cols[c]) if j != row_i and x is not None]
                    fv = fix_value(c, v)
                    if fv is None or not others:
                        continue
                    med = sorted(others)[len(others) // 2]
                    if med:
                        tot += abs(fv - med) / abs(med); n += 1
                d = tot / n if n else None
                if d is not None and (pick_d is None or d < pick_d):
                    pick, pick_d = cand, d
            if pick is not None:
                for c, raw in zip(labels, pick):
                    cols[c][row_i] = None if raw in ("-", "–", "—") else fix_value(c, raw)
        # **모든** 값 줄이 라벨보다 한 칸 많으면 머리줄에서 라벨 하나가 깨져 빠진 것이다. 줄마다
        # 앞/뒤를 따로 고르는 위 잣대(윗줄과 닮은 쪽)는 이때 쓸모가 없다 — 모든 줄이 같은 쪽으로
        # 밀려 서로 닮기 때문이다. 그래서 늘 앞 칸부터 받았고, 빠진 라벨이 **맨 앞**이면 표 전체가
        # 한 칸씩 밀렸다: ronron 2202 「Size 0) ad @ 엉덩이 @ 밑단 @ 총기장 / S 33cm 44cm 51cm 56cm」
        # (「ad」가 허리) 가 엉덩이 33 · 밑단 44 · 총장 51 이 됐다(진짜 총장 56, 2026-10-01 그림 대조).
        # 머리줄이 어느 쪽에 못 읽은 낱말을 품고 있는지로만 고친다(_missing_side). 표지가 없으면
        # 예전대로 둔다 — 남는 칸은 대개 맨 뒤다(아래 2026-09-23 주석).
        if names and plus1 and len(plus1) == len(names):
            if _missing_side(ln) == "front":
                for row_i, head, tail in plus1:
                    for c, raw in zip(labels, tail):
                        cols[c][row_i] = None if raw in ("-", "–", "—") else fix_value(c, raw)
        # 라벨 수를 먼저 본다. 행 수만 보면 설명 문장이 진짜 머리줄을 이긴다 —
        # kirsh 「ㆍ 암홀, 밑단 뒷부분 밴딩」(라벨 2)이 「(cm) 총장 어깨 가슴」(라벨 3)을
        # 눌러서 {'밑단': [41, 43]} 한 칸만 남았다(2026-09-04, 100건이 이 꼴이었다).
        # 표의 머리줄은 라벨이 많고, 문장은 어쩌다 두 개가 걸린다.
        # (2026-09-23 해 본 것 — 되돌렸다) 「줄마다 한 칸씩 남으면 머리줄에서 라벨이 빠진 것이니
        # 버린다」를 넣었다. etmon 「(cm) 어깨 가슴 소매길이 밑단 / FREE 51.5 36 41 12 59.5」는
        # 맨 앞 총장이 빠져 한 칸씩 밀렸기 때문이다. 그런데 OCR 전수(11.8만 벌)로 재니 **맞게 읽던
        # 표 112벌을 잃었다** — 남는 칸이 대개 **맨 뒤**다(aeae 「Shoulder Chest Sleeve Length」를
        # 이름 셋으로 읽어 끝의 총장만 못 받음, easy-no-easy 넷째 이름이 「AKZO!」로 뭉개짐).
        # 앞이 빠졌는지 뒤가 빠졌는지 가를 표지가 없어서, 한 벌을 고치자고 백 벌을 버리지 않는다.
        score = (len(labels), len(names))
        if names and (best is None or score > best_score):
            best_score = score
            best = (names, cols)
    if not best:
        return None
    names, cols = best
    # OCR 이 같은 줄을 두 번 읽으면 「FREE FREE」·「ONE ONE」이 된다(235벌, 2026-09-05).
    # 이름과 값이 통째로 같은 줄만 접는다 — 값이 다르면 접지 않는다(그건 다른 문제다).
    # 이름이 같고 값이 어긋나지 않는 줄은 하나로 합친다. 한쪽이 칸 하나를 놓쳤을 뿐이라
    # 통째로 같지 않아 예전엔 못 접었다 — 「XS XS S M」의 허벅지가 [27, null, 28, 29] 였다
    # (2026-09-05). 값이 정말 다르면 접지 않는다. 그건 다른 문제라 감사기가 잡는다.
    def _val(i):
        return [v[i] if i < len(v) else None for v in cols.values()]

    keep: list[int] = []
    for i, nm in enumerate(names):
        for j in keep:
            if names[j] != nm:
                continue
            a, b = _val(j), _val(i)
            if all(x is None or y is None or x == y for x, y in zip(a, b)):
                for k, v in enumerate(cols.values()):
                    if j < len(v) and i < len(v) and v[j] is None:
                        v[j] = v[i]
                break
        else:
            keep.append(i)
    if len(keep) < len(names):
        names = [names[i] for i in keep]
        cols = {c: [v[i] for i in keep if i < len(v)] for c, v in cols.items()}
    sizes = {c: v for c, v in cols.items() if any(x is not None for x in v)}
    return names, sizes


_TRANS_NUM = re.compile(r"\d{1,3}(?:[.,]\d{1,2})?")


def parse_transposed(lines: list[str]) -> tuple[None, dict[str, list[float]]] | None:
    """라벨이 세로로 서고 값이 그 오른쪽에 눕는 표.

        총장   | 63  64   65  66
        어깨   | 485 50   515 53
        가슴   | 55  575  60  625
        소매길이 | 62  63   64  65

    사이즈 이름 줄이 없어 머리줄을 찾는 갈래가 전부 헛돈다(parse_label_run 은 라벨이
    **잇달아** 붙어야 머리줄로 삼는데 여기선 라벨마다 값이 끼어 있다). 2026-09-15 에
    창고를 훑다 144벌이 이 꼴로 빠져 있는 것을 찾았다 — 값도 라벨도 멀쩡한데 꼴만 낯설었다.

    잘못 걸리지 않도록 네 가지를 함께 요구한다: 라벨이 **줄 맨 앞**일 것 · 그 줄에 수가
    둘 이상일 것 · 그런 줄이 둘 이상이고 **수의 개수가 모두 같을** 것 · 라벨을 뺀 자리에
    글자가 거의 없을 것(안내 문장이 걸리지 않게). 사이즈 이름은 알 수 없으니 None 이다.
    """
    rows: list[tuple[str, list[str]]] = []
    for ln in lines:
        # 줄 전체를 먼저 본다(「총장 | 63 64 65 66」 — 세로선은 라벨과 값 사이의 구분일 뿐).
        # 그것이 안 되면 세로선으로 쪼갠 칸을 하나씩 본다 — 한 줄에 앞 라벨의 꼬리와 다음
        # 라벨이 함께 오는 표가 있다(「Length) | Hip 50cm 52cm」, siyazu).
        cands = [re.sub(r"[|ㅣ]", " ", ln or "")]
        if "|" in (ln or "") or "ㅣ" in (ln or ""):
            cands += re.split(r"[|ㅣ]", ln or "")
        for cand in cands:
            s_ = re.sub(r"[:：=]", " ", cand).strip()
            m = LABEL_RX.match(s_)
            if not m:
                # 도식에 A·B·C 를 달고 줄머리에도 그 글자를 붙이는 표가 있다
                # (「A (BODY LENGTH) 78.5 80 81.5」). 글자 하나를 떼고 다시 본다 —
                # 뗀 자리에 **아는 라벨**이 서야만 받으므로, 사이즈 이름 줄(「S 65 61…」)이
                # 잘못 걸릴 여지가 없다(2026-09-17 실측: 이 꼴이 한 매장에서만 300벌 넘는다).
                k = re.match(r"[(\[]?\s*[A-Za-z①-⑳]\s*[)\].·-]?\s+", s_)
                if k:
                    s2 = s_[k.end():].lstrip("([<")
                    m = LABEL_RX.match(s2)
                    if m:
                        s_ = s2
            if not m:
                continue
            lab = canon_label(m.group(0))
            if not lab:
                continue
            # 한 줄에 **같은 라벨이 두 번 이상** 서면 표의 한 줄이 아니라 모델 정보 카드다:
            #     = Model size info
            #     가슴둘레 | 79cm 가슴둘레 | 77cm
            #     허리둘레 | 57cm 허리둘레 | 62cm
            # 칸이 옆으로 늘어서 있어 이 갈래에는 「라벨 + 값 둘」인 멀쩡한 표로 보인다.
            # drop_model_body 는 **키가 적힌 줄**만 모델 정보로 보고 값이 하나일 때만 빼므로
            # 여기엔 안 듣는다(2026-09-18 실측: loeuvre 두 벌이 모델 가슴 79·77 · 허리 57·62 를
            # 옷 치수로 받았다 — 여러 상품에 같은 값이 그대로 붙어 있어 곧 눈에 띈다).
            # 머리말 자리로는 못 가른다 — OCR 이 머리말과 값을 열 줄 넘게 떼어 놓는다.
            # 진짜 표는 라벨을 한 번만 적고 값을 잇는다. 서로 **다른** 라벨이 한 줄에 겹치는
            # 표(「Length) | Hip 50cm 52cm」)는 세로선으로 쪼갠 칸이 따로 받는다.
            if sum(1 for m2 in LABEL_RX.finditer(cand)
                   if canon_label(m2.group(0)) == lab) > 1:
                continue
            rest = s_[m.end():]
            # 단위와 구분 기호를 걷어낸 뒤에도 글자가 남으면 표가 아니라 문장이다
            # 라벨 뒤 괄호 속 한두 자리 수는 도식 번호다(「어깨(6) 42 44 46 48 50」).
            # 값으로 세면 줄 전체가 한 칸씩 밀린다 — 실제로 그렇게 밀었다(2026-09-17 실측:
            # 한 매장 88벌에서 어깨 [6, 42, 44 …] 처럼 앞에 번호가 들어앉았다).
            rest = re.sub(r"^\s*[(\[]\s*\d{1,2}\s*[)\]]", " ", rest)
            # 인치로 적은 줄은 받지 않는다. 아래에서 단위 낱말을 걷어 내고 「글자가 남지
            # 않으면 표」로 보는데, 그 걷어 내기가 inch 까지 지워 인치 값이 cm 자리에
            # 들어앉는다(2026-09-17 loeuvre/706: 「가슴둘레 | 30.5 inch」가 가슴 30.5cm 로
            # 읽혔다 — 실제로는 77cm 다). 환산해서 넣을 수도 있지만 그 매장 표는 모델
            # 치수와 옷 치수가 한 줄에 나란히 서 있어 어느 쪽인지 가릴 수 없다.
            # 없는 치수보다 틀린 치수가 나쁘다.
            if re.search(r"\d\s*(?:inch(?:es)?|in\b|[”\"])", rest, re.I):
                continue
            bare = re.sub(r"[\d.,\s/~\-]|cm|CM|em|inch|in\b", "", rest)
            # 라벨 뒤에 꾸밈말이 한 마디 더 붙는 표가 있다(「C (CHEST WIDTH) 53 55.5 58」).
            # 어휘에 「chest width」를 통째로 넣는 길도 있지만, 그러면 라벨이 두 토막에서
            # 한 토막이 되어 **자리로 맞추는 갈래의 칸 수가 어긋난다** — 전수로 재니 한 매장
            # 세 벌이 소매·총장을 잃었다. 그래서 어휘는 그대로 두고 이 자리에서만 덜어 낸다.
            bare = re.sub(r"width|length|단면|둘레|길이|너비", "", bare, flags=re.I)
            if len(bare) > 2:
                continue
            vals = _TRANS_NUM.findall(rest)
            if len(vals) < 2:
                continue
            rows.append((lab, vals))
            break
    def _sane(lab, vals):
        """값이 모두 그 라벨의 정상 범위 안인가."""
        lo, hi = RANGES.get(lab, (0, 10 ** 6))
        for raw in vals:
            x = fix_value(lab, raw)
            if x is None:
                try:
                    x = float(str(raw).replace(",", "."))
                except ValueError:
                    return False
            if not (lo <= x <= hi):
                return False
        return True

    # 괄호를 반만 흘린 도식 번호 — 위에서 떼지 못한 나머지.
    # OCR 이 「가슴단면 (0) 53.5 56 58.5」의 닫는 괄호를 흘리면(「(0 53.5 …」) 앞의 괄호
    # 떼기가 듣지 않아 그 줄만 값이 하나 많아지고, 칸 수가 어긋난다는 이유로 줄째 버려진다
    # (2026-09-17 blr/326: 가슴·소매길이를 잃고 대신 parse_rows 의 가슴 82 이 들어앉았다).
    # 그래서 **칸 수가 가장 흔한 수보다 딱 하나 많고 · 첫 값만 그 라벨의 범위 밖이며 ·
    # 나머지가 모두 범위 안**일 때만 앞의 하나를 덜어 낸다. 세 조건을 다 요구하므로 값이
    # 정말 하나 더 있는 표(칸이 하나 더 많은 사이즈)는 건드리지 않는다.
    if rows:
        cnt0 = Counter(len(v) for _, v in rows)
        n0 = max(cnt0, key=lambda k: (cnt0[k], k))
        if cnt0[n0] >= 2 and n0 >= 2:
            rows = [(lab, v[1:]) if (len(v) == n0 + 1 and not _sane(lab, v[:1])
                                     and _sane(lab, v[1:])) else (lab, v)
                    for lab, v in rows]
    if len(rows) < 2 or len({lab for lab, _ in rows}) < 2:
        return None
    n = len(rows[0][1])
    if n < 2:
        return None
    if any(len(v) != n for _, v in rows):
        # 칸 수가 어긋나는 줄이 있다. 예전에는 표를 통째로 버렸는데, OCR 이 칸 하나를 글자로
        # 흘리면(「허리 | 385 39.75 Al 42.25 …」의 Al 은 41) 그 줄만 한 칸 모자라게 잡혀
        # 아홉 줄짜리 표가 두 줄 때문에 날아간다(2026-09-16, 한 매장 87벌).
        # 그래서 가장 흔한 칸 수를 기준 삼아 어긋난 줄만 뺀다 — 다만 **남는 줄의 값이 모두
        # 그 라벨의 정상 범위 안일 때만**. 이 조건이 없으면 OCR 이 라벨을 흩뿌려 놓은 난장판
        # (「가슴둘레 소매통」 같은 조각들)이 가짜 표로 엮여, 가슴 119·밑단 122 처럼 단면 자리에
        # 둘레 값이 들어앉는다(같은 날 실측: 한 매장 14벌이 그 꼴로 새로 생겼다).
        # 칸 수가 처음부터 다 같은 표는 이 자리에 오지 않으므로 잘 읽던 표는 그대로다.
        cnt = Counter(len(v) for _, v in rows)
        n = max(cnt, key=lambda k: (cnt[k], k))
        if n < 2 or cnt[n] < 2:
            return None
        rows = [(lab, v) for lab, v in rows if len(v) == n]
        if len({lab for lab, _ in rows}) < 2:
            return None
        rows = [(lab, v) for lab, v in rows if _sane(lab, v)]
        if len({lab for lab, _ in rows}) < 2:
            return None
    # OCR 이 같은 줄을 두 번 뱉기도 한다 — 한 번은 깨진 채로:
    #     엉덩이둘레 S77 903.3 98.4     ← 잡음
    #     엉덩이둘레 87.7 93.3 98.4     ← 멀쩡한 줄
    # 먼저 나온 것을 쓰면 잡음이 이긴다(2026-09-17 실측). 범위 밖 값이 든 쪽을 버린다.
    def _score(lab, vals):
        """어느 줄이 더 표다운가 — (값이 다 범위 안, 사이즈가 커지며 값도 커짐)."""
        nums = []
        for raw in vals:
            x = fix_value(lab, raw)
            if x is None:
                try:
                    x = float(str(raw).replace(",", "."))
                except ValueError:
                    return (0, 0)
            nums.append(x)
        mono = all(a <= b for a, b in zip(nums, nums[1:]))
        return (int(_sane(lab, vals)), int(mono))

    best: dict[str, list[str]] = {}
    for lab, vals in rows:
        if lab not in best or _score(lab, vals) > _score(lab, best[lab]):
            best[lab] = vals
    rows = list(best.items())
    out: dict[str, list[float]] = {}
    for lab, vals in rows:
        if lab in out:
            continue
        # OCR 이 소수점을 자주 흘린다 — 「어깨 485 50 515 53」은 48.5·50·51.5·53 이다.
        # 그대로 두면 오르내리는 값으로 보여 bad_label 이 줄째로 버린다(실제로 어깨·가슴이
        # 그래서 빠졌다). 이미 쓰고 있는 값 교정 규칙을 여기서도 태운다.
        fixed = [fix_value(lab, v) for v in vals]
        out[lab] = [v if v is not None else float(raw.replace(",", "."))
                    for v, raw in zip(fixed, vals)]
    return None, out


def parse_label_run(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    """줄 단위로 먼저 보고, 한 줄에 다 뭉친 글은 통째로 본다.

    통째로만 보면 도식 위 화살표 라벨(「SHOULDER … ARMHOLE CHEST LENGTH SLEEVE」)이
    줄을 건너뛰어 머리줄이 되고, 그 아래 「SHOULDER 53 56」이 값 줄로 읽힌다
    (2026-09-05 andersson-bell: 암홀 하나만 남고 나머지가 None 이 됐다).
    """
    for cand in ([ln for ln in (text or "").splitlines() if ln.strip()], [text or ""]):
        for one in cand:
            got = _label_run_one(one)
            if got:
                return got
    return None


def _label_run_one(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    """라벨이 줄줄이 붙어 있으면 그 자리를 기준으로 삼는다 — 「SIZE」라는 낱말이 없어도.

    parse_flat 은 「SIZE」 뒤부터 읽는데, 그 낱말과 표 사이에 안내 문장이 끼면 못 읽는다
    (2026-09-05 kirsh: 「SIZE 실측 사이즈는 … (cm) 총장 어째 가슴 화장 나시총장 …
    005 48 37 …」). 라벨이 잇달아 나오는 자리가 곧 머리줄이다.
    """
    tok = re.sub(r"[|ㅣ:;=]", " ", text or "").split()
    NUMISH = rf"{NUM_CELL}(?:cm)?|{NUM_CELL}-{NUM_CELL}"
    best = None
    i = 0
    while i < len(tok):
        if re.fullmatch(NUMISH, tok[i], re.I) or not canon_label(tok[i]):
            i += 1
            continue
        # 머리줄 — 숫자가 나올 때까지 낱말을 모은다
        cols: list[str | None] = []
        j = i
        while j < len(tok) and not re.fullmatch(NUMISH, tok[j], re.I) and len(cols) <= 12:
            cols.append(canon_label(tok[j]))
            j += 1
        # 끝의 모르는 칸을 잘라내면 안 된다 — 「나시총장 나시어깨 나시가슴」도 자리는 차지한다.
        # 잘랐더니 사이즈 이름 자리가 밀려 총장 값이 어깨로 들어갔다(2026-09-05 kirsh).
        seen: set[str] = set()
        for x, c in enumerate(cols):
            if c and c in seen:
                cols[x] = None
            elif c:
                seen.add(c)
        k = len(cols)
        if len(seen) < 3 or k < 3:
            i += 1
            continue
        # 값 줄 — 사이즈 이름 하나 + 값 k 개씩 끊는다
        names, out = [], {c: [] for c in cols if c}
        pos = i + k                            # 사이즈 이름 자리(머리줄 바로 뒤)
        sticky = 0                             # 첫 줄에서 정해진 「이름 뒤 군더더기 칸」 수
        while pos + k < len(tok) + 1 and len(names) < 8:
            nm = tok[pos]
            # 사이즈 이름이 두 토막인 표가 있다 — 「48 SIZE 103.5 39.4 …」(noirer 914벌 ·
            # easy-no-easy 22 · blayer 21 · vunque 12). 「SIZE」를 값으로 읽으려다 줄이
            # 통째로 깨져, 라벨을 못 알아본 칸(「어리단면」)과 겹치면 값이 한 칸씩 밀렸다.
            # 총장 103.5 가 버려지고 허리 39.4 가 총장이 됐다(2026-09-06). 이름 다음 토막이
            # 「SIZE」·「사이즈」면 이름의 일부로 보고 건너뛴다.
            if pos + 1 < len(tok) and re.fullmatch(r"(?i)sizes?|사이즈", tok[pos + 1]):
                skip = sticky = 1
            else:
                # 표는 네모나다 — 첫 줄이 「48 SIZE …」였으면 아랫줄도 같은 자리에 칸이 있다.
                # 판독기가 그 칸을 늘 글자로 읽어 주지는 않는다: noirer 50번 줄은 「SIZE」가
                # 「5126」으로 읽혀 51.3 이 총장이 됐다(2026-09-06). 첫 줄에서 본 대로 건너뛴다.
                skip = sticky
            cells = tok[pos + 1 + skip:pos + 1 + skip + k]
            if len(cells) < k or not all(re.fullmatch(NUMISH, c, re.I) for c in cells):
                break
            if re.fullmatch(NUMISH, nm, re.I) and not _row_name_ok(nm):
                break
            names.append(nm.upper())
            for c, raw in zip(cols, cells):
                if c:
                    out[c].append(fix_value(c, re.sub(r"(?i)cm$", "", raw)))
            pos += k + 1 + skip
        out = {c: v for c, v in out.items() if any(x is not None for x in v)}
        if names and len(out) >= 2 and (best is None or len(out) > len(best[1])):
            best = (names, out)
        i = j
    return best


_BROKEN_SLEEVE = re.compile(r"(?i)(?<![a-z])[s5][a-z1!|]{0,2}e{1,2}v[e3]s?\s*$")


def parse_rows(text: str) -> dict[str, list[float]]:
    """A형 — 라벨 뒤에 숫자 묶음. crawl SIZE_RX 와 같은 발상."""
    out: dict[str, list[float]] = {}
    t = re.sub(r"[ \t]+", " ", text)
    # 라벨이 괄호 안에 든 표가 있다 — the-coldest-moment 는 「Thigh(허벅지)」로 적는데
    # OCR 이 영문을 뭉개면 「111017(허벅지) 33.5cm …」가 되어 라벨 뒤에 닫는 괄호가 남는다.
    # 그 한 글자 때문에 밑위·허벅지·밑단 세 줄을 통째로 놓쳤다(2026-09-05).
    # 단위도 넓힌다 — 매장 오타·OCR 로 「105m」처럼 c 가 빠지면 그 뒤 값이 다 끊겼다.
    for m in re.finditer(rf"(?P<label>{LABEL_RX.pattern})\s*(?:\((?P<qualifier>[^)]{{0,24}})\))?\s*"
                         rf"[)\]}}】』]?\s*[:：]?\s*(?P<values>(?:{NUM}\s*(?:c?m|em|om)?\s*[/,|]?\s*){{1,8}})",
                         t, re.I):
        c = canon_label(m["label"])
        # 「Sleeve Hem 13cm … sieeve hem 13000」(lartisan) — OCR 이 sleeve 를 깨면 hem 만 라벨로 남아 소매부리 값이 밑단에
        # 선다(2026-12-08 창고 대조 2벌). 홀로 선 hem 바로 앞 낱말이 sleeve 의 깨진 꼴이면 소매단으로 읽는다.
        if c == "밑단" and m["label"].lower() == "hem" and _BROKEN_SLEEVE.search(t[:m.start()]):
            c = "소매단"
        if not c:
            continue
        raw = re.findall(NUM, m["values"])
        # 「SLEEVE (RAGLAN) 43 45 47」은 화장 범위에 드는 열만 옮긴다.
        if (c == "소매길이" and m["label"].lower() == "sleeve"
                and (m["qualifier"] or "").strip().lower() == "raglan"
                and raw and all(fix_value("화장", value) is not None for value in raw)):
            c = "화장"
        if c in out:
            continue
        # 「Chest] 047+2s0}」 — 뒤에 붙은 깨진 라벨을 값으로 집어 47cm 를 지어냈다(mardi 4벌,
        # 2026-09-05). 실측에 0 으로 시작하는 수는 없다. 이 갈래는 가장 느슨한 마지막 수단이라
        # 의심스러운 것은 받지 않는 편이 낫다 — 없는 치수보다 틀린 치수가 나쁘다.
        raw = [x for x in raw if not re.match(r"0\d", x)]
        vals = [fix_value(c, x) for x in raw]
        vals = [v for v in vals if v is not None]
        if vals:
            out[c] = vals[:8]
    return out


ROW_BREAK = re.compile(
    r"(?i)(?<![\w.])((?:\d\s*)?size\s*[\[(][^\])]{1,8}[\])]|(?:\d\s*)?size\s*\d?"
    r"|xxs|xs|s|m|l|xl|xxl|2xl|3xl|free|one\s*size)\s+(?=\d{1,3}(?:[.,]\d)?\s*(?:cm|em|om)?\s+\d)")


def resegment(text: str) -> list[str]:
    """OCR 이 표를 줄바꿈 없이 한 줄로 뭉쳐 놓으면 parse_matrix 가 「헤더 다음 줄」을 못 찾는다 —
    easy-no-easy 45벌이 「SIZE 종장 어깨너비 가슴단면 1SIZE[M] 73.5cm 61cm …」 한 줄이었다.
    사이즈 이름 뒤에 숫자가 오는 자리마다 줄을 끊어 표 모양을 되살린다(2026-09-04)."""
    t = re.sub(r"[ \t]+", " ", text)
    return [ln.strip() for ln in ROW_BREAK.sub(r"\n\1 ", t).splitlines() if ln.strip()]


def parse_flat(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    """헤더와 값이 한 줄에 이어 붙은 정방향 표. kamien 은 설명글에 이렇게 들어 있어 크롤러의
    SIZE_RX 가 「SLEEVE 뒤의 숫자 전부」로 잘못 잘랐다(2026-09-04):
        Size SIZE LENGTH SHOULDER CHEST SLEEVE 2 74 61 68 64 3 76 63 72 65
    라벨 수(k)를 센 뒤 남은 낱말을 k+1 개씩 끊는다 — 첫 칸이 사이즈 이름, 나머지가 값이다.
    「OS 36-48 40 33 42 54 111」처럼 값에 범위가 섞여도 칸 수로 맞으니 받는다."""
    best = None
    for m in re.finditer(r"(?i)\bsizes?\b", text):
        tok = re.sub(r"[|ㅣ:;=]", " ", text[m.end():m.end() + 500]).split()
        NUMISH = rf"{NUM_CELL}|{NUM_CELL}-{NUM_CELL}"
        cols_raw: list[str | None] = []
        i = 0
        while i < len(tok) and not re.fullmatch(NUMISH, tok[i]):
            if re.fullmatch(r"(?i)sizes?", tok[i]):
                i += 1
                continue
            c = canon_label(tok[i])
            # 못 알아본 낱말 뒤에 바로 숫자가 오면 그건 라벨이 아니라 첫 행의 사이즈 이름이다
            # (kamien 「… LENGTH OS 36-48 40 …」의 OS).
            if not c and i + 1 < len(tok) and re.fullmatch(NUMISH, tok[i + 1]):
                break
            cols_raw.append(c)
            i += 1
            if len(cols_raw) > 12:
                break
        # 첫 라벨 앞에 붙은 낱말은 칸이 아니다 — 「SIZE CM 총장 …」의 CM 이 가짜 칸이 되어
        # 값이 한 칸씩 밀렸다(9999archive, 2026-09-04).
        while cols_raw and cols_raw[0] is None:
            cols_raw.pop(0)
        # 같은 라벨이 두 칸일 때는 앞 칸만 쓴다 — 「(f)RISE (b)RISE」는 둘 다 밑위로 읽힌다
        first: set[str] = set()
        for j, c in enumerate(cols_raw):
            if c and c in first:
                cols_raw[j] = None
            elif c:
                first.add(c)
        labels = [c for c in cols_raw if c]
        k = len(cols_raw)
        if len({c for c in labels}) < 2 or k < 2:
            continue
        names: list[str] = []
        cols: dict[str, list[float]] = {}
        while i + k < len(tok) + 1 and len(names) < 10:
            chunk = tok[i:i + k + 1]
            if len(chunk) < k + 1:
                break
            nm, vals = chunk[0], chunk[1:]
            if not re.fullmatch(SIZE_NAME, nm, re.I):
                break
            if not all(re.fullmatch(rf"{NUM_CELL}|{NUM_CELL}-{NUM_CELL}|\({NUM_CELL},{NUM_CELL}\)|[-–—]", v)
                       for v in vals):
                break
            names.append(nm.upper())
            for c, raw in zip(cols_raw, vals):
                if not c:
                    continue
                # 「36-48」(조절되는 허리)과 「(74,78)」(9999archive 가 두 값을 괄호로 묶는다)은 앞 값을 쓴다
                if re.fullmatch(rf"\({NUM_CELL},{NUM_CELL}\)", raw):
                    raw = raw[1:].split(",")[0]
                elif re.fullmatch(rf"{NUM_CELL}-{NUM_CELL}", raw):
                    raw = raw.split("-")[0]
                v = None if raw in ("-", "–", "—") else fix_value(c, raw)
                cols.setdefault(c, []).append(v)
            i += k + 1
        sizes = {c: v for c, v in cols.items() if any(x is not None for x in v)}
        if names and len(sizes) >= 2 and (best is None or len(names) * len(sizes) > len(best[0]) * len(best[1])):
            best = (names, sizes)
    return best


_WAIST_RANGE_HEADER = re.compile(r"(?i)\bSIZE\s+WAIST\s+THIGH\s+HEM\s+\(f\)RISE\s+\(b\)RISE\s+LENGTH\s+")
_WAIST_RANGE_ROW = re.compile(
    rf"(\d{{1,2}})\s+({NUM_CELL})-({NUM_CELL})\s+" + r"\s+".join([rf"({NUM_CELL})"] * 5) + r"(?=\s|$)")


def repair_waist_range_table(st: dict, body: str, guide: str, options: list[str]) -> dict:
    # 허리 범위의 끝값 때문에 다음 칸과 호수가 밀린 저장 표만 바꾼다.
    # 설명과 가이드의 표 전체가 같고 구매 옵션으로 호수도 확인될 때만 쓴다.
    if set(st) != {"waist", "thigh", "hem", "length", "_names"} or not guide:
        return st

    def read(text):
        found = []
        text = " ".join(text.split())
        for header in _WAIST_RANGE_HEADER.finditer(text):
            pos = header.end()
            rows = []
            while match := _WAIST_RANGE_ROW.match(text, pos):
                rows.append(match.groups())
                pos = match.end() + 1
            if rows and rows not in found:
                found.append(rows)
        return found[0] if len(found) == 1 else []

    rows = read(body)
    if len(rows) != 2 or rows != read(guide):
        return st
    names = [row[0] for row in rows]
    if len(set(names)) != 2 or set(options) != set(names):
        return st
    (_, _, _, thigh, hem, front, _, _), (_, lo2, hi2, thigh2, hem2, _, _, length2) = rows
    if st != {"_names": [names[0], lo2], "waist": [float(thigh), float(hi2)],
              "thigh": [float(hem), float(thigh2)], "hem": [float(front), float(hem2)],
              "length": [float(names[1]), float(length2)]}:
        return st
    spans = [[float(row[1]), float(row[2])] for row in rows]
    if not all(20 <= lo < hi <= 80 for lo, hi in spans):
        return st
    axes = ("허벅지", "밑단", "밑위", "뒤밑위", "총장")
    values = {axis: [float(row[i]) for row in rows] for i, axis in enumerate(axes, 3)}
    if any(fix_value(axis, str(v)) != v for axis, vs in values.items() for v in vs):
        return st
    return {"_names": names, "_ranges": {"허리": spans}, **values}


def drop_inches(st: dict[str, list]) -> dict[str, list]:
    """cm 과 inch 를 나란히 적은 표 — 「가슴 [59.0, 23.2]」는 두 사이즈가 아니라 한 값의 두 단위다
    (59.0 / 23.2 = 2.54). far-from-what 51개 표가 전부 이 꼴이었다(2026-09-04)."""
    def num(x):
        try:
            return float(str(x).replace(",", "."))
        except (TypeError, ValueError):
            return None

    out = {}
    names = [str(x) if x is not None else "" for x in (st.get("_names") or [])]
    for k, v in st.items():
        if k == "_names" or not isinstance(v, list) or len(v) < 2:
            out[k] = v
            continue
        # 브라우저가 거둔 표는 값이 문자열이다(「61」) — 숫자로 못 읽는 칸은 그냥 남긴다
        ns = [num(x) for x in v]
        inch = {j for i, a in enumerate(ns) for j, b in enumerate(ns)
                if i != j and a and b and abs(a / b - 2.54) < 0.04}
        if inch and len(v) == len(names) and blank_stray_numbers(names) == names:
            # 사이즈 이름에 맞춰 선 칸은 비워 둔다(밑위 S·M·L·XL 「13·32·33·34」).
            # 깨진 숫자 이름은 칸의 근거로 쓰지 않는다(aieul 「48·6·5」).
            out[k] = [None if j in inch else x for j, x in enumerate(v)]
        else:
            out[k] = [x for j, x in enumerate(v) if j not in inch] if inch else v
    return out


_INCH_BODY = re.compile(r"(?i)\b(?:waist|hips?|chest|bust|허리|힙|엉덩이|가슴)\s*[:：]?\s*\d{2}(?:[.,]\d)?\s*(?:inch(?:es)?|in\b|인치)")
# 모델 몸 치수 줄 — 옷 표가 아니다. 위 _INCH_BODY 는 「숫자 바로 뒤 inch」만 잡아서 이런 꼴이 그대로 읽혔다
# (창고 전수 2026-10-01, 칸 밀림 조사):
#   till-i-die  「가슴 28 허리 23 엉덩이 34 (Inch)」        → 가슴 28 · 허리 23 · 엉덩이 34 (진짜 가슴너비 51 은 같은 라벨이라 밀려남)
#   lartisan    「177cm Bust 78cm Waist 58cm Hip 89cm_S Size」 → 니트에 허리 58
#   known-better 「HEIGHT 168 cm / BUST 81cm / WAIST 58cm / HIP 83cm」(한 줄에 하나씩) → 가슴 81 · 허리 58 · 엉덩이 83
# 줄 하나: 몸 낱말(가슴·허리·엉덩이·bust·waist·hip) 둘 이상에 수가 붙고, 키(1[4-9]x) 나 inch 가 같은 줄에 있고,
#   옷에만 있는 낱말(어깨·총장·소매·밑위·허벅지·밑단·너비·단면 …)이 없을 때.
# 여러 줄: 키 줄(OCR 이 「nIGHT179」로 흘린 것 포함) 위 네 줄 · 아래 열 줄 안에서, 옷 낱말 없이 몸 둘레로만
#   나올 값이나 인치 표시가 붙은 몸 낱말 줄(_mb_bodyish)이 서로 다른 몸 낱말로 둘 이상일 때.
# 둘 다 그 줄을 지우고 읽는다 — 뒤에서 값만 빼면(drop_model_body) 진짜 가슴 칸이 이미 밀려 있다.
_MB_PAIR = re.compile(r"(?i)(?<![가-힣A-Za-z])(bust|chest|waist|hips?|가슴|허리|엉덩이|힙)\s*[:：\-]?\s*(\d{2,3}(?:\.\d)?)")
_MB_GARMENT = re.compile(r"(?i)어깨|총장|총기장|기장|소매|밑위|허벅지|밑단|암홀|너비|단면|length|shoulder|sleeve|rise|thigh|hem|armhole|width")
_MB_HEIGHT = re.compile(r"(?i)(?:height|ight|키|신장)\s*[:：\-]?\s*1[4-9]\d|(?<![\d.])1[4-9]\d(?:\.\d)?\s*cm"
                        # OCR 이 뭉갠 키 줄 — 「키버티아 175」 · 「7| HEIGHT 75」(175 의 1 이 빠짐) · 「. | 172」 · 「2 7| 169」
                        # (margarin-fingers 3252 · 4208 · 2516 · 2519, 2026-10-02). 몸 낱말 줄이 둘 넘게 곁에 있을 때만 쓰인다.
                        r"|키[^\d\n]{1,4}1[4-9]\d|\bheight\s+[4-9]\d\b|^\W{0,4}(?:[\w|]{1,2}\W{1,3}){0,2}1[5-8]\d(?:\.\d)?\W*$")
_MB_INCH = re.compile(r"(?i)inch|인치")
# 모델 칸 머리줄(「MODEL SIZE (CM)」 「모델 정보」 「MODEL : 168cm」)도 키 줄처럼 닻이 된다. margarin-fingers 4517 캉캉 스커트는
# 키 줄이 「키 HEIGHT 71」(171 의 1 을 OCR 이 흘림)로 읽혀 _MB_HEIGHT 가 못 잡았고, 둘째 모델은 키 줄이 아예 없었다 —
# 그래서 「허리 WAIST 53 · 가슴 BUST 79 …」 다섯 줄이 남아 스커트에 「허리 53 · 가슴 79」가 섰다(코덱스 감사 023 11번,
# 2026-10-02). 닻 곁에서도 지우는 것은 _mb_bodyish 줄(옷 낱말 없이 몸 둘레로만 나올 값)뿐이라 진짜 표 줄은 안 걸린다.
# 머리줄만 닻이다 — 줄 첫머리가 「MODEL / 모델」이고 뒤가 「SIZE · INFO · 정보 · 착용 · : · (」이거나 비었을 때. 안내 문장
# 「* 사이즈는 측정 방법과 모델 착용 사이즈 / 개체 … 차이가 있을 수 있습니다」(plac 14562 · 13140)를 닻으로 삼았더니 바로 위의
# 진짜 표 줄 「허리 347 367 387」(34.7 …) 「엉덩이 475 …」가 지워졌다(창고 대조 2026-10-02). 「…니다」로 끝나는 문장도 뺀다.
_MB_MODEL_HEAD = re.compile(r"(?i)^\W*(?:model|모델)\s*(?:size|사이즈|info|information|정보|착용|spec|[:：(]|$)(?!.*니다)")


def _mb_bodyish(ln: str) -> bool:
    """키 줄 곁의 부스러기 섞인 몸 치수 줄 — 「가슴 8457 82.5」 「허리 WAIST 61」(margarin-fingers 3433).
    옷 낱말이 없고, 몸 둘레로만 나올 값(가슴 · 엉덩이 70 넘게 · 허리 52 넘게)이나 인치로만 나올 값이 붙어 있을 때만.
    옷 단면은 그 사이에 있으니 바로 아래 붙은 진짜 표(「허리 35 엉덩이 50」)는 걸리지 않는다."""
    if _MB_GARMENT.search(ln) or not _MB_PAIR.search(ln):
        return False
    # 인치 표시(「BUST 27”」 「Waist 23 inch」)가 붙은 몸 낱말 줄은 값 크기와 상관없이 몸 치수다
    if _MB_INCH.search(ln) or re.search(r"\d\s*[\"”]", ln):
        return True
    for w, v in _MB_PAIR.findall(ln):
        x = float(v)
        waist = w.lower().startswith(("wa", "허"))
        if (waist and x >= 52) or (not waist and x >= 70):
            return True
        # 인치 표시 없이 적은 인치 몸 치수 — lartisan 4039 「HEIGHT 177 / WAIST23 ~ / HIPS 35」. 옷 단면으로는
        # 어른 옷에 거의 없는 작은 값(허리 30 · 엉덩이 40 · 가슴 38 이하)이라, 키 줄 곁에서만 몸 치수로 본다.
        if (waist and x <= 30) or (w.lower().startswith(("hip", "엉", "힙")) and x <= 40) or \
                (w.lower().startswith(("bu", "ch", "가")) and x <= 38):
            return True
    return False


def _mb_pairs_only(ln: str) -> bool:
    """모델 여럿을 나란히 적은 줄 — **같은** 몸 낱말이 두 번 넘게 서고 그 짝 말고는 부스러기뿐(옷 낱말 없음).
    다른 낱말끼리의 짝(「가슴 52 허리 40」)은 진짜 FREE 표 줄일 수 있어 건드리지 않는다."""
    if _MB_GARMENT.search(ln):
        return False
    ws = [w.lower()[:3] for w, _ in _MB_PAIR.findall(ln)]
    if not ws or max(ws.count(w) for w in ws) < 2:
        return False
    rest = re.sub(r"(?i)\b(?:cm|inch|in)\b", " ", _MB_PAIR.sub(" ", ln))
    return not re.search(r"\d{2}", rest) and len(re.findall(r"[A-Za-z가-힣]", rest)) <= 6


def blank_model_lines(text: str) -> str:
    if not text:
        return text or ""
    lines = text.splitlines()
    # 그림에서 나란히 적힌 키 두 개와 몸 치수가 한 줄로 읽히기도 한다(라르티잔 3090).
    # 키가 두 개이고 바로 다음 줄에 몸 부위가 되풀이될 때만 그 줄을 가린다.
    paired = set()
    for i, (head, line) in enumerate(zip(lines, lines[1:]), 1):
        if "¢" not in head or len(_MB_HEIGHT.findall(head)) < 2 or _MB_GARMENT.search(line):
            continue
        pairs = _MB_PAIR.findall(line)
        labels = {w.lower().rstrip("s") for w, _ in pairs}
        if 2 <= len(labels) < len(pairs) and len(pairs) >= 4:
            paired.update((i - 1, i))
    if paired:
        text = "\n".join("" if i in paired else line for i, line in enumerate(lines))
        # 같은 원문의 「SIZE FREE / SHOULDER CHEST LENGTH / 49CM 50.5CM 55CM」는
        # 호수가 두 줄 앞에 있다. 값 줄 앞으로 옮겨 기존 행렬 해석기가 읽게 한다.
        text = re.sub(
            rf"(?im)^([ \t]*SIZE[ \t]+FREE[ \t]*\n[ \t]*SHOULDER[ \t]+CHEST[ \t]+LENGTH[ \t]*\n)"
            rf"([ \t]*{NUM}CM[ \t]+{NUM}CM[ \t]+{NUM}CM[ \t]*)$",
            r"\1FREE \2", text)
    text = blank_model_runs(text)
    lines = text.splitlines()
    gone = set()
    for i, ln in enumerate(lines):
        if _MB_GARMENT.search(ln):
            continue
        words = {w.lower()[:3] for w, _ in _MB_PAIR.findall(ln)}
        if len(words) >= 2 and (_MB_HEIGHT.search(ln) or _MB_INCH.search(ln)):
            gone.add(i)
        elif (_MB_HEIGHT.search(ln) or _MB_MODEL_HEAD.search(ln)) and len(words) <= 1:
            # 둘째 모델이 키 줄을 OCR 이 뭉갠 채 여덟 줄쯤 아래에 오기도 한다(margarin-fingers 4639) — 아래로는 열 줄까지.
            near = [j for j in range(max(0, i - 4), min(len(lines), i + 11))
                    if j != i and _mb_bodyish(lines[j])]
            if len({_MB_PAIR.search(lines[j]).group(1).lower()[:3] for j in near}) >= 2:
                gone.update(near)
                if words:
                    gone.add(i)
                # 모델 덩어리로 확인된 곳에서는 값이 작아도(인치 표시 없는 「WAIST 23 = WAIST 23」) 모델을 나란히 적은
                # 줄도 지운다 — grove 4124(양말)의 둘째 모델 줄이 허리 23 으로 남아 잡화에 실측이 섰다(2026-10-01).
                for j in range(max(0, i - 4), min(len(lines), i + 11)):
                    if j not in gone and _mb_pairs_only(lines[j]):
                        gone.add(j)
    # 「MODEL SIZE (CM)」 · 「모델 사이즈」 머리말 바로 아래의 몸 낱말 줄은 모델 몸이다 — 키 줄을 OCR 이 「7| HEIGHT 75」 ·
    # 「키버티아 175」 · 「2 7| 169」로 뭉개면 위 갈래(키 줄 곁)가 못 잡아, margarin-fingers 스커트 · 블라우스 38벌에
    # 「가슴 81 · 허리 66」 같은 모델 치수가 실측으로 섰다(2519 · 2516 · 3858 · 4208 · 3252 …, 2026-10-02 lowcov 갈래).
    # 머리말 뒤 열네 줄 안(모델 둘을 잇달아 적는다 — 3992), 옷 낱말 · 사이즈 표 머리말이 나오기 전까지만 지운다.
    for i, ln in enumerate(lines):
        if not _MB_HEAD.search(ln):
            continue
        for j in range(i + 1, min(len(lines), i + 15)):
            lj = lines[j]
            if _MB_GARMENT.search(lj) or _MB_TABLE_HEAD.search(lj) or _MB_SIZE_ROW.match(lj):
                break
            # 낱말 하나에 값이 여럿(「Chest 108 113 118」 · 「Hip 94 94」)이면 사이즈별 옷 표 줄이다 — 지우지 않는다(tibaeg 1701).
            ws = [w.lower()[:3] for w, _ in _MB_PAIR.findall(lj)]
            if len(set(ws)) == 1 and len(re.findall(r"\d{2,3}(?:\.\d)?", lj)) >= 2:
                continue
            if _MB_PAIR.search(lj) or _MB_BODY_TYPO.search(lj):
                gone.add(j)
    # 어두운 띠 판독(ocr_dark_bands)이 같은 몸 치수 줄을 글 맨 앞에 한 번 더 싣는다 — 「4 가슴8057 76」(4797). 지운 줄과
    # 몸 낱말 · 값 짝이 똑같은 줄은 어디 있든 함께 지운다.
    # 값이 낱말마다 하나인 줄끼리만 맞춘다 — 「Chest 108 113 118」 같은 사이즈별 줄은 옮겨 지우지 않는다(tibaeg 1701).
    def _one_each(ln: str) -> bool:
        return bool(_MB_PAIR.search(ln)) and len(re.findall(r"\d{2,3}(?:\.\d)?", ln)) == len(_MB_PAIR.findall(ln))
    sigs = {tuple(sorted(_MB_PAIR.findall(lines[j]))) for j in gone if _one_each(lines[j])}
    if sigs:
        for j, lj in enumerate(lines):
            if j not in gone and not _MB_GARMENT.search(lj) and _one_each(lj) \
                    and tuple(sorted(_MB_PAIR.findall(lj))) in sigs:
                gone.add(j)
    if not gone:
        return text
    return "\n".join("" if i in gone else ln for i, ln in enumerate(lines))


# 「가즘 81」(2574) — 몸 낱말의 OCR 오자. 모델 머리말 아래에서만 본다.
_MB_BODY_TYPO = re.compile(r"(?:가즘|가숨|가승|허라|엉덩0)\s*\d{2,3}")
# 사이즈 이름으로 시작하는 줄(「S BUST 46cm」 — drawfit 2794)은 옷 표다. 거기서 멈춘다.
_MB_SIZE_ROW = re.compile(r"(?i)^\W*(?:XXS|XS|S|M|L|XL|XXL|2XL|FREE|F|ONE\s?SIZE)\b(?!\s*[:：])")
_MB_HEAD = re.compile(r"(?i)model\s*size|모델\s*사이즈|모델\s*정보|model\s*info")
_MB_TABLE_HEAD = re.compile(r"(?i)^\W*(?:size|사이즈|실측)(?!\s*\(?\s*cm\s*\)?\s*$)\b|단위|단면")


_FULLWIDTH = {c: c - 0xFEE0 for c in range(0xFF10, 0xFF5B) if chr(c - 0xFEE0).isalnum()}


def from_ocr(text: str) -> tuple[list[str] | None, dict[str, list[float]]]:
    # 전각 영숫자(「Ｌ」 · 「１」)를 반각으로 바꾼 글도 읽어 **값이 더 많이 나온 쪽**을 쓴다 — 알리스 표의 「Ｌ」 한 글자
    # 때문에 L · XL 줄이 통째로 빠졌다(조사 2026-09-29). tesseract 가 전각을 자주 내서 바꾸기만 하면 1,003벌이 늘고
    # 55벌이 줄었다(전후 대조) — 둘 다 읽어 고른다. NFKC 는 한글 자모 · ㎝ · ① 까지 바꿔 쓰지 않는다.
    # 인치로 적은 몸 치수(「Waist 25.5inch」 「HIP 34.4 inch」)는 모델 정보다 — 옷 치수로 읽혀 허리 · 엉덩이 한 칸짜리
    # 가짜 실측이 373벌 섰다(beyond-closet 223 · till-i-die 122 …, 조사 2026-09-29). 읽기 전에 지운다. 옷 표가 인치여도
    # cm 로 읽으면 틀린 값이라 잃을 것이 없다.
    text = _INCH_BODY.sub(" ", blank_model_lines(text or ""))
    half = text.translate(_FULLWIDTH)
    if half == text:
        return _from_ocr_one(text)
    a, b = _from_ocr_one(text), _from_ocr_one(half)
    filled = lambda r: sum(1 for vs in r[1].values() for v in (vs or []) if v is not None)
    return b if filled(b) >= filled(a) else a


def _width(cols: dict) -> int:
    return max((len(v) for v in cols.values() if isinstance(v, list)), default=0)


def _filled(cols: dict) -> int:
    return sum(1 for v in cols.values() if isinstance(v, list) for x in v if x is not None)


def _widen_single(text: str, names, cols):
    """한 칸짜리 결과를 다시 읽어 사이즈를 더 얻는다(ROW_GAP · parse_name_first_bare 주석).

    엄격한 읽기는 값 줄이 아닌 줄을 만나면 표가 끝난 것으로 보고, 머리줄 없는 「이름 + 라벨 값」 줄은
    parse_rows 가 라벨마다 첫 값만 가져간다. 그래서 사이즈가 넷인 옷이 첫 줄 하나로 섰다(판매중 OCR 표
    2,647벌 · saintpain · steady-everywear · noirer …, 2026-10-07). 두 칸 넘게 읽던 표는 손대지 않는다 —
    이 갈래는 엄격한 읽기가 **한 칸만** 낸 상품에서만 돈다.

    후보는 둘이다: 같은 차례(_from_ocr)를 건너뛰기를 켜고 다시 돈 것, 머리 없는 「이름 + 라벨 값」 줄.
    받는 조건(두 칸 넘게 · 라벨 둘 넘게 · 채운 값이 원래보다 많을 것)에 더해 원래 한 칸과의 관계를 본다:
      · 원래 한 칸이 새 표의 **한 줄**과 겹치는 라벨에서 다 맞으면(1cm 안) 같은 표를 더 읽은 것이다 —
        다만 원래 라벨을 하나라도 잃으면 안 받는다. 칸이 밀린 읽기일 수 있다(kirsh 11530 은 「005 44 = 40.5 81」의
        빈칸 「=」를 지운 후보가 총장 44 를 어깨로 옮겼다 · 2026-10-07 대조).
      · 한 줄과는 안 맞는데 값마다 새 표의 그 라벨 칸 어딘가에 있으면 원래가 여러 줄에서 첫 값을 주워 온 것이다
        (parse_rows — gongdreen 712 「S | 종장 83 … 밑단 45 / M | … 허리 38.3 …」). 새 표를 받는다.
      · 둘 다 아니면 새 표가 원래보다 라벨이 **많을** 때만 받는다(원래 한 칸이 엉뚱한 줄을 읽은 경우 —
        noirer 2317 「소매길이 48 · 가슴 50」은 사이즈 이름 48 · 50 을 값으로 읽은 것이다). 라벨 수가 같으면
        원래를 둔다 — cayl 1586 은 모르는 칸(몸통단면)이 낀 둘째 표를 건너뛰며 읽어 몸통단면 54.5 가 소매길이로
        붙었다(원래 「종기장 75 · 팔기장 89」가 맞다).
    """
    cands = []
    g = _from_ocr(text, ROW_GAP)
    if g and g[1]:
        cands.append(g)
    nb = parse_name_first_bare(text)
    if nb:
        cands.append((nb[0], clean_ocr(nb[1])))
    best = None
    for n2, c2 in cands:
        if _width(c2) < 2 or len(c2) < 2 or _filled(c2) <= _filled(cols):
            continue
        if n2 and len(n2) != _width(c2):
            continue
        one = {c: cols[c][0] for c in cols if c in c2 and cols[c] and isinstance(cols[c][0], (int, float))}
        same_row = bool(one) and any(all(r < len(c2[c]) and isinstance(c2[c][r], (int, float)) and abs(c2[c][r] - v) <= 1
                                         for c, v in one.items())
                                     for r in range(_width(c2)))
        mixed = bool(one) and all(any(isinstance(x, (int, float)) and abs(x - v) <= 0.05 for x in c2[c])
                                  for c, v in one.items())
        if same_row:
            if not set(cols) <= set(c2):
                continue
        elif not mixed and len(c2) <= len(cols):
            continue
        key = (_width(c2), _filled(c2))
        if best is None or key > best[0]:
            best = (key, n2, c2)
    return (best[1], best[2]) if best else (names, cols)


def clean_ocr_prefix(text: str) -> tuple[list[str], dict] | None:
    """앞머리의 완전한 영문 표만 따로 읽는다. 뒤의 손상된 중복 표가 덮지 않게 한다."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines or not re.fullmatch(r"(?:\(?Length\)\s+)(?:\(?Shoulder\)\s+)?"
                                    r"\(?Chest Half\)\s+\(?Sleeve\)", lines[0], re.I):
        return None
    labels = [canon_label(x) for x in re.findall(r"(?:Length|Shoulder|Chest Half|Sleeve)\)", lines[0], re.I)]
    prefix = [lines[0]]
    for line in lines[1:]:
        cells = line.split()
        if len(cells) != len(labels) + 1 or not re.fullmatch(SIZE_NAME, cells[0], re.I):
            break
        if not all(re.fullmatch(NUM_CELL, v) for v in cells[1:]):
            return None
        prefix.append(line)
    return parse_matrix(prefix) if len(prefix) >= 3 else None


def _from_ocr_one(text: str) -> tuple[list[str] | None, dict[str, list[float]]]:
    names, cols = _from_ocr(text)
    prefix = clean_ocr_prefix(text)
    if prefix:
        # OCR 의 5·8은 다른 글자 사이즈와 함께 있을 때만 S로 맞춰 견준다.
        norm = lambda ns: [_OCR_SIZE.get(n, n) for n in ns] if ns and any(n in ("M", "L", "XL") for n in ns) else ns
        if (set(cols) <= set(prefix[1]) and _width(cols) == _width(prefix[1])
                and norm(names) == norm(prefix[0]) and _filled(prefix[1]) >= _filled(cols)):
            names, cols = norm(prefix[0]), prefix[1]
    if not cols:
        # 하나도 못 얻었을 때만 — 머리줄의 칸 번호 표식을 떼고 한 번 더(strip_header_markers 주석)
        stripped = strip_header_markers(text)
        if stripped is not text:
            n2, c2 = _from_ocr(stripped)
            if c2:
                names, cols = n2, c2
    if cols and _width(cols) == 1:
        names, cols = _widen_single(text, names, cols)
    if cols and not names:
        names = names_line(text, column_count(cols))
    return names, drop_model_body(text, cols)


# 사이즈 이름만 늘어선 줄 — 「XS S M (cm)」 「SIZE | S M L」. 값은 읽었는데 이름을 잃은 표에 붙인다(bmuette, 코덱스 012).
# 글자 이름만 받는다 — 숫자 이름(「1 2 3」)은 값 줄과 구별이 안 된다. 칸 수가 맞는 서로 다른 이름 줄이 둘 이상이면 안 붙인다.
_NL_TOK = r"(?:XXS|XS|S|M|L|XL|XXL|XXXL|2XL|3XL|FREE|OS)"
_NL_ROW = re.compile(rf"^\s*(?:size\s*[|:]?\s*)?({_NL_TOK}(?:\s+{_NL_TOK})+)\s*(?:\(\s*(?:cm|00|inch)\s*\))?\s*$", re.I)


def names_line(text: str, n: int) -> list[str] | None:
    if n < 2:
        return None
    found = set()
    for ln in (text or "").splitlines():
        m = _NL_ROW.match(ln.strip())
        if m:
            toks = tuple(t.upper() for t in m.group(1).split())
            if len(toks) == n and len(set(toks)) == n:
                found.add(toks)
    return list(next(iter(found))) if len(found) == 1 else None


# 「LENGTH : 66CM LENGTH : 68CM LENGTH : 71CM」 — 항목 이름이 칸마다 되풀이되는 표(포스센스티브 28벌).
# 느슨한 갈래들이 이 꼴을 읽으면 칸이 밀린다: 첫 칸의 LENGTH 가 「LENGIA - O0OCM」로 깨진 표에서
# 2사이즈 총장 65 와 1사이즈 가슴 58 이 한 벌 값으로 섞였다(2026-09-24 OCR 전수). 이 꼴은 칸 경계를
# **항목 이름으로 셀 수 있다** — 깨진 이름도 한 칸이다. 값이 깨진 칸이 있는 줄은 그 항목만 버리고,
# 칸 수가 다른 줄도 버린다(어느 칸이 빠졌는지 모른다). 이 꼴이 보이면 다른 갈래로 넘기지 않는다.
_LV_CELL = re.compile(r"([A-Za-z][A-Za-z ]{1,18}?|[가-힣]{1,6})\s*[:\-=]\s*([0-9OoIl.,]{1,6})\s*cm", re.I)
_LV_WORDS = {"length": "총장", "total length": "총장", "chest": "가슴", "shoulder": "어깨", "sleeve length": "소매길이",
             "sleeve": "소매길이", "waist": "허리", "hip": "엉덩이", "thigh": "허벅지", "rise": "밑위", "hem": "밑단"}


# 모델 몸 치수의 말 — 「HEIGHT: 174cm HEIGHT: 184cm / WAIST : 58cm WAIST : 71cm」(crump 두 모델). 비슷한 말
# 맞추기가 HEIGHT 를 THIGH 로 읽어 허벅지 174 가 됐다(전후 전수). 이 말이 든 줄과 그 곁 줄은 모델 묶음이다.
_LV_BODY = re.compile(r"(?i)height|weight|bust|shoes?|model|키|몸무게|신장|체중|모델")


def _lv_label(raw: str) -> str | None:
    import difflib
    w = re.sub(r"\s+", " ", raw.strip().lower())
    if _LV_BODY.search(w):
        return None
    c = canon_label(w)
    if c:
        return c
    m = difflib.get_close_matches(w, list(_LV_WORDS), n=1, cutoff=0.8)
    return _LV_WORDS[m[0]] if m else None


def parse_label_colon_rows(text: str) -> tuple[bool, list[str] | None, dict[str, list[float]]]:
    """(이 꼴인가, 사이즈 이름, 칸). 이 꼴이 아니면 (False, None, {})."""
    lines = (text or "").splitlines()
    body_at = {i for i, ln in enumerate(lines) if _LV_BODY.search(ln)}
    rows = []
    for i, ln in enumerate(lines):
        cells = _LV_CELL.findall(ln)
        if len(cells) < 2:
            continue
        if {i - 1, i, i + 1} & body_at:
            continue                       # 모델 묶음(키·몸무게 줄과 그 곁)
        rows.append(cells)
    if len(rows) < 2:
        return False, None, {}             # 이 꼴이 아니다 — 다른 갈래(모델 치수 걷기가 있다)에 맡긴다
    n = collections.Counter(len(r) for r in rows).most_common(1)[0][0]
    out: dict[str, list[float]] = {}
    for cells in rows:
        if len(cells) != n:
            continue                       # 칸 수가 다르다 — 어느 칸이 빠졌는지 모른다
        labs = [_lv_label(a) for a, _ in cells]
        lab = collections.Counter(x for x in labs if x).most_common(1)
        if not lab or lab[0][1] * 2 < n or lab[0][0] in out:
            continue
        vals = []
        for _, v in cells:
            v = v.replace(",", ".")
            vals.append(float(v) if re.fullmatch(r"\d{1,3}(?:\.\d)?", v) else None)
        if any(x is None for x in vals):
            continue                       # 깨진 칸이 있다 — 이 항목은 통째로 버린다(칸을 밀지 않는다)
        out[lab[0][0]] = vals
    m = re.search(r"(?im)^.*?((?:\b\w{1,3}\s*size\b\s*){2,})", text or "")
    names = None
    if m:
        got = [g.upper() for g in re.findall(r"(?i)\b(\w{1,3})\s*size\b", m.group(1))]
        # 머리줄 이름도 OCR 이 틀린다 — 옵션이 1·2 인 바지의 머리가 「4 SIZE 9 SIZE」로 읽혔다(포스센스티브).
        # 이어지는 숫자(0·1·2)이거나 표준 이름일 때만 받는다. 아니면 비워 두고 옵션에서 채우게 한다.
        digits = all(g.isdigit() for g in got)
        seq = digits and [int(g) for g in got] == list(range(int(got[0]), int(got[0]) + len(got)))
        std = all(g in {"XS", "S", "M", "L", "XL", "XXL", "F", "FREE", "OS"} for g in got)
        if len(got) == n and (seq or std):
            names = got
    return True, names, out


# 「1사이즈 (단면)가슴-62CM 어깨-55CM 기장-64CM 소매장-63CM」 — 한 줄이 한 사이즈이고 줄 안에 「항목-값」이
# 이어지는 표(포스센스티브 설명글 8벌). 사이즈 이름이 제 줄에 따로 서고 값이 다음 줄에 오기도 한다.
# parse_label_colon_rows 는 줄마다 **같은 항목**이 되풀이되는 꼴이라 이 줄을 버리고, 그 꼴로 판정된 뒤에는
# 다른 갈래로 넘기지 않아 이 표가 통째로 빠졌다. 줄 첫머리의 사이즈 이름, 알아보는 항목 둘 이상,
# **모든 줄의 항목 차례가 같을 것**, 줄 둘 이상 — 이 넷이 다 맞을 때만 받는다.
_SR_HEAD = re.compile(r"^\s*(\d{1,3}|XXS|XS|S|M|L|XL|XXL|XXXL|FREE|F)\s*(?:사이즈|size\b)\s*(?:\(\s*(?:단면|cm)\s*\))?\s*(.*)$", re.I)
_SR_BREAK = re.compile(r"(?<![\w.])(?=(?:\d{1,3}|XXS|XS|S|M|L|XL|XXL|XXXL|FREE|F)\s*(?:사이즈|size\b)\s*[가-힣(])", re.I)
# 구분자 없이 「밑단 48cm」로 적힌 칸도 같은 줄에 섞인다(포스센스티브 버뮤다). 한글 항목만 구분자를 뺄 수 있다.
_SR_CELL = re.compile(r"([가-힣]{1,6}\s*(?:[:\-=：]\s*)?|[A-Za-z][A-Za-z ]{1,18}?\s*[:\-=：]\s*)(\d{1,3}(?:\.\d)?)(?![\d.])\s*(?:cm)?", re.I)


def parse_size_rows(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    lines = [ln.strip() for ln in _SR_BREAK.sub("\n", text or "").splitlines()]
    def read_cells(rest: str) -> list[tuple[str, str]]:
        cells, end = [], 0
        for m in _SR_CELL.finditer(rest):
            if re.search(r"[가-힣A-Za-z0-9]", rest[end:m.start()]):
                break
            cells.append(m.groups())
            end = m.end()
        return cells
    rows = []                              # (이름, [(라벨, 값)])
    i = 0
    while i < len(lines):
        m = _SR_HEAD.match(lines[i])
        if not m:
            i += 1
            continue
        rest = m.group(2)
        cells = read_cells(rest)
        if len(cells) < 2 and i + 1 < len(lines) and not _SR_HEAD.match(lines[i + 1]):
            nxt = lines[i + 1]
            if not _LV_BODY.search(nxt):
                cells = read_cells(nxt)
                if len(cells) >= 2:
                    i += 1
        i += 1
        if len(cells) < 2:
            continue
        labs = [_lv_label(re.sub(r"[:\-=：\s]+$", "", a)) for a, _ in cells]
        known = [x for x in labs if x]
        if len(known) < 2 or len(set(known)) != len(known):
            continue                       # 아는 항목이 모자라거나 같은 항목이 둘
        row = (m.group(1).upper(), list(zip(labs, (float(v) for _, v in cells))))
        if row not in rows:                # 설명글과 상세글에 같은 표가 두 번 온다 — 똑같은 줄은 접는다
            rows.append(row)
    if len(rows) < 2:
        return None
    order = [lab for lab, _ in rows[0][1]]
    if any(len(r) != len(order) or any(lab is not None and lab != order[j] for j, (lab, _) in enumerate(r)) for _, r in rows):
        return None                        # 줄마다 항목이 다르다 — 어느 칸이 어디인지 모른다
    names = [nm for nm, _ in rows]
    if len(set(names)) != len(names):
        return None                        # 같은 사이즈에 값이 둘 — 어느 쪽이 맞는지 모른다
    digits = all(n.isdigit() for n in names)
    seq = digits and [int(n) for n in names] == list(range(int(names[0]), int(names[0]) + len(names)))
    std = not digits
    # 모르는 라벨의 칸은 비운다 — 오타를 다른 행의 라벨로 추정하지 않는다.
    cols = {lab: [r[j][1] if r[j][0] == lab else None for _, r in rows] for j, lab in enumerate(order) if lab}
    return (names if seq or std else None), cols


# 「SIZE(cm)」 머리 아래 한 줄에 한 사이즈 — 이름이 맨 앞, 뒤로 「라벨 값」이 늘어선다(ava-molli, 코덱스 012):
#     SIZE(cm)
#     S 총장(좌/우) 70/77 허리둘레 74 힙둘레 101 밑단둘레 113 AWE 18 안감길이 57
#     M 총장(좌/우) 70/78 허리둘레 74 …
#     MODEL SIZE(cm)        ← 여기서 멈춘다(모델 몸 치수)
# parse_size_rows 는 「S 사이즈」처럼 이름 뒤 낱말과 값 뒤 「cm」를 요구해서 이 꼴을 못 읽었다. 머리줄을 요구해 좁힌다.
# 「70/77」처럼 한 칸에 값이 둘인 라벨(좌/우)과 모르는 라벨(OCR 이 깬 AWE)은 뺀다. 줄마다 공통인 라벨만 쓴다.
_NF_HEAD = re.compile(r"^\s*(?:SIZE|사이즈)\s*[\(（]\s*cm\s*[\)）]\s*$", re.I)
_NF_ROW = re.compile(r"^\s*(XXS|XS|S|M|L|XL|XXL|2XL|3XL|FREE|F|STANDARD|LONG|SHORT|REGULAR|\d{1,3})\s+(.+)$", re.I)
# 라벨 뒤 괄호(「총장(3)」 도식 번호 · 「(좌/우)」)는 닫는 괄호가 깨져도(「가슴(0 53」) 건너뛴다. 값 뒤 「/」는 칸
# 나눔이라 받되(「51/ 어깨」 — o-oi), 「70/77」처럼 수가 이어지면 한 칸에 값이 둘이라 뺀다.
_NF_PAIR = re.compile(r"([가-힣A-Za-z]{1,8})(?:\s*\([^)\s]{0,10}\)?)?\s*[:：]?\s*(\d{1,3}(?:\.\d{1,2})?)(?![\d.]|\s*/\s*\d)")


_NF_FB = re.compile(r"([가-힣A-Za-z]{1,8})\s*\(\s*앞\s*/\s*뒤\s*\)\s*[:：]?\s*(\d{1,3}(?:\.\d{1,2})?)\s*/\s*(\d{1,3}(?:\.\d{1,2})?)")
_NF_ONE = {"FREE", "F"}


def _nf_cells(rest: str) -> dict[str, str]:
    cells: dict[str, str] = {}
    # 「총장(앞/뒤) 77/83」 · 「밑위(앞/뒤) 24.5/38」 — 한 칸에 앞 · 뒤 두 값. 밑위는 뒤밑위 칸이 따로 있어 둘 다
    # 받고, 나머지는 앞 값만 쓴다(총장 칸은 하나다). 코덱스 013 · ava-molli.
    for m in _NF_FB.finditer(rest):
        c = canon_label(m.group(1))
        if c and c not in cells:
            cells[c] = m.group(2)
            if c == "밑위":
                cells.setdefault("뒤밑위", m.group(3))
    rest = _NF_FB.sub(" ", rest)
    for lab, v in _NF_PAIR.findall(rest):
        c = canon_label(lab)
        if c and c not in cells:
            cells[c] = v
    return cells


def _nf_positional(rests: list[str]) -> dict[str, list[str]] | None:
    """「 / 」로 칸을 나눈 줄 — 칸 수가 줄마다 같으면 자리로 맞춘다. 한 줄에서 라벨이 깨져도(「ADH(e) 52」)
    다른 줄이 그 자리의 라벨을 알려 준다(o-oi, 코덱스 013). 자리마다 읽힌 라벨이 서로 다르면 그 자리는 버린다."""
    parts = [[c.strip() for c in re.split(r"\s/\s|\s/|/\s", r) if c.strip()] for r in rests]
    n = len(parts[0])
    if n < 2 or any(len(p) != n for p in parts):
        return None
    cols: dict[str, list[str]] = {}
    for j in range(n):
        labs, vals = set(), []
        for p in parts:
            m = re.match(r"([가-힣A-Za-z]{1,8})", p[j])
            c = canon_label(m.group(1)) if m else None
            if c:
                labs.add(c)
            nums = re.findall(r"(?<![\d.])(\d{1,3}(?:\.\d{1,2})?)(?![\d.])", p[j])
            vals.append(nums[-1] if nums else None)
        if len(labs) == 1 and all(v is not None for v in vals):
            c = labs.pop()
            if c not in cols:
                cols[c] = vals
    return cols


def parse_name_first_rows(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    lines = [ln.strip() for ln in (text or "").splitlines()]
    best = None
    for i, ln in enumerate(lines):
        if not _NF_HEAD.match(ln):
            continue
        rows: list[tuple[str, str, dict[str, str]]] = []
        for nxt in lines[i + 1:i + 12]:
            if not nxt:
                continue
            m = _NF_ROW.match(nxt)
            if not m or re.search(r"(?i)model|모델", nxt):
                break
            cells = _nf_cells(m.group(2))
            if len(cells) < 2:
                break
            rows.append((m.group(1).upper(), m.group(2), cells))
        # 한 사이즈뿐인 표는 FREE 일 때만(「FREE 총장(앞/뒤) 77/83 어깨넓이 57 …」) — 다른 이름 하나는 우연히 걸린 줄일 수 있다
        if not rows or (len(rows) < 2 and rows[0][0] not in _NF_ONE) or len({nm for nm, _, _ in rows}) != len(rows):
            continue
        raw = _nf_positional([r for _, r, _ in rows]) if len(rows) >= 2 else None
        if not raw:
            common = [c for c in rows[0][2] if all(c in r for _, _, r in rows)]
            raw = {c: [r[c] for _, _, r in rows] for c in common}
        cols = {c: [fix_value(c, v) for v in vs] for c, vs in raw.items()}
        cols = {c: v for c, v in cols.items() if any(x is not None for x in v)}
        if len(cols) >= 2 and (best is None or len(cols) > len(best[1])):
            best = ([nm for nm, _, _ in rows], cols)
    return best


# 머리줄 없이 한 줄에 한 사이즈 — 이름이 맨 앞, 뒤로 「라벨 값」(parse_name_first_rows 의 머리 없는 꼴):
#     1 총장 74 어깨 51.5 가슴 56.5 소매 59          (steady-everywear 309)
#     M: 어깨 56 가슴 63 소매 25 총장 77              (nonfloor 446)
#     Small - Total length 63cm / Waist 34cm / …     (crank 3579)
# 머리줄을 요구하는 갈래가 못 읽어 parse_rows 가 라벨마다 **첫 값만** 가져갔다 — 네 사이즈 셔츠가 한 칸 표로
# 섰다(2026-10-07). 머리줄이 없으니 잡음을 막는 조건을 둔다: 줄이 둘 넘게 · 줄마다 아는 라벨 둘 넘게 ·
# 이름이 겹치지 않고 오름차순 · 모델 몸 치수 줄이 아닐 것. 라벨은 **둘 넘는 줄 · 절반 넘는 줄**에 나온 것만
# 쓰고 빠진 줄은 비운다(nonfloor 514 「M: S24 63.5 어깨 45 …」의 깨진 총장). _from_ocr_one 이 한 칸짜리
# 결과를 다시 읽을 때만 쓴다.
_NB_ROW = re.compile(r"^\s*(XXS|XS|XXXL|XXL|XL|2XL|3XL|S|M|L|X-?SMALL|SMALL|MEDIUM|XX-?LARGE|X-?LARGE|LARGE|FREE|SIZE\s*\d{1,3}|\d{1,3}(?:\s*SIZE)?)"
                     r"\s*(?:\(\s*[^)]{0,10}\))?\s*[:：|/\-–.]?\s*(?=[가-힣A-Za-z])(.+)$", re.I)


def parse_name_first_bare(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    best = None
    i = 0
    while i < len(lines):
        rows: list[tuple[str, dict[str, str]]] = []
        skipped = 0
        j = i
        while j < len(lines):
            m = _NB_ROW.match(lines[j])
            cells = _nf_cells(m.group(2)) if m and not _LV_BODY.search(lines[j]) else {}
            if len(cells) >= 2:
                nm = re.sub(r"(?i)^SIZE\s*|\s*SIZE$", "", m.group(1)).upper()
                nm = _SPELLED.get(nm.replace(" ", ""), nm)
                previous = next((c for n, c in rows if nm == n), None)
                if previous == cells:
                    j += 1
                    continue              # 같은 OCR 행이 반복돼도 뒤의 사이즈를 읽는다.
                if previous is not None:
                    break
                rows.append((nm, cells))
                skipped = 0
            elif rows:
                skipped += 1
                if skipped > ROW_GAP:
                    break
            else:
                break
            j += 1
        i = j + 1 if not rows else j
        if len(rows) < 2:
            continue
        names = [nm for nm, _ in rows]
        ranks = [_opt_rank(nm) for nm in names]
        if any(r is None for r in ranks) or any(b <= a for a, b in zip(ranks, ranks[1:])):
            continue
        cnt = Counter(c for _, cells in rows for c in cells)
        need = max(2, (len(rows) + 1) // 2)
        labs = [c for c in dict.fromkeys(c for _, cells in rows for c in cells) if cnt[c] >= need]
        cols = {c: [fix_value(c, cells[c]) if c in cells else None for _, cells in rows] for c in labs}
        cols = {c: v for c, v in cols.items() if sum(1 for x in v if x is not None) >= 2}
        if len(cols) >= 2 and (best is None or (len(names), len(cols)) > (len(best[0]), len(best[1]))):
            best = (names, cols)
    return best


# 사이즈마다 글자 번호로 라벨을 늘어놓은 글 — generalidea 가 이 꼴이다(코덱스 014 · 2,198벌):
#     [SIZE] S (55) a. 어깨 37 / b. 소매기장 17 / c. 가슴 45 / … M (66) a. 어깨 39 / b. 소매기장 18 / …
# 크롤러는 첫 사이즈만 잡고(「a. 어깨 37」) 뒤 사이즈를 버렸다. 이름 뒤 괄호(「(55)」 국내 호칭)는 이름에 안 넣는다.
# 값 둘 「d. 밑단 39/67」(밑단 / 트임 밑단)은 앞 값을 쓴다 — 두 번째 값에서 끊기면 그 뒤 라벨이 모두 빠졌다.
_LR_BLOCK = re.compile(r"(?<![A-Za-z0-9.])(XXS|XS|S|M|L|XL|XXL|XXXL|2XL|3XL|FREE|F|\d{1,3})\s*(?:\(\s*\d{2,3}\s*\))?\s+"
                       r"((?:[a-z]\s*[.)]\s*[가-힣A-Za-z ]{1,12}?\s*[:：]?\s*\d{1,3}(?:\.\d{1,2})?(?:\s*/\s*\d{1,3}(?:\.\d{1,2})?(?!\s*[a-z]\s*[.)]))?"
                       r"\s*(?:cm)?\s*/?\s*){2,})", re.I)
_LR_PAIR = re.compile(r"[a-z]\s*[.)]\s*([가-힣A-Za-z ]{1,12}?)\s*[:：]?\s*(\d{1,3}(?:\.\d{1,2})?)", re.I)


def parse_lettered_rows(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    rows: list[tuple[str, dict[str, str]]] = []
    for m in _LR_BLOCK.finditer(text or ""):
        cells: dict[str, str] = {}
        for lab, v in _LR_PAIR.findall(m.group(2)):
            c = canon_label(lab.strip())
            if c and c not in cells:
                cells[c] = v
        if len(cells) >= 2:
            nm = m.group(1).upper()
            if rows and nm == rows[-1][0]:
                continue
            if any(nm == r[0] for r in rows):
                break                          # 같은 표가 한 번 더 찍혔다 — 첫 벌만
            rows.append((nm, cells))
    if len(rows) < 2:
        return None
    common = [c for c in rows[0][1] if all(c in r for _, r in rows)]
    cols = {c: [fix_value(c, r[c]) for _, r in rows] for c in common}
    cols = {c: v for c, v in cols.items() if any(x is not None for x in v)}
    return ([nm for nm, _ in rows], cols) if len(cols) >= 2 else None


# 한 줄에 사이즈 이름과 「라벨 값」이 잇달아 오는 글 — diagonal 이 이 꼴이다(코덱스 015 · 18번):
#     SIZE(cm) small 총장 105 허리단면 34 힙단면 46 … medium 총장 106 허리단면 36 … large 총장 107 …
# 크롤러 표는 small 줄만 잡았다. 이름 뒤 라벨이 셋 이상 · 줄마다 라벨 차례가 같음 · 이름이 겹치지 않음이 다 맞을 때만 받는다.
_IR_NAME = re.compile(r"(?<![A-Za-z0-9가-힣.])(x-?small|small|medium|x-?large|large|xxs|xs|s|m|l|xl|xxl|free)\s+(?=[가-힣A-Za-z])", re.I)
_IR_CANON = {"small": "S", "medium": "M", "large": "L", "xsmall": "XS", "x-small": "XS", "xlarge": "XL", "x-large": "XL"}


def parse_inline_named_rows(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    for seg in re.split(r"\n|\{#title\}", text or ""):
        ms = list(_IR_NAME.finditer(seg))
        if len(ms) < 2:
            continue
        rows: list[tuple[str, list[tuple[str, str]]]] = []
        for i, m in enumerate(ms):
            chunk = seg[m.end():ms[i + 1].start() if i + 1 < len(ms) else len(seg)]
            cells: list[tuple[str, str]] = []
            for lab, v, pos in _label_value_pairs(chunk, prefix=True):
                if (not cells and pos > 0) or any(lab == c for c, _ in cells):
                    break                          # 이름 바로 뒤가 라벨이 아니거나 같은 라벨이 또 — 이 줄 끝
                cells.append((lab, v))
            nm = m.group(1).lower()
            rows.append((_IR_CANON.get(nm, nm.upper()), cells))
        rows = [r for r in rows if len(r[1]) >= 3]
        if len(rows) < 2:
            continue
        order = [c for c, _ in rows[0][1]]
        rows = [(nm, cells[:len(order)]) for nm, cells in rows]
        if any([c for c, _ in cells] != order for _, cells in rows):
            continue
        names = [nm for nm, _ in rows]
        if len(set(names)) != len(names):
            continue
        # 무리 밖 값을 소수점으로 접지 않는다 — 플레어 스커트 「밑단 102」가 10.2 로 섰다(nick-nicole). 글 값은 그대로만.
        raw = lambda c, v: (lambda x: x if x is not None and x == float(v.replace(",", ".")) else None)(fix_value(c, v))
        cols = {c: [raw(c, cells[j][1]) for _, cells in rows] for j, c in enumerate(order)}
        cols = {c: v for c, v in cols.items() if any(x is not None for x in v)}
        if len(cols) >= 3:
            return names, cols
    return None


_FS_MODEL = re.compile(r"\bmodel\b|모델", re.I)


def fill_single_from_text(sizes: dict[str, list], body: str) -> dict[str, list] | None:
    """한 칸짜리 크롤러 표를 설명글의 같은 줄로 채운다 — 크롤러가 이름 줄로 잘못 먹은 칸(arend 「허리 31」 이 이름
    「31」로 섰다, 코덱스 014)이 글에는 남아 있다. 표의 값이 모두 그 줄에 그대로 있을 때만 그 줄의 나머지 라벨을 더한다."""
    one = {c: v[0] for c, v in sizes.items() if isinstance(v, list) and len(v) == 1 and isinstance(v[0], (int, float))}
    if len(one) < 2 or len(one) != len(sizes):
        return None
    # 「MODEL … waist 61」 모델 몸 치수는 옷 값이 아니다(le) — 모델 말마다 끊어 조각마다 본다. 모델 치수 조각은
    # 표 값과 안 맞아 떨어지고, 모델 말 뒤에 오는 실측(oddpresent 「… 모델 착용 … Measurements 총장: 105」)은 산다.
    segs = [p for seg in re.split(r"\n|\{#title\}", body or "") for p in _FS_MODEL.split(seg)]
    for seg in segs:
        if "소매밑단" in seg:                      # 「소매단면 12 소매밑단 10」 — 둘 다 있으면 단면은 소매 너비(arend, 코덱스 015)
            seg = seg.replace("소매단면", "소매통")
        pairs = _label_value_pairs(seg)
        if len(pairs) <= len(one):
            continue
        got: dict[str, float] = {}
        seen: set[str] = set()
        for lab, v, _ in pairs:
            if lab in seen:
                break                              # 같은 라벨이 또 — 세트의 둘째 벌(freckle 수트 바지)이다
            seen.add(lab)
            x = fix_value(lab, v)
            # 무리 밖 값을 소수점으로 접은 것(밑단 105 → 10.5, oddpresent)은 OCR 용 — 글에 적힌 값은 그대로만 받는다
            if x is not None and abs(x - float(v)) < 1e-9:
                got[lab] = x
        if all(c in got and abs(got[c] - x) <= 0.5 for c, x in one.items()) and len(got) > len(one):
            return {c: [x] for c, x in got.items()}
    return None


def parse_positioned_matrix(lines: list[str]) -> tuple[list[str], dict[str, list[float]]] | None:
    """단위가 붙은 머리의 모든 자리를 센다. 모르는/중복 항목도 한 칸이다.

    CM Length Shoulder Chest Sleeve Opening 은 값이 다섯일 때 소매·소매단 두 칸이다.
    네 값이면 기존 Sleeve Opening 별칭을 쓴다. etmon의 깨진 암홀(ve·어깨)은
    정체를 추정하지 않고 빈 자리로 세어 뒤의 밑단이 앞으로 당겨지지 않게 한다.
    """
    for i, line in enumerate(lines):
        unit = re.match(r"(?i)^\s*\(?cm\)?\s+(.+)$", line)
        if not unit:
            continue
        head = re.sub(r"(?i)\bopeni\s+ng\b", "Opening", unit.group(1))
        split_opening = bool(re.fullmatch(r"length\s+shoulder\s+chest\s+sleeve\s+opening", head, re.I))
        tokens = head.split() if split_opening else join_multiword(head).split()
        if not all(re.fullmatch(r"[A-Za-z가-힣]+", t) for t in tokens):
            continue
        labels = [canon_label(t) for t in tokens]
        duplicated = {c for c in labels if c and labels.count(c) > 1}
        if duplicated - {"어깨"}:
            continue                    # Armhole 두 칸은 어느 쪽이 진짜인지 가릴 수 없다
        slots, seen = [], set()
        for j, token in enumerate(tokens):
            c = "소매단" if split_opening and j == 4 else canon_label(token)
            slots.append(c if c not in seen else None)
            if c:
                seen.add(c)
        if len(seen) < 4 or (not split_opening and all(slots)):
            continue
        names, rows = [], []
        for row in lines[i + 1:i + 10]:
            row = re.sub(r"(?i)^FREE\s+SIZE\b", "FREE", row)
            parts = row.split()
            if (len(parts) != len(slots) + 1 or not re.fullmatch(SIZE_NAME, parts[0], re.I)
                    or not all(re.fullmatch(rf"{NUM_CELL}|[-–—=]", x) for x in parts[1:])):
                break
            vals = [fix_value(c, x) if c else None for c, x in zip(slots, parts[1:])]
            if not any(x is not None for x in vals):
                break
            nm = parts[0].upper()
            if nm in names:
                break
            names.append(nm)
            rows.append((parts[1:], vals))
        cols = {}
        for j, c in enumerate(slots):
            if c and rows and all(v[j] is not None or raw[j] in ("-", "–", "—", "=") for raw, v in rows):
                vs = [v[j] for _, v in rows]
                if any(v is not None for v in vs):
                    cols[c] = vs
        if len(cols) >= 3:
            return names, clean_ocr(cols)
    return None


_ETMON_CM = re.compile(r"(?i)^\s*\|?\s*(?:\(cm\)|\(600|\(60\)|\(00\))\s+")
_ETMON_ROW = re.compile(r"(?i)^(FREE(?:\s+SIZE)?|[SML](?:\s+SIZE)?)(?:\([^)]{1,12}\))?\s+")


def _etmon_positioned(text: str, names: list | None, sizes: dict) -> tuple[list, dict] | None:
    # 단위 머리와 값 줄의 칸 수가 맞으면 깨진 머리말도 한 자리로 센다.
    # 예: 「소매길이 소매부리 ore 밑단 / FREE SIZE … 62 9 22 36」의 밑단은 36이다.
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    candidates = []
    for i, line in enumerate(lines[:-1]):
        unit = _ETMON_CM.match(line)
        if not unit:
            continue
        head = re.sub(r"[^A-Za-z가-힣\s]", " ", line[unit.end():])
        slots = [canon_label(token) for token in join_multiword(head).split()]
        known = [c for c in slots if c]
        if (len(known) < 4 or len(known) != len(set(known)) or slots.count(None) != 1
                or slots[0] != "총장" or slots[-1] is None):
            continue
        cols = {c: [] for c in known}
        axis = []
        for line in lines[i + 1:i + 7]:
            row = _ETMON_ROW.match(line)
            if not row:
                break
            cells = re.sub(r"(?<=\d):(?=\d)", ".", line[row.end():]).strip(" |").split()
            if len(cells) != len(slots) or not all(re.fullmatch(rf"{NUM_CELL}|[-–—]", cell) for cell in cells):
                break
            name = row[1].split()[0].upper()
            if name in axis:
                break
            axis.append(name)
            for label, cell in zip(slots, cells):
                if label:
                    # 숫자 그대로만 읽는다. 머리말이 깨진 자리의 숫자는 옮기지 않는다.
                    val = fix_value(label, cell)
                    cols[label].append(val if val is not None and val == float(cell.replace(",", ".")) else None)
        if not axis or len(axis) != _width(sizes):
            continue
        if names != axis and not (axis == ["FREE"] and names and names[0].startswith("SIZE ")):
            continue
        cols = clean_ocr(cols)
        if sum(c in sizes and vs == sizes[c] for c, vs in cols.items()) >= 2:
            candidates.append((axis, cols))
    # 조건을 통과한 표가 여럿이면 이름과 값이 모두 같을 때만 받는다.
    return candidates[0] if candidates and all(x == candidates[0] for x in candidates) else None


_LARTISAN_GUIDE = re.compile(r"(?i)^SIZE GUIDE\s*\(cm\)\s+FREE\s*$")
_LARTISAN_HEIGT = re.compile(r"(?i)^\W*heigt\s+1[5-9]\d\b")
_LARTISAN_SHOES = re.compile(r"(?i)^\W*shoes\s+2[2-8]\d\b")
_LARTISAN_INCH = re.compile(r"(?i)^\W*(bust|wo?ist|waist|hips?)\s+(2\d|3[0-9])\b")



_OCR_CM_TABLE = re.compile(r"(?im)^\s*\(cm\)[ \t]*\n[ \t]*size[ \t]+([^\n]+)")
_OCR_CM_NAME = re.compile(r"(?i)^(?:XXS|XS|S|M|L|XL|XXL|FREE|OS|\d{1,2})$")
_OCR_CM_NUMBER = re.compile(r"\d{1,3}(?:[.,]\d{1,2})?")


def parse_ocr_cm_table(text: str, options: list[str]) -> tuple[list[str], dict[str, list]] | None:
    # 「(CM)」과 「SIZE 라벨…」이 두 줄인 표. 읽히는 머리말의 자리가 확실한 칸만 옮긴다.
    # 머리말과 값의 수가 같으면 깨진 머리말도 한 자리다. 수가 다르면, 깨진 조각이 끝에만
    # 모였을 때 앞의 자리는 그대로다. 중간에도 깨진 조각이 이어지면 자리를 모른다.
    if not options or not all(_OCR_CM_NAME.fullmatch(n) for n in options):
        return None
    options = [n.upper() for n in options]
    candidates = []
    for m in _OCR_CM_TABLE.finditer(text):
        head = re.sub(r"(?<=[가-힣])\s+(?=단면|너비|넓이|길이|기장)", "", m[1])
        head = re.sub(r"(?<=\S)\s+(?=둘레\b)", "", head)
        tokens = head.lower().split()
        slots = [ALIAS.get(token.removesuffix("둘레")) for token in tokens]
        known = [label for label in slots if label]
        if len(known) < 2 or len(set(known)) != len(known):
            continue
        last = max(i for i, label in enumerate(slots) if label)
        middle_blur = any(a is None and b is None for a, b in zip(slots[:last], slots[1:last]))
        names, values, width = [], [], 0
        for line in text[m.end():].strip().splitlines():
            cells = line.split()
            if not cells or not _OCR_CM_NAME.fullmatch(cells[0]):
                break
            name = cells[0].upper()
            if len(cells) == 1 and name not in options:
                continue
            n = len(cells) - 1
            min_width = last + 1 if last == len(slots) - 1 else last + 2
            if n < min_width or n > len(slots) or (width and width != n):
                break
            if not all(_OCR_CM_NUMBER.fullmatch(v) or v in "-–—" for v in cells[1:]):
                break
            width = n
            names.append(name)
            values.append(cells[1:])
        if width != len(slots) and middle_blur:
            continue
        # 기호를 사이즈 이름으로 맞추거나, 잘린 값 줄 뒤로 건너뛰지 않는다.
        if len(names) < 2 or len(set(names)) != len(names) or [n for n in names if n in options] != options:
            continue
        cols = {}
        for j, label in enumerate(slots[:last + 1]):
            if label is None:
                continue
            vs = []
            for name, cells in zip(names, values):
                if name not in options:
                    continue
                raw = cells[j]
                v = float(raw.replace(",", ".")) if _OCR_CM_NUMBER.fullmatch(raw) else None
                if v is not None and tokens[j].endswith("둘레"):
                    v /= 2
                lo, hi = RANGES.get(label, (3, 200))
                vs.append(v if v is not None and lo <= v <= hi else None)
            if any(v is not None for v in vs):
                cols[label] = vs
        candidates.append(cols)
    if candidates and len(candidates[0]) >= 2 and all(c == candidates[0] for c in candidates):
        return options, candidates[0]
    return None


def _lartisan_ocr(text: str) -> str:
    # 「Heigt 173 / Bust 28 / Hip 33 / Shoes 250」은 인치 모델 정보다.
    # 실측 안내 아래의 cm HIPS 를 HIP 으로 맞춘다. 키와 신발 사이에 몸 치수 줄이 둘 이상이면 그 줄만 비운다.
    lines = text.splitlines()
    guide = next((i for i, line in enumerate(lines) if _LARTISAN_GUIDE.fullmatch(line.strip())), None)
    if guide is None:
        return text
    for i in range(guide + 1, min(guide + 12, len(lines))):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("*"):
            break
        lines[i] = re.sub(r"(?i)^\s*hips(?=\s*:?\s*\d{2}(?:[.,]\d{1,2})?\s*cm\s*\.?$)", "HIP", line)
    for i in range(guide + 1, len(lines)):
        if not _LARTISAN_HEIGT.match(lines[i]):
            continue
        end = next((j for j in range(i + 1, min(i + 7, len(lines))) if _LARTISAN_SHOES.match(lines[j])), None)
        if end is None:
            continue
        body = [j for j in range(i + 1, end) if _LARTISAN_INCH.match(lines[j])]
        if len(body) >= 2:
            for j in body:
                lines[j] = ""
    return "\n".join(lines)


def _from_ocr(text: str, gap: int = 0) -> tuple[list[str] | None, dict[str, list[float]]]:
    """gap: 표 몸통의 부스러기 줄을 몇 줄 건너뛰나(ROW_GAP 주석) — _widen_single 만 켠다."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    positioned = parse_positioned_matrix(lines)
    if positioned:
        return positioned
    sr = parse_size_rows(text)
    if sr:
        clean = clean_ocr(sr[1])
        if len(clean) >= 2:
            return sr[0], clean
    nf = parse_name_first_rows(text)
    if nf:
        clean = clean_ocr(nf[1])
        if len(clean) >= 2:
            return nf[0], clean
    is_lv, lv_names, lv = parse_label_colon_rows(text)
    if is_lv:
        clean = clean_ocr(lv) if lv else {}
        return (lv_names, clean) if len(clean) >= 2 else (None, {})
    for cand in (lines, resegment(text)):
        mat = parse_matrix(cand, gap)
        if mat and len(mat[1]) >= 2:
            return mat[0], clean_ocr({k: list(vs) for k, vs in mat[1].items()})
    # 설명글에만 걸어 두었던 정방향 표 읽기를 OCR 글에도 건다 — 「SIZE CM 총장 허리 … 1 114 40 …」
    # 이 꼴이 OCR 글에 그대로 나오는데 243벌이 그래서 빠져 있었다(2026-09-04).
    flat = parse_flat(text)
    if flat and len(flat[1]) >= 2:
        return flat[0], clean_ocr(flat[1])
    par = parse_paren_slash(text)
    if par and len(par[1]) >= 2:
        return par[0], clean_ocr(par[1])
    pair = parse_named_pairs(lines)
    if pair and len(pair[1]) >= 2:
        return pair[0], clean_ocr(pair[1])
    # 라벨 하나가 깨져 칸이 밀린 표 — 자리로 맞춘다(parse_slots 주석)
    for cand in (lines, resegment(text)):
        slot = parse_slots(cand, gap)
        if slot and len(slot[1]) >= 2:
            return slot[0], clean_ocr({k: list(vs) for k, vs in slot[1].items()})
    # 가장 느슨한 읽기 — 앞의 것이 다 실패했을 때만. 검사를 통과한 뒤에도 라벨이
    # 둘은 남아야 받는다(한 줄만 살아남는 것은 대개 잘못 읽은 것이다).
    run = parse_label_run(text)
    if run:
        clean = clean_ocr(run[1])
        if len(clean) >= 2:
            return run[0], clean
    # 라벨이 세로로 서는 표 — 「총장 | 63 64 65 66」(parse_transposed 주석).
    # **맨 끝**이다. 앞 차례에 두었더니 더 잘 읽던 갈래를 가로채, 얻은 645벌 옆에서
    # 251벌이 라벨을 잃었다(siyazu 107·blr 37·andersson-bell 33 — 총장·허리가 통째로
    # 빠졌다). 이 꼴은 다른 갈래가 하나도 못 읽을 때만 쓸모가 있다(2026-09-15 실측).
    rows_out = clean_ocr(parse_rows(text))
    trans = parse_transposed(lines)
    if trans:
        tclean = clean_ocr(trans[1])
        # 라벨을 더 많이 얻는 쪽을 쓴다. 비기면 원래 쓰던 갈래(parse_rows)를 남긴다 —
        # 무조건 새 갈래를 쓰게 했더니 siyazu 「Length) | Hip 50cm 52cm」처럼 한 줄에
        # 두 칸이 얹힌 표에서 엉덩이가 빠졌다(2026-09-15, 107벌).
        if len(tclean) >= 2 and len(tclean) > len(rows_out):
            # 두 갈래가 같은 표를 나눠 읽었으면 합친다 — 겹치는 라벨 값이 똑같고 칸 수가 같을 때만.
            # known-better 2481 은 「총장 108 109.2 vv]」를 parse_rows 만, 「허벅지너비 27 28」 「밑단너비 …」를
            # 이 갈래만 읽었다. 모델 몸 치수 줄을 지우자(blank_model_lines) parse_rows 쪽 라벨 수가 줄어
            # 이 갈래가 이기면서 총장이 빠졌다(2026-10-01).
            n_t = len(next(iter(tclean.values())))
            shared = set(tclean) & set(rows_out)
            if shared and all(tclean[c] == rows_out[c] for c in shared):
                for c, v in rows_out.items():
                    if c not in tclean and len(v) == n_t:
                        tclean[c] = v
            return trans[0], tclean
    return None, rows_out


_MODEL_H = re.compile(r"(?:height|키)\s*\D{0,3}(\d{3})\s*cm", re.I)
_MODEL_PART = re.compile(r"\b(bust|waist|hip|가슴|허리|엉덩이)\s*\D{0,3}(\d{2,3}(?:\.\d)?)\s*cm", re.I)
_MODEL_KO = {"bust": "가슴", "waist": "허리", "hip": "엉덩이", "hips": "엉덩이",
             "가슴": "가슴", "허리": "허리", "엉덩이": "엉덩이"}
# 「cm」 없이 적은 모델 줄 — 「Height 175 Bust 80 Waist 63 Hips 90 Model fitting size : …」(ava-molli, 코덱스 012).
# 영어 몸 낱말(bust · hips)과 키가 한 줄에 함께 있을 때만 쓴다.
_MODEL_H_BARE = re.compile(r"\bheight\s*[:\-]?\s*1[5-9]\d\b", re.I)
_MODEL_PART_BARE = re.compile(r"\b(bust|waist|hips?)\s*[:\-]?\s*(\d{2,3}(?:\.\d)?)\b", re.I)


def drop_model_body(text: str, st: dict[str, list]) -> dict[str, list]:
    """모델의 몸 치수를 옷 치수로 적은 것을 뺀다.

    상세 그림에는 사이즈표 아래에 모델 정보가 붙는다:

        ULYANA
        Height 173cm  Bust 80cm  Waist 62cm  Hip 89cm

    표에 허리 칸이 없는 옷인데 이 62 가 「허리」로 들어갔다(crank, 2026-09-15에 그림을
    눈으로 대조하다 찾았다 — 표는 Total length 32·Chest 39·Hem 37.5 뿐이었다).
    62 는 허리 범위 안이고 값도 하나뿐이라 어떤 검사에도 안 걸린다. 그림을 봐야 보인다.

    「키가 적힌 한 줄 안에 가슴/허리/엉덩이가 둘 이상」일 때만 그 줄을 모델 정보로 보고,
    그 라벨의 값이 **하나뿐이고** 그 줄의 수와 같으면 뺀다. 옷 단면은 몸 둘레의 절반이라
    이 값들은 애초에 두 배로 적혀 있다. 창고 전수에서 118벌이었다(가슴 54·허리 64).
    """
    body: dict[str, set] = {}
    for ln in (text or "").splitlines():
        if _MODEL_H.search(ln):
            ps = _MODEL_PART.findall(ln)
        elif _MODEL_H_BARE.search(ln):
            ps = _MODEL_PART_BARE.findall(ln)
        else:
            continue
        if len(ps) >= 2:
            for w, v in ps:
                body.setdefault(_MODEL_KO[w.lower()], set()).add(float(v))
    if not body:
        return st
    out = dict(st)
    for lab, nums in body.items():
        v = out.get(lab)
        if not v:
            continue
        real = [x for x in v if isinstance(x, (int, float))]
        if len(real) == 1 and real[0] in nums:
            del out[lab]
    return out


def clean_ocr(st: dict[str, list]) -> dict[str, list]:
    """HTML 표에만 걸어 두었던 값 검사를 OCR 표에도 건다 — OCR 은 오히려 더 자주 두 칸을 섞어 읽는다.
    「가슴 [60, 62.5, 65, 61.5]」(diafvine)처럼 오르락내리락하는 라벨만 버린다(2026-09-04)."""
    if sweep_all(st):
        return {}
    return {k: v for k, v in st.items() if not bad_label(v)}


def sweep_all(st: dict) -> bool:
    """표 전체가 못 쓰는 경우 — 라벨이 한둘뿐인데 값이 일곱 개 넘게 붙어 있다(매장 공용 안내표거나
    한 라벨이 표를 통째로 쓸어담은 것). kamien 「총장 [41, 37.5, 31, 39, 51, 109]」이 그 예다."""
    # 「_names」는 라벨이 아니라 사이즈 이름 열이다 — 세면 안 된다(라벨 하나짜리 표가
    # 「라벨 둘」로 보여 문턱을 빠져나가거나, 이름 여덟 개가 값으로 세어진다).
    lab = {k: v for k, v in st.items() if k != "_names"}
    return len(lab) <= 2 and any(isinstance(v, list) and len(v) > 6 for v in lab.values())


def bad_label(xs: list) -> bool:
    """사이즈 값은 한 방향으로만 간다(S→M→L). 오르락내리락하면 그 라벨이 두 칸을 섞어 읽은 것이다 —
    glowny 「length [26, 30, 27, 31]」(앞기장·뒤기장), insilence 「밑단단면 [22.7, 5.0, 23.2, 5.0]」
    (22.75 가 쪼개짐). 표 전체가 아니라 그 라벨만 버린다 — 나머지 라벨은 멀쩡하다(2026-09-04).
    """
    nums = [x for x in xs if isinstance(x, (int, float))]
    # 같은 옷의 사이즈끼리는 몇 cm 차이지 배로 벌어지지 않는다. 라벨 하나가 서로 다른
    # 두 항목을 섞어 읽으면 그때만 크게 벌어진다 — 「총장 [108, 37]」(far-from-what),
    # 「밑단 [10.5, 32]」(9999archive), 「총장 [40, 56, 95]」(dnsr).
    # 실측 분포로 문턱을 정했다(2026-09-05, 라벨×상품 53,899개):
    #   1.2배 이내 97.1% · 1.4배 이내 99.6% · 1.6배 이내 99.81%.
    #   1.6배를 넘는 100개는 표본이 전부 깨진 값이었고, 1.4~1.6 구간은
    #   「소매길이 [15,16,17,19,20,21,22]」(사이즈 일곱 벌짜리 반팔)처럼 멀쩡했다.
    if len(nums) < 4:
        return False
    return not (all(a <= b for a, b in zip(nums, nums[1:])) or all(a >= b for a, b in zip(nums, nums[1:])))


def brand_label_median(crawl_dir) -> dict[tuple[str, str], float]:
    """브랜드×라벨의 값 중앙값. 한 라벨 안에 엉뚱한 값이 섞였을 때 어느 쪽이 잡값인지 가른다.
    「총장 [102, 28]」(tonywack)에서 102 가 그 브랜드의 바지 총장 무리에 속한다."""
    import statistics
    vals = defaultdict(list)
    for p in sorted(crawl_dir.glob("*.jsonl")):
        if p.name.startswith("_"):
            continue
        for d in iter_jsonl(p):
            st = d.get("size_table")
            if not isinstance(st, dict):
                continue
            for k, vs in st.items():
                if k == "_names":
                    continue
                c = canon_label(k)
                if not c or not isinstance(vs, list):
                    continue
                for x in vs:
                    try:
                        f = float(str(x).replace(",", "."))
                    except Exception:
                        continue
                    lo, hi = RANGES.get(c, (0, 999))
                    if lo <= f <= hi:
                        vals[(d["brand_slug"], c)].append(f)
    return {k: statistics.median(v) for k, v in vals.items() if len(v) >= 12}


FLOOR_10 = {"총장", "가슴", "어깨", "허리", "허벅지", "밑위", "뒤밑위", "엉덩이", "암홀", "화장"}


def sleeve_to_hwajang(sizes: dict[str, list]) -> dict[str, list]:
    """소매길이가 통째로 80cm 를 넘으면 그건 화장이다 — 라벨을 고쳐 단다.

    어깨선에서 소매끝까지는 사람 팔 길이를 못 넘는다(어른 60~65cm). 어깨가 내려온 옷은
    솔기가 아래로 내려가므로 그 자리에서 잰 소매는 오히려 **짧아진다**. 그러니 80cm 넘는
    「소매」는 뒷목 중심에서 잰 것, 즉 화장이다. 래글런은 어깨 솔기가 없어 매장이 그렇게
    잴 수밖에 없는데, 적기는 그냥 「소매」라고 적는다:

        horlisun  Sugarpine **Raglan** Sweatshirt  총장 66~70 · 가슴 60~66 · 소매 85.5~90.5
        heritagefloss 8070 PL BLOUSON            length 70~73 · chest 64~66.5 · sleeve 85~89
        phyps     H-Tech Wind Shield Track        sleeve 79
        1993studio 스몰 로고 윈드브레이커            총장 72.5 · 가슴 73 · 소매 83

    화장과 소매길이는 20cm 넘게 다른 치수라(size_labels.json 머리말), 화장을 소매길이 자리에
    두면 같은 옷끼리 대는 순간 엉뚱한 옷이 딸려 나온다.

    **값이 하나라도 80 아래면 손대지 않는다** — 섞인 표는 한 칸이 잘못 읽힌 것일 수 있고,
    그건 blank_lone_jump 이 볼 일이다. 이미 화장 줄이 있는 표도 두 줄이 겹치므로 둔다
    (전수 10만 벌에서 다섯 벌뿐).

    반대쪽(화장이 40 아래)은 **고치지 않는다**. 열어 보니 반팔 래글런이었다 —
    covernat 「우먼 스트라이프 하프 니트」 화장 28~29.5 · afterpray 링거 티셔츠 34.5~36.5.
    뒷목에서 잰 반팔은 실제로 그만큼이다. 검사 쪽 범위를 넓히는 게 맞다.
    """
    sl = sizes.get("소매길이")
    if not sl or "화장" in sizes:
        return sizes
    nums = [v for v in sl if isinstance(v, (int, float))]
    if not nums or min(nums) < 80:
        return sizes
    out = {("화장" if c == "소매길이" else c): v for c, v in sizes.items()}
    return out


def blank_lone_jump(sizes: dict[str, list]) -> dict[str, list]:
    """한 라벨만 유독 한 칸 크게 뛰면 그 칸을 비운다.

    같은 표 안의 사이즈는 칸마다 1~3cm 씩 고르게 커진다. 한 라벨이 **다른 라벨들의
    걸음**보다 여섯 배를 한 번에 뛴다면, 사이즈가 달라진 게 아니라 그 칸 하나가 틀린 것이다:

        어깨 [58, 61, 63, 65] · 가슴 [56, 60, 62, 64] · 총장 [58, 70, 72, 74]
                                                            ↑ 68 을 58 로 읽었다
        허리 [38,40,43] · 허벅지 [36,36,37.5] · 밑위 [35,36,37] · 엉덩이 [32.9, 56.5, 59.5]
                                                                        ↑ 52.9 를 32.9 로

    기준 걸음은 **다른 라벨들에서** 가져온다. 예전엔 그 라벨 제 걸음의 중앙값을 썼는데,
    값이 셋뿐이면 걸음이 둘이라 중앙값이 「튄 걸음과 멀쩡한 걸음의 한가운데」가 되어
    제가 저를 가려 줬다(alvinclo 엉덩이 [32.9,56.5,59.5] — median(23.6, 3.0)=13.3,
    여섯 배는 79.8 이라 아무것도 안 걸렸다, 2026-09-15).

    **라벨이 다 같이 뛰면 건드리지 않는다** — 그건 진짜 치수 차이다. S 만 여성 핏인
    유니섹스 표가 그렇고(사람 지적 2026-09-15: 「s만 동떨어진건 여성 사이즈여서 그런가봐」),
    상·하의가 한 표에 든 세트도 그렇다.

    뛰는 자리가 가운데면 앞뒤 어느 쪽이 틀렸는지 알 수 없어 둔다. 맨 앞·맨 뒤만 고친다.
    **값이 둘뿐이면 라벨째 버린다** — 맨 앞이기도 하고 맨 뒤이기도 해서 어느 쪽이 틀렸는지
    가릴 길이 없다. 브랜드 중앙값으로 갈라 봤더니 1993studio 총장 [53.8, 95.8] 은 맞히고
    [51.0, 93.5] 는 틀렸다(둘 다 중앙값 72.5 에서 21cm 언저리). 반반 맞히는 잣대는
    없는 것만 못하다 — 없는 치수보다 틀린 치수가 나쁘다.
    """
    idx = {c: [i for i, x in enumerate(v) if isinstance(x, (int, float))] for c, v in sizes.items()}
    usable = {c: [sizes[c][i] for i in ii] for c, ii in idx.items() if len(ii) >= 2}
    if len(usable) < 2:
        return sizes
    steps_of = {}
    for c, vs in usable.items():
        st = [round(vs[i + 1] - vs[i], 2) for i in range(len(vs) - 1)]
        if any(x < 0 for x in st):
            continue                      # 오르내리는 것은 bad_label 이 본다
        steps_of[c] = st
    if len(steps_of) < 2:
        return sizes
    # 기준 걸음 — **표 전체**의 걸음에서 가져온다. 튄 걸음 하나가 섞여도 중앙값은 안 흔들린다.
    # 제 걸음만 보면 값이 셋뿐일 때 중앙값이 「튄 걸음과 멀쩡한 걸음의 한가운데」가 되어
    # 제가 저를 가려 준다(alvinclo 엉덩이 [32.9,56.5,59.5] — median(23.6,3)=13.3).
    allpos = [x for st in steps_of.values() for x in st if x > 0]
    if len(allpos) < 3:
        return sizes
    ref = statistics.median(allpos)
    if ref <= 0:
        return sizes
    strong = {c: [i for i, x in enumerate(st) if x >= ref * 6 and x >= 8]
              for c, st in steps_of.items()}
    strong = {c: v for c, v in strong.items() if v}
    if len(strong) != 1:
        return sizes
    c, big = next(iter(strong.items()))
    if len(big) != 1:
        return sizes
    i = big[0]
    # **같은 자리에서 다른 라벨도 함께 뛰면** 그건 진짜 치수 차이다 — 건드리지 않는다.
    # S 만 여성 핏인 유니섹스 표가 그렇다(사람 지적 2026-09-15: 「s만 동떨어진건 여성
    # 사이즈여서 그런가봐」 — 어깨 36.5·총장 52 는 실제 여성 치수대였다). 함께 뛰는지는
    # 무르게 본다(기준의 세 배·5cm) — 같이 뛰는 라벨의 걸음이 늘 똑같이 크진 않다.
    for d, st in steps_of.items():
        if d == c or i >= len(st):
            continue
        if st[i] >= ref * 3 and st[i] >= 5:
            return sizes
    vs = usable[c]
    if len(vs) == 2:
        # 맨 앞이기도 하고 맨 뒤이기도 하다 — 어느 쪽이 틀렸는지 가릴 길이 없다.
        # 브랜드 중앙값으로 갈라 봤더니 1993studio 총장 [53.8,95.8] 은 맞히고
        # [51.0,93.5] 는 틀렸다(둘 다 중앙값 72.5 에서 21cm 언저리). 반반 맞히는 잣대는
        # 없느니만 못하다 — 없는 치수보다 틀린 치수가 나쁘다. 라벨째 버린다.
        out = {k: x for k, x in sizes.items() if k != c}
        return out or sizes
    if i == 0:
        pos_in_vs = 0
    elif i == len(vs) - 2:
        pos_in_vs = len(vs) - 1
    else:
        return sizes                      # 가운데 — 앞뒤 어느 쪽이 틀렸는지 모른다
    out = dict(sizes)
    v = list(sizes[c])
    v[idx[c][pos_in_vs]] = None
    out[c] = v
    return out


def drop_strays(brand: str, c: str, vs: list[float], med: dict) -> list[float]:
    """한 라벨 안에서 무리를 벗어난 값만 뺀다 — 라벨을 통째로 버리면 멀쩡한 값까지 잃는다.
    같은 옷의 사이즈끼리는 몇 cm 차이지 배로 벌어지지 않는다(실측 2026-09-05: 라벨×상품
    53,899개 중 1.2배 이내 97.1% · 1.6배 이내 99.81%). 1.6배를 넘게 벌어졌을 때만,
    그 브랜드 그 라벨의 중앙값에 가까운 쪽을 남긴다."""
    # 옷에서 10cm 안 되는 총장·가슴·어깨는 없다. 실측으로 확인했다(2026-09-05, 값 186,138개
    # 중 이 라벨들에서 10 미만은 0개). 그림 옆 번호를 값으로 집는 사고를 여기서 막는다 —
    # andersson-bell 사이즈가이드의 「SLEEVE (OUTER) 8」이 소매길이 8cm 가 됐다.
    # 소매길이·밑단·소매단은 뺀다 — 민소매 진동이나 소매부리는 실제로 작다.
    if c in FLOOR_10:
        vs = [v for v in vs if not isinstance(v, (int, float)) or v >= 10]
        if not vs:
            return []
    # OCR 표는 빈 칸을 None 으로 둔다 — 숫자만 놓고 본다
    pos = [v for v in vs if isinstance(v, (int, float)) and v > 0]
    if len(pos) < 2 or max(pos) / min(pos) <= 1.6:
        return vs
    m = med.get((brand, c))
    if m is None:
        return vs
    keep = [v for v in vs if not isinstance(v, (int, float)) or m / 1.6 <= v <= m * 1.6]
    return keep if any(isinstance(v, (int, float)) for v in keep) else vs


def column_count(sizes: dict[str, list], names: int = 0) -> int:
    """라벨마다 칸 수가 다를 때, 표를 몇 칸으로 볼지 고른다.

    예전에는 가장 짧은 라벨에 맞췄다. 그랬더니 「모델 착용 치수」한 줄이 표 전체를 한 칸으로
    끌어내렸다 — nick-nicole 의 「가슴 35·37 / 총장 51·52 / waist 58 / hip 87」이 앞칸만 남아
    M·L 두 사이즈짜리 옷이 앱에서 프리사이즈로 섰다(2026-09-12, 판매중 옷 309벌).
    앞칸만 남기는 건 없는 것보다 나쁘다 — M 의 가슴을 「이 옷의 유일한 치수」라고 적는 꼴이다.

    그래서 「남는 값이 가장 많은 칸 수」를 고른다: 칸 수 n 을 택하면 n 칸 이상인 라벨만 남으므로
    남는 값은 n × (n 칸 이상인 라벨 수)다. 이 값이 가장 큰 n 을 고른다. 비기면 작은 쪽이다 —
    「총장 75 / 소매 60·3」에서 뒤엣것을 사이즈로 믿고 총장을 버리면 안 된다(그 3 은 오차 안내다).
    값이 더 남을 때만 칸이 늘고, 가장 짧은 길이도 후보라 지금보다 값이 줄어드는 일은 없다.
      가슴2 총장2 허리1     → n=2 (값 4 > 3) · 허리는 뺀다
      총장3 어깨3 가슴3 밑단3 힙1 → n=3 (12 > 5)
      총장1 어깨1 가슴1 소매2   → n=1 (4 > 2) · 소매의 뒷칸은 오차 안내다(fabrega)

    다만 소수가 다수를 이기지는 못한다 — 남는 라벨이 빠지는 라벨보다 적으면 그 n 은 쓰지 않는다.
    noice 후드의 「가슴 27·28.5·30·32 / 허리 22·22.5·23·24 / 어깨 57 / 소매길이 60 / 총장 58.5」에서
    앞 둘은 매장 공용 치수표고 뒤 셋이 이 옷의 실측이다. 값 수만 따지면 공용표가 이겨
    옷의 총장·어깨·소매를 버리게 된다(2026-09-12 표본 확인). 가장 짧은 길이는 늘 이 조건을
    지나가니 막다른 곳은 없다.
    """
    lens = sorted({len(v) for v in sizes.values()})
    best, best_score = lens[0], -1
    for n in lens:
        keep = sum(1 for v in sizes.values() if len(v) >= n)
        if keep < len(sizes) - keep:
            continue
        score = n * keep
        # 비기면 먼저 본 작은 n 이 남는다 — 다만 매장이 스스로 적은 사이즈 이름 수와 맞는
        # 칸이 있으면 그쪽이다. 「shoulder 4 · sleeve 4 · sleevewidth 3 · length 4」에서
        # 점수가 12 대 12 로 비겨 세 칸이 남고, XS·S·M·L 네 사이즈 옷의 L 이 통째로 사라졌다
        # (pushbutton 4벌, 2026-09-13). 매장 표의 한 칸이 짧다고 나머지 칸을 버릴 이유가 없다.
        if score > best_score or (score == best_score and n == names):
            best, best_score = n, score
    return best


def _monotone(a: list[float]) -> bool:
    return all(x <= y for x, y in zip(a, a[1:])) or all(x >= y for x, y in zip(a, a[1:]))


def drop_lone_outlier(vs: list, thr: float = 0.15) -> list:
    """한 라벨에서 혼자 튀는 칸 하나를 비운다 — 판독기가 그 칸만 잘못 읽은 것이다.

    같은 옷의 사이즈가 커지면 치수도 커진다(줄어드는 표는 없다). 그래서 값이 순서대로면
    손대지 않는다. 순서가 깨졌을 때만, 그 칸 하나를 빼서 순서가 잡히고 그 값이 나머지의
    중앙값에서 15% 넘게 벗어날 때 비운다. 뺄 후보가 여럿이면 남는 값들이 가장 촘촘해지는
    쪽을 고른다 — 「소매길이 57 · 9 · 61」에서 9 를 빼야지 61 을 빼면 안 된다(2026-09-06).

    잘못 읽은 칸 68개를 비운다: noirer 35 · loeuvre 8 · easy-no-easy 5 · frizmworks 5.
    「총장 109 · 110 · 71.1」(dnsr 플레어 데님) · 「어깨 49.5 · 31 · 52.5」(noirer 가디건)
    같은 것들이다. drop_strays 의 1.6배 잣대로는 아슬아슬하게 살아남는다.
    값을 지어내지 않고 비우기만 한다 — 없는 치수보다 틀린 치수가 나쁘다.
    """
    idx = [i for i, v in enumerate(vs) if isinstance(v, (int, float)) and v > 0]
    if len(idx) < 3 or _monotone([vs[i] for i in idx]):
        return vs
    best = None
    for i in idx:
        others = [vs[j] for j in idx if j != i]
        if not _monotone(others):
            continue
        m = statistics.median(others)
        if m <= 0 or abs(vs[i] - m) / m < thr:
            continue
        spread = max(others) / min(others)
        if best is None or spread < best[0]:
            best = (spread, i)
    if best is None:
        return vs
    out = list(vs)
    out[best[1]] = None
    return out


_TOTAL_ALIASES = {"총기장", "총장", "총길이", "전체기장", "length", "totallength"}
_SLEEVE_IN_BODY = re.compile(r"(?:소매|팔)\s*기장")
_MODEL_AT = re.compile(r"(?i)\bmodel\b|모델")
_BODY_WORD = re.compile(r"(?i)(bust|chest|waist|hips?|가슴|허리|엉덩이|힙)\s*[:\-]?\s*(\d{2,3}(?:\.\d+)?)")
# 모델 구간이라는 표지 — 키. 「Model(M) : 185cm」처럼 키라는 말 없이 수만 적는 매장도 있다.
_MODEL_HEIGHT = re.compile(r"(?i)(?:height|hegit|신장|키)\s*[:\-]?\s*1[5-9]\d|\b1[5-9]\d(?:\.\d)?\s*cm")
_SIZE_WORD = re.compile(r"(?i)size|사이즈")
_HEIGHT_WORD = re.compile(r"(?i)(?:height|hegit|신장|키)\s*[:\-]?\s*1[5-9]\d(?:\.\d)?\s*(?:cm)?")
_BODY_KEY_EN = {"bust": "bust", "chest": "bust", "waist": "waist", "hip": "hip", "hips": "hip"}
_BODY_KEY = {**_BODY_KEY_EN, "가슴": "bust", "허리": "waist", "엉덩이": "hip", "힙": "hip"}


def clean_html_table(st: dict, body: str) -> dict:
    """크롤러가 저장해 둔 HTML 표에서, 옷 치수가 아닌 것이 섞인 세 꼴을 걷는다.

    아스트라가 가린 판으로 200벌을 옮겨 적어 준 것과 대 보다가 찾았다(2026-09-23).
    셋 다 수확된 표 자체에 흔적이 남아 있어서, 다시 걷지 않고 여기서 고칠 수 있다.

    ① 번호 목록 — 「1.허리 2.엉덩이 3.허벅지 … 6.총장」을 라벨 뒤 숫자로 읽어
       엉덩이 3 · 허벅지 4 · 밑위 5 · 밑단 6 · 총장 44(첫 사이즈 이름 44(28))가 됐다.
       값 하나짜리 칸들이 1씩 느는 작은 정수면 표가 아니다 — 통째로 버린다(legacy 60벌 전부).
    ② 「소매기장」의 「소매」가 잘려 맨 「기장」만 남은 것 — 총장으로 읽혀 **소매 값이 총장
       자리에 앉고 진짜 총기장은 밀려났다**(lememe 「소매기장 54 · 총기장 63」→ 총장 54).
       총장 이름이 따로 있는 표에서만 본다. 원문에 소매기장·팔기장이 있으면 소매로 옮기고,
       없으면 버린다 — 밑위기장·랩기장·끈기장·앞중심기장·프린지기장도 같은 꼴로 잘려 들어와
       있었다(창고 전수 2,219벌, 매장마다 한 벌씩 원문과 대 봤다).
    ③ 모델 몸 치수 — 「Model(M): 185cm / CHEST 34" / WAIST 28" / HIP 37"」이 표에
       waist 28 · hip 37 로 들어가 윗옷에 허리·엉덩이가 생겼다(rest-recreation · nick-nicole ·
       mooneed …). 원문의 모델 구간(아래 주석)에만 나오고 옷 표에는 안 나오는 부위·수면 뺀다.
       모델 구간을 못 찾으면, 한글 표에 끼어 있고 칸 수가 표보다 모자란 영문 몸 부위만 뺀다 —
       영문으로 표를 적는 매장(slowacid 「waist 39·41·43」)은 칸이 가득 차 있어 안 걸린다.
    """
    keys = [k for k in st if not str(k).startswith("_")]

    singles = sorted(v[0] for k in keys
                     if isinstance(st[k], list) and len(st[k]) == 1
                     for v in [st[k]]
                     if isinstance(v[0], (int, float)) and float(v[0]).is_integer() and v[0] <= 12)
    # 번호는 1~3 에서 시작해 넷 넘게 잇닿는다. 「암홀 10 · 소매단 11 · 소매통 12」 같은
    # 진짜 한 벌 표가 걸리지 않도록 둘 다 요구한다.
    best, start, run = 0, None, 1
    for a, b in zip(singles, singles[1:]):
        run = run + 1 if b == a + 1 else 1
        if run > best:
            best, start = run, b - run + 1
    if best >= 4 and start is not None and start <= 3:
        return {}

    out = dict(st)
    norm = {re.sub(r"[\s()（）:：]", "", str(k)).lower(): k for k in keys}
    if "기장" in norm and set(norm) & (_TOTAL_ALIASES - {"기장"}):
        raw = norm["기장"]
        v = out.pop(raw)
        if _SLEEVE_IN_BODY.search(body or "") and "소매기장" not in norm:
            out["소매기장"] = v

    width = max((len(v) for v in out.values() if isinstance(v, list)), default=0)
    # 모델 구간 — 「키 → 가슴·허리·엉덩이」가 바짝 붙어 나온다. 키가 없으면 모델 줄이 아니고,
    # 키 뒤라도 「사이즈」라는 말이 나오면 거기서 끊는다 — anotheroffice 는 「모델 착용
    # 사이즈 182cm / 02사이즈 … 사이즈 가이드 01SIZE 총길이 70/ 어깨 54/ 가슴 57.5」라
    # 넓게 잡은 창 안에 **진짜 옷 표**가 들어와, 옷 가슴이 모델 치수로 오인됐다(전수 408벌).
    body = body or ""
    spans: list[tuple[int, int]] = []
    heights = [h for m in _MODEL_AT.finditer(body)
               for h in [_MODEL_HEIGHT.search(body, m.start(), m.start() + 160)] if h]
    # 「키 172」처럼 키라는 말이 붙은 줄은 앞에 model 이 없어도 모델 줄이다 — 옷 표에는 키가 없다.
    # j-koo 는 같은 모델 줄을 「MODEL SIZE HEIGHT 172CM …」와 「구매해주세요. HEIGHT 172CM …」로
    # 두 번 싣는다. 뒤엣것을 구간 밖으로 세면 몸 치수가 옷 표에서도 나온 것처럼 보인다.
    heights += list(_HEIGHT_WORD.finditer(body))
    for h in heights:
        a, b = h.end(), min(len(body), h.end() + 80)
        cut = _SIZE_WORD.search(body, a, b)
        spans.append((a, cut.start() if cut else b))
    # 부위·수 쌍마다 「모델 구간 밖에서도 나오는가」를 센다. 모델 구간에만 나오는 쌍만 몸 치수다 —
    # not-your-rose 는 옷 표 「… Hem 105 / Hip 86」과 모델 「Hips 86」이 우연히 같은 수라, 구간 안에
    # 보였다는 것만으로 빼면 옷 치수가 지워진다.
    if any(model_runs(body)):
        return _without_model_cells(out, body, cached=True)
    inside: dict[str, set] = {}
    outside: dict[str, set] = {}
    for m in _BODY_WORD.finditer(body):
        part, n = _BODY_KEY[m.group(1).lower()], float(m.group(2))
        (inside if any(a <= m.start() < b for a, b in spans) else outside).setdefault(part, set()).add(n)
    has_ko = any(re.search(r"[가-힣]", str(k)) for k in out)
    for k in [k for k in out if not str(k).startswith("_")]:
        name = re.sub(r"\s", "", str(k)).lower()
        kk = _BODY_KEY.get(name)
        v = out[k]
        if not kk or not isinstance(v, list):
            continue
        nums = [x for x in v if isinstance(x, (int, float))]
        if spans:
            if nums and all(x in inside.get(kk, ()) and x not in outside.get(kk, ()) for x in nums):
                del out[k]
        elif name in _BODY_KEY_EN and has_ko and len(v) < width:
            del out[k]
    return out


_LOW_ONLY = {"허리", "엉덩이", "허벅지", "밑위", "뒤밑위", "밑단", "무릎", "인심"}


def html_low_part(parts: list, brand: str, girth_keys: set | None, label_med: dict | None) -> dict | None:
    """크롤러가 넘긴 둘째 표(「_parts」) 가운데 하의 표 — size_parts 한 칸 모양으로. 없으면 None.

    하의 라벨(허리 · 허벅지 · 밑위 …)이 둘 넘고 상의 라벨(가슴 · 어깨 · 소매)이 없을 때만 받는다 —
    둘째 표가 같은 옷의 다른 단위 표이거나 남의 표면 안 붙인다.
    """
    for p in parts:
        if not isinstance(p, dict) or p.get("part") != "하의":
            continue
        raw = {c: v for c, v in p.items() if c != "part" and not c.startswith("_")}
        if p.get("_names"):
            raw["_names"] = p["_names"]
        low = normalize_html(raw, brand, girth_keys, label_med) if raw else {}
        low = {c: v for c, v in low.items() if any(isinstance(x, (int, float)) for x in v)}
        if len(set(low) & _LOW_ONLY) < 2 or set(low) & {"가슴", "어깨", "소매길이", "화장"}:
            continue
        n = min(len(v) for v in low.values())
        low = {c: v[:n] for c, v in low.items()}
        names = p.get("_names") if isinstance(p.get("_names"), list) else None
        ranges = {canon_label(c): v for c, v in (p.get("_ranges") or {}).items()
                  if canon_label(c) in _LOW_ONLY and len(v) == n}
        return {"part": "하의", "size_names": [str(x) for x in names][:n] if names and len(names) >= n else None,
                "sizes": low, **({"ranges": ranges} if ranges else {})}
    return None


def _wide_hem(st: dict, vals: list, fv: list) -> list:
    """밑단 단면 상한(size_labels 60)을 넘는 값을, 같은 표의 가슴이 그만큼 넓을 때만 받는다.

    오버핏 상의는 밑단이 가슴만큼 넓다 — we11done 「볼트 테디 티셔츠」 가슴 57.5~70 · 밑단 55.5~68 에서 60 넘는 넷이
    범위 밖으로 비고, 칸 수가 모자라 밑단 줄이 통째로 빠졌다(코덱스 019 — 30벌 중 11벌, 매장 밑단 1,052벌 중 469벌).
    전역 범위를 넓혔다가 표 단위로 다시 자르는 길은 원피스 · 치마의 「밑단 84 · 96」(다른 길로 들어오던 값)까지 잘라
    247벌이 밑단을 잃었다(창고 전수 대조 2026-10-02). 그래서 이 HTML 표의 이 칸에서 **버려질 값만** 되살린다 — 줄지 않는다.
    """
    if all(v is not None for v in fv):
        return fv
    chest = []
    for k, xs in st.items():
        if k != "_names" and canon_label(k) == "가슴" and isinstance(xs, list) and not ("둘레" in k or "circum" in str(k).lower()):
            chest += [y for y in (fix_value("가슴", str(x)) for x in xs) if y is not None]
    if not chest:
        return fv
    lo, hi = RANGES.get("밑단", (8, 60))
    cap = max(hi, max(chest) + 8)
    out = []
    for x, y in zip(vals, fv):
        if y is None:
            try:
                v = float(str(x).replace(",", "."))
            except ValueError:
                v = None
            y = v if v is not None and hi < v <= cap else None
        out.append(y)
    return out


def _html_size_group(name: str) -> tuple[str, str] | None:
    m = re.fullmatch(r"(Women|Men|\d{2}L|Short|Original|Long)-(.+)", name)
    if m:
        return m.groups()
    m = re.fullmatch(r"(SHORT|LONG|숏|롱) ([A-Z]+)", name)
    if m:
        return m.groups()
    m = re.fullmatch(r"(W\d{2})\s*/\s*(L\d{2})", name)
    return (m.group(2), m.group(1)) if m else None


def normalize_html(st: dict, brand: str = "", girth_keys: set | None = None,
                   med: dict | None = None) -> dict[str, list[float]]:
    # 소매밑단이 따로 있는 표에서만 소매단면을 팔통으로 읽는다.
    # 다른 매장은 소매통과 소매단면을 함께 쓰므로 전역 별칭을 바꾸면 안 된다.
    if any(re.fullmatch(r"소매\s*밑단", str(k)) for k in st):
        st = {("소매통" if re.fullmatch(r"소매\s*단면", str(k)) else k): v for k, v in st.items()}
    # 명시된 성별·기장 표는 묶음마다 검사한다. 다음 묶음의 작은 사이즈로 돌아가는 값은 오기가 아니다.
    names = st.get("_names") or []
    marks = [_html_size_group(str(n)) for n in names]
    if marks and all(marks) and len({m[0] for m in marks}) >= 2:
        groups = []
        for prefix in dict.fromkeys(m[0] for m in marks):
            indices = [i for i, m in enumerate(marks) if m[0] == prefix]
            raw = {k: [v[i] for i in indices] for k, v in st.items()
                   if not k.startswith("_") and isinstance(v, list) and len(v) == len(names)}
            raw["_names"] = [marks[i][1] for i in indices]
            groups.append((indices, normalize_html(raw, brand, girth_keys, med)))
        out = {}
        for indices, cols in groups:
            for k, values in cols.items():
                if len(values) == len(indices):
                    out.setdefault(k, [None] * len(names))
                    for i, value in zip(indices, values):
                        out[k][i] = value
        return out
    if sweep_all(st):
        return {}
    st = drop_inches(st)
    def _spec(k) -> int:
        """이름이 얼마나 또렷한가 — 작을수록 먼저. 「XX단면」이 맨 앞이다.

        매장이 「밑단단면 36.5」와 「밑단 8.5」를 나란히 적는다. 뒤엣것은 밑단 시보리 높이지
        옷의 밑단 너비가 아니다. 정식 라벨 그대로인 이름을 앞세웠더니 카디건 밑단이 8.5cm 가
        됐다(2026-09-12, 표본 다섯 벌에서 잡았다). 「단면」이라 적어 준 쪽이 우리가 쓰는
        치수(단면) 그 자체라 가장 또렷하다.
        """
        c = canon_label(k)
        n = re.sub(r"[\s()（）:：]", "", str(k)).lower()
        if n == f"{c}단면":
            return 0
        return 1 if n == c else 2

    def _n(k) -> int:
        v = st[k]
        return len(v) if isinstance(v, list) else 0

    # 한 표에 같은 정식 라벨로 떨어지는 칸이 둘 있을 때 누가 그 자리를 갖는가.
    # 예전에는 먼저 나온 칸이었다. 그래서 「소매통 24 / 소매단 20」에서 팔뚝 둘레가 소매단
    # 자리에 앉았다 — 다른 치수를 그 이름으로 적는 건 비워 두는 것보다 나쁘다(창고 전수 127벌).
    #
    # 고르는 잣대는 「그 표가 몇 칸짜리인가」다. 표의 칸 수는 column_count 와 같은 셈으로
    # 정한다(남는 값이 가장 많은 칸 수). 그 칸 수에 맞는 후보가 먼저고, 같으면 이름이 정식
    # 라벨 그대로인 쪽, 그래도 같으면 원문 차례다.
    #   length 3칸 · shoulder 3칸 · 총장 1칸 · 가슴단면 1칸  → 표는 3칸, length 가 이긴다
    #   허리 1 · 엉덩이 1 · 밑단 1 · 총장 1 · waist 2 · hip 2 → 표는 1칸, 한글 쪽이 이긴다
    #     (그 waist 57·59 는 사이즈가 아니라 권장 체촌이다 — 프리사이즈 치마였다)
    #   소매통 2 · 소매단 2                                  → 칸 수가 같으니 소매단이 이긴다
    # 값이 범위 밖이라 한 칸도 안 남으면 다음 후보로 넘어간다 — 그 넘어감을 없앴다가
    # 「기장 20 / length 57」에서 총장을 통째로 잃었다(2026-09-12, 표본에서 잡았다).
    # 표가 몇 칸인지 셀 때는 **정식 라벨 하나에 한 표**다. 한글 표와 영문 표를 나란히 싣는
    # 매장에서 같은 치수가 두 번 세어져, 「length 3칸 / 총장 1칸」인 표가 1칸으로 읽혔다.
    _by_canon: dict[str, list] = {}
    for k in st:
        if k == "_names" or not _n(k):
            continue
        c = canon_label(k)
        if c and _n(k) > len(_by_canon.get(c, [])):
            _by_canon[c] = st[k]
    _want = column_count(_by_canon, len(st.get("_names") or [])) if _by_canon else 1
    order = sorted(st, key=lambda k: (_n(k) != _want, -_n(k), _spec(k), list(st).index(k)))
    out: dict[str, list[float]] = {}
    for k in order:
        vals = st[k]
        c = canon_label(k)
        if not c or c in out:
            continue
        if bad_label(vals if isinstance(vals, list) else []):
            continue
        flat = flat_size_label(k)
        girth = not flat and ("둘레" in k or "circum" in k.lower())
        if not flat and not girth and girth_keys is not None and (brand, c) in girth_keys and c not in HALF_MIN:
            girth = True        # 가슴 · 어깨는 예전대로 — 니트 원피스 가슴 33 → 66 처럼 어느 쪽인지 값만으로 못 가른다
        elif not flat and not girth and girth_keys is not None and (brand, c) in girth_keys:
            # 「둘레로 재는 매장」이라도 이 표의 값이 단면 크기면 반으로 나누지 않는다. 한 매장 안에서도 상품마다
            # 다르게 적는다 — nick-nicole 청바지 「허리 34 · 36 · 38」이 17로 나뉘어 상식 범위 밖이라 지워졌고,
            # 하의 허리 · 엉덩이가 통째로 빠진 옷이 수백 벌이었다(2026-10-07 전수 조사, 정리 단계에서 사라진 칸 1,557).
            # 단면으로 다시 볼 때도 단면 상식 범위 안일 때만 — ava-molli 「허리 24」는 24인치(사이즈 이름)지 단면 24cm 가 아니다.
            _nums = sorted(float(x) for x in vals if isinstance(x, (int, float)))
            _mid = _nums[len(_nums) // 2] if _nums else 0
            girth = not (_nums and HALF_MIN.get(c, 0) <= _mid <= HALF_MAX.get(c, 0))
        _fv = [fix_value(c, str(x), girth) for x in vals]
        # 어깨 없는 긴 소매는 뒤에서 화장으로 바뀐다. 그 전에 97cm 칸을 소매 상한으로 버리지 않는다.
        if (c == "소매길이" and len(vals) == len(names) >= 2
                and not any(canon_label(k) == "어깨" for k in st)
                and all(isinstance(x, (int, float)) and 80 <= x <= RANGES["화장"][1] for x in vals)):
            _fv = [fix_value("화장", str(x), girth) for x in vals]
        if c == "밑단" and not girth:
            _fv = _wide_hem(st, vals, _fv)
        # 한 열의 값이 거의 다 상식 범위 밖이면, 값이 이상한 게 아니라 **별칭이 틀린** 것이다.
        # 멀쩡한 라벨은 버림률이 0~5%인데 「shoulder*1/2+arm → 어깨」는 82%였다 —
        # 그건 어깨가 아니라 화장(어깨→소매끝)이었고, 83~92cm 를 어깨라고 적고 있었다
        # (2026-09-13, 창고 전수에서 이 잣대 하나로 찾았다). 아침의 팔기장과 같은 집안이다.
        # 여기서 세어 두고 끝에 한 번 찍는다 — 새 매장이 들어오면 그때 눈에 띄라고.
        _tally = _COL_DROP.setdefault((re.sub(r"\s+", " ", str(k)).strip().lower(), c), [0, 0])
        for _x, _y in zip(vals, _fv):
            if isinstance(_x, (int, float)) or (isinstance(_x, str) and _x.strip()):
                _tally[1 if _y is None else 0] += 1
        vs = [v for v in _fv if v is not None]
        vs = drop_strays(brand, c, vs, med or {})
        if vs:
            if any(isinstance(x, (int, float)) and v not in vs for x, v in zip(vals, _fv)):
                continue            # 이름이 없는 표도 범위 밖 값의 축을 통째로 뺀다
            # 이름이 있는 HTML 표의 빈칸은 자리를 지킨다(기장별 「-」). 숫자를 버린 칸은 예전처럼 줄인다 —
            # 범위 밖 값 자리에 빈칸을 남기면 반쪽 칸(glowny 총장 [None, 26.5])이 산다.
            if len(vals) == len(names):
                if not all(v in vs or not isinstance(x, (int, float)) for x, v in zip(vals, _fv)):
                    continue        # 한 칸이라도 범위 밖이면 그 축을 뺀다 — 짧아진 축이 표 칸 수를 줄인다(badblood 12469 M 행)
                vs = [v if v in vs else None for v in _fv]
            out[c] = vs
    # 고르는 차례와 보여 주는 차례는 다르다 — 칸 차례는 원문 그대로 돌려준다.
    first = {}
    for k in st:
        c = canon_label(k)
        if c and c not in first:
            first[c] = list(st).index(k)
    return {c: out[c] for c in sorted(out, key=lambda c: first.get(c, 99))}


# 라벨별 「둘레로 보이는」 문턱 — 이 위로 브랜드 중앙값이 오면 그 브랜드는 둘레로 재는 것이다.
# 라벨에 「둘레」라고 써 주는 매장만 반으로 나누고 있었더니, 영어 라벨을 쓰는 moif 는 chest 132·137·142 가
# 범위 밖이라 통째로 버려졌다(2026-09-04 사람 지적: 「단면 쓰는 곳도 전체 쓰는 곳도 있다」).
# 수집기가 영문 두 낱말 라벨을 못 읽던 때(crawl_cafe24.SIZE_LABELS 주석 2026-12-08)의 저장 표.
#   「sleeve hem(소매단) 16.5cm」 → 저장 표 {"hem": [16.5]} — 소매부리 값이 밑단 칸에 서 있다
#   「waist width(허리 단면) 35cm / 37.5cm」 → 저장 표에 허리 칸이 없다(hip width · thigh width 도 같다)
#   2026-12-09 에 더한 라벨(ALIAS 주석)도 같은 길로 저장 표에 붙인다 — bust width · arm width · shoulder length · 소맷단 · 밑단넓이
_EN_LATE = re.compile(r"(?i)sleeve\s*(?:hem|bottom)|(?:waist|hip|thigh|bust|arm)\s*width|shoulder\s*length|소맷\s*단|밑단\s*넓이")
_EN_LATE_KEY = re.compile(r"sleeve(?:hem|bottom)|(?:waist|hip|thigh|bust|arm)width|shoulderlength|소맷단|밑단넓이")
_EN_FLAT_KEY = re.compile(r"(?:waist|hip|thigh|bust|arm)width")   # 「<부위> width」는 단면 — 둘레로 재는 매장이어도 접지 않는다


def flat_size_label(label: str) -> bool:
    key = re.sub(r"\s+", "", label).lower()
    return "단면" in key or key.endswith("너비") or bool(_EN_FLAT_KEY.fullmatch(key))


def restore_late_labels(st: dict, fresh: dict) -> dict:
    """저장 표(st)를 원문을 다시 읽은 표(fresh)에 대어, 수집 때 놓친 라벨을 복구한다.

    ① 저장 표의 hem 이 원문의 sleeve hem 값과 **똑같으면** 그 칸은 밑단이 아니라 소매단이다. hem 을 빼고, 원문에
       몸판 밑단(「Hem : 80」)이 따로 있으면 그 값을 넣는다. 값이 다르면(몸판 밑단을 바르게 읽은 표) 건드리지 않는다.
    ② 복구할 라벨이 저장 표에 없으면 두 표가 **겹치는 칸의 값이 모두 같을 때만** 붙인다 —
       같은 글을 읽은 표라는 증거다. 그 정식 라벨이 이미 표에 있으면 붙이지 않고, 줄 수가 다른 칸도 붙이지 않는다.
    칸 차례는 원문 차례를 따른다. 다시 수확하면 수집기가 처음부터 이렇게 읽으므로 이 함수는 아무것도 하지 않는다."""
    late = {k: v for k, v in fresh.items() if _EN_LATE_KEY.fullmatch(str(k)) and isinstance(v, list) and v}
    if not late:
        return st
    st = dict(st)
    if "sleevehem" in late and st.get("hem") == late["sleevehem"]:
        st.pop("hem")
        if isinstance(fresh.get("hem"), list) and fresh["hem"]:
            st["hem"] = fresh["hem"]
    shared = [k for k in st if not str(k).startswith("_") and k in fresh]
    if not shared or any(st[k] != fresh[k] for k in shared):
        return st
    rows = max(len(st[k]) for k in shared)
    have = {canon_label(str(k)) for k in st if not str(k).startswith("_")}
    for k, v in late.items():
        c = canon_label(k)
        if c and c not in have and len(v) == rows:
            st[k] = v
            have.add(c)
    pos = {k: i for i, k in enumerate(fresh)}
    return dict(sorted(st.items(), key=lambda kv: pos.get(kv[0], len(pos))))


_FLAT_FREE_ROW = re.compile(
    r"(?i)(?<![A-Za-z가-힣])FREE\s*[:：]\s*총(?:기)?장\s+(\d+(?:\.\d+)?)"
    r"\s*/\s*어깨\s+(\d+(?:\.\d+)?)\s*/\s*가슴\s*너비\s+(\d+(?:\.\d+)?)"
    r"\s*/\s*허리\s*너비\s+(\d+(?:\.\d+)?)\s*/\s*밑단\s*너비\s+(\d+(?:\.\d+)?)(?![\d.])")


def restore_flat_free_row(st: dict, text: str) -> dict:
    # 단면으로 명시된 한 행이 저장 표의 총장·어깨·밑단과 같을 때만 빠진 폭을 채운다.
    rows = set(_FLAT_FREE_ROW.findall(text))
    if len(rows) != 1 or st.get("_names") not in (None, ["FREE"]):
        return st
    length, shoulder, chest, waist, hem = map(float, rows.pop())
    anchors = {canon_label(k): v for k, v in st.items() if not k.startswith("_")}
    if any(anchors.get(k) != [v] for k, v in (("총장", length), ("어깨", shoulder), ("밑단", hem))):
        return st
    if any(anchors.get(k) not in (None, [v]) for k, v in (("가슴", chest), ("허리", waist))):
        return st
    out = {k: v for k, v in st.items() if canon_label(k) not in {"가슴", "허리"}}
    return {**out, "가슴너비": [chest], "허리너비": [waist]}


def reparse_thin_table(st: dict, text: str) -> dict:
    """크롤 때 저장한 표가 한 줄뿐이거나 칸이 셋도 안 되면, 저장된 상세 글을 지금의 크롤러 규칙으로 다시 읽는다.

    크롤러 규칙이 나아져도(사이즈마다 한 줄 꼴 · 「상동단면」) 다시 수확하기 전에는 창고의 표가 그대로다
    (label-archive 608벌이 사이즈 하나, lookast 가 가슴을 잃었다 — 2026-10-07 전수 조사). 새 표가 **칸을 하나도
    잃지 않고** 줄이 늘거나 칸이 늘 때만 바꾼다. 공용 표 판정은 이미 저장된 표로 끝난 뒤다(부르는 자리 주석)."""
    if not text:
        return st
    # 상·하의가 명시된 글을 평면 파서로 다시 읽으면 총장 두 표가 이어진다.
    # 기존 상의 표는 보존하고 구성품은 칸 경계가 있는 HTML 수집에 맡긴다.
    parts = set(re.findall(r"(상의|하의)\s+(?:XXS|XS|S|M|L|XL|FREE|\d{1,2})\s*\(", text, re.I))
    if parts == {"상의", "하의"}:
        return st
    import crawl_cafe24 as _cc
    st = dict(st)
    # 저장된 표도 원문의 잘못 잘린 칸과 정확히 맞을 때만 고친다.
    if re.search(r"소매\s*밑단", text):
        fresh = _cc.extract_size_table(text)
        cuffs = next((v for k, v in fresh.items() if re.fullmatch(r"소매\s*밑단", k)), None)
        hem = next((v for k, v in fresh.items() if k == "밑단"), None)
        if cuffs and hem and st.get("밑단") == cuffs:
            st["밑단"], st["소매밑단"] = hem, cuffs
    if _EN_LATE.search(text):
        st = restore_late_labels(st, _cc.collapse_repeated_columns(_cc.extract_size_table(text)))
    # 긴 라벨이 짧은 라벨로 잘린 저장 표도 원문에서 복구한다.
    if re.search(r"shoulder\s*\+\s*sleeve|소매\s*단면", text, re.I):
        fresh = _cc.collapse_repeated_columns(_cc.extract_size_table(text))
        for key, values in fresh.items():
            if re.fullmatch(r"shoulder\s*\+\s*sleeve", key, re.I):
                for old in list(st):
                    if canon_label(old) == "소매길이" and st[old] == values:
                        st.pop(old)
                st[key] = values
            elif re.fullmatch(r"소매\s*단면", key) and any(re.fullmatch(r"소매\s*밑단", k) for k in fresh):
                st["소매통"] = values
                for old in list(st):
                    if re.fullmatch(r"소매\s*단면", old):
                        st.pop(old)
    if _cc.decimal_commas(text) != text:
        for m in _cc.SIZE_RX.finditer(text):
            raw = m.group(2)
            fixed = _cc.decimal_commas(raw)
            if raw == fixed:
                continue
            key = re.sub(r"\s+", "", m.group(1)).lower()
            before = [float(x) for x in re.findall(r"\d{1,3}(?:\.\d)?", raw)]
            after = [float(x) for x in re.findall(r"\d{1,3}(?:\.\d)?", fixed)]
            if st.get(key) == before:
                st[key] = after
    def shape(t: dict) -> tuple[set, int]:
        labs = {canon_label(k) for k in t if not str(k).startswith("_")} - {None}
        rows = max((len(v) for k, v in t.items() if not str(k).startswith("_") and isinstance(v, list)), default=0)
        return labs, rows
    numbered = _cc.extract_numbered_size_rows(text)
    if numbered:
        old = normalize_html(st)
        fresh = normalize_html(numbered)
        common = set(old) & set(fresh)
        if len(common) >= 2 and all(len(old[c]) <= len(fresh[c]) and old[c] == fresh[c][:len(old[c])]
                                    for c in common):
            return numbered
    cur_l, cur_r = shape(st)
    # 줄도 칸도 넉넉한 표는 새 표가 **같은 칸 값이 1cm 안에서 다 맞을 때만** 바꾼다 — lookast 는 크롤 때 「어깨 · 밑단 ·
    # 총장」 세 칸 두 줄만 남기고 「상동 · 소매통 · 소매장」을 잃었다(2026-10-08 재점검 433벌 가슴 결손).
    full = cur_r >= 2 and len(cur_l) >= 3
    def agree(new: dict) -> bool:
        cv = {canon_label(k): v for k, v in st.items() if not str(k).startswith("_") and isinstance(v, list)}
        nv = {canon_label(k): v for k, v in new.items() if not str(k).startswith("_") and isinstance(v, list)}
        return all(len(cv[c]) == len(nv.get(c) or []) and all(
            isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) <= 1 for a, b in zip(cv[c], nv[c]))
            for c in cv if c)
    import crawl_cafe24 as _cc
    for f in (_cc.extract_size_text_forms, _cc.extract_size_table):
        try:
            new = f(text)
        except Exception:
            continue
        if not new:
            continue
        nl, nr = shape(new)
        if full and not (nr == cur_r and agree(new)):
            continue
        if nl >= cur_l and (nr > cur_r or (nr == cur_r and len(nl) > len(cur_l))):
            out = dict(new)
            for k in ("_ranges", "_parts"):
                if k in st:
                    out[k] = st[k]
            return out
    return st


GIRTH_MIN = {"가슴": 75, "허리": 55, "엉덩이": 70, "밑단": 60, "허벅지": 45, "어깨": 75}
# 단면으로 적었다고 믿을 수 있는 아래 끝 — 둘레 매장의 표를 단면으로 다시 볼 때만 쓴다(normalize_html).
# 하의 칸만 — 가슴 · 어깨는 값만으로 둘레인지 단면인지 못 가른다(니트 원피스 가슴 33 · 66 둘 다 그럴듯하다).
HALF_MIN = {"허리": 27, "엉덩이": 38, "밑단": 15, "허벅지": 22}
HALF_MAX = {"허리": 48, "엉덩이": 62, "밑단": 40, "허벅지": 40}   # 위 끝 — crank 「허리 54」는 둘레다


def brand_girth(crawl_dir) -> set[tuple[str, str]]:
    """브랜드×라벨 중 둘레로 재는 것을 값 분포로 가려낸다."""
    import statistics
    vals = defaultdict(list)
    for p in sorted(crawl_dir.glob("*.jsonl")):
        if p.name.startswith("_"):
            continue
        for d in iter_jsonl(p):
            st = d.get("size_table")
            if not isinstance(st, dict):
                continue
            for k, xs in st.items():
                c = canon_label(k)
                if not c or c not in GIRTH_MIN or "둘레" in k:
                    continue
                for x in xs:
                    if isinstance(x, (int, float)):
                        vals[(d["brand_slug"], c)].append(float(x))
    out = set()
    for key, xs in vals.items():
        if len(xs) >= 20 and statistics.median(xs) >= GIRTH_MIN[key[1]]:
            out.add(key)
    return out


def shop_wide_tables(crawl_dir, rows: dict) -> set[tuple[str, str]]:
    """매장 공용 안내표를 가려낸다 — 키링·베레모·청바지·티셔츠가 전부 같은 값을 갖는 것
    (wkndrs·espionage·noice, 가슴 [22,23,…,32], 753벌).
    「같은 표가 여러 벌」만으로는 안 된다 — 색만 다른 같은 옷이 스무 벌인 브랜드가 흔해서 dunst·insilence 까지
    잘렸다(2026-09-04 1차 시도, 1,456벌 손실). 품목 서넛에 걸쳐 같은 표가 나올 때만 공용표로 본다."""
    seen = defaultdict(lambda: [0, set()])
    # 수집기가 이미 「매장 틀」로 버린 표(size_reject — crawl_cafe24.mark_template_tables)는 그 매장의 다른 기록에 남아 있어도
    # 틀이다. 다시 받지 않은 품절 상품은 그 표를 size_table 로 든 채 남는데, 남은 수가 열 벌이 안 되면 아래 잣대를 빠져나간다 —
    # surface-edition INVERT ARGYLE KNIT CARDIGAN 두 벌이 셔츠 틀(총장 75.5 · 76.5 / 어깨 52.5 · 54 — 같은 표 18벌 · 품목 4가지)을
    # 달고 섰다. 그 상품의 글은 「M : 총장 67cm 가슴 57cm 어깨 57cm 소매 58cm」다(2026-12-07 · 창고 전체에서 이 두 벌뿐).
    tpl: set[tuple[str, str]] = set()
    for p in sorted(crawl_dir.glob("*.jsonl")):
        if p.name.startswith("_"):
            continue
        for d in iter_jsonl(p):
            rj = d.get("size_reject")
            if isinstance(rj, dict) and str(rj.get("why") or "").startswith("매장 틀") and isinstance(rj.get("table"), dict) and rj["table"]:
                tpl.add((d["brand_slug"], json.dumps(rj["table"], sort_keys=True, ensure_ascii=False)))
            st = d.get("size_table")
            if not (isinstance(st, dict) and st):
                continue
            r = rows.get((d["brand_slug"], str(d["product_no"])))
            key = (d["brand_slug"], json.dumps(st, sort_keys=True, ensure_ascii=False))
            seen[key][0] += 1
            if r and r.get("category"):
                seen[key][1].add(r["category"])
    return {k for k, (n, cats) in seen.items() if n >= 10 and len(cats) >= 3} | tpl


def shop_wide_browser(brw: dict, rows_by_url: dict) -> set[str]:
    """브라우저가 상품마다 같은 표를 담아 온 것을 가려낸다 — 같은 잣대(품목 셋 이상 × 열 벌 이상).

    브라우저는 탭을 눌러 표를 읽는데, 페이지가 아직 안 바뀌었거나 매장 공용 사이즈 안내를 잡으면
    상품이 달라도 같은 표가 나온다. 한 매장은 252벌이 전부 같은 표였고 또 한 곳은 72벌 중 42벌이
    같았다 — 반팔 가디건 총장이 122.5cm 로 적히는 꼴이다(2026-09-10). 지금은 그 두 매장 모두 서버
    HTML 표가 이겨서 값이 새어 나가진 않았지만, HTML 이 한 번 비면 곧바로 수백 벌이 같은 치수를 단다.
    돌려주는 것: 버려야 할 표의 source_url 집합."""
    seen = defaultdict(lambda: [[], set()])
    for u, d in brw.items():
        t = d.get("size_table_raw")
        if not (isinstance(t, dict) and t):
            continue
        r = rows_by_url.get(u)
        key = (d.get("brand_slug"), json.dumps(t, sort_keys=True, ensure_ascii=False))
        seen[key][0].append(u)
        if r and r.get("category"):
            seen[key][1].add(r["category"])
    bad: set[str] = set()
    for (_, _), (urls, cats) in seen.items():
        if len(urls) >= 10 and len(cats) >= 3:
            bad.update(urls)
    return bad


# 색만 다른 같은 옷 — 소재·사이즈·디테일이 같다(사람 확인 2026-09-04). 한쪽에만 표가 있으면 물려준다.
# 색 이름은 「꾸밈말 + 색」으로 온다 — 라이트 블루·빈티지 블루·워시드 인디고. 꾸밈말은
# 뒤에 색이 따라올 때만 걷어낸다(「빈티지 데님」의 빈티지는 색이 아니라 스타일이다).
# 영문은 낱말 경계를 지킨다 — 경계가 없으면 「Laye(red)」의 red 까지 지운다.
_MOD_KO = r"(?:라이트|다크|딥|페일|빈티지|워시드|멜란지|파스텔|소프트|미디엄)\s*"
_MOD_EN = r"(?:light|dark|deep|pale|vintage|washed|melange|pastel|soft|medium)\s*"
_COLOR_KO = ("아이블랙|아이레드|블랙|화이트|아이보리|베이지|네이비|블루|그레이|차콜|챠콜|카키|올리브|브라운|크림|핑크|레드|"
             "그린|멜란지|샌드|모카|카멜|버건디|퍼플|와인|인디고|토프|스카이|오렌지|옐로우|실버|골드|"
             "민트|라벤더|살몬|라임|마젠타|로즈|토바코|초콜릿|초콜렛|마론|오닉스|에크루|세이지|"
             "피치|버터|오트밀|머스타드|코발트|터콰이즈|라떼|초코|탠")
_COLOR_EN = ("black|white|ivory|beige|navy|blue|grey|gray|charcoal|khaki|olive|brown|cream|pink|red|"
             "green|melange|sand|stone|mocha|camel|burgundy|purple|yellow|orange|silver|gold|wine|"
             "indigo|taupe|ecru|sage|salmon|lime|magenta|rose|onyx|tobacco|chocolate|mint|lavender|"
             "peach|butter|oatmeal|mustard|cobalt|turquoise|latte|apricot|graphite|violet|maroon")
# 색 이름 앞에 붙는 꾸밈머리. 아래 _COLOR 가 쓰므로 그보다 **먼저** 서야 한다
# (꼬리에 남은 말을 떼는 데에도 그대로 쓴다 — color_base 끝부분).
COLOR_HEAD = {
    "ash", "애쉬", "dusty", "더스티", "dust", "더스트", "smoke", "스모크", "mid", "미드",
    "sky", "forest", "off", "오프", "moss", "french", "프렌치", "greyish", "misty", "미스트",
    "warm", "mix", "wood", "blossom", "baby", "크로우", "sax", "slate", "drab", "드랩",
    "coral", "oat", "oak", "indi", "ocean", "dove", "midnight", "pure", "fog", "steel",
    "oyster", "soap", "royal", "로열", "milk", "jade", "powder", "bean",
}

# 낱말 경계는 꾸밈말 「앞」에 둔다 — 뒤에 두면 「LIGHTPINK」의 pink 가 t 뒤라서 막힌다.
#
# 영문은 색 낱말을 **붙여 쓰는** 꼴이 흔한데(skyblue · greybeige · offwhite) 한 낱말만
# 보면 앞뒤 경계에 걸려 하나도 안 떨어졌다. 그래서 같은 옷의 형제 가운데 하나만 묶음에서
# 빠졌다 — depound 「… hairband - brown/pink」는 cg=4006 인데 「- skyblue」만 없었다
# (2026-09-22 전수: 형제 둘 이상 22,184묶음 중 124묶음이 이 꼴).
# 고침 둘: ① 색 낱말이 이어 붙은 것을 한 덩이로 본다 `(?:색)+` (greybeige = grey+beige)
#          ② 꾸밈머리(sky · off · royal …)가 **붙어** 와도 받는다. COLOR_HEAD 는 색을 뗀
#             뒤 꼬리에만 쓰여서 skyblue 처럼 붙은 것은 거기까지 가지도 못했다.
# 「blackberry」·「greenhouse」는 여전히 안 걸린다 — berry·house 가 색이 아니라 `(?![a-z])` 가 막는다.
_HEAD_EN = "|".join(sorted((h for h in COLOR_HEAD if h.isascii() and h.isalpha()),
                           key=len, reverse=True))
_COLOR = re.compile(
    rf"[\s_\-\(\[/]*(?:(?:{_MOD_KO})?(?:{_COLOR_KO})"
    rf"|(?<![a-z])(?:{_MOD_EN})?(?:{_HEAD_EN})?(?:{_COLOR_EN})+(?![a-z]))[\s_\-\)\]/]*",
    re.I)

# 색 목록을 여기에 또 적어 두면 수집기와 어긋난다. 실제로 어긋났다 — 오늘 수집기에 넣은
# 머드·탠·브릭이 여기엔 없어서 frizmworks 「_ mud」와 「_ tan」이 다른 옷으로 보였고,
# 사람이 사이즈를 적어 준 한 벌이 형제에게 안 물려갔다(2026-09-05). 수집기 어휘를 가져다 쓴다.
try:
    import crawl_cafe24 as _cc
    _EXTRA_KO, _EXTRA_EN = [], []
    for _vals in _cc.COLOR_VOCAB.values():
        for _a in _vals:
            _a = _a.strip().lower()
            if not _a or len(_a) < 2:
                continue
            (_EXTRA_KO if re.fullmatch(r"[가-힣]+", _a) else
             _EXTRA_EN if re.fullmatch(r"[a-z][a-z ]*", _a) else []).append(_a)
    if _EXTRA_KO or _EXTRA_EN:
        _ko = "|".join(sorted(set(_COLOR_KO.split("|")) | set(_EXTRA_KO), key=len, reverse=True))
        _en = "|".join(re.escape(x) for x in sorted(set(_COLOR_EN.split("|")) | set(_EXTRA_EN),
                                                    key=len, reverse=True))
        _COLOR = re.compile(
            rf"[\s_\-\(\[/]*(?:(?:{_MOD_KO})?(?:{_ko})"
            rf"|(?<![a-z])(?:{_MOD_EN})?(?:{_en})(?![a-z]))[\s_\-\)\]/]*", re.I)
except Exception:
    pass

# 색 이름의 **앞부분** — 「더스트 핑크」의 더스트, 「애쉬그레이」의 애쉬. 뒤의 색은 이미
# 지우는데 앞부분을 몰라 이름이 달라지고, 같은 옷의 다른 색이 형제로 안 묶였다.
#
# 자동으로는 못 골랐다. 네 가지 잣대를 다 재 보고 버렸다(꼬리말 빈도 · 색 칸이 다른가 ·
# 치수표가 같은가 · 여러 색 앞에 붙는가). 까닭은 하나다 — 색이 늘 이름 끝에 오니
# **그 앞 낱말은 무엇이든** 여러 색 앞에 선다. 그래서 후보를 뽑아 점검표로 굽고
# 사람이 골랐다(2026-09-20, 50개 중 46개가 색 · 7개가 아님).
#
# 사람이 「아님」으로 고른 것도 적어 둔다 — 다음에 또 후보로 올라오지 않게:
#     every(라인 이름) · mini(크기) · restock(재입고) · dot(무늬) · classic · organ · squid



# 표 물려주기 · 이름 줄 복구 등 여러 자리에서 같은 이름을 묻는다.
# 정규식을 거쳐 정리한 이름은 canon_label 과 같은 까닭으로 담아 둔다.
@lru_cache(maxsize=1 << 18)
def color_base(name: str) -> str:
    """색과 판매 안내를 뗀 이름. 시즌·품번·라인·성별·크기 표지는 남긴다."""
    name = name or ""
    parts = []
    start = 0
    for m in BRACKET.finditer(name):
        parts.append(_COLOR.sub(" ", name[start:m.start()]))
        word = token_text(m[0][1:-1])
        kind = token_class(word)
        # 색으로만 이루어진 괄호도 뗀다. 모르는 문구는 옷을 구분할 수 있다.
        rest = _COLOR.sub("", word).strip()
        color = not rest or (rest != word and (rest in COLOR_HEAD or _size_color(word.upper())))
        if kind not in NOISE and (kind or not color):
            # 「GREY CHECK」와 「YELLOW CHECK」는 색만 떼고 체크 표지는 남긴다.
            if not kind and rest == "check" and word.endswith(" check"):
                word = rest
            parts.append(f" [{word}] ")
        start = m.end()
    parts.append(_COLOR.sub(" ", name[start:]))
    out = re.sub(r"[^0-9A-Za-z가-힣\[\]]+", " ", "".join(parts)).strip().lower()
    # 색을 지우고 끝에 남은 말만 뗀다. 괄호 안에 남긴 표지는 건드리지 않는다.
    words = out.split()
    while len(words) > 1 and words[-1] in COLOR_HEAD:
        words.pop()
    return " ".join(words)


WRONG = DATA / "size_wrong.csv"   # 지금 표가 다른 상품 값인데 매장이 이 상품 실측은 안 적은 것 — 표를 지운다


def load_wrong(rows=()) -> set[str]:
    """data/size_wrong.csv(링크, 왜) — 표를 **지워야** 하는 상품.

    셋업 짝(lartisan-3376 자켓에 슬랙스 표) · 매장이 다른 상품 표를 복사해 둔 것(lmood-3861 니트 집업에 트렌치 표)처럼
    지금 값이 틀렸는데 이 상품의 진짜 실측은 어디에도 없는 경우다(2026-10-08 Claude 판독에서 「기존 표는 다른 상품 값」).
    manual_sizes 는 덮어쓰기만 할 수 있어 따로 둔다. 형제 물려주기도 막는다 — 그 형제 표가 바로 틀린 값의 출처일 수 있다.
    """
    if not WRONG.exists():
        return set()
    from crawl_cafe24 import _manual_product_key

    with WRONG.open(encoding="utf-8-sig") as f:
        wrong = {(r.get("링크") or "").strip() for r in csv.DictReader(f)} - {""}
    # 같은 매장의 상품번호가 주소와 상품표에서 모두 맞고 후보가 하나일 때만 이전 주소를 잇는다.
    candidates = defaultdict(list)
    for row in rows:
        url = row["source_url"]
        key = _manual_product_key(url)
        if key and key[1] == str(row["product_no"]):
            candidates[key].append(url)
    for url in tuple(wrong):
        matches = candidates.get(_manual_product_key(url), ())
        if len(matches) == 1:
            wrong.add(matches[0])
    return wrong


# ── 사이즈가이드 창의 글에서 읽은 표가 모델 몸 치수뿐일 때 — sizefix4(2026-12-09) ─────────────────────────────
# 버튼이 여는 창의 글(pagesize · sizeguide)에는 옷 표 없이 모델 정보만 실린 매장이 있다:
#     Robert: L size fitting
#     Height 177 / Chest 88 / Waist 71 / Hip 83
#     An: M size fitting
#     Height 171 / Chest 82 / Waist 62 / Hip 87          (thevinylhouse 287)
# 창 갈래(parse_pair_rows)는 이 두 줄을 「가슴 88 · 82 / 허리 71 · 62 / 엉덩이 83 · 87」 두 사이즈짜리 표로 읽는다. OCR 글은
# blank_model_lines 가 모델 줄을 먼저 지우지만 창의 글에는 그 문이 없었다. 그 결과
#   · 상의 10벌(thevinylhouse 287 · 288 · 289 · 295 · 296 · 319 · 320 · 325 · 326 · 327)에 모델 몸 둘레가 실측으로 섰고(출처 sizeguide),
#   · 하의 4벌(299 · 300 · 303 · 305)은 그 표가 **OCR 표를 가린 뒤**(창 표가 라벨 둘을 채워 그림 글을 안 본다) blank_bottom_model 에서
#     통째로 지워져, 그림 글에 멀쩡한 표(「총장 101 104 107 / 허리 38 41 44 …」)가 있는데도 빈 옷이 됐다.
# 창 표의 **모든 값**이 같은 글의 모델 줄(키 + 몸 낱말 둘 이상)에 적힌 수(또는 halve_girth_lines 가 접은 그 절반)이고 칸도
# 가슴 · 허리 · 엉덩이뿐이면 옷 표가 아니다 — 버리고 다음 갈래(크리마 · 그림 글)로 넘긴다. 값이 하나라도 모델 줄 밖의 수면
# 건드리지 않는다(옷 표와 모델 줄이 함께 실린 창 — sinoon · loeil · soft-seoul 1,100여 벌 — 은 그대로다).

def model_only_table(text: str, cols: dict) -> bool:
    """창의 글에서 읽은 표가 그 글의 모델 몸 치수로만 이루어졌나."""
    if not cols or not set(cols) <= {"가슴", "허리", "엉덩이"}:
        return False
    return bool(cols) and not _without_model_cells(cols, text, folded=True)


def _without_model_cells(table: dict, text: str, *, folded: bool = False, cached: bool = False) -> dict:
    """모델 구간에만 근거가 있는 칸을 비운다. 같은 옷 실측이 원문에 있으면 남긴다."""
    body: dict[str, set] = defaultdict(set)
    for _, _, _, pairs in model_runs(text):
        for label, value in pairs:
            body[label].add(value)
            if folded:
                body[label].add(value / 2)
    if not body:
        return table
    suspect = {key: body.get(canon_label(key)) for key in table if not key.startswith("_")}
    if not any(nums and any(v in nums for v in table[key]) for key, nums in suspect.items()
               if isinstance(table[key], list)):
        return table

    import crawl_cafe24 as cc
    cleaned = blank_model_runs(text)
    garment: dict[str, set] = defaultdict(set)
    # 같은 치수의 옷 값도 있으면 남긴다. 저장 표에만 있는 값은 원문 표와 연결된 경우에만 고친다.
    for match in cc.SIZE_RX.finditer(cc.decimal_commas(cleaned)):
        label = canon_label(match[1])
        if label:
            garment[label].update(float(value) for value in re.findall(NUM, match[2]))
    for parse in (cc.extract_size_text_forms, cc.extract_size_table):
        for key, values in parse(cleaned).items():
            label = canon_label(key)
            if label:
                garment[label].update(value for value in values if isinstance(value, (int, float)))
    if cached:
        axes = {canon_label(key): values for key, values in table.items()
                if not key.startswith("_") and isinstance(values, list) and canon_label(key)}
        model_only = all(label in body and all(v is None or v in body[label] for v in values)
                         for label, values in axes.items())
        anchored = sum(any(v in garment[label] for v in values) for label, values in axes.items())
        names = table.get("_names") or []
        if model_only and names and all(MODEL_HEIGHT.fullmatch(str(name).strip()) for name in names):
            return {}  # 「Height 177 · Height 166」은 옷의 사이즈 이름이 아니다.
        # 별도 HTML 표의 값이 모델 수와 우연히 같을 수 있다. 같은 상세 글에서 다른 옷 치수가
        # 확인되어야 손본다. 사이즈 이름이 있는 저장 표에는 확인된 옷 항목을 두 개 요구한다.
        if anchored < (2 if names else 1) and not (model_only and not names):
            return table
    if folded:
        for values in garment.values():
            values.update([value / 2 for value in values])
    out = dict(table)
    for key, nums in suspect.items():
        values = table[key]
        if not nums or not isinstance(values, list):
            continue
        known = garment[canon_label(key)]
        bad = nums - known
        if not any(v in bad for v in values):
            continue
        if cached and not known and any(v is not None and v not in bad for v in values):
            continue  # 표의 다른 사이즈와 모델값 일치만으로는 어느 칸인지 알 수 없다
        keep = [None if v in bad else v for v in values]
        if any(v is not None for v in keep):
            out[key] = keep
        else:
            del out[key]
    return out


def _rows_of(sz: dict) -> int:
    return max((len(v) for v in sz.values() if isinstance(v, list)), default=0)


def _keeps_size_cells(new: dict, new_names: list | None, old: dict, old_names: list | None) -> bool:
    """다른 출처의 표는 기존 실측을 같은 호수와 칸에서 확인할 수 있어야 받는다."""
    if not old:
        return True
    if not old.keys() <= new.keys():
        return False
    old_n, new_n = _rows_of(old), _rows_of(new)
    if old_names and new_names:
        a = [str(n).strip().upper() for n in old_names]
        b = [str(n).strip().upper() for n in new_names]
        if (len(a) != old_n or len(b) != new_n or len(set(a)) != len(a)
                or len(set(b)) != len(b) or not set(a) <= set(b)):
            return False
        positions = [b.index(n) for n in a]
    elif not old_names:
        if old_n == new_n:
            positions = list(range(old_n))
        elif old_n == 1:
            # 이름 없는 한 줄도 겹치는 값이 한 호수에만 맞으면 이어 볼 수 있다.
            positions = [j for j in range(new_n) if all(
                not values or values[0] is None or
                (j < len(new[c]) and new[c][j] is not None and abs(values[0] - new[c][j]) <= 1)
                for c, values in old.items())]
            return len(positions) == 1
        else:
            return False
    else:
        return False
    return all(x is None or (j < len(new[c]) and new[c][j] is not None and abs(x - new[c][j]) <= 1)
               for c, values in old.items() for x, j in zip(values, positions))


def _can_replace_size_source(new: dict, new_names: list | None, old: dict, old_names: list | None) -> bool:
    """두 실측표가 맞물릴 때만 기존 호수와 축을 보호한다.

    이름 없는 수 하나는 상품 설명의 숫자일 수 있다. 같은 호수의 치수 두 칸이
    들어맞으면 같은 표로 보고, 새 표를 골라도 기존 실측이 남는지 확인한다.
    """
    if not old_names or not new_names or len(old_names) != _rows_of(old) or len(new_names) != _rows_of(new):
        return True
    before = [str(n).strip().upper() for n in old_names]
    after = {str(n).strip().upper(): i for i, n in enumerate(new_names)}
    if len(set(before)) != len(before) or len(after) != len(new_names):
        return True
    matches = 0
    for label in old.keys() & new.keys():
        for index, value in enumerate(old[label]):
            target = after.get(before[index])
            if (value is not None and target is not None and target < len(new[label])
                    and new[label][target] is not None and abs(value - new[label][target]) <= 1):
                matches += 1
                if matches == 2:
                    return _keeps_size_cells(new, new_names, old, old_names)
    return True


_DRAWFIT_HEAD = re.compile(
    r"^(?:[-(]*cm\)?\s*|-\s*)?[총종]장\s+"
    r"(어깨\s+가슴\s+(?:소매통|암홀)\s+소매(?:길이)?|허리\s+엉덩이\s+허벅지\s+밑단\s+밑위)$", re.I)
_DRAWFIT_ROW = re.compile(r"^(×|(?:XS|S|M|L|XL|XXL)|[PR][1-3]\((?:XS|S|M|L)\))\s+(.+)$", re.I)


def _drawfit_extend_rows(text: str, names: list, sizes: dict, options: str) -> tuple[list, dict]:
    """읽힌 행과 같은 치수 머리말 밑의 빠진 행만 붙인다. 깨진 숫자와 서로 다른 값은 비워 둔다."""
    if not names or len(names) < 2 or not sizes or not all(len(v) == len(names) for v in sizes.values()):
        return names, sizes
    options = [o.strip().upper() for o in options.split("|")]
    current = {n.upper(): i for i, n in enumerate(names)}
    blocks = []
    for match in re.finditer(r"(?m)^.*[총종]장.*$", text):
        head = _DRAWFIT_HEAD.fullmatch(match.group().strip())
        if not head:
            continue
        labels = ["총장"] + ["소매길이" if c == "소매" else c for c in head[1].split()]
        if not sizes.keys() <= set(labels):
            continue
        block = {}
        skipped = False
        for line in text[match.end():].strip().splitlines()[:8]:
            line = line.strip().upper()
            if line in ("", "CM", "(CM)"):
                continue
            row = _DRAWFIT_ROW.fullmatch(line)
            if not row:
                if not block or skipped or not re.match(r"^[|Ｌ]", line):
                    break
                skipped = True
                continue
            cells = row[2].split()
            if len(cells) != len(labels) or row[1] in block:
                break
            block[row[1]] = {
                c: float(v) if re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]+)?", v) and RANGES[c][0] <= float(v) <= RANGES[c][1] else None
                for c, v in zip(labels, cells) if c in sizes
            }
        if block:
            blocks.append(block)
    if set(options) == {"S", "M", "L", "XS_SHORT P1", "S_SHORT P2", "M_SHORT P3"}:
        wanted = ["P1(XS)", "P2(S)", "P3(M)", "R1(S)", "R2(M)", "R3(L)"]
        keys = [n[:2] for n in wanted]
    elif len(options) == len(set(options)) == 3 and set(options) == {"M", "L", "XL"}:
        wanted = keys = ["M", "L", "XL"]
    else:
        return names, sizes
    if not current.keys() < set(keys):
        return names, sizes
    # 같은 이름, 총장과 다른 한 칸이 맞는 행이 둘 이상 있어야 표를 이어 읽는다.
    def agrees(name, row):
        i = current[name]
        return row.get("총장") == sizes["총장"][i] and row.get("총장") is not None and any(
            c != "총장" and v[i] is not None and v[i] == row.get(c) for c, v in sizes.items()
        )

    if "총장" not in sizes:
        return names, sizes
    anchored = [block for block in blocks if sum(agrees(n.split("(")[0], row)
                for n, row in block.items() if n.split("(")[0] in current) >= 2]
    if not anchored:
        return names, sizes
    extra = defaultdict(list)
    for block in blocks:
        # 기장 표는 P/R 머리표를 함께 확인한 경우에만 서로 다른 표를 잇는다.
        short_block = len(wanted) == 6 and list(block) == wanted[:3]
        if block not in anchored and not short_block:
            continue
        for name, row in block.items():
            if name == "×" and keys == ["M", "L", "XL"] and list(block) == ["M", "L", "×"] and block in anchored:
                name = "XL"
            if name in wanted:
                extra[name].append(row)
    if any(n not in current and w not in extra for n, w in zip(keys, wanted)):
        return names, sizes
    def recovered(name, label):
        values = {row[label] for row in extra[name] if row[label] is not None}
        return values.pop() if len(values) == 1 else None

    extended = {}
    for c, values in sizes.items():
        padded = [values[current[n]] if n in current else recovered(w, c) for n, w in zip(keys, wanted)]
        known = [v for v in padded if v is not None]
        if len(wanted) == 3 and any(b < a - 1 for a, b in zip(known, known[1:])):
            # 이번에 읽은 한 칸 때문에 두 칸이 서 있던 축을 통째로 버리지 않는다.
            padded = [values[current[n]] if n in current else None for n in keys]
        extended[c] = padded
    return wanted, extended


def _sg_better(new: dict, old: dict) -> bool:
    """창의 표가 있고 기존 표가 비었으면 받는다. 기존 라벨을 모두 두고 라벨 수나 사이즈 줄 수가 늘어도 받는다.
    기존 라벨이 빠지면 라벨 수가 늘고 줄 수가 줄지 않을 때만 받는다(예전 규칙 「칸이 더 많으면」과 같은 쪽)."""
    if not new:
        return False
    if not old:
        return True
    rn, ro = _rows_of(new), _rows_of(old)
    if set(old) <= set(new) and (len(new) > len(old) or rn > ro):
        return True
    return len(new) > len(old) and rn >= ro


# 옷 갈래에 없는 칸 — 상의에 허리 · 엉덩이가 붙으면 거의 모델 몸 치수다(nick-nicole 민소매 「허리 29 · 엉덩이 43.5」,
# mooneed 가디건 「허리 30」 — 2026-10-08 fill_gaps 첫 판에서 1,000벌 가까이 붙었다). 하의에 가슴 · 어깨도 같다.
_GAP_BLOCK = {
    "tops": {"허리", "엉덩이", "허벅지", "밑위", "뒤밑위"},
    "outer": {"허리", "엉덩이", "허벅지", "밑위", "뒤밑위"},
    "bottoms": {"가슴", "어깨", "소매길이", "화장", "소매통", "소매단", "암홀"},
    "skirt": {"가슴", "어깨", "소매길이", "화장", "소매통", "소매단", "암홀", "허벅지", "밑위", "뒤밑위"},
    "dress": {"허벅지", "밑위", "뒤밑위"},
}


def fill_gaps(sizes: dict, cands: list, cat: str | None = None) -> dict:
    """빠진 칸만 다른 표에서 붙인다(부르는 자리 주석). 줄 수가 같고, 겹치는 칸이 둘 이상이며, 그 칸들의 값이
    사이즈마다 1cm 안에서 같을 때만. 견줄 수 있는 값이 한 쌍도 없으면 붙이지 않는다.
    이미 있는 칸은 건드리지 않는다. 옷 갈래에 없는 칸(_GAP_BLOCK)은 붙이지 않는다."""
    block = _GAP_BLOCK.get(cat or "", set())
    rows = _rows_of(sizes)
    out = dict(sizes)
    for c in cands:
        if not c or _rows_of(c) != rows:
            continue
        shared = [x for x in sizes if x in c and isinstance(sizes[x], list) and isinstance(c[x], list)]
        if len(shared) < 2:
            continue
        ok = True
        compared = False
        for x in shared:
            if len(sizes[x]) != len(c[x]):
                ok = False
                break
            for a, b in zip(sizes[x], c[x]):
                if a is None or b is None:
                    continue
                if not isinstance(a, (int, float)) or not isinstance(b, (int, float)) or abs(a - b) > 1:
                    ok = False
                    break
                compared = True
            if not ok:
                break
        if not ok or not compared:
            continue
        for x, v in c.items():
            if x not in out and x not in block and not str(x).startswith("_") and isinstance(v, list) and len(v) == rows \
                    and any(isinstance(y, (int, float)) for y in v):
                out[x] = v
    return out


def patch_axis(fix: dict, prev: dict, cat: str | None = None) -> dict:
    """한 칸짜리 검수 줄(fix — manual_axis_fixes 주석)을 덮이는 기계 표(prev)에 얹는다. 그 칸은 사람 값으로 갈고 나머지 칸은
    기계 표 그대로 둔다. 줄 수가 같을 때만 · 빈 칸이 섞인 축과 옷 갈래에 없는 칸(_GAP_BLOCK)은 붙이지 않는다.
    칸 차례는 기계 표 그대로다(없던 칸이면 끝). 붙일 것이 없으면 fix 를 그대로 돌려준다."""
    (lab, vals), = fix.items()
    if not prev or _rows_of(prev) != len(vals) or not all(isinstance(x, (int, float)) for x in vals):
        return fix
    block = _GAP_BLOCK.get(cat or "", set())
    out = {}
    for c, v in prev.items():
        if c == lab:
            out[c] = vals
        elif c not in block and not str(c).startswith("_") and isinstance(v, list) and len(v) == len(vals) \
                and all(isinstance(x, (int, float)) for x in v):
            out[c] = v
    out.setdefault(lab, vals)
    return out if len(out) > 1 else fix


def _sg_adds(new: dict, old: dict, same_ok: bool = False) -> bool:
    """넉넉한 표(old)를 창의 표(new)로 갈아 끼울 만한가 — 지금 칸을 다 갖고 칸이 늘며, 사이즈 줄 수가 같고
    같은 칸의 값이 사이즈마다 1cm 안에서 맞을 때만(다른 표로 바꾸지 않는다)."""
    if not new or not old or not (set(old) <= set(new) if same_ok else set(old) < set(new)) or _rows_of(new) != _rows_of(old):
        return False
    for c, v in old.items():
        w = new.get(c)
        if not isinstance(v, list) or not isinstance(w, list) or len(v) != len(w):
            return False
        for a, b in zip(v, w):
            if a is None and b is None:
                continue
            if not isinstance(a, (int, float)) or not isinstance(b, (int, float)) or abs(a - b) > 1:
                return False
    return True


def load_llm() -> dict[str, dict]:
    """data/llm/size.jsonl"""
    got: dict[str, dict] = {}
    lines = []
    for name in ("size.jsonl", "size2.jsonl"):     # size2 = 2026-10-17 검수 다시 읽기 — 뒤가 이긴다
        p = DATA / "llm" / name
        if p.exists():
            lines += p.read_text(encoding="utf-8").splitlines()
    for l in lines:
        if not l.strip():
            continue
        o = json.loads(l)
        x = o.get("out") or {}
        names = [str(n).strip() for n in (x.get("names") or []) if str(n).strip()]
        names = [re.sub(r"(?i)\s*size\s*", "", n).strip() or n for n in names]      # 「48 SIZE」 → 48
        if not names or (x.get("unit") or "cm") != "cm":
            continue
        sizes = {}
        for k, v in (x.get("rows") or {}).items():
            lab = canon_label(str(k).strip())
            try:
                nums = [float(t) for t in v]
            except (TypeError, ValueError):
                continue
            if lab and len(nums) == len(names) and all(0 < t < 300 for t in nums):
                sizes[lab] = nums
        if sizes:
            got[o["u"]] = {"size_names": names, "sizes": sizes, "conf": x.get("conf") or ""}
    return got


def _axis_fit(cur: list, new: list) -> float:
    """cur 칸이 new 칸에 들어맞는 배율 — 1(그대로) · 2(new 가 둘레, cur 가 단면) · 0(안 맞음)."""
    if _within(cur, new):
        return 1
    if _within([a * 2 if a is not None else None for a in cur], new):
        return 2
    return 0


def _llm_table(cur: dict, ent: dict) -> dict | None:
    """다시 읽은 표(ent)로 바꿀 수 있으면 그 표 — 겹치는 칸 절반 넘게, 둘 이상이 들어맞아야 한다.
    둘레로 읽힌 칸은 지금 표처럼 단면으로 반을 낸다. 안 맞는 칸은 뺀다."""
    same = [k for k in ent["sizes"] if k in cur["sizes"]]
    fit = {k: _axis_fit(cur["sizes"][k], ent["sizes"][k]) for k in same}
    ok = [k for k in same if fit[k]]
    if not same or len(ok) < min(2, len(same)) or len(ok) * 2 <= len(same):
        return None
    sizes = {}
    for k, v in ent["sizes"].items():
        if k in fit and not fit[k]:
            continue
        sizes[k] = [round(t / fit.get(k, 1), 1) for t in v]
    # 매장 표가 어깨 칸에 소매 값을 베낀 것(노이어 하이넥 자켓 어깨 74.9 = 소매 74.9)
    if sizes.get("어깨") and sizes.get("어깨") == sizes.get("소매길이") and max(sizes["어깨"]) > 65:
        del sizes["어깨"]
    return {"size_names": ent["size_names"], "sizes": sizes}


def _within(cur: list, new: list) -> bool:
    """cur 값이 new 안에 차례대로(1cm 안) 다 들어 있나 — 빠진 줄은 괜찮다."""
    j = 0
    for a in cur:
        if a is None:
            continue
        while j < len(new) and abs(new[j] - a) > 1:
            j += 1
        if j == len(new):
            return False
        j += 1
    return True


def load_manual(url_brands: dict[str, str] | None = None) -> dict[str, dict]:
    """data/manual_sizes.csv — 사람이 매장 그림을 보고 옮겨 적은 실측.

    왜 필요한가: 매장이 사이즈표를 자바스크립트 탭 안 그림으로만 두면(etce 「SIZE GUIDE」)
    서버 HTML 에도 상세 그림 목록에도 없다. 브라우저를 붙일 값어치가 없는 몇 벌은 사람이
    보고 적는 편이 빠르다(2026-09-05 사람이 etce 두 벌을 그렇게 넘겨 줬다).

    한 줄이 한 라벨이다:  링크, 사이즈이름, 항목, 값, 왜, 부위
      https://etce.kr/...963/, S·M·L, 총장, 102·104·106, 사이즈가이드 그림,

    값의 「43~48」은 ranges 로 보존하며, 단일 수와 섞여도 사이즈 자리를 지킨다.

    「부위」는 세트(셋업)처럼 한 상품에 표가 둘일 때만 쓴다 — 비우거나 「상의」면 기본 표,
    「하의」면 size_parts 로 따로 나간다(앱 세션과 정한 모양 2026-09-24, SIZE_PARTS 주석).
    「품목」은 상품 품목(subtype)과 같은 말(팬츠 · 숏팬츠 · 스커트 · 탑 …). 하의 줄에 쓰면 하의 표의
    품목(앱이 긴바지·반바지 핏 기준을 가른다), 상의 줄에 쓰면 세트의 상의 표 품목이다(앱 세션 2026-09-24·25).
    """
    if not MANUAL.exists():
        return {}
    # (링크, 부위) → 이름 묶음 목록. 같은 상품에 이름 묶음이 여럿이면(30L · 32L 기장, 카디건 · 나시) 이어 붙인다 —
    # 예전에는 첫 묶음 이름에 뒤 묶음 값이 덮여 30L 자리에 32L 총장이 섰다(anotheroffice 1941, 앱 QA 2026-10-25).
    tabs: dict[tuple[str, str], list[dict]] = {}
    girth: dict[tuple[str, str], set] = {}
    brand: dict[str, str] = {}
    for r in csv.DictReader(MANUAL.open(encoding="utf-8-sig")):
        part = (r.get("부위") or "").strip()
        part = "" if part == "상의" else part
        url = (r.get("링크") or "").strip()
        if url and url_brands is not None:
            slug = (r.get("브랜드") or "").strip()
            if url_brands.setdefault(url, slug) != slug:
                url_brands[url] = ""
        lab = canon_label((r.get("항목") or "").strip()) or (r.get("항목") or "").strip()
        vals = [v.strip() for v in re.split(r"[·|]", r.get("값") or "")]
        names = [v.strip() for v in re.split(r"[·|]", r.get("사이즈이름") or "") if v.strip()]
        if not url or not lab or all(v in ("", "-") for v in vals):
            continue
        try:
            spans = [RANGE_RX.fullmatch(v) for v in vals]
            # 수기 표의 빈 값과 하이픈은 그 사이즈만 빈 칸으로 남긴다.
            nums = [None if m or v in ("", "-") else float(v) for v, m in zip(vals, spans)]
            rngs = [[float(x.replace(",", ".")) for x in m.groups()] if m else None for m in spans]
            if any(v and v[0] >= v[1] for v in rngs):
                raise ValueError
        except ValueError:
            print(f"   manual_sizes.csv — 숫자가 아닌 값 {vals} ({url})")
            continue
        brand.setdefault(url, (r.get("브랜드") or "").strip())
        groups = tabs.setdefault((url, part), [])
        if "둘레" in (r.get("항목") or ""):
            # 「허리둘레 69.5 · 72 …」 — 항목이 둘레라고 못박은 줄. 값은 원문 그대로 두고(수기 원칙) 표시만 남겨
            # export 가 그 칸을 「확인 필요」로 흐리게 한다(roem 6378 · mardi-mercredi 9033 엉덩이둘레 68 · 72 · 76 — 코덱스
            # 사이즈 범위 감사 2026-10-28: 단면 라벨에 둘레 수치가 그대로 18줄).
            girth.setdefault((url, part), set()).add(lab)
        g = _manual_group(groups, names)
        if g is None:
            g = {"names": names, "sizes": {}, "ranges": {}}
            groups.append(g)
        idx = g.get("_idx")        # 묶음의 일부 이름만 적은 줄 — 그 자리에만 넣는다
        if idx:
            row = g["sizes"].setdefault(lab, [None] * len(g["names"]))
            for i, v in zip(idx, nums):
                row[i] = v
            if any(rngs) or lab in g["ranges"]:
                row = g["ranges"].setdefault(lab, [None] * len(g["names"]))
                for i, v in zip(idx, rngs):
                    row[i] = v
            g.pop("_idx")
        else:
            g["sizes"][lab] = nums
            if any(rngs):
                g["ranges"][lab] = rngs
            else:
                g["ranges"].pop(lab, None)
        t = (r.get("품목") or "").strip()
        # 상의 줄의 품목도 싣는다 — 세트는 상품 품목이 하의(ronron-7966 「스커트」)라 앱이 상의 표를 어느
        # 핏 묶음과 견줄지 모른다(앱 세션 2026-09-25). export 가 세트일 때만 내보낸다.
        if t:
            g["t"] = t
    # 짧은 라벨 때문에 다른 라벨의 값·사이즈를 자르지 않는다.
    # 수기 오류·누락은 원본에서 고칠 일이며, 여기서 추정하거나 덮어쓰지 않는다.
    built: dict[tuple[str, str], dict] = {}
    for (u, part), groups in tabs.items():
        names, sizes, ranges, t = [], {}, {}, None
        # 같은 표를 이름만 달리 두 번 적은 묶음(aaran 342 「mint」 · 「FREE」)은 하나만
        groups = [g for i, g in enumerate(groups) if all((g["sizes"], g["ranges"]) != (h["sizes"], h["ranges"]) for h in groups[:i])]
        for g in groups:
            n = max([len(g["names"])] + [len(v) for v in g["sizes"].values()])
            for lab in g["sizes"]:
                sizes.setdefault(lab, [None] * len(names))
            for lab, row in sizes.items():
                got = g["sizes"].get(lab, [])
                # 이름이 있는 묶음만 칸을 맞춘다 — 이름 없는 표는 짧은 라벨을 그대로 둔다
                row.extend(got + [None] * (n - len(got)) if len(groups) > 1 else got)
            for lab in g["ranges"]:
                ranges.setdefault(lab, [None] * len(names))
            for lab, row in ranges.items():
                got = g["ranges"].get(lab, [])
                row.extend(got + [None] * (n - len(got)))
            names += g["names"] or ([""] * n if len(groups) > 1 else [])
            t = t or g.get("t")
        for lab in list(sizes):
            # 이름이 모두 있는 묶음은 뒤쪽 빈 칸을 남긴다 — 세트의 둘째 옷(나시 · 민소매)에 없는 어깨 · 소매를 잘라 내면
            # 줄마다 길이가 달라진다(etmon 「FREE SIZE(가디건) · FREE SIZE(나시)」의 어깨 [34] — 코덱스 감사 sizes.shape 21건, 2026-10-27).
            # 자리는 그대로라 값은 같고, 줄 길이만 이름 수에 맞는다.
            if len(groups) == 1 or (names and all(names)):
                continue
            while sizes[lab] and sizes[lab][-1] is None:
                sizes[lab].pop()
        gl = sorted(girth.get((u, part), set()) & set(sizes))
        built[u, part] = {"brand_slug": brand[u], "source": "manual", "size_names": names or None,
                          "sizes": {c: v for c, v in sizes.items() if any(x is not None for x in v)},
                          **({"ranges": ranges} if ranges else {}), **({"t": t} if t else {}),
                          **({"girth": gl} if gl else {})}
    acc: dict[str, dict] = {}
    for (u, part), e in built.items():
        if not part:
            acc[u] = e
    for (u, part), e in built.items():
        if not part:
            continue
        if u not in acc:
            if part == "하의":
                # 하의 표만 있으면 그게 기본 표다 — size_parts 는 「기본 = 상의」일 때만 뜻이 있다
                acc[u] = e
            continue
        if e["sizes"] == acc[u]["sizes"] and e.get("ranges") == acc[u].get("ranges"):
            continue    # 기본 표를 그대로 베낀 하의 줄 — 같은 표가 두 번 떴다(앱 세션 2026-10-23, 25벌)
        # 「하의」 말고 다른 부위 이름은 구성품 탭이다(2팩 티셔츠 + 슬리브리스, 슬리브리스 + 볼레로 — 앱 QA 2026-10-25)
        acc[u].setdefault("size_parts", []).append(
            {"part": part, **({"t": e["t"]} if e.get("t") else {}), "size_names": e["size_names"], "sizes": e["sizes"],
             **({"ranges": e["ranges"]} if e.get("ranges") else {}), **({"girth": e["girth"]} if e.get("girth") else {})})
    return acc


def manual_axis_fixes() -> set[str]:
    """manual_sizes.csv 에서 **한 줄뿐인 「검수」 줄**의 링크 — 표가 아니라 기계 표의 한 칸을 바로잡은 줄이다.

    코덱스 검수(2026-10-18)는 매장 표와 기계 표를 대 보고 틀린 칸만 한 줄로 적었다 — mango-many-please 159벌 「매장 본문 몸판
    밑단 복원: 소매밑단을 밑단으로 오인」, massnoun 「엉덩이 단면으로 명시한 값을 잘못 절반 처리함」, lmood 「총장 53,7 을 53 으로
    잘못 절단」. 그런데 수기는 표를 **통째로** 덮고, 빠진 칸 붙이기(fill_gaps)는 겹치는 칸이 둘 이상이어야 해서 한 줄짜리에는
    한 번도 붙지 않았다. 그래서 매장 표가 「총장 60 / 어깨 47 / 가슴 56 / 암홀 27.5 / 소매 59 / 소매밑단 16 / 밑단 56」인 재킷이
    「밑단 56」 한 칸으로 앱에 섰다(라벨 하나짜리 옷 806벌 가운데 161벌 — 2026-12-08 전수 대조).
    「왜」 칸에 「검수」라고 적힌 줄만 고른다. 그림을 보고 옮긴 한 줄(「Claude 그림 판독」)은 고르지 않는다 — 읽은 사람이 믿을 수
    있는 칸만 남긴 것일 수 있다(lmood 3861 니트 집업 「가슴」 한 줄: 기계 표는 트렌치코트 표 「총장 130」이다).
    부위(세트의 하의 · 구성품)가 적힌 줄은 따로 서는 표라 고르지 않는다."""
    if not MANUAL.exists():
        return set()
    n: Counter = Counter()
    fix: set[str] = set()
    for r in csv.DictReader(MANUAL.open(encoding="utf-8-sig")):
        url = (r.get("링크") or "").strip()
        if not url:
            continue
        n[url] += 1
        if "검수" in (r.get("왜") or "") and not (r.get("부위") or "").strip():
            fix.add(url)
    return {u for u in fix if n[u] == 1}


def _manual_norm(n: str) -> str:
    """「34 size」 · 「S (26~27)」 · 「34size」 → 34 · S — 같은 사이즈를 다르게 적은 묶음을 알아본다."""
    n = re.sub(r"\s*(?:size|사이즈)\b", "", n.strip(), flags=re.I)
    return re.split(r"[\s(\[]", n, maxsplit=1)[0].upper()


def _manual_tail(n: str) -> str:
    """사이즈 뒤에 붙은 말 — 「size」 낱말과 사이즈 범위 괄호(「(26~27)」)는 뺀다."""
    n = re.sub(r"\s*(?:size|사이즈)\b", "", n.strip(), flags=re.I)
    tail = re.split(r"[\s(\[]", n, maxsplit=1)[1:] or [""]
    return "" if re.fullmatch(r"[\s(\[]*[\d.~반\-\s]*[)\]]?", tail[0]) else tail[0].strip(" ()[]")


def _manual_group(groups: list[dict], names: list[str]) -> dict | None:
    """이 줄이 들어갈 이름 묶음. 이름이 같거나 같은 사이즈를 달리 적었으면 그 묶음, 일부만 적었으면 그 자리, 아니면 None(새 묶음)."""
    if not groups:
        return None
    for g in groups:
        if g["names"] == names:
            return g
        if not g["names"]:
            g["names"] = names       # 이름 없이 먼저 적힌 줄 — 뒤 줄의 이름을 쓴다
            return g
    norm = [_manual_norm(n) for n in names]
    for g in groups:
        gn = [_manual_norm(n) for n in g["names"]]
        # 꼬리말이 둘 다 있고 서로 다르면(「01(30L)」 · 「01(32L)」, 「34size[민소매]」 · 「34size[가디건]」) 다른 묶음이다
        same_tail = lambda a, b: _manual_tail(a) == _manual_tail(b) or not _manual_tail(a) or not _manual_tail(b)
        if gn == norm and all(same_tail(a, b) for a, b in zip(g["names"], names)):
            return g
        if norm and len(set(gn)) == len(gn) and set(norm) < set(gn) \
                and all(same_tail(g["names"][gn.index(x)], n) for x, n in zip(norm, names)):
            g["_idx"] = [gn.index(x) for x in norm]
            return g
    if not names:
        return groups[-1]
    return None




# OCR 이 알파벳 사이즈를 숫자로 흘려 쓴다 — S 가 8·5 로 온다(dnsr 「8 M L」 637벌).
# 옆 칸이 알파벳 사이즈일 때만 되돌린다. 「1 2 3」처럼 처음부터 숫자로 매기는 표는 안 건드린다.
_OCR_SIZE = {"8": "S", "5": "S", "$": "S"}
# 판독기 표에서 글자로만 된 이름 가운데 사이즈로 인정하는 것. 「S/P」·「Short」 같은 매장식 이름은 HTML 표에만
# 있어 여기 안 걸린다(이 목록은 ocr·sibling 표에만 쓴다).
_OCR_NAME_OK = {"XXS", "XS", "S", "M", "L", "XL", "XXL", "XXXL", "2XL", "3XL", "4XL",
                "F", "FREE", "ONE", "OS", "ONESIZE", "SS",
                # 기장으로 나눈 사이즈(ava-molli 코트 「STANDARD / LONG」, 코덱스 012)
                "STANDARD", "LONG", "SHORT", "REGULAR"}
_UNIT_TAIL = re.compile(r"\s*[\[(]\s*cm\s*[\])]\s*$", re.I)   # 「2(M)」의 (M)은 사이즈다


def _mergeable(vals: dict, a: int, b: int) -> bool:
    """두 자리의 값이 서로 어긋나지 않는가 — 한쪽이 비었거나 같으면 접어도 된다."""
    for v in vals.values():
        if b >= len(v):
            continue
        x, y = v[a], v[b]
        if x is not None and y is not None and x != y:
            return False
    return True


def _clash(vals: dict, a: int, b: int) -> list[str]:
    """두 자리에서 값이 서로 다른 라벨 목록."""
    out = []
    for lab, v in vals.items():
        if b >= len(v):
            continue
        x, y = v[a], v[b]
        if x is not None and y is not None and x != y:
            out.append(lab)
    return out


# 사이즈 이름이 없는 표가 많다 — 실측이 있는 30,889벌 가운데 이름이 있는 것은 40.5% 뿐이다.
# 그림에서 읽은 표는 머리글 줄이 흐려 이름이 통째로 날아간다. 그런데 매장은 같은 이름을
# 구매 옵션에 적어 둔다(「S | M | L」). 칸 수가 딱 맞으면 그걸 가져다 쓴다.
#
# 함부로 쓰면 안 된다 — 이름을 잘못 붙이면 없느니만 못하다. 그래서 셋을 다 만족할 때만 쓴다.
#   ① 옵션이 사이즈처럼 생겼고 개수가 표의 칸 수와 정확히 같다
#   ② 옵션이 작은 것부터 큰 것 차례로 적혀 있다(XS<S<M<L<XL, 숫자는 오름차순)
#   ③ 실측이 사이즈 따라 커진다 — 값이 다 있는 라벨 하나라도 단조증가이고, 줄어드는 라벨은 없다
# ③ 이 노이러 니트 두 벌을 걸렀다(소매길이 62.6 → 54.0 — 표가 거꾸로거나 잘못 읽혔다).
_OPT_SOLDOUT = re.compile(r"\s*[\[\(]?\s*(?:품절|sold\s?out|out\s*of\s*stock|일시\s?품절|재입고\s?예정)\s*[\]\)]?\s*$", re.I)
# 「S/M」·「L/XL」처럼 두 치수를 묶어 파는 옵션(합사이즈). 표에서는 그대로 받으면서 옵션에서는 버려서
# 두 칸 표 10벌이 이름 없이 남아 있었다(2026-09-10). 앞 글자로 차례를 매긴다 — S/M 다음은 L/XL 이다.
# 두 쪽이 다 치수 글자일 때만 — 「S/P」(Small/Petit)·「M/M」 같은 나라별 표기는 표에만 있고 옵션엔 없다.
# 뒤쪽이 앞쪽보다 커야 한다 — 「M/M」은 나라별 표기(Medium/Mediano)이지 합사이즈가 아니다.
_SIZE_COMBO = re.compile(r"^(XXS|XS|S|M|L|XL|XXL)\s*/\s*(XXS|XS|S|M|L|XL|XXL)$", re.I)


def _combo_rank(u: str):
    m = _SIZE_COMBO.match(u)
    if not m:
        return None
    a, b = _SIZE_RANK[m.group(1).upper()], _SIZE_RANK[m.group(2).upper()]
    return a if a < b else None
# 「00S」·「00M」처럼 앞에 0 을 붙여 파는 매장이 있다(한 매장 352벌이 옵션이 표와 칸 수까지 맞는데도
# 이름을 못 받고 있었다, 2026-09-12). 표를 읽는 쪽은 이미 00S 를 사이즈로 다룬다 — 옵션 쪽만 막혀 있었다.
_SIZE_OPT = re.compile(r"^(?:0*(?:XXS|XS|S|M|L|XL|XXL|2XL|3XL)|FREE|F|ONE ?SIZE|\d{1,2}|0\d"
                       r"|X{0,2}[\-\s]?SMALL|MEDIUM|X{0,2}[\-\s]?LARGE"
                       r"|엑스?스몰|스몰|미디움|미디엄|라지|라아지|엑스라지)$", re.I)
_ZERO_ALPHA = re.compile(r"^0+(XXS|XS|S|M|L|XL|XXL|2XL|3XL)$", re.I)
_SIZE_RANK = {"XXS": 0, "XS": 1, "S": 2, "M": 3, "L": 4, "XL": 5, "XXL": 6, "2XL": 6, "3XL": 7}
# 매장은 옵션 이름 뒤에 재고 사정을 덧붙인다(hatching-room 「1(XS) Only 1 Left」·「4(L) Low Stock」).
_OPT_STOCK = re.compile(r"\s*[\[\(]?\s*(?:only\s*\d+\s*left|low\s*stock|품절\s*임박|재고\s*\d+\s*개?|"
                        r"\d+\s*개?\s*남음)\s*[\]\)]?\s*$", re.I)
# 사이즈 뒤에 변형을 붙여 파는 매장(diafvine 「M 실버지퍼」·「L엔틱지퍼 (+KRW 50,000)」).
# 맨 앞 낱말만 사이즈로 본다 — 뒤에 구분자나 한글이 와야 한다. 「MELANGE GRAY」는 안 걸린다.
# 「01_S」·「02_M」처럼 번호와 글자 사이즈를 밑줄로 이어 쓰는 매장이 있다(한 매장 214벌). 밑줄이 없으면
# 사이즈 이름이 하나도 안 나와 두 칸 표 64벌이 이름 없이 남았다(2026-09-08).
_SIZE_HEAD = re.compile(r"^(XXS|XS|3XL|2XL|XXL|XL|S|M|L|\d{1,2})(?=[\s(\[（_]|[가-힣])", re.I)
_SIZE_PREFIX_OPTION = re.compile(r"SIZE[ \t]+(XXS|XS|S|M|L|XL|XXL|2XL|3XL|\d{1,2})", re.I)


def _size_option_names(opts: list[str]) -> list[str]:
    """구매 옵션 목록에서 사이즈 이름만 앞에서부터 끊어 낸다.

    한 목록에 사이즈 칸과 색 칸이 함께 들어온다(수집기가 두 칸을 이어 붙이는데 사이즈 칸을
    앞에 세운다). 사이즈는 오름차순으로 놓이므로, 순서가 끊기는 자리에서 멈추면 색 칸이
    섞이지 않는다: hatching-room 「1(XS) · 2(S) · 3(M) · 4(L) · M · L」에서 앞 넷만 가져온다.
    """
    names: list[str] = []
    for o in opts:
        o = _OPT_STOCK.sub("", _OPT_SOLDOUT.sub("", o)).strip()
        if not o:
            continue
        if _SIZE_OPT.match(o) or _combo_rank(o) is not None:
            cand = o
        else:
            m = _SIZE_HEAD.match(o)
            if not m:
                if names:
                    break               # 사이즈 줄이 끝났다
                continue                # 아직 「- [필수] 사이즈 선택 -」 같은 안내 구간이다
            cand = m.group(1)
        r = _opt_rank(cand)
        if r is None:
            if names:
                break
            continue
        if names and (_opt_rank(names[-1]) or -1) >= r:
            break                       # 오름차순이 끊겼다 — 다른 칸이 시작된 것이다
        names.append(cand)
    return names


# 사이즈를 글자 그대로 풀어 적는 매장이 있다(「SMALL | MEDIUM」·「스몰 | 라지」).
# 판매중 1,986벌이 이렇게 파는데 한 글자짜리만 사이즈로 읽고 있어, 표가 멀쩡히 있는
# 46벌이 이름을 못 받았다(2026-09-13). 앱에서는 고를 수 없는 표가 된다.
_SPELLED = {
    "XXSMALL": "XXS", "XXSMALL.": "XXS",
    "XSMALL": "XS", "X-SMALL": "XS", "엑스스몰": "XS",
    "SMALL": "S", "스몰": "S",
    "MEDIUM": "M", "미디움": "M", "미디엄": "M",
    "LARGE": "L", "라지": "L", "라아지": "L",
    "XLARGE": "XL", "X-LARGE": "XL", "엑스라지": "XL",
    "XXLARGE": "XXL", "XX-LARGE": "XXL",
}


def _opt_rank(o: str):
    u = o.upper().replace(" ", "")
    if u in _SPELLED:
        u = _SPELLED[u]
    if u in _SIZE_RANK:
        return _SIZE_RANK[u]
    z = _ZERO_ALPHA.match(u)
    if z:
        return _SIZE_RANK[z.group(1).upper()]        # 「00S」는 S 자리
    c = _combo_rank(u)
    if c is not None:
        return c                                     # 「S/M」은 S 자리
    return 100 + int(u) if u.isdigit() else None


# 숫자로 된 사이즈 이름은 한 갈래 안에 있어야 한다 — 매장 자체 번호(0~9) ·
# 유럽·미국 데님 허리(20~52) · 가슴둘레(80~125). 갈래가 섞이면 OCR 이 자리를 흘린 것이다:
#   noirer  ['48', '5', '52']  ← 50 의 0 을 흘렸다        · ['48', '500']  ← 0 을 하나 더 붙였다
#   loeuvre ['015', '02']      ← 01 에 5 가 붙었다
#   easy-no-easy ['191', '2']  ← 191 은 사이즈가 아니라 모델 키다
# 틀린 이름은 없는 이름보다 나쁘다(앱에 그대로 칩으로 뜬다). 많은 쪽 갈래에 안 드는 이름을
# 비운다. 어느 쪽이 많은지 가릴 수 없으면(갈래마다 하나씩) 전부 비운다 — 짐작하지 않는다.
# 숫자를 고쳐 주지는 않는다. 「5 는 50 이겠지」는 우리가 지어내는 말이다(2026-09-07, 78벌).
def _num_band(x: int) -> int:
    if x <= 9:
        return 0
    if 20 <= x <= 52:          # 유럽(34~48) · 미국 데님 허리(24~36)가 여기 든다
        return 1
    if 80 <= x <= 125:
        return 2
    if 53 <= x <= 79:          # 한국 허리(64 · 67 · 70) · 55 · 66 · 77
        return 4
    return 3          # 사이즈 숫자가 사는 자리가 아니다


def blank_stray_numbers(names: list[str]) -> list[str]:
    nums = [(i, int(x)) for i, x in enumerate(names) if re.fullmatch(r"\d{1,3}", x or "")]
    if len(nums) < 2 or len(nums) != len([x for x in names if x]):
        return names
    bands = Counter(_num_band(v) for _, v in nums if _num_band(v) != 3)
    if len(set(_num_band(v) for _, v in nums)) == 1 and 3 not in {_num_band(v) for _, v in nums}:
        return names                      # 다 한 갈래다 — 손대지 않는다
    top = bands.most_common()
    keep = top[0][0] if top and (len(top) == 1 or top[0][1] > top[1][1]) else None
    out = list(names)
    for i, v in nums:
        if keep is None or _num_band(v) != keep:
            out[i] = ""
    return out


def _unreadable_only_differs(e: dict, have: list[str], names: list[str]) -> bool:
    """판독기(ocr·sibling)가 읽은 이름과 옵션 이름이 자리 수가 같고, 다른 자리는 전부
    사이즈로 읽히지 않는 글자(「SS」·「?」·「L.」)이며, 그런 자리가 하나라도 있는가."""
    if e.get("source") not in ("ocr", "sibling") or len(have) != len(names):
        return False
    differs = 0
    for h, o in zip(have, names):
        if h.upper().replace(" ", "") == o.upper().replace(" ", ""):
            continue
        # 「1 size 95」·「1size」처럼 사이즈 글자로 시작하는 매장식 이름도 읽힌 것이다 — 옵션 「1」로
        # 바꾸면 95 라는 정보만 잃는다(roughside 3벌·rshemiste 2벌, 2026-09-08).
        if _opt_rank(h) is not None or h.isdigit() or _SIZE_HEAD.match(h) or re.match(r"^\d{1,2}(?=\D)", h):
            return False                   # 둘 다 사이즈로 읽힌다 — 판단하지 않는다
        differs += 1
    return differs > 0


def names_from_options(out: dict, rows_by_url: dict) -> int:
    """이름 없는 표에 매장 구매 옵션의 사이즈 이름을 붙인다(위 세 조건을 다 만족할 때만).

    이름이 이미 있어도 같은 이름이 두 번 나오면 그 이름은 잘못 읽은 것이다 — 앱 사이즈 칩에
    같은 글자가 두 번 뜬다. 매장 옵션이 칸 수만큼 오름차순으로 있으면 그쪽을 믿는다
    (2026-09-08: noirer 오간자 크롭 보머 자켓이 「36, 36」인데 옵션은 「36 | 38」이었다).
    """
    n = 0
    for u, e in out.items():
        if e.get("source") == "manual" or not e.get("sizes"):
            continue
        have = [str(x).strip() for x in (e.get("size_names") or [])]
        r = rows_by_url.get(u)
        if not r:
            continue
        # 옛 창고 줄에는 「2 [품절]」처럼 품절 표시가 붙어 있다(그 표시를 떼는 코드가
        # 수집기에 들어오기 전에 담긴 줄이다). 표시만 떼면 327벌에 이름이 붙는다 —
        # 다시 수집할 때까지 기다릴 까닭이 없다(2026-09-07).
        opts = [o.strip() for o in (r.get("options") or "").split("|") if o.strip()]
        names = _size_option_names(opts)
        prefixed = False
        # 와스의 「SIZE 0 · SIZE 1」과 「SIZE M · SIZE L」은 구매 옵션에 적힌 호수다.
        # 이미 붙은 이름은 두고, 보관 HTML 표와 옵션의 칸 수가 같은 경우만 본다.
        if not names and not have and e.get("source") == "html":
            labels = [_SIZE_PREFIX_OPTION.fullmatch(o) for o in opts]
            if labels and all(labels):
                names = [m[1].upper() for m in labels]
                prefixed = True
        cols = max((len(v) for v in e["sizes"].values()), default=0)
        if len(names) < 2 or len(names) != cols:
            continue
        if prefixed and any(len(v) != cols or any(x is None for x in v) for v in e["sizes"].values()):
            continue
        # 이름이 있고 겹치지도 않으면 손대지 않는다 — 단, 판독기가 읽은 이름 가운데 사이즈로
        # 읽히지 않는 것(「SS」·「IS」·「L.」·「?」)이 있고 나머지가 자리마다 옵션과 같으면 옵션을
        # 믿는다. frizmworks 348벌이 「SS, M, L, XL」인데 옵션은 「S | M | L | XL」이었다(2026-09-08).
        # 「1, 2, 3」 vs 「S | M | L」처럼 둘 다 사이즈로 읽히는데 다르면 어느 쪽이 맞는지 모른다 —
        # 그대로 둔다.
        # 이미 있는 이름이 고를 수 없는 것이면(「?」가 끼었거나 같은 이름이 두 번) 옵션이 이긴다.
        # 서로 다른 글자라는 이유로 「?, 5」 같은 이름을 지키느라 옵션 「M | L」을 버리고 있었다
        # (2026-09-12: 그렇게 지나친 상품이 나중에 이름을 통째로 잃었다).
        if have and not _name_row_bad(have) and not _unreadable_only_differs(e, have, names):
            continue
        rk = [_opt_rank(o) for o in names]
        if any(x is None for x in rk) or rk != sorted(rk) or len(set(rk)) != len(rk):
            continue
        up = down = False
        # 옵션 이름이 칸 수·차례가 맞는데 라벨 하나만 값이 줄어들면 그 라벨이 판독 오류다(「어깨 58 60 52」— 62 를
        # 52 로 읽음). 표 전체의 이름을 포기하지 않고 그 라벨만 뺀다 — 늘어나는 라벨이 둘 이상이고 줄어드는 라벨이
        # 소수일 때만. 전부 줄어들면 차례가 뒤집힌 표일 수 있으니 예전처럼 손대지 않는다(2026-09-11, 학습 예 2벌).
        inc = [lab for lab, v in e["sizes"].items()
               if len(v[:cols]) == cols and all(isinstance(x, (int, float)) for x in v[:cols])
               and all(v[i] <= v[i + 1] for i in range(cols - 1))]
        dec = [lab for lab, v in e["sizes"].items()
               if len(v[:cols]) == cols and all(isinstance(x, (int, float)) for x in v[:cols])
               and any(v[i + 1] < v[i] - 1.0 for i in range(cols - 1))]
        # 한 치수에 25cm 넘게 뛰는 라벨도 같은 눈으로 본다. 아래에서 이걸 만나면 표 전체의
        # 이름을 포기하는데, 뛰는 라벨은 대개 그 한 줄이 잘못 읽힌 것이다 —
        # 「총장 108·109·110·110·140」(140 은 111 을 잘못 읽음). 그 한 줄 때문에 멀쩡한
        # 다섯 줄이 사이즈 이름을 통째로 잃고, 앱에서는 고를 수 없는 표가 된다.
        # 줄어드는 라벨과 같은 잣대로 — 성한 라벨이 둘 이상이고 이상한 쪽이 더 적을 때만 뺀다.
        jump = [lab for lab, v in e["sizes"].items()
                if len(v[:cols]) == cols and all(isinstance(x, (int, float)) for x in v[:cols])
                and any(v[i + 1] > v[i] + 25.0 for i in range(cols - 1))]
        bad = set(dec) | set(jump)
        good = [lab for lab in inc if lab not in bad]
        if prefixed and bad:
            continue
        if bad and len(good) >= 2 and len(bad) < len(good):
            for lab in bad:
                del e["sizes"][lab]
        for v in e["sizes"].values():
            vv = v[:cols]
            if len(vv) == cols and all(isinstance(x, (int, float)) for x in vv):
                if all(vv[i] <= vv[i + 1] for i in range(cols - 1)):
                    up = True
                # 한 칸이라도 1cm 넘게 줄면 그 표는 이 차례가 아니다. 감사기의 「사이즈가
                # 커지는데 값이 작아진다」와 같은 잣대를 쓴다 — 이름을 붙이면 감사기가
                # 그 표를 검사할 수 있게 되므로, 잣대가 다르면 내가 붙인 이름이 곧바로
                # 모순으로 잡힌다(andersson-bell 엉덩이 51.5·58.5·55.5, 2026-09-07).
                if any(vv[i + 1] < vv[i] - 1.0 for i in range(cols - 1)):
                    down = True
                # 한 치수 올라가는데 25cm 넘게 뛰면 그건 사이즈 차례가 아니라 딴 옷이거나
                # 잘못 읽은 값이다. 셋업(자켓+팬츠)을 한 표에 담은 매장이 있다 — 가슴
                # 53 · 93 이 나란히 있고 총장은 한 줄뿐이었다. 「ONE, ONE」을 「S, M」으로
                # 고쳐 놓으면 M 을 고른 사람이 팬츠 치수를 자켓 치수로 보게 된다.
                # 상한을 10cm 로 잡아 봤더니 멀쩡한 표 29개가 이름을 잃었다(가슴 57·67.5
                # 같은 큰 등급차는 실제로 있다). 25cm 로 두면 잃는 것은 셋 뿐이고 그 셋도
                # 소매길이 16·90 처럼 표 자체가 깨진 것들이다(2026-09-08).
                if any(vv[i + 1] > vv[i] + 25.0 for i in range(cols - 1)):
                    down = True
        if up and not down:
            # 매장이 소문자로 적어 두기도 한다(grove 「s | m」) — 글자 사이즈는 대문자로 맞춘다
            e["size_names"] = [o.upper() if o.upper() in _SIZE_RANK else o for o in names]
            n += 1
    return n


_ALPHA_LADDER = ["XXS", "XS", "S", "M", "L", "XL", "XXL", "XXXL"]


def _name_row_bad(names: list[str]) -> bool:
    """고를 수 없는 이름 줄인가 — 빈 자리·물음표가 있거나 같은 이름이 두 번 있다."""
    return (not names) or any(x in ("?", "") for x in names) or len(names) != len(set(names))


def _fill_alpha(names: list[str]) -> list[str] | None:
    """읽힌 자리가 S·M·L 사다리에서 칸 간격과 똑같이 떨어져 있으면 빈 자리를 메운다."""
    idx = [i for i, x in enumerate(names) if x.upper() in _ALPHA_LADDER]
    if len(idx) < 2 or len(idx) == len(names):
        return None
    pos = [_ALPHA_LADDER.index(names[i].upper()) for i in idx]
    if any(pos[j + 1] - pos[j] != idx[j + 1] - idx[j] for j in range(len(idx) - 1)):
        return None
    out = []
    for i, x in enumerate(names):
        if x.upper() in _ALPHA_LADDER:
            out.append(x.upper())
            continue
        p = pos[0] + (i - idx[0])
        if not 0 <= p < len(_ALPHA_LADDER):
            return None
        out.append(_ALPHA_LADDER[p])
    return out if len(set(out)) == len(out) else None


def _fill_number(names: list[str]) -> list[str] | None:
    """읽힌 자리가 등차 정수열이면 빈 자리를 메운다(「1, ?, 3」→ 2). 간격이 정수가 아니면
    손대지 않는다 — 「48 ? 51」처럼 이름 줄이 아니라 치수 줄을 읽은 것일 수 있다."""
    idx = [i for i, x in enumerate(names) if x not in ("?", "")]
    if len(idx) < 2 or len(idx) == len(names):
        return None
    vals = []
    for i in idx:
        m = re.fullmatch(r"0*(\d{1,3})", names[i])
        if not m:
            return None
        vals.append(int(m.group(1)))
    steps = {(vals[j + 1] - vals[j]) / (idx[j + 1] - idx[j]) for j in range(len(idx) - 1)}
    if len(steps) != 1:
        return None
    st = steps.pop()
    if st <= 0 or st != int(st):
        return None
    st, w = int(st), len(names[idx[0]])
    out = [x if x not in ("?", "") else str(vals[0] + st * (i - idx[0])).zfill(w)
           for i, x in enumerate(names)]
    return out if len(set(out)) == len(out) else None


# 단면으로는 있을 수 없는 값 — 이보다 크면 둘레로 잰 것일 수 있다(브랜드 단위 판정인 GIRTH_MIN 보다 높게 잡는다).
_HALF_MIN = {"가슴": 75, "허리": 55, "엉덩이": 65, "밑단": 50, "허벅지": 42, "어깨": 70, "암홀": 40, "소매단": 30}


def explicit_flat_values(st: dict, text: str = "", sizes: dict | None = None) -> dict[str, set[float]]:
    out: dict[str, set[float]] = {}
    for k, vs in st.items():
        c = canon_label(k)
        if c and flat_size_label(k) and isinstance(vs, list):
            out.setdefault(c, set()).update(v for v in vs if isinstance(v, (int, float)))
    # OCR도 명시된 측정 기준을 지킨다(loeuvre: Sleeve Width 39.6·41.5).
    # '단면'이라는 낱말만으로는 부족하다. 기준을 선언한 문장이 있고 둘레 선언은 없어야 한다.
    basis = re.findall(r"(?:측정\s*기준\s*[:：]\s*|사이즈는\s*)(단면|둘레)", text or "")
    if basis and set(basis) == {"단면"}:
        for c, vs in (sizes or {}).items():
            out.setdefault(c, set()).update(v for v in vs if isinstance(v, (int, float)))
    return out


def _explicit_flat(sizes: dict, label: str, values: dict) -> bool:
    nums = [x for x in sizes.get(label, []) if isinstance(x, (int, float))]
    return bool(nums) and all(x in values.get(label, ()) for x in nums)


_TABLE_FLAT_NOTICE = re.compile(r"사이즈는\s*단면\s*기준이며")


def corroborated_flat_values(sizes: dict, text: str) -> dict[str, set[float]]:
    # 상세의 넓은 밑단·힙을 접기 전에, 같은 표의 단면 안내가 있는지 확인한다.
    # 안내 가까이에 있는 이미지 표에서 다른 세 항목과 해당 열이 모두 맞아야 한다.
    candidates = {c for c in ("밑단", "엉덩이") if sizes.get(c)
                  and all(isinstance(v, (int, float)) and v >= _HALF_MIN[c] for v in sizes[c])}
    if not candidates:
        return {}
    matches = list(_TABLE_FLAT_NOTICE.finditer(text))
    if len(matches) != 1:
        return {}
    end = matches[0].start()
    block = text[max(0, end - 500):end]
    if "둘레" in block or re.search(r"(?i)\b(?:circumference|girth)\b", block):
        return {}
    _, other = from_ocr(block)
    matching = {c for c, vs in sizes.items() if vs == other.get(c)}
    return {c: set(sizes[c]) for c in candidates & matching if len(matching - {c}) >= 3}


def halve_unit_outliers(out: dict, rows: dict, flat_values: dict | None = None) -> Counter:
    """한 표 안에서만 둘레로 적힌 값을 단면으로 맞춘다 — 같은 라인에 절반 값이 실제로 있을 때만.

    브랜드×라벨 단위로 둘레를 가려내는 brand_girth 는 한 브랜드 안에서 어떤 상품은 단면, 어떤
    상품은 둘레인 경우를 못 잡는다. 같은 레깅스 라인에서 한쪽은 「엉덩이 65.5·69.5·73.5」이고
    다른 쪽은 「32.7·34.7·36.7」이었다 — 정확히 절반이다(2026-09-12 사람이 앱 화면에서 밑단
    차이를 보고 물어 찾음).

    짐작으로 반을 나누지 않는다. 같은 브랜드·같은 품목·색만 다른 같은 이름 무리 안에서
    ① 그 라벨의 가장 작은 값의 1.85~2.15배이고 ② 단면으로는 있을 수 없는 크기일 때만 접는다.
    둘 다 아니면 손대지 않는다 — 틀린 치수는 없는 치수보다 나쁘다.
    """
    n = Counter()
    grp = defaultdict(list)
    for u, e in out.items():
        r = rows.get(u)
        if r and r.get("item_type"):
            grp[(r["brand_slug"], r["item_type"], color_base(r["name"])[:14])].append(u)

    def med(v):
        x = [y for y in v if isinstance(y, (int, float))]
        return statistics.median(x) if x else None

    for us in grp.values():
        if len(us) < 2:
            continue
        for lab, mn in _HALF_MIN.items():
            vals = {u: med(out[u]["sizes"].get(lab) or []) for u in us}
            vals = {u: v for u, v in vals.items() if v}
            if len(vals) < 2:
                continue
            lo = min(vals.values())
            for u, v in vals.items():
                if out[u].get("source") == "manual":
                    continue
                if _explicit_flat(out[u]["sizes"], lab, (flat_values or {}).get(u, {})):
                    continue
                if not (v > mn and 1.85 <= v / lo <= 2.15):
                    continue
                # 치마는 밑단이 엉덩이보다 넓은 게 정상이다 — 접으면 A라인이 폭 좁은 치마가 된다
                # (2026-09-12 표본에서 미니스커트 밑단 54 → 27 이 되는 것을 보고 막았다).
                hip = med(out[u]["sizes"].get("엉덩이") or [])
                it = (rows.get(u) or {}).get("item_type", "")
                if lab == "밑단" and hip and ("스커트" in it or "치마" in it) and v / 2 < hip:
                    n["치마 밑단이라 두었다"] += 1
                    continue
                out[u]["sizes"][lab] = [x / 2 if isinstance(x, (int, float)) else x
                                        for x in out[u]["sizes"][lab]]
                n[lab] += 1
    return n


def repair_names(out: dict, rows: dict) -> Counter:
    """판독기가 이름 줄의 한 칸을 놓쳐 「?」가 남거나 같은 이름이 두 번인 표를 고친다.

    앱 사이즈 칩에 「?」가 뜨거나 같은 글자가 두 번 뜬다 — 둘 다 고를 수 없는 값이다
    (2026-09-12 감사: 「?」 247벌 · 겹침 21벌). 채우는 길은 확신 순서로 셋이고, 어느 것도
    안 되면 이름 줄을 통째로 비운다 — 「고를 수 없음」이 「틀린 이름」보다 낫다.
      1. 같은 매장에서 정리한 이름과 표의 칸 수가 같고 온전한 호수 이름이 있으면 그 이름을 받는다.
      2. S·M·L 사다리에서 자리 간격이 맞으면 메운다(「?, M, L, XL」→ S).
      3. 등차 정수열이면 메운다(「?, 2, 3」→ 1). 간격이 정수가 아니면 손대지 않는다.
    매장 옵션으로 채우는 길은 names_from_options 가 앞서 처리한다.
    """
    n = Counter()
    by_base = defaultdict(list)
    for u, r in rows.items():
        if u in out:
            by_base[(r["brand_slug"], color_base(r["name"]))].append(u)
    for siblings in by_base.values():
        siblings.sort(key=lambda u: _size_sibling_order(rows[u], u))

    def cols(e):
        return max((len(v) for v in e["sizes"].values()), default=0)

    # 앞에서 복구한 이름을 뒤에서 다시 받을 때도 상품 순서를 고정한다.
    for u in sorted(out, key=lambda url: _size_sibling_order(rows.get(url, {}), url)):
        e = out[u]
        if e.get("source") == "manual":
            continue
        names = [str(x).strip() for x in (e.get("size_names") or [])]
        if names and not _name_row_bad(names):
            continue
        r = rows.get(u)
        got = None
        # 한 칸짜리 표에 형제의 이름을 붙여 봐야 고를 게 없다 — 「001」 같은 매장 코드만 남는다.
        if r and (names or cols(e) >= 2):
            for v in by_base.get((r["brand_slug"], color_base(r["name"])), []):
                ev = out.get(v)
                if v == u or not ev:
                    continue
                nv = [str(x).strip() for x in (ev.get("size_names") or [])]
                if nv and not _name_row_bad(nv) and len(nv) == cols(e) == cols(ev) and (not names or len(names) == cols(e)):
                    got, why = nv, "형제에게서 받음"
                    break
        if got is None:
            got = _fill_alpha(names)
            why = "S·M·L 사다리로 메움"
        if got is None:
            got = _fill_number(names)
            why = "등차 숫자로 메움"
        if got is not None:
            e["size_names"] = got
            n[why if names else "이름 없던 표가 형제에게서 받음"] += 1
        elif names:
            e["size_names"] = None          # 원래 없던 표는 그대로 둔다 — 셈이 부풀지 않게
            n["고를 수 없어 이름을 비움"] += 1
    return n


# 사이즈 자리에 「옷 이름」이 들어온 표 — 세트·팩 상품이다. 한 상품의 사이즈가 아니라
# 구성품 저마다의 실측이라, 사이즈 고르는 자리에 세우면 「a maxi t-sh」가 사이즈로 뜬다
# (사람이 앱 화면에서 짚어 줌, 2026-09-12 — 판매중 옷 2,400벌 가운데 한 벌).
# 그 페이지는 머리줄이 「Size(free)」다. 즉 사이즈는 하나뿐이고 칸은 구성품이다.
# 값 자체는 맞지만 이름을 그대로 두면 틀린 사이즈가 되고, 이름만 비우면 서로 다른 옷의
# 치수가 한 옷의 두 사이즈로 읽힌다(가슴 62.5 / 51). 그래서 통째로 뺀다 —
# 없는 치수보다 틀린 치수가 나쁘다.
_SET_PIECE = re.compile(
    r"(?i)t-?sh|shirt|blouse|tee|top\b|knit|cardigan|sweater|hood|sweat|jacket|coat|vest|"
    r"pants|denim|jean|skirt|dress|bolero|tube|camisole|slip\b|"
    r"티셔츠|셔츠|블라우스|니트|가디건|후드|맨투맨|자켓|재킷|코트|조끼|팬츠|바지|스커트|치마|원피스|볼레로|튜브|나시")


_COLOR_NAME = re.compile(
    r"(?i)^\s*(?:black|white|off\s*white|ivory|cream|beige|navy|charcoal|gr[ae]y|brown|khaki|olive|"
    r"green|blue|red|pink|purple|violet|yellow|orange|melange|denim|indigo|burgundy|wine|mint|sky|"
    r"camel|mocha|sand|silver|gold|blue\s*gr[ae]y|"
    r"블랙|화이트|아이보리|네이비|차콜|그레이|브라운|카키|올리브|그린|블루|레드|핑크|퍼플|옐로우|"
    r"베이지|크림|멜란지|와인|민트|카멜|모카|실버|골드)\s*$")


# 매장이 **팔지 않는** 사이즈 칸 — 표는 매장 공용 치수표라 XS~XL 다섯 칸인데 그 옷은 S · M · L 만 판다. 지금까지 옵션으로
# 칸을 자르는 것은 느슨한 줄 읽기(_lz_table)뿐이라, 서버 HTML 표 · 사이즈가이드 창 · 매장 틀 OCR 로 들어온 표는 팔지 않는 칸을
# 그대로 냈다. we11done 1000002079 「빈티지 코듀로이 집업 후디」: 옵션 S | M | L, 사이즈가이드 표 XS/S/M/L/XL(코덱스 019 15번,
# 2026-10-02 — 살아 있는 페이지에서 칩 세 개 · 표 다섯 칸을 확인). names_from_options 는 「옵션 수 = 칸 수」일 때만 이름을
# 붙이니 여기는 건드리지 않는다.
# **품절은 판매하지 않는 것이 아니다.** 카페24 매장 다수가 품절 옵션을 선택창에서 숨긴다 — frizmworks 2144 는 선택창이 「L」
# 하나인데 M · XL 은 숨긴 품절이었다(option_stock_data 의 is_display F). 재입고되면 다시 파는 칸이라 실측을 잃으면 안 되고, 품절 ·
# 재입고 기록과도 어긋난다(조정 지시 2026-10-02). 그래서 견주는 목록은 그 상품의 옵션 **전부**다:
#   · 수집기가 option_stock_data 에서 숨긴 것까지 담은 options_all(crawl_cafe24.option_values_all).
#   · 없으면 옵션 목록이 곧 그 상품의 사이즈 전부인 틀(FULL_OPTION_PLATFORMS)의 options.
#   · 둘 다 없으면(options_all 이 생기기 전에 받은 카페24 줄) **자르지 않는다** — 주간 갱신이 판매중 상품 상세를 7일마다 다시
#     읽으니(weekly_update STALE_PRICE_DAYS) 차례로 찬다.
# 자르는 것은 표의 사이즈 이름이 그 목록 **어디에도 글자 그대로 없을 때만**이다. 표 이름이 모두 사이즈로 읽히고 겹치지 않으며,
# 남는 칸이 표 안에서 이어진 토막일 때만(가운데가 빠지면 이름을 잘못 읽었을 수 있다). 사람이 옮겨 적은 표(manual)와 세트 표
# (size_parts)는 손대지 않는다.
# 고도몰(we11done 해석기)은 품절 칩도 class soldout 으로 그대로 그려 그 상품의 사이즈 칩이 전부 나온다(stores/we11done.py 머리말 ·
# 1000002398 「XS · XL 품절」). Shopify 는 넣지 않는다 — 품절된 variant 를 지우는 매장이 있다(post-archive-faction 「Souvenir Tee 14」
# 흰색은 variant 가 L 하나뿐인데 표는 XS~XL, 2026-10-02 살아 있는 페이지). 그대로 자르면 재입고될 칸의 실측을 잃는다(조정 지시).
FULL_OPTION_PLATFORMS = {"godomall"}


def _opt_keys(o: str) -> set[str]:
    """옵션 값 하나가 가리키는 이름 — 그대로, 그리고 「S (26-마른27)」·「M 실버지퍼」의 앞 사이즈 토막."""
    o = _OPT_STOCK.sub("", _OPT_SOLDOUT.sub("", str(o))).strip()
    a = size_aliases(o)
    if re.match(r"^[\[(]\d+[\])]", o) and not a:
        return set()                    # 괄호 숫자만 있는 색 코드는 치수가 아니다
    keys = {o.upper().replace(" ", "")}
    # dunst의 0XS·00S는 정렬용 0을 붙인 글자 사이즈다.
    z = _ZERO_ALPHA.fullmatch(o)
    if z:
        keys.add(z.group(1).upper())
    m = _SIZE_HEAD.match(o)
    if m:
        keys.add(m.group(1).upper())
    return keys | set(a)


_SK_FREE = re.compile(r"^(?:FREE|F|OS|O\.S\.?|ONE|ONESIZE|ONE-SIZE|FREESIZE|프리|원사이즈|단일)$")
_SK_WORD = re.compile(r"SIZE|사이즈|=")


def _plain_size_aliases(name) -> list[str]:
    """사이즈 이름 하나가 가리킬 수 있는 말을 앞선 차례로 — 글자 사이즈 · 하나 사이즈(FREE) · 숫자.
    「1(XS)」→ [XS, 1] · 「55(1)」→ [1, 55] · 「34size(free)」→ [34, FREE] · 「1 size small」→ [S, 1]."""
    if name is None:
        return []
    o = _OPT_STOCK.sub("", _OPT_SOLDOUT.sub("", str(name))).strip().upper()
    o = re.sub(r"\s+", "", o)
    if not o:
        return []
    parts = [p for p in re.split(r"[/_\-]", o) if p]
    out: list[str] = []
    for c in [o] + ([parts[-1], parts[0]] if len(parts) > 1 else []):
        c = _SK_WORD.sub("", c)
        inner = [t.strip(".") for t in re.findall(r"[(（\[]([^)）\]]*)[)）\]]", c)]
        outer = re.sub(r"[(（\[][^)）\]]*[)）\]]", "", c).strip(".")
        letters, frees, nums = [], [], []
        for t in [outer] + inner:
            t2 = _SPELLED.get(t, t)
            z = _ZERO_ALPHA.match(t2)
            if z:
                t2 = z.group(1)
            m = re.match(r"^(\d{1,2})(XXS|XS|SMALL|MEDIUM|LARGE|XLARGE|XL|S|M|L)$", t2)
            if m:
                nums.append(str(int(m.group(1))))
                t2 = _SPELLED.get(m.group(2), m.group(2))
            if t2 in _SIZE_RANK:
                letters.append("XXL" if t2 == "2XL" else t2)
            elif _SK_FREE.match(t2):
                frees.append("FREE")
            elif re.fullmatch(r"\d{1,3}", t2):
                nums.append(str(int(t2)))
        # 숫자 둘(「55(1)」 · 「1 (55)」) — 매장 번호(한 자리)를 앞에
        nums.sort(key=lambda x: (len(x) > 1,))
        for t in letters + (frees if not nums or outer in ("FREE", "F", "OS", "ONESIZE") else []) + nums + frees:
            if t not in out:
                out.append(t)
        if out:
            return out
    return out


_SK_ALPHA = r"XXS|XS|3XL|2XL|XXXL|XXL|XL|S|M|L|FREE|F|OS"
_SK_LENGTH = r"ORIGINAL|SHORT|LONG|MIDDLE|REGULAR"
_SK_GENDER = {"MAN": "MEN", "MEN": "MEN", "WOMAN": "WOMEN", "WOMEN": "WOMEN", "UNISEX": "UNISEX"}


def _size_text(name) -> str:
    o = str(name).strip().upper() if name is not None else ""
    o = re.sub(r"\s*\(\+\s*(?:KRW|₩)?\s*[\d,]+\s*\)\s*$", "", o)
    o = _OPT_STOCK.sub("", _OPT_SOLDOUT.sub("", o))
    o = re.sub(r"\s*\[\d{1,2}/\d{1,2}\s*예약\s*출고\]\s*$", "", o)
    return o.strip(" -")


def _size_color(o: str) -> bool:
    """색 뒤의 사이즈만 떼기 위한 색 이름. 상품·구성품 이름은 받지 않는다."""
    words = re.split(r"[\s./_-]+", o.strip())
    extra = {"DARK", "LIGHT", "DEEP", "DUST", "DUSTY", "VINTAGE", "MID", "HEATHER", "PALE", "L", "D",
             "SUNFADED", "SUN", "FADE", "SYSTEM", "COATED", "DYED", "WASHED", "KHAKHI", "MUSTARD",
             "BLUEGREY", "BLUEGRAY", "OCEANBLUE", "COCOA", "LAVENDER", "BLOSSOM", "SAGE", "OATMEAL", "LEMON", "ASH", "TAUPE",
             "빈티지", "다크", "라이트", "애쉬", "챠콜", "아이보라", "코코아", "머스타드", "멜란지그레이"}
    return bool(words) and all(w in extra or _COLOR_NAME.fullmatch(w) for w in words)


def size_aliases(name) -> list[str]:
    """매장식 번호·성별·기장도 읽는다. 성별과 기장이 다른 칸은 구별해 둔다."""
    o = _size_text(name)
    if not o:
        return []
    # roem 「(85)Brown」의 85는 색 코드다. 「S(085)」의 치수와 겹치면 안 된다.
    if re.fullmatch(r"[\[(]\d+[\])]\s*[A-Z가-힣][A-Z가-힣\s.-]*", o):
        tail = re.sub(r"^[\[(]\d+[\])]\s*", "", o)
        if _size_color(tail):
            return []
    compact = re.sub(r"[\s_-]+", "", o)
    if compact == "XXXL":
        return ["3XL"]
    if compact in _SIZE_RANK:
        return ["XXL" if compact == "2XL" else compact]
    if compact in ("2XLARGE", "2XLARGE."):
        return ["XXL"]
    length = {"숏": "SHORT", "롱": "LONG", "오리지널": "ORIGINAL"}.get(o, o)
    if length == "MINI" or re.fullmatch(_SK_LENGTH, length):
        return [length]
    m = re.fullmatch(r"(MEN|MAN|WOMEN|WOMAN|UNISEX)[\s_-]*(?:SIZE\s*)?(.+)", o)
    if m:
        a = size_aliases(m.group(2))
        return [_SK_GENDER[m.group(1)] + "-" + a[0], *a] if a else []
    m = re.fullmatch(rf"({_SK_ALPHA}|\d{{1,2}})({_SK_LENGTH})", compact)
    if not m:
        rev = re.fullmatch(rf"({_SK_LENGTH})({_SK_ALPHA}|\d{{1,2}})", compact)
        if rev:
            m = re.fullmatch(rf"({_SK_ALPHA}|\d{{1,2}})({_SK_LENGTH})", rev.group(2) + rev.group(1))
    if m:
        base = size_key(m.group(1))
        key = base + "-" + m.group(2)
        return [key, m.group(2)] if base == "FREE" else [key]
    m = re.fullmatch(r"W(\d{2})\s*/\s*L(\d{2})", o)
    if m:
        return [f"W{m.group(1)}/L{m.group(2)}"]
    if re.fullmatch(r"(?:W|L)\d{2}|\d{2}L", o):
        return [o]                      # 30L은 L 사이즈가 아니라 기장이다
    m = re.fullmatch(r"(?:UNI\s*)?(\d{1,2})\s*(?:SIZE|IZE|사이즈|시이즈|번)?", o)
    if m:
        return [str(int(m.group(1)))]
    # 세 자리 자체 번호는 보존하고, 「064」 같은 치수는 앞의 0만 뗀다.
    if re.fullmatch(r"\d{3,}", o):
        return [str(int(o))] if len(o) == 3 and int(o) >= 20 else [o]
    # 색 이름을 확인한 뒤에만 뒤의 숫자·글자를 사이즈로 읽는다.
    m = re.fullmatch(rf"(.+?)[\s_/-]+((?:{_SK_ALPHA}|SMALL|MEDIUM|LARGE)|\d{{1,2}}\s*(?:SIZE|IZE|사이즈|번)?)", o)
    if m and _size_color(m.group(1)):
        return size_aliases(m.group(2))
    # 색-사이즈-기장도 서로 다른 칸이다(arend 「mustard-s-short」).
    m = re.fullmatch(rf"(.+?)[\s_/-]+((?:{_SK_ALPHA})[\s_-]*(?:{_SK_LENGTH}))", o)
    if m and _size_color(m.group(1)):
        return size_aliases(m.group(2))
    a = _plain_size_aliases(o)
    if a:
        return a
    # 「M 실버지퍼」처럼 사이즈 뒤에 변형이 붙은 옵션. 2XL을 숫자 2 + XL로 나누지 않는다.
    m = _SIZE_HEAD.match(o)
    return size_aliases(m.group(1)) if m else []


def size_key(name) -> str | None:
    """사이즈 이름 하나를 견줄 수 있는 말로(size_aliases 의 첫째) — 「06」 · 「OS」 · 「SMALL」 · 「S SIZE」 · 「00S」.

    앱이 「M 기준으로 견주기」를 하려면 표의 칸 이름과 구매 옵션이 같은 말이어야 한다(앱 세션 2026-10-08 —
    「06 과 OS 처럼 이름이 다르면 비교가 틀어진다」)."""
    a = size_aliases(name)
    return a[0] if a else None


def _expanded_size_keys(names: list, cols: int, opts: list[str]):
    """기존에 못 맞춘 표만 넓은 별칭으로 다시 본다. 이름 없는 칸은 추측하지 않는다."""
    if len(names) != cols or any(x is None or not str(x).strip() for x in names):
        return None
    na = [size_aliases(x) for x in names]
    oa = [size_aliases(o) for o in opts]
    # 허리와 기장이 따로인 옵션은 조합 전체가 표와 같을 때만 받는다.
    nk = [a[0] if a else None for a in na]
    if all(k and re.fullmatch(r"W\d{2}/L\d{2}", k) for k in nk):
        parts = [_size_text(o) for o in opts]
        ws = {o for o in parts if re.fullmatch(r"W\d{2}", o)}
        ls = {o for o in parts if re.fullmatch(r"L\d{2}", o)}
        if ws and ls and len(set(nk)) == cols and set(nk) == {w + "/" + l for w in ws for l in ls}:
            return nk, "같음"
        return None
    oal = [(a[0], set(a)) for a in oa if a]
    if not oal or not all(na):
        return None
    matched, ambiguous = [], False
    for a in na:
        # 성별이 명시된 두 말은 같은 성별끼리만 — MEN 1과 WOMEN 1은 숫자가 같아도 다르다.
        gender = a[0].split("-", 1)[0] if a[0].split("-", 1)[0] in _SK_GENDER else None
        hit = list(dict.fromkeys(k for k, al in oal if set(a) & al
                   and not (gender and k.split("-", 1)[0] in _SK_GENDER and k.split("-", 1)[0] != gender)))
        ambiguous |= len(hit) > 1
        matched.append(hit[0] if len(hit) == 1 else None)
    if ambiguous:
        return None
    hits = [m for m in matched if m]
    if len(set(hits)) != len(hits):
        return None                     # 두 칸이 같은 옵션을 가리킨다
    if all(matched) and len(set(matched)) == cols:
        return matched, "같음"
    sk = list(dict.fromkeys(k for k, _ in oal))
    # 팔지 않는 칸이 남은 표도 이름이 모두 다르고, 옵션이 전부 표 안에서 한 칸씩 정해질 때만.
    if len(set(nk)) == cols and set(sk) <= set(nk):
        return nk, "같음"
    ranks = [_opt_rank(k) for k in sk]
    nr = [_opt_rank(k) for k in nk]
    # 차례로 넓히는 것은 같은 자리 수 숫자 코드뿐이다. 「68」을 S로 짐작하지 않는다.
    codes = all(re.fullmatch(r"\d{3,}", k) for k in sk) and len({len(k) for k in sk}) == 1
    if codes and len(sk) == cols and None not in ranks and ranks == sorted(set(ranks)) \
            and None not in nr and nr == sorted(set(nr)) \
            and all(m is None or m == sk[i] for i, m in enumerate(matched)):
        return sk, "차례로"
    return None


# 표 머리의 글머리 기호와 구매 옵션에 실제로 적힌 두 이름만 읽는다.
_SK_PAIR = re.compile(r"([^()[\]/_]+?)(?:\s*[(（\[]\s*([^()\[\]）]+)\s*[)）\]]|\s*[/_]\s*([^/_]+))")
_SK_NUMBER = re.compile(r"\d{1,3}(?:\.\d)?")
_SK_TEXT_PAIR = re.compile(
    r"(?<![\w.])(XXS|XS|S|M|L|XL|2XL|XXL|[1-9])\s*\(\s*(XXS|XS|S|M|L|XL|2XL|XXL|\d{1,3})\s*\)",
    re.I,
)
_SK_TEXT_BRANDS = {"generalidea", "tuomio", "rough-side"}
_SK_NUMBERED_LABEL = re.compile(r"([1-9])\s*SIZE\s*(\d{2,3}(?:\s*[-~]\s*\d{2,3})?)", re.I)
_SK_NUMBERED_NOTE = re.compile(r"(?<![\d~-])(\d{2,3}(?:\s*[-~]\s*\d{2,3})?)\s*\(\s*([1-9])\s*사이즈\s*\)")


def _explicit_size_names(value) -> tuple[str, ...]:
    raw = _size_text(value)
    o = raw.lstrip("\ufeff•\x08 ").strip()
    if not o:
        return ()

    def token(x):
        x = re.sub(r"\s+", "", x).upper()
        x = _SPELLED.get(x, x)
        if x == "O/S" or _SK_FREE.fullmatch(x):
            return "FREE"
        if x in _SIZE_RANK:
            return "XXL" if x == "2XL" else x
        if _SK_NUMBER.fullmatch(x):
            whole, sep, fraction = x.partition(".")
            return str(int(whole)) + sep + fraction
        if x in {"I", "II", "III", "IV"}:
            return x
        return None

    if key := token(o):
        return (key,)
    # rough-side 표의 「1 size 29-30」에서 1은 줄 이름이다. 추천 범위는 옵션 번호로 쓰지 않는다.
    if m := _SK_NUMBERED_LABEL.fullmatch(o):
        return (m[1],)
    if m := re.fullmatch(r"(\d{2})\s*[\u0022\u2033]", o):
        return (m[1],)
    if m := _SK_PAIR.fullmatch(o):
        a, b = token(m[1]), token(m[2] or m[3])
        kinds = _SIZE_RANK.keys() | {"FREE"}
        if a and b and a != b and ((a in kinds) != (b in kinds) or
                                   (a in {"I", "II", "III", "IV"} and _SK_NUMBER.fullmatch(b))):
            # 「II (30)」는 구매 옵션의 기존 비교 키 30을 쓰고 II도 표 이름으로 인정한다.
            return (b, a) if b in kinds or (_SK_NUMBER.fullmatch(b) and a not in kinds) else (a, b)
    return (re.sub(r"\s+", "", raw),)


def _explicit_size_keys(names: list[tuple[str, ...]], sizes: dict,
                        opts: list[tuple[str, ...]], source_text: str) -> list[str] | None:
    # 다른 체계는 같은 상품의 실측 줄에서 두 이름과 값이 함께 확인될 때만 잇는다.
    by_name: dict[str, set[str]] = defaultdict(set)
    matches = list(_SK_TEXT_PAIR.finditer(source_text))
    for i, m in enumerate(matches):
        a, b = (_explicit_size_names(x)[0] for x in m.groups())
        if (a in _SIZE_RANK) == (b in _SIZE_RANK):
            continue
        end = matches[i + 1].start() if i + 1 < len(matches) else len(source_text)
        cells = {lab: float(v.replace(",", ".")) for lab, v, _ in
                 _label_value_pairs(source_text[m.end():end], prefix=True)}
        for j, name in enumerate(names):
            if name not in {(a,), (b,)}:
                continue
            common = [(x[j], cells[lab]) for lab, x in sizes.items()
                      if lab in cells and isinstance(x, list) and j < len(x) and x[j] is not None]
            if len(common) >= 2 and all(stored == source for stored, source in common):
                by_name[name[0]].add(b if name == (a,) else a)

    keys: list[str] = []
    for name in names:
        if not name or len(by_name.get(name[0], ())) > 1:
            return None
        hit = list(dict.fromkeys(o for o in opts if
                    (name[0] == o[0] and (len(name) == 1 or len(o) == 1 or name[1:] == o[1:])) or
                    (not (name[0] in _SIZE_RANK and o[0] in _SIZE_RANK)
                     and (name[0] in o[1:] or o[0] in name[1:])) or
                    o[0] in by_name.get(name[0], ())))
        if len(hit) != 1:
            return None
        k = hit[0][0]
        # 성별 표지는 원문끼리 대조하고, 맞춘 뒤에는 기존 글자 키를 쓴다.
        gender = re.fullmatch(r"(XXS|XS|S|M|L|XL|XXL)\((?:여성|남성)\)", k)
        keys.append(gender[1] if gender else k)
    if len(keys) == len(set(keys)):
        return keys
    return None


def _numbered_size_note(names: list, source_text: str) -> list[tuple[str, ...]]:
    # rough-side에서 같은 번호가 두 번 적힌 표는 설명에 호칭별 번호가 모두 있을 때만 복구한다.
    note: dict[str, set[str]] = defaultdict(set)
    for label, number in _SK_NUMBERED_NOTE.findall(source_text):
        note[label.replace(" ", "")].add(number)
    corrected = []
    for name in names:
        m = _SK_NUMBERED_LABEL.fullmatch(str(name).strip())
        candidates = note.get(m[2].replace(" ", ""), set()) if m else set()
        if len(candidates) != 1:
            return []
        corrected.append((next(iter(candidates)),))
    return corrected


def _unsafe_size_order(names: list, opts: list[str], sk: list[str]) -> bool:
    # 같은 번호 체계에서 이미 겹치는 번호가 있으면 다른 번호를 그 자리에 대입하지 않는다.
    # kirsh 「1 · 2」 ↔ 「1 · 3」에서 2의 실측을 3으로 내지 않는다.
    keys = [n[0] for n in names if n]
    if len(keys) == len(sk) and all(_SK_NUMBER.fullmatch(k) for k in keys + sk) and set(keys) & set(sk):
        return set(keys) != set(sk)
    # lamerei 「Standard-S · Long-S」는 총장이 다르다. S 한 줄로 기장 둘을 고를 수 없다.
    lengths: dict[str, set[str]] = defaultdict(set)
    for o in opts:
        if m := re.fullmatch(r"(STANDARD|LONG|SHORT)\s*[-_ ]\s*(XXS|XS|S|M|L|XL|XXL)", _size_text(o)):
            lengths[m[2]].add(m[1])
    return any(len(variants) > 1 for variants in lengths.values())


def add_size_keys(out: dict, rows_by_url: dict, full_opts: dict, match_texts: dict | None = None) -> Counter:
    """표의 칸마다 견줄 말(size_keys)을 붙이고, 구매 옵션과 맞춰 본다(size_match).

    size_match: 「같음」 — 칸 말이 모두 옵션에 있음 · 「차례로」 — 말은 다르지만 칸 수가 옵션 수와 같아 차례대로
    맞춘 것(kirsh 「1 · 2」 ↔ 옵션 「000 · 001」, aeae 「1」 ↔ 「OS」) · 「모름」 — 맞출 근거가 없음.
    「차례로」는 size_keys 를 옵션 쪽 말로 바꿔 싣는다 — 앱이 고른 옵션으로 칸을 찾게."""
    n: Counter = Counter()
    # 기본 대조에서 못 맞춘 칸은 별칭으로 다시 살피고, 순서만 맞은 칸도 원문 이름과 대조한다.
    aliases = _plain_size_aliases
    key = lambda x: next(iter(aliases(x)), None)
    for u, e in out.items():
        if e.get("axis") == "head":
            continue
        sizes = e.get("sizes") or {}
        cols = max((len(v) for v in sizes.values() if isinstance(v, list)), default=0)
        if not cols:
            continue
        names = e.get("size_names") or []
        r = rows_by_url.get(u) or {}
        opts = full_opts.get(u) or [o.strip() for o in (r.get("options") or "").split("|") if o.strip()]
        raw = lambda x: re.sub(r"\s+", "", _OPT_STOCK.sub("", _OPT_SOLDOUT.sub("", str(x)))).upper()
        # 못 알아보는 이름(ader-error 「A1」)은 글자 그대로를 말로 쓴다 — 옵션과 글자가 같으면 맞는다
        oal = [(key(o) or raw(o), set(aliases(o)) | {raw(o)}) for o in opts]
        okeys = list(dict.fromkeys(k for k, _ in oal if k))
        keys = [key(x) or raw(x) for x in names] if len(names) == cols else [None] * cols
        # 칸마다 말이 겹치는 옵션을 찾는다(「1(XS)」 칸 ↔ 「XS」 옵션 · 「55(1)」 ↔ 「1 (55)」). 하나로 정해지면 옵션 쪽 말로.
        matched = []
        if len(names) == cols:
            for x in names:
                al = set(aliases(x)) | {raw(x)}
                hit = list(dict.fromkeys(k for k, a in oal if al & a))
                matched.append(hit[0] if len(hit) == 1 else None)
        named_sizes = [k for k in okeys if key(k)]
        # 옵션에 색이 같이 섞여 있으면(「IVORY · 0 · BROWN」 · 「네온 · S · M」) 색을 빼고 사이즈 말만으로 차례를 본다 — 색 말까지 세면
        # 칸 수가 안 맞아 판매중 하나 사이즈 옷 3,588벌이 「모름」으로 남았다(2026-10-10 점검).
        sk = named_sizes if named_sizes and len(named_sizes) < len(okeys) else okeys
        ranks = [_opt_rank(k) for k in sk]
        ordered = len(sk) == cols and (cols == 1 or (None not in ranks and ranks == sorted(ranks)))
        if matched and all(matched) and len(set(matched)) == len(matched):
            e["size_keys"], e["size_match"] = matched, "같음"
        elif (keys and all(keys) and len(set(keys)) == len(keys)
              and all(key(k) for k in keys) and named_sizes and set(named_sizes) <= set(keys)):
            # 표가 옵션보다 칸이 많다 — 다 팔린 사이즈 칸이 표에 남은 것(frizmworks 「M · L · XL」 ↔ 옵션 「M · L」)
            e["size_keys"], e["size_match"] = keys, "같음"
        elif (cols == 1 and len(named_sizes) == 1 and len(names) == 1
              and _size_text(names[0]) in _ALPHA_LADDER and named_sizes[0] in _ALPHA_LADDER):
            # 표와 구매 옵션의 글자 호수가 다르면 한 칸이어도 실측을 옮겨 붙이지 않는다.
            # 노이스 1168–1170은 표에 S, 구매 옵션에 XS만 남아 있다.
            e["size_keys"], e["size_match"] = keys, "모름"
        elif cols == 1 and len(named_sizes) == 1:
            # 한 칸 표에 옵션 사이즈도 하나(색 옵션만 여럿) — 그 사이즈다
            e["size_keys"], e["size_match"] = named_sizes, "같음"
        elif cols == 1 and not named_sizes:
            # 한 칸 표인데 옵션에 사이즈 말이 없다(색만 · 옵션 없음) — 하나 사이즈다
            e["size_keys"], e["size_match"] = ["FREE"], "같음"
        elif ordered and all(m is None or m == okeys[i] for i, m in enumerate(matched or [None] * cols)):
            # 말이 안 겹치거나 일부만 읽혔는데(coor 「S · 5cm · 69cm」) 칸 수가 옵션 수와 같고 옵션이 차례로 서 있으며
            # 겹친 칸은 제자리다 — 차례대로 맞춘다. kirsh 처럼 겹친 칸이 자리가 어긋나면 안 맞춘다.
            e["size_keys"], e["size_match"] = sk, "차례로"
        elif not okeys:
            e["size_keys"], e["size_match"] = keys, ("같음" if all(keys) and len(set(keys)) == len(keys) else "모름")
        else:
            e["size_keys"], e["size_match"] = [m or k for m, k in zip(matched, keys)] if matched else keys, "모름"
        if e["size_match"] == "모름":
            expanded = _expanded_size_keys(names, cols, opts)
            if expanded:
                e["size_keys"], e["size_match"] = expanded
        if e["size_match"] != "같음":
            explicit_names = [_explicit_size_names(x) for x in names] if len(names) == cols else []
            explicit_opts = [a for o in opts if (a := _explicit_size_names(o))]
            # 옵션에 다른 사이즈가 더 있는 한 줄 표는 일부가 빠졌을 수 있다.
            explicit = None
            if explicit_names and (cols > 1 or len({size_key(o) for o in opts} - {None}) <= 1):
                source_text = (match_texts or {}).get(u, "")
                if r.get("brand_slug") == "rough-side" and len(set(explicit_names)) < cols:
                    explicit_names = _numbered_size_note(names, source_text) or explicit_names
                explicit = _explicit_size_keys(explicit_names, sizes, explicit_opts, source_text)
            if explicit:
                e["size_keys"], e["size_match"] = explicit, "같음"
            elif e["size_match"] == "차례로" and _unsafe_size_order(explicit_names, opts, e["size_keys"]):
                e["size_keys"], e["size_match"] = keys, "모름"
        n[e["size_match"]] += 1
    return n


# 단면 · 둘레 섞임 막이 — 같은 표 안에서 한 칸만 둘레로 적힌 것을 단면으로 맞춘다(앱 세션 2026-10-08: 「단면과 둘레가
# 섞이면 '조금 좁아요'가 통째로 틀린다. 빈칸보다 틀린 값이 더 위험하다」). 판 전 전수(84,662벌) 566벌:
#   가슴 ≥85, 또는 ≥70 이면서 어깨의 1.7배 넘음(kirsh 8814 「어깨 37 · 가슴 84」) → 반
#   허리 ≥58(nothing-written 스커트 「허리 60」), 또는 엉덩이보다 2cm 넘게 큼 → 반
#   엉덩이 ≥75, 또는 66 넘으면서 허리의 2.2배 넘음(anglan 「허리 28 · 엉덩이 75」) → 반
#   허리 규칙은 가슴이 있고 허리가 가슴의 1.15배 안이면 안 건다(오버핏 상의 · 원피스의 허리 단면)
# 반으로 나눠도 범위 밖이면(둘레가 아니라 엉뚱한 값) 그 칸을 뺀다 — 틀린 값을 남기지 않는다.
def unit_guard(out: dict, flat_values: dict | None = None) -> Counter:
    n: Counter = Counter()

    def lo(v):
        v = [x for x in (v or []) if isinstance(x, (int, float))]
        return min(v) if v else None

    def half(e, s, c):
        # 원문에 단면이라고 적힌 같은 값은 크기만 보고 다시 접지 않는다.
        if _explicit_flat(s, c, (flat_values or {}).get(u, {})):
            return
        v = [x / 2 if isinstance(x, (int, float)) else x for x in s[c]]
        rlo, rhi = RANGES.get(c, (0, 999))
        if all(rlo <= x <= rhi for x in v if isinstance(x, (int, float))):
            s[c] = v
            n["반:" + c] += 1
        else:
            s.pop(c)
            n["뺌:" + c] += 1

    for u, e in out.items():
        if e.get("source") == "manual" or e.get("axis") == "head" or not e.get("sizes"):
            continue
        s = dict(e["sizes"])
        before = dict(s)
        c, sh, w, h, th = (lo(s.get(k)) for k in ("가슴", "어깨", "허리", "엉덩이", "허벅지"))
        if c is not None and (c >= 85 or (sh and c >= 70 and c >= 1.7 * sh)):
            half(e, s, "가슴")
        # 상의 허리는 가슴과 같은 단면이라 크다(generalidea 오버핏 「가슴 63.5 · 허리 60」) — 가슴의 1.15배 안이면 단면이다
        if w is not None and (w >= 58 or (h and h < 75 and w > h + 2)) and not (c and w <= c * 1.15):
            half(e, s, "허리")
        w2 = lo(s.get("허리"))
        if h is not None and (h >= 75 or (w2 and h >= 66 and h >= 2.2 * w2)):
            half(e, s, "엉덩이")
        # 허벅지 > 엉덩이는 대개 엉덩이 쪽이 틀린 값이다(mardi-mercredi 「엉덩이 34 · 허벅지 44」) — 허벅지는 건드리지 않는다
        # 소매통 단면은 판매중 옷 가운데값이 19 남짓이고 볼륨 소매도 28 안팎이다 — 33 넘으면 둘레로 적은 것(and-you 「소매통 39 · 53」
        # 판매중 437벌, 2026-10-10 점검)
        sv = lo(s.get("소매통"))
        if sv is not None and sv >= 33:
            half(e, s, "소매통")
        if s != before:
            e["sizes"] = s
            n["표"] += 1
    return n


def sleeve_from_neck(out: dict, rows_by_url: dict) -> int:
    """반팔 · 하프셔츠인데 어깨 칸 없이 소매길이가 40 넘으면 목에서 잰 화장이다(돌먼 · 래글런 — anotheroffice 「Pigment Dolman S/S Tee」 48,
    ader-error 「Half Sleeve Shirt」 62). 판매중 111벌이 소매길이 칸에 앉아 앱이 「소매가 아주 길어요」라고 할 뻔했다(2026-10-10 점검).
    화장 칸이 이미 있으면 건드리지 않는다."""
    n = 0
    for u, e in out.items():
        r = rows_by_url.get(u) or {}
        s = e.get("sizes") or {}
        if e.get("source") == "manual":
            continue
        if r.get("subtype") not in ("반팔", "하프셔츠") or "어깨" in s or "화장" in s or not s.get("소매길이"):
            continue
        v = [x for x in s["소매길이"] if isinstance(x, (int, float))]
        if v and min(v) >= 40:
            s2 = dict(s)
            s2["화장"] = s2.pop("소매길이")
            e["sizes"] = s2
            n += 1
    return n


def trim_unsold_sizes(out: dict, rows_by_url: dict, full_opts: dict) -> Counter:
    n: Counter = Counter()
    for u, e in out.items():
        r = rows_by_url.get(u)
        allo = full_opts.get(u)
        if not r or not allo or e.get("source") == "manual" or e.get("size_parts") or e.get("axis") == "head":
            continue
        names = [str(x).strip() for x in (e.get("size_names") or [])]
        sizes = e.get("sizes") or {}
        if len(names) < 2 or not sizes or any(len(v) != len(names) for v in sizes.values()):
            continue
        up = [x.upper().replace(" ", "") for x in names]
        if len(set(up)) != len(up) or any(_opt_rank(x) is None for x in up):
            continue
        have = set().union(*(_opt_keys(o) for o in allo))
        keep = [i for i, x in enumerate(up) if x in have]
        if not keep or len(keep) == len(up) or keep != list(range(keep[0], keep[-1] + 1)):
            continue
        # 남길 호수의 자리만 골라 치수와 이름, 길이가 맞는 범위를 함께 자른다.
        e["sizes"] = {k: [v[i] for i in keep] for k, v in sizes.items()}
        e["size_names"] = [names[i] for i in keep]
        if e.get("ranges"):
            e["ranges"] = {k: [v[i] for i in keep] if len(v) == len(names) else v for k, v in e["ranges"].items()}
        n[e.get("brand_slug") or ""] += 1
    return n


# 하의(바지 · 스커트)에 선 가슴 — 하의 표에 가슴 칸은 없다. 이 칸이 서면 거의 모델 몸 치수다(코덱스 023 11번 margarin-fingers
# 4517 「허리 53 · 가슴 79」). 창고 전수(2026-10-02, 판 전 결과): 하의 갈래에 가슴 · 어깨가 선 표 377벌, 그중 한 칸 · 이름 없음
# 144벌. 셋업 · 오버롤 · 투웨이 · 품목이 빈 옷(다운 · 데님 재킷이 하의 칸에 든 것)에는 진짜 가슴 칸이 있어 안 본다.
#   · 가슴이 모두 70~100 — 옷 단면이 아니라 몸 둘레다(lartisan 4088 팬츠 「… 총장 99.5 · 가슴 79」, ostkaka 치노 「가슴 80」).
#     가슴만 지우고, 이름 없는 표면 같은 모델 줄의 허리(52 넘게 · 28 아래) · 엉덩이(78 넘게 · 40 아래)도 지운다.
#   · 한 칸 · 이름 없는 표의 가슴은 값과 상관없이 지운다. 가슴 38 아래 · 허리 21~28 · 엉덩이 30~40(없어도 됨)이면 인치 몸 치수
#     셋이라 허리 · 엉덩이도 지운다(rolarola 「가슴 30 · 허리 23 · 엉덩이 34.5」, till-i-die 778 와이드 팬츠). 어른 하의 단면
#     허리가 28 아래일 수는 없다. 엉덩이가 그 밖이면(lartisan 4694 「허리 28 · 엉덩이 44」) 옷 치수로 보고 가슴만 지운다.
_BOTTOM_ITEMS = {"팬츠", "슬랙스", "스커트", "미니스커트", "미디스커트", "롱스커트", "숏팬츠", "스웨트팬츠", "치노", "카고팬츠", "트랙팬츠", "레깅스", "카펜터팬츠",
                 "파티그팬츠", "파라슈트팬츠", "조거팬츠", "버뮤다",
                 "트레이닝팬츠", "퍼티그팬츠", "버뮤다팬츠", "데님팬츠"}   # 2026-10-09 세부품목 새 이름(crawl_cafe24.SUBTYPE_RENAME)
_NOT_PLAIN_BOTTOM = re.compile(r"(?i)(?<![a-z])set(?![a-z])|set-?up|세트|셋업|투피스|two[- ]?piece|&|\+|overall|오버롤|멜빵|"
                               r"점프|jump\s?suit|romper|롬퍼|(?<![a-z])bib(?![a-z])|2[- ]?way|투웨이|원피스|dress|브라|(?<![a-z])bra(?![a-z])")


def blank_bottom_model(out: dict, rows_by_url: dict) -> Counter:
    n: Counter = Counter()
    gone = []
    for u, e in out.items():
        r = rows_by_url.get(u)
        if not r or e.get("source") == "manual" or e.get("size_parts") or e.get("axis") == "head":
            continue
        if r.get("category_code") not in ("bottoms", "skirt") or r.get("subtype") not in _BOTTOM_ITEMS \
                or _NOT_PLAIN_BOTTOM.search(r.get("name") or ""):
            continue
        s = e.get("sizes") or {}
        ch = [v for v in (s.get("가슴") or []) if isinstance(v, (int, float))]
        if not ch:
            continue
        unnamed = not any(str(x).strip() for x in (e.get("size_names") or []))
        one = unnamed and max(len(v) for v in s.values()) == 1
        num = lambda lab: [v for v in (s.get(lab) or []) if isinstance(v, (int, float))]
        drop = set()
        hz, hp = num("허리"), num("엉덩이")
        if all(70 <= v <= 100 for v in ch):
            drop.add("가슴")
            if unnamed:
                if hz and all(v >= 52 or v <= 28 for v in hz):
                    drop.add("허리")
                if hp and all(v >= 78 or v <= 40 for v in hp):
                    drop.add("엉덩이")
        elif one and not ({"어깨", "소매길이", "암홀", "소매통"} & set(s)):
            # 한 칸 · 이름 없는 하의 표의 가슴은 값이 얼마든 그 옷 치수가 아니다(lartisan 「… 총장 64 · 가슴 31」 — 모델 가슴 31 인치).
            # 어깨 · 소매가 함께 선 표는 아예 다른 옷의 표이거나 갈래가 틀린 옷이라(years-ago 「… Jacket, Bermuda」) 여기서 안 본다.
            drop.add("가슴")
            if ch[0] <= 38 and hz and 21 <= hz[0] <= 28 and (not hp or 30 <= hp[0] <= 40):
                drop.add("허리")            # 인치 몸 치수 셋(가슴 · 허리 · 엉덩이)
                if hp:
                    drop.add("엉덩이")
        if not drop:
            continue
        e["sizes"] = {k: v for k, v in s.items() if k not in drop}
        if e.get("ranges"):
            e["ranges"] = {k: v for k, v in e["ranges"].items() if k not in drop}
        n[e.get("brand_slug") or ""] += 1
        if not e["sizes"]:
            gone.append(u)
    for u in gone:
        del out[u]
    return n


def drop_piece_tables(out: dict) -> tuple[int, int]:
    """칸 이름이 사이즈가 아닌 표를 뺀다. (옷 이름 = 세트·팩, 색 이름 = 색깔별 실측)

    둘 다 앱에서 「사이즈 고르기」 칸에 그대로 떠서, 손님이 「a maxi t-sh」나 「BLACK」을
    사이즈로 고르게 된다. 값이 맞든 틀리든 고를 수 없는 칸이라 통째로 뺀다 —
    없는 치수보다 틀린 치수가 나쁘다.
    """
    piece = color = 0
    for u in list(out):
        if out[u].get("source") == "manual":
            continue
        nm = out[u].get("size_names")
        if not nm or len(nm) < 2:
            continue
        if all(_SET_PIECE.search(str(x) or "") for x in nm):
            del out[u]; piece += 1
        elif all(_COLOR_NAME.match(str(x) or "") for x in nm):
            del out[u]; color += 1
    return piece, color


_RANK_LETTER = {0: "XXS", 1: "XS", 2: "S", 3: "M", 4: "L", 5: "XL", 6: "XXL", 7: "3XL"}


def _axes_rise(e: dict, names: list, tol: float = 1.0) -> bool:
    """빈 칸 없는 값 줄이 모두 적힌 차례대로 커지나(1cm 안 흔들림은 봐준다) — 하나는 실제로 커져야 한다."""
    rows = [v[:len(names)] for v in (e.get("sizes") or {}).values()
            if len(v) >= len(names) and all(isinstance(x, (int, float)) for x in v[:len(names)])]
    return bool(rows) and all(all(v[i + 1] >= v[i] - tol for i in range(len(v) - 1)) for v in rows) \
        and any(v[-1] > v[0] + tol for v in rows)


def fix_name_ladder(out: dict) -> Counter:
    """판독기가 사이즈 이름 하나를 잘못 읽어 차례가 깨진 표의 이름을 고친다 — 값은 건드리지 않는다.

    코덱스 감사(2026-10-27)의 「사이즈 커지는데 값 줄어듦」 가운데 이름이 차례를 벗어난 표 37벌을 그림과 대 보니:
      · 사다리의 빈 칸 하나에 딴 글자가 섰다 — generalidea 「S · 41 · L · XL」(M) · doffjason 「XS · 68 · M …」(S) ·
        easy-no-easy 「0 · 4 · 2 · 3」(1). 양옆 이름 사이에 들어갈 자리가 **딱 하나**일 때만 그 이름으로 채운다.
      · 매장이 그림에 이름을 뒤바꿔 적었다 — drawfit 「S · L · M · XL」(그림 그대로, 값 92 · 93 · 94 · 95 · 허리 39 · 40 · 42 · 44).
        모든 값 줄이 적힌 차례대로 커질 때만 이름을 크기 차례로 다시 놓는다(셋 이상일 때만 — 둘은 근거가 모자라다).
    그 밖(「S · 6 · M · L」처럼 들어갈 자리가 없는 것, noirer 「36 · 28 · 38」처럼 간격을 모르는 것)은 그대로 두고
    drop_reversed_labels 가 판단하게 한다. 사람 표(manual)는 손대지 않는다."""
    n = Counter()
    for u, e in out.items():
        names = [str(x) for x in (e.get("size_names") or [])]
        if len(names) < 3 or e.get("source") == "manual":
            continue
        rk = [_opt_rank(x) for x in names]
        if all(r is not None for r in rk) and rk == sorted(rk) and len(set(rk)) == len(rk):
            continue
        new = None
        # ① 사다리 빈 칸 하나 채우기
        letters = [r is not None and r < 100 for r in rk]
        digits = [x.isdigit() for x in names]
        for k in range(1, len(names) - 1):
            rest = [i for i in range(len(names)) if i != k]
            if all(letters[i] for i in rest):
                a, b = rk[k - 1], rk[k + 1]
                rr = [rk[i] for i in rest]
                if rr == sorted(rr) and len(set(rr)) == len(rr) and b - a == 2 and not (letters[k] and a < rk[k] < b):
                    lab = _RANK_LETTER[a + 1]
                    if a + 1 == 6 and any(re.fullmatch(r"\dXL", x, re.I) for x in names):
                        lab = "2XL"
                    new = names[:k] + [lab] + names[k + 1:]
                    break
            elif all(digits[i] for i in rest):
                iv = [int(names[i]) for i in rest]
                if iv != sorted(iv) or len(set(iv)) != len(iv):
                    continue
                steps = {int(names[i + 1]) - int(names[i]) for i in range(len(names) - 1)
                         if i + 1 != k and i != k}
                a, b = int(names[k - 1]), int(names[k + 1])
                if len(steps) == 1 and (d := steps.pop()) > 0 and b - a == 2 * d \
                        and not (digits[k] and a < int(names[k]) < b):
                    w = len(names[k - 1]) if names[k - 1].startswith("0") else 0
                    new = names[:k] + [str(a + d).zfill(w)] + names[k + 1:]
                    break
        if new is not None:
            if _axes_rise(e, new):
                e["size_names"] = new
                n["빈 칸 이름 채움"] += 1
            continue
        # ② 매장이 뒤바꿔 적은 이름 — 글자 사이즈(S · M · L …)뿐이고 값이 모두 차례대로 커질 때만.
        #    숫자 이름은 다시 놓지 않는다 — noirer 「36 · 28 · 38」의 28 은 뒤바뀐 게 아니라 잘못 읽은 것이다.
        if all(letters) and len(set(rk)) == len(rk) and _axes_rise(e, names, tol=0):
            e["size_names"] = [x for _, x in sorted(zip(rk, names))]
            n["뒤바뀐 이름 차례"] += 1
    return n


_FREE_NAME = re.compile(r"(?i)^\s*(?:free|f|one\s*size|o\.?s\.?|onesize|원사이즈|프리)(?:\s*size)?\s*$")


def collapse_twin_columns(out: dict, rows_by_url: dict) -> int:
    """한 사이즈만 파는 옷의 표가 같은 값 두 칸으로 선 것을 한 칸으로 줄인다.

    코덱스 sizes.duplicate(2026-10-27) — 옵션이 하나(「Free」 · 「001」 · 「S」)뿐인데 표 이름이 「173cm · 174cm」(anotheroffice —
    모델 키를 사이즈 이름으로 읽었다) · 「1 · 001」(kirsh) · 「S · ONLY」(j-koo) · 「INFO · mocha」(arend)로 두 칸이고 값이
    모든 칸에서 같았다(html 16벌). 앱에는 같은 사이즈가 둘로 떠 고를 수 없다. 옵션이 하나일 때만 줄인다 — 옵션이 둘 이상이면
    정말로 실측이 같은 두 사이즈일 수 있다(ava-molli S · M). 이름은 옵션과 같은 칸 이름, 없으면 사이즈 같은 옵션 이름,
    그것도 아니면(옵션이 색 이름) FREE. 사람 표는 손대지 않는다."""
    n = 0
    for u, e in out.items():
        names = [str(x) for x in (e.get("size_names") or [])]
        if e.get("source") == "manual" or len(names) != 2 or e.get("ranges") or e.get("size_parts"):
            continue
        axes = [v for v in (e.get("sizes") or {}).values() if len(v) == 2]
        if len(axes) < 3 or len(axes) != len(e["sizes"]) or not all(v[0] is not None and v[0] == v[1] for v in axes):
            continue
        opts = [o.strip() for o in ((rows_by_url.get(u) or {}).get("options") or "").split("|") if o.strip()]
        if len(opts) > 1:
            continue
        o = opts[0] if opts else ""
        if o in names:
            keep = o
        elif o and (_opt_rank(o) is not None or _FREE_NAME.match(o)):
            keep = o
        else:
            keep = "FREE"
        e["size_names"] = [keep]
        e["sizes"] = {k: v[:1] for k, v in e["sizes"].items()}
        n += 1
    return n


def drop_reversed_labels(out: dict, tol: float = 1.0) -> dict:
    """사이즈가 커지는데 값이 줄어드는 라벨을 그 상품에서 뺀다 — 틀린 치수는 없는 치수보다 나쁘다.

    판독기가 상세 그림의 숫자를 흘리거나 칸을 건너뛰면 한 줄이 밀린다(「52 5126 FOZ 50.8 64.8」— 총장이 빠져
    소매길이 자리에 어깨가 앉는다). 감사기가 33벌을 잡고 있었고 24벌이 한 매장에 몰렸다(2026-09-11). 어느 칸이
    틀렸는지 하나로 가려지는 것은 9벌뿐이라 짐작해 고치지 않는다 — 그 라벨을 통째로 비운다. 이름이 오름차순으로
    읽히는 표에서만(이름이 없거나 순서를 모르면 판단하지 않는다). 다른 라벨은 그대로 남는다."""
    n = Counter()
    for u, e in out.items():
        names = e.get("size_names") or []
        rk = [_opt_rank(str(x)) for x in names]
        if len(rk) < 2 or any(r is None for r in rk) or rk != sorted(rk) or len(set(rk)) != len(rk) \
                or e.get("source") == "manual":     # 사람 · 판독 값은 그대로(핏이 다른 줄이 섞인 표가 있다)
            continue
        for lab in list(e["sizes"]):
            v = e["sizes"][lab][:len(names)]
            # 빈 칸은 건너뛰고 이웃한 값끼리 견준다 — 예전엔 빈 칸이 하나라도 있으면 통째로 안 봐서
            # dnsr 「어깨 49 · 31 · 빈칸」(9벌) · big-union 「소매길이 65.6 · 빈칸 · 57.9」가 그대로 나갔다(코덱스 2026-10-27).
            if len(v) != len(names) or not all(x is None or isinstance(x, (int, float)) for x in v):
                continue
            w = [x for x in v if x is not None]
            if any(w[i + 1] < w[i] - tol for i in range(len(w) - 1)):
                del e["sizes"][lab]
                n[lab] += 1
        if not e["sizes"]:
            n["표가 비어 뺌"] += 1
    for u in [u for u, e in out.items() if not e.get("sizes")]:
        del out[u]
    return dict(n)


def clean_names(out: dict) -> dict:
    """사이즈 「이름」을 마지막에 한 번 훑는다. 값이 맞아도 이름이 「HEM」·「BLACK」이면 그 표는
    사이즈 표가 아니다 — 앱에서 사람이 그 글자를 그대로 본다(2026-09-05).

    조심할 것: 매장이 쓰는 이름은 생각보다 다양하다. 「3(M)」 686 · 「S (cm)」 639 ·
    「1 size 95」 458 · 「S/P」 52 는 전부 진짜다. 처음에 어휘 밖 이름을 모두
    「?」로 지우게 만들었다가 7,675개를 날릴 뻔했다. 그래서 **버리는 것은 좁게** 잡는다.
    (「SS」 369 도 진짜라고 적어 두었는데 틀렸다 — 한 매장 348벌의 옵션이 「S | M | L | XL」이었다.
    판독기가 S 를 SS 로 읽은 것. S 가 없고 M 이 있는 표의 SS 는 S 로 되돌린다, 2026-09-08.)

      · 이름이 전부 색이거나 전부 치수 이름이면 그 표는 사이즈 표가 아니다 — 통째로 버린다.
      · 뒤에 붙은 「(cm)」은 떼고, 「OOF」처럼 0을 O로 읽은 것은 되돌린다.
      · 알파벳 사이즈 사이에 낀 8·5 는 OCR 이 흘려 쓴 S 다.
      · 그 밖에는 매장이 적은 대로 둔다. 다만 치수 이름 하나(WIDTH·SIZE)나 한글 한 글자는 지운다.
    """
    try:
        import crawl_cafe24 as _cc
        colors = {a.strip().lower() for vs in _cc.COLOR_VOCAB.values() for a in vs}
        colors |= {k.lower() for k in _cc.COLOR_VOCAB}
    except Exception:
        colors = set()
    n = Counter()
    for u, e in list(out.items()):
        if e.get("source") == "manual":
            continue
        names = e.get("size_names")
        if not names:
            continue
        low = [str(x).strip() for x in names]
        if e.get("source") == "manual":
            pass                     # 사람이 적은 표는 이름이 「기본기장 · 롱기장」이어도 버리지 않는다
        elif colors and len(low) > 1 and all(x.lower() in colors for x in low):
            n["색상표라 버림"] += 1
            del out[u]
            continue
        elif all(canon_label(x) for x in low):
            n["치수 이름이라 버림"] += 1
            del out[u]
            continue
        alpha = sum(1 for x in low if re.fullmatch(r"[A-Za-z]{1,3}", x))
        new = []
        for x in low:
            y = _UNIT_TAIL.sub("", x).strip()
            if y != x:
                n["뒤의 (cm) 뗌"] += 1
            # 「OOF」·「OOM」·「OO1」— 앞의 00 을 O 로 읽은 것. 앞자리만 0 으로 되돌리고 끝 글자는 그대로
            # 둔다. 예전엔 M 도 2 로 바꿔 「OOM」이 「002」가 됐다 — 한 매장은 001·002·003 과 00S·00M·00L
            # 두 체계를 함께 쓰는데(HTML 표 145벌이 001·002, 판독기 값줄 머리 OOM 213·005 228), 그 바람에
            # 00M 옷 213벌이 002 라는 딴 체계의 이름을 달았다(2026-09-08).
            # 「OS」(one size)는 건드리지 않는다 — 앞자리가 둘이거나, 하나면 뒤가 숫자일 때만.
            if re.fullmatch(r"[0O]{2}[0-9OMSFL]|[0O][0-9]", y, re.I):
                z = y[:-1].upper().replace("O", "0") + y[-1].upper().replace("O", "0")
                if z != y.upper():
                    n["O 를 0 으로"] += 1
                y = z
            if y in _OCR_SIZE and alpha >= 1:
                y = _OCR_SIZE[y]; n["8·5 를 S 로"] += 1
            elif e.get("source") != "manual" and (canon_label(y) or re.fullmatch(r"[가-힣]", y) or NOT_A_SIZE.match(y)):
                y = ""; n["이름이 아니라 지움"] += 1
            new.append(y)
        # 「SS」는 S 를 겹쳐 읽은 것이다 — S 가 따로 없고 M 이 있을 때만(SS·S·M·L 로 파는 매장은 그대로).
        if "SS" in new and "S" not in new and "M" in new:
            new = ["S" if x == "SS" else x for x in new]
            n["SS 를 S 로"] += 1
        # 같은 표에 00M·00L·00F 가 있으면 「005」는 00S 다(S 를 5 로 읽음). 005 혼자면 그대로 — 짐작하지 않는다.
        if "005" in new and any(re.fullmatch(r"00[SMLF]", x) for x in new):
            new = ["00S" if x == "005" else x for x in new]
            n["005 를 00S 로"] += 1
        # 같은 표에 00S·00L 이 있고 00M 이 없으면 「002」는 00M 이다(M 을 2 로 읽음). 숫자 체계(001·002)는 글자
        # 체계와 한 표에 섞이지 않는다.
        if "002" in new and "00M" not in new and any(x in ("00S", "00L") for x in new):
            new = ["00M" if x == "002" else x for x in new]
            n["002 를 00M 으로"] += 1
        # 판독기 표에서 사이즈로 읽히지 않는 글자(「EPEE」·「S728」·「WIDTH」·「K」)와 네 자리 넘는 숫자
        # (「1915」·「7002」— 모델 번호·연도)는 이름이 아니다. 비운다(이름이 그것뿐이면 표는 이름 없는
        # 표가 되고, 값 있는 자리는 「?」로 남는다). 매장 옵션이 있으면 뒤에서 names_from_options 가 채운다.
        # 「L.」은 L 이다. 숫자 사이에 낀 「O」 하나는 0 이다. 틀린 이름은 없는 이름보다 나쁘다(2026-09-08, 128벌).
        if e.get("source") in ("ocr", "sibling"):
            digits_else = all(re.fullmatch(r"\d{1,3}", x) for x in new if x and x != "O")
            for i, y in enumerate(new):
                if not y:
                    continue
                yy = y.upper().rstrip(".")
                if y == "O" and digits_else and len(new) > 1:
                    new[i] = "0"; n["O 를 0 으로"] += 1
                elif re.fullmatch(r"[A-Za-z][A-Za-z0-9.]*", y):
                    if yy in _OCR_NAME_OK:
                        if yy != y:
                            new[i] = yy; n["끝의 점 뗌"] += 1
                    else:
                        new[i] = ""; n["사이즈로 읽히지 않는 글자 비움"] += 1
                elif re.fullmatch(r"\d{4,}", y):
                    new[i] = ""; n["네 자리 넘는 숫자 비움"] += 1
        if e.get("source") != "manual":
            new = blank_stray_numbers(new)
        # ① 이름도 값도 없는 자리는 통째로 뺀다 — 표 밑에 붙은 「MODEL 179cm/68kg」 줄이
        #    사이즈 한 칸으로 잡혀 앱에 값 없는 「?」 사이즈가 섰다(frizmworks).
        vals = e.get("sizes") or {}
        keep = [i for i, y in enumerate(new)
                if y or any(i < len(v) and v[i] is not None for v in vals.values())]
        if keep and len(keep) < len(new):
            new = [new[i] for i in keep]
            e["sizes"] = {c: [v[i] for i in keep if i < len(v)] for c, v in vals.items()}
            n["값 없는 빈 자리 뺌"] += 1
        # ② 같은 이름이 잇달아 나오고 값이 서로 어긋나지 않으면 한 줄로 접는다 — 판독기가
        #    같은 줄을 두 번 읽은 것이다(mardi 「S M M L」). 값이 정말 다르면 접지 않는다.
        vals = e.get("sizes") or {}
        i = 1
        while i < len(new):
            # 이름이 같은 두 줄인데 딱 한 라벨만 어긋나면, 어느 쪽이 맞는지 알 수 없다.
            # 그 라벨만 비우고 접는다 — 어긋나는 값을 둘 다 이고 있느니 하나를 비우는 게 낫다.
            # 다른 라벨 둘 이상이 같아야 같은 옷으로 본다(mardi 「FREE·FREE」의 총장 65·65 ·
            # 어깨 46·46 · 가슴 54·54 인데 소매길이만 12·18 인 꼴, 2026-09-06 실측 24벌).
            clash = _clash(vals, i - 1, i) if new[i] and new[i] == new[i - 1] else None
            same = 0
            if clash is not None:
                same = sum(1 for lab, v in vals.items()
                           if i < len(v) and v[i - 1] is not None and v[i - 1] == v[i])
            if clash is not None and len(clash) == 1 and same >= 2:
                # 두 자리를 다 비운다. 한쪽만 비우면 아래 접기가 다른 쪽 값으로 채워
                # 결국 「둘 중 하나를 골라 준」 꼴이 된다 — 어느 쪽이 맞는지 우리는 모른다.
                vals[clash[0]][i - 1] = None
                vals[clash[0]][i] = None
                n["어긋나는 한 라벨을 비우고 접음"] += 1
                clash = []
            if new[i] and new[i] == new[i - 1] and (clash == [] or _mergeable(vals, i - 1, i)):
                for v in vals.values():
                    if i < len(v):
                        v[i - 1] = v[i - 1] if v[i - 1] is not None else v[i]
                        del v[i]
                del new[i]
                n["같은 이름 두 줄을 접음"] += 1
            else:
                i += 1
        if not any(new):
            e["size_names"] = None
        elif new != low:
            e["size_names"] = [x if x else "?" for x in new]
    return dict(n)


# 원래 아주 짧은 옷 — 총장을 건드리지 않는다. 볼레로는 24cm 가 맞고 코르셋은 28cm 가 맞다.
SHORT_BODY_NAME = re.compile(
    r"크롭|crop|볼레로|bolero|코르셋|corset|뷔스티에|bustier|브라렛|bralette|튜브\s?탑|"
    r"홀터\s?탑|비키니|bikini|파자마|pajama|잠옷|셋업|세트|\bset\b", re.I)

SHORT_SLEEVE_NAME = re.compile(
    r"반팔|숏\s?슬리브|short\s?sleeve|half\s?sleeve|하프\s?슬리브|캡\s?슬리브|cap\s?sleeve|"
    r"슬리브리스|sleeveless|민소매|나시|베스트|vest|조끼|s/s\b", re.I)


# 품목×라벨 범위는 2026-12-09 창고의 0.5 · 99.5 백분위에 0.75 · 1.25 를 곱하고
# 하한은 내림, 상한은 올림해 소수 첫째 자리까지 적었다.
# lingseoul 의 소매부리 값이 밑단에서 빠질 때 다른 매장 밑단도 비워졌다. 그 뒤로 실행 때마다 범위를 내지 않는다.
# 표에 없는 품목×라벨은 전체 라벨 범위(_ranges_cm)만 적용한다.
_DI_LIMITS = {
    "Accessories": {"총장": (18, 200)},
    "Denim": {"뒤밑위": (24.3, 63.8), "밑단": (12.7, 45.7), "밑위": (17.2, 53.2), "엉덩이": (31.5, 81.3), "총장": (49.5, 150), "허리": (23.6, 59.7), "허벅지": (18.3, 53.8)},
    "Dresses": {"가슴": (22.5, 107.5), "밑단": (7.8, 157.5), "소매길이": (7.1, 96.3), "소매단": (6.3, 36.3), "소매통": (9, 76.9), "암홀": (9.7, 48.7), "어깨": (18, 83.8), "엉덩이": (26.4, 105), "총장": (27.7, 183.8), "허리": (18.7, 88.8), "화장": (15.3, 107.5)},
    "Jewelry": {"총장": (18, 200)},
    "Knitwear": {"가슴": (24, 87.5), "밑단": (18, 80.7), "소매길이": (11, 100), "소매단": (5.0, 30.8), "소매통": (7.5, 52.5), "암홀": (12, 47.5), "어깨": (22.5, 86.3), "총장": (26.2, 93.8), "허리": (16.5, 89.4), "화장": (25.5, 120)},
    "Outerwear": {"가슴": (32.6, 98.2), "밑단": (23.6, 99.3), "소매길이": (16.8, 103.8), "소매단": (6, 37.5), "소매통": (7.8, 65.5), "암홀": (14.6, 52.5), "어깨": (28.5, 85.7), "총장": (33.3, 157.5), "허리": (17.2, 86.3), "화장": (35.2, 122.5)},
    "Pants": {"뒤밑위": (21, 67.5), "밑단": (8.6, 60), "밑위": (15, 55), "소매단": (9, 35), "엉덩이": (26.2, 90), "총장": (20.2, 145), "허리": (21, 60), "허벅지": (16.5, 58.8)},
    "Shirts": {"가슴": (30.7, 100), "밑단": (25.5, 93.8), "소매길이": (12.7, 86.9), "소매단": (6.7, 32.5), "소매통": (7.5, 65), "암홀": (13.8, 43.8), "어깨": (27, 85), "총장": (36.7, 107.5), "허리": (16.5, 92.5), "화장": (30, 118.8)},
    "Skirts": {"밑단": (8.4, 138.2), "밑위": (9.3, 60.7), "엉덩이": (27.7, 96.3), "총장": (19.5, 127.5), "허리": (21, 85), "허벅지": (13.5, 68.8)},
    "Tops": {"가슴": (23.2, 93.8), "밑단": (18.7, 88.8), "소매길이": (7.5, 100), "소매단": (5.6, 37.5), "소매통": (7.5, 63.8), "암홀": (10.1, 45), "어깨": (21.7, 88.2), "엉덩이": (22.5, 106.3), "총장": (22.8, 101.3), "허리": (16.5, 88.8), "화장": (19.8, 121.3)},
}
# 상세 글에서 읽은 비키니 · 크롭 재킷처럼 작은 밑단은 같은 사이즈 가슴에 견줘 살린다.
# OCR 은 열이 밀리면 가슴과 밑단이 함께 틀릴 수 있다(ronron 2355). OCR 과 출처가 섞일 수 있는 형제 표에는 적용하지 않는다.
_DI_HEM_OF_CHEST = 0.48


def drop_impossible(out: dict, rows_by_url: dict) -> int:
    """품목을 놓고 봤을 때 있을 수 없는 값을 비운다.

    라벨 전체 범위(size_labels.json 의 _ranges_cm)는 옷 종류를 안 가린다. 총장 24~160 이라
    코트의 총장 27cm 도, 청바지의 총장 160cm 도 통과한다. 그런데 같은 라벨이라도 품목마다
    사는 자리가 다르다. 그 자리를 품목×라벨 표(_DI_LIMITS)로 적어 두고, 벗어나면 비운다.
    표는 창고 값에서 한 번 낸 것이고 실행할 때마다 다시 내지 않는다(표 위 주석) — 그래야
    한 매장의 값 수백 개가 들어오고 나가도 다른 매장의 값이 지워지거나 살아나지 않는다.

      frizmworks Nyco hooded oscar jacket   총장 27.5 (어깨 70 · 가슴 67 · 소매 65)
      far-from-what FAR FLARE JEAN          총장 140·160
      diafvine A-2 Flight Jacket            소매길이 8 (어깨 49 · 가슴 60.5 · 총장 66)
      andersson-bell DENIM LACE HEM SKIRT   허리 60.1 인데 엉덩이 48.5 — 허리가 더 넓다
      grove ELO MIDI SKIRT                  총장 126.5 (미디 스커트다)

    수기 표는 건너뛴다.
      · 표 전체에 정상 수치 칸이 둘 이상일 때만 비운다. 같은 라벨의 여러 호수도 칸마다 센다.
      · 이름이 반팔·민소매·베스트 등으로 짧은 소매를 가리키면 소매길이·화장·소매단을 둔다.
        badblood 「알파1 유틸리티 숏슬리브 자켓」의 소매길이 11cm 는 맞는 값이다.
      · 크롭·볼레로·세트 등 짧은 기장에 해당하는 이름이면 총장·기장을 둔다.
      · HTML 출처의 밑단은 하한보다 작아도 같은 사이즈 가슴이 정상이고 제 비율이면 둔다.

    값을 지어내지 않고 비우기만 한다 — 없는 치수보다 틀린 치수가 나쁘다.
    """
    def fits(lim, sz, lab, i, x, allow_small_hem):
        lo, hi = lim[lab]
        if lo <= x <= hi:
            return True
        if allow_small_hem and lab == "밑단" and x < lo and "가슴" in lim:
            ch = sz.get("가슴") or []
            c = ch[i] if len(ch) == len(sz[lab]) else None
            # 가슴이 제자리에 있을 때만 보증인이 된다 — 가슴 칸도 틀린 표는 믿을 것이 없다
            if (isinstance(c, (int, float)) and lim["가슴"][0] <= c <= lim["가슴"][1]
                    and x >= _DI_HEM_OF_CHEST * c):
                return True
        return False

    dropped = 0
    for u, e in out.items():
        r = rows_by_url.get(u) or {}
        lim = _DI_LIMITS.get(r.get("category"))
        if not lim:
            continue
        sz = e.get("sizes") or {}
        allow_small_hem = e.get("source") == "html"
        ok = bad = 0
        for lab, vs in sz.items():
            if lab not in lim:
                continue
            for i, x in enumerate(vs):
                if isinstance(x, (int, float)) and x > 0:
                    if fits(lim, sz, lab, i, x, allow_small_hem):
                        ok += 1
                    else:
                        bad += 1
        if bad == 0 or ok < 2 or e.get("source") == "manual":
            continue
        name = r.get("name") or ""
        short = SHORT_SLEEVE_NAME.search(name)
        cropped = SHORT_BODY_NAME.search(name)
        # 비울 칸을 먼저 다 고른 뒤 비운다 — 밑단의 보증인(가슴)이 같은 판에서 먼저 비워져도 판정이 바뀌지 않게
        gone = []
        for lab, vs in sz.items():
            if lab not in lim:
                continue
            if short and lab in ("소매길이", "화장", "소매단"):
                continue
            if cropped and lab in ("총장", "기장"):
                continue
            for i, x in enumerate(vs):
                if isinstance(x, (int, float)) and x > 0 and not fits(lim, sz, lab, i, x, allow_small_hem):
                    gone.append((lab, i))
        for lab, i in gone:
            sz[lab][i] = None
            dropped += 1
        e["sizes"] = {lab: vs for lab, vs in sz.items()
                      if any(v is not None for v in vs)}
    return dropped


# ── 이미 받아 둔 글(설명글 · 사이즈가이드 창)에서 못 읽던 꼴 — 2026-10-01 parseB 갈래 ──────────────────────
# 분류 결과(cls/result1~3)가 짚은 매장들은 실측이 **글로** 창고에 있는데 읽는 갈래가 없었다. 기존 해석기는
# 건드리지 않고 새 함수로만 덧붙인다 — 부르는 자리도 「기존 갈래가 다 못 읽었을 때」뿐이다.

# ① 한 사이즈(FREE)만 적은 「SIZE (CM) FREE 총기장 73 어깨넓이 49 가슴둘레 122 … 사이즈는 둘레 기준」 — ostkaka.
# parse_names_slash_rows 는 이름이 둘 이상일 때만 받는다(「S / M」). 이 매장 옷 62벌 가운데 대부분이 FREE 라 크롤러가
# 잡은 공용 아동 인치표(「가슴inches 22 23 …」 — 공용표로 걸러진다)만 남고 실측은 비어 있었다. 몇 벌은 OCR 이 모델 세 명의
# 몸 치수(「Bust 81cm 78cm 80cm」)를 가슴 · 허리 세 칸으로 읽어 그게 섰다(ostkaka 1641 · 1643).
# 「FREE 긴팔 총기장 50 … 나시 총기장 47 …」(트윈 세트)는 첫 벌만 — 라벨이 다시 나오면 거기서 끊는다.
# 「FREE SHIRT / BUSTIER 총기장 72 / 16.5 …」처럼 벌 이름을 빗금으로 이은 것은 어느 칸이 어느 벌인지 몰라 받지 않는다.
_FR_HEAD = re.compile(r"(?:SIZE|사이즈)\s*[\(（]\s*CM\s*[\)）]\s*[\ufeff\u200b\s]*(?:FREE|F|ONE\s?SIZE|OS)"
                      r"(?:\s+(?:긴팔|반팔|나시|이너|아우터|가디건|조끼|베스트|상의|하의))?(?=[\s\ufeff\u200b])", re.I)
_FR_PAIR = re.compile(r"[\ufeff\u200b\s]*([가-힣A-Za-z][가-힣A-Za-z.]{0,7})\s*[:：]?\s*(\d{1,3}(?:\.\d{1,2})?)(?![\d.]|\s*/\s*\d|\s*[xX×*]\s*\d)")
# 표 뒤에 이어지는 모델 몸 치수(「MODEL 171.5CM BUST 76 WAIST 57」)에서 멈춘다 — 모르는 라벨은 건너뛰고 잇기 때문에
# 이 낱말을 막지 않으면 BUST 가 가슴으로 들어올 수 있다.
_FR_STOP = re.compile(r"(?i)^(?:model|모델|height|키|신장|bust|waist|hips?|weight|몸무게|체중)$")


def parse_free_rows(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    best = None
    for m in _FR_HEAD.finditer(text or ""):
        pos, cols = m.end(), {}
        while True:
            r = _FR_PAIR.match(text, pos)
            if not r or _FR_STOP.match(r.group(1)):
                break
            # 「어깨끈 29.5」는 끈 길이다 — 별칭으로는 어깨가 되지만 어깨너비가 아니다(ostkaka 1936 페플럼 탑)
            c = None if "끈" in r.group(1) else canon_label(r.group(1))
            if c and c in cols:
                break                          # 같은 라벨이 또 — 둘째 벌이 시작됐다
            if c:
                cols[c] = (r.group(1), [r.group(2)])
            pos = r.end()                      # 모르는 라벨(「A.H」 · 「목넓이」)은 건너뛰고 잇는다
        if len(cols) < 2:
            continue
        note = _NS_NOTE.search(text[pos:pos + 200])
        # 매장이 기준을 적지 않았으면 값 크기로 둘레를 짐작하지 않는다 — nick-nicole 플레어 스커트(6693)
        # 「허리 32 엉덩이 48 밑단 78」의 밑단 78 은 단면인데 문턱(60)을 넘는다고 접으면 엉덩이보다 좁은 39 가 된다.
        # 라벨에 「둘레」가 붙은 칸은 부르는 쪽(halve_girth_lines)이 이미 접었다.
        got = _ns_cols(cols, note.group(1) if note else "단면")
        if len(got) >= 2 and (best is None or len(got) > len(best[1])):
            best = (["FREE"], got)
    return best


# ①-2 「SIZE (CM) FREE INNER / VEST 총기장 55.5 / 49 어깨 37 가슴 87 / 74 …」 — 벌 이름을 빗금으로 이은 트윈 세트(ostkaka 1848 ·
# 1862 · 1937 · 1990 · 1991 · 2151 · 2560, 2026-10-01). 크롤러 표는 두 벌을 두 사이즈로 읽어 「총장 [55.5, 49]」로 섰고 이름이 없어 끝까지
# 살아남았다(가슴 87 은 둘레인데 그대로였다). **첫 벌만** 받는다 — 「값 / 값」 칸의 앞 값. 값이 하나뿐인 칸(「어깨 37」 · 「소매기장 67」)은
# 어느 벌 것인지 글만으로는 모르므로 버린다.
_FPS_HEAD = re.compile(r"(?:SIZE|사이즈)\s*[\(（]\s*CM\s*[\)）]\s*[\ufeff\u200b\s]*(?:FREE|F|ONE\s?SIZE)\s+"
                       r"([A-Za-z가-힣]{2,10})\s*/\s*([A-Za-z가-힣]{2,10})(?=\s)", re.I)
_FPS_PAIR = re.compile(r"[\ufeff\u200b\s]*([가-힣A-Za-z][가-힣A-Za-z.]{0,7})\s*[:：]?\s*(\d{1,3}(?:\.\d{1,2})?)(?:\s*/\s*(\d{1,3}(?:\.\d{1,2})?))?(?![\d.]|\s*/\s*\d)")


def parse_free_piece_slash(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    m = _FPS_HEAD.search(text or "")
    if not m or canon_label(m.group(1)) or canon_label(m.group(2)):
        return None                            # 「FREE 총장 / 어깨 …」라면 벌 이름이 아니라 라벨이다
    pos, cols = m.end(), {}
    while True:
        r = _FPS_PAIR.match(text, pos)
        if not r or _FR_STOP.match(r.group(1)):
            break
        c = None if "끈" in r.group(1) else canon_label(r.group(1))
        if c and c in cols:
            break
        if c and r.group(3):
            cols[c] = (r.group(1), [r.group(2)])
        pos = r.end()
    if len(cols) < 2:
        return None
    note = _NS_NOTE.search(text[pos:pos + 200])
    got = _ns_cols(cols, note.group(1) if note else "단면")
    return (["FREE"], got) if len(got) >= 2 else None


# ② 세트의 벌마다 덩어리로 적은 글 — nick-nicole(2026-10-01 · 6554 · 6557 · 5053):
#     SIZE(CM) PANTS 허리단면 33 허벅지단면 32 … 총장 104 SKIRT 허리 34 엉덩이 39 밑단 41 총장 79
#     SIZE(cm) FREE PANTS - 허리 27 … 총장 105 SKIRT - 허리 35 …
# 크롤러는 PANTS · SKIRT 를 사이즈 이름으로 보고 두 벌에 다 있는 라벨만 두 칸으로 남겼다(밑단 [27, 41]) — 그 표는
# 끝에서 drop_piece_tables 가 통째로 뺀다. **상품의 갈래(category)에 맞는 벌 하나만** 받는다: 바지 갈래면 PANTS.
# 맞는 벌이 없거나 둘 이상이면 받지 않는다(어느 벌이 이 상품인지 모른다).
_PC_PIECE = {
    "Pants": r"pants|trousers|bottoms?|slacks|팬츠|바지|슬랙스",
    "Denim": r"pants|denim|jeans?|bottoms?|팬츠|바지|데님",
    "Skirts": r"skirt|스커트|치마",
    "Tops": r"tops?|tee|t-?shirts?|shirts?|blouse|티셔츠|셔츠|블라우스|상의",
    "Shirts": r"shirts?|blouse|셔츠|블라우스",
    "Knitwear": r"knit|cardigan|sweater|니트|가디건",
    "Outerwear": r"jacket|coat|outer|vest|jumper|자켓|재킷|코트|조끼|점퍼",
    "Dresses": r"dress|원피스",
}
_PC_ANY = "|".join(sorted({w for v in _PC_PIECE.values() for w in v.split("|")}, key=len, reverse=True))
_PC_HEAD = re.compile(r"(?:SIZE|사이즈)\s*(?:[\(（]\s*cm\s*[\)）])?\s*(?:FREE\s+|F\s+)?(?=(?:" + _PC_ANY + r")\b)", re.I)
_PC_TOK = re.compile(r"\s*(" + _PC_ANY + r")\b\s*[-:：]?", re.I)


def parse_piece_sections(text: str, category: str) -> tuple[list[str] | None, dict[str, list[float]]] | None:
    want = _PC_PIECE.get(category or "")
    if not want:
        return None
    for m in _PC_HEAD.finditer(text or ""):
        pos, pieces = m.end(), []
        free = bool(re.search(r"(?i)FREE|F\s*$", m.group(0)))
        while True:
            t = _PC_TOK.match(text, pos)
            if not t:
                break
            pos, cells = t.end(), {}
            while True:
                r = _FR_PAIR.match(text, pos)
                if not r or _FR_STOP.match(r.group(1)):
                    break
                c = None if "끈" in r.group(1) else canon_label(r.group(1))
                if c and c in cells:
                    break
                if c:
                    cells[c] = r.group(2)
                pos = r.end()
            pieces.append((t.group(1), cells))
        if len(pieces) < 2:
            continue
        hit = [cells for nm, cells in pieces if re.fullmatch(want, nm, re.I)]
        if len(hit) != 1 or len(hit[0]) < 2:
            return None
        cols = {c: [fix_value(c, v)] for c, v in hit[0].items()}
        cols = {c: v for c, v in cols.items() if v[0] is not None}
        return (["FREE"] if free else None, cols) if len(cols) >= 2 else None
    return None


# ③ 라벨도 값도 빗금으로 잇되 값마다 「cm」를 붙인 글 — dnsr 1971(2026-10-01):
#     가슴/소매(래글런)/암홀/총길이 67cm/88cm/31cm/71.5cm 69cm/90cm/32cm/73cm 71cm/92cm/33cm/74.5cm
# parse_slash_table 의 값 줄 눈이 「67cm/」에서 걸렸다. 빗금 사이의 cm 만 떼고 그 해석기에 그대로 넘긴다.
# 래글런 소매는 목점에서 소매끝까지 재므로 화장이다(88 — 소매길이로는 나올 수 없는 값).
_SC_CM = re.compile(r"(?<=\d)\s*cm\s*(?=/)|(?<=/)\s*(\d{1,3}(?:\.\d)?)\s*cm(?![A-Za-z가-힣])", re.I)
_SC_RAGLAN = re.compile(r"소매\s*[\(（]\s*(?:래글런|레글런|라글란|raglan)\s*[\)）]", re.I)


def parse_slash_table_cm(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    # 괄호 머리 꼴(「SIZE (총장 / 어깨너비 / 가슴 단면 / 밑단) S l 54cm / 34cm / 35cm」)은 parse_paren_slash 몫이다.
    # 여기서 받으면 라벨 넷에 값 셋인 줄을 「가슴 / 밑단」을 떼고 맞춰 읽는다(badblood 14377, 2026-10-01 전후 대조).
    if not text or not re.search(r"\dcm\s*/\s*\d", text, re.I) or _PAREN_HEAD.search(text):
        return None
    t = _SC_RAGLAN.sub("화장", text)
    t = _SC_CM.sub(lambda m: m.group(1) or "", t)
    got = parse_slash_table(t)
    if not got:
        return None
    # 이름 없는 줄에 parse_slash_table 이 차례 번호(1 · 2 · 3)를 붙인다 — 지어낸 이름이라 비워 두고 매장 옵션에서
    # 채우게 한다(dnsr 1971 옵션 「S | M | L」).
    names = None if got[0] == [str(i + 1) for i in range(len(got[0]))] else got[0]
    return names, got[1]


# ⑥ 「SIZE (총장 / 가슴 단면 / 밑단) S l 36cm / / 36cm / 34cm」 — 빗금이 두 번 겹친 빈 칸(badblood 12851 · 12852, 수집기 갈래가
# 넘김 2026-10-01). parse_paren_slash 의 값 줄 눈은 칸마다 수를 요구해서 줄째 놓쳤다. 괄호 머리 뒤 400자 안의 빗금 줄만 다듬는다:
#   칸 수 = 라벨 수이고 빈 칸이 있으면 → 그 칸만 비운다(「0」을 넣어 fix_value 가 무리 밖으로 버리게 한다).
#   칸 수 = 라벨 수 + 1 이고 빈 칸이 딱 하나면 → 그 빈 칸은 칸이 아니다(빗금이 한 번 더 찍혔거나, 머리에 없는 칸이다).
#     어느 쪽으로 읽어도 남은 세 값의 자리는 같다. 그 밖의 꼴은 짐작하지 않고 그대로 둔다(못 읽는다).
_PB_CELL = r"\d{1,3}(?:[.,]\d{1,2})?\s*(?:cm)?"
_PB_RUN = re.compile(rf"(?:{_PB_CELL})?(?:\s*/\s*(?:{_PB_CELL})?)+(?<!/)", re.I)


def parse_paren_slash_blank(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    if not text or not re.search(r"/\s*/", text):
        return None
    out, last, changed = [], 0, False
    for m in _PAREN_HEAD.finditer(text):
        n = len(re.split(r"[/,·|]", m.group(1)))
        a, b = max(m.end(), last), min(len(text), m.end() + 400)
        if a >= b:
            continue
        seg = text[a:b]

        def fix(r: re.Match) -> str:
            nonlocal changed
            slots = [x.strip() for x in r.group(0).split("/")]
            blanks = [k for k, x in enumerate(slots) if not x]
            if not blanks or not re.search(r"\d", r.group(0)):
                return r.group(0)
            if len(slots) == n:
                slots = [x or "0" for x in slots]
            elif len(slots) == n + 1 and len(blanks) == 1:
                slots = [x for x in slots if x]
            else:
                return r.group(0)
            changed = True
            return " / ".join(slots)
        out.append(text[last:a])
        out.append(_PB_RUN.sub(lambda r: fix(r) if "/" in r.group(0) else r.group(0), seg))
        last = b
    if not changed:
        return None
    out.append(text[last:])
    return parse_paren_slash("".join(out))


# ⑦ 「SIZE INFO(CM) / Size / Shoulder / Bust / Length / 1 (Women) / 45 / 52 / 60 / 2 / 56.5 / 61 / 72」 — 칸마다 줄이 바뀐
#    표가 상품 설명글에 그대로 실린 꼴(taille, imweb · 2026-10-02 lowcov 갈래). 판매중 의류 빈칸 142벌이 전부 이 꼴인데
#    읽는 갈래가 없었고(parse_stack_rows 는 사이즈가이드 창 글에만 건다), 이름 칸이 「1 (Women)」 · 「2 (27-28inch)」라
#    그 함수의 이름 검사도 못 지난다. 더 나쁜 것은 크롤러가 이 글에서 「총장 80 · 허리 28」을 뽑아 둔 상품이다 —
#    80 은 「80년대 …」 소개글, 28 은 모델 「Waist 28inch」에서 왔다(taille 814 · 816 · 817 · 825 · 831).
#    **칸 수가 딱 맞는 줄만 받는다.** 칸이 모자란 줄(「2 / 49 / 57 / 58」 — 라벨 넷에 값 셋)은 어느 칸이 빠진 것인지
#    글로는 모르므로 그 줄부터 버린다(taille 1291 · 1369 · 1621 …). 칸이 빠진 까닭은 수집기가 겹친 줄을 지운 것이다
#    (stores/_imweb.py _dedupe_lines — 다음 수집부터 고쳐진다). 「-」 · 「Raglan」처럼 매장이 칸에 적은
#    낱말은 빈칸으로 센다. 사이즈 이름이 숫자면 1, 2, 3 … 차례여야 한다 — 칸이 밀리면 다음 줄의 이름(「2」)이 값으로
#    먹혀 들어가는데, 그때 이름 차례가 깨지므로 거기서 걸린다.
_IS_HEAD = re.compile(r"(?i)^size\s*info\b")
_IS_SIZE = re.compile(r"(?i)^(?:size|사이즈)$")
_IS_STOP = re.compile(r"(?i)^(?:error\s*range|model\s*size|model\b|모델|[*※])")
_IS_NAME = re.compile(r"^(\d|XXS|XS|S|M|L|XL|XXL|2XL|F|FREE|OS|ONE\s*SIZE)"
                      r"(?:\s*\((?:unisex|wom[ae]ns?|m[ae]ns?|\d{2}\s*[-~]\s*\d{2}\s*(?:inch|in)?)\))?$", re.I)
_IS_VAL = re.compile(r"^(\d{1,3}(?:[.,]\d+)?)\s*(?:c?m)?\s*(?:\((?:drop)\))?$", re.I)
_IS_BLANK = re.compile(r"(?i)^(?:-|–|—|x|raglan)$")


def info_stack_layout(body: str) -> bool:
    """「SIZE INFO … / Size / 라벨 / 라벨」 — 칸마다 줄이 바뀐 표가 설명글에 있는가(읽히든 안 읽히든)."""
    L = [x.strip() for x in (body or "").splitlines() if x.strip()]
    return any(_IS_HEAD.match(L[i]) and _IS_SIZE.match(L[i + 1]) and canon_label(L[i + 2]) and canon_label(L[i + 3])
               for i in range(len(L) - 3))


def parse_info_stack(body: str, min_rows: int = 2) -> tuple[list[str], dict[str, list[float]]] | None:
    L = [x.strip() for x in (body or "").splitlines() if x.strip()]
    for i in range(len(L) - 3):
        if not (_IS_HEAD.match(L[i]) and _IS_SIZE.match(L[i + 1])):
            continue
        p = i + 2
        labs: list[str] = []
        while p < len(L) and canon_label(L[p]) and not _IS_NAME.match(L[p]):
            labs.append(canon_label(L[p]))
            p += 1
        if len(labs) < 2 or len(set(labs)) != len(labs):
            return None
        names: list[str] = []
        rows: list[list[float | None]] = []
        whole = True
        while p < len(L) and not _IS_STOP.match(L[p]):
            m = _IS_NAME.match(L[p])
            if not m:
                return None
            cells: list[float | None] = []
            p += 1
            while p < len(L) and not _IS_STOP.match(L[p]) and not _IS_NAME.match(L[p]):
                v = _IS_VAL.match(L[p])
                if v:
                    cells.append(float(v.group(1).replace(",", ".")))
                elif _IS_BLANK.match(L[p]):
                    cells.append(None)
                else:
                    return None                  # 표 칸에 글이 섰다 — 꼴을 모른다
                p += 1
            if len(cells) != len(labs):
                whole = False                    # 이 줄부터는 칸이 모자라다 — 앞의 온전한 줄까지만
                break
            names.append(re.sub(r"\s+", " ", m.group(1)).upper())
            rows.append(cells)
        # 칸이 모자란 줄이 나오면 그 앞의 온전한 줄들만 받는다 — 글에서 칸이 빠지는 것은 겹친 값이 지워진 것뿐이라
        # (수집기 _imweb._dedupe_lines 주석) 칸 수가 맞는 줄은 그대로 맞다. 다만 한 줄만 남으면 받지 않는다 —
        # 사이즈가 셋인 옷이 「1」 하나로 서면 앱이 프리사이즈처럼 보인다(select=thin-table 주석, 2026-09-13).
        if not rows or (not whole and len(rows) < min_rows) or len(set(names)) != len(names):
            return None
        if all(n.isdigit() for n in names) and [int(n) for n in names] != list(range(int(names[0]), int(names[0]) + len(names))):
            return None
        cols = {lab: [fix_value(lab, str(r[c])) if r[c] is not None else None for r in rows] for c, lab in enumerate(labs)}
        cols = {c: v for c, v in cols.items() if any(x is not None for x in v)}
        return (names, cols) if len(cols) >= 2 else None
    return None


def parse_text_extras(body: str, row: dict, ranges: dict | None = None) -> tuple[list[str] | None, dict[str, list[float]]] | None:
    """설명글에서 기존 갈래가 못 읽은 꼴(위 ①~③ · ⑥ · ⑦ · 아래 ⑤). 부르는 쪽이 「기존 갈래가 두 라벨도 못 읽었을 때」만 부른다.
    ranges 를 넘기면 밴딩 허리 범위(⑤)를 거기에 담는다."""
    st = parse_info_stack(body)
    if st:
        return st
    pc = parse_piece_sections(body, row.get("category") or "")
    if pc:
        return pc
    fp = parse_free_piece_slash(body)
    if fp:
        return fp
    fr = parse_free_rows(body)
    if fr:
        return fr
    sc = parse_slash_table_cm(body)
    if sc:
        return sc
    pb = parse_paren_slash_blank(body)
    if pb:
        return pb
    # 수집기가 폭 값(「65~67」) 표를 상세 글 끝에 줄 그대로 남긴다(fix/collect 3c710f5 · horlisun 1332 · 1333) —
    # 사이즈가이드 창의 같은 꼴과 같은 함수로 읽는다.
    if "|" in body:
        gc = parse_grid_cols([x.strip() for x in body.splitlines() if x.strip()], ranges)
        if gc:
            return gc
    return None


# ⑧ 이름 뒤에 쌍점, 그 뒤로 「라벨 값cm」이 늘어선 한 줄 글 — surface-edition 이 이 꼴이다(2026-12-07 · 옷 150여 벌):
#     사이즈 M : 총장 109cm 허리단면 40.5cm 밑위 29.5cm 허벅지 32.5cm 밑단 22.5cm L : 총장 111cm 허리단면 43cm …
#     MODEL : HEIGHT 180cm / WAIST 30" L 사이즈 착용
# 이 매장은 상품 151벌(티셔츠 · 파카 · 바지)에 같은 HTML 표(waist 40 · 42.5 / rise 34 · 34.5 …)가 틀로 실려 있다. 수집기는
# 표를 글보다 먼저 믿어 그 표를 담았고, 「매장 틀」로 걸러 낸 뒤(size_reject · shop_wide_tables)에는 글을 읽는 갈래가
# 없어서 한 벌도 사이즈가 서지 않았다. 글은 상품마다 다르고(DUKE TROUSER 만 제 표와 글이 같다) 그 글이 이 상품 값이다.
# parse_name_first_bare 는 줄이 사이즈마다 바뀌어야 읽는데 창고의 상세 글은 한 줄로 이어져 있다.
# 잡음을 막는 조건: 이름 + 쌍점 바로 뒤가 「라벨 값」이고 **첫 값에 cm 가 붙을 것**(「L : 180 …」 같은 글이 안 걸린다) ·
# 쌍 사이에 다른 글이 끼면 거기서 그 줄 끝(모델 줄 「MODEL : HEIGHT 180cm / WAIST 30"」은 이름 꼴이 아니고, 줄 안에서도
# 「HEIGHT」가 라벨이 아니라 끊긴다) · 줄마다 아는 라벨 둘 이상 · 이름이 겹치지 않을 것 · 한 사이즈뿐이면 라벨 셋 이상.
# 모르는 라벨(「폭 2.7cm」)이 끼면 그 줄은 거기까지만 읽는다 — 벨트 · 머플러는 아는 라벨이 모자라 저절로 빠진다.
# 「76m」(cm 의 c 빠짐) · 「총장64cm」(붙여 씀)은 받고, 「37~44.5cm」(밴딩 허리)는 fix_value 관례대로 가운뎃값이다.
# 한 사이즈에만 있는 칸(「M : 총장 · 가슴 · 소매 / L : 총장 · 가슴 · 어깨 · 소매」)은 없는 쪽을 비운다.
_CN_NAME = re.compile(r"(?<![A-Za-z0-9가-힣.])(XXS|XS|XXXL|XXL|XL|2XL|3XL|S|M|L|OS|FREE|F|\d{1,3})\s*[:：]\s*(?=[가-힣A-Za-z])", re.I)
_CN_PAIR = re.compile(r"\s*([가-힣]{1,8}|[A-Za-z]{2,12}(?:\s[A-Za-z]{2,12})?)\s*[:：]?\s*"
                      r"(\d{1,3}(?:\.\d{1,2})?(?:\s*~\s*\d{1,3}(?:\.\d{1,2})?)?)(?![\d.])\s*(c?m(?![A-Za-z가-힣])|㎝)?", re.I)


_LENGTH_ROW = re.compile(r"(?<![A-Za-z가-힣0-9])(SHORT|LONG|숏|롱)\s+(XXS|XS|S|M|L|XL|XXL)\s*[:：]", re.I)


_OCR_LENGTH_ROW = re.compile(
    r"(?im)^[ \t]*(mini|regular|middle|short|long)[ \t]+"
    r"(?:\d{1,3}(?:\.\d+)?[ \t]+){2,9}(\d{1,3}(?:\.\d+)?)[ \t]*$"
)


def ocr_length_names(text: str, lengths: list, options: list[str]) -> list[str] | None:
    # 구매 옵션과 원문의 마지막 칸(총장)이 모두 맞을 때만 기장 열 이름을 되살린다.
    if len(lengths) != 2 or None in lengths or lengths[0] == lengths[1]:
        return None
    pairs = ({"mini", "regular"}, {"middle", "long"}, {"short", "long"})
    opts = {o.strip().lower() for o in options}
    stated = [(name, float(value)) for name, value in _OCR_LENGTH_ROW.findall(text)]
    keys = {name.lower() for name, _ in stated}
    if keys not in pairs or not keys <= opts:
        return None
    labels = {}
    for length in lengths:
        matches = {name for name, value in stated if value == length}
        if len(matches) != 1:
            return None
        labels[length] = matches.pop()
    if len({name.lower() for name in labels.values()}) != 2:
        return None
    if any(labels.get(value, "").lower() != name.lower() for name, value in stated):
        return None
    return [labels[length] for length in lengths]


_LEKIM_SIZE_CELL = r"(?:SIZE\s*([12])|([12])\s*SIZE)"
_LEKIM_SIZE_HEADER = re.compile(
    rf"(?:WOMEN\s+)?{_LEKIM_SIZE_CELL}(?:\s+(?:UNISEX\s+)?{_LEKIM_SIZE_CELL})?", re.I)
_LEKIM_SIZE_VALUE = re.compile(r"(\d{1,3}(?:\.\d+)?)(?:cm)?", re.I)


def lekim_size_names(text: str, sizes: dict, options: list[str]) -> list[str] | None:
    # 「SIZE 1 SIZE 2」 머리줄은 놓쳐도 치수 줄은 읽힌다. 구매 호수와 총장·다른 축의
    # 값이 같은 표에서만 이름을 돌려준다. 한 줄만 읽힌 표에서 두 번째 치수는 짐작하지 않는다.
    opts = {m[1] for o in options if (m := re.fullmatch(
        r"\s*(?:(?:SIZE|WOMEN|UNISEX)\s+)?([12])\s*", o, re.I))}
    if not opts:
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    matches = set()
    for i, line in enumerate(lines):
        header = _LEKIM_SIZE_HEADER.fullmatch(line)
        if not header:
            continue
        names = tuple(n for n in header.groups() if n)
        if names not in (("1",), ("2",), ("1", "2")) or not set(names) <= opts:
            continue
        seen = set()
        for row in lines[i + 1:i + 9]:
            label, *cells = row.split()
            axis = canon_label(label)
            nums = [_LEKIM_SIZE_VALUE.fullmatch(cell) for cell in cells]
            if axis in sizes and len(nums) == len(names) and all(nums):
                values = [float(m[1]) for m in nums]
                if values == sizes[axis]:
                    seen.add(axis)
        if "총장" in seen and len(seen) >= 2:
            matches.add(names)
    return list(matches.pop()) if len(matches) == 1 else None


_NAMED_SIZE_CELL = r"(?:XXS|XS|S|M|L|XL|XXL|2XL|3XL|ONE|FREE|\d{1,2})"
_NAMED_SIZE_HEAD = re.compile(
    rf"(?i)(?:(?:size[ \t]+)?\([ \t]*cm[ \t]*\)[ \t]+((?:{_NAMED_SIZE_CELL}[ \t]+)*{_NAMED_SIZE_CELL})"
    rf"|(?:size[ \t]+)?\([ \t]*cm[ \t]*\)[ \t]+((?:size[ \t]*\([ \t]*\d{{1,2}}[ \t]*\)[ \t]*)+)"
    rf"|((?:size[ \t]+{_NAMED_SIZE_CELL}[ \t]*)+))")
_NAMED_SIZE_OPTION = re.compile(rf"(?i)(?:size[ \t]+)?({_NAMED_SIZE_CELL})")


def matching_ocr_size_header(text: str, sizes: dict, options: list[str]) -> list[str] | None:
    # 호수 머리줄, 구매 옵션, 같은 표의 치수가 맞을 때 이름만 채운다.
    opts = [_NAMED_SIZE_OPTION.fullmatch(o.strip()) for o in options if o.strip()]
    if not opts or not all(opts):
        return None
    option_names = [m[1].upper() for m in opts]
    if len(set(option_names)) != len(option_names) or any(len(v) != len(opts) for v in sizes.values()):
        return None
    if len(opts) == 1 and option_names[0] not in {"ONE", "FREE"}:
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    candidates = set()
    for i, line in enumerate(lines):
        head = _NAMED_SIZE_HEAD.fullmatch(line)
        if not head:
            continue
        labels = re.sub(r"(?i)size", "", head[head.lastindex])
        names = tuple(re.findall(_NAMED_SIZE_CELL, labels.upper()))
        if list(names) != option_names:
            continue
        matches = set()
        for row in lines[i + 1:i + 9]:
            label, *cells = row.rsplit(None, len(names))
            axis = canon_label(label)
            if not axis or len(cells) != len(names) or not all(_OCR_CM_NUMBER.fullmatch(v) for v in cells):
                break
            if axis not in sizes:
                continue
            values = [float(v.replace(",", ".")) for v in cells]
            if values != sizes[axis] or axis in matches:
                matches.clear()
                break
            matches.add(axis)
        if len(matches) >= 2:
            candidates.add(names)
    return list(candidates.pop()) if len(candidates) == 1 else None


def explicit_single_size_name(entry: dict, options: list[str], raw: dict) -> list[str] | None:
    # 한 칸 표의 비교키 FREE로는 구매 옵션의 이름 ONE이 드러나지 않는다.
    if entry.get("source") != "html" or not isinstance(raw, dict):
        return None
    names = [o.strip().upper() for o in options if o.strip()]
    sizes = entry["sizes"]
    raw_axes = [v for k, v in raw.items() if not k.startswith("_")]
    if (names == ["ONE"]
            and not any(raw.get(k) for k in ("_names", "_ranges", "_parts"))
            and len(raw_axes) >= 2 and all(isinstance(v, list) and len(v) == 1 for v in raw_axes)
            and len(sizes) >= 2 and all(len(v) == 1 and v[0] is not None for v in sizes.values())):
        return names
    return None


def expand_length_rows(st: dict, text: str, options: list[str]) -> dict:
    # 기장별로 팔고 원문에도 줄이 모두 있으면, 기본 호수로 접힌 표를 펼친다.
    if not st.get("_names") or not _LENGTH_ROW.search(text) or st.get("_parts") or st.get("_ranges"):
        return {}
    opts = {" ".join(str(o).upper().split()) for o in options}
    for block in text.splitlines():
        matches = list(_LENGTH_ROW.finditer(block))
        if not matches:
            continue
        names, rows = [], []
        for m in matches:
            name = f"{m[1].upper()} {m[2].upper()}"
            if name not in opts:
                continue
            pos, cells = m.end(), {}
            while pair := _CN_PAIR.match(block, pos):
                label = pair[1]
                axis = canon_label(label)
                if not axis or axis in cells or "~" in pair[2]:
                    break
                cells[axis] = (label, float(pair[2]))
                pos = pair.end()
            if len(cells) >= 3 and "총장" in cells:
                names.append(name)
                rows.append(cells)
        order = list(dict.fromkeys(n.split()[1] for n in names))
        if len(order) < 2 or len(set(names)) != len(names) or len(names) != 2 * len(order):
            continue
        short = [n for n in names if n.split()[0] in {"SHORT", "숏"}]
        long = [n for n in names if n.split()[0] in {"LONG", "롱"}]
        if [n.split()[1] for n in short] != order or [n.split()[1] for n in long] != order:
            continue
        table = dict(zip(names, rows))
        if any(table[a]["총장"][1] >= table[b]["총장"][1] for a, b in zip(short, long)):
            continue
        base = {canon_label(k): v for k, v in st.items() if not k.startswith("_")}
        axes = rows[0].keys()
        if (len(st["_names"]) != len(short) or not base.keys() <= axes
                or any(row.keys() != axes for row in rows)
                or any(base[c] != [table[n][c][1] for n in short] for c in base)):
            continue
        # 긴 기장 표가 한 번 더 나온 짧은 표와 섞여 있으면 쓰지 않는다.
        if any(len({row[c][0] for row in rows}) != 1 for c in axes):
            continue
        return {"_names": names, **{rows[0][c][0]: [row[c][1] for row in rows] for c in axes}}
    return {}


def parse_colon_name_rows(text: str) -> tuple[list[str], dict[str, list[float]]] | None:
    best = None
    for seg in re.split(r"\n|\{#title\}", text or ""):
        seg = re.sub(r"[﻿​‌‍⁠]", "", seg)
        ms = list(_CN_NAME.finditer(seg))
        rows: list[tuple[str, dict[str, str]]] = []
        end = -1                                   # 앞 줄이 끝난 자리 — 줄은 서로 붙어 있어야 한 표다
        for m in ms:
            if m.start() < end:
                continue                           # 앞 줄이 이미 읽은 글 안이다
            if rows and seg[end:m.start()].strip():
                if len(rows) >= 2 or len(rows[0][1]) >= 3:
                    break                          # 표가 끝났다
                rows = []                          # 앞의 것은 우연히 걸린 한 줄이었다
            cells: dict[str, str] = {}
            pos, first = m.end(), True
            while True:
                p = _CN_PAIR.match(seg, pos)
                if not p or (first and not p.group(3)):
                    break
                c = canon_label(p.group(1))
                if not c or c in cells:
                    break                          # 모르는 라벨 · 같은 라벨이 또 — 여기까지만
                cells[c] = re.sub(r"\s", "", p.group(2))
                pos, first = p.end(), False
            if len(cells) < 2:
                if rows and (len(rows) >= 2 or len(rows[0][1]) >= 3):
                    break
                rows = []
                continue
            rows.append((m.group(1).upper(), cells))
            end = pos
        if not rows or (len(rows) == 1 and len(rows[0][1]) < 3):
            continue
        names = [nm for nm, _ in rows]
        if len(set(names)) != len(names):
            continue                               # 같은 사이즈가 두 번 — 어느 쪽이 맞는지 모른다
        labs = list(dict.fromkeys(c for _, cells in rows for c in cells))
        # 글 값은 그대로만 — 범위를 넘은 세 자리 수를 fix_value 가 소수점으로 접으면(「밑단 102」 → 10.2) 그 칸은 비운다
        # (parse_inline_named_rows 와 같은 잣대). 「37~44.5」만 가운뎃값이다.
        raw = lambda c, v: (lambda x: x if x is not None and ("~" in v or x == float(v)) else None)(fix_value(c, v))
        cols = {c: [raw(c, cells[c]) if c in cells else None for _, cells in rows] for c in labs}
        cols = {c: v for c, v in cols.items() if any(x is not None for x in v)}
        if len(cols) >= 2 and (best is None or (len(names), len(cols)) > (len(best[0]), len(best[1]))):
            best = (names, cols)
    return best


# ⑨ 머리(라벨 N개) 뒤에 값만 N개씩 늘어선 한 줄 글 — lyjel-service 가 이 꼴이다(2026-12-07 · 옷 60여 벌):
#     Waist Rise Hem Lehgth 41cm 30cm 17.5cm 106 cm 42.5cm 31.﻿5cm 18cm 107cm      ← 이름 없이 값이 사이즈마다 되풀이
#     shoulder chest sleeve lengh 51 cm 58 cm 60 cm 73 cm 52.5 cm 63 cm 62 m 75 cm
#     SIZE (cm) 1 어깨 가슴 소매 길이 소매부리 총장 56 54.5 61 9.5 58.5 2 어깨 가슴 소매 길이 소매부리 총장 58.5 57.5 62 10 62
#     SIZE (cm) OS 화장 가슴 밑단 소매부리 총장 76.5 44 43 10 56
# 수집기의 SIZE_RX 는 「라벨 뒤 숫자 전부」를 한 라벨 값으로 읽어 마지막 라벨 하나에 값을 몰았다 — 「총장 [45, 53, 16, 67]」
# (어깨 45 · 가슴 53 · 소매 16 · 총장 67 이다). 그 표는 오르내림 검사(bad_label)에 걸려 버려지고 글을 읽는 갈래는 없었다.
# 자리로만 맞추는 꼴이라 조건을 좁게 둔다: 머리의 낱말이 **모두** 아는 라벨이고 서로 다를 것(셋 이상 · 몸 치수 셋뿐이면 안 됨) · 값은 머리 바로 뒤에
# 붙어 있을 것 · 값 수가 라벨 수의 배수일 것(이름이 앞선 꼴은 줄마다 정확히 라벨 수) · 모든 값이 그 라벨의 범위 안일 것.
# 하나라도 어긋나면 칸이 밀린 것일 수 있어 표를 통째로 버린다(틀린 값보다 빈 값). 「22 % : POLYESTER」처럼 값 뒤에 붙은
# 혼용률 숫자는 값이 아니다. 숫자 사이에 낀 폭 없는 글자(「31.﻿5cm」)는 지우고 읽는다.
# 영어 머리의 오타는 여기서만 받는다(Lehgth · lengh) — size_labels.json 은 건드리지 않는다.
# 「소매기장 (뒷목점기준)」은 뒷목에서 잰 값이라 화장이다(canon_label 주석 — 소매길이로 세우면 20cm 넘게 다른 치수다).
_HV_ZW = re.compile(r"[﻿​‌‍⁠]")
_HV_TYPO = {"lehgth": "length", "lengh": "length", "lenth": "length", "legnth": "length", "lengt": "length", "leghth": "length",
            "lengthh": "length", "shoulde": "shoulder", "sholder": "shoulder", "shouler": "shoulder", "shoudler": "shoulder",
            "cheast": "chest", "chset": "chest", "sleve": "sleeve", "sleeves": "sleeve", "slevee": "sleeve",
            "wasit": "waist", "waits": "waist", "thight": "thigh", "tigh": "thigh"}
_HV_NUM = re.compile(r"^(\d{1,3}(?:\.\d{1,2})?)(c?m|㎝)?$", re.I)
_HV_UNIT = re.compile(r"^(?:c?m|㎝)$", re.I)
_HV_NAME = re.compile(r"^(?:XXS|XS|XXXL|XXL|XL|2XL|3XL|S|M|L|OS|FREE|F|\d{1,2})$", re.I)
_HV_PAREN_SKIP = re.compile(r"^[(（](?:단면|cm|앞)[)）]$", re.I)


def _hv_label(tok: str) -> str | None:
    key = re.sub(r"[\s()（）:：]", "", tok).lower()
    return ALIAS.get(_HV_TYPO.get(key, key))


def _hv_head(toks: list[str], i: int) -> tuple[list[str], int]:
    """toks[i:] 에서 이어지는 라벨들을 읽는다. 「소매 길이」처럼 두 낱말 라벨은 긴 쪽부터 맞춘다."""
    labs: list[str] = []
    while i < len(toks):
        hit = None
        for w in (2, 1):
            if i + w <= len(toks) and not any(_HV_NUM.match(t) for t in toks[i:i + w]):
                c = _hv_label("".join(toks[i:i + w]))
                if c:
                    hit = (c, w)
                    break
        if not hit:
            # 라벨 뒤 괄호 한 낱말 — 「(뒷목점기준)」은 소매길이를 화장으로 바꾸고, 「(단면)」은 건너뛴다
            if labs and re.match(r"^[(（][^)）]*[)）]$", toks[i]):
                if "뒷목" in toks[i] and labs[-1] == "소매길이":
                    labs[-1] = "화장"
                    i += 1
                    continue
                if _HV_PAREN_SKIP.match(toks[i]):
                    i += 1
                    continue
            break
        labs.append(hit[0])
        i += hit[1]
    return labs, i


def _hv_values(toks: list[str], i: int) -> tuple[list[str], int]:
    """toks[i:] 에서 이어지는 값들. 뒤에 「%」가 붙은 수(혼용률) · 뒤에 라벨이나 「SIZE」가 오는 수(다음 줄의 이름)에서 멈춘다."""
    vals: list[str] = []
    while i < len(toks):
        m = _HV_NUM.match(toks[i])
        if not m:
            break
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if not m.group(2):
            if nxt.startswith("%") or (not _HV_UNIT.match(nxt) and (nxt.upper() == "SIZE" or _hv_label(nxt)
                                                                     or (i + 2 < len(toks) and _hv_label(nxt + toks[i + 2])))):
                break
        vals.append(m.group(1))
        i += 1
        if not m.group(2) and i < len(toks) and _HV_UNIT.match(toks[i]):
            i += 1
    return vals, i


def parse_head_value_run(text: str) -> tuple[list[str] | None, dict[str, list[float]]] | None:
    best = None
    for seg in re.split(r"\n|\{#title\}", text or ""):
        toks = _HV_ZW.sub("", seg).split()
        i = 0
        while i < len(toks):
            labs, j = _hv_head(toks, i)
            # 「Bust Waist Hip 84 61 89」는 모델 몸 치수다 — 가슴 · 허리 · 엉덩이뿐인 머리는 받지 않는다
            if len(labs) < 3 or len(set(labs)) != len(labs) or set(labs) <= {"가슴", "허리", "엉덩이"}:
                i = max(j, i + 1)
                continue
            n = len(labs)
            # 머리 앞의 사이즈 이름 — 「1 어깨 …」 · 「OS 어깨 …」 · 「1 SIZE 어깨 …」
            def name_before(k: int) -> str | None:
                if k >= 1 and toks[k - 1].upper() == "SIZE" and k >= 2 and re.fullmatch(r"\d{1,2}", toks[k - 2]):
                    return toks[k - 2]
                if k >= 1 and _HV_NAME.match(toks[k - 1]):
                    return toks[k - 1].upper()
                return None
            name = name_before(i)
            vals, k = _hv_values(toks, j)
            rows = [vals]
            names = [name]
            # 이름이 앞선 꼴은 다음 줄도 「이름 + 같은 머리 + 값」이다
            while name is not None and len(rows[-1]) == n and k < len(toks):
                k2 = k + 1 if k + 1 < len(toks) and toks[k + 1].upper() != "SIZE" else k + 2
                labs2, j2 = _hv_head(toks, k2)
                nm2 = name_before(k2) if k2 <= len(toks) else None
                if labs2 != labs or nm2 is None:
                    break
                v2, k = _hv_values(toks, j2)
                rows.append(v2)
                names.append(nm2)
            i = max(k, j)
            if name is not None and len(rows) > 1:
                if any(len(v) != n for v in rows) or len(set(names)) != len(names):
                    continue
            else:
                if not vals or len(vals) % n:
                    continue
                rows = [vals[a:a + n] for a in range(0, len(vals), n)]
                names = [name] if name is not None and len(rows) == 1 else None
            cols = {c: [fix_value(c, r[a]) for r in rows] for a, c in enumerate(labs)}
            if any(x is None or x != float(r[a]) for a, c in enumerate(labs) for r, x in zip(rows, cols[c])):
                continue                           # 범위 밖 값 — 칸이 밀렸을 수 있다. 통째로 버린다
            if best is None or (len(rows), n) > (len(next(iter(best[1].values()))), len(best[1])):
                best = (names, cols)
    return best


# ⑩ 글자 머리 표 + 풀이 — rise-and-below(2026-12-08, 상품 130벌이 이 꼴):
#     사이즈 가이드 SIZE A B C D E F 29 78 103.5 65.4 39 29.3 105 30 80.5 106 66.6 40 29.6 105 …
#       A 허리 둘레 / B 엉덩이 둘레 / C 허벅지 둘레 / D 밑단 둘레 / E 앞 밑위 / F 총장 *사이즈는 측정 방법에 따라 …
#     사이즈 가이드 SIZE A B - D E F G M 46.5 111 - 23.5 17.5 13 65 L 48.5 117 - 24.5 18.5 14 67 …
#       A 어깨 / B 가슴 둘레 / C 밑단 / D 소매 길이 / E 소매 통 / F 소매 부리 / G 총장
# 머리가 A~G 라 어느 갈래도 표로 못 읽었다. 수집기는 설명 목록의 한 문장 「3cm 말아박기 밑단 마감 (총장 105cm)」에서 「총장 [105]」
# 하나만 집어, 사이즈가 넷~일곱인 바지 · 티셔츠 51벌이 한 칸짜리 표로 서고 75벌은 표가 없었다.
# 자리로만 맞추는 꼴이라 조건을 좁게 둔다: 머리는 A 부터 차례대로인 글자(없는 칸은 「-」) 셋 이상 · 줄은 「이름 + 정확히 그 칸 수의
# 값(수 또는 -)」 · 값 줄 **바로 뒤에** 「A 라벨 / B 라벨 / …」 풀이가 머리의 글자 수만큼 이어질 것 · 풀이의 라벨은 모두 사전에
# 그대로 있는 이름일 것(「둘레」 · 「단면」만 떼고 본다) · 같은 라벨이 둘이면 안 됨. 하나라도 어긋나면 표를 읽지 않는다.
# 둘레는 fix_value(girth=True) 관례대로 반으로 접는다 — 풀이에 「둘레」라고 적힌 칸만(「허리 둘레 78」 → 39).
# 풀이는 상품마다 같은 틀이라 「둘레」 글자만 믿으면 안 된다: HEAVY DUTY 질롱울 스웨터 · 카디건 7벌은 「B 가슴 둘레」 칸에
# 58 · 61 · 63(단면)이 적혀 있다 — 접으면 가슴 29 가 된다. 둘레 칸 어디에도 둘레다운 값(GIRTH_MIN 이상)이 없으면 그 칸을 비운다.
# 풀이가 어떤 칸은 「둘레」라 적고 어떤 폭 칸(_LL_GIRTHY)은 그냥 적으면 그 칸은 **둘레인지 단면인지 가릴 수 없어 비운다**:
# 같은 매장의 재킷은 「소매 통 51 · 소매 부리 29」(둘레), 니트 폴로는 「소매 통 17.5 · 소매 부리 13」(단면), 블루종 「소매 부리 20」은
# 어느 쪽인지 값으로 못 가른다. 상의 「밑단 94~125」도 둘레지만 그렇게 적혀 있지 않다(틀린 값보다 빈 값 — PIPELINE §2).
# 범위 밖 값이 낀 칸은 그 축만 뺀다(normalize_html 과 같은 관례 — 줄 구조를 정확히 맞췄으니 칸이 밀린 것은 아니다).
_LL_HEAD = re.compile(r"(?:SIZE|사이즈)\s+((?:[A-J]|-)(?:\s+(?:[A-J]|-)){2,9})(?=\s)")
_LL_NAME = re.compile(r"^(?:XXS|XS|XXXL|XXL|XL|2XL|3XL|S|M|L|OS|FREE|F|\d{1,3})$", re.I)
_LL_CELL = re.compile(r"^(?:\d{1,3}(?:\.\d{1,2})?|-)$")
_LL_GIRTHY = {"가슴", "허리", "엉덩이", "허벅지", "밑단", "소매통", "소매단", "암홀"}


def _ll_label(raw: str) -> tuple[str, bool] | None:
    """풀이의 라벨 → (정식 라벨, 둘레인가). 사전에 그대로 있는 이름만 받는다."""
    key = re.sub(r"\s+", "", raw).lower()
    c = ALIAS.get(key) or ALIAS.get(key.replace("둘레", "").replace("단면", ""))
    return (c, "둘레" in key and "단면" not in key) if c else None


def parse_letter_legend(text: str) -> tuple[list[str], dict[str, list[float | None]]] | None:
    best = None
    for seg in re.split(r"\n|\{#title\}", text or ""):
        seg = _HV_ZW.sub("", seg)
        for h in _LL_HEAD.finditer(seg):
            head = h.group(1).split()
            n = len(head)
            if any(t not in ("-", chr(65 + a)) for a, t in enumerate(head)) or sum(t != "-" for t in head) < 3:
                continue
            toks = seg[h.end():].split()
            names, rows, i = [], [], 0
            while i + n < len(toks) and _LL_NAME.match(toks[i]) and all(_LL_CELL.match(t) for t in toks[i + 1:i + 1 + n]):
                names.append(toks[i].upper())
                rows.append(toks[i + 1:i + 1 + n])
                i += n + 1
            if not rows or len(set(names)) != len(names):
                continue
            # 값 줄 바로 뒤의 풀이 — 머리의 글자 수만큼(「-」 자리의 글자도 풀이에는 있다)
            lg = re.match(r"\s*/\s*".join(rf"{chr(65 + a)}\s+([가-힣A-Za-z][가-힣A-Za-z ]{{0,13}}?)" for a in range(n - 1))
                          + rf"\s*/\s*{chr(64 + n)}\s+([가-힣A-Za-z]+(?:\s[가-힣A-Za-z]+)?)", " ".join(toks[i:]))
            if not lg:
                continue
            legend = list(lg.groups())
            if not _ll_label(legend[-1]):          # 마지막 라벨은 끝이 안 막혀 있다 — 두 낱말이 사전에 없으면 한 낱말만
                legend[-1] = legend[-1].split()[0]
            cols_at = [a for a, t in enumerate(head) if t != "-"]
            labs = {a: _ll_label(legend[a]) for a in cols_at}
            if any(v is None for v in labs.values()) or len({v[0] for v in labs.values()}) != len(labs) \
                    or any(r[a] != "-" for a, t in enumerate(head) if t == "-" for r in rows):
                continue
            any_girth = any(g for _, g in labs.values())
            # 풀이의 「둘레」는 매장 틀 글자라 혼자서는 믿지 않는다(halve_girth_lines 의 proven 과 같은 잣대) — 둘레 칸 가운데
            # 문턱(GIRTH_MIN)을 넘는 값이 하나라도 있어야 접는다. 없으면 그 칸은 단면을 둘레 자리에 적은 것일 수 있어 비운다.
            proven = any(x != "-" and float(x) >= GIRTH_MIN[labs[a][0]]
                         for a in cols_at if labs[a][1] and labs[a][0] in GIRTH_MIN for x in (r[a] for r in rows))
            cols: dict[str, list[float | None]] = {}
            for a in cols_at:
                c, girth = labs[a]
                if (girth and not proven) or (any_girth and not girth and c in _LL_GIRTHY and "단면" not in legend[a]):
                    continue                       # 둘레인지 단면인지 가릴 수 없는 폭 칸 — 비운다
                raw = [r[a] for r in rows]
                vals = [None if x == "-" else fix_value(c, x, girth) for x in raw]
                if all(v is None for v in vals) or any(
                        x != "-" and (v is None or v != float(x) / (2 if girth else 1)) for x, v in zip(raw, vals)):
                    continue                       # 범위 밖 값 — 그 축만 뺀다
                cols[c] = vals
            if len(cols) < 2 or (len(rows) == 1 and len(cols) < 3):
                continue
            if best is None or (len(rows), len(cols)) > (len(best[0]), len(best[1])):
                best = (names, cols)
    return best


# ④ 사이즈가이드 창의 「라벨 | 값 | 값」 표(parse_grid_rows)에 넘기기 전에 다듬는다 — cayl(2026-10-01, 창 552건):
#     A 기장 / 앞-뒤 | 65.5~70 | 67.5~72 | …   ← 앞 기장 ~ 뒤 기장. 범위가 아니라 두 자리의 값이다.
#     C 몸통단면 | 51 | 54 | 57.5 | 59           ← 몸통단면 = 가슴단면(같은 매장 창: 「C 몸통단면 (가슴부분)」)
#     A 허리단면 | 35~41.5 | 37~43 | …          ← 밴딩 허리의 줄인 폭 ~ 늘인 폭
# 「앞/뒤」 두 값은 앞 값을 쓰는 것이 이 해석기의 관례다(_nf_cells · 코덱스 013 「총장 칸은 하나다」). fix_value 의
# 가운뎃값(67.8)은 앞에도 뒤에도 없는 길이였다. 밴딩 허리 범위는 앱이 [작은값, 큰값]으로 그리므로(사람 결정
# 2026-09-29 · doucan 「ranges」) 가운뎃값으로 접지 않고 ranges 로 따로 넘긴다.
_PG_FB = re.compile(r"앞\s*[-/~]\s*뒤")
_PG_RANGE = re.compile(r"^\s*(\d{1,3}(?:[.,]\d+)?)\s*[~\-–]\s*(\d{1,3}(?:[.,]\d+)?)\s*(?:c?m)?\s*$", re.I)


def prep_grid_lines(lines: list[str]) -> tuple[list[str], dict[str, list[list[float]]]]:
    out, ranges = [], {}
    for ln in lines:
        cells = [c.strip() for c in ln.split("|")]
        if len(cells) < 3:
            out.append(ln)
            continue
        lab = re.sub(r"몸통\s*(?=단면|둘레|너비)", "가슴", cells[0])
        vals = cells[1:]
        if _PG_FB.search(lab):
            vals = [(lambda m: m.group(1) if m else v)(_PG_RANGE.match(v)) for v in vals]
        elif canon_label(lab) == "허리" and vals and all(_PG_RANGE.match(v) for v in vals):
            rg = [[float(x.replace(",", ".")) for x in _PG_RANGE.match(v).groups()] for v in vals]
            lo, hi = RANGES.get("허리", (3, 200))
            if all(lo <= a < b <= hi for a, b in rg) and "허리" not in ranges:
                ranges["허리"] = rg
            continue
        out.append(" | ".join([lab] + vals))
    return out, ranges


# ⑤ 사이즈가 줄이고 라벨이 칸인 창 표 — horlisun 1332 · 1333(2026-10-01, 「Size Measurement」):
#     Size | 총장(Length) | 어깨(Shoulder) | 가슴(Chest) | 소매(Sleeve)
#     S | 65~67 | 56~58 | 59~62 | 50.5~52.5
# parse_grid_rows 와 눕는 방향이 반대다. 머리줄의 칸이 **모두** 정식 라벨(서로 다름)이고 인치 말이 없을 때만,
# 값 줄은 칸 수가 머리줄과 같고 칸이 모두 수(또는 범위)일 때만 받는다. 범위는 fix_value 관례대로 가운뎃값 —
# 이 매장은 「와플 원단이라 제품마다 실측 차이」라 적고 범위로 실었다.
_GC_HEAD0 = re.compile(r"(?i)(?:size|사이즈|사이즈\s*/\s*size|단위)?\s*(?:[\(（]\s*cm\s*[\)）]|cm)?")


def parse_grid_cols(lines: list[str], ranges: dict | None = None) -> tuple[list[str] | None, dict[str, list[float]]] | None:
    # 머리줄이 둘 이상이면 벌마다 표가 따로 있는 세트다(nilby-p 「34size[민소매]」 표 + 「34size[가디건]」 표 — 2026-10-01
    # 창 전수 대조에서 첫 표인 민소매를 가디건 세트의 치수로 받을 뻔했다). 어느 표가 이 상품인지 모르니 받지 않는다.
    heads = [ln for ln in lines if "|" in ln and _GC_HEAD0.fullmatch(ln.split("|")[0].strip())
             and sum(1 for c in ln.split("|")[1:] if canon_label(c.strip())) >= 2]
    if len(heads) > 1:
        return None
    for i, ln in enumerate(lines):
        cells = [c.strip() for c in ln.split("|")]
        # 첫 칸은 「Size」 · 「사이즈」 · 「SIZE(cm)」 · 「cm」 · 빈 칸. 인치 말이 있는 머리줄은 공용 환산표다.
        if (len(cells) < 3 or not _GC_HEAD0.fullmatch(cells[0])
                or _INCH_WORD.search(ln)):
            continue
        # 모르는 칸(「Weight」 따위)은 건너뛴다 — 칸을 「|」로 나눠 받으므로 자리가 밀리지 않는다. 아는 칸은 둘 이상 · 겹치지 않게.
        labs = [canon_label(c) if c else None for c in cells[1:]]
        known = [c for c in labs if c]
        if len(known) < 2 or len(set(known)) != len(known):
            continue
        names, vals = [], []
        for nx in lines[i + 1:i + 12]:
            cs = [c.strip() for c in nx.split("|")]
            if (len(cs) != len(cells) or not cs[0]
                    or not all(_GRID_NUM.match(c) or _GRID_DASH.match(c) for c, lb in zip(cs[1:], labs) if lb)):
                break
            names.append(cs[0])
            vals.append(cs[1:])
        # 이름에 「[민소매]」처럼 벌 이름이 붙으면 세트의 한 벌 표다 — 받지 않는다(위 주석)
        if not names or len(set(names)) != len(names) or any("[" in x for x in names):
            continue
        cols: dict[str, list[float]] = {}
        for j, c in enumerate(labs):
            if not c:
                continue
            raw = [re.sub(r"\s*c?m\s*$", "", v[j], flags=re.I) for v in vals]
            # 밴딩 허리 범위는 가운뎃값으로 접지 않고 ranges 로(prep_grid_lines 와 같은 관례 — 사람 결정 2026-09-29)
            if c == "허리" and all(_PG_RANGE.match(x) for x in raw):
                rg = [[float(y.replace(",", ".")) for y in _PG_RANGE.match(x).groups()] for x in raw]
                lo, hi = RANGES.get("허리", (3, 200))
                if ranges is not None and all(lo <= a < b <= hi for a, b in rg):
                    ranges["허리"] = rg
                continue
            cols[c] = [None if _GRID_DASH.match(x) else fix_value(c, x) for x in raw]
        cols = {c: v for c, v in cols.items() if any(x is not None for x in v)}
        if len(cols) >= 2:
            return names, cols
        if ranges is not None:
            ranges.clear()
    return None


# 「사이즈 가이드 사이즈 / 뒷기장 / 가슴둘레 (cm) S / 74 / 122 M / 76 / 126」
# 라벨은 한 번, 값은 사이즈마다 붙는다. 머리와 폭이 맞는 줄만 읽고 명시된 둘레만 접는다.
_DT_NUMBER = r"\d{1,3}(?:\.\d{1,2})?"
_DT_ALPHA = r"(?:XXS|XS|S|M|L|XL|XXL|2XL|3XL|FREE|OS)"
_DT_SLASH = re.compile(r"사이즈\s*가이드\s*사이즈\s*/\s*([가-힣 /]{3,100})\(\s*cm\s*\)", re.I)


def parse_detail_slash_rows(text: str):
    head = _DT_SLASH.search(text)
    if not head:
        return None
    raw = [re.sub(r"\s+", "", x) for x in head[1].split("/")]
    labels = [ALIAS.get(x) if x != "뒷기장" else "총장" for x in raw]
    if len(labels) < 3 or None in labels or len(set(labels)) != len(labels) or "총장" not in labels:
        return None
    row = re.compile(rf"\s*({_DT_ALPHA})" + rf"\s*/\s*({_DT_NUMBER})" * len(labels)
                     + r"(?![\d.]|\s*/)", re.I)
    names, cols = [], {c: [] for c in labels}
    pos = head.end()
    while m := row.match(text, pos):
        names.append(m[1].upper())
        for c, lab, value in zip(labels, raw, m.groups()[1:]):
            v = float(value) / (2 if lab.endswith("둘레") else 1)
            lo, hi = RANGES.get(c, RANGES["밑위"])
            cols[c].append(v if lo <= v <= hi else None)
        pos = m.end()
    # 다음 사이즈 줄이 잘렸으면 읽힌 앞줄만 표로 세우지 않는다.
    if (len(names) < 2 or len(set(names)) != len(names)
            or re.match(rf"\s*{_DT_ALPHA}\s*/", text[pos:], re.I)
            or any(all(v is None for v in row) for row in zip(*cols.values()))):
        return None
    cols = {c: values for c, values in cols.items() if any(v is not None for v in values)}
    return (names, cols) if "총장" in cols and len(cols) >= 3 else None


# 「[SIZE] 2 size(S,M) 총장 Length : (1) 81 (2) 83 … *단면(cm)」(et-demain).
# 「35(~39)」는 평균을 내지 않고 양 끝을 싣는다. 번호가 어긋나는 라벨은 그 칸만 비운다.
_DT_INDEXED = re.compile(
    r"\[SIZE\]\s*([1-5](?:\s*,\s*[1-5])*)\s*size\s*\(([^()]{1,35})\)"
    r"([^\[\]*]{1,700})\*\s*단면\s*\(\s*cm\s*\)", re.I)
_DT_LABEL = re.compile(r"([가-힣]{1,8})(?:\s+[A-Za-z]+(?:\s+[A-Za-z]+)?)?\s*[:：]\s*")
_DT_CELL = re.compile(rf"\(([1-5])\)\s*({_DT_NUMBER})(?:\s*\(\s*~\s*({_DT_NUMBER})\s*\))?")


def parse_indexed_detail_rows(text: str, row: dict):
    m = _DT_INDEXED.search(text)
    if not m:
        return None
    names = re.split(r"\s*[,/]\s*", re.sub(r"\s+size\s*$", "", m[2].strip(), flags=re.I).upper())
    idx = [str(i) for i in range(1, len(names) + 1)]
    count = re.split(r"\s*,\s*", m[1])
    if (len(names) < 2 or len(set(names)) != len(names)
            or any(not re.fullmatch(rf"{_DT_ALPHA}|[1-5]", n) for n in names)
            or count not in (idx, [str(len(names))])):
        return None
    body = m[3]
    headers = list(_DT_LABEL.finditer(body))
    if not headers or body[:headers[0].start()].strip():
        return None
    options = {x.strip().upper() for x in (row.get("options") or "").split("|")}
    sizes, ranges, seen = {}, {}, set()
    for i, head in enumerate(headers):
        c = ALIAS.get(head[1])
        cells = body[head.end():headers[i + 1].start() if i + 1 < len(headers) else len(body)]
        vals = _DT_CELL.findall(cells)
        if not c or c in seen or _DT_CELL.sub("", cells).strip():
            return None
        seen.add(c)
        markers = [mark for mark, _, _ in vals]
        # 이 스커트의 허리만 「(1) … (3) …」 오기. 두 범위와 판매 옵션 S·M이 모두 있어야 받는다.
        waist_typo = (c == "허리" and names == ["S", "M"] and markers == ["1", "3"]
                      and row.get("brand_slug") == "et-demain" and row.get("category") == "Skirts"
                      and options == {"S", "M"} and all(end for _, _, end in vals))
        if markers != idx and not waist_typo:
            continue
        lo, hi = RANGES.get(c, RANGES["밑위"])
        # 단면으로 명시한 치마·원피스의 밑단은 옷 전체 공통 상한보다 넓을 수 있다.
        if c == "밑단" and row.get("category") in {"Skirts", "Dresses"}:
            lo, hi = _DI_LIMITS[row["category"]][c]
        fixed, spans = [], []
        for _, start, end in vals:
            a = float(start)
            fixed.append(a if not end and lo <= a <= hi else None)
            spans.append([a, float(end)] if end and lo <= a < float(end) <= hi else None)
        if any(x is not None for x in fixed):
            sizes[c] = fixed
        if any(spans):
            ranges[c] = spans
    return (names, sizes, ranges) if "총장" in sizes and len(sizes) >= 2 else None


def write_stats(total_products: int, products_with_sizes: int, size_keys: Counter, path: Path = STATS) -> None:
    """마지막 화면 집계와 같은 값. size_keys 는 add_size_keys 의 매칭 상태별 상품 수다."""
    stats = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "total_products": total_products,
        "products_with_sizes": products_with_sizes,
        "coverage": products_with_sizes / total_products if total_products else None,
        "size_keys_products": sum(size_keys.values()),
        "size_keys": dict(size_keys),
    }
    path.write_text(json.dumps(stats, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _merge_size_rows(base: dict, donor: dict, options: list[str]) -> dict:
    # 같은 호수의 모든 겹치는 값이 맞을 때, 구매 옵션에 있는 추가 호수만 붙인다.
    # 수기표의 축과 공란은 그대로 둔다.
    if any(t.get(k) for t in (base, donor) for k in ("size_parts", "ranges", "girth")):
        return base
    names, extra_names = base.get("size_names"), donor.get("size_names")
    if not names or not extra_names:
        return base
    keys, extra = [_ocr_option_key(n) for n in names], [_ocr_option_key(n) for n in extra_names]
    if (len(keys) != len(set(keys)) or len(extra) != len(set(extra)) or None in keys + extra
            or not set(keys) < set(extra) or not set(extra) <= set(options)):
        return base
    sizes, other = base["sizes"], donor["sizes"]
    if (not sizes.keys() <= other.keys() or len(sizes) < 2
            or any(len(v) != len(keys) for v in sizes.values())
            or any(len(other[c]) != len(extra) for c in sizes)):
        return base
    for i, key in enumerate(keys):
        j = extra.index(key)
        seen = [c for c in sizes if sizes[c][i] is not None]
        if len(seen) < 2 or any(sizes[c][i] != other[c][j] for c in seen):
            return base
    added = {key for j, key in enumerate(extra) if key not in keys
             and sum(other[c][j] is not None for c in sizes) >= 2}
    if not added:
        return base
    ordered = [key for key in dict.fromkeys(options) if key in keys or key in added]
    return {**base, "size_names": [names[keys.index(k)] if k in keys else extra_names[extra.index(k)] for k in ordered],
            "sizes": {c: [v[keys.index(k)] if k in keys else other[c][extra.index(k)] for k in ordered]
                      for c, v in sizes.items()}}


def merge_manual_size(ent: dict, cur: dict, cat: str | None, axis_fix: bool) -> dict:
    # 사람(그림 판독)이 칸을 빠뜨렸으면 덮이는 기계 표에서 **빠진 칸만** 붙인다 — 겹치는 칸 둘 이상이 사이즈마다
    # 1cm 안에서 같을 때만(fill_gaps). ader-error 는 상품 페이지의 숨은 표에 소매입구 · 밑위가 있는데 판독 값엔
    # 없었다(2026-10-09). 사람 값은 바꾸지 않는다.
    # 단 이런 칸은 붙이지 않는다(수기 31벌 추적 2026-10-22): 화장이 있는 래글런 표의 어깨 · 소매길이(aeae-214 어깨 80 =
    # 화장 80, etce-1308), 하의 표가 따로 있는 세트의 하의 축(rest-recreation-1011), 빈 칸이 섞인 축(letter-from-moon-4057).
    prev = cur.get("sizes") or {}
    if prev and (not ent.get("size_names") or not cur.get("size_names")
                 or len(ent["size_names"]) == len(cur["size_names"])):
        # 한 줄짜리 검수 줄은 표가 아니라 기계 표의 한 칸을 고친 줄이다(manual_axis_fixes 주석 — mango-many-please
        # 「밑단」 한 칸짜리 재킷 · 니트 152벌, 2026-12-08). 그 칸만 사람 값으로 갈고 나머지는 기계 표에서 붙인다.
        # 지워야 할 표(size_wrong.csv)로 적힌 상품은 기계 표가 남의 표라 붙이지 않는다.
        one_fix = (axis_fix and len(ent["sizes"]) == 1
                   and not ent.get("size_parts") and not ent.get("ranges"))
        filled = patch_axis(ent["sizes"], prev, cat) if one_fix \
            else fill_gaps(ent["sizes"], [prev], cat)
        bad = set()
        # 검수 줄을 얹을 때는 기계 표에 화장이 있어도 같다 — mango-many-please POWDER HOODIE JUMPER 「화장 82.5 …
        # 소매길이(옆목) 72」의 72 는 어깨에서 잰 소매가 아니다(2026-12-08).
        if "화장" in ent["sizes"] or (one_fix and "화장" in prev):
            bad |= {"어깨", "소매길이"}
        if ent.get("size_parts"):
            bad |= {"허리", "엉덩이", "허벅지", "밑위", "뒤밑위", "밑단"}
        new = {k: v for k, v in filled.items() if k not in ent["sizes"]
               and k not in bad and all(x is not None for x in v)}
        if new:
            # 검수 줄을 얹은 표는 칸 차례가 기계 표 그대로다(총장 · 어깨 · … · 밑단) — 고친 칸이 맨 앞에 서지 않게
            ent = {**ent, "sizes": ({k: v for k, v in filled.items() if k in new or k in ent["sizes"]} if one_fix
                                    else {**ent["sizes"], **new})}
    return ent


def manual_size_exclusions() -> tuple[set[str], set[tuple[str, str]]]:
    urls, products = set(), set()
    for name in ("size_unavailable.csv", "no_size_confirmed.csv"):
        path = DATA / name
        if not path.exists():
            continue
        with path.open(encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                url = (row.get("링크") or "").strip()
                brand = (row.get("브랜드") or "").strip()
                no = (row.get("상품번호") or "").strip()
                if url:
                    urls.add(url)
                if brand and no:
                    products.add((brand, no))
    return urls, products


def _manual_size_cells(entry: dict) -> dict:
    cells = {}
    for table in (entry, *entry.get("size_parts", [])):
        part = table.get("part", "")
        girth = set(table.get("girth") or [])
        for kind in ("sizes", "ranges"):
            for label, values in (table.get(kind) or {}).items():
                for i, value in enumerate(values):
                    numbers = value if kind == "ranges" else [value]
                    if numbers and all(isinstance(n, (int, float)) and math.isfinite(n) for n in numbers):
                        cells[part, label, i, kind, label in girth] = numbers
    return cells


def _manual_size_names(table: dict) -> list:
    names = []
    for name in table.get("size_names") or []:
        clean = re.sub(r"\s+", "", _size_text(name))
        names.append("FREE" if _SK_FREE.fullmatch(clean) else re.sub(r"(?:SIZE|사이즈)$", "", clean))
    return names


def _shared_manual_size_cells(left: dict, right: dict, a: dict, b: dict):
    left_parts = {t.get("part", ""): t for t in (left, *left.get("size_parts", []))}
    right_parts = {t.get("part", ""): t for t in (right, *right.get("size_parts", []))}
    for part in left_parts.keys() & right_parts.keys():
        ln, rn = _manual_size_names(left_parts[part]), _manual_size_names(right_parts[part])
        # 이름이 비었으면 양쪽 모두 한 칸인 표만 견준다. 여러 칸의 차례는 짐작하지 않는다.
        if not any(ln) or not any(rn):
            if (len(ln) <= 1 and len(rn) <= 1
                    and not any(p == part and i for p, _, i, _, _ in (*a, *b))):
                match = {0: 0}
            else:
                continue
        else:
            match = {i: rn.index(name) for i, name in enumerate(ln)
                     if name and ln.count(name) == rn.count(name) == 1}
        for key, values in a.items():
            p, label, i, kind, girth = key
            if p != part or i not in match:
                continue
            other = (part, label, match[i], kind, girth)
            if other in b:
                yield key, other, values, b[other]


def apply_manual_size_aliases(out: dict, rows: list[dict], rows_by_url: dict, manual: dict,
                              brands: dict, axis_fixes: set[str], wrong: set[str], *, aliases=None, confirmed=()) -> list[tuple]:
    from crawl_cafe24 import host_of, manual_url_aliases

    excluded, excluded_products = manual_size_exclusions()
    excluded.update(wrong)
    review = []
    if aliases is None:
        aliases = manual_url_aliases(rows, brands).items()
    for old, new in sorted(aliases):
        row = rows_by_url[new]
        if (row.get("category_code") not in {"tops", "outer", "bottoms", "dress", "skirt", "suiting"}
                or old in excluded or new in excluded
                or (row["brand_slug"], row["product_no"]) in excluded_products):
            continue
        ent = manual.get(old)
        if not ent or not (manual_cells := _manual_size_cells(ent)):
            continue
        cur = out.get(new) or {}
        if cur.get("source") == "manual":
            continue
        if new in confirmed and cur.get("source") == "ocr":
            out[new] = {**deepcopy(ent), "fold_source_url": old}
            continue
        machine_cells = _manual_size_cells(cur)
        if not machine_cells:
            if old not in axis_fixes:  # 한 칸 검수 줄만으로 빈 표를 만들지 않는다.
                out[new] = deepcopy(ent)
            continue

        identity = (row["brand_slug"], row["product_no"], row["name"], old, new)
        shared = list(_shared_manual_size_cells(cur, ent, machine_cells, manual_cells))
        tolerance = 0 if host_of(old) != host_of(new) else 1.5
        conflicts = [f"{part + ' ' if part else ''}{label} {i + 1}번: {a} / {b}"
                     for (part, label, i, _, _), _, a, b in sorted(shared)
                     if any(abs(x - y) > tolerance for x, y in zip(a, b))]
        if conflicts:
            reason = "www 변경 전후 값 다름" if tolerance == 0 else "1.5cm 초과"
            review.append((*identity, reason + "(기계 / 수기) — " + " · ".join(conflicts)))
            continue
        if not shared:
            review.append((*identity, "비교할 수 있는 공통 칸 없음"))
            continue

        # 현재 주소의 수기 우선 규칙을 따르되, 보강은 두 표의 열 차례가 확인된 경우만 한다.
        names = _manual_size_names(cur)
        same_order = bool(names) and all(names) and len(set(names)) == len(names) and names == _manual_size_names(ent)
        single_column = all(k[2] == 0 for k in (*machine_cells, *manual_cells))
        if (same_order or single_column) and any(not k[0] for k, _, _, _ in shared):
            ent = merge_manual_size(ent, cur, row.get("category_code"), old in axis_fixes)
        retained = _shared_manual_size_cells(cur, ent, machine_cells, _manual_size_cells(ent))
        if len({k for k, _, _, _ in retained}) < len(machine_cells):
            review.append((*identity, "수기 우선 적용 시 기존 실측 칸 누락"))
            continue
        out[new] = deepcopy(ent)
    return review


def sibling_group(row: dict, full_opts: dict) -> tuple:
    """색과 재고 안내를 빼고 구매 옵션 이름과 가격을 함께 견준다."""
    opts = full_opts.get(row["source_url"]) or (row.get("options") or "").split("|")
    names = set()
    for option in opts:
        name = _size_text(option)
        if not name:
            continue
        # 「BLACK-FREE」처럼 앞이 색인 경우에만 색을 뗀다. 기장·성별·번호는 그대로 남긴다.
        for match in re.finditer(r"[\s_/-]+", name):
            tail = name[match.end():]
            head = name[:match.start()]
            if _COLOR.search(head) and _size_color(head) and size_aliases(tail):
                name = tail
                break
        if not size_aliases(name) and _COLOR.search(name) and _size_color(name):
            continue
        names.add(token_text(name))
    price = str(row.get("price") or "").strip()
    list_price = str(row.get("list_price") or price).strip()
    sale_price = str(row.get("sale_price") or price).strip()
    return row["brand_slug"], color_base(row["name"]), (price, list_price, sale_price), frozenset(names)


def _size_sibling_order(row: dict, url: str) -> tuple:
    number = str(row.get("product_no") or "")
    return row.get("brand_slug", ""), len(number), number, url


def lend_sibling_sizes(rows, out: dict, wrong: set[str], full_opts: dict) -> int:
    # 자기 원문·OCR·수기 표를 먼저 읽은 뒤, 매장·정리한 이름·가격 세 칸·옵션 이름 집합이 맞는 상품에서만 표를 받는다.
    by_base = defaultdict(list)
    for r in rows:
        key = sibling_group(r, full_opts)
        if key[1] and key[2][0] not in ("", "0"):
            by_base[key].append(r)
    lent = 0
    for sibs in by_base.values():
        if len(sibs) < 2:
            continue
        # 표를 가진 형제는 번호 문자열 길이·번호·주소 순서로 고른다. 롤라롤라의 같은 거리에도 이 순서를 쓴다.
        donors = sorted((s for s in sibs if s["source_url"] in out),
                        key=lambda s: _size_sibling_order(s, s["source_url"]))
        if not donors:
            continue
        for r in sibs:
            if r["source_url"] in out or r["source_url"] in wrong or r.get("category") not in GARMENT_LABELS:
                continue
            d = donors[0]
            # rolarola 는 같은 이름을 시즌을 넘겨 다시 쓰고 치수도 바뀐다 — 6861 HAIRY V NECK CARDIGAN VIOLET(2026, 그림 총장 61 ·
            # 가슴 100)이 4268 BEIGE(2023, 총장 56 · 가슴 50 단면)의 표를 물려받았다. 이 매장 표를 둘 다 읽은 같은 이름 짝을 대 보니
            # 상품 번호가 20 안이면 265쌍 중 263쌍이 같고, 20 넘게 떨어지면 26쌍 중 5쌍이 달랐다(2026-10-02). 그래서 이 매장만
            # 번호가 20 안인 가장 가까운 형제에게서만 받는다.
            if r["brand_slug"] in _RR_BRANDS:
                near = [s for s in donors if str(s["product_no"]).isdigit()
                        and str(r["product_no"]).isdigit() and abs(int(s["product_no"]) - int(r["product_no"])) <= 20]
                if not near:
                    continue
                d = min(near, key=lambda s: abs(int(s["product_no"]) - int(r["product_no"])))
            # 후처리는 형제 표의 리스트도 제자리에서 고친다. 공유하면 그 변경이
            # 원본 수기 표까지 역류하므로, 받는 쪽에 독립된 표를 준다.
            base_entry = deepcopy(out[d["source_url"]])
            out[r["source_url"]] = {"brand_slug": r["brand_slug"], "source": "sibling",
                                    "sibling_of": d["source_url"],
                                    "size_names": base_entry["size_names"], "sizes": base_entry["sizes"],
                                    # 세트는 색만 달라도 하의 표까지 같다
                                    **({"size_parts": base_entry["size_parts"]} if base_entry.get("size_parts") else {}),
                                    # 밴딩 허리 범위도 같은 옷이라 같다 — 빠뜨리면 형제는 허리 칸을 통째로 잃는다(cayl 2026-10-01)
                                    **({"ranges": base_entry["ranges"]} if base_entry.get("ranges") else {}),
                                    # 수기 둘레 표시도 같은 옷이라 같이 간다(mardi-mercredi 9033 · 9035 · 9353)
                                    **({"girth": base_entry["girth"]} if base_entry.get("girth") else {})}
            lent += 1
    return lent


# 매장별로 저장 표를 상품 글이나 창·그림 글에 대조한다. 모델 치수와 매장 공용 표는 걷는다.
_VERIFIED_BRANDS = {"anotheroffice", "badblood", "doucan", "foeto", "glowny", "lmood", "sinoon"}
_V_NUMBER = r"\d{1,3}(?:\.\d{1,2})?"
_V_SIZE = r"XXS|XS|S|M|L|XL|XXL|FREE|F|ONE SIZE"
_V_GL = {
    "FRONT LENGTH": "앞길이", "BACK LENGTH": "뒤길이", "FRONT HEM": "앞밑단",
    "FRONT WAIST": "앞허리", "CROTCH WIDTH": "가랑이너비", "CUP HEIGHT": "컵높이",
    "STRAP LENGTH": "끈길이", "STRAP HEIGHT": "끈높이", "CUP WIDTH": "컵너비",
    "FRONT RISE": "앞밑위", "BACK RISE": "뒤밑위", "UNDERBUST (HEM)": "밑가슴",
    "LEG OPENING": "다리입구",
}


def _verified_pipe(text: str, labels: dict, width: int) -> list[dict]:
    tables, table = [], {}
    for line in [*text.splitlines(), ""]:
        label, *cells = (v.strip() for v in line.split("|"))
        axis = labels.get(label.upper())
        if axis and len(cells) == width and all(re.fullmatch(_V_NUMBER, v) for v in cells):
            if axis not in table:
                table[axis] = [float(v) for v in cells]
                continue
        if axis and len(cells) == width and all(re.fullmatch(r"-|\d+(?:\.\d+)?~", v) for v in cells):
            continue
        if table:
            tables.append(table)
        table = {}
    return tables


def _verified_table(d: dict, row: dict, texts: list[str], shared: set) -> dict | None:
    brand, category = row["brand_slug"], row["category"]
    raw = d.get("size_table") or {}
    if not isinstance(raw, dict) or (brand, json.dumps(raw, sort_keys=True, ensure_ascii=False)) in shared:
        return None
    cols = {canon_label(k): v for k, v in raw.items()
            if not k.startswith("_") and canon_label(k) and isinstance(v, list)}
    raw_names = [str(n) for n in raw["_names"]] if isinstance(raw.get("_names"), list) else []
    options = _size_option_names((row.get("options") or "").split("|"))
    name = row.get("name") or ""

    def garment_detail():
        return "\n".join(blank_model_runs(d.get(f) or "") for f in ("description", "detail_text"))
    source, ranges = "html", {}
    names, sizes = None, {}
    if brand == "anotheroffice":
        # 「01SIZE 총길이 71」은 저장된 이름에서 잘린 뒷자리를 짐작하지 않고 상품탭에서 다시 읽는다.
        marks = [re.fullmatch(r"(\d{2})\s*SIZE\s*총\s*길이.*", n, re.I) for n in raw_names]
        if not marks or not all(marks):
            return None
        names = [m[1] for m in marks]
        if len(set(names)) != len(names) or (options and not set(options) <= set(names)):
            return None
        pair = re.compile(rf"\s*([가-힣][가-힣 ]{{0,12}}?)\s+({_V_NUMBER})\s*")
        head = re.compile(r"\s*(\d{2})\s*SIZE\s*(총\s*길이.+)", re.I)
        found = defaultdict(list)
        for text in texts:
            lines = text.splitlines()
            for i, line in enumerate(lines):
                m = head.fullmatch(line)
                if not m or m[1] not in names:
                    continue
                item = {}
                for tail in [*m[2].split("/"), *lines[i + 1:i + 10]]:
                    cell = pair.fullmatch(tail)
                    axis = canon_label(cell[1]) if cell else None
                    if not axis or axis in item:
                        break
                    item[axis] = float(cell[2])
                j = names.index(m[1])
                if ("총장" in item and all(len(v) == len(names) for v in cols.values())
                        and sum(v[j] is not None for v in cols.values()) >= 2
                        and all(v[j] is None or item.get(c) == v[j] for c, v in cols.items())):
                    found[m[1]].append(item["총장"])
        if any(len(set(found[n])) != 1 for n in names):
            return None
        sizes = {**cols, "총장": [found[n][0] for n in names]}
        source = "sizeguide"
    elif brand == "doucan":
        # 두칸의 영문 행은 매장 해석기를 다시 쓴다. 대시와 밴딩의 양 끝을 그대로 둔다.
        if raw.get("_ranges"):
            return None
        from stores.doucan import _direct
        candidates = [_direct(blank_model_runs(d.get(f) or "")) for f in ("description", "detail_text")]
        candidates = [t for t in candidates if "총장" in t and "허리" in t.get("_ranges", {})]
        if not candidates or any(t != candidates[0] for t in candidates):
            return None
        sizes = {c: v for c, v in candidates[0].items() if not c.startswith("_")}
        names, ranges = candidates[0].get("_names"), candidates[0]["_ranges"]
    elif brand == "badblood":
        if category != "Pants" or not re.search(r"티팬티|브리프|thong|panty", name, re.I):
            return None
        head = r"SIZE\s*\(\s*총장\s*/\s*허리\s*단면\s*\)"
        pair = re.compile(rf"\s*({_V_SIZE})\s*[l|]\s*({_V_NUMBER})\s*cm\s*/\s*({_V_NUMBER})\s*cm", re.I)
        rows = []
        detail = garment_detail()
        for m in re.finditer(head, detail, re.I):
            block, pos = [], m.end()
            while cell := pair.match(detail, pos):
                block.append((cell[1].upper(), float(cell[2]), float(cell[3])))
                pos = cell.end()
            if block and block not in rows:
                rows.append(block)
        if len(rows) != 1:
            return None
        names, lengths, waists = map(list, zip(*rows[0]))
        if names != raw_names or len(set(names)) != len(names) or not all(10 <= x < 24 for x in lengths):
            return None
        sizes = {"총장": lengths, "허리": waists}
        if sizes != cols or not all(22 <= x <= 60 for x in waists):
            return None
    elif brand == "foeto":
        if category not in {"Tops", "Dresses"}:
            return None
        # SIZE (CM) 구역의 값만 쓴다. 「끈길이제외」는 설명이고 「끈길이 87」은 독립 축이다.
        blocks = re.findall(r"\bSIZE\s*\(\s*CM\s*\)(.{1,140}?)(?=\b(?:ITEM SIZE|MODEL)\b|상세\s*사이즈)",
                            re.sub(r"\s+", " ", garment_detail()), re.I)
        found = []
        for block in blocks:
            pairs = re.findall(rf"(어깨|가슴|총\s*길이|끈길이)\s+({_V_NUMBER})(?![\d.])", block)
            got = {canon_label(c) or c: [float(v)] for c, v in pairs}
            if len(got) == len(pairs) and "총장" in got and len(cols) >= 2 and all(got.get(c) == v for c, v in cols.items()):
                found.append(got)
        if not found or any(t != found[0] for t in found):
            return None
        sizes = found[0]
    elif brand == "lmood":
        # 공용 상의 표는 앞에서 제외한다. 짧은 여성 상의의 두 줄은 원문 호수까지 확인한다.
        if category != "Tops" or not re.search(r"슬리브리스|브라렛|크롭|sleeveless|bralette|crop", name, re.I):
            return None
        pattern = rf"사이즈\s*가이드\s+(\d{{2}})\s+(\d{{2}})\s+총장\s+({_V_NUMBER})\s+({_V_NUMBER})\s+가슴단면\s+({_V_NUMBER})\s+({_V_NUMBER})\s*\*\s*단위\s*:\s*cm"
        tables = set(re.findall(pattern, garment_detail(), re.I))
        if len(tables) != 1:
            return None
        a, b, l1, l2, c1, c2 = tables.pop()
        names = [a, b]
        sizes = {"총장": [float(l1), float(l2)], "가슴": [float(c1), float(c2)]}
        if a == b or (options and not set(options) <= set(names)) or sizes != cols:
            return None
    elif brand == "glowny":
        if not re.search(r"bikini|bodysuit|bralette|lingerie|brief|panty|swim|tube bra|tube top|\bbra\b", name, re.I):
            return None
        names = [re.sub(r"\s*\(cm\)$", "", n, flags=re.I) for n in raw_names] or options
        if not names or not all(re.fullmatch(_V_SIZE, n, re.I) for n in names):
            return None
        labels = {k: canon_label(k) for k in ("LENGTH", "HEM", "WAIST", "WAIST WIDTH", "HIP", "HIP WIDTH", "THIGH",
                                                  "RISE", "CHEST", "BUST", "BUST WIDTH")}
        labels.update(_V_GL)
        # 팝업이 상품별 표다. 앞·뒤와 컵·끈은 다른 축으로 보존한다.
        tables = [t for text in texts for t in _verified_pipe(text, labels, len(names)) if len(t) >= 2]
        if not tables or any(t != tables[0] for t in tables):
            return None
        sizes = tables[0]
        source = "sizeguide"
    elif brand == "sinoon":
        if category not in {"Skirts", "Dresses"} or not raw_names or "총장" not in cols or "밑단" not in cols:
            return None
        names = raw_names
        if not all(re.fullmatch(_V_SIZE, n, re.I) for n in names):
            return None
        labels = {"총장": "총장", "총기장": "총장", "어깨": "어깨", "밑단": "밑단", "밑단너비": "밑단", "허리": "허리"}
        tables = [t for text in texts for t in _verified_pipe(text, labels, len(names))]
        if len(names) == 1:
            pattern = rf"^\s*{re.escape(names[0])}\s*:\s*총(?:기)?장\s+({_V_NUMBER})\s*/\s*어깨\s+({_V_NUMBER})\s*/\s*밑단\s+({_V_NUMBER})\s*$"
            for text in texts:
                tables.extend({k: [float(v)] for k, v in zip(("총장", "어깨", "밑단"), match)}
                              for match in re.findall(pattern, text, re.M | re.I))
        tables = [t for t in tables if all(t.get(c) == cols[c] for c in ("총장", "밑단"))]
        if not tables or any(t != tables[0] for t in tables):
            return None
        sizes = {c: v for c, v in tables[0].items() if cols.get(c) == v and (c != "어깨" or category == "Dresses")}
        source = "sizeguide"
    sizes = {c: values for c, values in sizes.items() if any(v is not None for v in values)}
    if (len(set(sizes) | set(ranges)) < 2
            or any(not 3 <= value <= 200 for values in sizes.values() for value in values if value is not None)):
        return None
    return {"brand_slug": brand, "source": source, "size_names": names, "sizes": sizes,
            **({"ranges": ranges} if ranges else {})}


def _merge_verified_table(old: dict, new: dict) -> dict:
    """원문과 같은 칸을 보강한다. 이미 있는 실측과 범위는 그대로 둔다."""
    if not old:
        return new
    manual = old.get("source") == "manual"
    if manual and (old.get("size_parts") or old.get("ranges") or old.get("girth")):
        return old
    a, b = old["sizes"], dict(new["sizes"])
    # 글로우니 수기에서 앞밑단이나 뒤길이를 기존 축 이름으로 적었던 경우다.
    # 수기 이름과 수치는 둔 채, 같은 축을 두 줄로 싣지 않는다.
    if new["brand_slug"] == "glowny":
        for old_axis, new_axis in (("밑단", "앞밑단"), ("밑단", "다리입구"), ("총장", "뒤길이")):
            if old_axis in a and old_axis not in b and b.get(new_axis) == a[old_axis]:
                b[old_axis] = b.pop(new_axis)
    old_n, new_n = _rows_of(a), _rows_of(b)
    old_names, new_names = old.get("size_names"), new.get("size_names")
    common = a.keys() & b.keys()
    if old_n != new_n or not common or any(len(a[c]) != len(b[c]) or any(
            x != y and (manual or x is not None) for x, y in zip(a[c], b[c])) for c in common):
        return old
    if not any(x is not None for c in common for x in a[c]):
        return old
    if old_names and new_names and old_names != new_names:
        # 숫자 호수 뒤에 치수 문장이 붙은 이름에서만 확인한 이름으로 바꾼다.
        if manual or new["brand_slug"] != "anotheroffice" or len(old_names) != len(new_names) or any(
                not re.fullmatch(rf"{re.escape(n)}(?:\s*SIZE\s*총\s*길이.*)?", o, re.I)
                for o, n in zip(old_names, new_names)):
            return old
    if manual and old_n > 1 and (not old_names or old_names != new_names):
        return old
    ranges = {**{c: v for c, v in new.get("ranges", {}).items() if c not in a}, **old.get("ranges", {})}
    added = {c: v for c, v in b.items() if c not in ranges}
    return {**old, "size_names": old_names if manual else new_names or old_names, "sizes": {**a, **added},
            **({"ranges": ranges} if ranges else {})}


# 치수표 머리말과 구매 호수가 모두 확인되는 저장 그림 표.
_OCR_OPTION_BRANDS = {"kirsh", "mardi-mercredi", "easy-no-easy", "lang-lu", "saintpain", "areuban"}
_OCR_OPTION_HEADS = {
    "kirsh": (r"(?im)^SIZE INFO\s*\n[^\n]+\nlength waist hip thigh (?:crotch|front rise) hem[ \t]*$",
              ("총장", "허리", "엉덩이", "허벅지", "밑위", "밑단")),
    "easy-no-easy": (r"(?im)^OPTION LENGTH WAIST THIG(?:H)? RIS[ \t]*E HEM[ \t]*$",
                    ("총장", "허리", "허벅지", "밑위", "밑단")),
    "saintpain": (r"(?im)^(?:음 00|\(cm\)) 종장 어깨 가슴 소매[ \t]*$",
                  ("총장", "어깨", "가슴", "소매길이")),
}
_OCR_MARDI_CHART = r"(?im)^Size chart \(실측 사이즈\)\s*\n\(cm\)[^\n]*가슴[^\n]*엉덩이[^\n]*$"
_OCR_MARDI_SKIRT = r"(?im)^Size\s*\n\(cm\) [총종]장 허리단면 엉덩이단면 밑단단면[ \t]*$"
_OCR_OPTION_NAME = r"[A-Z]{1,3}|\d{1,3}"
_STEADY_HEAD = re.compile(
    r"(?im)^(?:[co]m|”)[ \t]*(?:\|[ \t]*)?[총종]장[ \t]+"
    r"(어깨[ \t]+가슴[ \t]+(?:소매|암홀)|허리[ \t]+허벅지[ \t]+밑위[ \t]+밑단)"
    r"[ \t]*(?:\|[ \t]*)?기성복[ \t]*$")
_STEADY_LABELED = re.compile(
    rf"(?m)^([1-4])[ \t]+(총장|#2)[ \t]+({_V_NUMBER})[ \t]+어깨[ \t]+({_V_NUMBER})"
    rf"[ \t]+가슴[ \t]+({_V_NUMBER})[ \t]+소매[ \t]+({_V_NUMBER})[ \t]*$")


def _ocr_option_key(name):
    key = size_key(name)
    return str(int(key)) if key and key.isascii() and key.isdecimal() else key


def _steady_size_rows(old, text, options):
    if not old or old.get("source") not in {"ocr", "manual"} or options != ["1", "2", "3", "4"]:
        return old
    names = old.get("size_names") or []
    sizes = old["sizes"]
    if (not names or not set(names) < set(options) or len(set(names)) != len(names)
            or any(len(v) != len(names) for v in sizes.values())):
        return old
    blocks = []
    for head in _STEADY_HEAD.finditer(text):
        axes = ["총장", *("소매길이" if c == "소매" else c for c in head[1].split())]
        # 표 안의 깨진 한 줄을 비워도 그 아래 온전한 행의 호수는 읽을 수 있다.
        block = []
        for line in text[head.end():].splitlines()[1:7]:
            cells = line.split()
            if (len(cells) == len(axes) + 2 and cells[0] in options
                    and cells[-1] == ({"1": "28", "2": "30", "3": "32", "4": "34"} if "허리" in axes
                                      else {"1": "95", "2": "100", "3": "105", "4": "110"})[cells[0]]
                    and all(re.fullmatch(_V_NUMBER, v) for v in cells[1:-1])):
                block.append((cells[0], dict(zip(axes, map(float, cells[1:-1])))))
            elif not cells or len(line) > 45:
                break
        blocks.append(block)
    labeled = []
    for m in _STEADY_LABELED.finditer(text):
        n, length, shoulder, chest, sleeve = map(float, (m[1], m[3], m[4], m[5], m[6]))
        values = {"총장": length, "어깨": shoulder, "가슴": chest, "소매길이": sleeve}
        if m[2] != "총장":
            del values["총장"]
        labeled.append((str(int(n)), values))
    if len({key for key, values in labeled if "총장" in values and key in names}) >= 3:
        blocks.append(labeled)
    options_by_row = defaultdict(list)
    for block in blocks:
        # 겹치는 호수에서 두 축 이상 맞고, 읽힌 다른 축도 모두 같아야 같은 표다.
        anchored = False
        for key, values in block:
            if key not in names:
                continue
            i = names.index(key)
            shared = [c for c in sizes.keys() & values.keys() if sizes[c][i] is not None]
            if any(sizes[c][i] != values[c] for c in shared):
                break
            anchored |= len(shared) >= 2
        else:
            if anchored:
                for key, values in block:
                    options_by_row[key].append(values)
    added = {}
    for key, candidates in options_by_row.items():
        if key in names:
            continue
        values = {}
        for c in sizes:
            found = {v[c] for v in candidates if c in v}
            if len(found) == 1:
                value = next(iter(found))
                if RANGES[c][0] <= value <= RANGES[c][1]:
                    values[c] = value
        if len(values) >= 2:
            added[key] = values
    if not added:
        return old
    ordered = [key for key in options if key in names or key in added]
    donor = {"size_names": ordered, "sizes": {
        c: [v[names.index(key)] if key in names else added[key].get(c) for key in ordered]
        for c, v in sizes.items()}}
    return _merge_size_rows(old, donor, options)


_NAMED_OCR_HEADER = re.compile(r"(?im)^[ \t]*((?:[1-3]?X{0,2}L|XS|S|M|\d{2})(?:[ \t]+(?:[1-3]?X{0,2}L|XS|S|M|\d{2})){2,8})[ \t]*$")
_NAMED_OCR_AXIS = re.compile(
    r"(?i)^(?:[^\w\s]|[0-9a-z][ \t]+)?[ \t]*"
    r"(어깨|가슴|밑단|소매기장|총장|SHOULDER|CHEST|SLEEVE|LENGTH|WAIST|THIGH|HIP|FRONT[ \t]*RISE|HEM)"
    r"[ \t]+(.+)$")


def _named_ocr_size_rows(old, brand, text, options):
    # 표 머리에 호수가 있고 이미 읽은 각 열도 같은 표의 한 열로 확인되는 경우다.
    if (not old or old.get("source") not in {"ocr", "manual"}
            or any(old.get(k) for k in ("size_parts", "ranges", "girth")) or len(options) < 3):
        return old
    text = text.translate(_FULLWIDTH)
    sizes = old["sizes"]
    width = _rows_of(sizes)
    if len(sizes) < 3 or any(len(v) != width for v in sizes.values()):
        return old
    candidates = []
    for header in _NAMED_OCR_HEADER.finditer(text):
        if brand == "diafvine" and "SIZE GUIDE" not in text[max(0, header.start() - 85):header.start()].upper():
            continue
        names = header[1].split()
        keys = [_ocr_option_key(n) for n in names]
        if (width > len(keys) or len(set(keys)) != len(keys) or None in keys
                or keys != [k for k in dict.fromkeys(options) if k in keys]):
            continue
        cols, tokens = {}, {}
        for line in text[header.end():].splitlines()[1:8]:
            m = _NAMED_OCR_AXIS.fullmatch(line.strip())
            if not m:
                break
            axis, cells = canon_label(m[1]), m[2].split()
            if axis in tokens:
                break
            if axis not in sizes or len(cells) != len(keys):
                continue
            tokens[axis] = cells
            lo, hi = RANGES[axis]
            values = [float(v) if re.fullmatch(_V_NUMBER, v) and lo <= float(v) <= hi else None for v in cells]
            ordered = [v for v in values if v is not None]
            if ordered == sorted(ordered):
                cols[axis] = values
        if len(cols) < 3:
            continue
        positions = []
        for i in range(width):
            fits = []
            for j in range(len(keys)):
                pairs = [(sizes[c][i], cols[c][j]) for c in cols
                         if sizes[c][i] is not None and cols[c][j] is not None]
                if len(pairs) >= 3 and all(x == y for x, y in pairs):
                    fits.append(j)
            if len(fits) != 1:
                break
            positions.append(fits[0])
        if len(positions) != width or positions != sorted(set(positions)):
            continue
        if not old.get("size_names"):
            # 이름이 없던 열에 이미 잘못 읽힌 수치까지 묶이지 않도록 각 수치의 자리도 확인한다.
            def checked(axis, j, value):
                cells = tokens.get(axis)
                if not cells or not re.fullmatch(_V_NUMBER, cells[j]):
                    return False
                x = float(cells[j])
                return x == value or (cells[j].isdecimal() and x > RANGES[axis][1] and x / 10 == value)

            if any(v is not None and not checked(c, j, v)
                   for c, values in sizes.items() for v, j in zip(values, positions)):
                continue
        shown = old.get("size_names") or [names[i] for i in positions]
        if [_ocr_option_key(name) for name in shown] != [keys[i] for i in positions]:
            continue
        base = {**old, "size_names": shown}
        # 깨진 칸은 새 호수에서 비운다. 이미 읽은 수치는 그대로 지킨다.
        donor = {"size_names": names, "sizes": {c: list(cols.get(c, [None] * len(keys))) for c in sizes}}
        for c, values in sizes.items():
            for i, j in enumerate(positions):
                donor["sizes"][c][j] = values[i]
            for j, v in enumerate(donor["sizes"][c]):
                if j not in positions and v is not None and any(
                        x is not None and abs(v - x) > 5 * abs(j - i) for x, i in zip(values, positions)):
                    donor["sizes"][c][j] = None
        candidates.append(_merge_size_rows(base, donor, options))
    return candidates[0] if candidates and all(c == candidates[0] for c in candidates) else old


_EXACT_SIZE = re.compile(r"(?:XXXS|XXS|XS|S|M|L|XL|XXL|XXXL|[2-5]XL|\d{1,2})", re.I)
_EXACT_ROW_HEAD = re.compile(r"^(?:(?:SIZE(?: CHART| GUIDE)?|사이즈)\s*)?(?:\(\s*CM\s*\)|-)?\s*", re.I)
_EXACT_AXIS = re.compile(
    _NAMED_OCR_AXIS.pattern.replace("소매기장|총장", "소매기장|총장|종장").replace("SLEEVE|", "SLEEVE|ARM|"))
_EXACT_ROW_VALUE = re.compile(r"\d{1,3}(?:[.,]\d{1,2})?")
_EXACT_MULTI_PIECE = re.compile(r"세트|셋업|투피스|\b(?:set(?:[- ]?up)?|two[- ]piece)\b", re.I)
_EXACT_CIRCUMFERENCE = re.compile(r"둘\s*레|\bcircum(?:ference)?\b", re.I)
_EXACT_OPTION_PRICE = re.compile(r"\s*\(\s*[+\-]\s*(?:KRW\s*)?[\d,.]+\s*(?:원|₩|won|krw)?\s*\)\s*$", re.I)


_EXACT_LENGTH_OPTION = re.compile(rf"(?<![a-z])(?:{_SK_LENGTH})(?![a-z])|숏|롱|오리지널", re.I)


def _exact_buyable_options(options, soldout):
    from crawl_cafe24 import _fold_buyable

    # 「XL [품절] (+KRW 50,000)」은 금액을 떼야 품절 표시를 읽을 수 있다.
    live = _fold_buyable((_EXACT_OPTION_PRICE.sub("", o) for o in options),
                         (_EXACT_OPTION_PRICE.sub("", o) for o in soldout))
    # 「(SHORT) XS」가 「XS」로 접혀도 기본 기장의 구매 근거로 쓰지 않는다.
    return {o for o in live if not _EXACT_LENGTH_OPTION.search(o)}


def _exact_ocr_values(axis, cells):
    if axis not in RANGES:
        return None
    lo, hi = RANGES[axis]
    values = [float(cell.replace(",", ".")) if _EXACT_ROW_VALUE.fullmatch(cell) else None for cell in cells]
    values = [v if v is not None and lo <= v <= hi else None for v in values]
    seen = [(i, v) for i, v in enumerate(values) if v is not None]
    if len(seen) < 2 or any(not 0 <= b - a <= 5 * (j - i) for (i, a), (j, b) in zip(seen, seen[1:])):
        return None
    return values


def _exact_ocr_tables(text, *, strict_units=False):
    # 호수 머리줄이나 치수 머리줄 바로 아래에서만 읽는다. 자리 수가 다르면 그 줄은 쓰지 않는다.
    lines = [line.strip() for line in text.translate(_FULLWIDTH).splitlines() if line.strip()]
    for i, head in enumerate(lines):
        tokens = head.split()
        if 2 <= len(tokens) <= 9 and all(_EXACT_SIZE.fullmatch(t) for t in tokens):
            names, cols = tokens, {}
            seen = set()
            for line in lines[i + 1:i + 10]:
                match = _EXACT_AXIS.fullmatch(line)
                if not match:
                    break
                if strict_units and _EXACT_CIRCUMFERENCE.search(match[1]):
                    cols = {}
                    break
                axis, cells = canon_label(match[1]), match[2].split()
                if axis in seen:
                    cols = {}
                    break
                seen.add(axis)
                if axis and len(cells) == len(names) and (values := _exact_ocr_values(axis, cells)):
                    cols[axis] = values
        else:
            if i + 1 == len(lines) or not _EXACT_SIZE.fullmatch(re.sub(r"(?i)SIZE$", "", lines[i + 1].split()[0])):
                continue
            body = _EXACT_ROW_HEAD.sub("", head, count=1)
            if strict_units and _EXACT_CIRCUMFERENCE.search(body):
                continue
            axes = [ALIAS.get(t.lower()) for t in join_multiword(body).split()]
            if len(axes) < 3 or None in axes or len(set(axes)) != len(axes):
                continue
            names, table = [], []
            for line in lines[i + 1:i + 11]:
                name, *cells = line.split()
                name = re.sub(r"(?i)SIZE$", "", name)
                if cells and cells[0].upper() == "SIZE":
                    cells = cells[1:]
                if not _EXACT_SIZE.fullmatch(name) or len(cells) != len(axes):
                    break
                if sum(bool(_EXACT_ROW_VALUE.fullmatch(c)) for c in cells) < len(axes) - 1:
                    continue
                names.append(name)
                table.append(cells)
            cols = {axis: vs for axis, cells in zip(axes, zip(*table)) if (vs := _exact_ocr_values(axis, cells))}
        keys = [_ocr_option_key(n) for n in names]
        ranks = [_opt_rank(k) if k else None for k in keys]
        if len(cols) >= 3 and None not in ranks and ranks == sorted(set(ranks)):
            yield keys, cols


def _exact_ocr_positions(sizes, names, cols, sold):
    # 이름이 없던 표는 기존의 모든 수치가 원문 한 열에 유일하게 맞을 때만 호수를 연결한다.
    positions = []
    for i in range(_rows_of(sizes)):
        known = {axis: values[i] for axis, values in sizes.items() if values[i] is not None}
        if len(known) < 2 or not known.keys() <= cols.keys():
            return None
        matches = [key for j, key in enumerate(names) if key in sold
                   and all(cols[axis][j] == value for axis, value in known.items())]
        if len(matches) != 1:
            return None
        positions.append(matches[0])
    if positions == [key for key in names if key in positions]:
        return positions
    return None


def _fill_exact_ocr(old, row, text, options, *, buyable=None):
    # 원문에서 호수와 치수가 함께 맞는 두 축을 먼저 찾고, 기존 값과 수기는 그대로 둔다.
    # 세트의 상·하의와 둘레·단면은 따로 가려야 한다.
    if (old.get("source") != "ocr" or row.get("status") == "SOLD_OUT" or row.get("delisted")
            or _EXACT_MULTI_PIECE.search(row.get("name") or "")
            or any(old.get(k) for k in ("size_parts", "ranges", "girth"))):
        return old
    original = old.get("size_names") or []
    existing_keys = [_ocr_option_key(n) for n in original]
    sold = {_ocr_option_key(o) for o in options if not _OPT_SOLDOUT.search(o)} - {None}
    if len(sold) < 2 or not set(existing_keys) <= sold or len(set(existing_keys)) != len(existing_keys):
        return old
    available = sold if buyable is None else sold & {_ocr_option_key(o) for o in buyable}
    if not available:
        return old
    sizes = old["sizes"]
    width = len(original) or _rows_of(sizes)
    if any(len(v) != width for v in sizes.values()):
        return old
    proposals = []
    for names, cols in _exact_ocr_tables(text, strict_units=True):
        if not set(existing_keys) <= set(names):
            continue
        if _cc_table_conflict(row, cols) or drop_impossible({"": {"sizes": deepcopy(cols)}}, {"": row}):
            continue
        keys = existing_keys or _exact_ocr_positions(sizes, names, cols, sold)
        if not keys:
            continue
        pairs = {axis: [(a, cols[axis][names.index(k)]) for k, a in zip(keys, sizes[axis])
                        if a is not None and cols[axis][names.index(k)] is not None]
                 for axis in sizes.keys() & cols.keys()}
        if sum(bool(p) for p in pairs.values()) < 2 or any(a != b for p in pairs.values() for a, b in p):
            continue
        # 목 기준 소매와 어깨 기준 소매는 따로 가려야 한다. 이 갈래에서 새 소매 값은 넣지 않는다.
        extra = {axis: vals for axis, vals in cols.items() if axis not in {"소매길이", "화장"}}
        ordered = [k for k in names if k in sold]
        merged = {}
        for axis in dict.fromkeys([*sizes, *extra]):
            existing = dict(zip(keys, sizes.get(axis, [])))
            merged[axis] = [existing.get(k) if existing.get(k) is not None else
                            (extra[axis][names.index(k)] if axis in extra else None) for k in ordered]
        if any(all(vals[i] is None for vals in merged.values()) for i in range(len(ordered))):
            continue
        shown = dict(zip(keys, original))
        proposals.append((keys, ordered, {**old, "size_names": [shown.get(k, k) for k in ordered], "sizes": merged}))
    if not proposals or any(p != proposals[0] for p in proposals):
        return old
    keys, ordered, proposed = proposals[0]
    # 상의의 「어리」는 허리와 어깨를 가를 수 없다. 상의에 허리·엉덩이 값을 보태지 않는다.
    if row.get("category") in {"Tops", "Knitwear", "Shirts", "Outerwear"} and any(
            proposed["sizes"].get(axis) != sizes.get(axis) for axis in ("허리", "엉덩이")):
        return old
    # 표의 호수를 먼저 확정한다. 품절 때문에 다른 후보가 사라졌다는 이유로 이름을 붙이지 않는다.
    if not original and not set(keys) <= available:
        return old
    if available == sold:
        return proposed
    # 새 품절 호수는 붙이지 않고, 이미 있던 품절 호수의 값과 빈칸은 그대로 둔다.
    keep = [i for i, k in enumerate(ordered) if k in available or k in keys]
    old_positions = {k: i for i, k in enumerate(keys)}
    retained = {}
    for axis, values in proposed["sizes"].items():
        old_values = sizes.get(axis, [None] * width)
        kept = [values[i] if ordered[i] in available else old_values[old_positions[ordered[i]]] for i in keep]
        if axis in sizes or any(v is not None for v in kept):
            retained[axis] = kept
    return {**proposed, "size_names": [proposed["size_names"][i] for i in keep], "sizes": retained}


def _ocr_option_matrix(text, brand):
    if brand == "mardi-mercredi":
        heads = [(_OCR_MARDI_CHART, ("총장", "가슴", "허리", "엉덩이")),
                 (_OCR_MARDI_SKIRT, ("총장", "허리", "엉덩이", "밑단"))]
    else:
        heads = [_OCR_OPTION_HEADS[brand]]
    for pattern, axes in heads:
        for head in re.finditer(pattern, text):
            block = {}
            for line in text[head.end():].strip().splitlines()[:10]:
                line = line.strip()
                if re.match(r"(?i)^[-~]\s*사이즈|^Size guide|^Model\b|^FABRIC\b|^CARE\b", line):
                    break
                if brand == "saintpain":
                    line = re.sub(r"^g s\s+", "S ", line)
                    line = re.sub(r"^mM\s+", "M ", line)
                row = re.fullmatch(
                    rf"({_OCR_OPTION_NAME})(?:[ \t]*\(\d{{2,3}}\))?(?: SIZE)?"
                    r"[ \t]+(.+?)(?:[ \t]+\((?:cm|00)\)|[ \t]+[가-힣]{1,6})?", line, re.I)
                if not row:
                    continue
                name = row[1].upper()
                # S 로 이미 읽힌 행은 기존 셀로 대조한다. 새 행 이름에는 쓰지 않는다.
                key = "S" if brand == "mardi-mercredi" and name in {"5", "8"} else _ocr_option_key(name)
                cells = row[2].split()
                if len(cells) != len(axes):
                    continue
                values = {}
                for axis, cell in zip(axes, cells):
                    cell = re.sub(r"cm$", "", cell, flags=re.I).replace(",", ".")
                    if re.fullmatch(_V_NUMBER, cell):
                        value = float(cell)
                        lo, hi = RANGES[axis]
                        if lo <= value <= hi:
                            values[axis] = value
                if key and len(values) >= len(axes) - 2:
                    block.setdefault(key, []).append((name, values))
            if block:
                yield block


def _ocr_lang_rows(text):
    # 앞·뒤 밑위는 서로 다른 축이다. 부호가 깨진 치수와 호수는 채우지 않는다.
    axis_names = {"허리": "허리", "힙": "엉덩이", "허벅지": "허벅지", "앞밑위": "밑위",
                  "뒷밑위": "뒤밑위", "밑단": "밑단", "바지밑단": "밑단", "총기장": "총장", "종기장": "총장"}
    cell = re.compile(rf"(?<![가-힣a-z])({'|'.join(axis_names)})\s*:\s*({_V_NUMBER})(?=\s|$)")
    pattern = r"(?im)^SIZE[ \t]+([^\n]+\(cm\))\s*\n([^\n]+\(cm\))\s*\nFABRIC\b"
    for first, second in re.findall(pattern, text):
        block = {}
        for line in (first, second):
            row = re.match(r"^([SM]|68|\\1)\s*-\s*(.+)", line)
            if row:
                key = row[1] if row[1] in {"S", "M"} else "?"
                vals = {axis_names[k]: float(v) for k, v in cell.findall(row[2]) if 10 <= float(v) <= 160}
                if len(vals) >= 3:
                    block.setdefault(key, []).append((key, vals))
        if block:
            yield block



def _unnamed_ocr_table(blocks, options, sizes, brand):
    # 이름 없이 첫 수치만 모은 표는 모든 기존 수치를 원문에서 다시 찾았을 때만 행을 나눈다.
    candidates = []
    for block in blocks:
        names = list(block)
        explicit = set(names) - {"?"}
        if (not explicit or not explicit <= set(options) or len(names) != len(options)
                or (brand == "saintpain" and explicit != set(options))
                or any(len(v) != 1 for v in block.values())):
            continue
        rows = [block[n][0][1] for n in names]
        if not all(all(value is None or any(r.get(axis) == value for r in rows) for value in values)
                   for axis, values in sizes.items()):
            continue
        axes = dict.fromkeys(axis for r in rows for axis in r)
        table = names, {axis: [r.get(axis) for r in rows] for axis in axes}
        candidates.append(table)
    if candidates and all(t == candidates[0] for t in candidates):
        return candidates[0]
    return None


_AREUBAN_SIZE_WORD = r"(?:size|[59]126)[ \t]*"
_AREUBAN_SIZE_HEAD = re.compile(
    rf"(?im)^[ \t]*(?:size[ \t]*\([ \t]*cm[ \t]*\)|[59]126[ \t]*\((?:010|0170|070)\))"
    rf"((?:[ \t]+{_AREUBAN_SIZE_WORD}\([ \t]*[234][ \t]*\)){{2,3}})[ \t]*$")
_AREUBAN_SIZE_AXIS = re.compile(r"^([^\d]+?)[ \t:：]+(\d+(?:[.,]\d+)?(?:[ \t]+\d+(?:[.,]\d+)?)+)$")


def _areuban_ocr_names(old, texts, options):
    # 원문 머리줄과 전체 구매 호수가 맞고 같은 표의 치수 두 축이 맞을 때만 이름을 붙인다.
    if not old or old.get("size_names"):
        return old
    sizes = old["sizes"]
    candidates = set()
    for text in texts:
        for head in _AREUBAN_SIZE_HEAD.finditer(text):
            names = tuple(re.findall(r"\([ \t]*([234])[ \t]*\)", head[1]))
            if names not in (("2", "3"), ("2", "3", "4")) or set(names) != set(options):
                continue
            if any(len(values) != len(names) for values in sizes.values()):
                continue
            agree = set()
            for line in text[head.end():].strip().splitlines()[:8]:
                m = _AREUBAN_SIZE_AXIS.fullmatch(line.strip())
                if not m:
                    continue
                axis = canon_label(m[1])
                values = [float(v.replace(",", ".")) for v in m[2].split()]
                if sizes.get(axis) == values:
                    agree.add(axis)
            if len(agree) >= 2:
                candidates.add(names)
    if len(candidates) == 1:
        return {**old, "size_names": list(next(iter(candidates)))}
    return old


def _extend_ocr_options(old, row, texts, raw_options):
    """같은 표의 확인된 호수만 보탠다. 먼저 읽은 행과 수기는 그대로 둔다."""
    brand = row["brand_slug"]
    if old and (old.get("source") != "ocr" or old.get("ranges") or old.get("size_parts") or old.get("girth")):
        return old
    options = list(dict.fromkeys(key for o in raw_options if (key := _ocr_option_key(o))))
    if len(options) < 2:
        return old
    if brand == "areuban":
        return _areuban_ocr_names(old, texts, options)
    names = (old.get("size_names") or []) if old else []
    sizes = old["sizes"] if old else {}
    keys = [_ocr_option_key(n) for n in names]
    if old and names and (len(set(keys)) != len(keys) or not set(keys) < set(options)
                          or any(len(v) != len(keys) for v in sizes.values())):
        return old
    blocks = [block for text in texts for block in
              (_ocr_lang_rows(text) if brand == "lang-lu" else _ocr_option_matrix(text, brand))]
    if not names:
        if brand not in {"lang-lu", "saintpain"}:
            return old
        got = _unnamed_ocr_table(blocks, options, sizes, brand)
        if not got or _cc_table_conflict(row, got[1]):
            return old
        return {**(old or {}), "brand_slug": brand, "source": "ocr", "size_names": got[0], "sizes": got[1]}
    extra = defaultdict(list)
    for block in blocks:
        if not set(block) <= set(options):
            continue
        anchored = False
        for key in set(keys) & block.keys():
            j = keys.index(key)
            known = {axis: vals[j] for axis, vals in sizes.items() if vals[j] is not None}
            if any(len(known.keys() & vals.keys()) >= 2 and all(
                    known[axis] == vals[axis] for axis in known.keys() & vals.keys())
                   for _, vals in block[key]):
                anchored = True
                break
        if anchored:
            for key in block.keys() - set(keys):
                extra[key].extend(v for n, v in block[key] if not (key == "S" and n in {"5", "8"}))
    rows = {}
    for key, candidates in extra.items():
        values = defaultdict(set)
        for candidate in candidates:
            for axis, value in candidate.items():
                values[axis].add(value)
        agreed = {axis: next(iter(v)) for axis, v in values.items() if len(v) == 1}
        if len(agreed) >= 2:
            rows[key] = agreed
    if not rows:
        return old
    ordered = [key for key in options if key in keys or key in rows]
    cols = {axis: [sizes.get(axis, [None] * len(keys))[keys.index(key)] if key in keys else rows[key].get(axis)
                   for key in ordered] for axis in dict.fromkeys([*sizes, *(c for vals in rows.values() for c in vals)])}
    if _cc_table_conflict(row, cols):
        return old
    entry = {"brand_slug": brand, "source": "ocr", "sizes": {
        axis: values for axis, values in cols.items() if any(v is not None for v in values)},
        "size_names": [names[keys.index(key)] if key in keys else key for key in ordered]}
    return {**(old or {}), **entry}


def _cc_table_conflict(row, sizes):
    from crawl_cafe24 import table_category_conflict

    return table_category_conflict(list(sizes), row.get("category_code"), row.get("name") or "")


def _same_checked_ocr_size(text, previous, table):
    # 같은 그림 글에서 명시한 실측 여러 줄이 수기와 맞으면 칸이 밀린 자동 표를 수기로 바로잡는다.
    if not text or text != previous or any(table.get(k) for k in ("size_parts", "ranges", "girth")):
        return False
    guide = re.split(r"(?i)\bsize\s+guide\b", text, maxsplit=1)
    if len(guide) != 2:
        return False
    explicit = parse_rows(re.split(r"사이즈\s*측정\s*기준", guide[1], maxsplit=1)[0])
    sizes = table.get("sizes", {})
    axes = explicit.keys() & sizes.keys()
    return len(axes) >= 2 and all(explicit[key] == sizes[key] for key in axes)


_FOLD_CHECKED_AXES = {"허리", "엉덩이", "허벅지"}


def _shared_fold_chart_axes(table, text):
    if not text:
        return set()
    names, sizes = from_ocr(halve_girth_lines(text))
    chart = {"sizes": sizes, "size_names": names}
    # 같은 그림 속에서 해당 축의 두 호수가 맞으면, 읽기 쉬운 원래 글 표를 쓴다.
    shared = defaultdict(set)
    for (part, axis, i, _, _), _, a, b in _shared_manual_size_cells(
            table, chart, _manual_size_cells(table), _manual_size_cells(chart)):
        if a == b:
            shared[part, axis].add(i)
    return {axis for axis, columns in shared.items() if len(columns) >= 2}


def _without_unconfirmed_fold_axes(table, *references, checked=()):
    cells = _manual_size_cells(table)
    pending = {key for key in cells if key[1] in _FOLD_CHECKED_AXES and key[:2] not in checked}
    for ref in references:
        if not ref:
            continue
        pending.difference_update(key for key, _, left, right in
                                  _shared_manual_size_cells(table, ref, cells, _manual_size_cells(ref))
                                  if left == right)
    axes = {(part, label) for part, label, _, _, _ in pending}
    if not axes:
        return table
    # 같은 호수와 측정 방식으로 확인하지 못한 축은 이전 표에서만 걷는다.
    result = deepcopy(table)
    for part in (result, *result.get("size_parts", [])):
        for kind in ("sizes", "ranges"):
            if kind in part:
                part[kind] = {axis: values for axis, values in part[kind].items()
                              if (part.get("part", ""), axis) not in axes}
        if "girth" in part:
            part["girth"] = [axis for axis in part["girth"] if (part.get("part", ""), axis) not in axes]
    if "size_parts" in result:
        result["size_parts"] = [part for part in result["size_parts"] if _manual_size_cells(part)]
    return result


def restore_fold_sizes(out, catalog, rows_by_url, members, parsed, manual, brands, axis_fixes, wrong, full_opts,
                       ocr=None):
    from fold_members import matching_ocr_images, select, url_keys

    formers = url_keys(catalog, members, manual, brands)
    from crawl_cafe24 import manual_url_aliases

    own_aliases = {new: old for old, new in manual_url_aliases(catalog, brands).items()}
    manual_links = []
    review = []
    confirmed = set()
    ocr = ocr or {}
    former_by_url = {old["source_url"]: (old["brand_slug"], old["product_no"])
                     for group in members.values() for old in group}
    current_key = {u: (rows_by_url[u]["brand_slug"], rows_by_url[u]["product_no"]) for u in members}
    shared_charts = matching_ocr_images(CRAWL, (
        (current_key[u], former_by_url[old["source_url"]])
        for u, group in members.items() for old in group
        if u in formers or (u not in out and _FOLD_CHECKED_AXES.intersection(
            parsed.get(old["source_url"], {}).get("sizes", {})))
    ))
    folded_manual = {}
    for u, olds in formers.items():
        current = own_aliases.get(u, u)
        chosen = select(manual, current, olds,
                        lambda key, keys: review.append(
                            (rows_by_url[u]["brand_slug"], rows_by_url[u]["product_no"], rows_by_url[u]["name"],
                             " | ".join(keys), u, "접기 수기 실측 충돌")))
        if chosen and chosen != current:
            manual_links.append((chosen, u))
            old_key = former_by_url.get(chosen)
            if chosen not in axis_fixes and _same_checked_ocr_size(
                    ocr.get(current_key[u]), ocr.get(old_key), manual[chosen]):
                confirmed.add(u)
                folded_manual[chosen] = manual[chosen]
            else:
                has_chart = (current_key[u], old_key) in shared_charts
                chart = parsed.get(chosen, {}) if has_chart else {}
                own = out.get(u) or {}
                folded_manual[chosen] = _without_unconfirmed_fold_axes(
                    manual[chosen], own if own.get("source") != "sibling" else None,
                    chart if chart.get("source") == "ocr" else None,
                    checked=_shared_fold_chart_axes(manual[chosen], ocr.get(old_key)) if has_chart else ())
    review += apply_manual_size_aliases(out, catalog, rows_by_url, folded_manual, brands, axis_fixes, wrong,
                                       aliases=manual_links, confirmed=confirmed)

    excluded_urls, excluded_products = manual_size_exclusions()
    excluded_urls |= wrong
    for u, group in members.items():
        if u in out or u in formers or u in excluded_urls:
            continue
        row = rows_by_url[u]
        if (row["brand_slug"], row["product_no"]) in excluded_products:
            continue
        donor = {}
        for old in group:
            old_u = old["source_url"]
            if (old_u not in parsed or old_u in excluded_urls
                    or (old["brand_slug"], old["product_no"]) in excluded_products):
                continue
            table = deepcopy(parsed[old_u])
            single = {u: table}
            names_from_options(single, rows_by_url)
            trim_unsold_sizes(single, rows_by_url, full_opts)
            opts = full_opts.get(u) or row["options"].split("|")
            offered = set().union(*(_opt_keys(o) for o in _size_option_names(opts)))
            names = set(_manual_size_names(table))
            if offered and (not names or not names <= offered):
                continue
            drop_impossible(single, rows_by_url)
            if _manual_size_cells(table):
                donor[old_u] = table
        chosen = select(donor, u, donor, lambda key, keys: review.append(
            (row["brand_slug"], row["product_no"], row["name"], " | ".join(keys), u, "접기 자동 실측 충돌")))
        if chosen:
            table = donor[chosen]
            old_key = former_by_url[chosen]
            has_chart = (current_key[u], old_key) in shared_charts
            if table.get("source") != "ocr" or not has_chart:
                checked = _shared_fold_chart_axes(table, ocr.get(old_key)) if has_chart else ()
                table = _without_unconfirmed_fold_axes(table, checked=checked)
            if _manual_size_cells(table):
                out[u] = {**table, "fold_source_url": chosen}
    return review


def main():
    from fold_members import load_fold_members

    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()
    with (DATA / "products_full.csv").open(encoding="utf-8-sig") as f:
        catalog = list(csv.DictReader(f))
    rows = {(r["brand_slug"], r["product_no"]): r for r in catalog}
    members = load_fold_members(DATA, catalog)
    donors = {(r["brand_slug"], r["product_no"]): r for url, group in members.items() for r in group
              if r["source_url"] != url}
    extraction_rows = rows | donors
    refused_fold_sizes = set()
    ocr: dict[tuple, str] = {}
    for p in OCR.glob("*.jsonl"):
        for d in iter_jsonl(p):
            # 모델 몸 치수 줄은 읽기 전에 지운다(blank_model_lines 주석) — 매장 틀 · 느슨한 읽기 · 둘레 표 갈래도 이 글을 본다.
            ocr[(d["brand_slug"], str(d["product_no"]))] = blank_model_lines(d.get("ocr_text") or "")
    # 브라우저로 거둔 것 — 자바스크립트가 그리는 표는 여기밖에 없다(diafvine).
    brw: dict[str, dict] = {}
    if BROWSER.exists():
        for p2 in BROWSER.glob("*.jsonl"):
            for d2 in iter_jsonl(p2):
                if d2.get("source_url"):
                    brw[d2["source_url"]] = d2
    if brw:
        print(f"브라우저 기록 {len(brw)}건")
    # 사이즈가이드 창에서 **글로** 거둔 표(fetch_sizeguide 의 size_text). 그림보다 앞선다.
    sg_text: dict[str, str] = {}
    verified_text: dict[str, list[str]] = defaultdict(list)
    _sg_seen: dict[tuple, list] = defaultdict(lambda: [0, set()])
    for sub in ("sizeguide", "pagesize"):
        dd = CRAWL / sub
        if not dd.exists():
            continue
        for p3 in dd.glob("*.jsonl"):
            for d3 in iter_jsonl(p3):
                t3 = d3.get("size_text")
                u3 = d3.get("source_url")
                if not (t3 and u3):
                    continue
                if p3.stem in _VERIFIED_BRANDS:
                    verified_text[u3].append(t3)
                if len(t3) > len(sg_text.get(u3, "")):
                    sg_text[u3] = t3
    # 매장 공용 안내가 이 창에도 그대로 실린다. 다른 자리에서 쓰는 잣대와 같게 —
    # **같은 글이 열 벌 넘게 × 품목 셋 이상**에 붙으면 그 상품의 치수가 아니다.
    _by_url = {r["source_url"]: r for r in rows.values()}
    for u3, t3 in sg_text.items():
        r3 = _by_url.get(u3)
        if not r3:
            continue
        k3 = (r3["brand_slug"], t3)
        _sg_seen[k3][0] += 1
        if r3.get("category"):
            _sg_seen[k3][1].add(r3["category"])
    _sg_wide = {k for k, (n, cats) in _sg_seen.items() if n >= 10 and len(cats) >= 3}
    if _sg_wide:
        sg_text = {u: t for u, t in sg_text.items()
                   if (_by_url.get(u, {}).get("brand_slug"), t) not in _sg_wide}
        print(f"사이즈가이드 창의 글 가운데 매장 공용으로 판단해 버림 {len(_sg_wide)}가지")
    if sg_text:
        print(f"사이즈가이드 창의 글 {len(sg_text)}건")
    # 세로로 쌓인 표(parse_stack_rows)는 글 전체가 달라도 **표만** 매장 공용일 수 있다 —
    # lmood 는 가디건·셔츠·체인 목걸이 28벌에 같은 「44·46·48 총장 59.5…」가 실렸다
    # (2026-09-24). 위와 같은 잣대(열 벌 넘게 × 품목 셋 이상)를 읽어 낸 표에 한 번 더 건다.
    sg_stack: dict[str, tuple] = {}
    _st_seen: dict[tuple, list] = defaultdict(lambda: [0, set()])
    for u3, t3 in sg_text.items():
        r3 = _by_url.get(u3)
        if not r3:
            continue
        st = parse_stack_rows([x.strip() for x in blank_model_runs(t3).splitlines() if x.strip()])
        if not st:
            continue
        sg_stack[u3] = st
        k3 = (r3["brand_slug"], json.dumps(st, ensure_ascii=False, sort_keys=True))
        _st_seen[k3][0] += 1
        if r3.get("category"):
            _st_seen[k3][1].add(r3["category"])
    _st_wide = {k for k, (n, cats) in _st_seen.items() if n >= 10 and len(cats) >= 3}
    if _st_wide:
        sg_stack = {u: st for u, st in sg_stack.items()
                    if (_by_url[u]["brand_slug"], json.dumps(st, ensure_ascii=False, sort_keys=True))
                    not in _st_wide}
        print(f"세로로 쌓인 사이즈가이드 표 가운데 매장 공용으로 판단해 버림 {len(_st_wide)}가지")
    # 크리마 핏 위젯의 실측표(fetch_cremafit) — 상품마다 따로 받은 표라 매장 공용 거르기는 안 건다.
    # 둘레는 받을 때 이미 단면으로 바꿔 적었다. 첫 줄이 「Size | 이름 …」이다(2026-09-25 roem).
    crema: dict[str, tuple] = {}
    for p4 in sorted((CRAWL / "cremafit").glob("*.jsonl")) if (CRAWL / "cremafit").exists() else []:
        for d4 in iter_jsonl(p4):
            lines4 = [[c.strip() for c in ln.split("|")] for ln in (d4.get("size_text") or "").splitlines()]
            if len(lines4) < 3 or lines4[0][0].lower() not in ("size", "사이즈"):
                continue
            names4 = lines4[0][1:]
            cols4: dict[str, list] = {}
            for cells in lines4[1:]:
                lab4 = canon_label(cells[0])
                if lab4 and lab4 not in cols4 and len(cells) - 1 == len(names4):
                    cols4[lab4] = [fix_value(lab4, v) for v in cells[1:]]
            cols4 = {c: v for c, v in cols4.items() if any(x is not None for x in v)}
            if len(cols4) >= 2:
                crema[d4["source_url"]] = (names4, cols4)
    if crema:
        print(f"크리마 핏 실측표 {len(crema)}건")
    girth_keys = brand_girth(CRAWL)
    label_med = brand_label_median(CRAWL)
    shared = shop_wide_tables(CRAWL, rows)
    brw_shared = shop_wide_browser(brw, {r["source_url"]: r for r in rows.values()})
    if brw_shared:
        print(f"브라우저가 상품마다 같은 표를 담아 온 것 {len(brw_shared)}건 — 버린다")
    if girth_keys:
        print("둘레로 재는 브랜드×라벨:", sorted(f"{b}/{l}" for b, l in girth_keys))
    if shared:
        print("매장 공용 표로 판단해 버림:", sorted({b for b, _ in shared}))
    out: dict[str, dict] = {}
    verified: dict[str, tuple[tuple, dict]] = {}
    src = Counter()
    gap_fill: Counter = Counter()   # fill_gaps 로 빠진 칸을 채운 상품(매장별)
    wrong_part: Counter = Counter()  # 표 칸이 품목과 어긋나 버린 상품(매장별) — crawl_cafe24.table_category_conflict
    import crawl_cafe24 as _cc_part
    per_brand_html, per_brand_ocr, per_brand_tot = Counter(), Counter(), Counter()
    head_todo: dict[str, tuple[str, str, str]] = {}
    dimension_todo: dict[str, tuple[dict, dict]] = {}
    stock_options: dict[tuple, tuple] = {}   # 상품표에 없는 옵션별 품절 표시는 수집 기록에 남는다.
    full_opts: dict[str, list[str]] = {}       # 그 상품이 가진 옵션 값 전부(trim_unsold_sizes 주석)
    single_html_tables: dict[str, dict] = {}
    match_texts: dict[str, str] = {}
    flat_values: dict[str, dict] = {}
    for p in sorted(CRAWL.glob("*.jsonl")):
        if p.name.startswith("_"):
            continue
        for d in iter_jsonl(p):
            k = (d["brand_slug"], str(d["product_no"]))
            r = extraction_rows.get(k)
            if not r:
                continue
            if k in rows and k[0] in _VERIFIED_BRANDS and r.get("category") in GARMENT_LABELS | {"Suiting"}:
                u = r["source_url"]
                record = _verified_table(d, r, verified_text.get(u, []), shared)
                if record:
                    verified[u] = (k, record)
            per_brand_tot[k[0]] += 1
            if k in rows:
                stock_options[k] = (d.get("options") or (), d.get("soldout_options") or ())
            if d.get("options_all"):
                full_opts[r["source_url"]] = [str(x) for x in d["options_all"]]
            elif d.get("platform") in FULL_OPTION_PLATFORMS:
                full_opts[r["source_url"]] = [o.strip() for o in (r.get("options") or "").split("|") if o.strip()]
            u = r["source_url"]
            opts = full_opts.get(u) or (r.get("options") or "").split("|")
            if r.get("category") in GARMENT_LABELS and [o.strip().upper() for o in opts if o.strip()] == ["ONE"]:
                single_html_tables[u] = d.get("size_table") or {}
            if r.get("category_code") == "headwear":
                head_todo[r["source_url"]] = (k[0], "\n".join(t for t in (d.get("description") or "", d.get("detail_text") or "") if t), r.get("options") or "")
            if r.get("category_code") in {"bags", "accessories", "headwear", "shoes"}:
                dimension_todo[r["source_url"]] = (r, d)
            detail = "\n".join(t for t in (d.get("description"), d.get("detail_text")) if t)
            if k[0] in _SK_TEXT_BRANDS and detail:
                match_texts[r["source_url"]] = detail
            garment_text = blank_model_runs(detail)
            st = d.get("size_table")
            if isinstance(st, dict) and r.get("category_code") in {"bottoms", "denim"}:
                st = repair_waist_range_table(st, garment_text, sg_text.get(u, ""), opts)
            if isinstance(st, dict):
                flat_values[r["source_url"]] = explicit_flat_values(st)
            # 창고에 이미 담긴 표 가운데 「같은 표가 두 번 찍혀 칸이 배로 늘어난 것」을 여기서 접는다 —
            # 다시 수확하지 않고도 고쳐진다(2026-09-12, 한 매장 668벌).
            if isinstance(st, dict) and st:
                import crawl_cafe24 as _cc2
                st = _cc2.collapse_repeated_columns(dict(st))
            sizes, names, source = {}, None, None
            sg_rng: dict = {}   # 사이즈가이드 창의 밴딩 허리 범위(prep_grid_lines)
            keep_rng: dict = {}  # 표는 그대로 두고 창의 밴딩 허리 범위만 붙일 때(mmlg — 아래 ③ 갈래)
            sg_cand: dict = {}   # 창 표 — 갈아 끼우지 않았어도 빠진 칸 채우기(fill_gaps)에 쓴다
            # 늘어나는 허리 같은 폭 값(「_ranges」 — doucan 해석기) · 앱이 [작은값, 큰값]으로 그린다(사람 결정 2026-09-29).
            st_ranges = st.pop("_ranges", None) if isinstance(st, dict) else None
            # 한 벌에 표가 둘(위 · 아래)인 상품 — 크롤러가 둘째 표를 「_parts」로 넘긴다(sansan-gear INTRA-SUIT,
            # 코덱스 018). 기본 표가 상의이고 하의 표는 size_parts 로 나간다(SIZE_PARTS 주석 · 앱의 상의 · 하의 탭 —
            # 사람 2026-10-02 「표가 두벌이면 우리 상의 하의 탭 둘 다 있잖아」).
            st_parts = st.pop("_parts", None) if isinstance(st, dict) else None
            if isinstance(st, dict) and st and (k[0], json.dumps(st, sort_keys=True, ensure_ascii=False)) not in shared:
                # 공용 표 판정은 저장된 그대로의 표로 한다(위 줄). 걷어 내는 것은 그 뒤다.
                if garment_text != detail:
                    st = _without_model_cells(st, detail, cached=True)
                st = reparse_thin_table(st, garment_text)
                st = clean_html_table(st, detail)
                variant = expand_length_rows(st, garment_text, d.get("options") or [])
                if variant:
                    st = variant
                st = restore_flat_free_row(st, garment_text)
                flat_values[r["source_url"]].update(explicit_flat_values(st))
                sizes = normalize_html(st, k[0], girth_keys, label_med) if st else {}
                source = "html"
                # 크롤러가 표의 사이즈 이름 열을 「_names」로 함께 넘긴다(2026-09-05).
                hn = st.get("_names")
                if isinstance(hn, list) and hn:
                    names = [str(x) for x in hn]
            # 에이이에이이 789의 설명에 적힌 (0)·(1) 행을 그대로 읽는다.
            # 저장 표가 있으면 두고, 단위 뒤에 (0) 행이 바로 붙은 설명만 본다.
            if not sizes and k[0] == "aeae" and re.search(r"\(\s*cm\s*\)\s*\(0\)\s*:", garment_text, re.I):
                numbered = _cc_part.slash_header_inline(garment_text.splitlines())
                numbered_names = numbered.get("_names", [])
                if numbered_names[:2] == ["0", "1"]:
                    candidate = normalize_html(numbered, k[0], girth_keys, label_med)
                    if len(candidate) >= 2:
                        sizes, names, source = candidate, numbered_names, "html"
            # 크롤러의 SIZE_RX 가 「라벨 뒤 숫자 전부」로 잘못 자른 표는 설명글에서 다시 읽는다 —
            # kamien 은 표가 전부 설명글에 정방향으로 들어 있는데 59개가 그렇게 버려졌다(2026-09-04).
            if len(sizes) < 2:
                body = halve_girth_lines(garment_text)
                import crawl_cafe24 as _cc_paren
                paren_rows = _cc_paren.parenthesized_size_rows(body)
                if paren_rows:
                    sizes, names, source = normalize_html(paren_rows, k[0], girth_keys, label_med), paren_rows["_names"], "html"
                flat = parse_flat(body)
                if flat and len(clean_ocr(flat[1])) > len(sizes):
                    sizes, names, source = clean_ocr(flat[1]), flat[0], "html"
                # 괄호 머리 + 슬래시 나열(badblood) — 표가 아니라 문장이라 위 갈래로는 안 잡힌다
                if len(sizes) < 2:
                    par = parse_paren_slash(body)
                    if par and len(clean_ocr(par[1])) > len(sizes):
                        sizes, names, source = clean_ocr(par[1]), par[0], "html"
                # 라벨도 값도 빗금으로 이은 글(parse_slash_table 주석) — 매장이 상세
                # 설명에 적어 둔 표라 이미 창고에 있는데 읽는 갈래가 없었다.
                if len(sizes) < 2:
                    sl = parse_slash_table(body)
                    if sl and len(clean_ocr(sl[1])) > len(sizes):
                        sizes, names, source = clean_ocr(sl[1]), sl[0], "html"
                # 한 줄 한 사이즈 「1사이즈 (단면)가슴-62CM 어깨-55CM …」(parse_size_rows 주석)
                if len(sizes) < 2:
                    sr = parse_size_rows(body)
                    if sr and len(clean_ocr(sr[1])) > len(sizes):
                        sizes, names, source = clean_ocr(sr[1]), sr[0], "html"
                if len(sizes) < 2:
                    lr = parse_lettered_rows(body)
                    if lr and len(clean_ocr(lr[1])) > len(sizes):
                        sizes, names, source = clean_ocr(lr[1]), lr[0], "html"
                if len(sizes) < 2:
                    ir = parse_inline_named_rows(body)
                    if ir and len(clean_ocr(ir[1])) > len(sizes):
                        sizes, names, source = clean_ocr(ir[1]), ir[0], "html"
                # 이름 줄 뒤에 라벨마다 빗금 값(parse_names_slash_rows 주석 — ostkaka)
                if len(sizes) < 2:
                    ns = parse_names_slash_rows(body)
                    if ns and len(clean_ocr(ns[1])) > len(sizes):
                        sizes, names, source = clean_ocr(ns[1]), ns[0], "html"
            # HTML 표가 한 사이즈 몇 항목만 잡았는데(버뮤다: 1사이즈 밑단·총장, 패딩 셔츠: 1사이즈 네 항목) 설명글에
            # 사이즈별 줄이 다 있으면 그쪽을 쓴다. 기존 표의 항목이 다 들어 있고 값이 1cm 안에서 맞을 때만 — 다른 표로 바꾸지 않는다.
            elif source == "html":
                body = halve_girth_lines(garment_text)
                # 이름 없는 HTML 표가 칸마다 값 **하나**뿐인데, 설명글의 「괄호 머리 + 슬래시」 표가 사이즈 둘 이상을
                # 칸 수 이상으로 읽으면 그쪽이 맞다 — egnarts 는 크롤러가 첫 줄만 잡거나(허리 36.5 하나) 칸이 밀렸다
                # (총장 자리에 밑위 32.5). 조사 2026-09-29.
                # 크롤러 표가 있어도 설명글의 「SIZE(CM) S / M · 라벨 값 / 값」 표(parse_names_slash_rows)가 그 라벨을
                # 다 덮고 사이즈 수도 같으면 그쪽이 맞다 — 매장이 적은 「사이즈는 둘레 기준」을 그 해석기만 읽는다.
                # 크롤러 표로 읽었더니 둘레 허리 69 가 무리 밖 값으로 빠졌다(코덱스 012 · ostkaka 2059).
                ns = parse_names_slash_rows(body)
                ncs = clean_ocr(ns[1]) if ns else {}
                wide0 = max((len(v) for v in sizes.values() if isinstance(v, list)), default=0)
                if ncs and set(sizes) <= set(ncs) and len(ns[0]) == wide0:
                    sizes, names = ncs, ns[0]
                # 크롤러가 첫 사이즈만 잡은 「S (55) a. 어깨 37 / …  M (66) …」(parse_lettered_rows 주석) — 글이 사이즈를 더 많이
                # 담았고 첫 칸이 크롤러 값과 1cm 안에서 맞으면 글을 쓴다(크롤러는 「소매기장」을 기장으로도 잘못 읽었다).
                lr = parse_lettered_rows(body)
                lcs = clean_ocr(lr[1]) if lr else {}
                if lcs and len(lr[0]) > wide0 and len(set(sizes) & set(lcs)) >= 2 and all(
                        isinstance(sizes[c][0], (int, float)) and isinstance(lcs[c][0], (int, float)) and abs(sizes[c][0] - lcs[c][0]) <= 1
                        for c in set(sizes) & set(lcs) if sizes[c]):
                    sizes, names = lcs, lr[0]
                # 「small 총장 105 … medium 총장 106 …」 한 줄 표(parse_inline_named_rows 주석) — 조건은 위와 같다
                ir = parse_inline_named_rows(body)
                ics = clean_ocr(ir[1]) if ir else {}
                if not names and ics and len(ir[0]) > wide0 and len(set(sizes) & set(ics)) >= 2 and all(
                        isinstance(sizes[c][0], (int, float)) and isinstance(ics[c][0], (int, float)) and abs(sizes[c][0] - ics[c][0]) <= 1
                        for c in set(sizes) & set(ics) if sizes[c]):
                    sizes, names = ics, ir[0]
                if not names:
                    fs = fill_single_from_text(sizes, body)
                    if fs:
                        sizes = fs
                if not names and all(isinstance(v, list) and len(v) == 1 for v in sizes.values()):
                    par = parse_paren_slash(body)
                    cp = clean_ocr(par[1]) if par else {}
                    if par and len(par[0]) >= 2 and len(cp) >= len(sizes):
                        sizes, names = cp, par[0]
                sr = parse_size_rows(body)
                cs = clean_ocr(sr[1]) if sr else {}
                wide = lambda st: max((len(v) for v in st.values() if isinstance(v, list)), default=0)
                if cs and set(sizes) <= set(cs) and (len(cs) > len(sizes) or wide(cs) > wide(sizes)) and all(
                        isinstance(sizes[c], list) and len(sizes[c]) <= len(cs[c]) and all(
                            isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) <= 1
                            for a, b in zip(sizes[c], cs[c])) for c in sizes):
                    sizes, names = cs, sr[0]
            # 「SIZE INFO / Size / 라벨… / 이름 / 값…」 표가 설명글에 있으면 그 글이 원본이다(parse_info_stack 주석 ⑦ — taille).
            # 크롤러 표는 같은 글을 줄 지운 채로 읽은 것이라(stores/_imweb.py _dedupe_lines) 칸이 밀려 있다 — 814 「총장 80 ·
            # 허리 28」(80년대 · 모델 Waist 28inch), 1762 이름 「1 · 41 · 43」, 1112 라벨 넷에 값 셋을 앞에서부터 채운 「어깨 62 ·
            # 가슴 59 · 총장 51」. 글이 읽히면 글을 쓰고, 안 읽히면 크롤러 표도 버린다 — 다만 크롤러 표가 이름 차례(1, 2 …)를
            # 갖춘 두 칸 넘는 표면 남긴다(846 — 셋째 줄만 칸이 빠졌고 앞 두 줄은 글과 같다). 2026-10-02 lowcov 갈래.
            if source in (None, "html") and d.get("platform") == "imweb":
                body_is = halve_girth_lines(garment_text)
                if info_stack_layout(body_is):
                    ist = parse_info_stack(body_is)
                    ics = clean_ocr(ist[1]) if ist else {}
                    wide_now = max((len(v) for v in sizes.values() if isinstance(v, list)), default=0)
                    seq = bool(names) and all(str(x).isdigit() for x in names) and \
                        [int(x) for x in names] == list(range(int(names[0]), int(names[0]) + len(names)))
                    if len(ics) >= 2 and not (seq and wide_now > len(ist[0])):
                        sizes, names, source = ics, ist[0], "html"
                    elif source == "html" and not (seq and wide_now >= 2):
                        # 첫 줄만 온전하고 둘째 줄부터 칸이 빠진 글이면, 크롤러 표가 그 첫 줄과 값이 다 같을 때만 남긴다
                        # (taille 1757 · 1925 「1 / 54.5 / 60 / 61 / 57 / 2 / 59 / 65.5 / 62」 — 크롤러 표 = 첫 줄, 맞는 값).
                        # 첫 줄부터 칸이 빠졌으면(1112 「1 / 62 / 59 / 51 / 2 / 65 / 63 / 64 / 55」 — 크롤러는 51 을 총장에 넣었다)
                        # 어느 칸이 빠졌는지 모르니 버린다.
                        one = parse_info_stack(body_is, min_rows=1)
                        oc = clean_ocr(one[1]) if one else {}
                        same = bool(oc) and wide_now == 1 and all(
                            c in oc and oc[c] and oc[c][0] is not None and isinstance(v[0], (int, float))
                            and abs(oc[c][0] - v[0]) < 0.01 for c, v in sizes.items() if v)
                        if not same:
                            sizes, names, source = {}, None, None
            # 설명글의 남은 꼴(parse_text_extras 주석 — 2026-10-01 parseB). 위 갈래가 두 라벨도 못 읽었거나, 읽은 표의
            # 칸 이름이 벌 이름뿐일 때만(그 표는 끝에서 drop_piece_tables 가 통째로 뺀다 — nick-nicole 「PANTS · SKIRT」).
            # 「FREE INNER / VEST …」 트윈 세트는 크롤러가 두 벌을 두 칸으로 읽은 표가 이름 없이 서 있어도 다시 읽는다(parse_free_piece_slash).
            body_x = halve_girth_lines(garment_text)
            if (len(sizes) < 2 or (names and len(names) >= 2 and all(_SET_PIECE.search(str(x) or "") for x in names))
                    or (not names and _FPS_HEAD.search(body_x))):
                tx_rng: dict = {}
                tx = parse_text_extras(body_x, r, tx_rng)
                if tx and len(clean_ocr(tx[1])) >= 2:
                    sizes, names, source = clean_ocr(tx[1]), tx[0], "html"
                    if tx_rng:
                        st_ranges = {**(st_ranges if isinstance(st_ranges, dict) else {}), **tx_rng}
            # 위 갈래가 다 못 읽은 한 줄 글 두 꼴(⑧ parse_colon_name_rows · ⑨ parse_head_value_run 주석 — 2026-12-07
            # surface-edition · lyjel-service). 매장 틀 표를 걸러 낸 뒤나 수집기 표가 라벨 하나로 뭉개졌을 때 글이 이 상품 값이다.
            # 두 라벨도 못 읽었을 때만 본다 — 이미 선 표는 바꾸지 않는다.
            # 글자 머리 표 + 풀이(⑩ parse_letter_legend 주석 — 2026-12-08 rise-and-below)도 같은 자리 · 같은 조건이다.
            if len(sizes) < 2:
                for f8 in (parse_colon_name_rows, parse_head_value_run, parse_letter_legend):
                    t8 = f8(body_x)
                    if t8 and len(clean_ocr(t8[1])) >= 2:
                        sizes, names, source = clean_ocr(t8[1]), t8[0], "html"
                        break
            if len(sizes) < 2 and r.get("category") in GARMENT_LABELS | {"Suiting"}:
                # 둘레 표기도 읽는 갈래라 미리 반으로 접기 전의 글을 본다.
                for raw_text in dict.fromkeys(blank_model_runs(d.get(f) or "") for f in ("description", "detail_text")):
                    indexed = parse_indexed_detail_rows(raw_text, r)
                    if indexed:
                        names, sizes, st_ranges = indexed
                        source, st_parts = "html", None
                        flat_values[r["source_url"]] = explicit_flat_values({}, "측정 기준: 단면", sizes)
                        break
                    slash = parse_detail_slash_rows(raw_text)
                    if slash:
                        names, sizes = slash
                        source, st_ranges, st_parts = "html", None, None
                        break
            if not sizes and garment_text != detail:
                for parse in (_cc_part.extract_size_text_forms, _cc_part.extract_size_table):
                    raw = parse(garment_text)
                    candidate = normalize_html(raw, k[0], girth_keys, label_med)
                    if len(candidate) >= 2 and set(candidate) - {"가슴", "허리", "엉덩이"}:
                        sizes, names, source = candidate, raw.get("_names"), "html"
                        break
            # 브라우저가 본 표·설명글 — 서버 HTML 에 없던 것이 여기 있다
            b = brw.get(r["source_url"])
            if len(sizes) < 2 and b:
                raw = {} if r["source_url"] in brw_shared else (b.get("size_table_raw") or {})
                if raw:
                    cand = normalize_html(_without_model_cells(raw, b.get("description") or "", cached=True), k[0], girth_keys, label_med)
                    if len(cand) > len(sizes):
                        # 브라우저 표도 사이즈 이름 줄을 함께 담아 온다(2026-09-10). 자바스크립트로
                        # 표를 그리는 매장은 서버 HTML 에 표가 없어 이 길이 유일하다.
                        bn = raw.get("_names")
                        sizes, source = cand, "browser"
                        names = [str(x) for x in bn] if isinstance(bn, list) and bn else None
                if len(sizes) < 2:
                    flat2 = parse_flat(halve_girth_lines(blank_model_runs(b.get("description") or "")))
                    if flat2 and len(clean_ocr(flat2[1])) > len(sizes):
                        sizes, names, source = clean_ocr(flat2[1]), flat2[0], "browser"
                if len(sizes) < 2:
                    n2, s2 = from_ocr(halve_girth_lines(blank_model_runs(b.get("description") or "")))
                    if len(s2) > len(sizes):
                        sizes, names, source = s2, n2, "browser"
            # ③ 사이즈가이드 창에 **글로** 적힌 표 — 사진을 읽기 전에 본다.
            # 사람이 정한 차례다(2026-09-18): ①HTML → ②토글 펼친 HTML → ③버튼이 여는 창 →
            # ④그래도 없으면 사진. 글이 있으면 사진보다 훨씬 정확하니 앞에 세운다.
            sg = sg_text.get(r["source_url"])
            # 칸이 둘 넘어도 **한 사이즈 줄뿐이거나 칸이 셋 미만**이면 창의 표를 본다 — 예전엔 칸 2개 미만일 때만 봐서,
            # 첫 사이즈 한 줄만 남은 표(saintpain · le17septembre)가 창에 온전한 표가 있어도 그대로였다(2026-10-08 판독).
            # 얇은 표는 _sg_better 로 견준다. 기존 라벨이 빠져도 라벨 수가 늘고 줄 수가 줄지 않으면 받는다.
            # 줄도 칸도 넉넉한 표라도 창의 표가 **칸을 더 갖고 같은 칸 값이 다 맞으면** 받는다 — noice 는 상세 글 표에
            # 「Outside Length」(총장)가 빠지고 창 표에만 있어 221벌이 총장을 잃었다(2026-10-08 재점검).
            sg_full = not (len(sizes) < 3 or _rows_of(sizes) < 2)
            if sg:
                # 이 갈래는 **이 창의 글에만** 건다. 창고 전수로 재 보니 OCR 글 전체에 걸었을 때
                # 다른 매장의 표를 가로챈다 — 얻음 108벌 옆에서 **775벌이 값을 잃고 12벌이
                # 통째로 사라졌다**(till-i-die 516 · crank 171 · known-better 81, 2026-09-18).
                # 이 꼴을 찾은 자리가 버튼이 여는 창이었으니 거기서만 쓴다.
                # **이 갈래로 읽힌 것만 받는다.** 안 되면 from_ocr 로 되돌리게 해 봤더니,
                # 같은 창에 실린 **카페24 공용 인치 환산표**(「가슴 (inches) 22 23 24 …」)가
                # 그대로 들어왔다 — 215벌 중 59벌이 그 되돌림에서 나왔고 거기에 섞여 있었다
                # (2026-09-18 실측: unaffected 4벌이 가슴 27·28.5·30·32 를 받았다. 인치다).
                # parse_pair_rows 는 라벨 뒤에 수가 붙어야 받으므로 그 표를 구조적으로 거른다.
                sgl = [x.strip() for x in halve_girth_lines(blank_model_runs(sg)).splitlines() if x.strip()]
                pr = parse_long_rows(sgl) or parse_pair_rows(sgl)
                # 표가 반대로 누운 매장은 parse_grid_rows 가 읽는다(「라벨 | 값 | 값」).
                # 부르는 쪽이 매장 공용 줄을 이미 지웠고 이 갈래도 canon_label 을 통과하는
                # 줄만 받으므로, 카페24 인치 환산표는 두 겹으로 걸린다.
                # 「앞-뒤」 두 값 · 몸통단면 · 밴딩 허리 범위를 먼저 다듬는다(prep_grid_lines 주석 — cayl 2026-10-01).
                # 다듬은 표가 안 읽히면(허리 줄을 빼고 나니 한 줄만 남는 등) 원래 줄로 되돌아간다.
                if not pr:
                    sgl2, rg2 = prep_grid_lines(sgl)
                    pr = parse_grid_rows(sgl2) if sgl2 != sgl or rg2 else None
                    if pr:
                        sg_rng = rg2
                if not pr:
                    pr = parse_grid_rows(sgl)
                # 칸마다 줄이 바뀐 표(legacy · lmood). 매장 공용 표는 위에서 이미 걸렀다.
                if not pr:
                    pr = sg_stack.get(r["source_url"])
                if not pr:
                    pr = parse_section_stack(sgl)
                # 사이즈가 줄 · 라벨이 칸인 창 표(parse_grid_cols 주석 — horlisun 2026-10-01)
                if not pr:
                    rg3: dict = {}
                    pr = parse_grid_cols(sgl, rg3)
                    if pr:
                        sg_rng = rg3
                # 창의 글이 모델 몸 치수뿐이면 표가 아니다(model_only_table 주석 — thevinylhouse, sizefix4 2026-12-09)
                if pr and model_only_table(sg, clean_ocr(pr[1])):
                    pr = None
                if pr:
                    s3 = clean_ocr(pr[1])
                    sg_cand = s3
                    # le 의 「수정 된 사이즈」는 모델 촬영용 실측이다. 수집 표의 「사이즈」 행을 보호하지 않는다.
                    model_copy = (k[0] == "le" and source == "html" and names and names[-1] == "사이즈"
                                  and re.search(r"모델이\s*착용한\s*수정\s*된\s*사이즈", sg))
                    if ((_sg_better(s3, sizes) if not sg_full else _sg_adds(s3, sizes))
                            and (model_copy or _can_replace_size_source(s3, pr[0], sizes, names))):
                        sizes, names, source = s3, pr[0], "sizeguide"
                    # 창 표가 지금 표와 같은데 밴딩 허리를 범위로만 적어 따로 뺐다면 그 범위는 붙인다 — mmlg 「WAIST 34~46」
                    # 바지 56벌이 허리를 잃고 있었다(2026-10-08 재점검).
                    elif sg_rng and _sg_adds(s3, sizes, same_ok=True):
                        keep_rng = sg_rng
            # ④ 크리마 핏 위젯 표 — 매장 표를 위젯이 따로 들고 있다(roem). 글이라 사진보다 앞선다.
            if len(sizes) < 2 and r["source_url"] in crema:
                s4 = clean_ocr(crema[r["source_url"]][1])
                if len(s4) > len(sizes) and _can_replace_size_source(s4, crema[r["source_url"]][0], sizes, names):
                    sizes, names, source = s4, crema[r["source_url"]][0], "cremafit"
            if len(sizes) < 2 and ocr.get(k):
                ocr_text = halve_girth_lines(ocr[k])
                if k[0] == "lartisan":
                    ocr_text = _lartisan_ocr(ocr_text)
                names2, sizes2 = from_ocr(ocr_text)
                if k[0] == "etmon":
                    positioned = _etmon_positioned(ocr_text, names2, sizes2)
                    if positioned:
                        names2, sizes2 = positioned
                if len(sizes2) > len(sizes) and _can_replace_size_source(sizes2, names2, sizes, names):
                    sizes, names, source = sizes2, names2, "ocr"
                    if k[0] == "drawfit":
                        names, sizes = _drawfit_extend_rows(ocr_text, names, sizes, r.get("options") or "")
            # 소수점이 빠진 둘레 표(parse_girth_decimal 주석 — concepts1one) · 앞 갈래가 다 못 읽었을 때만
            if len(sizes) < 2 and ocr.get(k):
                gd = parse_girth_decimal(ocr[k])
                if gd and len(gd[1]) > len(sizes) and _can_replace_size_source(gd[1], gd[0], sizes, names):
                    sizes, names, source = gd[1], gd[0], "ocr"
            if not sizes:
                continue
            if source == "ocr":
                protected = explicit_flat_values({}, ocr.get(k, ""), sizes)
                for c, vs in protected.items():
                    flat_values.setdefault(r["source_url"], {}).setdefault(c, set()).update(vs)
            elif source == "html" and ocr.get(k):
                protected = corroborated_flat_values(sizes, ocr[k])
                for c, vs in protected.items():
                    flat_values.setdefault(u, {}).setdefault(c, set()).update(vs)
            # HTML 표에는 사이즈 이름 열이 없다(크롤러가 라벨 칸만 읽었다 — 2026-09-05 에
            # 「_names」로 함께 넘기게 고쳤지만 이미 받아 둔 기록에는 없다). 같은 상품의 OCR
            # 글에서 표를 다시 읽어 이름만 빌려 온다. 다른 표의 이름을 붙이면 안 되니,
            # 사이즈 개수가 같고 겹치는 라벨의 값이 1cm 안에서 맞을 때만 쓴다.
            if not names and source in ("html", "browser") and ocr.get(k):
                n2, s2 = from_ocr(halve_girth_lines(ocr[k]))
                want = max((len(v) for v in sizes.values() if isinstance(v, list)), default=0)
                if n2 and len(n2) == want >= 2:
                    same = [c for c in set(sizes) & set(s2)
                            if all(abs(a - b) <= 1 for a, b in zip(sizes[c], s2[c])
                                   if isinstance(a, (int, float)) and isinstance(b, (int, float)))]
                    if same:
                        names = n2
            # 어디서 왔든(HTML·브라우저·OCR) 무리를 벗어난 값은 여기서 한 번에 뺀다 —
            # normalize_html 안에만 두었더니 OCR 로 읽은 「밑단 [10.5, 32]」가 그대로 남았다.
            # 값이 하나도 안 남은 라벨은 뺀다 — 「가슴: [null]」만 남으면 앱에 빈 줄이 선다.
            sizes = {c: v for c, v in ((c, drop_lone_outlier(drop_strays(k[0], c, v, label_med)))
                                       for c, v in sizes.items())
                     if any(isinstance(x, (int, float)) for x in v)}
            if not sizes:
                continue
            # 잡화에 옷 실측 표를 붙이지 않는다 — 매장 공용 안내표가 모자·양말·백팩에까지
            # 「가슴 허리」를 물려 주고 있었다(thebarnnet 33 등 96건, 2026-09-05 검사).
            # 가방에 어깨너비가 있을 리 없고, 있다면 그건 남의 옷 표다.
            if r.get("category_code") in NON_APPAREL_CODES and set(sizes) & GARMENT_ONLY:
                continue
            # 가방·모자·신발에는 우리 치수 축이 하나도 안 맞는다. 위 문은 총장·허리를 통과시켜
            # 가방 스트랩 길이가 「총장」, 모자 둘레가 「허리」로 앱에 섰다(창고 전수 가방 645 ·
            # 모자 171 · 신발 58벌, 2026-09-23). 벨트·스카프(accessories)와 목걸이(jewelry)의
            # 길이는 총장이 맞는 말이라 남긴다.
            if r.get("category_code") in NO_SIZE_AXIS_CODES:
                continue
            # 표 칸이 품목과 어긋나면 다른 상품의 표다 — 바지에 상의 칸(어깨 · 가슴 · 소매)만, 상의에 하의 전용 칸(허벅지 · 밑위)만.
            # 2026-10-27 사이즈 판독: anotheroffice 치노 팬츠 · years-ago M-52 트라우저 · s-e-o 미니스커트 · lmood 슬랙스가 남의 상의 표를
            # 달고 있었다. 수집 단계(이름만 아는 곳)에서 거르면 「N3B SHORT DOWN」이 바지로 읽히는 등 멀쩡한 표를 버려서, 분류가 끝난
            # 여기서 건다. 세트 · 위아래 한 벌 수영복은 뺀다(table_category_conflict 주석).
            if _cc_part.table_category_conflict(list(sizes), r.get("category_code"), r.get("name") or ""):
                wrong_part[k[0]] += 1
                refused_fold_sizes.add(u)
                continue
            # 표는 맞는데 칸이 빠진 상품 — 같은 상품의 다른 표(창 표 · 상세 글을 지금 해석기로 다시 읽은 표)에서
            # **빠진 칸만** 가져온다. 겹치는 칸 둘 이상이 사이즈마다 1cm 안에서 같을 때만(같은 표라는 증거) — 값은
            # 바꾸지 않는다. vibrate 「Total」 · noice 「Outside Length」 · facade-pattern · insilence 등 1,984벌이
            # 해석기로는 읽히는데 갈래 조건에 막혀 칸을 잃고 있었다(2026-10-08 남은 5,721벌 전수 점검).
            if 2 <= len(sizes) < 7:
                gap_c = [sg_cand] if sg_cand else []
                body_g = garment_text
                if body_g:
                    import crawl_cafe24 as _cc3
                    for fg in (_cc3.extract_size_text_forms, _cc3.extract_size_table):
                        try:
                            rawg = fg(body_g)
                        except Exception:
                            rawg = None
                        if rawg:
                            try:
                                gap_c.append(clean_ocr(normalize_html(dict(rawg), k[0], girth_keys, label_med)))
                            except Exception:
                                pass
                # 세트(셋업 · 투피스)는 위아래 칸이 다 맞는 말이라 갈래로 막지 않는다
                gcat = None if _NOT_PLAIN_BOTTOM.search(r.get("name") or "") else r.get("category_code")
                filled = fill_gaps(sizes, gap_c, gcat)
                if len(filled) > len(sizes):
                    sizes = filled
                    gap_fill[k[0]] += 1
            # 사이즈 개수가 라벨마다 다르면(모델 치수 한 줄·OCR 누락) 칸 수를 골라 맞춘다.
            # 짧은 라벨은 뺀다 — 앞칸만 남겨 두면 M 의 치수가 그 옷의 유일한 치수로 적힌다.
            n = column_count(sizes, len(names or []))
            # 길이를 맞추고 나서 다시 본다 — 자르고 나면 값이 하나도 안 남는 라벨이 생긴다
            # (noirer 「가슴: [null]」 — 앱 상세에 빈 줄이 선다).
            sizes = {c: v[:n] for c, v in sizes.items() if len(v) >= n}
            sizes = {c: v for c, v in sizes.items() if any(isinstance(x, (int, float)) for x in v)}
            if not sizes:
                continue
            # 이름이 칸보다 적으면 붙이지 않는다 — 세 칸짜리 표에 이름 둘을 걸면 어긋난다.
            # 뒤에서 매장 옵션·형제에게서 다시 채운다.
            if names:
                names = names[:n] if len(names) >= n else None
            sizes = blank_lone_jump(sleeve_to_hwajang(sizes))
            out[r["source_url"]] = {"brand_slug": k[0], "source": source, "size_names": names, "sizes": sizes}
            if source == "html" and isinstance(st_parts, list):
                parts = [_without_model_cells(p, detail, cached=True) if isinstance(p, dict) else p for p in st_parts]
                low = html_low_part(parts, k[0], girth_keys, label_med)
                if low:
                    out[r["source_url"]]["size_parts"] = [low]
            if source == "html" and isinstance(st_ranges, dict):
                rg = {c: v for c, v in st_ranges.items() if c not in sizes and isinstance(v, list) and len(v) == n}
                if rg:
                    out[r["source_url"]]["ranges"] = rg
            elif source == "html" and keep_rng:
                rg = {c: v for c, v in keep_rng.items() if c not in sizes and len(v) == n}
                if rg:
                    out[r["source_url"]]["ranges"] = rg
            elif source == "sizeguide" and sg_rng:
                # 창 표에서 따로 뺀 밴딩 허리 범위 — 위 html 갈래와 같은 모양으로 붙인다(prep_grid_lines 주석)
                rg = {c: v for c, v in sg_rng.items() if c not in sizes and len(v) == n}
                if rg:
                    out[r["source_url"]]["ranges"] = rg
            range_text = (ocr.get(k, "") if source == "ocr" else
                          blank_model_runs(b.get("description") or "") if source == "browser" and b else
                          blank_model_runs(sg) if source == "sizeguide" else garment_text)
            out[r["source_url"]] = preserve_measurement_ranges(
                out[r["source_url"]], range_text, st_ranges if source == "html" else sg_rng if source == "sizeguide" else None)
            src[source] += 1
            (per_brand_html if source in ("html", "browser") else per_brand_ocr)[k[0]] += 1
    folded_tables = {}
    for r in donors.values():
        u = r["source_url"]
        if (table := out.pop(u, None)) and _manual_size_cells(table):
            folded_tables[u] = table
        for store in (full_opts, head_todo, dimension_todo, single_html_tables, match_texts, flat_values):
            store.pop(u, None)
    if wrong_part:
        print(f"표 칸이 품목과 어긋나 버림(남의 표) {sum(wrong_part.values())}벌: {dict(wrong_part.most_common(15))}")
    if gap_fill:
        print(f"다른 표에서 빠진 칸만 채움 {sum(gap_fill.values())}벌: {dict(gap_fill.most_common(15))}")
    # 머리줄만 깨진 OCR 표를 매장 틀로 읽는다(template_pass 주석) — 사람 값 · 형제 물려주기보다 앞.
    tpl_added = template_pass(rows, ocr, out)
    if tpl_added:
        print(f"매장 틀로 읽은 OCR 표 {sum(tpl_added.values())}벌: {dict(tpl_added.most_common(10))}")
        src["ocr"] += sum(tpl_added.values())
    # 그래도 남은 것은 느슨한 줄 읽기로(loose_pass 주석) — 같은 잣대로 매장마다 켤지 정한다
    lz_added = loose_pass(rows, ocr, out)
    if lz_added:
        print(f"느슨한 줄 읽기로 읽은 OCR 표 {sum(lz_added.values())}벌: {dict(lz_added.most_common(15))}")
        src["ocr"] += sum(lz_added.values())
    # rolarola 는 SIZE CHART 해석만 믿는다(rolarola_pass 주석 — 코덱스 026). 기존 갈래가 읽은 둘레 그대로의 값을 갈아 끼우거나 지운다.
    # 사람 값 · 형제 물려주기보다 앞이라 읽힌 옷의 다른 색이 그 값을 물려받는다.
    rr = rolarola_pass(rows, ocr, out)
    if rr:
        print(f"rolarola SIZE CHART: {dict(rr)}")
    # 사람이 직접 옮겨 적은 값. 기계가 못 읽는 자리(사이즈가이드 탭 그림 등)를 사람이 메운
    # 것이라 무엇보다 앞선다. 형제 물려주기보다 먼저 넣어야 같은 옷의 다른 색도 함께 산다.
    _cat_of = {r["source_url"]: r.get("category_code") for r in rows.values()}
    man_gap = 0
    manual_brands: dict[str, str] = {}
    manual = load_manual(manual_brands)
    axis_fix, wrong_all = manual_axis_fixes(), load_wrong(catalog)
    _slug_of = {r["source_url"]: r["brand_slug"] for r in rows.values()}
    for u, ent in manual.items():
        # 「브랜드」 칸은 사람이 적은 글자다(「AVA MOLLI」 · 「로라로라」 · 「노이스」 — 2026-10-27 수기 1,000여 줄) — 상품 표의 slug 를 쓴다
        if u in _slug_of:
            ent["brand_slug"] = _slug_of[u]
        if u in out and out[u].get("source") != "manual":
            print(f"   손으로 적은 값이 {out[u]['source']} 값을 덮는다 — {u}")
            merged = merge_manual_size(ent, out[u], _cat_of.get(u), u in axis_fix and u not in wrong_all)
            man_gap += merged is not ent
            ent = merged
        out[u] = ent
        src["manual"] += 1
    if man_gap:
        print(f"사람 값에 빠진 칸을 기계 표에서 붙임 {man_gap}벌")
    _slug = {r["source_url"]: r["brand_slug"] for r in rows.values()}
    llm_new = llm_named = llm_full = 0
    for u, ent in load_llm().items():
        if u not in _slug:
            continue
        cur = out.get(u)
        if not cur or not cur.get("sizes"):
            out[u] = {"brand_slug": _slug[u], "source": "llm", "size_names": ent["size_names"], "sizes": ent["sizes"]}
            llm_new += 1
        elif cur.get("source") != "manual" and not cur.get("size_names"):
            same = [k for k in ent["sizes"] if k in cur["sizes"]]
            if same and all(len(cur["sizes"][k]) == len(ent["size_names"])
                            and all(a is None or abs(a - b) <= 1 for a, b in zip(cur["sizes"][k], ent["sizes"][k])) for k in same):
                cur["size_names"] = ent["size_names"]
                llm_named += 1
            elif ent["conf"] == "high" and (t := _llm_table(cur, ent)):
                # 이름 없고 줄이 빠진 표(노이어 하이넥 자켓 — OCR 이 48 줄을 빼고 두 줄만 읽었다) → 그림을 다시 읽은 표로
                out[u] = {"brand_slug": _slug[u], "source": "llm", **t}
                llm_full += 1
        elif cur.get("source") != "manual" and ent["conf"] == "high":
            depth = max(len(v) for v in cur["sizes"].values())
            if len(ent["size_names"]) > depth and (t := _llm_table(cur, ent)):
                # 이름은 있는데 사이즈가 빠진 표(옵션 S · M · L · XL 인데 표는 S · M · L) → 다 읽은 표로
                out[u] = {"brand_slug": _slug[u], "source": "llm", **t}
                llm_full += 1
    src["llm"] += llm_new
    if llm_new or llm_named or llm_full:
        print(f"LLM 표: 새로 {llm_new}벌 · 이름 {llm_named}벌 · 빠진 줄 채워 바꿈 {llm_full}벌")
    wrong = wrong_all - set(manual)
    for u in wrong:
        if out.pop(u, None) is not None:
            src["wrong_cleared"] += 1

    lent = lend_sibling_sizes(rows.values(), out, wrong, full_opts)
    if lent:
        print(f"색만 다른 형제에게서 물려받은 사이즈 {lent}벌")

    gone = drop_impossible(out, {r["source_url"]: r for r in rows.values()})
    if gone:
        print(f"품목에 견줘 있을 수 없는 값 {gone}칸을 비웠다")
    fixed = clean_names(out)
    named = names_from_options(out, {r["source_url"]: r for r in rows.values()})
    if named:
        print(f"매장 옵션에서 사이즈 이름을 채운 상품 {named}벌")
    half = halve_unit_outliers(out, {r["source_url"]: r for r in rows.values()}, flat_values)
    if half:
        print("같은 라인에 절반 값이 있어 둘레를 단면으로 접음: "
              + " · ".join(f"{k} {v}" for k, v in sorted(half.items())))
    if _BAD_LINES:
        print("** 창고에 읽히지 않는 줄이 있다 — 그 줄만 건너뛰었다: "
              + " · ".join(f"{k} {v}줄" for k, v in sorted(_BAD_LINES.items())))
    pieces, colors = drop_piece_tables(out)
    if pieces:
        print(f"칸 이름이 옷 이름인 표(세트·팩) {pieces}벌을 뺐다 — 사이즈가 아니다")
    if colors:
        print(f"칸 이름이 색 이름인 표 {colors}벌을 뺐다 — 사이즈가 아니다")
    lad = fix_name_ladder(out)
    if lad:
        print("차례가 깨진 사이즈 이름 고침: " + " · ".join(f"{k} {v}" for k, v in sorted(lad.items())))
    rev = drop_reversed_labels(out)
    if rev:
        print("사이즈 커지는데 값 줄어드는 라벨 뺌: " + " · ".join(f"{k} {v}" for k, v in sorted(rev.items())))
    twin = collapse_twin_columns(out, {r["source_url"]: r for r in rows.values()})
    if twin:
        print(f"옵션 하나뿐인데 같은 값 두 칸으로 선 표를 한 칸으로 {twin}벌")
    # 표를 정리하고 나면 칸 수가 바뀐다. 옵션 이름 붙이기를 한 번 더 돌린다 — 첫 판에서는
    # 「옵션 2개 vs 표 4칸」이라 지나쳤던 상품이, 어긋난 라벨이 빠진 뒤에는 딱 맞는다
    # (2026-09-12: 옵션과 칸 수가 맞는데도 이름이 없던 상품들의 원인이 이 차례였다).
    again = names_from_options(out, {r["source_url"]: r for r in rows.values()})
    if again:
        print(f"표를 정리한 뒤 옵션에서 이름을 더 채운 상품 {again}벌")
    rep = repair_names(out, {r["source_url"]: r for r in rows.values()})
    if rep:
        print("읽다 만 사이즈 이름: " + " · ".join(f"{k} {v}" for k, v in sorted(rep.items())))
    trimmed = trim_unsold_sizes(out, {r["source_url"]: r for r in rows.values()}, full_opts)
    if trimmed:
        print(f"매장이 팔지 않는 사이즈 칸을 뺀 표 {sum(trimmed.values())}벌: {dict(trimmed.most_common(15))}")
    model_b = blank_bottom_model(out, {r["source_url"]: r for r in rows.values()})
    if model_b:
        print(f"하의에 선 모델 몸 치수(가슴 …)를 비운 표 {sum(model_b.values())}벌: {dict(model_b.most_common(15))}")
    if fixed:
        print("사이즈 이름 정리: " + " · ".join(f"{k} {v}" for k, v in sorted(fixed.items())))
    # 모자는 옷 표를 다 정리한 **뒤에** 따로 넣는다 — 옷 표 정리(칸 수 맞추기 · 뒤집힌 라벨 빼기 …)는 옷 칸을 전제로 한다.
    heads = 0
    for u, (slug, text, opts) in head_todo.items():
        if u in out and out[u].get("source") == "manual":
            continue
        ph = parse_head(text)
        if not ph:
            continue
        hs, hr = ph
        n = len(next(iter(list(hs.values()) + list(hr.values()))))
        olist = [o.strip() for o in opts.split("|") if o.strip()]
        names = olist if n > 1 and len(olist) == n else None
        out[u] = {"brand_slug": slug, "source": "html", "axis": "head", "size_names": names, "sizes": hs,
                  **({"ranges": hr} if hr else {})}
        heads += 1
    if heads:
        print(f"모자 실측(머리둘레 · 깊이 · 챙길이) {heads}벌")
    dimensions = add_dimensions(out, dimension_todo)
    if dimensions:
        print(f"잡화 실측(원문 축 · 행) {dimensions}벌")
    for u in wrong:             # 뒤 갈래가 다시 채웠어도 지운다
        out.pop(u, None)
    ug = unit_guard(out, flat_values)
    if ug:
        print(f"단면 · 둘레 섞임을 맞춘 표 {ug.pop('표', 0)}벌: {dict(ug.most_common())}")
    rg = sleeve_from_neck(out, {r["source_url"]: r for r in rows.values()})
    if rg:
        print(f"반팔 소매길이를 화장으로 본 표 {rg}벌")
    # 형제 표까지 다 정리한 뒤 견준다. 이전 주소의 수기는 다른 상품에 물려주지 않는다.
    review = apply_manual_size_aliases(out, catalog, _by_url, manual, manual_brands, axis_fix, wrong_all)
    # 기존 표와 형제 물려주기까지 끝낸 뒤, 표가 없는 옷에만 단위가 따로 선 표를 보탠다.
    excluded_urls, excluded_products = manual_size_exclusions()
    for k, text in ocr.items():
        r = rows.get(k)
        if not r or r.get("category") not in GARMENT_LABELS or k in excluded_products:
            continue
        u = r["source_url"]
        if u in wrong or u in excluded_urls:
            continue
        if u in out:
            e = out[u]
            if e.get("source") == "ocr" and not e.get("size_names"):
                lengths = e.get("sizes", {}).get("총장") or []
                options = full_opts.get(u) or (r.get("options") or "").split("|")
                names = ocr_length_names(text, lengths, options)
                if not names and k[0] == "lekim":
                    names = lekim_size_names(text, e["sizes"], options)
                if names:
                    e["size_names"] = names
            continue
        options = _size_option_names(full_opts.get(u) or (r.get("options") or "").split("|"))
        got = parse_ocr_cm_table(text, options)
        if got and not _cc_part.table_category_conflict(got[1], r.get("category_code"), r.get("name")):
            names, sizes = got
            entry = {"brand_slug": k[0], "source": "ocr", "size_names": names, "sizes": sizes}
            drop_impossible({u: entry}, _by_url)
            if len(entry["sizes"]) >= 2:
                out[u] = entry
                src["ocr"] += 1
    for u, (k, entry) in verified.items():
        if u not in wrong_all and u not in excluded_urls and k not in excluded_products:
            current = out.get(u)
            options = full_opts.get(u) or _by_url[u]["options"].split("|")
            options = [_ocr_option_key(n) for n in _size_option_names(options)]
            widened = _merge_size_rows(current, entry, options) if current else None
            out[u] = widened if widened is not current else _merge_verified_table(current, entry)
    for (brand, no), row in rows.items():
        if brand not in {"steady-everywear", "andersson-bell", "diafvine"}:
            continue
        u = row["source_url"]
        if u in out and u not in wrong_all and u not in excluded_urls and (brand, no) not in excluded_products:
            options = full_opts.get(u) or row["options"].split("|")
            keys = [_ocr_option_key(n) for n in _size_option_names(options)]
            text = ocr.get((brand, no), "")
            if brand == "steady-everywear":
                out[u] = _steady_size_rows(out[u], text, keys)
            else:
                out[u] = _named_ocr_size_rows(out[u], brand, text, keys)
    # 깨진 숫자의 자리는 다른 보관 판독에 온전한 행이 있을 때만 보탠다.
    from tag_items import load_paddle
    paddle = load_paddle() if any(k[0] == "easy-no-easy" for k in rows) else {}
    unclear_ocr_sizes = set()
    for k, text in ocr.items():
        r = rows.get(k)
        if not r or k[0] not in _OCR_OPTION_BRANDS or r.get("category") not in GARMENT_LABELS:
            continue
        u = r["source_url"]
        if u in wrong_all or u in excluded_urls or k in excluded_products:
            continue
        texts = [text]
        if k[0] == "easy-no-easy" and u in paddle:
            texts.append(paddle[u])
        options = full_opts.get(u) or (r.get("options") or "").split("|")
        got = _extend_ocr_options(out.get(u), r, texts, options)
        if got is not out.get(u) and got:
            out[u] = got
            if "?" in got["size_names"]:
                unclear_ocr_sizes.add(u)
    for u, e in out.items():
        r = _by_url.get(u)
        if (not r or r.get("category") not in GARMENT_LABELS or u in wrong_all or u in excluded_urls
                or e.get("source") not in {"html", "ocr"} or not e.get("sizes")
                or e.get("size_names") or e.get("girth") or e.get("ranges") or e.get("size_parts")):
            continue
        k = r["brand_slug"], r["product_no"]
        if k in excluded_products:
            continue
        options = full_opts.get(u) or (r.get("options") or "").split("|")
        names = (matching_ocr_size_header(ocr.get(k, ""), e["sizes"], options)
                 if e["source"] == "ocr" else explicit_single_size_name(e, options, single_html_tables.get(u, {})))
        if names:
            e["size_names"] = names
    if members:
        review += restore_fold_sizes(out, catalog, _by_url, members, folded_tables, manual, manual_brands,
                                     axis_fix, wrong_all | refused_fold_sizes, full_opts, ocr)
    with (DATA / "size_manual_url_review.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["브랜드", "상품번호", "상품명", "이전 링크", "링크", "왜"])
        writer.writerows(review)
    if review:
        print(f"이전 주소 실측 검수 {len(review)}벌 → size_manual_url_review.csv")
    sk = add_size_keys(out, _by_url, full_opts, match_texts)
    for u in unclear_ocr_sizes:
        # 표의 한 칸은 읽혀도 이름이 깨졌다. 옵션 순서로 그 칸 이름을 정하지 않는다.
        entry = out[u]
        sk[entry["size_match"]] -= 1
        entry["size_keys"] = [name if name != "?" else None for name in entry["size_names"]]
        entry["size_match"] = "모름"
        sk["모름"] += 1
    for k, row in rows.items():
        u = row["source_url"]
        if (u in out and out[u].get("source") == "ocr" and k in stock_options and k in ocr
                and row.get("category") in GARMENT_LABELS
                and u not in unclear_ocr_sizes and u not in wrong_all
                and u not in excluded_urls and k not in excluded_products):
            old = out[u]
            buyable = _exact_buyable_options(*stock_options[k])
            filled = _fill_exact_ocr(old, row, ocr[k], (row.get("options") or "").split("|"), buyable=buyable)
            if filled != old:
                sk[old.get("size_match", "모름")] -= 1
                out[u] = filled
                sk.update(add_size_keys({u: filled}, _by_url, full_opts, match_texts))
    if sk:
        print(f"사이즈 견줄 말(size_keys): {dict(sk)}")
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
    write_stats(len(rows), len(out), sk)
    coverage = len(out) / len(rows) if rows else 0
    print(f"사이즈 있는 상품 {len(out)} / {len(rows)} ({coverage:.0%}) — html {src['html']} · ocr {src['ocr']} → {OUT}")
    lab = Counter(c for e in out.values() for c in e["sizes"])
    print("정식 라벨 분포:", dict(lab.most_common()))
    suspect = sorted(((d, k, c, ok) for (k, c), (ok, d) in _COL_DROP.items()
                      if d >= 20 and d > ok * 2), reverse=True)
    if suspect:
        print("\n** 별칭이 의심스러운 칸 — 값의 절반 넘게가 라벨의 상식 범위 밖이다:")
        for d, k, c, ok in suspect[:15]:
            print(f"   버림 {d:5} · 살림 {ok:5}  {k!r} → {c}")
        print("   (한 열이 통째로 범위를 벗어나면 값이 아니라 이름이 틀린 것이다 — size_labels.json 을 볼 것)")
    if args.report:
        print("\n브랜드별 (전체 / html / ocr):")
        for b in sorted(per_brand_tot, key=lambda b: -(per_brand_ocr[b])):
            print(f"  {b:20s} {per_brand_tot[b]:5d} {per_brand_html[b]:5d} {per_brand_ocr[b]:5d}")


if __name__ == "__main__":
    main()
