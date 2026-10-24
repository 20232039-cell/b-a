import json

import pytest

import tag_items as t
from attribute_context import attribute_blocks, without_attribute_blocks


@pytest.mark.parametrize("body, partner, own", [
    ("추천 상품 Longline faux leather coat ₩130,000 제품관리 면 100%", "leather coat", "면 100%"),
    ("RELATED ITEMS 카고 팬츠 KRW 74,000 KRW 59,200\n겉감: 면 100%", "카고 팬츠", "겉감: 면 100%"),
    ("함께 코디한 상품\n- 크롭 셔츠\n- 코듀로이 팬츠\n소재: 면 100%", "코듀로이", "소재: 면 100%"),
    ("STYLED WITH striped tee 품절(SOLD OUT!) 교환/반품 안내", "striped tee", "교환/반품"),
    ("교환 및 반품이 불가능합니다.(라벨 제거/훼손/세탁 등) 벨트로 여밉니다.", "라벨 제거", "벨트로"),
    ("카테고리: 코트, 자켓, 니트\n신축성 없음", "니트", "신축성 없음"),
    ("여유 있는 재킷으로 티셔츠나 민소매 위에 입습니다.", "민소매", "여유 있는 재킷"),
    ("스트라이프 셔츠와 함께 코디하면 좋은 오버핏입니다.", "스트라이프", "오버핏"),
    ("이너로 얇은 긴팔 티셔츠를 입으면 좋은 짧은 재킷입니다.", "긴팔", "짧은 재킷"),
    ("A linen coat layered over a striped cotton shirt.", "striped cotton shirt", "linen coat"),
])
def test_context_preserves_own_description(body, partner, own):
    cleaned = without_attribute_blocks(body)
    assert partner not in cleaned
    assert own in cleaned
    assert cleaned.count("\n") == body.count("\n")


def test_own_labels_and_composition_are_not_notices():
    text = "브랜드 라벨을 봉제했습니다. 소재: 울 100%. 이너로 활용하기 좋은 민소매입니다."
    assert not list(attribute_blocks(text))


@pytest.fixture
def tagger():
    return t.Tagger(json.loads(t.VOCAB.read_text(encoding="utf8")))


def test_related_list_only_removes_existing_values(tagger, monkeypatch):
    monkeypatch.setattr(t, "sleeve_of", lambda url: 62)
    row = {"name": "Tailored Jacket", "category": "Outerwear", "source_url": ""}
    body = "티셔츠나 민소매 위에 입습니다.\nWITH ITEM Stripe shirt 45,000"
    entry = {"tags": {"sleeve_length": ["슬리브리스"], "pattern": ["스트라이프"]}}
    lost = t.unsupported_context_values(tagger, entry, row, body, "", "ok", frozenset())
    t.remove_unsupported_context_values(entry, lost)
    assert entry == {"tags": {}}


def test_product_own_text_and_manual_values_stay(tagger, monkeypatch):
    monkeypatch.setattr(t, "sleeve_of", lambda url: None)
    row = {"name": "Striped Sleeveless Top", "category": "Tops", "source_url": ""}
    body = "상품의 가치가 훼손된 경우 교환 및 반품이 불가능합니다.(라벨 제거/훼손/세탁 등)\nSTYLED WITH Stripe shirt 45,000"
    entry = {"tags": {"pattern": ["스트라이프"], "hardware": ["라벨"], "sleeve_length": ["슬리브리스"]}}
    lost = t.unsupported_context_values(
        tagger, entry, row, body, "", "ok", frozenset(), manual_tags={("hardware", "라벨"): "더하기"},
    )
    assert lost == {}


def test_model_can_wear_product_and_other_garment():
    body = "모델 착용: 팬츠 카고 슬랙스 / 셔츠 스트라이프 셔츠\n상품 상세: 크롭 기장"
    cleaned = without_attribute_blocks(body, category="Shirts")
    assert "카고 슬랙스" not in cleaned
    assert "스트라이프 셔츠" in cleaned
    assert "크롭 기장" in cleaned


def test_own_measurement_and_clothing_options_protect_values(tagger, monkeypatch):
    monkeypatch.setattr(t, "sleeve_of", lambda url: 62)
    row = {"name": "Jacket", "category": "Outerwear", "source_url": "", "options": "민소매"}
    body = "긴팔과 함께 입습니다. 티셔츠나 민소매 위에 입습니다."
    entry = {"tags": {"sleeve_length": ["슬리브리스", "롱슬리브"]}}
    assert t.unsupported_context_values(tagger, entry, row, body, "", "ok", frozenset()) == {}


