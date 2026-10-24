from tag_items import remove_repeated_tag_text, repeated_tag_text


MENU = "코트 코트(래글런) 재킷 점퍼 패딩 슬리브리스 베스트 티셔츠(래글런) 티셔츠 셔츠 팬츠 스커트 원피스"
SAMPLE = "fabric :MERINO WOOL 50%NYLON 30%ACRYLIC 20%"


def products(total, repeated, line):
    return [
        ({"category": "Outerwear", "product_no": str(i)}, line if i < repeated else "상품 설명")
        for i in range(total)
    ]


class Tagger:
    def tag(self, category, name, body, color, quality, **kwargs):
        assert MENU not in body and SAMPLE not in body
        assert "레글런 소매 제품 측정 방법" not in body
        assert "레글런 소매 제품 이너 제품" not in body
        assert "래글런 소매의 어깨 지점을 거쳐" not in body
        if "래글런으로 제작" in body:
            return {"construction": ["래글런"]}
        if "민소매" in body:
            return {"sleeve_length": ["슬리브리스", "반팔"]}
        return {"function": ["보온성"]}

    def alias_of(self, axis, value):
        return [value, {"아크릴": "acrylic", "나일론": "nylon", "울": "wool"}[value]]


def test_repeat_tag_text_counts_products_in_brand():
    assert not repeated_tag_text("other", products(30, 30, MENU))
    assert not repeated_tag_text("anotheroffice", products(76, 15, MENU))
    assert not repeated_tag_text("anotheroffice", products(70, 14, MENU) + products(1, 1, MENU) * 30)
    assert repeated_tag_text("anotheroffice", products(75, 15, MENU))
    assert repeated_tag_text("noice", products(75, 15, SAMPLE))


def test_size_menu_removes_only_unsupported_sleeveless():
    tagger = Tagger()
    rule = repeated_tag_text("anotheroffice", products(75, 15, MENU))
    row = {"category": "Tops", "name": "Cotton Tee", "subtype": "반팔"}
    tags = {"sleeve_length": ["슬리브리스"], "construction": ["포켓"]}
    remove_repeated_tag_text(tagger, tags, row, MENU, "", "ok", 24, frozenset(), rule, [], {})
    assert tags == {"construction": ["포켓"]}

    for own_row, own_body, fixes in (
        (row, MENU + "\n민소매로 제작했어요.", {}),
        (dict(row, name="Scoop Neck Tank"), MENU, {}),
        (dict(row, subtype="슬리브리스"), MENU, {}),
        (row, MENU, {("sleeve_length", "슬리브리스"): "더하기"}),
    ):
        tags = {"sleeve_length": ["슬리브리스"]}
        remove_repeated_tag_text(tagger, tags, own_row, own_body, "", "ok", None,
                                 frozenset(), rule, [], fixes)
        assert tags == {"sleeve_length": ["슬리브리스"]}


def test_material_sample_respects_composition_and_product_options():
    tagger = Tagger()
    rule = repeated_tag_text("noice", products(75, 15, SAMPLE))
    row = {"category": "Outerwear", "name": "Wind Jacket", "options": "Acrylic Blend"}
    tags = {"material": ["아크릴", "나일론", "울", "코튼"]}
    remove_repeated_tag_text(
        tagger, tags, row, SAMPLE, "", "ok", 63, frozenset(), rule,
        [{"p": "겉감", "v": [["나일론", 100]]}], {},
    )
    assert tags == {"material": ["아크릴", "나일론", "코튼"]}

def test_raglan_measurement_note_preserves_individual_construction():
    note = "래글런 소매 디자인의 경우 소매길이=화장길이(뒷목부터 소매까지)를 의미합니다."
    rule = repeated_tag_text("till-i-die", products(75, 15, note))
    row = {"category": "Tops", "name": "Top"}
    for extra in ("", "\n래글런으로 제작했어요."):
        tags = {"construction": ["래글런"]}
        remove_repeated_tag_text(Tagger(), tags, row, note + extra, "", "ok", 24, frozenset(), rule, [], {})
        assert tags == ({"construction": ["래글런"]} if extra else {})

def test_shared_measurement_heading_and_instruction_are_removed_together():
    note = ("레글런 소매 제품 이너 제품 하의 제품 "
            "레글런 소매 제품 측정 방법 [B] Shoulder : 래글런 소매의 어깨 지점을 거쳐, 일자로 소매 밑단까지 측정")
    rule = repeated_tag_text("thevinylhouse", products(40, 15, note))
    row = {"category": "Outerwear", "name": "Fleece Vest"}
    tags = {"construction": ["래글런"], "material": ["코튼"]}
    remove_repeated_tag_text(Tagger(), tags, row, note, "", "ok", None, frozenset(), rule, [], {})
    assert tags == {"material": ["코튼"]}


def test_raglan_measurement_and_product_description_keep_tag():
    from tag_items import _RAGLAN_MEASUREMENT_ROW, raglan_measurement_axes

    assert raglan_measurement_axes({"화장": [87, 89], "가슴": [63, 65]})
    assert not raglan_measurement_axes({"화장": [None]})
    assert not raglan_measurement_axes({"화장": [87], "어깨": [48], "소매길이": [60]})
    assert _RAGLAN_MEASUREMENT_ROW.search("01SIZE 총장 117 / 가슴 63 / 화장 87 / 소매부리 17.5")
    assert not _RAGLAN_MEASUREMENT_ROW.search("A-화장 : 뒷목점에서 어깨선 따라 소매끝까지")

    rule = repeated_tag_text("anotheroffice", products(75, 15, MENU))
    row = {"category": "Outerwear", "name": "Coat"}
    for extra, measured in (("", True), ("\n착용 시 편안함을 고려한 레글런 소매 구조", False),
                            ("\n레귤런 소매로 어깨너비는 측정이 불가능하며", False)):
        tags = {"construction": ["래글런"]}
        remove_repeated_tag_text(Tagger(), tags, row, MENU + extra, "", "ok", None,
                                 frozenset(), rule, [], {}, raglan_measurement=measured)
        assert tags == {"construction": ["래글런"]}

    tags = {"construction": ["래글런"]}
    remove_repeated_tag_text(Tagger(), tags, dict(row, name="Dolman Sleeve Dress"),
                             MENU, "", "ok", None, frozenset(), rule, [], {},
                             raglan_measurement=True)
    assert tags == {}


def test_slip_dress_keeps_sleeveless_tag():
    rule = repeated_tag_text("anotheroffice", products(75, 15, MENU))
    row = {"category": "Dresses", "name": "Shirring Slip Dress", "subtype": "슬립원피스"}
    tags = {"sleeve_length": ["슬리브리스"]}
    remove_repeated_tag_text(Tagger(), tags, row, MENU, "", "ok", None, frozenset(), rule, [], {})
    assert tags == {"sleeve_length": ["슬리브리스"]}


def test_product_image_measurement_reads_raglan_from_size_row():
    from tag_items import raglan_image_measurement

    assert raglan_image_measurement({"ocr_text": "FREE 59 (레글런) 52 66.5 8"})
    assert raglan_image_measurement({"images": [{"text": "FREE 60.9 레글런 60.9 62:5 13.9"}]})
    assert not raglan_image_measurement({"ocr_text": "래글런 소매 디자인의 경우 소매길이=화장길이"})
