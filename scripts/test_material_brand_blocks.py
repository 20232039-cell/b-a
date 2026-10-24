import material_blocks as blocks


def parse(brand, source, text, name="", options=""):
    return blocks.recover(brand, source, text, {"name": name, "options": options})[0]


def test_recovered_table_with_partial_representative_candidate(tmp_path, monkeypatch):
    import json

    import tag_items as tag

    ocr = tmp_path / "ocr"
    ocr.mkdir()
    brand = "known-better"
    url = "https://example.test/product/577"
    row = {"source_url": url, "product_no": "577", "name": "린넨 재킷",
           "category_code": "outer", "category": "Outerwear"}
    image = {"product_no": 577,
             "ocr_text": "Fabric 22 - COTTON 46 LINEN 19 POLYESTER 16 RAYON 13 WOOL 6\n"
                         "안감 - POLYESTER 100\nWash Dry cleaning\n\nFabric\n"
                         "코튼 46% 린넨 19% 울 6% 혼방 소재로 제작한 반팔 트위드 자켓입니다"}
    (ocr / f"{brand}.jsonl").write_text(json.dumps(image) + "\n", encoding="utf-8")
    for field, path in {"CRAWL": tmp_path, "OCR": ocr, "SIZEGUIDE": tmp_path / "sizeguide",
                        "BROWSER": tmp_path / "browser"}.items():
        monkeypatch.setattr(tag, field, path)
    why = {}
    out = tag.blend_of_brand(brand, [row], why=why, representative={})
    assert why[url][:2] == ("recovered", "ocr")
    assert out[url][0]["v"] == [["코튼", 46], ["린넨", 19], ["폴리에스터", 16], ["레이온", 13], ["울", 6]]


def test_materials_followed_by_numbered_fabrics():
    text = "두 가지 원단 배색\nMaterials + COTTON 97% POLYURETHANE 3% COTTON 100%"
    assert parse("odlyworkshop", "dt", text) == [
        {"p": "원단 1", "v": [["코튼", 97], ["스판덱스", 3]]},
        {"p": "원단 2", "v": [["코튼", 100]]},
    ]
    assert not parse("odlyworkshop", "dt", text.replace("두 가지 원단 배색", "컬러별 소재"))
    assert not parse("odlyworkshop", "dt", text.replace("COTTON 100%", "COTTON 99%"))


def test_numbered_shell_and_short_part_labels():
    assert parse("moonsun-archive", "desc", "Fabric 겉감 1 : 면 100% 겉감 2 : 나일론 84% "
                 "폴리우레탄 16% 배색: 면 100% Care Instructions") == [
        {"p": "겉감 1", "v": [["코튼", 100]]},
        {"p": "겉감 2", "v": [["나일론", 84], ["스판덱스", 16]]},
        {"p": "배색", "v": [["코튼", 100]]},
    ]
    assert parse("mohan", "desc", "설명입니다. 겉: POLYESTER 100% 속: NYLON 100% SIZE GUIDE F") == [
        {"p": "겉감", "v": [["폴리에스터", 100]]}, {"p": "안감", "v": [["나일론", 100]]},
    ]
    assert not parse("mohan", "desc", "T-SHIRT_ COTTON 100% SLEEVELESS_ NYLON 100% SIZE GUIDE F")


def test_colour_requires_single_exact_name_or_option():
    text = ("Description Details FABRIC - LIGHT BLUE SHELL: COTTON 100% "
            "- BLUE SHELL: NYLON 100% LINING: COTTON 100% SIZE GUIDE")
    assert parse("grove", "desc", text, "PANTS LIGHT BLUE") == [{"p": "겉감", "v": [["코튼", 100]]}]
    assert parse("grove", "desc", text, "PANTS", "S | BLUE") == [
        {"p": "겉감", "v": [["나일론", 100]]}, {"p": "안감", "v": [["코튼", 100]]},
    ]
    assert not parse("grove", "desc", text, "PANTS")
    assert not parse("grove", "desc", text, "PANTS BLUE", "S | LIGHT BLUE")
    assert not parse("grove", "desc", text.replace("NYLON 100%", "NYLON 95%"), "PANTS LIGHT BLUE")


