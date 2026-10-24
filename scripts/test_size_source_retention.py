from size_from_ocr import _can_replace_size_source, _drawfit_extend_rows, _keeps_size_cells


def test_source_replacement_requires_existing_cells_in_their_named_rows():
    old = {"총장": [78, 80], "가슴": [60, 62]}
    names = ["M", "L"]
    new = {"총장": [76, 78, 80], "가슴": [58, 60, 62], "어깨": [39, 40, 41]}
    assert _keeps_size_cells(new, ["S", "M", "L"], old, names)
    assert not _keeps_size_cells(new, ["S", "L", "M"], old, names)
    assert not _keeps_size_cells({"총장": [78, 80]}, names, old, names)
    assert not _keeps_size_cells({**old, "가슴": [60, None]}, names, old, names)
    assert not _keeps_size_cells(new, None, old, names)


def test_drawfit_retains_incomplete_first_shirt_row():
    text = """SIZE INFO
종장 어깨 가슴 소매통 소매
cm
M 78 58 63.5 25 STS)
L 79.5 60 66 25.5 58.5
XL 81 62 68.5 26 59.5
"""
    sizes = {"총장": [79.5, 81], "어깨": [60, 62], "가슴": [66, 68.5],
             "소매통": [25.5, 26], "소매길이": [58.5, 59.5]}
    names, result = _drawfit_extend_rows(text, ["L", "XL"], sizes, "M | L | XL")
    assert names == ["M", "L", "XL"]
    assert result["가슴"] == [63.5, 66, 68.5]
    assert result["소매길이"] == [None, 58.5, 59.5]
    assert _drawfit_extend_rows(text, ["L", "XL"], {**sizes, "총장": [70, 75]},
                                "M | L | XL")[0] == ["L", "XL"]


def test_drawfit_keeps_distinct_short_and_regular_rows():
    text = """(cm) 총장 허리 엉덩이 허벅지 밑단 밑위
P1(xs) 97 32.5 47 28 27.5 25.5
P2(s) 98 34.5 49 29 28.5 26
P3(M) 99 36.5 5. 30 29.5 26.5
(cm) 총장 허리 엉덩이 허벅지 밑단 밑위
R1(s) 103 34.5 48 28 27.5 25.5
R2(m) 104 36.5 50 29 28.5 26
R3(L) 105 38.5 52 30 29.5 26.5
"""
    names, result = _drawfit_extend_rows(text, ["R1", "R2", "R3"],
                                         {"총장": [103, 104, 105], "엉덩이": [48, 50, 52]},
                                         "S | M | L | XS_short P1 | S_short P2 | M_short P3")
    assert names == ["P1(XS)", "P2(S)", "P3(M)", "R1(S)", "R2(M)", "R3(L)"]
    assert result["총장"] == [97, 98, 99, 103, 104, 105]
    assert result["엉덩이"] == [47, 49, None, 48, 50, 52]


def test_drawfit_skips_unreliable_cells_in_the_last_shirt_row():
    text = """총장 어깨 가슴 소매통 소매
M 62.5 32 39.5 - -
L 63.5 34 42 - -
XL 64.5 36 44.5 7 :
"""
    names, result = _drawfit_extend_rows(text, ["M", "L"],
                                         {"총장": [62.5, 63.5], "어깨": [32, 34], "가슴": [39.5, 42]},
                                         "M | L | XL")
    assert names == ["M", "L", "XL"]
    assert result == {"총장": [62.5, 63.5, 64.5], "어깨": [32, 34, 36], "가슴": [39.5, 42, 44.5]}

def test_a_thin_table_without_anchored_rows_does_not_block_other_sources():
    assert _can_replace_size_source({"총장": [65, 67], "가슴": [58, 60]}, ["M", "L"],
                                    {"허리": [30]}, None)


