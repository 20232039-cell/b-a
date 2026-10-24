import crawl_cafe24 as crawl
import refine_items as refine


def test_name_overrides_sleeve_measurements_and_photo():
    for name in ("Stripe 3/4 Sleeve T-Shirt", "7부 티셔츠", "7부소매 티셔츠", "칠부소매 티셔츠"):
        assert refine.decide("티셔츠", 37, "반팔", "롱슬리브", name) == ("티셔츠", "이름")
    assert refine.decide("티셔츠", 65, None, name="Cap Sleeve T-shirt") == ("반팔", "이름")
    assert refine.decide("셔츠", 25, None, name="Long-sleeved shirt") == ("셔츠", "이름")
    assert refine.decide("티셔츠", 37, None, name="Stripe T-shirt") == ("반팔", "실측")
    assert refine.decide("티셔츠", 37, None, name="[SET] 반팔 티셔츠 2장", bundle=True) == ("반팔", "이름")
    assert refine.decide("티셔츠", 37, None, name="셔츠 + 티셔츠 세트", bundle=True) == ("티셔츠", "없음")
    assert refine.decide("티셔츠", 37, None, name="Short sleeve and long sleeve tee set", bundle=True) == ("티셔츠", "없음")
    row = {"item_type": "티셔츠", "source_url": "u", "name": "[2 PACK] Long Sleeve & Half Tee"}
    sizes = {"u": {"sizes": {"소매길이": [32]}}}
    assert refine.refined_item(row, sizes, {}, {}) == ("티셔츠", "없음")
    row["name"] = "[2 PACK] Stripe Tee (BLUE+BLACK)"
    assert refine.refined_item(row, sizes, {}, {}) == ("반팔", "실측")


def test_name_then_direct_description_then_measurement():
    r = {"item_type": "스커트", "source_url": "u", "name": "플리츠 미니 도트 스커트"}
    sizes = {"u": {"sizes": {"총장": [94], "허리": [30]}}}
    assert refine.refined_item(r, sizes, {}, {}, (False, "미디", "", {})) == ("미니스커트", "이름")
    r["name"] = "리본 디테일 프릴 스커트"
    assert refine.refined_item(r, sizes, {}, {}, (False, "미디", "", {})) == ("미디스커트", "설명")
    assert refine.refined_item(r, sizes, {}, {}) == ("롱스커트", "실측")
    assert crawl.description_length("스커트", "미디 스커트와 함께 입으세요.") is None
    assert crawl.description_length("스커트", "프릴 장식이 특징인 미디 스커트입니다.") == "미디"
    assert crawl.name_length("Minimal Long Sleeve Knit Dress", "원피스") is None
    assert crawl.name_length("Mini Flower Skirt", "스커트") is None
    assert crawl.name_length("[기장선택] Stripe Dress (Medium, Long)", "원피스") is None
    assert crawl.name_sleeve("Layered Cap Sleeve T-shirt") is None


def test_bundle_length_uses_only_matching_component():
    r = {"item_type": "스커트", "source_url": "u", "name": "피그먼트 스커트 세트"}
    entry = {"sizes": {"총장": [60], "어깨": [59], "소매길이": [57]}}
    tags = {"u": {"tags": {"length": ["롱기장"]}}}
    assert refine.refined_item(r, {"u": entry}, tags, {})[0] == "스커트"
    entry["size_parts"] = [{"part": "하의", "sizes": {"총장": [44], "허리": [31], "엉덩이": [45]}}]
    assert refine.refined_item(r, {"u": entry}, tags, {}) == ("미니스커트", "실측")
    r["name"] = "스커트 + 팬츠 세트"
    assert refine.refined_item(r, {"u": entry}, tags, {})[0] == "스커트"
    entry["size_parts"][0]["part"] = "스커트"
    assert refine.refined_item(r, {"u": entry}, tags, {}) == ("미니스커트", "실측")


