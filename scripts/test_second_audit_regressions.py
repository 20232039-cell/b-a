import json
import pytest

import crawl_cafe24 as cafe
import export_app_data as app
import material_blocks as material
import size_from_ocr as size
import tag_items
import wear_feel


def test_lining_composition_is_independent_of_the_choice_table():
    text = "안감 : POLYESTER 폴리에스터 80% COTTON 면 20%"
    choices = "안감 있음 없음 부분안감\nLining Lined Unlined Partially Lined"
    assert wear_feel.feel_of(text + "\n" + choices) == {"안감": "있음"}
    assert wear_feel.feel_of(choices) == {}
    assert wear_feel.feel_of("안감(주머니) : POLYESTER 100%") == {}
    assert wear_feel.feel_of("안감: 알수없음 100%") == {}
    assert wear_feel.feel_of("안감 없음") == {"안감": "없음"}
    raw = "WOOL 90 NYLON 10 안감 - POLYESTER 100"
    assert wear_feel.feel_of("안감 gO\n" + choices, lining_material=raw) == {"안감": "있음"}
    assert wear_feel.feel_of(choices + "\n안감 없음", lining_material=raw).get("안감") != "있음"



def test_lining_with_damaged_label_needs_a_matching_direct_transcription():
    parts = [{"p": "안감", "v": [["폴리에스터", 80], ["코튼", 20]]}]
    raw = "OFZt POLYESTER 80%, COTTON 20%\n안감 있음 없음 부분안감"
    assert tag_items.lining_material(parts, "", manual_ocr=raw) == "안감: POLYESTER 80%, COTTON 20%"
    assert not tag_items.lining_material(parts, "", manual_ocr=raw.replace("80%", "70%"))


def test_ocr_material_bounded_by_material_and_care_labels():
    text = ("DETAIL INFO\n컬러 NAVY\n"
            "소재 #2 COTTON 100 / 안감(주머니) POLYESTER 100\n세탁 DRY CLEANING")
    parts, _ = material.recover("till-i-die", "ocr", text, {})
    assert parts == [{"p": "겉감", "v": [["코튼", 100]]}, {"p": "주머니감", "v": [["폴리에스터", 100]]}]
    assert not material.recover("till-i-die", "ocr", text.replace("COTTON 100", "COTTON 90"), {})[0]
    assert not material.recover("till-i-die", "ocr", text.replace("DETAIL INFO", "SIZE INFO"), {})[0]
    assert not material.recover("till-i-die", "ocr", text + "\n" + text.replace("COTTON", "WOOL"), {})[0]


def test_ocr_material_keeps_each_complete_part():
    text = "Fabric 22 - POLYESTER 100\n배색 - NYLON 100\n안감- POLYESTER 80 COTTON 20\nWash Dry cleaning"
    parts, _ = material.recover("known-better", "ocr", text, {})
    assert parts == [{"p": "겉감", "v": [["폴리에스터", 100]]},
                     {"p": "배색", "v": [["나일론", 100]]},
                     {"p": "안감", "v": [["폴리에스터", 80], ["코튼", 20]]}]


def test_size_rows_recover_under_the_same_header_without_overwriting_cells():
    row = {"brand_slug": "kirsh", "category_code": "bottoms", "name": "팬츠"}
    old = {"source": "ocr", "size_names": ["1"], "sizes": {"총장": [104], "허리": [34], "엉덩이": [46.5]}}
    text = ("SIZE INFO\n총장 허리 8 허벅지 밑위 밑단\nlength waist hip thigh crotch hem\n"
            "1 104 34 46.5 29 29.5 21\n^ 판독 잡음\n2 106 36.5 49 30.3 30.5 21.8\n"
            "3 106.5 39.5 52.8 34 29 23\n4 108.5 42 55.3 35.3 30 23.5 (cm)")
    extended = size._extend_ocr_options(old, row, [text], ["001", "002", "003", "004"])
    assert extended["size_names"] == ["1", "2", "3", "4"]
    assert extended["sizes"]["총장"] == [104, 106, 106.5, 108.5]
    assert size._extend_ocr_options(old, row, [text.replace("104 34", "102 35")], ["1", "2", "3", "4"]) == old
    assert size._extend_ocr_options(old, row, [text], ["1", "2", "3"]) == old
    assert size._extend_ocr_options({**old, "source": "manual"}, row, [text], ["1", "2", "3", "4"])["sizes"] == old["sizes"]