def test_a_matched_table_cannot_replace_existing_named_rows_or_labels():
    old = {"총장": [65, 67, 69], "가슴": [58, 60, 62]}
    new = {"총장": [65, 67], "어깨": [41, 43], "가슴": [58, 60]}
    assert not _can_replace_size_source(new, ["M", "L"], old, ["M", "L", "XL"])
    extra = {**old, "어깨": [41, 43, 45]}
    assert _can_replace_size_source(extra, ["M", "L", "XL"], old, ["M", "L", "XL"])
    same_rows_without_chest = {"총장": [65, 67, 69], "어깨": [41, 43, 45]}
    assert not _can_replace_size_source(same_rows_without_chest, ["M", "L", "XL"],
                                        old, ["M", "L", "XL"])


def test_areuban_keeps_confirmed_numbered_ocr_headers():
    from size_from_ocr import _extend_ocr_options

    row = {"brand_slug": "areuban", "category_code": "bottoms", "name": "팬츠"}
    old = {"source": "ocr", "size_names": None, "sizes": {"총장": [110, 111, 112], "허리": [38.5, 40.5, 42.5]}}
    text = "PRODUCT GUIDE\n5126(010) 5126(2) Size(3) Size (4)\n총장 110 111 112\n허리 38.5 40.5 42.5\n"
    opts = ["2", "BLACK", "3", "4"]
    assert _extend_ocr_options(old, row, [text], opts) == {**old, "size_names": ["2", "3", "4"]}
    assert _extend_ocr_options(old, row, [text], ["2", "4", "5"]) is old
    assert _extend_ocr_options(old, row, [text.replace("38.5", "39")], opts) is old
    manual = {**old, "source": "manual"}
    assert _extend_ocr_options(manual, row, [text], opts) is manual


def test_verified_wider_rows_keep_manual_values_with_exact_shared_sizes():
    from size_from_ocr import _merge_size_rows

    manual = {"source": "manual", "size_names": ["2", "4"],
              "sizes": {"총장": [70, 74], "가슴": [60, 65], "어깨": [None, 55]}}
    wider = {"size_names": ["4", "3", "2"],
             "sizes": {"총장": [74, 72, 70], "가슴": [65, 62.5, 60], "어깨": [55, 53, 51]}}
    merged = _merge_size_rows(manual, wider, ["2", "3", "4"])
    assert merged == {"source": "manual", "size_names": ["2", "3", "4"],
                      "sizes": {"총장": [70, 72, 74], "가슴": [60, 62.5, 65], "어깨": [None, 53, 55]}}
    assert _merge_size_rows(manual, wider, ["2", "4"]) is manual
    wider["sizes"]["총장"][0] = 73
    assert _merge_size_rows(manual, wider, ["2", "3", "4"]) is manual


def test_steady_rows_keep_readable_sizes_and_do_not_guess_a_damaged_axis():
    from size_from_ocr import _steady_size_rows

    old = {"source": "ocr", "size_names": ["1", "2", "3"],
           "sizes": {"총장": [74, 76, 78], "어깨": [51.5, 53, 54.5],
                     "가슴": [56.5, 59, 61.5], "소매길이": [59, 60, 61]}}
    text = ("1 총장 74 어깨 51.5 가슴 56.5 소매 59\n"
            "2 총장 76 어깨 53 가슴 59 소매 60\n"
            "3 총장 78 어깨 54.5 가슴 61.5 소매 61\n"
            "4 #2 80 어깨 56 가슴 64 소매 62")
    out = _steady_size_rows(old, text, ["1", "2", "3", "4"])
    assert out["size_names"] == ["1", "2", "3", "4"]
    assert out["sizes"]["총장"] == [74, 76, 78, None]
    assert out["sizes"]["가슴"] == [56.5, 59, 61.5, 64]
    assert _steady_size_rows(old, text.replace("78 어깨", "79 어깨"), ["1", "2", "3", "4"]) is old


def test_steady_matrix_uses_only_rows_in_the_same_table():
    from size_from_ocr import _steady_size_rows

    old = {"source": "manual", "size_names": ["4"],
           "sizes": {"총장": [72], "어깨": [55.5], "가슴": [64.5], "소매길이": [61]}}
    text = ("cm | 총장 어깨 가슴 소매 기성복\n"
            "1 66 51 57 58 95\n그 Tl LA 10) ^ ING\n3 70 54 62 60 105\n4 72 55.5 64.5 61 110")
    assert _steady_size_rows(old, text, ["1", "2", "3", "4"])["sizes"]["가슴"] == [57, 62, 64.5]
    assert _steady_size_rows(old, text.replace("64.5", "65"), ["1", "2", "3", "4"]) is old