def test_final_subtype_and_previous_table_component(monkeypatch):
    monkeypatch.setattr(crawl, "_PREV_SZ", {
        "u": {"sizes": {"총장": [60], "어깨": [59], "소매길이": [37]}},
        "v": {"sizes": {"총장": [120]}, "size_parts": [
            {"part": "하의", "sizes": {"총장": [101, 103], "허리": [30, 31]}}
        ]},
    })
    assert crawl.final_subtype("라글란", "Three Quarter Sleeve Raglan", "u") == "티셔츠"
    assert crawl.final_subtype("니트원피스", "Long Sleeve Knit Dress", "u") == "미니원피스"
    assert crawl.final_subtype("니트원피스", "Long Sleeve Knit Dress", "v") == "원피스"
    assert crawl.final_subtype("니트원피스", "Midi Knit Dress", "u") == "미디원피스"
    assert crawl.final_subtype("니트원피스", "Maxi Knit Dress Set", "v") == "롱원피스"
    assert crawl._prev_total_len("u", "스커트 팬츠 세트", "bottoms") is None
    assert crawl._prev_total_len("v", "자켓 + 팬츠", "bottoms") == 103
    assert crawl._prev_total_len("v", "스커트 + 팬츠", "bottoms") is None
    assert crawl.refinement_sizes(
        {"sizes": {"총장": [102.5], "밑위": [31.5]}}, "SKIRT PANTS SET", "bottoms", bundle=True,
    )["총장"] == [102.5]



def test_single_garment_keeps_its_measurements():
    r = {"item_type": "티셔츠", "source_url": "u", "name": "Set Fire T-Shirt Black"}
    entry = {"sizes": {"소매길이": [21.5], "어깨": [47], "총장": [69.5]}}
    assert refine.refined_item(r, {"u": entry}, {}, {}) == ("반팔", "실측")
    r["name"] = "Halter Layered T-Shirt Set"
    assert refine.refined_item(r, {"u": entry}, {}, {}) == ("반팔", "실측")
    r.update(name="Waltz Dress (+muffler set)", item_type="원피스")
    entry["sizes"]["총장"] = [127]
    assert refine.refined_item(r, {"u": entry}, {}, {}) == ("롱원피스", "실측")
    r.update(name="Cotton Skirt Pants", item_type="스커트")
    entry["sizes"] = {"총장": [28], "허리": [30], "밑위": [23]}
    assert refine.refined_item(r, {"u": entry}, {}, {}) == ("미니스커트", "실측")
    r["name"] = "Cotton Skirt Pants Set"
    assert refine.refined_item(r, {"u": entry}, {}, {})[0] == "스커트"


def test_conflicting_table_and_matching_labelled_rows():
    r = {"item_type": "스커트", "source_url": "u", "name": "Pleated Skirt"}
    entry = {"sizes": {"총장": [60], "어깨": [51], "소매길이": [57], "허리": [33]}}
    assert refine.refined_item(r, {"u": entry}, {}, {})[0] == "스커트"
    entry.update(size_names=["PANTS", "SKIRT"], sizes={"총장": [60, 44], "허리": [32, 32]})
    assert refine.refined_item(r, {"u": entry}, {}, {}) == ("미니스커트", "실측")
    r.update(name="Top and Dress Set", item_type="원피스")
    entry = {"sizes": {"총장": [123]}}
    raw = {"_names": ["DRESS", "TOP"], "총장": [123, 22]}
    ev = (False, None, "sold as a set", raw)
    assert refine.refined_item(r, {"u": entry}, {}, {}, ev) == ("롱원피스", "실측")
    raw["_names"] = ["TOP", "DRESS"]
    assert refine.refined_item(r, {"u": entry}, {}, {}, ev)[0] == "원피스"


def test_unknown_lengths_and_foreign_sleeve_table():
    r = {"item_type": "스커트", "source_url": "u", "name": "Pleated Skirt"}
    sizes = {"u": {"sizes": {"총장": [60], "어깨": [55], "소매길이": [53]}}}
    assert refine.refined_item(r, sizes, {}, {}, (False, None, "sold as a set", {}))[0] == "스커트"
    r.update(name="Graphic Tee", item_type="티셔츠")
    sizes["u"]["size_names"] = ["PANTS"]
    assert refine.refined_item(r, sizes, {}, {})[0] == "티셔츠"



def test_description_heading_identifies_mixed_skirt_table():
    r = {"item_type": "스커트", "source_url": "u", "name": "Skirt Pants Set"}
    entry = {"sizes": {"총장": [34, 102], "밑위": [28], "허리": [31]}}
    desc = "SKIRT S 허리 33 밑단 55 총기장 34 PANTS S 허리 30 밑위 28 총기장 102"
    assert refine.refined_item(r, {"u": entry}, {}, {}, (False, None, desc, {})) == ("미니스커트", "실측")
    entry["sizes"]["총장"] = [102]
    assert refine.refined_item(r, {"u": entry}, {}, {}, (False, None, desc, {}))[0] == "스커트"



def test_generic_top_label_needs_the_correct_piece():
    r = {"item_type": "티셔츠", "source_url": "u", "name": "[SET] T-Shirt + Skirt"}
    sizes = {"u": {"size_names": ["TOP"], "sizes": {"소매길이": [23]}}}
    assert refine.refined_item(r, sizes, {}, {}) == ("반팔", "실측")
    r["name"] = "[SET] Cardigan + T-Shirt"
    assert refine.refined_item(r, sizes, {}, {})[0] == "티셔츠"



