import pytest

from product_desc import strict_material_gap_tables, strict_material_tables, title_material_row


@pytest.mark.parametrize(("source", "notice", "expected"), [
    ("MATERIAL SHELL1COTTON 100%SHELL2POLYURETHANE 100%LININGPOLYESTER 100% SIZE GUIDE", False,
     [("겉감 1", {"코튼": 100}), ("겉감 2", {"폴리우레탄": 100}), ("안감", {"폴리에스터": 100})]),
    ("소재: [Main]\n나일론 100\n[Lining]\n폴리에스테르 52 레이온 48 [Fill] 오리 솜털 80 오리 깃털 20", True,
     [("겉감", {"나일론": 100}), ("안감", {"폴리에스터": 52, "레이온": 48}), ("충전재", {"다운": 80, "깃털": 20})]),
    ("FABRIC & CARE - Outer fabric: 99.25% Cotton 0.75% Lycra - Pocket fabric: 100% Cupro", False,
     [("겉감", {"코튼": 99.25, "스판덱스": 0.75}), ("포켓감", {"큐프라": 100})]),
    ("Composition -shell : cotton 100% -lining : modal 50.1% tencel 47.8% etc 2.1% -made in china", False,
     [("겉감", {"코튼": 100}), ("안감", {"모달": 50.1, "텐셀": 47.8, "기타": 2.1})]),
    ("[EXTERIOR] RAYON 100%[INTERIOR] COTTON 100%", False,
     [("겉감", {"레이온": 100}), ("안감", {"코튼": 100})]),
    ("혼용율 1 : 나일론 100% - 혼용율 2 : 폴리에스터 100% - 컬러 : 카키", False,
     [("원단 1", {"나일론": 100}), ("원단 2", {"폴리에스터": 100})]),
    ("SHELL / LINING - NYLON 100% FILLING - POLYESTER 100% DRY CLEANING", False,
     [("겉감", {"나일론": 100}), ("안감", {"나일론": 100}), ("충전재", {"폴리에스터": 100})]),
    ("혼용율 : 겉감(텐셀 95%, 스판덱스 5%), 서브(텐셀 100%) - 컬러 : 차콜", False,
     [("겉감", {"텐셀": 95, "스판덱스": 5}), ("배색", {"텐셀": 100})]),
])
def test_complete_labelled_tables(source, notice, expected):
    tables = strict_material_tables(source, notice=notice)
    assert tables
    for table in tables:
        assert [(row["p"], dict(row["v"])) for row in table["m"]] == expected


@pytest.mark.parametrize("source", [
    "FABRIC SHELL: NYLON 100% LINING: POLYESTER 99.99%",
    "FABRIC SHELL: COTTON 100% LINING: SORONA 100%",
    "FABRIC SHELL: COTTON 100% LINING: COOLMAX 100%",
    "FABRIC SHELL: COTTON 100% LINING: POLYESTER 95% 외",
    "FABRIC SHELL: COTTON 100% PARTS: NYLON 100%",
    "FABRIC SHELL: COTTON 100% POLYESTER 100%",
    "FABRIC SHELL: COTTON 100% LINING: NYLON 100% LINING: WOOL 100%",
    "FABRIC SHELL: COTTON 100% LINING: NYLON 100% BLACK / SHELL: WOOL 100%",
    "소재: [Main] 나일론 100 [Lining] 폴리에스터 100",
])
def test_incomplete_ambiguous_or_unknown_tables(source):
    assert not strict_material_tables(source)


def test_title_material_row_requires_exact_item_name_and_complete_row():
    source = "FIELD SHIRT - cotton 90, nylon 10 - 얇은 셔츠"
    assert title_material_row(source, "FIELD SHIRT")[0]["m"] == [
        {"p": "", "v": [["코튼", 90], ["나일론", 10]]}]
    assert not title_material_row(source, "FIELD JACKET")
    assert not title_material_row(source + " 안감이 있습니다.", "FIELD SHIRT")
    assert not title_material_row(source.replace("nylon 10", "nylon 9"), "FIELD SHIRT")