def test_named_ocr_table_keeps_anchored_columns_and_adds_only_readable_cells():
    from size_from_ocr import _named_ocr_size_rows

    base = {"source": "ocr", "size_names": None,
            "sizes": {"어깨": [49, 51, 53], "가슴": [53, 55.5, 58],
                      "밑단": [49.5, 52, 54.5], "소매길이": [64.5, 66, 67.5],
                      "총장": [66, 67.5, 69]}}
    text = ("SIZE GUIDE\nM L XL 2XL\n3 어깨 49 51 53 55\n8 가슴 53 55.5 58 60.5\n"
            "¢ 밑단 49.5 52 54.5 5]\nd 소매기장 64.5 66 675 69\n0 총장 66 675 69 10.5")
    options = ["M", "L", "XL", "XXL"]
    got = _named_ocr_size_rows(base, "diafvine", text, options)
    assert got["size_names"] == ["M", "L", "XL", "2XL"]
    assert got["sizes"]["어깨"] == [49, 51, 53, 55]
    assert got["sizes"]["소매길이"] == [64.5, 66, 67.5, 69]
    assert got["sizes"]["밑단"] == [49.5, 52, 54.5, None]
    assert got["sizes"]["총장"] == [66, 67.5, 69, None]
    assert _named_ocr_size_rows(base, "diafvine", text.replace("55.5", "56"), options) is base


def test_named_ocr_does_not_assign_an_unconfirmed_existing_cell_or_add_a_jump():
    from size_from_ocr import _named_ocr_size_rows

    old = {"source": "ocr", "size_names": None, "sizes": {
        "어깨": [49, 51, 53], "가슴": [53, 55, 57], "소매길이": [65, 66, 67], "총장": [66, 68, 70]}}
    text = ("S M L XL\nSHOULDER 49 51 53 55\nCHEST 53 55 57 59\n"
            "SLEEVE 65 66 67 68\nLENGTH 66 68 70 125")
    options = ["S", "M", "L", "XL"]
    result = _named_ocr_size_rows(old, "andersson-bell", text, options)
    assert result["sizes"]["총장"] == [66, 68, 70, None]
    assert _named_ocr_size_rows(old, "andersson-bell", text.replace("70 125", "70:5 125"), options) is old


def test_exact_ocr_links_rows_and_adds_only_options_with_source_values():
    from size_from_ocr import _fill_exact_ocr

    old = {"source": "ocr", "size_names": None,
           "sizes": {"어깨": [51, 53, 55], "가슴": [61, 63, 65],
                     "소매길이": [64, 65, 66], "총장": [60, 62, 64]}}
    row = {"category": "Outerwear", "category_code": "outer", "name": "자켓"}
    text = """S M L XL XXL
SHOULDER 51 53 55 5 59
CHEST 61 63 65 67 69
ARM 64 65 66 66.5 67
LENGTH 60 62 64 65 67"""
    filled = _fill_exact_ocr(old, row, text, ["S", "M", "L", "XL"])
    assert filled["size_names"] == ["S", "M", "L", "XL"]
    assert filled["sizes"] == {"어깨": [51, 53, 55, None], "가슴": [61, 63, 65, 67],
                               "소매길이": [64, 65, 66, None], "총장": [60, 62, 64, 65]}
    assert _fill_exact_ocr(old, row, text, ["M", "L", "XL"]) is old
    assert _fill_exact_ocr(old, row, text.replace("61 63 65", "61 63 66"), ["S", "M", "L", "XL"]) is old
    assert _fill_exact_ocr(old, row, text, ["S", "M", "L", "XL [품절]"])["size_names"] == ["S", "M", "L"]
    assert _fill_exact_ocr(old, {**row, "status": "SOLD_OUT"}, text, ["S", "M", "L", "XL"]) is old