def test_skort_and_sleeveless_companion_keep_the_garment_table():
    r = {"item_type": "스커트", "source_url": "u", "name": "Button Skort"}
    sizes = {"u": {"sizes": {"총장": [36], "허리": [34], "밑위": [28]}}}
    assert refine.refined_item(r, sizes, {}, {}) == ("미니스커트", "실측")
    sizes["u"]["sizes"]["총장"] = [105]
    desc = "SIZE PT 허리단면 31 밑위 33 총장 105 SK 총장 53"
    assert refine.refined_item(r, sizes, {}, {}, (False, None, desc, {}))[0] == "스커트"
    sizes["u"]["sizes"]["총장"] = [36]
    desc = "이너 팬츠 내장의 스커트 팬츠 - 허리 밴딩 디자인 SIZE 총장 36"
    assert refine.refined_item(r, sizes, {}, {}, (False, None, desc, {})) == ("미니스커트", "실측")

    r.update(item_type="셔츠", name="Layered PK Collar Shirt")
    sizes = {"u": {"sizes": {"총장": [55], "어깨": [38], "소매길이": [12]}}}
    desc = "카라 반팔 티셔츠와 나시가 세트로 구성된 아이템입니다."
    assert refine.refined_item(r, sizes, {}, {}, (False, None, desc, {})) == ("하프셔츠", "실측")

def test_half_zip_sweatshirt_uses_its_explicit_name():
    row = {"item_type": "맨투맨", "subtype": "맨투맨", "source_url": "u"}
    for name in ("LEATHER LOGO HALF ZIP-UP SWEATSHIRT", "COLLEGE HALF ZIP SWEAT",
                 "릴렉스드 하프 집업 기모 스웻 셔츠"):
        assert refine.refined_item({**row, "name": name}, {}, {}, {}) == ("하프집업", "이름")
    for name in ("CREWNECK SWEATSHIRT", "SWEATSHIRT (HALF ZIP HOODIE LOOK)",
                 "SWEATSHIRT + HALF ZIP HOODIE SET"):
        assert refine.refined_item({**row, "name": name}, {}, {}, {}) == ("맨투맨", "없음")
    assert refine.refined_item({**row, "subtype": "아노락", "name": "HALF ZIP SWEAT"},
                               {}, {}, {}) == ("맨투맨", "없음")


def test_explicit_half_zip_keeps_the_top_garment_subtype():
    top = {"source_url": "u", "category_code": "tops", "item_type": "집업", "subtype": "집업"}
    assert refine.refined_item({**top, "name": "Poddy Fleece Half Zip Up"}, {}, {}, {}) == ("하프집업", "이름")
    assert refine.refined_item({**top, "name": "Full Zip Up"}, {}, {}, {})[0] == "집업"
    assert refine.refined_item({**top, "name": "Half Zip Up", "category_code": "outer"}, {}, {}, {})[0] == "집업"
    assert refine.refined_item({**top, "name": "Half Zip Up + Pants Set"}, {}, {}, {})[0] == "집업"
    sweat = {**top, "item_type": "맨투맨", "subtype": "맨투맨"}
    assert refine.refined_item({**sweat, "name": "페이디드 쿼터 집 스웨트"}, {}, {}, {}) == ("하프집업", "이름")
def test_refine_ignores_old_spread_report_when_disabled(tmp_path, monkeypatch):
    import sys

    import refine_items

    products = tmp_path / "products_full.csv"
    products.write_text(
        "brand_slug,product_no,source_url,category_code,item_type,subtype,name\n"
        "a,7,https://a.example/7,tops,맨투맨,맨투맨,쿼터집 맨투맨\n", encoding="utf-8")
    (tmp_path / "manual_items_spread.csv").write_text("브랜드,상품번호,품목\na,7,맨투맨\n", encoding="utf-8")
    for name, path in {"DATA": tmp_path, "CSV": products, "TAGS": tmp_path / "tags.json",
                       "SIZES": tmp_path / "sizes.json", "PHOTO": tmp_path / "photo.json"}.items():
        monkeypatch.setattr(refine_items, name, path)
    monkeypatch.setenv("MANUAL_ITEMS_SPREAD", "0")
    monkeypatch.setattr(sys, "argv", ["refine_items.py"])
    assert refine_items.main() == 0
    assert ",하프집업,하프집업," in products.read_text(encoding="utf-8-sig")


