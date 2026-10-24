"""상품명과 대표 사진으로 판매 중인 신발의 비교 목록을 만든다."""

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

import numpy as np

SHOE_TYPES = {k: re.compile(v, re.I) for k, v in {
    "스니커즈": r"스니커[즈스]|트레이너|운동화|러닝화|\b(?:sneakers?|trainers?|running shoes?)\b",
    "부츠": r"부츠|워커|\bboots?\b",
    "샌들": r"샌들|\bsandals?\b",
    "로퍼": r"로퍼|\bloafers?\b",
    "플랫": r"플랫(?!폼)|발레리나|\b(?:flats?|ballerinas?)\b",
    "메리제인": r"메리\s?제인|\bmary[ -]jane\b",
    "뮬": r"뮬|\bmules?\b",
    "더비": r"더비|\bderb(?:y|ies)\b",
    "슬리퍼": r"슬리퍼|\b(?:slippers?|slides?)\b",
    "펌프스": r"펌프스|스틸레토|\b(?:pumps?|stilettos?|heels)\b",
    "쪼리": r"쪼리|플립플롭|\bflip(?:[ -]?flops?)?\b",
}.items()}
BOOT_LENGTHS = {k: re.compile(v, re.I) for k, v in {
    "긴목": r"롱부츠|니하이|\b(?:long|knee[ -]?high|thigh[ -]?high)\b",
    "발목": r"앵클|첼시|\b(?:ankle|chelsea)\b",
}.items()}
MATERIALS = {k: re.compile(v, re.I) for k, v in {
    "인조가죽": r"인조가죽|합성가죽|합성피혁|에코레더|페이크레더|비건레더|(?:vegan|faux|synthetic|pu) leather",
    "스웨이드": r"스웨이드|세무|suede",
    "가죽": r"가죽|레더|레자|피혁|램스킨|카우하이드|leather|(?:lamb|calf)skin",
    "면": r"코튼|(?<![가-힣])면(?![가-힣])|캔버스|cotton|canvas",
    "나일론": r"나일론|nylon",
    "폴리에스터": r"폴리에스[터테]르?|polyester",
    "울": r"양모|울|wool",
    "실크": r"실크|견직|silk",
    "은": r"은\s?92\.5|스털링|925|sterling",
    "스틸": r"스틸|써지컬|stainless|surgical",
    "황동": r"황동|브라스|신주|brass",
    "데님": r"데님|denim",
}.items()}
MIN_SIMILAR = 5  # 대체 목록의 앞 다섯 자리를 짧은 목록이 가리지 않게 한다.
KEEP = 12
MIN_PHOTO = .72
MAX_PRICE_RATIO = 3


def item_kind(row):
    if row.get("category_code") != "shoes":
        return None
    name = row.get("name") or ""
    matches = {kind for kind, pattern in SHOE_TYPES.items() if pattern.search(name)}
    # 실제 펌프스가 플랫으로 분류된 사례가 있어 이름이 한 가지 용도를 말할 때만 추천한다.
    if len(matches) != 1:
        return None
    kind = matches.pop()
    known = row.get("subtype")
    if known not in SHOE_TYPES:
        known = row.get("item_type")
    if known in SHOE_TYPES and known != kind:
        return None
    lengths = {length for length, pattern in BOOT_LENGTHS.items() if pattern.search(name)} if kind == "부츠" else set()
    # 발목 부츠와 긴 부츠는 쓰임이 달라 목 길이 표기가 같은 상품끼리만 묶는다.
    if len(lengths) > 1:
        return None
    return (kind, lengths.pop() if lengths else "")


def material_words(words):
    result = set()
    for word in words:
        # 인조가죽·스웨이드를 가죽으로 함께 세면 소재가 다른 제품을 가깝게 본다.
        for kind, pattern in MATERIALS.items():
            if pattern.search(word):
                result.add(kind)
                break
    if result & {"인조가죽", "스웨이드"}:
        result.discard("가죽")
    return result


@dataclass(frozen=True)
class Product:
    pid: str
    brand: str
    kind: tuple[str, str]
    gender: str
    price: int
    color: str
    material: frozenset
    family: int | None
    image: str


def compatible(a, b):
    # 사진의 포즈나 배경이 가까워도 용도·성별·가격대가 다른 후보는 받지 않는다.
    return (
        a.kind is not None and a.kind == b.kind and a.brand != b.brand
        and a.gender in {"WOMENSWEAR", "MENSWEAR", "UNISEX"}
        and b.gender in {"WOMENSWEAR", "MENSWEAR", "UNISEX"}
        and (a.gender == b.gender or "UNISEX" in (a.gender, b.gender))
        and 0 < min(a.price, b.price) and max(a.price, b.price) <= MAX_PRICE_RATIO * min(a.price, b.price)
        and a.image != b.image
    )