def test_exact_ocr_keeps_named_values_and_rejects_conflicting_tables():
    from size_from_ocr import _fill_exact_ocr

    old = {"source": "ocr", "size_names": ["M", "L"],
           "sizes": {"어깨": [49, 51], "총장": [66, 68], "가슴": [None, 55]}}
    row = {"category": "Tops", "category_code": "tops", "name": "셔츠"}
    text = """(cm) 어깨 가슴 총장
M SIZE 49 53 66
Ｌ SIZE 51 55 68
XL SIZE 53 57 70"""
    options = ["M", "L", "XL"]
    assert _fill_exact_ocr(old, row, text, options)["sizes"] == {
        "어깨": [49, 51, 53], "총장": [66, 68, 70], "가슴": [53, 55, 57]}
    assert _fill_exact_ocr(old, row, text + "\n\n" + text.replace("53 57 70", "53 58 70"), options) is old
    assert _fill_exact_ocr(old, row, text.replace("49 53 66", "49 53 65"), options) is old
    assert _fill_exact_ocr(old, row, text.replace("가슴", "가슴둘레"), options) is old
    assert _fill_exact_ocr(old, row, text + "\n가슴 둘레 110 이하", options)["size_names"] == options
    manual = {**old, "source": "manual"}
    assert _fill_exact_ocr(manual, row, text, options) is manual
    assert _fill_exact_ocr(old, {**row, "name": "셔츠 스커트 세트"}, text, options) is old

    top = "(cm) 총장 어리 가슴\nM 66 49 53\nL 68 51 55\nXL 70 53 57"
    current = {**old, "sizes": {"총장": [66, 68], "가슴": [53, 55]}}
    assert _fill_exact_ocr(current, row, top, options) is current


def test_exact_ocr_skips_axes_without_a_checked_range(monkeypatch):
    from size_from_ocr import RANGES, _exact_ocr_tables

    monkeypatch.delitem(RANGES, "뒤밑위", raising=False)
    text = "사이즈 허리 허벅지 총장 뒤밑위\nS 34 29 100 38\nM 36 30 102 39"
    assert list(_exact_ocr_tables(text)) == [
        (["S", "M"], {"허리": [34, 36], "허벅지": [29, 30], "총장": [100, 102]})
    ]


def test_exact_ocr_checks_stock_for_each_option_and_preserves_old_rows():
    from size_from_ocr import _exact_buyable_options, _fill_exact_ocr

    old = {"source": "ocr", "size_names": ["M", "L"],
           "sizes": {"어깨": [49, 51], "총장": [66, 68], "가슴": [None, 55]}}
    row = {"category": "Tops", "category_code": "tops", "name": "셔츠"}
    text = """(cm) 어깨 가슴 총장
M 49 53 66
L 51 55 68
XL 53 57 70"""
    options = ["NAVY-M", "BLACK-M", "BLACK-L", "BLACK-XL"]
    stock = _exact_buyable_options(options, ["NAVY-M", "BLACK-M"])
    filled = _fill_exact_ocr(old, row, text, options, buyable=stock)
    assert filled["size_names"] == ["M", "L", "XL"]
    assert filled["sizes"] == {"어깨": [49, 51, 53], "총장": [66, 68, 70], "가슴": [None, 55, 57]}
    stock = _exact_buyable_options(options, ["NAVY-M", "BLACK-XL"])
    filled = _fill_exact_ocr(old, row, text, options, buyable=stock)
    assert filled["size_names"] == ["M", "L"]
    assert filled["sizes"]["가슴"] == [53, 55]
    assert _fill_exact_ocr(old, row, text, options, buyable=[]) is old



def test_exact_ocr_reads_stock_marker_before_surcharge():
    from size_from_ocr import _exact_buyable_options

    assert _exact_buyable_options(["M", "L [품절] (+KRW 50,000)", "XL (+KRW 10,000)"], ["XL"]) == {"M"}


def test_exact_ocr_does_not_use_short_stock_for_the_plain_size():
    from size_from_ocr import _exact_buyable_options

    options = ["XS", "S", "(SHORT) XS", "S (LONG)"]
    assert _exact_buyable_options(options, ["XS"]) == {"S"}
