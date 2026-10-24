"""매장별 저장 소재표의 경계를 보존해 혼용률을 읽는다."""

import re

import product_desc as pd


BRANDS = {"odlyworkshop", "moonsun-archive", "plac", "lookast",
          "mardi-mercredi", "mohan", "grove", "ronron", "known-better", "till-i-die"}

_PART = (r"contrast lining|소매 안감|후드 안감|pocket fabric|layered fabric|outer fabric|inner fabric|"
         r"outer shell|out[ -]?shell|shell|lining|contrast|3m thinsulate|fill(?:ing)?|"
         r"body|rib|rip|linning|lilning|down ?bag|part|top|skirt|상의|스커트|fabric(?= *[1-9])|겉감|안감|배색|충전재|주머니감|포켓감|시보리|원단|겉|속")
_LABEL = re.compile(
    rf"(?<![A-Za-z가-힣])(?P<part>{_PART})(?:[ \t]+(?P<ko>겉감|안감|배색|충전재|주머니감))?"
    r"(?:[ \t]*#?[ \t]*(?P<no>[1-9]))?"
    r"(?:[ \t]*\((?P<note>겉감|안감|배색|#2!|2tZ#)\))?[ \t]*[:：_]", re.I)
_PARTS = {"겉": "겉감", "속": "안감", "out shell": "겉감", "out-shell": "겉감",
          "pocket fabric": "포켓감", "rip": "시보리", "lilning": "안감", "3m thinsulate": "충전재",
          "contrast lining": "안감", "downbag": "안감(다운백)", "down bag": "안감(다운백)",
          "part": "부분", "상의": "상의", "스커트": "스커트", "소매 안감": "소매 안감", "후드 안감": "후드 안감"}
_CELL = re.compile(r"([A-Za-z가-힣]+(?:[ \t\n-]+[A-Za-z가-힣]+)*?)[ \t\n:：]*"
                   r"([0-9]{1,3}(?:\.[0-9]{1,2})?)[ \t\n]*%")
_DIVIDER = r"[\s,./:|+·-]*"
_MODIFIERS = pd._MIX_MOD - {"grey", "gray", "white"}
_FIBRES = {"span": "스판덱스", "poly": "폴리에스터", "hicash-nylon": "나일론",
           "re-polyester": "폴리에스터", "dehair angora": "앙고라", "acrylics": "아크릴",
           "cashlike nylon": "나일론", "high soft poly": "폴리에스터",
           "terylene": "폴리에스터", "metalic": "메탈섬유", "raccoon": "라쿤"}


