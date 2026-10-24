import csv
import json

import crawl_cafe24 as crawl


def test_unisex_size_list_describes_all_listed_sizes():
    desc = "SIZE\n1 , 2 , 3 (Unisex)\nCOLOR\nSmoke Navy"
    options = ["1 (Unisex)", "2(UNISEX)"]
    assert crawl.classify_gender([], "MENSWEAR", "Cotton Sweat", description=desc, options=options) == "UNISEX"
    assert crawl.classify_gender([], "MENSWEAR", "Women's Cotton Sweat", description=desc, options=options) == "WOMENSWEAR"
    assert crawl.classify_gender([], "MENSWEAR", "Cotton Sweat", description=desc, options=["2 (MEN)"]) == "MENSWEAR"
    assert crawl.classify_gender([], "MENSWEAR", "Cotton Sweat", description=desc, options=["1 (Women)", "2 (Unisex)"]) == "MENSWEAR"
    for partial_desc in (
        "SIZE\n1 (Women), 2 (Unisex)\nCOLOR\nNavy",
        "SIZE\n2 (Unisex)\nCOLOR\nNavy",
        "SIZE\n1, 2 (Unisex)\n3 (Men)\nCOLOR\nNavy",
        "1 Size (Unisex) 허리 37 / 총장 101",
    ):
        assert crawl.classify_gender([], "MENSWEAR", "Cotton Sweat", description=partial_desc, options=options) == "MENSWEAR"


def test_length_jump_compares_sizes_within_each_fit():
    names = ["OVER FIT M", "OVER FIT L", "OVER FIT XL", "REGULAR FIT M", "REGULAR FIT L", "REGULAR FIT XL"]
    widths = [57, 59.5, 62, 52, 54, 56]
    assert not crawl.length_jump({"총장": [66, 68, 70, 63, 64.5, 66], "가슴": widths}, names)
    assert crawl.length_jump({"총장": [62, 68, 70, 63, 64.5, 66], "가슴": [55, *widths[1:]]}, names)
    assert crawl.length_jump({"총장": [59, 64], "가슴": [56, 62]}, ["M", "L"])


def test_unisex_ball_cap_declaration_in_flattened_description():
    for desc in (
        "스트랩 조절 가능한 사계절용 남녀공용 유니섹스 아이템 COTTON 100%",
        "후면 스트랩으로 사이즈 조절이 가능해 누구나 착용 가능한 유니섹스 아이템 DETAILS COTTON 100%",
        "후면 스트랩으로 사이즈 조절이 가능해 누구나 착용 가능한 남녀공용 유니섹스 아이템 하나만 착용해도 룩의 완성도를 높여주며",
    ):
        why = []
        assert crawl.classify_gender(["WOMEN"], "WOMENSWEAR", "Logo Ball Cap_BLACK",
                                     description=desc, why=why) == "UNISEX"
        assert why == ["설명"]
        assert crawl.classify_gender(["WOMEN"], "WOMENSWEAR", "Women's Ball Cap",
                                     description=desc) == "WOMENSWEAR"
        assert crawl.classify_gender(["WOMEN"], "WOMENSWEAR", "Shoulder Bag",
                                     description=desc) == "WOMENSWEAR"
        assert crawl.classify_gender(["WOMEN"], "WOMENSWEAR", "로고 볼캡",
                                     size_text=desc) == "UNISEX"
    for desc in (
        "유니섹스 무드의 아이템 COTTON 100%",
        "누구나 착용 가능한 유니섹스 무드의 볼캡",
        "유니섹스 아이템 하나로 스타일링을 제안해요",
        "누구나 착용 가능한 유니섹스 아이템 추천 목록",
        "후면 스트랩으로 사이즈 조절이 가능해 누구나 착용 가능한 유니섹스 아이템 추천 목록",
    ):
        assert crawl.classify_gender(["WOMEN"], "WOMENSWEAR", "Logo Ball Cap",
                                     description=desc) == "WOMENSWEAR"


def test_build_preserves_manual_gender_before_size_rules(tmp_path, monkeypatch):
    crawl_dir = tmp_path / "crawl"
    crawl_dir.mkdir()
    file = crawl_dir / "b.jsonl"
    output = tmp_path / "products_full.csv"
    for attr, path in (("DATA", tmp_path), ("CRAWL_DIR", crawl_dir), ("OUT_CSV", output),
                       ("BRANDS_CSV", tmp_path / "brands_seed.csv")):
        monkeypatch.setattr(crawl, attr, path)
    monkeypatch.setattr(crawl, "_PREV_SZ", None)      # 임시 폴더의 product_sizes.json 을 새로 읽게
    monkeypatch.setattr(crawl, "_PREV_TAGS", {})
    rows = []
    sizes = {}
    for no, name in enumerate(("Cotton Tee", "Linen Tee", "Ribbed Tee"), 1):
        url = f"https://b.example.com/product/tee/{no}/"
        rows.append({"product_no": no, "name": name, "price": 40000, "category_names": ["TOP"],
                     "source_url": url, "image_url": f"https://b.example.com/img/{no}.jpg"})
        sizes[url] = {"size_names": ["S", "M"], "sizes": {"총장": [59, 65], "가슴": [55, 61]}}
    sizes[rows[2]["source_url"]]["size_names"] = ["REGULAR FIT L", "OVER FIT M"]
    file.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    (tmp_path / "product_sizes.json").write_text(json.dumps(sizes), encoding="utf-8")
    (tmp_path / "gender_fix.csv").write_text("브랜드,상품번호,성별,왜\nb,1,M,매장 확인\n", encoding="utf-8")

    crawl.build_csv({"b": "MENSWEAR"})

    with output.open(encoding="utf-8-sig") as stream:
        genders = {r["product_no"]: r["gender_target"] for r in csv.DictReader(stream)}
    assert genders == {"1": "MENSWEAR", "2": "UNISEX", "3": ""}
    basis = json.loads((tmp_path / "gender_basis.json").read_text(encoding="utf-8"))
    assert basis[rows[2]["source_url"]] == ""


def test_build_rereads_length_jump_sizes_after_previous_size_cache_is_filled(tmp_path, monkeypatch):
    crawl_dir = tmp_path / "crawl"
    crawl_dir.mkdir()
    output = tmp_path / "products_full.csv"
    for attr, path in (("DATA", tmp_path), ("CRAWL_DIR", crawl_dir), ("OUT_CSV", output),
                       ("BRANDS_CSV", tmp_path / "brands_seed.csv")):
        monkeypatch.setattr(crawl, attr, path)
    monkeypatch.setattr(crawl, "_PREV_SZ", None)
    url = "https://b.example.com/product/tee/1/"
    row = {"product_no": 1, "name": "Cotton Tee", "price": 40000, "category_names": ["TOP"],
           "source_url": url, "image_url": "https://b.example.com/img/1.jpg"}
    (crawl_dir / "b.jsonl").write_text(json.dumps(row), encoding="utf-8")
    assert crawl._prev_size(url) == {}
    sizes = {url: {"size_names": ["S", "M"], "sizes": {"총장": [59, 65], "가슴": [55, 61]}}}
    (tmp_path / "product_sizes.json").write_text(json.dumps(sizes), encoding="utf-8")

    crawl.build_csv({"b": "MENSWEAR"})

    with output.open(encoding="utf-8-sig") as stream:
        assert next(csv.DictReader(stream))["gender_target"] == "UNISEX"
