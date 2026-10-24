"""사람 고침(manual_items.csv)을 색만 다른 형제에게 퍼뜨린다.

왜: 고침은 (브랜드, 상품번호) 한 줄에만 붙는다. 같은 옷의 다른 색 · 나중에 들어온 새 색은 그대로라 형제끼리 분류가 갈렸다
(2026-12-08 형제 점검 — 충돌 1,001묶음 중 154묶음이 「manual_items 가 형제 일부에만 붙음」, 그때 594줄을 손으로 넣었다).

형제 = 같은 브랜드 + 같은 열쇠 + 같은 정가.
  열쇠: 양끝 안내 표지를 떼고 build_styles.split_color 로 색 꼬리를 뗀 이름을 norm 한 것 —
        성별, 라인, 샘플 표지는 열쇠에 남긴다. 리퍼브 색상판의 품목 전파는 기존처럼 허용한다.
        분류에는 쓰지 않고 묶는 데만 쓴다.
  정가: price_pair 의 정가. 값을 모르는 행(0)은 묶지 않는다. 이름만 같고 값이 다른 것은 다른 판(재출시 · B품 · 소재가 다른 판)일 수 있다 —
        수동 줄이 둘 다 있는 형제 쌍을 대 보니 정가가 같으면 93%, 다르면 67%만 값이 같았다(2026-12-08).
  묶지 않는 이름: 열쇠가 너무 짧은 것(한 낱말 4자 미만), 떼어 낸 꼬리에 「_」가 남은 것(saintpain 「SP_TARTAN_CHECK_MUFFLER BLACK」은
        열쇠가 「sp」가 되어 머플러 · 패딩 · 후드집업이 한 묶음이 된다), 꼬리에 데님 낱말이 있는 쪽과 없는 쪽(eastlogue 「… PANTS / BLACK DENIM」은
        소재가 다른 판이라 데님팬츠가 맞다 — 보고서 원인 F).

원칙(사람 지시 2026-12-08):
  1. 그 상품에 직접 적힌 줄이 늘 이긴다 — 줄이 있는 상품에는 아무것도 퍼뜨리지 않는다(칸이 비어 있어도).
  2. 형제의 수동 값이 서로 다르면 퍼뜨리지 않고 목록에 남긴다. 분류가 갈리면 통째로, 품목만 갈리면 품목은 두고 분류만 퍼뜨린다
     (사람이 손으로 넣을 때도 그렇게 했다 — 보고서 4절 「품목이 수동 형제끼리 갈리는 18행은 큰 분류만 채우고 품목은 비웠어요」).
  3. 퍼뜨린 값은 어느 줄에서 왔는지 남긴다 — data/manual_items_spread.csv(받은 상품마다 준 상품번호),
     갈린 묶음은 data/manual_items_conflicts.csv. 둘 다 build-csv 가 매번 새로 쓰는 생성물이다(손으로 고치지 않는다).

퍼뜨린 값은 build_csv 안에서 수동 줄과 똑같은 길을 탄다(뒤따르는 품목 규칙을 막고 갈래 라벨 · 성별 판정에 같이 들어간다).
  · 받는 상품 자신의 사진 판정(qa)보다도 앞선다 — 수동 줄이 그렇듯이. 실제 상품표(2026-12-08 판)와 대 보니 받는 680벌 중 484벌은
    이미 같은 값이었고(사진 판정을 먼저 받은 쪽으로 보인다 — 판정 원본이 없어 추정), 품목이 서로 다른 값으로 갈린 것은 0벌이었다.
  · 준 줄이 틀렸으면 틀린 값도 같이 퍼진다(ader-error 「Product. 59」 니트 가디건에 「니트」). 그때는 준 줄을 고친다 — 형제가 따라온다.
  · 분류만 적고 품목을 비운 줄은 분류만 퍼진다. 품목은 이름 규칙이 그대로 정한다(lookast 「스트랩 샌달」 shoes/가방끈 — 준 줄도 같은 값이다).
끄려면 환경변수 MANUAL_ITEMS_SPREAD=0.
"""
from __future__ import annotations

import csv
import re
from collections import defaultdict
from pathlib import Path

from name_tokens import BRACKET, GENDER, NOISE, strip_noise, token_class, token_text

# 꼬리 끝의 품번(「BLACK_UDPA6B230BK」)은 색 꼬리의 일부로 본다 — 그것을 떼고도 「_」가 남으면 이름 토막이 꼬리로 떨어진 것이다.
_TAIL_CODE = re.compile(r"[_-](?=[A-Za-z0-9-]*\d)[A-Za-z0-9-]{2,20}\s*$")
_ITEM_CONDITION = frozenset({"리퍼브", "리퍼비시", "refurb", "refurb sale", "b품", "b-grade", "b grade"})
_DENIM = re.compile(r"(?i)denim|jean|indigo|데님|인디고|진청|중청|연청|흑청|생지")

SPREAD_FIELDS = ["브랜드", "상품번호", "분류", "품목", "왜", "준_상품번호", "이름", "정가"]
CONFLICT_FIELDS = ["브랜드", "열쇠", "정가", "갈린_칸", "큰_품목", "수동_줄", "막힌_상품번호", "퍼뜨린_분류"]


def _big_item(items: list[str]) -> str:
    """갈린 품목이 품목 계층(item_hier)의 한 큰 품목 안이면 그 이름 — 「티셔츠 · 반팔」처럼 뭉뚱그린 값과 세부 값이 갈린 것을
    「토트백 · 미니백」 같은 진짜 갈림과 구별해 사람이 먼저 볼 것을 고르게 한다. 옷이 아니거나 큰 품목이 다르면 빈 글자."""
    from item_hier import HIER
    big = {x: grp for _, grp, base, subs in HIER for x in ([base] if base else []) + subs}
    got = {big.get(x) for x in items}
    return got.pop() if len(got) == 1 and None not in got else ""