def test_plac_colour_and_unsupported_piece_role():
    text = "Material & Care BLUE, NAVY - COTTON 90%, VISCOSE 10% GRAY - COTTON 100% COLOR : GRAY, BLUE, NAVY"
    assert parse("plac", "dt", text, "데님 팬츠 블루") == [
        {"p": "", "v": [["코튼", 90], ["레이온", 10]]},
    ]
    assert not parse("plac", "dt", text, "데님 팬츠", "BLUE | NAVY")
    assert not parse("plac", "dt",
                     "Material & Care (스커트) Polyester 100% / (속바지감) Polyster 92%, Span 8% COLOR : Black")


def test_lookast_tab_requires_all_parts():
    text = "▪ Info\nSHELL(겉감): TENCEL 83% RAYON 15% POLYURETHAN 2%\nLINING(안감): POLYESTER 100%\n▪ Care"
    assert parse("lookast", "pagesize", text) == [
        {"p": "겉감", "v": [["텐셀", 83], ["레이온", 15], ["스판덱스", 2]]},
        {"p": "안감", "v": [["폴리에스터", 100]]},
    ]
    assert not parse("lookast", "pagesize", text.replace("LINING(안감)", "LINING(겉감)"))
    assert not parse("lookast", "pagesize", text.replace("POLYESTER 100%", "POLYESTER 98%"))


def test_bilingual_ocr_and_numbered_ocr_require_complete_tables():
    text = ("Fabric\nOUTER FABRIC 겉감 : POLYESTER 폴리에스터 100%\n"
            "POCKET FABRIC 주머니감 : COTTON 코튼 100%\nSize")
    assert parse("mardi-mercredi", "ocr", text) == [
        {"p": "겉감", "v": [["폴리에스터", 100]]}, {"p": "포켓감", "v": [["코튼", 100]]},
    ]
    assert not parse("mardi-mercredi", "ocr", text.replace("COTTON 코튼", "COTTON 나일론"))
    text = ": Fabric FABRIC 1: COTTON 80%, POLYESTER 20%\n: FABRIC 2 : COTTON 70%, POLYESTER\n: 30%\nSize"
    assert parse("ronron", "ocr", text) == [
        {"p": "원단 1", "v": [["코튼", 80], ["폴리에스터", 20]]},
        {"p": "원단 2", "v": [["코튼", 70], ["폴리에스터", 30]]},
    ]
    assert not parse("ronron", "ocr", text.replace("30%", "29%"))
    assert not parse("ronron", "ocr", text.replace("FABRIC 2", "FABRIC 3"))


def test_recovery_uses_product_tab_and_respects_other_sources(tmp_path, monkeypatch):
    import json

    import tag_items as tag

    monkeypatch.setattr(tag, "CRAWL", tmp_path)
    monkeypatch.setattr(tag, "OCR", tmp_path / "ocr")
    monkeypatch.setattr(tag, "SIZEGUIDE", tmp_path / "sizeguide")
    monkeypatch.setattr(tag, "BROWSER", tmp_path / "browser")
    monkeypatch.setattr(tag, "_PADDLE", {})
    monkeypatch.setattr(tag, "_LLM_MAT", {})
    row = {"source_url": "https://shop.invalid/product/1", "product_no": "1",
           "category_code": "tops", "category": "Tops", "name": "셔츠"}
    page = dict(row, size_text="▪ Info\nSHELL(겉감): COTTON 100%\n▪ Care")
    (tmp_path / "pagesize").mkdir()
    pages = tmp_path / "pagesize" / "lookast.jsonl"
    pages.write_text(json.dumps(page) + "\n", encoding="utf-8")
    assert tag.blend_of_brand("lookast", [row])[row["source_url"]] == [
        {"p": "겉감", "v": [["코튼", 100]]},
    ]

    pages.write_text(json.dumps(dict(page, source_url="https://shop.invalid/product/2")) + "\n", encoding="utf-8")
    assert not tag.blend_of_brand("lookast", [row])

    pages.write_text(json.dumps(page) + "\n", encoding="utf-8")
    crawl = tmp_path / "lookast.jsonl"
    crawl.write_text(json.dumps(dict(row, description="Shell: Nylon 100%", detail_text="Shell: Polyester 100%")) + "\n",
                     encoding="utf-8")
    assert not tag.blend_of_brand("lookast", [row])