def neighbors(products, vectors, brand_peers=None):
    """같은 세부 품목의 대표 사진만 비교하고 상품 번호와 점수 목록을 돌려준다."""
    groups = defaultdict(list)
    brand_peers = brand_peers or {}
    for i, product in enumerate(products):
        groups[product.kind].append(i)
    result = {}
    for ix in groups.values():
        group = [products[i] for i in ix]
        ev = np.asarray(vectors[ix], dtype=np.float32)
        ev /= np.maximum(np.linalg.norm(ev, axis=1, keepdims=True), 1e-9)
        # 사진 비교 결과를 여러 상품씩 계산해도 품목 전체의 정사각형 점수표는 만들지 않는다.
        for start in range(0, len(ix), 64):
            photos = ev[start:start + 64] @ ev.T
            for i, photo in enumerate(photos, start):
                a = group[i]
                ranked = []
                for j in np.flatnonzero(photo >= MIN_PHOTO):
                    b = group[j]
                    if not compatible(a, b):
                        continue
                    # 배경과 구도가 닮은 사진 때문에 화면에서 바로 보이는 색·소재가 달라지지 않도록 한다.
                    if a.color != b.color:
                        continue
                    if a.material and not a.material & b.material:
                        continue
                    color = 1. if a.color else .5
                    material = 1. if a.material else .5
                    price = min(a.price, b.price) / max(a.price, b.price)
                    peer = b.brand in brand_peers.get(a.brand, ())
                    score = round(1000 * (.71 * min(float(photo[j]), 1.) + .10 * color + .10 * material + .05 * price + .04 * peer))
                    ranked.append((-score, b.pid, j))
                per_brand = Counter()
                families = set()
                images = set()
                pairs = []
                for neg_score, pid, j in sorted(ranked):
                    b = group[j]
                    key = (b.brand, b.family or pid)
                    # 앱과 같은 매장 상한을 먼저 적용해 내보낼 자리를 색상 형제에게 낭비하지 않는다.
                    if per_brand[b.brand] >= 2 or key in families or b.image in images:
                        continue
                    pairs.append((pid, -neg_score))
                    per_brand[b.brand] += 1
                    families.add(key)
                    images.add(b.image)
                    if len(pairs) >= KEEP:
                        break
                if len(pairs) >= MIN_SIMILAR:
                    result[a.pid] = pairs
    return result


def read_vectors(directory, urls):
    """대표 사진 배열에서 쓰는 행만 보관하고, 같은 주소는 최신 조각으로 덮는다."""
    matrix = None
    lookup = {}
    for part in sorted(directory.glob("part_*.npz")):
        with np.load(part, allow_pickle=False) as archive:
            meta = json.loads(str(archive["meta"]))
            # 대표 사진을 교체한 상품에는 이전 사진의 점수를 붙이지 않는다.
            selected = [(i, m["u"]) for i, m in enumerate(meta) if m["u"] in urls and m.get("ok", True)
                        and (not m.get("img") or m["img"] == urls[m["u"]])]
            if not selected:
                continue
            vectors = archive["E"]
            if matrix is None:
                matrix = np.empty((len(urls), vectors.shape[1]), dtype=np.float32)
            for i, url in selected:
                matrix[lookup.setdefault(url, len(lookup))] = vectors[i]
    return matrix, lookup


def build_lists(rows, thin_rows, brands, directory, tags=None, brand_peers=None):
    """내보내기에서 확정한 성별·판매가·대표색으로 추천 파일을 만든다."""
    products = []
    urls = []
    known_genders = {"MENSWEAR", "WOMENSWEAR", "UNISEX"}
    for row in rows:
        kind = item_kind(row)
        if not kind or row.get("status") != "ON_SALE":
            continue
        pid = f'{row["brand_slug"]}-{row["product_no"]}'
        thin = thin_rows[pid]
        image = row.get("image_url")
        if not (image and thin["p"] > 0 and row.get("product_no") and thin.get("co")):
            continue
        # 대표색이 비면 새 목록이 대체 목록보다 색을 잘 맞춘다는 근거가 없다.
        color = thin["co"]
        # 목록에 노출되는 소재와 이름의 낱말을 함께 써야 신발·가방의 소재 표기가 빈 경우도 읽힌다.
        raw_material = (((tags or {}).get(row["source_url"]) or {}).get("tags") or {}).get("material") or []
        material = material_words((thin.get("ma") or "", row.get("name") or "", *raw_material))
        # 앱은 누락된 성별 칸도 공용으로 표시하므로 원본에서 확인된 표기만 쓴다.
        gender = row.get("gender_target")
        if gender not in known_genders:
            continue
        products.append(Product(pid, brands[row["brand_slug"]], kind,
                                gender, thin["p"], color,
                                frozenset(material),
                                thin.get("cg"), image))
        urls.append(row["source_url"])
    if not urls:
        return {}
    vectors, lookup = read_vectors(directory, {url: product.image for url, product in zip(urls, products)})
    selected = [(p, lookup[u]) for p, u in zip(products, urls) if u in lookup]
    if not selected:
        return {}
    return neighbors([p for p, _ in selected], vectors[[i for _, i in selected]], brand_peers)