@pytest.mark.parametrize("row, body, tags", [
    ({"category": "Knitwear", "item_type": "가디건"}, "WITH ITEM Oversized knit dress ₩62,000",
     {"material": ["니트"]}),
    ({"category": "Skirts", "item_type": "미디스커트"}, "추천 상품 Structured draping midi skirt ₩90,000",
     {"length": ["미디"]}),
])
def test_product_classification_supports_the_same_value(tagger, monkeypatch, row, body, tags):
    monkeypatch.setattr(t, "sleeve_of", lambda url: None)
    row.update(name="Dawn", source_url="")
    assert t.unsupported_context_values(tagger, {"tags": tags}, row, body, "", "ok", frozenset()) == {}


def test_model_clothing_does_not_supply_product_feel(tagger, monkeypatch):
    monkeypatch.setattr(t, "sleeve_of", lambda url: None)
    row = {"name": "Jacket", "category": "Outerwear", "source_url": ""}
    body = "모델 착용: 팬츠 - 신축성 좋음"
    entry = {"tags": {}, "feel": {"신축성": "좋음"}}
    prose = {"신축성": "좋음"}
    assert t.unsupported_context_values(
        tagger, entry, row, body, "", "ok", frozenset(), plain_feel=prose,
    ) == {"feel/신축성": ["좋음"]}
    assert t.unsupported_context_values(
        tagger, entry, row, body, "", "ok", frozenset(), plain_feel=prose, retained_feel=prose,
    ) == {}
    assert t.unsupported_context_values(
        tagger, entry, row, body + "\n본품 신축성 좋음", "", "ok", frozenset(), plain_feel=prose,
    ) == {}


def test_styling_does_not_restore_an_already_excluded_menu(tagger, monkeypatch):
    monkeypatch.setattr(t, "sleeve_of", lambda url: 62.5)
    row = {"name": "Flow Wind Jacket", "category": "Outerwear", "source_url": ""}
    body = "티셔츠나 민소매 위에 걸치기 좋으며.\n코트 코트(래글런) 재킷 점퍼 패딩 슬리브리스 베스트 티셔츠(래글런) 티셔츠 셔츠 팬츠 스커트 원피스"
    entry = {"tags": {"sleeve_length": ["슬리브리스"]}}
    rule = t._REPEATED_TAG_TEXT["anotheroffice"]
    assert t.unsupported_context_values(
        tagger, entry, row, body, "", "ok", frozenset(), repeated=rule,
    ) == {"sleeve_length": ["슬리브리스"]}


def test_related_prices_stop_at_product_information():
    body = ("RECOMMEND ITEM CHECK SKIRT 109,000원 KNIT GLOVES 39,000원 "
            "PRODUCT INFO PRODUCT NAME ribbon shirring padding "
            "겉감과 안감 배색 디테일. SIZE 50 53 65 61 58. 38,000")
    cleaned = without_attribute_blocks(body)
    assert "KNIT GLOVES" not in cleaned
    assert "겉감과 안감 배색 디테일" in cleaned


def test_related_prices_do_not_follow_a_distant_number():
    body = "WITH ITEM red coat 59,000 " + "일반 본품 설명 " * 40 + "85,000"
    cleaned = without_attribute_blocks(body)
    assert "red coat" not in cleaned
    assert "일반 본품 설명" in cleaned
    assert "85,000" in cleaned


def test_recommendation_does_not_supply_the_general_collar_tag(tagger, monkeypatch):
    monkeypatch.setattr(t, "sleeve_of", lambda url: None)
    row = {"name": "Tweed jacket", "category": "Outerwear", "source_url": ""}
    body = "추천 상품 Stand-collar tweed bomber jacket ₩130,000"
    entry = {"tags": {"neckline": ["스탠드카라", "카라"]}}
    assert t.unsupported_context_values(tagger, entry, row, body, "", "ok", frozenset()) == {
        "neckline": ["스탠드카라", "카라"],
    }
    row["name"] = "Collared tweed jacket"
    assert t.unsupported_context_values(tagger, entry, row, body, "", "ok", frozenset()) == {
        "neckline": ["스탠드카라"],
    }


@pytest.mark.parametrize("own", [
    "라이트 인디고 데님 위에 워싱과 페인트 스플래터를 구현",
    "브이넥 니트 위에 버튼 탑을 레이어드한 듯한 디자인의 풀오버 탑",
    "블레이저를 코트 위에 레이어드 한 듯한 구성",
    "가디건을레이어드하여입은 듯한 디자인",
    "가디건을 레이어드해서 입은듯한 효과",
    "반팔 티셔츠 위에 입체적인 플라워 모티브가 피어난 아이템",
    "Two-layer design with a belted skirt layered over shorts",
    "두가지 타입의 슬리브리스를 레이어드해서 연출하는 탑으로 하나의 아이템입니다.",
    "셔츠형 재킷으로 반팔 티셔츠로도 단독 착용할 수 있습니다.",
])
def test_finishes_and_layered_design_are_product_description(own):
    assert without_attribute_blocks(own) == own