def test_size_secondary_ocr_fills_only_confirmed_cells():
    row = {"brand_slug": "easy-no-easy", "category_code": "bottoms", "name": "팬츠"}
    first = "OPTION LENGTH WAIST THIGH RIS E HEM\n1 SIZE 102cm 35cm 38cm 4icm 28cm\n2 SIZE 104cm 37cm 40cm 42.5cm 29cm"
    second = first.replace("4icm", "41cm").replace("42.5cm", "425cm")
    old = {"source": "ocr", "size_names": ["2"], "sizes": {"총장": [104], "허리": [37], "밑위": [42.5]}}
    assert size._extend_ocr_options(old, row, [first, second], ["1번", "2번"])["sizes"]["밑위"] == [41, 42.5]



def test_size_unnamed_rows_need_every_existing_cell_in_the_source():
    row = {"brand_slug": "lang-lu", "category_code": "bottoms", "name": "팬츠"}
    old = {"source": "ocr", "size_names": None, "sizes": {"밑단": [33], "총장": [33], "엉덩이": [46]}}
    text = ("SIZE S-허리:33 앞밑위:31 뒷밑위:38 2:44 바지밑단:33 총기장:33 (cm)\n"
            "M-허리:35 앞밑위:33 뒷밑위:40 힙:46 바지밑단:35 총기장:35 (cm)\nFABRIC 겉감:면100%")
    recovered = size._extend_ocr_options(old, row, [text], ["LIGHT PINK-S", "LIGHT PINK-M"])
    assert recovered["size_names"] == ["S", "M"]
    assert recovered["sizes"]["엉덩이"] == [None, 46]
    assert size._extend_ocr_options(old, row, [text.replace("힙:46", "힙:45")], ["LIGHT PINK-S", "LIGHT PINK-M"]) == old


@pytest.mark.parametrize("marker", ["[찌두픽💗]", "(10.08 PM6:00)"])
def test_photo_relist_requires_matching_price_and_options(marker):
    page = {"brand_slug": "shop", "product_no": 1, "name": marker + "코트",
            "category_code": "outer", "status": "SOLD_OUT", "delisted": "1",
            "price": 219000, "options": "S | M"}
    live = {**page, "product_no": 2, "name": "코트", "status": "ON_SALE", "delisted": ""}
    photos = {"a": [(("shop", "1"), {"블랙"}), (("shop", "2"), {"블랙"})]}
    rows = [page, live]
    cafe.fold_same_photo(rows, photos)
    assert rows == [live]
    for difference in ({"price": 229000}, {"options": "L"}, {"name": "[B-GRADE] 코트"}):
        rows = [page, {**live, **difference}]
        cafe.fold_same_photo(rows, photos)
        assert rows == [page]


def test_photo_relist_ignores_size_delivery_notes_only_for_delisted_page():
    old = {"brand_slug": "shop", "product_no": 721, "name": "울 코트",
           "category_code": "outer", "status": "SOLD_OUT", "delisted": "1",
           "price": 580000, "options": "SMALL - Only 1 left | MEDIUM | LARGE"}
    live = {**old, "product_no": 722, "status": "ON_SALE", "delisted": "",
            "options": "SMALL - [12월 중순] | MEDIUM - [12월 중순] | LARGE - [12월 중순]"}
    photos = {"a": [(("shop", "721"), {"블랙"}), (("shop", "722"), {"블랙"})]}
    rows = [old, live]
    cafe.fold_same_photo(rows, photos)
    assert rows == [live]

    for previous, current in (
        ({**old, "delisted": ""}, live),
        (old, {**live, "options": "XS - [12월 중순]"}),
        (old, {**live, "options": live["options"].replace("12월 중순", "B품")}),
    ):
        rows = [previous, current]
        cafe.fold_same_photo(rows, photos)
        assert rows == [previous]


