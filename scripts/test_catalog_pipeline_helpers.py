"""저장 상품의 짧은 근거로 검사하는 파이프라인 단위 테스트."""

from bs4 import BeautifulSoup
import pytest

import build_styles as styles
import crawl_cafe24 as cafe
import export_app_data as app
import product_desc as desc
import refine_items as refine
import sibling_items as sibling
import size_from_ocr as size
import tag_items as tags
import verify_data as verify


# beyond-closet 10750·11120·8799·8932와 till-i-die 7146의 저장 OCR 및 옵션.
KNIT_HEAD = "gir & 사이즈(07) 어깨넓이 가슴단면 소매길이 총장"
KNIT_LABELS = ["어깨", "가슴", "소매길이", "총장"]
KNIT_ROWS = ["MEDIUM", "fee: 28 63 64 72"]
KNIT_OPTIONS = "MEDIUM(95-100) | LARGE(100-105)"
HUNTER_HEAD = "사이즈 총기장 어깨단면 가슴단면 소매길이 소매단면"
HUNTER_ROWS = ["66", "FREE (뒷목점 기준) 56 63.5 55 14.5"]
ENGLISH_HEAD = "LENGTH SHOULDER CHEST SLEEVES"  # dnsr 2177
ROLA_HEAD = "SIZE TOTAL SHOULDER CHEST HEM SLEEVE SLEEVE SLEEVE"
ROLA_QUAL = "LENGTH WIDTH GIRTH -AROUND LENGTH AROUND OPENING"
ROLA_BROKEN = "FREE = 32 38 78 77 36 29 23"  # rolarola 6076


def test_template_labels():
    assert size._tpl_labels(KNIT_HEAD) == KNIT_LABELS
    assert size._tpl_labels("사이즈 오차") == []


def test_template_blocks():
    text = "\n".join([KNIT_HEAD, *KNIT_ROWS, "* 사이즈 실측 오차가 발생할 수 있습니다.", "LARGE"])
    assert list(size._tpl_blocks(text)) == [(KNIT_HEAD, KNIT_ROWS)]


def test_template_rows():
    assert size._tpl_rows(KNIT_ROWS) == [("MEDIUM", ["28", "63", "64", "72"])]
    assert size._tpl_rows(KNIT_ROWS[1:]) == []


def test_template_learn_and_read():
    # 틀 검증을 위해 저장 머리줄에 정상 칸 너비의 M 줄을 붙인다.
    text = KNIT_HEAD + "\nM 54 63 64 72"
    group = "beyond-closet"
    assert size._tpl_learn({group: [text, KNIT_HEAD + "\nM 54 63 64"]}) == {
        (group, 4): (KNIT_LABELS, 1, 1.0)
    }
    assert size._tpl_read(text, group, size._tpl_learn({group: [text]})) is None
    templates = size._tpl_learn({group: [text] * size._TPL_MIN_SEEN})
    assert size._tpl_read(text, group, templates) == (
        ["M"], dict(zip(KNIT_LABELS, [[54], [63], [64], [72]]))
    )


def test_template_agreement():
    got = (["M"], {"가슴": [63], "총장": [72]})
    assert size._tpl_agree(got, {"size_names": ["s", "m"], "sizes": {
        "가슴": [61, 62], "총장": [70, 73]
    }}) is True
    assert size._tpl_agree(got, {"sizes": {"가슴": [63]}}) is None
    assert size._tpl_agree(got, {"sizes": {"가슴": [63], "총장": [74]}}) is False
    assert size._lz_agree(got, {"sizes": {"가슴": [63], "총장": [74]}}) is None


def test_loose_header():
    assert size._lz_label("CHEST") == "가슴"
    assert size._lz_label("ㅅ어깨") == "어깨"
    assert size._lz_head(ENGLISH_HEAD, slots=True) == (["총장", "어깨", "가슴", "소매길이"], True, 4)
    assert size._lz_head("CHEST CHEST", slots=True) == (["가슴"], False, 2)
    assert size._lz_width((["M"], {"가슴": [48]}, 4)) == 4
    assert size._lz_width((["M"], {"가슴": [48]})) == 1


def test_loose_cells_and_row():
    assert size._lz_cell("056") == "56"
    assert size._lz_cell("-") is None
    assert size._lz_cell("가디건") is False
    assert size._lz_row("° 4 | | lake 056 61 64 79") == (None, ["56", "61", "64", "79"])
    assert size._lz_row("MEDIUM - 65 78.5 76") == ("M", [None, "65", "78.5", "76"])
    assert size._lz_row("가디건 46.9 42.5 46.3 62.2 14.6") is None  # till-i-die 7064


