from export_app_data import build_descs, tidy_description_lines


NOTICE = "모델은 스타일에 따라 기장이 추가된 샘플을 착용한 경우가 있습니다."
FEATURE = "뒷면 포켓과 어깨 42cm, 코튼 100% 소재"


def test_repeated_display_notice_preserves_mixed_line_and_source():
    mixed = FEATURE + " " + NOTICE
    rows = {str(i): {"t": mixed + "\n" + NOTICE, "s": "ocr"} for i in range(14)}
    rows["shop"] = {"f": [FEATURE], "n": [NOTICE], "s": "shop"}
    tidy_description_lines(rows)
    assert rows["0"] == {"t": mixed, "s": "ocr"}
    assert rows["shop"] == {"f": [FEATURE], "s": "shop"}


def test_notice_must_repeat_across_products_and_match_whole_line():
    rows = {str(i): {"f": [FEATURE, NOTICE + " 포켓 2개"], "n": [NOTICE], "s": "shop"}
            for i in range(14)}
    rows["0"]["n"].append(NOTICE)
    tidy_description_lines(rows)
    assert rows["0"]["n"] == [NOTICE, NOTICE]
    assert rows["1"]["f"] == [FEATURE, NOTICE + " 포켓 2개"]
    rows["15"] = {"f": [NOTICE], "s": "shop"}
    tidy_description_lines(rows)
    assert "15" not in rows


def test_build_filters_display_notices_after_source_selection():
    notice = "정확한 사이즈 측정을 위해 노력하겠습니다."
    products, crawl = [], {}
    for slug, count in (("store", 40), ("other", 14)):
        for i in range(count):
            url = f"{slug}/{i}"
            products.append({"brand_slug": slug, "product_no": str(i), "source_url": url,
                             "name": f"고유 상품 {i}", "category_code": "tops"})
            crawl[url] = {"description": FEATURE + ("\n" + notice if i < 15 else "")}
    result = build_descs(products, crawl, {})
    assert result["store"]["store-0"] == {"f": [FEATURE], "s": "shop"}
    assert len(result["other"]) == 14
    assert result["other"]["other-0"] == {"f": [FEATURE], "n": [notice], "s": "shop"}


def test_table_css_is_removed_without_losing_measurements():
    table = "단위(=cm) 가슴 61 총장 64"
    css = "td { border: 1px solid gray; padding: 5px; text-align: center; } "
    products = {"shirt": {"f": [css + table, "가슴 61cm, 총장 64cm"], "s": "shop"}}
    tidy_description_lines(products)
    assert products == {"shirt": {"f": [table, "가슴 61cm, 총장 64cm"], "s": "shop"}}


def test_service_warning_is_removed_but_product_facts_are_kept():
    repair = "팬츠 제품의 경우, 수선을 원하시는 고객분들께서는 필히 1회"
    stretch = "신축이 있으므로 눕혀서 보관하십시오."
    model = "모델은 기장이 2cm 추가된 촬영용 샘플을 착용하였습니다."
    products = {str(i): {"f": [FEATURE], "n": [repair, stretch, model], "s": "shop"}
                for i in range(15)}
    tidy_description_lines(products)
    assert products["0"] == {"f": [FEATURE], "n": [stretch, model], "s": "shop"}


def test_size_navigation_is_removed_only_without_measurements():
    menu = ("사이즈 측정 가이드 Outwear Top Dress Bottom Acc Coat Parka Jacket & Blazer "
            "Jumper & Blouson Sleeveless Short Sleeve Long Sleeve Shirt 1/2 Shirt")
    size = menu + " 허리 42cm"
    products = {str(i): {"f": [menu, size], "s": "shop"} for i in range(15)}
    tidy_description_lines(products)
    assert products["0"] == {"f": [size], "s": "shop"}


def test_charset_tag_is_removed_preserving_adjacent_text_and_brackets():
    text = 'Polyester 100% <meta charset="utf-8"> <FABRIC DETAIL>'
    products = {"shirt": {"t": text, "s": "ocr"}}
    tidy_description_lines(products)
    assert products["shirt"] == {"t": "Polyester 100% <FABRIC DETAIL>", "s": "ocr"}