@pytest.mark.parametrize("head", ["SIZE1 SIZE 2", "1SIZE 2SIZE", "WOMEN SIZE 1 UNISEX SIZE 2"])
def test_lekim_ocr_size_header_requires_options_and_matching_measurements(head):
    text = f"{head}\nLenght 59 63.5\nShoulder 47 54\nChest 50cm 57cm"
    table = {"총장": [59, 63.5], "어깨": [47, 54], "가슴": [50, 57]}
    options = ["WOMEN 1", "UNISEX 2"]
    assert size.lekim_size_names(text, table, options) == ["1", "2"]
    assert size.lekim_size_names(text, table, ["SIZE 2"]) is None
    assert size.lekim_size_names(text, {**table, "총장": [59, 62]}, options) is None
    one = "SIZE 1\nLenght 51CM\nShoulder 48CM"
    assert size.lekim_size_names(one, {"총장": [51], "어깨": [48]}, options) == ["1"]


def test_saved_description_uses_the_same_complete_parts_as_detail():
    row = {"brand_slug": "shop", "product_no": "1", "source_url": "item",
           "category_code": "tops", "name": "셔츠"}
    crawl = {"item": {"description": "부드러운 터치의 긴소매 셔츠입니다.\n소재 : [SHELL] 코튼 10%[LINING] 레이온 100%"}}
    parts = [{"p": "겉감", "v": [["코튼", 10]]}, {"p": "안감", "v": [["레이온", 100]]}]
    desc = app.build_descs([row], crawl, {}, {"item": {"mat": parts}})
    assert app.complete_mat_parts(parts) == parts[1:]
    assert "코튼 10%" not in str(desc)
    assert "레이온 100%" in str(desc)


def test_same_outfit_photo_preserves_separately_priced_garments():
    top = {"brand_slug": "shop", "product_no": 218, "name": "Jacquard Ivory Cut-off Turtleneck",
           "category_code": "tops", "status": "ON_SALE", "price": 148000, "options": "Small | Medium"}
    pants = {**top, "product_no": 236, "name": "Jacquard Ivory Paneled Flared Pants",
             "category_code": "bottoms", "price": 263000, "options": "Small | Medium | Large"}
    rows = [top, pants]
    photos = {"a": [(("shop", "218"), {"아이보리"}), (("shop", "236"), {"아이보리"})]}
    assert cafe.fold_same_photo(rows, photos) == 0
    assert rows == [top, pants]


def test_photo_relist_with_one_more_option_requires_matching_named_table():
    old = {"brand_slug": "shop", "product_no": 2247, "name": "SUMMIT ANORAK PARKA / BROWN FLEECE",
           "category_code": "outer", "status": "SOLD_OUT", "delisted": "1",
           "price": 248000, "options": "M | L | XL"}
    live = {**old, "product_no": 2416, "name": old["name"] + "(12.17 예약발송)",
            "status": "ON_SALE", "delisted": "", "options": "S | M | L | XL"}
    a, b = ("shop", "2247"), ("shop", "2416")
    photos = {"a": [(a, {"브라운"}), (b, {"브라운"})]}
    before = {"_names": ["MEDIUM", "LARGE", "X-LARGE"], "총장": [70, 71.5, 73], "가슴": [63.5, 66, 68.5]}
    after = {"_names": ["SMALL", *before["_names"]], "총장": [68.5, *before["총장"]],
             "가슴": [61, *before["가슴"]]}
    rows = [old, live]
    cafe.fold_same_photo(rows, photos, {a: json.dumps(before), b: json.dumps(after)})
    assert rows == [live]
    rows = [old, live]
    after["가슴"][2] = 65
    cafe.fold_same_photo(rows, photos, {a: json.dumps(before), b: json.dumps(after)})
    assert rows == [old]