def test_loose_blocks_and_rows():
    text = "\n".join([HUNTER_HEAD, *HUNTER_ROWS, "측정 방법에 따라 오차가 발생합니다."])
    labels = ["총장", "어깨", "가슴", "소매길이", "소매단"]
    assert list(size._lz_blocks(text)) == [(HUNTER_HEAD, labels, True, HUNTER_ROWS)]
    assert size._lz_rows(HUNTER_ROWS) == [("FREE", ["66", "56", "63.5", "55", "14.5"])]
    assert size._lz_rows(HUNTER_ROWS[1:]) == []


def test_loose_options_and_proportions():
    assert size._lz_opt_names(KNIT_OPTIONS) == ["M", "L"]
    assert size._lz_opt_names("S | M | L | XS_short P1 | S_short P2 | M_short P3") == []  # drawfit 4348
    assert size._lz_sane({"어깨": [28], "가슴": [63]}, 1) is False
    assert size._lz_sane({"어깨": [None], "가슴": [63]}, 1) is True


def test_rolarola_parts_and_cells():
    assert size._rr_parts(ROLA_HEAD) == ["TOTAL", "SHOULDER", "CHEST", "HEM", "SLEEVE", "SLEEVE", "SLEEVE"]
    assert size._rr_parts("SIZE TOTAL UNKNOWN CHEST") is None
    assert size._rr_quals(ROLA_QUAL) == ["LENGTH", "WIDTH", "GIRTH", "AROUND", "LENGTH", "AROUND", "OPENING"]
    assert size._rr_row(ROLA_BROKEN, 7) is None
    assert size._rr_row("FREE 52 38 78 77 36 29 23", 7) == ("FREE", ["52", "38", "78", "77", "36", "29", "23"])
    assert size._rr_ranges("Pants")["밑단"] == (8, 60)
    assert size._rr_ranges("Skirts")["밑단"] == (25, 200)


@pytest.mark.parametrize(("helper", "raw", "expected"), [
    pytest.param(size._head_canon, "BRIM", "챙길이", id="cap-brim"),
    pytest.param(size._head_canon, "MODEL HEIGHT", None, id="head-model"),
    pytest.param(size._lv_label, "CHEST", "가슴", id="label-chest"),
    pytest.param(size._lv_label, "MODEL HEIGHT", None, id="label-model"),
    pytest.param(size._stack_label, "1.어깨", "어깨", id="stack-numbered"),
    pytest.param(size._stack_label, "66", None, id="stack-value"),
    pytest.param(size._row_cells, "One 58 64.5 72:3 25:5", ["58", "64.5", "72.3", "25.5"], id="siyazu-2929"),
    pytest.param(size._row_cells, "One", [], id="row-name-only"),
    pytest.param(size.join_multiword, "Shoulder Width", "ShoulderWidth", id="shoulder-width"),
    pytest.param(size._gd_val, "785", 78.5, id="missing-decimal"),
    pytest.param(size._gd_val, "7O", None, id="unreadable-decimal"),
    pytest.param(size._manual_norm, "S (26~27)", "S", id="normal-name"),
    pytest.param(size._manual_tail, "S (26~27)", "", id="range-is-not-variant"),
    pytest.param(size._manual_tail, "XS_short P1", "P1", id="drawfit-4348-variant"),
    pytest.param(size._size_color, "PINK BEIGE", True, id="noirer-1948-color"),
    pytest.param(size._size_color, "PINK CARDIGAN", False, id="clothing-is-not-color"),
    pytest.param(size._name_row_bad, ["S", "M", "L"], False, id="dnsr-2177-options"),
    pytest.param(size._name_row_bad, ["S", "M", "M"], True, id="duplicate-names"),
    pytest.param(size._fill_alpha, ["S", "?", "L"], ["S", "M", "L"], id="one-hole"),
    pytest.param(size._fill_alpha, ["S", "?", "M"], None, id="inconsistent-ladder"),
    pytest.param(size._fill_number, ["34", "?", "38"], ["34", "36", "38"], id="minju-kim-1124-options"),
    pytest.param(size._fill_number, ["34", "?", "37"], None, id="fractional-size"),
    pytest.param(size._size_text, "medium(95-100)", "MEDIUM(95-100)", id="keep-size-range"),
    pytest.param(size._size_text, None, "", id="missing-option"),
    pytest.param(size._combo_rank, "S/M", 2, id="combined-size"),
    pytest.param(size._combo_rank, "M/S", None, id="descending-combination"),
    pytest.param(size.blank_stray_numbers, ["34", "36", "38"], ["34", "36", "38"], id="keep-eu-sizes"),
    pytest.param(size.blank_stray_numbers, ["34", "36", "250"], ["34", "36", ""], id="drop-shoe-size"),
])
def test_ocr_fields(helper, raw, expected):
    assert helper(raw) == expected


