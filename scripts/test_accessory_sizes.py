from accessory_sizes import parse_bag_axes, parse_head_mm, parse_shoe_reference
from crawl_cafe24 import match_acc
from size_from_ocr import add_dimensions


def test_accessory_name_keeps_explicit_kind():
    assert match_acc("FADE CROSSBODY BAG") == "크로스백"
    assert match_acc("워크 크로스바디백 블랙") == "크로스백"
    assert match_acc("FLOWER CLUTCH BAG") == "클러치"
    assert match_acc("BOSTON XL BAG") == "보스턴백"
    assert match_acc("CHECK POUCH BAG") == "파우치"
    assert match_acc("NICOLE SHOULDER KNOT BAG") == "숄더백"
    assert match_acc("레더 토트 풀 백") == "토트백"
    assert match_acc("이스트 토트 패딩 백") == "가방"
    assert match_acc("WIDE SHOPPER BAG") == "토트백"
    assert match_acc("NET SACOCHE BAG") == "크로스백"
    assert match_acc("MINI CROSSBODY BAG") == "가방"
    assert match_acc("MINI POUCH BAG") == "가방"
    assert match_acc("WIDE SHOPPER BAG", description="밴딩 디테일이 돋보이는 옥스포드 숄더백입니다.") == "가방"
    assert match_acc("WIDE SHOPPER BAG", description="넉넉한 가방입니다.") == "토트백"
    assert match_acc("SOFT HOBO", description="부드러운 호보 백입니다.") == "호보백"
    assert match_acc("WEB LOGO TROOPER CAP") == "트루퍼햇"
    assert match_acc("WOOL EAR-FLAP CAP") == "트루퍼햇"
    assert match_acc("Trooper Pant") == ""
    assert match_acc("CROSSBODY BAG WITH STRAP") == "크로스백"


def test_bag_axes_preserve_labels_and_unit():
    expected = {"가로": [23.5], "세로": [9.0], "폭": [13.0]}
    assert parse_bag_axes("23.5(W) X 13(D) X 9(H) cm")["sizes"] == expected
    assert parse_bag_axes("SIZE(CM) 23.5(W) × 9(H) × 13(D)")["sizes"] == expected
    assert parse_bag_axes("23.5(W) X 9(H) X 13(D)") is None
    assert parse_bag_axes("-23.5(W) X 9(H) X 13(D) cm") is None
    assert parse_bag_axes("23.5(W) X 9(W) X 13(D) cm") is None
    assert parse_bag_axes("SIZE(CM) 23(W) X 9(H) X 13(D) mm") is None
    assert parse_bag_axes("SIZE(CM) 23(W) X 9(H) X 13(D) X 8(L)") is None
    assert parse_bag_axes("23(W) X 9(H) X 13(D) cm / 20(W) X 9(H) X 10(D) cm") is None
    assert parse_bag_axes("Size Guide KEY RING 3(W) X 5(H) X 2(D) cm") is None
    assert parse_bag_axes("NECKLACE SIZE(CM) 3(W) X 5(H) X 2(D)") is None


def test_bag_axes_fill_only_empty_bag():
    row = {"category_code": "bags", "brand_slug": "test"}
    rec = {"description": "SIZE(CM) 20(W) X 12.5(H) X 5.5(D)"}
    stored = {"sizes": {"가로": [18]}, "source": "manual"}
    out = {"manual": stored, "html": {"sizes": {"가로": [20]}, "source": "html"}}
    assert add_dimensions(out, {
        "manual": (row, rec), "html": (row, rec), "new": (row, rec),
        "shoe": ({**row, "category_code": "shoes"}, rec),
    }) == 1
    assert out["manual"] == stored
    assert out["html"]["sizes"] == {"가로": [20]}
    assert out["new"]["sizes"] == {"가로": [20], "세로": [12.5], "폭": [5.5]}
    assert "shoe" not in out


def test_head_mm_keeps_source_row():
    text = "SIZE(mm) OS 둘레 640 높이 100 챙길이 50 * Model size_OS"
    assert parse_head_mm(text) == {
        "axis": "head", "size_names": ["OS"],
        "sizes": {"머리둘레": [64.0], "깊이": [10.0], "챙길이": [5.0]},
    }
    assert parse_head_mm(text.replace("mm", "cm")) is None
    assert parse_head_mm(text.replace("640", "64")) is None
    assert parse_head_mm(text.replace("OS 둘레", "M 둘레")) is None
    assert parse_head_mm(text.replace("높이", "둘레")) is None


def test_shoe_reference_keeps_measurements_separate_from_options():
    text = "230 / 235 / 240 *240size 기준 뒷굽 : 3cm / 앞굽 : 0.8cm / 총 높이 : 8.8cm / 볼 : 7.8cm 무게 : 240g"
    assert parse_shoe_reference(text) == {
        "axis": "shoe", "size_names": ["240"],
        "sizes": {"뒷굽": [3.0], "앞굽": [0.8], "총높이": [8.8], "발볼": [7.8]},
    }
    assert parse_shoe_reference(text.replace("240size 기준", "")) is None
    assert parse_shoe_reference(text.replace("0.8cm", "0.8-1cm")) is None
    assert parse_shoe_reference(text + " " + text.replace("240size", "245size")) is None


def test_five_panel_cap_keeps_its_construction():
    assert match_acc("EQ 5 Panel Cap / Black") == "캠프캡"
    assert match_acc("Grocery 5Panel Vintage Cap Charcoal") == "캠프캡"
    assert match_acc("COLOR TYPO 5 PANEL MESH CAP") == "캠프캡"
    assert match_acc("컬렉터 5패널 캡 STONE BEIGE") == "캠프캡"


def test_five_panel_cap_respects_product_kind():
    assert match_acc("S LOGO 5PANEL BALL CAP (BLACK)") == "볼캡"
    assert match_acc("Puff fiction 5panel cap", description="5패널 트러커 캡 디자인") == "볼캡"
    assert match_acc("5 Panel Cap Print T-Shirt") == ""
    assert match_acc("[SET] 5-Panel Cap & Canvas Bag") == "에코백"
    assert match_acc("SIX PANEL CAP BLACK") == "볼캡"