def test_list_does_not_follow_price_into_product_bullet():
    own = "• 탄탄한 립스탑 조직감의 나이론100%소재입니다. KRW 138,000"
    body = "RECOMMENDED ITEMS Nylon Pants - LIGHT KHAKI KRW 59,000 Nylon Pants - BLACK " + own
    cleaned = without_attribute_blocks(body)
    assert "LIGHT KHAKI" not in cleaned
    assert own in cleaned


def test_notice_stops_at_product_price_on_same_line():
    body = "세일 상품 교환·반품 불가 판매가 KRW 116,000"
    cleaned = without_attribute_blocks(body)
    assert "교환·반품 불가" not in cleaned
    assert "판매가 KRW 116,000" in cleaned


def test_related_does_not_include_product_name_after_list():
    body = ("Related Products Frill Skirt 179,000원 "
            "상품명 Deep Pleated Wide Pants 판매가 179,000원")
    cleaned = without_attribute_blocks(body)
    assert "Frill Skirt" not in cleaned
    assert "Deep Pleated Wide Pants" in cleaned


def test_production_note_can_describe_parts_on_this_product():
    body = "생산 시점에 따라 제품 사양이 변동 되는 경우 (한쪽 소매의 라벨 위치 등)"
    assert without_attribute_blocks(body) == body


def test_long_sleeve_measurement_protects_value_with_another_sleeve_phrase(tagger, monkeypatch):
    monkeypatch.setattr(t, "sleeve_of", lambda url: 61)
    row = {"name": "Jacket", "category": "Outerwear", "source_url": ""}
    body = "긴팔 티셔츠와 매치합니다. RECOMMENDED ITEMS Sleeveless top ₩59,000"
    entry = {"tags": {"sleeve_length": ["롱슬리브", "슬리브리스"]}}
    assert t.unsupported_context_values(
        tagger, entry, row, body, "", "ok", frozenset(),
        blocks=[("다른 옷 코디", 0, 6)],
    ) == {}


@pytest.mark.parametrize("name, own", [
    ("Whisper Cami Blouse", "어깨끈을 조절할 수 있습니다."),
    ("Alisa Frill Blouse", "뷔스티에 형태입니다. 얇은 어깨끈은 길이 조절이 가능해요."),
])
def test_own_cami_and_bustier_keep_sleeveless_value(tagger, monkeypatch, name, own):
    monkeypatch.setattr(t, "sleeve_of", lambda url: None)
    row = {"name": name, "category": "Tops", "source_url": ""}
    body = own + " 티셔츠나 슬리브리스 위에 입습니다."
    entry = {"tags": {"sleeve_length": ["슬리브리스"]}}
    assert t.unsupported_context_values(tagger, entry, row, body, "", "ok", frozenset()) == {}


@pytest.mark.parametrize("own", ["어깨끈 펀칭 디테일, 길이 조절 가능", "네크 끈으로 가슴 사이즈 조절"])
def test_own_adjustable_strap_keeps_tag(tagger, monkeypatch, own):
    monkeypatch.setattr(t, "sleeve_of", lambda url: None)
    row = {"name": "Summer Dress", "category": "Dresses", "source_url": ""}
    body = "- " + own + "\nSTYLED WITH kitten heel strap sandal 품절"
    entry = {"tags": {"hardware": ["스트랩"]}}
    assert t.unsupported_context_values(tagger, entry, row, body, "", "ok", frozenset()) == {}


def test_own_shell_insulation_preserves_warmth(tagger, monkeypatch):
    monkeypatch.setattr(t, "sleeve_of", lambda url: None)
    row = {"name": "Lined Jacket", "category": "Outerwear", "source_url": ""}
    body = ("Fully quilted lining filled with synthetic insulation.\n"
            "RELATED ITEMS Black shearling coat ₩215,000")
    entry = {"tags": {"function": ["보온성"], "material": ["시어링"]},
             "mat": [{"p": "충전재", "v": [["폴리에스터", 100]]}]}
    assert t.unsupported_context_values(
        tagger, entry, row, body, "", "ok", frozenset(),
    ) == {"material": ["시어링"]}


def test_policy_stops_at_closing_parenthesis_before_fit_description():
    body = "(세트 상품의 부분 취소·교환·반품 불가) 여유로운 인상의 오버사이즈 핏 티셔츠입니다."
    cleaned = without_attribute_blocks(body)
    assert "교환·반품 불가" not in cleaned
    assert "여유로운 인상의 오버사이즈 핏 티셔츠" in cleaned


def test_own_shell_button_protects_general_button_tag(tagger, monkeypatch):
    monkeypatch.setattr(t, "sleeve_of", lambda url: None)
    row = {"name": "Knit Dress", "category": "Dresses", "source_url": ""}
    body = "앞에는 13mm 백진주 자개 단추를 사용했습니다. RECOMMEND ITEM Button Corduroy Pants 115,000"
    entry = {"tags": {"hardware": ["단추", "자개단추"], "material": ["코듀로이"]}}
    assert t.unsupported_context_values(
        tagger, entry, row, body, "", "ok", frozenset(),
    ) == {"material": ["코듀로이"]}