def test_ocr_row_name():
    assert size._row_name_ok("OS")  # aeae 168
    assert not size._row_name_ok("61 / 26 / 45")  # dnsr 2177, 이름 없는 값 줄


def test_template_reader_skips_english_header_without_size_marker():
    # dnsr 2177의 영문 머리줄은 매장 틀 읽기의 시작 표지인 「사이즈」가 없다.
    # 가슴 열은 영문 표를 읽는 _lz_head 쪽에서 확인한다.
    text = f"{ENGLISH_HEAD}\nS 60 43 48 62"
    templates = {("top", 4): (["총장", "어깨", "가슴", "소매길이"], 5, 1)}
    assert list(size._tpl_blocks(text)) == []
    assert size._tpl_read(text, "top", templates) is None


def test_size_cells_disagree():
    cells = {"가슴": [46.3, 46.3], "소매길이": [62.2, 26], "총장": [46.9, None]}
    assert size._clash(cells, 0, 1) == ["소매길이"]
    assert size._mergeable(cells, 0, 1) is False
    assert size._mergeable({"총장": cells["총장"]}, 0, 1) is True


def test_verified_pipe_keeps_only_exact_width():
    text = "CHEST | 45 | 48\nLENGTH | 61 | 63\nSHOULDER | 26"
    labels = {"CHEST": "가슴", "LENGTH": "총장", "SHOULDER": "어깨"}
    assert size._verified_pipe(text, labels, 2) == [{"가슴": [45, 48], "총장": [61, 63]}]
    assert size._verified_pipe(text, labels, 3) == []


# as-if-calie 542 상세 실측, 1961 저장표. 상품 행의 메타데이터를 재구성한다.
JACKET = "TASSEL LEATHER JACKET BLACK"
JACKET_TABLE = {"총장": [63, 65], "어깨너비": [54, 55], "가슴단면": [65, 66.5]}
JACKET_URL = "https://asif-calie.com/product/tassel-leather-jacket-black/542/"


