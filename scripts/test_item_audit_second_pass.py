import pytest

from crawl_cafe24 import classify_category, garment_head


@pytest.mark.parametrize(("name", "category", "item"), [
    ("BLUSH BIKINI TOP (RUBY)", "tops", "수영복"),
    ("프릴 비키니탑 - 트위드", "tops", "수영복"),
    ("스트라이프 비키니 쇼츠 (Cobalt Blue Stripe)", "bottoms", "수영복하의"),
    ("프릴 비키니팬티 - 뜨왈드주이정글", "bottoms", "수영복하의"),
    ("M.C Bikini Brief / Black", "bottoms", "언더웨어"),
    ("HUGGING BIKINI SKIRT (MILK BEAR)", "skirt", "스커트"),
    ("Grid waffle hoody zip-up - brown", "tops", "후드집업"),
    ("EMEM DYED HOODIE ZIPUP (CHARCOAL)", "tops", "후드집업"),
    ("23SN hoody zip-up cardigan [A/GN]", "tops", "가디건"),
    ("ORTE TERRY HALF ZIP UP HOODIE", "tops", "하프집업"),
    ("FULL ZIP JACKET", "outer", "재킷"),
    ("Babydoll Pajama Dress (Cream Yellow)", "tops", "파자마"),
    ("멜로우 러플 포인트 파자마 드레스 [스카이]", "tops", "파자마"),
    ("Stripe Pajama Shirt", "tops", "셔츠"),
])
def test_explicit_product_phrase(name, category, item):
    assert classify_category(name, []) == category
    assert garment_head(name) == item


@pytest.mark.parametrize(("name", "category", "item"), [
    ("L9 TRACK ZIP-UP(SKY BLUE)", "outer", "트랙재킷"),
    ("미스틱 레이스 트랙 집업 - 블랙", "outer", "트랙재킷"),
    ("자수 트랙 집업 니트 - 아이보리", "tops", "니트집업"),
    ("로밍 투웨이 보트넥 블라우스 + 스커트 SET - 네이비", "dress", "투피스"),
    ("Wool Blend Stripe Oversized Blazer + Scarf SET", "outer", "블레이저"),
    ("베이직 셋업 자켓(스커트)", "outer", "재킷"),
])
def test_track_and_named_sets(name, category, item):
    assert classify_category(name, []) == category
    assert garment_head(name) == item


@pytest.mark.parametrize(("name", "item"), [
    ("쿨링 브라탑 & 드로즈 세트 [베이지]", "언더웨어"),
    ("LOGO TOP + SHORTS SET - BLACK", "숏팬츠"),
])
def test_set_suffix_requires_two_clear_apparel_kinds(name, item):
    assert garment_head(name) == item


@pytest.mark.parametrize(("name", "item", "cats", "detail", "expected"), [
    ("M.C Bikini Brief", "언더웨어", ["WOMEN"], "코튼 비키니 브리프 언더웨어", "언더웨어"),
    ("Smocked Dot Triangle Bikini Brief", "언더웨어", ["SWIMWEARS"], "", "수영복하의"),
    ("Shirring Bikini Brief", "언더웨어", ["ALL"], "Hand Made Knit Bikini와 매치하기 좋은 컬러", "수영복하의"),
    ("TERRY TOP + SHORTS SET - BLACK", "숏팬츠", ["swimwear"], "", "수영복"),
    ("TERRY TOP + SHORTS SET - BLACK", "숏팬츠", ["TOP"], "", "숏팬츠"),
])
def test_swim_items_need_source_context(name, item, cats, detail, expected):
    from crawl_cafe24 import swim_item_from_source

    assert swim_item_from_source(name, item, cats, detail) == expected