def test_different_colours_with_numbered_shell_are_ambiguous():
    source = "MATERIAL Color - White : Black Fabric - Shell (1) : Cotton 60% Polyester 40% - Shell (2) : Cotton 72% Polyester 28% Made in Korea"
    assert not strict_material_tables(source)


def test_shared_lining_is_ambiguous_when_pocket_and_body_linings_are_separate():
    source = ("Fabric Size Guide Care Return & Exchange Polyester 100% Lining : Polyester 100% "
              "-폴리 100% 원단 -주머니 손등 기모 안감 -몸판 매쉬 안감 Made in Korea")
    assert not strict_material_tables(source)


def test_shell_number_between_the_label_and_fibres():
    tables = strict_material_tables("[MATERIAL] 겉감: (1)Cotton 100%(2) Cotton 96% Span 4% - 코튼원단")
    assert tables[0]["m"] == [
        {"p": "겉감 1", "v": [["코튼", 100]]},
        {"p": "겉감 2", "v": [["코튼", 96], ["스판덱스", 4]]},
    ]


def test_tagger_keeps_incompatible_source_empty(tmp_path, monkeypatch):
    import json
    import tag_items

    monkeypatch.setattr(tag_items, "CRAWL", tmp_path)
    for field in ("OCR", "SIZEGUIDE", "BROWSER"):
        monkeypatch.setattr(tag_items, field, tmp_path / field.lower())

    item = {"product_no": 1, "source_url": "test", "category": "Outerwear", "name": "Jacket"}
    record = {"product_no": 1, "description":
              "MATERIAL SHELL1COTTON 100%SHELL2NYLON 100%LININGPOLYESTER 100% SIZE GUIDE"}
    path = tmp_path / "shop.jsonl"
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    assert len(tag_items.blend_of_brand("shop", [item])["test"]) == 3

    record["spec"] = {"제품 소재": "SHELL: WOOL 100%"}
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    assert not tag_items.blend_of_brand("shop", [item])


def test_a_truncated_copy_does_not_hide_an_unread_lining():
    source = ("FABRIC 겉감 / COTTON 30% POLYESTER 70% 안감 / UNKNOWN 100% SIZE GUIDE\n"
              "FABRIC 겉감 / COTTON 30% POLYESTER 70%")
    assert not strict_material_tables(source)


def test_coloring_fabric_is_a_secondary_part():
    source = "Material Mainfabric — Polyesterester 100%\nColoring fabric Nylon 60% Cotton 40%\nCare"
    assert strict_material_tables(source)[0]["m"] == [
        {"p": "겉감", "v": [["폴리에스터", 100]]},
        {"p": "배색", "v": [["나일론", 60], ["코튼", 40]]},
    ]
    assert not strict_material_tables(source.replace("Polyesterester", "UNKNOWN"))


def test_split_percentage_preserves_source_span():
    source = "Material: Cotton 7 \ufeff 0%, Poly 30% ▪ Color: Grey"
    [table] = strict_material_gap_tables(source)
    assert table["m"] == [{"p": "", "v": [["코튼", 70], ["폴리에스터", 30]]}]
    assert source[slice(*table["span"])] == "Cotton 7 \ufeff 0%, Poly 30%"
    assert not strict_material_gap_tables(source.replace("\ufeff", " "))
    assert not strict_material_gap_tables(source.replace("Poly 30%", "Sorona 30%"))


def test_outshell_and_inshell_require_a_complete_pair():
    source = "- OUTSHELL: Cotton 50%, Polyester 39%, Nylon 11% - INSHELL: Nylon 100% [워싱 제품 취급 시 유의사항]"
    [table] = strict_material_gap_tables(source)
    assert table["m"] == [
        {"p": "겉감", "v": [["코튼", 50], ["폴리에스터", 39], ["나일론", 11]]},
        {"p": "안감", "v": [["나일론", 100]]},
    ]
    assert not strict_material_gap_tables(source.replace("Nylon 11%", "Nylon 10%"))
    assert not strict_material_gap_tables(source.replace("Nylon 100%", "Nylon 90%"))
    assert not strict_material_gap_tables(source.replace(" [워싱", " - RIP: Wool 100% [워싱"))