@pytest.mark.parametrize(("helper", "args", "expected"), [
    pytest.param(cafe._med_of, (JACKET_TABLE, ["어깨너비"], 54, 55), 54.5, id="median-inclusive"),
    pytest.param(cafe._med_of, (JACKET_TABLE, ["어깨너비"], 56, 90), None, id="median-out-of-range"),
    pytest.param(cafe.waist_span, ({"waist": [61]},), None, id="single-waist"),
    pytest.param(cafe.waist_span, ({"waist": [61, 64]},), (30.5, 32), id="waist-circumference"),
    pytest.param(cafe.top_length, (JACKET_TABLE,), 64, id="jacket-length"),
    pytest.param(cafe.top_length, ({"총장": [None, 121]},), None, id="invalid-top-length"),
    pytest.param(cafe.shoulder_width, (JACKET_TABLE,), 54.5, id="jacket-shoulder"),
    pytest.param(cafe._all_options_soldout, ({"options": ["S", "M"], "soldout_options": ["S", "M"]},), True, id="all-sold-out"),
    pytest.param(cafe._all_options_soldout, ({"options": ["S", "M"], "soldout_options": ["M"]},), False, id="one-available"),
    pytest.param(cafe._all_options_soldout, ({},), False, id="no-stock-evidence"),
    pytest.param(cafe._aside_off, ("Fitted Half Top (Black&White)",), "Fitted Half Top  ", id="aakam-574-color-aside"),
    pytest.param(cafe._aside_off, ("Fitted Half Top (반팔 상의)",), "Fitted Half Top (반팔 상의)", id="keep-translation"),
    pytest.param(cafe.strip_trailing_color, ("TASSEL LEATHER JACKET - BLACK",), "TASSEL LEATHER JACKET", id="strip-jacket-color"),
    pytest.param(cafe.strip_trailing_color, ("TASSEL - BLACK",), "TASSEL - BLACK", id="no-item-head"),
    pytest.param(cafe.clean_name_for_kind, ("[2PACK] Fitted Half Top (Black&White)",), "[2PACK] Fitted Half Top", id="aakam-574-kind"),
    pytest.param(cafe._table_range, ("33-47",), [33, 47], id="doucan-waist-range"),
    pytest.param(cafe._table_range, ("47-33",), None, id="backwards-range"),
    pytest.param(cafe._known_label, ("뒷총장",), True, id="back-length"),
    pytest.param(cafe._known_label, ("추가금액",), False, id="price-is-not-label"),
    pytest.param(cafe._manual_product_key, (JACKET_URL,), ("asif-calie.com", "542"), id="jacket-url"),
    pytest.param(cafe._manual_product_key, (JACKET_URL + "?product_no=1961",), None, id="conflicting-number"),
    pytest.param(cafe.host_of, (JACKET_URL,), "asif-calie.com", id="shop-host"),
    pytest.param(cafe.registrable, ("asif-calie.com",), "asif-calie.com", id="two-part-host"),
    pytest.param(cafe.shop_host, ("https://www.asif-calie.com/product/detail.html?product_no=542",), "asif-calie.com", id="www-shop"),
    pytest.param(cafe._url_stem, (JACKET_URL,), "/product/tassel-leather-jacket-black", id="title-url"),
    pytest.param(cafe._url_stem, ("https://asif-calie.com/product/detail.html?product_no=542",), "", id="numeric-url"),
    pytest.param(cafe._norm_name, ("Fitted Half Top (Black&White)",), "fittedhalftopblackwhite", id="dedupe-name"),
    pytest.param(cafe._code_shape, ("TIWT02JP04",), "AAAA99AA99", id="till-i-die-7146-code"),
    pytest.param(cafe._kid_key, (JACKET + " [KIDS]",), "tassel leather jacket black", id="remove-kid-label"),
    pytest.param(cafe._option_parts, ("BLACK-M",), (["M"], ["BLACK"]), id="option-parts"),
    pytest.param(cafe._option_parts, ("",), ([], []), id="empty-option"),
    pytest.param(cafe._variant_set, (["BLACK-M", "BLACK-S"],), frozenset({"BLACK"}), id="dedupe-color-options"),
    pytest.param(cafe._variants_differ, (frozenset({"BLACK"}), frozenset({"PINK"})), True, id="disjoint-color-options"),
    pytest.param(cafe._variants_differ, (frozenset(), frozenset({"PINK"})), False, id="unknown-variants"),
    pytest.param(cafe.size_starts_at_m, (["MEDIUM", "LARGE"],), True, id="beyond-closet-8932-options"),
    pytest.param(cafe.size_starts_at_m, (["S", "M", "L"],), False, id="dnsr-2177-size-start"),
    pytest.param(cafe.cate_gender, (["MEN", "MEN"],), "MENSWEAR", id="dnsr-2177-men"),
    pytest.param(cafe.cate_gender, (["ALL", "TOPS"],), None, id="aeae-168-unknown-gender"),
    pytest.param(cafe.cate_says_women_solo, ("WOMEN 26SUMMER",), False, id="drawfit-4348-not-solo-label"),
    pytest.param(cafe.unspace_cate, ("W O M E N",), "WOMEN", id="spaced-category"),
    pytest.param(cafe.says_gender, ("NOIRER FOR WOMEN",), True, id="noirer-1948-women"),
    pytest.param(cafe.season_in, ("23 S/S 시즌 새롭게 선보이는 크롭 티셔츠입니다.",), "23SS", id="aeae-168-season"),
    pytest.param(cafe.season_in, ("TOPS",), "", id="no-season"),
    pytest.param(cafe._jacket_refine, ("노맨틱 스키 파카 디테일 플리스 집업 네이비",), "플리스", id="beyond-closet-8932-fleece"),
    pytest.param(cafe._jacket_refine, (JACKET,), None, id="undifferentiated-jacket"),
    pytest.param(cafe._hood_refine, ("코위찬 집업 니트 후디",), "후드집업", id="knit-zip-hood"),
    pytest.param(cafe._hood_refine, (JACKET,), None, id="no-hood"),
    pytest.param(cafe._twin_keep, ({"status": "ON_SALE", "price": "39000", "product_no": "574"},), (True, True, -39000, 574), id="aakam-574-offer"),
])
def test_cafe24_catalog_fields(helper, args, expected):
    assert helper(*args) == expected