def _split_prefix(name: str) -> tuple[str, str]:
    n = name or ""
    gender = set()
    while (m := BRACKET.match(n.lstrip())):
        n = n.lstrip()
        tag = token_text(m[0][1:-1])
        kind = token_class(tag)
        if kind == "gender":
            gender.add(GENDER[tag])
        elif kind not in NOISE and tag not in _ITEM_CONDITION:
            break
        n = n[m.end():].lstrip()
    return n, "/".join(sorted(gender))


def sibling_key(name: str) -> str:
    """색 형제를 묶는 열쇠. 묶으면 안 되는 이름은 빈 글자를 돌려준다."""
    import build_styles as bs      # build_styles 가 crawl_cafe24 를 들여오므로 여기서 늦게 들여온다
    name, gender = _split_prefix(strip_noise(name))
    base, label, _ = bs.split_color(name)
    key = bs.norm(base)
    if "_" in _TAIL_CODE.sub("", label):
        return ""
    if len(key.split()) < 2 and len(key) < 4:
        return ""
    # 색 꼬리에 크기·성별 표지가 함께 잘렸으면 열쇠에 되돌린다.
    marks = "".join(f"\t{kind}:{text}" for kind, text in sorted(bs._identity_marks(label)))
    return key + ("\tdenim" if _DENIM.search(label) else "") + ("\t" + gender if gender else "") + marks


def spread(slug: str, products, manual: dict, rename: dict | None = None) -> tuple[dict, list[dict], list[dict]]:
    """한 매장의 상품에 수동 줄을 퍼뜨린다.

    products: (상품번호, 이름, 정가) 들. manual: load_manual_items() 의 {(브랜드, 상품번호): {"분류", "품목"}}.
    rename: 품목의 옛 이름 → 지금 이름(SUBTYPE_RENAME) — 「재킷」과 「자켓」을 갈린 값으로 세지 않으려고.
    돌려주는 것: (받는 상품 {(브랜드, 상품번호): {"분류", "품목", "from": [준 상품번호…]}}, 퍼뜨린 줄 목록, 갈린 묶음 목록).
    manual 은 바꾸지 않는다.
    """
    rename = rename or {}
    groups: dict[tuple[str, int], list[tuple[str, str]]] = defaultdict(list)
    for no, name, price in products:
        no = str(no)
        try:
            price = int(price or 0)
        except (TypeError, ValueError):
            price = 0
        if price <= 0:
            continue
        key = sibling_key(name or "")
        if key:
            groups[(key, price)].append((no, name or ""))
    extra: dict[tuple[str, str], dict] = {}
    spread_rows: list[dict] = []
    conflicts: list[dict] = []

    def _order(no: str):
        return (0, int(no), "") if no.isdigit() else (1, 0, no)

    for (key, price), members in sorted(groups.items()):
        if len(members) < 2:
            continue
        donors = sorted((no for no, _ in members if (slug, no) in manual), key=_order)
        takers = sorted(((no, name) for no, name in members if (slug, no) not in manual), key=lambda x: _order(x[0]))
        if not donors:
            continue
        cats = sorted({manual[(slug, no)].get("분류") or "" for no in donors} - {""})
        items = sorted({rename.get(v, v) for v in (manual[(slug, no)].get("품목") or "" for no in donors)} - {""})
        cat = cats[0] if len(cats) == 1 else ""
        item = items[0] if len(items) == 1 and len(cats) <= 1 else ""
        split = "분류" if len(cats) > 1 else "품목" if len(items) > 1 else ""
        if split:
            conflicts.append({
                "브랜드": slug, "열쇠": key.replace("\t", " + "), "정가": price, "갈린_칸": split,
                "큰_품목": _big_item(items) if split == "품목" else "",
                "수동_줄": " | ".join(f"{no}={manual[(slug, no)].get('분류') or ''}/{manual[(slug, no)].get('품목') or ''}"
                                     for no in donors),
                "막힌_상품번호": " ".join(no for no, _ in takers),
                "퍼뜨린_분류": cat if takers else ""})
        if not takers or not (cat or item):
            continue
        # 준 줄 — 퍼뜨린 칸에 값을 댄 수동 줄만 적는다
        gave = [no for no in donors
                if (cat and manual[(slug, no)].get("분류") == cat)
                or (item and rename.get(manual[(slug, no)].get("품목") or "", manual[(slug, no)].get("품목") or "") == item)]
        for no, name in takers:
            extra[(slug, no)] = {"분류": cat, "품목": item, "from": gave}
            spread_rows.append({"브랜드": slug, "상품번호": no, "분류": cat, "품목": item,
                                "왜": f"형제 전파 ← {slug} {' · '.join(gave)}" + (" (품목은 형제끼리 갈려 분류만)" if split else ""),
                                "준_상품번호": " ".join(gave), "이름": name, "정가": price})
    return extra, spread_rows, conflicts


def write_reports(data_dir: Path, spread_rows: list[dict], conflicts: list[dict]) -> None:
    """퍼뜨린 줄 · 갈린 묶음을 곁 파일로 쓴다 — 상품표 칸은 늘리지 않는다(앱 적재가 칸 수에 묶여 있다)."""
    for name, fields, rows in (("manual_items_spread.csv", SPREAD_FIELDS, spread_rows),
                               ("manual_items_conflicts.csv", CONFLICT_FIELDS, conflicts)):
        with (data_dir / name).open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
