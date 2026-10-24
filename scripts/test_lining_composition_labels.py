from wear_feel import feel_of


def test_lining_composition_with_percentage_first_or_parenthesized_label():
    assert feel_of("LINING : 100% POLYESTER") == {"안감": "있음"}
    assert feel_of("LINING 1 : 80% POLYESTER, 20% COTTON") == {"안감": "있음"}
    assert feel_of("FABRIC : (겉감) POLYESTER 100% / (안감) POLYESTER 100%") == {"안감": "있음"}
    assert feel_of("LINING / VISCOSE 54% POLYESTER 46%") == {"안감": "있음"}
    assert feel_of("LINNING : POLYESTER 100%") == {"안감": "있음"}
    assert feel_of("LINING (FUR SIDE) : WOOL 100%") == {"안감": "있음"}
    assert feel_of("LINING POLYESTER QUILTING LINING") == {"안감": "있음"}


def test_lining_composition_requires_complete_and_unambiguous_evidence():
    assert feel_of("LINING : 80% POLYESTER") == {}
    assert feel_of("주머니 (안감) POLYESTER 100%") == {}
    assert feel_of("POCKET LINING 1 : 100% POLYESTER") == {}
    assert feel_of("Lining Included Not Included") == {}
    assert feel_of("안감 : 없음\nLINING : 100% POLYESTER") == {"안감": "없음"}


def test_explicit_lining_spelling_and_neoprene_require_material_context():
    assert feel_of("FABRIC 2 (LINING) : POLYESTSER 80% COTTON 20%") == {"안감": "있음"}
    assert feel_of("SHELL 3 : NYLON 100% LINING : NEOPRENE 100%") == {"안감": "있음"}
    assert feel_of("FABRIC 2 (RIB FABRIC) : COTTON 82% POLYESTSER 18%") == {}
    assert feel_of("FABRIC 2 (LINING) : POLYESTSER 80% COTTON 15%") == {}
    assert feel_of("POCKET LINING : NEOPRENE 100%") == {}
    assert feel_of("안감 없음\nLINING : NEOPRENE 100%") == {"안감": "없음"}


def test_manual_lining_fills_only_missing_uncontradicted_values():
    from tag_items import fill_manual_lining

    lining = [{"p": "안감 1", "v": [["폴리에스터", 100]]}]
    feel = {}
    fill_manual_lining(feel, lining, "")
    assert feel == {"안감": "있음"}
    for text, absent in (("안감 없음", False), ("안감 없이 제작", False), ("", True)):
        feel = {}
        fill_manual_lining(feel, lining, text, unlined=absent)
        assert feel == {}
    feel = {"안감": "없음"}
    fill_manual_lining(feel, lining, "")
    assert feel == {"안감": "없음"}
    feel = {}
    fill_manual_lining(feel, [{"p": "포켓감", "v": [["폴리에스터", 100]]}], "")
    assert feel == {}


def test_manual_lining_respects_raw_unlined_description(monkeypatch):
    import tag_items

    rows = [{"category": "Outerwear", "source_url": "https://example.test/1", "product_no": "1",
             "name": "Quilted down-back coat"}]
    url = rows[0]["source_url"]

    def stored(path):
        if path == tag_items.CRAWL / "sample.jsonl":
            return {"1": {"description": "- Side seam pockets, Unlined\n"
                                         "- Fabric 2. Polyester 100% (Lining: Nylon 100%)"}}
        return {}

    monkeypatch.setattr(tag_items, "load_latest", stored)
    unlined = set()
    tag_items.prepare_brand("sample", rows, feel_options={}, feel_explicit={}, unlined=unlined,
                            manual_lining_urls={url})
    assert unlined == {url}
    feel = {}
    tag_items.fill_manual_lining(feel, [{"p": "안감", "v": [["나일론", 100]]}], "", unlined=url in unlined)
    assert feel == {}


def test_only_sleeve_lining_does_not_fill_whole_garment():
    from tag_items import fill_manual_lining

    sleeve = {"p": "안감 (소매)", "v": [["폴리에스터", 100]]}
    body = {"p": "안감 (몸판)", "v": [["코튼", 100]]}
    for parts, text in (
        ([sleeve], ""),
        ([body], "Lining is only in the sleeves."),
        ([body], "포켓에만 안감을 넣었습니다."),
        ([body], "홑겹으로 제작하였습니다."),
    ):
        feel = {}
        fill_manual_lining(feel, parts, text)
        assert feel == {}
    feel = {}
    fill_manual_lining(feel, [sleeve, body], "몸판과 소매에 안감을 덧댔습니다.")
    assert feel == {"안감": "있음"}



def test_manual_lining_respects_a_negative_cell_in_stored_spec(monkeypatch):
    import tag_items

    url = "https://example.test/2"
    row = {"category": "Outerwear", "source_url": url, "product_no": "2", "name": "Leather jacket"}

    def stored(path):
        if path == tag_items.CRAWL / "sample.jsonl":
            return {"2": {"description": "내부 몸판 안감은 면 소재를 적용했습니다.",
                          "spec": {"INFORMATION": "안감 없음 / 비침 없음 / 신축성 없음 / 중간 두께"}}}
        return {}

    monkeypatch.setattr(tag_items, "load_latest", stored)
    unlined = set()
    tag_items.prepare_brand("sample", [row], feel_options={}, feel_explicit={}, unlined=unlined,
                            manual_lining_urls={url})
    assert unlined == {url}



def test_inner_shorts_are_not_evidence_for_the_outer_lining():
    from tag_items import fill_manual_lining
    from wear_feel import manual_lining_conflict

    less = "안쪽에는 속바지가 내장되어 활동성까지 놓치지 않았습니다."
    assert manual_lining_conflict([less, "INNER SHORTS: COTTON 95% SPANDEX 5%"])
    assert not manual_lining_conflict([less, "Lining: Polyester 100%"])
    assert not manual_lining_conflict([less + " SHELL LINING: 95% POLYESTER 5% SPANDEX"])
    feel = {}
    fill_manual_lining(feel, [{"p": "안감", "v": [["코튼", 95], ["스판덱스", 5]]}], less,
                       unlined=manual_lining_conflict([less]))
    assert feel == {}