def test_model_table_header():
    def table(cells):
        return BeautifulSoup("<table><tr>" + "".join(f"<th>{c}</th>" for c in cells)
                             + "</tr></table>", "html.parser").table

    # as-if-calie 1961의 상세에는 모델 허리와 옷 허리가 따로 있다.
    assert cafe._model_size_table(table(["MODEL", "HEIGHT", "BUST", "WAIST", "HIP"]))
    assert not cafe._model_size_table(table(["WAIST", "LENGTH", "THIGH", "HEM"]))


def test_gender_basis_and_denim_refinement(monkeypatch):
    why = []
    assert cafe._why(why, "category", "MENSWEAR") == "MENSWEAR"
    assert why == ["category"]
    assert cafe._why(None, "category", "MENSWEAR") == "MENSWEAR"
    monkeypatch.setattr(cafe, "_PREV_TAGS", {})
    assert cafe._pants_refine("PARACHUTE CARGO PANTS LEMON", JACKET_URL) is None


DNSR_FABRIC = "Cotton 95%, Span 5%"  # dnsr 2177 OCR
AEAE_FABRIC = "COTTON 100%"  # aeae 168 상세
JACKET_FABRIC = "SHELL : POLYURETHANE 100% LINING : POLYESTER 100%"  # as-if-calie 542 상세
DNSR_MATERIAL = {"p": "겉감", "v": [["코튼", 95], ["스판덱스", 5]]}


def test_description_clues_and_noise():
    assert desc.says_clothes(AEAE_FABRIC)
    assert not desc.says_clothes("Payment & Shipping Exchange & Returns")  # till-i-die 7064
    assert desc._is_table("36 / 43 / 17 / 46")  # aeae 168
    assert not desc._is_table(AEAE_FABRIC)
    assert desc._is_scale("신축성 없음 보통 있음")
    assert not desc._is_scale("신축성 좋음")
    feature = "세미 오버핏으로 여유로운 실루엣 연출"  # beyond-closet 8932
    assert desc._fact_like(feature)
    assert not desc._fact_like("측정 방식에 따라 오차가 발생할 수 있습니다.")
    assert desc._name_norm("  " + JACKET.replace(" ", "  ") + " ") == JACKET
    assert desc.sentences(feature + ".\n" + AEAE_FABRIC) == [feature + ".", AEAE_FABRIC]
    assert desc.drop_lines(feature + "\n" + AEAE_FABRIC, {feature}) == AEAE_FABRIC


def test_description_material_parsing():
    assert desc._ocr_cell_fiber(["COT", "TON"]) == "코튼"
    assert desc._ocr_cell_fiber(["POLYETER"]) is None
    assert desc._ocr_row(DNSR_FABRIC) == DNSR_MATERIAL["v"]
    assert desc._ocr_row("Cotton 95%") == []
    assert desc._strict_fiber("Polyurethane") == "스판덱스"
    assert desc._strict_fiber("UNKNOWN") is None
    assert desc._strict_row(DNSR_FABRIC, 0, False) == ({"코튼": 9500, "스판덱스": 500}, len(DNSR_FABRIC))
    assert desc._strict_row("Cotton 95", 0, False) is None
    assert desc._mix_fiber_after("95% Cotton", 3, False) == ("코튼", 10)
    assert desc._mix_fiber_after("95% unknown", 3, False) == (None, 3)
    assert desc._pct(95.0) == "95"
    assert desc._pct(46.5) == "46.5"


def test_description_repeated_material():
    assert desc._blend_split(JACKET_FABRIC) == [
        ("SHELL", " POLYURETHANE 100% "), ("LINING", " POLYESTER 100%")
    ]
    assert desc._fibers(DNSR_FABRIC) == {"스판덱스", "코튼"}
    assert desc._pairs(DNSR_FABRIC) == {("스판덱스", "5"), ("코튼", "95")}
    assert desc._blend_segments(DNSR_FABRIC) == ["cotton95span5"]
    assert desc._blend_segments(AEAE_FABRIC) == []
    assert [(JACKET_FABRIC[a:b].strip(), label) for a, b, label, _ in desc._blend_spans(JACKET_FABRIC)] == [
        ("SHELL : POLYURETHANE 100%", "shell"), ("LINING : POLYESTER 100%", "lining")
    ]
    assert desc.comp_runs(DNSR_FABRIC) == [(0, len(DNSR_FABRIC), "cotton #%, span #%")]
    assert desc.comp_runs(AEAE_FABRIC) == []
    assert desc._run_agrees(DNSR_FABRIC, [DNSR_MATERIAL])
    assert not desc._run_agrees(DNSR_FABRIC, [])


