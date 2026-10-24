from size_from_ocr import color_base, lend_sibling_sizes


def test_color_base_keeps_meaningful_tokens():
    bare = color_base("Oxford Shirt [BLACK]")
    assert color_base("[RE-STOCK] Oxford Shirt (WHITE)") == bare
    assert color_base("Oxford Shirt [LIGHT BLUE] [당일배송]") == bare
    assert color_base("Oxford Shirt [애쉬베이지]") == bare
    assert color_base("Oxford Shirt (아이블랙)") == color_base("Oxford Shirt (아이레드)")
    assert color_base("Oxford Shirt [GREY CHECK]") == color_base("Oxford Shirt [YELLOW CHECK]")
    assert color_base("Oxford Shirt [GREY CHECK]") != bare
    for marker in ("[MEN]", "(WOMEN)", "[SAMPLE]", "[SIZE 2]", "[COLLECTION LINE]",
                   "[24FW]", "24FW", "[2PACK]", "[V2]", "[WHITE LABEL]", "[D]"):
        assert color_base(f"{marker} Oxford Shirt [WHITE]") != bare
    assert color_base("DV.LOT 724 [MEN] JACKET BLACK") != color_base(
        "DV.LOT 724 [WOMEN] JACKET WHITE"
    )
    assert color_base("DV.LOT 724 JACKET BLACK") == color_base("DV.LOT 724 JACKET WHITE")
    assert color_base("25FW Oxford Shirt WHITE") != color_base("24FW Oxford Shirt BLACK")


def test_lending_uses_price_and_full_size_options_and_preserves_own_tables():
    def row(url, color, **fields):
        return {"brand_slug": "shop", "source_url": url, "name": f"Oxford Shirt [{color}]",
                "category": "Shirts", "price": "50000", "options": "S | M", **fields}

    rows = [
        row("wrong-option", "NAVY"),
        row("wrong-price", "GREY", list_price="60000"),
        row("wrong-sale", "RED", sale_price="40000"),
        row("donor", "BLACK"),
        row("recipient", "WHITE"),
        row("own", "GREEN"),
        row("excluded", "BLUE"),
    ]
    wrong_table = {"source": "html", "size_names": ["M", "L"], "sizes": {"가슴": [60, 65]}}
    table = {"source": "html", "size_names": ["S", "M"], "sizes": {"가슴": [53, 55]}}
    own_table = {"source": "ocr", "size_names": ["S", "M"], "sizes": {"가슴": [52, 54]}}
    out = {"wrong-option": wrong_table, "donor": table, "own": own_table}
    full_opts = {"wrong-option": ["M", "L"], "recipient": ["WHITE-S", "WHITE-M [SOLD OUT]"]}
    assert lend_sibling_sizes(rows, out, {"excluded"}, full_opts) == 1
    assert out["recipient"]["sibling_of"] == "donor"
    assert out["own"] is own_table
    out["recipient"]["sizes"]["가슴"][0] = 0
    assert table["sizes"]["가슴"] == [53, 55]
    assert {"wrong-price", "wrong-sale", "excluded"}.isdisjoint(out)


def test_lending_blocks_season_and_same_count_different_option_names():
    rows = [
        {"brand_slug": "shop", "source_url": url, "name": name,
         "category": "Shirts", "price": "50000", "options": options}
        for url, name, options in (
            ("donor", "Oxford Shirt BLACK", "1 | 2"),
            ("edition", "[24FW] Oxford Shirt GREY", "1 | 2"),
            ("different", "Oxford Shirt WHITE", "2 | 3"),
            ("gender", "Oxford Shirt BLUE", "1 (MEN) | 2 (MEN)"),
            ("empty-price", "Oxford Shirt PINK", "1 | 2"),
        )
    ]
    rows[-1]["price"] = ""
    out = {"donor": {"source": "ocr", "size_names": ["1", "2"], "sizes": {"가슴": [53, 55]}}}
    assert lend_sibling_sizes(rows, out, set(), {}) == 0
    assert set(out) == {"donor"}


def test_lending_picks_the_same_donor_after_reordering():
    for brand in ("shop", "rolarola"):
        rows = [
            {"brand_slug": brand, "source_url": url, "product_no": number,
             "name": f"Oxford Shirt [{color}]", "category": "Shirts", "price": "50000"}
            for url, number, color in (
                ("first", "9", "BLACK"), ("recipient", "10", "WHITE"), ("last", "11", "BLUE")
            )
        ]
        for order in (rows, rows[::-1]):
            out = {
                "first": {"source": "html", "size_names": ["S"], "sizes": {"가슴": [53]}},
                "last": {"source": "html", "size_names": ["S"], "sizes": {"가슴": [55]}},
            }
            assert lend_sibling_sizes(order, out, set(), {}) == 1
            assert out["recipient"]["sibling_of"] == "first"
            assert out["recipient"]["sizes"] == {"가슴": [53]}


def test_repair_names_uses_the_same_donor_after_reordering():
    from size_from_ocr import repair_names

    rows = {
        url: {"brand_slug": "shop", "product_no": number, "name": f"Oxford Shirt [{color}]"}
        for url, number, color in (
            ("first", "9", "BLACK"), ("recipient", "10", "WHITE"), ("last", "11", "BLUE")
        )
    }
    for order in (list(rows), list(reversed(rows))):
        names = {"first": ["S", "M"], "recipient": None, "last": ["1", "2"]}
        out = {url: {"source": "html", "size_names": names[url], "sizes": {"가슴": [53, 55]}}
               for url in order}
        repair_names(out, {url: rows[url] for url in order})
        assert out["recipient"]["size_names"] == ["S", "M"]

def test_matching_does_not_confirm_same_letter_for_different_length_options():
    from size_from_ocr import add_size_keys

    names = ["P1(XS)", "P2(S)", "P3(M)", "R1(S)", "R2(M)", "R3(L)"]
    for options in ("S | M | L | XS_short P1 | S_short P2 | M_short P3", ""):
        row = {"brand_slug": "drawfit", "options": options}
        entry = {"size_names": names, "sizes": {"총장": [97, 98, 99, 103, 104, 105]}}
        add_size_keys({"product": entry}, {"product": row}, {})
        assert entry["size_names"] == names
        assert entry["sizes"] == {"총장": [97, 98, 99, 103, 104, 105]}
        assert entry["size_match"] == "모름"


def test_single_measurement_does_not_map_to_a_different_letter_size():
    from size_from_ocr import add_size_keys

    row = {"brand_slug": "noice", "options": "XS"}
    for names, expected, match in ((["S"], "S", "모름"),
                                   (["XS"], "XS", "같음"), (None, "XS", "같음")):
        entry = {"size_names": names, "sizes": {"어깨": [48.5], "가슴": [55.5]}}
        add_size_keys({"product": entry}, {"product": row}, {"product": ["XS"]})
        assert entry["size_keys"] == [expected]
        assert entry["size_match"] == match
        assert entry["size_names"] == names
        assert entry["sizes"] == {"어깨": [48.5], "가슴": [55.5]}
