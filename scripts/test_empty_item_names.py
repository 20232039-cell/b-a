import pytest

from crawl_cafe24 import empty_item_from_name


@pytest.mark.parametrize(("name", "category", "expected"), [
    ("더블 로고 스트라이프 Lst", "tops", ("tops", "롱슬리브")),
    ("Rugby Collar Pk / Black", "bottoms", ("tops", "피케")),
    ("SIGNATURE LOGO STRIPE PK SLEEVE_NAVY", "tops", ("tops", "피케")),
    ("TIDE MARY-JANE", "shoes", ("shoes", "메리제인")),
    ("FLUFFY FOLD EAR WARMERS", "accessories", ("headwear", "트루퍼햇")),
    ("SNAP DETAIL CASQUETTE BLACK", "accessories", ("headwear", "모자")),
    ("콘트라스트 비즈 넥크리스", "tops", ("jewelry", "목걸이")),
    ("ribbed swim set-navy", "bottoms", ("tops", "수영복")),
    ("punching leather choker", "accessories", ("jewelry", "목걸이")),
    ("stitched wallabee", "shoes", ("shoes", "구두")),
    ("LIGHTWEIGHT DOWN", "outer", ("outer", "패딩")),
    ("Reversible GymSack", "other", ("bags", "백팩")),
])
def test_empty_item_spelling(name, category, expected):
    assert empty_item_from_name(name, category, "", None) == expected


@pytest.mark.parametrize(("name", "category", "item", "fix"), [
    ("MARY-JANE LOAFERS", "shoes", "로퍼", None),
    ("EAR WARMER CAP", "headwear", "볼캡", None),
    ("WALLABEE MID", "shoes", "부츠", None),
    ("로고 LST", "tops", "", {"분류": "tops", "품목": "반팔"}),
    ("EAR WARMER", "accessories", "", {"분류": "accessories", "품목": ""}),
    ("MODEL123LST", "tops", "", None),
    ("LST", "other", "", None),
    ("LIGHTWEIGHT DOWN", "shoes", "", None),
    ("Wallabee", "accessories", "", None),
])
def test_empty_item_keeps_existing_match_or_requires_context(name, category, item, fix):
    assert empty_item_from_name(name, category, item, fix) == (category, item)


def test_empty_item_keeps_matching_manual_category():
    fix = {"분류": "shoes", "품목": ""}
    assert empty_item_from_name("Stitched Wallabee", "shoes", "", fix) == ("shoes", "구두")


def test_empty_item_is_written_to_catalog(tmp_path, monkeypatch):
    import csv
    import json

    import crawl_cafe24 as crawl

    crawl_dir = tmp_path / "crawl"
    crawl_dir.mkdir()
    output = tmp_path / "products_full.csv"
    product = {
        "product_no": 1,
        "name": "Logo Ear Warmer (Ivory)",
        "category_names": ["ACCESSORIES"],
        "image_url": "https://shop.example/img/1.jpg",
        "source_url": "https://shop.example/product/item/1/",
        "price": 28000,
        "options": ["FREE"],
    }
    (crawl_dir / "example.jsonl").write_text(json.dumps(product) + "\n", encoding="utf-8")
    monkeypatch.setattr(crawl, "DATA", tmp_path)
    monkeypatch.setattr(crawl, "CRAWL_DIR", crawl_dir)
    monkeypatch.setattr(crawl, "BRANDS_CSV", tmp_path / "brands_seed.csv")
    monkeypatch.setattr(crawl, "OUT_CSV", output)
    crawl.build_csv({"example": "UNISEX"})
    with output.open(encoding="utf-8-sig") as f:
        row, = csv.DictReader(f)
    assert (row["category_code"], row["item_type"], row["category"], row["subtype"], row["sub_code"]) == (
        "headwear", "트루퍼햇", "Headwear", "트루퍼햇", crawl.ACC_SUB_CODE["트루퍼햇"]
    )