def test_template_comparison_preserves_decimal_composition():
    # insane-garage 1000001616 저장 상세의 혼용률.
    raw = "COTTON 46.5% MODAL 46.5% SPAN 7%"
    assert desc._pairs(raw) == {
        ("코튼", "46.5"), ("모달", "46.5"), ("스판덱스", "7")
    }
    assert desc._pairs("46.50% COTTON 46.50% MODAL 7.0% SPAN") == desc._pairs(raw)
    assert desc._blend_segments(raw) == ["cotton46.5modal46.5span7"]
    assert desc._blend_segments("COTTON 9.5% MODAL 90.5%") != desc._blend_segments("COTTON 95% MODAL 905%")
    keys = set(desc._blend_segments(raw))
    assert desc.drop_blend_template(raw, keys, False) == raw
    own = "COTTON 46.25% MODAL 46.75% SPAN 7%"
    assert desc.drop_blend_template(f"{raw}\n별도 표기\n{own}", keys, False).strip() == f"별도 표기\n{own}"


def test_decimal_composition_preserved_in_material_and_description():
    raw = "COTTON 46.5% MODAL 46.5% SPAN 7%"
    mat = [{"p": "", "v": [["코튼", 46.5], ["모달", 46.5], ["스판덱스", 7]]}]
    assert desc.mix(raw)[0] == mat
    assert desc.blend(raw) == mat
    parts = desc.material_parts(raw)
    assert parts == {"겉감": raw}
    assert desc.head_of(parts, mat) == raw
    assert desc._run_agrees(raw, mat)
    assert desc.comp_runs(raw) == [(0, len(raw), "cotton #% modal #% span #%")]
    assert not desc.mix("COTTON 46.5% MODAL 46.4% SPAN 7%")[0]
    assert not desc.material_parts("COTTON 46.5% MODAL 46.4% SPAN 7%")
    assert desc.material_parts("POLYESTER 100%\nCOTTON 95.5% SPAN 4.5%") == {"겉감": "POLYESTER 100%"}
    assert desc.clean(raw, mat=[]) == raw
    with_note = f"{raw} 블랙만 안감이 있어요."
    assert with_note in desc.clean(with_note, mat=mat)


def test_ocr_fiber_typo_guards():
    assert desc._edit1("coton", "cotton", 1)
    assert not desc._edit1("coton", "polyester", 1)
    assert desc._mix_fuzzy("COTON") == "코튼"
    assert desc._mix_fuzzy("SPAN") is None
    assert desc._mix_fuzzy_long("POLYESTR") == "폴리에스터"
    assert desc._mix_fuzzy_long("POLYEST3R") is None
    assert desc.ocr_fix("COT TON 1O0%").strip() == AEAE_FABRIC
    assert desc.ocr_fix("2XL") == "2XL"


def test_tag_lexical_guards():
    assert tags._is_hangul("플리스")
    assert not tags._is_hangul("FREE")
    assert tags.compile_alias("cotton").search("cotton100%")
    assert not tags.compile_alias("cotton").search("cottonwood")
    assert tags.compile_alias("면").search("면 100%")  # ader-error 1 정보
    assert not tags.compile_alias("면").search("전면 가죽 테트리스 로고 패치")
    assert tags._fiber_guess("COWHIDE") == "소가죽"
    assert tags._fiber_guess("Lambswool") == "울"
    assert tags._fiber_guess("COTTON") is None


def test_tag_source_lines():
    feature = "전면에 큼직한 케이블 디테일을 더해 클래식하면서도 확실한 포인트 완성"  # beyond-closet 11120
    assert tags.store_sentences(feature + "\n" + AEAE_FABRIC) == {feature}
    assert tags.without_lines(feature + "\n" + AEAE_FABRIC, frozenset({feature})) == AEAE_FABRIC
    assert tags.quality_of(
        feature + " 면과 아크릴 혼방 원사로 제작되어 부드러움과 내구성을 동시에 갖춘 니트"
        " 어깨 라인에 코팅된 금장 단추 여밈을 적용해 고급스럽고 세련된 무드 연출"
    ) == "ok"
    assert tags.quality_of(AEAE_FABRIC) == "too_short"
    assert not tags._gibberish(DNSR_FABRIC)
    assert tags._gibberish("«SS. * _.§")  # aeae 168 사진 글자
    assert tags.is_representative_part(DNSR_MATERIAL)
    assert not tags.is_representative_part({"p": "안감", "v": DNSR_MATERIAL["v"]})
    assert tags._decisive_fiber(DNSR_MATERIAL) == "코튼"
    assert tags._decisive_fiber({"v": [["코튼", 50], ["스판덱스", 50]]}) == ""
    assert tags._decisive_fiber({"v": [["코튼", 49]]}) == ""