def _rows(body, ocr=False, numbered=False):
    """남는 글자 없이 읽으며 비율은 정수로 검산한다."""
    groups, vals, total, pos = [], {}, 0, 0
    for cell in _CELL.finditer(body):
        if not re.fullmatch(_DIVIDER, body[pos:cell.start()]):
            return []
        label = cell[1].lower()
        words = re.findall(r"[A-Za-z가-힣]+", label)
        if "polyeter" in words:
            return []
        while len(words) > 1 and words[0] in _MODIFIERS:
            words.pop(0)
        fibre = _FIBRES.get(label) or _FIBRES.get(" ".join(words)) or pd._mix_exact_fiber(words)
        if not fibre and ocr:
            fibre = pd._ocr_cell_fiber(words)
        integer, _, fraction = cell[2].partition(".")
        amount = int(integer) * 100 + int(fraction.ljust(2, "0"))
        if not fibre or not 0 < amount <= 10000:
            return []
        if fibre == "스판덱스" and amount >= 5000:
            fibre = "폴리우레탄"
        vals[fibre] = vals.get(fibre, 0) + amount
        total += amount
        pos = cell.end()
        if total == 10000:
            groups.append([[f, n // 100 if n % 100 == 0 else n / 100] for f, n in vals.items()])
            vals, total = {}, 0
    if total or not re.fullmatch(_DIVIDER, body[pos:]) or not groups:
        return []
    if numbered and len(groups) > 1:
        return [{"p": f"원단 {i}", "v": group} for i, group in enumerate(groups, 1)]
    return [{"p": "", "v": groups[0]}] if len(groups) == 1 else []


def _parts(body, ocr=False):
    labels = list(_LABEL.finditer(body))
    if not labels:
        return _rows(body, ocr)
    head = body[:labels[0].start()]
    parts = {}
    if not re.fullmatch(_DIVIDER, head):
        main = _rows(head, ocr)
        if not main:
            return []
        parts[""] = main[0]["v"]
    for i, label in enumerate(labels):
        part = label["part"].lower()
        name = _PARTS.get(part) or pd._MIX_PART_CANON[part]
        if label["ko"] and pd._MIX_PART_CANON[label["ko"]] != name:
            return []
        if label["note"] in {"겉감", "안감", "배색"} and label["note"] != name:
            return []
        if label["note"] == "#2!" and name != "겉감" or label["note"] == "2tZ#" and name != "안감":
            return []
        if label["no"]:
            name += " " + label["no"]
        end = labels[i + 1].start() if i + 1 < len(labels) else len(body)
        vals = _rows(body[label.end():end], ocr)
        if not vals or name in parts:
            return []
        parts[name] = vals[0]["v"]
    groups = [{"p": p, "v": v} for p, v in parts.items()]
    return groups if pd.mix_has_main(groups) else []


def _between(text, start, end):
    return [m[1].strip() for m in re.finditer(start + r"(.+?)" + end, text, re.I | re.S)]


# 번역이 일대일인 색만 함께 본다. 밝기·채도가 다른 이름은 그대로 둔다.
_COLOR_TRANSLATION = dict(zip(
    "블랙 화이트 블루 네이비 그레이 차콜 베이지 브라운 아이보리 크림 올리브 핑크 그린 옐로우 레드 버건디".split(),
    "black white blue navy gray charcoal beige brown ivory cream olive pink green yellow red burgundy".split()))


def _colour_block(body, row, divider, separator):
    from crawl_cafe24 import COLOR_VOCAB

    colors = {x.casefold() for k, aliases in COLOR_VOCAB.items() for x in (k, *aliases)}
    choices = {}
    for block in re.split(divider, body.strip()):
        heads = []
        for match in re.finditer(separator, block):
            labels = [s.strip().casefold() for s in block[:match.start()].split(",")]
            if all(x in colors for x in labels):
                heads.append((match.end(), labels))
        if not heads:
            return []
        end, labels = heads[-1]
        part = _parts(block[end:])
        if not part or choices.keys() & set(labels) or len(set(labels)) != len(labels):
            return []
        choices.update(dict.fromkeys(labels, part))
    if len(choices) < 2:
        return []
    # 이름 끝의 색 또는 옵션 칸에 따로 적힌 색만 인정한다.
    name = (row.get("name") or "").strip().casefold()
    suffixes = {label for label in colors if re.search(
        rf"(?:^|[\s_/\[(]){re.escape(label)}[)\]]?$", name)}
    suffixes = {s for s in suffixes if not any(other.endswith(" " + s) for other in suffixes)}
    options = {part.strip().casefold() for part in re.split(r"[|/]", row.get("options") or "")}
    hits = {_COLOR_TRANSLATION.get(x, x) for x in suffixes | (options & colors)}
    matching = [parts for label, parts in choices.items() if _COLOR_TRANSLATION.get(label, label) in hits]
    return matching[0] if len(hits) == len(matching) == 1 else []



_BARE_OCR_BRANDS = {"known-better", "till-i-die"}
_BARE_PART = re.compile(
    r"(?im)(?:^|/)[ \t]*(?P<part>겉감|컬감|배색감?|립|안감(?:\((?:주머니|스웨이드)\))?|충전재)"
    r"(?:[ \t]*[-:：][ \t]*|[ \t]+)")
_BARE_PARTS = {"컬감": "겉감", "배색감": "배색", "립": "시보리",
               "안감(주머니)": "주머니감", "안감(스웨이드)": "안감"}
_BARE_CELL = re.compile(r"([A-Za-z]+(?:[ \t-]+[A-Za-z]+)*?)[ \t]+"
                        r"([1-9]\d{0,2}(?:\.\d{1,2})?)[ \t]*%?(?![\d.])")
_BARE_FIBRES = {"cash nylon": "nylon", "soft polyester": "polyester",
                "extrafine wool": "wool", "merino wool": "wool"}


def _bare_ocr_parts(block, slug):
    """소재란 안에서만 % 없는 셀을 읽는다. 부위별로 글 전체가 맞아야 한다."""
    if slug == "known-better":
        block = "겉감: " + block
    else:
        block = re.sub(r"^(?:#2!?|22|BZ\})[ \t]+", "겉감: ", block)
        block = re.sub(r"(?i)(\bPOLYESTER)[ \t]+1[ \t]+5(?=[ \t]*(?:/|$))", r"\1 15", block)
    # 같은 줄에 붙은 안감 이름은 앞 셀의 숫자가 닫힌 뒤에만 나눈다.
    block = re.sub(r"(?<=\d)[ \t]+(?=안감[ \t])", " / ", block)
    labels = list(_BARE_PART.finditer(block))
    chunks = [("", block[:labels[0].start()] if labels else block)]
    chunks += [(_BARE_PARTS.get(m["part"], m["part"]),
                block[m.end():labels[i + 1].start() if i + 1 < len(labels) else len(block)])
               for i, m in enumerate(labels)]
    out = {}
    for part, body in chunks:
        if not part and re.fullmatch(_DIVIDER, body):
            continue
        pos, cells = 0, []
        for m in _BARE_CELL.finditer(body):
            if not re.fullmatch(_DIVIDER, body[pos:m.start()]):
                return []
            fibre = " ".join(m[1].lower().split())
            fibre = _BARE_FIBRES.get(fibre, fibre)
            if fibre not in _FIBRES and not pd._mix_exact_fiber(fibre.split()):
                return []
            cells.append(f"{fibre} {m[2]}%")
            pos = m.end()
        if not re.fullmatch(_DIVIDER, body[pos:]) or not cells or part in out:
            return []
        groups = _rows(" ".join(cells))
        if not groups:
            return []
        out[part] = groups[0]["v"]
    if not ({"", "겉감"} & out.keys()):
        return []
    if "" in out and len(out) > 1:
        out = {"겉감" if part == "" else part: vals for part, vals in out.items()}
    return [{"p": part, "v": vals} for part, vals in out.items()]


def bare_ocr_recovery(slug, text):
    if slug == "known-better":
        blocks = _between(text, r"(?im:^Fabric[ \t]+(?:2@2|22t?|212\})[ \t]*-[ \t]*)",
                          r"(?=\n[ \t]*Wash[ \t]+Dry cleaning)")
    else:
        # DETAIL INFO 의 소재와 세탁 사이 한 줄이다. 일반 설명 속 숫자는 읽지 않는다.
        blocks = _between(text, r"(?im:^(?:DETAIL INFO|VE TAIL INFO)[ \t]*\n(?:[^\n]+\n){0,2}?"
                                r"[ \t]*(?:소재|소시|AA)[ \t]+)",
                          r"(?=\n[ \t]*(?:세탁|세타)[ \t]+DRY CLEANING)")
        blocks = [block for block in blocks if "\n" not in block]
    parsed = [(_bare_ocr_parts(block, slug), block) for block in blocks]
    if parsed and parsed[0][0] and all(agrees(parts, parsed[0][0]) and agrees(parsed[0][0], parts)
                                     for parts, _ in parsed):
        return parsed[0]
    return [], " / ".join(blocks)


def recover(slug, source, text, row):
    """소재표 하나와 그 원문을 돌려준다. 해당 표를 읽지 못했으면 원문만 남긴다."""
    text = re.sub(r"[\u00a0\u200b\ufeff]", " ", text).replace("％", "%")
    if slug in _BARE_OCR_BRANDS:
        return bare_ocr_recovery(slug, text) if source == "ocr" else ([], "")
    blocks = []
    numbered = False
    if source in {"desc", "dt", "browser"} or source == "pagesize" and slug in {"moonsun-archive", "plac", "grove"}:
        if slug == "odlyworkshop":
            blocks = _between(text, r"(?:^|\n)Materials[ \t]*\+[ \t]*", r"(?=\n|$)")
            numbered = bool(re.search(r"배색|레이어드|안감|두 가지 원단|메[쉬시]|레이스", text))
        elif slug == "moonsun-archive":
            blocks = _between(text, r"(?<!\w)Fabric\s+(?!Source\b)",
                              r"(?=\s+(?:Care Instructions|이 제품은|DRY CLEAN|HAND WASH|상품명)\b)")
        elif slug == "plac":
            blocks = _between(text, r"\bMaterial\s*&\s*Care\s+",
                              r"(?=\s+(?:COLOR\s*:|AREA OF MANUFACTURE\s*:|FABRIC SOURCE\s*:))")
        elif slug == "mohan":
            for prefix in _between(text, r"^", r"(?=\s*SIZE GUIDE\b)"):
                # 끝의 조성표만 본다. 앞 설명에 이미 비율이 있으면 일부만 읽지 않는다.
                boundary = list(re.finditer(r"\.\s+|\n", prefix))
                start = boundary[-1].end() if boundary else 0
                if "%" not in prefix[:start]:
                    blocks.append(prefix[start:])
        elif slug == "grove" and re.search(r"\bDetails\b", text, re.I):
            blocks = _between(text, r"\bFABRIC\s+(?:FABRIC\s+)?",
                              r"(?=\s+(?:SIZE\b|다운\s*중량|[-–]?\s*MADE IN\b|DRY CLEAN\b))")
    elif source == "pagesize" and slug == "lookast":
        blocks = _between(text, r"(?m:^[ \t]*▪[ \t]*Info[ \t]*\n)",
                          r"(?=\n[ \t]*▪[ \t]*Care\b)")
    elif source == "ocr":
        if slug == "lookast":
            blocks = _between(text, r"(?im:^[ \t]*[-*]?[ \t]*FABRIC[ \t]+)(?=SHELL\()",
                              r"(?=\n[ \t]*(?:[-*][ \t]*)?(?:DETAIL INFO\b|WASHING\b|CARE\b|SIZE\b|\[?드라이클리닝|제조[사자]|$)|$)")
        elif slug == "mardi-mercredi":
            blocks = _between(text, r"(?im:^[ \t]*Fabric[ \t]*\n)(?=[ \t]*OUTER FABRIC)",
                              r"(?=\n[ \t]*(?:Size\b|Care\b)|$)")
        elif slug == "ronron":
            blocks = _between(text, r"(?im:^[^\n\w]{0,12}(?:Fabric[ \t]+)?)(?=FABRIC[ \t]+1\s*:)",
                              r"(?=\n[^\n\w]{0,12}(?:Size|Model)\b|$)")
    elif source == "detail":
        blocks = [text]

    candidates = []
    for block in blocks:
        table = block
        if slug == "grove" and block.startswith(("-", "–")):
            parts = _colour_block(re.sub(r"^[-–]\s*", "", block), row, r"\s+[-–]\s+", r"\s+")
        elif slug == "grove" and re.search(r"[/]", block) and not _LABEL.match(block):
            parts = _colour_block(block, row, r"(?<=%)\s+(?=[A-Za-z, ]+\s*/)", r"\s*/\s*")
        elif slug == "plac" and re.search(r"^[A-Za-z, ]+\s*[-:]", block) and not _LABEL.match(block):
            parts = _colour_block(block, row, r"(?<=%)\s*(?:/\s*)?(?=[A-Za-z, ]+\s*[-:])",
                                  r"\s*(?:-|:)\s*")
        else:
            if slug in {"plac", "mohan"}:
                table = re.sub(r"(?i)\((TOP|SKIRT|상의|스커트)\)[ \t]*(?:[:：-][ \t]*)?", r"\1: ", table)
            if slug == "mardi-mercredi" and source == "ocr":
                # 같은 행에 정식 영문 섬유명이 남은 경우에만 깨진 병기를 걷는다.
                table = re.sub(r"(?i)\b(COTTON)[ \t]+(?:2E|3E|2)(?=[ \t]+\d{1,3}\s*%)", r"\1", table)
                table = re.sub(r"(?i)\b(WOOL)[ \t]+&(?=[ \t]+\d{1,3}\s*%)", r"\1", table)
                if re.search(r"(?i)OUTER FABRIC[ \t]+#[2-9][ \t]*:", table) and not re.search(
                        r"(?i)OUTER FABRIC[ \t]+#1[ \t]*:", table):
                    candidates.append(([], block))
                    continue
            if slug == "ronron" and source == "ocr":
                table = re.sub(r"(?m)(?<=\n)[ \t:|,.]+", "", table)
                # 표의 마지막 백분율 뒤에는 치수 제목이 깨져 들어오는 경우가 있다.
                # 글자가 망가진 중복 줄은 뒤에 번호 행이 있고 아는 섬유명이 없는 경우만 걷는다.
                table = re.sub(r"(?im)^.*(?:rPADRILC|FADRIL)[^\n]*\n"
                               r"(?=FABRIC[ \t]+[2-9]\s*:|[A-Z]+[ \t]*\d+\s*%)", "", table)
                last = table.rfind("%")
                if last >= 0 and "\n" in table[last:]:
                    tail = table[last + 1:]
                    if re.search(r"(?i)\bfabric\b|[0-9]\s*%", tail) or _LABEL.search(tail):
                        candidates.append(([], block))
                        continue
                    table = table[:last + 1]
                # 번호표 셋이 있는데 한 줄만 맞으면 나머지를 버리지 않는다.
                nums = [int(label["no"]) for label in _LABEL.finditer(table)
                        if label["part"].lower() == "fabric" and label["no"]]
                if nums != list(range(1, len(nums) + 1)) or len(nums) < 2:
                    candidates.append(([], block))
                    continue
            parts = _rows(table, numbered=numbered) if slug == "odlyworkshop" else _parts(table, source == "ocr")
        candidates.append((parts, block))
    if candidates and candidates[0][0] and all(c[0] == candidates[0][0] for c in candidates):
        return candidates[0]
    return [], " / ".join(blocks)


def detail_material(record):
    parts = record.get("material")
    if isinstance(parts, dict) and parts and all(isinstance(v, str) and "%" in v for v in parts.values()):
        return "\n".join(f"{p}: {v}" for p, v in parts.items())
    return ""


def agrees(candidate, complete, *, fragments=False):
    """다른 출처의 겉감과 안감은 값이 같아도 서로 바꿔 맞추지 않는다."""
    def by_part(groups):
        return {(pd._part_role(g["p"]), pd._mix_key([g])) for g in groups}

    if by_part(candidate) <= by_part(complete):
        return True
    if not fragments:
        return False
    # 같은 그림 글의 미완성 조각은 확인된 같은 부위의 섬유·함량 안에 있어야 한다.
    complete_parts = [(pd._part_role(g["p"]), {tuple(v) for v in g["v"]}) for g in complete]
    return all(any(pd._part_role(g["p"]) == role and {tuple(v) for v in g["v"]} <= values
                   for role, values in complete_parts) for g in candidate)