def test_generic_top_uses_product_opening_and_sleeve_table(tmp_path, monkeypatch):
    import json

    csv_path = tmp_path / "products_full.csv"
    csv_path.write_text(
        "brand_slug,product_no,source_url,category_code,item_type,subtype,name\n"
        "shop,1,u1,tops,탑,탑,Draped Top\n"
        "shop,2,u2,tops,탑,탑,Button Top\n"
        "shop,3,u3,tops,탑,탑,Wool Top\n", encoding="utf-8")
    crawl_dir = tmp_path / "crawl"
    crawl_dir.mkdir()
    (crawl_dir / "shop.jsonl").write_text(
        "\n".join(json.dumps({"product_no": no, "description": description}) for no, description in [
            (1, "Details 드레이퍼리 네크 디테일 블라우스. 소매에는 부드러운 주름이 있어요."),
            (2, "A long-sleeve T-shirt featuring decorative buttons."),
            (3, "부드러운 울 혼방 니트입니다."),
        ]), encoding="utf-8")
    sizes = tmp_path / "product_sizes.json"
    sizes.write_text(json.dumps({
        "u1": {"sizes": {"어깨": [36], "소매길이": [40]}},
        "u2": {"sizes": {"가슴": [47], "소매길이": [59]}},
        "u3": {"sizes": {"가슴": [55], "소매길이": [56]}},
    }), encoding="utf-8")
    (tmp_path / "manual_items.csv").write_text(
        "브랜드,상품번호,분류,품목,왜\nshop,3,tops,탑,수동 확인\n", encoding="utf-8")
    monkeypatch.setattr(refine, "DATA", tmp_path)
    monkeypatch.setattr(refine, "CSV", csv_path)
    monkeypatch.setattr(refine, "SIZES", sizes)
    monkeypatch.setattr(refine, "TAGS", tmp_path / "tags.json")
    monkeypatch.setattr(refine, "PHOTO", tmp_path / "photo.json")
    monkeypatch.setattr("sys.argv", ["refine_items.py"])
    assert refine.main() == 0
    result = csv_path.read_text(encoding="utf-8-sig")
    assert ",블라우스,블라우스,Draped Top" in result
    assert ",롱슬리브,롱슬리브,Button Top" in result
    assert ",탑,탑,Wool Top" in result


def test_generic_top_keeps_ambiguous_items():
    row = {"source_url": "u", "category_code": "tops", "item_type": "탑", "subtype": "탑", "name": "Top"}
    sizes = {"u": {"sizes": {"어깨": [35], "소매길이": [55]}}}
    for name, description, has_parts in [
        ("Top", "함께 입기 좋은 블라우스.", False),
        ("Top", "골지 니트입니다.\n단정한 실루엣의 가디건입니다.", False),
        ("Top", "울 혼방 니트입니다.", True),
        ("Sleeveless Top", "소프트한 울 혼방 니트입니다.", False),
        ("Top", "오픈 카라 니트입니다.", False),
        ("Back Button Top", "캐시미어 니트입니다. 앞뒤를 바꾸어 착용할 수 있습니다.", False),
    ]:
        assert refine.refined_item({**row, "name": name}, sizes, {}, {},
                                   (has_parts, None, description, {})) == ("탑", "없음")
    assert refine.refined_item(row, {}, {}, {}, (False, None, "울 혼방 니트입니다.", {})) == ("탑", "없음")


def test_refine_respects_manual_sleeve_before_photo_and_filters_old_length():
    row = {"item_type": "티셔츠", "source_url": "u", "name": "Stripe T-Shirt"}
    tags = {"u": {"tags": {"sleeve_length": ["반팔"], "length": ["맥시"]}}}
    photo = {"u": {"sleeve": ["반팔", 0.9]}}
    remove = {("sleeve_length", "반팔"): "빼기", ("length", "맥시"): "빼기"}
    assert refine.refined_item(row, {}, tags, photo, manual_tags=remove) == ("티셔츠", "없음")
    add = {("sleeve_length", "롱슬리브"): "더하기"}
    assert refine.refined_item(row, {}, tags, photo, manual_tags=add) == ("롱슬리브", "태그")
    assert refine.refined_item(row, {"u": {"sizes": {"소매길이": [29]}}},
                               tags, photo, manual_tags=add) == ("반팔", "실측")
    skirt = {**row, "item_type": "스커트", "name": "Stripe Skirt"}
    assert refine.refined_item(skirt, {}, tags, photo, manual_tags=remove)[0] == "스커트"
    assert tags["u"]["tags"] == {"sleeve_length": ["반팔"], "length": ["맥시"]}
