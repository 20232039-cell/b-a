import json

import product_desc
import tag_items


def test_partial_shell_fibre_is_a_name_tag():
    text = "제품 소재 SHELL: COWHIDE LEATHER LINING: POLYESTER 100%"
    assert product_desc.mix(text)[0] == []
    tags = {"material": ["스웨이드", "폴리에스터"]}
    tag_items.add_main_fiber_tag(tags, tag_items._main_fiber_names(text), "Suede Blouson")
    assert tags == {"material": ["스웨이드", "폴리에스터", "소가죽"]}
    tag_items.add_main_fiber_tag(tags, tag_items._main_fiber_names(text), "Suede Blouson")
    assert len(tags["material"]) == 3
    assert tag_items._main_fiber_names("겉감: 나일론 65%, 미표기 10%") == {"나일론"}
    assert tag_items._main_fiber_names("Shell: synthetic leather") == {"인조가죽"}


def test_partial_names_require_main_fibre_and_unambiguous_evidence():
    for text in (
        "Pocket fabric: Cotton",
        "안감: 폴리에스터",
        "겉감: 면 50% 폴리에스터 40%",
        "겉감: 면 80% 폴리에스터 40%",
        "겉감: 면 100% (립 제외)",
        "겉감: 면, 울",
    ):
        assert not tag_items._main_fiber_names(text), text
    assert not tag_items._main_fiber_names("세탁 안내 Fabric: Cotton", ocr=True)
    assert not tag_items._main_fiber_names("겉감: %\n겉감: 울 100%", ocr=True)
    assert tag_items._main_fiber_names("Fabric: Cotton", ocr=True) == {"코튼"}
    tags = {}
    tag_items.add_main_fiber_tag(tags, tag_items._main_fiber_names("겉감: 면\n겉감: 울"), "T-shirt")
    tag_items.add_main_fiber_tag(tags, {"양가죽"}, "SUMMER PRINT Sleeveless T")
    assert tags == {}


def test_copied_block_requires_distinct_products_and_corroboration():
    def candidate(source, raw, shell, lining=None):
        parts = [{"p": "겉감", "v": [[shell, 100]]}]
        if lining:
            parts.append({"p": "안감", "v": [[lining, 100]]})
        return {"src": source, "raw": raw, "m": parts}

    common = candidate("dt", "Shell: Wool 100% Lining: Polyester 100%", "울", "폴리에스터")
    fibres = ("코튼", "레이온", "나일론")
    all_candidates = {}
    for i in range(11):
        f = fibres[i % len(fibres)]
        all_candidates[i] = [common, candidate("spec", f, f), candidate("desc", f, f)]
    numbers = {i: i for i in all_candidates}
    blocks = tag_items._copied_mat_blocks(all_candidates, numbers)
    assert blocks == {common["raw"]}
    assert tag_items._copied_mat_blocks(all_candidates, {**numbers, 10: 9}) == set()
    current = all_candidates[0]
    picked, state = product_desc.mix_pick(current)
    assert state == "conflict" and not picked
    rest = tag_items._without_copied_mat_blocks(current, blocks)
    assert product_desc.mix_pick(rest) == (current[1]["m"], "ok")
    no_confirmation = current[:2]
    assert tag_items._without_copied_mat_blocks(no_confirmation, blocks) is no_confirmation
    different_part = current[:2] + [{"src": "desc", "raw": "안감", "m": [{"p": "안감", "v": [["코튼", 100]]}]}]
    assert tag_items._without_copied_mat_blocks(different_part, blocks) is different_part
    assert tag_items._copied_mat_blocks(
        {**all_candidates, 0: [common, dict(common, src="spec")]}, numbers,
    ) == set()


def test_insulation_requires_three_named_parts_and_end_of_block():
    text = ("SHELL: NYLON 100% LINING: NYLON 100% INSULATION: "
            "Synthetic Fill® Active+ POLYESTER 100% COLOR: GREY")
    block = tag_items._labelled_insulation(text, "desc")
    assert block["m"] == [
        {"p": "겉감", "v": [["나일론", 100]]},
        {"p": "안감", "v": [["나일론", 100]]},
        {"p": "충전재", "v": [["폴리에스터", 100]]},
    ]
    assert tag_items._labelled_insulation(text.replace("LINING:", "PART:"), "desc") is None
    assert tag_items._labelled_insulation(text.replace("100% COLOR:", "98% WOOL 2% COLOR:"), "desc") is None


def test_conflicting_insulation_parts_are_joined_only_with_matching_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(tag_items, "CRAWL", tmp_path)
    for field in ("OCR", "SIZEGUIDE", "BROWSER"):
        monkeypatch.setattr(tag_items, field, tmp_path / field.lower())
    text = ("SHELL: NYLON 100% LINING: NYLON 100% INSULATION: "
            "Synthetic Fill® Active+ POLYESTER 100% COLOR: GREY")
    record = {"product_no": 1, "description": text}
    item = {"product_no": 1, "source_url": "test", "category": "Outerwear", "name": "Insulated Jacket"}
    path = tmp_path / "shop.jsonl"
    path.write_text(json.dumps(record) + "\n")
    result = tag_items.blend_of_brand("shop", [item])
    assert result == {"test": tag_items._labelled_insulation(text, "desc")["m"]}
    path.write_text(json.dumps({**record, "detail_text": "Nylon 80%"}) + "\n")
    assert tag_items.blend_of_brand("shop", [item], representative={}) == result
    record["spec"] = {"겉감": "Cotton 100%"}
    path.write_text(json.dumps(record) + "\n")
    assert tag_items.blend_of_brand("shop", [item]) == {}