def test_reviews_and_other_garment_evidence():
    review = "13 좀 긴듯한데 외드팬츠 필요해서 구매했어요 막 입기 좋아요 [1] 네이버 페이 구매자 | 21.02.01"  # siyazu 131
    assert "외드팬츠" not in tags.strip_reviews(review)
    assert tags.strip_reviews(AEAE_FABRIC) == AEAE_FABRIC
    assert tags.strip_styling_suggestion("슬림핏 실루엣으로 데님과 매치") == "슬림핏 실루엣으로 데님과 매치"
    assert "슬림" not in tags.strip_scale_bar("슬림해 보이는")
    assert tags.denim_evidence_text("데님 원단 특성상 이염이 있을 수 있습니다.") == ""
    assert tags.denim_evidence_text("데님 트러커 자켓") == "데님 트러커 자켓"  # ader-error 1


def test_refine_item_sources():
    assert refine.min_measure(JACKET_TABLE, "총장") == 63
    assert refine.min_measure(JACKET_TABLE, "허리") is None
    evidence = {"sleeve_length": ["반팔"], "length": ["맥시", "롱기장"]}
    rows = {JACKET_URL: {"tags": evidence}}
    assert refine.sleeve_tag(rows, JACKET_URL) == "반팔"
    assert refine.length_tag(rows, JACKET_URL) == "롱"
    evidence["sleeve_length"].append("롱슬리브")
    evidence["length"].append("미니")
    assert refine.sleeve_tag(rows, JACKET_URL) is None
    assert refine.length_tag(rows, JACKET_URL) is None
    photo = {JACKET_URL: {"sleeve": ["롱슬리브", 0.95], "item": ["재킷", 0.94]}}
    assert refine.photo_sleeve(photo, JACKET_URL) == "롱슬리브"
    assert refine.photo_item(photo, JACKET_URL) == "재킷"
    assert refine.photo_sleeve({}, JACKET_URL) is None
    assert refine.photo_item({}, JACKET_URL) is None
    assert refine.decide_length("스커트", 46, None) == "미니스커트"
    assert refine.decide_length("스커트", 78, None) == "롱스커트"
    assert refine.decide_length("스커트", None, None) == "스커트"


def test_style_color_and_material_conflicts():
    assert styles._all_color_words("PINK BEIGE")  # noirer 1948
    assert not styles._all_color_words("COTTON PINK")
    assert styles._fits("세미 오버핏으로 여유로운 실루엣 연출")
    assert styles._fits(JACKET) == frozenset()
    assert styles._material({"mat": [DNSR_MATERIAL]}) == {
        "겉감": (("스판덱스", 5.0), ("코튼", 95.0))
    }
    assert styles._material({"mat": [DNSR_MATERIAL, {"v": [["코튼", 100]]}]}) == {}
    assert not styles._mat_differs((("코튼", 95), ("스판덱스", 5)), (("코튼", 92), ("스판덱스", 8)))
    assert styles._mat_differs((("코튼", 95), ("스판덱스", 5)), (("코튼", 91), ("스판덱스", 9)))


def test_style_detail_requires_independent_evidence():
    row = {"target": "티셔츠", "size_source": "ocr", "mat": {"겉감": (("코튼", 100),)},
           "measure": {("OS", "가슴"): 43, ("OS", "총장"): 46}}  # aeae 168
    assert styles._matching_details(row, row)
    assert not styles._matching_details(row, dict(row, size_source="sibling"))
    assert not styles._matching_details(row, dict(row, measure={("OS", "가슴"): 43}))


def test_sibling_item_and_prefix():
    assert sibling._big_item(["티셔츠", "반팔"]) == "티셔츠"
    assert sibling._big_item(["토트백", "미니백"]) == ""
    assert sibling._split_prefix("[2PACK] Fitted Half Top (Black&White)") == (
        "[2PACK] Fitted Half Top (Black&White)", ""
    )
    assert sibling._split_prefix("") == ("", "")


