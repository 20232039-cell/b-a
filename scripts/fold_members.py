"""최종 접기에서 같은 상품으로 확인된 이전 주소만 잇는다."""
from __future__ import annotations

import json
from collections import defaultdict


FILE = "fold_members.json"


def load_fold_members(data, rows):
    try:
        saved = json.loads((data / FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    active = {r["source_url"]: (r["brand_slug"], str(r["product_no"])) for r in rows}
    numbers = set(active.values())
    out = {}
    for url, group in saved.items():
        if url not in active:
            continue
        brand, no = active[url]
        olds = [old for old in group if old["brand_slug"] == brand and old["survivor_no"] == no
                and (old["source_url"] not in active or old["source_url"] == url)
                and (brand, old["product_no"]) not in numbers]
        if olds:
            out[url] = olds
    return out


def member_keys(row, members):
    url = row["source_url"]
    return ((row["brand_slug"], old["product_no"]) for old in members.get(url, ()))


def select(values, current, former, report):
    """현재 기록을 먼저 쓰고, 이전 기록만 여럿 갈리면 비운다."""
    found = [(key, values[key]) for key in dict.fromkeys(former) if key in values]
    if not found:
        return None
    own = current in values
    key, chosen = (current, values[current]) if own else found[0]
    if any(value != chosen for _, value in found):
        report(current, [key, *(old for old, _ in found if old != key)])
        if not own:
            return None
    return key


def number_overrides(values, rows, members, label, report=print):
    out = {}
    for r in rows:
        key = (r["brand_slug"], str(r["product_no"]))
        chosen = select(values, key, member_keys(r, members),
                        lambda current, keys: report(f"{label} 접기 수기 충돌: {current} {keys}"))
        if chosen is not None and chosen != key:
            out[key] = values[chosen]
    return out


def url_keys(rows, members, exact, brands):
    """접힌 행의 현재 링크와 같은 번호로 검증된 이전 링크를 함께 찾는다."""
    from crawl_cafe24 import manual_url_aliases

    if not members:
        return {}
    donors = [old for group in members.values() for old in group]
    alt = {new: old for old, new in manual_url_aliases([*rows, *donors], brands).items()}
    found = defaultdict(list)
    for u, group in members.items():
        for old in group:
            old_u = old["source_url"]
            if old_u == u:
                continue
            if old_u in exact:
                found[u].append(old_u)
            elif old_u in alt and alt[old_u] in exact:
                found[u].append(alt[old_u])
    return found


def matching_ocr_images(crawl, pairs):
    """이전 판독의 글이 나온 그림을 현재 주소에도 모두 싣는 쌍만 찾는다."""
    by_brand = defaultdict(list)
    for current, former in pairs:
        by_brand[current[0]].append((current[1], former[1]))
    matched = set()
    for brand, group in by_brand.items():
        current_nos = {current for current, _ in group}
        former_nos = {former for _, former in group}
        attached = defaultdict(set)
        read = {}
        for folder, fields in (("", ("detail_images", "gallery")),
                               ("browser", ("size_images",)), ("sizeguide", ("size_images",)),
                               ("pagesize", ("size_images",)), ("ocr", ("images",))):
            path = crawl / folder / f"{brand}.jsonl"
            if not path.exists():
                continue
            latest = {}
            with path.open(encoding="utf-8") as records:
                for line in records:
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue
                    number = str(record.get("product_no"))
                    if number in (former_nos if folder == "ocr" else current_nos):
                        latest[number] = record
            for number, record in latest.items():
                if folder == "ocr":
                    read[number] = {i.get("url") for i in record.get("images") or []
                                    if isinstance(i, dict) and i.get("chars")}
                else:
                    attached[number].update(u for field in fields for u in record.get(field) or []
                                            if isinstance(u, str) and u)
        matched.update(((brand, current), (brand, former)) for current, former in group
                       if read.get(former) and read[former] <= attached[current])
    return matched
