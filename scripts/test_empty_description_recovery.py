from export_app_data import build_descs
from product_desc import recover_features


def test_description_recovers_trim_between_composition_and_package_notice():
    raw = ("SIZE(cm) S - Length 60 / Chest 52 MODEL MAN : 175CM (L SIZE) OUTSHELL : "
           "POLYESTER 100% WAIST BANDING 2WAY ZIPPER (YKK社) * 두꺼운 폴리백 특성상 "
           "옷에 슬립제가 묻어나올 수 있습니다.")
    assert recover_features("nomanual", {"description": raw}, None, False, None) == (
        "WAIST BANDING\n2WAY ZIPPER (YKK社)", "shop")
    assert recover_features("nomanual", {"description": raw.replace("WAIST BANDING", "RELATED ITEMS")},
                            None, False, None) == ("", "")
    assert recover_features("nomanual", {"description": raw.replace("두꺼운 폴리백 특성상", "배송 안내")},
                            None, False, None) == ("", "")


def test_description_recovers_only_product_prose_before_details_and_returns():
    feature = "플리스 소재로 제작되어 부드럽고 포근한 파우치입니다."
    raw = {"description_source": "json-ld", "description": "세탁방법· 단독 손세탁 권장",
           "detail_text": feature + " 겉감: 폴리에스테르 100% Exchange & Returns - 교환 안내입니다."}
    assert recover_features("depound", raw, None, True, None) == (feature, "shop")
    raw["detail_text"] = "배송 안내입니다. " + raw["detail_text"]
    assert recover_features("depound", raw, None, True, None) == ("", "")


def test_export_recovers_clean_exact_ocr_performance_for_empty_only():
    feature = "가공 처리된 원단으로 이염 및 물빠짐 현상이 없는 제품입니다."
    crawl = {"u2": {"description": "뒷판의 스티치 디테일을 더했습니다."}}
    rows = [{"brand_slug": "node", "product_no": str(i), "category_code": "pants",
             "name": f"Denim {i}", "source_url": f"u{i}"} for i in range(1, 4)]
    mined = {("node", "1"): {"description": ["ㆍ " + feature, "인터넷 배송 안내입니다."]},
             ("node", "2"): {"description": [feature]},
             ("node", "3"): {"description": [feature.replace("원단으로", "원단 ASE")]}}
    assert build_descs(rows, crawl, mined)["node"] == {
        "node-1": {"s": "ocr", "t": feature},
        "node-2": {"s": "shop", "f": ["뒷판의 스티치 디테일을 더했습니다."]},
    }


def test_description_keeps_a_certification_that_names_the_certifying_body():
    raw = {"description": "울마크 컴퍼니(WOOLMARK COMPANY) 인증을 받은 프리미엄 메리노 울 사용 "
                          "래글런 소매와 오버핏 실루엣으로 제작 드라이 크리닝"}
    assert recover_features("coor", raw, None, False, None) == (
        "울마크 컴퍼니(WOOLMARK COMPANY) 인증을 받은 프리미엄 메리노 울 사용 래글런 소매와 오버핏 실루엣으로 제작",
        "shop")


def test_description_bullet_stays_above_composition_and_package_section():
    feature = "은은한 펄이 돋보이는 레이스 장식 디테일"
    raw = {"description_source": "json-ld", "description": "세탁방법· 단독 손세탁 권장",
           "detail_text": f"· {feature} · 여유 있는 실루엣 겉감: 면 100% Exchange & Returns - 교환 안내입니다."}
    assert recover_features("depound", raw, None, False, None)[0].splitlines() == [feature, "여유 있는 실루엣"]


def test_text_contains_fiber_words_within_sentences_unchanged():
    feature = "모던한 체크 패턴에 부드러운 울 혼방 소재로 제작된 원피스입니다."
    raw = {"description_source": "json-ld", "description": "세탁방법· 단독 손세탁 권장",
           "detail_text": feature + " 면 100% Exchange & Returns - 교환 안내입니다."}
    assert recover_features("depound", raw, None, False, None) == (feature, "shop")


def test_certified_filling_has_its_own_complete_composition():
    prefix = "OUTSHELL : POLYESTER 100% "
    filling = "FILLING : RDS DUCK DOWN 80% RDS DUCK FEATHER 20%"
    suffix = " 물류 센터에 반송된 상품의 입고를 확인합니다."
    assert recover_features("nomanual", {"description": prefix + filling + suffix}, None, False, None) == (
        filling, "shop")
    assert recover_features("nomanual", {"description": prefix + filling.replace("20%", "25%") + suffix},
                            None, False, None) == ("", "")


def test_saved_detail_prefix_is_used_only_above_the_known_shop_template():
    feature = "여유로운 실루엣과 옆면의 지퍼 포켓을 갖춘 데님 팬츠입니다."
    raw = {"description_source": "html", "description": "19세 미만의 미성년자는 출입을 금합니다.",
           "detail_text": feature + "\nDETAILS - 산간벽지나 도서지방은 별도의 추가금액이 있습니다."}
    assert recover_features("drawfit", raw, None, False, None) == (feature, "shop")
    raw["detail_text"] = feature + "\n다른 상품 추천"
    assert recover_features("drawfit", raw, None, False, None) == ("", "")


def test_detail_recovery_drops_repeated_intro_but_keeps_material_feature():
    intro = "그날의 분위기와 취향을 담아, 일상에 자연스럽게 스며드는 '무디 백'입니다."
    feature = "우수한 내구성의 나일론 소재로 생활 오염과 스크래치 부담을 줄였습니다."
    raw = {"description_source": "json-ld", "description": "세탁방법· 단독 손세탁 권장",
           "detail_text": f"{intro} {feature} 겉감: 나일론 100% Exchange & Returns - 교환 안내입니다."}
    assert recover_features("depound", raw, None, True, None) == (feature, "shop")