def test_reviewed_styles_and_catalog_rows(tmp_path):
    path = tmp_path / "styles.csv"
    assert styles.read_style_groups(path) == {}
    header = "브랜드,상품번호,스타일\n"
    path.write_text(header + "aakam,574,574\naakam,575,574\n", encoding="utf-8-sig")
    assert styles.read_style_groups(path) == {"aakam": {"574": "574", "575": "574"}}
    path.write_text(header + "aakam,574,574\naakam,574,575\n", encoding="utf-8")
    with pytest.raises(ValueError, match="aakam/574"):
        styles.read_style_groups(path)
    path = tmp_path / "products_full.csv"
    assert verify.catalog_categories(path) == {}
    path.write_text("brand_slug,product_no,source_url,category_code\n"
                    f"as-if-calie,542,{JACKET_URL},outer\n", encoding="utf-8-sig")
    assert verify.catalog_categories(path) == {("as-if-calie", "542", JACKET_URL): "outer"}


def test_verify_named_measurements():
    assert verify.named_measurements([" s ", "m"], [54, 55]) == {"S": 54, "M": 55}
    assert verify.named_measurements(["S", "M"], [54, None]) == {"S": 54}
    assert verify.named_measurements(["S", "s"], [54, 55]) is None
    assert verify.named_measurements(["S"], [54, 55]) is None
    assert verify.named_measurements(["XS_short P1", "S_short P2"], [54, 55]) is None


def test_export_wash_and_colors():
    assert app.fold_finish({"finish_wash": ["피그먼트워싱", "텐타가공", "가먼트워싱"]}) == {
        "design_element": ["워싱"]
    }
    assert app.fold_finish({"finish_wash": ["텐타가공"]}) == {}
    assert app.named_colors("[2PACK] Fitted Half Top (Black&White)") == ["블랙", "화이트"]
    assert app.named_colors("Fitted Half Top (2PACK)") == []
    assert app.wash_of("black") == "블랙"
    assert app.wash_of("grey", "blue grey") == ""
    assert app._one_wash(["BLUE", "BLACK"]) == ("", True)
    assert app._one_wash(["BLACK", "BLACK"]) == ("블랙", False)


def test_export_material_parts():
    lining = {"p": "안감", "v": [["폴리에스터", 100]]}
    shell = {"p": "겉감", "v": [["폴리우레탄", 100]]}
    assert app.shell_part([lining, shell]) == shell
    assert app.shell_part([lining]) is None
    assert app.tidy_mat_parts([lining, shell, {"v": shell["v"]}]) == [lining, shell]
    assert app.tidy_mat_parts([lining]) == [lining]
    assert app.partial_material("가죽", "바시티", "Wool Varsity Jacket")
    assert not app.partial_material("가죽", "재킷", JACKET)


def test_export_size_rows_and_names():
    assert app._name_code("ADS-SKB301-20")  # ava-molli 541
    assert not app._name_code("BLACKWHITE")
    assert app._name_rank("36") < app._name_rank("38")
    assert app._name_rank("FREE") is None
    entry = {"sizes": {"총장": [65, None, 63]}, "size_names": ["M", "?", "S"],
             "size_keys": ["M", None, "S"]}
    assert app._tidy_rows(entry) == {
        "sizes": {"총장": [63, 65]}, "size_names": ["S", "M"], "size_keys": ["S", "M"]
    }
    assert app._tidy_rows({"sizes": {"총장": [None]}}) == {"sizes": {"총장": [None]}}


def test_explicit_option_keys_need_unique_evidence():
    assert size._explicit_size_names("OS") == ("FREE",)  # aeae 168
    assert size._explicit_size_names("1 size 29-30") == ("1",)  # rough-side
    assert size._explicit_size_names(None) == ()
    table = {"총장": [63, 65], "가슴": [65, 66.5]}  # as-if-calie 542
    names = [("S",), ("M",)]
    assert size._explicit_size_keys(names, table, names, "") == ["S", "M"]
    assert size._explicit_size_keys(names, table, [("1",), ("2",)], "") is None
    assert size._unsafe_size_order([("1",), ("2",)], ["1", "3"], ["1", "3"])
    assert size._unsafe_size_order([("S",)], ["Standard-S", "Long-S"], ["S"])
    assert not size._unsafe_size_order(names, ["S", "M"], ["S", "M"])


def test_export_neighbor_pairs():
    # 색이 다른 aakam 574·575·576을 가리키는 작은 이웃 색인.
    ids = ["aakam-574", "aakam-575", "aakam-576"]
    assert app.ax_pairs([1, 900, 2, 999, 3, 900, -1, 900, 0], ids, {"aakam-575"}) == [
        ["aakam-575", 0.9]
    ]
    assert app.ax_pairs([1, 0], ids, {"aakam-575"}) == []
